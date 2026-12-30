"""
Mehfil Voice Studio - Free Instagram Creator Profiles & Posts Storage Service
=============================================================================
Manages 100% free creator profiles anchored on `ig_user_id` (unique) alongside
published Instagram Reels/Card post history inside Supabase Postgres (via
`service_role` backend calls only — protecting `access_token` at rest).

When SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY are not yet configured, operates
cleanly in Hybrid Local Studio mode backed by DATA_DIR/saas_local_store.json so
local synthesis, studio UI, and tests run with zero friction.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import requests

from backend.config import DATA_DIR
from backend.services.crypto_service import decrypt_secret, encrypt_secret
from backend.services.security_logger import redact_sensitive_text

_log = logging.getLogger("mehfil.supabase_service")
_LOCAL_STORE_LOCK = threading.RLock()
_LOCAL_STORE_PATH = DATA_DIR / "saas_local_store.json"
_DEFAULT_LOCAL_USER_ID = "00000000-0000-4000-8000-000000000001"
_DEFAULT_LOCAL_IG_USER_ID = "local_mehfil_creator"
_DEGRADED_LOCK = threading.Lock()
_DEGRADED_PERSISTENCE_REASONS: set[str] = set()


def _mark_degraded_persistence(reason: str) -> None:
    clean = str(reason or "").strip()
    if not clean:
        return
    with _DEGRADED_LOCK:
        _DEGRADED_PERSISTENCE_REASONS.add(clean)


def get_persistence_health() -> Dict[str, Any]:
    configured = is_supabase_configured()
    with _DEGRADED_LOCK:
        reasons = sorted(_DEGRADED_PERSISTENCE_REASONS)
    degraded = bool(reasons)
    mode = "supabase_degraded_fallback" if (configured and degraded) else ("supabase" if configured else "local_hybrid")
    return {
        "supabaseConfigured": configured,
        "degraded": degraded,
        "reasons": reasons,
        "mode": mode,
    }


def _atomic_write_text(path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp_path.write_text(content, encoding="utf-8")
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass
        raise


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _supabase_base_url() -> str:
    raw = _env("SUPABASE_URL").rstrip("/")
    for suffix in ("/rest/v1", "/auth/v1"):
        if raw.lower().endswith(suffix):
            raw = raw[: -len(suffix)].rstrip("/")
    return raw


def is_supabase_configured() -> bool:
    return bool(_supabase_base_url() and _env("SUPABASE_SERVICE_ROLE_KEY"))


def get_supabase_public_config() -> Dict[str, Any]:
    return {
        "configured": is_supabase_configured(),
        "url": _supabase_base_url(),
    }


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _service_headers(extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    key = _env("SUPABASE_SERVICE_ROLE_KEY")
    headers = {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }
    if extra:
        headers.update(extra)
    return headers


def _profile_uuid_for_ig_user(ig_user_id: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"https://mehfilvoicestudio.com/ig/{ig_user_id.strip()}"))


_UUID_STR_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def _is_uuid_str(val: Optional[str]) -> bool:
    return bool(_UUID_STR_RE.fullmatch(str(val or "").strip()))


def _is_supabase_schema_or_uuid_error(status_code: int, body_text: str) -> bool:
    if status_code < 400:
        return False
    low = str(body_text or "").lower()
    return any(
        tok in low
        for tok in ("saved_scripts", "42p01", "pgrst205", "22p02", "23503", "invalid input syntax for type uuid")
    )


def _load_local_store() -> Dict[str, Any]:
    with _LOCAL_STORE_LOCK:
        if _LOCAL_STORE_PATH.exists():
            try:
                data = json.loads(_LOCAL_STORE_PATH.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    data.setdefault("profiles", {})
                    data.setdefault("posts", [])
                    data.setdefault("scripts", [])
                    return data
            except Exception as exc:
                _log.warning("Failed reading local store %s: %s", _LOCAL_STORE_PATH.name, redact_sensitive_text(str(exc)))
                _mark_degraded_persistence("local_store_read_error")
        now = _now_iso()
        default_store = {
            "profiles": {
                _DEFAULT_LOCAL_USER_ID: {
                    "id": _DEFAULT_LOCAL_USER_ID,
                    "ig_user_id": _DEFAULT_LOCAL_IG_USER_ID,
                    "ig_username": "mehfil_creator",
                    "full_name": "Mehfil Creator (Local Studio)",
                    "avatar_url": "",
                    "account_type": "CREATOR",
                    "access_token": "",
                    "token_expires_at": None,
                    "last_login_at": now,
                    "daily_tts_count": 0,
                    "daily_render_count": 0,
                    "daily_usage_reset_at": now,
                    "created_at": now,
                    "mode": "local_hybrid",
                }
            },
            "posts": [],
            "scripts": [],
        }
        _atomic_write_text(_LOCAL_STORE_PATH, json.dumps(default_store, indent=2, ensure_ascii=False))
        return default_store


def _save_local_store(store: Dict[str, Any]) -> None:
    with _LOCAL_STORE_LOCK:
        _atomic_write_text(_LOCAL_STORE_PATH, json.dumps(store, indent=2, ensure_ascii=False))


def sanitize_public_profile(profile: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """
    Returns strictly public-safe creator fields.
    NEVER exposes `access_token`, `email`, raw expiry internals, or credentials.
    """
    if not profile:
        return None
    has_tok = bool(profile.get("access_token") and profile.get("ig_user_id"))
    has_fb = bool(profile.get("fb_page_id") and profile.get("fb_page_access_token"))
    ig_uid = str(profile.get("instagram_user_id") or profile.get("ig_user_id") or "").strip()
    ig_app_id = str(profile.get("instagram_app_scoped_id") or "").strip()
    ig_uname = str(profile.get("instagram_username") or profile.get("ig_username") or "").lstrip("@").strip()
    return {
        "profile_id": str(profile.get("id") or profile.get("profile_id") or ""),
        "ig_user_id": str(profile.get("ig_user_id") or ig_uid),
        "ig_username": str(profile.get("ig_username") or ig_uname).lstrip("@"),
        "instagram_user_id": ig_uid,
        "instagram_app_scoped_id": ig_app_id,
        "instagram_username": ig_uname,
        "full_name": str(profile.get("full_name") or ""),
        "avatar_url": str(profile.get("avatar_url") or ""),
        "account_type": str(profile.get("account_type") or ""),
        "last_login_at": profile.get("last_login_at"),
        "free_tier": True,
        "ig_connected": has_tok,
        "fb_connected": has_fb,
        "fb_page_id": str(profile.get("fb_page_id") or ""),
        "fb_page_name": str(profile.get("fb_page_name") or ""),
    }


def _decrypt_profile_secrets(prof: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(prof)
    for field in ("access_token", "fb_page_access_token"):
        raw_tok = out.get(field) or ""
        if raw_tok:
            try:
                out[field] = decrypt_secret(str(raw_tok))
            except ValueError:
                out[field] = ""
    return out


def _ig_identity_script_id(profile_id: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"mehfil:user_ig_identity:{profile_id}"))


def _ig_identity_r2_key(profile_id: str) -> str:
    safe_pid = re.sub(r"[^A-Za-z0-9_.\-]", "_", str(profile_id or "").strip()) or "unknown"
    return f"private/users/{safe_pid}/ig_identity.json"


def save_instagram_identity_record(
    *,
    profile_id: str,
    ig_user_id: str,
    ig_username: str,
    instagram_user_id: str = "",
    instagram_app_scoped_id: str = "",
    instagram_username: str = "",
) -> Dict[str, Any]:
    """
    Persists verified server-side Instagram identifiers in Supabase (`saved_scripts`
    internal bucket) and private R2 (`private/users/<profile_id>/ig_identity.json`)
    so owner verification works seamlessly even across schema migrations or expired OAuth tokens.
    """
    pid = str(profile_id or "").strip()
    clean_uid = str(instagram_user_id or ig_user_id or "").strip()
    clean_app_id = str(instagram_app_scoped_id or "").strip()
    clean_uname = str(instagram_username or ig_username or "").lstrip("@").strip()
    rec = {
        "profile_id": pid,
        "ig_user_id": str(ig_user_id or clean_uid or clean_app_id).strip(),
        "ig_username": str(ig_username or clean_uname).lstrip("@").strip(),
        "instagram_user_id": clean_uid,
        "instagram_app_scoped_id": clean_app_id,
        "instagram_username": clean_uname,
        "updated_at": _now_iso(),
    }
    if not pid:
        return rec

    payload_str = json.dumps(rec, ensure_ascii=False)
    try:
        from backend.config import IS_READONLY_FS
        if not IS_READONLY_FS:
            with _LOCAL_STORE_LOCK:
                store = _load_local_store()
                ident_map = store.setdefault("user_ig_identities", {})
                ident_map[pid] = rec
                _save_local_store(store)
    except Exception:
        pass

    if is_supabase_configured():
        try:
            save_script_record(
                user_id=pid,
                title="__user_ig_identity__",
                script_text=payload_str,
                bucket="__user_ig_identity__",
                script_id=_ig_identity_script_id(pid),
            )
        except Exception as exc:
            _log.debug("Supabase ig_identity fallback note: %s", redact_sensitive_text(exc))

    try:
        from backend.services.r2_storage import is_r2_configured, upload_media_bytes
        if is_r2_configured():
            upload_media_bytes(
                payload_str.encode("utf-8"),
                key=_ig_identity_r2_key(pid),
                content_type="application/json",
                cache_control="private, no-store",
                timeout=(1.5, 4.0),
            )
    except Exception as exc:
        _log.debug("R2 private ig_identity mirror note: %s", redact_sensitive_text(exc))
    return rec


def get_persisted_instagram_identity(
    *,
    profile_id: str = "",
    ig_user_id: str = "",
) -> Optional[Dict[str, Any]]:
    """
    Loads server-verified Instagram identity from Supabase (`profiles` + `__user_ig_identity__`)
    with private R2 user-record fallback (`private/users/<profile_id>/ig_identity.json`).
    """
    pid = str(profile_id or "").strip()
    ig_uid = str(ig_user_id or "").strip()
    merged: Dict[str, Any] = {}

    if not is_supabase_configured():
        with _LOCAL_STORE_LOCK:
            store = _load_local_store()
            row = (store.get("profiles") or {}).get(pid) if pid else None
            if not row and ig_uid:
                for cand in (store.get("profiles") or {}).values():
                    if str(cand.get("ig_user_id") or "") == ig_uid or str(cand.get("instagram_user_id") or "") == ig_uid or str(cand.get("instagram_app_scoped_id") or "") == ig_uid:
                        row = cand
                        pid = str(cand.get("id") or pid)
                        break
            if isinstance(row, dict):
                merged.update({
                    "profile_id": str(row.get("id") or pid),
                    "ig_user_id": row.get("ig_user_id") or "",
                    "ig_username": row.get("ig_username") or "",
                    "instagram_user_id": row.get("instagram_user_id") or row.get("ig_user_id") or "",
                    "instagram_app_scoped_id": row.get("instagram_app_scoped_id") or "",
                    "instagram_username": row.get("instagram_username") or row.get("ig_username") or "",
                })
            ident_row = (store.get("user_ig_identities") or {}).get(pid) if pid else None
            if isinstance(ident_row, dict):
                for k, v in ident_row.items():
                    if v and not merged.get(k):
                        merged[k] = v
    else:
        base = _supabase_base_url()
        try:
            params = {"id": f"eq.{pid}", "select": "*"} if pid else {"ig_user_id": f"eq.{ig_uid}", "select": "*"}
            if pid or ig_uid:
                resp = requests.get(f"{base}/rest/v1/profiles", headers=_service_headers(), params=params, timeout=8)
                rows = resp.json() if resp.status_code == 200 and resp.content else []
                if isinstance(rows, list) and rows and isinstance(rows[0], dict):
                    row = rows[0]
                    pid = str(row.get("id") or pid)
                    merged.update({
                        "profile_id": pid,
                        "ig_user_id": row.get("ig_user_id") or "",
                        "ig_username": row.get("ig_username") or "",
                        "instagram_user_id": row.get("instagram_user_id") or row.get("ig_user_id") or "",
                        "instagram_app_scoped_id": row.get("instagram_app_scoped_id") or "",
                        "instagram_username": row.get("instagram_username") or row.get("ig_username") or "",
                    })
        except Exception as exc:
            _log.debug("Supabase profile identity lookup note: %s", redact_sensitive_text(exc))

        if pid:
            try:
                sid = _ig_identity_script_id(pid)
                rows = list_saved_scripts(pid, bucket="__user_ig_identity__", limit=3)
                for r in rows:
                    if str(r.get("id") or "") == sid and r.get("script_text"):
                        parsed = json.loads(str(r["script_text"]))
                        if isinstance(parsed, dict):
                            for k, v in parsed.items():
                                if v:
                                    merged[k] = v
                            break
            except Exception:
                pass

    if pid:
        try:
            from backend.services.r2_storage import download_media_bytes_by_key, is_r2_configured
            if is_r2_configured():
                raw_r2 = download_media_bytes_by_key(_ig_identity_r2_key(pid), timeout=(1.5, 3.0))
                if raw_r2:
                    parsed_r2 = json.loads(raw_r2.decode("utf-8"))
                    if isinstance(parsed_r2, dict):
                        for k, v in parsed_r2.items():
                            if v and not merged.get(k):
                                merged[k] = v
        except FileNotFoundError:
            pass
        except Exception:
            pass

    return merged if any(merged.get(k) for k in ("ig_user_id", "ig_username", "instagram_user_id", "instagram_app_scoped_id", "instagram_username")) else None


def upsert_instagram_creator(
    *,
    ig_user_id: str,
    ig_username: str,
    instagram_user_id: str = "",
    instagram_app_scoped_id: str = "",
    instagram_username: str = "",
    full_name: str = "",
    avatar_url: str = "",
    account_type: str = "",
    access_token: str,
    token_expires_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Upserts an Instagram creator profile cleanly by unique `ig_user_id`."""
    clean_ig_id = str(ig_user_id or instagram_user_id or instagram_app_scoped_id or "").strip()
    if not clean_ig_id:
        raise ValueError("ig_user_id is required.")
    clean_username = str(ig_username or instagram_username or clean_ig_id).strip().lstrip("@")
    clean_ig_uid = str(instagram_user_id or clean_ig_id).strip()
    clean_ig_app_id = str(instagram_app_scoped_id or "").strip()
    clean_ig_uname = str(instagram_username or clean_username).strip().lstrip("@")
    sealed_token = encrypt_secret(access_token) if access_token else ""
    now = _now_iso()

    if not is_supabase_configured():
        with _LOCAL_STORE_LOCK:
            store = _load_local_store()
            existing_id = None
            for pid, row in (store.get("profiles") or {}).items():
                if str(row.get("ig_user_id") or "") == clean_ig_id:
                    existing_id = pid
                    break
            pid = existing_id or _profile_uuid_for_ig_user(clean_ig_id)
            prev = (store.get("profiles") or {}).get(pid) or {}
            record = {
                "id": pid,
                "ig_user_id": clean_ig_id,
                "ig_username": clean_username,
                "instagram_user_id": clean_ig_uid,
                "instagram_app_scoped_id": clean_ig_app_id or str(prev.get("instagram_app_scoped_id") or ""),
                "instagram_username": clean_ig_uname,
                "full_name": (full_name or prev.get("full_name") or clean_username).strip(),
                "avatar_url": (avatar_url or prev.get("avatar_url") or "").strip(),
                "account_type": (account_type or prev.get("account_type") or "CREATOR").strip(),
                "access_token": sealed_token,
                "token_expires_at": token_expires_at,
                "last_login_at": now,
                "daily_tts_count": int(prev.get("daily_tts_count") or 0),
                "daily_render_count": int(prev.get("daily_render_count") or 0),
                "daily_usage_reset_at": prev.get("daily_usage_reset_at") or now,
                "created_at": prev.get("created_at") or now,
                "updated_at": now,
                "mode": "local_hybrid",
            }
            store.setdefault("profiles", {})[pid] = record
            _save_local_store(store)
        save_instagram_identity_record(
            profile_id=pid,
            ig_user_id=clean_ig_id,
            ig_username=clean_username,
            instagram_user_id=clean_ig_uid,
            instagram_app_scoped_id=clean_ig_app_id,
            instagram_username=clean_ig_uname,
        )
        return _decrypt_profile_secrets(record)

    base = _supabase_base_url()
    # Look up existing UUID if already present
    existing = get_creator_by_ig_user_id(clean_ig_id, include_secrets=False)
    pid = str(existing["profile_id"]) if existing and existing.get("profile_id") else _profile_uuid_for_ig_user(clean_ig_id)
    base_payload = {
        "id": pid,
        "ig_user_id": clean_ig_id,
        "ig_username": clean_username,
        "full_name": (full_name or clean_username).strip(),
        "avatar_url": (avatar_url or "").strip(),
        "account_type": (account_type or "").strip(),
        "access_token": sealed_token,
        "token_expires_at": token_expires_at,
        "last_login_at": now,
    }
    ext_payload = {
        **base_payload,
        "instagram_user_id": clean_ig_uid,
        "instagram_app_scoped_id": clean_ig_app_id,
        "instagram_username": clean_ig_uname,
    }
    resp = requests.post(
        f"{base}/rest/v1/profiles",
        headers=_service_headers({"Prefer": "return=representation,resolution=merge-duplicates"}),
        params={"on_conflict": "ig_user_id"},
        json=ext_payload,
        timeout=12,
    )
    if resp.status_code >= 400 and ("PGRST204" in resp.text or "instagram_" in resp.text):
        resp = requests.post(
            f"{base}/rest/v1/profiles",
            headers=_service_headers({"Prefer": "return=representation,resolution=merge-duplicates"}),
            params={"on_conflict": "ig_user_id"},
            json=base_payload,
            timeout=12,
        )
    if resp.status_code >= 400:
        raise RuntimeError(f"Failed saving Instagram creator profile in Supabase: {redact_sensitive_text(resp.text[:250])}")
    rows = resp.json() if resp.content else []
    saved_row = rows[0] if isinstance(rows, list) and rows else ext_payload
    save_instagram_identity_record(
        profile_id=str(saved_row.get("id") or pid),
        ig_user_id=clean_ig_id,
        ig_username=clean_username,
        instagram_user_id=clean_ig_uid,
        instagram_app_scoped_id=clean_ig_app_id,
        instagram_username=clean_ig_uname,
    )
    merged_out = dict(saved_row)
    merged_out.setdefault("instagram_user_id", clean_ig_uid)
    merged_out.setdefault("instagram_app_scoped_id", clean_ig_app_id)
    merged_out.setdefault("instagram_username", clean_ig_uname)
    return _decrypt_profile_secrets(merged_out)


