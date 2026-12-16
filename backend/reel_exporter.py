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
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from PIL import Image, ImageOps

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
        with Image.open(io.BytesIO(img_bytes)) as raw_img:
            transposed = ImageOps.exif_transpose(raw_img)
            converted = transposed.convert("RGB")
            rgb_img = Image.new("RGB", converted.size)
            rgb_img.paste(converted)
            if rgb_img.size != (1080, 1920):
                rgb_img = rgb_img.resize((1080, 1920), Image.Resampling.LANCZOS)
            rgb_img.save(str(target_png), format="PNG", optimize=False)
    except Exception as exc:
        raise ValueError(f"Could not decode image frame as PNG/JPEG/WEBP: {exc}") from exc


_SAFE_AUDIO_NAME_RE = re.compile(r"^[a-zA-Z0-9._-]{3,128}\.(mp3|wav|m4a|aac|ogg)$", re.IGNORECASE)


def _resolve_audio_path(audio_url: str, *, owner_user_id: Optional[str] = None) -> Path:
    """
    Safely maps /static/output/..., /exports/..., or caller-owned R2 HTTPS audio
    URLs to a validated local file path, hydrating from Cloudflare R2 when Vercel
    routes the export/publish call to a different stateless instance.
    """
    import os
    import requests
    from backend.services.r2_storage import (
        is_allowed_staged_media_url,
        is_r2_configured,
        opaque_user_hash,
        validate_user_owned_r2_url,
    )
    from backend.services.security_logger import redact_sensitive_text

    raw = (audio_url or "").strip()
    if not raw:
        raise ValueError("audio_url is required to render a Reel MP4.")

    parsed = urlparse(raw)
    safe_name = Path(parsed.path).name
    if not safe_name or safe_name in (".", "..") or not _SAFE_AUDIO_NAME_RE.fullmatch(safe_name):
        raise ValueError("Invalid audio_url filename.")

    if raw.lower().startswith(("http://", "https://")) and owner_user_id:
        ok, status_code, reason = validate_user_owned_r2_url(raw, user_id=owner_user_id, allow_local_offline=False)
        if not ok:
            if status_code == 403:
                raise PermissionError(reason)
            raise ValueError(reason)

    candidates = [
        OUTPUT_STATIC_DIR / safe_name,
        EXPORTS_DIR / safe_name,
    ]
    for cand in candidates:
        if cand.is_file() and cand.stat().st_size > 128:
            return cand

    r2_candidates = []
    if is_allowed_staged_media_url(raw):
        r2_candidates.append(raw.split("?", 1)[0])
    if is_r2_configured():
        r2_pub = (os.environ.get("R2_PUBLIC_URL") or "").strip().rstrip("/")
        if r2_pub:
            if owner_user_id:
                user_r2 = f"{r2_pub}/users/{opaque_user_hash(owner_user_id)}/{safe_name}"
                if is_allowed_staged_media_url(user_r2) and user_r2 not in r2_candidates:
                    r2_candidates.append(user_r2)
            else:
                default_r2 = f"{r2_pub}/audio/{safe_name}"
                if is_allowed_staged_media_url(default_r2) and default_r2 not in r2_candidates:
                    r2_candidates.append(default_r2)

    for r2_url in r2_candidates:
        try:
            resp = requests.get(r2_url, timeout=20)
            if resp.status_code == 200 and 128 < len(resp.content) <= 25 * 1024 * 1024:
                OUTPUT_STATIC_DIR.mkdir(parents=True, exist_ok=True)
                target = OUTPUT_STATIC_DIR / safe_name
                tmp_target = OUTPUT_STATIC_DIR / f".tmp_{uuid.uuid4().hex[:8]}_{safe_name}"
                tmp_target.write_bytes(resp.content)
                tmp_target.replace(target)
                return target
        except Exception as exc:
            print(f"[REEL-EXPORT-WARN] Could not hydrate audio from R2: {redact_sensitive_text(exc)}")

    raise FileNotFoundError(f"Master audio file '{safe_name}' not found on server. Please recite again.")


def _cleanup_old_reels(max_age_seconds: int = 3600) -> None:
    now = time.time()
    for pattern in ("reel_*.mp4", "cover_*.jpg"):
        for p in OUTPUT_STATIC_DIR.glob(pattern):
            if p.is_file():
                try:
                    if (now - p.stat().st_mtime) > max_age_seconds:
                        p.unlink(missing_ok=True)
                except Exception:
                    pass


