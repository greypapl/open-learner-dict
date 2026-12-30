"""Export a self-contained, Eudic/GoldenDict-optimized MDict dictionary from a local release."""

import argparse
import hashlib
import json
import shutil
import sys
from collections import defaultdict
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate_synonym_notes import released_notes

SOURCE = 'https://github.com/greypapl/open-learner-dict'
LICENSE = 'https://creativecommons.org/licenses/by-sa/4.0/'

LAYERS = (
    ('core', 'word', '主词典', '主詞典'),
    ('gloss', 'word', '简释', '簡釋'),
    ('proper', 'word', '专名', '專名'),
    ('phrases', 'phrase', '短语', '片語'),
    ('collocations', 'collocation', '搭配', '搭配'),
)

EXAM_ORDER = ('zk', 'gk', 'cet4', 'cet6', 'ky')
EXAM_LABELS = {
    'zk': ('中考', '中考'),
    'gk': ('高考', '高考'),
    'cet4': ('四级', '四級'),
    'cet6': ('六级', '六級'),
    'ky': ('考研', '考研'),
}

POS_META = {
    'n.': ('n', '名词', '名詞'),
    'v.': ('v', '动词', '動詞'),
    'adj.': ('a', '形容词', '形容詞'),
    'adv.': ('d', '副词', '副詞'),
    'prep.': ('o', '介词', '介詞'),
    'conj.': ('o', '连词', '連詞'),
    'pron.': ('o', '代词', '代詞'),
    'det.': ('o', '限定词', '限定詞'),
    'int.': ('o', '感叹词', '感嘆詞'),
    'num.': ('o', '数词', '數詞'),
    'aux.': ('v', '助动词', '助動詞'),
    'abbr.': ('o', '缩写', '縮寫'),
    'part.': ('o', '小品词', '小品詞'),
}

INFL_ORDER = (
    'plural',
    'third_person',
    'past',
    'past_participle',
    'present_participle',
    'comparative',
    'superlative',
    'present',
    'archaic',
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
    '驯鹰': '馴鷹', '酿造': '釀造', '园艺': '園藝', '渔业': '漁業',
    '林业': '林業', '矿业': '礦業', '冶金': '冶金', '铸造': '鑄造',
}

PHRASE_TYPE_LABELS = {
    'phrv': ('动词短语', '動詞片語'),
    'idiom': ('习语', '習語'),
    'compound': ('复合词', '複合詞'),
    'phrase': ('短语', '片語'),
}

PROPER_TYPE_LABELS = {
    'person': ('人名', '人名'),
    'place': ('地名', '地名'),
    'brand': ('品牌', '品牌'),
    'abbr': ('缩写', '縮寫'),
    'work': ('作品', '作品'),
    'org': ('机构', '機構'),
    'people': ('群体', '群體'),
    'religion': ('宗教', '宗教'),
    'event': ('事件', '事件'),
    'other': ('其他', '其他'),
}

CEFR_ORDER = {'A1': 1, 'A2': 2, 'B1': 3, 'B2': 4, 'C1': 5, 'C2': 6}
MAX_COLLOCATIONS = 10
MAX_PHRASES = 12

