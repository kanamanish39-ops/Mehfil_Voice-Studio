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
import os
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import quote

import requests
from PIL import Image, ImageDraw, ImageFont

from backend.config import EXPORTS_DIR, FFMPEG_PATH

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


def is_allowed_staged_media_url(media_url: str) -> bool:
    """
    Prevents arbitrary third-party URL spoofing / SSRF via Meta fetch:
    only permits media URLs belonging to our configured R2_PUBLIC_URL bucket.
    """
    clean = (media_url or "").strip()
    pub = _env("R2_PUBLIC_URL").rstrip("/")
    if not clean or not clean.lower().startswith("https://"):
        return False
    if pub and clean.startswith(pub + "/"):
        return True
    return False


def decode_image_data_url(data_url: str) -> bytes:
    raw = (data_url or "").strip()
    if not raw:
        raise ValueError("Missing image frame_data_url.")
    payload = raw.split(",", 1)[1] if "," in raw and raw.lower().startswith("data:image/") else raw
    try:
        decoded = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"Invalid base64 image payload: {exc}") from exc
    if not decoded or len(decoded) > 25 * 1024 * 1024:
        raise ValueError("Decoded image is empty or exceeds 25 MB.")
    return decoded


def prepare_branded_card_image(
    image_bytes: bytes,
    *,
    aspect_ratio: str = "9:16",
    output_format: str = "JPEG",
    apply_watermark: bool = True,
) -> Tuple[bytes, int, int]:
    """
    Normalizes an exported poetry card to 1080x1920 (9:16) or 1080x1350 (4:5)
    and optionally adds subtle bottom-edge 'Made at mehfilvoicestudio.com' branding
    on free-tier exports.
    """
    target_w, target_h = (1080, 1350) if str(aspect_ratio).strip() == "4:5" else (1080, 1920)
    with Image.open(io.BytesIO(image_bytes)) as src:
        img = src.convert("RGB")
        if img.size != (target_w, target_h):
            img = img.resize((target_w, target_h), Image.Resampling.LANCZOS)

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
            y0 = target_h - pill_h - (28 if target_h == 1350 else 38)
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
            save_kwargs.update({"quality": 92, "optimize": True, "progressive": True})
        img.save(out, **save_kwargs)
        return out.getvalue(), target_w, target_h


def apply_brand_watermark_video(mp4_path: Path, apply_watermark: bool = True) -> Path:
    """Adds subtle 'Made at mehfilvoicestudio.com' text overlay on free-tier MP4 Reels if FFmpeg drawtext exists."""
    if not apply_watermark or not mp4_path.exists():
        return mp4_path
    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
    stamped_path = mp4_path.with_name(f"{mp4_path.stem}_free.mp4")
    cmd = [
        ffmpeg_bin,
        "-y",
        "-i", str(mp4_path),
        "-vf",
        f"drawtext=text='{WATERMARK_TEXT}':fontcolor=white@0.85:fontsize=24:box=1:boxcolor=black@0.42:boxborderw=10:x=(w-text_w)/2:y=h-70",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "19",
        "-c:a", "copy",
        "-movflags", "+faststart",
        str(stamped_path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
        if proc.returncode == 0 and stamped_path.is_file() and stamped_path.stat().st_size > 1000:
            stamped_path.replace(mp4_path)
    except Exception:
        stamped_path.unlink(missing_ok=True)
    return mp4_path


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
    region: str = "auto",
    service: str = "s3",
) -> Dict[str, str]:
    now = datetime.now(timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")

    canonical_headers = (
        f"content-type:{content_type}\n"
        f"host:{host}\n"
        f"x-amz-content-sha256:{payload_hash}\n"
        f"x-amz-date:{amz_date}\n"
    )
    signed_headers = "content-type;host;x-amz-content-sha256;x-amz-date"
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
    return {
        "Content-Type": content_type,
        "Host": host,
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
        "Authorization": auth_header,
    }


def upload_media_bytes(
    data: bytes,
    *,
    key: str,
    content_type: str,
    public_base_url: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Uploads binary bytes (.jpg / .png / .mp4) to Cloudflare R2 if configured;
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
    )
    resp = requests.put(endpoint, headers=headers, data=data, timeout=45)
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