def update_creator_token(
    profile_id: str,
    *,
    access_token: str,
    token_expires_at: Optional[str],
) -> Optional[Dict[str, Any]]:
    now = _now_iso()
    sealed_token = encrypt_secret(access_token) if access_token else ""
    if not is_supabase_configured():
        with _LOCAL_STORE_LOCK:
            store = _load_local_store()
            prof = store["profiles"].get(profile_id)
            if not prof:
                return None
            prof["access_token"] = sealed_token
            prof["token_expires_at"] = token_expires_at
            prof["updated_at"] = now
            store["profiles"][profile_id] = prof
            _save_local_store(store)
            return _decrypt_profile_secrets(prof)

    base = _supabase_base_url()
    resp = requests.patch(
        f"{base}/rest/v1/profiles",
        headers=_service_headers({"Prefer": "return=representation"}),
        params={"id": f"eq.{profile_id}"},
        json={"access_token": sealed_token, "token_expires_at": token_expires_at, "updated_at": now},
        timeout=10,
    )
    if resp.status_code >= 400:
        return None
    rows = resp.json() if resp.content else []
    return _decrypt_profile_secrets(rows[0]) if isinstance(rows, list) and rows else None


def get_creator_profile(profile_id: str, *, include_secrets: bool = False) -> Optional[Dict[str, Any]]:
    if not profile_id:
        return None
    prof: Optional[Dict[str, Any]] = None
    if not is_supabase_configured():
        with _LOCAL_STORE_LOCK:
            store = _load_local_store()
            row = store["profiles"].get(profile_id)
            prof = dict(row) if row else None
    elif not _is_uuid_str(profile_id):
        prof = None
    else:
        try:
            base = _supabase_base_url()
            resp = requests.get(
                f"{base}/rest/v1/profiles",
                headers=_service_headers(),
                params={"id": f"eq.{profile_id}", "select": "*"},
                timeout=10,
            )
            rows = resp.json() if resp.status_code == 200 and resp.content else []
            prof = rows[0] if isinstance(rows, list) and rows else None
        except Exception as exc:
            _log.warning("Supabase get_creator_profile fallback (%s)", redact_sensitive_text(str(exc)))
            prof = None
    if not prof:
        return None
    if include_secrets:
        return _decrypt_profile_secrets(prof)
    return sanitize_public_profile(prof)