# Compact, self-contained CSS tuned for Eudic (iOS/Android/macOS/Windows), DictTango, Anki, and GoldenDict-ng.
# Inherits host text color so it stays legible on custom light/pink/sepia skins even when OS dark mode is on,
# and never double-inverts with Android Eudic's night filter.
CSS = """/* open-learner-dict stylesheet for Eudic / GoldenDict-ng */
.od{
  --bd:rgba(128,128,128,.24);--bg2:rgba(128,128,128,.09);--bg3:rgba(128,128,128,.16);
  --ac:#2563eb;--ac-bg:rgba(37,99,235,.11);--pn:#2563eb;--pv:#059669;--pa:#d97706;--pd:#7c3aed;--po:#0891b2;
  --ca:#059669;--cb:#2563eb;--cc:#7c3aed;--warn:#b45309;--warn-bg:rgba(217,119,6,.13);
  font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;
  color:inherit;max-width:44rem;margin:0 auto;padding:2px 2px 6px;-webkit-text-size-adjust:100%
}
.night .od,.nightMode .od,.dark .od,.is-dark .od,[data-theme="dark"] .od{
  color:#e2e8f0;--bd:rgba(148,163,184,.26);--bg2:rgba(148,163,184,.11);--bg3:rgba(148,163,184,.19);
  --ac:#60a5fa;--ac-bg:rgba(96,165,250,.16);--pn:#60a5fa;--pv:#34d399;--pa:#fbbf24;--pd:#a78bfa;--po:#22d3ee;
  --ca:#34d399;--cb:#60a5fa;--cc:#c084fc;--warn:#fbbf24;--warn-bg:rgba(251,191,36,.15)
}
.od,.od *,.od *::before,.od *::after{box-sizing:border-box}
.od a{color:var(--ac);text-decoration:none}
.od a:hover{text-decoration:underline}
.od-tc,.od-ec{position:absolute;opacity:0;pointer-events:none;width:0;height:0}
.od .zt{display:none}
.od-tc:checked~.od-w .zs{display:none}
.od-tc:checked~.od-w .zt{display:inline}
.od-sec{padding:10px 0 12px}
.od-sec+.od-sec{border-top:1px solid var(--bd);margin-top:4px;padding-top:14px}
.od-hd{display:flex;align-items:flex-start;justify-content:space-between;gap:8px}
.od-hw-box{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 8px;min-width:0}
.od-hw{font-size:25px;font-weight:700;line-height:1.2;letter-spacing:-.02em;margin:0;word-break:break-word}
.od-syl{font-size:13px;opacity:.62;font-weight:400;letter-spacing:.01em}
.od-tbtns{flex:none;display:inline-flex;gap:5px;align-items:center;margin-top:3px}
.od-tbtn,.od-ebtn{flex:none;cursor:pointer;user-select:none;font-size:11.5px;line-height:1;padding:5px 8px;border-radius:999px;border:1px solid var(--bd);color:inherit;opacity:.82;background:var(--bg2)}
.od-tbtn::after{content:"繁"}
.od-ebtn::after{content:"EN"}
.od-tc:checked~.od-w .od-tbtn,.od-ec:checked~.od-w .od-ebtn{opacity:1;color:var(--ac);border-color:var(--ac);background:var(--ac-bg)}
.od-tc:checked~.od-w .od-tbtn::after{content:"简"}
.od-ec:checked~.od-w .od-ebtn::after{content:"双"}
.od-ec:checked~.od-w [data-layer="core"] .od-zht,.od-ec:checked~.od-w [data-layer="phrase"] .od-zht,
.od-ec:checked~.od-w [data-layer="core"] .od-exz,.od-ec:checked~.od-w [data-layer="phrase"] .od-exz,
.od-ec:checked~.od-w [data-layer="core"] .od-pzh,.od-ec:checked~.od-w [data-layer="phrase"] .od-pzh,
.od-ec:checked~.od-w [data-layer="core"] .od-fz,.od-ec:checked~.od-w [data-layer="phrase"] .od-fz,
.od-ec:checked~.od-w [data-layer="core"] .od-usage-note{display:none}
.od-ec:checked~.od-w .od-syn-zh{display:none}
.od .od-syn-en-label{display:none}
.od-ec:checked~.od-w .od-syn-en-label{display:inline}
.od-ec:checked~.od-w [data-layer="core"] .od-en,.od-ec:checked~.od-w [data-layer="phrase"] .od-en{font-size:15px;font-weight:600;opacity:1;margin-top:0}
.od-meta{display:flex;flex-wrap:wrap;align-items:center;gap:5px;margin:7px 0 0}
.od-dots{display:inline-flex;gap:2.5px;align-items:center;margin-right:3px;vertical-align:middle}
.od-d{width:5.5px;height:5.5px;border-radius:50%;background:var(--bd)}
.od-d.on{background:var(--ac)}
.od-b{display:inline-block;font-size:11px;line-height:1.25;padding:2px 6px;border-radius:4px;font-weight:600;background:var(--bg2);color:inherit;opacity:.82;border:1px solid var(--bd)}
.od-b.c-a{opacity:1;color:var(--ca);border-color:transparent;background:rgba(5,150,105,.12)}
.od-b.c-b{opacity:1;color:var(--cb);border-color:transparent;background:rgba(37,99,235,.12)}
.od-b.c-c{opacity:1;color:var(--cc);border-color:transparent;background:rgba(124,58,237,.12)}
.od-b.l-tag{opacity:1;color:var(--ac);border-color:transparent;background:var(--ac-bg)}
.od-b.warn{opacity:1;color:var(--warn);border-color:transparent;background:var(--warn-bg)}
.od-ipa{display:flex;flex-wrap:wrap;align-items:center;gap:6px 14px;margin:8px 0 0;font-size:13.5px}
.od-ip{display:inline-flex;align-items:center;gap:5px}
.od-ac{font-size:10.5px;font-weight:700;letter-spacing:.03em;padding:1px 5px;border-radius:3px;background:var(--bg2);opacity:.72;border:1px solid var(--bd)}
.od-ph{font-family:"Lucida Sans Unicode","Segoe UI","Arial Unicode MS",sans-serif}
.od-bar{margin:8px 0 0;padding:6px 10px;border-radius:6px;background:var(--bg2);border:1px solid var(--bd);font-size:12.5px;line-height:1.55}
.od-bar b{font-weight:600}
.od-bar .sep{opacity:.55;margin:0 5px}
.od-pg{margin-top:13px}
.od-phdr{display:flex;flex-wrap:wrap;align-items:center;gap:5px 7px;margin:0 0 8px}
.od-pos{display:inline-block;font-size:12px;font-weight:700;line-height:1.2;padding:2px 7px;border-radius:4px;color:#fff;letter-spacing:.01em}
.od-pos.p-n{background:var(--pn)}
.od-pos.p-v{background:var(--pv)}
.od-pos.p-a{background:var(--pa)}
.od-pos.p-d{background:var(--pd)}
.od-pos.p-o{background:var(--po)}
.od-pzh{font-size:12px;opacity:.68;font-weight:500}
.od-pline{flex:1;min-width:16px;height:1px;background:var(--bd)}
.od-pipa{font-size:12.5px;display:inline-flex;flex-wrap:wrap;gap:6px 10px;align-items:center}
.od-sl{list-style:none;margin:0;padding:0}
.od-s{display:flex;gap:8px;align-items:flex-start}
.od-s+.od-s{margin-top:10px}
.od-sn{flex:none;width:18px;height:18px;margin-top:2px;border-radius:5px;background:var(--bg2);opacity:.75;font-size:11.5px;font-weight:700;display:flex;align-items:center;justify-content:center}
.od-gram{display:inline-block;margin-inline-end:.4em;padding:0 .4em;border-radius:6px;
  background:var(--ac-bg);color:var(--ac);font-size:.76em;font-weight:600;white-space:nowrap;vertical-align:.08em}
.od-sb{flex:1;min-width:0}
.od-zh{font-size:15.5px;font-weight:600;line-height:1.45}
.od-reg{display:inline-block;font-size:11px;font-weight:500;padding:0 5px;margin-right:5px;border-radius:3px;background:var(--bg3);opacity:.82;vertical-align:1px}
.od-reg.rg-w{opacity:1;background:var(--warn-bg);color:var(--warn)}
.od-en{font-size:13.5px;opacity:.76;margin-top:1px;line-height:1.45}
.od-sipa{font-size:12.5px;margin-top:3px;display:flex;flex-wrap:wrap;gap:10px}
.od-pats{display:flex;flex-wrap:wrap;gap:5px;margin-top:5px}
.od-pat{font-size:12px;padding:1.5px 7px;border-radius:4px;background:var(--ac-bg);color:var(--ac);font-weight:500}
.od-exs{margin-top:6px;display:flex;flex-direction:column;gap:5px}
.od-ex{margin:0;padding:5px 10px 5px 10px;border-left:2.5px solid var(--ac);background:var(--bg2);border-radius:0 6px 6px 0}
.od-exe{font-size:13.5px;line-height:1.48}
.od-exz{font-size:13px;opacity:.76;line-height:1.48;margin-top:1px}
.od-rel{display:flex;flex-wrap:wrap;align-items:center;gap:4px 5px;margin-top:5px;font-size:12px}
.od-rk{font-size:11px;font-weight:600;padding:1px 5px;border-radius:3px;background:var(--bg3);opacity:.78}
.od-chip{display:inline-block;font-size:12px;padding:1px 7px;border-radius:999px;background:var(--bg2);border:1px solid var(--bd);color:inherit;line-height:1.45}
a.od-chip{color:var(--ac);border-color:transparent;background:var(--ac-bg)}
a.od-chip:hover{text-decoration:none;filter:brightness(.95)}
.od-ext{margin-top:12px;padding-top:10px;border-top:1px dashed var(--bd)}
.od-et{font-size:12px;font-weight:700;opacity:.68;margin:0 0 6px;letter-spacing:.02em}
.od-chips{display:flex;flex-wrap:wrap;gap:5px}
.od-fold{margin-top:10px;border:1px solid var(--bd);border-radius:7px;background:var(--bg2);overflow:hidden}
.od-fold summary{cursor:pointer;list-style:none;padding:7px 10px;font-size:12.5px;font-weight:600;opacity:.82;display:flex;align-items:center;justify-content:space-between;user-select:none}
.od-fold summary::-webkit-details-marker{display:none}
.od-fold summary::after{content:"▸";font-size:11px;opacity:.68}
.od-fold[open] summary::after{content:"▾"}
.od-fold[open] summary{border-bottom:1px solid var(--bd)}
.od-flist{list-style:none;margin:0;padding:4px 10px 8px}
.od-flist li{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 8px;padding:4px 0;font-size:13px}
.od-flist li+li{border-top:1px solid var(--bd)}
.od-fw{font-weight:600;color:var(--ac)}
.od-fz{opacity:.76;font-size:12.5px}
.od-infl{list-style:none;margin:6px 0 0;padding:0;display:flex;flex-direction:column;gap:6px}
.od-infl li{display:flex;flex-wrap:wrap;align-items:center;gap:6px 8px;padding:7px 10px;border-radius:7px;background:var(--bg2);border:1px solid var(--bd)}
.od-iw{font-size:16px;font-weight:700}
.od-it{font-size:12px;opacity:.76}
.od-nm{list-style:none;margin:8px 0 0;padding:0;display:flex;flex-direction:column;gap:6px}
.od-nm li{display:flex;flex-wrap:wrap;align-items:baseline;gap:5px 7px;line-height:1.5}
.od-note{font-size:13px;opacity:.76}
.od-usage-note{margin:10px 0 0;padding:7px 10px;border-radius:7px;border-inline-start:3px solid var(--ac);
  background:var(--ac-bg);color:inherit;font-size:13px;overflow-wrap:anywhere}
.od-usage-note.tip{border-inline-start-color:var(--warn);background:var(--warn-bg)}
.od-usage-title{display:block;margin-bottom:2px;font-weight:700;color:var(--ac)}
.od-syn-card{margin:10px 0 0;padding:8px 10px;border:1px solid var(--ac);border-radius:7px;
  background:var(--bg2);font-size:13px;overflow-wrap:anywhere}
.od-syn-card ul{list-style:none;margin:5px 0 0;padding:0}
.od-syn-card li{padding:5px 6px;margin-top:2px}
.od-syn-card .od-syn-current{background:var(--ac-bg);border-inline-start:3px solid var(--ac)}
.od-syn-card .od-syn-example{margin:2px 0 0}
.od-usage-note.tip .od-usage-title{color:var(--warn)}
"""

