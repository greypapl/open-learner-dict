"""发布脚本：把 work/merged/ 的各层合成发布版。纯脚本，可重复运行，结果只取决于输入。

  python -X utf8 -I scripts/release.py [--version 1.0.0] [--out release]

输出 release/<version>/：
  jsonl/core.jsonl          主词典（写手 + 审核 + 仲裁）
  jsonl/gloss.jsonl         简释层（冷僻词，一行中文简释；含专名层顺带补的普通漏词）
  jsonl/proper.jsonl        专名层（地名、人名、品牌、机构缩写的中文名）
  jsonl/phrases.jsonl       短语层（短语动词、习语、固定短语、分写复合词）
  jsonl/collocations.jsonl  搭配层
  jsonl/inflections.jsonl   变形索引（went → go）
  jsonl/lookup_aliases.jsonl  查词别名与目标键
  csv/*.csv                 同样的数据，表格形式（core 一行一个义项）
  open-learner-dict.sqlite  同样的数据 + lookup 表（任何写法 → 去哪一层找）
  wordlists/*.txt           按考试标签、CEFR 级别拆的纯词表
  MANIFEST.json             版本、条数、各文件 sha256
字段说明见 docs/DATA.md，JSON Schema 见 schema/。

规则：
- 各层统一字段：id、layer、confidence（high / medium / low）、reviewed（是否经过模型审核）。
- 中文释义统一成字符串，多个近义表达用 ", " 分隔（与主词典一致）。
- 主词典 rank：按 wordfreq zipf 从高到低排名（并列按原始频率名次、再按 id），1 起。
- wordfreq 会把带连字符/空格的词拆开算（so-so → so + so），频率严重虚高。这类词（约 340 个）改用估计值：
  同一 CEFR 级别单词 zipf 的中位数，且不高于 wordfreq 原值；zipf_source 标为 level-estimate。简释层没有级别，按 C2 中位数封顶。
- 内部字段（meta、freq_rank_raw、source 等）不进 CSV；JSONL 里保留 meta 供追溯。
- 生成前先应用 work/merged/core-fixes.jsonl（定向修正）和 data/errata.jsonl（勘误）。
- 任何校验不通过都直接退出，不产出半成品。
"""
import csv, glob, hashlib, json, re, sqlite3, sys
from collections import Counter, defaultdict
from itertools import chain, product
from pathlib import Path
from unicodedata import normalize
from wordfreq import zipf_frequency, tokenize
from opencc import OpenCC

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate_synonym_notes import NOTES_NAME, form_index, jsonl as read_jsonl, validate

M = ROOT / 'work/merged'
POS = {'n.', 'v.', 'adj.', 'adv.', 'prep.', 'conj.', 'pron.', 'det.', 'int.', 'num.', 'aux.', 'abbr.', 'part.'}
LEVELS = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2']
USAGE_KINDS = ('usage_tip', 'synonym_note')
GRAMMAR_TAGS = {'n.': {'C', 'U', 'C,U', 'pl.', 'sing.'},
                'v.': {'vt.', 'vi.', 'vt.,vi.', 'link v.'}}


def arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def load(name):
    return [json.loads(l) for l in open(M / name, encoding='utf-8') if l.strip()]


def learning_rows(pattern, *, exclude_prefix=''):
    for path in sorted((ROOT / 'data/learning').glob(pattern)):
        if exclude_prefix and path.name.startswith(exclude_prefix):
            continue
        with path.open(encoding='utf-8') as stream:
            for number, line in enumerate(stream, 1):
                if line.strip():
                    yield f'{path.name}:{number}', json.loads(line)


def die(msg):
    sys.exit('✗ 校验失败：' + msg)


def learning_strings(values):
    return (isinstance(values, list) and bool(values)
            and all(isinstance(value, str) and value.strip() for value in values)
            and len(set(values)) == len(values))


def validate_learning_examples(examples, location):
    if not isinstance(examples, list) or not examples:
        die(f'{location} 至少需要一条例句')
    for example in examples:
        if (not isinstance(example, dict) or set(example) != {'en', 'zh', 'zh_hant'}
                or any(not isinstance(value, str) or not value.strip() for value in example.values())):
            die(f'{location} 每条例句需要英文、简体译文和台湾繁体译文')
    if len({example['en'] for example in examples}) != len(examples):
        die(f'{location} 英文例句重复')


def zh_str(z):
    return ', '.join(z) if isinstance(z, list) else z


def slug(s):
    return re.sub(r'[^a-z0-9]+', '-', s.lower()).strip('-')


VERSION = arg('--version', '1.0.0')
# 繁体（台湾用词）：
# - 模型校对过的（data/hant-overrides.jsonl，scripts/hant.py 生成，含校对后没改的）直接用；
# - 其余用 OpenCC s2tw（只转字形）+ data/hant-terms.tsv（无歧义的台湾用词表）。
#   不用 s2twp 的词组模式：它偏电脑术语，会把 窗口/视窗 都转成 視窗、类型 转成 型別。
_cc = OpenCC('s2tw')
TERMS = []
if (ROOT / 'data/hant-terms.tsv').exists():
    TERMS = [l.rstrip('\n').split('\t') for l in open(ROOT / 'data/hant-terms.tsv', encoding='utf-8') if l.strip() and not l.startswith('#')]
    TERMS.sort(key=lambda t: -len(t[0]))
HANT = {}
if (ROOT / 'data/hant-overrides.jsonl').exists():
    HANT = {json.loads(l)['key']: json.loads(l)['zh_hant'] for l in open(ROOT / 'data/hant-overrides.jsonl', encoding='utf-8') if l.strip()}
_memo = {}


def hant(key, zh):
    if key in HANT:
        return HANT[key]
    if zh not in _memo:
        t = _cc.convert(zh)
        for a, b in TERMS:
            if a in t:
                t = t.replace(a, b)
        _memo[zh] = t
    return _memo[zh]

OUT = ROOT / arg('--out', 'release') / VERSION
baselines = ('0.10.0', '1.0.0-learning-preview', '1.0.0-learning-preview.2',
             '1.0.0-learning-preview.3', '1.0.0-learning-preview.4', '1.0.0-learning-preview.5',
             '1.0.0-learning-preview.6', '1.0.0-learning-preview.7', '1.0.0-learning-preview.8',
             '1.0.0-learning-preview.9', '1.0.0-learning-preview.10', '1.0.0-learning-preview.11',
             '1.0.0-learning-preview.12', '1.0.0-learning-preview.13', '1.0.0-learning-preview.14',
             '1.0.0-learning-preview.15', '1.0.0-learning-preview.16', '1.0.0-learning-preview.17',
             '1.0.0-learning-preview.18')
if OUT.resolve() in {(ROOT / 'release' / version).resolve() for version in baselines}:
    die('该目录用作评测基线，请给当前源码产物使用新的预览版本号')

# ---------- 主词典 ----------
core = []
for f in sorted(glob.glob(str(M / 'B[0-9][0-9][0-9][0-9].jsonl'))):
    core += [json.loads(l) for l in open(f, encoding='utf-8') if l.strip()]
