"""
Mehfil Voice Studio - Supabase Auth, Credit Wallet & PostgreSQL REST/RPC Service
===============================================================================
Handles multi-user authentication (Email + Google OAuth), JWT verification,
atomic credit deductions (deduct_credit RPC), idempotent payment credits,
connected Meta social accounts, and published post history.

When SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY are not yet configured, operates
in Hybrid Local Studio mode backed by DATA_DIR/saas_local_store.json so existing
voice synthesis, tests, and local UI workflows run without errors.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

import requests

from backend.config import DATA_DIR

_LOCAL_STORE_LOCK = threading.Lock()
_LOCAL_STORE_PATH = DATA_DIR / "saas_local_store.json"
_DEFAULT_LOCAL_USER_ID = "00000000-0000-4000-8000-000000000001"


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _supabase_base_url() -> str:
    raw = _env("SUPABASE_URL").rstrip("/")
    for suffix in ("/rest/v1", "/auth/v1"):
        if raw.lower().endswith(suffix):
            raw = raw[: -len(suffix)].rstrip("/")
    return raw


def is_supabase_configured() -> bool:
    return bool(_supabase_base_url() and _env("SUPABASE_ANON_KEY") and _env("SUPABASE_SERVICE_ROLE_KEY"))


def get_supabase_public_config() -> Dict[str, Any]:
    return {
        "configured": is_supabase_configured(),
        "url": _supabase_base_url(),
        "has_anon_key": bool(_env("SUPABASE_ANON_KEY")),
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


def _anon_headers(bearer_token: Optional[str] = None) -> Dict[str, str]:
    anon = _env("SUPABASE_ANON_KEY")
    headers = {
        "apikey": anon,
        "Content-Type": "application/json",
    }
    if bearer_token:
        headers["Authorization"] = f"Bearer {bearer_token}"
    return headers


def _load_local_store() -> Dict[str, Any]:
    with _LOCAL_STORE_LOCK:
        if _LOCAL_STORE_PATH.exists():
            try:
                data = json.loads(_LOCAL_STORE_PATH.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    data.setdefault("profiles", {})
                    data.setdefault("social_accounts", {})
                    data.setdefault("posts", [])
                    data.setdefault("transactions", {})
                    return data
            except Exception:
                pass
        default_store = {
            "profiles": {
                _DEFAULT_LOCAL_USER_ID: {
                    "id": _DEFAULT_LOCAL_USER_ID,
                    "email": "creator@mehfilvoicestudio.com",
                    "full_name": "Mehfil Creator (Local Mode)",
                    "plan": "free",
                    "credits": 5,
                    "pro_expires_at": None,
                    "created_at": _now_iso(),
                    "mode": "local_hybrid",
                }
            },
            "social_accounts": {},
            "posts": [],
            "transactions": {},
        }
        _LOCAL_STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
        _LOCAL_STORE_PATH.write_text(json.dumps(default_store, indent=2, ensure_ascii=False), encoding="utf-8")
        return default_store


def _save_local_store(store: Dict[str, Any]) -> None:
    with _LOCAL_STORE_LOCK:
        _LOCAL_STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
        _LOCAL_STORE_PATH.write_text(json.dumps(store, indent=2, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------------------
# Auth Operations
# ---------------------------------------------------------------------------

def signup_with_email(email: str, password: str, full_name: str = "") -> Dict[str, Any]:
    email_clean = (email or "").strip().lower()
    if not email_clean or "@" not in email_clean:
        raise ValueError("Valid email address is required.")
    if len(password or "") < 6:
        raise ValueError("Password must be at least 6 characters.")

    if not is_supabase_configured():
        store = _load_local_store()
        for prof in store["profiles"].values():
            if (prof.get("email") or "").lower() == email_clean:
                raise ValueError("Account with this email already exists in local studio.")
        uid = str(uuid.uuid4())
        profile = {
            "id": uid,
            "email": email_clean,
            "full_name": full_name.strip() or email_clean.split("@")[0],
            "plan": "free",
            "credits": 5,
            "pro_expires_at": None,
            "created_at": _now_iso(),
            "mode": "local_hybrid",
        }
        store["profiles"][uid] = profile
        _save_local_store(store)
        return {
            "success": True,
            "access_token": f"local-studio-token:{uid}",
            "refresh_token": "",
            "user": {"id": uid, "email": email_clean},
            "profile": profile,
            "requires_email_confirmation": False,
        }

    url = f"{_supabase_base_url()}/auth/v1/signup"
    resp = requests.post(
        url,
        headers=_anon_headers(),
        json={"email": email_clean, "password": password, "data": {"full_name": full_name.strip()}},
        timeout=15,
    )
    payload = resp.json() if resp.content else {}
    if resp.status_code >= 400:
        raise ValueError(payload.get("msg") or payload.get("error_description") or payload.get("error") or "Signup failed.")

    user = payload.get("user") or {}
    access_token = payload.get("access_token") or (payload.get("session") or {}).get("access_token") or ""
    profile = None
    if user.get("id"):
        profile = ensure_profile(user["id"], email=email_clean, full_name=full_name)
    return {
        "success": True,
        "access_token": access_token,
        "refresh_token": payload.get("refresh_token") or (payload.get("session") or {}).get("refresh_token") or "",
        "user": user,
        "profile": profile,
        "requires_email_confirmation": not bool(access_token),
    }


def login_with_email(email: str, password: str) -> Dict[str, Any]:
    email_clean = (email or "").strip().lower()
    if not email_clean or not password:
        raise ValueError("Email and password are required.")

    if not is_supabase_configured():
        store = _load_local_store()
        for uid, prof in store["profiles"].items():
            if (prof.get("email") or "").lower() == email_clean:
                return {
                    "success": True,
                    "access_token": f"local-studio-token:{uid}",
                    "refresh_token": "",
                    "user": {"id": uid, "email": email_clean},
                    "profile": prof,
                }
        uid = _DEFAULT_LOCAL_USER_ID
        prof = store["profiles"].get(uid)
        return {
            "success": True,
            "access_token": f"local-studio-token:{uid}",
            "refresh_token": "",
            "user": {"id": uid, "email": prof.get("email") if prof else email_clean},
            "profile": prof,
        }

    url = f"{_supabase_base_url()}/auth/v1/token?grant_type=password"
    resp = requests.post(
        url,
        headers=_anon_headers(),
        json={"email": email_clean, "password": password},
        timeout=15,
    )
    payload = resp.json() if resp.content else {}
    if resp.status_code >= 400:
        raise ValueError(payload.get("error_description") or payload.get("msg") or "Invalid email or password.")

    user = payload.get("user") or {}
    profile = ensure_profile(user["id"], email=user.get("email") or email_clean) if user.get("id") else None
    return {
        "success": True,
        "access_token": payload.get("access_token", ""),
        "refresh_token": payload.get("refresh_token", ""),
        "user": user,
        "profile": profile,
    }


def get_google_oauth_url(redirect_to: str) -> str:
    if not is_supabase_configured():
        raise RuntimeError("Supabase URL and keys must be configured in .env.local for Google OAuth.")
    params = urlencode({"provider": "google", "redirect_to": redirect_to})
    return f"{_supabase_base_url()}/auth/v1/authorize?{params}"


def verify_access_token(authorization_header: Optional[str]) -> Optional[Dict[str, Any]]:
    """
    Validates `Authorization: Bearer <token>` and returns user + profile.
    In unconfigured local/hybrid mode, falls back cleanly to the default local studio creator.
    """
    token = ""
    if authorization_header and authorization_header.lower().startswith("bearer "):
        token = authorization_header[7:].strip()

    if not is_supabase_configured():
        store = _load_local_store()
        if token.startswith("local-studio-token:"):
            uid = token.split(":", 1)[1].strip() or _DEFAULT_LOCAL_USER_ID
        else:
            uid = _DEFAULT_LOCAL_USER_ID
        prof = store["profiles"].get(uid) or store["profiles"].get(_DEFAULT_LOCAL_USER_ID)
        if not prof:
            prof = {
                "id": _DEFAULT_LOCAL_USER_ID,
                "email": "creator@mehfilvoicestudio.com",
                "full_name": "Mehfil Creator (Local Mode)",
                "plan": "free",
                "credits": 5,
                "pro_expires_at": None,
                "mode": "local_hybrid",
            }
            store["profiles"][_DEFAULT_LOCAL_USER_ID] = prof
            _save_local_store(store)
        return prof

    if not token:
        return None

    url = f"{_supabase_base_url()}/auth/v1/user"
    try:
        resp = requests.get(url, headers=_anon_headers(bearer_token=token), timeout=10)
    except requests.RequestException:
        return None
    if resp.status_code != 200:
        return None
    user = resp.json() if resp.content else {}
    uid = user.get("id")
    if not uid:
        return None
    meta = user.get("user_metadata") or {}
    return ensure_profile(uid, email=user.get("email") or "", full_name=meta.get("full_name") or meta.get("name") or "")


# ---------------------------------------------------------------------------
# Profiles & Credit Wallet
# ---------------------------------------------------------------------------

def ensure_profile(user_id: str, email: str = "", full_name: str = "") -> Dict[str, Any]:
    if not is_supabase_configured():
        store = _load_local_store()
        if user_id not in store["profiles"]:
            store["profiles"][user_id] = {
                "id": user_id,
                "email": email,
                "full_name": full_name,
                "plan": "free",
                "credits": 5,
                "pro_expires_at": None,
                "created_at": _now_iso(),
                "mode": "local_hybrid",
            }
            _save_local_store(store)
        return store["profiles"][user_id]

    base = _supabase_base_url()
    sel = requests.get(
        f"{base}/rest/v1/profiles",
        headers=_service_headers(),
        params={"id": f"eq.{user_id}", "select": "*"},
        timeout=10,
    )
    if sel.status_code == 200:
        rows = sel.json() or []
        if rows:
            return rows[0]

    ins = requests.post(
        f"{base}/rest/v1/profiles",
        headers=_service_headers({"Prefer": "return=representation,resolution=merge-duplicates"}),
        json={
            "id": user_id,
            "email": email,
            "full_name": full_name,
            "plan": "free",
            "credits": 5,
        },
        timeout=10,
    )
    if ins.status_code in (200, 201) and ins.content:
        rows = ins.json()
        if isinstance(rows, list) and rows:
            return rows[0]
    return {"id": user_id, "email": email, "full_name": full_name, "plan": "free", "credits": 5}


def get_wallet(user_id: str) -> Dict[str, Any]:
    prof = ensure_profile(user_id)
    plan = (prof.get("plan") or "free").lower()
    pro_expires_at = prof.get("pro_expires_at")
    is_pro_active = False
    if plan == "pro":
        if not pro_expires_at:
            is_pro_active = True
        else:
            try:
                exp_dt = datetime.fromisoformat(str(pro_expires_at).replace("Z", "+00:00"))
                is_pro_active = exp_dt > datetime.now(timezone.utc)
            except Exception:
                is_pro_active = True
    return {
        "user_id": user_id,
        "email": prof.get("email", ""),
        "full_name": prof.get("full_name", ""),
        "plan": "pro" if is_pro_active else "free",
        "credits": int(prof.get("credits", 0)),
        "is_pro_active": is_pro_active,
        "pro_expires_at": pro_expires_at,
        "supabase_configured": is_supabase_configured(),
        "mode": "supabase" if is_supabase_configured() else "local_hybrid",
    }


def deduct_credit(user_id: str, amount: int = 1, reason: str = "export") -> Dict[str, Any]:
    """Atomically deducts credits (pro plan bypasses depletion; rejects negative balance)."""
    if amount <= 0:
        return {"success": True, "remaining_credits": get_wallet(user_id)["credits"], "plan": get_wallet(user_id)["plan"]}

    if not is_supabase_configured():
        store = _load_local_store()
        prof = store["profiles"].get(user_id)
        if not prof:
            return {"success": False, "remaining_credits": 0, "plan": "free", "message": "Profile not found"}
        if (prof.get("plan") or "free") == "pro":
            return {"success": True, "remaining_credits": int(prof.get("credits", 0)), "plan": "pro", "message": "Pro plan active"}
        current = int(prof.get("credits", 0))
        if current < amount:
            return {"success": False, "remaining_credits": current, "plan": "free", "message": "Insufficient credits"}
        prof["credits"] = current - amount
        _save_local_store(store)
        return {
            "success": True,
            "remaining_credits": prof["credits"],
            "plan": prof.get("plan", "free"),
            "message": f"Deducted {amount} credit for {reason}",
        }

    url = f"{_supabase_base_url()}/rest/v1/rpc/deduct_credit"
    resp = requests.post(
        url,
        headers=_service_headers(),
        json={"user_uuid": user_id, "amount": amount},
        timeout=10,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"Supabase deduct_credit RPC failed: {resp.text[:250]}")
    data = resp.json()
    row = data[0] if isinstance(data, list) and data else (data if isinstance(data, dict) else {})
    return {
        "success": bool(row.get("success", False)),
        "remaining_credits": int(row.get("remaining_credits", 0)),
        "plan": row.get("plan", "free"),
        "message": row.get("message", ""),
    }


def set_local_demo_plan(user_id: str, plan: str, credits: Optional[int] = None) -> Dict[str, Any]:
    """Local hybrid testing helper (only enabled when Supabase is unconfigured)."""
    if is_supabase_configured():
        raise RuntimeError("Demo plan switching is disabled in production Supabase mode.")
    store = _load_local_store()
    prof = ensure_profile(user_id)
    prof["plan"] = "pro" if plan == "pro" else "free"
    if credits is not None:
        prof["credits"] = max(0, int(credits))
    store["profiles"][user_id] = prof
    _save_local_store(store)
    return get_wallet(user_id)


def apply_payment_credit(
    *,
    user_id: str,
    gateway: str,
    gateway_payment_id: str,
    amount_paid: float,
    currency: str,
    credits_added: int,
    plan_granted: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Idempotently records payment and adds credits / Pro subscription."""
    if not gateway_payment_id:
        raise ValueError("gateway_payment_id is required for idempotency.")

    if not is_supabase_configured():
        store = _load_local_store()
        if gateway_payment_id in store["transactions"]:
            prof = ensure_profile(user_id)
            return {
                "applied": False,
                "already_processed": True,
                "new_credits": int(prof.get("credits", 0)),
                "new_plan": prof.get("plan", "free"),
            }
        prof = ensure_profile(user_id)
        prof["credits"] = int(prof.get("credits", 0)) + max(0, int(credits_added))
        if plan_granted == "pro":
            prof["plan"] = "pro"
            prof["pro_expires_at"] = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
        store["profiles"][user_id] = prof
        store["transactions"][gateway_payment_id] = {
            "id": str(uuid.uuid4()),
            "user_id": user_id,
            "gateway": gateway,
            "gateway_payment_id": gateway_payment_id,
            "amount_paid": amount_paid,
            "currency": currency,
            "credits_added": credits_added,
            "plan_granted": plan_granted,
            "status": "completed",
            "metadata": metadata or {},
            "created_at": _now_iso(),
        }
        _save_local_store(store)
        return {
            "applied": True,
            "already_processed": False,
            "new_credits": prof["credits"],
            "new_plan": prof["plan"],
        }

    url = f"{_supabase_base_url()}/rest/v1/rpc/apply_payment_credit"
    resp = requests.post(
        url,
        headers=_service_headers(),
        json={
            "p_user_uuid": user_id,
            "p_gateway": gateway,
            "p_gateway_payment_id": gateway_payment_id,
            "p_amount_paid": amount_paid,
            "p_currency": currency,
            "p_credits_added": int(credits_added),
            "p_plan_granted": plan_granted,
            "p_metadata": metadata or {},
        },
        timeout=12,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"Supabase apply_payment_credit RPC failed: {resp.text[:250]}")
    data = resp.json()
    row = data[0] if isinstance(data, list) and data else (data if isinstance(data, dict) else {})
    return {
        "applied": bool(row.get("applied", False)),
        "already_processed": bool(row.get("already_processed", False)),
        "new_credits": int(row.get("new_credits", 0)),
        "new_plan": row.get("new_plan", "free"),
    }


