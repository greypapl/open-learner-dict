"""High-throughput batched Qwen3-TTS 1.7B (Apache-2.0) audio builder for
open-learner-dict examples and collocations (outputs open-learner-dict.1.mdd).
"""

import argparse
import ctypes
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
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audio_manifest import mdd_key, media_name

MODEL_ROOT_DEFAULT = Path(os.environ.get('QWEN3_TTS_MODEL_ROOT', './models/tts'))
BASE_MODEL_NAME = 'Qwen3-TTS-12Hz-1.7B-Base'
DESIGN_MODEL_NAME = 'Qwen3-TTS-12Hz-1.7B-VoiceDesign'
MDD_NAME = 'open-learner-dict.1.mdd'
MANIFEST_NAME = 'examples-audio-manifest.json'
SAMPLE_RATE = 24000
TRIM = 'silenceremove=start_periods=1:start_duration=0.01:start_threshold=-45dB:start_silence=0.03'
TRIM_END = 'silenceremove=start_periods=1:start_duration=0.01:start_threshold=-45dB:start_silence=0.08'
TRIM_BOTH = f'{TRIM},areverse,{TRIM_END},areverse'
NORMALIZE = 'loudnorm=I=-16:TP=-1.5:LRA=7'
PEAK_LIMITER = 'alimiter=limit=0.84:attack=5:release=40:level=false:latency=true'
MIN_DURATION = 0.55
TARGET_LUFS = -16.0
BITRATE = '64k'

REF_US = {
    'text': 'Welcome to the English dictionary. Every word is pronounced clearly, calmly, and accurately.',
    'instruct': (
        'A clear, articulate female American English dictionary narrator in her 30s, '
        'warm studio microphone quality, standard General American accent, '
        'crisp enunciation, calm and steady pace.'
    ),
}


def set_proc_name(name: str):
    try:
        libc = ctypes.CDLL('libc.so.6')
        libc.prctl(15, name.encode('utf-8')[:15], 0, 0, 0)  # PR_SET_NAME = 15
    except Exception:
        pass


def text_hash(text: str) -> str:
    return hashlib.sha1(text.strip().encode('utf-8')).hexdigest()[:12]


def expand_spoken(text: str) -> str:
    """Expand learner-dictionary placeholders (sb/sth) for natural TTS reading without changing resource keys."""
    s = re.sub(r"\bsb's\b", "somebody's", text, flags=re.IGNORECASE)
    s = re.sub(r"\bsb\b", "somebody", s, flags=re.IGNORECASE)
    s = re.sub(r"\bsth\b", "something", s, flags=re.IGNORECASE)
    return s


def collect_jobs(release_dir: Path, include_examples: bool = True, include_collocs: bool = True):
    """Collect deduplicated (resource, kind, spoken) tuples."""
    seen: dict[str, tuple[str, str, str]] = {}

    if include_collocs:
        cpath = release_dir / 'jsonl/collocations.jsonl'
        if cpath.is_file():
            with cpath.open(encoding='utf-8') as f:
                for line in f:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    spoken = (row.get('collocation') or '').strip()
                    if not spoken:
                        continue
                    res = f'col/{text_hash(spoken)}.mp3'
                    if res not in seen:
                        seen[res] = (res, 'collocation', spoken)

    if include_examples:
        for fname in ('core.jsonl', 'phrases.jsonl'):
            fpath = release_dir / 'jsonl' / fname
            if not fpath.is_file():
                continue
            with fpath.open(encoding='utf-8') as f:
                for line in f:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    for sense in row.get('senses') or []:
                        for ex in sense.get('examples') or []:
                            spoken = (ex.get('en') or '').strip()
                            if not spoken:
                                continue
                            res = f'ex/{text_hash(spoken)}.mp3'
                            if res not in seen:
                                seen[res] = (res, 'example', spoken)

    return list(seen.values())


