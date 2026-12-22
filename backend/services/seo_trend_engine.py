"""
Mehfil Voice Studio — Self-Learning Viral Reels & Multi-Platform SEO Engine (2026)
==================================================================================
Implements modern (2026) discovery optimization & real adaptive self-learning across
Instagram Reels, YouTube Shorts, WhatsApp Channels, and Facebook Pages:

1. Live Trend Pulse (100% Free, Zero API Keys):
   - Queries live YouTube & Google Search Suggest (`suggestqueries.google.com`) for
     active Hindi/Urdu shayari & ghazal search intent (cached 30 min, offline-safe).
2. 2026 Algorithm-Aligned SEO Pack Generation:
   - Instagram Reels: 0-3s on-screen OCR hook, natural semantic search sentences,
     DM-Share ("Sends per Reach") CTA, strictly 3-5 niche hashtags (no 30-tag spam),
     and up to 3 owner-chosen `@handle` mentions/tags.
   - YouTube Shorts: Front-loaded keyword title (<= 60 chars core + #Shorts),
     search-indexed description, and 10-15 bilingual Hindi/Hinglish/English tags.
   - WhatsApp Channel & Facebook: Forwardable status copy + link-free FB prompt.
3. Real Self-Learning Performance Loop:
   - Syncs actual engagement from connected Instagram Graph API (`views`, `shares`,
     `saved`, `likes`, `comments`, `ig_reels_avg_watch_time` with basic-field fallback)
     and YouTube Data API v3 (`viewCount`, `likeCount`, `commentCount`).
   - Updates Exponential Moving Average (EMA) weights with time-decay (0.92) for
     hooks, CTAs, niche hashtags, IST posting windows, and top-performing `@handles`.
   - Persists durably in Supabase (user-scoped via `saved_scripts`, zero new tables)
     with local/tmp JSON fallback.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote_plus, urlparse

import requests

from backend.config import DATA_DIR
from backend.services.security_logger import redact_sensitive_text

_log = logging.getLogger("mehfil.seo_trend_engine")
_IST = timezone(timedelta(hours=5, minutes=30))
_STATE_FILE = DATA_DIR / "seo_learning_state.json"
_STATE_LOCK = threading.RLock()
_TREND_CACHE_TTL_SEC = 1800  # 30 minutes
_TREND_CACHE: Dict[str, Tuple[float, List[str]]] = {}

_IG_HANDLE_RE = re.compile(r"^[A-Za-z0-9._]{1,30}$")
_SEO_STATE_BUCKET = "__seo_learning_state__"

# Curated Indian poetry community / literary inspiration handles the owner can
# optionally choose from or replace with their own 3 collaborator accounts.
SUGGESTED_POETRY_HANDLES: List[Dict[str, str]] = [
    {"handle": "rekhta_foundation", "label": "Rekhta Foundation (Urdu Poetry)"},
    {"handle": "jashnerekhta", "label": "Jashn-e-Rekhta (Mushaira)"},
    {"handle": "hindi_kavita", "label": "Hindi Kavita Community"},
    {"handle": "tapeatale", "label": "Tape A Tale (Storytelling)"},
    {"handle": "spill_poetry", "label": "Spill Poetry (Spoken Word)"},
    {"handle": "unerasepoetry", "label": "UnErase Poetry (Spoken Word)"},
]

# Theme / Mood Classifier Keywords (Hindi + Urdu + Hinglish)
THEME_KEYWORDS: Dict[str, Dict[str, Any]] = {
    "raat_ke_alfaaz": {
        "label": "Raat Ke Alfaaz (Heartbreak & Late Night)",
        "best_ist_window": "9:00 PM – 11:15 PM IST",
        "best_ist_hours": [21, 22, 23],
        "triggers": [
            "ख़ामोशी", "खामोशी", "khamoshi", "خاموشی", "दर्द", "dard", "درد",
            "रात", "raat", "رات", "शब", "shab", "ग़म", "गम", "gham", "غم",
            "तन्हाई", "tanhai", "tanhaai", "تنہائی", "आँसू", "aansu", "ज़ख्म", "zakhm",
            "अधूरा", "adhoora", "टूटा", "toota", "जुदाई", "judaai", "जुदा",
        ],
        "search_phrases": [
            "heart touching urdu shayari in hindi voice",
            "late night sad shayari status",
            "deep ghazal lines on khamoshi and dard",
        ],
        "niche_hashtags": [
            "#urdushayari", "#hindishayari", "#raatkealfaaz", "#sadshayari", "#ghazalreels",
            "#khamoshi", "#dardeshayari", "#mehfilvoicestudio",
        ],
        "yt_tags": [
            "urdu shayari", "hindi shayari", "sad shayari status", "late night shayari",
            "heart touching shayari", "ghazal shorts", "khamoshi shayari", "shayari voiceover",
            "deep poetry hindi", "mehfil voice studio",
        ],
        "yt_seed_queries": ["sad urdu shayari status", "hindi shayari reels"],
    },
    "ishq": {
        "label": "Ishq & Mohabbat (Romantic Ghazal)",
        "best_ist_window": "8:00 PM – 10:30 PM IST",
        "best_ist_hours": [20, 21, 22],
        "triggers": [
            "इश्क़", "इश्क", "ishq", "عشق", "मोहब्बत", "mohabbat", "محبت",
            "प्यार", "pyaar", "pyar", "दिल", "dil", "دل", "चाहत", "chahat",
            "मुस्कान", "muskaan", "muskan", "नज़र", "nazar", "ख़्वाब", "khwab", "इंतज़ार", "intezaar",
        ],
        "search_phrases": [
            "romantic urdu shayari in soothing voice",
            "mohabbat shayari status hindi",
            "love ghazal couplets for reels",
        ],
        "niche_hashtags": [
            "#mohabbatshayari", "#romanticshayari", "#urdushayari", "#hindipoetry", "#ishqshayari",
            "#ghazallovers", "#mehfilvoicestudio",
        ],
        "yt_tags": [
            "romantic shayari", "mohabbat shayari", "ishq shayari status", "love shayari hindi",
            "urdu love poetry", "ghazal shorts", "hindi poetry voice", "mehfil voice studio",
        ],
        "yt_seed_queries": ["romantic urdu shayari status", "mohabbat shayari shorts"],
    },
    "hausla": {
        "label": "Hausla (Self-Respect & Strength)",
        "best_ist_window": "7:30 AM – 9:30 AM IST",
        "best_ist_hours": [7, 8, 9],
        "triggers": [
            "हौसला", "hausla", "वक़्त", "वक्त", "waqt", "وقت", "मंज़िल", "manzil",
            "सफ़र", "safar", "ख़ुद", "khud", "ज़िंदगी", "zindagi", "زندگی",
            "जीत", "jeet", "हिम्मत", "himmat", "सब्र", "sabr", "क़िस्मत", "kismat",
        ],
        "search_phrases": [
            "motivational hindi shayari on zindagi and waqt",
            "self respect urdu shayari status",
            "inspiring poetry voiceover reels",
        ],
        "niche_hashtags": [
            "#zindagishayari", "#motivationalshayari", "#hausla", "#hindipoetry", "#waqtshayari",
            "#selfrespectquotes", "#mehfilvoicestudio",
        ],
        "yt_tags": [
            "zindagi shayari", "motivational shayari hindi", "waqt shayari", "self respect shayari",
            "hindi kavita shorts", "life lessons shayari", "urdu motivation", "mehfil voice studio",
        ],
        "yt_seed_queries": ["zindagi shayari status", "motivational hindi shayari shorts"],
    },
    "sufi": {
        "label": "Sufi & Sukoon (Calm Spiritual)",
        "best_ist_window": "6:30 AM – 8:30 AM IST",
        "best_ist_hours": [6, 7, 8, 22],
        "triggers": [
            "सुकून", "sukoon", "ख़ुदा", "खुदा", "khuda", "रूह", "rooh", "दुआ", "dua",
            "इबादत", "ibadat", "सूफ़ी", "sufi", "महफ़िल", "mehfil", "नूर", "noor",
        ],
        "search_phrases": [
            "sufi urdu shayari for inner peace",
            "sukoon hindi poetry recitation",
            "calming ghazal voiceover",
        ],
        "niche_hashtags": [
            "#sufishayari", "#sukoon", "#urdupoetry", "#hindikavita", "#mehfil",
            "#spiritualpoetry", "#mehfilvoicestudio",
        ],
        "yt_tags": [
            "sufi shayari", "sukoon shayari", "urdu poetry status", "calm hindi poetry",
            "roohani shayari", "ghazal recitation", "mehfil voice studio",
        ],
        "yt_seed_queries": ["sufi urdu shayari", "sukoon shayari status"],
    },
}

# 0-3s Retention Hooks (OCR-indexed on Frame 0 + caption top line)
HOOK_TEMPLATES: Dict[str, Dict[str, str]] = {
    "dm_relatable": {
        "label": "Relatable Silence Hook",
        "text": "Ye 2 linein unke liye jo sab kuch chupchaap seh lete hain…",
        "hindi": "ये 2 लाइनें उनके लिए जो सब कुछ चुपचाप सह लेते हैं…",
    },
    "late_night_listen": {
        "label": "Headphones / Late-Night Hook",
        "text": "Headphones lagakar sunna — aakhiri misra dil chhoo lega 🎧",
        "hindi": "हेडफ़ोन लगाकर सुनना — आख़िरी मिसरा दिल छू लेगा 🎧",
    },
    "open_loop_question": {
        "label": "Open-Loop Question Hook",
        "text": "Kya aapne kabhi kisi ko bina kahe alvida kaha hai?",
        "hindi": "क्या आपने कभी किसी को बिना कहे अलविदा कहा है?",
    },
    "direct_emotion": {
        "label": "Pure Literary Spotlight",
        "text": "Kuch alfaaz sirf padhe nahi jaate, mehsoos kiye jaate hain ✨",
        "hindi": "कुछ अल्फ़ाज़ सिर्फ़ पढ़े नहीं जाते, महसूस किए जाते हैं ✨",
    },
}

# 2026 Ranking-Aligned CTAs (DM Sends > Saves > Comments)
CTA_TEMPLATES: Dict[str, Dict[str, str]] = {
    "dm_send": {
        "label": "DM Share CTA (#1 IG Viral Signal)",
        "text": "Send this to that one person who came to your mind 🤍",
    },
    "comment_word": {
        "label": "1-Word Comment Challenge CTA",
        "text": "Comment ONE word (e.g. Khamoshi, Waqt, Baarish) — next sher on your word ✍️",
    },
    "save_replay": {
        "label": "Save & Late-Night Replay CTA",
        "text": "Save this for 11 PM when the room gets quiet 🌙",
    },
    "line_pick": {
        "label": "Line 1 vs Line 2 Poll CTA",
        "text": "Which line hit deeper — 1 or 2? Tell me below 👇",
    },
}

# Keyword map from Devanagari/Urdu script words to clean searchable Roman/Hinglish terms
_KEYWORD_TRANSLIT_MAP: Dict[str, str] = {
    "ख़ामोशी": "Khamoshi", "खामोशी": "Khamoshi", "خاموشی": "Khamoshi",
    "ग़ज़ल": "Ghazal", "गजल": "Ghazal", "غزل": "Ghazal",
    "दर्द": "Dard", "درد": "Dard",
    "इश्क़": "Ishq", "इश्क": "Ishq", "عشق": "Ishq",
    "मोहब्बत": "Mohabbat", "محبت": "Mohabbat",
    "वक़्त": "Waqt", "वक्त": "Waqt", "وقت": "Waqt",
    "ज़िंदगी": "Zindagi", "जिंदगी": "Zindagi", "زندگی": "Zindagi",
    "इंतज़ार": "Intezaar", "इंतजार": "Intezaar", "انتظار": "Intezaar",
    "तन्हाई": "Tanhaai", "تنہائی": "Tanhaai",
    "याद": "Yaad", "यादें": "Yaadein",
    "रात": "Raat", "शब": "Shab", "ग़म": "Gham", "गम": "Gham",
    "दिल": "Dil", "सुकून": "Sukoon", "हौसला": "Hausla", "महफ़िल": "Mehfil",
    "मुस्कान": "Muskaan", "राज़": "Raaz", "ख़्वाब": "Khwab", "बारिश": "Baarish",
    "सफ़र": "Safar", "मंज़िल": "Manzil", "अल्फ़ाज़": "Alfaaz", "नज़र": "Nazar",
}


def sanitize_ig_handles(raw_handles: Optional[List[str]], *, max_count: int = 3) -> List[str]:
    """Validates and deduplicates up to `max_count` (default 3) clean Instagram usernames."""
    if not raw_handles:
        return []
    out: List[str] = []
    seen = set()
    for item in raw_handles:
        for part in re.split(r"[,;\n]+", str(item or "")):
            h = part.strip().lstrip("@").lower()
            if not h or h in seen:
                continue
            if not _IG_HANDLE_RE.fullmatch(h):
                continue
            if h.startswith(".") or h.endswith(".") or ".." in h:
                continue
            seen.add(h)
            out.append(h)
            if len(out) >= max_count:
                return out
    return out


def _default_learning_state() -> Dict[str, Any]:
    return {
        "version": 1,
        "updated_at": None,
        "last_sync_at": None,
        "synced_ig_posts": 0,
        "synced_yt_videos": 0,
        "hook_weights": {k: 1.0 for k in HOOK_TEMPLATES},
        "cta_weights": {
            "dm_send": 1.35,      # 2026 IG prior: Sends per Reach is #1
            "comment_word": 1.15,
            "save_replay": 1.05,
            "line_pick": 1.00,
        },
        "hashtag_scores": {
            "#urdushayari": 1.25,
            "#hindishayari": 1.25,
            "#ghazalreels": 1.15,
            "#mehfilvoicestudio": 1.20,
        },
        "handle_scores": {},
        "hour_scores": {"21": 1.25, "22": 1.30, "20": 1.15, "8": 1.10},
        "saved_top_handles": [],
        "live_trends": [],
        "last_trend_refresh": None,
        "top_posts_snapshot": [],
    }


def load_learning_state(user_id: Optional[str] = None) -> Dict[str, Any]:
    """Loads adaptive SEO learning weights from Supabase (user-scoped) or local JSON."""
    base = _default_learning_state()
    loaded: Optional[Dict[str, Any]] = None

    # 1. Try Supabase user-scoped saved_scripts record (works across Vercel instances)
    if user_id:
        try:
            from backend.services.supabase_service import list_saved_scripts
            rows = list_saved_scripts(user_id, bucket=_SEO_STATE_BUCKET, limit=5)
            if rows:
                raw_text = rows[0].get("script_text") or ""
                parsed = json.loads(raw_text)
                if isinstance(parsed, dict):
                    loaded = parsed
        except Exception as exc:
            _log.warning("Failed loading Supabase SEO state: %s", redact_sensitive_text(str(exc)))
            loaded = None

    # 2. Fallback to local/tmp JSON file
    if loaded is None:
        with _STATE_LOCK:
            if _STATE_FILE.is_file():
                try:
                    raw = json.loads(_STATE_FILE.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        key = str(user_id or "default")
                        cand = raw.get(key) if isinstance(raw.get(key), dict) else raw
                        if "hook_weights" in cand:
                            loaded = cand
                except Exception as exc:
                    _log.warning("Failed reading local SEO state %s: %s", _STATE_FILE.name, redact_sensitive_text(str(exc)))
                    loaded = None

    if isinstance(loaded, dict):
        for k in base:
            if k in loaded and loaded[k] is not None:
                if isinstance(base[k], dict) and isinstance(loaded[k], dict):
                    merged = dict(base[k])
                    merged.update(loaded[k])
                    base[k] = merged
                else:
                    base[k] = loaded[k]
    return base


def save_learning_state(state: Dict[str, Any], user_id: Optional[str] = None) -> Dict[str, Any]:
    """Persists adaptive SEO learning state to Supabase (user-scoped) + local JSON."""
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    payload_str = json.dumps(state, ensure_ascii=False)

    # 1. Persist to Supabase user-scoped saved_scripts (stable deterministic title/id)
    if user_id:
        try:
            from backend.services.supabase_service import list_saved_scripts, save_script_record
            existing = list_saved_scripts(user_id, bucket=_SEO_STATE_BUCKET, limit=1)
            rec_id = existing[0].get("id") if existing else None
            save_script_record(
                user_id=user_id,
                script_id=rec_id,
                title="SEO Learning Profile (Auto-Adaptive)",
                script_text=payload_str,
                bucket=_SEO_STATE_BUCKET,
            )
        except Exception as exc:
            _log.warning("Failed persisting SEO learning state to Supabase: %s", redact_sensitive_text(str(exc)))

    # 2. Persist atomically to local/tmp JSON cache
    with _STATE_LOCK:
        tmp_file = _STATE_FILE.with_name(f".{_STATE_FILE.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            store: Dict[str, Any] = {}
            if _STATE_FILE.is_file():
                existing_file = json.loads(_STATE_FILE.read_text(encoding="utf-8"))
                if isinstance(existing_file, dict):
                    store = existing_file
            store[str(user_id or "default")] = state
            _STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp_file.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp_file, _STATE_FILE)
        except Exception as exc:
            _log.warning("Failed persisting local SEO learning state: %s", redact_sensitive_text(str(exc)))
            try:
                tmp_file.unlink(missing_ok=True)
            except Exception:
                pass
    return state


def fetch_live_trend_keywords(seed_queries: Optional[List[str]] = None, *, force_refresh: bool = False) -> List[str]:
    """
    Fetches live YouTube/Google Search autocomplete suggestions for Hindi/Urdu shayari
    (free, zero API keys, 30-min cache, safe offline fallback).
    """
    queries = list(seed_queries or ["urdu shayari status", "hindi shayari reels", "sad shayari shorts"])[:4]
    cache_key = "|".join(q.strip().lower() for q in queries)
    now = time.time()
    if not force_refresh and cache_key in _TREND_CACHE:
        ts, cached_items = _TREND_CACHE[cache_key]
        if (now - ts) < _TREND_CACHE_TTL_SEC:
            return list(cached_items)

    found: List[str] = []
    seen = set()
    headers = {"User-Agent": "Mozilla/5.0 (compatible; MehfilVoiceStudio/1.0)"}

    for q in queries:
        clean_q = str(q or "").strip()
        if not clean_q:
            continue
        try:
            url = f"https://suggestqueries.google.com/complete/search?client=firefox&ds=yt&q={quote_plus(clean_q)}"
            resp = requests.get(url, headers=headers, timeout=4)
            if resp.status_code == 200:
                arr = resp.json()
                if isinstance(arr, list) and len(arr) >= 2 and isinstance(arr[1], list):
                    for item in arr[1][:6]:
                        phrase = re.sub(r"\s+", " ", str(item or "")).strip()
                        low = phrase.lower()
                        if phrase and low not in seen and 4 <= len(phrase) <= 60:
                            seen.add(low)
                            found.append(phrase)
        except Exception:
            continue

    if found:
        _TREND_CACHE[cache_key] = (now, found[:15])
    return found[:15]


def classify_poem_theme(script_text: str, emotion: str = "neutral") -> Tuple[str, List[str]]:
    """Classifies poem theme (`raat_ke_alfaaz`, `ishq`, `hausla`, `sufi`) & extracts clean keywords."""
    text = str(script_text or "")
    low = text.lower()
    scores: Dict[str, int] = {k: 0 for k in THEME_KEYWORDS}
    extracted_keywords: List[str] = []
    seen_kw = set()

    for token, roman in _KEYWORD_TRANSLIT_MAP.items():
        if token in text or roman.lower() in low:
            if roman.lower() not in seen_kw:
                seen_kw.add(roman.lower())
                extracted_keywords.append(roman)

    for theme_id, cfg in THEME_KEYWORDS.items():
        for trig in cfg["triggers"]:
            if trig.lower() in low or trig in text:
                scores[theme_id] += 2

    emo = (emotion or "neutral").strip().lower()
    if emo in ("sad", "whispering", "serious"):
        scores["raat_ke_alfaaz"] += 2
    elif emo in ("romantic", "happy"):
        scores["ishq"] += 2
    elif emo in ("calm",):
        scores["sufi"] += 2
    elif emo in ("angry", "excited"):
        scores["hausla"] += 2

    best_theme = max(scores.items(), key=lambda kv: kv[1])[0]
    if scores[best_theme] == 0:
        best_theme = "raat_ke_alfaaz"
    return best_theme, extracted_keywords[:6]


def _pick_top_key(weights: Dict[str, float], candidates: List[str]) -> str:
    return max(candidates, key=lambda k: float(weights.get(k, 1.0)))


def _best_ist_window_from_state(theme_id: str, state: Dict[str, Any]) -> str:
    hour_scores = state.get("hour_scores") or {}
    if hour_scores:
        best_hr_str = max(hour_scores.items(), key=lambda kv: float(kv[1]))[0]
        try:
            hr = int(best_hr_str)
            if 0 <= hr <= 23 and float(hour_scores.get(best_hr_str, 0)) > 1.35:
                next_hr = (hr + 2) % 24
                fmt = lambda h: f"{12 if h % 12 == 0 else h % 12}:00 {'AM' if h < 12 else 'PM'}"
                return f"{fmt(hr)} – {fmt(next_hr)} IST (Learned Peak)"
        except ValueError as exc:
            _log.debug("Invalid hour key %r in SEO state: %s", best_hr_str, exc)
    return THEME_KEYWORDS.get(theme_id, THEME_KEYWORDS["raat_ke_alfaaz"])["best_ist_window"]


def _phrase_to_hashtag(phrase: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]", "", phrase.lower())
    if 4 <= len(cleaned) <= 26:
        return f"#{cleaned}"
    return ""


def _tokenize_overlap_words(text: str) -> set[str]:
    """Extracts meaningful word tokens across Latin, Devanagari, and Urdu scripts."""
    return {
        tok.lower()
        for tok in re.findall(r"[A-Za-z\u0900-\u097F\u0600-\u06FF]{2,}", str(text or ""))
        if len(tok) >= 2
    }


def _line_overlaps_poem(candidate_line: str, poem_lines: List[str], poem_all_tokens: set[str]) -> bool:
    """Rejects any SEO line that copies a verse or shares >40% token overlap with poem lines."""
    clean_cand = re.sub(r"\s+", " ", str(candidate_line or "").strip())
    if not clean_cand or clean_cand.startswith("#"):
        return False
    cand_low = clean_cand.lower()
    cand_tokens = _tokenize_overlap_words(clean_cand)
    for pline in poem_lines:
        p_norm = re.sub(r"\s+", " ", str(pline or "").strip()).lower()
        if not p_norm:
            continue
        if len(p_norm) >= 12 and (p_norm in cand_low or (len(cand_low) >= 12 and cand_low in p_norm)):
            return True
        p_toks = _tokenize_overlap_words(p_norm)
        if cand_tokens and p_toks:
            ratio = len(cand_tokens & p_toks) / float(min(len(cand_tokens), len(p_toks)))
            if ratio > 0.40 and len(cand_tokens & p_toks) >= 2:
                return True
    if cand_tokens and poem_all_tokens and len(cand_tokens) >= 4:
        overall = len(cand_tokens & poem_all_tokens) / float(len(cand_tokens))
        if overall > 0.40 and len(cand_tokens & poem_all_tokens) >= 3:
            return True
    return False


def _strip_poem_text_leaks(text: str, clean_poem: str, fallback_lines: List[str], *, max_lines: int = 3) -> str:
    """Filters out any line overlapping >40% with the source poem and caps concise lines."""
    poem_lines = [ln.strip() for ln in str(clean_poem or "").splitlines() if ln.strip()]
    poem_all_tokens = _tokenize_overlap_words(clean_poem)
    kept: List[str] = []
    for raw_ln in str(text or "").splitlines():
        ln = raw_ln.strip()
        if not ln:
            continue
        if _line_overlaps_poem(ln, poem_lines, poem_all_tokens):
            continue
        kept.append(ln)
    if not kept or all(ln.startswith("#") for ln in kept):
        safe_fb = [ln.strip() for ln in fallback_lines if ln and ln.strip() and not _line_overlaps_poem(ln, poem_lines, poem_all_tokens)]
        if kept and kept[-1].startswith("#"):
            kept = safe_fb[: max(1, max_lines - 1)] + [kept[-1]]
        else:
            kept = safe_fb[:max_lines]
    return "\n".join(kept[:max_lines]).strip()


def _maybe_gemini_brief_seo_hook(theme_label: str, emotion: str, keywords: List[str], poem_lines: List[str], poem_all_tokens: set[str]) -> Optional[Dict[str, str]]:
    """Optional brief 1-line hook/CTA polish via Gemini (header auth, fails silent -> deterministic)."""
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key or os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    try:
        from backend.gemini_voice_coach import call_gemini_generate_json
        from backend.services.security_logger import redact_sensitive_text
    except Exception:
        return None
    prompt = (
        "Generate 1 brief punchy social teaser hook (<=12 words) and 1 short engagement CTA (<=12 words) "
        f"for an audio poetry reel in mood '{emotion}', theme '{theme_label}', topic words {keywords[:3]}. "
        "NEVER quote or paraphrase poem lines. Return strict JSON: {\"hook\":\"...\",\"cta\":\"...\"}."
    )
    try:
        parsed, _ = call_gemini_generate_json(
            parts=[{"text": prompt}],
            temperature=0.35,
            max_output_tokens=180,
            timeout_sec=3.5,
            max_retries_per_model=0,
            max_models=1,
            max_total_sec=4.0,
            prefer_fast_models=True,
        )
        if not isinstance(parsed, dict):
            return None
        hook = re.sub(r"\s+", " ", str(parsed.get("hook") or "").strip())[:110]
        cta = re.sub(r"\s+", " ", str(parsed.get("cta") or "").strip())[:110]
        out: Dict[str, str] = {}
        if hook and not _line_overlaps_poem(hook, poem_lines, poem_all_tokens):
            out["hook"] = hook
        if cta and not _line_overlaps_poem(cta, poem_lines, poem_all_tokens):
            out["cta"] = cta
        return out or None
    except Exception as exc:
        print(f"[SEO] Gemini brief hook skipped: {redact_sensitive_text(exc)}")
        return None


def _fit_front_loaded_hook(hook_text: str, max_chars: int = 115) -> str:
    """Keeps the emotional hook front-loaded inside 80-120 chars before IG's caption fold."""
    clean = re.sub(r"\s+", " ", str(hook_text or "")).strip()
    if len(clean) <= max_chars:
        return clean
    clipped = clean[: max_chars - 1].rsplit(" ", 1)[0].strip()
    return f"{clipped or clean[:max_chars - 1]}…"


