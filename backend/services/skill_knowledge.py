"""
Runtime Reader & Validation Gate for Daily Learned Skills
=========================================================
Reads `data/learned_skills.json` and `data/daily_update_pending.json` with a
lightweight mtime cache (zero network calls at request time; instant empty
fallback if absent). Also provides shared validation helpers for the daily
GitHub Actions self-learning updater (`scripts/daily_self_learning_updater.py`).
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.config import DATA_DIR

LEARNED_SKILLS_FILE = DATA_DIR / "learned_skills.json"
DAILY_PENDING_FILE = DATA_DIR / "daily_update_pending.json"
RECITOR_PROFILES_FILE = DATA_DIR / "recitor_coaching_profiles.json"
SEO_TRENDS_FILE = DATA_DIR / "seo_trends.json"
CODE_PROPOSALS_FILE = DATA_DIR / "daily_code_proposals.md"

_SEO_CACHE_KEY: Optional[Tuple[str, int, int]] = None
_SEO_CACHE_DOC: Dict[str, Any] = {}

MAX_LEARNED_SKILLS = 24
MAX_TIP_CHARS = 260
VALID_SKILL_CATEGORIES = frozenset({
    "storytelling_hook",
    "lehja_heuristic",
    "tts_punctuation",
    "model_advisory",
})
VALID_RUBRIC_FIELDS = ("lehja_targets", "talaffuz_focus", "avoid_mistakes")
VALID_RECITOR_IDS = frozenset({
    "classical_ghazal_mehfil",
    "modern_intimate_nazm",
    "sufi_spiritual_kalam",
    "shuddh_hindi_kavita",
    "dastangoi_storyteller",
    "hinglish_modern_reel",
})

_SECRET_LEAK_RE = re.compile(
    r"(AIza[0-9A-Za-z\-_]{20,}|sk-[0-9A-Za-z]{16,}|ghp_[0-9A-Za-z]{20,}|BEGIN\s+(?:RSA\s+)?PRIVATE\s+KEY|SECRET_ACCESS_KEY\s*=|AQ\.[0-9A-Za-z\-_]{16,})",
    re.IGNORECASE,
)
_CODE_INJECTION_RE = re.compile(
    r"(<\s*script\b|javascript:|eval\s*\(|exec\s*\(|__import__\s*\(|subprocess\.|os\.system\s*\()",
    re.IGNORECASE,
)

_SKILLS_CACHE_KEY: Optional[Tuple[str, int, int]] = None
_SKILLS_CACHE_DOC: Dict[str, Any] = {}


def _is_safe_text_value(val: Any) -> bool:
    s = str(val or "")
    if _SECRET_LEAK_RE.search(s):
        return False
    if _CODE_INJECTION_RE.search(s):
        return False
    return True


def validate_learned_skill_record(item: Any) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    """Validates a single learned skill JSON entry against schema & security rules."""
    if not isinstance(item, dict):
        return False, "skill entry must be a dict", None
    cat = str(item.get("category") or "").strip().lower()
    if cat not in VALID_SKILL_CATEGORIES:
        return False, f"invalid category '{cat}'", None
    tip = re.sub(r"\s+", " ", unicodedata.normalize("NFC", str(item.get("tip") or "").strip()))
    if len(tip) < 12 or len(tip) > MAX_TIP_CHARS:
        return False, "tip length out of bounds (12..260)", None
    applies_to = str(item.get("applies_to") or "all").strip()[:48] or "all"
    source = str(item.get("source") or "curated").strip()[:120] or "curated"
    added_ist = str(item.get("added_ist") or "").strip()[:32]
    sid = re.sub(r"[^a-zA-Z0-9_\-]", "", str(item.get("id") or ""))[:48]
    if not sid:
        return False, "missing safe id", None
    for fld in (tip, applies_to, source, added_ist):
        if not _is_safe_text_value(fld):
            return False, "secret or code injection pattern detected", None
    return True, "ok", {
        "id": sid,
        "category": cat,
        "tip": tip,
        "applies_to": applies_to,
        "source": source,
        "added_ist": added_ist,
    }


def _has_hi_z(s: str) -> bool:
    u = unicodedata.normalize("NFC", str(s or ""))
    return "\u095b" in u or "\u091c\u093c" in u


def violates_hard_j_rule(word: str, override: str) -> bool:
    """Rejects invented `ज़` / `z` / Urdu-Z when source word has hard `ज` / `j` only."""
    ks = unicodedata.normalize("NFC", str(word or "").strip())
    vs = unicodedata.normalize("NFC", str(override or "").strip())
    k_is_latin = bool(re.search(r"[a-zA-Z]", ks)) and not bool(re.search(r"[\u0900-\u097F\u0600-\u06FF]", ks))
    k_is_dev = bool(re.search(r"[\u0900-\u097F]", ks)) and not k_is_latin
    if k_is_latin and "z" not in ks.lower():
        return ("z" in vs.lower()) or _has_hi_z(vs)
    if k_is_dev and not _has_hi_z(ks):
        return _has_hi_z(vs) or ("z" in vs.lower()) or any(c in vs for c in ("ز", "ذ", "ض", "ظ"))
    return False


def validate_daily_candidate(item: Any) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    """Validates a daily candidate word/rubric entry with strict script isolation & hyphen caps."""
    if not isinstance(item, dict):
        return False, "candidate must be a dict", None
    eg = str(item.get("engine_group") or "hi-IN").strip()
    if eg not in ("hi-IN", "ur-PK", "en-IN"):
        return False, f"invalid engine_group '{eg}'", None
    word = unicodedata.normalize("NFC", str(item.get("word") or "").strip())
    override = unicodedata.normalize("NFC", str(item.get("suggested_override") or "").strip())
    mode = str(item.get("suggested_fix_mode") or "nuqta").strip().lower()
    notes = re.sub(r"\s+", " ", unicodedata.normalize("NFC", str(item.get("notes") or "").strip()))[:180]
    if not word or not override:
        return False, "missing word or suggested_override", None
    if not _is_safe_text_value(word) or not _is_safe_text_value(override) or not _is_safe_text_value(notes):
        return False, "unsafe string pattern detected", None
    if mode == "ipa" or "<" in override or ">" in override:
        return False, "free-engine IPA or XML markup disallowed", None
    if mode not in ("nuqta", "syllable_break"):
        mode = "syllable_break" if "-" in override else "nuqta"
    hyphens = len(re.findall(r"[-‐‑]", override))
    if hyphens >= 2 or (eg == "ur-PK" and hyphens >= 1) or (eg == "en-IN" and hyphens >= 1 and "-" not in word):
        return False, "hyphen limit exceeded", None
    w_cmp = word.lower() if eg == "en-IN" else word
    ov_cmp = override.lower() if eg == "en-IN" else override
    if w_cmp == ov_cmp:
        return False, "no-op override rejected", None

    # Strict script purity per engine group
    has_dev = bool(re.search(r"[\u0900-\u097F]", override))
    has_ur = bool(re.search(r"[\u0600-\u06FF]", override))
    has_lat = bool(re.search(r"[A-Za-z]", override))
    if eg == "hi-IN" and (not has_dev or has_ur or has_lat):
        return False, "hi-IN candidate must be Devanagari-only", None
    if eg == "ur-PK" and (not has_ur or has_dev or has_lat):
        return False, "ur-PK candidate must be Urdu-only", None
    if eg == "en-IN" and (not has_lat or has_dev or has_ur):
        return False, "en-IN candidate must be Roman-only", None
    if violates_hard_j_rule(word, override):
        return False, "invented z/ज़ from hard j/ज rejected", None

    guttural = bool(re.search(r"(क़|ख़|ग़|क\u093c|ख\u093c|ग\u093c|[خغق])", unicodedata.normalize("NFD", f"{word} {override}")))
    return True, "ok", {
        "engine_group": eg,
        "word": word,
        "suggested_override": override,
        "suggested_fix_mode": mode,
        "notes": notes,
        "needs_human_ear_check": bool(item.get("needs_human_ear_check") or guttural),
        "source": str(item.get("source") or "daily_updater")[:120],
    }


def load_learned_skills(path: Optional[Path] = None) -> Dict[str, Any]:
    """Loads `data/learned_skills.json` lazily (mtime-cached, zero network calls)."""
    global _SKILLS_CACHE_KEY, _SKILLS_CACHE_DOC
    target = path or LEARNED_SKILLS_FILE
    if not target.exists():
        return {"version": 1, "last_updated_ist": "", "skills": [], "sources_checked": []}
    try:
        st = target.stat()
        key = (str(target.resolve()), int(st.st_mtime_ns), int(st.st_size))
        if path is None and _SKILLS_CACHE_KEY == key and _SKILLS_CACHE_DOC:
            return _SKILLS_CACHE_DOC
        with open(target, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        skills: List[Dict[str, Any]] = []
        for entry in (raw.get("skills") or []) if isinstance(raw, dict) else []:
            ok, _, clean = validate_learned_skill_record(entry)
            if ok and clean is not None:
                skills.append(clean)
        doc = {
            "version": int(raw.get("version", 1)) if isinstance(raw, dict) else 1,
            "last_updated_ist": str(raw.get("last_updated_ist") or "") if isinstance(raw, dict) else "",
            "skills": skills[:MAX_LEARNED_SKILLS],
            "sources_checked": list(raw.get("sources_checked") or [])[:12] if isinstance(raw, dict) else [],
        }
        if path is None:
            _SKILLS_CACHE_KEY = key
            _SKILLS_CACHE_DOC = doc
        return doc
    except Exception:
        return {"version": 1, "last_updated_ist": "", "skills": [], "sources_checked": []}


def get_relevant_skills(
    *,
    categories: Optional[Sequence[str]] = None,
    applies_to: Optional[str] = None,
    limit: int = 3,
) -> List[Dict[str, Any]]:
    doc = load_learned_skills()
    items = list(doc.get("skills") or [])
    cats = {str(c).strip().lower() for c in (categories or []) if str(c).strip()}
    app_low = str(applies_to or "").strip().lower()
    matched: List[Dict[str, Any]] = []
    for it in reversed(items):
        if cats and it.get("category") not in cats:
            continue
        it_app = str(it.get("applies_to") or "all").lower()
        if app_low and it_app not in ("all", app_low):
            continue
        matched.append(it)
        if len(matched) >= max(1, int(limit or 3)):
            break
    return matched


def validate_recitor_rubric_addition(item: Any) -> Tuple[bool, str, Optional[Dict[str, str]]]:
    """Validates a daily coaching rubric enrichment item for `data/recitor_coaching_profiles.json`."""
    if not isinstance(item, dict):
        return False, "rubric item must be a dict", None
    pid = str(item.get("profile_id") or "").strip()
    if pid not in VALID_RECITOR_IDS:
        return False, f"invalid profile_id '{pid}'", None
    fld = str(item.get("field") or "").strip()
    if fld not in VALID_RUBRIC_FIELDS:
        return False, f"invalid rubric field '{fld}'", None
    txt = re.sub(r"\s+", " ", unicodedata.normalize("NFC", str(item.get("text") or "").strip()))
    if len(txt) < 16 or len(txt) > 130:
        return False, "rubric tip length out of bounds (16..130)", None
    if "<" in txt or ">" in txt or not _is_safe_text_value(txt):
        return False, "unsafe rubric text rejected", None
    return True, "ok", {"profile_id": pid, "field": fld, "text": txt}


def load_daily_pending(path: Optional[Path] = None) -> Dict[str, Any]:
    target = path or DAILY_PENDING_FILE
    if not target.exists():
        return {"version": 1, "last_updated_ist": "", "candidates": [], "promoted_history": []}
    try:
        with open(target, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        cands: List[Dict[str, Any]] = []
        for entry in (raw.get("candidates") or []) if isinstance(raw, dict) else []:
            ok, _, clean = validate_daily_candidate(entry)
            if ok and clean is not None:
                cands.append(clean)
        hist = [h for h in ((raw.get("promoted_history") or []) if isinstance(raw, dict) else []) if isinstance(h, dict)]
        return {
            "version": int(raw.get("version", 1)) if isinstance(raw, dict) else 1,
            "last_updated_ist": str(raw.get("last_updated_ist") or "") if isinstance(raw, dict) else "",
            "candidates": cands,
            "promoted_history": hist[-120:],
        }
    except Exception:
        return {"version": 1, "last_updated_ist": "", "candidates": [], "promoted_history": []}


def load_seo_trends(path: Optional[Path] = None) -> Dict[str, Any]:
    """Reads `data/seo_trends.json` with lightweight mtime caching (zero network at request time)."""
    global _SEO_CACHE_KEY, _SEO_CACHE_DOC
    target = path or SEO_TRENDS_FILE
    if not target.exists():
        return {"version": 1, "last_updated_ist": "", "global_hashtags": [], "themes": {}}
    try:
        st = target.stat()
        key = (str(target), st.st_mtime_ns, st.st_size)
        if _SEO_CACHE_KEY == key and _SEO_CACHE_DOC:
            return _SEO_CACHE_DOC
        with open(target, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        if not isinstance(raw, dict):
            return {"version": 1, "last_updated_ist": "", "global_hashtags": [], "themes": {}}
        safe_global = [
            str(t).strip()
            for t in (raw.get("global_hashtags") or [])
            if _is_safe_text_value(str(t)) and str(t).strip().startswith("#")
        ][:12]
        safe_themes: Dict[str, Any] = {}
        for tid, cfg in (raw.get("themes") or {}).items():
            if not isinstance(cfg, dict) or not _is_safe_text_value(str(tid)):
                continue
            hooks = [str(h).strip()[:140] for h in (cfg.get("hooks") or []) if _is_safe_text_value(str(h)) and len(str(h).strip()) >= 8][:8]
            ctas = [str(c).strip()[:140] for c in (cfg.get("ctas") or []) if _is_safe_text_value(str(c)) and len(str(c).strip()) >= 8][:8]
            tags = [str(h).strip()[:45] for h in (cfg.get("hashtags") or []) if _is_safe_text_value(str(h)) and str(h).strip().startswith("#")][:12]
            kws = [str(k).strip()[:60] for k in (cfg.get("trending_keywords") or []) if _is_safe_text_value(str(k)) and str(k).strip()][:12]
            safe_themes[str(tid)] = {
                "hooks": hooks,
                "ctas": ctas,
                "hashtags": tags,
                "trending_keywords": kws,
            }
        doc = {
            "version": int(raw.get("version", 1)),
            "last_updated_ist": str(raw.get("last_updated_ist") or ""),
            "global_hashtags": safe_global,
            "themes": safe_themes,
        }
        _SEO_CACHE_KEY = key
        _SEO_CACHE_DOC = doc
        return doc
    except Exception:
        return {"version": 1, "last_updated_ist": "", "global_hashtags": [], "themes": {}}


def get_daily_skill_summary() -> Dict[str, Any]:
    doc = load_learned_skills()
    pending = load_daily_pending()
    seo_doc = load_seo_trends()
    return {
        "last_updated_ist": doc.get("last_updated_ist") or "Not synced yet",
        "version": doc.get("version", 1),
        "skills_count": len(doc.get("skills") or []),
        "pending_count": len(pending.get("candidates") or []),
        "promoted_count": len(pending.get("promoted_history") or []),
        "seo_trends_updated_ist": seo_doc.get("last_updated_ist") or "Not synced yet",
        "seo_themes_count": len(seo_doc.get("themes") or {}),
        "has_code_proposals": CODE_PROPOSALS_FILE.exists() and CODE_PROPOSALS_FILE.stat().st_size > 20,
        "sources_checked": list(doc.get("sources_checked") or []),
    }