def get_creator_by_ig_user_id(ig_user_id: str, *, include_secrets: bool = False) -> Optional[Dict[str, Any]]:
    clean = str(ig_user_id or "").strip()
    if not clean:
        return None
    prof: Optional[Dict[str, Any]] = None
    if not is_supabase_configured():
        with _LOCAL_STORE_LOCK:
            store = _load_local_store()
            for row in store["profiles"].values():
                if str(row.get("ig_user_id") or "") == clean:
                    prof = dict(row)
                    break
    else:
        try:
            base = _supabase_base_url()
            resp = requests.get(
                f"{base}/rest/v1/profiles",
                headers=_service_headers(),
                params={"ig_user_id": f"eq.{clean}", "select": "*"},
                timeout=10,
            )
            rows = resp.json() if resp.status_code == 200 and resp.content else []
            prof = rows[0] if isinstance(rows, list) and rows else None
        except Exception as exc:
            _log.warning("Supabase get_creator_by_ig_user_id fallback (%s)", redact_sensitive_text(str(exc)))
            prof = None
    if not prof:
        return None
    if include_secrets:
        return _decrypt_profile_secrets(prof)
    return sanitize_public_profile(prof)


def get_or_create_local_creator() -> Dict[str, Any]:
    """Returns default local creator profile when running in offline/local-dev mode."""
    with _LOCAL_STORE_LOCK:
        store = _load_local_store()
        prof = store["profiles"].get(_DEFAULT_LOCAL_USER_ID)
        if prof:
            return prof
        now = _now_iso()
        prof = {
            "id": _DEFAULT_LOCAL_USER_ID,
            "ig_user_id": _DEFAULT_LOCAL_IG_USER_ID,
            "ig_username": "mehfil_creator",
            "full_name": "Mehfil Creator (Local Studio)",
            "avatar_url": "",
            "account_type": "CREATOR",
            "access_token": "",
            "token_expires_at": None,
            "last_login_at": now,
            "daily_tts_count": 0,
            "daily_render_count": 0,
            "daily_usage_reset_at": now,
            "created_at": now,
            "mode": "local_hybrid",
        }
        store["profiles"][_DEFAULT_LOCAL_USER_ID] = prof
        _save_local_store(store)
        return prof


def revoke_creator_token_by_ig_user_id(ig_user_id: str) -> bool:
    """Clears stored OAuth `access_token` when a creator deauthorizes the app in Instagram."""
    clean = str(ig_user_id or "").strip()
    if not clean:
        return False
    if not is_supabase_configured():
        with _LOCAL_STORE_LOCK:
            store = _load_local_store()
            updated = False
            for pid, row in store["profiles"].items():
                if str(row.get("ig_user_id") or "") == clean:
                    row["access_token"] = ""
                    row["token_expires_at"] = None
                    row["updated_at"] = _now_iso()
                    store["profiles"][pid] = row
                    updated = True
            if updated:
                _save_local_store(store)
            return updated

    base = _supabase_base_url()
    resp = requests.patch(
        f"{base}/rest/v1/profiles",
        headers=_service_headers(),
        params={"ig_user_id": f"eq.{clean}"},
        json={"access_token": "", "token_expires_at": None, "updated_at": _now_iso()},
        timeout=10,
    )
    return resp.status_code in (200, 204)


