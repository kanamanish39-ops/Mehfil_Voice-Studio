"""
Mehfil Voice Studio - Encrypted Owner Runtime API Keys & Monthly Quota Vault
==============================================================================
Stores owner-managed cloud TTS secrets (Google Cloud TTS, Azure AI Speech,
Cartesia) encrypted at rest with Fernet / MultiFernet (`SETTINGS_ENCRYPTION_KEY`)
inside RLS-locked Supabase Postgres (`owner_runtime_settings`, zero anon/user
policies) mirrored atomically to private R2 (`private/owner/runtime_settings.enc.json`).

Security guarantees:
  - Plaintext secrets are NEVER returned to the browser, NEVER stored in Git,
    and NEVER placed under public `media.` or `users/` R2 prefixes.
  - Supports zero-downtime key rotation via comma-separated `SETTINGS_ENCRYPTION_KEY`
    (first key encrypts; all keys decrypt via `MultiFernet`).
  - Weak `< 32`-char keys or missing `SETTINGS_ENCRYPTION_KEY` disable secret saves
    (`encryption_ready=False`, HTTP 503 on secret save) while continuing Vercel env fallback.
  - Short `5s` in-memory cache TTL on remote reads + `force_refresh=True` + immediate
    invalidation on `PUT` ensure instant Save -> Test freshness across serverless instances.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx
import requests
from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from backend.config import DATA_DIR, IS_READONLY_FS
from backend.services.security_logger import redact_sensitive_text

_log = logging.getLogger("mehfil.owner_settings_vault")

OWNER_SETTINGS_ROW_ID = "default"
OWNER_SETTINGS_R2_KEY = "private/owner/runtime_settings.enc.json"
_LOCAL_VAULT_PATH = DATA_DIR / "owner_runtime_settings.enc.json"

_REMOTE_CACHE_TTL_SEC = 5.0
MAX_QUOTA_CAP = 50_000_000

DEFAULT_AZURE_REGION = "centralindia"
DEFAULT_CAPS: Dict[str, int] = {
    "google": 950_000,
    "azure": 475_000,
    "cartesia": 18_500,
}

OWNER_RUNTIME_SETTINGS_SQL = """
CREATE TABLE IF NOT EXISTS public.owner_runtime_settings (
  id text PRIMARY KEY,
  version integer NOT NULL DEFAULT 1,
  ciphertext text NOT NULL DEFAULT '',
  azure_speech_region text NOT NULL DEFAULT 'centralindia',
  cartesia_default_voice_id text NOT NULL DEFAULT '',
  google_monthly_char_cap integer,
  azure_monthly_char_cap integer,
  cartesia_monthly_char_cap integer,
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by_ig text NOT NULL DEFAULT ''
);

