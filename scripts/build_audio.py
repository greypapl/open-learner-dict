"""Synthesize release IPA with Kokoro-82M and build an optional MDX/Anki audio pack."""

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
from collections import Counter, defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unicodedata import normalize

# Python's -I deliberately excludes the script directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from audio_manifest import ACCENTS, MANIFEST_NAME, MDD_NAME, mdd_key, media_name


MODEL = 'hexgrad/Kokoro-82M'
WEIGHTS = 'kokoro-v1_0.pth'
VOICES = {'us': 'af_heart', 'uk': 'bf_emma'}
SMOKE_WORDS = ('record', 'lead', 'bow', 'suggest', 'software')
LEVELS = ('A1', 'A2', 'B1', 'B2', 'C1', 'C2')
SAMPLE_RATE = 24000
TRIM = 'silenceremove=start_periods=1:start_duration=0.01:start_threshold=-50dB:start_silence=0.025'
TRIM_BOTH = f'{TRIM},areverse,{TRIM},areverse'
NORMALIZE = 'loudnorm=I=-16:TP=-1.5:LRA=7'
PEAK_LIMITER = 'alimiter=limit=0.84:attack=5:release=40:level=false:latency=true'
MIN_DURATION = 0.4
TARGET_LUFS = -16
COMMON_IPA = {
    'aɪ': 'I', 'aʊ': 'W', 'eɪ': 'A', 'ɔɪ': 'Y', 'oʊ': 'O', 'əʊ': 'Q',
    'tʃ': 'ʧ', 'dʒ': 'ʤ', 'ɝ': 'ɜɹ', 'ɚ': 'əɹ', 'r': 'ɹ', 'ɾ': 'T', 'g': 'ɡ',
}


def select_entries(path, limit, cefr_max):
    cefr = set(LEVELS[:LEVELS.index(cefr_max) + 1])
    with path.open(encoding='utf-8') as source:
        rows = [row for row in map(json.loads, source)
                if (row['rank'] <= 20000 or row['level'] in cefr or row.get('exam_tags') or row.get('list_tags')
                    or any(s.get('ipa_us') or s.get('ipa_uk') for s in row['senses']))]
    if limit is None:
        return rows
    named = {row['word'].casefold(): row for row in rows if row['word'].casefold() in SMOKE_WORDS}
    preferred = [named[word] for word in SMOKE_WORDS if word in named]
    return (preferred + [row for row in rows if row['word'].casefold() not in named])[:limit]


def pronunciation_jobs(rows, accents):
    for row in rows:
        word = row['word']
        # Escape non-portable characters (and literal %, _, or ~) injectively.
        stem = ''.join(c if re.fullmatch('[a-z0-9.-]', c) else
                       ''.join(f'%{octet:02x}' for octet in c.encode('utf-8'))
                       for c in word.lower())
        for accent in accents:
            field = 'ipa_' + accent
            head = row.get(field)
            groups = defaultdict(list)
            for sense in row['senses']:
                if sense.get(field):
                    groups[sense[field]].append(sense['sense_id'])
            if not groups or any(not s.get(field) for s in row['senses']):
                yield accent, f'{accent}/{stem}.mp3', [row['id']], head, word
            for ipa, sense_ids in groups.items():
                index = sense_ids[0].rsplit('.', 1)[-1]
                yield accent, f'{accent}/{stem}__{index}.mp3', sense_ids, ipa, word


def map_ipa(ipa, accent, vocab, mappings):
    # Kokoro's English phones follow Misaki's conventions. Match multigraphs first.
    table = COMMON_IPA | ({'e': 'ɛ'} if accent == 'uk' else {'ː': ''})
    pattern = '|'.join(re.escape(key) for key in sorted(table, key=lambda key: -len(key)))
    cleaned = ' '.join(normalize('NFC', ipa.strip().strip('/[]')).split())

    def replace(match):
        key = match[0]
        value = table[key]
        mappings[f'{accent} {key} → {value or "∅"}'] += 1
        return value

    phonemes = re.sub(pattern, replace, cleaned)
    unknown = set(phonemes).difference(vocab)
    return phonemes, unknown


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def ffmpeg_run(ffmpeg, inputs, filter_chain, *output, data=None):
    # Keep ffmpeg's filter and encoder thread pools small for single-word clips.
    command = [ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'info', '-filter_threads', '1',
               *inputs,
               '-af', filter_chain, *output]
    result = subprocess.run(command, input=data, capture_output=True)
    log = result.stderr.decode('utf-8', errors='replace')
    if result.returncode:
        raise RuntimeError(log.strip())
    return log


