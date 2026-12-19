"""
Mehfil Voice Studio - Centralized Identity, Session & Owner Guard
=================================================================
Server-only request authentication, owner allowlist enforcement, Origin/CSRF
validation, and safe open-redirect sanitization across all FastAPI endpoints.
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, Optional, Set, Tuple
from urllib.parse import urlparse

from fastapi import HTTPException, Request

NO_STORE_HEADERS: Dict[str, str] = {
    "Cache-Control": "no-store, no-cache, must-revalidate, private",
    "Pragma": "no-cache",
    "Expires": "0",
    "Vary": "Cookie",
}

_STATIC_ALLOWED_ORIGINS: Set[str] = {
    "https://mehfilvoicestudio.com",
    "https://www.mehfilvoicestudio.com",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
}

_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def is_production_auth_enforced() -> bool:
    """
    Requires signed-in verified creator session on hosted deployments
    (Vercel, Railway, Render, Fly.io, or `REQUIRE_INSTAGRAM_AUTH=1`), while
    preserving seamless local studio dev on localhost without forced login.
    """
    return bool(
        _env("VERCEL")
        or _env("VERCEL_ENV")
        or _env("RAILWAY_ENVIRONMENT")
        or _env("RAILWAY_ENVIRONMENT_NAME")
        or _env("RAILWAY_SERVICE_ID")
        or _env("FLY_APP_NAME")
        or _env("RENDER")
        or _env("REQUIRE_INSTAGRAM_AUTH") in ("1", "true", "TRUE", "yes")
    )


def is_https_request(request: Request) -> bool:
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "").lower()
    if "https" in proto:
        return True
    host = (request.headers.get("host") or "").lower()
    return "mehfilvoicestudio.com" in host or host.endswith(".vercel.app") or host.endswith(".railway.app")


def sanitize_redirect_path(next_path: Optional[str]) -> str:
    """
    Strict internal redirect validator: permits ONLY relative single-slash
    paths (`/studio`, `/?tab=1`), blocking `//evil.com`, schemes (`https:`,
    `javascript:`), backslashes, and control characters.
    """
    raw = (next_path or "").strip()
    if not raw:
        return "/"
    if any(ch in raw for ch in ("\r", "\n", "\x00", "\\")):
        return "/"
    if not raw.startswith("/") or raw.startswith("//"):
        return "/"
    if _SCHEME_RE.match(raw):
        return "/"
    parsed = urlparse(raw)
    if parsed.scheme or parsed.netloc:
        return "/"
    return raw


def parse_owner_allowlists() -> Tuple[Set[str], Set[str]]:
    """Parses server-only `OWNER_ALLOWED_EMAILS` and `OWNER_ALLOWED_IG_USERNAMES`."""
    emails = {
        part.strip().lower()
        for part in _env("OWNER_ALLOWED_EMAILS").split(",")
        if part.strip()
    }
    ig_usernames = {
        part.strip().lstrip("@").lower()
        for part in _env("OWNER_ALLOWED_IG_USERNAMES").split(",")
        if part.strip().lstrip("@")
    }
    return emails, ig_usernames


def is_owner_session(session: Optional[Dict[str, Any]]) -> bool:
    """
    Matches verified session identity strictly against owner allowlists.
    Fails closed (`False`) if session is missing/unverified or allowlists are unset.
    """
    if not session or not isinstance(session, dict):
        return False
    if not session.get("verified") or session.get("is_local_fallback"):
        return False
    # YouTube-only sessions never grant owner administrative rights
    if session.get("auth_type") == "youtube":
        return False

    allowed_emails, allowed_ig = parse_owner_allowlists()
    if not allowed_emails and not allowed_ig:
        return False

    email = str(session.get("email") or "").strip().lower()
    ig_user = str(session.get("ig_username") or "").strip().lstrip("@").lower()
    if ig_user and ig_user in allowed_ig:
        return True

    if not email and allowed_emails and session.get("auth_type") == "instagram":
        pid = str(session.get("profile_id") or "").strip()
        if pid:
            from backend.services.supabase_service import get_creator_owner_email

            email = get_creator_owner_email(pid)

    if email and email in allowed_emails:
        return True

    return False


def get_session(
    request: Request,
    *,
    allow_yt_session: bool = True,
    allow_local_fallback: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Resolves verified caller session strictly from HMAC/GCM HttpOnly cookies.
    NEVER trusts userId, email, igUserId, or isOwner passed in JSON bodies,
    query strings, or untrusted headers.
    """
    from backend.services.instagram_service import (
        SESSION_COOKIE_NAME,
        verify_session_token,
    )
    from backend.services.supabase_service import (
        get_creator_profile,
        get_or_create_local_creator,
        sanitize_public_profile,
    )
    from backend.services.youtube_service import (
        YT_TOKEN_COOKIE_NAME,
        unseal_youtube_connection,
    )

    session_raw = request.cookies.get(SESSION_COOKIE_NAME) or ""
    session_data = verify_session_token(session_raw) if session_raw else None
    if session_data:
        profile = get_creator_profile(session_data["profile_id"], include_secrets=False)
        if profile and str(profile.get("ig_user_id") or "") == str(session_data.get("ig_user_id") or ""):
            enriched = dict(profile)
            enriched["user_id"] = enriched["profile_id"]
            enriched["userId"] = enriched["profile_id"]
            enriched["verified"] = True
            enriched["is_local_fallback"] = False
            enriched["auth_type"] = "instagram"
            owner_flag = is_owner_session(enriched)
            enriched["isOwner"] = owner_flag
            enriched["is_owner"] = owner_flag
            return enriched

    if allow_yt_session:
        yt_raw = request.cookies.get(YT_TOKEN_COOKIE_NAME) or ""
        yt_conn = unseal_youtube_connection(yt_raw) if yt_raw else None
        if yt_conn and yt_conn.get("channelId") and (yt_conn.get("access_token") or yt_conn.get("refresh_token")):
            ch_id = str(yt_conn["channelId"])
            yt_uid = f"yt_{ch_id}"
            return {
                "profile_id": yt_uid,
                "user_id": yt_uid,
                "userId": yt_uid,
                "ig_user_id": "",
                "ig_username": "",
                "full_name": str(yt_conn.get("channelTitle") or "YouTube Creator"),
                "avatar_url": str(yt_conn.get("thumbnailUrl") or ""),
                "account_type": "YOUTUBE",
                "free_tier": True,
                "ig_connected": False,
                "yt_connected": True,
                "verified": True,
                "is_local_fallback": False,
                "auth_type": "youtube",
                "isOwner": False,
                "is_owner": False,
            }

    if allow_local_fallback and not is_production_auth_enforced():
        local_pub = dict(sanitize_public_profile(get_or_create_local_creator()) or {})
        local_pub["user_id"] = local_pub.get("profile_id", "")
        local_pub["userId"] = local_pub.get("profile_id", "")
        local_pub["verified"] = False
        local_pub["is_local_fallback"] = True
        local_pub["auth_type"] = "local_fallback"
        local_pub["isOwner"] = False
        local_pub["is_owner"] = False
        return local_pub

    return None


