"""
Mehfil Voice Studio - Sign in with Instagram (Instagram Login) & Publishing Service
===================================================================================
Implements Meta's official "Instagram API with Instagram Login" flow:
1. OAuth Login + CSRF state protection (/api/auth/instagram/login & /callback):
   - https://www.instagram.com/oauth/authorize (scopes: instagram_business_basic, instagram_business_content_publish)
   - POST https://api.instagram.com/oauth/access_token (short-lived token exchange)
   - GET https://graph.instagram.com/access_token?grant_type=ig_exchange_token (60-day long-lived token)
   - GET https://graph.instagram.com/v21.0/me (user_id, username, name, account_type, profile_picture_url)
   - Auto refresh when token_expires_at is within 10 days via https://graph.instagram.com/refresh_access_token
   - Issues HMAC-SHA256 signed HttpOnly cookie (`mehfil_session`) containing ONLY
     {profile_id, ig_user_id, ig_username, exp} — NEVER stores `access_token` in cookies or JSON!
2. Unified Direct Publishing (https://graph.instagram.com/v21.0/{ig_user_id}/media & /media_publish)
   directly using the signed-in creator's server-side `access_token`.
3. Meta Compliance Webhooks: HMAC-verified `signed_request` parsing for Deauthorize & Data Deletion.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import quote, urlencode

import requests

from backend.services.auth_guard import is_production_auth_enforced, sanitize_redirect_path
from backend.services.crypto_service import seal_json_gcm, unseal_json_gcm
from backend.services.facebook_service import seal_facebook_cookie
from backend.services.security_logger import redact_sensitive_text
from backend.services.supabase_service import (
    get_creator_profile,
    sanitize_public_profile,
    save_post_record,
    update_creator_facebook_page,
    update_creator_token,
    upsert_instagram_creator,
)

IG_OAUTH_AUTHORIZE_URL = "https://www.instagram.com/oauth/authorize"
IG_SHORT_TOKEN_URL = "https://api.instagram.com/oauth/access_token"
IG_GRAPH_BASE = "https://graph.instagram.com"
IG_GRAPH_V21_BASE = "https://graph.instagram.com/v21.0"
FB_OAUTH_DIALOG_BASE = "https://www.facebook.com"
FB_GRAPH_BASE = "https://graph.facebook.com"
IG_SCOPES = "instagram_business_basic,instagram_business_content_publish"
_log = logging.getLogger("mehfil.instagram_service")

SESSION_COOKIE_NAME = "mehfil_session"
IG_PUBLISH_COOKIE_NAME = "mehfil_ig_pub"
OAUTH_STATE_COOKIE_NAME = "mehfil_ig_oauth_state"
SESSION_TTL_SECONDS = 24 * 3600  # 24h token cap; browser cookie is ephemeral (no Max-Age/Expires)
REFRESH_THRESHOLD_SECONDS = 10 * 86400

PERSONAL_ACCOUNT_HINT = (
    "Requires a free Instagram Creator or Business account (Meta policy). "
    "In the Instagram app: Settings → Account type and tools → Switch to professional account (takes 10 seconds)."
)

_DEV_FALLBACK_SESSION_SECRET = secrets.token_hex(32)


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _login_mode() -> str:
    """
    Selects between Meta's two Instagram authentication pipelines:
    - 'instagram_login': Explicit INSTAGRAM_APP_ID + INSTAGRAM_APP_SECRET (www.instagram.com/oauth/authorize)
    - 'meta_unified':    META_APP_ID + META_UNIFIED_CONFIG_ID (Facebook Login for Business / Unified Login)
    """
    if _env("INSTAGRAM_APP_ID") and _env("INSTAGRAM_APP_SECRET"):
        return "instagram_login"
    if _env("META_APP_ID") and _env("META_UNIFIED_CONFIG_ID"):
        return "meta_unified"
    return "instagram_login"


def _ig_app_id() -> str:
    return _env("INSTAGRAM_APP_ID") or _env("META_APP_ID")


def _ig_app_secret() -> str:
    return _env("INSTAGRAM_APP_SECRET") or _env("META_APP_SECRET")


def _ig_redirect_uri(default_redirect_uri: str = "") -> str:
    return _env("INSTAGRAM_REDIRECT_URI") or _env("META_REDIRECT_URI") or default_redirect_uri


def _ig_graph_version() -> str:
    ver = _env("META_GRAPH_VERSION") or "v21.0"
    return ver if ver.startswith("v") else f"v{ver}"


def _ig_graph_versioned_base() -> str:
    # Preserve patched IG_GRAPH_V21_BASE in tests when overriding explicitly, otherwise respect META_GRAPH_VERSION
    if IG_GRAPH_V21_BASE != "https://graph.instagram.com/v21.0":
        return IG_GRAPH_V21_BASE.rstrip("/")
    return f"{IG_GRAPH_BASE}/{_ig_graph_version()}"


def _publish_graph_versioned_base(access_token: str = "") -> str:
    """
    Routes Instagram Graph calls strictly by token prefix so standalone IG Login
    (`IG...`) and Meta Unified Login (`EAA...`) tokens never hit the wrong Graph host.
    """
    tok = (access_token or "").strip()
    if tok.startswith("IG"):
        return _ig_graph_versioned_base()
    if tok.startswith("EAA"):
        return f"{FB_GRAPH_BASE}/{_ig_graph_version()}"
    if _login_mode() == "meta_unified":
        return f"{FB_GRAPH_BASE}/{_ig_graph_version()}"
    return _ig_graph_versioned_base()


def _parse_json_safe(resp: Optional[requests.Response]) -> Dict[str, Any]:
    if resp is None or not getattr(resp, "content", None):
        return {}
    try:
        parsed = resp.json()
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _log_and_format_meta_error(
    *,
    stage: str,
    graph_base: str,
    access_token: str,
    resp: Optional[requests.Response],
    payload: Optional[Dict[str, Any]],
    fallback_msg: str,
) -> str:
    from urllib.parse import urlparse as _urlparse

    clean_tok = (access_token or "").strip()
    token_prefix = clean_tok[:4] if clean_tok else "none"
    host = _urlparse(graph_base or "").netloc or str(graph_base or "unknown")
    http_status = getattr(resp, "status_code", None)

    err_obj = payload.get("error") if isinstance(payload, dict) else {}
    if not isinstance(err_obj, dict):
        err_obj = {}

    code = err_obj.get("code")
    error_subcode = err_obj.get("error_subcode")
    err_type = err_obj.get("type")
    message = str(
        err_obj.get("message")
        or (payload.get("error_message") if isinstance(payload, dict) else "")
        or fallback_msg
    ).strip()
    user_title = str(err_obj.get("error_user_title") or "").strip()
    user_msg = str(err_obj.get("error_user_msg") or "").strip()
    fbtrace_id = str(err_obj.get("fbtrace_id") or "").strip()

    log_line = redact_sensitive_text(
        f"[IG-GRAPH-ERROR] stage={stage} host={host} token_prefix={token_prefix} "
        f"http_status={http_status} code={code} error_subcode={error_subcode} "
        f"type={err_type} message={message!r} error_user_title={user_title!r} "
        f"error_user_msg={user_msg!r} fbtrace_id={fbtrace_id!r}"
    )
    _log.warning(log_line)
    print(log_line, flush=True)

    parts = [message]
    if user_msg and user_msg != message:
        parts.append(user_msg)
    elif user_title and user_title != message:
        parts.append(user_title)

    if http_status == 429 or code in (4, 32, 368) or error_subcode in (2207042, 2207051):
        parts.append("Instagram rate/24h publishing limit or verification restriction may apply — retry after quota resets.")

    meta_tags: List[str] = [f"stage={stage}", f"host={host}", f"token_prefix={token_prefix}"]
    if http_status is not None:
        meta_tags.append(f"http_status={http_status}")
    if code is not None:
        meta_tags.append(f"code={code}")
    if error_subcode is not None:
        meta_tags.append(f"error_subcode={error_subcode}")
    if err_type:
        meta_tags.append(f"type={err_type}")
    if fbtrace_id:
        meta_tags.append(f"fbtrace_id={fbtrace_id}")

    return redact_sensitive_text(f"{' — '.join(parts)} ({', '.join(meta_tags)})")


def is_instagram_oauth_configured() -> bool:
    return bool(_ig_app_id() and _ig_app_secret())


def get_instagram_public_config() -> Dict[str, Any]:
    mode = _login_mode()
    return {
        "configured": is_instagram_oauth_configured(),
        "login_mode": mode,
        "has_app_id": bool(_ig_app_id()),
        "redirect_uri": _ig_redirect_uri(),
        "graph_version": _ig_graph_version(),
        "has_unified_config": bool(_env("META_UNIFIED_CONFIG_ID")),
        "scopes": IG_SCOPES.split(","),
        "free_forever": True,
        "personal_account_hint": PERSONAL_ACCOUNT_HINT,
    }


def _session_secret() -> str:
    sec = (
        _env("SESSION_SECRET")
        or _env("TOKEN_ENCRYPTION_KEY")
        or _ig_app_secret()
        or _env("SUPABASE_SERVICE_ROLE_KEY")
    )
    if sec:
        return sec
    if is_production_auth_enforced():
        raise RuntimeError(
            "SESSION_SECRET (or TOKEN_ENCRYPTION_KEY / App Secret) must be configured in hosted production."
        )
    return _DEV_FALLBACK_SESSION_SECRET


def _b64u_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64u_decode(data: str) -> bytes:
    clean = (data or "").strip()
    pad = "=" * (-len(clean) % 4)
    return base64.urlsafe_b64decode(clean + pad)


# ---------------------------------------------------------------------------
# Signed HttpOnly Session Cookies (Zero `access_token` Exposure)
# ---------------------------------------------------------------------------

def create_session_token(
    *,
    profile_id: str,
    ig_user_id: str,
    ig_username: str,
    ttl_seconds: int = SESSION_TTL_SECONDS,
) -> str:
    now = int(time.time())
    payload = {
        "profile_id": str(profile_id),
        "ig_user_id": str(ig_user_id),
        "ig_username": str(ig_username).lstrip("@"),
        "iat": now,
        "exp": now + int(ttl_seconds),
    }
    body_b64 = _b64u_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    sig = hmac.new(_session_secret().encode("utf-8"), body_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{body_b64}.{_b64u_encode(sig)}"


def verify_session_token(token: str) -> Optional[Dict[str, Any]]:
    raw = (token or "").strip()
    if not raw or "." not in raw:
        return None
    parts = raw.split(".", 1)
    if len(parts) != 2:
        return None
    body_b64, sig_b64 = parts
    try:
        secret = _session_secret()
    except RuntimeError:
        return None
    expected_sig = hmac.new(secret.encode("utf-8"), body_b64.encode("ascii"), hashlib.sha256).digest()
    try:
        actual_sig = _b64u_decode(sig_b64)
    except Exception:
        return None
    if not hmac.compare_digest(expected_sig, actual_sig):
        return None
    try:
        payload = json.loads(_b64u_decode(body_b64).decode("utf-8"))
    except Exception:
        return None
    if not isinstance(payload, dict) or not payload.get("profile_id") or not payload.get("ig_user_id"):
        return None
    if int(payload.get("exp") or 0) <= int(time.time()):
        return None
    # Defensive guarantee: cookies never contain an access token
    payload.pop("access_token", None)
    return payload


def seal_ig_publish_channel(
    *,
    profile_id: str = "",
    ig_user_id: str = "",
    ig_username: str = "",
    account_type: str = "",
    owner_uid: Optional[str] = None,
    unlinked: bool = False,
    ttl_seconds: int = SESSION_TTL_SECONDS,
) -> str:
    """Seals caller's linked Instagram publishing channel reference in AES-256-GCM (never stores access tokens)."""
    payload = {
        "profile_id": str(profile_id or "").strip(),
        "ig_user_id": str(ig_user_id or "").strip(),
        "ig_username": str(ig_username or "").lstrip("@").strip(),
        "account_type": str(account_type or "").strip(),
        "owner_uid": str(owner_uid or "").strip(),
        "unlinked": bool(unlinked),
    }
    return seal_json_gcm(payload, purpose="ig_publish_channel", ttl_seconds=ttl_seconds)