def encode_mp3(ffmpeg, pcm_bytes, target):
    inputs = ['-f', 'f32le', '-ar', str(SAMPLE_RATE), '-ac', '1', '-i', 'pipe:0']
    # A 400 ms window is required for integrated loudness, including very short words.
    filters = f'{TRIM_BOTH},apad=whole_dur={MIN_DURATION}'
    meter = f'{NORMALIZE}:print_format=json'
    log = ffmpeg_run(ffmpeg, inputs, f'{filters},{meter}', '-f', 'null', '-', data=pcm_bytes)
    stats = json.loads(log[log.rfind('{'):log.rfind('}') + 1])
    loudness = float(stats['input_i'])
    if not math.isfinite(loudness):
        raise ValueError(f'{target.name}: FFmpeg 未测得有效响度')
    gain = TARGET_LUFS - loudness

    def encode(adjustment):
        ffmpeg_run(ffmpeg, inputs, f'{filters},volume={adjustment:.3f}dB,{PEAK_LIMITER}',
                   '-ar', str(SAMPLE_RATE), '-ac', '1', '-c:a', 'libmp3lame', '-b:a', '40k',
                   '-f', 'mp3', '-y', str(target), data=pcm_bytes)

    encode(gain)
    # Limiting a sharp peak can reduce loudness. Compensate within the peak cap.
    if float(stats['input_tp']) + gain > -1.5:
        log = ffmpeg_run(ffmpeg, ['-i', str(target)], meter, '-f', 'null', '-')
        measured = float(json.loads(log[log.rfind('{'):log.rfind('}') + 1])['input_i'])
        if math.isfinite(measured) and measured < TARGET_LUFS - 1:
            encode(gain + min(8, 1.5 * (TARGET_LUFS - measured)))
    if not target.is_file() or target.stat().st_size == 0:
        raise ValueError(f'{target.name}: FFmpeg 没有输出 MP3')


