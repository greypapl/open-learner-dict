# 数据说明 · open-learner-dict

本文说明发布包里每个文件、每个字段的含义。发布包由 `scripts/release.py` 生成，位于 `release/<版本>/`。

## 1. 先看这里：该用哪个文件

| 你要做什么 | 用哪个文件 |
|---|---|
| 在应用里查词（推荐） | `open-learner-dict.sqlite`，先查 `lookup` 表 |
| 用表格软件或脚本看数据 | `csv/*.csv`（UTF-8 带 BOM，Excel 可直接打开） |
| 要完整字段、自己处理 | `jsonl/*.jsonl`（每行一个 JSON 对象） |
| 只要词表 | `wordlists/*.txt`（每行一个词） |

所有文件内容相同，只是格式不同。`MANIFEST.json` 里有版本号、各层条数和每个文件的 sha256。

## 2. 六个层

词库分层存放，**可信度不同，不要混用而不加区分**。每条数据都有 `layer`、`confidence`、`reviewed` 三个字段。

| 层 | 文件 | 内容 | 怎么来的 | confidence |
|---|---|---|---|---|
| core | core | 主词典：释义、音标、音节、词族、级别 | Opus 写 → Opus 审 → 有分歧由 Fable 仲裁 | high / low |
| gloss | gloss | 冷僻词：只有一行中文简释 | Sonnet / Opus 写 → Opus 审一轮（召回偏低） | low |
| proper | proper | 专名：地名、人名、品牌、机构缩写的中文名 | Sonnet 写 → Opus 审一轮 → Fable / Gemini 4 Neon 审二轮 | medium |
| phrase | phrases | 短语动词、习语、固定短语、分写复合词 | Opus / Sonnet 写 → Opus 审 | medium / low |
| collocation | collocations | 强搭配（make a decision、heavy rain） | Sonnet 写 → Opus 审 | medium |
| — | inflections | 变形索引：went → go | 脚本生成 | — |

- `confidence=high`：常用词，写手和审核一致。`low`：罕见词、专业词，或模型自己标了没把握。主词典里 zipf 较低的词统一为 low。
- 词条由多模型交叉审校生成，详细抽检指标见 `reports/quality-<版本>.md`。
- 给儿童或游戏用：core 用 `kid_safe` 和 `game_ok` 筛；其他层用 `kid_safe`。

## 3. 查词流程（SQLite）

```sql
-- 先在应用里转 Unicode 小写、去掉两端空白、将连续空白合并为一个空格
SELECT layer, id FROM lookup WHERE key = :key;
-- layer = core / gloss      → entries + senses（id 是 entries.id）
-- layer = inflection         → id 是原词的 entries.id（went → go 的 id）
-- layer = proper             → proper + proper_names
-- layer = phrase             → phrases + phrase_senses
-- layer = collocation        → collocations

SELECT e.word, COALESCE(s.ipa_us, e.ipa_us) AS ipa_us,
       COALESCE(s.ipa_uk, e.ipa_uk) AS ipa_uk, e.level, s.pos, s.zh, s.en_short
FROM entries e JOIN senses s ON s.entry_id = e.id
WHERE e.id = :id ORDER BY s.idx;

-- 义项的同义词 / 反义词
SELECT type, related FROM sense_relations WHERE sense_id = :sense_id ORDER BY type, idx;
-- 反查：哪些义项把 quick 列为同义词
SELECT sense_id FROM sense_relations WHERE related = 'quick' AND type = 'synonym';

-- 义项的例句（前 1 万名和 A1–C1 的词都有）
SELECT en, zh, zh_hant FROM examples WHERE sense_id = :sense_id ORDER BY idx;

-- 主词典义项的常用句型（学习增补）
SELECT pattern FROM sense_patterns WHERE sense_id = :sense_id ORDER BY idx;

-- 主词条的易错提醒和近义词辨析（preview.8 起）
SELECT kind, zh, zh_hant FROM usage_notes WHERE entry_id = :id ORDER BY kind;

-- 同义词辨析组。由任意组员的 entry_id 取回该组所有成员，按编排顺序显示。
SELECT g.group_id, g.pos, g.core_diff_zh, i.word, i.nuance_zh, i.register,
       i.collocation, i.example_en, i.example_zh
FROM synonym_items q JOIN synonym_groups g ON g.group_id = q.group_id
JOIN synonym_items i ON i.group_id = g.group_id
WHERE q.entry_id = :id ORDER BY g.group_id, i.idx;

-- 义项的名词可数性与动词及物性（preview.9 起）
SELECT sense_id, pos, grammar_tag FROM senses WHERE entry_id = :id ORDER BY idx;

-- 某个词的短语和搭配
SELECT phrase FROM phrases WHERE phrase LIKE 'give %';
SELECT c.collocation, c.zh FROM collocation_headwords h JOIN collocations c ON c.id = h.collocation_id WHERE h.headword = 'decision';
```

