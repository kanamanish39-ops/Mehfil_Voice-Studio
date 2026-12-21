"""
Mehfil Voice Studio — Daily Online Self-Learning Skill Updater
===============================================================
Safely fetches public/official advisories from strictly allowlisted HTTPS endpoints
(`api.github.com/repos/rany2/edge-tts`, `ai.google.dev/gemini-api/docs/changelog`,
`en.wiktionary.org`), reads local studio gaps, synthesizes validated data-only JSON
tips & staged word candidates via Gemini, and passes strict schema, script-isolation,
secret-leak, and anti-code-injection gates BEFORE updating:
  - `data/learned_skills.json`
  - `data/daily_update_pending.json`

NEVER touches executable code or locked `data/pronunciation_fixes.json`.
Supports `--dry-run`, `--offline`, and `--report-only` for safe local/CI audits.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.config import DATA_DIR  # noqa: E402
from backend.gemini_voice_coach import PENDING_COACH_FILE, call_gemini_generate_json  # noqa: E402
from backend.services.security_logger import redact_sensitive_text  # noqa: E402
from backend.services.skill_knowledge import (  # noqa: E402
    DAILY_PENDING_FILE,
    LEARNED_SKILLS_FILE,
    MAX_LEARNED_SKILLS,
    load_daily_pending,
    load_learned_skills,
    validate_daily_candidate,
    validate_learned_skill_record,
)
from backend.universal_phonetics import (  # noqa: E402
    PRONUNCIATION_FIXES_FILE,
    _atomic_write_json,
    load_all_engine_scoped_fixes,
)

IST_TZ = timezone(timedelta(hours=5, minutes=30))

ALLOWED_HTTPS_HOSTS = frozenset({
    "api.github.com",
    "ai.google.dev",
    "aistudio.google.com",
    "generativelanguage.googleapis.com",
    "en.wiktionary.org",
})

WIKTIONARY_CATEGORIES = (
    "Category:Hindi_terms_derived_from_Persian",
    "Category:Hindi_terms_derived_from_Arabic",
    "Category:Urdu_terms_derived_from_Persian",
    "Category:Hindi_literary_terms",
)

HEADERS = {"User-Agent": "MehfilVoiceStudio-DailySkillUpdater/1.0"}


def _now_ist_str() -> str:
    return datetime.now(IST_TZ).strftime("%Y-%m-%d %H:%M IST")


def _file_sha256(path: Path) -> str:
    if not path.exists():
        return ""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _safe_https_get(url: str, *, timeout: float = 8.0) -> Tuple[bool, int, str]:
    cur_url = url
    for _ in range(4):
        parsed = urllib.parse.urlparse(cur_url)
        if parsed.scheme.lower() != "https" or parsed.netloc.lower() not in ALLOWED_HTTPS_HOSTS:
            raise ValueError(f"Blocked non-allowlisted URL host: {parsed.netloc}")
        try:
            resp = requests.get(cur_url, headers=HEADERS, timeout=timeout, allow_redirects=False)
            if resp.status_code in (301, 302, 303, 307, 308):
                loc = (resp.headers.get("Location") or "").strip()
                if not loc:
                    return False, int(resp.status_code), "empty redirect"
                nxt = urllib.parse.urljoin(cur_url, loc)
                nxt_p = urllib.parse.urlparse(nxt)
                if nxt_p.scheme.lower() != "https" or nxt_p.netloc.lower() not in ALLOWED_HTTPS_HOSTS:
                    raise ValueError(f"Blocked redirect to non-allowlisted host: {nxt_p.netloc}")
                cur_url = nxt
                continue
            return (200 <= resp.status_code < 300), int(resp.status_code), resp.text or ""
        except ValueError:
            raise
        except Exception as exc:
            return False, 0, redact_sensitive_text(str(exc), max_len=160)
    return False, 310, "too many redirects"


def fetch_allowlisted_sources(*, offline: bool = False) -> Dict[str, Any]:
    if offline:
        return {
            "sources_checked": ["offline:curated-local"],
            "edge_tts_release": {"tag": "offline", "summary": "offline-mode"},
            "gemini_changelog": {"summary": "offline-mode"},
            "wiktionary_terms": [],
            "errors": [],
        }

    sources_checked: List[str] = []
    errors: List[str] = []

    # 1. Official rany2/edge-tts GitHub releases
    edge_info: Dict[str, Any] = {}
    try:
        ok_edge, st_edge, body_edge = _safe_https_get("https://api.github.com/repos/rany2/edge-tts/releases/latest", timeout=8.0)
    except Exception as exc:
        ok_edge, st_edge, body_edge = False, 0, redact_sensitive_text(exc)
    if ok_edge:
        sources_checked.append("github:rany2/edge-tts/releases/latest")
        try:
            rel = json.loads(body_edge)
            tag = str(rel.get("tag_name") or "").strip()[:32]
            notes = re.sub(r"\s+", " ", str(rel.get("body") or "")).strip()[:400]
            edge_info = {"tag": tag, "published_at": str(rel.get("published_at") or "")[:24], "notes": notes}
        except Exception as exc:
            errors.append(f"edge-tts parse: {redact_sensitive_text(exc)}")
    else:
        errors.append(f"edge-tts fetch status={st_edge} {body_edge if st_edge == 0 else ''}".strip())

    # 2. Official Gemini API changelog headings
    gemini_info: Dict[str, Any] = {}
    try:
        ok_gem, st_gem, body_gem = _safe_https_get("https://ai.google.dev/gemini-api/docs/changelog", timeout=8.0)
    except Exception as exc:
        ok_gem, st_gem, body_gem = False, 0, redact_sensitive_text(exc)
    if ok_gem:
        sources_checked.append("google:ai.google.dev/gemini-api/docs/changelog")
        headings = re.findall(r"<h[23][^>]*>(.*?)</h[23]>", body_gem, flags=re.IGNORECASE | re.DOTALL)
        cleaned_h = [re.sub(r"<[^>]+>", "", h).strip() for h in headings[:8]]
        cleaned_h = [re.sub(r"\s+", " ", h) for h in cleaned_h if h]
        model_mentions = sorted(set(re.findall(r"gemini-[0-9a-zA-Z\.\-]+", body_gem)))[:10]
        gemini_info = {"recent_headings": cleaned_h[:5], "model_mentions": model_mentions}
    else:
        errors.append(f"gemini-changelog fetch status={st_gem} {body_gem if st_gem == 0 else ''}".strip())

    # 3. Rotating public open Wiktionary linguistic category
    day_idx = datetime.now(IST_TZ).timetuple().tm_yday % len(WIKTIONARY_CATEGORIES)
    cat = WIKTIONARY_CATEGORIES[day_idx]
    q_url = (
        "https://en.wiktionary.org/w/api.php?action=query&list=categorymembers"
        f"&cmtitle={urllib.parse.quote(cat)}&cmlimit=12&format=json"
    )
    wiki_terms: List[str] = []
    try:
        ok_w, st_w, body_w = _safe_https_get(q_url, timeout=8.0)
    except Exception as exc:
        ok_w, st_w, body_w = False, 0, redact_sensitive_text(exc)
    if ok_w:
        sources_checked.append(f"wiktionary:{cat}")
        try:
            w_doc = json.loads(body_w)
            members = ((w_doc.get("query") or {}).get("categorymembers") or [])
            for m in members:
                title = str((m or {}).get("title") or "").strip()
                if title and ":" not in title:
                    wiki_terms.append(title)
        except Exception as exc:
            errors.append(f"wiktionary parse: {redact_sensitive_text(exc)}")
    else:
        errors.append(f"wiktionary fetch status={st_w}")

    return {
        "sources_checked": sources_checked,
        "edge_tts_release": edge_info,
        "gemini_changelog": gemini_info,
        "wiktionary_terms": wiki_terms[:12],
        "errors": errors,
    }


def _collect_local_context() -> Dict[str, Any]:
    locked = load_all_engine_scoped_fixes()
    pending_coach = {}
    if PENDING_COACH_FILE.exists():
        try:
            pending_coach = json.loads(PENDING_COACH_FILE.read_text(encoding="utf-8"))
        except Exception:
            pending_coach = {}
    return {
        "locked_counts": {k: len(v) for k, v in locked.items()},
        "coach_pending_words": [str(it.get("word") or "") for it in (pending_coach.get("pending_fixes") or [])[:10] if isinstance(it, dict)],
    }


def _synthesize_daily_updates(
    *,
    online_data: Dict[str, Any],
    local_ctx: Dict[str, Any],
    existing_skills: Dict[str, Any],
    dry_run: bool,
    offline: bool,
    now_ist: str,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], str]:
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if offline or not api_key or (dry_run and not os.environ.get("FORCE_LIVE_GEMINI_DRY_RUN")):
        tag = (online_data.get("edge_tts_release") or {}).get("tag") or "offline"
        models_seen = ", ".join((online_data.get("gemini_changelog") or {}).get("model_mentions") or []) or "none"
        sample_skill = {
            "id": f"advisory_{datetime.now(IST_TZ).strftime('%Y%m%d')}",
            "category": "model_advisory",
            "tip": f"Daily sync checked edge-tts ({tag}) and Gemini models ({models_seen[:90]}); keep Voice 1 crisp DSP isolated from Voice 2 baselines.",
            "applies_to": "all",
            "source": "offline-dry-run" if offline else "allowlisted-feed-check",
            "added_ist": now_ist,
        }
        return [sample_skill], [], "offline-or-dry-run"

    prompt = (
        "You are Mehfil Voice Studio's daily linguistic & TTS craft analyst (data-only JSON).\n"
        "Review today's allowlisted metadata and open Wiktionary terms below and produce compact, verified improvements.\n"
        f"Current IST Timestamp: {now_ist}\n"
        f"Edge-TTS Release Advisory: {json.dumps(online_data.get('edge_tts_release') or {}, ensure_ascii=False)}\n"
        f"Gemini Changelog Advisory: {json.dumps(online_data.get('gemini_changelog') or {}, ensure_ascii=False)}\n"
        f"Open Wiktionary Literary Terms Sample: {online_data.get('wiktionary_terms') or []}\n"
        f"Existing Locked Pronunciations Counts: {local_ctx.get('locked_counts')}\n"
        "STRICT RULES:\n"
        "- Generate AT MOST 2 concise new skills (`new_skills`) across categories: storytelling_hook | lehja_heuristic | tts_punctuation | model_advisory (tip 20..220 chars, ZERO code, ZERO HTML).\n"
        "- Generate AT MOST 6 verified pronunciation/orthography candidates (`candidate_words`) strictly matching script purity:\n"
        "  hi-IN = Devanagari ONLY, ur-PK = Urdu ONLY, en-IN = Roman ASCII ONLY; ZERO IPA on free engines; <= 1 hyphen on hi-IN compounds only; never emit no-ops.\n"
        "- NEVER reference or copy copyrighted poetry websites.\n"
        'Return ONLY strict JSON: {"new_skills":[{"id":"...","category":"...","tip":"...","applies_to":"all"}],"candidate_words":[{"engine_group":"hi-IN","word":"...","suggested_override":"...","suggested_fix_mode":"nuqta","notes":"..."}]}\n'
    )
    parsed, model_used = call_gemini_generate_json(
        parts=[{"text": prompt}],
        temperature=0.2,
        max_output_tokens=1500,
        timeout_sec=25.0,
        max_retries_per_model=1,
        max_models=2,
        max_total_sec=35.0,
        prefer_fast_models=True,
    )
    if isinstance(parsed, list) and len(parsed) == 1 and isinstance(parsed[0], dict):
        parsed = parsed[0]
    if not isinstance(parsed, dict):
        return [], [], f"gemini-empty:{model_used}"

    out_skills: List[Dict[str, Any]] = []
    for s in (parsed.get("new_skills") or [])[:3]:
        if isinstance(s, dict):
            row = {
                **s,
                "source": str(s.get("source") or f"gemini:{model_used}")[:120],
                "added_ist": now_ist,
            }
            out_skills.append(row)

    out_cands: List[Dict[str, Any]] = []
    for c in (parsed.get("candidate_words") or [])[:8]:
        if isinstance(c, dict):
            out_cands.append({**c, "source": f"daily:{model_used}"})
    return out_skills, out_cands, f"gemini:{model_used}"


def run_daily_updater(
    *,
    dry_run: bool = False,
    offline: bool = False,
    report_only: bool = False,
) -> Dict[str, Any]:
    now_ist = _now_ist_str()
    fixes_sha_before = _file_sha256(PRONUNCIATION_FIXES_FILE)

    existing_skills_doc = load_learned_skills(LEARNED_SKILLS_FILE)
    existing_pending_doc = load_daily_pending(DAILY_PENDING_FILE)

    online_data = fetch_allowlisted_sources(offline=offline)
    local_ctx = _collect_local_context()

    new_skills_raw, new_cands_raw, synth_tier = _synthesize_daily_updates(
        online_data=online_data,
        local_ctx=local_ctx,
        existing_skills=existing_skills_doc,
        dry_run=dry_run,
        offline=offline,
        now_ist=now_ist,
    )

    # Validation Gate
    existing_skills = list(existing_skills_doc.get("skills") or [])
    known_skill_ids = {s.get("id") for s in existing_skills}
    known_tips = {s.get("tip") for s in existing_skills}
    validated_new_skills: List[Dict[str, Any]] = []
    rejected_items: List[str] = []

    for sk in new_skills_raw:
        ok, why, clean_sk = validate_learned_skill_record(sk)
        if not ok or clean_sk is None:
            rejected_items.append(f"skill:{why}")
            continue
        if clean_sk["id"] in known_skill_ids or clean_sk["tip"] in known_tips:
            continue
        known_skill_ids.add(clean_sk["id"])
        known_tips.add(clean_sk["tip"])
        validated_new_skills.append(clean_sk)

    merged_skills = (existing_skills + validated_new_skills)[-MAX_LEARNED_SKILLS:]

    existing_cands = list(existing_pending_doc.get("candidates") or [])
    known_cand_keys = {(c.get("engine_group"), c.get("word")) for c in existing_cands}
    validated_new_cands: List[Dict[str, Any]] = []
    for cd in new_cands_raw:
        ok, why, clean_cd = validate_daily_candidate(cd)
        if not ok or clean_cd is None:
            rejected_items.append(f"cand:{why}")
            continue
        ck = (clean_cd["engine_group"], clean_cd["word"])
        if ck in known_cand_keys:
            continue
        known_cand_keys.add(ck)
        validated_new_cands.append(clean_cd)

    merged_cands = (existing_cands + validated_new_cands)[-150:]

    has_meaningful_diff = bool(validated_new_skills or validated_new_cands)
    wrote_files = False
    if not dry_run and not report_only and has_meaningful_diff:
        out_skills_doc = {
            "version": int(existing_skills_doc.get("version", 1)),
            "last_updated_ist": now_ist,
            "sources_checked": list(online_data.get("sources_checked") or existing_skills_doc.get("sources_checked") or []),
            "skills": merged_skills,
        }
        out_pending_doc = {
            "version": int(existing_pending_doc.get("version", 1)),
            "last_updated_ist": now_ist,
            "candidates": merged_cands,
        }
        _atomic_write_json(LEARNED_SKILLS_FILE, out_skills_doc)
        _atomic_write_json(DAILY_PENDING_FILE, out_pending_doc)
        wrote_files = True

    fixes_sha_after = _file_sha256(PRONUNCIATION_FIXES_FILE)
    if fixes_sha_before != fixes_sha_after:
        raise RuntimeError("SAFETY VIOLATION: data/pronunciation_fixes.json was modified!")

    return {
        "ok": True,
        "status": "UPDATED" if wrote_files else ("DRY_RUN_VALID" if dry_run or report_only else "NO_CHANGE"),
        "timestamp_ist": now_ist,
        "synth_tier": synth_tier,
        "dry_run": bool(dry_run),
        "offline": bool(offline),
        "report_only": bool(report_only),
        "sources_checked": online_data.get("sources_checked") or [],
        "source_errors": online_data.get("errors") or [],
        "new_skills_validated": len(validated_new_skills),
        "total_skills": len(merged_skills),
        "new_candidates_validated": len(validated_new_cands),
        "total_pending_candidates": len(merged_cands),
        "rejected_count": len(rejected_items),
        "rejected_reasons": rejected_items[:10],
        "locked_fixes_untouched": (fixes_sha_before == fixes_sha_after),
        "wrote_files": wrote_files,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Mehfil Voice Studio Daily Self-Learning Skill Updater")
    parser.add_argument("--dry-run", action="store_true", help="Validate allowlisted fetch & schema gates without writing files.")
    parser.add_argument("--offline", action="store_true", help="Skip external HTTP calls and run local offline validation.")
    parser.add_argument("--report-only", action="store_true", help="Print status/validation report without modifying files.")
    args = parser.parse_args()

    res = run_daily_updater(
        dry_run=bool(args.dry_run),
        offline=bool(args.offline),
        report_only=bool(args.report_only),
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
