"""
Mehfil Voice Studio — Quota-Guarded AI Literary Art Director & Dual Zero-Cost Fallback
========================================================================================
Integrates Cloudflare Workers AI (`@cf/google/gemma-4-26b-a4b-it` ->
`@cf/meta/llama-4-scout-17b-16e-instruct` -> `@cf/zai-org/glm-4.7-flash` for Stage 1
Literary Direction, and `@cf/black-forest-labs/flux-2-klein-4b` multipart/form-data ->
`@cf/black-forest-labs/flux-1-schnell` JSON `{prompt, steps}` for Stage 2 Scene Painting).

Strict serverless & security hygiene:
- Zero heavy image/ML imports (pure `httpx` + stdlib JSON/re/asyncio).
- Strict env validation (`^[a-fA-F0-9]{32}$` account ID) and zero secret leaks.
- Thread-safe UTC-day global scene cap (`85`/day default) + per-IP caps (`6` guest, `15` user).
"""

from __future__ import annotations

import asyncio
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
DATA_IMAGE_RE = re.compile(r"^data:(image/(?:jpeg|jpg|png|webp));base64,([A-Za-z0-9+/=\r\n]+)$", re.IGNORECASE)

DEFAULT_DIRECTOR_MODEL = "@cf/google/gemma-4-26b-a4b-it"
DIRECTOR_MODEL_CHAIN: Tuple[str, ...] = (
    "@cf/google/gemma-4-26b-a4b-it",
    "@cf/meta/llama-4-scout-17b-16e-instruct",
    "@cf/zai-org/glm-4.7-flash",
)

DEFAULT_IMAGE_MODEL = "@cf/black-forest-labs/flux-2-klein-4b"
FALLBACK_IMAGE_MODEL = "@cf/black-forest-labs/flux-1-schnell"

DEFAULT_DAILY_SCENE_CAP = 85
GUEST_DAILY_SCENE_CAP = 6
USER_DAILY_SCENE_CAP = 15
MAX_REF_IMAGE_BYTES = 4 * 1024 * 1024

CANVA_TEMPLATES_BASE = "https://www.canva.com/templates/?query="
ADOBE_EXPRESS_TEMPLATES_BASE = "https://new.express.adobe.com/search?q="

ASPECT_RATIO_DIMENSIONS: Dict[str, Tuple[int, int]] = {
    "1:1": (1024, 1024),
    "4:5": (896, 1120),
    "9:16": (768, 1344),
}

ALLOWED_FRAMES = ("mughal-filigree", "minimal-hairline", "art-deco-brass", "ink-wash")
ALLOWED_TEXT_ZONES = ("center", "upper", "lower")
PROMPT_SUFFIX_NO_TEXT = "zero text, no letters, no calligraphy, no watermark, unobstructed quiet negative space for typography"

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
    return str(os.environ.get(name) or "").strip().strip('"').strip("'").strip()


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


def get_director_model_chain() -> List[str]:
    primary = get_director_model_id()
    chain = [primary]
    for model_id in DIRECTOR_MODEL_CHAIN:
        if model_id not in chain:
            chain.append(model_id)
    return chain


def get_image_model_id() -> str:
    raw = _clean_env("CF_VISUAL_IMAGE_MODEL")
    if raw and CF_MODEL_ID_RE.match(raw):
        return raw
    return DEFAULT_IMAGE_MODEL


def get_image_model_chain() -> List[str]:
    primary = get_image_model_id()
    chain = [primary]
    if FALLBACK_IMAGE_MODEL not in chain:
        chain.append(FALLBACK_IMAGE_MODEL)
    return chain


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
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", " ", raw)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:max_len]


def _scrub_cf_text(text: Any, *, max_len: int = 140) -> str:
    scrubbed = redact_sensitive_text(str(text or ""))
    for secret_val in (get_cloudflare_ai_token(), get_cloudflare_account_id()):
        if secret_val and len(secret_val) >= 6:
            scrubbed = scrubbed.replace(secret_val, "[REDACTED]")
    scrubbed = re.sub(r"\s+", " ", scrubbed).strip()
    return scrubbed[:max_len]


def _extract_cf_error_meta(resp: Optional[httpx.Response]) -> Tuple[Optional[int], str]:
    if resp is None:
        return None, ""
    try:
        payload = resp.json()
    except Exception:
        return None, _scrub_cf_text(getattr(resp, "text", "") or "", max_len=120)

    if not isinstance(payload, dict):
        return None, ""
    errors = payload.get("errors")
    if isinstance(errors, list) and errors:
        first = errors[0] if isinstance(errors[0], dict) else {}
        raw_code = first.get("code")
        cf_code: Optional[int] = None
        if isinstance(raw_code, int) and not isinstance(raw_code, bool):
            cf_code = raw_code
        elif isinstance(raw_code, str) and raw_code.strip().isdigit():
            cf_code = int(raw_code.strip())
        msg = _scrub_cf_text(first.get("message") or "", max_len=120)
        return cf_code, msg

    msg = _scrub_cf_text(payload.get("error") or payload.get("message") or "", max_len=120)
    return None, msg