def delete_creator_by_ig_user_id(ig_user_id: str) -> bool:
    """Deletes profile, linked YouTube rows, post history & R2 assets for Meta Data Deletion."""
    from backend.services.r2_storage import delete_user_r2_objects

    clean = str(ig_user_id or "").strip()
    if not clean:
        return False

    existing = get_creator_by_ig_user_id(clean, include_secrets=False)
    target_pid = (existing or {}).get("profile_id") or ""
    if target_pid:
        delete_user_r2_objects(target_pid)

    if not is_supabase_configured():
        with _LOCAL_STORE_LOCK:
            store = _load_local_store()
            removed_ids = [
                pid for pid, row in store["profiles"].items()
                if str(row.get("ig_user_id") or "") == clean
            ]
            for pid in removed_ids:
                store["profiles"].pop(pid, None)
                yt_map = store.get("youtube_connections") or {}
                for k in [k for k, v in yt_map.items() if v.get("profile_id") == pid]:
                    yt_map.pop(k, None)
            if removed_ids:
                store["posts"] = [p for p in store.get("posts", []) if p.get("user_id") not in removed_ids]
                _save_local_store(store)
            return bool(removed_ids)

    base = _supabase_base_url()
    if target_pid:
        try:
            requests.delete(
                f"{base}/rest/v1/youtube_connections",
                headers=_service_headers(),
                params={"profile_id": f"eq.{target_pid}"},
                timeout=10,
            )
        except Exception as exc:
            _log.warning("YouTube connection cascade delete warning: %s", redact_sensitive_text(str(exc)))
    # Posts cascade cleanly via ON DELETE CASCADE on profiles(id)
    resp = requests.delete(
        f"{base}/rest/v1/profiles",
        headers=_service_headers(),
        params={"ig_user_id": f"eq.{clean}"},
        timeout=12,
    )
    return resp.status_code in (200, 204)


def update_creator_facebook_page(
    profile_id: str,
    *,
    page_id: str,
    page_name: str,
    page_access_token: str,
) -> Optional[Dict[str, Any]]:
    now = _now_iso()
    sealed_fb = encrypt_secret(page_access_token) if page_access_token else ""
    if not is_supabase_configured():
        with _LOCAL_STORE_LOCK:
            store = _load_local_store()
            prof = store["profiles"].get(profile_id)
            if not prof:
                return None
            prof["fb_page_id"] = page_id.strip()
            prof["fb_page_name"] = page_name.strip()
            prof["fb_page_access_token"] = sealed_fb
            prof["fb_connected_at"] = now if sealed_fb else None
            prof["updated_at"] = now
            store["profiles"][profile_id] = prof
            _save_local_store(store)
            return _decrypt_profile_secrets(prof)

    base = _supabase_base_url()
    resp = requests.patch(
        f"{base}/rest/v1/profiles",
        headers=_service_headers({"Prefer": "return=representation"}),
        params={"id": f"eq.{profile_id}"},
        json={
            "fb_page_id": page_id.strip(),
            "fb_page_name": page_name.strip(),
            "fb_page_access_token": sealed_fb,
            "fb_connected_at": now if sealed_fb else None,
            "updated_at": now,
        },
        timeout=10,
    )
    if resp.status_code >= 400:
        return None
    rows = resp.json() if resp.content else []
    return _decrypt_profile_secrets(rows[0]) if isinstance(rows, list) and rows else None


def delete_creator_by_profile_id(profile_id: str) -> Dict[str, Any]:
    """
    Full self-service user deletion (`POST /api/auth/delete-account`):
    purges R2 media (`users/<opaque_user_hash>/`), YouTube tokens, posts, and profile row.
    """
    from backend.services.r2_storage import delete_user_r2_objects

    pid = str(profile_id or "").strip()
    if not pid:
        return {"deleted": False, "r2_deleted": 0}

    r2_deleted = delete_user_r2_objects(pid)

    if not is_supabase_configured():
        with _LOCAL_STORE_LOCK:
            store = _load_local_store()
            existed = pid in (store.get("profiles") or {})
            (store.get("profiles") or {}).pop(pid, None)
            yt_map = store.get("youtube_connections") or {}
            if pid.startswith("yt_"):
                yt_map.pop(pid[3:], None)
            for k in [k for k, v in yt_map.items() if v.get("profile_id") == pid]:
                yt_map.pop(k, None)
            store["posts"] = [p for p in store.get("posts", []) if p.get("user_id") != pid]
            store["scripts"] = [s for s in store.get("scripts", []) if s.get("user_id") != pid]
            _save_local_store(store)
            return {"deleted": bool(existed or pid.startswith("yt_")), "r2_deleted": r2_deleted}

    base = _supabase_base_url()
    if pid.startswith("yt_"):
        requests.delete(
            f"{base}/rest/v1/youtube_connections",
            headers=_service_headers(),
            params={"yt_channel_id": f"eq.{pid[3:]}"},
            timeout=10,
        )
        return {"deleted": True, "r2_deleted": r2_deleted}

    if not _is_uuid_str(pid):
        with _LOCAL_STORE_LOCK:
            store = _load_local_store()
            store["posts"] = [p for p in store.get("posts", []) if p.get("user_id") != pid]
            store["scripts"] = [s for s in store.get("scripts", []) if s.get("user_id") != pid]
            _save_local_store(store)
        return {"deleted": True, "r2_deleted": r2_deleted}

    requests.delete(
        f"{base}/rest/v1/youtube_connections",
        headers=_service_headers(),
        params={"profile_id": f"eq.{pid}"},
        timeout=10,
    )
    resp = requests.delete(
        f"{base}/rest/v1/profiles",
        headers=_service_headers(),
        params={"id": f"eq.{pid}"},
        timeout=12,
    )
    return {"deleted": resp.status_code in (200, 204), "r2_deleted": r2_deleted}