def _format_website_lines(websites: Optional[List[Dict[str, str]]], *, platform: str) -> List[str]:
    """
    Formats up to 5 website lines before hashtags:
      - `instagram`: clean human domain (e.g., `dailytithi.com`, omitting raw `https://` clutter).
      - `whatsapp`, `telegram`, `facebook`, `youtube`: clickable `https://...` URLs.
      - Omits `— {description}` cleanly whenever description is blank.
    """
    if not isinstance(websites, list):
        return []
    plat = str(platform or "").strip().lower()
    use_clickable_url = plat in ("whatsapp", "telegram", "facebook", "youtube")
    lines: List[str] = []
    seen = set()
    for item in websites:
        if isinstance(item, str):
            raw_url, raw_desc = item, ""
        elif isinstance(item, dict):
            raw_url = str(item.get("url") or item.get("domain") or "").strip()
            raw_desc = str(item.get("description") or item.get("desc") or "").strip()
        else:
            continue
        clean_url = re.sub(r"[\r\n\t]+", " ", raw_url).strip()
        if not clean_url or clean_url.lower().startswith(("javascript:", "data:", "vbscript:", "ftp:", "file:")):
            continue
        candidate_href = clean_url if clean_url.lower().startswith(("http://", "https://")) else f"https://{clean_url}"
        parsed_u = urlparse(candidate_href)
        host = (parsed_u.hostname or "").strip()
        if parsed_u.scheme.lower() not in ("http", "https") or not host or "." not in host or any(ch.isspace() for ch in candidate_href):
            continue
        clean_desc = re.sub(r"[\r\n\t]+", " ", raw_desc).strip()[:80]
        if use_clickable_url:
            formatted = candidate_href
        else:
            formatted = re.sub(r"^https?://", "", candidate_href, flags=re.IGNORECASE)
            formatted = re.sub(r"^www\.", "", formatted, flags=re.IGNORECASE).rstrip("/")
        key_low = formatted.lower()
        if not formatted or key_low in seen:
            continue
        seen.add(key_low)
        lines.append(f"🌐 {formatted} — {clean_desc}" if clean_desc else f"🌐 {formatted}")
        if len(lines) >= 5:
            break
    return lines