def require_auth(
    request: Request,
    *,
    allow_yt_session: bool = False,
    allow_local_fallback_in_dev: bool = False,
) -> Dict[str, Any]:
    """Enforces an authenticated session; returns 401 + no-store if unauthenticated."""
    sess = get_session(
        request,
        allow_yt_session=allow_yt_session,
        allow_local_fallback=allow_local_fallback_in_dev,
    )
    if not sess:
        raise HTTPException(
            status_code=401,
            detail="Authentication required. Please sign in with Instagram first.",
            headers={**NO_STORE_HEADERS, "X-Mehfil-Auth": "required"},
        )
    return sess


def require_owner(request: Request) -> Dict[str, Any]:
    """
    Strictly permits only verified owner sessions matching OWNER_ALLOWED_* allowlists.
    Returns 401 when unauthenticated and 403 Forbidden (zero detail leak) for non-owners.
    """
    sess = get_session(request, allow_yt_session=False, allow_local_fallback=False)
    if not sess:
        raise HTTPException(
            status_code=401,
            detail="Authentication required.",
            headers={**NO_STORE_HEADERS, "X-Mehfil-Auth": "required"},
        )
    if not is_owner_session(sess):
        raise HTTPException(
            status_code=403,
            detail="Forbidden",
            headers=NO_STORE_HEADERS,
        )
    return sess


def _allowed_origins() -> Set[str]:
    allowed = set(_STATIC_ALLOWED_ORIGINS)
    for host_env in ("VERCEL_URL", "VERCEL_BRANCH_URL", "VERCEL_PROJECT_PRODUCTION_URL"):
        h = _env(host_env).lower().strip("/")
        if h:
            allowed.add(f"https://{h}")
    extra = _env("MEHFIL_ALLOWED_ORIGINS")
    if extra:
        for item in extra.split(","):
            clean = item.strip().rstrip("/").lower()
            if clean:
                allowed.add(clean)
    return allowed


