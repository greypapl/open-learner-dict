#!/usr/bin/env python3
"""Export open-learner-dict v1.1.0 JSONL release into lightweight shards for
the「接了个词」WeChat Mini Program (`dict_rich`, `dict_words_patch.jsonl`,
and `miniprogram/data/common-words.js`).

Usage:
  python -X utf8 -I scripts/export_lite.py --all \
      --out "c:/path/to/tools/dict-pipeline/out" \
      --common-words-out "c:/path/to/miniprogram/data/common-words.js"
"""

from __future__ import annotations

import argparse
import collections
import json
import re
import sys
from pathlib import Path
from typing import Any

DEFAULT_SOURCE = Path(__file__).resolve().parent.parent / "release" / "1.1.0" / "jsonl"
ALLOWED_PHRASE_LEVELS = {"A1", "A2", "B1", "B2"}
COMPACT_CEFR_LEVELS = {"A1", "A2", "B1", "B2", "C1"}
CEFR_ORDER = {"A1": 1, "A2": 2, "B1": 3, "B2": 4, "C1": 5, "C2": 6}

MAX_COLLOCATIONS = 8
MAX_PHRASES = 6
DEFAULT_SHARD_MAX_BYTES = 10 * 1024 * 1024  # 10 MB
DEFAULT_SHARD_MAX_DOCS = 10_000
COMMON_WORDS_LIMIT = 8000

INFL_LABELS_ZH = {
    "plural": "复数",
    "third_person": "三单",
    "past": "过去式",
    "past_participle": "过去分词",
    "present_participle": "现在分词",
    "comparative": "比较级",
    "superlative": "最高级",
    "present": "现在时",
    "archaic": "古语",
}

PHRASE_STOPWORDS = {
    "a", "an", "the", "of", "to", "in", "on", "at", "for", "with", "by",
    "from", "as", "into", "onto", "off", "out", "up", "down", "over",
    "under", "about", "around", "through", "after", "before", "between",
    "among", "is", "are", "was", "were", "be", "been", "being", "it",
    "its", "one", "ones", "sb", "sth", "someone", "something", "somebody",
    "my", "your", "his", "her", "our", "their", "me", "him", "us", "them",
    "this", "that", "these", "those", "and", "or", "but", "not", "no",
    "all", "any", "some", "so", "very", "too", "do", "does", "did",
    "have", "has", "had", "get", "got", "make", "made", "take", "took",
    "give", "gave", "go", "went", "come", "came", "you", "i", "we",
    "they", "he", "she",
}

TOKEN_RE = re.compile(r"[a-zA-Z]+")
SIMPLE_JS_KEY_RE = re.compile(r"^[a-z]+$")


def iter_jsonl(path: Path):
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if s:
                yield json.loads(s)


def json_line(obj: dict[str, Any]) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def format_infl_label(lemma: str, types: list[str]) -> str:
    zh_types = []
    for t in types:
        lbl = INFL_LABELS_ZH.get(t, t)
        if lbl not in zh_types:
            zh_types.append(lbl)
    return f"{lemma} 的{'/'.join(zh_types)}"


def build_concise_tr(senses: list[dict[str, Any]], max_lines: int = 3) -> str:
    """Build concise multi-line Chinese translation grouped by POS (<=3 lines),
    ordered by modern usage frequency as preserved in open-learner-dict."""
    pos_order: list[str] = []
    pos_glosses: dict[str, list[str]] = {}
    pos_seen: dict[str, set[str]] = {}

    for s in senses or []:
        pos = (s.get("pos") or "").strip()
        zh = (s.get("zh") or "").strip()
        if not zh:
            continue
        if pos not in pos_glosses:
            pos_order.append(pos)
            pos_glosses[pos] = []
            pos_seen[pos] = set()
        parts = [p.strip() for p in re.split(r"[,，;；]+", zh) if p.strip()]
        picked = 0
        for p in parts:
            if p not in pos_seen[pos]:
                pos_seen[pos].add(p)
                pos_glosses[pos].append(p)
                picked += 1
                if picked >= 2:
                    break

    lines: list[str] = []
    for pos in pos_order[:max_lines]:
        glosses = pos_glosses[pos]
        kept: list[str] = []
        total_len = 0
        for g in glosses:
            if kept and (len(kept) >= 4 or total_len + len(g) + 1 > 22):
                break
            kept.append(g)
            total_len += len(g) + 1
        text = "；".join(kept)
        lines.append(f"{pos} {text}" if pos else text)
    return "\n".join(lines)


