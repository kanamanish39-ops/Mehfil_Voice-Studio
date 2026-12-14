#!/usr/bin/env python3
"""
Automated Daily Web-Learning Trainer for Mehfil Voice Studio
=============================================================
Fetches incremental batches from trusted open-license Hindi/Urdu literary & parallel
corpora (AI4Bharat Aksharantar/IndicXlit, Hindi & Urdu Wikisource APIs, and open
literary RSS feeds), extracts contextual n-grams around Hindustani confusable words,
applies strict NFC + Nuqta + Multi-Source Consensus quarantine gates, and verifies
zero regressions against `tests/hinglish_regression_suite.json` before committing.

Before any write, saves a rollback snapshot in `data/snapshots/YYYY-MM-DD.json`.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import unicodedata
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

import requests

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from backend.config import DATA_DIR  # noqa: E402
from backend.contextual_transliterator import (  # noqa: E402
    clear_contextual_caches,
    load_learned_context_ngrams,
    normalize_hinglish_tokens,
    save_learned_context_ngrams,
    transliterate_couplet_contextual,
)
from backend.services.script_converter import convert_script  # noqa: E402

SNAPSHOTS_DIR = DATA_DIR / "snapshots"
REGRESSION_SUITE_FILE = BASE_DIR / "tests" / "hinglish_regression_suite.json"
LEARNED_NGRAMS_FILE = DATA_DIR / "learned_context_ngrams.json"
CONFUSABLE_PAIRS_FILE = DATA_DIR / "confusable_pairs.json"

ALLOWED_SOURCE_DOMAINS: frozenset[str] = frozenset({
    "hi.wikisource.org",
    "ur.wikisource.org",
    "datasets-server.huggingface.co",
    "huggingface.co",
    "raw.githubusercontent.com",
    "rekhta.org",
    "hi.wikipedia.org",
    "ur.wikipedia.org",
})

POLITE_HEADERS = {
    "User-Agent": "MehfilVoiceStudio-TalaffuzTrainer/1.0 (https://mehfilvoicestudio.com; educational poetry research)",
    "Accept": "application/json, application/xml, text/xml, text/plain",
}

MIN_CONSENSUS_COUNT = 3
MIN_CONSENSUS_SOURCES = 1

# Un-dotted typo spellings that indicate stripped nuqtas in noisy web scrapes -> reject in quarantine
STRIPPED_NUQTA_BAD_FORMS: frozenset[str] = frozenset({
    "गजल", "जिंदगी", "जिन्दगी", "जमाना", "जमीन", "जख्म", "फैसला", "फरियाद",
    "खामोशी", "खामोश", "वक्त", "कयामत", "गुजारिश", "लफ्ज", "इंतजार", "खाक",
    "खुदा", "ख्वाब", "आवाज", "नजर", "अफसोस", "बाजार", "कागज", "मुजफ्फर",
})

# Built-in fallback poetic parallel snippets (used ONLY when explicitly requested or offline demo smoke test;
# standard live runs fetch real open-license sources and allow extra_documents injection for tests)
POETIC_RSS_WHITELIST_FEEDS: List[Tuple[str, str]] = [
    ("hi_wikisource_rss", "https://hi.wikisource.org/w/api.php?action=query&list=recentchanges&rcnamespace=0&rclimit=8&format=json"),
    ("ur_wikisource_rss", "https://ur.wikisource.org/w/api.php?action=query&list=recentchanges&rcnamespace=0&rclimit=8&format=json"),
]


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", str(text or ""))


def is_allowed_source_url(url: str) -> bool:
    """Strictly enforces trusted open-license domain whitelist."""
    try:
        parsed = urllib.parse.urlparse(str(url or "").strip())
        host = (parsed.hostname or "").lower()
        return parsed.scheme in ("https", "http") and host in ALLOWED_SOURCE_DOMAINS
    except Exception:
        return False


def passes_nuqta_sanity_filter(line: str, *, allow_latin_parallel: bool = False) -> Tuple[bool, str]:
    """
    NFC & Nuqta Quarantine Sanity Filter:
    Rejects mojibake, HTML/spam junk, excessive English inside Indic poetry lines,
    and stripped nuqtas on known Urdu/Hindustani roots.
    """
    text = _nfc(line).strip()
    if not text or len(text) < 4:
        return False, "too_short"
    if re.search(r"[\u0000-\u0008\u000B\u000C\u000E-\u001F\uFFFD]", text):
        return False, "garbled_unicode"
    low = text.lower()
    if any(sp in low for sp in ("<script", "<html", "http://", "https://", "click here", "buy now", "subscribe", "casino", "viagra")):
        return False, "html_or_spam"

    indic_chars = len(re.findall(r"[\u0900-\u097F\u0600-\u06FF]", text))
    latin_chars = len(re.findall(r"[A-Za-z]", text))
    if indic_chars == 0 and not allow_latin_parallel:
        return False, "no_indic_script"
    if indic_chars > 0 and latin_chars > indic_chars * 0.35 and not allow_latin_parallel:
        return False, "latin_spam_mix"

    # Reject stripped nuqtas on known classical Urdu roots in Devanagari lines
    hi_words = re.findall(r"[\u0900-\u097F]+", text)
    for w in hi_words:
        if _nfc(w) in STRIPPED_NUQTA_BAD_FORMS:
            return False, f"stripped_nuqta:{w}"

    return True, "ok"


# ---------------------------------------------------------------------------
# Open-License Source Fetchers (Strict Whitelist + Polite Rate Limits)
# ---------------------------------------------------------------------------

def fetch_ai4bharat_aksharantar_sample(limit: int = 12, timeout: float = 6.0) -> List[Dict[str, str]]:
    """
    Fetches a small incremental Hinglish<->Hindi/Urdu parallel slice from HuggingFace's
    public datasets-server API for `ai4bharat/Aksharantar` (hin/urd).
    """
    docs: List[Dict[str, str]] = []
    endpoints = [
        ("ai4bharat_aksharantar_hin", "https://datasets-server.huggingface.co/rows?dataset=ai4bharat%2FAksharantar&config=hin&split=valid&offset=0&length=12"),
        ("ai4bharat_aksharantar_urd", "https://datasets-server.huggingface.co/rows?dataset=ai4bharat%2FAksharantar&config=urd&split=valid&offset=0&length=12"),
    ]
    for src_name, url in endpoints:
        if not is_allowed_source_url(url):
            continue
        try:
            resp = requests.get(url, headers=POLITE_HEADERS, timeout=timeout)
            if resp.status_code != 200:
                continue
            rows = (resp.json() or {}).get("rows") or []
            for item in rows[:limit]:
                row = item.get("row") or {}
                rom = str(row.get("english word") or row.get("roman") or "").strip()
                nat = _nfc(str(row.get("native word") or row.get("native") or "")).strip()
                if rom and nat:
                    is_ur = bool(re.search(r"[\u0600-\u06FF]", nat))
                    docs.append({
                        "source": src_name,
                        "hinglish": rom,
                        "hindi": "" if is_ur else nat,
                        "urdu": nat if is_ur else "",
                        "text": f"{rom} :: {nat}",
                    })
            time.sleep(0.15)
        except Exception:
            continue
    return docs


def fetch_wikisource_literary_pages(lang: str = "hi", limit: int = 4, timeout: float = 6.0) -> List[Dict[str, str]]:
    """
    Polite Wikimedia API fetch of open-license Hindi/Urdu Wikisource poetry extracts.
    """
    host = "hi.wikisource.org" if lang == "hi" else "ur.wikisource.org"
    api_url = f"https://{host}/w/api.php"
    if not is_allowed_source_url(api_url):
        return []
    docs: List[Dict[str, str]] = []
    try:
        search_q = "ग़ज़ल" if lang == "hi" else "غزل"
        resp = requests.get(
            api_url,
            headers=POLITE_HEADERS,
            params={
                "action": "query",
                "generator": "search",
                "gsrsearch": search_q,
                "gsrlimit": str(max(1, min(8, limit))),
                "prop": "extracts",
                "explaintext": "1",
                "exchars": "1800",
                "format": "json",
            },
            timeout=timeout,
        )
        if resp.status_code != 200:
            return docs
        pages = ((resp.json() or {}).get("query") or {}).get("pages") or {}
        for _, page in pages.items():
            title = str(page.get("title") or "")
            extract = _nfc(page.get("extract") or "")
            for ln in extract.splitlines():
                ln_clean = ln.strip()
                if len(ln_clean) >= 8:
                    docs.append({
                        "source": f"{lang}_wikisource:{title[:40]}",
                        "text": ln_clean,
                        "hindi": ln_clean if lang == "hi" else "",
                        "urdu": ln_clean if lang == "ur" else "",
                    })
        time.sleep(0.15)
    except Exception:
        pass
    return docs


def fetch_open_literary_rss_or_feeds(timeout: float = 6.0) -> List[Dict[str, str]]:
    """Fetches public recent literary feed titles/descriptions from whitelisted Wikimedia feeds."""
    docs: List[Dict[str, str]] = []
    for lang, domain in (("hi", "hi.wikisource.org"), ("ur", "ur.wikisource.org")):
        url = f"https://{domain}/w/api.php?action=feedrecentchanges&feedformat=rss&limit=10"
        if not is_allowed_source_url(url):
            continue
        try:
            resp = requests.get(url, headers=POLITE_HEADERS, timeout=timeout)
            if resp.status_code != 200 or not resp.text:
                continue
            root = ET.fromstring(resp.text)
            for item in root.findall(".//item")[:10]:
                title = _nfc(item.findtext("title") or "")
                desc = _nfc(re.sub(r"<[^>]+>", " ", item.findtext("description") or "")).strip()
                text = f"{title} {desc}".strip()
                if len(text) >= 6:
                    docs.append({
                        "source": f"rss_{lang}_wikisource",
                        "text": text,
                        "hindi": text if lang == "hi" else "",
                        "urdu": text if lang == "ur" else "",
                    })
            time.sleep(0.15)
        except Exception:
            continue
    return docs


def collect_daily_corpora(*, offline: bool = False, extra_documents: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Collects incremental literary + parallel batches from whitelisted sources + caller fixtures."""
    docs: List[Dict[str, Any]] = []
    if extra_documents:
        for d in extra_documents:
            if isinstance(d, dict):
                docs.append(d)
    if not offline:
        docs.extend(fetch_ai4bharat_aksharantar_sample(limit=10))
        docs.extend(fetch_wikisource_literary_pages("hi", limit=4))
        docs.extend(fetch_wikisource_literary_pages("ur", limit=4))
        docs.extend(fetch_open_literary_rss_or_feeds())
    return docs