FALLBACK_STYLE = '<style>.od-tc,.od-ec,.od .zt{display:none}</style>'


def records(directory, name):
    with (directory / 'jsonl' / f'{name}.jsonl').open(encoding='utf-8') as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def bi(simp, trad):
    if simp == trad:
        return escape(simp)
    return f'<span class="zs">{escape(simp)}</span><span class="zt">{escape(trad)}</span>'


def bilingual(row):
    return bi(row['zh'], row['zh_hant'])


def render_usage_notes(row):
    parts = []
    for key, classes, label_s, label_t in (
        ('usage_tip', 'od-usage-note tip', '易错提醒', '易錯提醒'),
        ('synonym_note', 'od-usage-note', '近义词辨析', '近義詞辨析'),
    ):
        if key in row:
            parts.append(
                f'<aside class="{classes}" data-note="{key}">'
                f'<strong class="od-usage-title">{bi(label_s, label_t)}</strong>'
                f'{bilingual(row[key])}</aside>'
            )
    return ''.join(parts)


def link_word(word, valid_keys, cls=''):
    key = word.lower()
    cls_attr = f' class="{cls}"' if cls else ''
    if key in valid_keys:
        return f'<a{cls_attr} href="entry://{quote(key, safe="")}">{escape(word)}</a>'
    if cls:
        return f'<span class="{cls}">{escape(word)}</span>'
    return escape(word)


