"""Evaluate context-labelled lookup cases against a release SQLite database."""

import argparse
import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from itertools import groupby, zip_longest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
LAYERS = {'core', 'gloss', 'inflection', 'phrase', 'proper', 'collocation'}
EXAMPLE_COLUMNS = {'example': 'en', 'example_zh': 'zh', 'example_zh_hant': 'zh_hant'}
CHECKS = {'zh', 'zh_hant', 'ipa_us', 'ipa_uk', 'pattern', 'grammar_tag', *EXAMPLE_COLUMNS}
ENTRY_CHECKS = {'usage_tip', 'synonym_note'}
MDX_TARGET = re.compile(rb'<(?:section|li) data-layer="([a-z]+)" data-id="([^"]+)"')
MDX_SYNONYM_GROUP = re.compile(rb'<aside class="od-syn-card" data-syn-group="(syn_[0-9]{4})">')


def load_cases(paths):
    seen = set()
    for path in paths:
        with path.open(encoding='utf-8') as stream:
            for number, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                case = json.loads(line)
                if 'hits' in case:
                    hits = case['hits']
                    valid_target = (not {'layer', 'entry_id', 'sense_id', 'check', 'entry_check'} & case.keys()
                                    and isinstance(hits, list)
                                    and all(isinstance(hit, list) and len(hit) == 2
                                            and hit[0] in LAYERS and isinstance(hit[1], str) and hit[1].strip()
                                            for hit in hits)
                                    and len({tuple(hit) for hit in hits}) == len(hits))
                else:
                    valid_target = (case['layer'] in LAYERS and case['entry_id'].strip()
                                    and not set(case.get('check', {})) - CHECKS
                                    and all(isinstance(value, str) and value.strip()
                                            for value in case.get('check', {}).values())
                                    and (not case.get('check') or case.get('sense_id')))
                    if 'entry_check' in case:
                        entry_checks = case['entry_check']
                        valid_target = (valid_target and case['layer'] == 'core'
                                        and isinstance(entry_checks, dict) and entry_checks
                                        and entry_checks.keys() <= ENTRY_CHECKS
                                        and all(isinstance(check, dict) and check
                                                and check.keys() <= {'zh', 'zh_hant'}
                                                and all(isinstance(value, str) and value.strip()
                                                        for value in check.values())
                                                for check in entry_checks.values()))
                if (case['id'] in seen or not valid_target
                        or any(not case[key].strip() for key in ('id', 'group', 'query', 'context'))):
                    raise ValueError(f'{path}:{number} 无效或重复的评测用例')
                seen.add(case['id'])
                yield case


def evaluate(db, case, tables, sense_columns):
    query = ' '.join(case['query'].lower().split())
    hits = {(layer, entry_id) for layer, entry_id in db.execute('SELECT layer, id FROM lookup WHERE key=?', (query,))}
    if 'hits' in case:
        expected = {tuple(hit) for hit in case['hits']}
        if hits == expected:
            return 'pass'
        if not hits:
            return 'no_result'
        if hits - expected:
            return 'unexpected_hit'
        return 'missing_hit'
    if not hits:
        return 'no_result'
    if (case['layer'], case['entry_id']) not in hits:
        return 'wrong_entry'
    for kind, expected in case.get('entry_check', {}).items():
        note = None
        if 'usage_notes' in tables:
            note = db.execute(
                'SELECT zh, zh_hant FROM usage_notes WHERE entry_id=? AND kind=?',
                (case['entry_id'], kind)).fetchone()
        if note is None or any(text not in note[lang] for lang, text in expected.items()):
            return f'failed_{kind}'
    if not case.get('sense_id'):
        return 'pass'
    sense_id = case['sense_id']
    entry_id = case['entry_id']
    if case['layer'] == 'phrase':
        sense = db.execute('SELECT * FROM phrase_senses WHERE sense_id=? AND phrase_id=?',
                           (sense_id, entry_id)).fetchone()
    else:
        sense = db.execute('SELECT * FROM senses WHERE sense_id=? AND entry_id=?',
                           (sense_id, entry_id)).fetchone()
    if sense is None:
        return 'missing_sense'
    for kind, expected in case.get('check', {}).items():
        if kind in EXAMPLE_COLUMNS:
            continue
        elif kind == 'pattern':
            found = 'sense_patterns' in tables and db.execute(
                'SELECT 1 FROM sense_patterns WHERE sense_id=? AND pattern=?',
                (sense_id, expected)).fetchone() is not None
        elif kind == 'grammar_tag':
            found = kind in sense.keys() and sense[kind] == expected
        elif kind.startswith('ipa_'):
            value = sense[kind] if kind in sense_columns and kind in sense.keys() else None
            if value is None and case['layer'] != 'phrase':
                value = db.execute('SELECT ipa_us, ipa_uk FROM entries WHERE id=?', (entry_id,)).fetchone()[kind]
            found = value == expected
        else:
            found = expected in (sense[kind] or '')
        if not found:
            return f'failed_{kind}'
    example_checks = {EXAMPLE_COLUMNS[kind]: text for kind, text in case.get('check', {}).items()
                      if kind in EXAMPLE_COLUMNS}
    if example_checks and not any(
            all(text in (row[lang] or '') for lang, text in example_checks.items())
            for row in db.execute('SELECT en, zh, zh_hant FROM examples WHERE sense_id=?', (sense_id,))):
        return 'failed_example'
    return 'pass'