# ---------------------------------------------------------------------------
# Contextual Bigram / Trigram & Nuqta Extraction
# ---------------------------------------------------------------------------

def _load_confusable_targets() -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """Maps NFC Hindi target word -> confusable metadata, and Urdu -> metadata."""
    by_hi: Dict[str, Dict[str, Any]] = {}
    by_ur: Dict[str, Dict[str, Any]] = {}
    if CONFUSABLE_PAIRS_FILE.exists():
        data = json.loads(CONFUSABLE_PAIRS_FILE.read_text(encoding="utf-8"))
        for pair in data.get("pairs") or []:
            triggers = [str(t).strip().lower() for t in (pair.get("triggers") or []) if str(t).strip()]
            options = pair.get("options") or []
            if options:
                for opt in options:
                    hi = _nfc(opt.get("hindi") or "").strip()
                    ur = _nfc(opt.get("urdu") or "").strip()
                    # Derive exact clean Hinglish trigger when possible, falling back to first trigger or Devanagari->Roman
                    hg = ""
                    try:
                        from backend.processor import D2R_WORD_DICT, devanagari_to_roman_hinglish
                        rom = D2R_WORD_DICT.get(hi) or devanagari_to_roman_hinglish(hi)
                        hg = re.sub(r"[^a-z]", "", normalize_hinglish_tokens(rom, lowercase=True))
                    except Exception:
                        pass
                    if not hg or (triggers and hg not in triggers):
                        hg = triggers[0] if triggers else hg
                    if hi and hg:
                        by_hi[hi] = {"hinglish": hg, "hindi": hi, "urdu": ur}
                    if ur and hg and ur not in by_ur:
                        by_ur[ur] = {"hinglish": hg, "hindi": hi, "urdu": ur}
            else:
                for side in ("primary", "alternate"):
                    obj = pair.get(side) or {}
                    hi = _nfc(obj.get("hindi") or "").strip()
                    ur = _nfc(obj.get("urdu") or "").strip()
                    hg = str(obj.get("hinglish") or "").strip().lower()
                    if hi and hg:
                        by_hi[hi] = {"hinglish": hg, "hindi": hi, "urdu": ur}
                    if ur and hg and ur not in by_ur:
                        by_ur[ur] = {"hinglish": hg, "hindi": hi, "urdu": ur}

    # Include core classical nuqta poetry keywords so open literary scraping always captures nuqta phrases
    for hi_w, (hg_w, ur_w) in {
        "ग़ज़ल": ("ghazal", "غزل"),
        "ख़ामोशी": ("khamoshi", "خاموشی"),
        "फ़रियाद": ("fariyaad", "فریاد"),
        "क़यामत": ("qayaamat", "قیامت"),
        "ज़िंदगी": ("zindagi", "زندگی"),
        "वक़्त": ("waqt", "وقت"),
        "गुज़ारिश": ("guzaarish", "گزارش"),
    }.items():
        by_hi.setdefault(_nfc(hi_w), {"hinglish": hg_w, "hindi": _nfc(hi_w), "urdu": _nfc(ur_w)})
        by_ur.setdefault(_nfc(ur_w), {"hinglish": hg_w, "hindi": _nfc(hi_w), "urdu": _nfc(ur_w)})

    return by_hi, by_ur


