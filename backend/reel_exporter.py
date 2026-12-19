"""
Mehfil Voice Studio - Local & Serverless CPU-Fast .MP4 Reel Exporter
===================================================================
Renders 1080x1920 24fps H.264/AAC vertical Reels (superfast + faststart)
for Instagram Reels, YouTube Shorts, and Facebook Reels using FFmpeg, with
optional synchronized waveform overlay and Cloudflare R2 media staging.
"""

from __future__ import annotations

import base64
import binascii
import io
import re
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any, Dict
from urllib.parse import urlparse

from PIL import Image

from backend.config import EXPORTS_DIR, FFMPEG_PATH, OUTPUT_STATIC_DIR, STATIC_DIR, setup_ffmpeg

setup_ffmpeg()

OUTPUT_STATIC_DIR.mkdir(parents=True, exist_ok=True)

_HEX_COLOR_RE = re.compile(r"^#([0-9a-fA-F]{6})$")
_MAX_FRAME_BYTES = 20 * 1024 * 1024  # 20 MB guard


def _sanitize_ffmpeg_color(accent_color: str | None) -> str:
    """Converts validated #RRGGBB hex into FFmpeg 0xRRGGBB literal (defaults to Sepia Rust)."""
    raw = (accent_color or "#9A3412").strip()
    match = _HEX_COLOR_RE.fullmatch(raw)
    if not match:
        return "0x9A3412"
    return f"0x{match.group(1).upper()}"


def _decode_frame_data_url(frame_data_url: str, target_png: Path) -> None:
    """Validates and decodes a base64 image data URL into a crisp 1080x1920 RGB PNG file."""
    raw_url = (frame_data_url or "").strip()
    if not raw_url:
        raise ValueError("Missing frame_data_url for Reel export.")

    if "," in raw_url and raw_url.lower().startswith("data:image/"):
        _, b64_payload = raw_url.split(",", 1)
    else:
        b64_payload = raw_url

    try:
        img_bytes = base64.b64decode(b64_payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"Invalid base64 image frame data: {exc}") from exc

    if not img_bytes or len(img_bytes) > _MAX_FRAME_BYTES:
        raise ValueError("Decoded image frame is empty or exceeds 20 MB limit.")

    try:
        with Image.open(io.BytesIO(img_bytes)) as img:
            rgb_img = img.convert("RGB")
            if rgb_img.size != (1080, 1920):
                rgb_img = rgb_img.resize((1080, 1920), Image.Resampling.LANCZOS)
            rgb_img.save(str(target_png), format="PNG", optimize=False)
    except Exception as exc:
        raise ValueError(f"Could not decode image frame as PNG/JPEG/WEBP: {exc}") from exc


def _resolve_audio_path(audio_url: str) -> tuple[Path, bool]:
    """
    Safely maps /static/output/..., /exports/..., or trusted Cloudflare R2 HTTPS URL
    to a local audio file on disk. Returns (path, is_temp_download).
    """
    raw = (audio_url or "").strip()
    if not raw:
        raise ValueError("audio_url is required to render a Reel MP4.")

    parsed = urlparse(raw)
    if parsed.scheme.lower() in ("http", "https"):
        from backend.services.r2_storage import is_allowed_staged_media_url
        if not is_allowed_staged_media_url(raw):
            raise ValueError("External audio_url is not permitted; must use local output or trusted Cloudflare R2 HTTPS domain.")
        import requests
        resp = requests.get(raw, timeout=30)
        if resp.status_code != 200 or len(resp.content) < 128:
            raise FileNotFoundError("Staged audio file could not be retrieved from Cloudflare R2.")
        tmp_audio = EXPORTS_DIR / f"_tmp_r2_audio_{uuid.uuid4().hex[:10]}.mp3"
        tmp_audio.write_bytes(resp.content)
        return tmp_audio, True

    parsed_path = parsed.path
    safe_name = Path(parsed_path).name
    if not safe_name or safe_name in (".", ".."):
        raise ValueError("Invalid audio_url filename.")

    candidates = [
        OUTPUT_STATIC_DIR / safe_name,
        STATIC_DIR / "output" / safe_name,
        EXPORTS_DIR / safe_name,
    ]
    for cand in candidates:
        if cand.is_file() and cand.stat().st_size > 128:
            return cand, False

    raise FileNotFoundError(f"Master audio file '{safe_name}' not found on server. Please recite again.")


def _cleanup_old_reels(max_age_seconds: int = 3600) -> None:
    now = time.time()
    for directory in (OUTPUT_STATIC_DIR, EXPORTS_DIR):
        for pat in ("reel_*.mp4", "*.mp3", "*.mp4"):
            for p in directory.glob(pat):
                if p.is_file():
                    try:
                        if (now - p.stat().st_mtime) > max_age_seconds:
                            p.unlink(missing_ok=True)
                    except Exception:
                        pass