# ---------------------------------------------------------------------------
# Social Accounts & Posts
# ---------------------------------------------------------------------------

def upsert_social_account(
    *,
    user_id: str,
    platform: str,
    ig_user_id: str,
    ig_username: str,
    fb_page_id: str,
    access_token: str,
    token_expires_at: str,
) -> Dict[str, Any]:
    record = {
        "user_id": user_id,
        "platform": platform,
        "ig_user_id": ig_user_id,
        "ig_username": ig_username,
        "fb_page_id": fb_page_id,
        "access_token": access_token,
        "token_expires_at": token_expires_at,
        "updated_at": _now_iso(),
    }
    if not is_supabase_configured():
        store = _load_local_store()
        store["social_accounts"][f"{user_id}:{platform}"] = {**record, "id": str(uuid.uuid4()), "created_at": _now_iso()}
        _save_local_store(store)
        return store["social_accounts"][f"{user_id}:{platform}"]

    url = f"{_supabase_base_url()}/rest/v1/social_accounts"
    resp = requests.post(
        url,
        headers=_service_headers({"Prefer": "return=representation,resolution=merge-duplicates"}),
        params={"on_conflict": "user_id,platform"},
        json=record,
        timeout=10,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"Failed saving social account: {resp.text[:250]}")
    rows = resp.json() or []
    return rows[0] if rows else record