def generate_viral_seo_pack(
    *,
    script_text: str,
    emotion: str = "neutral",
    user_id: Optional[str] = None,
    top_handles: Optional[List[str]] = None,
    include_live_trends: bool = True,
    hook_override: Optional[str] = None,
    poet_name: Optional[str] = None,
    websites: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """
    Generates a brief, zero-poem-leak SEO package for Instagram Reels, YouTube Shorts,
    WhatsApp Channel, Telegram Channel, and Facebook Page:
      - Front-loads emotional hook inside the first 80-120 chars + 1 brief CTA.
      - Appends `✍️ — {poet_name}` (when non-empty) and per-website `🌐` lines before 5-10 hashtags.
      - Formats clickable `https://` links for WA/TG/FB/YT and clean domain names for IG.
    """
    clean_poem = str(script_text or "").strip()
    poem_lines = [ln.strip() for ln in clean_poem.splitlines() if ln.strip()]
    poem_all_tokens = _tokenize_overlap_words(clean_poem)

    # Fall back to saved creator preferences for pen name / websites if omitted
    if (poet_name is None or websites is None) and user_id:
        try:
            from backend.services.supabase_service import get_user_preferences
            saved_prefs = get_user_preferences(user_id)
            if poet_name is None:
                poet_name = saved_prefs.get("poet_name") or ""
            if websites is None:
                websites = saved_prefs.get("websites") or []
        except Exception:
            pass
    clean_poet = re.sub(r"[\r\n\t]+", " ", str(poet_name or "")).strip().lstrip("—- ").strip()[:48]

    state = load_learning_state(user_id)
    theme_id, poem_keywords = classify_poem_theme(clean_poem, emotion=emotion)
    theme_cfg = THEME_KEYWORDS[theme_id]

    try:
        from backend.services.skill_knowledge import load_seo_trends
        daily_trends_doc = load_seo_trends()
    except Exception:
        daily_trends_doc = {}
    daily_theme = ((daily_trends_doc.get("themes") or {}).get(theme_id) or {}) if isinstance(daily_trends_doc, dict) else {}
    daily_global_tags = list((daily_trends_doc.get("global_hashtags") or []) if isinstance(daily_trends_doc, dict) else [])

    # Blend curated daily trend file (refreshed at 06:00 IST) + optional live autocomplete suggestions
    seed_queries = list(theme_cfg["yt_seed_queries"])
    if poem_keywords:
        seed_queries.insert(0, f"{poem_keywords[0].lower()} shayari")
    live_trends: List[str] = list(daily_theme.get("trending_keywords") or [])
    if include_live_trends:
        fetched = fetch_live_trend_keywords(seed_queries)
        for tr in fetched:
            if tr not in live_trends:
                live_trends.append(tr)
        if live_trends:
            state["live_trends"] = live_trends[:12]
            state["last_trend_refresh"] = datetime.now(timezone.utc).isoformat()
    if not live_trends:
        live_trends = list(state.get("live_trends") or theme_cfg.get("search_phrases") or [])

    # Adaptive bandit selection using learned weights + daily 6 AM IST trend bank
    hook_key = _pick_top_key(state.get("hook_weights") or {}, list(HOOK_TEMPLATES.keys()))
    cta_key = _pick_top_key(state.get("cta_weights") or {}, list(CTA_TEMPLATES.keys()))

    daily_hooks = [h for h in (daily_theme.get("hooks") or []) if not _line_overlaps_poem(h, poem_lines, poem_all_tokens)]
    daily_ctas = [c for c in (daily_theme.get("ctas") or []) if not _line_overlaps_poem(c, poem_lines, poem_all_tokens)]
    default_hook = _fit_front_loaded_hook(daily_hooks[0] if daily_hooks else HOOK_TEMPLATES[hook_key]["text"])
    default_cta = daily_ctas[0] if daily_ctas else CTA_TEMPLATES[cta_key]["text"]

    manual_hook = (hook_override or "").strip()
    if manual_hook and _line_overlaps_poem(manual_hook, poem_lines, poem_all_tokens):
        manual_hook = ""
    ai_brief = (
        None
        if (manual_hook or not include_live_trends)
        else _maybe_gemini_brief_seo_hook(theme_cfg["label"], emotion, poem_keywords, poem_lines, poem_all_tokens)
    )
    hook_text = _fit_front_loaded_hook(manual_hook or (ai_brief or {}).get("hook") or default_hook)
    cta_text = (ai_brief or {}).get("cta") or default_cta

    # Pick STRICTLY 5-10 focused trend-aware niche hashtags
    ht_scores = state.get("hashtag_scores") or {}
    candidate_tags: List[str] = []
    for kw in poem_keywords[:2]:
        kw_tag = _phrase_to_hashtag(f"{kw}shayari")
        if kw_tag:
            candidate_tags.append(kw_tag)
    candidate_tags.extend(daily_theme.get("hashtags") or [])
    candidate_tags.extend(theme_cfg["niche_hashtags"])
    for tr in live_trends[:3]:
        tr_tag = _phrase_to_hashtag(tr)
        if tr_tag:
            candidate_tags.append(tr_tag)
    candidate_tags.extend(daily_global_tags)
    candidate_tags.extend(["#hindishayari", "#urdushayari", "#poetryreels", "#spokenwordindia", "#mehfilvoicestudio"])

    dedup_tags: List[str] = []
    seen_t = set()
    for t in candidate_tags:
        clean_t = _phrase_to_hashtag(str(t))
        tl = clean_t.lower()
        if clean_t and tl not in seen_t:
            seen_t.add(tl)
            dedup_tags.append(clean_t)
    dedup_tags.sort(key=lambda t: float(ht_scores.get(t, 1.0)), reverse=True)
    ig_hashtags = dedup_tags[:5]
    for fallback_tag in ("#mehfilvoicestudio", "#hindishayari", "#urdushayari", "#poetryreels", "#shayari"):
        if len(ig_hashtags) >= 3 and "#mehfilvoicestudio" in ig_hashtags:
            break
        if fallback_tag not in ig_hashtags:
            ig_hashtags.append(fallback_tag)
    ig_hashtags = ig_hashtags[:5]
    if "#mehfilvoicestudio" not in ig_hashtags and ig_hashtags:
        ig_hashtags[-1] = "#mehfilvoicestudio"

    # Resolve Top 3 Tagged Handles
    chosen_handles = sanitize_ig_handles(top_handles, max_count=3)
    if not chosen_handles and state.get("saved_top_handles"):
        chosen_handles = sanitize_ig_handles(state.get("saved_top_handles"), max_count=3)
    if not chosen_handles and state.get("handle_scores"):
        ranked_h = sorted(
            state["handle_scores"].items(),
            key=lambda kv: float(kv[1]),
            reverse=True,
        )
        chosen_handles = sanitize_ig_handles([h for h, _ in ranked_h], max_count=3)

    mentions_suffix = f" · {' '.join(f'@{h}' for h in chosen_handles)}" if chosen_handles else ""
    theme_short = re.sub(r"\s*\(.*?\)", "", str(theme_cfg["label"] or "Hindi Urdu Shayari")).strip()
    primary_kw = poem_keywords[0] if poem_keywords else "Mehfil"
    poet_sig_line = f"✍️ — {clean_poet}" if clean_poet else ""

    def _assemble_platform_caption(hook: str, cta: str, plat: str, tags_slice: List[str], *, max_chars: Optional[int] = None) -> str:
        safe_core = _strip_poem_text_leaks(
            f"{hook}\n{cta}",
            clean_poem,
            [default_hook, default_cta],
            max_lines=2,
        )
        parts = [safe_core]
        if poet_sig_line:
            parts.append(poet_sig_line)
        web_lines = _format_website_lines(websites, platform=plat)
        if web_lines:
            parts.extend(web_lines)
        parts.append(" ".join(tags_slice))
        joined = "\n".join(p for p in parts if p)
        if max_chars and len(joined) > max_chars:
            # Drop extra website links first if over platform character budget, then hard-trim cleanly
            while len(web_lines) > 1 and len(joined) > max_chars:
                web_lines = web_lines[:-1]
                trimmed_parts = [safe_core] + ([poet_sig_line] if poet_sig_line else []) + web_lines + [" ".join(tags_slice)]
                joined = "\n".join(p for p in trimmed_parts if p)
            if len(joined) > max_chars:
                joined = joined[:max_chars].rstrip()
        return joined

    # 1. Brief Instagram Reels Caption (front-loaded 80-120c hook + CTA + pen name + domain links + 3-5 niche hashtags, <= 2200 chars)
    ig_caption = _assemble_platform_caption(
        hook_text,
        f"{cta_text}{mentions_suffix}".strip(),
        "instagram",
        ig_hashtags,
        max_chars=2200,
    )

    # 2. YouTube Shorts Title & Brief Description (clickable https:// URLs)
    yt_title_base = f"{primary_kw} Shayari | {theme_short} Voiceover #Shorts"
    yt_title = _strip_poem_text_leaks(
        yt_title_base,
        clean_poem,
        [f"{theme_short} Shayari Voiceover #Shorts"],
        max_lines=1,
    )[:100]
    if "#Shorts" not in yt_title and len(yt_title) <= 90:
        yt_title = f"{yt_title} #Shorts"

    yt_tags_raw = list(poem_keywords) + [f"{k} shayari" for k in poem_keywords[:3]] + list(live_trends[:6]) + list(theme_cfg["yt_tags"])
    yt_tags: List[str] = []
    seen_yt = set()
    for tag in yt_tags_raw:
        t = re.sub(r"[^A-Za-z0-9\u0900-\u097F\u0600-\u06FF _-]", "", str(tag or "").lstrip("#")).strip()
        tl = t.lower()
        if t and tl not in seen_yt and len(t) <= 45:
            seen_yt.add(tl)
            yt_tags.append(t)
        if len(yt_tags) >= 15:
            break

    yt_description = _assemble_platform_caption(
        hook_text,
        f"{cta_text} Subscribe for daily Hindi & Urdu poetry.",
        "youtube",
        ig_hashtags,
        max_chars=5000,
    )

    # 3. Brief WhatsApp (<= 1024 chars) & Telegram Channel Note (clickable https:// URLs)
    wa_text = _assemble_platform_caption(
        hook_text,
        f"{cta_text} — Mehfil Voice Studio 🎙️",
        "whatsapp",
        ig_hashtags[:5],
        max_chars=1024,
    )
    tg_text = _assemble_platform_caption(
        hook_text,
        f"{cta_text} — Mehfil Voice Studio 🎙️",
        "telegram",
        ig_hashtags[:5],
    )

    # 4. Brief Facebook Native Caption (clickable https:// URLs)
    fb_caption = _assemble_platform_caption(
        hook_text,
        "Which feeling stayed with you the longest? Tell us below 👇",
        "facebook",
        ig_hashtags,
        max_chars=2200,
    )

    # Viral Readiness Score (0-100)
    viral_checks = [
        {"id": "hook", "label": "0–3s On-Screen OCR Hook", "passed": bool(hook_text)},
        {"id": "dm_cta", "label": "DM-Share / Engagement CTA", "passed": bool(cta_text)},
        {"id": "niche_tags", "label": "3–5 Focused Niche Hashtags (Zero Spam)", "passed": 3 <= len(ig_hashtags) <= 5},
        {"id": "yt_title", "label": "Front-Loaded YouTube Shorts Title", "passed": 10 <= len(yt_title) <= 100},
        {"id": "top3_tags", "label": f"Top {len(chosen_handles)}/3 Community Tags Set", "passed": len(chosen_handles) > 0},
        {"id": "live_trends", "label": "Daily & Live Search Trends Blended", "passed": len(live_trends) > 0},
    ]
    viral_score = int(round((sum(1 for c in viral_checks if c["passed"]) / len(viral_checks)) * 100))

    return {
        "success": True,
        "theme_id": theme_id,
        "theme_label": theme_cfg["label"],
        "best_ist_window": _best_ist_window_from_state(theme_id, state),
        "poem_keywords": poem_keywords,
        "live_trends": live_trends[:10],
        "viral_score": viral_score,
        "viral_checks": viral_checks,
        "selected_strategy": {
            "hook_key": hook_key,
            "hook_label": HOOK_TEMPLATES[hook_key]["label"],
            "cta_key": cta_key,
            "cta_label": CTA_TEMPLATES[cta_key]["label"],
            "synced_ig_posts": int(state.get("synced_ig_posts") or 0),
            "synced_yt_videos": int(state.get("synced_yt_videos") or 0),
            "last_sync_at": state.get("last_sync_at"),
        },
        "on_screen_hook": hook_text,
        "poet_name": clean_poet,
        "instagram": {
            "caption": ig_caption,
            "hashtags": ig_hashtags,
            "hashtags_text": " ".join(ig_hashtags),
            "user_tags": chosen_handles,
        },
        "youtube": {
            "title": yt_title,
            "description": yt_description,
            "tags": yt_tags,
        },
        "whatsapp": {
            "status_text": wa_text,
        },
        "telegram": {
            "status_text": tg_text,
        },
        "facebook": {
            "caption": fb_caption,
        },
        "suggested_handles": SUGGESTED_POETRY_HANDLES,
        "retention_tips": [
            "Keep Reels between 12–28s so viewers replay/loop the closing couplet (>100% watch time).",
            "Frame 0 shows your Hook + Opening Couplet immediately with zero black fade-in (cuts 3s skip rate).",
            "Tag up to 3 relevant poetry creators/collaborators — never spam unrelated celebrities.",
        ],
    }


def _compute_viral_signal_score(metrics: Dict[str, Any]) -> float:
    """
    2026 weighted viral engagement score:
    DM Shares (6x) > Saves (4x) > Comments (3x) > Likes (1.5x) > Views (0.05x)
    """
    shares = float(metrics.get("shares") or 0)
    saved = float(metrics.get("saved") or 0)
    comments = float(metrics.get("comments") or 0)
    likes = float(metrics.get("likes") or 0)
    views = float(metrics.get("views") or 0)
    return round(shares * 6.0 + saved * 4.0 + comments * 3.0 + likes * 1.5 + views * 0.05, 2)


def _fetch_instagram_recent_metrics(access_token: str, ig_user_id: str) -> List[Dict[str, Any]]:
    """
    Fetches up to 15 recent Instagram Reels/Posts with current 2026 Graph API `views`
    insights (gracefully falling back to `like_count` & `comments_count` when insights
    scope is unavailable).
    """
    graph_ver = (os.environ.get("META_GRAPH_VERSION") or "v21.0").strip() or "v21.0"
    # Try Instagram Login host first, then Facebook Graph host
    hosts = [f"https://graph.instagram.com/{graph_ver}", f"https://graph.facebook.com/{graph_ver}"]
    media_items: List[Dict[str, Any]] = []
    active_host = hosts[0]

    for host in hosts:
        try:
            r = requests.get(
                f"{host}/{ig_user_id}/media",
                params={
                    "fields": "id,caption,like_count,comments_count,permalink,timestamp,media_type,media_product_type",
                    "limit": 15,
                },
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=12,
            )
            if r.status_code == 200 and r.content:
                data = r.json()
                if isinstance(data.get("data"), list):
                    media_items = data["data"]
                    active_host = host
                    break
        except Exception:
            continue

    results: List[Dict[str, Any]] = []
    for item in media_items[:12]:
        mid = str(item.get("id") or "")
        if not mid:
            continue
        metrics: Dict[str, Any] = {
            "platform": "instagram",
            "id": mid,
            "caption": str(item.get("caption") or ""),
            "timestamp": str(item.get("timestamp") or ""),
            "permalink": str(item.get("permalink") or ""),
            "likes": int(item.get("like_count") or 0),
            "comments": int(item.get("comments_count") or 0),
            "views": 0,
            "shares": 0,
            "saved": 0,
            "reach": 0,
        }
        # Query 2026 standardized `views` + `shares` + `saved` insights (best-effort)
        try:
            ins = requests.get(
                f"{active_host}/{mid}/insights",
                params={"metric": "views,reach,shares,saved"},
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=8,
            )
            if ins.status_code == 200 and ins.content:
                for row in (ins.json().get("data") or []):
                    name = str(row.get("name") or "")
                    vals = row.get("values") or []
                    if vals and isinstance(vals[0], dict):
                        val = int(vals[0].get("value") or 0)
                        if name in metrics:
                            metrics[name] = val
        except Exception as exc:
            _log.debug("IG media insights fetch skipped for %s: %s", mid, redact_sensitive_text(str(exc)))
        metrics["viral_score"] = _compute_viral_signal_score(metrics)
        results.append(metrics)
    return results


def _fetch_youtube_recent_metrics(access_token: str, video_ids: List[str]) -> List[Dict[str, Any]]:
    """Fetches real YouTube Data API v3 viewCount/likeCount/commentCount for published Shorts."""
    clean_ids = [vid for vid in video_ids if re.fullmatch(r"[A-Za-z0-9_-]{6,20}", vid)][:25]
    if not clean_ids or not access_token:
        return []
    try:
        resp = requests.get(
            "https://www.googleapis.com/youtube/v3/videos",
            params={"part": "statistics,snippet", "id": ",".join(clean_ids)},
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=12,
        )
        if resp.status_code != 200 or not resp.content:
            return []
        out: List[Dict[str, Any]] = []
        for item in (resp.json().get("items") or []):
            stats = item.get("statistics") or {}
            snip = item.get("snippet") or {}
            m = {
                "platform": "youtube",
                "id": str(item.get("id") or ""),
                "caption": f"{snip.get('title', '')}\n{snip.get('description', '')}",
                "tags": list(snip.get("tags") or []),
                "timestamp": str(snip.get("publishedAt") or ""),
                "permalink": f"https://youtube.com/shorts/{item.get('id', '')}",
                "views": int(stats.get("viewCount") or 0),
                "likes": int(stats.get("likeCount") or 0),
                "comments": int(stats.get("commentCount") or 0),
                "shares": 0,
                "saved": 0,
            }
            m["viral_score"] = _compute_viral_signal_score(m)
            out.append(m)
        return out
    except Exception as exc:
        _log.warning("YouTube metrics fetch failed: %s", redact_sensitive_text(str(exc)))
        return []


def _apply_performance_learning(state: Dict[str, Any], posts: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Updates EMA bandit weights with time-decay (0.92) from synced Instagram + YouTube posts
    so the engine automatically adapts whenever trends or audience behavior change.
    """
    if not posts:
        return state

    decay = 0.92
    for bucket_name in ("hook_weights", "cta_weights", "hashtag_scores", "handle_scores", "hour_scores"):
        bucket = state.get(bucket_name)
        if isinstance(bucket, dict):
            for k in list(bucket.keys()):
                bucket[k] = round(max(0.35, float(bucket[k]) * decay), 4)

    avg_score = max(1.0, sum(float(p.get("viral_score") or 0) for p in posts) / len(posts))

    for post in posts:
        score = float(post.get("viral_score") or 0)
        # Relative lift over creator's own baseline (1.0 = average, >1.0 = winner!)
        rel_lift = max(0.3, min(3.0, (score + 1.0) / (avg_score + 1.0)))
        delta = 0.25 * rel_lift
        cap = str(post.get("caption") or "")
        cap_low = cap.lower()

        # 1. Learn winning Hashtags
        for tag in re.findall(r"#[A-Za-z0-9_]{3,30}", cap_low):
            cur = float(state["hashtag_scores"].get(tag, 1.0))
            state["hashtag_scores"][tag] = round(min(5.0, cur + delta), 4)
        for yt_tag in (post.get("tags") or []):
            ht = _phrase_to_hashtag(str(yt_tag))
            if ht:
                cur = float(state["hashtag_scores"].get(ht, 1.0))
                state["hashtag_scores"][ht] = round(min(5.0, cur + delta * 0.7), 4)

        # 2. Learn winning Top-3 Tagged Handles
        for h in re.findall(r"@([A-Za-z0-9._]{2,30})", cap_low):
            if h == "mehfilvoicestudio":
                continue
            cur = float(state["handle_scores"].get(h, 1.0))
            state["handle_scores"][h] = round(min(5.0, cur + delta), 4)

        # 3. Learn winning Hooks & CTAs
        if any(w in cap_low for w in ("send this", "share", "bhejo")):
            state["cta_weights"]["dm_send"] = round(min(5.0, float(state["cta_weights"].get("dm_send", 1.0)) + delta), 4)
        if any(w in cap_low for w in ("comment one word", "ek word", "comment below")):
            state["cta_weights"]["comment_word"] = round(min(5.0, float(state["cta_weights"].get("comment_word", 1.0)) + delta), 4)
        if any(w in cap_low for w in ("save this", "11 pm", "late night")):
            state["cta_weights"]["save_replay"] = round(min(5.0, float(state["cta_weights"].get("save_replay", 1.0)) + delta), 4)
        if any(w in cap_low for w in ("1 or 2", "which line")):
            state["cta_weights"]["line_pick"] = round(min(5.0, float(state["cta_weights"].get("line_pick", 1.0)) + delta), 4)

        if any(w in cap_low for w in ("headphones", "aakhiri misra", "headphone")):
            state["hook_weights"]["late_night_listen"] = round(min(5.0, float(state["hook_weights"].get("late_night_listen", 1.0)) + delta), 4)
        elif "?" in cap.splitlines()[0] if cap.splitlines() else False:
            state["hook_weights"]["open_loop_question"] = round(min(5.0, float(state["hook_weights"].get("open_loop_question", 1.0)) + delta), 4)
        elif any(w in cap_low for w in ("chupchaap", "2 linein", "khamosh")):
            state["hook_weights"]["dm_relatable"] = round(min(5.0, float(state["hook_weights"].get("dm_relatable", 1.0)) + delta), 4)
        else:
            state["hook_weights"]["direct_emotion"] = round(min(5.0, float(state["hook_weights"].get("direct_emotion", 1.0)) + delta), 4)

        # 4. Learn peak IST posting hour
        ts_str = str(post.get("timestamp") or "")
        if ts_str:
            try:
                dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00")).astimezone(_IST)
                hr_key = str(dt.hour)
                cur = float(state["hour_scores"].get(hr_key, 1.0))
                state["hour_scores"][hr_key] = round(min(5.0, cur + delta), 4)
            except Exception as exc:
                _log.debug("Skipping invalid post timestamp %r: %s", ts_str, exc)

    # Keep top 5 posts snapshot (sanitized — no secrets)
    ranked_posts = sorted(posts, key=lambda p: float(p.get("viral_score") or 0), reverse=True)[:5]
    state["top_posts_snapshot"] = [
        {
            "platform": p.get("platform"),
            "permalink": p.get("permalink"),
            "views": p.get("views", 0),
            "likes": p.get("likes", 0),
            "shares": p.get("shares", 0),
            "saved": p.get("saved", 0),
            "comments": p.get("comments", 0),
            "viral_score": p.get("viral_score", 0),
        }
        for p in ranked_posts
    ]
    return state


def sync_platform_insights_and_learn(
    *,
    user_id: str,
    ig_access_token: Optional[str] = None,
    ig_user_id: Optional[str] = None,
    yt_access_token: Optional[str] = None,
    saved_handles: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Runs a full self-learning cycle:
    1. Refreshes live YouTube/Google Search trending shayari keywords.
    2. Pulls real performance metrics from connected Instagram & YouTube accounts.
    3. Adapts hook, CTA, niche hashtag, IST posting-time, and top-3 handle weights.
    4. Saves updated profile durably to Supabase + local fallback.
    """
    state = load_learning_state(user_id)
    if saved_handles is not None:
        state["saved_top_handles"] = sanitize_ig_handles(saved_handles, max_count=3)

    # 1. Live trend refresh
    live_trends = fetch_live_trend_keywords(
        ["urdu shayari status", "hindi shayari reels", "sad shayari shorts", "ghazal reels"],
        force_refresh=True,
    )
    if live_trends:
        state["live_trends"] = live_trends[:12]
        state["last_trend_refresh"] = datetime.now(timezone.utc).isoformat()

    synced_posts: List[Dict[str, Any]] = []
    ig_count = 0
    yt_count = 0
    notes: List[str] = []

    # 2. Instagram Graph API recent posts + 2026 `views`/`shares`/`saved` insights
    if ig_access_token and ig_user_id:
        try:
            ig_posts = _fetch_instagram_recent_metrics(ig_access_token, ig_user_id)
            ig_count = len(ig_posts)
            synced_posts.extend(ig_posts)
        except Exception as exc:
            notes.append(f"Instagram insights note: {redact_sensitive_text(exc)}")

    # 3. YouTube Data API v3 stats for published Shorts saved in Supabase
    if yt_access_token:
        try:
            from backend.services.supabase_service import list_posts
            db_posts = list_posts(user_id, limit=30)
            yt_ids: List[str] = []
            for row in db_posts:
                mid = str(row.get("ig_media_id") or "")
                if mid.startswith("yt:"):
                    yt_ids.append(mid.split(":", 1)[1])
            if yt_ids:
                yt_posts = _fetch_youtube_recent_metrics(yt_access_token, yt_ids)
                yt_count = len(yt_posts)
                synced_posts.extend(yt_posts)
        except Exception as exc:
            notes.append(f"YouTube stats note: {redact_sensitive_text(exc)}")

    # 4. Adapt weights from real performance
    if synced_posts:
        state = _apply_performance_learning(state, synced_posts)
    state["synced_ig_posts"] = ig_count
    state["synced_yt_videos"] = yt_count
    state["last_sync_at"] = datetime.now(timezone.utc).isoformat()
    state = save_learning_state(state, user_id=user_id)

    top_tags = sorted((state.get("hashtag_scores") or {}).items(), key=lambda kv: float(kv[1]), reverse=True)[:5]
    best_hook = _pick_top_key(state.get("hook_weights") or {}, list(HOOK_TEMPLATES.keys()))
    best_cta = _pick_top_key(state.get("cta_weights") or {}, list(CTA_TEMPLATES.keys()))

    return {
        "success": True,
        "synced_ig_posts": ig_count,
        "synced_yt_videos": yt_count,
        "live_trends_count": len(state.get("live_trends") or []),
        "live_trends": (state.get("live_trends") or [])[:10],
        "top_learned_hashtags": [t for t, _ in top_tags],
        "winning_hook": HOOK_TEMPLATES[best_hook]["label"],
        "winning_cta": CTA_TEMPLATES[best_cta]["label"],
        "best_ist_window": _best_ist_window_from_state("raat_ke_alfaaz", state),
        "saved_top_handles": state.get("saved_top_handles") or [],
        "top_posts_snapshot": state.get("top_posts_snapshot") or [],
        "last_sync_at": state.get("last_sync_at"),
        "notes": notes,
    }


def get_learning_summary(user_id: Optional[str] = None) -> Dict[str, Any]:
    """Returns a concise summary of the creator's current adaptive SEO memory."""
    state = load_learning_state(user_id)
    top_tags = sorted((state.get("hashtag_scores") or {}).items(), key=lambda kv: float(kv[1]), reverse=True)[:5]
    best_hook = _pick_top_key(state.get("hook_weights") or {}, list(HOOK_TEMPLATES.keys()))
    best_cta = _pick_top_key(state.get("cta_weights") or {}, list(CTA_TEMPLATES.keys()))
    return {
        "success": True,
        "synced_ig_posts": int(state.get("synced_ig_posts") or 0),
        "synced_yt_videos": int(state.get("synced_yt_videos") or 0),
        "last_sync_at": state.get("last_sync_at"),
        "last_trend_refresh": state.get("last_trend_refresh"),
        "live_trends": (state.get("live_trends") or [])[:10],
        "top_learned_hashtags": [t for t, _ in top_tags],
        "winning_hook": HOOK_TEMPLATES[best_hook]["label"],
        "winning_cta": CTA_TEMPLATES[best_cta]["label"],
        "best_ist_window": _best_ist_window_from_state("raat_ke_alfaaz", state),
        "saved_top_handles": state.get("saved_top_handles") or [],
        "suggested_handles": SUGGESTED_POETRY_HANDLES,
        "top_posts_snapshot": state.get("top_posts_snapshot") or [],
    }