def unseal_ig_publish_channel(
    cookie_value: Optional[str],
    *,
    expected_owner_uid: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    raw = (cookie_value or "").strip()
    if not raw:
        return None
    parsed = unseal_json_gcm(raw, expected_purpose="ig_publish_channel", check_exp=True)
    if not isinstance(parsed, dict):
        return None
    stored_owner = str(parsed.get("owner_uid") or "").strip()
    exp_owner = str(expected_owner_uid or "").strip()
    if stored_owner and exp_owner and stored_owner != exp_owner:
        return None
    if parsed.get("unlinked"):
        return {"unlinked": True, "owner_uid": stored_owner}
    pid = str(parsed.get("profile_id") or "").strip()
    ig_uid = str(parsed.get("ig_user_id") or "").strip()
    if not pid or not ig_uid:
        return None
    return {
        "profile_id": pid,
        "ig_user_id": ig_uid,
        "ig_username": str(parsed.get("ig_username") or "").lstrip("@").strip(),
        "account_type": str(parsed.get("account_type") or "").strip(),
        "owner_uid": stored_owner,
        "unlinked": False,
    }


# ---------------------------------------------------------------------------
# Instagram API with Instagram Login OAuth Flow
# ---------------------------------------------------------------------------

def generate_oauth_state() -> str:
    return secrets.token_urlsafe(32)


def create_ig_state_token(
    state: str,
    next_path: str = "/studio",
    *,
    popup: bool = False,
    purpose: str = "login",
) -> str:
    """Seals Instagram OAuth CSRF `state`, sanitized `?next=` path, popup mode, and auth purpose inside AES-GCM."""
    clean_purpose = "publish" if str(purpose or "").strip().lower() == "publish" else "login"
    return seal_json_gcm(
        {
            "state": str(state),
            "next": sanitize_redirect_path(next_path),
            "popup": bool(popup),
            "purpose": clean_purpose,
        },
        purpose="ig_state",
        ttl_seconds=600,
    )


def verify_ig_state_token(token: Optional[str]) -> Optional[Dict[str, Any]]:
    raw = (token or "").strip()
    if not raw:
        return None
    if "." in raw:
        parsed = unseal_json_gcm(raw, expected_purpose="ig_state", check_exp=True)
        if parsed and parsed.get("state"):
            parsed["next"] = sanitize_redirect_path(parsed.get("next"))
            parsed["popup"] = bool(parsed.get("popup"))
            parsed["purpose"] = "publish" if str(parsed.get("purpose") or "").strip().lower() == "publish" else "login"
            return parsed
        return None
    # Backward-compatible plain random state string if set directly
    return {"state": raw, "next": "/studio", "popup": False, "purpose": "login"}


def build_instagram_login_url(*, state: str, fallback_redirect_uri: str) -> str:
    app_id = _ig_app_id()
    app_secret = _ig_app_secret()
    if not app_id or not app_secret:
        raise RuntimeError(
            "INSTAGRAM_APP_ID / META_APP_ID and App Secret must be configured for Sign in with Instagram."
        )
    redirect_uri = _ig_redirect_uri(fallback_redirect_uri)
    if _login_mode() == "meta_unified":
        config_id = _env("META_UNIFIED_CONFIG_ID")
        ver = _ig_graph_version()
        params = urlencode({
            "client_id": app_id,
            "redirect_uri": redirect_uri,
            "config_id": config_id,
            "response_type": "code",
            "override_default_response_type": "true",
            "state": state,
        })
        return f"{FB_OAUTH_DIALOG_BASE}/{ver}/dialog/oauth?{params}"

    params = urlencode({
        "client_id": app_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": IG_SCOPES,
        "state": state,
    })
    return f"{IG_OAUTH_AUTHORIZE_URL}?{params}"


def maybe_refresh_instagram_token(profile: Dict[str, Any]) -> Dict[str, Any]:
    """
    Refreshes long-lived Instagram Login User Access Token if `token_expires_at` is
    within 10 days of expiration via GET https://graph.instagram.com/refresh_access_token.
    Meta Unified Login System User (BISU / EAA...) tokens do not use `ig_refresh_token`.
    """
    token = (profile.get("access_token") or "").strip()
    expires_raw = profile.get("token_expires_at")
    profile_id = str(profile.get("id") or profile.get("profile_id") or "")
    if not token or token.startswith("EAA") or not expires_raw or not profile_id:
        return profile
    try:
        exp_dt = datetime.fromisoformat(str(expires_raw).replace("Z", "+00:00"))
        if exp_dt.tzinfo is None:
            exp_dt = exp_dt.replace(tzinfo=timezone.utc)
    except Exception:
        return profile

    remaining_sec = (exp_dt - datetime.now(timezone.utc)).total_seconds()
    if remaining_sec > REFRESH_THRESHOLD_SECONDS or remaining_sec <= 0:
        return profile

    try:
        resp = requests.get(
            f"{IG_GRAPH_BASE}/refresh_access_token",
            params={
                "grant_type": "ig_refresh_token",
                "access_token": token,
            },
            timeout=15,
        )
        data = resp.json() if resp.content else {}
        new_tok = (data.get("access_token") or "").strip()
        if resp.status_code == 200 and new_tok:
            new_exp_sec = int(data.get("expires_in") or (60 * 86400))
            new_exp_iso = (datetime.now(timezone.utc) + timedelta(seconds=new_exp_sec)).isoformat()
            updated = update_creator_token(profile_id, access_token=new_tok, token_expires_at=new_exp_iso)
            if updated:
                return updated
            profile["access_token"] = new_tok
            profile["token_expires_at"] = new_exp_iso
    except Exception as exc:
        _log.warning("Instagram token refresh failed: %s", redact_sensitive_text(str(exc)))
    return profile


def _complete_meta_unified_login(*, code: str, redirect_uri: str, app_id: str, app_secret: str) -> Dict[str, Any]:
    """
    Completes Meta Unified Login (Facebook Login for Business with config_id):
    1. GET graph.facebook.com/{ver}/oauth/access_token (code -> BISU / access_token)
    2. Discover assigned/linked Instagram Professional account via /me/assigned_instagram_accounts
       (with fallback to /me/accounts?fields=instagram_business_account).
    """
    ver = _ig_graph_version()
    fb_base = f"{FB_GRAPH_BASE}/{ver}"

    tok_resp = requests.get(
        f"{fb_base}/oauth/access_token",
        params={
            "client_id": app_id,
            "client_secret": app_secret,
            "redirect_uri": redirect_uri,
            "code": code,
        },
        timeout=15,
    )
    tok_data = tok_resp.json() if tok_resp.content else {}
    access_token = (tok_data.get("access_token") or "").strip()
    if tok_resp.status_code >= 400 or not access_token:
        err = (tok_data.get("error") or {}).get("message") or "Failed exchanging Unified Login code."
        if "secret" in err.lower() or "client" in err.lower():
            err = f"{err} (Verify META_APP_SECRET is the 32-char App Secret from App Settings → Basic, not an EAA access token.)"
        raise RuntimeError(err)

    expires_in = tok_data.get("expires_in")
    expires_at = (
        (datetime.now(timezone.utc) + timedelta(seconds=int(expires_in))).isoformat()
        if expires_in
        else None
    )

    ig_user_id = ""
    instagram_user_id = ""
    instagram_app_scoped_id = ""
    ig_username = ""
    full_name = ""
    avatar_url = ""
    account_type = "BUSINESS"

    # 2a. Primary Unified Login discovery: assigned_instagram_accounts
    assigned_resp = requests.get(
        f"{fb_base}/me/assigned_instagram_accounts",
        params={"fields": "id,user_id,username,name,profile_picture_url", "access_token": access_token},
        timeout=15,
    )
    assigned_data = assigned_resp.json() if assigned_resp.content else {}
    for ig_item in assigned_data.get("data") or []:
        if ig_item.get("id") or ig_item.get("user_id"):
            instagram_app_scoped_id = str(ig_item.get("id") or "").strip()
            instagram_user_id = str(ig_item.get("user_id") or ig_item.get("id") or "").strip()
            ig_user_id = instagram_user_id or instagram_app_scoped_id
            ig_username = str(ig_item.get("username") or "").lstrip("@").strip()
            full_name = str(ig_item.get("name") or ig_username).strip()
            avatar_url = str(ig_item.get("profile_picture_url") or "").strip()
            break

    # 2b. Discover linked Facebook Pages (for optional FB Page publishing + fallback IG Biz account)
    fb_page_id = ""
    fb_page_name = ""
    fb_page_token = ""
    try:
        pages_resp = requests.get(
            f"{fb_base}/me/accounts",
            params={
                "fields": "id,name,access_token,instagram_business_account{id,username,name,profile_picture_url}",
                "access_token": access_token,
            },
            timeout=15,
        )
        pages_data = pages_resp.json() if pages_resp.content else {}
        for page in pages_data.get("data") or []:
            if not fb_page_id and page.get("id") and page.get("access_token"):
                fb_page_id = str(page["id"])
                fb_page_name = str(page.get("name") or "Facebook Page").strip()
                fb_page_token = str(page["access_token"]).strip()
            ig_biz = page.get("instagram_business_account") or {}
            if not ig_user_id and (ig_biz.get("id") or ig_biz.get("user_id")):
                instagram_app_scoped_id = str(ig_biz.get("id") or "").strip()
                instagram_user_id = str(ig_biz.get("user_id") or ig_biz.get("id") or "").strip()
                ig_user_id = instagram_user_id or instagram_app_scoped_id
                ig_username = str(ig_biz.get("username") or "").lstrip("@").strip()
                full_name = str(ig_biz.get("name") or ig_username).strip()
                avatar_url = str(ig_biz.get("profile_picture_url") or "").strip()
            if fb_page_id and ig_user_id:
                break
    except Exception as exc:
        _log.warning("Unified Login /me/accounts fallback failed: %s", redact_sensitive_text(str(exc)))

    if not ig_user_id:
        raise RuntimeError(
            "No Instagram Business or Creator account was selected in Unified Login. "
            f"{PERSONAL_ACCOUNT_HINT}"
        )

    if not ig_username:
        prof_resp = requests.get(
            f"{fb_base}/{ig_user_id}",
            params={"fields": "id,username,name,profile_picture_url", "access_token": access_token},
            timeout=12,
        )
        if prof_resp.status_code == 200 and prof_resp.content:
            p = prof_resp.json()
            ig_username = str(p.get("username") or "").lstrip("@").strip()
            full_name = str(p.get("name") or full_name or ig_username).strip()
            avatar_url = str(p.get("profile_picture_url") or avatar_url).strip()

    saved = upsert_instagram_creator(
        ig_user_id=ig_user_id,
        ig_username=ig_username or ig_user_id,
        instagram_user_id=instagram_user_id or ig_user_id,
        instagram_app_scoped_id=instagram_app_scoped_id,
        instagram_username=ig_username,
        full_name=full_name or ig_username or "Mehfil Creator",
        avatar_url=avatar_url,
        account_type=account_type,
        access_token=access_token,
        token_expires_at=expires_at,
    )
    profile_id = str(saved.get("id") or saved.get("profile_id") or "")
    fb_cookie_value = ""
    if fb_page_id and fb_page_token and profile_id:
        try:
            updated_fb = update_creator_facebook_page(
                profile_id,
                page_id=fb_page_id,
                page_name=fb_page_name,
                page_access_token=fb_page_token,
            )
            if updated_fb:
                saved = updated_fb
        except Exception as exc:
            _log.warning("Failed persisting FB Page metadata for IG profile: %s", redact_sensitive_text(str(exc)))
        fb_cookie_value = seal_facebook_cookie(
            profile_id=profile_id,
            page_id=fb_page_id,
            page_name=fb_page_name,
            page_access_token=fb_page_token,
        )

    session_jwt = create_session_token(
        profile_id=profile_id,
        ig_user_id=ig_user_id,
        ig_username=ig_username or ig_user_id,
    )
    return {
        "success": True,
        "session_token": session_jwt,
        "fb_cookie_value": fb_cookie_value,
        "user": sanitize_public_profile(saved),
    }


def complete_instagram_login(*, code: str, fallback_redirect_uri: str) -> Dict[str, Any]:
    """
    Exchanges authorization code via either Standalone Instagram Login OR Meta Unified Login
    (`META_UNIFIED_CONFIG_ID`), resolves the creator's Instagram account, upserts `profiles`,
    and issues a signed `mehfil_session` cookie without exposing `access_token`.
    """
    app_id = _ig_app_id()
    app_secret = _ig_app_secret()
    if not app_id or not app_secret:
        raise RuntimeError("INSTAGRAM_APP_ID / META_APP_ID and App Secret are not configured.")
    redirect_uri = _ig_redirect_uri(fallback_redirect_uri)

    if _login_mode() == "meta_unified":
        return _complete_meta_unified_login(
            code=code,
            redirect_uri=redirect_uri,
            app_id=app_id,
            app_secret=app_secret,
        )

    # 1. Exchange code -> short-lived token
    short_resp = requests.post(
        IG_SHORT_TOKEN_URL,
        data={
            "client_id": app_id,
            "client_secret": app_secret,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
            "code": code,
        },
        timeout=15,
    )
    short_data = short_resp.json() if short_resp.content else {}
    # Instagram Login may return either top-level keys or {"data": [{access_token, user_id}]}
    token_entry = (short_data.get("data") or [short_data])[0] if isinstance(short_data.get("data"), list) else short_data
    short_token = (token_entry.get("access_token") or "").strip()
    token_user_id = str(token_entry.get("user_id") or "").strip()
    if short_resp.status_code >= 400 or not short_token:
        err = (
            short_data.get("error_message")
            or (short_data.get("error") or {}).get("message")
            or "Failed exchanging Instagram authorization code."
        )
        raise RuntimeError(f"{err} {PERSONAL_ACCOUNT_HINT}")

    # 2. Exchange short-lived token -> 60-day long-lived token
    ll_resp = requests.get(
        f"{IG_GRAPH_BASE}/access_token",
        params={
            "grant_type": "ig_exchange_token",
            "client_secret": app_secret,
            "access_token": short_token,
        },
        timeout=15,
    )
    ll_data = ll_resp.json() if ll_resp.content else {}
    long_token = (ll_data.get("access_token") or short_token).strip()
    expires_in = int(ll_data.get("expires_in") or (60 * 86400))
    expires_at = (datetime.now(timezone.utc) + timedelta(seconds=expires_in)).isoformat()

    # 3. Fetch profile metadata via Graph /me (uses META_GRAPH_VERSION if set)
    me_resp = requests.get(
        f"{_ig_graph_versioned_base()}/me",
        params={
            "fields": "id,user_id,username,name,account_type,profile_picture_url",
            "access_token": long_token,
        },
        timeout=15,
    )
    me_data = me_resp.json() if me_resp.content else {}
    if me_resp.status_code >= 400:
        err_msg = (me_data.get("error") or {}).get("message") or "Could not fetch Instagram Creator/Business profile."
        raise RuntimeError(f"{err_msg} {PERSONAL_ACCOUNT_HINT}")

    instagram_app_scoped_id = str(me_data.get("id") or "").strip()
    instagram_user_id = str(me_data.get("user_id") or token_user_id or instagram_app_scoped_id).strip()
    ig_user_id = instagram_user_id or instagram_app_scoped_id
    ig_username = str(me_data.get("username") or "").lstrip("@").strip()
    full_name = str(me_data.get("name") or ig_username).strip()
    account_type = str(me_data.get("account_type") or "").strip()
    avatar_url = str(me_data.get("profile_picture_url") or "").strip()

    if not ig_user_id:
        raise RuntimeError("Instagram profile response did not contain a valid user_id.")
    if account_type.upper() == "PERSONAL":
        raise RuntimeError(PERSONAL_ACCOUNT_HINT)

    # 4. Persist creator row + server-side access_token & verified IG identifiers
    saved = upsert_instagram_creator(
        ig_user_id=ig_user_id,
        ig_username=ig_username or ig_user_id,
        instagram_user_id=instagram_user_id,
        instagram_app_scoped_id=instagram_app_scoped_id,
        instagram_username=ig_username,
        full_name=full_name,
        avatar_url=avatar_url,
        account_type=account_type,
        access_token=long_token,
        token_expires_at=expires_at,
    )
    saved = maybe_refresh_instagram_token(saved)

    profile_id = str(saved.get("id") or saved.get("profile_id") or "")
    session_jwt = create_session_token(
        profile_id=profile_id,
        ig_user_id=ig_user_id,
        ig_username=ig_username or ig_user_id,
    )
    return {
        "success": True,
        "session_token": session_jwt,
        "user": sanitize_public_profile(saved),
    }


def parse_meta_signed_request(signed_request: str) -> Dict[str, Any]:
    """
    Verifies and decodes Meta `signed_request` (`encoded_sig.payload`) using
    HMAC-SHA256 with `INSTAGRAM_APP_SECRET` per Meta Compliance webhook spec.
    """
    app_secret = _ig_app_secret()
    if not app_secret:
        raise RuntimeError("INSTAGRAM_APP_SECRET is required to verify Meta signed_request.")
    raw = (signed_request or "").strip()
    if "." not in raw:
        raise ValueError("Invalid signed_request format.")
    encoded_sig, encoded_payload = raw.split(".", 1)
    try:
        sig = _b64u_decode(encoded_sig)
        payload = json.loads(_b64u_decode(encoded_payload).decode("utf-8"))
    except Exception as exc:
        raise ValueError(f"Malformed signed_request payload: {exc}") from exc

    if str(payload.get("algorithm") or "").upper() != "HMAC-SHA256":
        raise ValueError("Unexpected signed_request algorithm (expected HMAC-SHA256).")

    expected_sig = hmac.new(
        app_secret.encode("utf-8"),
        encoded_payload.encode("ascii"),
        hashlib.sha256,
    ).digest()
    if not hmac.compare_digest(sig, expected_sig):
        raise ValueError("Invalid signed_request HMAC signature.")
    return payload


def build_whatsapp_share_bundle(caption: str, permalink: Optional[str] = None, media_url: Optional[str] = None) -> Dict[str, str]:
    link = (permalink or media_url or "https://mehfilvoicestudio.com").strip()
    status_text = f"{caption.strip()}\n\n🎧 Listen / Watch: {link}\n🎙️ Created free at mehfilvoicestudio.com".strip()
    return {
        "whatsapp_status_text": status_text,
        "whatsapp_share_url": f"https://wa.me/?text={quote(status_text)}",
    }


async def _poll_container_until_finished(creation_id: str, access_token: str, max_attempts: int = 16) -> str:
    """Async non-blocking container status poller against Instagram/Meta Graph API."""
    delays = [2, 2, 3, 3, 4, 5, 6, 8, 10]
    last_status = "IN_PROGRESS"
    graph_base = _publish_graph_versioned_base(access_token)
    for idx in range(max_attempts):
        resp = await asyncio.to_thread(
            requests.get,
            f"{graph_base}/{creation_id}",
            params={"fields": "status_code,status"},
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=12,
        )
        data = _parse_json_safe(resp)
        if resp.status_code >= 400:
            raise RuntimeError(
                _log_and_format_meta_error(
                    stage="container_poll",
                    graph_base=graph_base,
                    access_token=access_token,
                    resp=resp,
                    payload=data,
                    fallback_msg="Failed checking Instagram container status.",
                )
            )
        last_status = str(data.get("status_code") or "IN_PROGRESS").upper()
        if last_status == "FINISHED":
            return "FINISHED"
        if last_status in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram container processing failed with status={last_status}: {data.get('status', '')}")
        await asyncio.sleep(delays[min(idx, len(delays) - 1)])
    raise TimeoutError(f"Instagram media container '{creation_id}' remained {last_status} after polling.")


async def publish_to_instagram(
    *,
    profile_id: str,
    media_type: str,
    media_url: str = "",
    cover_url: str = "",
    carousel_urls: Optional[List[str]] = None,
    caption: str,
    hashtags: str = "",
    script_text: str = "",
    title: str = "",
    scheduled_for: Optional[str] = None,
    bucket: str = "",
    challenge_meta: Optional[Dict[str, Any]] = None,
    user_tags: Optional[List[str]] = None,
    post_owner_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Publishes a staged public HTTPS image (.jpg), 2+ slide Carousel, or Reel (.mp4) directly
    to the logged-in creator's Instagram account using their server-side `access_token`
    (auto-refreshing if <10 days remain).
    """
    from backend.services.seo_trend_engine import sanitize_ig_handles

    clean_user_tags = sanitize_ig_handles(user_tags, max_count=3)
    full_caption = caption.strip()
    missing_mentions = [f"@{h}" for h in clean_user_tags if f"@{h}" not in full_caption.lower()]
    if missing_mentions:
        full_caption = f"{full_caption}\n\n{' '.join(missing_mentions)}".strip()
    if hashtags.strip() and hashtags.strip() not in full_caption:
        full_caption = f"{full_caption}\n\n{hashtags.strip()}".strip()

    raw_mt = str(media_type).strip().upper()
    slides = [str(u or "").strip() for u in (carousel_urls or []) if str(u or "").strip()]
    if raw_mt == "CAROUSEL" or (raw_mt in ("CARD", "IMAGE", "PHOTO") and len(slides) >= 2):
        clean_type = "CAROUSEL"
    elif raw_mt in ("REEL", "REELS", "VIDEO"):
        clean_type = "REELS"
    else:
        clean_type = "CARD"

    primary_media_url = (media_url or (slides[0] if slides else "")).strip()
    share_bundle = build_whatsapp_share_bundle(full_caption, media_url=primary_media_url)

    # Scheduled mode: store post with scheduled_for timestamp without calling Graph publish immediately
    if (scheduled_for or "").strip():
        post = await asyncio.to_thread(
            save_post_record,
            user_id=post_owner_id or profile_id,
            title=title or "Scheduled Mehfil Post",
            script_text=script_text,
            caption=caption,
            hashtags=hashtags,
            media_type=clean_type,
            media_url=primary_media_url,
            status="scheduled",
            scheduled_for=scheduled_for,
            bucket=bucket,
            challenge_meta=challenge_meta,
        )
        return {
            "success": True,
            "mode": "scheduled",
            "status": "scheduled",
            "post": post,
            **share_bundle,
        }

    creator = await asyncio.to_thread(get_creator_profile, profile_id, include_secrets=True)
    if not creator or not creator.get("access_token") or not creator.get("ig_user_id"):
        raise RuntimeError(
            "Please sign in with your Instagram Creator or Business account ('Continue with Instagram') to publish."
        )

    creator = await asyncio.to_thread(maybe_refresh_instagram_token, creator)
    ig_user_id = str(creator["ig_user_id"])
    ig_username = str(creator.get("ig_username") or "mehfilvoicestudio").lstrip("@")
    access_token = str(creator["access_token"])

    publish_base = _publish_graph_versioned_base(access_token)

    if clean_type == "CAROUSEL":
        if len(slides) < 2:
            raise ValueError("Instagram Carousel requires at least 2 public HTTPS JPEG slide URLs.")
        if any(not u.lower().startswith("https://") for u in slides):
            raise ValueError("All Instagram Carousel slide URLs must be public HTTPS URLs.")
        children_ids: List[str] = []
        for idx, slide_url in enumerate(slides[:10]):
            child_resp = await asyncio.to_thread(
                requests.post,
                f"{publish_base}/{ig_user_id}/media",
                data={
                    "image_url": slide_url,
                    "is_carousel_item": "true",
                },
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=20,
            )
            child_data = _parse_json_safe(child_resp)
            child_id = child_data.get("id")
            if child_resp.status_code >= 400 or not child_id:
                raise RuntimeError(
                    _log_and_format_meta_error(
                        stage=f"carousel_item_{idx + 1}",
                        graph_base=publish_base,
                        access_token=access_token,
                        resp=child_resp,
                        payload=child_data,
                        fallback_msg=f"Carousel item {idx + 1} creation failed.",
                    )
                )
            await _poll_container_until_finished(str(child_id), access_token)
            children_ids.append(str(child_id))

        create_params: Dict[str, Any] = {
            "media_type": "CAROUSEL",
            "children": ",".join(children_ids),
            "caption": full_caption,
        }
    else:
        if not primary_media_url.lower().startswith("https://"):
            raise ValueError(
                "Instagram Graph API requires a public HTTPS media URL (configure Cloudflare R2 credentials in .env.local)."
            )
        create_params = {
            "caption": full_caption,
        }
        if clean_type == "REELS":
            create_params.update({
                "media_type": "REELS",
                "video_url": primary_media_url,
                "share_to_feed": "true",
            })
            clean_cover_url = (cover_url or "").strip()
            if clean_cover_url:
                if not clean_cover_url.lower().startswith("https://"):
                    raise ValueError("Instagram cover_url must be a public HTTPS JPEG URL.")
                create_params["cover_url"] = clean_cover_url
                print("[IG-PUBLISH] REELS container custom cover_url attached")
            else:
                create_params["thumb_offset"] = "2000"
                print("[IG-PUBLISH] REELS container fallback thumb_offset=2000")
            if clean_user_tags:
                tag_coords = [(0.25, 0.85), (0.50, 0.85), (0.75, 0.85)]
                create_params["user_tags"] = json.dumps([
                    {"username": h, "x": tag_coords[idx][0], "y": tag_coords[idx][1]}
                    for idx, h in enumerate(clean_user_tags[:3])
                ])
        else:
            create_params.update({
                "image_url": primary_media_url,
            })

    user_tags_fallback = False
    create_resp = await asyncio.to_thread(
        requests.post,
        f"{publish_base}/{ig_user_id}/media",
        data=create_params,
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=20,
    )
    create_data = _parse_json_safe(create_resp)
    creation_id = create_data.get("id")
    if (create_resp.status_code >= 400 or not creation_id) and "user_tags" in create_params:
        retry_params = {k: v for k, v in create_params.items() if k != "user_tags"}
        retry_resp = await asyncio.to_thread(
            requests.post,
            f"{publish_base}/{ig_user_id}/media",
            data=retry_params,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=20,
        )
        retry_data = _parse_json_safe(retry_resp)
        if retry_resp.status_code < 400 and retry_data.get("id"):
            create_resp = retry_resp
            create_data = retry_data
            creation_id = retry_data.get("id")
            user_tags_fallback = True
            print("[IG-PUBLISH] Meta rejected user_tags on container; published cleanly with @mentions in caption")
        else:
            _log_and_format_meta_error(
                stage="container_create_with_user_tags",
                graph_base=publish_base,
                access_token=access_token,
                resp=create_resp,
                payload=create_data,
                fallback_msg="Instagram /media container creation failed.",
            )
            create_resp = retry_resp
            create_data = retry_data

    if create_resp.status_code >= 400 or not creation_id:
        raise RuntimeError(
            _log_and_format_meta_error(
                stage="container_create",
                graph_base=publish_base,
                access_token=access_token,
                resp=create_resp,
                payload=create_data,
                fallback_msg="Instagram /media container creation failed.",
            )
        )

    await _poll_container_until_finished(str(creation_id), access_token)

    pub_resp = await asyncio.to_thread(
        requests.post,
        f"{publish_base}/{ig_user_id}/media_publish",
        data={"creation_id": str(creation_id)},
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=20,
    )
    pub_data = _parse_json_safe(pub_resp)
    ig_media_id = pub_data.get("id")
    if pub_resp.status_code >= 400 or not ig_media_id:
        raise RuntimeError(
            _log_and_format_meta_error(
                stage="media_publish",
                graph_base=publish_base,
                access_token=access_token,
                resp=pub_resp,
                payload=pub_data,
                fallback_msg="Instagram /media_publish failed.",
            )
        )

    permalink = f"https://www.instagram.com/{ig_username}/"
    perm_resp = await asyncio.to_thread(
        requests.get,
        f"{publish_base}/{ig_media_id}",
        params={"fields": "id,permalink"},
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=12,
    )
    if perm_resp.status_code == 200 and perm_resp.content:
        perm_data = perm_resp.json()
        if perm_data.get("permalink"):
            permalink = perm_data["permalink"]

    post = await asyncio.to_thread(
        save_post_record,
        user_id=post_owner_id or profile_id,
        title=title or "Published Mehfil Post",
        script_text=script_text,
        caption=caption,
        hashtags=hashtags,
        media_type=clean_type,
        media_url=primary_media_url,
        status="published",
        ig_media_id=str(ig_media_id),
        permalink=permalink,
        bucket=bucket,
        challenge_meta=challenge_meta,
    )
    final_share = build_whatsapp_share_bundle(full_caption, permalink=permalink, media_url=primary_media_url)
    return {
        "success": True,
        "mode": "published",
        "status": "published",
        "media_type": clean_type,
        "ig_username": ig_username,
        "ig_media_id": str(ig_media_id),
        "permalink": permalink,
        "tagged_users": clean_user_tags,
        "user_tags_fallback": user_tags_fallback,
        "post": post,
        **final_share,
    }