ALTER TABLE public.owner_runtime_settings ENABLE ROW LEVEL SECURITY;
""".strip()

_REGION_RE = re.compile(r"^[a-zA-Z0-9_-]{2,40}$")
_PROBE_TIMEOUT = httpx.Timeout(connect=3.0, read=6.0, write=4.0, pool=3.0)

_VAULT_LOCK = threading.RLock()
_CACHED_REMOTE_SNAPSHOT: Optional[Dict[str, Any]] = None
_CACHED_REMOTE_BACKEND: str = "env-only"
_CACHED_REMOTE_AT_MONO: float = 0.0
_CACHED_SECRETS_FOR_REDACT: Tuple[str, ...] = ()


class SettingsValidationError(ValueError):
    """Raised when owner settings input fails validation (maps to HTTP 400)."""


class SettingsEncryptionRequiredError(RuntimeError):
    """Raised when saving/mutating encrypted secrets without strong SETTINGS_ENCRYPTION_KEY (HTTP 503)."""


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_single_fernet_key(raw_key: str) -> Fernet:
    clean = str(raw_key or "").strip()
    if len(clean) < 32:
        raise ValueError("Encryption key must be a 44-char Fernet key or >= 32-char passphrase.")
    # Accept standard 44-char URL-safe base64 Fernet keys directly
    if len(clean) == 44:
        try:
            decoded = base64.urlsafe_b64decode(clean.encode("ascii"))
            if len(decoded) == 32:
                return Fernet(clean.encode("ascii"))
        except (ValueError, binascii.Error, UnicodeEncodeError):
            pass
    derived = base64.urlsafe_b64encode(hashlib.sha256(clean.encode("utf-8")).digest())
    return Fernet(derived)


def build_multifernet_from_env() -> Tuple[Optional[MultiFernet], bool, str]:
    """
    Parses comma-separated `SETTINGS_ENCRYPTION_KEY` into `MultiFernet`.
    First key encrypts; all keys decrypt cleanly for zero-downtime key rotation.
    """
    raw = _env("SETTINGS_ENCRYPTION_KEY")
    if not raw:
        return None, False, "SETTINGS_ENCRYPTION_KEY is not configured."
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if not parts:
        return None, False, "SETTINGS_ENCRYPTION_KEY is empty."
    fernets: List[Fernet] = []
    for part in parts:
        try:
            fernets.append(_parse_single_fernet_key(part))
        except ValueError as ve:
            return None, False, str(ve)
    return MultiFernet(fernets), True, ""


def is_encryption_ready() -> Tuple[bool, str]:
    _, ready, err = build_multifernet_from_env()
    return ready, err


def encrypt_secrets_payload(secrets_dict: Dict[str, str]) -> str:
    mf, ready, err = build_multifernet_from_env()
    if not ready or mf is None:
        raise SettingsEncryptionRequiredError(
            "Set a strong SETTINGS_ENCRYPTION_KEY in Vercel Production to save encrypted API keys"
            + (f" ({err})" if err else "")
        )
    clean_payload: Dict[str, str] = {}
    for k in ("google_api_key", "azure_speech_key", "cartesia_api_key"):
        v = str((secrets_dict or {}).get(k) or "").strip()
        if v:
            clean_payload[k] = v
    raw_bytes = json.dumps(clean_payload, separators=(",", ":"), sort_keys=True, ensure_ascii=False).encode("utf-8")
    return mf.encrypt(raw_bytes).decode("ascii")


def decrypt_secrets_payload(ciphertext: str) -> Dict[str, str]:
    token_str = str(ciphertext or "").strip()
    if not token_str:
        return {}
    mf, ready, _ = build_multifernet_from_env()
    if not ready or mf is None:
        raise SettingsEncryptionRequiredError("SETTINGS_ENCRYPTION_KEY is unavailable for decryption.")
    decrypted = mf.decrypt(token_str.encode("ascii"))
    parsed = json.loads(decrypted.decode("utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError("Invalid decrypted secrets structure.")
    return {
        k: str(parsed.get(k) or "").strip()
        for k in ("google_api_key", "azure_speech_key", "cartesia_api_key")
        if str(parsed.get(k) or "").strip()
    }


def _iso_epoch(raw_ts: Any) -> float:
    text = str(raw_ts or "").strip()
    if not text:
        return 0.0
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return 0.0


def _empty_vault_record() -> Dict[str, Any]:
    return {
        "id": OWNER_SETTINGS_ROW_ID,
        "version": 1,
        "ciphertext": "",
        "azure_speech_region": "",
        "cartesia_default_voice_id": "",
        "google_monthly_char_cap": None,
        "azure_monthly_char_cap": None,
        "cartesia_monthly_char_cap": None,
        "updated_at": "",
        "updated_by_ig": "",
    }


def _normalize_vault_record(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    rec = _empty_vault_record()
    rec["version"] = int(raw.get("version") or 1)
    rec["ciphertext"] = str(raw.get("ciphertext") or "").strip()
    rec["azure_speech_region"] = str(raw.get("azure_speech_region") or "").strip()
    rec["cartesia_default_voice_id"] = str(raw.get("cartesia_default_voice_id") or "").strip()
    for cap_col in ("google_monthly_char_cap", "azure_monthly_char_cap", "cartesia_monthly_char_cap"):
        val = raw.get(cap_col)
        if val is None or val == "":
            rec[cap_col] = None
        else:
            try:
                rec[cap_col] = max(0, min(MAX_QUOTA_CAP, int(val)))
            except Exception:
                rec[cap_col] = None
    rec["updated_at"] = str(raw.get("updated_at") or "").strip()
    rec["updated_by_ig"] = str(raw.get("updated_by_ig") or "").strip()
    return rec


def _read_supabase_vault_doc() -> Tuple[Optional[Dict[str, Any]], bool]:
    """Returns `(row_or_none, supabase_table_reachable)` using service_role strictly."""
    from backend.services.supabase_service import _service_headers, _supabase_base_url, is_supabase_configured

    if not is_supabase_configured():
        return None, False
    base = _supabase_base_url()
    try:
        resp = requests.get(
            f"{base}/rest/v1/owner_runtime_settings",
            headers=_service_headers(),
            params={"id": f"eq.{OWNER_SETTINGS_ROW_ID}", "select": "*"},
            timeout=6,
        )
        if resp.status_code == 200:
            rows = resp.json() if resp.content else []
            if isinstance(rows, list) and rows:
                return _normalize_vault_record(rows[0]), True
            return None, True
        return None, False
    except Exception as exc:
        _log.debug("Supabase owner_runtime_settings read note: %s", redact_sensitive_text(exc))
        return None, False


def _read_r2_vault_doc() -> Tuple[Optional[Dict[str, Any]], bool]:
    """Reads `private/owner/runtime_settings.enc.json` from Cloudflare R2."""
    from backend.services.r2_storage import download_media_bytes_by_key, is_r2_configured

    if not is_r2_configured():
        return None, False
    try:
        raw = download_media_bytes_by_key(OWNER_SETTINGS_R2_KEY, timeout=(1.5, 4.0))
        if raw:
            parsed = json.loads(raw.decode("utf-8"))
            return _normalize_vault_record(parsed), True
        return None, True
    except FileNotFoundError:
        return None, True
    except Exception as exc:
        _log.debug("R2 owner settings read note: %s", redact_sensitive_text(exc))
        return None, False


def _read_local_vault_doc() -> Optional[Dict[str, Any]]:
    if not _LOCAL_VAULT_PATH.is_file():
        return None
    try:
        parsed = json.loads(_LOCAL_VAULT_PATH.read_text(encoding="utf-8"))
        return _normalize_vault_record(parsed)
    except Exception:
        return None


def _select_authoritative_snapshot(
    sb_doc: Optional[Dict[str, Any]],
    sb_ok: bool,
    r2_doc: Optional[Dict[str, Any]],
    r2_ok: bool,
) -> Tuple[Optional[Dict[str, Any]], str]:
    """
    Selects the single newest encrypted snapshot (`updated_at` desc, tie -> Supabase)
    so cleared keys never resurrect from an older mirror.
    """
    if sb_ok and r2_ok:
        backend_label = "supabase+r2"
    elif sb_ok:
        backend_label = "supabase"
    elif r2_ok:
        backend_label = "r2"
    else:
        backend_label = "env-only"

    if sb_doc and r2_doc:
        sb_ts = _iso_epoch(sb_doc.get("updated_at"))
        r2_ts = _iso_epoch(r2_doc.get("updated_at"))
        return (sb_doc if sb_ts >= r2_ts else r2_doc), backend_label
    if sb_doc:
        return sb_doc, backend_label
    if r2_doc:
        return r2_doc, backend_label

    if backend_label == "env-only" and not IS_READONLY_FS:
        local_doc = _read_local_vault_doc()
        if local_doc:
            return local_doc, "local"
    return None, backend_label


def _load_vault_snapshot(*, force_refresh: bool = False) -> Tuple[Optional[Dict[str, Any]], str]:
    global _CACHED_REMOTE_SNAPSHOT, _CACHED_REMOTE_BACKEND, _CACHED_REMOTE_AT_MONO
    with _VAULT_LOCK:
        now = time.monotonic()
        if (
            not force_refresh
            and _CACHED_REMOTE_AT_MONO > 0.0
            and (now - _CACHED_REMOTE_AT_MONO) < _REMOTE_CACHE_TTL_SEC
        ):
            return (dict(_CACHED_REMOTE_SNAPSHOT) if _CACHED_REMOTE_SNAPSHOT else None), _CACHED_REMOTE_BACKEND

    sb_doc, sb_ok = _read_supabase_vault_doc()
    r2_doc, r2_ok = _read_r2_vault_doc()
    chosen, backend_label = _select_authoritative_snapshot(sb_doc, sb_ok, r2_doc, r2_ok)

    with _VAULT_LOCK:
        _CACHED_REMOTE_SNAPSHOT = dict(chosen) if chosen else None
        _CACHED_REMOTE_BACKEND = backend_label
        _CACHED_REMOTE_AT_MONO = time.monotonic()
        return (dict(chosen) if chosen else None), backend_label


def invalidate_runtime_settings_cache() -> None:
    with _VAULT_LOCK:
        global _CACHED_REMOTE_SNAPSHOT, _CACHED_REMOTE_BACKEND, _CACHED_REMOTE_AT_MONO, _CACHED_SECRETS_FOR_REDACT
        _CACHED_REMOTE_SNAPSHOT = None
        _CACHED_REMOTE_BACKEND = "env-only"
        _CACHED_REMOTE_AT_MONO = 0.0
        _CACHED_SECRETS_FOR_REDACT = ()


def get_cached_vault_secrets_for_redaction() -> Tuple[str, ...]:
    """Non-blocking memory-only accessor used by `security_logger.redact_sensitive_text`."""
    return _CACHED_SECRETS_FOR_REDACT


def _safe_decrypt_for_runtime(ciphertext: str) -> Dict[str, str]:
    global _CACHED_SECRETS_FOR_REDACT
    if not ciphertext:
        with _VAULT_LOCK:
            _CACHED_SECRETS_FOR_REDACT = ()
        return {}
    try:
        dec = decrypt_secrets_payload(ciphertext)
        with _VAULT_LOCK:
            _CACHED_SECRETS_FOR_REDACT = tuple(v for v in dec.values() if v)
        return dec
    except InvalidToken:
        _log.warning("Vault ciphertext failed Fernet authentication (InvalidToken); falling back to env vars.")
    except SettingsEncryptionRequiredError:
        _log.debug("SETTINGS_ENCRYPTION_KEY missing while decrypting vault; falling back to env vars.")
    except Exception as exc:
        _log.warning("Vault decrypt skipped (%s); falling back to env vars.", redact_sensitive_text(exc))
    return {}


def _env_int(name: str, default: int) -> Tuple[int, bool]:
    raw = _env(name)
    if not raw:
        return default, False
    try:
        return max(0, min(MAX_QUOTA_CAP, int(raw))), True
    except Exception:
        return default, False


def get_non_secret_quota_caps() -> Dict[str, int]:
    """
    Returns monthly quota caps from in-memory snapshot/env/defaults WITHOUT
    decrypting ciphertext or making any external/vault network calls.
    """
    with _VAULT_LOCK:
        snap = dict(_CACHED_REMOTE_SNAPSHOT) if isinstance(_CACHED_REMOTE_SNAPSHOT, dict) else {}

    def _cap_val(vault_key: str, env_name: str, prov: str) -> int:
        v_val = snap.get(vault_key)
        if v_val is not None:
            try:
                return max(0, min(MAX_QUOTA_CAP, int(v_val)))
            except Exception:
                pass
        e_val, _ = _env_int(env_name, DEFAULT_CAPS[prov])
        return e_val

    return {
        "google": _cap_val("google_monthly_char_cap", "GOOGLE_MONTHLY_CHAR_CAP", "google"),
        "azure": _cap_val("azure_monthly_char_cap", "AZURE_MONTHLY_CHAR_CAP", "azure"),
        "cartesia": _cap_val("cartesia_monthly_char_cap", "CARTESIA_MONTHLY_CHAR_CAP", "cartesia"),
    }


def get_runtime_tts_config(*, force_refresh: bool = False) -> Dict[str, Any]:
    """
    Resolves live cloud TTS secrets, regions, default Cartesia voice, and monthly
    quota caps dynamically (`Vault -> Vercel env -> Default`) with 5s remote TTL.
    """
    snap, backend_label = _load_vault_snapshot(force_refresh=force_refresh)
    vault_secrets = _safe_decrypt_for_runtime((snap or {}).get("ciphertext") or "")

    # 1. Secrets
    env_g = _env("GOOGLE_CLOUD_TTS_API_KEY") or _env("GOOGLE_TTS_API_KEY")
    v_g = vault_secrets.get("google_api_key", "")
    g_key = v_g or env_g
    g_src = "vault" if v_g else ("env" if env_g else "none")

    env_az = _env("AZURE_SPEECH_KEY") or _env("SPEECH_KEY")
    v_az = vault_secrets.get("azure_speech_key", "")
    az_key = v_az or env_az
    az_src = "vault" if v_az else ("env" if env_az else "none")

    env_car = _env("CARTESIA_API_KEY")
    v_car = vault_secrets.get("cartesia_api_key", "")
    car_key = v_car or env_car
    car_src = "vault" if v_car else ("env" if env_car else "none")

    # 2. Non-secret config
    v_reg = str((snap or {}).get("azure_speech_region") or "").strip()
    env_reg = _env("AZURE_SPEECH_REGION") or _env("SPEECH_REGION")
    az_region = v_reg or env_reg or DEFAULT_AZURE_REGION
    az_reg_src = "vault" if v_reg else ("env" if env_reg else "default")

    v_cvoice = str((snap or {}).get("cartesia_default_voice_id") or "").strip()
    env_cvoice = _env("CARTESIA_DEFAULT_VOICE_ID")
    car_voice = v_cvoice or env_cvoice
    car_voice_src = "vault" if v_cvoice else ("env" if env_cvoice else "none")

    # 3. Monthly Quota Caps
    def _cap(vault_key: str, env_name: str, prov: str) -> Tuple[int, str]:
        v_val = (snap or {}).get(vault_key)
        if v_val is not None:
            return max(0, min(MAX_QUOTA_CAP, int(v_val))), "vault"
        e_val, has_e = _env_int(env_name, DEFAULT_CAPS[prov])
        return e_val, ("env" if has_e else "default")

    g_cap, g_cap_src = _cap("google_monthly_char_cap", "GOOGLE_MONTHLY_CHAR_CAP", "google")
    az_cap, az_cap_src = _cap("azure_monthly_char_cap", "AZURE_MONTHLY_CHAR_CAP", "azure")
    car_cap, car_cap_src = _cap("cartesia_monthly_char_cap", "CARTESIA_MONTHLY_CHAR_CAP", "cartesia")

    enc_ready, enc_err = is_encryption_ready()
    return {
        "encryption_ready": enc_ready,
        "encryption_error": enc_err,
        "storage_backend": backend_label,
        "updated_at": str((snap or {}).get("updated_at") or ""),
        "updated_by_ig": str((snap or {}).get("updated_by_ig") or ""),
        "google_api_key": g_key,
        "azure_speech_key": az_key,
        "cartesia_api_key": car_key,
        "azure_speech_region": az_region,
        "cartesia_default_voice_id": car_voice,
        "google_monthly_char_cap": g_cap,
        "azure_monthly_char_cap": az_cap,
        "cartesia_monthly_char_cap": car_cap,
        "_sources": {
            "google": g_src,
            "azure": az_src,
            "cartesia": car_src,
            "azure_speech_region": az_reg_src,
            "cartesia_default_voice_id": car_voice_src,
            "google_cap": g_cap_src,
            "azure_cap": az_cap_src,
            "cartesia_cap": car_cap_src,
        },
        "_vault_present": dict(snap) if snap else None,
        "_vault_secrets": vault_secrets,
    }


def _mask_secret(raw: str) -> str:
    clean = str(raw or "").strip()
    if not clean:
        return ""
    if len(clean) >= 4:
        return f"••••{clean[-4:]}"
    return "••••"


def get_owner_settings_public_view(*, force_refresh: bool = True) -> Dict[str, Any]:
    """
    Strictly masked public view returned to authenticated owner UI (`GET /api/owner/settings`).
    NEVER includes plaintext API keys.
    """
    from backend.quota_guard import get_quota_status

    cfg = get_runtime_tts_config(force_refresh=force_refresh)
    q_stat = get_quota_status(refresh_remote=True, force_refresh_config=False)
    srcs = cfg["_sources"]

    return {
        "success": True,
        "encryption_ready": bool(cfg["encryption_ready"]),
        "encryption_error": cfg["encryption_error"],
        "storage_backend": cfg["storage_backend"],
        "updated_at": cfg["updated_at"],
        "updated_by_ig": cfg["updated_by_ig"],
        "secrets": {
            "google": {
                "configured": bool(cfg["google_api_key"]),
                "source": srcs["google"],
                "masked": _mask_secret(cfg["google_api_key"]),
            },
            "azure": {
                "configured": bool(cfg["azure_speech_key"]),
                "source": srcs["azure"],
                "masked": _mask_secret(cfg["azure_speech_key"]),
            },
            "cartesia": {
                "configured": bool(cfg["cartesia_api_key"]),
                "source": srcs["cartesia"],
                "masked": _mask_secret(cfg["cartesia_api_key"]),
            },
        },
        "config": {
            "azure_speech_region": cfg["azure_speech_region"],
            "azure_speech_region_source": srcs["azure_speech_region"],
            "cartesia_default_voice_id": cfg["cartesia_default_voice_id"],
            "cartesia_default_voice_id_source": srcs["cartesia_default_voice_id"],
        },
        "quotas": {
            "month": q_stat.get("month", ""),
            "google": {
                "cap": cfg["google_monthly_char_cap"],
                "used": int(((q_stat.get("providers") or {}).get("google") or {}).get("used") or 0),
                "remaining": max(
                    0,
                    cfg["google_monthly_char_cap"]
                    - int(((q_stat.get("providers") or {}).get("google") or {}).get("used") or 0),
                ),
                "source": srcs["google_cap"],
            },
            "azure": {
                "cap": cfg["azure_monthly_char_cap"],
                "used": int(((q_stat.get("providers") or {}).get("azure") or {}).get("used") or 0),
                "remaining": max(
                    0,
                    cfg["azure_monthly_char_cap"]
                    - int(((q_stat.get("providers") or {}).get("azure") or {}).get("used") or 0),
                ),
                "source": srcs["azure_cap"],
            },
            "cartesia": {
                "cap": cfg["cartesia_monthly_char_cap"],
                "used": int(((q_stat.get("providers") or {}).get("cartesia") or {}).get("used") or 0),
                "remaining": max(
                    0,
                    cfg["cartesia_monthly_char_cap"]
                    - int(((q_stat.get("providers") or {}).get("cartesia") or {}).get("used") or 0),
                ),
                "source": srcs["cartesia_cap"],
            },
        },
    }


def _validate_submitted_secret(raw: Optional[str], label: str) -> Optional[str]:
    if raw is None:
        return None
    trimmed = str(raw).strip()
    if not trimmed:
        return None
    if "\u2022" in trimmed or "•" in trimmed:
        raise SettingsValidationError(f"Invalid {label}: do not re-submit masked bullets; leave blank to keep existing key.")
    if any(ch.isspace() for ch in trimmed):
        raise SettingsValidationError(f"Invalid {label}: key must not contain internal spaces or line breaks.")
    if len(trimmed) > 512:
        raise SettingsValidationError(f"Invalid {label}: key exceeds maximum length.")
    return trimmed


def _validate_quota_cap(val: Any, label: str) -> Optional[int]:
    if val is None or val == "":
        return None
    if isinstance(val, bool):
        raise SettingsValidationError(f"{label} cap must be an integer between 0 and {MAX_QUOTA_CAP:,}.")
    try:
        num = int(val)
    except Exception:
        raise SettingsValidationError(f"{label} cap must be an integer between 0 and {MAX_QUOTA_CAP:,}.")
    if num < 0 or num > MAX_QUOTA_CAP:
        raise SettingsValidationError(f"{label} cap must be between 0 and {MAX_QUOTA_CAP:,}.")
    return num


def _persist_vault_record(record: Dict[str, Any]) -> str:
    """
    Writes identical encrypted record to Supabase (`owner_runtime_settings` via
    service_role) AND private R2 mirror (`private/owner/runtime_settings.enc.json`),
    plus local file fallback only in offline dev mode.
    """
    from backend.services.r2_storage import is_r2_configured, upload_media_bytes
    from backend.services.supabase_service import _service_headers, _supabase_base_url, is_supabase_configured

    sb_written = False
    r2_written = False

    if is_supabase_configured():
        base = _supabase_base_url()
        try:
            resp = requests.post(
                f"{base}/rest/v1/owner_runtime_settings",
                headers=_service_headers({"Prefer": "return=representation,resolution=merge-duplicates"}),
                params={"on_conflict": "id"},
                json=record,
                timeout=8,
            )
            if resp.status_code < 400:
                sb_written = True
            else:
                _log.warning("Supabase owner_runtime_settings write failed (%s); relying on private R2 mirror.", resp.status_code)
        except Exception as exc:
            _log.warning("Supabase owner_runtime_settings write error: %s", redact_sensitive_text(exc))

    if is_r2_configured():
        try:
            serialized = json.dumps(record, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            upload_media_bytes(
                serialized,
                key=OWNER_SETTINGS_R2_KEY,
                content_type="application/json",
                cache_control="private, no-store",
                timeout=(2.0, 5.0),
            )
            r2_written = True
        except Exception as exc:
            _log.warning("R2 owner settings mirror failed: %s", redact_sensitive_text(exc))

    if sb_written and r2_written:
        backend_used = "supabase+r2"
    elif sb_written:
        backend_used = "supabase"
    elif r2_written:
        backend_used = "r2"
    elif not is_supabase_configured() and not is_r2_configured() and not IS_READONLY_FS:
        from backend.universal_phonetics import _atomic_write_json
        _atomic_write_json(_LOCAL_VAULT_PATH, record)
        backend_used = "local"
    else:
        raise RuntimeError("No writable remote vault storage (Supabase owner_runtime_settings or Cloudflare R2) succeeded.")

    with _VAULT_LOCK:
        global _CACHED_REMOTE_SNAPSHOT, _CACHED_REMOTE_BACKEND, _CACHED_REMOTE_AT_MONO
        _CACHED_REMOTE_SNAPSHOT = dict(record)
        _CACHED_REMOTE_BACKEND = backend_used
        _CACHED_REMOTE_AT_MONO = time.monotonic()

    return backend_used


def update_owner_settings(
    payload: Dict[str, Any],
    *,
    updated_by_ig: str = "",
) -> Dict[str, Any]:
    """
    Validates submitted keys/region/caps, merges non-cleared existing vaulted secrets,
    encrypts via MultiFernet, writes atomically to Supabase + private R2 mirror,
    invalidates runtime caches, and returns sanitized masked view.
    """
    data = payload if isinstance(payload, dict) else {}
    g_new = _validate_submitted_secret(data.get("google_api_key"), "Google Cloud TTS API Key")
    az_new = _validate_submitted_secret(data.get("azure_speech_key"), "Azure Speech Key")
    car_new = _validate_submitted_secret(data.get("cartesia_api_key"), "Cartesia API Key")

    clear_g = bool(data.get("clear_google_key"))
    clear_az = bool(data.get("clear_azure_key"))
    clear_car = bool(data.get("clear_cartesia_key"))

    raw_region = data.get("azure_speech_region")
    new_region: Optional[str] = None
    if raw_region is not None:
        reg_clean = str(raw_region).strip()
        if reg_clean and not _REGION_RE.match(reg_clean):
            raise SettingsValidationError("Invalid Azure Speech Region format (expected e.g. centralindia or eastus).")
        new_region = reg_clean

    raw_cart_voice = data.get("cartesia_default_voice_id")
    new_cart_voice: Optional[str] = None
    if raw_cart_voice is not None:
        cv_clean = str(raw_cart_voice).strip()
        if len(cv_clean) > 120 or any(ch.isspace() for ch in cv_clean):
            raise SettingsValidationError("Invalid Cartesia Default Voice ID.")
        new_cart_voice = cv_clean

    g_cap = _validate_quota_cap(data.get("google_monthly_char_cap"), "Google") if "google_monthly_char_cap" in data else None
    az_cap = _validate_quota_cap(data.get("azure_monthly_char_cap"), "Azure") if "azure_monthly_char_cap" in data else None
    car_cap = _validate_quota_cap(data.get("cartesia_monthly_char_cap"), "Cartesia") if "cartesia_monthly_char_cap" in data else None

    enc_ready, _ = is_encryption_ready()
    saving_secret = any(x is not None for x in (g_new, az_new, car_new))
    if saving_secret and not enc_ready:
        raise SettingsEncryptionRequiredError(
            "Set a strong SETTINGS_ENCRYPTION_KEY in Vercel Production to save encrypted API keys"
        )

    existing_snap, _ = _load_vault_snapshot(force_refresh=True)
    prev_rec = dict(existing_snap or _empty_vault_record())
    prev_ciphertext = str(prev_rec.get("ciphertext") or "").strip()

    prev_secrets: Dict[str, str] = {}
    if prev_ciphertext:
        if enc_ready:
            try:
                prev_secrets = decrypt_secrets_payload(prev_ciphertext)
            except InvalidToken:
                if not (saving_secret or (clear_g and clear_az and clear_car)):
                    raise SettingsEncryptionRequiredError(
                        "Existing vaulted secrets could not be decrypted with the current SETTINGS_ENCRYPTION_KEY."
                    )
                prev_secrets = {}
        else:
            if clear_g or clear_az or clear_car:
                raise SettingsEncryptionRequiredError(
                    "Set a strong SETTINGS_ENCRYPTION_KEY in Vercel Production to save encrypted API keys"
                )

    next_secrets = dict(prev_secrets)
    if clear_g:
        next_secrets.pop("google_api_key", None)
    elif g_new is not None:
        next_secrets["google_api_key"] = g_new

    if clear_az:
        next_secrets.pop("azure_speech_key", None)
    elif az_new is not None:
        next_secrets["azure_speech_key"] = az_new

    if clear_car:
        next_secrets.pop("cartesia_api_key", None)
    elif car_new is not None:
        next_secrets["cartesia_api_key"] = car_new

    if next_secrets:
        next_ciphertext = encrypt_secrets_payload(next_secrets)
    elif enc_ready and (prev_ciphertext or clear_g or clear_az or clear_car or saving_secret):
        next_ciphertext = encrypt_secrets_payload({})
    else:
        next_ciphertext = prev_ciphertext if not (clear_g and clear_az and clear_car) else ""

    next_record: Dict[str, Any] = {
        "id": OWNER_SETTINGS_ROW_ID,
        "version": 1,
        "ciphertext": next_ciphertext,
        "azure_speech_region": new_region if new_region is not None else str(prev_rec.get("azure_speech_region") or ""),
        "cartesia_default_voice_id": new_cart_voice if new_cart_voice is not None else str(prev_rec.get("cartesia_default_voice_id") or ""),
        "google_monthly_char_cap": g_cap if "google_monthly_char_cap" in data else prev_rec.get("google_monthly_char_cap"),
        "azure_monthly_char_cap": az_cap if "azure_monthly_char_cap" in data else prev_rec.get("azure_monthly_char_cap"),
        "cartesia_monthly_char_cap": car_cap if "cartesia_monthly_char_cap" in data else prev_rec.get("cartesia_monthly_char_cap"),
        "updated_at": _now_iso(),
        "updated_by_ig": str(updated_by_ig or "").lstrip("@").strip()[:120],
    }

    _persist_vault_record(next_record)
    invalidate_runtime_settings_cache()
    return get_owner_settings_public_view(force_refresh=True)


def _redact_probe_err(err: Any, candidate_secret: Optional[str] = None) -> str:
    msg = redact_sensitive_text(err)
    if candidate_secret:
        clean_cand = str(candidate_secret).strip()
        if clean_cand and clean_cand in msg:
            msg = msg.replace(clean_cand, "[REDACTED_KEY]")
    return msg


async def test_provider_live(
    provider: str,
    *,
    candidate_key: Optional[str] = None,
    azure_speech_region: Optional[str] = None,
    cartesia_default_voice_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Runs a minimal `<= 4`-char live probe against `google`, `azure`, or `cartesia`
    using an optional unsaved `candidate_key` (ephemeral, never persisted) or fresh
    `force_refresh=True` credentials (`0` monthly quota charged).
    """
    p = str(provider or "").strip().lower()
    if p not in ("google", "azure", "cartesia"):
        raise SettingsValidationError("Unsupported provider; expected 'google', 'azure', or 'cartesia'.")

    clean_cand = _validate_submitted_secret(candidate_key, f"{p.title()} API Key")
    is_unsaved_probe = bool(clean_cand)
    unsaved_suffix = " (unsaved — click Save & Activate Now)" if is_unsaved_probe else ""

    cfg = get_runtime_tts_config(force_refresh=True)
    probe_text = "नमः"  # 3 chars (<= 4 char probe guard)
    t0 = time.monotonic()

    if p == "google":
        g_key = clean_cand or str(cfg.get("google_api_key") or "").strip()
        if not g_key:
            return {
                "ok": False,
                "provider": "google",
                "status_code": 0,
                "latency_ms": 0,
                "detail": "Google Cloud TTS API Key is not configured.",
                "chars_charged": 0,
            }
        try:
            async with httpx.AsyncClient(timeout=_PROBE_TIMEOUT) as client:
                resp = await client.post(
                    "https://texttospeech.googleapis.com/v1/text:synthesize",
                    headers={"X-Goog-Api-Key": g_key, "Content-Type": "application/json"},
                    json={
                        "input": {"text": probe_text},
                        "voice": {"languageCode": "hi-IN", "name": "hi-IN-Chirp3-HD-Charon"},
                        "audioConfig": {"audioEncoding": "MP3", "speakingRate": 1.0},
                    },
                )
            lat = int((time.monotonic() - t0) * 1000)
            if resp.status_code == 200:
                audio_b64 = str((resp.json() or {}).get("audioContent") or "").strip()
                if audio_b64:
                    return {
                        "ok": True,
                        "provider": "google",
                        "status_code": 200,
                        "latency_ms": lat,
                        "detail": f"Connected{unsaved_suffix} · Chirp 3: HD responded in {lat} ms (0 quota charged)",
                        "chars_charged": 0,
                        "unsaved_probe": is_unsaved_probe,
                    }
                return {
                    "ok": False,
                    "provider": "google",
                    "status_code": 200,
                    "latency_ms": lat,
                    "detail": "Google TTS returned empty audioContent.",
                    "chars_charged": 0,
                }
            if resp.status_code == 403:
                hint = "HTTP 403: Check Cloud Text-to-Speech API enablement & API key restrictions."
            elif resp.status_code in (400, 401):
                hint = f"HTTP {resp.status_code}: Check Google Cloud TTS API key validity."
            else:
                hint = f"HTTP {resp.status_code}: {_redact_probe_err((resp.text or '')[:140], clean_cand)}"
            return {"ok": False, "provider": "google", "status_code": resp.status_code, "latency_ms": lat, "detail": hint, "chars_charged": 0}
        except (httpx.TimeoutException, httpx.ConnectError) as exc:
            lat = int((time.monotonic() - t0) * 1000)
            return {
                "ok": False,
                "provider": "google",
                "status_code": 0,
                "latency_ms": lat,
                "detail": f"Network/timeout error: {_redact_probe_err(exc, clean_cand)}",
                "chars_charged": 0,
            }

    if p == "azure":
        az_key = clean_cand or str(cfg.get("azure_speech_key") or "").strip()
        reg_override = str(azure_speech_region or "").strip()
        if reg_override and not _REGION_RE.match(reg_override):
            raise SettingsValidationError("Invalid Azure Speech Region format (expected e.g. centralindia or eastus).")
        az_reg = reg_override or str(cfg.get("azure_speech_region") or DEFAULT_AZURE_REGION).strip() or DEFAULT_AZURE_REGION
        if not az_key:
            return {
                "ok": False,
                "provider": "azure",
                "status_code": 0,
                "latency_ms": 0,
                "detail": "Azure Speech Key is not configured.",
                "chars_charged": 0,
            }
        ssml = (
            "<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='hi-IN'>"
            f"<voice name='hi-IN-MadhurNeural'>{probe_text}</voice></speak>"
        )
        try:
            async with httpx.AsyncClient(timeout=_PROBE_TIMEOUT) as client:
                resp = await client.post(
                    f"https://{az_reg}.tts.speech.microsoft.com/cognitiveservices/v1",
                    headers={
                        "Ocp-Apim-Subscription-Key": az_key,
                        "Content-Type": "application/ssml+xml",
                        "X-Microsoft-OutputFormat": "audio-24khz-96kbitrate-mono-mp3",
                        "User-Agent": "MehfilVoiceStudio/1.0",
                    },
                    content=ssml.encode("utf-8"),
                )
            lat = int((time.monotonic() - t0) * 1000)
            if resp.status_code == 200 and resp.content and len(resp.content) > 64:
                return {
                    "ok": True,
                    "provider": "azure",
                    "status_code": 200,
                    "latency_ms": lat,
                    "detail": f"Connected{unsaved_suffix} ({az_reg}) · responded in {lat} ms (0 quota charged)",
                    "chars_charged": 0,
                    "unsaved_probe": is_unsaved_probe,
                }
            if resp.status_code in (401, 403, 404):
                hint = f"HTTP {resp.status_code}: Check Azure Speech Key & Region ('{az_reg}')."
            else:
                hint = f"HTTP {resp.status_code}: {_redact_probe_err((resp.text or '')[:140], clean_cand)}"
            return {"ok": False, "provider": "azure", "status_code": resp.status_code, "latency_ms": lat, "detail": hint, "chars_charged": 0}
        except (httpx.TimeoutException, httpx.ConnectError) as exc:
            lat = int((time.monotonic() - t0) * 1000)
            return {
                "ok": False,
                "provider": "azure",
                "status_code": 0,
                "latency_ms": lat,
                "detail": f"Network/timeout error ({az_reg}): {_redact_probe_err(exc, clean_cand)}",
                "chars_charged": 0,
            }

    # Cartesia Sonic 3.6 probe
    car_key = clean_cand or str(cfg.get("cartesia_api_key") or "").strip()
    if not car_key:
        return {
            "ok": False,
            "provider": "cartesia",
            "status_code": 0,
            "latency_ms": 0,
            "detail": "Cartesia API Key is not configured.",
            "chars_charged": 0,
        }
    from backend.cartesia_trainer import CARTESIA_API_VERSION, CARTESIA_MODEL_ID, CARTESIA_TTS_URL, resolve_cartesia_voice_id
    cv_override = str(cartesia_default_voice_id or "").strip()
    if cv_override and (len(cv_override) > 120 or any(ch.isspace() for ch in cv_override)):
        raise SettingsValidationError("Invalid Cartesia Default Voice ID.")
    chosen_voice = cv_override or str(cfg.get("cartesia_default_voice_id") or "").strip() or resolve_cartesia_voice_id(None)
    try:
        async with httpx.AsyncClient(timeout=_PROBE_TIMEOUT) as client:
            resp = await client.post(
                CARTESIA_TTS_URL,
                headers={
                    "X-API-Key": car_key,
                    "Cartesia-Version": CARTESIA_API_VERSION,
                    "Content-Type": "application/json",
                },
                json={
                    "model_id": CARTESIA_MODEL_ID,
                    "transcript": probe_text,
                    "voice": {"mode": "id", "id": chosen_voice},
                    "locale": "hi-IN",
                    "output_format": {"container": "mp3", "sample_rate": 44100, "bit_rate": 128000},
                },
            )
        lat = int((time.monotonic() - t0) * 1000)
        if resp.status_code == 200 and resp.content and len(resp.content) > 64:
            return {
                "ok": True,
                "provider": "cartesia",
                "status_code": 200,
                "latency_ms": lat,
                "detail": f"Connected{unsaved_suffix} · Sonic 3.6 responded in {lat} ms (0 quota charged)",
                "chars_charged": 0,
                "unsaved_probe": is_unsaved_probe,
            }
        if resp.status_code in (401, 402, 403):
            hint = f"HTTP {resp.status_code}: Check Cartesia API key & account credits."
        elif resp.status_code == 404:
            hint = "HTTP 404: Check Cartesia Default Voice ID."
        else:
            hint = f"HTTP {resp.status_code}: {_redact_probe_err((resp.text or '')[:140], clean_cand)}"
        return {"ok": False, "provider": "cartesia", "status_code": resp.status_code, "latency_ms": lat, "detail": hint, "chars_charged": 0}
    except (httpx.TimeoutException, httpx.ConnectError) as exc:
        lat = int((time.monotonic() - t0) * 1000)
        return {
            "ok": False,
            "provider": "cartesia",
            "status_code": 0,
            "latency_ms": lat,
            "detail": f"Network/timeout error: {_redact_probe_err(exc, clean_cand)}",
            "chars_charged": 0,
        }
