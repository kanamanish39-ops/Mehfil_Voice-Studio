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

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlencode

import requests

from backend.config import EXPORTS_DIR, OUTPUT_STATIC_DIR
from backend.services.instagram_service import _b64u_decode, _b64u_encode, _session_secret
from backend.services.r2_storage import is_allowed_staged_media_url
from backend.services.supabase_service import (
    _load_local_store,
    _save_local_store,
    _service_headers,
    _supabase_base_url,
    is_supabase_configured,
    save_post_record,
)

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


def validate_safe_next_path(next_path: Optional[str]) -> str:
    clean = (next_path or "").strip()
    if not clean or not clean.startswith("/") or clean.startswith("//") or "\\" in clean:
        return "/"
    return clean


# ---------------------------------------------------------------------------
# Signed State & Authenticated Encryption Helpers for Server-Only Cookies
# ---------------------------------------------------------------------------

def _derive_yt_keys() -> Tuple[bytes, bytes]:
    secret_bytes = _session_secret().encode("utf-8")
    enc_key = hmac.new(secret_bytes, b"mehfil:yt:enc:v1", hashlib.sha256).digest()
    mac_key = hmac.new(secret_bytes, b"mehfil:yt:mac:v1", hashlib.sha256).digest()
    return enc_key, mac_key


def _ctr_xor(key: bytes, nonce: bytes, data: bytes) -> bytes:
    out = bytearray(len(data))
    counter = 0
    offset = 0
    while offset < len(data):
        block = hashlib.sha256(key + nonce + counter.to_bytes(4, "big")).digest()
        chunk_len = min(len(block), len(data) - offset)
        for i in range(chunk_len):
            out[offset + i] = data[offset + i] ^ block[i]
        offset += chunk_len
        counter += 1
    return bytes(out)


def seal_youtube_connection(connection: Dict[str, Any]) -> str:
    """Encrypts & HMAC-authenticates a YouTube OAuth connection payload for HttpOnly cookie storage."""
    payload = {
        "channelId": str(connection.get("channelId") or ""),
        "channelTitle": str(connection.get("channelTitle") or ""),
        "thumbnailUrl": str(connection.get("thumbnailUrl") or ""),
        "access_token": str(connection.get("access_token") or ""),
        "refresh_token": str(connection.get("refresh_token") or ""),
        "expires_at": connection.get("expires_at"),
        "updated_at": connection.get("updated_at") or datetime.now(timezone.utc).isoformat(),
    }
    raw_bytes = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    enc_key, mac_key = _derive_yt_keys()
    nonce = os.urandom(16)
    cipher = _ctr_xor(enc_key, nonce, raw_bytes)
    body = f"yt1.{_b64u_encode(nonce)}.{_b64u_encode(cipher)}"
    tag = hmac.new(mac_key, body.encode("ascii"), hashlib.sha256).digest()
    return f"{body}.{_b64u_encode(tag)}"


def unseal_youtube_connection(cookie_value: Optional[str]) -> Optional[Dict[str, Any]]:
    raw = (cookie_value or "").strip()
    if not raw or raw.count(".") != 3:
        return None
    ver, nonce_b64, cipher_b64, tag_b64 = raw.split(".", 3)
    if ver != "yt1":
        return None
    body = f"{ver}.{nonce_b64}.{cipher_b64}"
    _, mac_key = _derive_yt_keys()
    expected_tag = hmac.new(mac_key, body.encode("ascii"), hashlib.sha256).digest()
    try:
        actual_tag = _b64u_decode(tag_b64)
        nonce = _b64u_decode(nonce_b64)
        cipher = _b64u_decode(cipher_b64)
    except Exception:
        return None
    if not hmac.compare_digest(expected_tag, actual_tag) or len(nonce) != 16:
        return None
    try:
        enc_key, _ = _derive_yt_keys()
        plain = _ctr_xor(enc_key, nonce, cipher)
        obj = json.loads(plain.decode("utf-8"))
        if not isinstance(obj, dict) or not obj.get("channelId"):
            return None
        return obj
    except Exception:
        return None