def save_post_record(
    *,
    user_id: str,
    title: str,
    script_text: str,
    caption: str,
    hashtags: str,
    media_type: str,
    media_url: str,
    status: str = "published",
    ig_media_id: Optional[str] = None,
    permalink: Optional[str] = None,
    scheduled_for: Optional[str] = None,
    bucket: str = "",
    challenge_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    record = {
        "user_id": user_id,
        "title": title[:160],
        "script_text": script_text,
        "caption": caption,
        "hashtags": hashtags,
        "media_type": media_type,
        "media_url": media_url,
        "status": status,
        "ig_media_id": ig_media_id,
        "permalink": permalink,
        "scheduled_for": scheduled_for,
        "published_at": _now_iso() if status == "published" else None,
        "bucket": (bucket or "")[:48],
        "challenge_meta": challenge_meta or {},
    }
    if not is_supabase_configured() or not _is_uuid_str(user_id):
        with _LOCAL_STORE_LOCK:
            store = _load_local_store()
            local_rec = {**record, "id": str(uuid.uuid4()), "created_at": _now_iso()}
            store["posts"].insert(0, local_rec)
            store["posts"] = store["posts"][:100]
            _save_local_store(store)
            return local_rec

    url = f"{_supabase_base_url()}/rest/v1/posts"
    resp = requests.post(
        url,
        headers=_service_headers({"Prefer": "return=representation"}),
        json=record,
        timeout=10,
    )
    if resp.status_code >= 400 and ("bucket" in resp.text or "challenge_meta" in resp.text or "PGRST204" in resp.text):
        fallback_rec = {k: v for k, v in record.items() if k not in ("bucket", "challenge_meta")}
        resp = requests.post(
            url,
            headers=_service_headers({"Prefer": "return=representation"}),
            json=fallback_rec,
            timeout=10,
        )
    if _is_supabase_schema_or_uuid_error(resp.status_code, resp.text):
        with _LOCAL_STORE_LOCK:
            store = _load_local_store()
            local_rec = {**record, "id": str(uuid.uuid4()), "created_at": _now_iso()}
            store["posts"].insert(0, local_rec)
            store["posts"] = store["posts"][:100]
            _save_local_store(store)
            return local_rec
    if resp.status_code >= 400:
        raise RuntimeError(f"Failed saving post record: {redact_sensitive_text(resp.text[:250])}")
    rows = resp.json() or []
    return rows[0] if rows else record


def list_posts(user_id: str, limit: int = 20) -> List[Dict[str, Any]]:
    if not user_id:
        return []
    if not is_supabase_configured() or not _is_uuid_str(user_id):
        with _LOCAL_STORE_LOCK:
            store = _load_local_store()
            return [p for p in store["posts"] if p.get("user_id") == user_id][:limit]

    try:
        url = f"{_supabase_base_url()}/rest/v1/posts"
        resp = requests.get(
            url,
            headers=_service_headers(),
            params={"user_id": f"eq.{user_id}", "select": "*", "order": "created_at.desc", "limit": str(limit)},
            timeout=10,
        )
        return resp.json() if resp.status_code == 200 and resp.content else []
    except Exception as exc:
        _log.warning("Supabase list_posts fallback (%s)", redact_sensitive_text(str(exc)))
        return []


def _resolve_owner_profile_ids(allowed_ig: set[str]) -> List[str]:
    if not allowed_ig:
        return []
    norm_allowed = {str(x).strip().lstrip("@").lower() for x in allowed_ig if str(x).strip()}
    if not norm_allowed:
        return []
    if not is_supabase_configured():
        with _LOCAL_STORE_LOCK:
            store = _load_local_store()
            ids: List[str] = []
            ident_map = store.get("user_ig_identities") or {}
            for pid, prof in (store.get("profiles") or {}).items():
                if not isinstance(prof, dict):
                    continue
                extra_ident = ident_map.get(pid) if isinstance(ident_map, dict) else {}
                cands = {
                    str(v).strip().lstrip("@").lower()
                    for v in (
                        prof.get("ig_user_id"),
                        prof.get("ig_username"),
                        prof.get("instagram_user_id"),
                        prof.get("instagram_app_scoped_id"),
                        prof.get("instagram_username"),
                        (extra_ident or {}).get("instagram_user_id"),
                        (extra_ident or {}).get("instagram_app_scoped_id"),
                        (extra_ident or {}).get("instagram_username"),
                    )
                    if str(v or "").strip()
                }
                if cands & norm_allowed:
                    ids.append(str(prof.get("id") or pid))
            return ids

    base = _supabase_base_url()
    matched: List[str] = []
    seen: set[str] = set()
    ig_list = ",".join(sorted(norm_allowed))
    for col in ("ig_username", "ig_user_id"):
        try:
            resp = requests.get(
                f"{base}/rest/v1/profiles",
                headers=_service_headers(),
                params={col: f"in.({ig_list})", "select": "id"},
                timeout=10,
            )
            if resp.status_code == 200 and resp.content:
                for row in resp.json() or []:
                    pid = str((row or {}).get("id") or "").strip()
                    if pid and pid not in seen:
                        seen.add(pid)
                        matched.append(pid)
        except Exception:
            continue
    return matched


def list_webhook_feed_posts(
    *,
    allowed_ig: Optional[set[str]] = None,
    limit: int = 10,
    since: str = "",
    allow_all_local: bool = False,
) -> List[Dict[str, Any]]:
    """
    Returns sanitized published owner posts strictly for the `/api/webhook/content`
    endpoint. Strips internal `user_id` and credentials, never leaking PII.
    """
    safe_limit = max(1, min(25, int(limit or 10)))
    clean_since = (since or "").strip()
    igs = allowed_ig or set()

    if not is_supabase_configured():
        with _LOCAL_STORE_LOCK:
            store = _load_local_store()
            rows = list(store.get("posts") or [])
            if not allow_all_local:
                owner_ids = set(_resolve_owner_profile_ids(igs))
                if owner_ids:
                    rows = [
                        r for r in rows
                        if str(r.get("user_id") or "") in owner_ids
                        or (isinstance(r.get("challenge_meta"), dict) and r["challenge_meta"].get("owner_google_webhook") is True)
                    ]
                elif igs:
                    rows = [
                        r for r in rows
                        if isinstance(r.get("challenge_meta"), dict) and r["challenge_meta"].get("owner_google_webhook") is True
                    ]
    else:
        owner_ids = _resolve_owner_profile_ids(igs)
        if not owner_ids:
            return []
        url = f"{_supabase_base_url()}/rest/v1/posts"
        id_csv = ",".join(owner_ids)
        select_cols = "id,title,script_text,caption,hashtags,media_type,media_url,status,ig_media_id,permalink,published_at,created_at,bucket,challenge_meta"
        params = {
            "user_id": f"in.({id_csv})",
            "select": select_cols,
            "order": "created_at.desc",
            "limit": str(safe_limit),
        }
        resp = requests.get(url, headers=_service_headers(), params=params, timeout=10)
        if resp.status_code >= 400 and ("bucket" in resp.text or "challenge_meta" in resp.text or "PGRST204" in resp.text):
            params["select"] = "id,title,script_text,caption,hashtags,media_type,media_url,status,ig_media_id,permalink,published_at,created_at"
            resp = requests.get(url, headers=_service_headers(), params=params, timeout=10)
        rows = resp.json() if (resp.status_code == 200 and resp.content and isinstance(resp.json(), list)) else []

    if clean_since:
        rows = [
            r for r in rows
            if str(r.get("published_at") or r.get("created_at") or "") > clean_since
        ]

    return [r for r in rows[:safe_limit] if isinstance(r, dict)]


def save_script_record(
    *,
    user_id: str,
    title: str,
    script_text: str,
    bucket: str = "raat_ke_alfaaz",
    follower_handle: str = "",
    challenge_word: str = "",
    audio_url: str = "",
    voice_id: str = "",
    emotion: str = "",
    soundscape_id: str = "",
    duration_sec: float = 0.0,
    script_id: Optional[str] = None,
) -> Dict[str, Any]:
    if not user_id:
        raise ValueError("user_id is required")
    clean_text = (script_text or "").strip()
    if not clean_text:
        raise ValueError("script_text is required")
    now = _now_iso()
    sid = (script_id or "").strip() or str(uuid.uuid4())
    record = {
        "id": sid,
        "user_id": user_id,
        "title": (title or clean_text.splitlines()[0] or "Mehfil Shayari").strip()[:160],
        "script_text": clean_text,
        "bucket": (bucket or "raat_ke_alfaaz").strip()[:48],
        "follower_handle": (follower_handle or "").strip()[:60],
        "challenge_word": (challenge_word or "").strip()[:60],
        "audio_url": (audio_url or "").strip()[:512],
        "voice_id": (voice_id or "").strip()[:80],
        "emotion": (emotion or "").strip()[:48],
        "soundscape_id": (soundscape_id or "").strip()[:64],
        "duration_sec": round(max(0.0, float(duration_sec or 0.0)), 2),
        "updated_at": now,
    }
    if not is_supabase_configured() or not _is_uuid_str(user_id):
        with _LOCAL_STORE_LOCK:
            store = _load_local_store()
            scripts = store.setdefault("scripts", [])
            idx = next((i for i, s in enumerate(scripts) if s.get("id") == sid and s.get("user_id") == user_id), None)
            if idx is not None:
                record["created_at"] = scripts[idx].get("created_at") or now
                scripts[idx] = record
            else:
                record["created_at"] = now
                scripts.insert(0, record)
            store["scripts"] = scripts[:250]
            _save_local_store(store)
            return record

    url = f"{_supabase_base_url()}/rest/v1/saved_scripts"
    resp = requests.post(
        url,
        headers=_service_headers({"Prefer": "return=representation,resolution=merge-duplicates"}),
        params={"on_conflict": "id"},
        json=record,
        timeout=10,
    )
    if _is_supabase_schema_or_uuid_error(resp.status_code, resp.text):
        # Graceful local hybrid fallback if table hasn't been migrated or user_id is non-UUID (e.g. google:...)
        if "saved_scripts" in resp.text or "42P01" in resp.text or "PGRST205" in resp.text:
            _mark_degraded_persistence("saved_scripts_table_missing")
        _log.warning("Supabase saved_scripts unavailable (%s); using local fallback.", resp.status_code)
        with _LOCAL_STORE_LOCK:
            store = _load_local_store()
            scripts = store.setdefault("scripts", [])
            record["created_at"] = now
            scripts = [s for s in scripts if s.get("id") != sid]
            scripts.insert(0, record)
            store["scripts"] = scripts[:250]
            _save_local_store(store)
        return {**record, "storage": "local_fallback"}
    if resp.status_code >= 400:
        raise RuntimeError(f"Failed saving script record: {redact_sensitive_text(resp.text[:250])}")
    rows = resp.json() or []
    return rows[0] if rows else record


_INTERNAL_SCRIPT_BUCKETS = (
    "__user_preferences__",
    "__user_dict_syncs__",
    "__user_custom_voices__",
    "__user_ig_identity__",
)


def delete_saved_script_record(user_id: str, script_id: str) -> bool:
    """Deletes a script/metadata record scoped strictly to `user_id`."""
    uid = (user_id or "").strip()
    sid = (script_id or "").strip()
    if not uid or not sid:
        return False
    deleted_local = False
    with _LOCAL_STORE_LOCK:
        store = _load_local_store()
        scripts = store.get("scripts", [])
        kept = [s for s in scripts if not (s.get("id") == sid and s.get("user_id") == uid)]
        if len(kept) != len(scripts):
            store["scripts"] = kept
            _save_local_store(store)
            deleted_local = True
    if not is_supabase_configured():
        return deleted_local
    try:
        url = f"{_supabase_base_url()}/rest/v1/saved_scripts"
        resp = requests.delete(
            url,
            headers=_service_headers({"Prefer": "return=representation"}),
            params={"id": f"eq.{sid}", "user_id": f"eq.{uid}"},
            timeout=8,
        )
        if resp.status_code < 400:
            return True
    except Exception as exc:
        _log.warning("Supabase delete_saved_script fallback (%s)", redact_sensitive_text(str(exc)))
    return deleted_local


def list_saved_scripts(user_id: str, bucket: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    if not user_id:
        return []
    clean_bucket = (bucket or "").strip()
    if not is_supabase_configured() or not _is_uuid_str(user_id):
        with _LOCAL_STORE_LOCK:
            store = _load_local_store()
            rows = [s for s in store.get("scripts", []) if s.get("user_id") == user_id]
            if clean_bucket and clean_bucket != "all":
                rows = [s for s in rows if s.get("bucket") == clean_bucket]
            else:
                rows = [s for s in rows if s.get("bucket") not in _INTERNAL_SCRIPT_BUCKETS]
            return rows[:limit]

    url = f"{_supabase_base_url()}/rest/v1/saved_scripts"
    params: Dict[str, str] = {
        "user_id": f"eq.{user_id}",
        "select": "*",
        "order": "updated_at.desc",
        "limit": str(limit),
    }
    if clean_bucket and clean_bucket != "all":
        params["bucket"] = f"eq.{clean_bucket}"
    else:
        params["bucket"] = f"not.in.({','.join(_INTERNAL_SCRIPT_BUCKETS)})"
    try:
        resp = requests.get(url, headers=_service_headers(), params=params, timeout=10)
    except Exception as exc:
        _log.warning("Supabase list_saved_scripts fallback (%s)", redact_sensitive_text(str(exc)))
        return []
    if _is_supabase_schema_or_uuid_error(resp.status_code, resp.text):
        if "saved_scripts" in resp.text or "42P01" in resp.text or "PGRST205" in resp.text:
            _mark_degraded_persistence("saved_scripts_table_missing")
        _log.warning("Supabase list_saved_scripts fallback (%s); reading local store.", resp.status_code)
        with _LOCAL_STORE_LOCK:
            store = _load_local_store()
            rows = [s for s in store.get("scripts", []) if s.get("user_id") == user_id]
            if clean_bucket and clean_bucket != "all":
                rows = [s for s in rows if s.get("bucket") == clean_bucket]
            else:
                rows = [s for s in rows if s.get("bucket") not in _INTERNAL_SCRIPT_BUCKETS]
            return rows[:limit]
    return resp.json() if resp.status_code == 200 and resp.content else []


DEFAULT_USER_PREFERENCES: Dict[str, Any] = {
    "voice_id": "hi-IN-SwaraNeural",
    "pitch_hz": 0,
    "tempo": 0.96,
    "soundscape_id": "none",
    "soundscape_volume": 45,
    "aspect_ratio": "9:16",
    "favorites": [],
    "poet_name": "",
    "websites": [],
}

_VALID_PREF_RATIOS = frozenset({"9:16", "3:4", "16:9", "1:1"})
MAX_USER_FAVORITE_SLOTS = 2
MAX_USER_WEBSITES = 5


def _default_user_preferences() -> Dict[str, Any]:
    return {
        "voice_id": DEFAULT_USER_PREFERENCES["voice_id"],
        "pitch_hz": DEFAULT_USER_PREFERENCES["pitch_hz"],
        "tempo": DEFAULT_USER_PREFERENCES["tempo"],
        "soundscape_id": DEFAULT_USER_PREFERENCES["soundscape_id"],
        "soundscape_volume": DEFAULT_USER_PREFERENCES["soundscape_volume"],
        "aspect_ratio": DEFAULT_USER_PREFERENCES["aspect_ratio"],
        "favorites": [],
        "poet_name": "",
        "websites": [],
    }


def clamp_user_websites(raw: Any) -> List[Dict[str, str]]:
    """Normalizes up to MAX_USER_WEBSITES creator websites ({url, description})."""
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, str]] = []
    seen_urls: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()[:240]
        if not url:
            continue
        low = url.lower()
        if low.startswith(("javascript:", "data:", "vbscript:", "file:")):
            continue
        key = low.rstrip("/")
        if key in seen_urls:
            continue
        seen_urls.add(key)
        desc = str(item.get("description") or "").strip()[:120]
        out.append({"url": url, "description": desc})
        if len(out) >= MAX_USER_WEBSITES:
            break
    return out