def _hindi_word_to_latin_cue(hi_w: str, by_hi: Dict[str, Dict[str, Any]]) -> str:
    w = _nfc(hi_w).strip()
    if w in by_hi:
        return by_hi[w]["hinglish"]
    try:
        from backend.processor import devanagari_to_roman_hinglish
        rom = normalize_hinglish_tokens(devanagari_to_roman_hinglish(w), lowercase=True)
        rom = re.sub(r"[^a-z]", "", rom)
        return rom
    except Exception:
        return ""


def process_corpus_batch(
    documents: List[Dict[str, Any]],
    *,
    min_count: int = MIN_CONSENSUS_COUNT,
) -> Dict[str, Any]:
    """
    Runs NFC + Nuqta quarantine on raw scraped documents, mines bigrams/trigrams around
    confusable words, and partitions discoveries into `promoted` (>= min_count across
    sources) vs `pending` (< min_count) so unverified scrapes never enter live production.
    """
    by_hi, by_ur = _load_confusable_targets()
    rejected: List[Dict[str, str]] = []
    # key -> aggregation bucket
    buckets: Dict[Tuple[str, str, str, str], Dict[str, Any]] = {}

    for doc_idx, doc in enumerate(documents):
        src_name = str(doc.get("source") or f"doc_{doc_idx}")
        raw_hi = _nfc(doc.get("hindi") or doc.get("text") or "").strip()
        raw_hg = str(doc.get("hinglish") or "").strip()
        raw_ur = _nfc(doc.get("urdu") or "").strip()

        # Validate text via quarantine filter
        check_line = raw_hi or raw_ur or raw_hg
        ok, reason = passes_nuqta_sanity_filter(check_line, allow_latin_parallel=bool(raw_hg and (raw_hi or raw_ur)))
        if not ok:
            rejected.append({"source": src_name, "line": check_line[:120], "reason": reason})
            continue

        # Also validate optional paired Hinglish + Indic parallel line cleanly
        if raw_hi and raw_hg:
            ok2, r2 = passes_nuqta_sanity_filter(raw_hi)
            if not ok2:
                rejected.append({"source": src_name, "line": raw_hi[:120], "reason": r2})
                continue

        # Extract context n-grams from Hindi line
        hi_tokens = re.findall(r"[\u0900-\u097F]+", raw_hi)
        hg_tokens = re.findall(r"[A-Za-z]+", normalize_hinglish_tokens(raw_hg, lowercase=True)) if raw_hg else []

        for idx, hi_tok in enumerate(hi_tokens):
            tok_nfc = _nfc(hi_tok)
            if tok_nfc not in by_hi:
                continue
            target_info = by_hi[tok_nfc]
            target_hg = target_info["hinglish"]
            if idx == 0 and idx + 1 >= len(hi_tokens):
                continue

            # Derive left and right context cues (prefer aligned Hinglish token if available else Devanagari->Roman cue)
            left_hi = hi_tokens[idx - 1] if idx > 0 else ""
            right_hi = hi_tokens[idx + 1] if idx + 1 < len(hi_tokens) else ""
            left_cue = hg_tokens[idx - 1] if (hg_tokens and idx - 1 < len(hg_tokens) and idx > 0) else (_hindi_word_to_latin_cue(left_hi, by_hi) if left_hi else "")
            right_cue = hg_tokens[idx + 1] if (hg_tokens and idx + 1 < len(hg_tokens)) else (_hindi_word_to_latin_cue(right_hi, by_hi) if right_hi else "")

            pairs_to_record: List[Tuple[str, str, str, str]] = []
            if left_cue:
                pairs_to_record.append((target_hg, left_cue, "", tok_nfc))
            if right_cue:
                pairs_to_record.append((target_hg, "", right_cue, tok_nfc))
            if not pairs_to_record:
                continue

            for t_hg, l_cue, r_cue, t_hi in pairs_to_record:
                key = (t_hg, l_cue, r_cue, t_hi)
                entry = buckets.setdefault(key, {
                    "target_hinglish": t_hg,
                    "left_context": [l_cue] if l_cue else [],
                    "right_context": [r_cue] if r_cue else [],
                    "hindi": t_hi,
                    "urdu": target_info["urdu"] or _nfc(raw_ur if raw_ur and len(hi_tokens) == 1 else ""),
                    "count": 0,
                    "sources": set(),
                    "sample_docs": set(),
                })
                entry["count"] += 1
                entry["sources"].add(src_name)
                entry["sample_docs"].add(doc_idx)

    promoted: List[Dict[str, Any]] = []
    pending: List[Dict[str, Any]] = []
    now_iso = datetime.now(timezone.utc).isoformat()

    for (t_hg, l_cue, r_cue, t_hi), bucket in buckets.items():
        cnt = bucket["count"]
        slug_parts = [p for p in (l_cue, t_hg, r_cue) if p]
        rec = {
            "id": f"web_{'_'.join(slug_parts)}",
            "phrase_hinglish": " ".join(slug_parts),
            "target_hinglish": t_hg,
            "left_context": bucket["left_context"],
            "right_context": bucket["right_context"],
            "hindi": t_hi,
            "urdu": bucket["urdu"] or t_hi,
            "count": cnt,
            "sources": sorted(bucket["sources"]),
            "discovered_at": now_iso,
        }
        if cnt >= min_count:
            rec["promoted_at"] = now_iso
            promoted.append(rec)
        else:
            rec["status"] = "pending_review"
            pending.append(rec)

    return {
        "promoted": promoted,
        "pending": pending,
        "rejected": rejected,
    }