def sha256(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def ffmpeg_run(ffmpeg, inputs, filter_chain, *output, data=None):
    command = [
        ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'info', '-filter_threads', '1',
        *inputs, '-af', filter_chain, *output,
    ]
    result = subprocess.run(command, input=data, capture_output=True)
    log = result.stderr.decode('utf-8', errors='replace')
    if result.returncode:
        raise RuntimeError(log.strip())
    return log


def encode_mp3(ffmpeg, pcm_bytes, sr, target: Path):
    inputs = ['-f', 'f32le', '-ar', str(sr), '-ac', '1', '-i', 'pipe:0']
    filters = f'{TRIM_BOTH},apad=whole_dur={MIN_DURATION}'
    meter = f'{NORMALIZE}:print_format=json'
    log = ffmpeg_run(ffmpeg, inputs, f'{filters},{meter}', '-f', 'null', '-', data=pcm_bytes)
    stats = json.loads(log[log.rfind('{'):log.rfind('}') + 1])
    loudness = float(stats['input_i'])
    if not math.isfinite(loudness):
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


def encode_and_commit_file(ffmpeg, pcm_bytes, sr, candidate: Path, target: Path, resource: str, fp: str):
    encode_mp3(ffmpeg, pcm_bytes, sr, candidate)
    checksum = sha256(candidate)
    candidate.replace(target)
    return resource, fp, checksum


def ensure_ref_us(ref_dir: Path, model_root: Path, device: str):
    import soundfile as sf
    import torch
    from qwen_tts import Qwen3TTSModel

    ref_dir.mkdir(parents=True, exist_ok=True)
    wav_path = ref_dir / 'ref_us.wav'
    txt_path = ref_dir / 'ref_us.txt'
    if not wav_path.is_file():
        logging.info('生成锁定 US 参考音色：%s', wav_path)
        design = Qwen3TTSModel.from_pretrained(
            str(model_root / DESIGN_MODEL_NAME),
            device_map=device, dtype=torch.bfloat16, attn_implementation='sdpa',
        )
        torch.manual_seed(2026)
        wavs, sr = design.generate_voice_design(
            text=REF_US['text'], language='English', instruct=REF_US['instruct'],
        )
        sf.write(str(wav_path), wavs[0], sr)
        txt_path.write_text(REF_US['text'], encoding='utf-8')
        del design
        torch.cuda.empty_cache()
        return wav_path, REF_US['text']
    if not txt_path.is_file():
        raise FileNotFoundError(f'复用已有参考音频 {wav_path} 时缺少对应的 {txt_path}，拒绝继续以防参考文本错配')
    ref_text = txt_path.read_text(encoding='utf-8').strip()
    if not ref_text:
        raise ValueError(f'{txt_path} 为空')
    logging.info('复用已有 US 参考音色：%s (ref_text=%r)', wav_path, ref_text)
    return wav_path, ref_text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release-dir', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--model-root', type=Path, default=MODEL_ROOT_DEFAULT)
    parser.add_argument('--ref-dir', type=Path, required=True)
    parser.add_argument('--batch-size', type=int, default=40)
    parser.add_argument('--encode-workers', type=int, default=min(24, os.cpu_count() or 8))
    parser.add_argument('--ffmpeg', default='ffmpeg')
    parser.add_argument('--proc-name', default='test')
    parser.add_argument('--skip-mdd', action='store_true')
    args = parser.parse_args()

    set_proc_name(args.proc_name)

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

    wav_path, ref_text = ensure_ref_us(args.ref_dir, args.model_root, device)
    ref_hash = sha256(wav_path)

    logging.info('加载 Qwen3-TTS-12Hz-1.7B-Base (bf16, sdpa) on %s...', torch.cuda.get_device_name(0))
    base = Qwen3TTSModel.from_pretrained(
        str(args.model_root / BASE_MODEL_NAME),
        device_map=device, dtype=torch.bfloat16, attn_implementation='sdpa',
    )
    prompt_item = base.create_voice_clone_prompt(ref_audio=str(wav_path), ref_text=ref_text)[0]

    release = json.loads((args.release_dir / 'MANIFEST.json').read_text(encoding='utf-8'))['version']
    args.output_dir.mkdir(parents=True, exist_ok=True)
    jobs = collect_jobs(args.release_dir)

    stats = Counter()
    clips = []
    todo = []

    with (closing(sqlite3.connect(args.output_dir / 'audio-cache.sqlite')) as cache,
          TemporaryDirectory(dir=args.output_dir) as temp,
          ThreadPoolExecutor(max_workers=args.encode_workers) as pool):
        cache.execute('CREATE TABLE IF NOT EXISTS clips (resource TEXT PRIMARY KEY, fingerprint TEXT, sha256 TEXT)')
        staged = Path(temp)

        for resource, kind, spoken in jobs:
            tts_text = expand_spoken(spoken) if kind == 'collocation' else spoken
            fp = json.dumps([
                'qwen3-tts-1.7b-base-ex-v2', tts_text, 'us', ref_hash, ref_text,
                SAMPLE_RATE, TRIM_BOTH, NORMALIZE, PEAK_LIMITER, MIN_DURATION, TARGET_LUFS, BITRATE,
            ], ensure_ascii=False)
            target = args.output_dir / media_name(resource)
            existing = cache.execute('SELECT fingerprint, sha256 FROM clips WHERE resource=?', (resource,)).fetchone()
            if existing and existing[0] == fp and target.is_file() and sha256(target) == existing[1]:
                stats['reused'] += 1
            else:
                todo.append((resource, kind, tts_text, fp, target))
            clips.append({'resource': resource, 'kind': kind, 'spoken': spoken})

        total_todo = len(todo)
        n_ex = sum(1 for _, k, _ in jobs if k == 'example')
        n_col = sum(1 for _, k, _ in jobs if k == 'collocation')
        logging.info('共 %s 条（例句 %s + 搭配 %s；reused=%s, todo=%s, batch_size=%s, workers=%s）',
                     len(jobs), n_ex, n_col, stats['reused'], total_todo, args.batch_size, args.encode_workers)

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

        # Sort by text length for minimal padding waste
        todo.sort(key=lambda x: (len(x[2]), x[2]))
        t0 = time.perf_counter()
        done_infer = 0
        idx = 0

        def measure_active(arr, sr):
            if len(arr) == 0:
                return 0.0, 0.0, arr
            nz = np.flatnonzero(np.abs(arr) > 0.01)
            if len(nz) == 0:
                return 0.0, 0.0, arr
            s_i = max(0, int(nz[0]) - int(0.05 * sr))
            e_i = min(len(arr), int(nz[-1]) + int(0.10 * sr))
            trimmed = arr[s_i:e_i]
            active_dur = (int(nz[-1]) - int(nz[0])) / sr
            rms = float(np.sqrt(np.mean(trimmed * trimmed))) if len(trimmed) else 0.0
            return active_dur, rms, trimmed

        while idx < total_todo:
            # Dynamic batch size: 48 for short/medium sentences, 28 for long sentences (>70 chars)
            cur_len = len(todo[idx][2])
            cur_bs = args.batch_size if cur_len <= 70 else min(args.batch_size, 28)
            batch = todo[idx:idx + cur_bs]
            idx += len(batch)
            texts = [x[2] for x in batch]
            max_len = max(len(t) for t in texts)
            max_tokens = min(180, max(40, int(max_len * 1.35) + 28))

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

            for (resource, kind, spoken, fp, target), wav in zip(batch, wavs):
                arr = np.asarray(wav, dtype='<f4')
                dur, rms, trimmed = measure_active(arr, sr)
                max_dur = max(8.0, min(20.0, len(spoken) * 0.16 + 4.0))
                attempt = 0
                while (rms < 0.004 or dur < 0.20 or dur > max_dur) and attempt < 2:
                    attempt += 1
                    stats['retried'] += 1
                    prompt_text = spoken if spoken.endswith(('.', '!', '?')) else f'{spoken}.'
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
                    dur, rms, trimmed = measure_active(arr, sr)
                pcm_bytes = trimmed.tobytes()
                drain()
                candidate = staged / target.name
                pending.add(pool.submit(
                    encode_and_commit_file, ffmpeg, pcm_bytes, sr, candidate, target, resource, fp
                ))

            done_infer += len(batch)
            if done_infer % 240 < len(batch) or done_infer == total_todo:
                elapsed = max(0.001, time.perf_counter() - t0)
                rate = done_infer / elapsed
                eta_min = (total_todo - done_infer) / rate / 60 if rate > 0 else 0
                logging.info('[us-ex] %s/%s (%.1f clips/s, ETA %.1f min, retried=%s, bs=%s)',
                             done_infer, total_todo, rate, eta_min, stats['retried'], cur_bs)

        drain(wait_all=True)
        if uncommitted:
            cache.commit()

        elapsed = max(0.001, time.perf_counter() - t0)
        logging.info('合成完成：%s，耗时 %.1fs (%.1f clips/s)',
                     ', '.join(f'{k}={v}' for k, v in stats.items()), elapsed,
                     (stats['generated'] / elapsed) if stats['generated'] else 0.0)

        report = {
            'release': release, 'requested_clips': len(jobs), 'examples': n_ex, 'collocations': n_col,
            'model': BASE_MODEL_NAME, 'batch_size': args.batch_size, 'bitrate': BITRATE,
            'counts': dict(stats), 'ref_hash': ref_hash,
        }
        (staged / 'examples-audio-report.json').write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8'
        )
        (staged / 'examples-audio-report.json').replace(args.output_dir / 'examples-audio-report.json')

        if not args.skip_mdd:
            resources = {
                mdd_key(clip['resource']): (args.output_dir / media_name(clip['resource'])).read_bytes()
                for clip in clips
            }
            with (staged / MDD_NAME).open('wb') as stream:
                MDictWriter(
                    resources, f'open-learner-dict {release} · Examples & Collocations Audio',
                    'US English example and collocation audio synthesized with Qwen3-TTS-12Hz-1.7B (Apache-2.0).',
                    is_mdd=True,
                ).write(stream)
            manifest = {
                'format': 1, 'release': release, 'model': BASE_MODEL_NAME,
                'ref_us': ref_hash, 'clips': clips,
            }
            (staged / MANIFEST_NAME).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            (staged / MDD_NAME).replace(args.output_dir / MDD_NAME)
            (staged / MANIFEST_NAME).replace(args.output_dir / MANIFEST_NAME)
            logging.info('已打包 %s · %s clips (%.1f MB)',
                         args.output_dir / MDD_NAME, len(clips), (args.output_dir / MDD_NAME).stat().st_size / (1024 * 1024))


if __name__ == '__main__':
    main()