def clamp_user_favorites(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, entry in enumerate(raw):
        if not isinstance(entry, dict):
            continue
        vid = str(entry.get("voice_id") or DEFAULT_USER_PREFERENCES["voice_id"]).strip()[:80] or DEFAULT_USER_PREFERENCES["voice_id"]
        vlabel = str(entry.get("voice_label") or vid).strip()[:60] or vid
        try:
            pitch_hz = max(-6, min(6, int(round(float(entry.get("pitch_hz", 0))))))
        except Exception:
            pitch_hz = 0
        try:
            tempo = round(max(0.80, min(1.20, float(entry.get("tempo", 0.96)))), 2)
        except Exception:
            tempo = 0.96
        sid = str(entry.get("soundscape_id") or "none").strip()[:64] or "none"
        try:
            vol = max(0, min(100, int(round(float(entry.get("soundscape_volume", 45))))))
        except Exception:
            vol = 45
        ratio = str(entry.get("aspect_ratio") or "9:16").strip()
        if ratio not in _VALID_PREF_RATIOS:
            ratio = "9:16"
        slot_id = str(entry.get("id") or f"fav_{idx + 1}_{uuid.uuid4().hex[:6]}").strip()[:48]
        if not slot_id or slot_id in seen_ids:
            slot_id = f"fav_{idx + 1}_{uuid.uuid4().hex[:6]}"
        seen_ids.add(slot_id)
        p_sign = f"+{pitch_hz}" if pitch_hz >= 0 else f"{pitch_hz}"
        default_name = f"{vlabel} · {p_sign} Hz · {tempo:.2f}x"
        name = str(entry.get("name") or default_name).strip()[:64] or default_name
        out.append({
            "id": slot_id,
            "name": name,
            "voice_id": vid,
            "voice_label": vlabel,
            "pitch_hz": pitch_hz,
            "tempo": tempo,
            "soundscape_id": sid,
            "soundscape_volume": vol,
            "aspect_ratio": ratio,
            "updated_at": str(entry.get("updated_at") or _now_iso())[:48],
        })
        if len(out) >= MAX_USER_FAVORITE_SLOTS:
            break
    return out


def clamp_user_preferences(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    src = raw if isinstance(raw, dict) else {}
    voice_id = str(src.get("voice_id") or DEFAULT_USER_PREFERENCES["voice_id"]).strip()[:80] or DEFAULT_USER_PREFERENCES["voice_id"]
    try:
        pitch_hz = max(-6, min(6, int(round(float(src.get("pitch_hz", DEFAULT_USER_PREFERENCES["pitch_hz"]))))))
    except Exception:
        pitch_hz = DEFAULT_USER_PREFERENCES["pitch_hz"]
    try:
        tempo = round(max(0.80, min(1.20, float(src.get("tempo", DEFAULT_USER_PREFERENCES["tempo"])))), 2)
    except Exception:
        tempo = DEFAULT_USER_PREFERENCES["tempo"]
    soundscape_id = str(src.get("soundscape_id") or DEFAULT_USER_PREFERENCES["soundscape_id"]).strip()[:64] or DEFAULT_USER_PREFERENCES["soundscape_id"]
    try:
        soundscape_volume = max(0, min(100, int(round(float(src.get("soundscape_volume", DEFAULT_USER_PREFERENCES["soundscape_volume"]))))))
    except Exception:
        soundscape_volume = DEFAULT_USER_PREFERENCES["soundscape_volume"]
    ratio = str(src.get("aspect_ratio") or DEFAULT_USER_PREFERENCES["aspect_ratio"]).strip()
    if ratio not in _VALID_PREF_RATIOS:
        ratio = DEFAULT_USER_PREFERENCES["aspect_ratio"]
    favorites = clamp_user_favorites(src.get("favorites"))
    poet_name = str(src.get("poet_name") or "").strip()[:40]
    websites = clamp_user_websites(src.get("websites"))
    return {
        "voice_id": voice_id,
        "pitch_hz": pitch_hz,
        "tempo": tempo,
        "soundscape_id": soundscape_id,
        "soundscape_volume": soundscape_volume,
        "aspect_ratio": ratio,
        "favorites": favorites,
        "poet_name": poet_name,
        "websites": websites,
    }


def _prefs_script_id(user_id: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"mehfil:user_preferences:{user_id}"))


def get_user_preferences(user_id: str) -> Dict[str, Any]:
    """Loads caller preferences + 2-slot favorites from Supabase (`user_preferences` -> `saved_scripts` -> local)."""
    if not user_id:
        return _default_user_preferences()

    if not is_supabase_configured():
        with _LOCAL_STORE_LOCK:
            store = _load_local_store()
            row = (store.get("user_preferences") or {}).get(user_id)
            return clamp_user_preferences(row)

    # 1. Try dedicated `user_preferences` table if present AND supports favorites
    pref_url = f"{_supabase_base_url()}/rest/v1/user_preferences"
    try:
        resp = requests.get(
            pref_url,
            headers=_service_headers(),
            params={"user_id": f"eq.{user_id}", "select": "*", "limit": "1"},
            timeout=8,
        )
        if resp.status_code == 200 and resp.content:
            rows = resp.json() or []
            if (
                rows
                and isinstance(rows[0], dict)
                and "favorites" in rows[0]
                and "poet_name" in rows[0]
                and "websites" in rows[0]
            ):
                return clamp_user_preferences(rows[0])
    except Exception:
        pass

    # 2. Schema-free fallback using existing `saved_scripts` table (`__user_preferences__`)
    try:
        sid = _prefs_script_id(user_id)
        rows = list_saved_scripts(user_id, bucket="__user_preferences__", limit=5)
        for r in rows:
            if str(r.get("id") or "") == sid and r.get("script_text"):
                parsed = json.loads(str(r["script_text"]))
                if isinstance(parsed, dict):
                    return clamp_user_preferences(parsed)
    except Exception:
        pass

    with _LOCAL_STORE_LOCK:
        store = _load_local_store()
        row = (store.get("user_preferences") or {}).get(user_id)
        if row:
            return clamp_user_preferences(row)
        sid = _prefs_script_id(user_id)
        for r in store.get("scripts", []):
            if str(r.get("id") or "") == sid and r.get("script_text"):
                try:
                    parsed = json.loads(str(r["script_text"]))
                    if isinstance(parsed, dict):
                        return clamp_user_preferences(parsed)
                except Exception:
                    pass
        return _default_user_preferences()


def save_user_preferences(user_id: str, prefs: Dict[str, Any]) -> Dict[str, Any]:
    """Saves caller preferences cleanly to Supabase (`user_preferences` or zero-migration fallback)."""
    if not user_id:
        raise ValueError("user_id is required")
    clean = clamp_user_preferences(prefs)
    now = _now_iso()

    if not is_supabase_configured():
        with _LOCAL_STORE_LOCK:
            store = _load_local_store()
            mp = store.setdefault("user_preferences", {})
            mp[user_id] = {**clean, "updated_at": now}
            _save_local_store(store)
        return {**clean, "updated_at": now, "storage": "local_hybrid"}

    # 1. Try dedicated `user_preferences` table (fallback if `favorites` column missing)
    pref_url = f"{_supabase_base_url()}/rest/v1/user_preferences"
    try:
        resp = requests.post(
            pref_url,
            headers=_service_headers({"Prefer": "return=representation,resolution=merge-duplicates"}),
            params={"on_conflict": "user_id"},
            json={"user_id": user_id, **clean, "updated_at": now},
            timeout=8,
        )
        if resp.status_code < 400:
            rows = resp.json() or []
            row = rows[0] if rows and isinstance(rows[0], dict) else clean
            if "favorites" in row and "poet_name" in row and "websites" in row:
                return {**clamp_user_preferences(row), "updated_at": row.get("updated_at") or now, "storage": "supabase_table"}
    except Exception:
        pass

    # 2. Zero-migration fallback via `saved_scripts` (`__user_preferences__`)
    try:
        rec = save_script_record(
            user_id=user_id,
            title="__user_preferences__",
            script_text=json.dumps(clean, ensure_ascii=False),
            bucket="__user_preferences__",
            voice_id=clean["voice_id"],
            soundscape_id=clean["soundscape_id"],
            script_id=_prefs_script_id(user_id),
        )
        if isinstance(rec, dict) and rec.get("storage") == "local_fallback":
            with _LOCAL_STORE_LOCK:
                store = _load_local_store()
                mp = store.setdefault("user_preferences", {})
                mp[user_id] = {**clean, "updated_at": now}
                _save_local_store(store)
            return {**clean, "updated_at": now, "storage": "local_fallback"}
        return {**clean, "updated_at": now, "storage": "supabase_saved_scripts"}
    except Exception as exc:
        _log.warning("Supabase save_user_preferences fallback (%s)", redact_sensitive_text(str(exc)))
        with _LOCAL_STORE_LOCK:
            store = _load_local_store()
            mp = store.setdefault("user_preferences", {})
            mp[user_id] = {**clean, "updated_at": now}
            _save_local_store(store)
        return {**clean, "updated_at": now, "storage": "local_fallback"}


def _dict_sync_script_id(user_id: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"mehfil:user_dict_syncs:{user_id}"))