def verify_mdx(db, path):
    import string
    from mdict_utils.base.readmdict import MDX

    strip_re = re.compile(f'[{re.escape(string.punctuation)} ]+')
    expected = {}
    rows = db.execute('SELECT key, layer, id FROM lookup ORDER BY key COLLATE BINARY')
    for key, group in groupby(rows, key=lambda row: row[0]):
        expected[key] = {(layer, entry_id) for _, layer, entry_id in group}
    synonym_groups = defaultdict(set)
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='synonym_items'").fetchone():
        for key, group_id in db.execute('''
            SELECT DISTINCT l.key, s.group_id FROM lookup l
            JOIN synonym_items s ON s.entry_id = l.id
            WHERE l.layer = 'core'
        '''):
            synonym_groups[key].add(group_id.encode('ascii'))

    count = 0
    synonym_pages = 0
    redirects = {}
    seen_keys = set()
    prev_strip = ''
    for raw_key, raw_body in MDX(str(path)).items():
        key = raw_key.decode('utf-8')
        stripped = strip_re.sub('', key.lower())
        if stripped < prev_strip:
            raise ValueError(f'MDX 键序违反 Stripkey 规范：{key!r} ({stripped!r} < {prev_strip!r})')
        prev_strip = stripped
        if key not in expected or key in seen_keys:
            raise ValueError(f'MDX 存在未知或重复查词键：{key!r}')
        seen_keys.add(key)
        targets = expected[key]
        body = raw_body.rstrip(b'\x00')
        if body.startswith(b'@@@LINK='):
            target = body[len(b'@@@LINK='):].decode('utf-8')
            redirects[key] = target
            actual = expected.get(target, set())
        else:
            actual = {(layer.decode(), entry_id.decode()) for layer, entry_id in MDX_TARGET.findall(body)}
            actual_notes = MDX_SYNONYM_GROUP.findall(body)
            if Counter(actual_notes) != Counter(synonym_groups.get(key, ())):
                raise ValueError(f'MDX 与 SQLite 同义词辨析不一致：{key!r}')
            synonym_pages += bool(actual_notes)
        if targets != actual:
            raise ValueError(f'MDX 与 SQLite 命中目标不同：{key!r} {targets!r} != {actual!r}')
        count += 1
    missing = expected.keys() - seen_keys
    if missing:
        raise ValueError(f'MDX 缺失 {len(missing)} 个查词键，示例：{sorted(missing)[:5]!r}')
    if any(target in redirects for target in redirects.values()):
        raise ValueError('MDX 别名应直接指向词条页面')
    return {'path': str(path), 'keys_verified': count, 'redirects_verified': len(redirects),
            'synonym_pages_verified': synonym_pages}


def run(directory, cases, mdx=None):
    summary = {}
    results = {}
    uri = (directory / 'open-learner-dict.sqlite').resolve().as_uri() + '?mode=ro'
    report = {'release': str(directory), 'counts': summary, 'cases': results}
    with closing(sqlite3.connect(uri, uri=True)) as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        sense_columns = {row[1] for row in db.execute('PRAGMA table_info(senses)')}
        db.row_factory = sqlite3.Row
        for case in cases:
            status = evaluate(db, case, tables, sense_columns)
            summary.setdefault(case['group'], Counter())[status] += 1
            results[case['id']] = status
        if mdx:
            report['mdx'] = verify_mdx(db, mdx)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release-dir', required=True, type=Path)
    parser.add_argument('--compare-with', type=Path, help='Older release to evaluate with the same cases')
    parser.add_argument('--cases', type=Path, action='append', help='JSONL case file, repeatable')
    parser.add_argument('--mdx', type=Path, help='Verify every key and target in an exported MDX against SQLite')
    parser.add_argument('--require-pass', action='store_true', help='Exit 1 if the evaluated release has any failures')
    args = parser.parse_args()
    paths = args.cases or sorted((ROOT / 'benchmarks').glob('lookup-*.jsonl'))
    cases = list(load_cases(paths))
    if not cases:
        parser.error('没有查词评测用例')
    current = run(args.release_dir, cases, args.mdx)
    report = {'current': current}
    if args.compare_with:
        baseline = run(args.compare_with, cases)
        report['baseline'] = baseline
        report['regressions'] = [case_id for case_id, outcome in baseline['cases'].items()
                                 if outcome == 'pass' and current['cases'][case_id] != 'pass']
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(args.require_pass and any(status != 'pass' for status in current['cases'].values()))


if __name__ == '__main__':
    raise SystemExit(main())
