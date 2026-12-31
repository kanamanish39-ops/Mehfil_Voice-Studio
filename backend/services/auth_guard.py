"""
Mehfil Voice Studio - Centralized Identity, Session & Owner Guard
=================================================================
Server-only request authentication, owner allowlist enforcement, Origin/CSRF
validation, and safe open-redirect sanitization across all FastAPI endpoints.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, Optional, Set, Tuple, Type, TypeVar
from urllib.parse import urlparse

from fastapi import HTTPException, Request

_TModel = TypeVar("_TModel")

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
        or _env("RENDER_SERVICE_ID")
        or _env("REQUIRE_INSTAGRAM_AUTH") in ("1", "true", "TRUE", "yes")
    )


def is_https_request(request: Request) -> bool:
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "").lower()
    if "https" in proto:
        return True
    host = (request.headers.get("host") or "").lower()
    return (
        "mehfilvoicestudio.com" in host
        or host.endswith(".vercel.app")
        or host.endswith(".railway.app")
        or host.endswith(".onrender.com")
    )


def sanitize_redirect_path(next_path: Optional[str]) -> str:
    """
    Strict internal redirect validator: permits ONLY relative single-slash
    paths (`/studio`, `/studio?tab=1`), blocking `//evil.com`, schemes (`https:`,
    `javascript:`), backslashes, and control characters. Defaults to `/studio`.
    """
    raw = (next_path or "").strip()
    if not raw:
        return "/studio"
    if any(ch in raw for ch in ("\r", "\n", "\x00", "\\")):
        return "/studio"
    if not raw.startswith("/") or raw.startswith("//"):
        return "/studio"
    if _SCHEME_RE.match(raw):
        return "/studio"
    parsed = urlparse(raw)
    if parsed.scheme or parsed.netloc:
        return "/studio"
    return raw


def _norm_ig_ident(value: Any) -> str:
    return str(value or "").strip().lstrip("@").lower()


def parse_owner_instagram_ids() -> Set[str]:
    """
    Parses server-only `OWNER_ALLOWED_INSTAGRAM_IDS` (numeric Instagram IDs and/or
    usernames, comma-separated, normalized via `.strip().lstrip('@').lower()`).
    Also reads legacy `OWNER_ALLOWED_IG_USERNAMES` alias if explicitly configured.
    """
    ids: Set[str] = set()
    for env_name in ("OWNER_ALLOWED_INSTAGRAM_IDS", "OWNER_ALLOWED_IG_USERNAMES"):
        raw = _env(env_name)
        if not raw:
            continue
        for part in raw.split(","):
            norm = _norm_ig_ident(part)
            if norm:
                ids.add(norm)
    return ids


def _collect_server_ig_identifiers(user_record: Dict[str, Any]) -> Set[str]:
    """
    Collects verified server-side Instagram identifiers strictly from `user_record`
    and persisted server profile / R2 identity records (ignoring expired OAuth tokens).
    """
    candidates: Set[str] = set()
    for key in (
        "instagram_user_id",
        "instagram_app_scoped_id",
        "instagram_username",
        "ig_user_id",
        "ig_username",
    ):
        norm = _norm_ig_ident(user_record.get(key))
        if norm:
            candidates.add(norm)

    pid = str(user_record.get("profile_id") or user_record.get("id") or user_record.get("user_id") or "").strip()
    ig_uid = str(user_record.get("instagram_user_id") or user_record.get("ig_user_id") or "").strip()
    if pid or ig_uid:
        try:
            from backend.services.supabase_service import get_persisted_instagram_identity

            persisted = get_persisted_instagram_identity(profile_id=pid, ig_user_id=ig_uid)
            if isinstance(persisted, dict):
                for key in (
                    "instagram_user_id",
                    "instagram_app_scoped_id",
                    "instagram_username",
                    "ig_user_id",
                    "ig_username",
                ):
                    norm = _norm_ig_ident(persisted.get(key))
                    if norm:
                        candidates.add(norm)
        except Exception:
            pass
    return candidates


def is_owner_user(user_record: Optional[Dict[str, Any]]) -> bool:
    """
    Single unified owner check matching `OWNER_ALLOWED_INSTAGRAM_IDS` ONLY against
    server-stored verified Instagram identifiers (checking both persisted user fields
    and any existing connected Instagram profile stored in Supabase/R2).
    An expired Meta OAuth access token NEVER revokes owner access.
    """
    if not user_record or not isinstance(user_record, dict):
        return False
    if not user_record.get("verified") or user_record.get("is_local_fallback"):
        return False
    # YouTube-only & Instagram-publish-channel cookies never grant owner administrative rights
    if user_record.get("auth_type") in ("youtube", "instagram_publish"):
        return False

    allowed_ig = parse_owner_instagram_ids()
    if not allowed_ig:
        return False

    identifiers = _collect_server_ig_identifiers(user_record)
    return bool(identifiers & allowed_ig)


def is_owner_session(session: Optional[Dict[str, Any]]) -> bool:
    """Alias for `is_owner_user`."""
    return is_owner_user(session)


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
        get_persisted_instagram_identity,
        sanitize_public_profile,
    )
    from backend.services.youtube_service import (
        YT_TOKEN_COOKIE_NAME,
        unseal_youtube_connection,
    )

    session_raw = request.cookies.get(SESSION_COOKIE_NAME) or ""
    session_data = verify_session_token(session_raw) if session_raw else None
    if session_data:
        pid = str(session_data.get("profile_id") or "").strip()
        sess_ig_id = str(session_data.get("ig_user_id") or "").strip()
        profile = get_creator_profile(pid, include_secrets=False)
        persisted_id = get_persisted_instagram_identity(profile_id=pid, ig_user_id=sess_ig_id)
        known_ids = {
            str(x).strip()
            for x in (
                (profile or {}).get("ig_user_id"),
                (profile or {}).get("instagram_user_id"),
                (profile or {}).get("instagram_app_scoped_id"),
                (persisted_id or {}).get("ig_user_id"),
                (persisted_id or {}).get("instagram_user_id"),
                (persisted_id or {}).get("instagram_app_scoped_id"),
            )
            if str(x or "").strip()
        }
        if (profile or persisted_id) and sess_ig_id and sess_ig_id in known_ids:
            base_prof = dict(profile or persisted_id or {})
            enriched = {**(persisted_id or {}), **base_prof}
            resolved_pid = str(enriched.get("profile_id") or enriched.get("id") or pid)
            resolved_ig_uid = str(
                enriched.get("instagram_user_id") or enriched.get("ig_user_id") or sess_ig_id
            ).strip()
            resolved_ig_uname = str(
                enriched.get("instagram_username")
                or enriched.get("ig_username")
                or session_data.get("ig_username")
                or ""
            ).lstrip("@").strip()
            enriched["profile_id"] = resolved_pid
            enriched["user_id"] = resolved_pid
            enriched["userId"] = resolved_pid
            enriched["ig_user_id"] = str(enriched.get("ig_user_id") or resolved_ig_uid)
            enriched["ig_username"] = str(enriched.get("ig_username") or resolved_ig_uname)
            enriched["instagram_user_id"] = resolved_ig_uid
            enriched["instagram_app_scoped_id"] = str(
                enriched.get("instagram_app_scoped_id") or enriched.get("ig_user_id") or ""
            ).strip()
            enriched["instagram_username"] = resolved_ig_uname
            enriched["verified"] = True
            enriched["is_local_fallback"] = False
            enriched["auth_type"] = "instagram"
            owner_flag = is_owner_user(enriched)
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


def creator_dict_from_google_session(g_sess: Dict[str, Any], *, is_owner: bool) -> Dict[str, Any]:
    uid = str(g_sess.get("uid") or "").strip()
    profile_id = uid if uid.startswith("google:") else f"google:{uid}"
    return {
        "profile_id": profile_id,
        "user_id": profile_id,
        "userId": profile_id,
        "ig_user_id": "",
        "ig_username": "",
        "full_name": str(g_sess.get("name") or g_sess.get("email") or "Mehfil Member"),
        "avatar_url": str(g_sess.get("picture") or ""),
        "account_type": "GOOGLE",
        "free_tier": not bool(is_owner),
        "ig_connected": False,
        "yt_connected": False,
        "verified": True,
        "is_local_fallback": False,
        "auth_type": "google",
        "email": str(g_sess.get("email") or ""),
        "name": str(g_sess.get("name") or ""),
        "picture": str(g_sess.get("picture") or ""),
        "isOwner": bool(is_owner),
        "is_owner": bool(is_owner),
    }


def _google_owner_creator_dict(g_sess: Dict[str, Any]) -> Dict[str, Any]:
    return creator_dict_from_google_session(g_sess, is_owner=True)


def resolve_studio_creator_session(
    request: Request,
    *,
    allow_yt_session: bool = True,
    allow_google_session: bool = True,
    allow_ig_pub_session: bool = True,
    allow_local_fallback: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Resolves an authenticated creator dict cleanly across primary login sessions
    (Instagram OAuth OR Google Sign-In `mehfil_user_session`), falling back to a
    standalone YouTube cookie (`mehfil_yt_auth`) or standalone Instagram publish
    channel (`mehfil_ig_pub`) ONLY when neither primary login session is active,
    and optionally local dev fallback.
    """
    sess = get_session(request, allow_yt_session=False, allow_local_fallback=False)
    if sess and not sess.get("is_local_fallback"):
        return sess

    if allow_google_session:
        try:
            from backend.services.user_auth import build_actor_context, verify_google_session_cookie

            g_sess = verify_google_session_cookie(request)
            if g_sess is not None:
                actor = build_actor_context(request, ig_session=None)
                return creator_dict_from_google_session(g_sess, is_owner=actor.is_owner)
        except Exception:
            pass

    if allow_yt_session:
        yt_sess = get_session(request, allow_yt_session=True, allow_local_fallback=False)
        if yt_sess and not yt_sess.get("is_local_fallback"):
            return yt_sess

    if allow_ig_pub_session:
        try:
            from backend.services.instagram_service import IG_PUBLISH_COOKIE_NAME, unseal_ig_publish_channel

            ig_pub_raw = request.cookies.get(IG_PUBLISH_COOKIE_NAME) or ""
            ig_pub = unseal_ig_publish_channel(ig_pub_raw) if ig_pub_raw else None
            if ig_pub and not ig_pub.get("unlinked") and not ig_pub.get("owner_uid"):
                pid = str(ig_pub["profile_id"])
                return {
                    "profile_id": pid,
                    "user_id": pid,
                    "userId": pid,
                    "ig_user_id": str(ig_pub.get("ig_user_id") or ""),
                    "ig_username": str(ig_pub.get("ig_username") or ""),
                    "instagram_user_id": str(ig_pub.get("ig_user_id") or ""),
                    "instagram_username": str(ig_pub.get("ig_username") or ""),
                    "full_name": f"@{ig_pub['ig_username']}" if ig_pub.get("ig_username") else "Instagram Creator",
                    "account_type": str(ig_pub.get("account_type") or "CREATOR"),
                    "ig_connected": True,
                    "verified": True,
                    "is_local_fallback": False,
                    "auth_type": "instagram_publish",
                    "isOwner": False,
                    "is_owner": False,
                }
        except Exception:
            pass

    if allow_local_fallback and not is_production_auth_enforced():
        return get_session(request, allow_yt_session=allow_yt_session, allow_local_fallback=True)
    return None


