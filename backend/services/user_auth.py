"""
Mehfil Voice Studio - Hardened Google Sign-In, Unified Actor Context & CSRF Guard
===================================================================================
- Verifies Google ID tokens strictly pinned to `RS256` against Google's official
  JWKS endpoint (`https://www.googleapis.com/oauth2/v3/certs`, lazy-loaded &
  cached by `Cache-Control` max-age, `follow_redirects=False`, `8.0s` timeout).
- Checks `aud == GOOGLE_OAUTH_CLIENT_ID`, `iss in {"https://accounts.google.com",
  "accounts.google.com"}`, `exp > now`, `iat <= now + 60`, non-empty `sub`, and
  strict boolean `email_verified is True`.
- Signs `mehfil_user_session` cookies with HMAC-SHA256 using `AUTH_SESSION_SECRET`
  (>= 32 chars; fails closed with HTTP 503 on `VERCEL=1` if missing or short).
- Recomputes `is_owner` fresh from server-side `OWNER_EMAILS` + verified Owner
  sessions on every request (NEVER trusting `is_owner` claims inside cookies).
- Enforces strict same-origin `Origin`/`Referer` + `X-Requested-With: XMLHttpRequest`
  on mutating auth/BYOK/favorites endpoints.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, Optional, Set

import httpx
from fastapi import HTTPException, Request

from backend.services.auth_guard import (
    NO_STORE_HEADERS,
    is_https_request,
    is_owner_user,
    is_production_auth_enforced,
)

USER_SESSION_COOKIE_NAME = "mehfil_user_session"
USER_SESSION_TTL_SEC = 24 * 3600  # 24h token-level cap; browser cookie itself is session-scoped (no Max-Age/Expires)
GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = frozenset({"https://accounts.google.com", "accounts.google.com"})

_JWKS_TIMEOUT = httpx.Timeout(connect=3.0, read=8.0, write=4.0, pool=3.0)
_JWKS_LOCK = threading.RLock()
_JWKS_CACHE: Dict[str, Any] = {
    "keys": {},
    "expires_mono": 0.0,
    "fetched_mono": 0.0,
}

# Process-local random fallback ONLY when running on local dev without VERCEL=1
# and without an explicit AUTH_SESSION_SECRET configured.
_EPHEMERAL_DEV_SECRET = secrets.token_urlsafe(48)


class SessionConfigError(RuntimeError):
    """Raised when AUTH_SESSION_SECRET or GOOGLE_OAUTH_CLIENT_ID is missing/invalid (maps to HTTP 503)."""


class AuthVerificationError(ValueError):
    """Raised when a Google ID token or session cookie fails strict verification (maps to HTTP 401)."""


@dataclass(frozen=True)
class ActorContext:
    is_authenticated: bool
    is_owner: bool
    user_id: str
    uid_hash: str
    auth_source: str
    email: str = ""
    name: str = ""
    picture: str = ""


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(raw: str) -> bytes:
    s = str(raw or "").strip()
    if not s:
        raise ValueError("Empty base64url segment")
    pad = "=" * ((4 - (len(s) % 4)) % 4)
    try:
        return base64.urlsafe_b64decode((s + pad).encode("ascii"))
    except (binascii.Error, UnicodeEncodeError, ValueError) as exc:
        raise ValueError("Malformed base64url encoding") from exc


def is_vercel_runtime() -> bool:
    return bool(
        (os.environ.get("VERCEL") or "").strip() == "1"
        or (os.environ.get("VERCEL_ENV") or "").strip()
    )


def _get_session_secret(*, require_strict: bool) -> Optional[str]:
    secret = (os.environ.get("AUTH_SESSION_SECRET") or "").strip()
    if 0 < len(secret) < 32:
        if require_strict:
            raise SessionConfigError("AUTH_SESSION_SECRET must be at least 32 characters.")
        return None
    if len(secret) >= 32:
        return secret
    if is_vercel_runtime() or is_production_auth_enforced():
        if require_strict:
            raise SessionConfigError("AUTH_SESSION_SECRET (>= 32 chars) is required on hosted deployments.")
        return None
    return _EPHEMERAL_DEV_SECRET


def parse_owner_emails() -> Set[str]:
    raw = (os.environ.get("OWNER_EMAILS") or "").strip().strip("\"'")
    out: Set[str] = set()
    if not raw:
        return out
    for part in re.split(r"[,;\s]+", raw):
        clean = part.strip().strip("\"'").lower()
        if clean and "@" in clean:
            out.add(clean)
    return out


def get_google_client_id() -> str:
    return (os.environ.get("GOOGLE_OAUTH_CLIENT_ID") or "").strip()


def invalidate_jwks_cache() -> None:
    """Clears in-memory JWKS key cache (useful for cold-start / key-rotation tests)."""
    with _JWKS_LOCK:
        _JWKS_CACHE["keys"] = {}
        _JWKS_CACHE["expires_mono"] = 0.0
        _JWKS_CACHE["fetched_mono"] = 0.0


def _parse_max_age(cache_control: Optional[str]) -> float:
    raw = str(cache_control or "")
    m = re.search(r"max-age\s*=\s*(\d+)", raw, flags=re.IGNORECASE)
    if not m:
        return 300.0
    try:
        sec = float(int(m.group(1)))
    except Exception:
        sec = 300.0
    return max(60.0, min(86400.0, sec))


def _get_google_jwks(*, force_refresh: bool = False) -> Dict[str, Dict[str, Any]]:
    now = time.monotonic()
    with _JWKS_LOCK:
        cached_keys = _JWKS_CACHE.get("keys") or {}
        if not force_refresh and cached_keys and now < float(_JWKS_CACHE.get("expires_mono") or 0.0):
            return dict(cached_keys)

        try:
            with httpx.Client(timeout=_JWKS_TIMEOUT, follow_redirects=False) as client:
                resp = client.get(GOOGLE_JWKS_URL)
        except Exception as exc:
            if cached_keys:
                return dict(cached_keys)
            raise AuthVerificationError(f"Failed to fetch Google JWKS: {type(exc).__name__}") from exc

        if resp.status_code != 200:
            raise AuthVerificationError(f"Google JWKS returned HTTP {resp.status_code}")

        try:
            doc = resp.json()
        except Exception as exc:
            raise AuthVerificationError("Malformed Google JWKS JSON payload") from exc

        keys_list = doc.get("keys") if isinstance(doc, dict) else None
        if not isinstance(keys_list, list):
            raise AuthVerificationError("Google JWKS missing keys array")

        by_kid: Dict[str, Dict[str, Any]] = {}
        for jwk in keys_list:
            if not isinstance(jwk, dict):
                continue
            kid = str(jwk.get("kid") or "").strip()
            if kid and jwk.get("kty") == "RSA":
                by_kid[kid] = dict(jwk)

        max_age = _parse_max_age(resp.headers.get("cache-control"))
        _JWKS_CACHE["keys"] = by_kid
        _JWKS_CACHE["fetched_mono"] = time.monotonic()
        _JWKS_CACHE["expires_mono"] = time.monotonic() + max_age
        return dict(by_kid)


def verify_google_id_token(id_token: str) -> Dict[str, Any]:
    """
    Cryptographically verifies a Google ID token strictly pinned to `RS256`
    via Google's official JWKS keys and strict claims validation.
    """
    client_id = get_google_client_id()
    if not client_id:
        raise SessionConfigError("GOOGLE_OAUTH_CLIENT_ID is not configured on the server.")

    raw = str(id_token or "").strip()
    if not raw or len(raw) > 16384:
        raise AuthVerificationError("Missing or oversized Google credential token.")
    parts = raw.split(".")
    if len(parts) != 3:
        raise AuthVerificationError("Malformed JWT structure.")

    hdr_b64, pay_b64, sig_b64 = parts
    try:
        header = json.loads(_b64url_decode(hdr_b64).decode("utf-8"))
        payload = json.loads(_b64url_decode(pay_b64).decode("utf-8"))
        sig_bytes = _b64url_decode(sig_b64)
    except Exception as exc:
        raise AuthVerificationError("Invalid JWT encoding or JSON payload.") from exc

    if not isinstance(header, dict) or not isinstance(payload, dict):
        raise AuthVerificationError("Invalid JWT header or payload object.")

    # Strict RS256 pinning (blocks alg:none & HS256 key confusion)
    if header.get("alg") != "RS256":
        raise AuthVerificationError("Unsupported JWT algorithm; RS256 required.")
    kid = str(header.get("kid") or "").strip()
    if not kid:
        raise AuthVerificationError("Missing JWT key ID (kid).")

    jwks = _get_google_jwks(force_refresh=False)
    jwk = jwks.get(kid)
    if jwk is None:
        jwks = _get_google_jwks(force_refresh=True)
        jwk = jwks.get(kid)
    if not isinstance(jwk, dict):
        raise AuthVerificationError("Signing key (kid) not recognized in Google JWKS.")

    if jwk.get("alg") not in (None, "RS256") or jwk.get("kty") != "RSA":
        raise AuthVerificationError("Invalid JWK algorithm or key type.")

    try:
        n_bytes = _b64url_decode(str(jwk.get("n") or ""))
        e_bytes = _b64url_decode(str(jwk.get("e") or ""))
        n_int = int.from_bytes(n_bytes, "big")
        e_int = int.from_bytes(e_bytes, "big")
    except Exception as exc:
        raise AuthVerificationError("Malformed RSA public key in JWKS.") from exc

    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    try:
        pub_key = rsa.RSAPublicNumbers(e_int, n_int).public_key()
        signing_input = f"{hdr_b64}.{pay_b64}".encode("ascii")
        pub_key.verify(sig_bytes, signing_input, padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature as exc:
        raise AuthVerificationError("Google ID token signature verification failed.") from exc
    except Exception as exc:
        raise AuthVerificationError("Google ID token cryptographic verification failed.") from exc

    # Strict claims verification
    aud = payload.get("aud")
    if not isinstance(aud, str) or aud != client_id:
        raise AuthVerificationError("Token audience mismatch.")
    iss = payload.get("iss")
    if not isinstance(iss, str) or iss not in GOOGLE_ISSUERS:
        raise AuthVerificationError("Invalid token issuer.")

    now = time.time()
    exp = payload.get("exp")
    if isinstance(exp, bool) or not isinstance(exp, (int, float)) or float(exp) <= now:
        raise AuthVerificationError("Google ID token has expired.")

    iat = payload.get("iat")
    if isinstance(iat, bool) or not isinstance(iat, (int, float)) or float(iat) > (now + 60.0):
        raise AuthVerificationError("Google ID token issued-at (iat) claim is invalid.")

    sub = payload.get("sub")
    if not isinstance(sub, str) or not sub.strip():
        raise AuthVerificationError("Google ID token missing subject (sub).")

    if payload.get("email_verified") is not True:
        raise AuthVerificationError("Google account email must be verified.")

    email = payload.get("email")
    if not isinstance(email, str) or not email.strip():
        raise AuthVerificationError("Google ID token missing email address.")

    clean_sub = sub.strip()
    clean_email = email.strip()
    clean_name = str(payload.get("name") or clean_email.split("@")[0]).strip()[:100]
    clean_pic = str(payload.get("picture") or "").strip()[:400]
    if clean_pic and not clean_pic.startswith("https://"):
        clean_pic = ""

    return {
        "uid": f"google:{clean_sub}",
        "sub": clean_sub,
        "email": clean_email,
        "name": clean_name,
        "picture": clean_pic,
    }


def issue_user_session_token(identity: Dict[str, Any]) -> str:
    """Issues HMAC-SHA256 signed session token containing ONLY non-privileged identity claims."""
    secret = _get_session_secret(require_strict=True)
    if not secret:
        raise SessionConfigError("AUTH_SESSION_SECRET is not configured.")
    now_i = int(time.time())
    payload = {
        "uid": str(identity["uid"]),
        "email": str(identity.get("email") or ""),
        "name": str(identity.get("name") or "")[:100],
        "picture": str(identity.get("picture") or "")[:400],
        "iat": now_i,
        "exp": now_i + USER_SESSION_TTL_SEC,
    }
    raw_json = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    p_b64 = _b64url_encode(raw_json)
    sig = hmac.new(secret.encode("utf-8"), p_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{p_b64}.{_b64url_encode(sig)}"


def verify_user_session_token(raw_token: str) -> Optional[Dict[str, Any]]:
    raw = str(raw_token or "").strip()
    if not raw or raw.count(".") != 1 or len(raw) > 8192:
        return None
    secret = _get_session_secret(require_strict=False)
    if not secret:
        return None

    p_b64, mac_b64 = raw.split(".", 1)
    if not p_b64 or not mac_b64:
        return None
    expected_mac = hmac.new(secret.encode("utf-8"), p_b64.encode("ascii"), hashlib.sha256).digest()
    try:
        given_mac = _b64url_decode(mac_b64)
    except ValueError:
        return None
    if not hmac.compare_digest(expected_mac, given_mac):
        return None

    try:
        payload = json.loads(_b64url_decode(p_b64).decode("utf-8"))
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None

    uid = str(payload.get("uid") or "").strip()
    exp = payload.get("exp")
    if not uid or isinstance(exp, bool) or not isinstance(exp, (int, float)) or float(exp) <= time.time():
        return None

    # Never trust any owner flag in the cookie payload
    return {
        "uid": uid,
        "email": str(payload.get("email") or "").strip(),
        "name": str(payload.get("name") or "").strip()[:100],
        "picture": str(payload.get("picture") or "").strip()[:400],
        "iat": int(payload.get("iat") or 0),
        "exp": int(exp),
    }


def set_user_session_cookie(response: Any, request: Request, token: str) -> None:
    response.set_cookie(
        key=USER_SESSION_COOKIE_NAME,
        value=token,
        path="/",
        httponly=True,
        samesite="lax",
        secure=bool(is_https_request(request) or is_vercel_runtime()),
    )


def clear_user_session_cookie(response: Any, request: Request) -> None:
    response.delete_cookie(
        key=USER_SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=bool(is_https_request(request) or is_vercel_runtime()),
    )


def verify_google_session_cookie(request: Request) -> Optional[Dict[str, Any]]:
    raw = (request.cookies.get(USER_SESSION_COOKIE_NAME) or "").strip()
    if not raw:
        return None
    return verify_user_session_token(raw)


def build_actor_context(
    request: Request,
    *,
    ig_session: Optional[Dict[str, Any]] = None,
) -> ActorContext:
    """
    Combines verified Google Sign-In session + verified Instagram/YouTube OAuth
    session and recomputes `is_owner` dynamically from server-side `OWNER_EMAILS`
    and `OWNER_ALLOWED_INSTAGRAM_IDS` on every request.
    Local dev fallback sessions (`is_local_fallback=True` or `verified=False`) are
    strictly unauthenticated (`is_authenticated=False`, `is_owner=False`).
    """
    g_sess = verify_google_session_cookie(request)
    owner_emails = parse_owner_emails()
    google_owner = bool(g_sess and g_sess.get("email") and g_sess["email"].strip().lower() in owner_emails)

    verified_ig = (
        ig_session
        if (isinstance(ig_session, dict) and ig_session.get("verified") and not ig_session.get("is_local_fallback"))
        else None
    )
    ig_owner = bool(verified_ig and is_owner_user(verified_ig))
    is_owner = bool(ig_owner or google_owner)

    if g_sess:
        uid = str(g_sess["uid"])
        return ActorContext(
            is_authenticated=True,
            is_owner=is_owner,
            user_id=uid,
            uid_hash=hashlib.sha256(uid.encode("utf-8")).hexdigest(),
            auth_source="google",
            email=str(g_sess.get("email") or ""),
            name=str(g_sess.get("name") or ""),
            picture=str(g_sess.get("picture") or ""),
        )

    if verified_ig:
        uid = str(verified_ig.get("profile_id") or verified_ig.get("user_id") or "").strip()
        if uid:
            uname = str(verified_ig.get("full_name") or verified_ig.get("ig_username") or "").strip()
            pic = str(verified_ig.get("avatar_url") or "").strip()
            return ActorContext(
                is_authenticated=True,
                is_owner=is_owner,
                user_id=uid,
                uid_hash=hashlib.sha256(uid.encode("utf-8")).hexdigest(),
                auth_source=str(verified_ig.get("auth_type") or "instagram"),
                email=str(verified_ig.get("email") or ""),
                name=uname,
                picture=pic,
            )

    return ActorContext(
        is_authenticated=False,
        is_owner=False,
        user_id="",
        uid_hash="",
        auth_source="none",
    )


def require_csrf_same_origin(request: Request) -> None:
    """
    Strict CSRF defense for sensitive mutating routes (logout, BYOK, favorites):
      1) Enforces `assert_same_origin(request)` (`Sec-Fetch-Site`, `Origin`, `Referer`).
      2) Requires `X-Requested-With: XMLHttpRequest` on all mutating calls.
    """
    from backend.services.auth_guard import assert_same_origin

    method = (request.method or "GET").upper()
    if method in ("GET", "HEAD", "OPTIONS"):
        return

    assert_same_origin(request)
    xrw = (request.headers.get("x-requested-with") or "").strip().lower()
    if xrw != "xmlhttprequest":
        raise HTTPException(
            status_code=403,
            detail="Forbidden: missing required X-Requested-With header.",
            headers=NO_STORE_HEADERS,
        )


def require_logout_csrf_same_origin(request: Request) -> None:
    """
    CSRF defense for `POST /api/auth/logout` that works identically for `fetch`,
    `fetch(..., { keepalive: true })`, and same-origin browser `navigator.sendBeacon`:
      1) Enforces `assert_same_origin(request)` (`Sec-Fetch-Site`, `Origin`, `Referer`).
      2) Requires either `X-Requested-With: XMLHttpRequest` OR browser `Sec-Fetch-Site: same-origin`
         (a Forbidden Header attackers cannot spoof cross-site).
    """
    from backend.services.auth_guard import assert_same_origin

    method = (request.method or "GET").upper()
    if method in ("GET", "HEAD", "OPTIONS"):
        return

    assert_same_origin(request)
    xrw = (request.headers.get("x-requested-with") or "").strip().lower()
    sec_fetch = (request.headers.get("sec-fetch-site") or "").strip().lower()
    if xrw == "xmlhttprequest" or sec_fetch == "same-origin":
        return
    raise HTTPException(
        status_code=403,
        detail="Forbidden: missing required X-Requested-With or same-origin Sec-Fetch-Site header.",
        headers=NO_STORE_HEADERS,
    )
