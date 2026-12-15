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
import os
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import requests

from backend.config import DATA_DIR

_LOCAL_STORE_LOCK = threading.RLock()
_LOCAL_STORE_PATH = DATA_DIR / "saas_local_store.json"
_DEFAULT_LOCAL_USER_ID = "00000000-0000-4000-8000-000000000001"
_DEFAULT_LOCAL_IG_USER_ID = "local_mehfil_creator"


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
        "has_service_role": bool(_env("SUPABASE_SERVICE_ROLE_KEY")),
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


def _load_local_store() -> Dict[str, Any]:
    with _LOCAL_STORE_LOCK:
        if _LOCAL_STORE_PATH.exists():
            try:
                data = json.loads(_LOCAL_STORE_PATH.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    data.setdefault("profiles", {})
                    data.setdefault("posts", [])
                    return data
            except Exception:
                pass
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
        }
        _LOCAL_STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
        _LOCAL_STORE_PATH.write_text(json.dumps(default_store, indent=2, ensure_ascii=False), encoding="utf-8")
        return default_store


def _save_local_store(store: Dict[str, Any]) -> None:
    with _LOCAL_STORE_LOCK:
        _LOCAL_STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
        _LOCAL_STORE_PATH.write_text(json.dumps(store, indent=2, ensure_ascii=False), encoding="utf-8")


