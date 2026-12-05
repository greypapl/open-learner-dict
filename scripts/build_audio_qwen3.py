"""High-throughput batched Qwen3-TTS 1.7B (Apache-2.0) audio builder for open-learner-dict."""

import argparse
import hashlib
import json
import logging
import math
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audio_manifest import ACCENTS, MANIFEST_NAME, MDD_NAME, mdd_key, media_name


MODEL_ROOT_DEFAULT = Path(os.environ.get('QWEN3_TTS_MODEL_ROOT', './models/tts'))
BASE_MODEL_NAME = 'Qwen3-TTS-12Hz-1.7B-Base'
DESIGN_MODEL_NAME = 'Qwen3-TTS-12Hz-1.7B-VoiceDesign'
LEVELS = ('A1', 'A2', 'B1', 'B2', 'C1', 'C2')
SMOKE_WORDS = ('record', 'lead', 'bow', 'suggest', 'software', 'advice', 'BBQ', 'Ukraine', 'academic', 'hypothesis')
SAMPLE_RATE = 24000
TRIM = 'silenceremove=start_periods=1:start_duration=0.01:start_threshold=-45dB:start_silence=0.03'
TRIM_END = 'silenceremove=start_periods=1:start_duration=0.01:start_threshold=-45dB:start_silence=0.07'
TRIM_BOTH = f'{TRIM},areverse,{TRIM_END},areverse'
NORMALIZE = 'loudnorm=I=-16:TP=-1.5:LRA=7'
PEAK_LIMITER = 'alimiter=limit=0.84:attack=5:release=40:level=false:latency=true'
MIN_DURATION = 0.4
TARGET_LUFS = -16
BITRATE = '64k'

REF_SPECS = {
    'us': {
        'instruct': (
            'A clear, articulate female American English dictionary narrator in her 30s, '
            'warm studio microphone quality, standard General American accent, '
            'crisp enunciation, calm and steady pace.'
        ),
        'text': 'Welcome to the English dictionary. Every word is pronounced clearly, calmly, and accurately.',
    },
    'uk': {
        'instruct': (
            'A clear, articulate female British English RP dictionary narrator in her 30s, '
            'Oxford dictionary style, warm studio microphone quality, '
            'crisp enunciation, calm and steady pace.'
        ),
        'text': 'Welcome to the English dictionary. Every word is pronounced clearly, calmly, and accurately.',
    },
}


def select_entries(path, limit, cefr_max):
    cefr = set(LEVELS[:LEVELS.index(cefr_max) + 1])
    with path.open(encoding='utf-8') as source:
        rows = [
            row for row in map(json.loads, source)
            if (row['rank'] <= 20000 or row['level'] in cefr or row.get('exam_tags') or row.get('list_tags')
                or any(s.get('ipa_us') or s.get('ipa_uk') for s in row['senses']))
        ]
    if limit is None:
        return rows
    smoke_low = {w.casefold() for w in SMOKE_WORDS}
    named = {row['word'].casefold(): row for row in rows if row['word'].casefold() in smoke_low}
    preferred = [named[w.casefold()] for w in SMOKE_WORDS if w.casefold() in named]
    return (preferred + [row for row in rows if row['word'].casefold() not in named])[:limit]


def pronunciation_jobs(rows, accents):
    for row in rows:
        word = row['word']
        spoken = row.get('standard_form') or word
        stem = ''.join(
            c if re.fullmatch('[a-z0-9.-]', c) else ''.join(f'%{octet:02x}' for octet in c.encode('utf-8'))
            for c in word.lower()
        )
        for accent in accents:
            field = 'ipa_' + accent
            head = row.get(field)
            groups = defaultdict(list)
            for sense in row['senses']:
                if sense.get(field):
                    groups[sense[field]].append(sense['sense_id'])
            if not groups or any(not s.get(field) for s in row['senses']):
                yield accent, f'{accent}/{stem}.mp3', [row['id']], head or '', spoken
            for ipa, sense_ids in groups.items():
                index = sense_ids[0].rsplit('.', 1)[-1]
                yield accent, f'{accent}/{stem}__{index}.mp3', sense_ids, ipa, spoken


def select_phrases(path, cefr_max):
    if cefr_max == 'none' or not path.is_file():
        return []
    cefr = set(LEVELS[:LEVELS.index(cefr_max) + 1])
    with path.open(encoding='utf-8') as source:
        return [row for row in map(json.loads, source) if row.get('level') in cefr]


def phrase_jobs(rows, accents):
    for row in rows:
        pid = row['id']
        spoken = row['phrase']
        for accent in accents:
            yield accent, f'{accent}/{pid}.mp3', [pid], '', spoken


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def ffmpeg_run(ffmpeg, inputs, filter_chain, *output, data=None):
    command = [ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'info', '-filter_threads', '1',
               *inputs, '-af', filter_chain, *output]
    result = subprocess.run(command, input=data, capture_output=True)
    log = result.stderr.decode('utf-8', errors='replace')
    if result.returncode:
        raise RuntimeError(log.strip())
    return log