def _trim_for_seamless_loop(seg) -> Any:
    """
    Trims dead leading/trailing silence (< -45 dBFS) while preserving natural
    attack/decay envelopes and applies a 120ms cross-edge fade for seamless Shorts looping.
    """
    from pydub.silence import detect_nonsilent

    if len(seg) <= 350:
        return seg.fade_in(40).fade_out(80)

    nonsilent = detect_nonsilent(seg, min_silence_len=80, silence_thresh=-45.0, seek_step=15)
    if nonsilent:
        start_ms = max(0, nonsilent[0][0] - 50)
        end_ms = min(len(seg), nonsilent[-1][1] + 90)
        if end_ms - start_ms >= 350:
            seg = seg[start_ms:end_ms]

    fade_in_ms = min(60, max(20, len(seg) // 12))
    fade_out_ms = min(120, max(40, len(seg) // 10))
    return seg.fade_in(fade_in_ms).fade_out(fade_out_ms)


def export_reel_mp4(
    *,
    frame_data_url: str,
    audio_url: str,
    accent_color: str = "#9A3412",
    include_waveform: bool = True,
    seamless_loop: bool = False,
    owner_user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Combines a 1080x1920 canvas PNG frame with mastered 44.1kHz speech+BGM audio into a
    H.264/AAC .mp4 Reel suitable for Instagram Reels, YouTube Shorts, and Facebook Reels.
    Supports seamless_loop trimming (dead lead/tail silence trim + 120ms cross-edge fade).
    """
    from pydub import AudioSegment

    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
    audio_path = _resolve_audio_path(audio_url, owner_user_id=owner_user_id)
    ff_color = _sanitize_ffmpeg_color(accent_color)
    audio_ext = audio_path.suffix.lstrip(".").lower() or None
    with open(audio_path, "rb") as _af:
        raw_seg = AudioSegment.from_file(_af, format=audio_ext)

    render_id = uuid.uuid4().hex[:10]
    tmp_loop_audio_path = EXPORTS_DIR / f"_tmp_loop_audio_{render_id}.wav"
    ffmpeg_audio_input = audio_path
    if seamless_loop:
        loop_seg = _trim_for_seamless_loop(raw_seg)
        loop_seg.export(str(tmp_loop_audio_path), format="wav")
        ffmpeg_audio_input = tmp_loop_audio_path
        audio_dur_sec = max(0.5, float(len(loop_seg)) / 1000.0)
    else:
        audio_dur_sec = max(0.5, float(len(raw_seg)) / 1000.0)

    tmp_frame_path = EXPORTS_DIR / f"_tmp_reel_frame_{render_id}.png"
    out_internal_name = f"reel_{render_id}.mp4"
    out_path = OUTPUT_STATIC_DIR / out_internal_name

    _decode_frame_data_url(frame_data_url, tmp_frame_path)

    try:
        if include_waveform:
            filter_complex = (
                "[0:v]copy[bg];"
                f"[1:a]aformat=channel_layouts=mono,showwaves=s=720x84:mode=cline:rate=24:colors={ff_color}@0.85:draw=full[waves];"
                "[bg][waves]overlay=x=(W-w)/2:y=1445:shortest=1,format=yuv420p[v]"
            )
        else:
            filter_complex = "[0:v]format=yuv420p[v]"

        cmd = [
            ffmpeg_bin,
            "-y",
            "-loop", "1",
            "-framerate", "24",
            "-i", str(tmp_frame_path),
            "-i", str(ffmpeg_audio_input),
            "-filter_complex", filter_complex,
            "-map", "[v]",
            "-map", "1:a",
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-colorspace", "bt709",
            "-color_primaries", "bt709",
            "-color_trc", "bt709",
            "-color_range", "tv",
            "-crf", "21",
            "-preset", "superfast",
            *([] if include_waveform else ["-tune", "stillimage"]),
            "-threads", "0",
            "-r", "24",
            "-g", "24",
            "-force_key_frames", "expr:eq(n,0)",
            "-c:a", "aac",
            "-b:a", "160k",
            "-ac", "2",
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

        cover_internal_name = f"cover_{render_id}.jpg"
        cover_path = OUTPUT_STATIC_DIR / cover_internal_name
        with Image.open(tmp_frame_path) as cover_src:
            cover_rgb = cover_src.convert("RGB")
            if cover_rgb.size != (1080, 1920):
                cover_rgb = cover_rgb.resize((1080, 1920), Image.Resampling.LANCZOS)
            cover_rgb.save(str(cover_path), format="JPEG", quality=92, optimize=True)

        ts_label = time.strftime("%Y%m%d_%H%M%S")
        ts_ms = int(time.time() * 1000)
        friendly_name = f"mehfil_reel_{ts_label}.mp4"
        friendly_cover_name = f"mehfil_cover_{ts_label}.jpg"
        size_bytes = out_path.stat().st_size

        print(
            f"[REEL-EXPORT] rendered={out_internal_name} ({size_bytes / 1024:.1f} KB) "
            f"cover={cover_internal_name} waveform={include_waveform} loop={seamless_loop} "
            f"color={ff_color} time={elapsed:.2f}s"
        )

        cover_local_url = f"/static/output/{cover_internal_name}?v={ts_ms}"
        return {
            "success": True,
            "reel_url": f"/static/output/{out_internal_name}?v={ts_ms}",
            "download_url": f"/api/download/{out_internal_name}?name={friendly_name}",
            "filename": friendly_name,
            "cover_url": cover_local_url,
            "cover_local_url": cover_local_url,
            "cover_filename": friendly_cover_name,
            "file_size_bytes": size_bytes,
            "duration_sec": round(audio_dur_sec, 2),
            "seamless_loop": bool(seamless_loop),
            "render_time_sec": round(elapsed, 2),
        }
    finally:
        tmp_frame_path.unlink(missing_ok=True)
        tmp_loop_audio_path.unlink(missing_ok=True)