# 定向修正（scripts/fixes.py 生成）和勘误（手工维护，data/errata.jsonl：{"sense_id", "zh"?, "en_short"?, "note"}）
by_id = {r['id']: r for r in core}
n_fix = n_err = 0
if (M / 'core-fixes.jsonl').exists():
    for f in load('core-fixes.jsonl'):
        r = by_id[f['id']]
        if 'word' in f:
            r['word'] = f['word']
        if 'standard_form' in f:
            r['standard_form'] = f['standard_form']
        if 'word_family' in f:
            r['word_family'] = f['word_family']
        n_fix += 1
ERR = ROOT / 'data/errata.jsonl'
if ERR.exists():
    senses = {s['sense_id']: s for r in core for s in r['senses']}
    for l in open(ERR, encoding='utf-8'):
        if l.strip():
            e = json.loads(l)
            if e['sense_id'] not in senses:
                die(f'勘误里的 sense_id 不存在：{e["sense_id"]}')
            for k in ('zh', 'en_short'):
                if k in e:
                    senses[e['sense_id']][k] = e[k]
            n_err += 1

core_entries = {r['id']: r for r in core}
usage_entry_ids = set()
for location, row in learning_rows('usage_notes.jsonl'):
    entry_id = row.get('entry_id')
    entry = core_entries.get(entry_id)
    if entry is None or entry['word'] != row.get('word') or entry_id in usage_entry_ids:
        die(f'{location} 词条不匹配或用法记录重复：{entry_id}')
    kinds = row.keys() - {'entry_id', 'word'}
    if not kinds or not kinds <= set(USAGE_KINDS):
        die(f'{location} 需要合法的用法提示或近义词辨析')
    for kind in kinds:
        note = row[kind]
        if (not isinstance(note, dict) or note.keys() != {'zh', 'zh_hant'}
                or any(not isinstance(text, str) or not text.strip() or text != text.strip()
                       or len(text.splitlines()) != 1 for text in note.values())):
            die(f'{location} {kind} 需要单行非空简体和台湾繁体文本')
        entry[kind] = note
    usage_entry_ids.add(entry_id)

edited_senses = set()
depth_edited_senses = set()
depth_new_senses = set()
learning_examples = {}
learning_hant = {}
# Depth examples extend already published learning senses, so load their sources last.
for location, row in chain(learning_rows('core-*.jsonl', exclude_prefix='core-depth-'),
                           learning_rows('core-depth-*.jsonl')):
    is_depth = location.startswith('core-depth-')
    seen = depth_edited_senses if is_depth else edited_senses
    sense_id = row['sense_id']
    entry_id, _, _ = sense_id.rpartition('.')
    entry = core_entries.get(entry_id)
    if not entry or entry['word'] != row['word'] or sense_id in seen:
        die(f'{location} 词条不匹配或义项重复：{sense_id}')
    allowed = {'sense_id', 'word', 'pos', 'zh', 'zh_hant', 'en_short', 'register', 'patterns', 'examples'}
    if row.keys() - allowed:
        die(f'{location} 未知字段：{row.keys() - allowed}')
    sense = next((s for s in entry['senses'] if s['sense_id'] == sense_id), None)
    if sense is None:
        if sense_id != f'{entry_id}.{len(entry["senses"]) + 1}' or not {
            'pos', 'zh', 'zh_hant', 'en_short', 'examples'
        } <= row.keys():
            die(f'{location} 新义项需要连续的新 ID、双轨释义、英文简释和例句')
        sense = {'sense_id': sense_id, 'register': [], 'synonyms': [], 'antonyms': [], 'examples': []}
        entry['senses'].append(sense)
        if is_depth:
            depth_new_senses.add(sense_id)
            if not isinstance(row['examples'], list) or len(row['examples']) != 2:
                die(f'{location} 深度增补的新义项需要两条例句')
    elif is_depth and row.keys() != {'sense_id', 'word', 'examples'}:
        die(f'{location} 深度增补对既有义项只追加例句')
    if ('zh' in row) != ('zh_hant' in row):
        die(f'{location} 简体和台湾繁体释义须同时提供')
    for key in ('zh', 'zh_hant', 'en_short'):
        if key in row and (not isinstance(row[key], str) or not row[key].strip()):
            die(f'{location} {key} 需要非空字符串')
    if 'en_short' in row and len(row['en_short'].split()) > 12:
        die(f'{location} 英文简释超过 12 词')
    if 'patterns' in row and not learning_strings(row['patterns']):
        die(f'{location} 句型需要非空且去重的字符串数组')
    for key in ('pos', 'zh', 'en_short', 'register', 'patterns'):
        if key in row:
            sense[key] = row[key]
    if 'zh_hant' in row:
        learning_hant[sense_id] = row['zh_hant']
    if 'examples' in row:
        validate_learning_examples(row['examples'], location)
        learning_examples.setdefault(sense_id, []).extend(row['examples'])
    seen.add(sense_id)
del core_entries

# 多词性异音词按稳定义项 ID 指定读音。同词性义项也可能分属不同读音。
sense_owners = {s['sense_id']: (r['word'], s) for r in core for s in r['senses']}
seen_ipa = set()
heteronyms = set()
ipa_fields = ('ipa_us', 'ipa_uk')
with (ROOT / 'data/sense-ipa.jsonl').open(encoding='utf-8') as stream:
    for line_number, line in enumerate(stream, 1):
        if not line.strip():
            continue
        row = json.loads(line)
        sense_id = row.get('sense_id')
        location = f'sense-ipa.jsonl 第 {line_number} 行 ({sense_id})'
        if sense_id in seen_ipa or sense_id not in sense_owners:
            die(f'{location} 义项 ID 重复或不存在')
        word, sense = sense_owners[sense_id]
        if (row.get('word'), row.get('pos')) != (word, sense['pos']):
            die(f'{location} 词头或词性不匹配')
        pronunciations = {key: row[key] for key in ipa_fields if key in row}
        if not pronunciations or any(not isinstance(ipa, str) or not re.fullmatch(r'[^\s/]+', ipa)
                                     for ipa in pronunciations.values()):
            die(f'{location} 需要至少一个非空且不带斜杠的音标')
        sense.update(pronunciations)
        seen_ipa.add(sense_id)
        heteronyms.add(word)

grammar_counts = Counter()
for location, row in learning_rows('grammar_tags.jsonl'):
    if (not isinstance(row, dict) or row.keys() != {'sense_id', 'word', 'pos', 'grammar_tag'}
            or any(not isinstance(value, str) for value in row.values())):
        die(f'{location} 语法细标需要 sense_id、word、pos 和 grammar_tag')
    sense_id = row['sense_id']
    if sense_id not in sense_owners:
        die(f'{location} 语法细标中的义项 ID 不存在：{sense_id}')
    word, sense = sense_owners[sense_id]
    if (row['word'], row['pos']) != (word, sense['pos']) or 'grammar_tag' in sense:
        die(f'{location} 语法细标中的词头或词性不匹配，或义项重复：{sense_id}')
    tag = row['grammar_tag']
    if tag not in GRAMMAR_TAGS.get(sense['pos'], ()):
        die(f'{location} 语法细标 {tag!r} 不适用于 {sense["pos"]}')
    sense['grammar_tag'] = tag
    grammar_counts[tag] += 1