### 同义词辨析组（v1.2.0）

编写源在 `data/learning/synonym_notes.jsonl`。每行是一个有稳定 `group_id` 的辨析组，包含词性范围、简体核心区别、2–5 个主词头（`words`）及相应条目（`items`）。各条目包含简体用法说明、语体标签、英文搭配和英汉例句。同一个词可在不同语义维度的多个组出现。此数据与词条的 `synonym_note` 短提醒、义项的 `synonyms` 同义词列表并存。

发布包提供同结构的 `jsonl/synonym_notes.jsonl`、每组员一行的 `csv/synonym_notes.csv`、SQLite `synonym_groups` 和 `synonym_items`。MDX 纯英英模式保留组员、词性、搭配与英文例句。MDX 和 StarDict 两种中文版本里的这项新增内容均采用源数据的简体中文。

语体使用统一标签，包括「通用」「偏正式」「正式」「书面」「口语」、英式或美式标签及明确的专业领域标签。核心区别至少 20 字。现有组补入新成员时沿用原 `group_id`。

独立质检命令：

```powershell
.\.venv\Scripts\python.exe -X utf8 -I scripts/validate_synonym_notes.py --release-dir release/1.2.0
```

同一个 key 可能命中多层（`left` 既是 core 词条，也是 leave 的变形），应用应把它们都展示出来。
学习增补预览版的 SQLite 与 MDX 均索引 `standard_form`，例如查 `ice cream` 可以命中词头 `ice-cream`。

从 `1.0.0-learning-preview.5` 起，`jsonl/lookup_aliases.jsonl` 和 `csv/lookup_aliases.csv` 提供 `key`（别名）、`target`（目标查词键）、`kind`（`reviewed` 或 `typographic`）。SQLite 已把别名展开到 `lookup`，MDX 使用相同映射跳转到原页面。精确键优先，遇到等价写法已有不同目标时保留各精确键。

- `reviewed` 记录经核对的写法，如 `café → cafe`、`Kyōto → Kyoto` 和 `picked me up → pick up`。维护源位于 `data/learning/lookup-aliases-*.jsonl`，目标使用小写查词键。
- `typographic` 支持普通连字符、U+2010 连字符、U+2011 不换行连字符，以及直撇号和 U+2019 弯撇号。同一键至多三个此类标点时支持混用。预组和分解形式的重音都可命中已收录写法，重音本身会保留。
- 经核对的复数补充记录在 `data/learning/inflections-*.jsonl`，随原变形索引导出。例如 `axes` 对应 `ax`、`axe` 和 `axis`，语境用于判断所需义项。

上面的读音查询适用于 `1.0.0-dev` 及学习增补预览版的 SQLite 格式。查询 `v0.10.0` 时使用 `entries.ipa_us` 和 `entries.ipa_uk`。