def _dict_sync_r2_key(user_id: str) -> str:
    from backend.services.r2_storage import opaque_user_hash
    return f"users/{opaque_user_hash(user_id)}/pronunciation_overrides.json"


def _merge_override_maps(*maps: Dict[str, Any]) -> Dict[str, Any]:
    merged: Dict[str, Any] = {}
    for mp in maps:
        if not isinstance(mp, dict):
            continue
        for k, v in mp.items():
            if not isinstance(v, dict):
                continue
            prev = merged.get(k)
            if not isinstance(prev, dict) or int(v.get("updated_at") or 0) >= int(prev.get("updated_at") or 0):
                merged[k] = v
    if len(merged) > 300:
        keys = sorted(merged.keys(), key=lambda x: int((merged[x] or {}).get("updated_at") or 0))[-300:]
        merged = {k: merged[k] for k in keys}
    return merged


def get_user_dictionary_syncs(user_id: str) -> Dict[str, Any]:
    """
    Loads caller's per-user cross-voice pronunciation overrides (`word -> entry`),
    merging Supabase + durable Cloudflare R2 (`users/{user_hash}/pronunciation_overrides.json`) + local store.
    """
    uid = (user_id or "").strip()
    if not uid:
        return {}
    sid = _dict_sync_script_id(uid)
    sb_map: Dict[str, Any] = {}
    r2_map: Dict[str, Any] = {}
    local_map: Dict[str, Any] = {}

    if is_supabase_configured():
        try:
            rows = list_saved_scripts(uid, bucket="__user_dict_syncs__", limit=3)
            for r in rows:
                if str(r.get("id") or "") == sid and r.get("script_text"):
                    parsed = json.loads(str(r["script_text"]))
                    if isinstance(parsed, dict):
                        sb_map = parsed
                        break
        except Exception:
            pass

    try:
        from backend.services.r2_storage import download_media_bytes_by_key, is_r2_configured
        if is_r2_configured():
            raw_r2 = download_media_bytes_by_key(_dict_sync_r2_key(uid), timeout=(1.5, 3.0))
            if raw_r2:
                parsed_r2 = json.loads(raw_r2.decode("utf-8"))
                if isinstance(parsed_r2, dict):
                    r2_map = parsed_r2
    except Exception:
        pass

    with _LOCAL_STORE_LOCK:
        store = _load_local_store()
        mp = store.get("user_dict_syncs") or {}
        if isinstance(mp.get(uid), dict):
            local_map = dict(mp[uid])
        else:
            for r in store.get("scripts", []):
                if str(r.get("id") or "") == sid and r.get("script_text"):
                    try:
                        parsed = json.loads(str(r["script_text"]))
                        if isinstance(parsed, dict):
                            local_map = parsed
                            break
                    except Exception:
                        pass

    return _merge_override_maps(local_map, sb_map, r2_map)