def compact_sense(s: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if s.get("pos"):
        out["pos"] = s["pos"]
    gr = (s.get("grammar_tag") or "").strip()
    if gr:
        out["gr"] = gr if (gr.startswith("[") and gr.endswith("]")) else f"[{gr}]"
    if s.get("ipa_us"):
        out["us"] = s["ipa_us"]
    if s.get("ipa_uk"):
        out["uk"] = s["ipa_uk"]
    zh = (s.get("zh") or "").strip()
    if zh:
        out["zh"] = zh
    zh_t = (s.get("zh_hant") or "").strip()
    if zh_t and zh_t != zh:
        out["zhT"] = zh_t
    en = (s.get("en_short") or "").strip()
    if en:
        out["en"] = en
    reg = [r for r in (s.get("register") or []) if r]
    if reg:
        out["reg"] = reg
    pat = [p for p in (s.get("patterns") or []) if p]
    if pat:
        out["pat"] = pat
    examples = []
    for e in s.get("examples") or []:
        e_en = (e.get("en") or "").strip()
        e_zh = (e.get("zh") or "").strip()
        if not e_en and not e_zh:
            continue
        item: dict[str, str] = {"en": e_en, "zh": e_zh}
        e_zht = (e.get("zh_hant") or "").strip()
        if e_zht and e_zht != e_zh:
            item["zhT"] = e_zht
        examples.append(item)
    if examples:
        out["ex"] = examples
    syn = [x for x in (s.get("synonyms") or []) if x]
    if syn:
        out["syn"] = syn
    ant = [x for x in (s.get("antonyms") or []) if x]
    if ant:
        out["ant"] = ant
    return out


def build_colloc_index(source_dir: Path) -> dict[str, list[dict[str, str]]]:
    raw: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for row in iter_jsonl(source_dir / "collocations.jsonl"):
        for hw in row.get("headwords") or []:
            raw[hw.lower()].append(row)

    out: dict[str, list[dict[str, str]]] = {}
    for hw, items in raw.items():
        items.sort(key=lambda r: (len(r["collocation"]), r["collocation"].lower()))
        seen: set[str] = set()
        compact_list: list[dict[str, str]] = []
        for r in items:
            en = (r.get("collocation") or "").strip()
            if not en or en.lower() in seen:
                continue
            seen.add(en.lower())
            zh = (r.get("zh") or "").strip()
            item: dict[str, str] = {"en": en, "zh": zh}
            zht = (r.get("zh_hant") or "").strip()
            if zht and zht != zh:
                item["zhT"] = zht
            compact_list.append(item)
            if len(compact_list) >= MAX_COLLOCATIONS:
                break
        if compact_list:
            out[hw] = compact_list
    return out


def build_phrase_index(phrases_a1_b2: list[dict[str, Any]], core_keys: set[str]) -> dict[str, list[dict[str, str]]]:
    raw: dict[str, list[tuple[int, dict[str, Any]]]] = collections.defaultdict(list)
    for row in phrases_a1_b2:
        phrase = (row.get("phrase") or "").strip()
        if " " not in phrase:
            continue
        tokens = [t.lower() for t in TOKEN_RE.findall(phrase)]
        if not tokens:
            continue
        first_tok = tokens[0]
        matched: set[str] = set()
        if first_tok in core_keys:
            raw[first_tok].append((0, row))
            matched.add(first_tok)
        for tok in tokens[1:]:
            if tok not in matched and tok not in PHRASE_STOPWORDS and len(tok) >= 3 and tok in core_keys:
                raw[tok].append((1, row))
                matched.add(tok)

    out: dict[str, list[dict[str, str]]] = {}
    for hw, items in raw.items():
        items.sort(
            key=lambda pair: (
                pair[0],
                0 if any(s.get("examples") for s in pair[1].get("senses") or []) else 1,
                CEFR_ORDER.get(pair[1].get("level"), 9),
                len(pair[1]["phrase"]),
                pair[1]["phrase"].lower(),
            )
        )
        seen: set[str] = set()
        compact_list: list[dict[str, str]] = []
        for _, r in items:
            en = (r.get("phrase") or "").strip()
            if not en or en.lower() in seen:
                continue
            seen.add(en.lower())
            senses = r.get("senses") or []
            zh = (senses[0].get("zh") or "").strip() if senses else ""
            zht = (senses[0].get("zh_hant") or "").strip() if senses else ""
            item: dict[str, str] = {"en": en, "zh": zh}
            if zht and zht != zh:
                item["zhT"] = zht
            compact_list.append(item)
            if len(compact_list) >= MAX_PHRASES:
                break
        if compact_list:
            out[hw] = compact_list
    return out


def is_compact_core(row: dict[str, Any]) -> bool:
    rank = row.get("rank")
    if isinstance(rank, int) and rank <= 30_000:
        return True
    if row.get("exam_tags"):
        return True
    if row.get("list_tags"):
        return True
    if row.get("level") in COMPACT_CEFR_LEVELS:
        return True
    return False


def build_core_doc(
    row: dict[str, Any],
    colloc_idx: dict[str, list[dict[str, str]]],
    phrase_idx: dict[str, list[dict[str, str]]],
    also_map: dict[str, list[dict[str, str]]],
    valid_targets: set[str],
) -> dict[str, Any]:
    w = row["word"]
    key = w.lower()
    doc: dict[str, Any] = {
        "_id": key,
        "w": w,
        "kind": "word",
    }
    if row.get("ipa_us"):
        doc["us"] = row["ipa_us"]
    if row.get("ipa_uk"):
        doc["uk"] = row["ipa_uk"]
    syl = (row.get("syllables") or "").strip()
    if syl and "·" in syl:
        doc["syl"] = syl
    if row.get("level"):
        doc["lv"] = row["level"]

    tags: list[str] = []
    for t in (row.get("exam_tags") or []) + (row.get("list_tags") or []):
        if t and t not in tags:
            tags.append(t)
    if tags:
        doc["tags"] = tags

    senses = [compact_sense(s) for s in (row.get("senses") or [])]
    doc["senses"] = [s for s in senses if s]

    tip = row.get("usage_tip")
    if isinstance(tip, dict) and tip.get("zh"):
        t_zh = tip["zh"].strip()
        t_obj: dict[str, str] = {"zh": t_zh}
        t_zht = (tip.get("zh_hant") or "").strip()
        if t_zht and t_zht != t_zh:
            t_obj["zhT"] = t_zht
        doc["tip"] = t_obj

    infl_raw = row.get("inflections") or {}
    infl = {k: v for k, v in infl_raw.items() if v}
    if infl:
        doc["infl"] = infl

    if key in colloc_idx:
        doc["colloc"] = colloc_idx[key]
    if key in phrase_idx:
        doc["phrases"] = phrase_idx[key]

    sv = [v for v in (row.get("spelling_variants") or []) if v]
    if sv:
        doc["vars"] = sv

    also_raw = also_map.get(key)
    if also_raw:
        also_kept = [a for a in also_raw if a["to"] in valid_targets and a["to"] != key]
        if also_kept:
            doc["also"] = also_kept

    return doc


def build_phrase_doc(row: dict[str, Any]) -> dict[str, Any]:
    w = row["phrase"]
    key = w.lower()
    doc: dict[str, Any] = {
        "_id": key,
        "w": w,
        "kind": "phrase",
    }
    if row.get("level"):
        doc["lv"] = row["level"]
    senses = [compact_sense(s) for s in (row.get("senses") or [])]
    doc["senses"] = [s for s in senses if s]
    return doc


def write_sharded_jsonl(
    docs: list[dict[str, Any]],
    out_dir: Path,
    max_bytes: int,
    max_docs: int,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("part*.jsonl"):
        old.unlink()

    shard_idx = 1
    cur_bytes = 0
    cur_docs = 0
    total_bytes = 0
    shards: list[dict[str, Any]] = []

    def open_shard(idx: int):
        p = out_dir / f"part{idx:02d}.jsonl"
        return p, p.open("wb")

    shard_path, fh = open_shard(shard_idx)
    try:
        for doc in docs:
            raw = json_line(doc)
            if cur_docs > 0 and (cur_bytes + len(raw) > max_bytes or cur_docs >= max_docs):
                fh.close()
                shards.append({"file": shard_path.name, "docs": cur_docs, "bytes": cur_bytes})
                shard_idx += 1
                cur_bytes = 0
                cur_docs = 0
                shard_path, fh = open_shard(shard_idx)
            fh.write(raw)
            cur_bytes += len(raw)
            cur_docs += 1
            total_bytes += len(raw)
    finally:
        fh.close()

    if cur_docs > 0:
        shards.append({"file": shard_path.name, "docs": cur_docs, "bytes": cur_bytes})
    elif shard_path.exists():
        shard_path.unlink()

    return {
        "shard_count": len(shards),
        "total_docs": len(docs),
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / (1024 * 1024), 2),
        "shards": shards,
    }


def export_tier(
    tier: str,
    core_rows: list[dict[str, Any]],
    phrases_a1_b2: list[dict[str, Any]],
    colloc_idx: dict[str, list[dict[str, str]]],
    inflections_rows: list[dict[str, Any]],
    aliases_rows: list[dict[str, Any]],
    out_dir: Path,
    shard_max_bytes: int,
    shard_max_docs: int,
) -> dict[str, Any]:
    if tier == "compact":
        selected_core = [r for r in core_rows if is_compact_core(r)]
    elif tier == "full":
        selected_core = core_rows
    else:
        raise ValueError(f"Unknown tier: {tier}")

    core_rank: dict[str, int] = {r["word"].lower(): (r.get("rank") or 999_999) for r in selected_core}
    core_keys = set(core_rank.keys())
    phrase_keys = {r["phrase"].lower() for r in phrases_a1_b2}
    main_keys = core_keys | phrase_keys

    also_map: dict[str, list[dict[str, str]]] = collections.defaultdict(list)
    for row in inflections_rows:
        if not row.get("is_headword"):
            continue
        form_key = (row.get("form") or "").strip().lower()
        if form_key not in core_keys:
            continue
        for lm in row.get("lemmas") or []:
            lemma = (lm.get("lemma") or "").strip()
            lemma_key = lemma.lower()
            if lemma_key in core_keys and lemma_key != form_key:
                also_map[form_key].append({
                    "to": lemma_key,
                    "label": format_infl_label(lemma, lm.get("types") or []),
                })

    phrase_idx = build_phrase_index(phrases_a1_b2, core_keys)

    docs: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    core_doc_count = 0
    for row in selected_core:
        doc = build_core_doc(row, colloc_idx, phrase_idx, also_map, main_keys)
        if doc["_id"] in seen_ids:
            continue
        seen_ids.add(doc["_id"])
        docs.append(doc)
        core_doc_count += 1

    phrase_doc_count = 0
    for row in phrases_a1_b2:
        doc = build_phrase_doc(row)
        if doc["_id"] in seen_ids:
            continue
        seen_ids.add(doc["_id"])
        docs.append(doc)
        phrase_doc_count += 1

    redirect_infl_count = 0
    redirect_phrase_form_count = 0
    redirect_alias_count = 0

    for row in inflections_rows:
        if row.get("is_headword"):
            continue
        form_key = (row.get("form") or "").strip().lower()
        if not form_key or form_key in seen_ids:
            continue
        candidates = []
        for lm in row.get("lemmas") or []:
            lemma = (lm.get("lemma") or "").strip()
            lemma_key = lemma.lower()
            if lemma_key in main_keys and lemma_key != form_key:
                candidates.append((core_rank.get(lemma_key, 999_999), lemma, lemma_key, lm.get("types") or []))
        if not candidates:
            continue
        candidates.sort(key=lambda x: x[0])
        _, lemma, lemma_key, types = candidates[0]
        seen_ids.add(form_key)
        docs.append({
            "_id": form_key,
            "redirect": lemma_key,
            "label": format_infl_label(lemma, types),
            "types": types,
        })
        redirect_infl_count += 1

    for row in phrases_a1_b2:
        target = (row.get("phrase") or "").strip()
        target_key = target.lower()
        if target_key not in main_keys:
            continue
        for lf in row.get("lookup_forms") or []:
            lf_key = lf.strip().lower()
            if not lf_key or lf_key == target_key or lf_key in seen_ids:
                continue
            seen_ids.add(lf_key)
            docs.append({
                "_id": lf_key,
                "redirect": target_key,
                "label": f"{target} 的变形",
                "types": ["phrase_form"],
            })
            redirect_phrase_form_count += 1

    for row in aliases_rows:
        key = (row.get("key") or "").strip().lower()
        target = (row.get("target") or "").strip()
        target_key = target.lower()
        if not key or not target_key or key == target_key or key in seen_ids:
            continue
        if target_key not in main_keys:
            continue
        seen_ids.add(key)
        docs.append({
            "_id": key,
            "redirect": target_key,
            "label": f"同 {target}",
            "types": ["alias"],
        })
        redirect_alias_count += 1

    tier_dir = out_dir / f"dict_rich_{tier}"
    shard_stats = write_sharded_jsonl(docs, tier_dir, shard_max_bytes, shard_max_docs)
    shard_stats.update({
        "tier": tier,
        "core_words": core_doc_count,
        "phrases": phrase_doc_count,
        "redirects": redirect_infl_count + redirect_phrase_form_count + redirect_alias_count,
        "redirects_breakdown": {
            "inflections": redirect_infl_count,
            "phrase_forms": redirect_phrase_form_count,
            "aliases": redirect_alias_count,
        },
    })
    return shard_stats


def load_existing_dict_words(dict_words_dir: Path) -> list[dict[str, Any]]:
    files = sorted(
        [p for p in dict_words_dir.iterdir() if re.match(r"^dict_words\.part\d+\.json$", p.name)],
        key=lambda p: int(re.search(r"\d+", p.name).group(0)),
    )
    records: list[dict[str, Any]] = []
    for p in files:
        for row in iter_jsonl(p):
            records.append(row)
    return records


def build_dict_words_patch_and_common(
    core_by_key: dict[str, dict[str, Any]],
    dict_words_dir: Path,
    out_dir: Path,
    common_words_out: Path | None,
) -> dict[str, Any]:
    existing_records = load_existing_dict_words(dict_words_dir)
    patch_path = out_dir / "dict_words_patch.jsonl"

    matched = 0
    total_existing = len(existing_records)
    patch_bytes = 0
    patch_map: dict[str, tuple[str, str]] = {}

    with patch_path.open("wb") as fh:
        for rec in existing_records:
            w = rec.get("_id")
            if not isinstance(w, str):
                continue
            key = w.lower()
            core = core_by_key.get(key)
            if not core:
                continue
            ph = (core.get("ipa_us") or core.get("ipa_uk") or "").strip()
            tr = build_concise_tr(core.get("senses") or [], max_lines=3)
            if not tr:
                continue
            patch_map[w] = (ph, tr)
            raw = json_line({"_id": w, "ph": ph, "tr": tr})
            fh.write(raw)
            patch_bytes += len(raw)
            matched += 1

    report: dict[str, Any] = {
        "existing_dict_words": total_existing,
        "patched_words": matched,
        "coverage_pct": round(matched / total_existing * 100, 2) if total_existing else 0.0,
        "patch_file": str(patch_path.name),
        "patch_bytes": patch_bytes,
        "patch_mb": round(patch_bytes / (1024 * 1024), 2),
    }

    if common_words_out is not None:
        old_bytes = common_words_out.stat().st_size if common_words_out.exists() else 0
        ov_path = dict_words_dir.parent / "tr-overrides.json"
        overrides = json.loads(ov_path.read_text(encoding="utf-8")) if ov_path.exists() else {}

        valid = [
            r for r in existing_records
            if isinstance(r.get("_id"), str)
            and isinstance(r.get("frq"), (int, float))
            and 0 < r["frq"] < 999_999
        ]
        valid.sort(key=lambda r: r["frq"])
        top = valid[:COMMON_WORDS_LIMIT]

        replaced_count = 0
        lines: list[str] = []
        for r in top:
            w = r["_id"]
            if w in patch_map:
                ph, tr = patch_map[w]
                replaced_count += 1
            else:
                ph = str(r.get("ph") or "")
                tr = "\n".join(str(overrides.get(w) or r.get("tr") or "").split("\n")[:3])
            key_js = w if SIMPLE_JS_KEY_RE.match(w) else json.dumps(w, ensure_ascii=False)
            val_js = json.dumps([ph, tr, r["frq"]], ensure_ascii=False, separators=(",", ":"))
            lines.append(f"  {key_js}: {val_js},")

        header = (
            f"// 自动生成,勿手改。源 open-learner-dict v1.1.0 + dict_words frq 升序前 {len(top)} 高频词\n"
            f"// 格式:{{ 词: [美式音标, 释义(≤3行,\\n分隔,按现代常用度排序), 频rank] }}\n"
            "module.exports = {\n"
        )
        body = header + "\n".join(lines) + "\n}\n"
        common_words_out.parent.mkdir(parents=True, exist_ok=True)
        common_words_out.write_text(body, encoding="utf-8")
        new_bytes = len(body.encode("utf-8"))
        report["common_words"] = {
            "count": len(top),
            "replaced_by_open_dict": replaced_count,
            "replaced_pct": round(replaced_count / len(top) * 100, 2) if top else 0.0,
            "old_bytes": old_bytes,
            "new_bytes": new_bytes,
            "old_kb": round(old_bytes / 1024, 1),
            "new_kb": round(new_bytes / 1024, 1),
        }

    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Export open-learner-dict v1.1.0 for WeChat Mini Program.")
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE, help="Path to release/1.1.0/jsonl directory")
    parser.add_argument("--out", type=Path, required=True, help="Output directory (tools/dict-pipeline/out)")
    parser.add_argument("--tier", choices=["compact", "full"], help="Export a single tier")
    parser.add_argument("--all", action="store_true", help="Export both compact and full tiers")
    parser.add_argument("--dict-words-dir", type=Path, default=None, help="Dir containing dict_words.part*.json (default: --out)")
    parser.add_argument("--common-words-out", type=Path, default=None, help="Output path for miniprogram/data/common-words.js")
    parser.add_argument("--shard-max-bytes", type=int, default=DEFAULT_SHARD_MAX_BYTES)
    parser.add_argument("--shard-max-docs", type=int, default=DEFAULT_SHARD_MAX_DOCS)
    args = parser.parse_args()

    tiers = ["compact", "full"] if args.all else ([args.tier] if args.tier else ["compact"])
    source_dir: Path = args.source
    out_dir: Path = args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    dict_words_dir = args.dict_words_dir or out_dir

    print(f"Loading source data from {source_dir} ...")
    core_rows = list(iter_jsonl(source_dir / "core.jsonl"))
    phrases_a1_b2 = [
        r for r in iter_jsonl(source_dir / "phrases.jsonl")
        if r.get("level") in ALLOWED_PHRASE_LEVELS
    ]
    colloc_idx = build_colloc_index(source_dir)
    inflections_rows = list(iter_jsonl(source_dir / "inflections.jsonl"))
    aliases_rows = list(iter_jsonl(source_dir / "lookup_aliases.jsonl"))
    print(
        f"Loaded: core={len(core_rows)}, phrases(A1-B2)={len(phrases_a1_b2)}, "
        f"inflections={len(inflections_rows)}, aliases={len(aliases_rows)}"
    )

    report: dict[str, Any] = {
        "source": str(source_dir),
        "tiers": {},
    }

    for tier in tiers:
        print(f"Exporting tier={tier} ...")
        stats = export_tier(
            tier=tier,
            core_rows=core_rows,
            phrases_a1_b2=phrases_a1_b2,
            colloc_idx=colloc_idx,
            inflections_rows=inflections_rows,
            aliases_rows=aliases_rows,
            out_dir=out_dir,
            shard_max_bytes=args.shard_max_bytes,
            shard_max_docs=args.shard_max_docs,
        )
        report["tiers"][tier] = stats
        print(
            f"  [{tier}] docs={stats['total_docs']} "
            f"(core={stats['core_words']}, phrases={stats['phrases']}, redirects={stats['redirects']}), "
            f"shards={stats['shard_count']}, size={stats['total_mb']} MB"
        )

    core_by_key = {r["word"].lower(): r for r in core_rows}
    if any(re.match(r"^dict_words\.part\d+\.json$", p.name) for p in dict_words_dir.iterdir()):
        print("Building dict_words_patch.jsonl (and common-words.js if requested) ...")
        patch_report = build_dict_words_patch_and_common(
            core_by_key=core_by_key,
            dict_words_dir=dict_words_dir,
            out_dir=out_dir,
            common_words_out=args.common_words_out,
        )
        report["dict_words_patch"] = patch_report
        print(
            f"  [patch] patched={patch_report['patched_words']}/{patch_report['existing_dict_words']} "
            f"({patch_report['coverage_pct']}%), size={patch_report['patch_mb']} MB"
        )
        if "common_words" in patch_report:
            cw = patch_report["common_words"]
            print(
                f"  [common-words.js] count={cw['count']}, replaced={cw['replaced_by_open_dict']} "
                f"({cw['replaced_pct']}%), {cw['old_kb']} KB -> {cw['new_kb']} KB"
            )

    report_path = out_dir / "export_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote report: {report_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
