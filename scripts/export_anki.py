"""Export English recognition cards for words and phrases in a local release."""

import argparse
import hashlib
import json
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
LEVELS = ('A1', 'A2', 'B1', 'B2', 'C1', 'C2')
PHRASE_LEVELS = LEVELS[:4]
PHRASE_TYPES = {
    'phrv': ('短语动词', '片語動詞'),
    'idiom': ('习语', '慣用語'),
    'phrase': ('固定短语', '固定片語'),
    'compound': ('复合词', '複合詞'),
}
USAGE_NOTES = (
    ('usage_tip', '易错提醒', '易錯提醒'),
    ('synonym_note', '近义词辨析', '近義詞辨析'),
)
EXAMS = {
    'zk': (1743692076, '中考', '中考'),
    'gk': (1743692077, '高考', '高考'),
    'cet4': (1743692078, '四级', '四級'),
    'cet6': (1743692079, '六级', '六級'),
    'ky': (1743692080, '考研', '考研'),
}
ACCENTS = (('US', 'ipa_us'), ('UK', 'ipa_uk'))
DECK_NAME = 'Open Learner Dictionary'
NAMESPACE = 'open-learner-dict'
SOURCE = 'https://github.com/greypapl/open-learner-dict'
LICENSE = 'https://creativecommons.org/licenses/by-sa/4.0/'
CSS = """
.card{--od-bg:#f6f8fb;--od-panel:#fff;--od-text:#18263a;--od-muted:#4c5e73;
  --od-line:#d9e2ee;--od-chip:#e8f0fd;--od-accent:#265499;
  --od-grammar:#245d51;--od-grammar-bg:#e3f3ed;--od-tip:#82540b;--od-tip-bg:#fff6e3;
  background:var(--od-bg);color:var(--od-text);font:17px/1.55 system-ui,sans-serif;text-align:left}
.nightMode .card,.card.nightMode,.night_mode .card,.card.night_mode{
  --od-bg:#121923;--od-panel:#1b2635;--od-text:#ecf2fa;--od-muted:#adbcd0;
  --od-line:#38485e;--od-chip:#263b56;--od-accent:#acccff;
  --od-grammar:#b5e8d7;--od-grammar-bg:#233e38;--od-tip:#f4d195;--od-tip-bg:#3b3223}
.od-card{max-width:42rem;margin:clamp(.6rem,4vw,2rem) auto;padding:0 clamp(.25rem,2vw,1rem);
  overflow-wrap:anywhere}
.od-card header,.od-card li{background:var(--od-panel);border:1px solid var(--od-line);border-radius:.85rem}
.od-card header{padding:.9em 1em;border-top:3px solid var(--od-accent)}
.od-card h1{font-size:clamp(1.75rem,6vw,2.55rem);line-height:1.12;margin:0 0 .25em}
.level,.ipa,.definition,footer{color:var(--od-muted);font-size:.88em}
.badge,.pos,.pattern,.grammar{display:inline-block;border-radius:.55em;background:var(--od-chip);
  color:var(--od-accent);font-size:.84em;font-weight:600;padding:.05em .5em}
.badge,.pattern{margin:0 .35em .2em 0}
.ipa{margin-top:.4em}
#answer{border:0;border-top:1px solid var(--od-line);margin:.9em 0}
.od-card ol{padding-left:1.65em;margin:0}
.od-card li{margin:0 0 .55em;padding:.65em .85em}
.od-card li::marker{color:var(--od-accent);font-weight:600}
.pos{margin-right:.5em}
.grammar{margin-right:.5em;color:var(--od-grammar);background:var(--od-grammar-bg)}
.patterns{margin-top:.45em}
.od-card blockquote{margin:.45em 0 0;padding:.25em .65em;border-left:3px solid var(--od-accent);
  background:var(--od-bg);border-radius:0 .4em .4em 0}
.translation{color:var(--od-muted);font-size:.9em}
.learning-note,.forms{margin-top:.6em;padding:.65em .85em;border-radius:.65em;
  background:var(--od-chip);border-left:3px solid var(--od-accent)}
.learning-note.usage_tip{background:var(--od-tip-bg);border-left-color:var(--od-tip)}
.learning-note h2,.forms h2{margin:0 0 .2em;font-size:.85em;color:var(--od-accent)}
.learning-note.usage_tip h2{color:var(--od-tip)}
.learning-note p,.forms p{margin:0;font-size:.92em}
.od-card footer{margin-top:1em;font-size:.75em}
.od-card a{color:var(--od-accent)}
"""
HEADER = '<h1 lang="en">{{Word}}</h1><div class="level">{{Level}}</div>'
FRONT = f'<main class="od-card"><header>{HEADER}</header></main>'
BACK = ('<main class="od-card"><header>' + HEADER
        + '{{#IPA}}<div class="ipa">{{IPA}}</div>{{/IPA}}</header>'
        '<hr id="answer">{{Senses}}<footer>{{Attribution}}</footer></main>')


