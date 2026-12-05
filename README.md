# open-learner-dict

[![Release](https://img.shields.io/github/v/release/greypapl/open-learner-dict?label=release)](https://github.com/greypapl/open-learner-dict/releases)
[![Entries](https://img.shields.io/badge/lookup%20keys-221k%2B-blue)](#数据规模)
[![MDX](https://img.shields.io/badge/MDX%20(Eudic%2FGoldenDict)-30.9%20MB%20%2B%20327%20MB%20MDD-blueviolet)](https://github.com/greypapl/open-learner-dict/releases)
[![Anki](https://img.shields.io/badge/Anki-16%20decks%20(text%20%2B%20audio)-0ea5e9)](https://github.com/greypapl/open-learner-dict/releases)
[![Data License: CC BY-SA 4.0](https://img.shields.io/badge/Data-CC%20BY--SA%204.0-lightgrey.svg)](LICENSE-DATA)
[![Code License: MIT](https://img.shields.io/badge/Code-MIT-green.svg)](LICENSE)

**新一代开源结构化英汉双解词典（简繁双轨 · 纯英英一键切换 · 欧路/GoldenDict MDX + Qwen3-TTS 离线双音 MDD · 16 份 Anki 牌组 · SQLite/JSONL/CSV）** —— 零版权负担、全量从头撰写、多模型交叉审校，普通学习者与开发者双端开箱即用。

**The modern, open-source, structured English–Chinese learner dictionary** built from scratch — clean licensing, Simplified & Traditional Chinese, pure-CSS English-only toggle, Eudic/GoldenDict MDX with light/dark mode and optional offline US/UK Qwen3-TTS 1.7B audio, 16 Anki decks (text + audio), NGSL/NAWL academic lists, bilingual examples, grammar tags, usage notes, collocations, and an internal thesaurus graph out of the box.

> 当前正式版 **v1.1.0**：包含主词典 **86,851 词**（105,827 义项）、简释 **50,969 条**、专名 **12,928 条**、短语 **13,153 条**、强搭配 **5,016 条**、变形反查 **43,920 条**、**221,677 个统一查词键**，内置 **41,531 句双语例句**（前 2,000 高频词双例句 + A1–B2 全部 5,643 条核心短语全例句）、**15,235 条语法细标**（`[C]/[U]/[vt.]/[vi.]`）、**1,021 条易错提醒与近义词辨析**、**1,492 条句型**、**56,375 条同反义关系**、**NGSL 1.2（2,805 词）+ NAWL 1.2（952 词）学术词表**，以及基于 **Qwen3-TTS 1.7B（Apache-2.0）合成的 53,639 条离线英美双音发音**（覆盖 21,084 核心词 + 全部 5,643 条 A1–B2 核心短语）。质量与验收报告见 [reports/quality-1.0.0.md](reports/quality-1.0.0.md)。

---

## 为什么做 open-learner-dict？

现有开源英汉词库大多停留在「历史文本拼接」阶段：释义是一整段纯字符串、义项杂乱、来源版权模糊、缺乏例句与搭配、繁体靠机转频频误伤。**open-learner-dict** 从零按现代词典工程标准重建：

| 维度 | 传统开源词库（如 ECDICT） | **open-learner-dict** |
|---|---|---|
| **释义结构** | 单行纯文本拼接，难以程序解析 | **全结构化多义项**（`pos` + 中英双解 + 语域/领域标签） |
| **义项排序** | 历史堆叠，冷僻义常排前面 | **按现代常用度排序**，第 1 义项即最常用 |
| **版权与商用** | 多源聚合，释义来源复杂 | **零照抄商业词典**，释义全量原生撰写，**CC BY-SA 4.0 可商用** |
| **例句与学习辅助** | 无 | **41,525 句双语例句 + 15,235 条语法细标 + 1,021 条易错提醒/近义词辨析 + 1,478 条句型 + 5.6 万条闭环同反义词** |
| **短语、搭配、专名** | 混杂或缺失 | **独立分表**：13,153 短语（A1–B2 全部 5,643 条配例句）+ 5,016 强搭配 + 12,928 两轮精校专名 |
| **简繁双轨** | 无，或 OpenCC 裸转（常见误伤） | **真·简繁本土化双轨**：词义、专名、易错提醒与 4.1 万句例句逐条校对，MDX 支持右上角一键切换 |
| **质量透明度** | 无公开评估指标 | **写 → 审 → 仲裁流水线 + 2,100 条独立抽检 + 221,677 键逐一校验 + 664 条回归测试** |
| **开箱接入** | 需自行清洗建索引 | **欧路/GoldenDict MDX + 14 份 Anki 牌组 + SQLite（统一 `lookup`）+ JSONL + CSV + 12 份词表** |

---

## 数据规模

所有数据按可信度严格分层存放，绝不把冷僻扩展词混入核心学习词：

| 层 | 规模 | 说明 | 可信度 / 抽检表现 |
|---|---|---|---|
| **主词典 `core`** | **86,851 词**（105,827 义项） | 中英双解、美英 IPA（含 93 个异音词分义项读音）、音节、词族、15,235 条语法细标、1,021 条易错提醒/近义词辨析、1,478 条句型、CEFR、中考/高考/四六级/考研标签 | `high` / `low`；抽检严重误导率 **~0.7%** |
| **例句 `examples`** | **41,525 句** | 主词典 **35,505 句**（前 2,000 词 99.8% 双例句 + 前 1 万 & A1–C1 零缺口）+ 短语 **6,020 句**（A1–B2 全部 5,643 条 100% 覆盖） | 抽检严重错误 **0%** |
| **同反义 `relations`** | **28,912 义项** | 同义 **46,954 条** + 反义 **9,421 条**，每一项均保证链接到本词典已有词条或短语 | 写 + 独立审核 |
| **短语 `phrases`** | **13,153 条** | 短语动词 2,821 / 习语 4,050 / 分写复合词 4,225 / 固定短语 2,057（含 6,676 条屈折变形反查） | `medium` / `low`；抽检 **~0.3%** |
| **搭配 `collocations`** | **5,016 条** | 前 5,000 实词强搭配（`make a decision`、`heavy rain` 等 10 种结构） | `medium`；抽检 **0%** |
| **专名 `proper`** | **12,928 条** | 地名、人名、品牌、机构缩写的简繁通行译名 | `medium`（两轮全量审核） |
| **简释 `gloss`** | **50,969 条** | 冷僻/专业词一行中文简释（独立分层，按需启用） | `low`（一轮审核） |
| **变形与别名索引** | **43,920 + 2,721 条** | 屈折变形反查（`went → go`、`axes → axis/ax/axe`）+ 2,721 条异形/标点别名重定向（`Mr.`、`Wi-Fi`、`façade`），统一 **221,677 查词键** | 100% 回归校验 |

---

## 真实词条长什么样？

以下是 `release/0.10.0/jsonl/core.jsonl` 中的原样词条（`software`）：

```json
{
  "id": "w001592",
  "word": "software",
  "rank": 1361,
  "zipf": 4.77,
  "ipa_uk": "ˈsɒftweə",
  "ipa_us": "ˈsɔfˌtwɛr",
  "syllables": "soft·ware",
  "stress": [1, 2],
  "senses": [
    {
      "sense_id": "w001592.1",
      "pos": "n.",
      "zh": "软件, 软件程序",
      "zh_hant": "軟體, 軟體程式",
      "en_short": "programs used by a computer",
      "register": ["domain:计算机"],
      "synonyms": ["program"],
      "antonyms": ["hardware"],
      "examples": [
        {
          "en": "You need to install new software on your computer.",
          "zh": "你需要在电脑上安装新软件。",
          "zh_hant": "你需要在電腦上安裝新軟體。"
        }
      ]
    }
  ],
  "level": "A2",
  "exam_tags": ["gk", "cet4", "cet6", "ky"],
  "kid_safe": true,
  "game_ok": true,
  "confidence": "high",
  "review_status": "agreed"
}
```

> **两岸用词真校对，而非简单转字**：例如 `window` 的计算机义项例句 *"Close the window and save your file."*，简体为「关闭窗口并保存文件。」，台湾繁体校对为「關閉視窗並儲存檔案。」；而普通义项的「窗户」不会像 OpenCC `s2twp` 那样被误伤成「視窗」。

---

## 10 秒快速上手

> **第一次用 MDX / Anki？下载后打不开？** 请直接看图文步骤与排错指南 👉 **[零基础安装与使用指南（docs/INSTALL.md）](docs/INSTALL.md)**
>
> **新手安装避坑速查**：
> 1. **先解压 `.zip` 再导入**：不要直接用手机系统点开 `.mdx` / `.mdd`，需在欧路词典 / GoldenDict / DictTango / Anki 里选择导入（Anki 导入 `.apkg`）。
> 2. **三件套放同一文件夹且不要改名**：`open-learner-dict.mdx`、`open-learner-dict.css`、以及离线发音版的 `open-learner-dict.mdd` 必须同名同目录，否则样式或发音按钮会失效。
> 3. **文字颜色异常 / 夜间看不清**：v1.1.0 已改为自动继承宿主 App 文字颜色，兼容白底、粉色/护眼皮肤与深色模式（v1.0.0 老用户只替换新版 `.css` 即可修复）。

### 1. 直接下载预构建发布包（推荐）

前往 **[GitHub Releases](https://github.com/greypapl/open-learner-dict/releases)** 按需下载（均附 `SHA256SUMS.txt` 校验）：

- **`open-learner-dict-1.1.0-mdx.zip`（30.8 MB）**—— **欧路词典（iOS/Android/Mac/Win）、GoldenDict-ng、DictTango、深蓝词典**纯文字轻量版（含 `.mdx` + 同名 `.css`，支持深色模式与右上角一键 **EN 纯英英 / 繁简切换**）
- **`open-learner-dict-1.1.0-mdx-audio.zip`（359.2 MB）**—— **离线发音完整版**（含带发音按钮 `.mdx` + `.css` + 327 MB `.mdd`，内置 Qwen3-TTS 1.7B 合成的 **53,639 条美英双音**：21,084 核心词 + 全部 5,643 条 A1–B2 核心短语）
- **`open-learner-dict-1.1.0-anki.zip`（21.6 MB）**—— **16 份独立 Anki 纯文字牌组**（中考/高考/四级/六级/考研 + CEFR A1–C1 + **NGSL / NAWL 学术词表** + 高频 3k/10k 简繁 + A1–B2 核心短语 5,643 张）
- **`open-learner-dict-1.1.0-anki-audio.zip`（948.5 MB）**—— **16 份全带 Qwen3-TTS 离线英美双音 MP3 的 Anki 牌组**（含 A1–B2 短语牌组）
- **`open-learner-dict-1.1.0-sqlite.zip`（29.3 MB）**—— 应用/后端直连，内置统一 `lookup` 路由（221,677 查词键）
- **`open-learner-dict-1.1.0-jsonl.zip`（16.0 MB）**—— 完整结构化数据，配合 [schema/](schema/) 做二次处理
- **`open-learner-dict-1.1.0-csv.zip`（13.2 MB）**—— UTF-8 BOM CSV，Excel / Pandas 直开
- **`open-learner-dict-1.1.0-wordlists.zip`（0.8 MB）**—— 14 份现成纯词表（CEFR A1–C2、中考/高考/四六级/考研、NGSL、NAWL、安全词表）

> **自定义皮肤 / 深色模式说明**：v1.1.0 样式表改为继承宿主 App 文本色（不再用 `prefers-color-scheme` 强切浅色字），可同时兼容白底、粉色/护眼自定义皮肤与深色模式。如在极少数旧版客户端开启「强制夜间反色」后出现对比度异常，可在该词库设置中关闭夜间反色即可。

从源码一键复现 `v1.1.0` 全套构建与校验（产物位于 `release/1.1.0/`）：

```powershell
.venv\Scripts\python.exe -X utf8 -I scripts/release.py --version 1.1.0
.venv\Scripts\python.exe -X utf8 -I scripts/make_schema.py --version 1.1.0
.venv\Scripts\python.exe -X utf8 -I scripts/export_mdx.py --release-dir release/1.1.0
.venv\Scripts\python.exe -X utf8 -I scripts/export_anki.py --release-dir release/1.1.0 --export-suite
.venv\Scripts\python.exe -X utf8 -I scripts/evaluate_lookup.py --release-dir release/1.1.0 --mdx release/1.1.0/exports/open-learner-dict.mdx --require-pass
```

详细字段与导出说明见 [docs/DATA.md](docs/DATA.md)。

### 2. 一条 SQL 查任何词（原形、变形、短语、搭配、专名）

```sql
-- 任意写法先查统一 lookup 表（key 一律小写）
SELECT layer, id FROM lookup WHERE key = 'went';       -- → inflection, go 的 id
SELECT layer, id FROM lookup WHERE key = 'decision';   -- → core, w000781

-- 读取词条、义项与例句
SELECT e.word, e.ipa_us, e.level, s.pos, s.zh, s.zh_hant, ex.en, ex.zh
FROM entries e
JOIN senses s ON s.entry_id = e.id
LEFT JOIN examples ex ON ex.sense_id = s.sense_id
WHERE e.id = 'w000781'
ORDER BY s.idx;
```

完整字段说明、表结构与更多查询示例见 **[docs/DATA.md](docs/DATA.md)**。

---

## 质量工程与透明评估

- **三步流水线**：主词典 86,851 词全部经过「写手 → 独立审核 → 第三方更强模型仲裁」闭环，不靠单次生成直接交付。
- **稳定 ID 与勘误机制**：每个词条（`w000001`）与义项（`w000001.1`）跨版本稳定；发现错误可在 Issue 中附带 ID，写入 [data/errata.jsonl](data/errata.jsonl) 后每次发版自动生效。
- **公开独立抽检**：所有抽检脚本（`scripts/audit.py`）、评分标准与 2,100 条抽检报告全文公开在 [reports/quality-0.10.0.md](reports/quality-0.10.0.md)。

---

## 适用场景与后续规划

- **开箱适用**：词典与背词 App、浏览器划词翻译插件、拼词/接龙类文字游戏（内置 `game_ok` / `kid_safe`）、Anki 制卡与教学资料、NLP / RAG 词法分析。
- **本地学习增补预览**：提供义项读音、常用句型、精选短语例句及反查写法，支持 MDX / Anki 导出。构建与评测命令见 [数据说明](docs/DATA.md)。下一步按实际查词评测扩大覆盖。

---

## 许可与致谢

- **数据**：[CC BY-SA 4.0](LICENSE-DATA)（署名、相同方式共享，允许商用）
- **代码**：[MIT](LICENSE)
- **第三方致谢**：词频、美音音标、考试标签与字形转换基于 wordfreq、CMUdict、ECDICT（仅用词头/变形/考试标签，**不含其释义**）与 OpenCC，详见 [NOTICE.md](NOTICE.md)。
- **文档索引**：数据规范 [docs/DATA.md](docs/DATA.md) · 架构设计 [SPEC.md](SPEC.md) · 质量报告 [reports/quality-1.0.0.md](reports/quality-1.0.0.md)