def classify_cloudflare_error(
    status_code: int = 0,
    resp: Optional[httpx.Response] = None,
    *,
    exc: Optional[BaseException] = None,
) -> Tuple[str, str, Optional[int], bool]:
    """
    Classifies any failed Cloudflare Workers AI response or network exception into
    a strict `(diagnostic_code, diagnostic_hint, cf_numeric_code, model_fallback_eligible)`
    tuple with zero sensitive values.
    """
    if exc is not None:
        if isinstance(exc, httpx.TimeoutException):
            return (
                "timeout",
                "Cloudflare Workers AI timed out — your poem beats and $0 Photo / Canva / Adobe Express tools are ready.",
                None,
                True,
            )
        return (
            "network_error",
            "Network issue reaching Cloudflare Workers AI — switched cleanly to $0 Photo / Template fallback.",
            None,
            True,
        )

    cf_code, cf_msg = _extract_cf_error_meta(resp)
    if status_code == 401:
        return (
            "invalid_token_401",
            "Invalid Cloudflare API token (401) — verify CLOUDFLARE_AI_TOKEN in Vercel Production.",
            cf_code,
            False,
        )
    if status_code == 403:
        if cf_code == 5016:
            return (
                "model_terms_5016",
                "Cloudflare Workers AI model license/terms need one-time dashboard acceptance (5016).",
                5016,
                True,
            )
        if cf_code == 5035:
            return (
                "paid_plan_required_5035",
                "Selected Workers AI model requires paid billing tier (5035); switched cleanly to fallback.",
                5035,
                True,
            )
        return (
            "missing_permission_403",
            "Token needs both Workers AI - Read and Workers AI - Edit permissions (403).",
            cf_code,
            True,
        )
    if status_code == 400:
        hint = f"Cloudflare AI rejected payload (400{f' / {cf_code}' if cf_code else ''}): {cf_msg or 'check model schema'}"
        return ("bad_request_400", hint[:180], cf_code, False)
    if status_code == 404:
        return (
            "model_not_found_404",
            f"Workers AI model endpoint unavailable (404{f' / {cf_code}' if cf_code else ''}).",
            cf_code,
            True,
        )
    if status_code == 429:
        if cf_code == 3036:
            return (
                "daily_quota_exhausted_3036",
                "Daily free 10,000-Neuron cap reached — resets 00:00 UTC (3036).",
                3036,
                False,
            )
        if cf_code == 3040:
            return (
                "capacity_busy_3040",
                "Cloudflare GPU capacity is momentarily busy (3040) — continue with $0 Photo / Template fallback.",
                3040,
                False,
            )
        return (
            "rate_limit_429",
            "Cloudflare Workers AI rate limit reached (429) — try again shortly or use Photo / Template fallback.",
            cf_code,
            False,
        )
    return (
        f"upstream_{status_code}" if status_code else "upstream_error",
        f"Cloudflare Workers AI returned HTTP {status_code or 'error'}; switched smoothly to $0 Photo / Template fallback.",
        cf_code,
        status_code >= 500,
    )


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
        exhausted_reason = "daily_quota_exhausted_3036"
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
                "exhausted_reason": "daily_quota_exhausted_3036",
            }
            return False, "daily_quota_exhausted_3036", snap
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
    diagnostic_code: Optional[str] = None,
    diagnostic_hint: Optional[str] = None,
) -> Dict[str, Any]:
    beats = split_verbatim_beats(poem_text, slide_count)
    query = build_template_search_query(poem_text, mode=mode, mood_hint=mood_hint)
    canva_url, adobe_url = build_external_template_urls(query)
    zone = "center" if aspect_ratio == "9:16" else "lower"

    default_hints = {
        "unconfigured": "Set 32-hex CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_AI_TOKEN in Vercel Production and Redeploy.",
        "daily_quota_exhausted_3036": "Daily free 10,000-Neuron cap reached — resets 00:00 UTC.",
        "caller_daily_cap_reached": "Your daily AI backdrop allowance is complete for today — use your own photo or free Canva & Adobe Express handoff.",
    }
    diag_code = diagnostic_code or reason
    diag_hint = diagnostic_hint or default_hints.get(
        reason,
        "Switched smoothly to $0 Photo Upload & Canva / Adobe Express free templates.",
    )

    scenes = [
        {
            "scene_index": idx + 1,
            "poem_line": beat,
            "flux_prompt": "",
            "text_zone": zone,
            "suggested_tint": "sepia-parchment",
            "art_rationale": diag_hint,
        }
        for idx, beat in enumerate(beats)
    ]

    return {
        "success": True,
        "fallback_mode": True,
        "fallback_provider": "photo_or_canva_adobe_express",
        "fallback_reason": reason,
        "diagnostic_code": diag_code,
        "diagnostic_hint": diag_hint,
        "director_rationale": diag_hint,
        "creative_rationale": diag_hint,
        "dominant_palette": {
            "bg_hex": "#2B1B11",
            "accent_hex": "#F0D39A",
        },
        "global_palette": {
            "bg_hex": "#2B1B11",
            "accent_hex": "#F0D39A",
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


_THINK_BLOCK_RE = re.compile(r"<(?:think|thought|reasoning)>.*?</(?:think|thought|reasoning)>", re.IGNORECASE | re.DOTALL)
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)


def _strip_reasoning_wrappers(text: str) -> str:
    cleaned = _THINK_BLOCK_RE.sub(" ", str(text or ""))
    # Also drop unclosed <think>... leading prefix if followed later by JSON object
    if re.search(r"<(?:think|thought|reasoning)>", cleaned, re.IGNORECASE) and "{" in cleaned:
        idx = cleaned.find("{")
        if idx > 0:
            cleaned = cleaned[idx:]
    return cleaned.strip()


def _extract_json_object(raw_value: Any) -> Optional[Dict[str, Any]]:
    if isinstance(raw_value, dict):
        return raw_value
    raw_str = str(raw_value or "").strip()
    if not raw_str:
        return None

    candidates: List[str] = [_strip_reasoning_wrappers(raw_str), raw_str]
    for fence_match in _JSON_FENCE_RE.finditer(raw_str):
        candidates.insert(0, fence_match.group(1).strip())

    decoder = json.JSONDecoder()
    fallback_dict: Optional[Dict[str, Any]] = None

    for text in candidates:
        if not text:
            continue
        stripped = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        stripped = re.sub(r"\s*```$", "", stripped).strip()
        try:
            direct = json.loads(stripped)
            if isinstance(direct, dict):
                if "scenes" in direct or "creative_rationale" in direct or "director_rationale" in direct:
                    return direct
                if fallback_dict is None:
                    fallback_dict = direct
        except Exception:
            pass

        pos = 0
        while True:
            brace_idx = stripped.find("{", pos)
            if brace_idx == -1:
                break
            try:
                obj, end_idx = decoder.raw_decode(stripped, brace_idx)
                if isinstance(obj, dict):
                    if "scenes" in obj or "creative_rationale" in obj or "director_rationale" in obj:
                        return obj
                    if fallback_dict is None:
                        fallback_dict = obj
                pos = max(brace_idx + 1, end_idx)
            except Exception:
                pos = brace_idx + 1

    return fallback_dict


def _sanitize_palette(raw_palette: Any) -> Dict[str, str]:
    default = {"bg_hex": "#2B1B11", "accent_hex": "#F0D39A"}
    if not isinstance(raw_palette, dict):
        return default
    out: Dict[str, str] = {}
    for k, dval in default.items():
        cand = str(raw_palette.get(k) or "").strip()
        out[k] = cand if HEX_COLOR_RE.match(cand) else dval
    return out


def _trim_at_clause_boundary(text: str, max_len: int) -> str:
    clean = re.sub(r"[\s,;]+$", "", str(text or "").strip())
    if len(clean) <= max_len:
        return clean
    clipped = clean[:max_len]
    for sep in (". ", ", ", "; ", " "):
        pos = clipped.rfind(sep)
        if pos >= int(max_len * 0.55):
            clipped = clipped[:pos]
            break
    return re.sub(r"[\s,;]+$", "", clipped)


def _sanitize_flux_prompt(raw_prompt: str, *, aspect_ratio: str, text_zone: str, poem_text: str) -> str:
    base = sanitize_prompt_fragment(raw_prompt, max_len=950)
    base = _strip_cliche_phrases(base, poem_text)
    if not base:
        base = (
            "Solitary sandstone arch small in the lower third under vast quiet indigo twilight sky, "
            "warm doorway amber rim light contrasting cool dusk mist, 50mm editorial lens, 35mm analog grain"
        )
    # Remove any trailing "no text..." variant before appending canonical clean tail
    base = re.sub(
        r",?\s*(?:strictly\s+)?(?:zero|no)\s+text[^.]*$",
        "",
        base,
        flags=re.IGNORECASE,
    )
    tail_parts = [PROMPT_SUFFIX_NO_TEXT]
    if aspect_ratio == "9:16" and "vertical" not in base.lower():
        tail_parts.insert(0, f"tall vertical framing with calm negative space inside {text_zone} safe band")
    tail = ", ".join(tail_parts)

    max_total = 850
    budget = max(80, max_total - len(tail) - 2)
    trimmed_body = _trim_at_clause_boundary(base, budget)
    combined = f"{trimmed_body}, {tail}" if trimmed_body else tail
    return combined[:max_total]


def _flatten_content_value(val: Any) -> Any:
    if isinstance(val, dict):
        return val
    if isinstance(val, list):
        parts: List[str] = []
        for item in val:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                itype = str(item.get("type") or "").lower()
                if itype in ("thinking", "reasoning"):
                    continue
                txt = item.get("text") if item.get("text") is not None else item.get("content")
                if isinstance(txt, str) and txt.strip():
                    parts.append(txt)
        return "\n".join(parts).strip()
    return val if val is not None else ""


def _extract_ai_text_candidates(payload: Any) -> List[Any]:
    """
    Collects candidate JSON/text payloads in priority order across BOTH
    OpenAI-style (`result.choices[0].message.content`, list parts, `.text`)
    and classic Workers AI envelopes (`result.response`), keeping
    `reasoning_content`/`reasoning` strictly as last-resort fallback.
    """
    if not isinstance(payload, dict):
        return []
    primary: List[Any] = []
    reasoning_fallback: List[Any] = []

    def _collect_from_container(box: Any) -> None:
        if not isinstance(box, dict):
            return
        choices = box.get("choices")
        if isinstance(choices, list) and choices:
            first_c = choices[0] if isinstance(choices[0], dict) else {}
            msg = first_c.get("message")
            if isinstance(msg, dict):
                if msg.get("content") is not None:
                    primary.append(_flatten_content_value(msg["content"]))
                for r_key in ("reasoning_content", "reasoning"):
                    if isinstance(msg.get(r_key), str) and msg[r_key].strip():
                        reasoning_fallback.append(msg[r_key])
            if isinstance(first_c.get("text"), str) and first_c["text"].strip():
                primary.append(first_c["text"])
        if box.get("response") is not None:
            primary.append(_flatten_content_value(box["response"]))
        if box.get("content") is not None:
            primary.append(_flatten_content_value(box["content"]))

    _collect_from_container(payload.get("result"))
    _collect_from_container(payload)
    return [c for c in (primary + reasoning_fallback) if c not in ("", None)]


def _extract_ai_text_response(payload: Any) -> Any:
    """Returns highest-priority extracted response candidate (backward-compatible helper)."""
    cands = _extract_ai_text_candidates(payload)
    return cands[0] if cands else ""


def _summarize_malformed_payload(payload: Any) -> str:
    if not isinstance(payload, dict):
        return f"non_dict={type(payload).__name__}"
    res = payload.get("result") if isinstance(payload.get("result"), dict) else {}
    choices = (res.get("choices") or payload.get("choices") or [])
    c0 = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], dict) else {}
    msg = c0.get("message") if isinstance(c0.get("message"), dict) else {}
    finish = c0.get("finish_reason") or "-"
    content = _flatten_content_value(msg.get("content") or res.get("response") or "")
    content_s = json.dumps(content, ensure_ascii=False) if isinstance(content, dict) else str(content or "")
    r_text = str(msg.get("reasoning_content") or msg.get("reasoning") or "")
    preview = _scrub_cf_text(content_s or r_text, max_len=90)
    return (
        f"keys={list(payload.keys())[:6]} res_keys={list(res.keys())[:6]} "
        f"msg_keys={list(msg.keys())[:6]} finish={finish} "
        f"content_len={len(content_s)} reasoning_len={len(r_text)} preview={preview!r}"
    )


