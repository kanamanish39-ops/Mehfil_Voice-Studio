"""
Mehfil Voice Studio — Quota-Guarded AI Literary Art Director & Dual Zero-Cost Fallback
========================================================================================
Integrates Cloudflare Workers AI (`@cf/meta/llama-4-scout-17b-16e-instruct` +
`@cf/black-forest-labs/flux-1-schnell`) for bespoke single Hero cards and
2–3 slide Evolving Flow Carousels, while seamlessly falling back to zero-cost
in-app photo finishing and curated Canva / Adobe Express free template handoffs.

Strict serverless hygiene:
- Zero heavy image/ML imports (pure `httpx` + stdlib JSON/re/hashlib).
- Strict env validation (`^[a-fA-F0-9]{32}$` account ID) and zero secret leaks.
- Thread-safe UTC-day global scene cap + per-IP daily caps (`6` guest, `15` user).
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import threading
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote_plus

import httpx

from backend.services.security_logger import redact_sensitive_text

_log = logging.getLogger("mehfil.creative_visuals")

CF_ACCOUNT_ID_RE = re.compile(r"^[a-fA-F0-9]{32}$")
CF_MODEL_ID_RE = re.compile(r"^@cf/[a-zA-Z0-9._/-]{2,120}$")
HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

DEFAULT_DIRECTOR_MODEL = "@cf/meta/llama-4-scout-17b-16e-instruct"
DEFAULT_IMAGE_MODEL = "@cf/black-forest-labs/flux-1-schnell"
DEFAULT_DAILY_SCENE_CAP = 140
GUEST_DAILY_SCENE_CAP = 6
USER_DAILY_SCENE_CAP = 15

CANVA_TEMPLATES_BASE = "https://www.canva.com/templates/?query="
ADOBE_EXPRESS_TEMPLATES_BASE = "https://new.express.adobe.com/search?q="

ASPECT_RATIO_DIMENSIONS: Dict[str, Tuple[int, int]] = {
    "1:1": (1024, 1024),
    "4:5": (896, 1120),
    "9:16": (768, 1344),
}

ALLOWED_FRAMES = ("mughal-filigree", "minimal-hairline", "art-deco-brass", "ink-wash")
ALLOWED_TEXT_ZONES = ("center", "upper", "lower")

_QUOTA_LOCK = threading.Lock()
_QUOTA_TMP_PATH = Path(os.environ.get("TMPDIR") or os.environ.get("TEMP") or "/tmp") / "mehfil_cf_visuals_quota.json"
_QUOTA_STATE: Dict[str, Any] = {
    "utc_date": "",
    "global_scenes": 0,
    "ip_scenes": {},
}

_TEMPLATE_QUERY_RULES: Tuple[Tuple[Tuple[str, ...], str], ...] = (
    (
        ("रेगिस्तान", "रेत", "क़ाफ़िला", "काफिला", "सहरा", "sahara", "qafila", "kafila", "desert", "dune", "صحرا", "ریت", "قافلہ"),
        "minimalist golden desert dunes dusk quote",
    ),
    (
        ("शमा", "चिराग़", "चिराग", "चराग़", "चराग", "दिया", "फ़ानूस", "fanus", "chirag", "charag", "shama", "diya", "lamp", "candle", "شمع", "چراغ"),
        "vintage brass oil lamp warm dark minimal",
    ),
    (
        ("चाँद", "चांद", "महताब", "शब", "सितारे", "क़मर", "chand", "mahtab", "shab", "moon", "night", "stars", "چاند", "شب", "مہتاب"),
        "editorial midnight moonlit arch literary quote",
    ),
    (
        ("समंदर", "साहिल", "कश्ती", "दरिया", "मौज", "लहर", "samandar", "sahil", "kashti", "dariya", "ocean", "sea", "river", "سمندر", "کشتی", "دریا"),
        "moody calm sea horizon twilight aesthetic",
    ),
    (
        ("क़लम", "कलम", "काग़ज़", "कागज", "स्याही", "किताब", "पन्ने", "qalam", "kagaz", "syahi", "kitab", "ink", "paper", "journal", "قلم", "کاغذ", "کتاب"),
        "vintage parchment paper calligraphy minimalist",
    ),
    (
        ("गुल", "फूल", "बाग़", "बाग", "चमन", "बहार", "gul", "phool", "bagh", "chaman", "rose", "garden", "floral", "گل", "باغ"),
        "pressed rose dried botanical warm paper",
    ),
    (
        ("शाम", "सहर", "धूप", "अँधेरा", "शफ़क़", "shaam", "subah", "dusk", "dawn", "sunset", "golden", "شام", "سحر"),
        "warm amber dusk courtyard shadow minimalist",
    ),
    (
        ("चाय", "महफ़िल", "अंजुमन", "ग़ज़ल", "कहानी", "chai", "mehfil", "ghazal", "café", "tea", "چائے", "محفل"),
        "cozy vintage aesthetic tea warm paper",
    ),
)

_CLICHE_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\brain[- ]?streaked\s+window\b", re.IGNORECASE), "quiet sandstone corridor at twilight"),
    (re.compile(r"\bneon\s+cyberpunk\b", re.IGNORECASE), "warm brass lantern amber grain"),
)


def _utc_today_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _clean_env(name: str) -> str:
    return str(os.environ.get(name) or "").strip()


def get_cloudflare_account_id() -> str:
    raw = _clean_env("CLOUDFLARE_ACCOUNT_ID")
    if raw and CF_ACCOUNT_ID_RE.match(raw):
        return raw
    return ""


def get_cloudflare_ai_token() -> str:
    return _clean_env("CLOUDFLARE_AI_TOKEN") or _clean_env("CLOUDFLARE_API_TOKEN")


def get_director_model_id() -> str:
    raw = _clean_env("CF_VISUAL_DIRECTOR_MODEL")
    if raw and CF_MODEL_ID_RE.match(raw):
        return raw
    return DEFAULT_DIRECTOR_MODEL


def get_image_model_id() -> str:
    raw = _clean_env("CF_VISUAL_IMAGE_MODEL")
    if raw and CF_MODEL_ID_RE.match(raw):
        return raw
    return DEFAULT_IMAGE_MODEL


def get_daily_scene_cap() -> int:
    raw = _clean_env("CF_VISUALS_DAILY_SCENE_CAP")
    if not raw:
        return DEFAULT_DAILY_SCENE_CAP
    try:
        val = int(raw)
    except ValueError:
        return DEFAULT_DAILY_SCENE_CAP
    return max(1, min(5000, val))


def is_cf_visuals_configured() -> bool:
    return bool(get_cloudflare_account_id() and get_cloudflare_ai_token())


def normalize_aspect_ratio(value: Optional[str]) -> str:
    raw = str(value or "").strip()
    if raw in ASPECT_RATIO_DIMENSIONS:
        return raw
    return "1:1"


def normalize_content_mode(value: Optional[str]) -> str:
    raw = str(value or "").strip().lower()
    return "story" if raw == "story" else "poem"


def sanitize_prompt_fragment(text: Optional[str], *, max_len: int = 240) -> str:
    raw = unicodedata.normalize("NFC", str(text or ""))
    # Strip ASCII control characters & newlines from prompt nudges to avoid prompt injection formatting breaks
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", " ", raw)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:max_len]


def reset_visuals_quota_state_for_tests() -> None:
    """Resets in-memory UTC quota counters for isolated unit tests."""
    with _QUOTA_LOCK:
        _QUOTA_STATE["utc_date"] = _utc_today_str()
        _QUOTA_STATE["global_scenes"] = 0
        _QUOTA_STATE["ip_scenes"] = {}
        try:
            if _QUOTA_TMP_PATH.exists():
                _QUOTA_TMP_PATH.unlink()
        except Exception:
            pass


def _sync_quota_day_locked() -> None:
    today = _utc_today_str()
    if not _QUOTA_STATE["utc_date"]:
        # Best-effort hydrate from /tmp across warm worker reloads if writable
        try:
            if _QUOTA_TMP_PATH.exists():
                raw = json.loads(_QUOTA_TMP_PATH.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and raw.get("utc_date") == today:
                    _QUOTA_STATE["utc_date"] = today
                    _QUOTA_STATE["global_scenes"] = max(0, int(raw.get("global_scenes") or 0))
                    ips = raw.get("ip_scenes")
                    _QUOTA_STATE["ip_scenes"] = (
                        {str(k): max(0, int(v)) for k, v in ips.items()}
                        if isinstance(ips, dict)
                        else {}
                    )
                    return
        except Exception:
            pass
    if _QUOTA_STATE["utc_date"] != today:
        _QUOTA_STATE["utc_date"] = today
        _QUOTA_STATE["global_scenes"] = 0
        _QUOTA_STATE["ip_scenes"] = {}


def _persist_quota_tmp_locked() -> None:
    try:
        _QUOTA_TMP_PATH.parent.mkdir(parents=True, exist_ok=True)
        _QUOTA_TMP_PATH.write_text(
            json.dumps(_QUOTA_STATE, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception:
        pass


def peek_visuals_quota(client_ip: str, is_authenticated: bool) -> Dict[str, Any]:
    global_cap = get_daily_scene_cap()
    caller_cap = USER_DAILY_SCENE_CAP if is_authenticated else GUEST_DAILY_SCENE_CAP
    ip_key = str(client_ip or "unknown").strip() or "unknown"
    with _QUOTA_LOCK:
        _sync_quota_day_locked()
        global_used = int(_QUOTA_STATE["global_scenes"])
        caller_used = int(_QUOTA_STATE["ip_scenes"].get(ip_key, 0))
        utc_date = str(_QUOTA_STATE["utc_date"])

    exhausted_reason: Optional[str] = None
    if global_used >= global_cap:
        exhausted_reason = "daily_quota_exhausted"
    elif caller_used >= caller_cap:
        exhausted_reason = "caller_daily_cap_reached"

    return {
        "utc_date": utc_date,
        "global_used": global_used,
        "global_cap": global_cap,
        "global_remaining": max(0, global_cap - global_used),
        "caller_used": caller_used,
        "caller_cap": caller_cap,
        "caller_remaining": max(0, caller_cap - caller_used),
        "exhausted_reason": exhausted_reason,
    }


def try_reserve_visuals_scene(client_ip: str, is_authenticated: bool) -> Tuple[bool, Optional[str], Dict[str, Any]]:
    global_cap = get_daily_scene_cap()
    caller_cap = USER_DAILY_SCENE_CAP if is_authenticated else GUEST_DAILY_SCENE_CAP
    ip_key = str(client_ip or "unknown").strip() or "unknown"
    with _QUOTA_LOCK:
        _sync_quota_day_locked()
        global_used = int(_QUOTA_STATE["global_scenes"])
        caller_used = int(_QUOTA_STATE["ip_scenes"].get(ip_key, 0))
        if global_used >= global_cap:
            snap = {
                "utc_date": _QUOTA_STATE["utc_date"],
                "global_used": global_used,
                "global_cap": global_cap,
                "global_remaining": 0,
                "caller_used": caller_used,
                "caller_cap": caller_cap,
                "caller_remaining": max(0, caller_cap - caller_used),
                "exhausted_reason": "daily_quota_exhausted",
            }
            return False, "daily_quota_exhausted", snap
        if caller_used >= caller_cap:
            snap = {
                "utc_date": _QUOTA_STATE["utc_date"],
                "global_used": global_used,
                "global_cap": global_cap,
                "global_remaining": max(0, global_cap - global_used),
                "caller_used": caller_used,
                "caller_cap": caller_cap,
                "caller_remaining": 0,
                "exhausted_reason": "caller_daily_cap_reached",
            }
            return False, "caller_daily_cap_reached", snap

        _QUOTA_STATE["global_scenes"] = global_used + 1
        _QUOTA_STATE["ip_scenes"][ip_key] = caller_used + 1
        _persist_quota_tmp_locked()
        new_global = _QUOTA_STATE["global_scenes"]
        new_caller = _QUOTA_STATE["ip_scenes"][ip_key]
        snap = {
            "utc_date": _QUOTA_STATE["utc_date"],
            "global_used": new_global,
            "global_cap": global_cap,
            "global_remaining": max(0, global_cap - new_global),
            "caller_used": new_caller,
            "caller_cap": caller_cap,
            "caller_remaining": max(0, caller_cap - new_caller),
            "exhausted_reason": None,
        }
        return True, None, snap


def refund_visuals_scene(client_ip: str) -> None:
    ip_key = str(client_ip or "unknown").strip() or "unknown"
    with _QUOTA_LOCK:
        _sync_quota_day_locked()
        _QUOTA_STATE["global_scenes"] = max(0, int(_QUOTA_STATE["global_scenes"]) - 1)
        prev_ip = int(_QUOTA_STATE["ip_scenes"].get(ip_key, 0))
        if prev_ip > 1:
            _QUOTA_STATE["ip_scenes"][ip_key] = prev_ip - 1
        else:
            _QUOTA_STATE["ip_scenes"].pop(ip_key, None)
        _persist_quota_tmp_locked()


def split_verbatim_beats(poem_text: str, slide_count: int) -> List[str]:
    """
    Splits `poem_text` into `slide_count` (1..3) verbatim beats while preserving
    every Devanagari nuqta, Urdu ligature, and Hinglish character untouched.
    """
    normalized = unicodedata.normalize("NFC", str(poem_text or "")).replace("\r\n", "\n").replace("\r", "\n")
    raw_lines = [ln.strip() for ln in normalized.split("\n") if ln.strip()]
    count = max(1, min(3, int(slide_count or 1)))
    if not raw_lines:
        return [""]

    if count == 1:
        stanzas = [s.strip() for s in re.split(r"\n\s*\n+", normalized.strip()) if s.strip()]
        if stanzas and len(raw_lines) > 6:
            first_lines = [ln.strip() for ln in stanzas[0].split("\n") if ln.strip()]
            return ["\n".join(first_lines[:4])]
        return ["\n".join(raw_lines[:6])]

    # Carousel 2 or 3 beats
    if len(raw_lines) == 1:
        single = raw_lines[0]
        parts = [p.strip() for p in re.split(r"[।,|;!?]+", single) if p.strip()]
        if len(parts) >= count:
            raw_lines = parts

    if len(raw_lines) < count:
        return [raw_lines[i % len(raw_lines)] for i in range(count)]

    beats: List[str] = []
    n = len(raw_lines)
    for idx in range(count):
        start = (idx * n) // count
        end = ((idx + 1) * n) // count
        chunk = raw_lines[start:end]
        if not chunk:
            chunk = [raw_lines[min(idx, n - 1)]]
        beats.append("\n".join(chunk))
    return beats


def build_template_search_query(
    poem_text: str,
    *,
    mode: str = "poem",
    mood_hint: str = "",
) -> str:
    combined = unicodedata.normalize("NFC", f"{poem_text or ''} {mood_hint or ''}").lower()
    for stems, query in _TEMPLATE_QUERY_RULES:
        if any(stem in combined for stem in stems):
            return query
    if normalize_content_mode(mode) == "story":
        return "cinematic warm editorial story background"
    return "minimalist warm parchment vintage poetry"


def build_external_template_urls(search_query: str) -> Tuple[str, str]:
    clean_q = sanitize_prompt_fragment(search_query, max_len=80) or "minimalist warm parchment vintage poetry"
    encoded = quote_plus(clean_q)
    return (
        f"{CANVA_TEMPLATES_BASE}{encoded}",
        f"{ADOBE_EXPRESS_TEMPLATES_BASE}{encoded}",
    )


def build_fallback_payload(
    *,
    poem_text: str,
    slide_count: int,
    aspect_ratio: str,
    mode: str,
    mood_hint: str,
    reason: str,
    quota_snapshot: Dict[str, Any],
) -> Dict[str, Any]:
    beats = split_verbatim_beats(poem_text, slide_count)
    query = build_template_search_query(poem_text, mode=mode, mood_hint=mood_hint)
    canva_url, adobe_url = build_external_template_urls(query)
    zone = "center" if aspect_ratio == "9:16" else "lower"

    rationale_by_reason = {
        "unconfigured": "Studio AI backdrop generator is offline; your poem beats and free photo / Canva / Adobe Express tools are ready at $0.",
        "daily_quota_exhausted": "Daily free AI scene pool reached capacity cleanly — continue free with your own photo or Canva & Adobe Express templates.",
        "caller_daily_cap_reached": "Your daily AI backdrop allowance is complete for today — use your own photo or free Canva & Adobe Express handoff.",
        "upstream_rate_limit": "AI backdrop service is momentarily busy — continue right away with Upload Own Photo or free template handoff.",
        "upstream_error": "AI backdrop generator took too long — your exact couplet beats and free photo / template tools are ready below.",
    }

    scenes = [
        {
            "scene_index": idx + 1,
            "poem_line": beat,
            "flux_prompt": "",
            "text_zone": zone,
            "suggested_tint": "sepia-parchment",
            "art_rationale": "Upload a personal photograph or layer crisp transparent calligraphy on curated free templates.",
        }
        for idx, beat in enumerate(beats)
    ]

    return {
        "success": True,
        "fallback_mode": True,
        "fallback_provider": "photo_or_canva_adobe_express",
        "fallback_reason": reason,
        "director_rationale": rationale_by_reason.get(reason, rationale_by_reason["unconfigured"]),
        "dominant_palette": {
            "bg_hex": "#2B1B11",
            "accent_hex": "#D4A373",
            "text_hex": "#F7EFE1",
        },
        "recommended_frame": "minimal-hairline",
        "aspect_ratio": aspect_ratio,
        "template_search_query": query,
        "canva_url": canva_url,
        "adobe_express_url": adobe_url,
        "quota": quota_snapshot,
        "scenes": scenes,
    }


def _strip_cliche_phrases(prompt: str, poem_text: str) -> str:
    lower_poem = (poem_text or "").lower()
    if any(w in lower_poem for w in ("barish", "baarish", "rain", "बारिश", "बरसात", "بارش")):
        return prompt
    cleaned = prompt
    for pattern, repl in _CLICHE_PATTERNS:
        cleaned = pattern.sub(repl, cleaned)
    return cleaned


def _extract_json_object(raw_text: str) -> Optional[Dict[str, Any]]:
    text = str(raw_text or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    first = text.find("{")
    last = text.rfind("}")
    if first != -1 and last > first:
        try:
            parsed = json.loads(text[first : last + 1])
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            return None
    return None


def _sanitize_palette(raw_palette: Any) -> Dict[str, str]:
    default = {"bg_hex": "#2B1B11", "accent_hex": "#D4A373", "text_hex": "#F7EFE1"}
    if not isinstance(raw_palette, dict):
        return default
    out: Dict[str, str] = {}
    for k, dval in default.items():
        cand = str(raw_palette.get(k) or "").strip()
        out[k] = cand if HEX_COLOR_RE.match(cand) else dval
    return out


def _sanitize_flux_prompt(raw_prompt: str, *, aspect_ratio: str, text_zone: str, poem_text: str) -> str:
    base = sanitize_prompt_fragment(raw_prompt, max_len=520)
    base = _strip_cliche_phrases(base, poem_text)
    if not base:
        base = "Intimate warm sandstone veranda at dusk, brass tea cup shadow on worn table, soft golden amber rim light, shallow depth of field, analog 35mm film grain"
    neg_space_hint = (
        f"smooth unobstructed negative space in the {text_zone} third for typography, "
        f"strictly no text, no letters, no calligraphy, no words, no watermark"
    )
    if "no text" not in base.lower():
        base = f"{base}, {neg_space_hint}"
    if aspect_ratio == "9:16" and "vertical" not in base.lower():
        base = f"{base}, vertical framing"
    return base[:650]


def _extract_ai_text_response(payload: Any) -> str:
    if isinstance(payload, dict):
        res = payload.get("result")
        if isinstance(res, dict):
            if isinstance(res.get("response"), str):
                return res["response"]
            choices = res.get("choices")
            if isinstance(choices, list) and choices:
                msg = (choices[0] or {}).get("message") or {}
                if isinstance(msg, dict) and isinstance(msg.get("content"), str):
                    return msg["content"]
        if isinstance(payload.get("response"), str):
            return payload["response"]
    return ""


async def direct_visuals_with_workers_ai(
    *,
    poem_text: str,
    mode: str,
    language: str,
    aspect_ratio: str,
    slide_count: int,
    voice_name: str,
    voice_tone: str,
    voice_gender: str,
    mood_hint: str,
    client_ip: str,
    is_authenticated: bool,
) -> Dict[str, Any]:
    """
    Stage 1+2 Art Director: reasons about literary themes, voice persona, and
    evolving visual narrative; falls back gracefully on any unconfigured/quota/error state.
    """
    clean_ratio = normalize_aspect_ratio(aspect_ratio)
    clean_mode = normalize_content_mode(mode)
    clean_slides = max(1, min(3, int(slide_count or 1)))
    clean_hint = sanitize_prompt_fragment(mood_hint, max_len=240)
    quota_snap = peek_visuals_quota(client_ip, is_authenticated)

    if not is_cf_visuals_configured():
        return build_fallback_payload(
            poem_text=poem_text,
            slide_count=clean_slides,
            aspect_ratio=clean_ratio,
            mode=clean_mode,
            mood_hint=clean_hint,
            reason="unconfigured",
            quota_snapshot=quota_snap,
        )

    if quota_snap["exhausted_reason"]:
        return build_fallback_payload(
            poem_text=poem_text,
            slide_count=clean_slides,
            aspect_ratio=clean_ratio,
            mode=clean_mode,
            mood_hint=clean_hint,
            reason=str(quota_snap["exhausted_reason"]),
            quota_snapshot=quota_snap,
        )

    verbatim_beats = split_verbatim_beats(poem_text, clean_slides)
    account_id = get_cloudflare_account_id()
    token = get_cloudflare_ai_token()
    director_model = get_director_model_id()

    system_prompt = (
        "You are an acclaimed South Asian Literary Art Director crafting fine-art editorial backdrops for "
        "Hindi, Urdu, Hinglish, and English shayari and prose. Respond ONLY with a valid JSON object matching this exact schema:\n"
        "{\n"
        '  "director_rationale": "<1-2 concise insightful sentences explaining visual metaphor, time of day, and voice alignment>",\n'
        '  "dominant_palette": {"bg_hex": "#RRGGBB", "accent_hex": "#RRGGBB", "text_hex": "#RRGGBB"},\n'
        '  "recommended_frame": "mughal-filigree | minimal-hairline | art-deco-brass | ink-wash",\n'
        '  "template_search_query": "<4-6 English words capturing the poem backdrop aesthetic>",\n'
        '  "scenes": [\n'
        '    {"scene_index": 1, "flux_prompt": "<50-75 word detailed painterly/35mm prompt with camera, light, texture, mood, and clear unobstructed negative space>", "text_zone": "center|upper|lower", "suggested_tint": "<short mood phrase>"}\n'
        "  ]\n"
        "}\n"
        "STRICT RULES:\n"
        "1. NEVER default to lazy rain-on-window, generic clouds, sunny meadow, or neon clichés unless the verse explicitly evokes them. Use authentic concrete metaphors from the piece (courtyard twilight, worn notebook edge, brass chai glass, sandstone jharokha, railway dusk, desert caravanserai, warm candlelight).\n"
        "2. NEVER include text, letters, signatures, logos, or calligraphy inside flux_prompt — leave clean negative space in text_zone for typography overlay.\n"
        f"3. Aspect ratio is {clean_ratio}. "
        + ("Always set text_zone to 'center' so Instagram Reels overlays never cover top/bottom edges.\n" if clean_ratio == "9:16" else "")
        + f"4. Produce exactly {clean_slides} scene(s). "
        + ("When creating multiple slides, evolve ONE coherent story across slides by shifting lighting, angle, and proximity without random jarring changes.\n" if clean_slides > 1 else "")
        + "5. Return valid JSON ONLY with no prose outside braces."
    )

    user_prompt = (
        f"Format: {clean_mode} | Language: {sanitize_prompt_fragment(language, max_len=24)}\n"
        f"Reciter Voice Persona: {sanitize_prompt_fragment(voice_name, max_len=64)} "
        f"(Tone: {sanitize_prompt_fragment(voice_tone, max_len=64)}, Gender: {sanitize_prompt_fragment(voice_gender, max_len=24)})\n"
        f"Aspect Ratio: {clean_ratio} | Target Slides: {clean_slides}\n"
        f"Optional Author Mood Nudge: {clean_hint or 'None'}\n\n"
        "Original Literary Piece (preserve all emotion & cultural nuance):\n"
        f"{unicodedata.normalize('NFC', str(poem_text or '')).strip()[:2000]}"
    )

    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{director_model}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    body = {
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "max_tokens": 900,
        "temperature": 0.45,
    }

    try:
        async with httpx.AsyncClient(timeout=25.0, follow_redirects=False) as client:
            resp = await client.post(url, headers=headers, json=body)
        if resp.status_code == 429:
            _log.warning("[CF-VISUALS] Director 429 rate-limited; returning dual fallback.")
            return build_fallback_payload(
                poem_text=poem_text,
                slide_count=clean_slides,
                aspect_ratio=clean_ratio,
                mode=clean_mode,
                mood_hint=clean_hint,
                reason="upstream_rate_limit",
                quota_snapshot=quota_snap,
            )
        if resp.status_code >= 400:
            _log.warning("[CF-VISUALS] Director HTTP %s", resp.status_code)
            return build_fallback_payload(
                poem_text=poem_text,
                slide_count=clean_slides,
                aspect_ratio=clean_ratio,
                mode=clean_mode,
                mood_hint=clean_hint,
                reason="upstream_error",
                quota_snapshot=quota_snap,
            )
        payload = resp.json()
    except Exception as exc:
        _log.warning("[CF-VISUALS] Director request failed: %s", redact_sensitive_text(exc))
        return build_fallback_payload(
            poem_text=poem_text,
            slide_count=clean_slides,
            aspect_ratio=clean_ratio,
            mode=clean_mode,
            mood_hint=clean_hint,
            reason="upstream_error",
            quota_snapshot=quota_snap,
        )

    parsed = _extract_json_object(_extract_ai_text_response(payload))
    if not parsed:
        return build_fallback_payload(
            poem_text=poem_text,
            slide_count=clean_slides,
            aspect_ratio=clean_ratio,
            mode=clean_mode,
            mood_hint=clean_hint,
            reason="upstream_error",
            quota_snapshot=quota_snap,
        )

    raw_scenes = parsed.get("scenes") if isinstance(parsed.get("scenes"), list) else []
    rec_frame = str(parsed.get("recommended_frame") or "").strip().lower()
    if rec_frame not in ALLOWED_FRAMES:
        rec_frame = "minimal-hairline"

    query = sanitize_prompt_fragment(parsed.get("template_search_query"), max_len=75)
    if not query:
        query = build_template_search_query(poem_text, mode=clean_mode, mood_hint=clean_hint)
    canva_url, adobe_url = build_external_template_urls(query)

    scenes: List[Dict[str, Any]] = []
    for idx, verbatim_line in enumerate(verbatim_beats):
        src = raw_scenes[idx] if idx < len(raw_scenes) and isinstance(raw_scenes[idx], dict) else {}
        zone = str(src.get("text_zone") or "lower").strip().lower()
        if clean_ratio == "9:16" or zone not in ALLOWED_TEXT_ZONES:
            zone = "center" if clean_ratio == "9:16" else "lower"
        scenes.append(
            {
                "scene_index": idx + 1,
                "poem_line": verbatim_line,  # Always preserve literal NFC poem text cleanly
                "flux_prompt": _sanitize_flux_prompt(
                    str(src.get("flux_prompt") or ""),
                    aspect_ratio=clean_ratio,
                    text_zone=zone,
                    poem_text=poem_text,
                ),
                "text_zone": zone,
                "suggested_tint": sanitize_prompt_fragment(src.get("suggested_tint"), max_len=60) or "warm-amber",
                "art_rationale": sanitize_prompt_fragment(parsed.get("director_rationale"), max_len=280),
            }
        )

    return {
        "success": True,
        "fallback_mode": False,
        "fallback_provider": None,
        "fallback_reason": None,
        "director_rationale": sanitize_prompt_fragment(parsed.get("director_rationale"), max_len=360)
        or "Bespoke warm literary backdrop harmonizing with your reciter cadence and imagery.",
        "dominant_palette": _sanitize_palette(parsed.get("dominant_palette")),
        "recommended_frame": rec_frame,
        "aspect_ratio": clean_ratio,
        "template_search_query": query,
        "canva_url": canva_url,
        "adobe_express_url": adobe_url,
        "quota": quota_snap,
        "scenes": scenes,
    }


def _decode_flux_image_response(resp: httpx.Response) -> Optional[Tuple[bytes, str]]:
    ctype = str(resp.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    raw_bytes = resp.content or b""
    if ctype.startswith("image/") and len(raw_bytes) > 256:
        mime = "image/jpeg" if raw_bytes[:2] == b"\xff\xd8" else ("image/png" if raw_bytes[:4] == b"\x89PNG" else ctype)
        return raw_bytes, mime

    try:
        data = resp.json()
    except Exception:
        return None
    if isinstance(data, dict):
        res = data.get("result")
        b64_str = ""
        if isinstance(res, dict) and isinstance(res.get("image"), str):
            b64_str = res["image"].strip()
        elif isinstance(data.get("image"), str):
            b64_str = data["image"].strip()
        if b64_str:
            if "," in b64_str and b64_str.startswith("data:"):
                b64_str = b64_str.split(",", 1)[1]
            try:
                decoded = base64.b64decode(b64_str, validate=False)
                if len(decoded) > 256:
                    mime = "image/jpeg" if decoded[:2] == b"\xff\xd8" else "image/png"
                    return decoded, mime
            except Exception:
                return None
    return None


async def render_scene_with_workers_ai(
    *,
    flux_prompt: str,
    aspect_ratio: str,
    scene_index: int,
    poem_text: str,
    mode: str,
    mood_hint: str,
    client_ip: str,
    is_authenticated: bool,
) -> Dict[str, Any]:
    """
    Stage 3 Renderer: renders ONE text-free FLUX backdrop per call with atomic
    UTC daily cap & per-IP daily cap protection, automatically refunding &
    degrading cleanly to `fallback_mode: true` on cap or upstream failures.
    """
    clean_ratio = normalize_aspect_ratio(aspect_ratio)
    clean_mode = normalize_content_mode(mode)
    clean_hint = sanitize_prompt_fragment(mood_hint, max_len=240)
    width, height = ASPECT_RATIO_DIMENSIONS[clean_ratio]

    if not is_cf_visuals_configured():
        return build_fallback_payload(
            poem_text=poem_text,
            slide_count=1,
            aspect_ratio=clean_ratio,
            mode=clean_mode,
            mood_hint=clean_hint,
            reason="unconfigured",
            quota_snapshot=peek_visuals_quota(client_ip, is_authenticated),
        )

    reserved, cap_reason, quota_snap = try_reserve_visuals_scene(client_ip, is_authenticated)
    if not reserved:
        return build_fallback_payload(
            poem_text=poem_text,
            slide_count=1,
            aspect_ratio=clean_ratio,
            mode=clean_mode,
            mood_hint=clean_hint,
            reason=str(cap_reason or "daily_quota_exhausted"),
            quota_snapshot=quota_snap,
        )

    account_id = get_cloudflare_account_id()
    token = get_cloudflare_ai_token()
    image_model = get_image_model_id()
    safe_prompt = _sanitize_flux_prompt(
        flux_prompt,
        aspect_ratio=clean_ratio,
        text_zone="center" if clean_ratio == "9:16" else "lower",
        poem_text=poem_text,
    )

    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{image_model}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    payload = {
        "prompt": safe_prompt,
        "num_steps": 4,
        "width": width,
        "height": height,
    }

    try:
        async with httpx.AsyncClient(timeout=35.0, follow_redirects=False) as client:
            resp = await client.post(url, headers=headers, json=payload)
        if resp.status_code == 429:
            refund_visuals_scene(client_ip)
            return build_fallback_payload(
                poem_text=poem_text,
                slide_count=1,
                aspect_ratio=clean_ratio,
                mode=clean_mode,
                mood_hint=clean_hint,
                reason="upstream_rate_limit",
                quota_snapshot=peek_visuals_quota(client_ip, is_authenticated),
            )
        if resp.status_code >= 400:
            refund_visuals_scene(client_ip)
            return build_fallback_payload(
                poem_text=poem_text,
                slide_count=1,
                aspect_ratio=clean_ratio,
                mode=clean_mode,
                mood_hint=clean_hint,
                reason="upstream_error",
                quota_snapshot=peek_visuals_quota(client_ip, is_authenticated),
            )
        img_res = _decode_flux_image_response(resp)
        if not img_res:
            refund_visuals_scene(client_ip)
            return build_fallback_payload(
                poem_text=poem_text,
                slide_count=1,
                aspect_ratio=clean_ratio,
                mode=clean_mode,
                mood_hint=clean_hint,
                reason="upstream_error",
                quota_snapshot=peek_visuals_quota(client_ip, is_authenticated),
            )
    except Exception as exc:
        refund_visuals_scene(client_ip)
        _log.warning("[CF-VISUALS] Render request failed: %s", redact_sensitive_text(exc))
        return build_fallback_payload(
            poem_text=poem_text,
            slide_count=1,
            aspect_ratio=clean_ratio,
            mode=clean_mode,
            mood_hint=clean_hint,
            reason="upstream_error",
            quota_snapshot=peek_visuals_quota(client_ip, is_authenticated),
        )

    raw_bytes, mime = img_res
    data_uri = f"data:{mime};base64,{base64.b64encode(raw_bytes).decode('ascii')}"
    return {
        "success": True,
        "fallback_mode": False,
        "scene_index": max(1, min(3, int(scene_index or 1))),
        "aspect_ratio": clean_ratio,
        "width": width,
        "height": height,
        "mime": mime,
        "image_data_url": data_uri,
        "quota": quota_snap,
    }