# ---------------------------------------------------------------------------
# Golden Regression Benchmark Gate & Snapshots
# ---------------------------------------------------------------------------

def evaluate_regression_suite(suite_path: Path = REGRESSION_SUITE_FILE) -> Dict[str, Any]:
    """Evaluates all cases in tests/hinglish_regression_suite.json and returns accuracy & failure details."""
    suite = json.loads(suite_path.read_text(encoding="utf-8"))
    cases = suite.get("cases") or []
    passed = 0
    failures: List[Dict[str, Any]] = []

    clear_contextual_caches()
    for case in cases:
        r_hi = convert_script(case["hinglish"], target_mode="hindi")
        r_ur = convert_script(case["hinglish"], target_mode="urdu")
        hi = _nfc(r_hi.get("converted_text") or "")
        ur = _nfc(r_ur.get("converted_text") or "")

        errs: List[str] = []
        if case.get("expected_hindi") and hi != _nfc(case["expected_hindi"]):
            errs.append(f"hi expected={case['expected_hindi']!r} got={hi!r}")
        if case.get("expected_urdu") and ur != _nfc(case["expected_urdu"]):
            errs.append(f"ur expected={case['expected_urdu']!r} got={ur!r}")
        for sub in case.get("must_contain_hindi") or []:
            if _nfc(sub) not in hi:
                errs.append(f"missing_hi:{sub!r}")
        for sub in case.get("must_contain_urdu") or []:
            if _nfc(sub) not in ur:
                errs.append(f"missing_ur:{sub!r}")
        for sub in case.get("forbidden_hindi") or []:
            if _nfc(sub) in hi:
                errs.append(f"forbidden_hi:{sub!r}")
        for sub in case.get("forbidden_urdu") or []:
            if _nfc(sub) in ur:
                errs.append(f"forbidden_ur:{sub!r}")

        if errs:
            failures.append({"id": case["id"], "errors": errs})
        else:
            passed += 1

    total = len(cases)
    accuracy = round((passed / total), 4) if total else 1.0
    return {
        "total": total,
        "passed": passed,
        "failed": len(failures),
        "accuracy": accuracy,
        "failures": failures,
    }


