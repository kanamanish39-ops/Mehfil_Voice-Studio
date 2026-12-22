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

from backend.config import BASE_DIR, DATA_DIR  # noqa: E402
from backend.gemini_voice_coach import PENDING_COACH_FILE, call_gemini_generate_json  # noqa: E402
from backend.services.security_logger import redact_sensitive_text  # noqa: E402
from backend.services.skill_knowledge import (  # noqa: E402
    CODE_PROPOSALS_FILE,
    DAILY_PENDING_FILE,
    LEARNED_SKILLS_FILE,
    MAX_LEARNED_SKILLS,
    RECITOR_PROFILES_FILE,
    SEO_TRENDS_FILE,
    load_daily_pending,
    load_learned_skills,
    load_seo_trends,
    validate_daily_candidate,
    validate_learned_skill_record,
    validate_recitor_rubric_addition,
)
from backend.universal_phonetics import (  # noqa: E402
    PRONUNCIATION_FIXES_FILE,
    _atomic_write_json,
    load_all_engine_scoped_fixes,
    load_all_pronunciation_fixes,
    save_engine_scoped_fix,
)

LOCKED_BASELINE_FILES = (
    BASE_DIR / "backend" / "veena_anchors.json",
    BASE_DIR / "backend" / "voice_profiles.py",
)

EMOTION_ROTATION_PAIRS = (
    ("hi-IN", "romantic"),
    ("hi-IN", "serious"),
    ("ur-PK", "romantic"),
    ("en-IN", "romantic"),
    ("hi-IN", "calm"),
    ("hi-IN", "whispering"),
)

IST_TZ = timezone(timedelta(hours=5, minutes=30))

ALLOWED_HTTPS_HOSTS = frozenset({
    "api.github.com",
    "ai.google.dev",
    "aistudio.google.com",
    "generativelanguage.googleapis.com",
    "en.wiktionary.org",
    "suggestqueries.google.com",
})