def export_reel_mp4(
    *,
    frame_data_url: str,
    audio_url: str,
    accent_color: str = "#9A3412",
    include_waveform: bool = True,
    seamless_loop: bool = False,
    owner_user_id: str | None = None,
) -> Dict[str, Any]:
    """
    Combines a 1080x1920 canvas PNG frame with mastered 44.1kHz speech+BGM audio into a
    30fps H.264/AAC .mp4 Reel suitable for Instagram Reels, YouTube Shorts, and Facebook Reels.
    """
    from pydub import AudioSegment

    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
    audio_path, is_temp_audio = _resolve_audio_path(audio_url)
    ff_color = _sanitize_ffmpeg_color(accent_color)
    # Decode via FFmpeg -> WAV pipe so serverless hosts without `ffprobe` succeed cleanly
    probe_proc = subprocess.run(
        [ffmpeg_bin, "-v", "error", "-i", str(audio_path), "-ar", "22050", "-ac", "1", "-f", "wav", "pipe:1"],
        capture_output=True,
        timeout=25,
    )
    if probe_proc.returncode == 0 and len(probe_proc.stdout) > 200:
        audio_dur_sec = max(0.5, float(len(AudioSegment.from_wav(io.BytesIO(probe_proc.stdout)))) / 1000.0)
    else:
        audio_dur_sec = max(0.5, float(len(AudioSegment.from_file(str(audio_path)))) / 1000.0)

    render_id = uuid.uuid4().hex[:10]
    tmp_frame_path = EXPORTS_DIR / f"_tmp_reel_frame_{render_id}.png"
    out_internal_name = f"reel_{render_id}.mp4"
    out_path = OUTPUT_STATIC_DIR / out_internal_name

    _decode_frame_data_url(frame_data_url, tmp_frame_path)

    try:
        if include_waveform:
            filter_complex = (
                "[0:v]scale=1080:1920:force_original_aspect_ratio=decrease,"
                "pad=1080:1920:(ow-iw)/2:(oh-ih)/2[bg];"
                f"[1:a]aformat=channel_layouts=mono,showwaves=s=760x90:mode=cline:rate=24:colors={ff_color}@0.85:draw=full[waves];"
                "[bg][waves]overlay=x=(W-w)/2:y=1450:shortest=1,format=yuv420p[v]"
            )
        else:
            filter_complex = (
                "[0:v]scale=1080:1920:force_original_aspect_ratio=decrease,"
                "pad=1080:1920:(ow-iw)/2:(oh-ih)/2,format=yuv420p[v]"
            )

        cmd = [
            ffmpeg_bin,
            "-y",
            "-loop", "1",
            "-framerate", "24",
            "-i", str(tmp_frame_path),
            "-i", str(audio_path),
            "-filter_complex", filter_complex,
            "-map", "[v]",
            "-map", "1:a",
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-crf", "21",
            "-preset", "superfast",
            "-r", "24",
            "-c:a", "aac",
            "-b:a", "192k",
            "-ar", "44100",
            "-movflags", "+faststart",
            "-t", f"{audio_dur_sec:.3f}",
            "-shortest",
            str(out_path),
        ]

        t0 = time.perf_counter()
        proc = subprocess.run(cmd, capture_output=True, text=True)
        elapsed = time.perf_counter() - t0

        if proc.returncode != 0 or not out_path.is_file() or out_path.stat().st_size < 1000:
            err_tail = (proc.stderr or "").strip()[-400:]
            raise RuntimeError(f"FFmpeg Reel encode failed (rc={proc.returncode}): {err_tail}")

        _cleanup_old_reels(max_age_seconds=3600)

        ts_label = time.strftime("%Y%m%d_%H%M%S")
        ts_ms = int(time.time() * 1000)
        friendly_name = f"mehfil_reel_{ts_label}.mp4"
        size_bytes = out_path.stat().st_size

        print(
            f"[REEL-EXPORT] rendered={out_internal_name} ({size_bytes / 1024:.1f} KB) "
            f"waveform={include_waveform} color={ff_color} time={elapsed:.2f}s"
        )

        result: Dict[str, Any] = {
            "success": True,
            "reel_url": f"/static/output/{out_internal_name}?v={ts_ms}",
            "download_url": f"/api/download/{out_internal_name}?name={friendly_name}",
            "filename": friendly_name,
            "file_size_bytes": size_bytes,
            "render_time_sec": round(elapsed, 2),
            "storage_provider": "local_tmp",
        }

        # Stage MP4 + EXIF-stripped 1080x1920 JPEG cover on Cloudflare R2 when configured
        try:
            from backend.services.r2_storage import (
                build_user_r2_key,
                is_r2_configured,
                prepare_branded_card_image,
                upload_media_bytes,
            )
            if is_r2_configured():
                r2_owner = (owner_user_id or "studio").strip() or "studio"
                mp4_key = build_user_r2_key(r2_owner, ext="mp4")
                mp4_up = upload_media_bytes(
                    out_path.read_bytes(),
                    key=mp4_key,
                    content_type="video/mp4",
                )
                result["storage_provider"] = mp4_up.get("storage_provider", "cloudflare_r2")
                result["r2_key"] = mp4_up.get("key")
                result["r2_url"] = mp4_up.get("url")
                if mp4_up.get("public_https_ready") and mp4_up.get("url"):
                    result["reel_url"] = mp4_up["url"]

                cover_bytes, _, _ = prepare_branded_card_image(
                    tmp_frame_path.read_bytes(),
                    aspect_ratio="9:16",
                    output_format="JPEG",
                    apply_watermark=False,
                )
                cover_key = build_user_r2_key(r2_owner, ext="jpg")
                cover_up = upload_media_bytes(
                    cover_bytes,
                    key=cover_key,
                    content_type="image/jpeg",
                )
                if cover_up.get("public_https_ready") and cover_up.get("url"):
                    result["cover_url"] = cover_up["url"]
                    result["cover_key"] = cover_up.get("key")
        except Exception as r2_exc:
            print(f"[REEL-EXPORT] R2 staging skipped: {r2_exc}")

        return result
    finally:
        tmp_frame_path.unlink(missing_ok=True)
        if is_temp_audio:
            audio_path.unlink(missing_ok=True)