def _normalize_origin(raw_url: str) -> Optional[str]:
    clean = (raw_url or "").strip()
    if not clean or clean.lower() == "null":
        return None
    parsed = urlparse(clean)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return None
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def assert_same_origin(request: Request) -> None:
    """
    CSRF defense for state-changing requests (POST, PUT, PATCH, DELETE):
    - Rejects cross-site `Sec-Fetch-Site: cross-site`.
    - Validates `Origin` or `Referer` against strict studio origins.
    - Rejects stripped/missing Origin+Referer on real non-testclient traffic in hosted prod.
    """
    method = (request.method or "GET").upper()
    if method in ("GET", "HEAD", "OPTIONS"):
        return

    sec_fetch = (request.headers.get("sec-fetch-site") or "").strip().lower()
    if sec_fetch == "cross-site":
        raise HTTPException(status_code=403, detail="Forbidden: cross-site request blocked.", headers=NO_STORE_HEADERS)

    allowed = _allowed_origins()
    req_host = (request.headers.get("host") or "").strip().lower()
    if req_host:
        req_scheme = "https" if is_https_request(request) else (request.url.scheme or "http").lower()
        if req_host.startswith(("localhost", "127.0.0.1")) or req_host.endswith(("mehfilvoicestudio.com", ".vercel.app", ".railway.app")):
            allowed.add(f"{req_scheme}://{req_host}")

    origin_hdr = request.headers.get("origin")
    if origin_hdr is not None:
        norm = _normalize_origin(origin_hdr)
        if not norm or norm not in allowed:
            raise HTTPException(status_code=403, detail="Forbidden: origin mismatch.", headers=NO_STORE_HEADERS)
        return

    referer_hdr = request.headers.get("referer")
    if referer_hdr is not None:
        norm = _normalize_origin(referer_hdr)
        if not norm or norm not in allowed:
            raise HTTPException(status_code=403, detail="Forbidden: referer mismatch.", headers=NO_STORE_HEADERS)
        return

    # If both Origin & Referer are absent, allow direct Starlette TestClient requests
    # unless pretending to be a real production host or production missing-origin browser post.
    ua = (request.headers.get("user-agent") or "").lower()
    url_host = (request.url.hostname or "").lower()
    is_testclient = ("testclient" in ua) and (url_host in ("testserver", "localhost", "127.0.0.1")) and (not req_host or req_host == "testserver")
    if is_testclient:
        return

    if is_production_auth_enforced():
        if sec_fetch in ("same-origin", "same-site", "none"):
            return
        raise HTTPException(status_code=403, detail="Forbidden: missing origin header.", headers=NO_STORE_HEADERS)


def can_access_kavya_voice(
    request: Request,
    creator: Optional[Dict[str, Any]] = None,
) -> Tuple[bool, int, str]:
    """
    Restricts Kavya (`veena-kavya`, `kavya-mehfil-poetess`, and aliases) strictly to
    the studio owner's verified Instagram account (`OWNER_ALLOWED_IG_USERNAMES`).
    Fails closed (403) for anonymous visitors in hosted production, proxies/tunnels,
    YouTube-only sessions, and any other Instagram accounts.
    """
    sess = creator if (creator and creator.get("verified") and not creator.get("is_local_fallback")) else None
    if sess is None:
        sess = get_session(request, allow_yt_session=True, allow_local_fallback=False)

    if sess and sess.get("verified") and not sess.get("is_local_fallback"):
        if is_owner_session(sess):
            return True, 200, "owner"
        return False, 403, "Kavya is locked and available exclusively to the owner's Instagram account."

    if _env("OWNER_ONLY_KAVYA").lower() in ("1", "true", "yes") or is_production_auth_enforced():
        return False, 403, "Kavya is locked. Sign in with the owner's Instagram account to unlock."

    fwd_for = (request.headers.get("x-forwarded-for") or "").strip()
    fwd_host = (request.headers.get("x-forwarded-host") or "").strip()
    raw_host = (request.headers.get("host") or request.url.hostname or "").split(":")[0].strip().lower()
    url_host = (request.url.hostname or "").strip().lower()
    client_host = str(getattr(getattr(request, "client", None), "host", "") or "").strip().lower()
    loopback_hosts = {"localhost", "127.0.0.1", "::1", "testserver", "testclient", ""}
    if (
        fwd_for
        or fwd_host
        or raw_host not in loopback_hosts
        or url_host not in loopback_hosts
        or client_host not in loopback_hosts
    ):
        return False, 403, "Kavya is locked. Sign in with the owner's Instagram account to unlock."

    return True, 200, "local_loopback"


def require_kavya_access(
    request: Request,
    creator: Optional[Dict[str, Any]] = None,
) -> None:
    """Enforces owner-only access for Kavya endpoints with fail-closed `NO_STORE_HEADERS`."""
    allowed, status_code, detail = can_access_kavya_voice(request, creator=creator)
    if not allowed:
        raise HTTPException(status_code=status_code, detail=detail, headers=NO_STORE_HEADERS)