def resolve_instagram_publish_channel(
    request: Request,
    *,
    primary_creator: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Resolves the Instagram Creator/Business account used strictly for publishing
    (independent of Studio Sign-In `primary_creator`).
    Priority:
      1. Dedicated `mehfil_ig_pub` cookie (honors explicit `unlinked` state, and
         enforces `owner_uid` match when bound to a primary Studio login).
      2. Primary `mehfil_session` when user signed in via Instagram without
         overriding/disconnecting it in Publish.
    """
    from backend.services.instagram_service import IG_PUBLISH_COOKIE_NAME, unseal_ig_publish_channel

    primary_pid = str((primary_creator or {}).get("profile_id") or "").strip() or None
    ig_pub_raw = request.cookies.get(IG_PUBLISH_COOKIE_NAME) or ""
    if ig_pub_raw:
        parsed = unseal_ig_publish_channel(ig_pub_raw, expected_owner_uid=primary_pid)
        if parsed:
            if parsed.get("unlinked"):
                return None
            return {
                "profile_id": str(parsed["profile_id"]),
                "ig_user_id": str(parsed.get("ig_user_id") or ""),
                "ig_username": str(parsed.get("ig_username") or ""),
                "account_type": str(parsed.get("account_type") or ""),
                "from_publish_cookie": True,
            }

    ig_sess = (
        primary_creator
        if (isinstance(primary_creator, dict) and str(primary_creator.get("auth_type") or "") == "instagram")
        else get_session(request, allow_yt_session=False, allow_local_fallback=False)
    )
    if (
        isinstance(ig_sess, dict)
        and not ig_sess.get("is_local_fallback")
        and ig_sess.get("profile_id")
        and (ig_sess.get("ig_user_id") or ig_sess.get("instagram_user_id"))
    ):
        return {
            "profile_id": str(ig_sess["profile_id"]),
            "ig_user_id": str(ig_sess.get("instagram_user_id") or ig_sess.get("ig_user_id") or ""),
            "ig_username": str(ig_sess.get("instagram_username") or ig_sess.get("ig_username") or "").lstrip("@").strip(),
            "account_type": str(ig_sess.get("account_type") or ""),
            "from_publish_cookie": False,
        }
    return None


def clear_social_auth_cookies(
    response: Any,
    request: Request,
    *,
    include_youtube: bool = True,
    include_ig_publish: bool = True,
) -> None:
    """Deletes Instagram/Facebook (and optionally YouTube & IG Publish) cookies with matching flags."""
    from backend.services.facebook_service import FB_CONN_COOKIE
    from backend.services.instagram_service import (
        IG_PUBLISH_COOKIE_NAME,
        OAUTH_STATE_COOKIE_NAME,
        SESSION_COOKIE_NAME,
    )
    from backend.services.youtube_service import YT_STATE_COOKIE_NAME, YT_TOKEN_COOKIE_NAME

    secure_flag = is_https_request(request)
    names = [SESSION_COOKIE_NAME, OAUTH_STATE_COOKIE_NAME, FB_CONN_COOKIE]
    if include_ig_publish:
        names.append(IG_PUBLISH_COOKIE_NAME)
    if include_youtube:
        names.extend([YT_TOKEN_COOKIE_NAME, YT_STATE_COOKIE_NAME])
    for ck in names:
        response.delete_cookie(
            ck,
            path="/",
            httponly=True,
            samesite="lax",
            secure=secure_flag,
        )


def is_owner_request(request: Request, session: Optional[Dict[str, Any]] = None) -> bool:
    """
    Recomputes verified owner status across Instagram (`OWNER_ALLOWED_INSTAGRAM_IDS`)
    and Google Sign-In (`OWNER_EMAILS`) fresh from signed cookies on every request.
    """
    if is_owner_user(session):
        return True
    try:
        from backend.services.user_auth import build_actor_context, verify_google_session_cookie

        if verify_google_session_cookie(request) is None:
            return False
        actor = build_actor_context(request, ig_session=session)
        return bool(actor.is_owner)
    except Exception:
        return False


def require_owner(request: Request) -> Dict[str, Any]:
    """
    Strictly permits only verified owner sessions matching `OWNER_ALLOWED_INSTAGRAM_IDS`
    or `OWNER_EMAILS` (Google Sign-In).
    Returns 401 when unauthenticated and 403 Forbidden (zero detail leak) for non-owners.
    """
    sess = get_session(request, allow_yt_session=False, allow_local_fallback=False)
    if sess and is_owner_user(sess):
        return sess

    g_sess: Optional[Dict[str, Any]] = None
    try:
        from backend.services.user_auth import build_actor_context, verify_google_session_cookie

        g_sess = verify_google_session_cookie(request)
        if g_sess is not None:
            actor = build_actor_context(request, ig_session=sess)
            if actor.is_owner:
                return _google_owner_creator_dict(g_sess)
            raise HTTPException(
                status_code=403,
                detail="Forbidden",
                headers=NO_STORE_HEADERS,
            )
    except HTTPException:
        raise
    except Exception:
        g_sess = None

    if not sess and g_sess is None:
        raise HTTPException(
            status_code=401,
            detail="Authentication required.",
            headers={**NO_STORE_HEADERS, "X-Mehfil-Auth": "required"},
        )
    raise HTTPException(
        status_code=403,
        detail="Forbidden",
        headers=NO_STORE_HEADERS,
    )


def _allowed_origins() -> Set[str]:
    allowed = set(_STATIC_ALLOWED_ORIGINS)
    for host_env in ("VERCEL_URL", "VERCEL_BRANCH_URL", "VERCEL_PROJECT_PRODUCTION_URL", "RENDER_EXTERNAL_HOSTNAME"):
        h = _env(host_env).lower().strip("/")
        if h:
            allowed.add(f"https://{h}")
    render_ext = _normalize_origin(_env("RENDER_EXTERNAL_URL"))
    if render_ext:
        allowed.add(render_ext)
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
        if req_host.startswith(("localhost", "127.0.0.1")) or req_host.endswith(("mehfilvoicestudio.com", ".vercel.app", ".railway.app", ".onrender.com")):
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
    the studio owner's verified Instagram account (`OWNER_ALLOWED_INSTAGRAM_IDS`).
    Fails closed (403) for anonymous visitors in hosted production, proxies/tunnels,
    YouTube-only sessions, and any other Instagram accounts.
    """
    sess = creator if (creator and creator.get("verified") and not creator.get("is_local_fallback")) else None
    if sess is None:
        sess = get_session(request, allow_yt_session=True, allow_local_fallback=False)

    if sess and sess.get("verified") and not sess.get("is_local_fallback"):
        if is_owner_user(sess) or is_owner_request(request, sess):
            return True, 200, "owner"
        return False, 403, "Kavya is locked and available exclusively to the owner's Instagram account."

    if is_owner_request(request, None):
        return True, 200, "owner"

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


async def parse_model_after_auth(request: Request, model_cls: Type[_TModel]) -> _TModel:
    """Read JSON body and validate Pydantic model strictly AFTER auth/CSRF gates succeed."""
    from pydantic import ValidationError

    try:
        raw_bytes = await request.body()
        payload = json.loads(raw_bytes.decode("utf-8") if raw_bytes else "{}")
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid JSON request body: {exc}",
            headers=NO_STORE_HEADERS,
        )
    try:
        return model_cls.model_validate(payload)
    except ValidationError as ve:
        raise HTTPException(status_code=422, detail=ve.errors(), headers=NO_STORE_HEADERS)