def _build_director_request_body(
    candidate_model: str,
    messages: List[Dict[str, str]],
    *,
    minimal: bool = False,
) -> Dict[str, Any]:
    body: Dict[str, Any] = {
        "messages": messages,
        "max_tokens": 2048,
        "temperature": 0.35,
    }
    if minimal:
        return body
    body["response_format"] = {"type": "json_object"}
    low = candidate_model.lower()
    if any(tok in low for tok in ("gemma-4", "glm-4", "qwen3", "deepseek", "qwq")):
        body["chat_template_kwargs"] = {"enable_thinking": False}
    return body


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
    Stage 1 Master Cinematographer & Literary Director:
    Tries prioritized Cloudflare LLM chain (`gemma-4-26b-a4b-it` -> `llama-4-scout`
    -> `glm-4.7-flash`), handles both OpenAI and classic Workers AI JSON envelopes,
    and degrades cleanly with secret-free diagnostic codes.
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
            diagnostic_code="unconfigured",
            diagnostic_hint="Set 32-hex CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_AI_TOKEN in Vercel Production and Redeploy.",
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
            diagnostic_code=str(quota_snap["exhausted_reason"]),
            quota_snapshot=quota_snap,
        )

    verbatim_beats = split_verbatim_beats(poem_text, clean_slides)
    account_id = get_cloudflare_account_id()
    token = get_cloudflare_ai_token()
    model_chain = get_director_model_chain()

    system_prompt = (
        "You are an acclaimed South Asian Master Cinematographer & Literary Art Director crafting fine-art backdrops "
        "for Hindi, Urdu, Hinglish, and English poetry and spoken prose. Deeply interpret the verse subtext, core "
        "metaphor, sensory textures, spatial setting, cultural era, emotional arc, and reciter voice persona.\n"
        "Respond ONLY with a valid JSON object matching this schema:\n"
        "{\n"
        '  "creative_rationale": "<1-2 concise sentences explaining imagery metaphor, negative-space framing, and voice harmony>",\n'
        '  "visual_medium": "<e.g. 35mm Warm Editorial Photography / Mughal Wash Ink Study>",\n'
        '  "global_palette": {"bg_hex": "#RRGGBB", "accent_hex": "#RRGGBB"},\n'
        '  "recommended_frame": "mughal-filigree | minimal-hairline | art-deco-brass | ink-wash",\n'
        '  "template_search_query": "<4-6 crisp English keywords capturing the poem visual aesthetic>",\n'
        + (
            '  "continuity_bible": {"shared_world": "<consistent location/props>", "lighting_progression": "<dusk->amber->night>", "camera_progression": "<wide->close->detail>"},\n'
            if clean_slides > 1
            else ""
        )
        + '  "scenes": [\n'
        '    {"scene_index": 1, "flux_prompt": "<5-part visual prompt <= 650 chars: (1) negative-space poetic framing keeping the primary silhouette/subject small away from text_zone so vast uncluttered dusk sky/wall fills text_zone, (2) authentic South Asian cultural setting, (3) soft luminous rim light & warm doorway glow contrasting cool twilight blue, filmic tonal depth, (4) film grain/painterly texture, (5) quiet uncluttered negative space in text_zone; ZERO words/text>", "text_zone": "upper|center|lower", "suggested_tint": "<short mood>"}\n'
        "  ]\n"
        "}\n"
        "STRICT RULES:\n"
        "1. FORBID generic lazy rain-on-window, sunny meadow, cloudy sky, or neon cyberpunk clichés unless literally named in the verse.\n"
        "2. PREFER OFF-CENTER NEGATIVE-SPACE FRAMING: Keep silhouettes small in the lower third when text_zone='upper' (leaving clean calm sky/wall above), or place low tables/courtyard props away from text_zone='center'/'lower' so typography never collides with busy subjects.\n"
        "3. ZERO text, letters, calligraphy, signatures, or logos inside flux_prompt.\n"
        f"4. Aspect ratio is {clean_ratio}. You may choose 'upper', 'center', or 'lower' for text_zone; "
        + ("on 9:16 Stories/Reels keep negative space inside the middle-upper/middle-lower safe band away from the extreme top/bottom edges.\n" if clean_ratio == "9:16" else "match negative-space placement intentionally to composition.\n")
        + f"5. Return exactly {clean_slides} scene(s). "
        + ("Keep a consistent text_zone across all linked carousel slides so input_image_0 continuity evolves lighting cleanly without layout jumps.\n" if clean_slides > 1 else "")
        + "6. Output raw valid JSON ONLY."
    )

    user_prompt = (
        f"Format: {clean_mode} | Language: {sanitize_prompt_fragment(language, max_len=24)}\n"
        f"Voice Persona: {sanitize_prompt_fragment(voice_name, max_len=64)} "
        f"(Tone: {sanitize_prompt_fragment(voice_tone, max_len=64)}, Gender: {sanitize_prompt_fragment(voice_gender, max_len=24)})\n"
        f"Aspect Ratio: {clean_ratio} | Target Slides: {clean_slides}\n"
        f"Author Visual Nudge: {clean_hint or 'None'}\n\n"
        "Original Piece:\n"
        f"{unicodedata.normalize('NFC', str(poem_text or '')).strip()[:2000]}"
    )

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    parsed: Optional[Dict[str, Any]] = None
    used_director_model = model_chain[0]
    last_diag_code = "upstream_error"
    last_diag_hint = "Cloudflare Workers AI Director could not respond; switched to $0 fallback."

    async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=5.0), follow_redirects=False) as client:
        for candidate_model in model_chain:
            url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{candidate_model}"
            retried_3040 = False
            retried_minimal_400 = False
            model_parsed: Optional[Dict[str, Any]] = None
            stop_all = False
            try_next_model = False

            while True:
                req_body = _build_director_request_body(
                    candidate_model,
                    messages,
                    minimal=retried_minimal_400,
                )
                try:
                    resp = await client.post(url, headers=headers, json=req_body)
                except Exception as exc:
                    last_diag_code, last_diag_hint, _, eligible = classify_cloudflare_error(exc=exc)
                    _log.warning("[CF-VISUALS] Director %s exception (%s)", candidate_model, last_diag_code)
                    try_next_model = eligible
                    break

                if resp.status_code < 400:
                    try:
                        payload = resp.json()
                    except Exception:
                        payload = {}
                    for cand in _extract_ai_text_candidates(payload):
                        model_parsed = _extract_json_object(cand)
                        if model_parsed:
                            break
                    if model_parsed:
                        used_director_model = candidate_model
                        parsed = model_parsed
                        break
                    _log.warning(
                        "[CF-VISUALS] Director %s malformed output | %s",
                        candidate_model,
                        _summarize_malformed_payload(payload),
                    )
                    last_diag_code = "invalid_json_output"
                    last_diag_hint = "Art Director models returned unreadable JSON; switched smoothly to $0 Photo & Canva/Adobe Express tools."
                    try_next_model = True
                    break

                diag_code, diag_hint, cf_code, eligible = classify_cloudflare_error(resp.status_code, resp)
                last_diag_code = diag_code
                last_diag_hint = diag_hint
                _log.warning("[CF-VISUALS] Director %s -> %s", candidate_model, diag_code)

                # If model rejected optional `response_format`/`chat_template_kwargs` with HTTP 400, retry once with bare OpenAI body
                if resp.status_code == 400 and not retried_minimal_400:
                    retried_minimal_400 = True
                    continue

                if resp.status_code == 429 and cf_code == 3040 and not retried_3040:
                    retried_3040 = True
                    await asyncio.sleep(0.5)
                    continue

                if eligible:
                    try_next_model = True
                else:
                    stop_all = True
                break

            if parsed is not None or stop_all or not try_next_model:
                break

    if not parsed:
        return build_fallback_payload(
            poem_text=poem_text,
            slide_count=clean_slides,
            aspect_ratio=clean_ratio,
            mode=clean_mode,
            mood_hint=clean_hint,
            reason=last_diag_code,
            diagnostic_code=last_diag_code,
            diagnostic_hint=last_diag_hint,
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

    rationale = sanitize_prompt_fragment(
        parsed.get("creative_rationale") or parsed.get("director_rationale"),
        max_len=360,
    ) or "Bespoke warm literary backdrop harmonizing with your reciter cadence and imagery."
    visual_medium = sanitize_prompt_fragment(parsed.get("visual_medium"), max_len=90) or "35mm Warm Literary Still"
    palette = _sanitize_palette(parsed.get("global_palette") or parsed.get("dominant_palette"))
    continuity = parsed.get("continuity_bible") if isinstance(parsed.get("continuity_bible"), dict) else {}

    scenes: List[Dict[str, Any]] = []
    carousel_shared_zone: Optional[str] = None
    for idx, verbatim_line in enumerate(verbatim_beats):
        src = raw_scenes[idx] if idx < len(raw_scenes) and isinstance(raw_scenes[idx], dict) else {}
        zone = str(src.get("text_zone") or "upper").strip().lower()
        if zone not in ALLOWED_TEXT_ZONES:
            zone = "upper" if clean_ratio == "9:16" else "lower"
        if clean_slides > 1:
            if carousel_shared_zone is None:
                carousel_shared_zone = zone
            else:
                zone = carousel_shared_zone
        scenes.append(
            {
                "scene_index": idx + 1,
                "poem_line": verbatim_line,
                "flux_prompt": _sanitize_flux_prompt(
                    str(src.get("flux_prompt") or ""),
                    aspect_ratio=clean_ratio,
                    text_zone=zone,
                    poem_text=poem_text,
                ),
                "text_zone": zone,
                "suggested_tint": sanitize_prompt_fragment(src.get("suggested_tint"), max_len=60) or "warm-amber",
                "art_rationale": rationale[:280],
            }
        )

    return {
        "success": True,
        "fallback_mode": False,
        "fallback_provider": None,
        "fallback_reason": None,
        "diagnostic_code": "ok",
        "diagnostic_hint": "",
        "director_model": used_director_model,
        "visual_medium": visual_medium,
        "creative_rationale": rationale,
        "director_rationale": rationale,
        "continuity_bible": continuity,
        "global_palette": palette,
        "dominant_palette": palette,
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


def decode_reference_image_bytes(data_url: Optional[str]) -> Optional[Tuple[bytes, str, str]]:
    """
    Validates & decodes optional `data:image/*;base64,...` reference art (`<= 4 MB`)
    used as `input_image_0` when painting Slides 2–3 on FLUX.2 Klein 4B.
    """
    raw = str(data_url or "").strip()
    if not raw:
        return None
    m = DATA_IMAGE_RE.match(raw)
    if not m:
        return None
    mime = m.group(1).lower()
    if mime == "image/jpg":
        mime = "image/jpeg"
    ext = "png" if mime == "image/png" else ("webp" if mime == "image/webp" else "jpg")
    try:
        decoded = base64.b64decode(m.group(2), validate=True)
    except Exception:
        return None
    if not (256 <= len(decoded) <= MAX_REF_IMAGE_BYTES):
        return None
    return decoded, mime, f"ref_slide_1.{ext}"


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
    reference_image_data_url: str = "",
) -> Dict[str, Any]:
    """
    Stage 2 Scene Painter:
      - Primary `@cf/black-forest-labs/flux-2-klein-4b`: strictly `multipart/form-data`
        with `prompt`, `width`, `height`, and optional `input_image_0` (NO `steps`, NO gateway header).
      - Fallback `@cf/black-forest-labs/flux-1-schnell`: strictly `application/json`
        with ONLY `{ "prompt": ..., "steps": 4 }` (strictly omitting `width`/`height`/`seed`).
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
            diagnostic_code="unconfigured",
            diagnostic_hint="Set 32-hex CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_AI_TOKEN in Vercel Production and Redeploy.",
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
            reason=str(cap_reason or "daily_quota_exhausted_3036"),
            diagnostic_code=str(cap_reason or "daily_quota_exhausted_3036"),
            quota_snapshot=quota_snap,
        )

    account_id = get_cloudflare_account_id()
    token = get_cloudflare_ai_token()
    model_chain = get_image_model_chain()
    safe_prompt = _sanitize_flux_prompt(
        flux_prompt,
        aspect_ratio=clean_ratio,
        text_zone="center" if clean_ratio == "9:16" else "lower",
        poem_text=poem_text,
    )
    ref_img = decode_reference_image_bytes(reference_image_data_url)

    img_res: Optional[Tuple[bytes, str]] = None
    used_image_model = model_chain[0]
    used_w, used_h = width, height
    last_diag_code = "upstream_error"
    last_diag_hint = "Cloudflare scene renderer unavailable; switched cleanly to $0 fallback."

    async with httpx.AsyncClient(timeout=38.0, follow_redirects=False) as client:
        for candidate_model in model_chain:
            url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{candidate_model}"
            retried_3040 = False
            stop_all = False
            is_klein = "flux-2-klein" in candidate_model

            while True:
                try:
                    if is_klein:
                        # Klein 4B strictly uses multipart/form-data (`files=...`, no JSON Content-Type, no steps)
                        multipart_fields: List[Tuple[str, Tuple[Optional[str], Any, Optional[str]]]] = [
                            ("prompt", (None, safe_prompt, None)),
                            ("width", (None, str(width), None)),
                            ("height", (None, str(height), None)),
                        ]
                        if ref_img is not None:
                            ref_bytes, ref_mime, ref_fname = ref_img
                            multipart_fields.append(("input_image_0", (ref_fname, ref_bytes, ref_mime)))
                        resp = await client.post(
                            url,
                            headers={"Authorization": f"Bearer {token}"},
                            files=multipart_fields,
                        )
                    else:
                        # flux-1-schnell strictly uses application/json with ONLY `prompt` + `steps`
                        resp = await client.post(
                            url,
                            headers={
                                "Authorization": f"Bearer {token}",
                                "Content-Type": "application/json",
                            },
                            json={
                                "prompt": safe_prompt,
                                "steps": 4,
                            },
                        )
                except Exception as exc:
                    last_diag_code, last_diag_hint, _, eligible = classify_cloudflare_error(exc=exc)
                    _log.warning("[CF-VISUALS] Render %s exception (%s)", candidate_model, last_diag_code)
                    if not eligible:
                        stop_all = True
                    break

                if resp.status_code < 400:
                    decoded = _decode_flux_image_response(resp)
                    if decoded:
                        img_res = decoded
                        used_image_model = candidate_model
                        used_w, used_h = (width, height) if is_klein else (1024, 1024)
                        break
                    last_diag_code = "invalid_image_payload"
                    last_diag_hint = f"{candidate_model} returned an unreadable image payload."
                    break

                diag_code, diag_hint, cf_code, eligible = classify_cloudflare_error(resp.status_code, resp)
                last_diag_code = diag_code
                last_diag_hint = diag_hint
                _log.warning("[CF-VISUALS] Render %s -> %s", candidate_model, diag_code)

                if resp.status_code == 429 and cf_code == 3040 and not retried_3040:
                    retried_3040 = True
                    await asyncio.sleep(0.5)
                    continue

                if not eligible:
                    stop_all = True
                break

            if img_res is not None or stop_all:
                break

    if not img_res:
        refund_visuals_scene(client_ip)
        return build_fallback_payload(
            poem_text=poem_text,
            slide_count=1,
            aspect_ratio=clean_ratio,
            mode=clean_mode,
            mood_hint=clean_hint,
            reason=last_diag_code,
            diagnostic_code=last_diag_code,
            diagnostic_hint=last_diag_hint,
            quota_snapshot=peek_visuals_quota(client_ip, is_authenticated),
        )

    raw_bytes, mime = img_res
    data_uri = f"data:{mime};base64,{base64.b64encode(raw_bytes).decode('ascii')}"
    return {
        "success": True,
        "fallback_mode": False,
        "diagnostic_code": "ok",
        "diagnostic_hint": "",
        "model": used_image_model,
        "scene_index": max(1, min(3, int(scene_index or 1))),
        "aspect_ratio": clean_ratio,
        "width": used_w,
        "height": used_h,
        "mime": mime,
        "image_data_url": data_uri,
        "quota": quota_snap,
    }


def get_visuals_health_status(client_ip: str = "health", is_authenticated: bool = False) -> Dict[str, Any]:
    """Returns secret-free Cloudflare Workers AI configuration + daily scene pool counts."""
    snap = peek_visuals_quota(client_ip, is_authenticated)
    acct_ok = bool(get_cloudflare_account_id())
    tok_ok = bool(get_cloudflare_ai_token())
    return {
        "success": True,
        "account_id_valid": acct_ok,
        "ai_token_set": tok_ok,
        "configured": bool(acct_ok and tok_ok),
        "director_model": get_director_model_id(),
        "director_fallback_chain": get_director_model_chain(),
        "image_model": get_image_model_id(),
        "image_fallback_model": FALLBACK_IMAGE_MODEL,
        "daily_scenes_used": snap["global_used"],
        "daily_scene_cap": snap["global_cap"],
        "daily_scenes_remaining": snap["global_remaining"],
        "utc_date": snap["utc_date"],
    }


async def probe_director_live() -> Dict[str, Any]:
    """
    Runs a tiny 16-token Gemma 4 check to verify live Cloudflare Workers AI
    authentication, terms acceptance, and permissions with zero secret exposure.
    """
    account_id = get_cloudflare_account_id()
    token = get_cloudflare_ai_token()
    director_model = get_director_model_id()
    if not account_id or not token:
        return {
            "probe_ok": False,
            "status_code": 0,
            "diagnostic_code": "unconfigured",
            "diagnostic_hint": "Set 32-hex CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_AI_TOKEN in Vercel Production and Redeploy.",
            "director_model": director_model,
        }

    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{director_model}"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    body: Dict[str, Any] = {
        "messages": [{"role": "user", "content": "Reply with OK"}],
        "max_tokens": 24,
        "temperature": 0.0,
    }
    if "gemma-4" in director_model.lower() or "glm-4" in director_model.lower():
        body["chat_template_kwargs"] = {"enable_thinking": False}
    try:
        async with httpx.AsyncClient(timeout=12.0, follow_redirects=False) as client:
            resp = await client.post(url, headers=headers, json=body)
            if resp.status_code == 400 and "chat_template_kwargs" in body:
                body.pop("chat_template_kwargs", None)
                resp = await client.post(url, headers=headers, json=body)
    except Exception as exc:
        code, hint, _, _ = classify_cloudflare_error(exc=exc)
        return {
            "probe_ok": False,
            "status_code": 0,
            "diagnostic_code": code,
            "diagnostic_hint": hint,
            "director_model": director_model,
        }

    if resp.status_code < 400:
        return {
            "probe_ok": True,
            "status_code": resp.status_code,
            "diagnostic_code": "ok",
            "diagnostic_hint": f"Cloudflare Workers AI live check succeeded on {director_model}.",
            "director_model": director_model,
        }

    code, hint, _, _ = classify_cloudflare_error(resp.status_code, resp)
    return {
        "probe_ok": False,
        "status_code": resp.status_code,
        "diagnostic_code": code,
        "diagnostic_hint": hint,
        "director_model": director_model,
    }