## 4. core：主词典字段

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | string | 稳定 ID（`w` + 6 位数字），不会复用 |
| `word` | string | 词头，保留大小写（`Monday`、`USB`） |
| `standard_form` | string，可选 | 只有词头不是词典标准写法时才有，给出标准写法（`living-room` → `living room`）。约 800 条 |
| `rank` | int | 按 `zipf` 从高到低的名次，1 起 |
| `zipf` | number | wordfreq zipf 频率（约 0–8；≥ 4 属常用，< 2 很罕见）。0 表示 wordfreq 没有数据 |
| `zipf_source` | `wordfreq` \| `level-estimate` \| `coca-estimate` | 约 430 个词的 wordfreq 频率虚高，改用估计值（都不高于原值），排名只能作参考：① 带连字符或空格的词（约 340 个，如 `so-so`、`well-being`），wordfreq 会拆开算 → 同级别单词 zipf 的中位数（`level-estimate`）；② 和人名、品牌、动词变形同形的词（97 个，如 `john`、`cooper`、`trying` 的形容词义），wordfreq 统计的主要是人名或动词用法 → 按 ECDICT 的 COCA 词频推算（`coca-estimate`），COCA 没有数据的人名同形词用同级别中位数。修正表在 `data/zipf-overrides.tsv`，可以手改。简释层同样有这个字段，按 C2 中位数封顶 |
| `ipa_us` / `ipa_uk` | string | 宽式 IPA，不带斜杠。`ipa_us_source`：`cmu`（来自 CMUdict）或 `model`（模型写） |
| `syllables` | string | 拼写的音节切分，用 `·` 分隔 |
| `stress` | int[] \| null | 各音节重音（1 主、2 次、0 无），只有 CMUdict 有的词才有 |
| `senses[]` | array | 主体义项按预计的现代常用度排序。学习增补可追加遗漏义项，新增义项分配新的 ID |
| `senses[].sense_id` | string | 稳定义项 ID（`<id>.<序号>`） |
| `senses[].pos` | string | `n. v. adj. adv. prep. conj. pron. det. int. num. aux. abbr. part.`。`part.` 表示助词，例如不定式标记 `to` |
| `senses[].ipa_us` / `ipa_uk` | string，各自可选 | 自 `1.0.0-dev` 起，异音词该义项的宽式 IPA，不带斜杠。每种口音独立回退到同名词头字段 |
| `senses[].grammar_tag` | string，可选 | 自 `preview.9` 起，主词条名词和动词义项的语法细标 |
| `senses[].zh` | string | 中文释义，1–4 个近义表达，用 `, ` 分隔 |
| `senses[].zh_hant` | string | 繁体中文（台湾用词）。来源见第 5.1 节 |
| `senses[].en_short` | string | 英文简释，≤ 12 词 |
| `senses[].register` | string[] | `formal informal slang dated literary uk us offensive-mild offensive-strong domain:<领域>` |
| `senses[].examples` | array | 例句 `[{en, zh, zh_hant}]`。v0.10.0 覆盖前 10,000 名和全部 A1–C1 词，共 29,034 句。学习增补允许同一义项新增多条例句。无例句的义项为空数组 |
| `senses[].patterns` | string[]，可选 | 该义项的英文句型或固定搭配，如 `charge someone for something`。CSV 见 `sense_patterns.csv`，SQLite 见 `sense_patterns` |
| `senses[].synonyms` / `antonyms` | string[] | 按义项的同义词（最多 4 个）和反义词（最多 2 个），**前 1 万名和全部 A1–C1 的词**都做了（28,912 个义项，其中 21,257 个有同义词、7,905 个有反义词；没有合适的就留空，如 giraffe、代词）。每一项都保证是本词典里的词条或短语，可以直接链接。模型撰写、另一模型审核（改 361 条）。CSV 在 `csv/relations.csv`，SQLite 在 `sense_relations` 表 |
| `usage_tip` / `synonym_note` | object，各自可选 | 词条级的易错提醒与近义词辨析，各含 `zh` 和 `zh_hant` 两套文本 |
| `inflections` | object | `plural past past_participle present_participle third_person comparative superlative` |
| `spelling_variants` | string[] | 同一个词的其他拼写（colour ↔ color） |
| `word_family` | string[] | 同词族的常用派生词，最多 6 个 |
| `affixes` | string[] | 可辨认的标准前后缀（`un-`、`-ness`） |
| `level` | string | CEFR A1–C2，**模型估计值**（`level_estimated` 恒为 true） |
| `exam_tags` | string[] | `zk` 中考、`gk` 高考、`cet4`、`cet6`、`ky` 考研。来自 ECDICT 的标签 |
| `list_tags` | string[]，可选 | 自 1.1.0 起，`ngsl`、`nawl` 分别对应官方 NGSL 1.2、NAWL 1.2。JSONL 缺字段表示未命中，CSV 为逗号分隔文本，SQLite `entries.list_tags` 为 JSON 数组 |
| `offensive` | null \| `mild` \| `strong` | 冒犯程度 |
| `kid_safe` | bool | false = 不宜儿童（冒犯、色情、毒品、暴力） |
| `game_ok` | bool | false = 不适合拼词类游戏（缩写、专有名词、带连字符或撇号） |
| `confidence` | `high` \| `low` | 见第 2 节 |
| `review_status` | `agreed` \| `arbitrated` \| `disputed` | 写手审核一致 / 经仲裁 / 仍有分歧（只保留双方都同意的义项） |
| `meta` | object | 生产记录：模型、提示词版本、审核说明。应用可以忽略 |