for sense_id in sorted(depth_new_senses):
    word, sense = sense_owners[sense_id]
    if sense['pos'] in GRAMMAR_TAGS and not sense.get('grammar_tag'):
        die(f'{sense_id} 深度增补的名词或动词义项缺少语法细标')
    if word in heteronyms and not all(sense.get(key) for key in ipa_fields):
        die(f'{sense_id} 深度增补的异音词义项缺少美英音标')
del sense_owners

multi_tok = lambda w: len(tokenize(w, 'en')) > 1
_lv = defaultdict(list)
for r in core:
    if r.get('zipf') and not multi_tok(r['word']):
        _lv[r['level']].append(r['zipf'])
LEVEL_ZIPF = {k: sorted(v)[len(v) // 2] for k, v in _lv.items()}
n_est = 0
for r in core:
    r['zipf_source'] = 'wordfreq'
    if multi_tok(r['word']):
        r['zipf'] = min(r.get('zipf') or 0, LEVEL_ZIPF[r['level']])
        r['zipf_source'] = 'level-estimate'
        n_est += 1
# 人名、品牌、动词变形同形词的词频修正表（scripts/zipf_overrides.py 生成，可手改）
ZO = ROOT / 'data/zipf-overrides.tsv'
if ZO.exists():
    zo = {l.split('\t')[0]: l.rstrip('\n').split('\t') for l in open(ZO, encoding='utf-8') if l.strip() and not l.startswith('#')}
    hit = 0
    for r in core:
        if r['word'] in zo:
            _, z, how, _orig = zo[r['word']]
            r['zipf'] = min(r.get('zipf') or 0, float(z))
            r['zipf_source'] = 'coca-estimate' if how == 'coca' else 'level-estimate'
            hit += 1; n_est += 1
    if hit != len(zo):
        die(f'zipf-overrides.tsv 里有 {len(zo) - hit} 个词不在主词典')
core.sort(key=lambda r: (-(r.get('zipf') or 0), r.get('freq_rank_raw') or 10 ** 9, r['id']))
seen_id, seen_word = set(), set()
for i, r in enumerate(core, 1):
    if r['id'] in seen_id or r['word'] in seen_word:
        die(f'主词典重复：{r["id"]} {r["word"]}')
    seen_id.add(r['id']); seen_word.add(r['word'])
    if not r['senses']:
        die(f'{r["word"]} 没有义项')
    for s in r['senses']:
        if s['pos'] not in POS or not s['zh'] or not s['en_short']:
            die(f'{r["word"]} 义项不完整：{s}')
    if r['level'] not in LEVELS:
        die(f'{r["word"]} 级别非法')
    r['rank'] = i
    for s in r['senses']:
        sense_id = s['sense_id']
        s['zh_hant'] = learning_hant[sense_id] if sense_id in learning_hant else hant(sense_id, s['zh'])
    r['layer'] = 'core'
    r['reviewed'] = True
    r.pop('freq_rank_raw', None)
core_by_id = {row['id']: row for row in core}
for location, tag_row in learning_rows('wordlist-tags.jsonl'):
    target = core_by_id.get(tag_row.get('entry_id'))
    tags = tag_row.get('list_tags')
    if (target is None or target['word'] != tag_row.get('word') or 'list_tags' in target
            or not learning_strings(tags) or not set(tags) <= {'nawl', 'ngsl'}):
        die(f'{location} 无效或重复的官方词表标签')
    target['list_tags'] = tags
del core_by_id

# 例句（scripts/examples.py 生成：work/merged/examples.jsonl {sense_id, en, zh, reviewed, revised}）；繁体：hant.py X 块校对过要改的用覆盖，其余安全转换
EX = {}
if (M / 'examples.jsonl').exists():
    EX = {e['sense_id']: e for e in load('examples.jsonl')}
n_ex = 0
for r in core:
    for s in r['senses']:
        if s['sense_id'] in EX:
            e = EX[s['sense_id']]
            s['examples'] = [{'en': e['en'], 'zh': e['zh'], 'zh_hant': hant('ex:' + s['sense_id'], e['zh'])}]
            n_ex += 1
if len(EX) != n_ex:
    die(f'例句里有 {len(EX) - n_ex} 条 sense_id 不在主词典里')
for r in core:
    for s in r['senses']:
        for example in learning_examples.get(s['sense_id'], []):
            if any(existing['en'] == example['en'] for existing in s['examples']):
                die(f'学习增补例句与原例句重复：{s["sense_id"]}')
            s['examples'].append(example)
        if s['sense_id'] in depth_edited_senses and len(s['examples']) != 2:
            die(f'{s["sense_id"]} 深度增补后需要恰好两条例句')
# 同义词 / 反义词（scripts/thesaurus.py 生成：work/merged/thesaurus.jsonl {sense_id, synonyms, antonyms, revised}）
TH = {}
if (M / 'thesaurus.jsonl').exists():
    TH = {t['sense_id']: t for t in load('thesaurus.jsonl')}
n_th = 0
for r in core:
    for s in r['senses']:
        if s['sense_id'] in TH:
            s['synonyms'], s['antonyms'] = TH[s['sense_id']]['synonyms'], TH[s['sense_id']]['antonyms']
            n_th += 1
if len(TH) != n_th:
    die(f'同反义词里有 {len(TH) - n_th} 条 sense_id 不在主词典里')
# 大小写勘误（data/learning/casing-errata.jsonl）：修复漏网全大写缩写/专有词，及大小写分义词义项提示与例句
canonical_map = {}
core_by_id = {r['id']: r for r in core}
seen_casing = set()
for location, crow in learning_rows('casing-errata.jsonl'):
    entry_id = crow.get('entry_id')
    entry = core_by_id.get(entry_id)
    if entry is None or entry['word'] != crow.get('word') or entry_id in seen_casing:
        die(f'{location} 大小写勘误词条不匹配或重复：{entry_id}')
    seen_casing.add(entry_id)
    old_word = entry['word']
    if 'canonical_word' in crow:
        new_word = crow['canonical_word']
        if not isinstance(new_word, str) or new_word.lower() != old_word.lower() or new_word == old_word:
            die(f'{location} 无效的 canonical_word：{new_word!r}')
        entry['word'] = new_word
        canonical_map[old_word] = new_word
        pat = re.compile(r'\b' + re.escape(old_word) + r'\b')
        for s in entry['senses']:
            for ex in s.get('examples', []):
                ex['en'] = pat.sub(new_word, ex['en'])
    for sc in crow.get('sense_casing', []):
        sid, form = sc.get('sense_id'), sc.get('form')
        sense = next((s for s in entry['senses'] if s['sense_id'] == sid), None)
        if sense is None or not isinstance(form, str) or form.lower() != old_word.lower():
            die(f'{location} 无效的 sense_casing：{sc!r}')
        pats = sense.setdefault('patterns', [])
        if form not in pats:
            pats.insert(0, form)
        pat = re.compile(r'\b' + re.escape(old_word) + r'\b')
        for ex in sense.get('examples', []):
            ex['en'] = pat.sub(form, ex['en'])
del core_by_id
core_words = {r['word'] for r in core}
core_lower = {r['word'].lower() for r in core}

# ---------- 简释层（gloss + 专名层顺带补的普通漏词）----------
gloss = []
for r in load('gloss.jsonl'):
    gloss.append({'id': r['id'], 'word': r['word'], 'source': r['source'], 'flags': r['flags'], 'senses': r['senses']})
for r in load('proper-common.jsonl'):
    gloss.append({'id': 'x_' + slug(r['word']), 'word': r['word'], 'source': r['source'], 'flags': r['flags'], 'senses': r['senses']})
if (M / 'phrase-solid.jsonl').exists():  # 短语层里其实应连写或加连字符的词（double-check）：主词典没有的转进简释层
    for r in load('phrase-solid.jsonl'):
        gloss.append({'id': 'x_' + slug(r['solid_form']), 'word': r['solid_form'], 'source': 'phrase-solid', 'flags': r['flags'], 'senses': r['senses']})
# 简释层审核（scripts/gloss_review.py → work/merged/gloss-review.jsonl）：改义项、删词条、记录审过的词条
GFIX, GDEL, GREV = {}, set(), set()
if (M / 'gloss-review.jsonl').exists():
    for g in load('gloss-review.jsonl'):
        if 'sense_id' in g:
            GFIX[g['sense_id']] = g
        elif 'delete' in g:
            GDEL.add(g['delete'])
        else:
            GREV = set(g['reviewed_ids'])
out_gloss, seen = [], set()
for r in gloss:
    if r['word'].lower() in core_lower or r['word'].lower() in seen or r['id'] in GDEL:
        continue  # 主词典已有的不重复收；审核判定不是真词的删掉
    seen.add(r['word'].lower())
    senses = []
    for i, s in enumerate(r['senses'], 1):
        if f'{r["id"]}.{i}' in GFIX:
            s = dict(s, pos=GFIX[f'{r["id"]}.{i}']['pos'], zh=GFIX[f'{r["id"]}.{i}']['zh'])
        if s['pos'] not in POS:
            die(f'gloss {r["word"]} 词性非法')
        z = zh_str(s['zh'])
        senses.append({'sense_id': f'{r["id"]}.{i}', 'pos': s['pos'], 'zh': z, 'zh_hant': hant(f'{r["id"]}.{i}', z), 'register': s['tags']})
    gz = round(zipf_frequency(r['word'], 'en'), 2)
    est = multi_tok(r['word'])
    out_gloss.append({'id': r['id'], 'word': r['word'], 'layer': 'gloss', 'zipf': min(gz, LEVEL_ZIPF['C2']) if est else gz,
                      'zipf_source': 'level-estimate' if est else 'wordfreq',
                      'senses': senses, 'kid_safe': 'nokid' not in r['flags'],
                      'confidence': 'low', 'reviewed': r['id'] in GREV,  # 审过但召回率低（独立抽检的错只改到一半），可信度仍标 low
                      'meta': {'source': r['source'], **({'review': 'gloss-review-v1'} if r['id'] in GREV else {})}})
gloss_lower = {r['word'].lower() for r in out_gloss}

# ---------- 专名层 ----------
# 专名层审核（scripts/proper_review.py 生成：work/merged/proper-review.jsonl）
PN, PDROP, PDISP, PDEL, PREV = {}, set(), {}, set(), set()
for pf in sorted(M.glob('proper-review*.jsonl')):  # 按轮次：proper-review.jsonl、proper-review2.jsonl…，后一轮覆盖前一轮
    for x in load(pf.name):
        if 'key' in x: PN[x['key']] = x
        elif 'drop' in x: PDROP.add(x['drop'])
        elif 'display' in x: PDISP[x['display']] = x['value']
        elif 'delete' in x: PDEL.add(x['delete'])
        else: PREV |= set(x['reviewed_ids'])
out_proper, n_pused = [], 0
for r in load('proper.jsonl'):
    if r['word'] in core_lower:
        continue
    pid = 'p_' + slug(r['word'])
    if pid in PDEL:
        n_pused += 1; continue
    names = []
    for i in range(1, len(r['names']) + 4):  # 每轮审核可各新增一个名字
        k = f'{pid}#{i}'
        if k in PDROP:
            n_pused += 1; continue
        if k in PN:  # 审核改过：台湾名用审核给的
            x = PN[k]; n_pused += 1
            names.append({'type': x['type'], 'zh': x['zh'], 'note': '' if x['note'] == '-' else x['note'], 'zh_hant': x['zh_hant']})
        elif i <= len(r['names']):
            n = r['names'][i - 1]
            names.append(dict(n, zh_hant=hant(k, n['zh'])))
    for n in names:
        n['note_hant'] = hant('', n['note']) if n['note'] else ''
    n_pused += pid in PDISP
    out_proper.append({'id': pid, 'word': r['word'], 'display': PDISP.get(pid, r['display']), 'layer': 'proper', 'zipf': r['zipf'],
                       'names': names, 'also_common': r['also_common'], 'confidence': 'medium' if pid in PREV else 'low', 'reviewed': pid in PREV,  # 经两轮审核（v1 Opus + v2 Fable/Gemini 4 Neon）
                       'meta': {'source': r['source'], **({'review': 'proper-review-v2'} if pid in PREV else {})}})
if n_pused != len(PN) + len(PDROP) + len(PDISP) + len(PDEL):
    die(f'专名审核有 {len(PN) + len(PDROP) + len(PDISP) + len(PDEL) - n_pused} 条没对上词条')
if len({r['id'] for r in out_proper}) != len(out_proper):
    die('专名层 id 重复')

# ---------- 短语层 ----------
out_phr, seen = [], set()
for r in load('phrases.jsonl'):
    pid = 'ph_' + slug(r['phrase'])
    if pid in seen:
        continue  # 只差大小写或标点的重复
    seen.add(pid)
    if r['level'] not in LEVELS:
        die(f'短语 {r["phrase"]} 级别非法')
    senses = [{'sense_id': f'{pid}.{i}', 'pos': s['pos'], 'zh': zh_str(s['zh']), 'zh_hant': hant(f'{pid}.{i}', zh_str(s['zh'])),
               'en_short': s['en_short'], 'register': s['tags']}
              for i, s in enumerate(r['senses'], 1)]
    out_phr.append({'id': pid, 'phrase': r['phrase'], 'layer': 'phrase', 'type': r['type'], 'senses': senses, 'level': r['level'],
                    'level_estimated': True, 'kid_safe': 'nokid' not in r['flags'],
                    'confidence': 'low' if 'low' in r['flags'] else 'medium', 'reviewed': True,
                    'meta': {'source': r['source'], 'review': r['review_status']}})

phrases_by_id = {r['id']: r for r in out_phr}
edited_phrase_senses = set()
for location, row in learning_rows('phrase-*.jsonl'):
    if location.startswith('phrase-errata.jsonl:'):
        continue
    sense_id = row['sense_id']
    phrase_id, _, _ = sense_id.rpartition('.')
    phrase = phrases_by_id.get(phrase_id)
    sense_fields = {'pos', 'zh', 'zh_hant', 'en_short'}
    if (phrase is None or phrase['phrase'] != row['phrase'] or sense_id in edited_phrase_senses
            or row.keys() - {'sense_id', 'phrase', 'examples', 'lookup_forms'} - sense_fields):
        die(f'{location} 短语或义项不匹配、重复或含未知字段')
    sense = next((s for s in phrase['senses'] if s['sense_id'] == sense_id), None)
    if sense is None:
        if (sense_id != f'{phrase_id}.{len(phrase["senses"]) + 1}'
                or not all(isinstance(row.get(key), str) and row[key].strip() for key in sense_fields)
                or row['pos'] not in POS or len(row['en_short'].split()) > 12):
            die(f'{location} 新短语义项需要连续的新 ID、词性、双轨释义和英文简释')
        sense = {'sense_id': sense_id, 'register': [], **{key: row[key] for key in sorted(sense_fields)}}
        phrase['senses'].append(sense)
    elif sense_fields & row.keys():
        die(f'{location} 已有短语义项只接受例句和反查写法')
    validate_learning_examples(row.get('examples'), location)
    sense['examples'] = row['examples']
    edited_phrase_senses.add(sense_id)
    forms = row.get('lookup_forms')
    if forms is not None and not learning_strings(forms):
        die(f'{location} 短语反查写法需要非空且去重的字符串数组')
    for form in forms or []:
        key = ' '.join(form.lower().split())
        if key != form or not key or key == phrase['phrase'].lower():
            die(f'{location} 写法须为小写、单空格分隔且不同于词头：{form!r}')
        aliases = phrase.setdefault('lookup_forms', [])
        if key not in aliases:
            aliases.append(key)
errata_senses = set()
for location, row in learning_rows('phrase-errata.jsonl'):
    sense_id = row.get('sense_id', '')
    phrase_id = sense_id.rpartition('.')[0]
    phrase = phrases_by_id.get(phrase_id)
    fields = {'pos', 'zh', 'zh_hant', 'en_short'}
    changes = {field: row[field] for field in sorted(fields & row.keys())}
    patterns = row.get('patterns')
    examples = row.get('examples_add')
    if (phrase is None or phrase['phrase'] != row.get('phrase') or sense_id in errata_senses
            or row.keys() - fields - {'phrase', 'sense_id', 'patterns', 'examples_add'}
            or not (changes or patterns or examples)
            or not all(isinstance(value, str) and value.strip() for value in changes.values())
            or ('zh' in changes) != ('zh_hant' in changes)
            or ('pos' in changes and changes['pos'] not in POS)
            or len(changes.get('en_short', '').split()) > 12
            or ('patterns' in row and not learning_strings(patterns))):
        die(f'{location} 无效或重复的短语勘误')
    if 'examples_add' in row:
        validate_learning_examples(examples, location)
    sense = next((s for s in phrase['senses'] if s['sense_id'] == sense_id), None)
    if sense is None:
        if sense_id != f'{phrase_id}.{len(phrase["senses"]) + 1}' or changes.keys() != fields or not examples:
            die(f'{location} 新义项需要连续 ID、完整释义和例句')
        sense = {'sense_id': sense_id, 'register': []}
        phrase['senses'].append(sense)
    sense.update(changes)
    if patterns:
        sense['patterns'] = patterns
    if examples:
        current = sense.setdefault('examples', [])
        if {ex['en'] for ex in current} & {ex['en'] for ex in examples}:
            die(f'{location} 例句已存在')
        current.extend(examples)
    errata_senses.add(sense_id)
del phrases_by_id

# ---------- 搭配层 ----------
out_col = []
for r in load('collocations.jsonl'):
    out_col.append({'id': 'c_' + slug(r['collocation']), 'collocation': r['collocation'], 'layer': 'collocation', 'pattern': r['pattern'],
                    'zh': zh_str(r['zh']), 'zh_hant': hant('c_' + slug(r['collocation']), zh_str(r['zh'])), 'headwords': r['headword'], 'confidence': r['confidence'],
                    'reviewed': r.get('review_status', '').startswith('reviewer'),
                    'meta': {'source': r['source'], 'review': r.get('review_status')}})
if len({r['id'] for r in out_col}) != len(out_col):
    die('搭配层 id 重复')

# ---------- 变形索引 ----------
known = core_words | {r['word'] for r in out_gloss}
out_inf = []
for r in load('inflections.jsonl'):
    f = r['form']
    lem = [{**l, 'lemma': canonical_map.get(l['lemma'], l['lemma'])}
           for l in r['lemmas'] if canonical_map.get(l['lemma'], l['lemma']) in known]
    if not lem or (f.isupper() and len(f) > 1 and all(l['lemma'].islower() for l in lem)):
        continue  # ECDICT 里全大写的重复形式（ACES → ace）
    out_inf.append({'form': f, 'lemmas': [{'lemma': l['lemma'], 'types': l['types']} for l in lem], 'is_headword': f in known})

inflections_by_form = {row['form']: row for row in out_inf}
edited_inflections = set()
for location, row in learning_rows('inflections-*.jsonl'):
    form, lemma, kind = row['form'], row['lemma'], row['type']
    if (set(row) != {'form', 'lemma', 'type'} or not form or form != ' '.join(form.lower().split())
            or lemma not in known or kind != 'plural' or (form, lemma) in edited_inflections):
        die(f'{location} 无效或重复的复数映射')
    edited_inflections.add((form, lemma))
    if form not in inflections_by_form:
        inflections_by_form[form] = {'form': form, 'lemmas': [], 'is_headword': form in known}
        out_inf.append(inflections_by_form[form])
    lemmas = inflections_by_form[form]['lemmas']
    match = next((item for item in lemmas if item['lemma'] == lemma), None)
    if match is None:
        lemmas.append({'lemma': lemma, 'types': [kind]})
    elif kind not in match['types']:
        match['types'] = sorted([*match['types'], kind])

# ---------- 查词键与别名 ----------
lookup = defaultdict(set)
for row in core + out_gloss + out_proper:
    lookup[row['word'].lower()].add((row['layer'], row['id']))
for row in core:
    if row.get('standard_form'):
        lookup[row['standard_form'].lower()].add(('core', row['id']))
for row in out_phr:
    for key in (row['phrase'].lower(), *row.get('lookup_forms', [])):
        lookup[key].add(('phrase', row['id']))
for row in out_col:
    lookup[row['collocation'].lower()].add(('collocation', row['id']))
ids = {row['word']: row['id'] for row in core + out_gloss}
for row in out_inf:
    lookup[row['form'].lower()].update(('inflection', ids[item['lemma']]) for item in row['lemmas'])

lookup_aliases = {}
for location, row in learning_rows('lookup-aliases-*.jsonl'):
    key, target = row['key'], row['target']
    if (set(row) != {'key', 'target'} or not key or key != ' '.join(key.lower().split())
            or len(lookup.get(target, ())) != 1 or target in lookup_aliases or key in lookup):
        die(f'{location} 别名与已有查词键冲突，或没有唯一目标：{key!r} → {target!r}')
    lookup[key] = lookup[target]
    lookup_aliases[key] = {'key': key, 'target': target, 'kind': 'reviewed'}

PUNCTUATION = {'-': '-‐‑', "'": "'’"}
TO_ASCII = str.maketrans({character: plain for plain, forms in PUNCTUATION.items() for character in forms})
equivalent_keys = defaultdict(list)
for key in lookup:
    normalized = normalize('NFC', key.translate(TO_ASCII))
    if normalized != key or normalize('NFD', key) != key or any(c in key for c in PUNCTUATION):
        equivalent_keys[normalized].append(key)

for normalized, keys in equivalent_keys.items():
    target = normalized if normalized in lookup else min(keys)
    if any(lookup[key] != lookup[target] for key in keys):
        continue  # 保留有不同命中的精确写法，不猜测其他写法的归属
    positions = [index for index, c in enumerate(normalized) if c in PUNCTUATION]
    # 限制混用标点组合的数量，避免长串产生指数级展开。
    choices = [PUNCTUATION[normalized[index]] for index in positions] if len(positions) <= 3 else []
    for replacement in product(*choices):
        characters = list(normalized)
        for index, character in zip(positions, replacement):
            characters[index] = character
        variant = ''.join(characters)
        for key in {variant, normalize('NFD', variant)}:
            if key not in lookup:
                lookup[key] = lookup[target]
                lookup_aliases[key] = {'key': key, 'target': target, 'kind': 'typographic'}

# ---------- 写文件 ----------
notes_path = ROOT / 'data/learning' / NOTES_NAME
synonym_groups = []
core_ids = {row['word']: row['id'] for row in core}
if notes_path.is_file():
    try:
        synonym_groups = list(read_jsonl(notes_path))
        issues = validate(synonym_groups, form_index(core_ids, out_inf))
    except (OSError, ValueError) as exc:
        die(str(exc))
    if issues:
        die('\n'.join(issues))
synonym_items = [
    (group['group_id'], core_ids[item['word']], index,
     item['word'], item['nuance_zh'], item['register'], item['collocation'],
     item['example_en'], item['example_zh'])
    for group in synonym_groups for index, item in enumerate(group['items'], 1)
]
(OUT / 'jsonl').mkdir(parents=True, exist_ok=True)
(OUT / 'csv').mkdir(exist_ok=True)
(OUT / 'wordlists').mkdir(exist_ok=True)


def wjsonl(name, rows):
    with open(OUT / 'jsonl' / name, 'w', encoding='utf-8', newline='\n') as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')


def wcsv(name, header, rows):
    with open(OUT / 'csv' / name, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


J = lambda x: ', '.join(x) if x else ''
wjsonl('core.jsonl', core); wjsonl('gloss.jsonl', out_gloss); wjsonl('proper.jsonl', out_proper)
wjsonl('phrases.jsonl', out_phr); wjsonl('collocations.jsonl', out_col); wjsonl('inflections.jsonl', out_inf)
wjsonl('lookup_aliases.jsonl', (lookup_aliases[key] for key in sorted(lookup_aliases)))
wjsonl(NOTES_NAME, synonym_groups)
wcsv('lookup_aliases.csv', ['key', 'target', 'kind'],
     [[key, lookup_aliases[key]['target'], lookup_aliases[key]['kind']] for key in sorted(lookup_aliases)])

wcsv('core.csv', ['id', 'word', 'standard_form', 'rank', 'zipf', 'zipf_source', 'sense_id', 'pos', 'zh', 'zh_hant', 'en_short', 'register', 'ipa_us', 'ipa_uk', 'syllables', 'level',
                  'exam_tags', 'word_family', 'spelling_variants', 'offensive', 'kid_safe', 'game_ok', 'confidence', 'review_status', 'sense_ipa_us', 'sense_ipa_uk', 'grammar_tag', 'list_tags'],
     [[r['id'], r['word'], r.get('standard_form', ''), r['rank'], r['zipf'], r['zipf_source'], s['sense_id'], s['pos'], s['zh'], s['zh_hant'], s['en_short'], J(s['register']), r['ipa_us'], r['ipa_uk'],
       r['syllables'], r['level'], J(r['exam_tags']), J(r['word_family']), J(r['spelling_variants']), r['offensive'] or '',
       int(r['kid_safe']), int(r['game_ok']), r['confidence'], r['review_status'], s.get('ipa_us'), s.get('ipa_uk'), s.get('grammar_tag'), J(r.get('list_tags'))]
      for r in core for s in r['senses']])
wcsv('gloss.csv', ['id', 'word', 'zipf', 'sense_id', 'pos', 'zh', 'zh_hant', 'register', 'kid_safe'],
     [[r['id'], r['word'], r['zipf'], s['sense_id'], s['pos'], s['zh'], s['zh_hant'], J(s['register']), int(r['kid_safe'])] for r in out_gloss for s in r['senses']])
wcsv('proper.csv', ['id', 'word', 'display', 'zipf', 'type', 'zh', 'zh_hant', 'note', 'note_hant', 'also_common'],
     [[r['id'], r['word'], r['display'], r['zipf'], n['type'], n['zh'], n['zh_hant'], n['note'], n['note_hant'], int(r['also_common'])] for r in out_proper for n in r['names']])
wcsv('phrases.csv', ['id', 'phrase', 'type', 'sense_id', 'pos', 'zh', 'zh_hant', 'en_short', 'register', 'level', 'kid_safe', 'confidence'],
     [[r['id'], r['phrase'], r['type'], s['sense_id'], s['pos'], s['zh'], s['zh_hant'], s['en_short'], J(s['register']), r['level'], int(r['kid_safe']),
       r['confidence']] for r in out_phr for s in r['senses']])
wcsv('collocations.csv', ['id', 'collocation', 'pattern', 'zh', 'zh_hant', 'headwords', 'confidence'],
     [[r['id'], r['collocation'], r['pattern'], r['zh'], r['zh_hant'], J(r['headwords']), r['confidence']] for r in out_col])
wcsv('examples.csv', ['sense_id', 'entry_id', 'word', 'en', 'zh', 'zh_hant'],
     [[s['sense_id'], r['id'], r['word'], e['en'], e['zh'], e['zh_hant']] for r in core for s in r['senses'] for e in s['examples']])
wcsv('phrase_examples.csv', ['sense_id', 'phrase_id', 'phrase', 'en', 'zh', 'zh_hant'],
     [[s['sense_id'], r['id'], r['phrase'], e['en'], e['zh'], e['zh_hant']]
      for r in out_phr for s in r['senses'] for e in s.get('examples', [])])
wcsv('phrase_lookup_forms.csv', ['phrase_id', 'phrase', 'form'],
     [[r['id'], r['phrase'], form] for r in out_phr for form in r.get('lookup_forms', [])])
wcsv('sense_patterns.csv', ['sense_id', 'entry_id', 'word', 'pattern'],
     [[s['sense_id'], r['id'], r.get('word', r.get('phrase')), pattern]
      for r in chain(core, out_phr) for s in r['senses'] for pattern in s.get('patterns', [])])
usage_rows = [(r['id'], r['word'], kind, r[kind]['zh'], r[kind]['zh_hant'])
              for r in core for kind in USAGE_KINDS if kind in r]
wcsv('usage_notes.csv', ['entry_id', 'word', 'kind', 'zh', 'zh_hant'], usage_rows)
group_meta = {g['group_id']: (g['pos'], g['core_diff_zh']) for g in synonym_groups}
wcsv('synonym_notes.csv',
     ['group_id', 'pos', 'core_diff_zh', 'entry_id', 'idx', 'word', 'nuance_zh',
      'register', 'collocation', 'example_en', 'example_zh'],
     ((group_id, *group_meta[group_id], *fields) for group_id, *fields in synonym_items))
wcsv('relations.csv', ['sense_id', 'entry_id', 'word', 'type', 'related'],
     [[s['sense_id'], r['id'], r['word'], t, x] for r in core for s in r['senses'] for t in ('synonym', 'antonym') for x in s[t + 's']])
wcsv('inflections.csv', ['form', 'lemma', 'types', 'is_headword'],
     [[r['form'], l['lemma'], J(l['types']), int(r['is_headword'])] for r in out_inf for l in r['lemmas']])

# 纯词表
by = defaultdict(list)
for r in core:
    for t in r['exam_tags']:
        by['exam-' + t].append(r['word'])
    for t in r.get('list_tags', []):
        by[t].append(r['word'])
    by['cefr-' + r['level']].append(r['word'])
    if r['game_ok'] and r['kid_safe']:
        by['game-kid-safe'].append(r['word'])
for k, ws in by.items():
    (OUT / 'wordlists' / f'{k}.txt').write_text('\n'.join(ws) + '\n', encoding='utf-8', newline='\n')

# SQLite
db = OUT / 'open-learner-dict.sqlite'
db.unlink(missing_ok=True)
con = sqlite3.connect(db)
con.executescript('''
CREATE TABLE entries(id TEXT PRIMARY KEY, word TEXT NOT NULL, standard_form TEXT, layer TEXT NOT NULL, rank INTEGER, zipf REAL, zipf_source TEXT, ipa_us TEXT, ipa_uk TEXT,
  syllables TEXT, level TEXT, exam_tags TEXT, word_family TEXT, spelling_variants TEXT, affixes TEXT, inflections TEXT, offensive TEXT,
  kid_safe INTEGER, game_ok INTEGER, confidence TEXT, reviewed INTEGER, review_status TEXT, list_tags TEXT);
CREATE TABLE senses(sense_id TEXT PRIMARY KEY, entry_id TEXT NOT NULL, idx INTEGER, pos TEXT, zh TEXT, zh_hant TEXT,
  en_short TEXT, register TEXT, ipa_us TEXT, ipa_uk TEXT, grammar_tag TEXT);
CREATE TABLE examples(sense_id TEXT NOT NULL, idx INTEGER, en TEXT NOT NULL, zh TEXT, zh_hant TEXT);
CREATE TABLE sense_patterns(sense_id TEXT NOT NULL, idx INTEGER, pattern TEXT NOT NULL, PRIMARY KEY(sense_id, idx));
CREATE TABLE usage_notes(entry_id TEXT NOT NULL REFERENCES entries(id),
  kind TEXT NOT NULL CHECK(kind IN ('usage_tip', 'synonym_note')),
  zh TEXT NOT NULL, zh_hant TEXT NOT NULL, PRIMARY KEY(entry_id, kind));
CREATE TABLE sense_relations(sense_id TEXT NOT NULL, type TEXT NOT NULL, idx INTEGER, related TEXT NOT NULL);
CREATE TABLE synonym_groups(group_id TEXT PRIMARY KEY, pos TEXT NOT NULL, core_diff_zh TEXT NOT NULL);
CREATE TABLE synonym_items(group_id TEXT NOT NULL REFERENCES synonym_groups(group_id),
  entry_id TEXT NOT NULL REFERENCES entries(id), idx INTEGER NOT NULL, word TEXT NOT NULL,
  nuance_zh TEXT NOT NULL, register TEXT NOT NULL, collocation TEXT NOT NULL,
  example_en TEXT NOT NULL, example_zh TEXT NOT NULL, PRIMARY KEY(group_id, idx), UNIQUE(group_id, entry_id));
CREATE TABLE proper(id TEXT PRIMARY KEY, word TEXT NOT NULL, display TEXT, zipf REAL, also_common INTEGER, confidence TEXT);
CREATE TABLE proper_names(proper_id TEXT NOT NULL, idx INTEGER, type TEXT, zh TEXT, zh_hant TEXT, note TEXT, note_hant TEXT);
CREATE TABLE phrases(id TEXT PRIMARY KEY, phrase TEXT NOT NULL, type TEXT, level TEXT, kid_safe INTEGER, confidence TEXT);
CREATE TABLE phrase_senses(sense_id TEXT PRIMARY KEY, phrase_id TEXT NOT NULL, idx INTEGER, pos TEXT, zh TEXT, zh_hant TEXT, en_short TEXT, register TEXT);
CREATE TABLE collocations(id TEXT PRIMARY KEY, collocation TEXT NOT NULL, pattern TEXT, zh TEXT, zh_hant TEXT, confidence TEXT);
CREATE TABLE collocation_headwords(collocation_id TEXT NOT NULL, headword TEXT NOT NULL);
CREATE TABLE inflections(form TEXT NOT NULL, lemma TEXT NOT NULL, types TEXT, is_headword INTEGER);
CREATE TABLE lookup(key TEXT NOT NULL, layer TEXT NOT NULL, id TEXT NOT NULL);
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
''')
js = lambda x: json.dumps(x, ensure_ascii=False)
con.executemany('INSERT INTO entries VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                [(r['id'], r['word'], r.get('standard_form'), 'core', r['rank'], r['zipf'], r['zipf_source'], r['ipa_us'], r['ipa_uk'], r['syllables'], r['level'], js(r['exam_tags']),
                  js(r['word_family']), js(r['spelling_variants']), js(r['affixes']), js(r['inflections']), r['offensive'], int(r['kid_safe']),
                  int(r['game_ok']), r['confidence'], 1, r['review_status'], js(r.get('list_tags', []))) for r in core] +
                [(r['id'], r['word'], None, 'gloss', None, r['zipf'], r['zipf_source'], None, None, None, None, '[]', '[]', '[]', '[]', '{}', None, int(r['kid_safe']),
                  None, 'low', 0, None, '[]') for r in out_gloss])
con.executemany('INSERT INTO senses VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                [(s['sense_id'], r['id'], i, s['pos'], s['zh'], s.get('zh_hant'), s.get('en_short'), js(s['register']),
                  s.get('ipa_us'), s.get('ipa_uk'), s.get('grammar_tag'))
                 for r in core + out_gloss for i, s in enumerate(r['senses'], 1)])