def render_synonym_groups(word, groups, valid_keys):
    parts = []
    for group in groups:
        parts.append(f'<aside class="od-syn-card" data-syn-group="{escape(group["group_id"])}">'
                     f'<div><b class="od-syn-zh">{bi("同义词辨析", "同義詞辨析")}</b>'
                     f'<b class="od-syn-en-label">Word contrasts</b> · {escape(group["pos"])}</div>'
                     f'<div class="od-syn-zh" lang="zh-Hans">{escape(group["core_diff_zh"])}</div><ul>')
        for item in group['items']:
            other = item['word']
            current = ' class="od-syn-current"' if other == word else ''
            heading = (f'<strong aria-current="true">{escape(other)}</strong>' if current
                       else link_word(other, valid_keys))
            parts.append(f'<li{current}>{heading}'
                         f'<div class="od-syn-zh" lang="zh-Hans">{escape(item["register"])} · '
                         f'{escape(item["nuance_zh"])}</div>'
                         f'<div><b>{escape(item["collocation"])}</b></div>'
                         f'<div class="od-syn-example">{escape(item["example_en"])}</div>'
                         f'<div class="od-syn-zh" lang="zh-Hans">{escape(item["example_zh"])}</div></li>')
        parts.append('</ul></aside>')
    return ''.join(parts)


def ipa_chips(row, clips=None):
    items = []
    for label, field in (('US', 'ipa_us'), ('UK', 'ipa_uk')):
        val = row.get(field)
        resource = (clips or {}).get(label.lower())
        if val or resource:
            speaker = ''
            if resource:
                url = quote(resource, safe='/')
                speaker = f' <a class="od-spk" href="sound://{url}" aria-label="Play {label} pronunciation">▶</a>'
            ph_html = f'<span class="od-ph">/{escape(val)}/</span>' if val else ''
            items.append(
                f'<span class="od-ip"><span class="od-ac">{label}</span>'
                f'{ph_html}{speaker}</span>'
            )
    return ''.join(items)


def freq_dots(zipf):
    if zipf is None:
        return ''
    if zipf >= 5.5:
        stars = 5
    elif zipf >= 4.8:
        stars = 4
    elif zipf >= 4.2:
        stars = 3
    elif zipf >= 3.6:
        stars = 2
    elif zipf >= 3.0:
        stars = 1
    else:
        return ''
    dots = ''.join(f'<i class="od-d{" on" if i < stars else ""}"></i>' for i in range(5))
    return f'<span class="od-dots" title="词频 {stars}/5">{dots}</span>'


def cefr_badge(level):
    if not level:
        return ''
    prefix = level[0].lower()
    cls = 'c-a' if prefix == 'a' else ('c-b' if prefix == 'b' else 'c-c')
    return f'<span class="od-b {cls}">{escape(level)}</span>'


def register_badges(regs):
    if not regs:
        return ''
    out = []
    for reg in regs:
        if reg.startswith('domain:'):
            dom = reg[len('domain:'):]
            out.append(f'<span class="od-reg">{bi(dom, DOMAIN_TRAD.get(dom, dom))}</span>')
        elif reg in REGISTER_LABELS:
            s, t = REGISTER_LABELS[reg]
            cls = 'od-reg rg-w' if reg.startswith('offensive') else 'od-reg'
            out.append(f'<span class="{cls}">{bi(s, t)}</span>')
        else:
            out.append(f'<span class="od-reg">{escape(reg)}</span>')
    return ''.join(out)


def group_senses_by_pos(senses):
    groups = []
    index = {}
    for sense in senses:
        pos = sense.get('pos', '')
        if pos not in index:
            index[pos] = len(groups)
            groups.append((pos, []))
        groups[index[pos]][1].append(sense)
    return groups


def ex_audio_btn(text, prefix, ex_audio):
    if not ex_audio or not text:
        return ''
    key = f'{prefix}/{hashlib.sha1(text.strip().encode("utf-8")).hexdigest()[:12]}.mp3'
    if key not in ex_audio:
        return ''
    return f'<a class="od-ex-play" href="sound://{key}" aria-label="Play audio">▶</a>'


