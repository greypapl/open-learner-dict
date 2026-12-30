# 零基础安装与使用指南（新手必看）

> **为什么下载后直接点“打不开”？**
> `.mdx`（词典）和 `.apkg`（Anki 牌组）都是**专用格式**，手机和电脑系统本身不能直接双击打开，必须**先解压 `.zip` 压缩包**，再导入到对应的词典软件（如欧路词典、GoldenDict-ng）或 Anki 中使用。

---

## 第一步：别下错包（按需求 10 秒选包）

在 [Releases 页面](https://github.com/greypapl/open-learner-dict/releases) 按自己的用途选一个下载即可，**不需要全部下载**：

| 你想干什么 | 下载哪个包 | 体积 |
|---|---|---|
| 手机/电脑**查词（纯文字极速版）** | `open-learner-dict-1.2.0-mdx.zip` | 32.3 MB |
| 手机/电脑**查词 + 离线英美双音发音** | `open-learner-dict-1.2.0-mdx-audio.zip` | 360.9 MB |
| 额外加装**例句 & 搭配离线朗读（可选）** | `open-learner-dict-1.2.0-mdx-examples-audio.zip` | 1.53 GB |
| **KOReader / 墨水屏阅读器查词（StarDict）** | `open-learner-dict-1.2.0-stardict.zip` | 22.7 MB |
| **Anki 刷词（纯文字 / 音频 16 套牌组）** | 见 `v1.1.0` Release（`anki.zip` / `anki-audio.zip`） | 21.6 / 948.5 MB |
| 开发者接入 App / Excel / 脚本 | `sqlite.zip` / `jsonl.zip` / `csv.zip` / `wordlists.zip` | 0.8–29.7 MB |

---

## 第二步：查词软件安装（MDX）

> **⚠️ 最核心铁律（90% 的排版/没声音问题都源于此）**：
> 解压后得到的 **`open-learner-dict.mdx`**、**`open-learner-dict.css`**（以及音频版的 **`open-learner-dict.mdd`**）**必须放在同一个文件夹里，且不要改文件名！**

### 1. 欧路词典 — iOS（iPhone / iPad）
1. 在浏览器或「文件」App 中点击下载好的 `.zip` 压缩包，系统会自动解压出一个文件夹（里面有 `.mdx`、`.css`，音频版还有 `.mdd`）。
2. **不要只传 `.mdx`**！打开「文件」App，长按**整个解压出来的文件夹** → 点「移动」或「拷贝」→ 放进「我的 iPhone → **欧路词典**」文件夹里（或者直接将 `.mdx`、`.css`、`.mdd` 全部选中使用「共享 → 拷贝到欧路词典」）。
3. 打开欧路词典 →「词库」→ 就能看到 `open-learner-dict`，勾选启用即可。

### 2. 欧路词典 — Android（安卓手机 / 平板 / 墨水屏）
1. 用系统文件管理器把 `.zip` 解压到一个干净文件夹（例如 `Download/open-learner-dict/`），确认里面同时有 `.mdx` + `.css`（音频版还有 `.mdd`）。
2. 打开欧路词典 →「词库」→「安装本地词库」→ 找到刚才的文件夹，选中 `open-learner-dict.mdx` 导入（欧路会自动识别同目录下的 `.css` 和 `.mdd`）。
3. **备选推荐软件（安卓 / 墨水屏）**：**DictTango**、**深蓝词典**，导入方式同样是指定解压后的整个目录。

### 3. 欧路词典 — Windows / macOS
1. 将 `.zip` 解压到电脑上固定不移动的文件夹（例如 `D:\Dicts\open-learner-dict\`）。
2. 打开电脑版欧路词典 →「词库管理」→「安装词典」→ 选中文件夹里的 `open-learner-dict.mdx` 即可（会自动加载同目录下的 `.css` 和 `.mdd`）。

### 4. GoldenDict-ng（Windows / macOS / Linux 免费开源，推荐电脑端）
1. 将 `.zip` 解压到固定目录。
2. 打开 GoldenDict-ng → 菜单「编辑 → 词典（快捷键 `F3`）」→「词典来源 → 文件」→ 点击「添加」，选中解压后的文件夹 → 勾选「递归」→ 点击「立即重新扫描」→ 确定即可。

### 5. 例句 & 搭配离线发音扩展包（可选）
1. 先按上面步骤装好 `open-learner-dict-1.2.0-mdx-audio.zip`。
2. 再解压 `open-learner-dict-1.2.0-mdx-examples-audio.zip`，得到 `open-learner-dict.1.mdd`。
3. 把 `open-learner-dict.1.mdd` 直接放进与 `open-learner-dict.mdx`、`open-learner-dict.mdd` **同一个文件夹**（不要改名），重启词典 App 即可自动识别并播放 46,456 条例句与搭配朗读。

### 6. KOReader / 墨水屏阅读器（StarDict）
1. 解压 `open-learner-dict-1.2.0-stardict.zip`，按需选择简体目录（`open-learner-dict-1.2.0-hans/`）或繁体目录（`open-learner-dict-1.2.0-hant/`）。
2. 将整个子目录拷贝到阅读器的 `koreader/data/dict/` 目录下（保留 `.ifo` / `.idx` / `.dict.dz` / `.syn` 四个文件）。
3. 在 KOReader 中打开任意英文书 → 顶部菜单「🔍 → 词典设置 → 管理词典」勾选启用即可。

---

## 第三步：Anki 刷词牌组安装（`.apkg`）

1. **先解压** `open-learner-dict-1.1.0-anki.zip`（或带音频的 `anki-audio.zip`），里面有 **16 个独立的 `.apkg` 文件**：
   - 国内考试：`zk`（中考）、`gk`（高考）、`cet4`（四级）、`cet6`（六级）、`ky`（考研）
   - 国际分级：`cefr-a1` ~ `cefr-c1`
   - 国际学术：`ngsl`（通用核心 2,805 词）、`nawl`（学术核心 952 词）
   - 高频与短语：`top3000`、`open-learner-dict`（高频 10k 简体）、`top10000-hant`（高頻 10k 繁體）、`phrases-a1-b2`（A1–B2 核心短语 5,643 张）
2. **只挑选你当前要背的 1–2 个 `.apkg` 导入**（不需要一次全导）：
   - **Windows / macOS**：装好 Anki 桌面端后，直接双击 `.apkg` 文件（或菜单「文件 → 导入」）。
   - **Android（AnkiDroid）**：打开 AnkiDroid → 右上角菜单 →「导入」→ 选中 `.apkg`。
   - **iOS（AnkiMobile）**：在「文件」App 里点击 `.apkg` → 共享 →「拷贝到 Anki」。

---

## 第四步：实用功能提示

- **一键切换「纯英英模式」**：词条右上角点击 **`EN`**，可瞬间隐藏中文释义与例句译文，只留英文释义、语法细标 `[C]/[U]` 和英文例句；再点 **`双`** 切回英汉双解。
- **一键切换「繁简中文」**：词条右上角点击 **`繁`** / **`简`**，无须换包即可切换两岸本土化用词。
- **离线点击发音**：使用 `mdx-audio.zip` 时，直接点击音标旁的 **`▶`** 即可离线播放美音 / 英音（覆盖 21,084 核心词 + 5,643 A1–B2 核心短语）。

---

## 常见问题排查（FAQ）

1. **Q：手机/电脑点下载的文件，提示“无法打开此文件 / 没有应用可打开”？**
   - **A**：先解压 `.zip`，再通过**欧路词典 / GoldenDict-ng / Anki** 内部导入，不要直接用系统文件管理器双击 `.mdx`。
2. **Q：导入欧路后排版很乱、没有颜色、右上角按钮没反应？**
   - **A**：`open-learner-dict.css` 没有和 `open-learner-dict.mdx` 放在同一个文件夹，或者被改了文件名。把两个文件放同一目录重新导入即可。
3. **Q：点了音标旁的 `▶` 没声音？**
   - **A**：确认下载的是 `mdx-audio.zip`（367 MB），且 `open-learner-dict.mdd` 与 `.mdx` 同名并在同一文件夹。
4. **Q：欧路词典开夜间模式变成黑底黑字，或开粉色/护眼浅色皮肤时文字很淡看不清？**
   - **A**：`v1.1.0` 起词典样式已改为直接继承宿主 App 的正文颜色（不再强行覆盖深浅色文字），可原生适配白底、粉色、护眼纸张及深色模式。若仍在使用 `v1.0.0` 旧版遇到该问题，请升级到 `v1.1.0`（或仅替换同目录下的 `open-learner-dict.css`）；在安卓欧路夜间模式下如遇反色异常，可在 **「词库管理 → open-learner-dict → 夜间反色模式」** 中调整为“关闭 / 不反色”。
5. **Q：直接搜中文（比如“土豆”）搜不到？**
   - **A**：本词典目前是**单向英汉词典**。如需用中文反查英文词，请在欧路词典搜索框右侧切到**「全文搜索」**，或在 GoldenDict-ng 中按 `Ctrl+Shift+F` 使用全文检索。