con.executemany('INSERT INTO examples VALUES(?,?,?,?,?)',
                [(s['sense_id'], i, e['en'], e['zh'], e['zh_hant'])
                 for r in core + out_phr for s in r['senses'] for i, e in enumerate(s.get('examples', []), 1)])
con.executemany('INSERT INTO sense_patterns VALUES(?,?,?)',
                [(s['sense_id'], i, pattern) for r in chain(core, out_phr) for s in r['senses']
                 for i, pattern in enumerate(s.get('patterns', []), 1)])
con.executemany('INSERT INTO usage_notes VALUES(?,?,?,?)',
                ((entry_id, kind, zh, zh_hant) for entry_id, _, kind, zh, zh_hant in usage_rows))
con.executemany('INSERT INTO synonym_groups VALUES(?,?,?)',
                ((group_id, *fields) for group_id, fields in group_meta.items()))
con.executemany('INSERT INTO synonym_items VALUES(?,?,?,?,?,?,?,?,?)', synonym_items)
con.executemany('INSERT INTO sense_relations VALUES(?,?,?,?)',
                [(s['sense_id'], t, i, x) for r in core for s in r['senses'] for t in ('synonym', 'antonym') for i, x in enumerate(s[t + 's'], 1)])
con.executemany('INSERT INTO proper VALUES(?,?,?,?,?,?)', [(r['id'], r['word'], r['display'], r['zipf'], int(r['also_common']), r['confidence']) for r in out_proper])
con.executemany('INSERT INTO proper_names VALUES(?,?,?,?,?,?,?)', [(r['id'], i, n['type'], n['zh'], n['zh_hant'], n['note'], n['note_hant']) for r in out_proper for i, n in enumerate(r['names'], 1)])
con.executemany('INSERT INTO phrases VALUES(?,?,?,?,?,?)', [(r['id'], r['phrase'], r['type'], r['level'], int(r['kid_safe']), r['confidence']) for r in out_phr])
con.executemany('INSERT INTO phrase_senses VALUES(?,?,?,?,?,?,?,?)',
                [(s['sense_id'], r['id'], i, s['pos'], s['zh'], s['zh_hant'], s['en_short'], js(s['register'])) for r in out_phr for i, s in enumerate(r['senses'], 1)])