def sense_html(sense, number, valid_keys, show_sense_ipa, audio=None, ex_audio=None):
    parts = [f'<li class="od-s"><span class="od-sn">{number}</span><div class="od-sb">']
    regs = register_badges(sense.get('register'))
    tag = sense.get('grammar_tag')
    gram = f'<span class="od-gram">[{escape(tag)}]</span>' if tag else ''
    parts.append(f'<div class="od-zh">{gram}{regs}<span class="od-zht">{bilingual(sense)}</span></div>')
    if sense.get('en_short'):
        parts.append(f'<div class="od-en" lang="en">{escape(sense["en_short"])}</div>')
    if show_sense_ipa:
        s_ipa = ipa_chips(sense, (audio or {}).get(sense['sense_id']))
        if s_ipa:
            parts.append(f'<div class="od-sipa">{s_ipa}</div>')
    if sense.get('patterns'):
        pats = ''.join(f'<span class="od-pat">{escape(p)}</span>' for p in sense['patterns'])
        parts.append(f'<div class="od-pats">{pats}</div>')
    examples = sense.get('examples') or []
    if examples:
        ex_html = []
        for ex in examples:
            btn = ex_audio_btn(ex['en'], 'ex', ex_audio)
            ex_html.append(
                f'<blockquote class="od-ex">'
                f'<div class="od-exe" lang="en">{btn}{escape(ex["en"])}</div>'
                f'<div class="od-exz">{bilingual(ex)}</div>'
                f'</blockquote>'
            )
        parts.append(f'<div class="od-exs">{"".join(ex_html)}</div>')
    for field, simp_lbl, trad_lbl in (('synonyms', '同义', '同義'), ('antonyms', '反义', '反義')):
        words = sense.get(field)
        if words:
            chips = ''.join(link_word(w, valid_keys, 'od-chip') for w in words)
            parts.append(f'<div class="od-rel"><span class="od-rk">{bi(simp_lbl, trad_lbl)}</span>{chips}</div>')
    parts.append('</div></li>')
    return ''.join(parts)


def render_senses(senses, valid_keys, audio=None, ex_audio=None):
    groups = group_senses_by_pos(senses)
    blocks = []
    for pos, group in groups:
        p_cls, p_zh, p_zht = POS_META.get(pos, ('o', '', ''))
        # If every sense in this POS group shares the same per-sense IPA, hoist it to the POS bar.
        per_sense_pairs = [(s.get('ipa_us'), s.get('ipa_uk')) for s in group]
        has_any_sense_ipa = any(us or uk for us, uk in per_sense_pairs)
        uniform_group_ipa = (
            has_any_sense_ipa
            and all(us or uk for us, uk in per_sense_pairs)
            and len(set(per_sense_pairs)) == 1
        )
        group_ipa_html = ''
        if uniform_group_ipa:
            sample = group[0]
            group_ipa_html = f'<span class="od-pipa">{ipa_chips(sample, (audio or {}).get(sample["sense_id"]))}</span>'

        pzh_html = f'<span class="od-pzh">{bi(p_zh, p_zht)}</span>' if p_zh else ''
        pos_hdr = (
            f'<div class="od-phdr">'
            f'<span class="od-pos p-{p_cls}">{escape(pos)}</span>'
            f'{pzh_html}'
            f'{group_ipa_html}'
            f'<span class="od-pline"></span>'
            f'</div>'
        )
        items = ''.join(
            sense_html(s, idx, valid_keys, show_sense_ipa=(not uniform_group_ipa), audio=audio, ex_audio=ex_audio)
            for idx, s in enumerate(group, 1)
        )
        blocks.append(f'<div class="od-pg">{pos_hdr}<ol class="od-sl">{items}</ol></div>')
    return ''.join(blocks)


def render_inflections_bar(inflections, valid_keys):
    if not inflections:
        return ''
    items = []
    seen = set()
    for key in INFL_ORDER:
        val = inflections.get(key)
        if val:
            seen.add(key)
            s_lbl, t_lbl = INFL_LABELS[key]
            items.append(f'{bi(s_lbl, t_lbl)} <b>{link_word(val, valid_keys)}</b>')
    for key, val in inflections.items():
        if key not in seen and val:
            items.append(f'{escape(key)} <b>{link_word(val, valid_keys)}</b>')
    if not items:
        return ''
    return f'<div class="od-bar">{"<span class=\"sep\">·</span>".join(items)}</div>'


def render_extensions(row, valid_keys, related_collocs, related_phrases, ex_audio=None):
    parts = []
    word_family = row.get('word_family') or []
    affixes = row.get('affixes') or []
    if word_family or affixes:
        chips = [link_word(w, valid_keys, 'od-chip') for w in word_family]
        for af in affixes:
            chips.append(f'<span class="od-chip">{escape(af)}</span>')
        parts.append(
            f'<div class="od-ext">'
            f'<div class="od-et">{bi("词族与派生", "詞族與派生")}</div>'
            f'<div class="od-chips">{"".join(chips)}</div>'
            f'</div>'
        )

    if related_collocs:
        open_attr = ' open' if len(related_collocs) <= 4 else ''
        lis = []
        for col in related_collocs:
            pat = f'<span class="od-b">{escape(col["pattern"])}</span>' if col.get('pattern') else ''
            cbtn = ex_audio_btn(col['collocation'], 'col', ex_audio)
            lis.append(
                f'<li><span class="od-fw">{cbtn}{link_word(col["collocation"], valid_keys)}</span>'
                f'{pat}<span class="od-fz">{bilingual(col)}</span></li>'
            )
        parts.append(
            f'<details class="od-fold"{open_attr}>'
            f'<summary><span>{bi("常用搭配", "常用搭配")} ({len(related_collocs)})</span></summary>'
            f'<ul class="od-flist">{"".join(lis)}</ul>'
            f'</details>'
        )

    if related_phrases:
        lis = []
        for ph in related_phrases:
            first_sense = ph['senses'][0] if ph.get('senses') else None
            zh = bilingual(first_sense) if first_sense else ''
            lvl = cefr_badge(ph.get('level'))
            lis.append(
                f'<li><span class="od-fw">{link_word(ph["phrase"], valid_keys)}</span>'
                f'{lvl}<span class="od-fz">{zh}</span></li>'
            )
        parts.append(
            f'<details class="od-fold">'
            f'<summary><span>{bi("相关短语", "相關片語")} ({len(related_phrases)})</span></summary>'
            f'<ul class="od-flist">{"".join(lis)}</ul>'
            f'</details>'
        )

    return ''.join(parts)


