"""
Mehfil Voice Studio - YouTube Shorts OAuth & Resumable Upload Service
======================================================================
Implements Google OAuth 2.0 + YouTube Data API v3 Resumable Uploads:
1. OAuth Login + CSRF state protection (/api/auth/youtube/login & /callback):
   - https://accounts.google.com/o/oauth2/v2/auth
   - Scopes: youtube.upload, youtube.readonly
   - access_type=offline, prompt=consent (captures refresh_token)
   - Token exchange at https://oauth2.googleapis.com/token
   - Channel discovery via GET https://www.googleapis.com/youtube/v3/channels?part=snippet&mine=true
   - Preserves an existing `refresh_token` if Google omits it on re-auth.
2. Token storage & protection:
   - Encrypted & HMAC-authenticated server-side HttpOnly cookie (`mehfil_yt_auth`)
     using Encrypt-then-MAC (SHA-256 CTR + HMAC-SHA256) so zero tokens ever reach client JS.
   - Best-effort sync to Supabase `youtube_connections` (when configured & table exists)
     or local `DATA_DIR/saas_local_store.json`.
3. Auto-Refresh helper (`get_valid_youtube_access_token`):
   - Refreshes automatically when `expires_at` is within 5 minutes (300s).
   - Translates `invalid_grant` into `YouTubeAuthError("REAUTH_REQUIRED", ...)`.
4. YouTube Shorts Resumable Upload (`publish_youtube_short`):
   - Accepts staged Cloudflare R2 HTTPS URLs (strictly validated against R2_PUBLIC_URL to prevent SSRF)
     or safe local studio `/static/output/` & `/exports/` files when running offline.
   - 2-step resumable protocol: POST init with `X-Upload-Content-Length` -> PUT MP4 bytes to `Location`
     with automatic retry on transient 5xx responses.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import os
import re
import secrets
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlencode

import requests

from backend.config import EXPORTS_DIR, OUTPUT_STATIC_DIR
from backend.services.auth_guard import sanitize_redirect_path
from backend.services.crypto_service import decrypt_secret, encrypt_secret, seal_json_gcm, unseal_json_gcm
from backend.services.r2_storage import validate_user_owned_r2_url
from backend.services.security_logger import redact_sensitive_text
from backend.services.supabase_service import (
    _is_uuid_str,
    _load_local_store,
    _save_local_store,
    _service_headers,
    _supabase_base_url,
    is_supabase_configured,
    save_post_record,
)

_log = logging.getLogger("mehfil.youtube_service")

GOOGLE_OAUTH_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_OAUTH_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_OAUTH_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
YT_CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels"
YT_RESUMABLE_UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"

YT_SCOPES = (
    "https://www.googleapis.com/auth/youtube.upload "
    "https://www.googleapis.com/auth/youtube.readonly"
)
DEFAULT_YT_REDIRECT_URI = "https://mehfilvoicestudio.com/api/auth/youtube/callback"
DEFAULT_YT_TAGS = ["shayari", "urdupoetry", "hindipoetry", "shorts", "mehfilvoicestudio"]

YT_STATE_COOKIE_NAME = "mehfil_yt_oauth_state"
YT_TOKEN_COOKIE_NAME = "mehfil_yt_auth"
YT_COOKIE_TTL_SECONDS = 90 * 86400
YT_REFRESH_THRESHOLD_SECONDS = 300  # 5 minutes
MAX_SHORTS_UPLOAD_BYTES = 250 * 1024 * 1024

_YT_STORE_LOCK = threading.RLock()


class YouTubeAuthError(RuntimeError):
    """Raised when stored Google/YouTube tokens require re-authentication."""

    def __init__(self, code: str = "REAUTH_REQUIRED", message: str = "Please reconnect your YouTube account."):
        super().__init__(message)
        self.code = code
        self.message = message


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _yt_client_id() -> str:
    return _env("GOOGLE_CLIENT_ID")


def _yt_client_secret() -> str:
    return _env("GOOGLE_CLIENT_SECRET")


def _yt_redirect_uri(fallback_redirect_uri: str = "") -> str:
    return _env("YOUTUBE_REDIRECT_URI") or fallback_redirect_uri or DEFAULT_YT_REDIRECT_URI


def is_youtube_oauth_configured() -> bool:
    return bool(_yt_client_id() and _yt_client_secret())


def get_youtube_public_config() -> Dict[str, Any]:
    return {
        "configured": is_youtube_oauth_configured(),
        "has_client_id": bool(_yt_client_id()),
        "redirect_uri": _yt_redirect_uri(),
        "scopes": YT_SCOPES.split(" "),
    }


def generate_pkce_pair() -> Tuple[str, str]:
    """Generates RFC 7636 PKCE (code_verifier, S256 code_challenge) for Google OAuth."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