con.executemany('INSERT INTO collocations VALUES(?,?,?,?,?,?)', [(r['id'], r['collocation'], r['pattern'], r['zh'], r['zh_hant'], r['confidence']) for r in out_col])
con.executemany('INSERT INTO collocation_headwords VALUES(?,?)', [(r['id'], h) for r in out_col for h in r['headwords']])
con.executemany('INSERT INTO inflections VALUES(?,?,?,?)', [(r['form'], l['lemma'], J(l['types']), int(r['is_headword'])) for r in out_inf for l in r['lemmas']])
con.executemany('INSERT INTO lookup VALUES(?,?,?)',
                ((key, layer, entry_id) for key in sorted(lookup) for layer, entry_id in sorted(lookup[key])))
con.executescript('''
CREATE INDEX idx_entries_word ON entries(word COLLATE NOCASE); CREATE INDEX idx_entries_rank ON entries(rank);
CREATE INDEX idx_senses_entry ON senses(entry_id); CREATE INDEX idx_lookup_key ON lookup(key);
CREATE INDEX idx_synonym_items_entry ON synonym_items(entry_id);
CREATE INDEX idx_phrases_phrase ON phrases(phrase COLLATE NOCASE); CREATE INDEX idx_psenses ON phrase_senses(phrase_id);
CREATE INDEX idx_colhw ON collocation_headwords(headword); CREATE INDEX idx_infl ON inflections(form COLLATE NOCASE);
CREATE INDEX idx_pnames ON proper_names(proper_id); CREATE INDEX idx_examples ON examples(sense_id); CREATE INDEX idx_rel ON sense_relations(sense_id); CREATE INDEX idx_rel_word ON sense_relations(related COLLATE NOCASE);
''')
counts = {'core': len(core), 'core_senses': sum(len(r['senses']) for r in core), 'gloss': len(out_gloss), 'proper': len(out_proper),
          'phrases': len(out_phr), 'collocations': len(out_col), 'inflections': len(out_inf),
          'examples': sum(len(s['examples']) for r in core for s in r['senses']),
          'phrase_examples': sum(len(s.get('examples', [])) for r in out_phr for s in r['senses']),
          'phrase_lookup_forms': sum(len(r.get('lookup_forms', [])) for r in out_phr),
          'lookup_aliases': len(lookup_aliases),
          'usage_note_entries': len(usage_entry_ids), 'usage_notes': len(usage_rows),
          'synonym_groups': len(synonym_groups),
          'synonym_headwords': len({item[1] for item in synonym_items}),
          'grammar_tagged_senses': sum(grammar_counts.values()),
          'sense_patterns': sum(len(s.get('patterns', [])) for r in chain(core, out_phr) for s in r['senses']),
          'thesaurus_senses': n_th}
