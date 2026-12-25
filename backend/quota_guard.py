"""
Mehfil Voice Studio - Cloud TTS Monthly Quota & Hard Billing Guard
===================================================================
Tracks monthly character usage (`YYYY-MM`) persistently across Supabase and
Cloudflare R2 (with local fallback only when writable) — NEVER relying solely
on Vercel's ephemeral filesystem.

Safety guarantees:
  - Charge-on-200-Only: `can_spend` verifies capacity BEFORE making a request;
    `record_usage` increments strictly AFTER HTTP 200 + valid non-empty audio.
  - Hard monthly caps (`GOOGLE_MONTHLY_CHAR_CAP`, `AZURE_MONTHLY_CHAR_CAP`,
    `CARTESIA_MONTHLY_CHAR_CAP`) halt provider calls and trigger failover.
  - Zero crashes when remote quota stores are unreachable.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from backend.config import DATA_DIR, IS_READONLY_FS
from backend.services.security_logger import redact_sensitive_text

_log = logging.getLogger("mehfil.quota_guard")

PROVIDERS = ("google", "azure", "cartesia")
CHIRP3_HD_FREE_SOFT_CAP = 950_000
AZURE_F0_FREE_SOFT_CAP = 475_000
CARTESIA_FREE_SOFT_CAP = 18_500
DEFAULT_CAPS: Dict[str, int] = {
    "google": CHIRP3_HD_FREE_SOFT_CAP,
    "azure": AZURE_F0_FREE_SOFT_CAP,
    "cartesia": CARTESIA_FREE_SOFT_CAP,
}

_CAP_ENV_NAMES: Dict[str, str] = {
    "google": "GOOGLE_MONTHLY_CHAR_CAP",
    "azure": "AZURE_MONTHLY_CHAR_CAP",
    "cartesia": "CARTESIA_MONTHLY_CHAR_CAP",
}

_QUOTA_LOCK = threading.RLock()
_MEMORY_MONTH_DOCS: Dict[str, Dict[str, Any]] = {}


def current_month_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def get_provider_cap(provider: str, *, force_refresh: bool = False) -> int:
    p = str(provider or "").strip().lower()
    default = DEFAULT_CAPS.get(p, 0)
    if p not in PROVIDERS:
        return default
    from backend.services.owner_settings_vault import get_runtime_tts_config

    cfg = get_runtime_tts_config(force_refresh=force_refresh)
    cap_map = {
        "google": cfg.get("google_monthly_char_cap"),
        "azure": cfg.get("azure_monthly_char_cap"),
        "cartesia": cfg.get("cartesia_monthly_char_cap"),
    }
    try:
        val = cap_map.get(p)
        return max(0, int(val)) if val is not None else default
    except Exception:
        return default


def is_provider_configured(provider: str, *, force_refresh: bool = False) -> bool:
    p = str(provider or "").strip().lower()
    if p not in PROVIDERS:
        return False
    from backend.services.owner_settings_vault import get_runtime_tts_config

    cfg = get_runtime_tts_config(force_refresh=force_refresh)
    if p == "google":
        return bool(str(cfg.get("google_api_key") or "").strip())
    if p == "azure":
        key = str(cfg.get("azure_speech_key") or "").strip()
        region = str(cfg.get("azure_speech_region") or "centralindia").strip()
        return bool(key and region)
    if p == "cartesia":
        return bool(str(cfg.get("cartesia_api_key") or "").strip())
    return False


def _quota_local_path(month_key: str) -> Path:
    return DATA_DIR / f"tts_quota_{month_key}.json"


def _quota_r2_key(month_key: str) -> str:
    return f"studio/quota/{month_key}.json"


def _quota_sb_id(month_key: str) -> str:
    return f"tts_quota_{month_key}"


def _normalize_month_doc(month_key: str, raw: Any) -> Dict[str, Any]:
    doc: Dict[str, Any] = {
        "month": month_key,
        "google": 0,
        "azure": 0,
        "cartesia": 0,
        "updated_at": 0,
    }
    if not isinstance(raw, dict):
        return doc
    for p in PROVIDERS:
        try:
            doc[p] = max(0, int(raw.get(p) or 0))
        except Exception:
            doc[p] = 0
    try:
        doc["updated_at"] = max(0, int(raw.get("updated_at") or 0))
    except Exception:
        doc["updated_at"] = 0
    return doc


def _merge_month_docs(month_key: str, *docs: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    merged = _normalize_month_doc(month_key, None)
    for raw in docs:
        if not isinstance(raw, dict):
            continue
        cur = _normalize_month_doc(month_key, raw)
        # Never under-count usage across distributed Vercel lambdas: take max per provider
        for p in PROVIDERS:
            merged[p] = max(merged[p], cur[p])
        merged["updated_at"] = max(merged["updated_at"], cur["updated_at"])
    return merged


def _load_month_usage(month_key: Optional[str] = None, *, refresh_remote: bool = True) -> Dict[str, Any]:
    mk = month_key or current_month_key()
    with _QUOTA_LOCK:
        mem_doc = _MEMORY_MONTH_DOCS.get(mk)
        if not refresh_remote and mem_doc is not None:
            return dict(mem_doc)

        local_doc: Optional[Dict[str, Any]] = None
        sb_doc: Optional[Dict[str, Any]] = None
        r2_doc: Optional[Dict[str, Any]] = None

        lp = _quota_local_path(mk)
        if lp.is_file():
            try:
                local_doc = json.loads(lp.read_text(encoding="utf-8"))
            except Exception:
                local_doc = None

        if refresh_remote:
            try:
                from backend.services.supabase_service import is_supabase_configured, list_saved_scripts
                if is_supabase_configured():
                    rows = list_saved_scripts("studio_owner", bucket="__tts_monthly_quota__", limit=3)
                    sid = _quota_sb_id(mk)
                    for row in rows:
                        if str(row.get("id") or "") == sid and row.get("script_text"):
                            sb_doc = json.loads(str(row["script_text"]))
                            break
            except Exception as exc:
                _log.debug("Supabase quota read skipped: %s", redact_sensitive_text(exc))

            try:
                from backend.services.r2_storage import download_media_bytes_by_key, is_r2_configured
                if is_r2_configured():
                    raw_r2 = download_media_bytes_by_key(_quota_r2_key(mk), timeout=(1.5, 3.0))
                    if raw_r2:
                        r2_doc = json.loads(raw_r2.decode("utf-8"))
            except FileNotFoundError:
                r2_doc = None
            except Exception as exc:
                _log.debug("R2 quota read skipped: %s", redact_sensitive_text(exc))

        merged = _merge_month_docs(mk, mem_doc, local_doc, sb_doc, r2_doc)
        _MEMORY_MONTH_DOCS[mk] = merged
        return dict(merged)


def _persist_month_usage(mk: str, doc: Dict[str, Any]) -> None:
    serialized = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
    if not IS_READONLY_FS:
        try:
            from backend.universal_phonetics import _atomic_write_json
            _atomic_write_json(_quota_local_path(mk), doc)
        except Exception as exc:
            _log.debug("Local quota write note: %s", redact_sensitive_text(exc))

    try:
        from backend.services.supabase_service import is_supabase_configured, save_script_record
        if is_supabase_configured():
            save_script_record(
                user_id="studio_owner",
                title="__tts_monthly_quota__",
                script_text=serialized,
                bucket="__tts_monthly_quota__",
                script_id=_quota_sb_id(mk),
            )
    except Exception as exc:
        _log.debug("Supabase quota write fallback: %s", redact_sensitive_text(exc))

    try:
        from backend.services.r2_storage import is_r2_configured, upload_media_bytes
        if is_r2_configured():
            upload_media_bytes(
                serialized.encode("utf-8"),
                key=_quota_r2_key(mk),
                content_type="application/json",
                timeout=(1.5, 4.0),
            )
    except Exception as exc:
        _log.debug("R2 quota write fallback: %s", redact_sensitive_text(exc))


def can_spend(provider: str, chars: int, *, month: Optional[str] = None) -> bool:
    """
    Checks both provider configuration and hard monthly cap BEFORE calling an upstream TTS API.
    """
    p = str(provider or "").strip().lower()
    if p not in PROVIDERS:
        return False
    if not is_provider_configured(p):
        return False
    n_chars = max(0, int(chars or 0))
    cap = get_provider_cap(p)
    if cap <= 0:
        return False
    mk = month or current_month_key()
    doc = _load_month_usage(mk)
    used = int(doc.get(p) or 0)
    return (used + n_chars) <= cap


def record_usage(provider: str, chars: int, *, month: Optional[str] = None) -> int:
    """
    Increments monthly usage ONLY after a verified HTTP 200 valid audio response.
    Returns updated monthly character count for `provider`.
    """
    p = str(provider or "").strip().lower()
    n_chars = max(0, int(chars or 0))
    if p not in PROVIDERS or n_chars <= 0:
        return 0
    mk = month or current_month_key()
    with _QUOTA_LOCK:
        doc = _load_month_usage(mk, refresh_remote=True)
        doc[p] = int(doc.get(p) or 0) + n_chars
        doc["updated_at"] = int(time.time())
        _MEMORY_MONTH_DOCS[mk] = dict(doc)
        _persist_month_usage(mk, doc)
        return int(doc[p])


def get_quota_status(
    *,
    month: Optional[str] = None,
    refresh_remote: bool = True,
    force_refresh_config: bool = False,
) -> Dict[str, Any]:
    mk = month or current_month_key()
    doc = _load_month_usage(mk, refresh_remote=refresh_remote)
    if force_refresh_config:
        from backend.services.owner_settings_vault import get_runtime_tts_config
        get_runtime_tts_config(force_refresh=True)
    providers_out: Dict[str, Dict[str, Any]] = {}
    for p in PROVIDERS:
        used = int(doc.get(p) or 0)
        cap = get_provider_cap(p, force_refresh=False)
        providers_out[p] = {
            "configured": is_provider_configured(p, force_refresh=False),
            "used": used,
            "cap": cap,
            "remaining": max(0, cap - used),
        }
    return {
        "month": mk,
        "providers": providers_out,
    }


def get_quota_snapshot_compact(
    *,
    month: Optional[str] = None,
    refresh_remote: bool = False,
) -> Dict[str, int]:
    """Returns compact Owner-only monthly quota counters & free-tier soft caps (never decrypts Vault)."""
    from backend.services.owner_settings_vault import get_non_secret_quota_caps

    mk = month or current_month_key()
    doc = _load_month_usage(mk, refresh_remote=refresh_remote)
    caps = get_non_secret_quota_caps()
    return {
        "chirp_used": int(doc.get("google") or 0),
        "chirp_cap": int(caps.get("google", CHIRP3_HD_FREE_SOFT_CAP)),
        "azure_used": int(doc.get("azure") or 0),
        "azure_cap": int(caps.get("azure", AZURE_F0_FREE_SOFT_CAP)),
        "cartesia_used": int(doc.get("cartesia") or 0),
        "cartesia_cap": int(caps.get("cartesia", CARTESIA_FREE_SOFT_CAP)),
    }


def reset_memory_quota_cache() -> None:
    with _QUOTA_LOCK:
        _MEMORY_MONTH_DOCS.clear()