def records(directory, layer):
    with (directory / 'jsonl' / f'{layer}.jsonl').open(encoding='utf-8') as stream:
        for line in stream:
            yield json.loads(line)


def pronunciation(row):
    return '　'.join(
        f'{accent} /{escape(row[field])}/'
        for accent, field in ACCENTS
        if row.get(field)
    )


def language(chinese):
    return 'zh-Hant' if chinese == 'zh_hant' else 'zh-Hans'


def badges(*labels):
    return ''.join(f'<span class="badge">{escape(label)}</span>' for label in labels)


def render_senses(row, chinese):
    lang = language(chinese)
    rendered = ['<ol>']
    for sense in row['senses']:
        rendered.append(f'<li><span class="pos">{escape(sense["pos"])}</span>')
        if tag := sense.get('grammar_tag'):
            rendered.append(f'<span class="grammar">[{escape(tag)}]</span>')
        rendered.append(
            f'<span lang="{lang}">{escape(sense[chinese])}</span>'
            f'<div class="definition" lang="en">{escape(sense["en_short"])}</div>'
        )
        if any(sense.get(field) for _, field in ACCENTS):
            ipa = pronunciation({field: sense.get(field) or row.get(field) for _, field in ACCENTS})
            rendered.append(f'<div class="ipa">{ipa}</div>')
        if sense.get('patterns'):
            patterns = ''.join(f'<span class="pattern">{escape(pattern)}</span>'
                               for pattern in sense['patterns'])
            rendered.append(f'<div class="patterns" lang="en">{patterns}</div>')
        for example in sense.get('examples', []):
            rendered.append(
                f'<blockquote lang="en">{escape(example["en"])}<br>'
                f'<span class="translation" lang="{lang}">{escape(example[chinese])}</span></blockquote>'
            )
        rendered.append('</li>')
    rendered.append('</ol>')
    return ''.join(rendered)


def render_usage_notes(row, chinese):
    lang = language(chinese)
    rendered = []
    for kind, hans, hant in USAGE_NOTES:
        if note := row.get(kind):
            label = hant if chinese == 'zh_hant' else hans
            rendered.append(
                f'<aside class="learning-note {kind}" lang="{lang}">'
                f'<h2>{label}</h2><p>{escape(note[chinese])}</p></aside>'
            )
    return ''.join(rendered)


def note_fields(row, chinese, attribution):
    label_index = 2 if chinese == 'zh_hant' else 1
    labels = badges(row['level'], *(meta[label_index] for tag, meta in EXAMS.items() if tag in row['exam_tags']))
    has_default_sense = any(not any(sense.get(field) for _, field in ACCENTS)
                            for sense in row['senses'])
    ipa = pronunciation(row) if has_default_sense else ''
    return [escape(row.get('standard_form') or row['word']), labels, ipa,
            render_senses(row, chinese) + render_usage_notes(row, chinese), attribution]


