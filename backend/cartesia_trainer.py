"""
Mehfil Voice Studio - Owner-Only Cartesia Sonic 3.6 Word Pronunciation Reference
=================================================================================
Strictly limited to short owner trainer tests (`<= 60` chars) and monthly
budget-guarded via `backend/quota_guard.py`. NEVER called for full poem narration.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Any, Dict, Optional

import httpx

from backend.pronunciation_store import normalize_store_locale
from backend.quota_guard import can_spend, get_quota_status, record_usage
from backend.services.security_logger import redact_sensitive_text

CARTESIA_TRAINER_MAX_CHARS = 60
CARTESIA_TTS_URL = "https://api.cartesia.ai/tts/bytes"
CARTESIA_API_VERSION = "2026-08-14"
CARTESIA_MODEL_ID = "sonic-3.6"
# Safe documented fallback Cartesia voice UUID when CARTESIA_DEFAULT_VOICE_ID is unset
CARTESIA_FALLBACK_VOICE_ID = "a0e99841-438c-4a64-b679-ae501e7d6091"

_CARTESIA_TIMEOUT = httpx.Timeout(connect=3.0, read=7.0, write=5.0, pool=3.0)


def get_cartesia_api_key(*, force_refresh: bool = False) -> str:
    from backend.services.owner_settings_vault import get_runtime_tts_config

    return str(get_runtime_tts_config(force_refresh=force_refresh).get("cartesia_api_key") or "").strip()


def resolve_cartesia_voice_id(voice_id: Optional[str] = None) -> str:
    explicit = str(voice_id or "").strip()
    if explicit:
        return explicit
    from backend.services.owner_settings_vault import get_runtime_tts_config

    return str(get_runtime_tts_config().get("cartesia_default_voice_id") or "").strip() or CARTESIA_FALLBACK_VOICE_ID


async def synthesize_cartesia_trainer_word(
    text: str,
    *,
    locale: str = "hi-IN",
    voice_id: Optional[str] = None,
    api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Synthesizes a single word or 3-5 word phrase (`<= 60` chars) with Cartesia
    Sonic 3.6 strictly as an owner pronunciation reference.
    Requires explicit `api_key` resolved by `credential_resolver.py` (never reads
    env/Owner Vault fallback inside the low-level synthesizer).
    """
    from backend.services.credential_resolver import scrub_secrets

    clean_text = unicodedata.normalize("NFC", re.sub(r"\s+", " ", str(text or "")).strip())
    if not clean_text:
        raise ValueError("Enter a word or short phrase (1-60 characters) first.")
    if len(clean_text) > CARTESIA_TRAINER_MAX_CHARS:
        raise ValueError(
            f"Cartesia Word Trainer strictly accepts <= {CARTESIA_TRAINER_MAX_CHARS} characters "
            f"(received {len(clean_text)})."
        )

    clean_api_key = str(api_key or "").strip()
    if not clean_api_key:
        raise ValueError("CARTESIA_API_KEY is not configured or missing for this request.")

    norm_locale = normalize_store_locale(locale)
    chosen_voice = str(voice_id or "").strip() or CARTESIA_FALLBACK_VOICE_ID
    ref_digest = hashlib.sha256(f"{norm_locale}|{chosen_voice}|{clean_text}".encode("utf-8")).hexdigest()
    r2_ref_key = f"dict/cartesia_ref/{ref_digest}.mp3"

    # Zero-credit R2 reference cache lookup BEFORE spending Cartesia quota
    try:
        from backend.services.r2_audio_cache import r2_cache_get_bytes
        cached_bytes = r2_cache_get_bytes(r2_ref_key)
        if cached_bytes and len(cached_bytes) >= 64:
            cur_used = int(get_quota_status(refresh_remote=False)["providers"]["cartesia"]["used"])
            return {
                "audio_bytes": bytes(cached_bytes),
                "content_type": "audio/mpeg",
                "locale": norm_locale,
                "voice_id": chosen_voice,
                "chars_charged": 0,
                "monthly_used": cur_used,
                "cache_hit": True,
            }
    except Exception:
        pass

    char_cost = len(clean_text)
    if not can_spend("cartesia", char_cost):
        raise ValueError("Monthly Cartesia trainer character cap reached.")

    # IMPORTANT: Send ONLY `locale` (NEVER both `locale` and `language` -> HTTP 400 on Cartesia).
    payload: Dict[str, Any] = {
        "model_id": CARTESIA_MODEL_ID,
        "transcript": clean_text,
        "voice": {"mode": "id", "id": chosen_voice},
        "locale": norm_locale,
        "output_format": {
            "container": "mp3",
            "sample_rate": 44100,
            "bit_rate": 128000,
        },
    }
    headers = {
        "X-API-Key": clean_api_key,
        "Cartesia-Version": CARTESIA_API_VERSION,
        "Content-Type": "application/json",
    }

    try:
        async with httpx.AsyncClient(timeout=_CARTESIA_TIMEOUT) as client:
            resp = await client.post(CARTESIA_TTS_URL, headers=headers, json=payload)
    except (httpx.TimeoutException, httpx.ConnectError) as exc:
        raise RuntimeError(f"Cartesia network timeout/connection error: {scrub_secrets(exc, [clean_api_key])}")
    except Exception as exc:
        raise RuntimeError(f"Cartesia request error: {scrub_secrets(exc, [clean_api_key])}")

    if resp.status_code != 200 or not resp.content or len(resp.content) < 64:
        err_snip = scrub_secrets((resp.text or "")[:200], [clean_api_key])
        raise RuntimeError(f"Cartesia HTTP {resp.status_code}: {err_snip or 'empty audio response'}")

    updated_used = record_usage("cartesia", char_cost)
    audio_bytes = bytes(resp.content)
    try:
        from backend.services.r2_audio_cache import r2_cache_put_bytes
        r2_cache_put_bytes(r2_ref_key, audio_bytes, content_type="audio/mpeg")
    except Exception:
        pass
    return {
        "audio_bytes": audio_bytes,
        "content_type": "audio/mpeg",
        "locale": norm_locale,
        "voice_id": chosen_voice,
        "chars_charged": char_cost,
        "monthly_used": updated_used,
        "cache_hit": False,
    }