def encode_and_commit_file(ffmpeg, pcm_bytes, candidate, target, resource, fingerprint):
    encode_mp3(ffmpeg, pcm_bytes, candidate)
    checksum = sha256(candidate)
    candidate.replace(target)
    return resource, fingerprint, checksum


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release-dir', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, help='Default: <release-dir>/exports/audio')
    parser.add_argument('--accent', choices=('both', *ACCENTS), default='both')
    parser.add_argument('--limit', type=int, help='Smoke test, prioritizing record, lead, bow, suggest and software')
    parser.add_argument('--cefr-max', choices=LEVELS, default='C1')
    parser.add_argument('--device', choices=('auto', 'cpu', 'cuda'), default='auto')
    parser.add_argument('--ffmpeg', default='ffmpeg')
    parser.add_argument('--encode-workers', type=int, default=min(16, os.cpu_count() or 4),
                        help='Parallel FFmpeg worker threads while GPU synthesizes')
    parser.add_argument('--model-dir', type=Path, help='Use local Kokoro config, weights, and voices/ without network access')
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error('--limit 必须为正整数')
    if args.encode_workers < 1:
        parser.error('--encode-workers 必须为正整数')
    ffmpeg = shutil.which(args.ffmpeg)
    if not ffmpeg:
        parser.error(f'找不到 FFmpeg：{args.ffmpeg}')
    logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
    try:
        import torch
        from huggingface_hub import hf_hub_download
        from kokoro import KModel
        from mdict_utils.base.writemdict import MDictWriter
    except ImportError as error:
        parser.error(f'需要 PyTorch、kokoro==0.9.4 和 mdict-utils==1.3.14：{error}')
    device = ('cuda' if torch.cuda.is_available() else 'cpu') if args.device == 'auto' else args.device
    if device == 'cuda' and not torch.cuda.is_available():
        parser.error('CUDA 不可用，请检查驱动及 PyTorch CUDA 构建')
    if device == 'cpu':
        torch.set_num_threads(min(4, torch.get_num_threads()))
    accents = ACCENTS if args.accent == 'both' else (args.accent,)
    requested = ['config.json', WEIGHTS, *(f'voices/{VOICES[a]}.pt' for a in accents)]
    assets = {name: (args.model_dir / name if args.model_dir else Path(hf_hub_download(MODEL, name)))
              for name in requested}
    identity = {name: sha256(path) for name, path in assets.items()}
    model = KModel(repo_id=MODEL, config=str(assets['config.json']), model=str(assets[WEIGHTS])).to(device).eval()
    voices = {a: torch.load(assets[f'voices/{VOICES[a]}.pt'], map_location='cpu', weights_only=True).to(device)
              for a in accents}
    release = json.loads((args.release_dir / 'MANIFEST.json').read_text(encoding='utf-8'))['version']
    rows = select_entries(args.release_dir / 'jsonl/core.jsonl', args.limit, args.cefr_max)
    output = args.output_dir or args.release_dir / 'exports/audio'
    output.mkdir(parents=True, exist_ok=True)
    jobs = list(pronunciation_jobs(rows, accents))
    if len({job[1] for job in jobs}) != len(jobs):
        parser.error('音频资源键冲突')

    clips = []
    stats, mappings, unknown = Counter(), Counter(), Counter()
    unsupported = []
    logging.info('%s 个词头，%s 个发音片段，device=%s，encode_workers=%s',
                 len(rows), len(jobs), device, args.encode_workers)
    with (closing(sqlite3.connect(output / 'audio-cache.sqlite')) as cache,
          TemporaryDirectory(dir=output) as temp,
          ThreadPoolExecutor(max_workers=args.encode_workers) as pool):
        cache.execute('CREATE TABLE IF NOT EXISTS clips (resource TEXT PRIMARY KEY, fingerprint TEXT, sha256 TEXT)')
        staged = Path(temp)
        pending = set()
        max_pending = max(4, args.encode_workers * 3)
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

        for count, (accent, resource, ids, ipa, word) in enumerate(jobs, 1):
            phonemes, symbols = map_ipa(ipa or '', accent, model.vocab, mappings)
            if not phonemes or symbols:
                stats['unmapped' if symbols else 'missing_ipa'] += 1
                unknown.update(symbols)
                unsupported.append({'word': word, 'accent': accent, 'ipa': ipa, 'symbols': sorted(symbols)})
                continue
            fingerprint = json.dumps([phonemes, identity['config.json'], identity[WEIGHTS],
                                      identity[f'voices/{VOICES[accent]}.pt'], SAMPLE_RATE, TRIM_BOTH,
                                      NORMALIZE, PEAK_LIMITER, MIN_DURATION, TARGET_LUFS, '40k', 2], ensure_ascii=False)
            target = output / media_name(resource)
            existing = cache.execute('SELECT fingerprint, sha256 FROM clips WHERE resource=?',
                                     (resource,)).fetchone()
            if existing and existing[0] == fingerprint and target.is_file() and sha256(target) == existing[1]:
                stats['reused'] += 1
            else:
                drain()
                with torch.inference_mode():
                    ref_s = voices[accent][min(len(phonemes) - 1, len(voices[accent]) - 1)]
                    waveform = model(phonemes, ref_s)
                pcm_bytes = waveform.detach().cpu().contiguous().numpy().astype('<f4', copy=False).tobytes()
                candidate = staged / target.name
                pending.add(pool.submit(encode_and_commit_file, ffmpeg, pcm_bytes, candidate, target, resource, fingerprint))
            clips.append({'accent': accent, 'resource': resource, 'ids': ids, 'ipa': ipa, 'phonemes': phonemes})
            if count % 1000 == 0:
                logging.info('%s/%s', count, len(jobs))
        drain(wait_all=True)
        if uncommitted:
            cache.commit()
        report = {'words': len(rows), 'requested_clips': len(jobs), 'device': device,
                  'counts': dict(stats), 'mappings': dict(mappings), 'unmapped_symbols': dict(unknown),
                  'skipped': unsupported}
        (staged / 'audio-report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        (staged / 'audio-report.json').replace(output / 'audio-report.json')
        logging.info('%s', ', '.join(f'{key}={value}' for key, value in stats.items()))
        if not clips:
            parser.error('没有可用的发音音频，请查看 audio-report.json')
        resources = {mdd_key(clip['resource']): (output / media_name(clip['resource'])).read_bytes()
                     for clip in clips}
        with (staged / MDD_NAME).open('wb') as stream:
            MDictWriter(resources, f'open-learner-dict {release} · Kokoro-82M',
                        'US/UK pronunciation from dictionary IPA. Kokoro-82M (Apache-2.0).',
                        is_mdd=True).write(stream)
        manifest = {'format': 1, 'release': release, 'model': MODEL, 'assets': identity, 'clips': clips}
        (staged / MANIFEST_NAME).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        (staged / MDD_NAME).replace(output / MDD_NAME)
        (staged / MANIFEST_NAME).replace(output / MANIFEST_NAME)
    logging.info('%s · %s clips', output / MDD_NAME, len(clips))


if __name__ == '__main__':
    main()