# ---------------------------------------------------------------------------
# AES-256-GCM State, PKCE & Token Cookie Encryption Helpers
# ---------------------------------------------------------------------------

def seal_youtube_connection(connection: Dict[str, Any]) -> str:
    """AES-256-GCM encrypts & authenticates a YouTube OAuth connection payload for HttpOnly cookie storage."""
    payload = {
        "channelId": str(connection.get("channelId") or ""),
        "channelTitle": str(connection.get("channelTitle") or ""),
        "thumbnailUrl": str(connection.get("thumbnailUrl") or ""),
        "access_token": str(connection.get("access_token") or ""),
        "refresh_token": str(connection.get("refresh_token") or ""),
        "expires_at": connection.get("expires_at"),
        "updated_at": connection.get("updated_at") or datetime.now(timezone.utc).isoformat(),
    }
    return seal_json_gcm(payload, purpose="yt_auth")


def unseal_youtube_connection(cookie_value: Optional[str]) -> Optional[Dict[str, Any]]:
    obj = unseal_json_gcm(cookie_value, expected_purpose="yt_auth", check_exp=False)
    if not isinstance(obj, dict) or not obj.get("channelId"):
        return None
    return obj


def create_youtube_state_token(
    state: str,
    next_path: str = "/studio",
    *,
    code_verifier: str = "",
    profile_id: Optional[str] = None,
    popup: bool = False,
) -> str:
    return seal_json_gcm(
        {
            "state": str(state),
            "next": sanitize_redirect_path(next_path),
            "code_verifier": str(code_verifier or ""),
            "profile_id": str(profile_id or ""),
            "popup": bool(popup),
        },
        purpose="yt_state",
        ttl_seconds=600,
    )


def verify_youtube_state_token(token: Optional[str]) -> Optional[Dict[str, Any]]:
    payload = unseal_json_gcm(token, expected_purpose="yt_state", check_exp=True)
    if not isinstance(payload, dict) or not payload.get("state"):
        return None
    payload["next"] = sanitize_redirect_path(payload.get("next"))
    payload["popup"] = bool(payload.get("popup"))
    return payload


# ---------------------------------------------------------------------------
# Per-User Encrypted Persistence (Supabase `youtube_connections` + Local Hybrid)
# ---------------------------------------------------------------------------

def _save_connection_store(conn: Dict[str, Any], profile_id: Optional[str] = None) -> None:
    channel_id = str(conn.get("channelId") or "").strip()
    if not channel_id:
        return
    now_iso = datetime.now(timezone.utc).isoformat()
    access_plain = str(conn.get("access_token") or "")
    refresh_plain = str(conn.get("refresh_token") or "")
    record = {
        "yt_channel_id": channel_id,
        "profile_id": profile_id or None,
        "channel_title": str(conn.get("channelTitle") or ""),
        "thumbnail_url": str(conn.get("thumbnailUrl") or ""),
        "access_token": encrypt_secret(access_plain) if access_plain else "",
        "refresh_token": encrypt_secret(refresh_plain) if refresh_plain else "",
        "expires_at": conn.get("expires_at"),
        "updated_at": now_iso,
    }
    if not is_supabase_configured():
        with _YT_STORE_LOCK:
            store = _load_local_store()
            yt_map = store.setdefault("youtube_connections", {})
            prev = yt_map.get(channel_id) or {}
            if not record["refresh_token"] and prev.get("refresh_token"):
                record["refresh_token"] = prev["refresh_token"]
            yt_map[channel_id] = record
            _save_local_store(store)
        return

    try:
        base = _supabase_base_url()
        payload = {k: v for k, v in record.items() if v is not None}
        if payload.get("profile_id") and not _is_uuid_str(payload["profile_id"]):
            payload.pop("profile_id", None)
        requests.post(
            f"{base}/rest/v1/youtube_connections",
            headers=_service_headers({"Prefer": "return=minimal,resolution=merge-duplicates"}),
            params={"on_conflict": "yt_channel_id"},
            json=payload,
            timeout=8,
        )
    except Exception as exc:
        _log.warning("YouTube connection save failed: %s", redact_sensitive_text(str(exc)))