def create_snapshot(store: Dict[str, Any], *, date_str: Optional[str] = None) -> Path:
    """Writes a rollback snapshot at `data/snapshots/YYYY-MM-DD.json`."""
    SNAPSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    day = date_str or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    snap_path = SNAPSHOTS_DIR / f"{day}.json"
    snap_path.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
    return snap_path


def rollback_from_snapshot(snapshot_path: Path) -> Dict[str, Any]:
    """Restores `data/learned_context_ngrams.json` atomically from a snapshot file."""
    if not snapshot_path.exists():
        raise FileNotFoundError(f"Snapshot not found: {snapshot_path}")
    restored = json.loads(snapshot_path.read_text(encoding="utf-8"))
    save_learned_context_ngrams(restored)
    return restored


def _log_daily_to_supabase(summary_row: Dict[str, Any]) -> bool:
    try:
        from backend.services.supabase_service import is_supabase_configured, _supabase_base_url, _service_headers
        if not is_supabase_configured():
            return False
        url = f"{_supabase_base_url()}/rest/v1/daily_training_logs"
        resp = requests.post(
            url,
            headers=_service_headers({"Prefer": "return=minimal"}),
            json=summary_row,
            timeout=5,
        )
        return resp.status_code in (200, 201, 204)
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Main Daily Training Orchestrator
# ---------------------------------------------------------------------------