def create_youtube_state_token(state: str, next_path: str = "/") -> str:
    payload = {
        "state": str(state),
        "next": validate_safe_next_path(next_path),
        "exp": int(time.time()) + 600,
    }
    body_b64 = _b64u_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    _, mac_key = _derive_yt_keys()
    sig = hmac.new(mac_key, body_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{body_b64}.{_b64u_encode(sig)}"


def verify_youtube_state_token(token: Optional[str]) -> Optional[Dict[str, Any]]:
    raw = (token or "").strip()
    if not raw or "." not in raw:
        return None
    body_b64, sig_b64 = raw.split(".", 1)
    _, mac_key = _derive_yt_keys()
    expected_sig = hmac.new(mac_key, body_b64.encode("ascii"), hashlib.sha256).digest()
    try:
        actual_sig = _b64u_decode(sig_b64)
        if not hmac.compare_digest(expected_sig, actual_sig):
            return None
        payload = json.loads(_b64u_decode(body_b64).decode("utf-8"))
    except Exception:
        return None
    if not isinstance(payload, dict) or not payload.get("state"):
        return None
    if int(payload.get("exp") or 0) <= int(time.time()):
        return None
    payload["next"] = validate_safe_next_path(payload.get("next"))
    return payload


# ---------------------------------------------------------------------------
# Best-Effort Persistence (Supabase `youtube_connections` + Local Hybrid)
# ---------------------------------------------------------------------------

def _save_connection_store(conn: Dict[str, Any], profile_id: Optional[str] = None) -> None:
    channel_id = str(conn.get("channelId") or "").strip()
    if not channel_id:
        return
    now_iso = datetime.now(timezone.utc).isoformat()
    record = {
        "yt_channel_id": channel_id,
        "profile_id": profile_id or None,
        "channel_title": str(conn.get("channelTitle") or ""),
        "thumbnail_url": str(conn.get("thumbnailUrl") or ""),
        "access_token": str(conn.get("access_token") or ""),
        "refresh_token": str(conn.get("refresh_token") or ""),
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
        requests.post(
            f"{base}/rest/v1/youtube_connections",
            headers=_service_headers({"Prefer": "return=minimal,resolution=merge-duplicates"}),
            params={"on_conflict": "yt_channel_id"},
            json=payload,
            timeout=8,
        )
    except Exception:
        pass


def _load_connection_store(channel_id: Optional[str] = None, profile_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    if not is_supabase_configured():
        with _YT_STORE_LOCK:
            store = _load_local_store()
            yt_map = store.get("youtube_connections") or {}
            row = None
            if channel_id and channel_id in yt_map:
                row = yt_map[channel_id]
            elif profile_id:
                for item in yt_map.values():
                    if item.get("profile_id") == profile_id:
                        row = item
                        break
            elif not channel_id and not profile_id and len(yt_map) == 1:
                row = next(iter(yt_map.values()))
            if not row:
                return None
            return {
                "channelId": row.get("yt_channel_id") or "",
                "channelTitle": row.get("channel_title") or "",
                "thumbnailUrl": row.get("thumbnail_url") or "",
                "access_token": row.get("access_token") or "",
                "refresh_token": row.get("refresh_token") or "",
                "expires_at": row.get("expires_at"),
            }

    try:
        base = _supabase_base_url()
        params: Dict[str, str] = {"select": "*"}
        if channel_id:
            params["yt_channel_id"] = f"eq.{channel_id}"
        elif profile_id:
            params["profile_id"] = f"eq.{profile_id}"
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
        return {
            "channelId": row.get("yt_channel_id") or "",
            "channelTitle": row.get("channel_title") or "",
            "thumbnailUrl": row.get("thumbnail_url") or "",
            "access_token": row.get("access_token") or "",
            "refresh_token": row.get("refresh_token") or "",
            "expires_at": row.get("expires_at"),
        }
    except Exception:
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
        params = {}
        if channel_id:
            params["yt_channel_id"] = f"eq.{channel_id}"
        elif profile_id:
            params["profile_id"] = f"eq.{profile_id}"
        else:
            return
        requests.delete(
            f"{base}/rest/v1/youtube_connections",
            headers=_service_headers(),
            params=params,
            timeout=8,
        )
    except Exception:
        pass


def resolve_youtube_connection(
    *,
    cookie_value: Optional[str] = None,
    profile_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """
    Resolves active YouTube OAuth connection from encrypted HttpOnly cookie first,
    enriching any missing `refresh_token` from Supabase/local store when available.
    """
    conn = unseal_youtube_connection(cookie_value)
    if conn:
        if not conn.get("refresh_token"):
            stored = _load_connection_store(channel_id=conn.get("channelId"), profile_id=profile_id)
            if stored and stored.get("refresh_token"):
                conn["refresh_token"] = stored["refresh_token"]
        return conn
    if profile_id:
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

def build_youtube_login_url(*, state: str, fallback_redirect_uri: str = "") -> str:
    client_id = _yt_client_id()
    client_secret = _yt_client_secret()
    if not client_id or not client_secret:
        raise RuntimeError(
            "GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET must be configured for YouTube OAuth."
        )
    redirect_uri = _yt_redirect_uri(fallback_redirect_uri)
    params = urlencode({
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": YT_SCOPES,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    })
    return f"{GOOGLE_OAUTH_AUTH_URL}?{params}"


def complete_youtube_login(
    *,
    code: str,
    fallback_redirect_uri: str = "",
    existing_connection: Optional[Dict[str, Any]] = None,
    profile_id: Optional[str] = None,
) -> Dict[str, Any]:
    client_id = _yt_client_id()
    client_secret = _yt_client_secret()
    if not client_id or not client_secret:
        raise RuntimeError("GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET must be configured.")

    redirect_uri = _yt_redirect_uri(fallback_redirect_uri)
    tok_resp = requests.post(
        GOOGLE_OAUTH_TOKEN_URL,
        data={
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=15,
    )
    tok_data = tok_resp.json() if tok_resp.content else {}
    access_token = (tok_data.get("access_token") or "").strip()
    if tok_resp.status_code >= 400 or not access_token:
        err = tok_data.get("error_description") or tok_data.get("error") or "Failed exchanging Google OAuth code."
        raise RuntimeError(str(err))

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
            except Exception:
                pass
        _delete_connection_store(channel_id=connection.get("channelId"), profile_id=profile_id)
    elif profile_id:
        _delete_connection_store(profile_id=profile_id)


# ---------------------------------------------------------------------------
# SSRF-Safe MP4 Retrieval + YouTube Resumable Shorts Upload
# ---------------------------------------------------------------------------

def _sanitize_youtube_title(raw_title: str, fallback_text: str = "") -> str:
    src = (raw_title or "").strip()
    if not src:
        first_line = next((ln.strip() for ln in (fallback_text or "").splitlines() if ln.strip()), "")
        src = f"{first_line[:90]} #Shorts" if first_line else "Mehfil Voice Studio #Shorts"
    # Strip ASCII control chars & forbidden angle brackets
    cleaned = re.sub(r"[\x00-\x1f\x7f<>]", " ", src).strip()
    cleaned = re.sub(r"\s+", " ", cleaned) or "Mehfil Voice Studio #Shorts"
    if len(cleaned) > 100:
        cleaned = cleaned[:100].rstrip()
    return cleaned


def _sanitize_youtube_tags(raw_tags: Optional[List[str]]) -> List[str]:
    base = list(raw_tags) if isinstance(raw_tags, list) and raw_tags else list(DEFAULT_YT_TAGS)
    out: List[str] = []
    total_chars = 0
    seen = set()
    for tag in base:
        t = re.sub(r"[^A-Za-z0-9\u0900-\u097F\u0600-\u06FF _-]", "", str(tag or "").lstrip("#")).strip()
        if not t:
            continue
        low = t.lower()
        if low in seen:
            continue
        if total_chars + len(t) > 460 or len(out) >= 15:
            break
        seen.add(low)
        out.append(t)
        total_chars += len(t)
    return out or list(DEFAULT_YT_TAGS)


def _resolve_and_fetch_video_bytes(video_url: str) -> bytes:
    """
    Reads the rendered 9:16 MP4 strictly from our trusted Cloudflare R2 domain
    (anti-SSRF), or from validated local studio exports when running offline without R2.
    """
    clean_url = (video_url or "").strip()
    if not clean_url:
        raise ValueError("videoUrl is required to publish a YouTube Short.")

    if clean_url.lower().startswith(("http://", "https://")):
        if not is_allowed_staged_media_url(clean_url):
            raise ValueError(
                "videoUrl must belong to the trusted Cloudflare R2 domain (R2_PUBLIC_URL)."
            )
        dl_resp = requests.get(clean_url, timeout=90)
        if dl_resp.status_code >= 400:
            raise RuntimeError(f"Could not download staged MP4 from Cloudflare R2 (HTTP {dl_resp.status_code}).")
        data = dl_resp.content or b""
        if not data or len(data) > MAX_SHORTS_UPLOAD_BYTES:
            raise ValueError("Staged MP4 video is empty or exceeds 250 MB upload limit.")
        return data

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
        data = candidate.read_bytes()
        if data and len(data) <= MAX_SHORTS_UPLOAD_BYTES:
            return data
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
    script_text: str = "",
) -> Dict[str, Any]:
    """
    Executes Google YouTube Data API v3 2-Step Resumable Upload:
      Step 1: POST resumable init -> extract Location URI
      Step 2: PUT MP4 bytes -> return { ok: True, videoId, shortsUrl }
    """
    access_token, updated_conn, was_refreshed = get_valid_youtube_access_token(
        connection, profile_id=profile_id
    )
    video_bytes = _resolve_and_fetch_video_bytes(video_url)
    byte_length = len(video_bytes)

    clean_title = _sanitize_youtube_title(title, fallback_text=script_text or description)
    clean_privacy = str(privacy_status or "public").strip().lower()
    if clean_privacy not in ("public", "unlisted", "private"):
        clean_privacy = "public"
    clean_tags = _sanitize_youtube_tags(tags)

    desc_body = (description or script_text or clean_title).strip()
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
            put_resp = requests.put(
                upload_location,
                headers={
                    "Content-Type": "video/mp4",
                    "Content-Length": str(byte_length),
                },
                data=video_bytes,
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

    shorts_url = f"https://youtube.com/shorts/{video_id}"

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
            )
        except Exception:
            pass

    return {
        "ok": True,
        "success": True,
        "videoId": video_id,
        "shortsUrl": shorts_url,
        "title": clean_title,
        "privacyStatus": clean_privacy,
        "byteLength": byte_length,
        "channelId": updated_conn.get("channelId"),
        "channelTitle": updated_conn.get("channelTitle"),
        "updated_connection": updated_conn,
        "token_refreshed": was_refreshed,
    }
