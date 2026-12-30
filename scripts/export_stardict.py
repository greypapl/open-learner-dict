"""Export StarDict (v2.4.2, dictzip .dict.dz + .idx + .syn + .ifo) dictionaries
optimized for KOReader and e-ink readers from a local open-learner-dict release.

Usage:
  python -X utf8 -I scripts/export_stardict.py --release-dir release/1.1.0
"""

from __future__ import annotations

import argparse
import gzip
import json
import struct
import sys
import time
import zipfile
import zlib
from collections import defaultdict
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate_synonym_notes import released_notes

EXAM_ORDER = ('zk', 'gk', 'cet4', 'cet6', 'ky')
EXAM_LABELS = {
    'zk': ('中考', '中考'),
    'gk': ('高考', '高考'),
    'cet4': ('四级', '四級'),
    'cet6': ('六级', '六級'),
    'ky': ('考研', '考研'),
}
LIST_LABELS = {
    'ngsl': ('NGSL', 'NGSL'),
    'nawl': ('NAWL', 'NAWL'),
}
INFL_ORDER = (
    'plural', 'third_person', 'past', 'past_participle',
    'present_participle', 'comparative', 'superlative', 'present', 'archaic',
)
INFL_LABELS = {
    'plural': ('复数', '複數'),
    'third_person': ('三单', '三單'),
    'past': ('过去式', '過去式'),
    'past_participle': ('过去分词', '過去分詞'),
    'present_participle': ('现在分词', '現在分詞'),
    'comparative': ('比较级', '比較級'),
    'superlative': ('最高级', '最高級'),
    'present': ('现在时', '現在時'),
    'archaic': ('古语', '古語'),
}
REGISTER_LABELS = {
    'informal': ('口语', '口語'),
    'formal': ('正式', '正式'),
    'uk': ('英', '英'),
    'us': ('美', '美'),
    'dated': ('旧', '舊'),
    'literary': ('书面', '書面'),
    'slang': ('俚语', '俚語'),
    'offensive-mild': ('冒犯', '冒犯'),
    'offensive-strong': ('忌讳', '忌諱'),
}
DOMAIN_TRAD = {
    '医学': '醫學', '药学': '藥學', '动物': '動物', '地质': '地質',
    '历史': '歷史', '音乐': '音樂', '语言': '語言', '计算机': '計算機',
    '体育': '體育', '数学': '數學', '烹饪': '烹飪', '经济': '經濟',
    '建筑': '建築', '军事': '軍事', '农业': '農業', '电子': '電子',
    '戏剧': '戲劇', '艺术': '藝術', '哲学': '哲學', '摄影': '攝影',
    '航空': '航空', '航海': '航海', '纺织': '紡織', '印刷': '印刷',
    '气象': '氣象', '考古': '考古', '财务': '財務', '商业': '商業',
    '金融': '金融', '贸易': '貿易', '机械': '機械', '电气': '電氣',
    '电信': '電信', '网络': '網路', '影视': '影視', '语法': '語法',
    '语音': '語音', '修辞': '修辭', '韵律': '韻律', '纹章': '紋章',
}


def stardict_sort_key(word: str) -> tuple[bytes, bytes]:
    """Exact StarDict stardict_strcmp ordering: g_ascii_strcasecmp then strcmp."""
    b = word.encode('utf-8')
    return (b.lower(), b)