def encode_mp3(ffmpeg, pcm_bytes, sr, target):
    inputs = ['-f', 'f32le', '-ar', str(sr), '-ac', '1', '-i', 'pipe:0']
    filters = f'{TRIM_BOTH},apad=whole_dur={MIN_DURATION}'
    meter = f'{NORMALIZE}:print_format=json'
    log = ffmpeg_run(ffmpeg, inputs, f'{filters},{meter}', '-f', 'null', '-', data=pcm_bytes)
    stats = json.loads(log[log.rfind('{'):log.rfind('}') + 1])
    loudness = float(stats['input_i'])
    if not math.isfinite(loudness):
        # Fallback without silence trimming for ultra-quiet / ultra-short clips.
        filters = f'apad=whole_dur={MIN_DURATION}'
        log = ffmpeg_run(ffmpeg, inputs, f'{filters},{meter}', '-f', 'null', '-', data=pcm_bytes)
        stats = json.loads(log[log.rfind('{'):log.rfind('}') + 1])
        loudness = float(stats['input_i'])
    gain = (TARGET_LUFS - loudness) if math.isfinite(loudness) else 0.0

    def encode(adjustment):
        ffmpeg_run(
            ffmpeg, inputs, f'{filters},volume={adjustment:.3f}dB,{PEAK_LIMITER}',
            '-ar', str(SAMPLE_RATE), '-ac', '1', '-c:a', 'libmp3lame', '-b:a', BITRATE,
            '-f', 'mp3', '-y', str(target), data=pcm_bytes,
        )

    encode(gain)
    if math.isfinite(loudness) and float(stats['input_tp']) + gain > -1.5:
        log = ffmpeg_run(ffmpeg, ['-i', str(target)], meter, '-f', 'null', '-')
        measured = float(json.loads(log[log.rfind('{'):log.rfind('}') + 1])['input_i'])
        if math.isfinite(measured) and measured < TARGET_LUFS - 1:
            encode(gain + min(8, 1.5 * (TARGET_LUFS - measured)))
    if not target.is_file() or target.stat().st_size == 0:
        raise ValueError(f'{target.name}: FFmpeg 没有输出 MP3')


def encode_and_commit_file(ffmpeg, pcm_bytes, sr, candidate, target, resource, fingerprint):
    encode_mp3(ffmpeg, pcm_bytes, sr, candidate)
    checksum = sha256(candidate)
    candidate.replace(target)
    return resource, fingerprint, checksum