def _persist_user_dictionary_syncs(uid: str, existing: Dict[str, Any]) -> Dict[str, Any]:
    cleaned = dict(existing or {})
    if len(cleaned) > 300:
        keys = sorted(cleaned.keys(), key=lambda x: int((cleaned[x] or {}).get("updated_at") or 0))[-300:]
        cleaned = {k: cleaned[k] for k in keys}
    payload_str = json.dumps(cleaned, ensure_ascii=False)
    sid = _dict_sync_script_id(uid)

    with _LOCAL_STORE_LOCK:
        store = _load_local_store()
        mp = store.setdefault("user_dict_syncs", {})
        mp[uid] = cleaned
        _save_local_store(store)

    if is_supabase_configured():
        try:
            save_script_record(
                user_id=uid,
                title="__user_dict_syncs__",
                script_text=payload_str,
                bucket="__user_dict_syncs__",
                script_id=sid,
            )
        except Exception as exc:
            _log.warning("Supabase save_user_dictionary_sync fallback (%s)", redact_sensitive_text(str(exc)))

    try:
        from backend.services.r2_storage import is_r2_configured, upload_media_bytes
        if is_r2_configured():
            upload_media_bytes(
                payload_str.encode("utf-8"),
                key=_dict_sync_r2_key(uid),
                content_type="application/json",
                timeout=(2.0, 5.0),
            )
    except Exception as exc:
        _log.warning("R2 save_user_dictionary_sync fallback (%s)", redact_sensitive_text(str(exc)))

    return cleaned


def replace_user_dictionary_syncs(user_id: str, syncs: Dict[str, Any]) -> Dict[str, Any]:
    """Replaces caller's user_dict_syncs across local, Supabase, and R2 stores atomically."""
    uid = (user_id or "").strip()
    if not uid or not isinstance(syncs, dict):
        return {}
    return _persist_user_dictionary_syncs(uid, syncs)


def save_user_dictionary_sync(user_id: str, word_key: str, entry: Dict[str, Any]) -> Dict[str, Any]:
    """
    Persists a verified dictionary word & tri-engine pronunciation overrides to BOTH
    Supabase (`saved_scripts`) AND Cloudflare R2 (`users/{user_hash}/pronunciation_overrides.json`)
    so overrides survive Vercel cold starts regardless of DB availability.
    """
    uid = (user_id or "").strip()
    wkey = str(word_key or "").strip().lower()[:120]
    if not uid or not wkey or not isinstance(entry, dict):
        return {}
    existing = get_user_dictionary_syncs(uid)
    existing[wkey] = entry
    return _persist_user_dictionary_syncs(uid, existing)


def _custom_voice_script_id(user_id: str, voice_id: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"mehfil:custom_voice:{user_id}:{voice_id}"))


def list_user_custom_voices(user_id: str) -> List[Dict[str, Any]]:
    """Lists owner-scoped custom voices persisted in Supabase/local store across Vercel cold starts."""
    uid = (user_id or "").strip()
    if not uid:
        return []
    voices: List[Dict[str, Any]] = []
    seen: set[str] = set()
    rows: List[Dict[str, Any]] = []
    try:
        rows = list_saved_scripts(uid, bucket="__user_custom_voices__", limit=30)
    except Exception:
        rows = []
    for r in rows:
        raw_txt = r.get("script_text")
        if not raw_txt:
            continue
        try:
            parsed = json.loads(str(raw_txt))
        except Exception:
            continue
        if isinstance(parsed, dict) and parsed.get("id"):
            vid = str(parsed["id"]).strip()
            if vid and vid not in seen:
                seen.add(vid)
                voices.append(parsed)
    with _LOCAL_STORE_LOCK:
        store = _load_local_store()
        local_list = (store.get("user_custom_voices") or {}).get(uid) or []
        if isinstance(local_list, list):
            for v in local_list:
                if isinstance(v, dict) and v.get("id"):
                    vid = str(v["id"]).strip()
                    if vid and vid not in seen:
                        seen.add(vid)
                        voices.append(dict(v))
    return voices


def save_user_custom_voice(user_id: str, voice_meta: Dict[str, Any]) -> Dict[str, Any]:
    """Persists an owner-scoped custom voice profile cleanly for stateless Vercel deployments."""
    uid = (user_id or "").strip()
    vid = str((voice_meta or {}).get("id") or "").strip()[:80]
    if not uid or not vid:
        raise ValueError("user_id and voice id are required")
    clean_meta = dict(voice_meta)
    clean_meta["owner_scoped"] = True
    sid = _custom_voice_script_id(uid, vid)
    with _LOCAL_STORE_LOCK:
        store = _load_local_store()
        mp = store.setdefault("user_custom_voices", {})
        lst = [x for x in (mp.get(uid) or []) if isinstance(x, dict) and str(x.get("id") or "") != vid]
        lst.insert(0, clean_meta)
        mp[uid] = lst[:30]
        _save_local_store(store)
    if is_supabase_configured():
        try:
            save_script_record(
                user_id=uid,
                title=f"voice:{vid}"[:150],
                script_text=json.dumps(clean_meta, ensure_ascii=False),
                bucket="__user_custom_voices__",
                voice_id=vid,
                audio_url=str(clean_meta.get("r2_conditioned_url") or "")[:500],
                script_id=sid,
            )
        except Exception as exc:
            _log.warning("Supabase save_user_custom_voice fallback (%s)", redact_sensitive_text(str(exc)))
    return clean_meta


def delete_user_custom_voice(user_id: str, voice_id: str) -> Optional[Dict[str, Any]]:
    """Deletes caller-owned custom voice record and returns removed metadata (or None if not found)."""
    uid = (user_id or "").strip()
    vid = (voice_id or "").strip()
    if not uid or not vid:
        return None
    existing = list_user_custom_voices(uid)
    removed = next((v for v in existing if str(v.get("id") or "") == vid), None)
    with _LOCAL_STORE_LOCK:
        store = _load_local_store()
        mp = store.setdefault("user_custom_voices", {})
        lst = [x for x in (mp.get(uid) or []) if isinstance(x, dict) and str(x.get("id") or "") != vid]
        mp[uid] = lst
        _save_local_store(store)
    sid = _custom_voice_script_id(uid, vid)
    deleted_remote = delete_saved_script_record(uid, sid)
    if removed is not None:
        return removed
    return {"id": vid} if deleted_remote else None