def iter_jsonl(path: Path):
    if not path.exists():
        return
    with path.open('r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)


def pick_zh(obj: dict, trad: bool, key: str = 'zh', hant_key: str = 'zh_hant') -> str:
    if trad:
        return obj.get(hant_key) or obj.get(key) or ''
    return obj.get(key) or ''


def fmt_register(tags: list[str] | None, trad: bool) -> list[str]:
    out = []
    for t in tags or []:
        if t.startswith('domain:'):
            d = t[7:]
            out.append(DOMAIN_TRAD.get(d, d) if trad else d)
        elif t in REGISTER_LABELS:
            out.append(REGISTER_LABELS[t][1 if trad else 0])
    return out


def render_synonym_groups(word, groups, trad):
    parts = []
    title = '同義詞辨析' if trad else '同义词辨析'
    for group in groups:
        parts.append(f'<div data-syn-group="{escape(group["group_id"])}"><hr/>'
                     f'<b>{title}</b> · {escape(group["pos"])}'
                     f'<div lang="zh-Hans">{escape(group["core_diff_zh"])}</div><ul>')
        for item in group['items']:
            name = escape(item['word'])
            heading = f'<strong><u>{name}</u></strong>' if item['word'] == word else f'<b>{name}</b>'
            parts.append(f'<li>{heading} · {escape(item["collocation"])}'
                         f'<br/><span lang="zh-Hans">{escape(item["register"])} · '
                         f'{escape(item["nuance_zh"])}</span>'
                         f'<br/>{escape(item["example_en"])}'
                         f'<br/><span lang="zh-Hans">{escape(item["example_zh"])}</span></li>')
        parts.append('</ul></div>')
    return ''.join(parts)


def render_core(entry: dict, trad: bool, colloc_map: dict, phrase_map: dict, synonym_groups=()) -> str:
    idx_t = 1 if trad else 0
    parts: list[str] = []

    head = escape(entry['word'])
    syl = entry.get('syllables')
    if syl and syl != entry['word']:
        parts.append(f'<div><b>{head}</b> <small>({escape(syl)})</small></div>')
    else:
        parts.append(f'<div><b>{head}</b></div>')

    # IPA + badges
    meta_bits = []
    if entry.get('ipa_us'):
        meta_bits.append(f'美 /{escape(entry["ipa_us"])}/')
    if entry.get('ipa_uk'):
        meta_bits.append(f'英 /{escape(entry["ipa_uk"])}/')
    if entry.get('level'):
        meta_bits.append(f'[{escape(entry["level"])}]')
    for ex_tag in EXAM_ORDER:
        if ex_tag in (entry.get('exam_tags') or []):
            meta_bits.append(f'[{EXAM_LABELS[ex_tag][idx_t]}]')
    for lt in entry.get('list_tags') or []:
        if lt in LIST_LABELS:
            meta_bits.append(f'[{LIST_LABELS[lt][idx_t]}]')
    if meta_bits:
        parts.append(f'<div><small>{" ".join(meta_bits)}</small></div>')

    # Inflections
    infls = entry.get('inflections') or {}
    infl_bits = []
    for k in INFL_ORDER:
        v = infls.get(k)
        if v:
            val = ', '.join(v) if isinstance(v, list) else str(v)
            infl_bits.append(f'{INFL_LABELS[k][idx_t]} {escape(val)}')
    if infl_bits:
        parts.append(f'<div><small>{" · ".join(infl_bits)}</small></div>')

    # Senses
    senses = entry.get('senses') or []
    for i, s in enumerate(senses, 1):
        prefix = f'{i}. ' if len(senses) > 1 else ''
        pos = f'<i>{escape(s["pos"])}</i> ' if s.get('pos') else ''
        gr = f'<small>[{escape(s["grammar"])}]</small> ' if s.get('grammar') else ''
        regs = fmt_register(s.get('register'), trad)
        reg_str = ('<small>' + ' '.join(f'⟨{escape(r)}⟩' for r in regs) + '</small> ') if regs else ''
        zh = escape(pick_zh(s, trad))
        line = f'<div>{prefix}{pos}{gr}{reg_str}<b>{zh}</b>'
        if s.get('en_short'):
            line += f' <small>— {escape(s["en_short"])}</small>'
        line += '</div>'
        parts.append(line)

        if s.get('patterns'):
            pats = ' / '.join(escape(p) for p in s['patterns'])
            parts.append(f'<div><small>句型: {pats}</small></div>')

        for ex in s.get('examples') or []:
            ex_en = escape(ex.get('en', ''))
            ex_zh = escape(pick_zh(ex, trad))
            if ex_en:
                parts.append(f'<div><small>• {ex_en}<br/>  {ex_zh}</small></div>')

        syns = s.get('synonyms') or []
        ants = s.get('antonyms') or []
        if syns:
            lab = '同義' if trad else '同义'
            parts.append(f'<div><small>{lab}: {escape(", ".join(syns))}</small></div>')
        if ants:
            lab = '反義' if trad else '反义'
            parts.append(f'<div><small>{lab}: {escape(", ".join(ants))}</small></div>')

    # Usage note
    note = entry.get('usage_note')
    if note:
        nt = escape(pick_zh(note, trad))
        if nt:
            lab = '易錯提醒' if trad else '易错提醒'
            parts.append(f'<div><b>{lab}</b>: {nt}</div>')

    # Collocations
    wkey = entry['word'].lower()
    parts.append(render_synonym_groups(entry['word'], synonym_groups, trad))
    collocs = colloc_map.get(wkey) or []
    if collocs:
        lab = '常見搭配' if trad else '常见搭配'
        items = '; '.join(f'<b>{escape(c["en"])}</b> {escape(c["zh"])}' for c in collocs[:6])
        parts.append(f'<div><small><b>{lab}</b>: {items}</small></div>')

    # Related phrases
    rphrases = phrase_map.get(wkey) or []
    if rphrases:
        lab = '關聯片語' if trad else '关联短语'
        items = '; '.join(f'<b>{escape(p["en"])}</b> {escape(p["zh"])}' for p in rphrases[:5])
        parts.append(f'<div><small><b>{lab}</b>: {items}</small></div>')

    return ''.join(parts)


def render_phrase(entry: dict, trad: bool) -> str:
    parts = [f'<div><b>{escape(entry["phrase"])}</b> <small>[{"片語" if trad else "短语"}]</small></div>']
    if entry.get('level'):
        parts.append(f'<div><small>[{escape(entry["level"])}]</small></div>')
    senses = entry.get('senses') or []
    for i, s in enumerate(senses, 1):
        prefix = f'{i}. ' if len(senses) > 1 else ''
        zh = escape(pick_zh(s, trad))
        line = f'<div>{prefix}<b>{zh}</b>'
        if s.get('en_short'):
            line += f' <small>— {escape(s["en_short"])}</small>'
        line += '</div>'
        parts.append(line)
        for ex in s.get('examples') or []:
            ex_en = escape(ex.get('en', ''))
            ex_zh = escape(pick_zh(ex, trad))
            if ex_en:
                parts.append(f'<div><small>• {ex_en}<br/>  {ex_zh}</small></div>')
    return ''.join(parts)


def render_proper(entry: dict, trad: bool) -> str:
    zh = pick_zh(entry, trad)
    if isinstance(zh, list):
        zh = ', '.join(zh)
    cat = entry.get('category') or ''
    tag = f' <small>[{escape(cat)}]</small>' if cat else ''
    return f'<div><b>{escape(entry["word"])}</b> <small>[{"專名" if trad else "专名"}]</small>{tag}</div><div>{escape(zh)}</div>'


def render_gloss(entry: dict, trad: bool) -> str:
    parts = [f'<div><b>{escape(entry["word"])}</b> <small>[{"簡釋" if trad else "简释"}]</small></div>']
    for s in entry.get('senses') or []:
        pos = f'<i>{escape(s["pos"])}</i> ' if s.get('pos') else ''
        zh = pick_zh(s, trad)
        if isinstance(zh, list):
            zh = ', '.join(zh)
        parts.append(f'<div>{pos}{escape(zh)}</div>')
    return ''.join(parts)


def write_dictzip(raw_data: bytes, out_path: Path, chunk_size: int = 58315) -> None:
    """Write RFC 1952 gzip with dictzip RA extra subfield (KOReader / sdcv compatible)."""
    chunks_compressed: list[bytes] = []
    crc = zlib.crc32(raw_data) & 0xFFFFFFFF
    isize = len(raw_data) & 0xFFFFFFFF

    # Note: RFC 1952 extra field length is uint16 (max 65535 bytes -> max ~32760 chunks).
    # With 58315-byte chunks, supports up to ~1.9 GB uncompressed!
    n_chunks = (len(raw_data) + chunk_size - 1) // chunk_size
    if n_chunks > 32700:
        raise ValueError(f'Too many dictzip chunks: {n_chunks}')

    for i in range(0, len(raw_data), chunk_size):
        block = raw_data[i:i + chunk_size]
        co = zlib.compressobj(9, zlib.DEFLATED, -zlib.MAX_WBITS)
        comp = co.compress(block) + co.flush(zlib.Z_FULL_FLUSH)
        chunks_compressed.append(comp)

    # Terminate deflate stream with empty final block
    co_end = zlib.compressobj(9, zlib.DEFLATED, -zlib.MAX_WBITS)
    end_block = co_end.flush(zlib.Z_FINISH)

    # Build RA extra subfield: SI1='R', SI2='A', LEN, VER=1, CHLEN, CHCNT, chunk_lens...
    ra_body = struct.pack('<HHH', 1, chunk_size, len(chunks_compressed))
    ra_body += b''.join(struct.pack('<H', len(c)) for c in chunks_compressed)
    extra = b'RA' + struct.pack('<H', len(ra_body)) + ra_body

    header = struct.pack(
        '<BBBBIBBH',
        0x1F, 0x8B,        # ID1, ID2
        8,                 # CM = deflate
        0x04,              # FLG = FEXTRA
        int(time.time()),  # MTIME
        2,                 # XFL = max compression
        3,                 # OS = Unix
        len(extra),        # XLEN
    ) + extra

    trailer = struct.pack('<II', crc, isize)
    with out_path.open('wb') as f:
        f.write(header)
        for c in chunks_compressed:
            f.write(c)
        f.write(end_block)
        f.write(trailer)


def build_variant(release_dir: Path, out_dir: Path, version: str, trad: bool) -> dict:
    jsonl_dir = release_dir / 'jsonl'
    synonym_groups = released_notes(release_dir)
    suffix = 'hant' if trad else 'hans'
    base_name = f'open-learner-dict-{version}-{suffix}'
    var_dir = out_dir / base_name
    var_dir.mkdir(parents=True, exist_ok=True)

    # Load collocations & phrases maps for cross-linking inside core entries
    colloc_map: dict[str, list[dict]] = defaultdict(list)
    for c in iter_jsonl(jsonl_dir / 'collocations.jsonl'):
        zh = pick_zh(c, trad)
        for hw in c.get('headwords') or []:
            colloc_map[hw.lower()].append({'en': c['collocation'], 'zh': zh})

    phrase_map: dict[str, list[dict]] = defaultdict(list)
    phrase_entries: list[dict] = []
    for p in iter_jsonl(jsonl_dir / 'phrases.jsonl'):
        phrase_entries.append(p)
        s0 = (p.get('senses') or [{}])[0]
        zh0 = pick_zh(s0, trad)
        for hw in p.get('headwords') or []:
            phrase_map[hw.lower()].append({'en': p['phrase'], 'zh': zh0})

    # Collect entries keyed by display word (merge multiple layers under same headword)
    by_word: dict[str, list[str]] = defaultdict(list)
    lower_to_headword: dict[str, str] = {}

    def register(word: str, html: str):
        w = word.strip()
        if not w:
            return
        by_word[w].append(html)
        lw = w.lower()
        if lw not in lower_to_headword:
            lower_to_headword[lw] = w

    for e in iter_jsonl(jsonl_dir / 'core.jsonl'):
        register(e['word'], render_core(e, trad, colloc_map, phrase_map, synonym_groups.get(e['word'], ())))

    for p in phrase_entries:
        register(p['phrase'], render_phrase(p, trad))

    for pr in iter_jsonl(jsonl_dir / 'proper.jsonl'):
        register(pr['word'], render_proper(pr, trad))

    for g in iter_jsonl(jsonl_dir / 'gloss.jsonl'):
        register(g['word'], render_gloss(g, trad))

    # Sort headwords using exact StarDict stardict_strcmp order
    sorted_words = sorted(by_word.keys(), key=stardict_sort_key)
    word_to_idx: dict[str, int] = {w: i for i, w in enumerate(sorted_words)}
    lower_to_idx: dict[str, int] = {}
    for i, w in enumerate(sorted_words):
        lw = w.lower()
        if lw not in lower_to_idx:
            lower_to_idx[lw] = i

    # Build .dict raw bytes and .idx bytes
    dict_chunks: list[bytes] = []
    idx_chunks: list[bytes] = []
    offset = 0
    for w in sorted_words:
        body = '<hr/>'.join(by_word[w]).encode('utf-8')
        dict_chunks.append(body)
        idx_chunks.append(w.encode('utf-8') + b'\x00' + struct.pack('>II', offset, len(body)))
        offset += len(body)

    raw_dict = b''.join(dict_chunks)
    raw_idx = b''.join(idx_chunks)

    # Build .syn (inflections + phrase forms + lookup aliases)
    syn_pairs: list[tuple[str, int]] = []
    seen_syn: set[tuple[str, int]] = set()

    def add_syn(form: str, target_word: str):
        f = form.strip()
        if not f:
            return
        t_idx = word_to_idx.get(target_word)
        if t_idx is None:
            t_idx = lower_to_idx.get(target_word.lower())
        if t_idx is None:
            return
        # Skip if identical to target headword itself
        if f == sorted_words[t_idx]:
            return
        pair = (f, t_idx)
        if pair not in seen_syn:
            seen_syn.add(pair)
            syn_pairs.append(pair)

    for inf in iter_jsonl(jsonl_dir / 'inflections.jsonl'):
        form = inf.get('form', '')
        for item in inf.get('lemmas') or []:
            tw = item.get('lemma') if isinstance(item, dict) else str(item)
            if tw:
                add_syn(form, tw)

    for al in iter_jsonl(jsonl_dir / 'lookup_aliases.jsonl'):
        alias = al.get('alias') or al.get('key') or ''
        target = al.get('target') or al.get('word') or ''
        if alias and target:
            add_syn(alias, target)

    # Also add lowercase alias if headword has uppercase (helps strict-case readers)
    for i, w in enumerate(sorted_words):
        lw = w.lower()
        if lw != w and lw not in word_to_idx:
            pair = (lw, i)
            if pair not in seen_syn:
                seen_syn.add(pair)
                syn_pairs.append(pair)

    syn_pairs.sort(key=lambda pair: (stardict_sort_key(pair[0]), pair[1]))
    raw_syn = b''.join(
        form.encode('utf-8') + b'\x00' + struct.pack('>I', idx)
        for form, idx in syn_pairs
    )

    # Write files
    dz_path = var_dir / f'{base_name}.dict.dz'
    idx_path = var_dir / f'{base_name}.idx'
    syn_path = var_dir / f'{base_name}.syn'
    ifo_path = var_dir / f'{base_name}.ifo'

    write_dictzip(raw_dict, dz_path)
    idx_path.write_bytes(raw_idx)
    syn_path.write_bytes(raw_syn)

    book_label = '繁體' if trad else '简体'
    ifo_text = (
        "StarDict's dict ifo file\n"
        "version=2.4.2\n"
        f"wordcount={len(sorted_words)}\n"
        f"synwordcount={len(syn_pairs)}\n"
        f"idxfilesize={len(raw_idx)}\n"
        f"bookname=open-learner-dict {version} ({book_label})\n"
        "sametypesequence=h\n"
        "author=open-learner-dict contributors\n"
        "website=https://github.com/greypapl/open-learner-dict\n"
        f"description=Open-source structured English-Chinese learner dictionary ({book_label}), optimized for KOReader & e-ink (CC BY-SA 4.0).\n"
    )
    ifo_path.write_text(ifo_text, encoding='utf-8', newline='\n')

    # Self-verify: decompress .dict.dz via stdlib gzip and probe key words + synonyms
    with gzip.open(dz_path, 'rb') as gf:
        decompressed = gf.read()
    assert decompressed == raw_dict, 'dictzip round-trip mismatch!'
    for word, groups in synonym_groups.items():
        html = ''.join(by_word[word])
        for group in groups:
            marker = f'data-syn-group="{group["group_id"]}"'
            if html.count(marker) != 1:
                raise ValueError(f'StarDict: {word!r} 缺少辨析卡或重复渲染 {marker}')

    # Verify sample lookups
    probe_words = ['deadline', 'abandon', 'go', 'of all', 'give up', 'BBQ']
    for pw in probe_words:
        assert pw in word_to_idx, f'Missing probe headword: {pw}'
    syn_dict = {f: idx for f, idx in syn_pairs}
    for sp, expected in [('went', 'go'), ('children', 'child'), ('better', 'good')]:
        assert sp in syn_dict, f'Missing synonym: {sp}'
        assert sorted_words[syn_dict[sp]].lower() == expected, f'Bad syn target for {sp}'

    return {
        'variant': suffix,
        'dir': str(var_dir),
        'wordcount': len(sorted_words),
        'synwordcount': len(syn_pairs),
        'idx_bytes': len(raw_idx),
        'dict_raw_mb': round(len(raw_dict) / 1048576, 2),
        'dict_dz_mb': round(dz_path.stat().st_size / 1048576, 2),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--release-dir', required=True, help='e.g. release/1.1.0')
    ap.add_argument('--version', help='Override the version printed in the dictionary metadata')
    ap.add_argument('--zip-out', default='', help='Optional path to write combined zip')
    args = ap.parse_args()

    release_dir = Path(args.release_dir)
    version = args.version or json.loads((release_dir / 'MANIFEST.json').read_text(encoding='utf-8'))['version']
    out_dir = release_dir / 'exports' / 'stardict'
    out_dir.mkdir(parents=True, exist_ok=True)

    results = []
    for trad in (False, True):
        res = build_variant(release_dir, out_dir, version, trad)
        results.append(res)
        print(json.dumps(res, ensure_ascii=False))

    if args.zip_out:
        zip_path = Path(args.zip_out)
        zip_path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for p in sorted(out_dir.rglob('*')):
                if p.is_file():
                    zf.write(p, p.relative_to(out_dir))
        print(f'ZIP OK: {zip_path} ({zip_path.stat().st_size / 1048576:.2f} MB)')


if __name__ == '__main__':
    main()
