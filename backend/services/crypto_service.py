"""
Mehfil Voice Studio - AES-256-GCM Token & Cookie Cryptography Service
=====================================================================
Provides authenticated AES-256-GCM encryption with a unique 12-byte random IV
per encryption for OAuth access/refresh tokens at rest and sealed server-side
session/OAuth cookies.

Key source order:
1. `TOKEN_ENCRYPTION_KEY`: 64-character hex string (32 bytes) — mandatory in prod.
2. Fallback derivation via HMAC-SHA256 from `SESSION_SECRET` when
   `TOKEN_ENCRYPTION_KEY` is omitted in local/dev/test runs.
3. Ephemeral per-process random dev key when neither is set outside hosted prod.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any, Dict, Optional

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_GCM_PREFIX = "enc:gcm:v1:"
_SEAL_PREFIX = "gcm1"
_DEFAULT_AAD = b"mehfil:oauth:v1"
_EPHEMERAL_DEV_KEY = secrets.token_bytes(32)


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _is_hosted_prod() -> bool:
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


def _b64u_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64u_decode(data: str) -> bytes:
    clean = (data or "").strip()
    if not clean:
        return b""
    pad = "=" * (-len(clean) % 4)
    return base64.urlsafe_b64decode(clean + pad)


def _legacy_fallback_key() -> Optional[bytes]:
    """Recreates the pre-dedicated-key derivation for safe key rotation reads."""
    session_secret = (
        _env("SESSION_SECRET")
        or _env("INSTAGRAM_APP_SECRET")
        or _env("META_APP_SECRET")
        or _env("SUPABASE_SERVICE_ROLE_KEY")
    )
    if not session_secret:
        return None
    return hmac.new(
        b"mehfil:aes256gcm:fallback-key:v1",
        session_secret.encode("utf-8"),
        hashlib.sha256,
    ).digest()


def get_token_encryption_key() -> bytes:
    """
    Resolves a validated 32-byte AES-256 key from `TOKEN_ENCRYPTION_KEY` (64-hex).
    Falls back cleanly to HMAC-SHA256(SESSION_SECRET) if unset in test/local mode;
    fails closed in hosted production if no cryptographic key material is configured.
    """
    raw_hex = _env("TOKEN_ENCRYPTION_KEY")
    if raw_hex:
        try:
            key = bytes.fromhex(raw_hex)
            if len(key) == 32:
                return key
        except ValueError:
            pass
        # Allow strict base64url 32-byte key only if explicitly formatted
        try:
            decoded = _b64u_decode(raw_hex)
            if len(decoded) == 32:
                return decoded
        except Exception:
            pass
        raise RuntimeError(
            "TOKEN_ENCRYPTION_KEY must be a valid 64-character hex (32-byte) key."
        )

    fallback_key = _legacy_fallback_key()
    if fallback_key:
        return fallback_key

    if _is_hosted_prod():
        raise RuntimeError(
            "TOKEN_ENCRYPTION_KEY (or SESSION_SECRET) must be configured in production."
        )
    return _EPHEMERAL_DEV_KEY


def encrypt_secret(plaintext: Optional[str], *, aad: bytes = _DEFAULT_AAD) -> str:
    """
    Encrypts a sensitive string with AES-256-GCM using a fresh 12-byte random IV.
    Empty inputs remain empty strings so optional/cleared fields stay cleanly NULL/empty.
    """
    clean = (plaintext or "")
    if not clean:
        return ""
    if clean.startswith(_GCM_PREFIX):
        # Verify integrity before passing through to avoid double-wrapping already sealed payloads
        decrypt_secret(clean, aad=aad)
        return clean

    key = get_token_encryption_key()
    iv = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(iv, clean.encode("utf-8"), aad)
    return f"{_GCM_PREFIX}{_b64u_encode(iv)}.{_b64u_encode(ciphertext)}"


def decrypt_secret(value: Optional[str], *, aad: bytes = _DEFAULT_AAD) -> str:
    """
    Decrypts an `enc:gcm:v1:...` AES-256-GCM payload and verifies its authentication tag.
    Supports seamless legacy plaintext reads for pre-migration database rows.
    """
    raw = (value or "").strip()
    if not raw:
        return ""
    if not raw.startswith(_GCM_PREFIX):
        return raw

    body = raw[len(_GCM_PREFIX):]
    if "." not in body:
        raise ValueError("Malformed encrypted secret format.")
    iv_b64, ct_b64 = body.split(".", 1)
    try:
        iv = _b64u_decode(iv_b64)
        ciphertext = _b64u_decode(ct_b64)
    except Exception as exc:
        raise ValueError(f"Malformed encrypted secret encoding: {exc}") from exc

    if len(iv) != 12 or len(ciphertext) < 16:
        raise ValueError("Invalid AES-256-GCM nonce or authentication tag.")

    key = get_token_encryption_key()
    keys = [key]
    if _env("TOKEN_ENCRYPTION_KEY"):
        legacy_key = _legacy_fallback_key()
        if legacy_key and legacy_key != key:
            keys.append(legacy_key)
    for candidate in keys:
        try:
            plain = AESGCM(candidate).decrypt(iv, ciphertext, aad)
            return plain.decode("utf-8")
        except InvalidTag:
            continue
    raise ValueError("Encrypted secret failed GCM authentication tag check.")


def seal_json_gcm(
    payload: Dict[str, Any],
    *,
    purpose: str = "session",
    ttl_seconds: Optional[int] = None,
) -> str:
    """
    Serializes and AES-256-GCM encrypts a JSON dict for HttpOnly cookie storage.
    Includes optional `exp` enforcement when `ttl_seconds` is provided.
    """
    doc = dict(payload or {})
    now = int(time.time())
    doc.setdefault("iat", now)
    if ttl_seconds is not None:
        doc["exp"] = now + int(ttl_seconds)
    raw_json = json.dumps(doc, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    key = get_token_encryption_key()
    iv = os.urandom(12)
    aad = f"mehfil:seal:{purpose}:v1".encode("utf-8")
    ct = AESGCM(key).encrypt(iv, raw_json, aad)
    return f"{_SEAL_PREFIX}.{purpose}.{_b64u_encode(iv)}.{_b64u_encode(ct)}"


def unseal_json_gcm(
    token: Optional[str],
    *,
    expected_purpose: str = "session",
    check_exp: bool = True,
) -> Optional[Dict[str, Any]]:
    """
    Verifies and decrypts a sealed `gcm1.<purpose>.<iv>.<ct>` payload.
    Returns None cleanly if missing, expired, malformed, or GCM-tampered.
    """
    raw = (token or "").strip()
    if not raw or raw.count(".") != 3:
        return None
    prefix, purpose, iv_b64, ct_b64 = raw.split(".", 3)
    if prefix != _SEAL_PREFIX or purpose != expected_purpose:
        return None
    try:
        iv = _b64u_decode(iv_b64)
        ct = _b64u_decode(ct_b64)
        if len(iv) != 12 or len(ct) < 16:
            return None
        aad = f"mehfil:seal:{expected_purpose}:v1".encode("utf-8")
        key = get_token_encryption_key()
        keys = [key]
        if _env("TOKEN_ENCRYPTION_KEY"):
            legacy_key = _legacy_fallback_key()
            if legacy_key and legacy_key != key:
                keys.append(legacy_key)
        for candidate in keys:
            try:
                plain = AESGCM(candidate).decrypt(iv, ct, aad)
                break
            except InvalidTag:
                continue
        else:
            return None
        data = json.loads(plain.decode("utf-8"))
    except Exception:
        return None

    if not isinstance(data, dict):
        return None
    if check_exp and data.get("exp") is not None:
        try:
            if int(data["exp"]) <= int(time.time()):
                return None
        except (TypeError, ValueError):
            return None
    return data
