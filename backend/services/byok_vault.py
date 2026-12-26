"""
Mehfil Voice Studio - Fail-Closed AES-256-GCM Per-User BYOK Vault & $0 Verifier
===============================================================================
- Master key (`BYOK_ENCRYPTION_KEY`) MUST decode to exactly 32 bytes (standard/urlsafe
  base64 or 64-char hex); fails closed (HTTP 503) if missing or invalid.
- Encrypts each user's provider credentials with AES-256-GCM, a fresh 96-bit
  `os.urandom(12)` nonce, and AAD strictly bound to `mehfil-byok-v1:{user_id}:{provider}`
  so ciphertexts cannot be swapped across users or providers.
- Persists to Cloudflare R2 at `users/<sha256(user_id)>/byok_vault.json`
  (never local plaintext, never returned to browser, never logged).
- Rejects control chars / whitespace / non-ASCII (CRLF header injection defense)
  and validates Azure Speech regions strictly against an official explicit allowlist
  (100% SSRF-proof).
- Verifies keys at 0 billed characters with `follow_redirects=False` and `8.0s` timeout.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import httpx

from backend.config import DATA_DIR, IS_READONLY_FS
from backend.services.security_logger import redact_sensitive_text
from backend.services.user_auth import is_vercel_runtime

_log = logging.getLogger("mehfil.byok_vault")

DEFAULT_AZURE_BYOK_REGION = "centralindia"
ALLOWED_AZURE_SPEECH_REGIONS: frozenset[str] = frozenset({
    "centralindia",
    "southindia",
    "jioindiacentral",
    "eastus",
    "eastus2",
    "westus",
    "westus2",
    "westus3",
    "centralus",
    "northcentralus",
    "southcentralus",
    "westeurope",
    "northeurope",
    "uksouth",
    "southeastasia",
    "eastasia",
    "japaneast",
    "japanwest",
    "australiaeast",
    "canadacentral",
    "brazilsouth",
    "uaenorth",
    "swedencentral",
    "francecentral",
    "germanywestcentral",
    "koreacentral",
    "switzerlandnorth",
    "qatarcentral",
    "southafricanorth",
    "norwayeast",
    "polandcentral",
    "italynorth",
    "spaincentral",
})

BYOK_PROVIDERS = ("chirp3_hd", "azure_f0")
_PROVIDER_ALIASES = {
    "chirp3_hd": "chirp3_hd",
    "google-chirp3-hd": "chirp3_hd",
    "google": "chirp3_hd",
    "chirp3": "chirp3_hd",
    "azure_f0": "azure_f0",
    "azure-f0": "azure_f0",
    "azure": "azure_f0",
    "azure_speech": "azure_f0",
}

_LOCAL_BYOK_DIR = DATA_DIR / "byok_vaults"
_BYOK_LOCK = threading.RLock()
_VERIFY_TIMEOUT = httpx.Timeout(connect=3.0, read=8.0, write=4.0, pool=3.0)
_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")


class ByokConfigError(RuntimeError):
    """Raised when BYOK encryption key or mandatory R2 vault persistence is unavailable (HTTP 503)."""


class ByokValidationError(ValueError):
    """Raised on invalid BYOK provider, key format/CRLF, or non-allowlisted Azure region (HTTP 400)."""


def normalize_byok_provider(raw: Any) -> str:
    clean = str(raw or "").strip().lower()
    mapped = _PROVIDER_ALIASES.get(clean)
    if not mapped:
        raise ByokValidationError(f"Unsupported BYOK provider '{raw}'. Allowed: chirp3_hd, azure_f0.")
    return mapped


def mask_api_key(api_key: Any) -> str:
    clean = str(api_key or "").strip()
    if len(clean) < 4:
        return "••••" if clean else ""
    return f"••••{clean[-4:]}"


def byok_uid_hash(user_id: str) -> str:
    clean = str(user_id or "").strip()
    if not clean:
        raise ValueError("user_id is required")
    return hashlib.sha256(clean.encode("utf-8")).hexdigest()


def byok_vault_r2_key(user_id: str) -> str:
    return f"users/{byok_uid_hash(user_id)}/byok_vault.json"


def _effective_local_vault_path(user_id: str) -> Path:
    base_dir = Path(os.getenv("TMPDIR") or "/tmp") / "mehfil_byok_vaults" if IS_READONLY_FS else _LOCAL_BYOK_DIR
    return base_dir / f"{byok_uid_hash(user_id)}.json"


def _decode_master_key() -> bytes:
    """
    Master key `BYOK_ENCRYPTION_KEY` MUST decode strictly to 32 bytes
    (64-char hex OR 32-byte standard/urlsafe base64). Never falls back to plaintext
    or hardcoded dev keys.
    """
    raw = (os.environ.get("BYOK_ENCRYPTION_KEY") or "").strip()
    if not raw:
        raise ByokConfigError("BYOK_ENCRYPTION_KEY is not configured on the server.")
    if _HEX64_RE.fullmatch(raw):
        return bytes.fromhex(raw)

    # Reject short arbitrary strings explicitly before base64 attempt
    for decoder in (base64.urlsafe_b64decode, base64.b64decode):
        try:
            padded = raw + ("=" * ((4 - (len(raw) % 4)) % 4))
            decoded = decoder(padded.encode("ascii"))
            if len(decoded) == 32:
                return decoded
        except (binascii.Error, UnicodeEncodeError, ValueError):
            continue
    raise ByokConfigError("BYOK_ENCRYPTION_KEY must decode to exactly 32 bytes (base64 or 64-char hex).")


def validate_byok_input(
    provider: str,
    api_key: str,
    region: Optional[str] = None,
) -> Tuple[str, str, Optional[str]]:
    norm_prov = normalize_byok_provider(provider)
    trimmed = str(api_key or "").strip()
    if len(trimmed) < 16 or len(trimmed) > 256:
        raise ByokValidationError("API key length must be between 16 and 256 characters.")
    if "•" in trimmed or "\u2022" in trimmed:
        raise ByokValidationError("Invalid API key: do not submit masked placeholder characters.")
    if any((ord(ch) < 33 or ord(ch) > 126) for ch in trimmed):
        raise ByokValidationError("Invalid API key: whitespace, control characters, and non-ASCII characters are not allowed.")

    norm_region: Optional[str] = None
    if norm_prov == "azure_f0":
        reg = DEFAULT_AZURE_BYOK_REGION if region is None else str(region).strip().lower()
        if reg not in ALLOWED_AZURE_SPEECH_REGIONS:
            raise ByokValidationError(
                f"Invalid Azure Speech region '{reg}'. Select an official Azure Speech region."
            )
        norm_region = reg
    return norm_prov, trimmed, norm_region


def _encrypt_provider_secret(
    user_id: str,
    provider: str,
    *,
    api_key: str,
    region: Optional[str],
) -> Dict[str, Any]:
    master_key = _decode_master_key()
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = os.urandom(12)
    aad = f"mehfil-byok-v1:{user_id}:{provider}".encode("utf-8")
    plaintext = json.dumps(
        {"api_key": api_key, "region": region or ""},
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    ct = AESGCM(master_key).encrypt(nonce, plaintext, aad)
    return {
        "v": 1,
        "nonce_b64": base64.urlsafe_b64encode(nonce).decode("ascii"),
        "ct_b64": base64.urlsafe_b64encode(ct).decode("ascii"),
        "masked": mask_api_key(api_key),
        "region": region or "",
        "updated_at": int(time.time()),
    }


def _decrypt_provider_secret(
    user_id: str,
    provider: str,
    record: Dict[str, Any],
) -> Tuple[str, str]:
    master_key = _decode_master_key()
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not isinstance(record, dict) or int(record.get("v") or 0) != 1:
        raise ValueError("Unsupported BYOK vault record version")
    nonce = base64.urlsafe_b64decode(str(record.get("nonce_b64") or "").encode("ascii"))
    if len(nonce) != 12:
        raise ValueError("Invalid AES-GCM nonce length")
    ct = base64.urlsafe_b64decode(str(record.get("ct_b64") or "").encode("ascii"))
    aad = f"mehfil-byok-v1:{user_id}:{provider}".encode("utf-8")
    pt = AESGCM(master_key).decrypt(nonce, ct, aad)
    obj = json.loads(pt.decode("utf-8"))
    key = str((obj or {}).get("api_key") or "").strip()
    reg = str((obj or {}).get("region") or record.get("region") or "").strip().lower()
    if provider == "azure_f0" and reg not in ALLOWED_AZURE_SPEECH_REGIONS:
        raise ValueError("Stored Azure region is not allowlisted")
    if not key:
        raise ValueError("Decrypted API key is empty")
    return key, reg


def _read_raw_vault(user_id: str) -> Dict[str, Any]:
    r2_key = byok_vault_r2_key(user_id)
    try:
        from backend.services.r2_storage import download_media_bytes_by_key, is_r2_configured

        if is_r2_configured():
            try:
                raw_bytes = download_media_bytes_by_key(r2_key, timeout=(1.5, 3.0))
                doc = json.loads(raw_bytes.decode("utf-8")) if raw_bytes else {}
                return doc if isinstance(doc, dict) else {"v": 1, "providers": {}}
            except FileNotFoundError:
                return {"v": 1, "providers": {}}
    except Exception as exc:
        _log.warning("BYOK R2 read failed for %s: %s", byok_uid_hash(user_id)[:8], redact_sensitive_text(exc))
        if is_vercel_runtime():
            return {"v": 1, "providers": {}}

    loc_p = _effective_local_vault_path(user_id)
    try:
        if loc_p.is_file():
            doc = json.loads(loc_p.read_text(encoding="utf-8"))
            if isinstance(doc, dict):
                return doc
    except Exception:
        pass
    return {"v": 1, "providers": {}}


def _write_raw_vault(user_id: str, doc: Dict[str, Any]) -> bool:
    r2_key = byok_vault_r2_key(user_id)
    raw_bytes = json.dumps(doc, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    vercel = is_vercel_runtime()
    try:
        from backend.services.r2_storage import is_r2_configured, upload_media_bytes

        if is_r2_configured():
            upload_media_bytes(
                raw_bytes,
                key=r2_key,
                content_type="application/json",
                cache_control="private, no-store",
                timeout=(2.0, 5.0),
            )
            return True
        if vercel:
            raise ByokConfigError("Cloudflare R2 is required to persist BYOK keys in production.")
    except ByokConfigError:
        raise
    except Exception as exc:
        if vercel:
            raise ByokConfigError(f"BYOK vault R2 persistence failed: {redact_sensitive_text(exc)}") from exc
        _log.warning("BYOK R2 write fallback to local store: %s", redact_sensitive_text(exc))

    loc_p = _effective_local_vault_path(user_id)
    loc_p.parent.mkdir(parents=True, exist_ok=True)
    tmp_p = loc_p.with_suffix(".tmp")
    tmp_p.write_bytes(raw_bytes)
    tmp_p.replace(loc_p)
    return False


def get_byok_status(user_id: str) -> Dict[str, Any]:
    """Returns strictly masked per-provider status (NEVER plaintext keys)."""
    if not str(user_id or "").strip():
        return {
            "chirp3_hd": {"configured": False, "masked": ""},
            "azure_f0": {"configured": False, "masked": "", "region": DEFAULT_AZURE_BYOK_REGION},
        }
    with _BYOK_LOCK:
        doc = _read_raw_vault(user_id)
    provs = doc.get("providers") if isinstance(doc.get("providers"), dict) else {}
    ch_rec = provs.get("chirp3_hd") if isinstance(provs.get("chirp3_hd"), dict) else {}
    az_rec = provs.get("azure_f0") if isinstance(provs.get("azure_f0"), dict) else {}
    ch_ok = bool(ch_rec.get("ct_b64") and ch_rec.get("nonce_b64"))
    az_ok = bool(az_rec.get("ct_b64") and az_rec.get("nonce_b64"))
    return {
        "chirp3_hd": {
            "configured": ch_ok,
            "masked": str(ch_rec.get("masked") or "") if ch_ok else "",
            "updated_at": ch_rec.get("updated_at") if ch_ok else None,
        },
        "azure_f0": {
            "configured": az_ok,
            "masked": str(az_rec.get("masked") or "") if az_ok else "",
            "region": str(az_rec.get("region") or DEFAULT_AZURE_BYOK_REGION) if az_ok else DEFAULT_AZURE_BYOK_REGION,
            "updated_at": az_rec.get("updated_at") if az_ok else None,
        },
    }


def save_user_byok_key(
    user_id: str,
    *,
    provider: str,
    api_key: str,
    region: Optional[str] = None,
) -> Dict[str, Any]:
    clean_uid = str(user_id or "").strip()
    if not clean_uid:
        raise ValueError("Authenticated user_id required")
    norm_prov, clean_key, norm_reg = validate_byok_input(provider, api_key, region)
    enc_rec = _encrypt_provider_secret(clean_uid, norm_prov, api_key=clean_key, region=norm_reg)

    with _BYOK_LOCK:
        doc = _read_raw_vault(clean_uid)
        provs = dict(doc.get("providers") or {})
        provs[norm_prov] = enc_rec
        next_doc = {
            "v": 1,
            "updated_at": int(time.time()),
            "providers": provs,
        }
        r2_persisted = _write_raw_vault(clean_uid, next_doc)

    status = get_byok_status(clean_uid)
    return {"r2_persisted": r2_persisted, "status": status}


def delete_user_byok_key(user_id: str, *, provider: str) -> Dict[str, Any]:
    clean_uid = str(user_id or "").strip()
    if not clean_uid:
        raise ValueError("Authenticated user_id required")
    norm_prov = normalize_byok_provider(provider)
    with _BYOK_LOCK:
        doc = _read_raw_vault(clean_uid)
        provs = dict(doc.get("providers") or {})
        removed = norm_prov in provs
        provs.pop(norm_prov, None)
        next_doc = {
            "v": 1,
            "updated_at": int(time.time()),
            "providers": provs,
        }
        r2_persisted = _write_raw_vault(clean_uid, next_doc)
    return {"removed": removed, "r2_persisted": r2_persisted, "status": get_byok_status(clean_uid)}


def get_user_byok_credentials(user_id: str, provider: str) -> Optional[Tuple[str, str]]:
    """
    Decrypts ONLY the caller's own encrypted key for `provider`.
    Returns `(api_key, region)` or `None`. Fails closed on any decryption/AAD mismatch.
    """
    clean_uid = str(user_id or "").strip()
    if not clean_uid:
        return None
    norm_prov = normalize_byok_provider(provider)
    with _BYOK_LOCK:
        doc = _read_raw_vault(clean_uid)
    provs = doc.get("providers") if isinstance(doc.get("providers"), dict) else {}
    rec = provs.get(norm_prov)
    if not isinstance(rec, dict) or not rec.get("ct_b64"):
        return None
    try:
        return _decrypt_provider_secret(clean_uid, norm_prov, rec)
    except Exception as exc:
        _log.warning(
            "BYOK decrypt failed for user=%s provider=%s: %s",
            byok_uid_hash(clean_uid)[:8],
            norm_prov,
            redact_sensitive_text(exc),
        )
        return None


def _scrub_single(text: Any, secret: str) -> str:
    base = redact_sensitive_text(text)
    if secret:
        from urllib.parse import quote, quote_plus
        for variant in (secret, quote(secret, safe=""), quote_plus(secret)):
            if variant:
                base = base.replace(variant, "[REDACTED]")
    return base


async def verify_byok_key_live(
    *,
    user_id: str,
    provider: str,
    candidate_key: Optional[str] = None,
    region: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Zero-billed-character provider key verification (`follow_redirects=False`, `8.0s` timeout):
      - Google Chirp 3: HD: GET https://texttospeech.googleapis.com/v1/voices?languageCode=hi-IN
        using header `X-Goog-Api-Key` (NEVER `?key=`).
      - Azure F0: GET https://<allowlisted_region>.tts.speech.microsoft.com/cognitiveservices/voices/list
        using header `Ocp-Apim-Subscription-Key`.
    """
    norm_prov = normalize_byok_provider(provider)
    raw_cand = str(candidate_key or "").strip()
    if raw_cand:
        _, key_to_test, reg_to_test = validate_byok_input(norm_prov, raw_cand, region)
    else:
        creds = get_user_byok_credentials(user_id, norm_prov)
        if not creds:
            raise ByokValidationError(f"No saved {norm_prov} key found to test. Paste your key first.")
        key_to_test, saved_reg = creds
        reg_to_test = (
            str(region).strip().lower() if (norm_prov == "azure_f0" and region is not None and str(region).strip()) else saved_reg
        )
        if norm_prov == "azure_f0" and reg_to_test not in ALLOWED_AZURE_SPEECH_REGIONS:
            raise ByokValidationError("Select an official Azure Speech region.")

    if norm_prov == "chirp3_hd":
        url = "https://texttospeech.googleapis.com/v1/voices"
        params = {"languageCode": "hi-IN"}
        headers = {"X-Goog-Api-Key": key_to_test}
    else:
        url = f"https://{reg_to_test}.tts.speech.microsoft.com/cognitiveservices/voices/list"
        params = None
        headers = {"Ocp-Apim-Subscription-Key": key_to_test, "User-Agent": "MehfilVoiceStudio/1.0"}

    try:
        async with httpx.AsyncClient(timeout=_VERIFY_TIMEOUT, follow_redirects=False) as client:
            resp = await client.get(url, params=params, headers=headers)
    except Exception as exc:
        return {
            "valid": False,
            "provider": norm_prov,
            "detail": f"Network error reaching provider: {_scrub_single(exc, key_to_test)}",
        }

    if resp.status_code == 200:
        return {
            "valid": True,
            "provider": norm_prov,
            "detail": f"{'Google Cloud TTS (Chirp 3: HD)' if norm_prov == 'chirp3_hd' else f'Azure AI Speech ({reg_to_test})'} verified cleanly (0 chars billed).",
        }
    return {
        "valid": False,
        "provider": norm_prov,
        "detail": f"Provider rejected key (HTTP {resp.status_code}): {_scrub_single((resp.text or '')[:180], key_to_test) or 'unauthorized'}",
    }