首批覆盖 92 个多词性异音词的 293 个义项。发布脚本从 `data/sense-ipa.jsonl` 按 `sense_id` 应用标注，并核对词头和词性。以 CMUdict 的多读音词为筛选线索，再对照本库义项的含义逐条分配读音。例如 `record` 可按名词和动词区分，`lead` 的「领先地位」和「铅」则同为名词。标注为每种口音选一个宽式读音。本批只标注词典义项，`read` 的过去式读音属于词形变化。部分读音与词性对照参考 Cambridge 的发音页。[record](https://dictionary.cambridge.org/pronunciation/english/record) · [content](https://dictionary.cambridge.org/pronunciation/english/content) · [intern](https://dictionary.cambridge.org/pronunciation/english/intern)

在 `csv/core.csv` 中，义项音标是 `sense_ipa_us` 和 `sense_ipa_uk` 两列，缺值为空。在 SQLite 中，义项音标是 `senses.ipa_us` 和 `senses.ipa_uk`，缺值为 `NULL`。词头字段仍提供默认读音。

NGSL 和 NAWL 的词表成员以稳定 `entry_id` 记录在 `data/learning/wordlist-tags.jsonl`。官方词头按大小写无关的完整拼写匹配 `word`，找不到时再查 `standard_form`。`wordlists/ngsl.txt` 和 `wordlists/nawl.txt` 依主词典词频排序。NGSL 命中 2,805/2,809，未匹配 `I`、`north`、`conservative`、`criteria`。NAWL 命中 952/957，未匹配 `multi`、`neo`、`non`、`pre`、`trans`。署名与许可见 [NOTICE.md](../NOTICE.md)。

从 `1.0.0-learning-preview.8` 起，`data/learning/usage_notes.jsonl` 按 `entry_id` 和 `word` 维护词条级用法增补。每行至少有一项，发布时合并到 `jsonl/core.jsonl`。CSV `usage_notes.csv` 和 SQLite `usage_notes` 每行存一种提示，`kind` 为 `usage_tip` 或 `synonym_note`。同一词条可以同时有两种提示。MDX 的提示卡随词条切换简繁。

语法细标由 `data/learning/grammar_tags.jsonl` 增量提供，以 `sense_id` 关联，用 `word` 与 `pos` 校验。名词可用 `C`（可数）、`U`（不可数）、`C,U`（同一义项两种用法）、`pl.`（常用复数）、`sing.`（常用单数）。动词可用 `vt.`（及物）、`vi.`（不及物）、`vt.,vi.`（同一义项两种用法）、`link v.`（系动词）。

带这些标记的义项会在 MDX 义项序号右侧显示胶囊。CSV `core.csv` 和 SQLite `senses` 均使用 `grammar_tag` 列，缺标处分别为空字段和 `NULL`。从 `preview.10` 起，标注覆盖词频前 10,000 个主词条中的 `n.` 和 `v.` 义项。英语中同一个词可以按义项或语境有不同用法，例如 `fish` 指动物时为 `C`，指鱼肉时为 `U`。部分现有义项的释义涵盖多种用法，语法标记以该义项的典型例句为准。介词后的名词属于介词宾语，例如 `arrive at a decision` 仍标 `vi.`。 [名词可数性](https://dictionary.cambridge.org/us/grammar/british-grammar/nouns-countable-and-uncountable) · [动词与宾语](https://dictionary.cambridge.org/grammar/british-grammar/transitive-verbs)

## 5. 其他层字段

**gloss**：`id`、`word`、`zipf`、`senses[]`（`sense_id`、`pos`、`zh`、`register`）、`kid_safe`。没有音标、英文释义和级别。`id` 以 `x_` 开头的是整理专名层和短语层时顺带补的普通词（如 `double-check`）。

**proper**：`id`（`p_…`）、`word`（小写）、`display`（正常大小写写法）、`zipf`、`names[]`（`type`、`zh`、`note`）、`also_common`（true 表示它同时是个普通词）。
`type`：`place person brand org abbr work people religion event other`。中文名是大陆通行译名。已知问题：`display` 不含重音符（如 `L'Oreal`）。

**phrases**：`id`（`ph_…`）、`phrase`、`type`、`senses[]`（同 core，但没有 synonyms 等）、`level`、`kid_safe`。
`type`：`phrv` 短语动词、`idiom` 习语、`phrase` 固定短语、`compound` 分写复合词。短语里 `sb` / `sth` / `one's` 表示可替换的位置。短语没有词频数据，排序请用 `level`。

学习增补提供可选 `senses[].examples`，按短语义项 ID 存入 SQLite 的 `examples` 表，单独导出到 `csv/phrase_examples.csv`。可选 `lookup_forms[]` 收录逐条核对的原文写法，如 `gave up`、`pick me up`。SQLite 的 `lookup` 表和 MDX 都可用这些写法反查。同一写法可以有多个命中。CSV 映射见 `csv/phrase_lookup_forms.csv`。

截至 `preview.16`，A1–B2 全部 5,643 条短语的每个义项均有英文例句及简体、台湾繁体译文。阶段 4 补齐原先缺例句的 5,343 条短语，按等级存入 `data/learning/phrase-cefr-{a1,a2,b1,b2}.jsonl`。常见动词变形和使用具体宾语的写法可反查，例如 `broke up`、`caught up with` 和 `stood up to`。

**collocations**：`id`（`c_…`）、`collocation`、`pattern`、`zh`、`headwords[]`（这条搭配挂在哪些词头下）。
`pattern`：`v+n adj+n n+n adv+adj v+adv adv+v v+prep adj+prep n+prep n+v`。

**inflections**：`form`、`lemmas[]`（`lemma`、`types[]`）、`is_headword`（这个形式本身是否也是词条，如 `left`、`saw`）。`types` 除了 core 的七种，还有 `present`（are → be）和 `archaic`（hath → have）。少数由规则推出的 `-s` 形式只记 `plural`，没有区分第三人称单数。

### 5.1 繁体中文（`zh_hant`）

所有层都有 `zh_hant`（专名层还有 `note_hant`），目标是台湾华语的写法和用词。

- **主词典前 3 万名、短语层、搭配层、专名层**：先自动转换，再由模型逐条按上下文校对台湾用词和译名（軟體、馬鈴薯、優格、歐巴馬、雪梨、賓士）。约 7.8 万条，其中模型改了约 4,000 条。
- **主词典 3 万名以后、简释层**：只做字形转换（OpenCC `s2tw`），加一张无歧义的台湾用词表（`data/hant-terms.tsv`，约 75 个词）。专业术语的台湾说法（如化学、医学名词）可能没有转对。
- 没有用 OpenCC 的词组转换模式（`s2twp`）做最终结果，因为它会把「窗口」「类型」这类普通词误转成电脑术语。
- **例句译文**：先做字形转换加用词表，再由模型逐句校对（2.9 万句，改了 1,604 句：分词误转如「英國曆史」→「歷史」、「遊了」→「游了」，以及台湾用词如 樂隊→樂團、計劃→計畫、酒店→飯店、發動機→引擎）。
- 香港用词没有单独处理。

## 6. 已知局限

- 没有人工校对；级别、冒犯程度都是模型判断。
- 发现的错误记在 `data/errata.jsonl`，每次发布时自动应用。
- 例句覆盖前 1 万名和全部 A1–C1 的主词条，以及全部 A1–B2 的短语。短语反查使用已有词头和已收录的原文写法。同义词和反义词覆盖前 1 万名及 A1–C1。音频可用第 7.2 节的脚本单独构建。
- gloss 层经过一轮 Opus 审核（`reviewed=true`，改 423 条、删 14 个拼写错误的词头），但审核偏保守：独立抽检查出的 12 条错误里它只主动改到 7 条（其余 5 条是人工按抽检结果补改的），所以估计仍有约 2–3% 的冷僻术语译名不准，`confidence` 仍为 low，建议在界面上标明「仅供参考」。proper 层经过两轮审核（`reviewed=true`，`meta.review = "proper-review-v2"`，`confidence = medium`，共 12,928 条）：第一轮（Opus）改了 363 个名字、补了 20 多个主要义项、修 39 个写法、删 23 个冗余复数；第二轮（P01–P06 由 Fable、P07–P09 由 Gemini 4 Neon 按更严口径复审）又改/增了 539 个名字（其中大陆译名变 165 个，并集中修正台湾译名与繁简误转）、修 4 个写法、删 3 条非专名/切词残片（`p_oreal`、`p_pipa`、`p_bodhisattvas`）。少数知名品牌的中文/台湾译名栏保留拉丁原名（如 YouTube、Instagram、JCB）。
- `zh` 是大陆用语和译名（软件、奥巴马）；台湾用语见 `zh_hant`。
- 主词典 86,851 条里约 7.2 万条是 C2 级的罕见词，学习类应用通常只需要 `rank` 靠前或 `level` ≤ C1 的部分。

## 7. 导出 MDX 和 Anki

在仓库根目录运行以下 PowerShell 命令。省略 `--release-dir` 时读取 `release/1.0.0/`。产物默认放在对应版本的 `exports/`。

```powershell
.venv\Scripts\python.exe -X utf8 -I -m pip install mdict-utils==1.3.14 genanki==0.13.1
.venv\Scripts\python.exe -X utf8 -I scripts/export_mdx.py --release-dir release/1.1.0
.venv\Scripts\python.exe -X utf8 -I scripts/export_anki.py --release-dir release/1.1.0 --export-suite
```

- 将 `open-learner-dict.mdx` 加入支持 MDX 2.0 的词典应用，并将同名 `.css` 放在同一目录。词典包含主词典、简释、专名、短语、搭配和变形索引。卡片默认显示简体，可用卡片上的按钮切换至台湾繁体。查 `left` 可同时看到词条和原形链接，查 `went` 可跳转到 `go`。
- 在 Anki 中用「文件 → 导入」打开所需的 `.apkg`。1.1.0 的 `--export-suite` 生成 16 份独立牌组，包括中考、高考、四级、六级、考研，A1 至 C1 各一级，高频前 3,000、高频前 10,000 简繁各一份，A1–B2 核心短语，以及 NGSL、NAWL。旧发布目录仍可按原词表导出。
- 单词卡正面显示词头和等级标签，背面显示读音、分义项释义、句型、双语例句及可用的语法细标和用法提示。短语卡正面显示短语、CEFR 和类型，背面显示双语释义、双语例句及可用的常见变形与写法。两类卡片均适配夜间模式。单独导出时可用 `--chinese hant` 更新同一组笔记的中文字段。
- 加上 `--split-exams` 会同时生成 `open-learner-dict-{zk,gk,cet4,cet6,ky}.apkg`，每份收录对应 `wordlists/exam-*.txt` 的全部词。不同牌组的笔记和复习进度独立，同一个词可能在多份牌组里出现。`--output` 可自定高频包文件名，考试包写入同一目录。`--limit 0`、`--level A1 --level A2`、`--kid-safe` 只筛选高频牌组。
- 用 `--deck-name "CEFR A1" --output a1.apkg --level A1 --limit 0` 导出独立的 A1 专项牌组。更新同一专项时沿用 `--deck-name`，可保留笔记标识和复习进度。

导出数据沿用 CC BY-SA 4.0，文件内含来源与许可。

### 7.1 学习增补与查词评测

学习增补记录在 `data/learning/core-*.jsonl` 和 `data/learning/phrase-*.jsonl`。发布脚本核对义项 ID 与词头，应用双轨释义、例句、句型和短语反查写法。新增义项使用词头下一个未用的连续序号。

短语勘误在其他短语增补之后读取 `data/learning/phrase-errata.jsonl`。更新中文释义时同时提供简体与繁体，附加例句使用 `examples_add`。短语义项的 `patterns` 与主词典句型一起导出到 `sense_patterns.csv` 和 SQLite 的 `sense_patterns` 表。

`core-depth-*.jsonl` 在其余主词典增补之后加载，按义项 ID 为原有义项追加例句。新义项含英文简释、简体和台湾繁体释义以及两条双语例句。发布脚本检查新增名词／动词的语法细标，以及已有异音词的美英音标。

```powershell
.venv\Scripts\python.exe -X utf8 -I scripts/evaluate_lookup.py --release-dir release/1.1.0 --mdx release/1.1.0/exports/open-learner-dict.mdx --compare-with release/1.0.0 --require-pass
```

评测读取 `benchmarks/lookup-*.jsonl`。`context` 供人工核对每题的目标义项，程序以 `query` 查词。含 `hits` 的用例要求返回完整的 `[layer, id]` 集合，空数组表示应无命中。其他用例按目标词条及可选义项字段验收。用 `--cases` 指定用例文件，`--require-pass` 在当前版有失败时退出，`--mdx` 可逐键比对 MDX 和 SQLite 的命中集合。[常用拼写变体评测](../reports/quality-1.0.0-learning-preview.6.md)

`--mdx` 用于两种格式共享查词键的预览版。用公开版 `v0.10.0` 导出的 MDX 还会按 `standard_form` 建索引，该版 SQLite 的 `lookup` 尚未索引这些写法。

主词条评测可用 `entry_check` 校验用法提示。格式为 `{"usage_tip":{"zh":"应出现的原文片段","zh_hant":"應出現的原文片段"}}`，也可检查 `synonym_note`。程序查找指定语言的原文片段。

语法细标的义项评测使用 `check.grammar_tag`，以完整标记精确匹配。

短语义项的例句评测可组合 `check.example`、`check.example_zh` 和 `check.example_zh_hant`。指定的原文片段须同时匹配同一条例句。

### 7.2 离线发音（1.1.0）

在 CUDA 机器上使用 Python 3.10–3.12 虚拟环境、适配驱动的 CUDA 版 PyTorch、带 `libmp3lame` 的 FFmpeg，以及 `kokoro==0.9.4`、`transformers<5`、`mdict-utils==1.3.14`。音频构建默认取词频前 20,000、考试、CEFR A1–C2、NGSL、NAWL 及义项带音标的词条的并集。当前每个主词条都有 CEFR 估计，因此默认覆盖整个主词典。可用 `--cefr-max C1` 缩小 CEFR 部分，其他选词条件照常生效。

```powershell
.\.venv\Scripts\python.exe -X utf8 -I scripts/build_audio.py --release-dir release/1.1.0 --device cuda --accent both
.\.venv\Scripts\python.exe -X utf8 -I scripts/export_mdx.py --release-dir release/1.1.0 --audio-manifest release/1.1.0/exports/audio/audio-manifest.json --output release/1.1.0/exports/audio/open-learner-dict.mdx
.\.venv\Scripts\python.exe -X utf8 -I scripts/export_anki.py --release-dir release/1.1.0 --audio-dir release/1.1.0/exports/audio --export-suite
```

Linux 使用 `.venv/bin/python -X utf8 -I`。首次运行从官方 Kokoro 模型库下载配置、权重和声音文件。已有模型可通过 `--model-dir` 指定，目录应包含 `config.json`、`kokoro-v1_0.pth` 和所选口音的 `voices/af_heart.pt` 或 `voices/bf_emma.pt`。`--limit 30 --device cpu` 可跑小样本，优先测试 record、lead、bow、suggest、software。用相同输出目录重跑可按缓存校验并复用 MP3。

音标先映射到 Kokoro 的英语音素，再直接合成。缺失或无法映射的读音会记录到 `audio-report.json`。同一词、同一口音、同一义项读音可共用一个片段。音频为单声道、24 kHz、40 kbps MP3，FFmpeg 裁剪首尾静音并以 −16 LUFS 为归一化目标。

带音频的 MDX、同名 CSS 与 MDD 放在同一目录。音频清单以稳定词条和义项 ID 记录资源，MDX 导出前检查 MDD 中的资源键。Anki 的 `--audio-dir` 从同一清单选取该牌组使用的 MP3。全套音频牌组写入现有 `exports/`，会替换同名纯文字牌组。若要并排保留，可在另一份发布目录导出整套，或对单个牌组使用 `--output`。

## 8. 版本与许可

构建本地 1.1.0 时，给 `release.py` 和 `make_schema.py` 传入 `--version 1.1.0`。

- 语义化版本：字段含义不变只加数据 → 小版本；改字段 → 大版本。`id` 和 `sense_id` 跨版本稳定。
- 数据：[CC BY-SA 4.0](../LICENSE-DATA)（署名、相同方式共享）。代码：[MIT](../LICENSE)。第三方来源见 [NOTICE.md](../NOTICE.md)。
- 发现错误请提 Issue，写明 `id` 或 `sense_id`。