SEO_SEED_QUERIES = (
    ("raat_ke_alfaaz", "sad urdu khamoshi shayari status"),
    ("ishq", "mohabbat romantic hindi shayari reels"),
    ("hausla", "zindagi hausla motivational shayari"),
    ("sufi", "sufi sukoon kalam hindi urdu"),
)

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

    # 4. Daily public YouTube / Google Search poetry trend autocomplete keywords
    seo_live_by_theme: Dict[str, List[str]] = {}
    for theme_id, seed_q in SEO_SEED_QUERIES[:3] if len(sources_checked) else SEO_SEED_QUERIES[:2]:
        sq_url = (
            "https://suggestqueries.google.com/complete/search"
            f"?client=firefox&ds=yt&q={urllib.parse.quote(seed_q)}"
        )
        try:
            ok_s, st_s, body_s = _safe_https_get(sq_url, timeout=6.0)
            if ok_s:
                arr = json.loads(body_s)
                if isinstance(arr, list) and len(arr) >= 2 and isinstance(arr[1], list):
                    cleaned_sugs = [
                        re.sub(r"\s+", " ", str(x)).strip()[:55]
                        for x in arr[1][:5]
                        if isinstance(x, str) and len(str(x).strip()) >= 4 and "<" not in str(x)
                    ]
                    if cleaned_sugs:
                        seo_live_by_theme[theme_id] = cleaned_sugs
        except Exception as exc:
            errors.append(f"seo-suggest({theme_id}): {redact_sensitive_text(exc)}")
    if seo_live_by_theme:
        sources_checked.append("google:suggestqueries.google.com/youtube-trends")

    return {
        "sources_checked": sources_checked,
        "edge_tts_release": edge_info,
        "gemini_changelog": gemini_info,
        "wiktionary_terms": wiki_terms[:12],
        "seo_live_by_theme": seo_live_by_theme,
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
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, str]], List[str], str]:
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
        return [sample_skill], [], [], [], "offline-or-dry-run"

    prompt = (
        "You are Mehfil Voice Studio's daily linguistic & TTS craft analyst (data-only JSON).\n"
        "Review today's allowlisted metadata and open Wiktionary terms below and produce compact, verified improvements.\n"
        f"Current IST Timestamp: {now_ist}\n"
        f"Edge-TTS Release Advisory: {json.dumps(online_data.get('edge_tts_release') or {}, ensure_ascii=False)}\n"
        f"Gemini Changelog Advisory: {json.dumps(online_data.get('gemini_changelog') or {}, ensure_ascii=False)}\n"
        f"Open Wiktionary Literary Terms Sample: {online_data.get('wiktionary_terms') or []}\n"
        f"Existing Locked Pronunciations Counts: {local_ctx.get('locked_counts')}\n"
        "STRICT RULES:\n"
        "- Generate AT MOST 2 concise new skills (`new_skills`) alternating poetic lehja AND storytelling hook/pronunciation craft across categories: storytelling_hook | lehja_heuristic | tts_punctuation | model_advisory (tip 20..220 chars, ZERO code, ZERO HTML).\n"
        "- Generate AT MOST 6 verified NEW pronunciation/orthography candidates (`candidate_words`, balanced across classical poetry AND narrative storytelling Hindi/Urdu words) strictly matching script purity:\n"
        "  hi-IN = Devanagari ONLY, ur-PK = Urdu ONLY, en-IN = Roman ASCII ONLY; ZERO IPA on free engines; <= 1 hyphen on hi-IN compounds only; NEVER change hard ज/j to ज़/z; never emit no-ops.\n"
        "- Optionally refresh 1 brief non-poem SEO teaser hook + CTA + trending hashtags per active theme (`seo_updates`: {\"theme_id\": \"...\", \"hook\": \"<=110 chars\", \"cta\": \"<=110 chars\", \"hashtags\": [\"#tag\"]}). NEVER include copyrighted verse lines.\n"
        "- Optionally generate AT MOST 2 crisp rubric bullets (`rubric_updates`) for `data/recitor_coaching_profiles.json` (`profile_id` in classical_ghazal_mehfil|modern_intimate_nazm|sufi_spiritual_kalam|shuddh_hindi_kavita|dastangoi_storyteller|hinglish_modern_reel, `field` in lehja_targets|talaffuz_focus|avoid_mistakes, `text` 20..120 chars).\n"
        "- Optionally list 0..2 human-review advisory suggestions (`code_and_baseline_proposals`) if edge-tts or Gemini changelog warrants reviewing code or baseline voice settings manually.\n"
        "- NEVER reference or copy copyrighted poetry websites.\n"
        'Return ONLY strict JSON: {"new_skills":[...],"candidate_words":[...],"rubric_updates":[{"profile_id":"...","field":"lehja_targets","text":"..."}],"seo_updates":[],"code_and_baseline_proposals":["..."]}\n'
    )
    parsed, model_used = call_gemini_generate_json(
        parts=[{"text": prompt}],
        temperature=0.2,
        max_output_tokens=1800,
        timeout_sec=25.0,
        max_retries_per_model=1,
        max_models=2,
        max_total_sec=35.0,
        prefer_fast_models=True,
    )
    if isinstance(parsed, list) and len(parsed) == 1 and isinstance(parsed[0], dict):
        parsed = parsed[0]
    if not isinstance(parsed, dict):
        return [], [], [], [], f"gemini-empty:{model_used}"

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

    out_rubrics: List[Dict[str, str]] = []
    for r in (parsed.get("rubric_updates") or [])[:3]:
        if isinstance(r, dict):
            out_rubrics.append({
                "profile_id": str(r.get("profile_id") or ""),
                "field": str(r.get("field") or ""),
                "text": str(r.get("text") or ""),
            })

    out_proposals: List[str] = []
    for p in (parsed.get("code_and_baseline_proposals") or [])[:3]:
        txt = re.sub(r"\s+", " ", str(p or "").strip())
        if len(txt) >= 16:
            out_proposals.append(redact_sensitive_text(txt, max_len=240))

    return out_skills, out_cands, out_rubrics, out_proposals, f"gemini:{model_used}"


def _run_daily_emotion_calibration_step(*, dry_run: bool, offline: bool) -> Dict[str, Any]:
    """Safely calibrates 1 rotated mood within TONE_LOCK_BOUNDS during live non-dry CI runs."""
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if dry_run or offline or not api_key:
        return {"ran": False, "reason": "dry_run_or_offline_or_no_key", "improved": False}

    day_idx = datetime.now(IST_TZ).timetuple().tm_yday % len(EMOTION_ROTATION_PAIRS)
    eg, mood = EMOTION_ROTATION_PAIRS[day_idx]
    try:
        from backend.gemini_emotion_director import calibrate_mood_with_gemini

        res = calibrate_mood_with_gemini(
            mood_key=mood,
            engine_group=eg,
            max_rounds=2,
            contrast_mode=True,
            target_score=9.1,
            refine_existing=True,
        )
        return {
            "ran": True,
            "engine_group": eg,
            "mood": mood,
            "improved": bool(res.get("improved")),
            "calibrated_score": res.get("calibrated_score"),
            "model_used": res.get("model_used"),
        }
    except Exception as exc:
        return {
            "ran": True,
            "engine_group": eg,
            "mood": mood,
            "improved": False,
            "error": redact_sensitive_text(exc, max_len=160),
        }


