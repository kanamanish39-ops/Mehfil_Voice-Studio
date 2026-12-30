"""
Mehfil Voice Studio - Cloudflare R2 Public Media Staging & Creator Badge Engine
===============================================================================
Uploads rendered 1080x1350 / 1080x1920 poetry cards and 1080x1920 Reels to
Cloudflare R2 via lightweight pure-Python AWS Signature v4 + HTTPS PUT (zero
heavyweight boto3/botocore bloat so Vercel Python stays compact).

Also stamps optional, creator-toggleable "Made at mehfilvoicestudio.com"
attribution onto exported cards and Reels (enabled by default, freely toggleable).
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import io
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, urlparse
import xml.etree.ElementTree as ET

import requests

from backend.config import EXPORTS_DIR
from backend.services.security_logger import redact_sensitive_text

_log = logging.getLogger("mehfil.r2_storage")

WATERMARK_TEXT = "Made at mehfilvoicestudio.com"


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def is_r2_configured() -> bool:
    return bool(
        _env("R2_ACCOUNT_ID")
        and _env("R2_ACCESS_KEY_ID")
        and _env("R2_SECRET_ACCESS_KEY")
        and _env("R2_BUCKET_NAME")
        and _env("R2_PUBLIC_URL")
    )


def _r2_prefix_secret() -> str:
    return (
        _env("TOKEN_ENCRYPTION_KEY")
        or _env("SESSION_SECRET")
        or _env("R2_SECRET_ACCESS_KEY")
        or "mehfil-dev-r2-prefix"
    )


def opaque_user_hash(user_id: Optional[str]) -> str:
    """
    Returns an opaque, irreversible 24-hex per-user directory token so R2 public
    URLs never reveal user IDs, emails, handles, or sequential filenames.
    """
    clean = str(user_id or "").strip() or "anonymous"
    digest = hmac.new(
        _r2_prefix_secret().encode("utf-8"),
        f"mehfil:r2-user:{clean}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return digest[:24]


def build_user_r2_key(user_id: str, *, ext: str, filename: Optional[str] = None) -> str:
    """
    Builds a per-user R2 key under `users/<opaque_user_hash>/<random_or_filename>.<ext>`.
    Rejects any traversal or unsafe filename characters.
    """
    clean_ext = str(ext or "bin").strip().lstrip(".").lower()
    if not clean_ext.isalnum():
        clean_ext = "bin"
    user_dir = opaque_user_hash(user_id)
    if filename:
        safe_name = Path(str(filename)).name
        if not safe_name or ".." in safe_name or "/" in safe_name or "\\" in safe_name:
            safe_name = f"{uuid.uuid4().hex}.{clean_ext}"
    else:
        safe_name = f"{uuid.uuid4().hex}.{clean_ext}"
    return f"users/{user_dir}/{safe_name}"


def is_allowed_staged_media_url(media_url: str) -> bool:
    """
    Prevents arbitrary third-party URL spoofing / SSRF:
    only permits HTTPS media URLs whose exact hostname matches R2_PUBLIC_URL
    and without embedded userinfo credentials or path traversal.
    """
    clean = (media_url or "").strip()
    pub = _env("R2_PUBLIC_URL").rstrip("/")
    if not clean or not pub:
        return False
    parsed = urlparse(clean)
    pub_parsed = urlparse(pub)
    if parsed.scheme.lower() != "https" or pub_parsed.scheme.lower() != "https":
        return False
    if parsed.username or parsed.password:
        return False
    if not parsed.hostname or not pub_parsed.hostname:
        return False
    if parsed.hostname.lower() != pub_parsed.hostname.lower():
        return False
    if (parsed.port or 443) != (pub_parsed.port or 443):
        return False
    if ".." in parsed.path or "\\" in parsed.path:
        return False
    pub_prefix = pub_parsed.path.rstrip("/")
    if pub_prefix and not parsed.path.startswith(pub_prefix + "/"):
        return False
    return clean.startswith(pub + "/")


def validate_user_owned_r2_url(
    media_url: str,
    *,
    user_id: Optional[str],
    allow_local_offline: bool = False,
) -> Tuple[bool, int, str]:
    """
    Combined SSRF + Anti-IDOR validator:
    - Returns (False, 400, reason) for malformed or non-R2 external URLs (SSRF).
    - Returns (False, 403, reason) when the R2 object path does not belong to
      the authenticated caller's `users/<opaque_user_hash>/` prefix (IDOR).
    """
    clean = (media_url or "").strip()
    if not clean:
        return False, 400, "Media URL is required."

    if allow_local_offline and clean.startswith(("/static/output/", "/exports/")):
        return True, 200, ""

    if not is_allowed_staged_media_url(clean):
        return False, 400, "Media URL must belong to Mehfil Voice Studio's trusted Cloudflare R2 HTTPS domain."

    uid = str(user_id or "").strip()
    if not uid:
        return False, 401, "Authentication required to publish staged media."

    parsed = urlparse(clean)
    pub_prefix = urlparse(_env("R2_PUBLIC_URL").rstrip("/")).path.rstrip("/")
    rel_key = parsed.path[len(pub_prefix):].lstrip("/") if pub_prefix else parsed.path.lstrip("/")
    u_hash = opaque_user_hash(uid)
    sha_uid_hash = hashlib.sha256(uid.encode("utf-8")).hexdigest()
    allowed_prefixes = (
        f"users/{u_hash}/",
        f"cache/users/{u_hash}/",
        f"cache/users/user_{sha_uid_hash}/",
    )
    if not rel_key.startswith(allowed_prefixes):
        return False, 403, "Forbidden: you may only publish media belonging to your own session."
    return True, 200, ""


def decode_image_data_url(data_url: str, *, max_bytes: int = 25 * 1024 * 1024) -> bytes:
    raw = (data_url or "").strip()
    if not raw:
        raise ValueError("Missing image frame_data_url.")
    payload = raw.split(",", 1)[1] if "," in raw and raw.lower().startswith("data:image/") else raw
    try:
        decoded = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"Invalid base64 image payload: {exc}") from exc
    if not decoded or len(decoded) > max_bytes:
        raise ValueError(f"Decoded image is empty or exceeds {round(max_bytes / (1024 * 1024), 1)} MB limit.")
    is_valid_magic = (
        decoded[:3] == b"\xff\xd8\xff"
        or decoded[:8] == b"\x89PNG\r\n\x1a\n"
        or (len(decoded) >= 12 and decoded[:4] == b"RIFF" and decoded[8:12] == b"WEBP")
    )
    if not is_valid_magic:
        raise ValueError("Invalid image magic bytes (expected JPEG, PNG, or WEBP).")
    return decoded


def prepare_branded_card_image(
    image_bytes: bytes,
    *,
    aspect_ratio: str = "9:16",
    output_format: str = "JPEG",
    apply_watermark: bool = True,
) -> Tuple[bytes, int, int]:
    """
    Normalizes an exported poetry card to 1080x1920 (9:16), 1080x1440 (3:4),
    1080x1350 (4:5), 1080x1080 (1:1), or 1920x1080 (16:9) via center-crop
    cover scaling (zero distortion/black bars) and strips all EXIF/GPS metadata.
    Optionally adds subtle bottom-edge 'Made at mehfilvoicestudio.com' branding.
    """
    ratio_map = {
        "3:4": (1080, 1440),
        "4:5": (1080, 1350),
        "1:1": (1080, 1080),
        "16:9": (1920, 1080),
        "9:16": (1080, 1920),
    }
    target_w, target_h = ratio_map.get(str(aspect_ratio).strip(), (1080, 1920))
    from PIL import Image, ImageDraw, ImageFont, ImageOps

    with Image.open(io.BytesIO(image_bytes)) as raw_src:
        # Apply orientation tag before copying into a clean pixel-only image (strips EXIF, GPS, camera metadata)
        src = ImageOps.exif_transpose(raw_src)
        converted = src.convert("RGB")
        img = Image.new("RGB", converted.size)
        img.paste(converted)
        if img.size != (target_w, target_h):
            img = ImageOps.fit(img, (target_w, target_h), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))

        if apply_watermark:
            overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
            draw = ImageDraw.Draw(overlay)
            font = ImageFont.load_default(size=22) if hasattr(ImageFont, "load_default") else ImageFont.load_default()
            bbox = draw.textbbox((0, 0), WATERMARK_TEXT, font=font)
            tw = bbox[2] - bbox[0]
            th = bbox[3] - bbox[1]
            pad_x, pad_y = 20, 9
            pill_w = tw + pad_x * 2
            pill_h = th + pad_y * 2
            x0 = (target_w - pill_w) // 2
            bottom_pad = 26 if target_h <= 1350 else 38
            y0 = target_h - pill_h - bottom_pad
            draw.rounded_rectangle(
                [x0, y0, x0 + pill_w, y0 + pill_h],
                radius=pill_h // 2,
                fill=(24, 18, 14, 165),
                outline=(214, 199, 178, 120),
                width=1,
            )
            draw.text((x0 + pad_x, y0 + pad_y - 1), WATERMARK_TEXT, fill=(250, 246, 238, 235), font=font)
            img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")

        out = io.BytesIO()
        fmt = "PNG" if output_format.upper() == "PNG" else "JPEG"
        save_kwargs = {"format": fmt}
        if fmt == "JPEG":
            for q in (92, 86, 80, 74):
                out = io.BytesIO()
                img.save(out, format="JPEG", quality=q, optimize=True, progressive=False)
                if out.tell() <= 3_500_000:
                    break
        else:
            img.save(out, **save_kwargs)
        return out.getvalue(), target_w, target_h


def _sign(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _sigv4_headers(
    *,
    method: str,
    host: str,
    canonical_uri: str,
    payload_hash: str,
    content_type: str,
    access_key: str,
    secret_key: str,
    cache_control: Optional[str] = None,
    region: str = "auto",
    service: str = "s3",
) -> Dict[str, str]:
    now = datetime.now(timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")

    header_pairs: List[Tuple[str, str]] = []
    clean_cc = (cache_control or "").strip()
    if clean_cc:
        header_pairs.append(("cache-control", clean_cc))
    header_pairs.extend([
        ("content-type", content_type),
        ("host", host),
        ("x-amz-content-sha256", payload_hash),
        ("x-amz-date", amz_date),
    ])
    canonical_headers = "".join(f"{k}:{v}\n" for k, v in header_pairs)
    signed_headers = ";".join(k for k, _ in header_pairs)
    canonical_request = "\n".join([
        method,
        canonical_uri,
        "",
        canonical_headers,
        signed_headers,
        payload_hash,
    ])
    credential_scope = f"{date_stamp}/{region}/{service}/aws4_request"
    string_to_sign = "\n".join([
        "AWS4-HMAC-SHA256",
        amz_date,
        credential_scope,
        hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
    ])
    k_date = _sign(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    k_region = _sign(k_date, region)
    k_service = _sign(k_region, service)
    k_signing = _sign(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    auth_header = (
        f"AWS4-HMAC-SHA256 Credential={access_key}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    out_headers: Dict[str, str] = {
        "Content-Type": content_type,
        "Host": host,
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
        "Authorization": auth_header,
    }
    if clean_cc:
        out_headers["Cache-Control"] = clean_cc
    return out_headers


def upload_media_bytes(
    data: bytes,
    *,
    key: str,
    content_type: str,
    public_base_url: Optional[str] = None,
    cache_control: Optional[str] = None,
    timeout: Any = (5, 18),
) -> Dict[str, Any]:
    """
    Uploads binary bytes (.jpg / .png / .mp4 / .mp3 / .flac / .json) to Cloudflare R2 if configured;
    otherwise writes to EXPORTS_DIR and returns local URL + public_https_ready=False.
    """
    clean_key = key.lstrip("/")
    if not is_r2_configured():
        local_name = Path(clean_key).name or f"staged_{uuid.uuid4().hex[:10]}.bin"
        local_path = EXPORTS_DIR / local_name
        local_path.write_bytes(data)
        rel_url = f"/exports/{local_name}?v={int(time.time() * 1000)}"
        full_url = f"{public_base_url.rstrip('/')}{rel_url}" if public_base_url else rel_url
        return {
            "success": True,
            "storage_provider": "local_exports",
            "public_https_ready": False,
            "key": local_name,
            "url": full_url,
            "relative_url": rel_url,
            "size_bytes": len(data),
        }

    account_id = _env("R2_ACCOUNT_ID")
    access_key = _env("R2_ACCESS_KEY_ID")
    secret_key = _env("R2_SECRET_ACCESS_KEY")
    bucket = _env("R2_BUCKET_NAME")
    public_url = _env("R2_PUBLIC_URL").rstrip("/")

    host = f"{account_id}.r2.cloudflarestorage.com"
    encoded_path = "/".join(quote(part, safe="~._-") for part in f"{bucket}/{clean_key}".split("/"))
    canonical_uri = f"/{encoded_path}"
    endpoint = f"https://{host}{canonical_uri}"
    payload_hash = hashlib.sha256(data).hexdigest()

    headers = _sigv4_headers(
        method="PUT",
        host=host,
        canonical_uri=canonical_uri,
        payload_hash=payload_hash,
        content_type=content_type,
        access_key=access_key,
        secret_key=secret_key,
        cache_control=cache_control,
    )
    resp = requests.put(endpoint, headers=headers, data=data, timeout=timeout)
    if resp.status_code not in (200, 201, 204):
        raise RuntimeError(f"Cloudflare R2 upload failed ({resp.status_code}): {resp.text[:250]}")

    return {
        "success": True,
        "storage_provider": "cloudflare_r2",
        "public_https_ready": True,
        "key": clean_key,
        "url": f"{public_url}/{clean_key}",
        "relative_url": f"{public_url}/{clean_key}",
        "size_bytes": len(data),
    }


def download_media_bytes_by_key(key: str, *, timeout: Any = (5, 18)) -> bytes:
    """Downloads staged object bytes from Cloudflare R2 by key using SigV4 GET."""
    clean_key = str(key or "").strip().lstrip("/")
    if not clean_key or ".." in clean_key or "\\" in clean_key:
        raise ValueError("Invalid R2 object key.")
    if not is_r2_configured():
        raise FileNotFoundError("Cloudflare R2 is not configured.")

    account_id = _env("R2_ACCOUNT_ID")
    access_key = _env("R2_ACCESS_KEY_ID")
    secret_key = _env("R2_SECRET_ACCESS_KEY")
    bucket = _env("R2_BUCKET_NAME")

    host = f"{account_id}.r2.cloudflarestorage.com"
    encoded_path = "/".join(quote(part, safe="~._-") for part in f"{bucket}/{clean_key}".split("/"))
    canonical_uri = f"/{encoded_path}"
    empty_hash = hashlib.sha256(b"").hexdigest()
    headers = _sigv4_headers_with_query(
        method="GET",
        host=host,
        canonical_uri=canonical_uri,
        canonical_querystring="",
        payload_hash=empty_hash,
        access_key=access_key,
        secret_key=secret_key,
    )
    resp = requests.get(f"https://{host}{canonical_uri}", headers=headers, timeout=timeout)
    if resp.status_code == 404:
        raise FileNotFoundError(f"R2 media object not found: {clean_key}")
    if resp.status_code != 200:
        raise RuntimeError(f"Cloudflare R2 download failed ({resp.status_code}).")
    return resp.content


def head_media_exists_by_key(key: str, *, timeout: Any = (1.5, 2.5)) -> bool:
    """Checks via SigV4 HEAD whether an object key exists in Cloudflare R2."""
    clean_key = str(key or "").strip().lstrip("/")
    if not clean_key or ".." in clean_key or "\\" in clean_key or not is_r2_configured():
        return False
    account_id = _env("R2_ACCOUNT_ID")
    access_key = _env("R2_ACCESS_KEY_ID")
    secret_key = _env("R2_SECRET_ACCESS_KEY")
    bucket = _env("R2_BUCKET_NAME")
    host = f"{account_id}.r2.cloudflarestorage.com"
    encoded_path = "/".join(quote(part, safe="~._-") for part in f"{bucket}/{clean_key}".split("/"))
    canonical_uri = f"/{encoded_path}"
    empty_hash = hashlib.sha256(b"").hexdigest()
    headers = _sigv4_headers_with_query(
        method="HEAD",
        host=host,
        canonical_uri=canonical_uri,
        canonical_querystring="",
        payload_hash=empty_hash,
        access_key=access_key,
        secret_key=secret_key,
    )
    resp = requests.head(f"https://{host}{canonical_uri}", headers=headers, timeout=timeout)
    return resp.status_code == 200


def head_media_etag_by_key(key: str, *, timeout: Any = (1.0, 2.0)) -> Optional[str]:
    """
    Lightweight SigV4 HEAD returning the normalized R2 ETag string when present,
    `""` on 404, or `None` if R2 is unconfigured or HEAD fails.
    """
    clean_key = str(key or "").strip().lstrip("/")
    if not clean_key or ".." in clean_key or "\\" in clean_key or not is_r2_configured():
        return None
    try:
        account_id = _env("R2_ACCOUNT_ID")
        access_key = _env("R2_ACCESS_KEY_ID")
        secret_key = _env("R2_SECRET_ACCESS_KEY")
        bucket = _env("R2_BUCKET_NAME")
        host = f"{account_id}.r2.cloudflarestorage.com"
        encoded_path = "/".join(quote(part, safe="~._-") for part in f"{bucket}/{clean_key}".split("/"))
        canonical_uri = f"/{encoded_path}"
        empty_hash = hashlib.sha256(b"").hexdigest()
        headers = _sigv4_headers_with_query(
            method="HEAD",
            host=host,
            canonical_uri=canonical_uri,
            canonical_querystring="",
            payload_hash=empty_hash,
            access_key=access_key,
            secret_key=secret_key,
        )
        resp = requests.head(f"https://{host}{canonical_uri}", headers=headers, timeout=timeout)
        if resp.status_code == 404:
            return ""
        if resp.status_code == 200:
            return (resp.headers.get("ETag") or "").strip('" ') or None
        return None
    except Exception:
        return None


def _sigv4_headers_with_query(
    *,
    method: str,
    host: str,
    canonical_uri: str,
    canonical_querystring: str,
    payload_hash: str,
    access_key: str,
    secret_key: str,
    region: str = "auto",
    service: str = "s3",
) -> Dict[str, str]:
    now = datetime.now(timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    canonical_headers = (
        f"host:{host}\n"
        f"x-amz-content-sha256:{payload_hash}\n"
        f"x-amz-date:{amz_date}\n"
    )
    signed_headers = "host;x-amz-content-sha256;x-amz-date"
    canonical_request = "\n".join([
        method,
        canonical_uri,
        canonical_querystring,
        canonical_headers,
        signed_headers,
        payload_hash,
    ])
    credential_scope = f"{date_stamp}/{region}/{service}/aws4_request"
    string_to_sign = "\n".join([
        "AWS4-HMAC-SHA256",
        amz_date,
        credential_scope,
        hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
    ])
    k_date = _sign(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    k_region = _sign(k_date, region)
    k_service = _sign(k_region, service)
    k_signing = _sign(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    auth_header = (
        f"AWS4-HMAC-SHA256 Credential={access_key}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    return {
        "Host": host,
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
        "Authorization": auth_header,
    }


def delete_user_r2_objects(user_id: Optional[str]) -> int:
    """
    Deletes all Cloudflare R2 objects staged under `users/<opaque_user_hash>/`
    and `cache/users/<opaque_user_hash>/` for user account/data deletion requests.
    """
    uid = str(user_id or "").strip()
    if not uid or not is_r2_configured():
        return 0

    account_id = _env("R2_ACCOUNT_ID")
    access_key = _env("R2_ACCESS_KEY_ID")
    secret_key = _env("R2_SECRET_ACCESS_KEY")
    bucket = _env("R2_BUCKET_NAME")
    host = f"{account_id}.r2.cloudflarestorage.com"
    u_hash = opaque_user_hash(uid)
    prefixes = (f"users/{u_hash}/", f"cache/users/{u_hash}/")
    empty_hash = hashlib.sha256(b"").hexdigest()
    deleted_count = 0

    try:
        canonical_uri = f"/{quote(bucket, safe='~._-')}"
        max_pages = 50

        for prefix in prefixes:
            continuation_token: Optional[str] = None
            seen_tokens: set[str] = set()
            for _ in range(max_pages):
                qs_params: Dict[str, str] = {
                    "list-type": "2",
                    "prefix": prefix,
                }
                if continuation_token:
                    qs_params["continuation-token"] = continuation_token
                # AWS SigV4 requires canonical query parameters sorted lexicographically
                canonical_qs = "&".join(
                    f"{quote(k, safe='~._-')}={quote(v, safe='~._-')}"
                    for k, v in sorted(qs_params.items())
                )
                list_headers = _sigv4_headers_with_query(
                    method="GET",
                    host=host,
                    canonical_uri=canonical_uri,
                    canonical_querystring=canonical_qs,
                    payload_hash=empty_hash,
                    access_key=access_key,
                    secret_key=secret_key,
                )
                list_resp = requests.get(
                    f"https://{host}{canonical_uri}?{canonical_qs}",
                    headers=list_headers,
                    timeout=15,
                )
                if list_resp.status_code != 200 or not list_resp.content:
                    _log.warning("R2 list objects failed (status=%s) for prefix deletion.", list_resp.status_code)
                    break

                root = ET.fromstring(list_resp.content)
                keys: List[str] = []
                next_token: Optional[str] = None
                is_truncated = False
                for elem in root.iter():
                    tag = elem.tag.rsplit("}", 1)[-1]
                    if tag == "Key" and elem.text:
                        cand_key = elem.text.strip()
                        if cand_key.startswith(prefix):
                            keys.append(cand_key)
                    elif tag == "IsTruncated" and elem.text:
                        is_truncated = elem.text.strip().lower() == "true"
                    elif tag == "NextContinuationToken" and elem.text:
                        next_token = elem.text.strip()

                for key in keys:
                    enc_obj = "/".join(quote(part, safe="~._-") for part in f"{bucket}/{key}".split("/"))
                    del_uri = f"/{enc_obj}"
                    del_headers = _sigv4_headers_with_query(
                        method="DELETE",
                        host=host,
                        canonical_uri=del_uri,
                        canonical_querystring="",
                        payload_hash=empty_hash,
                        access_key=access_key,
                        secret_key=secret_key,
                    )
                    del_resp = requests.delete(f"https://{host}{del_uri}", headers=del_headers, timeout=10)
                    if del_resp.status_code in (200, 204):
                        deleted_count += 1

                if not is_truncated or not next_token or next_token in seen_tokens:
                    break
                seen_tokens.add(next_token)
                continuation_token = next_token
    except Exception as exc:
        _log.warning("R2 prefix cleanup failed: %s", redact_sensitive_text(str(exc)))
        return deleted_count
    return deleted_count


def delete_media_by_key(key: Optional[str]) -> bool:
    """Deletes a single object key from Cloudflare R2 (or local EXPORTS_DIR fallback)."""
    clean_key = str(key or "").strip().lstrip("/")
    if not clean_key:
        return False
    if not is_r2_configured():
        local_name = Path(clean_key).name
        try:
            target = (EXPORTS_DIR / local_name).resolve()
            if target.parent == EXPORTS_DIR.resolve() and target.is_file():
                target.unlink()
                return True
        except Exception:
            pass
        return False

    account_id = _env("R2_ACCOUNT_ID")
    access_key = _env("R2_ACCESS_KEY_ID")
    secret_key = _env("R2_SECRET_ACCESS_KEY")
    bucket = _env("R2_BUCKET_NAME")
    host = f"{account_id}.r2.cloudflarestorage.com"
    empty_hash = hashlib.sha256(b"").hexdigest()
    try:
        enc_obj = "/".join(quote(part, safe="~._-") for part in f"{bucket}/{clean_key}".split("/"))
        del_uri = f"/{enc_obj}"
        del_headers = _sigv4_headers_with_query(
            method="DELETE",
            host=host,
            canonical_uri=del_uri,
            canonical_querystring="",
            payload_hash=empty_hash,
            access_key=access_key,
            secret_key=secret_key,
        )
        del_resp = requests.delete(f"https://{host}{del_uri}", headers=del_headers, timeout=10)
        return del_resp.status_code in (200, 204, 404)
    except Exception as exc:
        _log.warning("R2 key delete failed: %s", redact_sensitive_text(str(exc)))
        return False