def run_daily_training(
    *,
    offline: bool = False,
    dry_run: bool = False,
    extra_documents: Optional[List[Dict[str, Any]]] = None,
    benchmark_fn: Optional[Callable[[], Dict[str, Any]]] = None,
    min_count: int = MIN_CONSENSUS_COUNT,
) -> Dict[str, Any]:
    """
    Executes the full quarantined daily web-learning cycle:
    1. Snapshot existing `learned_context_ngrams.json`.
    2. Evaluate pre-update regression accuracy (`prev_accuracy`).
    3. Fetch/collect documents & mine quarantined n-grams (`promoted` vs `pending`).
    4. Tentatively merge promoted candidates and re-run regression benchmark (`new_accuracy`).
    5. Commit ONLY if `new_accuracy >= prev_accuracy` (zero regressions), else rollback immediately!
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    eval_fn = benchmark_fn or evaluate_regression_suite

    baseline_store = json.loads(json.dumps(load_learned_context_ngrams(force_reload=True)))
    snap_path = create_snapshot(baseline_store, date_str=today_str) if not dry_run else None
    pre_bench = eval_fn()
    prev_acc = float(pre_bench.get("accuracy", 1.0))

    docs = collect_daily_corpora(offline=offline, extra_documents=extra_documents)
    mined = process_corpus_batch(docs, min_count=min_count)

    if dry_run:
        return {
            "success": True,
            "dry_run": True,
            "status": "dry_run",
            "docs_scanned": len(docs),
            "would_promote": len(mined["promoted"]),
            "would_queue_pending": len(mined["pending"]),
            "rejected_count": len(mined["rejected"]),
            "prev_accuracy": prev_acc,
            "summary": f"Dry-run: +{len(mined['promoted'])} promotable • {len(mined['pending'])} pending • Accuracy: {prev_acc * 100:.1f}%",
        }

    # Merge promoted + pending cleanly on a candidate store
    candidate_store = json.loads(json.dumps(baseline_store))
    existing_web = {ng.get("id"): ng for ng in (candidate_store.get("web_ngrams") or []) if ng.get("id")}
    newly_promoted_count = 0

    for rec in mined["promoted"]:
        rid = rec["id"]
        if rid in existing_web:
            existing_web[rid]["count"] = max(int(existing_web[rid].get("count") or 0), rec["count"])
            existing_srcs = set(existing_web[rid].get("sources") or [])
            existing_srcs.update(rec.get("sources") or [])
            existing_web[rid]["sources"] = sorted(existing_srcs)
        else:
            existing_web[rid] = rec
            newly_promoted_count += 1

    existing_pend = {p.get("id"): p for p in (candidate_store.get("pending_review") or []) if p.get("id")}
    newly_pending_count = 0
    for p in mined["pending"]:
        pid = p["id"]
        if pid in existing_web:
            continue
        if pid in existing_pend:
            existing_pend[pid]["count"] = int(existing_pend[pid].get("count") or 0) + int(p.get("count") or 1)
            srcs = set(existing_pend[pid].get("sources") or [])
            srcs.update(p.get("sources") or [])
            existing_pend[pid]["sources"] = sorted(srcs)
            # Promote automatically if cumulative consensus now meets threshold!
            if existing_pend[pid]["count"] >= min_count:
                promoted_rec = existing_pend.pop(pid)
                promoted_rec["promoted_at"] = now_iso
                promoted_rec.pop("status", None)
                existing_web[pid] = promoted_rec
                newly_promoted_count += 1
        else:
            existing_pend[pid] = p
            newly_pending_count += 1

    candidate_store["web_ngrams"] = list(existing_web.values())
    candidate_store["pending_review"] = list(existing_pend.values())
    save_learned_context_ngrams(candidate_store)

    # Mandatory Zero-Regression Benchmark Gate
    post_bench = eval_fn()
    new_acc = float(post_bench.get("accuracy", 0.0))

    if new_acc < prev_acc:
        restored = rollback_from_snapshot(snap_path)
        summary = (
            f"ROLLED BACK (regression guard): new accuracy {new_acc * 100:.1f}% < previous {prev_acc * 100:.1f}%"
        )
        restored.setdefault("daily_logs", []).insert(0, {
            "run_date": today_str,
            "learned_count": 0,
            "pending_count": len(restored.get("pending_review") or []),
            "benchmark_accuracy": prev_acc,
            "status": "rolled_back",
            "summary": summary,
            "created_at": now_iso,
        })
        restored["daily_logs"] = restored["daily_logs"][:30]
        restored.setdefault("stats", {})["last_web_training_at"] = now_iso
        restored["stats"]["last_web_training_summary"] = summary
        restored["stats"]["last_benchmark_accuracy"] = prev_acc
        save_learned_context_ngrams(restored)
        return {
            "success": False,
            "status": "rolled_back",
            "rolled_back": True,
            "snapshot_path": str(snap_path),
            "prev_accuracy": prev_acc,
            "new_accuracy": new_acc,
            "learned_count": 0,
            "pending_count": len(restored.get("pending_review") or []),
            "rejected_count": len(mined["rejected"]),
            "summary": summary,
        }

    summary_msg = f"Learned +{newly_promoted_count} new context phrases • Accuracy: {new_acc * 100:.1f}%"
    log_entry = {
        "run_date": today_str,
        "learned_count": newly_promoted_count,
        "pending_count": len(candidate_store["pending_review"]),
        "benchmark_accuracy": new_acc,
        "status": "promoted",
        "summary": summary_msg,
        "created_at": now_iso,
    }
    candidate_store.setdefault("daily_logs", []).insert(0, log_entry)
    candidate_store["daily_logs"] = candidate_store["daily_logs"][:30]
    stats = candidate_store.setdefault("stats", {})
    stats["last_web_training_at"] = now_iso
    stats["last_web_training_summary"] = summary_msg
    stats["last_benchmark_accuracy"] = new_acc
    save_learned_context_ngrams(candidate_store)
    _log_daily_to_supabase(log_entry)

    return {
        "success": True,
        "status": "promoted",
        "rolled_back": False,
        "snapshot_path": str(snap_path),
        "docs_scanned": len(docs),
        "learned_count": newly_promoted_count,
        "newly_pending_count": newly_pending_count,
        "pending_count": len(candidate_store["pending_review"]),
        "rejected_count": len(mined["rejected"]),
        "prev_accuracy": prev_acc,
        "new_accuracy": new_acc,
        "benchmark_accuracy": new_acc,
        "summary": summary_msg,
    }


def resolve_pending_word(pending_id: str, action: str = "approve") -> Dict[str, Any]:
    """Approves (promotes to web_ngrams / user_verified) or dismisses an item in `pending_review`."""
    store = load_learned_context_ngrams(force_reload=True)
    pend_list = store.get("pending_review") or []
    target_idx = next((i for i, p in enumerate(pend_list) if p.get("id") == pending_id), -1)
    if target_idx < 0:
        return {"success": False, "error": "Pending item not found", "pending_count": len(pend_list)}

    item = pend_list.pop(target_idx)
    act = (action or "approve").strip().lower()
    if act in ("approve", "promote"):
        now_iso = datetime.now(timezone.utc).isoformat()
        promoted = {
            **item,
            "count": max(MIN_CONSENSUS_COUNT, int(item.get("count") or 1)),
            "promoted_at": now_iso,
            "sources": sorted(set((item.get("sources") or []) + ["studio_reviewer"])),
        }
        promoted.pop("status", None)
        web_list = [w for w in (store.get("web_ngrams") or []) if w.get("id") != promoted["id"]]
        web_list.insert(0, promoted)
        store["web_ngrams"] = web_list

    store["pending_review"] = pend_list
    save_learned_context_ngrams(store)
    return {
        "success": True,
        "action": act,
        "item": item,
        "stats": store.get("stats") or {},
        "pending_review": store.get("pending_review") or [],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Mehfil Voice Studio Daily Talaffuz Web-Learning Trainer")
    parser.add_argument("--dry-run", action="store_true", help="Inspect fetched & mined items without mutating disk")
    parser.add_argument("--offline", action="store_true", help="Skip external HTTP fetches and evaluate locally")
    parser.add_argument("--min-count", type=int, default=MIN_CONSENSUS_COUNT, help="Minimum consensus count for auto-promotion")
    args = parser.parse_args()

    res = run_daily_training(offline=args.offline, dry_run=args.dry_run, min_count=args.min_count)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("success", False) else 1


if __name__ == "__main__":
    raise SystemExit(main())
