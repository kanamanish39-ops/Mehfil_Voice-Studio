"""
Mehfil Voice Studio - Local CPU-Fast .MP4 Reel Exporter
=====================================================
Renders 1080x1920 30fps H.264/AAC vertical Reels for Instagram Reels, YouTube Shorts,
and Facebook Reels using FFmpeg, with optional synchronized live audio waveform overlay.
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

from backend.config import EXPORTS_DIR, FFMPEG_PATH, STATIC_DIR, setup_ffmpeg

setup_ffmpeg()

OUTPUT_STATIC_DIR = STATIC_DIR / "output"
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


def _resolve_audio_path(audio_url: str) -> Path:
    """Safely maps /static/output/... or /exports/... URL to local audio file on disk."""
    raw = (audio_url or "").strip()
    if not raw:
        raise ValueError("audio_url is required to render a Reel MP4.")

    parsed_path = urlparse(raw).path
    safe_name = Path(parsed_path).name
    if not safe_name or safe_name in (".", ".."):
        raise ValueError("Invalid audio_url filename.")

    candidates = [
        OUTPUT_STATIC_DIR / safe_name,
        EXPORTS_DIR / safe_name,
    ]
    for cand in candidates:
        if cand.is_file() and cand.stat().st_size > 128:
            return cand

    raise FileNotFoundError(f"Master audio file '{safe_name}' not found on server. Please recite again.")


def _cleanup_old_reels(max_age_seconds: int = 3600) -> None:
    now = time.time()
    for p in OUTPUT_STATIC_DIR.glob("reel_*.mp4"):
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
) -> Dict[str, Any]:
    """
    Combines a 1080x1920 canvas PNG frame with mastered 44.1kHz speech+BGM audio into a
    30fps H.264/AAC .mp4 Reel suitable for Instagram Reels, YouTube Shorts, and Facebook Reels.
    """
    from pydub import AudioSegment

    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
    audio_path = _resolve_audio_path(audio_url)
    ff_color = _sanitize_ffmpeg_color(accent_color)
    audio_ext = audio_path.suffix.lstrip(".").lower() or None
    with open(audio_path, "rb") as _af:
        audio_dur_sec = max(0.5, float(len(AudioSegment.from_file(_af, format=audio_ext))) / 1000.0)

    render_id = uuid.uuid4().hex[:10]
    tmp_frame_path = EXPORTS_DIR / f"_tmp_reel_frame_{render_id}.png"
    out_internal_name = f"reel_{render_id}.mp4"
    out_path = OUTPUT_STATIC_DIR / out_internal_name

    _decode_frame_data_url(frame_data_url, tmp_frame_path)

    try:
        if include_waveform:
            filter_complex = (
                "[0:v]scale=1080:1920:force_original_aspect_ratio=decrease:out_color_matrix=bt709:out_range=tv,"
                "pad=1080:1920:(ow-iw)/2:(oh-ih)/2,fade=t=in:st=0:d=0.35[bg];"
                f"[1:a]aformat=channel_layouts=mono,showwaves=s=720x84:mode=cline:rate=30:colors={ff_color}@0.85:draw=full[waves];"
                "[bg][waves]overlay=x=(W-w)/2:y=1465:shortest=1,format=yuv420p[v]"
            )
        else:
            filter_complex = (
                "[0:v]scale=1080:1920:force_original_aspect_ratio=decrease:out_color_matrix=bt709:out_range=tv,"
                "pad=1080:1920:(ow-iw)/2:(oh-ih)/2,fade=t=in:st=0:d=0.35,format=yuv420p[v]"
            )

        cmd = [
            ffmpeg_bin,
            "-y",
            "-loop", "1",
            "-framerate", "30",
            "-i", str(tmp_frame_path),
            "-i", str(audio_path),
            "-filter_complex", filter_complex,
            "-map", "[v]",
            "-map", "1:a",
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-colorspace", "bt709",
            "-color_primaries", "bt709",
            "-color_trc", "bt709",
            "-color_range", "tv",
            "-crf", "19",
            "-preset", "veryfast",
            "-r", "30",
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

        return {
            "success": True,
            "reel_url": f"/static/output/{out_internal_name}?v={ts_ms}",
            "download_url": f"/api/download/{out_internal_name}?name={friendly_name}",
            "filename": friendly_name,
            "file_size_bytes": size_bytes,
            "render_time_sec": round(elapsed, 2),
        }
    finally:
        tmp_frame_path.unlink(missing_ok=True)