def sanitize_public_profile(profile: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """
    Returns strictly public-safe creator fields.
    NEVER exposes `access_token` or private internal credentials.
    """
    if not profile:
        return None
    return {
        "profile_id": str(profile.get("id") or profile.get("profile_id") or ""),
        "ig_user_id": str(profile.get("ig_user_id") or ""),
        "ig_username": str(profile.get("ig_username") or "").lstrip("@"),
        "full_name": str(profile.get("full_name") or ""),
        "avatar_url": str(profile.get("avatar_url") or ""),
        "account_type": str(profile.get("account_type") or ""),
        "token_expires_at": profile.get("token_expires_at"),
        "last_login_at": profile.get("last_login_at"),
        "free_tier": True,
        "ig_connected": bool(profile.get("access_token") and profile.get("ig_user_id")),
    }


def upsert_instagram_creator(
    *,
    ig_user_id: str,
    ig_username: str,
    full_name: str = "",
    avatar_url: str = "",
    account_type: str = "",
    access_token: str,
    token_expires_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Upserts an Instagram creator profile cleanly by unique `ig_user_id`."""
    clean_ig_id = str(ig_user_id or "").strip()
    if not clean_ig_id:
        raise ValueError("ig_user_id is required.")
    clean_username = str(ig_username or clean_ig_id).strip().lstrip("@")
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
                "full_name": (full_name or prev.get("full_name") or clean_username).strip(),
                "avatar_url": (avatar_url or prev.get("avatar_url") or "").strip(),
                "account_type": (account_type or prev.get("account_type") or "CREATOR").strip(),
                "access_token": access_token,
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
            return record

    base = _supabase_base_url()
    # Look up existing UUID if already present
    existing = get_creator_by_ig_user_id(clean_ig_id, include_secrets=True)
    pid = str(existing["id"]) if existing and existing.get("id") else _profile_uuid_for_ig_user(clean_ig_id)
    payload = {
        "id": pid,
        "ig_user_id": clean_ig_id,
        "ig_username": clean_username,
        "full_name": (full_name or clean_username).strip(),
        "avatar_url": (avatar_url or "").strip(),
        "account_type": (account_type or "").strip(),
        "access_token": access_token,
        "token_expires_at": token_expires_at,
        "last_login_at": now,
    }
    resp = requests.post(
        f"{base}/rest/v1/profiles",
        headers=_service_headers({"Prefer": "return=representation,resolution=merge-duplicates"}),
        params={"on_conflict": "ig_user_id"},
        json=payload,
        timeout=12,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"Failed saving Instagram creator profile in Supabase: {resp.text[:250]}")
    rows = resp.json() if resp.content else []
    return rows[0] if isinstance(rows, list) and rows else payload


def update_creator_token(
    profile_id: str,
    *,
    access_token: str,
    token_expires_at: Optional[str],
) -> Optional[Dict[str, Any]]:
    now = _now_iso()
    if not is_supabase_configured():
        store = _load_local_store()
        prof = store["profiles"].get(profile_id)
        if not prof:
            return None
        prof["access_token"] = access_token
        prof["token_expires_at"] = token_expires_at
        prof["updated_at"] = now
        store["profiles"][profile_id] = prof
        _save_local_store(store)
        return prof

    base = _supabase_base_url()
    resp = requests.patch(
        f"{base}/rest/v1/profiles",
        headers=_service_headers({"Prefer": "return=representation"}),
        params={"id": f"eq.{profile_id}"},
        json={"access_token": access_token, "token_expires_at": token_expires_at, "updated_at": now},
        timeout=10,
    )
    if resp.status_code >= 400:
        return None
    rows = resp.json() if resp.content else []
    return rows[0] if isinstance(rows, list) and rows else None


def get_creator_profile(profile_id: str, *, include_secrets: bool = False) -> Optional[Dict[str, Any]]:
    if not profile_id:
        return None
    prof: Optional[Dict[str, Any]] = None
    if not is_supabase_configured():
        store = _load_local_store()
        prof = store["profiles"].get(profile_id)
    else:
        base = _supabase_base_url()
        resp = requests.get(
            f"{base}/rest/v1/profiles",
            headers=_service_headers(),
            params={"id": f"eq.{profile_id}", "select": "*"},
            timeout=10,
        )
        rows = resp.json() if resp.status_code == 200 and resp.content else []
        prof = rows[0] if isinstance(rows, list) and rows else None
    if not prof:
        return None
    if include_secrets:
        return prof
    return sanitize_public_profile(prof)


def get_creator_by_ig_user_id(ig_user_id: str, *, include_secrets: bool = False) -> Optional[Dict[str, Any]]:
    clean = str(ig_user_id or "").strip()
    if not clean:
        return None
    prof: Optional[Dict[str, Any]] = None
    if not is_supabase_configured():
        store = _load_local_store()
        for row in store["profiles"].values():
            if str(row.get("ig_user_id") or "") == clean:
                prof = row
                break
    else:
        base = _supabase_base_url()
        resp = requests.get(
            f"{base}/rest/v1/profiles",
            headers=_service_headers(),
            params={"ig_user_id": f"eq.{clean}", "select": "*"},
            timeout=10,
        )
        rows = resp.json() if resp.status_code == 200 and resp.content else []
        prof = rows[0] if isinstance(rows, list) and rows else None
    if not prof:
        return None
    if include_secrets:
        return prof
    return sanitize_public_profile(prof)


def get_or_create_local_creator() -> Dict[str, Any]:
    """Returns default local creator profile when running in offline/local-dev mode."""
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
    """Deletes profile + post history for Meta Data Deletion Compliance callback."""
    clean = str(ig_user_id or "").strip()
    if not clean:
        return False
    if not is_supabase_configured():
        store = _load_local_store()
        removed_ids = [
            pid for pid, row in store["profiles"].items()
            if str(row.get("ig_user_id") or "") == clean
        ]
        for pid in removed_ids:
            store["profiles"].pop(pid, None)
        if removed_ids:
            store["posts"] = [p for p in store.get("posts", []) if p.get("user_id") not in removed_ids]
            _save_local_store(store)
        return bool(removed_ids)

    base = _supabase_base_url()
    # Posts cascade cleanly via ON DELETE CASCADE on profiles(id)
    resp = requests.delete(
        f"{base}/rest/v1/profiles",
        headers=_service_headers(),
        params={"ig_user_id": f"eq.{clean}"},
        timeout=12,
    )
    return resp.status_code in (200, 204)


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
    }
    if not is_supabase_configured():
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
    if resp.status_code >= 400:
        raise RuntimeError(f"Failed saving post record: {resp.text[:250]}")
    rows = resp.json() or []
    return rows[0] if rows else record


def list_posts(user_id: str, limit: int = 20) -> List[Dict[str, Any]]:
    if not user_id:
        return []
    if not is_supabase_configured():
        store = _load_local_store()
        return [p for p in store["posts"] if p.get("user_id") == user_id][:limit]

    url = f"{_supabase_base_url()}/rest/v1/posts"
    resp = requests.get(
        url,
        headers=_service_headers(),
        params={"user_id": f"eq.{user_id}", "select": "*", "order": "created_at.desc", "limit": str(limit)},
        timeout=10,
    )
    return resp.json() if resp.status_code == 200 and resp.content else []