con.executemany('INSERT INTO meta VALUES(?,?)', [('version', VERSION), ('license', 'CC BY-SA 4.0')] + [(k, str(v)) for k, v in counts.items()])
con.commit(); con.execute('VACUUM'); con.close()

# 清单
files = {}
for p in sorted(OUT.rglob('*')):
    if p.is_file() and p.name != 'MANIFEST.json' and p.relative_to(OUT).parts[0] != 'exports':
        files[p.relative_to(OUT).as_posix()] = {'bytes': p.stat().st_size, 'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}
stats = {'core_confidence': dict(Counter(r['confidence'] for r in core)), 'core_review_status': dict(Counter(r['review_status'] for r in core)),
         'grammar_tags': dict(sorted(grammar_counts.items())),
         'core_level': dict(Counter(r['level'] for r in core)), 'phrase_type': dict(Counter(r['type'] for r in out_phr)),
         'phrase_level': dict(Counter(r['level'] for r in out_phr)), 'collocation_pattern': dict(Counter(r['pattern'] for r in out_col)),
         'zh_hant_reviewed': len(HANT),
         'list_tags': dict(sorted(Counter(tag for row in core for tag in row.get('list_tags', [])).items())),
         'examples_filled': sum(1 for r in core for s in r['senses'] if s.get('examples'))}
(OUT / 'MANIFEST.json').write_text(json.dumps({'name': 'open-learner-dict', 'version': VERSION, 'license': 'CC BY-SA 4.0',
                                               'counts': counts, 'stats': stats, 'files': files}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print(f'  定向修正 {n_fix} 条，勘误 {n_err} 条，词频估计 {n_est} 条')
print(f'✓ release/{VERSION}：' + '，'.join(f'{k} {v}' for k, v in counts.items()))
print('  文件：' + '，'.join(f'{k} {v["bytes"] / 1e6:.1f}MB' for k, v in files.items() if v['bytes'] > 2e6))