def entry_html(row, word_field, label_s, label_t, valid_keys, related_collocs, related_phrases, toggle_id=None, audio=None, ex_audio=None, synonym_groups=()):
    word = row.get('display', row[word_field])
    layer = row['layer']
    syllables = row.get('syllables')
    syl_html = ''
    if syllables and '·' in syllables:
        syl_html = f'<span class="od-syl">{escape(syllables)}</span>'

    toggle_html = (
        f'<label class="od-tbtn" for="{toggle_id}" title="切换简繁 / 切換簡繁"></label>'
        if toggle_id else ''
    )

    parts = [
        f'<section data-layer="{escape(layer)}" data-id="{escape(row["id"])}" class="od-sec">',
        f'<div class="od-hd"><div class="od-hw-box"><h2 class="od-hw">{escape(word)}</h2>{syl_html}</div>{toggle_html}</div>',
    ]

    # Metadata badges row
    badges = []
    if layer == 'core':
        dots = freq_dots(row.get('zipf'))
        if dots:
            badges.append(dots)
    else:
        if layer == 'phrase' and row.get('type') in PHRASE_TYPE_LABELS:
            ps, pt = PHRASE_TYPE_LABELS[row['type']]
            badges.append(f'<span class="od-b l-tag">{bi(ps, pt)}</span>')
        else:
            badges.append(f'<span class="od-b l-tag">{bi(label_s, label_t)}</span>')
        if layer == 'collocation' and row.get('pattern'):
            badges.append(f'<span class="od-b">{escape(row["pattern"])}</span>')

    lvl = cefr_badge(row.get('level'))
    if lvl:
        badges.append(lvl)

    exams = set(row.get('exam_tags') or [])
    for tag in EXAM_ORDER:
        if tag in exams:
            es, et = EXAM_LABELS[tag]
            badges.append(f'<span class="od-b">{bi(es, et)}</span>')
    badges.extend(f'<span class="od-b">{escape(tag.upper())}</span>' for tag in row.get('list_tags', []))

    if row.get('confidence') == 'low':
        badges.append(f'<span class="od-b warn">{bi("仅供参考", "僅供參考")}</span>')

    if badges:
        parts.append(f'<div class="od-meta">{"".join(badges)}</div>')

    # Standard form / spelling variants
    notes = []
    if row.get('standard_form'):
        notes.append(f'{bi("标准写法", "標準寫法")} <b>{link_word(row["standard_form"], valid_keys)}</b>')
    variants = row.get('spelling_variants') or []
    if variants:
        v_links = ' / '.join(f'<b>{link_word(v, valid_keys)}</b>' for v in variants)
        notes.append(f'{bi("亦作", "亦作")} {v_links}')
    if notes:
        parts.append(f'<div class="od-bar">{"<span class=\"sep\">·</span>".join(notes)}</div>')

    # Headword-level IPA (shown unless every sense already carries its own IPA)
    senses = row.get('senses', [])
    defaults = {
        field: row.get(field)
        for field in ('ipa_us', 'ipa_uk')
        if not senses or any(field not in sense for sense in senses)
    }
    head_ipa = ipa_chips(defaults, (audio or {}).get(row['id']))
    if head_ipa:
        parts.append(f'<div class="od-ipa">{head_ipa}</div>')

    # Inflections bar for core headwords
    if layer == 'core' and row.get('inflections'):
        parts.append(render_inflections_bar(row['inflections'], valid_keys))

    # Body by layer type
    if 'senses' in row:
        parts.append(render_senses(row['senses'], valid_keys, audio, ex_audio=ex_audio))
    elif 'names' in row:
        items = []
        for name in row['names']:
            ntype = name.get('type')
            t_badge = ''
            if ntype in PROPER_TYPE_LABELS:
                ns, nt = PROPER_TYPE_LABELS[ntype]
                t_badge = f'<span class="od-b">{bi(ns, nt)}</span>'
            note_s = name.get('note') or ''
            note_t = name.get('note_hant') or note_s
            note_html = f'<span class="od-note">{bi(note_s, note_t)}</span>' if note_s else ''
            items.append(f'<li>{t_badge}<span class="od-zh">{bilingual(name)}</span>{note_html}</li>')
        parts.append(f'<ul class="od-nm">{"".join(items)}</ul>')
    else:
        parts.append(f'<div class="od-pg"><div class="od-zh">{bilingual(row)}</div></div>')

    # Extensions for core words (word family, collocations, related phrases)
    if layer == 'core':
        parts.append(render_usage_notes(row))
        parts.append(render_synonym_groups(row['word'], synonym_groups, valid_keys))
        w_key = row['word'].lower()
        ext = render_extensions(
            row,
            valid_keys,
            related_collocs.get(w_key, ()),
            related_phrases.get(w_key, ()),
            ex_audio=ex_audio,
        )
        if ext:
            parts.append(ext)

    parts.append('</section>')
    return ''.join(parts)


