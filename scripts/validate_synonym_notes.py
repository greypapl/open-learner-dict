"""Validate learning synonym groups against the published core and inflection index."""

import argparse
import json
import re
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
NOTES_NAME = 'synonym_notes.jsonl'
GROUP_FIELDS = ('group_id', 'words', 'pos', 'core_diff_zh', 'items')
ITEM_FIELDS = ('word', 'nuance_zh', 'register', 'collocation', 'example_en', 'example_zh')
REGISTERS = frozenset('通用 偏正式 正式 书面 口语 英式 美式 法律 地理 医学 技术 贬义 科研'.split())
GROUP_RANGE = (900, 1000)
POS = frozenset('n. v. adj. adv. prep. conj. pron. det. int. num. aux. abbr. part.'.split())
TOKEN = re.compile(r"[A-Za-z]+(?:[-'’][A-Za-z]+)*|[0-9]+(?:[.,][0-9]+)*")


def jsonl(path):
    with path.open(encoding='utf-8-sig') as stream:
        for number, line in enumerate(stream, 1):
            if line.strip():
                try:
                    yield json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(f'{path}:{number}: {exc.msg}') from exc


def index_notes(groups):
    by_word = defaultdict(list)
    for group in groups:
        for word in group['words']:
            by_word[word].append(group)
    return by_word


def released_notes(release_dir):
    path = release_dir / 'jsonl' / NOTES_NAME
    return index_notes(jsonl(path)) if path.is_file() else {}


def form_index(core_words, inflections):
    forms = {word: {word.lower()} for word in core_words}
    for row in inflections:
        for lemma in row['lemmas']:
            if lemma['lemma'] in forms:
                forms[lemma['lemma']].add(row['form'].lower().replace('’', "'"))
    return forms


def shape_issues(group):
    if not isinstance(group, dict) or set(group) != set(GROUP_FIELDS):
        return ['词组字段不符合格式']
    errors = []
    for key in ('group_id', 'pos', 'core_diff_zh'):
        if not isinstance(group[key], str) or not group[key].strip():
            errors.append(f'{key} 必须是非空字符串')
    words, items = group['words'], group['items']
    if (not isinstance(words, list) or not 2 <= len(words) <= 5
            or not all(isinstance(word, str) and word.strip() for word in words)
            or len(set(words)) != len(words)):
        errors.append('words 必须含 2–5 个不重复的词头')
    if (not isinstance(items, list) or not 2 <= len(items) <= 5
            or not all(isinstance(item, dict) and set(item) == set(ITEM_FIELDS)
                       and all(isinstance(value, str) and value.strip() for value in item.values())
                       for item in items)):
        errors.append('items 必须含 2–5 条字段齐全的记录')
    return errors


def validate(groups, forms, *, draft=False):
    errors = []
    ids, seen_pairs = set(), defaultdict(set)
    signatures = {}
    if not draft and not GROUP_RANGE[0] <= len(groups) <= GROUP_RANGE[1]:
        errors.append(f'需要 {GROUP_RANGE[0]}–{GROUP_RANGE[1]} 组，实际 {len(groups)} 组')
    for number, group in enumerate(groups, 1):
        bad_shape = shape_issues(group)
        if bad_shape:
            errors.extend(f'第 {number} 组: {issue}' for issue in bad_shape)
            continue
        group_id, words, items = group['group_id'], group['words'], group['items']
        if not re.fullmatch(r'syn_[0-9]{4}', group_id) or group_id in ids:
            errors.append(f'第 {number} 组: 无效或重复的 ID {group_id}')
        ids.add(group_id)
        if not set(re.split(r'\s*/\s*', group['pos'])) <= POS:
            errors.append(f'{group_id}: 词性标记无效')
        if not 20 <= len(group['core_diff_zh']) <= 60:
            errors.append(f'{group_id}: 核心区别必须为 20–60 字')
        if sorted(words) != sorted(item['word'] for item in items):
            errors.append(f'{group_id}: words 与 items 不一一对应')
        for word in words:
            if word not in forms:
                errors.append(f'{group_id}: {word} 不是主词库词头')
        signature = frozenset(words)
        pairs = tuple(combinations(sorted(signature), 2))
        for other in sorted(set().union(*(seen_pairs[pair] for pair in pairs))):
            previous = signatures[other]
            if 3 * len(signature & previous) >= 2 * len(signature | previous):
                errors.append(f'{group_id}: 与 {other} 高度重复')
        signatures[group_id] = signature
        for pair in pairs:
            seen_pairs[pair].add(group_id)
        for item in items:
            word, example = item['word'], item['example_en']
            if len(item['nuance_zh']) > 45:
                errors.append(f'{group_id}/{word}: 用法超过 45 字')
            if item['register'] not in REGISTERS:
                errors.append(f'{group_id}/{word}: 未规范的语体标签 {item["register"]!r}')
            tokens = TOKEN.findall(example.lower().replace('’', "'"))
            if not 8 <= len(tokens) <= 18:
                errors.append(f'{group_id}/{word}: 例句 {len(tokens)} 词')
            targets = {token.removesuffix("'s") for token in tokens} | set(tokens)
            targets |= {' '.join(tokens[i:i + width]) for width in (2, 3)
                        for i in range(len(tokens) - width + 1)}
            if not targets.intersection(forms.get(word, ())):
                errors.append(f'{group_id}/{word}: 例句缺少词头或已收录变形')
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release-dir', type=Path, required=True)
    parser.add_argument('--input', type=Path, default=ROOT / 'data/learning' / NOTES_NAME)
    parser.add_argument('--draft', action='store_true', help='Validate a batch without enforcing the total group count')
    args = parser.parse_args()
    data = args.release_dir / 'jsonl'
    try:
        core = {row['word']: row for row in jsonl(data / 'core.jsonl')}
        groups = list(jsonl(args.input))
        errors = validate(groups, form_index(core, jsonl(data / 'inflections.jsonl')), draft=args.draft)
    except (OSError, ValueError) as exc:
        parser.exit(1, f'{exc}\n')
    if errors:
        parser.exit(1, '\n'.join(errors) + f'\n校验失败，共 {len(errors)} 项\n')
    words = set(index_notes(groups))
    stats = {
        'groups': len(groups), 'headwords': len(words), 'examples': sum(len(g['items']) for g in groups),
        'rank_top_10000': sum(core[word]['rank'] <= 10000 for word in words),
        'cefr_a1_c1': sum(core[word]['level'] != 'C2' for word in words),
        'exam_tagged': sum(bool(core[word]['exam_tags']) for word in words),
        'cet_or_ky': sum(not {'cet4', 'cet6', 'ky'}.isdisjoint(core[word]['exam_tags']) for word in words),
        'register_counts': dict(Counter(item['register'] for group in groups for item in group['items']).most_common()),
        'min_core_diff_length': min((len(group['core_diff_zh']) for group in groups), default=None),
    }
    print(json.dumps(stats, ensure_ascii=False))


if __name__ == '__main__':
    main()