def phrase_fields(row, chinese, attribution):
    hant = chinese == 'zh_hant'
    body = render_senses(row, chinese)
    if forms := row.get('lookup_forms'):
        label = '常見變形與寫法' if hant else '常见变形与写法'
        items = ' · '.join(escape(form) for form in forms)
        body += f'<aside class="forms"><h2 lang="{language(chinese)}">{label}</h2><p lang="en">{items}</p></aside>'
    return [escape(row['phrase']), badges(row['level'], PHRASE_TYPES[row['type']][hant]), '', body, attribution]


def custom_deck(genanki, name, attribution, hant=False):
    namespace = f'{NAMESPACE}/custom/{name.casefold()}'
    # Reserve a separate range while keeping the ID exact in JSON clients.
    digest = hashlib.sha256(namespace.encode('utf-8')).digest()
    deck_id = (1 << 48) + int.from_bytes(digest[:6], 'big')
    label = '專項' if hant else '专项'
    return genanki.Deck(deck_id, f'{DECK_NAME} · {label} · {name}', description=attribution), namespace


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release-dir', type=Path)
    parser.add_argument('--output', type=Path, help='Destination .apkg file')
    parser.add_argument('--deck-name', help='Name a separate deck with independent review progress; requires --output')
    parser.add_argument('--limit', type=int, help='High-frequency deck limit (default 10000, 0 = all)')
    parser.add_argument('--level', action='append', choices=LEVELS, help='Filter the high-frequency deck by CEFR level, repeatable')
    parser.add_argument('--kid-safe', action='store_true', help='Require kid_safe=true in the high-frequency deck')
    parser.add_argument('--chinese', choices=('hant', 'hans'), help='Chinese script (default hans)')
    parser.add_argument('--split-exams', action='store_true', help='Also export five complete exam decks')
    parser.add_argument('--export-suite', action='store_true', help='Export the fixed 14-deck suite to exports/')
    args = parser.parse_args()
    if args.release_dir is None:
        args.release_dir = ROOT / 'release/1.0.0'
    if args.export_suite and any((args.output, args.deck_name is not None, args.limit is not None,
                                 args.level, args.kid_safe, args.chinese, args.split_exams)):
        parser.error('--export-suite 使用固定的输出路径、筛选条件和简繁设置，只可另指定 --release-dir')
    limit = 10000 if args.limit is None else args.limit
    if limit < 0:
        parser.error('--limit 必须大于或等于 0')
    name = args.deck_name.strip() if args.deck_name is not None else None
    if name is not None and (not name or '::' in name or not args.output):
        parser.error('--deck-name 需要非空名称和 --output，名称不能含 ::')
    output = args.output or args.release_dir / 'exports/open-learner-dict.apkg'
    if output.suffix.lower() != '.apkg':
        parser.error('--output 需要 .apkg 扩展名')
    exam_paths = ({tag: output.parent / f'{NAMESPACE}-{tag}.apkg' for tag in EXAMS}
                  if args.split_exams or args.export_suite else {})
    if output.resolve() in {path.resolve() for path in exam_paths.values()}:
        parser.error('--output 不能与考试牌组的路径相同')
    try:
        import genanki
    except ImportError as error:
        parser.error(f'需要 genanki==0.13.1（{error}）')
    manifest = json.loads((args.release_dir / 'MANIFEST.json').read_text(encoding='utf-8'))
    version = escape(manifest['version'])
    attribution = (
        f'<a href="{SOURCE}">greypapl / open-learner-dict contributors</a> · v{version} · '
        f'<a href="{LICENSE}">CC BY-SA 4.0</a> · Adapted for Anki'
    )
    model = genanki.Model(
        1675482093, 'Open Learner Dictionary · Recognition',
        fields=[{'name': name} for name in ('Word', 'Level', 'IPA', 'Senses', 'Attribution')],
        templates=[{'name': 'English → 中文', 'qfmt': FRONT, 'afmt': BACK}],
        css=CSS,
    )
    deck, namespace = (custom_deck(genanki, name, attribution) if name is not None else
                       (genanki.Deck(1743692075, DECK_NAME, description=attribution), NAMESPACE))
    exam_decks = {tag: genanki.Deck(EXAMS[tag][0], f'{DECK_NAME} · {EXAMS[tag][1]}',
                                  description=attribution) for tag in exam_paths}
    exam_words = {tag: [] for tag in exam_paths}
    chinese = 'zh_hant' if args.chinese == 'hant' else 'zh'
    cefr_decks = {}
    if args.export_suite:
        cefr_decks = {level: custom_deck(genanki, f'CEFR {level}', attribution) for level in LEVELS[:5]}
        top3000 = custom_deck(genanki, '高频速记 3000', attribution)
        top_hant = custom_deck(genanki, '高頻 10000（繁體）', attribution, hant=True)
    # core.jsonl and the exam wordlists are both written in rank order.
    for row in records(args.release_dir, 'core'):
        targets = []
        if ((not limit or len(deck.notes) < limit)
                and (not args.level or row['level'] in args.level)
                and (not args.kid_safe or row['kid_safe'])):
            targets.append((deck, namespace, chinese))
        for tag in row['exam_tags']:
            if tag in exam_decks:
                exam_words[tag].append(row['word'])
                targets.append((exam_decks[tag], f'{NAMESPACE}-{tag}', chinese))
        if args.export_suite:
            if row['level'] in cefr_decks:
                targets.append((*cefr_decks[row['level']], 'zh'))
            if row['rank'] <= 3000:
                targets.append((*top3000, 'zh'))
            if row['rank'] <= 10000:
                targets.append((*top_hant, 'zh_hant'))
        rendered = {}
        for target, note_namespace, script in targets:
            if script not in rendered:
                rendered[script] = note_fields(row, script, attribution)
            target.add_note(genanki.Note(
                model=model, fields=rendered[script], tags=[f'CEFR::{row["level"]}', *row['exam_tags']],
                guid=genanki.guid_for(note_namespace, row['id']),
            ))
        if not exam_decks and limit and len(deck.notes) == limit:
            break
    if not deck.notes:
        parser.error('没有符合筛选条件的词条')
    for tag, words in exam_words.items():
        wordlist = args.release_dir / 'wordlists' / f'exam-{tag}.txt'
        if not wordlist.is_file():
            parser.error(f'找不到考试词表 {wordlist}')
        if not words or len(words) != len(set(words)) or words != wordlist.read_text(encoding='utf-8').splitlines():
            parser.error(f'{wordlist} 与主词典的考试标签不一致')
    jobs = [(output, deck), *((path, exam_decks[tag]) for tag, path in exam_paths.items())]
    if args.export_suite:
        phrase_deck = genanki.Deck(1743692081, f'{DECK_NAME} · A1–B2 核心短语', description=attribution)
        for row in records(args.release_dir, 'phrases'):
            if row['level'] in PHRASE_LEVELS:
                phrase_deck.add_note(genanki.Note(
                    model=model, fields=phrase_fields(row, 'zh', attribution),
                    tags=[f'CEFR::{row["level"]}', f'Phrase::{row["type"]}'],
                    guid=genanki.guid_for(f'{NAMESPACE}-phrases-a1-b2', row['id']),
                ))
        variants = {f'cefr-{level.lower()}': target for level, (target, _) in cefr_decks.items()}
        variants.update({'top3000': top3000[0], 'top10000-hant': top_hant[0], 'phrases-a1-b2': phrase_deck})
        jobs.extend((output.parent / f'{NAMESPACE}-{suffix}.apkg', target) for suffix, target in variants.items())
        for path, target in jobs:
            if not target.notes:
                parser.error(f'{path.name} 没有符合条件的词条或短语')
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temporary:
        for path, target in jobs:
            genanki.Package(target).write_to_file(Path(temporary) / path.name)
        for path, target in jobs:
            (Path(temporary) / path.name).replace(path)
            print(f'{path} · {len(target.notes):,} 张卡片')


if __name__ == '__main__':
    main()