def build_reverse_indexes(directory):
    """Build headword -> top collocations and headword -> top phrases indexes."""
    collocs_by_hw = defaultdict(list)
    for row in records(directory, 'collocations'):
        for hw in row.get('headwords') or []:
            collocs_by_hw[hw.lower()].append(row)
    for hw, items in collocs_by_hw.items():
        items.sort(key=lambda r: (len(r['collocation']), r['collocation'].lower()))
        collocs_by_hw[hw] = items[:MAX_COLLOCATIONS]

    phrases_by_hw = defaultdict(list)
    for row in records(directory, 'phrases'):
        phrase = row['phrase']
        first_word = phrase.split(' ', 1)[0].lower()
        if ' ' in phrase and first_word.isalpha():
            phrases_by_hw[first_word].append(row)
    for hw, items in phrases_by_hw.items():
        items.sort(key=lambda r: (
            0 if any(s.get('examples') for s in r.get('senses', [])) else 1,
            CEFR_ORDER.get(r.get('level'), 9),
            len(r['phrase']),
            r['phrase'].lower(),
        ))
        phrases_by_hw[hw] = items[:MAX_PHRASES]

    return collocs_by_hw, phrases_by_hw


def format_infl_types(types):
    ordered = [t for t in INFL_ORDER if t in types] + sorted(t for t in types if t not in INFL_LABELS)
    out = []
    for t in ordered:
        if t in INFL_LABELS:
            s, tr = INFL_LABELS[t]
            out.append(bi(s, tr))
        else:
            out.append(escape(t))
    return ' · '.join(out)