def get_social_accounts(user_id: str, include_secrets: bool = False) -> List[Dict[str, Any]]:
    if not is_supabase_configured():
        store = _load_local_store()
        items = [v for k, v in store["social_accounts"].items() if k.startswith(f"{user_id}:")]
    else:
        url = f"{_supabase_base_url()}/rest/v1/social_accounts"
        resp = requests.get(
            url,
            headers=_service_headers(),
            params={"user_id": f"eq.{user_id}", "select": "*"},
            timeout=10,
        )
        items = resp.json() if resp.status_code == 200 and resp.content else []

    if include_secrets:
        return items
    sanitized = []
    for item in items:
        copy = {k: v for k, v in item.items() if k != "access_token"}
        copy["connected"] = bool(item.get("access_token"))
        sanitized.append(copy)
    return sanitized


def delete_social_account(user_id: str, platform: str) -> bool:
    if not is_supabase_configured():
        store = _load_local_store()
        existed = store["social_accounts"].pop(f"{user_id}:{platform}", None) is not None
        _save_local_store(store)
        return existed

    url = f"{_supabase_base_url()}/rest/v1/social_accounts"
    resp = requests.delete(
        url,
        headers=_service_headers(),
        params={"user_id": f"eq.{user_id}", "platform": f"eq.{platform}"},
        timeout=10,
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