def ensure_references(ref_dir, model_root, accents, device):
    import soundfile as sf
    import torch
    from qwen_tts import Qwen3TTSModel

    ref_dir.mkdir(parents=True, exist_ok=True)
    needed = [a for a in accents if not (ref_dir / f'ref_{a}.wav').is_file()]
    if needed:
        logging.info('生成锁定参考音色：%s', ', '.join(needed))
        design = Qwen3TTSModel.from_pretrained(
            str(model_root / DESIGN_MODEL_NAME),
            device_map=device, dtype=torch.bfloat16, attn_implementation='sdpa',
        )
        torch.manual_seed(2026)
        for acc in needed:
            spec = REF_SPECS[acc]
            wavs, sr = design.generate_voice_design(
                text=spec['text'], language='English', instruct=spec['instruct'],
            )
            sf.write(str(ref_dir / f'ref_{acc}.wav'), wavs[0], sr)
            (ref_dir / f'ref_{acc}.txt').write_text(spec['text'], encoding='utf-8')
            logging.info('已生成参考音色 %s (%.2fs)', ref_dir / f'ref_{acc}.wav', len(wavs[0]) / sr)
        del design
        torch.cuda.empty_cache()
    return {a: (ref_dir / f'ref_{a}.wav', REF_SPECS[a]['text']) for a in accents}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release-dir', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--model-root', type=Path, default=MODEL_ROOT_DEFAULT)
    parser.add_argument('--ref-dir', type=Path, help='Directory for locked US/UK reference WAVs')
    parser.add_argument('--accent', choices=('both', *ACCENTS), default='both')
    parser.add_argument('--cefr-max', choices=LEVELS, default='C1')
    parser.add_argument('--include-phrases-cefr', choices=('none', *LEVELS), default='B2',
                        help='Also synthesize phrases up to this CEFR level (default B2 = 5,643 phrases)')
    parser.add_argument('--limit', type=int)
    parser.add_argument('--batch-size', type=int, default=48)
    parser.add_argument('--encode-workers', type=int, default=min(24, os.cpu_count() or 8))
    parser.add_argument('--ffmpeg', default='ffmpeg')
    parser.add_argument('--skip-mdd', action='store_true', help='Skip MDD packing (useful for quick benchmarks)')
    args = parser.parse_args()

    ffmpeg = shutil.which(args.ffmpeg)
    if not ffmpeg:
        parser.error(f'找不到 FFmpeg：{args.ffmpeg}')
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s: %(message)s', datefmt='%H:%M:%S')

    import numpy as np
    import torch
    from mdict_utils.base.writemdict import MDictWriter
    from qwen_tts import Qwen3TTSModel

    torch.backends.cuda.matmul.allow_tf32 = True
    torch.backends.cudnn.allow_tf32 = True
    device = 'cuda:0'
    accents = ACCENTS if args.accent == 'both' else (args.accent,)
    ref_dir = args.ref_dir or (args.output_dir / 'refs')
    refs = ensure_references(ref_dir, args.model_root, accents, device)
    ref_hashes = {a: sha256(refs[a][0]) for a in accents}

    logging.info('加载 Qwen3-TTS-12Hz-1.7B-Base (bf16, sdpa)...')
    base = Qwen3TTSModel.from_pretrained(
        str(args.model_root / BASE_MODEL_NAME),
        device_map=device, dtype=torch.bfloat16, attn_implementation='sdpa',
    )
    prompts = {}
    for acc in accents:
        wav_path, ref_text = refs[acc]
        prompts[acc] = base.create_voice_clone_prompt(ref_audio=str(wav_path), ref_text=ref_text)[0]
    logging.info('已预计算 %s 套 voice_clone_prompt', len(prompts))

    release = json.loads((args.release_dir / 'MANIFEST.json').read_text(encoding='utf-8'))['version']
    rows = select_entries(args.release_dir / 'jsonl/core.jsonl', args.limit, args.cefr_max)
    phrase_rows = [] if args.limit is not None else select_phrases(
        args.release_dir / 'jsonl/phrases.jsonl', args.include_phrases_cefr
    )
    args.output_dir.mkdir(parents=True, exist_ok=True)
    jobs = list(pronunciation_jobs(rows, accents)) + list(phrase_jobs(phrase_rows, accents))
    if len({job[1] for job in jobs}) != len(jobs):
        parser.error('音频资源键冲突')

    stats = Counter()
    clips = []
    todo_by_accent = defaultdict(list)

    with (closing(sqlite3.connect(args.output_dir / 'audio-cache.sqlite')) as cache,
          TemporaryDirectory(dir=args.output_dir) as temp,
          ThreadPoolExecutor(max_workers=args.encode_workers) as pool):
        cache.execute('CREATE TABLE IF NOT EXISTS clips (resource TEXT PRIMARY KEY, fingerprint TEXT, sha256 TEXT)')
        staged = Path(temp)

        for accent, resource, ids, ipa, spoken in jobs:
            fp = json.dumps([
                'qwen3-tts-1.7b-base', spoken, accent, ref_hashes[accent],
                SAMPLE_RATE, TRIM_BOTH, NORMALIZE, PEAK_LIMITER, MIN_DURATION, TARGET_LUFS, BITRATE,
            ], ensure_ascii=False)
            target = args.output_dir / media_name(resource)
            existing = cache.execute('SELECT fingerprint, sha256 FROM clips WHERE resource=?', (resource,)).fetchone()
            if existing and existing[0] == fp and target.is_file() and sha256(target) == existing[1]:
                stats['reused'] += 1
            else:
                todo_by_accent[accent].append((resource, spoken, fp, target))
            clips.append({'accent': accent, 'resource': resource, 'ids': ids, 'ipa': ipa, 'spoken': spoken})

        total_todo = sum(len(v) for v in todo_by_accent.values())
        logging.info('%s 词头 / %s 片段（reused=%s, todo=%s, batch_size=%s, encode_workers=%s）',
                     len(rows), len(jobs), stats['reused'], total_todo, args.batch_size, args.encode_workers)

        pending = set()
        max_pending = max(8, args.encode_workers * 3)
        uncommitted = 0

        def drain(wait_all=False):
            nonlocal uncommitted
            while pending and (wait_all or len(pending) >= max_pending):
                done, _ = wait(pending, return_when=FIRST_COMPLETED)
                for fut in done:
                    pending.remove(fut)
                    res_key, fp, checksum = fut.result()
                    cache.execute('INSERT OR REPLACE INTO clips VALUES(?,?,?)', (res_key, fp, checksum))
                    stats['generated'] += 1
                    uncommitted += 1
                    if uncommitted >= 200:
                        cache.commit()
                        uncommitted = 0

        t0 = time.perf_counter()
        done_infer = 0

        for acc in accents:
            items = todo_by_accent[acc]
            if not items:
                continue
            # Sort by spoken word length so every batch has near-identical duration (minimal padding waste).
            items.sort(key=lambda x: (len(x[1]), x[1]))
            prompt_item = prompts[acc]
            for start in range(0, len(items), args.batch_size):
                batch = items[start:start + args.batch_size]
                texts = [x[1] for x in batch]
                # Dynamic max_new_tokens cap based on longest word in bucket (12Hz codec -> ~3-4s max).
                max_len = max(len(t) for t in texts)
                is_phrase_bucket = any(' ' in t for t in texts)
                max_tokens = min(96 if is_phrase_bucket else 72, max(32, max_len * 3 + 16))
                max_dur = 5.5 if is_phrase_bucket else 3.8
                with torch.inference_mode():
                    wavs, sr = base.generate_voice_clone(
                        text=texts,
                        language=['English'] * len(texts),
                        voice_clone_prompt=[prompt_item] * len(texts),
                        non_streaming_mode=True,
                        max_new_tokens=max_tokens,
                        do_sample=True,
                        temperature=0.6,
                        top_p=0.9,
                    )
                for (resource, spoken, fp, target), wav in zip(batch, wavs):
                    arr = np.asarray(wav, dtype='<f4')
                    dur = len(arr) / sr
                    rms = float(np.sqrt(np.mean(arr * arr))) if len(arr) else 0.0
                    # Guardrail: retry up to 3 times if silent, too short (<0.20s), or runaway.
                    attempt = 0
                    while (rms < 0.006 or dur < 0.20 or dur > max_dur) and attempt < 3:
                        attempt += 1
                        stats['retried'] += 1
                        prompt_text = f'{spoken}.' if attempt >= 2 else spoken
                        with torch.inference_mode():
                            rw, sr = base.generate_voice_clone(
                                text=prompt_text,
                                language='English',
                                voice_clone_prompt=[prompt_item],
                                non_streaming_mode=True,
                                max_new_tokens=max_tokens,
                                do_sample=True,
                                temperature=0.75,
                                top_p=0.9,
                            )
                        arr = np.asarray(rw[0], dtype='<f4')
                        dur = len(arr) / sr
                        rms = float(np.sqrt(np.mean(arr * arr))) if len(arr) else 0.0
                    pcm_bytes = arr.tobytes()
                    drain()
                    candidate = staged / target.name
                    pending.add(pool.submit(
                        encode_and_commit_file, ffmpeg, pcm_bytes, sr, candidate, target, resource, fp
                    ))
                done_infer += len(batch)
                if done_infer % (args.batch_size * 5) == 0 or done_infer == total_todo:
                    elapsed = max(0.001, time.perf_counter() - t0)
                    rate = done_infer / elapsed
                    eta_min = (total_todo - done_infer) / rate / 60 if rate > 0 else 0
                    logging.info('[%s] %s/%s (%.1f clips/s, ETA %.1f min, retried=%s)',
                                 acc, done_infer, total_todo, rate, eta_min, stats['retried'])

        drain(wait_all=True)
        if uncommitted:
            cache.commit()

        elapsed = max(0.001, time.perf_counter() - t0)
        logging.info('合成完成：%s，耗时 %.1fs (%.1f clips/s)',
                     ', '.join(f'{k}={v}' for k, v in stats.items()), elapsed,
                     (stats['generated'] / elapsed) if stats['generated'] else 0.0)

        report = {
            'words': len(rows), 'requested_clips': len(jobs), 'model': BASE_MODEL_NAME,
            'device': device, 'batch_size': args.batch_size, 'bitrate': BITRATE,
            'counts': dict(stats), 'ref_hashes': ref_hashes,
        }
        (staged / 'audio-report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        (staged / 'audio-report.json').replace(args.output_dir / 'audio-report.json')

        if not args.skip_mdd:
            resources = {mdd_key(clip['resource']): (args.output_dir / media_name(clip['resource'])).read_bytes()
                         for clip in clips}
            with (staged / MDD_NAME).open('wb') as stream:
                MDictWriter(
                    resources, f'open-learner-dict {release} · Qwen3-TTS 1.7B',
                    'US/UK pronunciation synthesized with Qwen3-TTS-12Hz-1.7B (Apache-2.0).',
                    is_mdd=True,
                ).write(stream)
            manifest = {'format': 1, 'release': release, 'model': BASE_MODEL_NAME, 'refs': ref_hashes, 'clips': clips}
            (staged / MANIFEST_NAME).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            (staged / MDD_NAME).replace(args.output_dir / MDD_NAME)
            (staged / MANIFEST_NAME).replace(args.output_dir / MANIFEST_NAME)
            logging.info('已打包 %s · %s clips (%.1f MB)',
                         args.output_dir / MDD_NAME, len(clips), (args.output_dir / MDD_NAME).stat().st_size / (1024 * 1024))


if __name__ == '__main__':
    main()