def dictionary(directory, css_name='open-learner-dict.css', audio=None, ex_audio=None):
    # First pass: collect all valid lookup keys so entry:// links never dead-link.
    valid_keys = set()
    layer_rows = []
    lemma_ids = {}
    for name, word_field, label_s, label_t in LAYERS:
        rows = list(records(directory, name))
        layer_rows.append((name, word_field, label_s, label_t, rows))
        for row in rows:
            if name in ('core', 'gloss'):
                lemma_ids[row['word']] = row['id']
            key = row[word_field].lower()
            valid_keys.add(key)
            standard = row.get('standard_form', '').lower()
            if standard:
                valid_keys.add(standard)
            for form in row.get('lookup_forms', []):
                valid_keys.add(form)

    lemmas_by_form = defaultdict(dict)
    for row in records(directory, 'inflections'):
        form_key = row['form'].lower()
        valid_keys.add(form_key)
        lemmas = lemmas_by_form[form_key]
        for lemma in row['lemmas']:
            lemmas.setdefault(lemma['lemma'], set()).update(lemma['types'])

    aliases = []
    if (directory / 'jsonl/lookup_aliases.jsonl').exists():
        aliases = sorted(records(directory, 'lookup_aliases'), key=lambda row: row['kind'] != 'reviewed')
        for row in aliases:
            valid_keys.add(row['key'])

    related_collocs, related_phrases = build_reverse_indexes(directory)
    synonym_groups = released_notes(directory)

    # Second pass: render each page.
    pages = defaultdict(list)
    for name, word_field, label_s, label_t, rows in layer_rows:
        for row in rows:
            page = entry_html(
                row, word_field, label_s, label_t,
                valid_keys, related_collocs, related_phrases, audio=audio, ex_audio=ex_audio,
                synonym_groups=synonym_groups.get(row[word_field], ()),
            )
            key = row[word_field].lower()
            pages[key].append(page)
            standard = row.get('standard_form', '').lower()
            if standard and standard != key:
                pages[standard].append(page)
            for form in row.get('lookup_forms', []):
                pages[form].append(page)

    for form, lemmas in lemmas_by_form.items():
        items = []
        for lemma, types in sorted(lemmas.items()):
            target = (
                f'<span class="od-iw">{escape(lemma)}</span>'
                if lemma.lower() == form
                else link_word(lemma, valid_keys, 'od-iw')
            )
            items.append(
                f'<li data-layer="inflection" data-id="{escape(lemma_ids[lemma])}">'
                f'{target}<span class="od-it">{format_infl_types(types)}</span></li>'
            )
        pages[form].append(
            f'<section class="od-sec">'
            f'<div class="od-et">{bi("词形还原", "詞形還原")}</div>'
            f'<ul class="od-infl">{"".join(items)}</ul>'
            f'</section>'
        )

    redirects = {}
    for row in aliases:
        key, target = row['key'], row['target']
        target = redirects.get(target, target)
        if key in pages or key in redirects or target not in pages:
            raise ValueError(f'无效 MDX 别名：{key!r} → {target!r}')
        redirects[key] = target

    link_tag = f'<link rel="stylesheet" href="{escape(css_name)}">{FALLBACK_STYLE}'
    entries = {}
    for key, parts in pages.items():
        uid = 'od-' + hashlib.md5(key.encode('utf-8')).hexdigest()[:8]
        toggle_btn = (
            f'<span class="od-tbtns">'
            f'<label class="od-ebtn" for="{uid}-en" title="纯英英模式 / English-only"></label>'
            f'<label class="od-tbtn" for="{uid}" title="切换简繁 / 切換簡繁"></label>'
            f'</span>'
        )
        first = parts[0]
        # Inject the toggle button into the first section's header if present; otherwise place a floating bar.
        if '</div></div>' in first:
            first = first.replace('</div></div>', f'</div>{toggle_btn}</div>', 1)
            body = first + ''.join(parts[1:])
        else:
            body = f'<div class="od-hd"><div></div>{toggle_btn}</div>' + ''.join(parts)
        entries[key] = (
            f'{link_tag}<article class="od">'
            f'<input type="checkbox" class="od-tc" id="{uid}">'
            f'<input type="checkbox" class="od-ec" id="{uid}-en">'
            f'<div class="od-w">{body}</div>'
            f'</article>'
        )

    entries.update({key: f'@@@LINK={target}' for key, target in redirects.items()})
    return entries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release-dir', type=Path, default=ROOT / 'release/1.0.0')
    parser.add_argument('--output', type=Path, help='Destination .mdx file')
    parser.add_argument('--audio-manifest', type=Path, help='Audio manifest next to the matching MDD')
    parser.add_argument('--examples-audio-manifest', type=Path, help='Optional examples/collocations audio manifest for .1.mdd')
    args = parser.parse_args()
    default_dir = args.audio_manifest.parent if args.audio_manifest else args.release_dir / 'exports'
    output = args.output or default_dir / 'open-learner-dict.mdx'
    if output.suffix.lower() != '.mdx':
        parser.error('--output 需要 .mdx 扩展名')
    try:
        from mdict_utils.base.writemdict import MDictWriter as _BaseMDictWriter, _OffsetTableEntry
    except ImportError as error:
        parser.error(f'需要 mdict-utils==1.3.14（{error}）')

    import re as _re
    import string as _string
    _strip_re = _re.compile(f'[{_re.escape(_string.punctuation)} ]+')

    class MDictWriter(_BaseMDictWriter):
        """MDictWriter using standard MDict Stripkey="Yes" sort order."""

        def _build_offset_table(self, d):
            items = list(d.items())
            items.sort(key=lambda item: (_strip_re.sub('', item[0].lower()), item[0].lower(), item[0]))
            self._offset_table = []
            offset = 0
            for key, record in items:
                key_enc = key.encode(self._python_encoding)
                key_null = (key + '\0').encode(self._python_encoding)
                key_len = len(key_enc) // self._encoding_length
                record_null = record if self._is_mdd else (record + '\0').encode(self._python_encoding)
                self._offset_table.append(_OffsetTableEntry(
                    key=key_enc,
                    key_null=key_null,
                    key_len=key_len,
                    record_null=record_null,
                    offset=offset,
                ))
                offset += len(record_null)
            self._total_record_len = offset

        def _write_header(self, f):
            import io
            import struct
            import zlib
            buf = io.BytesIO()
            super()._write_header(buf)
            raw = buf.getvalue()
            header_bytes = raw[4:-4]
            header_text = header_bytes.decode('utf_16_le')
            if 'Stripkey=' not in header_text and 'StripKey=' not in header_text:
                header_text = header_text.replace('KeyCaseSensitive="No" ', 'Stripkey="Yes" KeyCaseSensitive="No" ', 1)
                header_bytes = header_text.encode('utf_16_le')
            f.write(struct.pack(b'>L', len(header_bytes)))
            f.write(header_bytes)
            f.write(struct.pack(b'<L', zlib.adler32(header_bytes) & 0xffffffff))
    manifest = json.loads((args.release_dir / 'MANIFEST.json').read_text(encoding='utf-8'))
    title = f'open-learner-dict {manifest["version"]}'
    description = (
        f'{escape(title)} · Open-Source English–Chinese Learner Dictionary<br>'
        f'<a href="{SOURCE}">greypapl / open-learner-dict contributors</a><br>'
        f'<a href="{LICENSE}">CC BY-SA 4.0</a> · Built for Eudic & GoldenDict'
    )
    if manifest.get('stats', {}).get('list_tags'):
        description += (
            '<br><a href="https://www.newgeneralservicelist.com/word-lists">NGSL and NAWL 1.2</a>'
            ' by Charles Browne, Brent Culligan and Joseph Phillips (CC BY-SA 4.0).'
        )
    audio = None
    if args.audio_manifest:
        from audio_manifest import MDD_NAME, load_audio

        try:
            audio = load_audio(args.audio_manifest, manifest['version'], mdd=True)
        except (OSError, ValueError, KeyError) as error:
            parser.error(str(error))
        source_mdd = args.audio_manifest.with_name(MDD_NAME)
    ex_audio = None
    ex_manifest = args.examples_audio_manifest
    if not ex_manifest and args.audio_manifest:
        candidate_ex = args.audio_manifest.with_name('examples-audio-manifest.json')
        if candidate_ex.is_file():
            ex_manifest = candidate_ex
    if ex_manifest:
        ex_data = json.loads(ex_manifest.read_text(encoding='utf-8'))
        ex_audio = {clip['resource'] for clip in ex_data.get('clips', []) if clip.get('resource')}
    css_path = output.with_suffix('.css')
    entries = dictionary(args.release_dir, css_name=css_path.name, audio=audio, ex_audio=ex_audio)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temporary:
        staged = Path(temporary) / output.name
        with staged.open('wb') as stream:
            MDictWriter(entries, title, description).write(stream)
        if audio and source_mdd.resolve() != output.with_suffix('.mdd').resolve():
            staged_mdd = staged.with_suffix('.mdd')
            shutil.copyfile(source_mdd, staged_mdd)
            staged_mdd.replace(output.with_suffix('.mdd'))
        staged.replace(output)
    speaker_css = (
        '.od .od-spk{display:inline-block;padding:2px 5px;color:inherit;text-decoration:none}'
        '.od .od-ex-play{display:inline-flex;align-items:center;justify-content:center;width:19px;height:19px;'
        'margin-right:6px;border-radius:999px;background:var(--ac-bg);color:var(--ac);font-size:9px;'
        'text-decoration:none;vertical-align:1px;flex-shrink:0}'
        '.od .od-ex-play:hover{filter:brightness(.92);text-decoration:none}'
    )
    css_path.write_text(CSS + ('\n' + speaker_css + '\n' if (audio or ex_audio) else ''), encoding='utf-8')
    size_mb = output.stat().st_size / (1024 * 1024)
    print(f'{output} · {len(entries):,} 个查词键 · {size_mb:.2f} MB (+ {css_path.name})')


if __name__ == '__main__':
    main()