def _decrypt_yt_row(row: Dict[str, Any]) -> Dict[str, Any]:
    raw_acc = str(row.get("access_token") or "")
    raw_ref = str(row.get("refresh_token") or "")
    try:
        dec_acc = decrypt_secret(raw_acc) if raw_acc else ""
    except ValueError:
        dec_acc = ""
    try:
        dec_ref = decrypt_secret(raw_ref) if raw_ref else ""
    except ValueError:
        dec_ref = ""
    return {
        "channelId": row.get("yt_channel_id") or "",
        "channelTitle": row.get("channel_title") or "",
        "thumbnailUrl": row.get("thumbnail_url") or "",
        "access_token": dec_acc,
        "refresh_token": dec_ref,
        "expires_at": row.get("expires_at"),
    }


def _load_connection_store(channel_id: Optional[str] = None, profile_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    if not channel_id and not profile_id:
        return None
    if not is_supabase_configured():
        with _YT_STORE_LOCK:
            store = _load_local_store()
            yt_map = store.get("youtube_connections") or {}
            row = None
            if channel_id and channel_id in yt_map:
                cand = yt_map[channel_id]
                # Strict tenant boundary: if caller has a profile_id, never cross into another owner's row
                cand_pid = cand.get("profile_id")
                if not profile_id or not cand_pid or str(cand_pid) == str(profile_id):
                    row = cand
            elif profile_id:
                for item in yt_map.values():
                    if str(item.get("profile_id") or "") == str(profile_id):
                        row = item
                        break
            if not row:
                return None
            return _decrypt_yt_row(row)

    try:
        base = _supabase_base_url()
        uuid_pid = profile_id if _is_uuid_str(profile_id) else None
        params: Dict[str, str] = {"select": "*"}
        if uuid_pid and channel_id:
            params["yt_channel_id"] = f"eq.{channel_id}"
            params["profile_id"] = f"eq.{uuid_pid}"
        elif channel_id:
            params["yt_channel_id"] = f"eq.{channel_id}"
        elif uuid_pid:
            params["profile_id"] = f"eq.{uuid_pid}"
        else:
            return None
        resp = requests.get(
            f"{base}/rest/v1/youtube_connections",
            headers=_service_headers(),
            params=params,
            timeout=8,
        )
        rows = resp.json() if resp.status_code == 200 and resp.content else []
        row = rows[0] if isinstance(rows, list) and rows else None
        if not row:
            return None
        return _decrypt_yt_row(row)
    except Exception as exc:
        _log.warning("YouTube connection load failed: %s", redact_sensitive_text(str(exc)))
        return None


def _delete_connection_store(channel_id: Optional[str] = None, profile_id: Optional[str] = None) -> None:
    if not is_supabase_configured():
        with _YT_STORE_LOCK:
            store = _load_local_store()
            yt_map = store.get("youtube_connections") or {}
            if channel_id and channel_id in yt_map:
                yt_map.pop(channel_id, None)
            elif profile_id:
                for k in [k for k, v in yt_map.items() if v.get("profile_id") == profile_id]:
                    yt_map.pop(k, None)
            _save_local_store(store)
        return

    try:
        base = _supabase_base_url()
        uuid_pid = profile_id if _is_uuid_str(profile_id) else None
        params = {}
        if channel_id:
            params["yt_channel_id"] = f"eq.{channel_id}"
        elif uuid_pid:
            params["profile_id"] = f"eq.{uuid_pid}"
        else:
            return
        requests.delete(
            f"{base}/rest/v1/youtube_connections",
            headers=_service_headers(),
            params=params,
            timeout=8,
        )
    except Exception as exc:
        _log.warning("YouTube connection delete failed: %s", redact_sensitive_text(str(exc)))


def resolve_youtube_connection(
    *,
    cookie_value: Optional[str] = None,
    profile_id: Optional[str] = None,
    allow_store_fallback: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Resolves active YouTube OAuth connection strictly from encrypted HttpOnly cookie first,
    enriching any missing `refresh_token` from Supabase/local store when available.
    Never auto-hydrates YouTube from `profile_id` storage without an explicit cookie
    unless `allow_store_fallback=True`.
    """
    conn = unseal_youtube_connection(cookie_value)
    if conn:
        if not conn.get("refresh_token"):
            stored = _load_connection_store(channel_id=conn.get("channelId"), profile_id=profile_id)
            if stored and stored.get("refresh_token"):
                conn["refresh_token"] = stored["refresh_token"]
        return conn
    if allow_store_fallback and profile_id:
        return _load_connection_store(profile_id=profile_id)
    return None


def sanitize_youtube_status(connection: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Public-safe YouTube status payload — NEVER includes access_token or refresh_token."""
    if not connection or not connection.get("channelId") or not (connection.get("access_token") or connection.get("refresh_token")):
        return {
            "connected": False,
            "configured": is_youtube_oauth_configured(),
        }
    return {
        "connected": True,
        "configured": is_youtube_oauth_configured(),
        "channelId": str(connection.get("channelId") or ""),
        "channelTitle": str(connection.get("channelTitle") or "YouTube Channel"),
        "thumbnailUrl": str(connection.get("thumbnailUrl") or ""),
    }


# ---------------------------------------------------------------------------
# Google / YouTube OAuth Flow + Auto-Refresh Helper
# ---------------------------------------------------------------------------

def build_youtube_login_url(
    *,
    state: str,
    fallback_redirect_uri: str = "",
    code_challenge: str = "",
) -> str:
    client_id = _yt_client_id()
    client_secret = _yt_client_secret()
    if not client_id or not client_secret:
        raise RuntimeError(
            "GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET must be configured for YouTube OAuth."
        )
    redirect_uri = _yt_redirect_uri(fallback_redirect_uri)
    params_dict = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": YT_SCOPES,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }
    if code_challenge:
        params_dict["code_challenge"] = code_challenge
        params_dict["code_challenge_method"] = "S256"
    return f"{GOOGLE_OAUTH_AUTH_URL}?{urlencode(params_dict)}"


def complete_youtube_login(
    *,
    code: str,
    fallback_redirect_uri: str = "",
    code_verifier: str = "",
    existing_connection: Optional[Dict[str, Any]] = None,
    profile_id: Optional[str] = None,
) -> Dict[str, Any]:
    client_id = _yt_client_id()
    client_secret = _yt_client_secret()
    if not client_id or not client_secret:
        raise RuntimeError("GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET must be configured.")

    redirect_uri = _yt_redirect_uri(fallback_redirect_uri)
    token_form = {
        "code": code,
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
    }
    if code_verifier:
        token_form["code_verifier"] = code_verifier

    tok_resp = requests.post(
        GOOGLE_OAUTH_TOKEN_URL,
        data=token_form,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=15,
    )
    tok_data = tok_resp.json() if tok_resp.content else {}
    access_token = (tok_data.get("access_token") or "").strip()
    if tok_resp.status_code >= 400 or not access_token:
        err = tok_data.get("error_description") or tok_data.get("error") or "Failed exchanging Google OAuth code."
        raise RuntimeError(redact_sensitive_text(str(err)))

    expires_in = int(tok_data.get("expires_in") or 3600)
    expires_at = (datetime.now(timezone.utc) + timedelta(seconds=expires_in)).isoformat()
    new_refresh = (tok_data.get("refresh_token") or "").strip()

    ch_resp = requests.get(
        YT_CHANNELS_URL,
        params={"part": "snippet", "mine": "true"},
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=15,
    )
    ch_data = ch_resp.json() if ch_resp.content else {}
    if ch_resp.status_code >= 400:
        err_msg = ((ch_data.get("error") or {}).get("message")) or "Failed fetching YouTube channel profile."
        raise RuntimeError(str(err_msg))

    items = ch_data.get("items") or []
    if not items:
        raise RuntimeError(
            "No YouTube channel found on this Google account. Create a YouTube channel first and try again."
        )
    ch = items[0]
    snippet = ch.get("snippet") or {}
    thumbs = snippet.get("thumbnails") or {}
    thumb_url = (
        (thumbs.get("default") or {}).get("url")
        or (thumbs.get("medium") or {}).get("url")
        or (thumbs.get("high") or {}).get("url")
        or ""
    )
    channel_id = str(ch.get("id") or "").strip()
    channel_title = str(snippet.get("title") or "YouTube Channel").strip()

    # Preserve existing refresh_token if Google omits it on repeat consent
    refresh_token = new_refresh
    if not refresh_token and existing_connection and existing_connection.get("refresh_token"):
        refresh_token = str(existing_connection["refresh_token"]).strip()
    if not refresh_token:
        prior_store = _load_connection_store(channel_id=channel_id, profile_id=profile_id)
        if prior_store and prior_store.get("refresh_token"):
            refresh_token = str(prior_store["refresh_token"]).strip()

    conn = {
        "channelId": channel_id,
        "channelTitle": channel_title,
        "thumbnailUrl": str(thumb_url),
        "access_token": access_token,
        "refresh_token": refresh_token,
        "expires_at": expires_at,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    _save_connection_store(conn, profile_id=profile_id)

    return {
        "connection": conn,
        "sealed_cookie": seal_youtube_connection(conn),
        "status": sanitize_youtube_status(conn),
    }


def get_valid_youtube_access_token(
    connection: Optional[Dict[str, Any]],
    *,
    profile_id: Optional[str] = None,
) -> Tuple[str, Dict[str, Any], bool]:
    """
    Validates stored access token expiry and refreshes via `refresh_token` if
    within 5 minutes of expiry (300s). Raises `YouTubeAuthError('REAUTH_REQUIRED')`
    if missing credentials or Google returns `invalid_grant`.
    """
    if not connection or not connection.get("channelId"):
        raise YouTubeAuthError("REAUTH_REQUIRED", "Connect your YouTube channel before publishing Shorts.")

    token = str(connection.get("access_token") or "").strip()
    refresh_token = str(connection.get("refresh_token") or "").strip()
    expires_raw = connection.get("expires_at")

    needs_refresh = not bool(token)
    if not needs_refresh and expires_raw:
        try:
            exp_dt = datetime.fromisoformat(str(expires_raw).replace("Z", "+00:00"))
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=timezone.utc)
            if (exp_dt - datetime.now(timezone.utc)).total_seconds() <= YT_REFRESH_THRESHOLD_SECONDS:
                needs_refresh = True
        except Exception:
            needs_refresh = True
    elif not expires_raw:
        needs_refresh = True

    if not needs_refresh:
        return token, connection, False

    if not refresh_token:
        raise YouTubeAuthError("REAUTH_REQUIRED", "YouTube session expired. Please reconnect YouTube.")

    client_id = _yt_client_id()
    client_secret = _yt_client_secret()
    if not client_id or not client_secret:
        raise RuntimeError("GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are not configured.")

    resp = requests.post(
        GOOGLE_OAUTH_TOKEN_URL,
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=15,
    )
    data = resp.json() if resp.content else {}
    err_code = str(data.get("error") or "").lower()
    if resp.status_code >= 400 or not data.get("access_token"):
        if err_code == "invalid_grant" or "invalid_grant" in str(data.get("error_description") or "").lower():
            raise YouTubeAuthError(
                "REAUTH_REQUIRED",
                "YouTube authorization expired or was revoked (invalid_grant). Please reconnect YouTube.",
            )
        raise YouTubeAuthError(
            "REAUTH_REQUIRED",
            str(data.get("error_description") or data.get("error") or "Failed refreshing YouTube access token."),
        )

    new_access = str(data["access_token"]).strip()
    expires_in = int(data.get("expires_in") or 3600)
    new_expires_at = (datetime.now(timezone.utc) + timedelta(seconds=expires_in)).isoformat()
    updated = {
        **connection,
        "access_token": new_access,
        "refresh_token": str(data.get("refresh_token") or refresh_token).strip(),
        "expires_at": new_expires_at,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    _save_connection_store(updated, profile_id=profile_id)
    return new_access, updated, True


def ensure_fresh_youtube_token(
    connection: Optional[Dict[str, Any]],
    *,
    profile_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Returns a YouTube connection dict with a guaranteed fresh `access_token`."""
    token, updated, _ = get_valid_youtube_access_token(connection, profile_id=profile_id)
    if not updated.get("access_token") and token:
        updated = {**updated, "access_token": token}
    return updated


def disconnect_youtube_connection(
    connection: Optional[Dict[str, Any]],
    *,
    profile_id: Optional[str] = None,
) -> None:
    if connection:
        tok = str(connection.get("refresh_token") or connection.get("access_token") or "").strip()
        if tok:
            try:
                requests.post(
                    GOOGLE_OAUTH_REVOKE_URL,
                    data={"token": tok},
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                    timeout=5,
                )
            except Exception as exc:
                _log.warning("Google OAuth token revoke warning: %s", redact_sensitive_text(str(exc)))
        _delete_connection_store(channel_id=connection.get("channelId"), profile_id=profile_id)
    elif profile_id:
        _delete_connection_store(profile_id=profile_id)


# ---------------------------------------------------------------------------
# SSRF-Safe MP4 Retrieval + YouTube Resumable Shorts Upload
# ---------------------------------------------------------------------------

def _sanitize_youtube_title(raw_title: Optional[str], fallback_text: str = "", *, video_format: str = "shorts") -> str:
    src = (raw_title or "").strip()
    is_long = str(video_format or "shorts").strip().lower() == "long_form"
    if not src:
        first_line = next((ln.strip() for ln in (fallback_text or "").splitlines() if ln.strip()), "")
        if is_long:
            src = first_line[:95] if first_line else "Mehfil Voice Studio Compilation"
        else:
            src = f"{first_line[:90]} #Shorts" if first_line else "Mehfil Voice Studio #Shorts"
    if is_long:
        src = re.sub(r"#shorts\b", "", src, flags=re.IGNORECASE).strip()
    # Strip ASCII control chars & forbidden angle brackets
    cleaned = re.sub(r"[\x00-\x1f\x7f<>]", " ", src).strip()
    cleaned = re.sub(r"\s+", " ", cleaned) or (
        "Mehfil Voice Studio Compilation" if is_long else "Mehfil Voice Studio #Shorts"
    )
    if len(cleaned) > 100:
        cleaned = cleaned[:100].rstrip()
    return cleaned


def _sanitize_youtube_tags(raw_tags: Optional[List[str]], *, video_format: str = "shorts") -> List[str]:
    is_long = str(video_format or "shorts").strip().lower() == "long_form"
    default_tags = [t for t in DEFAULT_YT_TAGS if t.lower() != "shorts"] if is_long else list(DEFAULT_YT_TAGS)
    if is_long:
        default_tags.extend(["Shayari Compilation", "Relaxing Poetry", "Late Night Mehfil"])
    base = list(raw_tags) if isinstance(raw_tags, list) and raw_tags else default_tags
    out: List[str] = []
    total_chars = 0
    seen = set()
    for tag in base:
        t = re.sub(r"[^A-Za-z0-9\u0900-\u097F\u0600-\u06FF _-]", "", str(tag or "").lstrip("#")).strip()
        if not t or (is_long and t.lower() == "shorts"):
            continue
        low = t.lower()
        if low in seen:
            continue
        if total_chars + len(t) > 460 or len(out) >= 15:
            break
        seen.add(low)
        out.append(t)
        total_chars += len(t)
    return out or default_tags


def _validate_video_url_access(
    video_url: str,
    *,
    owner_user_id: Optional[str] = None,
) -> str:
    clean_url = (video_url or "").strip()
    if not clean_url:
        raise ValueError("videoUrl is required to publish a YouTube Short.")
    if clean_url.lower().startswith(("http://", "https://")):
        ok, status_code, reason = validate_user_owned_r2_url(
            clean_url,
            user_id=owner_user_id,
            allow_local_offline=False,
        )
        if not ok:
            if status_code == 403:
                raise PermissionError(reason)
            raise ValueError(reason)
    return clean_url


def _stage_video_file_for_upload(
    video_url: str,
    *,
    owner_user_id: Optional[str] = None,
) -> Tuple[Path, bool, int]:
    """
    Streams the rendered 9:16 MP4 strictly from caller's own Cloudflare R2
    `users/<opaque_user_hash>/` directory to a bounded temp file (avoiding
    holding up to 250 MB in RAM), or resolves a validated local studio export.
    Returns `(file_path, is_temp_download, byte_length)`.
    """
    clean_url = _validate_video_url_access(video_url, owner_user_id=owner_user_id)

    if clean_url.lower().startswith(("http://", "https://")):
        tmp_fd, tmp_name = tempfile.mkstemp(prefix="yt_up_", suffix=".mp4")
        os.close(tmp_fd)
        tmp_path = Path(tmp_name)
        total = 0
        try:
            with requests.get(clean_url, stream=True, timeout=90) as dl_resp:
                if dl_resp.status_code >= 400:
                    raise RuntimeError(f"Could not download staged MP4 from Cloudflare R2 (HTTP {dl_resp.status_code}).")
                cl_header = dl_resp.headers.get("Content-Length")
                if cl_header and int(cl_header) > MAX_SHORTS_UPLOAD_BYTES:
                    raise ValueError("Staged MP4 video exceeds 250 MB upload limit.")
                with open(tmp_path, "wb") as out_f:
                    for chunk in dl_resp.iter_content(chunk_size=1024 * 1024):
                        if not chunk:
                            continue
                        total += len(chunk)
                        if total > MAX_SHORTS_UPLOAD_BYTES:
                            raise ValueError("Staged MP4 video exceeds 250 MB upload limit.")
                        out_f.write(chunk)
            if total <= 0:
                raise ValueError("Staged MP4 video is empty.")
            return tmp_path, True, total
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

    # Local offline development fallback (/static/output/<name> or /exports/<name>)
    rel = clean_url.split("?", 1)[0].split("#", 1)[0]
    candidate: Optional[Path] = None
    if rel.startswith("/static/output/"):
        name = Path(rel).name
        candidate = (OUTPUT_STATIC_DIR / name).resolve()
        if candidate.parent != OUTPUT_STATIC_DIR.resolve():
            candidate = None
    elif rel.startswith("/exports/"):
        name = Path(rel).name
        candidate = (EXPORTS_DIR / name).resolve()
        if candidate.parent != EXPORTS_DIR.resolve():
            candidate = None

    if candidate and candidate.is_file():
        size = candidate.stat().st_size
        if 0 < size <= MAX_SHORTS_UPLOAD_BYTES:
            return candidate, False, size
        raise ValueError("Local MP4 video is empty or exceeds 250 MB upload limit.")

    raise ValueError("videoUrl must be a trusted Cloudflare R2 HTTPS URL or valid staged local MP4.")


def publish_youtube_short(
    *,
    connection: Optional[Dict[str, Any]],
    video_url: str,
    title: str,
    description: str = "",
    tags: Optional[List[str]] = None,
    privacy_status: str = "public",
    profile_id: Optional[str] = None,
    owner_user_id: Optional[str] = None,
    script_text: str = "",
    video_format: str = "shorts",
    chapters: Optional[List[Dict[str, Any]]] = None,
    bucket: str = "",
    challenge_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Executes Google YouTube Data API v3 2-Step Resumable Upload for either 9:16 Shorts
    (`video_format='shorts'`) or 16:9 long-form compilations (`video_format='long_form'`).
    """
    fmt = "long_form" if str(video_format or "shorts").strip().lower() == "long_form" else "shorts"
    effective_uid = owner_user_id or profile_id or (f"yt_{connection['channelId']}" if connection and connection.get("channelId") else None)
    _validate_video_url_access(video_url, owner_user_id=effective_uid)
    access_token, updated_conn, was_refreshed = get_valid_youtube_access_token(
        connection, profile_id=profile_id
    )
    video_path, is_temp_download, byte_length = _stage_video_file_for_upload(
        video_url, owner_user_id=effective_uid
    )
    try:
        clean_title = _sanitize_youtube_title(title, fallback_text=script_text or description, video_format=fmt)
        clean_privacy = str(privacy_status or "public").strip().lower()
        if clean_privacy not in ("public", "unlisted", "private"):
            clean_privacy = "public"
        clean_tags = _sanitize_youtube_tags(tags, video_format=fmt)

        desc_body = (description or script_text or clean_title).strip()
        if fmt == "long_form":
            from backend.services.growth_engine import format_youtube_chapters
            desc_body = re.sub(r"#shorts\b", "", desc_body, flags=re.IGNORECASE).strip()
            chapter_block = format_youtube_chapters(chapters)
            if chapter_block and "00:00" not in desc_body:
                desc_body = f"{desc_body}\n\nChapters:\n{chapter_block}".strip()
        else:
            if "#shorts" not in desc_body.lower():
                desc_body = f"{desc_body}\n\n#Shorts".strip()
        clean_desc = desc_body[:5000]

        metadata_body = {
            "snippet": {
                "title": clean_title,
                "description": clean_desc,
                "tags": clean_tags,
                "categoryId": "22",
            },
            "status": {
                "privacyStatus": clean_privacy,
                "selfDeclaredMadeForKids": False,
            },
        }

        init_resp = requests.post(
            f"{YT_RESUMABLE_UPLOAD_URL}?uploadType=resumable&part=snippet,status",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
                "X-Upload-Content-Type": "video/mp4",
                "X-Upload-Content-Length": str(byte_length),
            },
            json=metadata_body,
            timeout=30,
        )
        if init_resp.status_code == 401:
            raise YouTubeAuthError("REAUTH_REQUIRED", "YouTube session unauthorized. Please reconnect YouTube.")
        if init_resp.status_code >= 400:
            err_json = init_resp.json() if init_resp.content else {}
            err_msg = ((err_json.get("error") or {}).get("message")) or init_resp.text[:250] or "Resumable upload init failed."
            raise RuntimeError(f"YouTube upload session failed (HTTP {init_resp.status_code}): {err_msg}")

        upload_location = init_resp.headers.get("Location") or init_resp.headers.get("location") or ""
        if not upload_location:
            raise RuntimeError("YouTube resumable upload response omitted Location URI header.")

        put_resp = None
        last_exc: Optional[Exception] = None
        for attempt in range(3):
            try:
                with open(video_path, "rb") as vf:
                    put_resp = requests.put(
                        upload_location,
                        headers={
                            "Content-Type": "video/mp4",
                            "Content-Length": str(byte_length),
                        },
                        data=vf,
                        timeout=180,
                    )
                if put_resp.status_code < 500:
                    break
            except requests.RequestException as exc:
                last_exc = exc
            if attempt < 2:
                time.sleep(1.0 * (attempt + 1))

        if put_resp is None:
            raise RuntimeError(f"YouTube MP4 upload failed: {last_exc}")
        if put_resp.status_code == 401:
            raise YouTubeAuthError("REAUTH_REQUIRED", "YouTube upload session expired. Please reconnect YouTube.")
        if put_resp.status_code >= 400:
            err_json = put_resp.json() if put_resp.content else {}
            err_msg = ((err_json.get("error") or {}).get("message")) or put_resp.text[:250] or "MP4 byte upload failed."
            raise RuntimeError(f"YouTube video upload failed (HTTP {put_resp.status_code}): {err_msg}")

        up_data = put_resp.json() if put_resp.content else {}
        video_id = str(up_data.get("id") or "").strip()
        if not video_id:
            raise RuntimeError("YouTube upload completed without returning a videoId.")

        shorts_url = (
            f"https://www.youtube.com/watch?v={video_id}"
            if fmt == "long_form"
            else f"https://youtube.com/shorts/{video_id}"
        )

        # Best-effort publish log if user also has a creator profile UUID
        if profile_id:
            try:
                save_post_record(
                    user_id=profile_id,
                    title=clean_title,
                    script_text=script_text or clean_desc,
                    caption=clean_desc,
                    hashtags=" ".join(f"#{t}" for t in clean_tags),
                    media_type="REELS",
                    media_url=video_url,
                    status="published",
                    ig_media_id=f"yt:{video_id}",
                    permalink=shorts_url,
                    bucket=bucket,
                    challenge_meta=challenge_meta,
                )
            except Exception as exc:
                _log.warning("YouTube post history save skipped: %s", redact_sensitive_text(str(exc)))

        return {
            "ok": True,
            "success": True,
            "videoId": video_id,
            "shortsUrl": shorts_url,
            "watchUrl": f"https://www.youtube.com/watch?v={video_id}",
            "videoFormat": fmt,
            "title": clean_title,
            "privacyStatus": clean_privacy,
            "byteLength": byte_length,
            "channelId": updated_conn.get("channelId"),
            "channelTitle": updated_conn.get("channelTitle"),
            "updated_connection": updated_conn,
            "token_refreshed": was_refreshed,
        }
    finally:
        if is_temp_download:
            video_path.unlink(missing_ok=True)