def run_daily_updater(
    *,
    dry_run: bool = False,
    offline: bool = False,
    report_only: bool = False,
) -> Dict[str, Any]:
    now_ist = _now_ist_str()
    baseline_hashes_before = {str(p): _file_sha256(p) for p in LOCKED_BASELINE_FILES}

    existing_skills_doc = load_learned_skills(LEARNED_SKILLS_FILE)
    existing_pending_doc = load_daily_pending(DAILY_PENDING_FILE)
    existing_top_fixes = load_all_pronunciation_fixes()
    existing_scoped_fixes = load_all_engine_scoped_fixes()

    online_data = fetch_allowlisted_sources(offline=offline)
    local_ctx = _collect_local_context()

    new_skills_raw, new_cands_raw, new_rubrics_raw, code_proposals, synth_tier = _synthesize_daily_updates(
        online_data=online_data,
        local_ctx=local_ctx,
        existing_skills=existing_skills_doc,
        dry_run=dry_run,
        offline=offline,
        now_ist=now_ist,
    )

    # 1. Validate Learned Skills (max 24 rolling)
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

    # 2. Validate New Pronunciation Candidates -> Additive Auto-Promotion (NEVER overwrite existing locked rules)
    existing_cands = list(existing_pending_doc.get("candidates") or [])
    promoted_history = list(existing_pending_doc.get("promoted_history") or [])
    known_cand_keys = {(c.get("engine_group"), c.get("word")) for c in existing_cands}
    to_promote_words: List[Dict[str, Any]] = []
    held_cands: List[Dict[str, Any]] = []

    for cd in new_cands_raw:
        ok, why, clean_cd = validate_daily_candidate(cd)
        if not ok or clean_cd is None:
            rejected_items.append(f"cand:{why}")
            continue
        eg = clean_cd["engine_group"]
        w = clean_cd["word"]
        eg_existing = existing_scoped_fixes.get(eg) or {}
        if (w in eg_existing) or (w in existing_top_fixes) or (eg == "en-IN" and w.lower() in existing_top_fixes):
            # Existing locked or manually taught rule already exists -> preserve untouched
            rejected_items.append(f"cand:locked_existing:{eg}:{w}")
            continue
        to_promote_words.append(clean_cd)

    # Also auto-promote any previously validated pending candidates that do not collide with existing rules
    remaining_existing_cands: List[Dict[str, Any]] = []
    for cd in existing_cands:
        eg = str(cd.get("engine_group") or "hi-IN")
        w = str(cd.get("word") or "")
        eg_existing = existing_scoped_fixes.get(eg) or {}
        if w and (w not in eg_existing) and (w not in existing_top_fixes):
            to_promote_words.append(cd)
        else:
            remaining_existing_cands.append(cd)

    # 3. Validate Bounded Master-Recitor Rubric Additions
    validated_rubrics: List[Dict[str, str]] = []
    for rb in new_rubrics_raw:
        ok, why, clean_rb = validate_recitor_rubric_addition(rb)
        if not ok or clean_rb is None:
            rejected_items.append(f"rubric:{why}")
            continue
        validated_rubrics.append(clean_rb)

    # 4. Run 1 Bounded Mood Calibration Sweep (live runs only)
    emo_res = _run_daily_emotion_calibration_step(dry_run=dry_run or report_only, offline=offline)

    wrote_files = False
    promoted_count = 0
    rubric_applied_count = 0
    wrote_proposals = False

    if not dry_run and not report_only:
        if to_promote_words:
            for item in to_promote_words:
                save_res = save_engine_scoped_fix(
                    engine_group=item["engine_group"],
                    word=item["word"],
                    spoken=item["suggested_override"],
                    mode=item.get("suggested_fix_mode", "nuqta"),
                    meta={
                        "source": item.get("source", "daily_updater"),
                        "notes": item.get("notes", ""),
                        "needs_human_ear_check": bool(item.get("needs_human_ear_check")),
                        "added_ist": now_ist,
                        "locked": False,
                    },
                )
                if save_res.get("success"):
                    promoted_count += 1
                    existing_scoped_fixes.setdefault(item["engine_group"], {})[item["word"]] = save_res["rule"]
                    promoted_history.append({
                        "engine_group": item["engine_group"],
                        "word": item["word"],
                        "spoken": item["suggested_override"],
                        "needs_human_ear_check": bool(item.get("needs_human_ear_check")),
                        "added_ist": now_ist,
                        "source": item.get("source", "daily_updater"),
                    })
                else:
                    ck = (item["engine_group"], item["word"])
                    if ck not in known_cand_keys:
                        held_cands.append(item)

        if validated_rubrics and RECITOR_PROFILES_FILE.exists():
            try:
                prof_doc = json.loads(RECITOR_PROFILES_FILE.read_text(encoding="utf-8"))
                profs = prof_doc.get("profiles") or []
                by_id = {p.get("profile_id"): p for p in profs if isinstance(p, dict)}
                for rb in validated_rubrics:
                    p = by_id.get(rb["profile_id"])
                    if not p:
                        continue
                    lst = list(p.get(rb["field"]) or [])
                    if rb["text"] not in lst and len(lst) < 6:
                        lst.append(rb["text"])
                        p[rb["field"]] = lst
                        rubric_applied_count += 1
                if rubric_applied_count > 0:
                    _atomic_write_json(RECITOR_PROFILES_FILE, prof_doc)
                    wrote_files = True
            except Exception as exc:
                rejected_items.append(f"rubric_save:{redact_sensitive_text(exc)}")

        if validated_new_skills:
            out_skills_doc = {
                "version": int(existing_skills_doc.get("version", 1)),
                "last_updated_ist": now_ist,
                "sources_checked": list(online_data.get("sources_checked") or existing_skills_doc.get("sources_checked") or []),
                "skills": merged_skills,
            }
            _atomic_write_json(LEARNED_SKILLS_FILE, out_skills_doc)
            wrote_files = True

        merged_cands = (remaining_existing_cands + held_cands)[-150:]
        if promoted_count > 0 or held_cands or len(merged_cands) != len(existing_cands):
            out_pending_doc = {
                "version": int(existing_pending_doc.get("version", 1)),
                "last_updated_ist": now_ist,
                "candidates": merged_cands,
                "promoted_history": promoted_history[-120:],
            }
            _atomic_write_json(DAILY_PENDING_FILE, out_pending_doc)
            wrote_files = True

        if emo_res.get("improved"):
            wrote_files = True

        # 5. Update `data/seo_trends.json` with validated daily trend keywords (never touching copyrighted/poem lines)
        live_seo = online_data.get("seo_live_by_theme") or {}
        if live_seo and SEO_TRENDS_FILE.exists():
            try:
                seo_doc = json.loads(SEO_TRENDS_FILE.read_text(encoding="utf-8"))
                themes_map = seo_doc.setdefault("themes", {})
                seo_changed = False
                for tid, kws in live_seo.items():
                    if tid in themes_map and isinstance(themes_map[tid], dict):
                        cur_kws = list(themes_map[tid].get("trending_keywords") or [])
                        merged_kws = []
                        for k in list(kws) + cur_kws:
                            if k not in merged_kws and "<" not in k and len(k) <= 60:
                                merged_kws.append(k)
                        merged_kws = merged_kws[:8]
                        if merged_kws != cur_kws:
                            themes_map[tid]["trending_keywords"] = merged_kws
                            seo_changed = True
                if seo_changed:
                    seo_doc["last_updated_ist"] = now_ist
                    _atomic_write_json(SEO_TRENDS_FILE, seo_doc)
                    wrote_files = True
            except Exception as exc:
                rejected_items.append(f"seo_trends:{redact_sensitive_text(exc)}")

        if code_proposals:
            md_lines = [
                f"# Daily Human-Review Advisory Proposals ({now_ist})",
                "",
                "> Automated suggestions generated from official `edge-tts` / Gemini advisories. **Requires human PR review — never auto-applied to code or voice baselines.**",
                "",
            ] + [f"- {prop}" for prop in code_proposals]
            CODE_PROPOSALS_FILE.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
            wrote_proposals = True

    baseline_hashes_after = {str(p): _file_sha256(p) for p in LOCKED_BASELINE_FILES}
    if baseline_hashes_before != baseline_hashes_after:
        raise RuntimeError("SAFETY VIOLATION: Locked voice baseline file was modified!")

    return {
        "ok": True,
        "status": "UPDATED" if (wrote_files or promoted_count or wrote_proposals) else ("DRY_RUN_VALID" if dry_run or report_only else "NO_CHANGE"),
        "timestamp_ist": now_ist,
        "synth_tier": synth_tier,
        "dry_run": bool(dry_run),
        "offline": bool(offline),
        "report_only": bool(report_only),
        "sources_checked": online_data.get("sources_checked") or [],
        "source_errors": online_data.get("errors") or [],
        "new_skills_validated": len(validated_new_skills),
        "total_skills": len(merged_skills),
        "new_words_validated": len(to_promote_words),
        "words_auto_promoted": promoted_count,
        "rubric_tips_validated": len(validated_rubrics),
        "rubric_tips_applied": rubric_applied_count,
        "emotion_calibration": emo_res,
        "code_proposals_count": len(code_proposals),
        "wrote_code_proposals": wrote_proposals,
        "rejected_count": len(rejected_items),
        "rejected_reasons": rejected_items[:10],
        "locked_baselines_untouched": (baseline_hashes_before == baseline_hashes_after),
        "wrote_files": wrote_files or promoted_count > 0,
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
