"""
Mehfil Voice Studio - Local & Serverless CPU-Fast .MP4 Reel Exporter
===================================================================
Renders 1080x1920 24fps H.264/AAC vertical Reels (Zero-Black Frame 0 + faststart)
for Instagram Reels, YouTube Shorts, WhatsApp, and Facebook Reels using FFmpeg:
  - Supports single Shayari Card, Cover -> Shayari (2-card), and
    Cover -> Intro Story -> Shayari (3-card synchronized Dual-Voice choreography).
  - Never calls `ffprobe` or `-fps_mode`; stages temporary files in TemporaryDirectory.
  - Enforces magic-byte validation, EXIF stripping, sRGB 1080x1920 resize, and
    mean luminance > 15 check on Frame 0 Cover Page.
"""

from __future__ import annotations

import base64
import binascii
import gc
import io
import math
import os
import re
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

if TYPE_CHECKING:
    from PIL import Image

from backend.config import EXPORTS_DIR, FFMPEG_PATH, OUTPUT_STATIC_DIR, STATIC_DIR

OUTPUT_STATIC_DIR.mkdir(parents=True, exist_ok=True)


def _is_constrained_runtime() -> bool:
    """Returns True on memory/CPU-constrained hosted containers (Render Free 512MB, Vercel, Railway, Fly)."""
    low_mem_override = (os.environ.get("MEHFIL_LOW_MEM_FFMPEG") or "").strip().lower()
    if low_mem_override in ("1", "true", "yes"):
        return True
    if low_mem_override in ("0", "false", "no"):
        return False
    return any(
        (os.environ.get(k) or "").strip()
        for k in (
            "RENDER",
            "RENDER_SERVICE_ID",
            "VERCEL",
            "VERCEL_ENV",
            "FLY_APP_NAME",
            "RAILWAY_ENVIRONMENT",
            "RAILWAY_SERVICE_ID",
        )
    )


_CONSTRAINED_REEL_SEMAPHORE = threading.BoundedSemaphore(1)
_STANDARD_REEL_SEMAPHORE = threading.BoundedSemaphore(2)


def _get_reel_encode_semaphore() -> threading.BoundedSemaphore:
    return _CONSTRAINED_REEL_SEMAPHORE if _is_constrained_runtime() else _STANDARD_REEL_SEMAPHORE

_HEX_COLOR_RE = re.compile(r"^#([0-9a-fA-F]{6})$")
_MAX_FRAME_BYTES = 16 * 1024 * 1024
MAX_COVER_IMAGE_BYTES = int(3.5 * 1024 * 1024)  # 3.5 MB Vercel-safe ceiling

RATIO_DIMENSIONS: Dict[str, Tuple[int, int]] = {
    "9:16": (1080, 1920),
    "3:4": (1080, 1440),
    "16:9": (1920, 1080),
    "1:1": (1080, 1080),
}

PLATFORM_EXPECTED_RATIOS: Dict[str, str] = {
    "instagram_reels": "9:16",
    "instagram_reel": "9:16",
    "instagram": "9:16",
    "youtube_shorts": "9:16",
    "whatsapp_status": "9:16",
    "youtube_video": "16:9",
    "youtube_long": "16:9",
    "facebook": "3:4",
    "facebook_feed": "3:4",
    "facebook_reels": "9:16",
    "whatsapp_channel": "3:4",
    "telegram_channel": "3:4",
}


def normalize_aspect_ratio(aspect_ratio: Optional[str] = None) -> str:
    clean = str(aspect_ratio or "9:16").strip()
    return clean if clean in RATIO_DIMENSIONS else "9:16"


def resolve_platform_aspect_ratio(
    platform: Optional[str] = None,
    requested_ratio: Optional[str] = None,
) -> str:
    """
    Auto-matches published Reel/Card dimensions to platform constraints while
    honoring user-selected ratios on multi-ratio channels (Facebook/Channel/Telegram).
    """
    clean_req = str(requested_ratio or "").strip()
    has_valid_req = clean_req in RATIO_DIMENSIONS
    p = str(platform or "").strip().lower()
    if p in ("instagram_reels", "instagram_reel", "youtube_shorts", "whatsapp_status", "shorts", "reels", "facebook_reels"):
        return "9:16"
    if p in ("youtube_video", "youtube_long", "long_form"):
        return "16:9"
    if p in ("facebook", "facebook_feed", "whatsapp_channel", "telegram_channel", "instagram_feed", "instagram_post"):
        return clean_req if has_valid_req else "3:4"
    return clean_req if has_valid_req else PLATFORM_EXPECTED_RATIOS.get(p, "9:16")


def _encode_baseline_jpeg_capped(img: Image.Image, max_bytes: int = 3_500_000) -> bytes:
    """Encodes 8-bit sRGB baseline JPEG (progressive=False) capped under 3.5 MB."""
    from PIL import Image

    rgb = img.convert("RGB")
    out_bytes = b""
    for q in (92, 86, 80, 74):
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=q, optimize=True, progressive=False)
        out_bytes = buf.getvalue()
        if len(out_bytes) <= max_bytes:
            return out_bytes
    return out_bytes


def render_bold_cover_overlay(
    image_bytes: bytes,
    hook_text: str,
    *,
    aspect_ratio: str = "9:16",
) -> bytes:
    """
    Server-side bold cover hook compositor (keeps safe zones clear across all 4 ratios,
    adds dark center contrast scrim + faux-bold stroke + crisp drop shadow).
    """
    from PIL import Image, ImageDraw, ImageFont, ImageOps

    ratio = normalize_aspect_ratio(aspect_ratio)
    target_w, target_h = RATIO_DIMENSIONS[ratio]
    clean_hook = re.sub(r"\s+", " ", str(hook_text or "").strip())[:90]
    with Image.open(io.BytesIO(image_bytes)) as src:
        img = ImageOps.fit(
            ImageOps.exif_transpose(src).convert("RGB"),
            (target_w, target_h),
            method=Image.Resampling.LANCZOS,
            centering=(0.5, 0.5),
        )
    if clean_hook:
        overlay = Image.new("RGBA", (target_w, target_h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        pad_x = int(target_w * 0.10)
        box_y0 = int(target_h * 0.30)
        box_y1 = int(target_h * 0.72)
        draw.rounded_rectangle(
            [pad_x, box_y0, target_w - pad_x, box_y1],
            radius=28,
            fill=(14, 9, 6, 118),
        )
        font_size = max(38, int(min(target_w, target_h) * 0.056))
        font = ImageFont.load_default(size=font_size) if hasattr(ImageFont, "load_default") else ImageFont.load_default()
        cy = (box_y0 + box_y1) // 2
        draw.text(
            (target_w // 2, cy),
            clean_hook,
            fill=(255, 250, 240, 255),
            font=font,
            anchor="mm",
            stroke_width=3,
            stroke_fill=(12, 8, 5, 235),
        )
        img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    return _encode_baseline_jpeg_capped(img)


def get_poet_safe_zone_position(target_w: int, target_h: int, aspect_ratio: str = "9:16") -> Tuple[int, int, int]:
    """
    Computes 2026 platform-safe `(cx, y, font_size)` for the `— {poet_name}` watermark:
      - `9:16` (1080x1920): clears bottom 440–480 px (`y <= H - 510 = 1410`) and right 120 px rail (`x = W // 2`, max width <= `W - 260`).
      - Proportionally clears UI chrome on `3:4`, `16:9`, and `1:1`.
    """
    ratio = normalize_aspect_ratio(aspect_ratio)
    if ratio == "9:16":
        y = min(target_h - 510, int(round(target_h * 0.72)))
        font_sz = max(24, int(round(target_w * 0.025)))
    elif ratio == "3:4":
        y = int(round(target_h * 0.80))
        font_sz = max(22, int(round(target_w * 0.024)))
    elif ratio == "16:9":
        y = int(round(target_h * 0.85))
        font_sz = max(22, int(round(target_h * 0.026)))
    else:  # 1:1
        y = int(round(target_h * 0.82))
        font_sz = max(22, int(round(target_w * 0.024)))
    return target_w // 2, y, font_sz


_SIGN_OFF_PREFIX_STRIP_RE = re.compile(r"^[\s\u2010-\u2015\-–—\u2600-\u27BF]+")
_PICTOGRAPH_STRIP_RE = re.compile(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]")


def _sanitize_poet_signoff(poet_name: Optional[str]) -> str:
    cleaned = re.sub(r"[\r\n\t]+", " ", str(poet_name or "")).strip()
    cleaned = _PICTOGRAPH_STRIP_RE.sub("", cleaned)
    cleaned = _SIGN_OFF_PREFIX_STRIP_RE.sub("", cleaned).strip()
    return cleaned[:48]


def _stamp_poet_name_on_frame(
    frame_path: Path,
    *,
    poet_name: str,
    aspect_ratio: str,
) -> None:
    """
    Subtly renders crisp vector dash + `{poet_name}` inside the 2026 platform safe zone.
    Never passes U+2014 em-dash or pictographs into bitmap fonts (eliminates missing-glyph tofu boxes).
    """
    clean_poet = _sanitize_poet_signoff(poet_name)
    if not clean_poet or not frame_path.is_file():
        return
    from PIL import Image, ImageDraw, ImageFont, ImageStat

    with Image.open(str(frame_path)) as src_im:
        base = src_im.convert("RGBA")
        w, h = base.size
        cx, y, font_sz = get_poet_safe_zone_position(w, h, aspect_ratio)

        sample_box = base.crop((max(0, cx - 180), max(0, y - 28), min(w, cx + 180), min(h, y + 28))).convert("L")
        mean_luma = float(ImageStat.Stat(sample_box).mean[0]) if sample_box.width > 0 and sample_box.height > 0 else 128.0
        is_dark = mean_luma < 132.0

        overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        font = ImageFont.load_default(size=font_sz) if hasattr(ImageFont, "load_default") else ImageFont.load_default()
        try:
            bbox = draw.textbbox((0, 0), clean_poet, font=font)
            text_w = max(12, bbox[2] - bbox[0])
        except Exception:
            text_w = max(12, int(round(len(clean_poet) * font_sz * 0.56)))

        dash_w = max(16, int(round(font_sz * 0.85)))
        gap_w = max(8, int(round(font_sz * 0.40)))
        total_w = dash_w + gap_w + text_w
        start_x = cx - total_w // 2
        dash_x0 = start_x
        dash_x1 = start_x + dash_w
        text_cx = dash_x1 + gap_w + text_w // 2

        fill_col = (240, 211, 154, 240) if is_dark else (138, 94, 43, 240)
        text_col = (255, 249, 238, 245) if is_dark else (76, 36, 16, 240)
        stroke_col = (14, 9, 6, 225) if is_dark else (255, 250, 240, 225)

        draw.line([(dash_x0, y), (dash_x1, y)], fill=stroke_col, width=4)
        draw.line([(dash_x0, y), (dash_x1, y)], fill=fill_col, width=2)
        draw.text(
            (text_cx, y),
            clean_poet,
            fill=text_col,
            font=font,
            anchor="mm",
            stroke_width=2,
            stroke_fill=stroke_col,
        )
        composited = Image.alpha_composite(base, overlay).convert("RGB")
        if frame_path.suffix.lower() in (".jpg", ".jpeg"):
            composited.save(str(frame_path), format="JPEG", quality=94, optimize=True, progressive=False)
        else:
            composited.save(str(frame_path), format="PNG", compress_level=1)


def _sanitize_ffmpeg_color(accent_color: str | None) -> str:
    """Converts validated #RRGGBB hex into FFmpeg 0xRRGGBB literal (defaults to Sepia Rust)."""
    raw = (accent_color or "#9A3412").strip()
    match = _HEX_COLOR_RE.fullmatch(raw)
    if not match:
        return "0x9A3412"
    return f"0x{match.group(1).upper()}"


def _is_valid_image_magic(img_bytes: bytes) -> bool:
    """Validates JPEG, PNG, or WEBP magic headers before Pillow decoding."""
    if len(img_bytes) < 12:
        return False
    if img_bytes[:3] == b"\xff\xd8\xff":
        return True
    if img_bytes[:8] == b"\x89PNG\r\n\x1a\n":
        return True
    if img_bytes[:4] == b"RIFF" and img_bytes[8:12] == b"WEBP":
        return True
    return False


def compute_image_mean_luma(rgb_img: Image.Image) -> float:
    """Computes fast Pillow histogram mean luma (0-255) with zero NumPy overhead."""
    gray = rgb_img.convert("L")
    hist = gray.histogram()
    total = max(1, rgb_img.width * rgb_img.height)
    return round(sum(val * cnt for val, cnt in enumerate(hist)) / total, 2)


def _decode_frame_data_url(
    frame_data_url: str,
    target_path: Path,
    *,
    max_bytes: int = _MAX_FRAME_BYTES,
    min_mean_luma: Optional[float] = None,
    output_format: str = "PNG",
    target_size: Tuple[int, int] = (1080, 1920),
) -> Tuple[float, bytes]:
    """
    Validates magic bytes & payload cap, strips EXIF/GPS metadata, normalizes to
    1080x1920 sRGB, verifies brightness threshold (if requested), saves image, and returns
    (mean_luma, encoded_bytes).
    """
    raw_url = (frame_data_url or "").strip()
    if not raw_url:
        raise ValueError("Missing image frame payload for Reel export.")

    if "," in raw_url and raw_url.lower().startswith("data:image/"):
        _, b64_payload = raw_url.split(",", 1)
    else:
        b64_payload = raw_url

    try:
        img_bytes = base64.b64decode(b64_payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"Invalid base64 image frame data: {exc}") from exc

    if not img_bytes:
        raise ValueError("Decoded image frame is empty.")
    if len(img_bytes) > max_bytes:
        mb = round(max_bytes / (1024 * 1024), 1)
        raise ValueError(f"Image payload exceeds {mb} MB limit.")
    if not _is_valid_image_magic(img_bytes):
        raise ValueError("Invalid image file signature (expected JPEG, PNG, or WEBP).")

    try:
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(img_bytes)) as src:
            transposed = ImageOps.exif_transpose(src)
            rgb_src = transposed.convert("RGB")
            # Copy pixel data into fresh sRGB Image to strip EXIF/ICC/GPS metadata completely
            clean_img = Image.new("RGB", rgb_src.size)
            clean_img.paste(rgb_src)
            if clean_img.size != target_size:
                clean_img = ImageOps.fit(clean_img, target_size, method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))

            mean_luma = compute_image_mean_luma(clean_img)
            if min_mean_luma is not None and mean_luma <= float(min_mean_luma):
                raise ValueError(
                    f"Cover frame is too dark (mean luma={mean_luma:.1f} <= {min_mean_luma:.1f}); "
                    "choose a brighter Cover theme or upload a brighter cover image."
                )

            fmt = "JPEG" if output_format.upper() == "JPEG" else "PNG"
            if fmt == "JPEG":
                out_bytes = _encode_baseline_jpeg_capped(clean_img)
            else:
                buf = io.BytesIO()
                clean_img.save(buf, format="PNG", compress_level=1)
                out_bytes = buf.getvalue()
            target_path.write_bytes(out_bytes)
            return mean_luma, out_bytes
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Could not decode image frame as PNG/JPEG/WEBP: {exc}") from exc


def _resolve_audio_path(
    audio_url: str,
    scratch_dir: Path,
    fallback_audio_url: Optional[str] = None,
    owner_user_id: Optional[str] = None,
) -> Tuple[Path, bool]:
    """
    Safely maps /static/output/..., /exports/..., or trusted user-owned Cloudflare R2 HTTPS URL
    to a local audio file, with optional R2 fallback across serverless lambdas.
    Any R2 download lands strictly inside `scratch_dir`.
    """
    raw = (audio_url or "").strip()
    fb = (fallback_audio_url or "").strip()
    if not raw and fb:
        raw = fb
    if not raw:
        raise ValueError("audio_url is required to render a Reel MP4.")

    def _download_r2_audio(url_str: str) -> Path:
        from backend.services.r2_storage import is_allowed_staged_media_url, validate_user_owned_r2_url
        if owner_user_id:
            ok_own, st_own, reason_own = validate_user_owned_r2_url(
                url_str,
                user_id=owner_user_id,
                allow_local_offline=False,
            )
            if not ok_own:
                if st_own == 403:
                    raise PermissionError(reason_own)
                raise ValueError(reason_own)
        elif not is_allowed_staged_media_url(url_str):
            raise ValueError("External audio_url is not permitted; must use local output or trusted Cloudflare R2 HTTPS domain.")
        import requests
        resp = requests.get(url_str, timeout=30, allow_redirects=False)
        if resp.status_code != 200 or len(resp.content) < 128:
            raise FileNotFoundError("Staged audio file could not be retrieved from Cloudflare R2.")
        tmp_audio = scratch_dir / f"r2_audio_{uuid.uuid4().hex[:10]}.mp3"
        tmp_audio.write_bytes(resp.content)
        return tmp_audio

    parsed = urlparse(raw)
    if parsed.scheme.lower() in ("http", "https"):
        return _download_r2_audio(raw), True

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

    if fb and urlparse(fb).scheme.lower() in ("http", "https"):
        return _download_r2_audio(fb), True

    raise FileNotFoundError(f"Master audio file '{safe_name}' not found on server. Please recite again.")


def _measure_audio_duration_pcm(ffmpeg_bin: str, audio_path: Path) -> float:
    """Computes exact audio duration from FFmpeg s16le PCM pipe byte length (ZERO ffprobe)."""
    pcm_proc = subprocess.run(
        [
            ffmpeg_bin,
            "-v", "error",
            "-threads", "1",
            "-i", str(audio_path),
            "-ar", "22050",
            "-ac", "1",
            "-c:a", "pcm_s16le",
            "-f", "s16le",
            "pipe:1",
        ],
        capture_output=True,
        timeout=25,
    )
    if pcm_proc.returncode == 0 and len(pcm_proc.stdout) >= 4410:
        return max(0.5, round(len(pcm_proc.stdout) / float(22050 * 1 * 2), 3))

    from pydub import AudioSegment
    return max(0.5, float(len(AudioSegment.from_file(str(audio_path)))) / 1000.0)


def _cleanup_old_reels(
    max_age_seconds: int = 3600,
    exclude_names: Optional[set[str]] = None,
) -> None:
    now = time.time()
    skip = {str(n).strip() for n in (exclude_names or set()) if str(n or "").strip()}
    for directory in (OUTPUT_STATIC_DIR, EXPORTS_DIR):
        if not directory.is_dir():
            continue
        for pat in ("reel_*.mp4", "*.mp3", "*.mp4"):
            for p in directory.glob(pat):
                if p.is_file() and p.name not in skip:
                    try:
                        if (now - p.stat().st_mtime) > max_age_seconds:
                            p.unlink(missing_ok=True)
                    except Exception:
                        pass


def _parse_timeline_bounds(
    timeline: Optional[Dict[str, Any]],
    audio_dur_sec: float,
    has_intro_card: bool,
) -> Dict[str, float]:
    """Computes safe bounded card cutpoints anchored strictly within `audio_dur_sec`."""
    tl = timeline if isinstance(timeline, dict) else {}
    cover_end = float(tl.get("cover_end_sec") or 0.40)
    cover_end = max(0.35, min(1.20, min(cover_end, max(0.35, audio_dur_sec * 0.20))))

    if not has_intro_card or audio_dur_sec <= cover_end + 1.80:
        return {
            "cover_end_sec": round(cover_end, 3),
            "intro_end_sec": round(cover_end, 3),
            "poem_start_sec": round(cover_end, 3),
        }

    raw_intro_end = float(tl.get("intro_end_sec") or (cover_end + max(2.0, min(10.0, audio_dur_sec * 0.42))))
    raw_poem_start = float(tl.get("poem_start_sec") or (raw_intro_end + 1.20))

    intro_end = max(cover_end + 0.60, min(audio_dur_sec - 1.00, raw_intro_end))
    poem_start = max(intro_end + 0.35, min(audio_dur_sec - 0.50, raw_poem_start))
    return {
        "cover_end_sec": round(cover_end, 3),
        "intro_end_sec": round(intro_end, 3),
        "poem_start_sec": round(poem_start, 3),
    }


def _social_ffmpeg_encoding_args(audio_dur_sec: float) -> List[str]:
    """Universal 2026 Instagram/Facebook/YouTube/WhatsApp H.264/AAC flags (Main@4.1, 0 B-frames, 30fps CFR, 2s closed GOP)."""
    constrained = _is_constrained_runtime()
    preset = "ultrafast" if constrained else "superfast"
    x264_threads = "1" if constrained else "2"
    x264_params = "rc-lookahead=0:ref=1:scenecut=0" if constrained else "rc-lookahead=1:ref=1:scenecut=0"
    return [
        "-c:v", "libx264",
        "-profile:v", "main",
        "-level", "4.1",
        "-bf", "0",
        "-pix_fmt", "yuv420p",
        "-r", "30",
        "-g", "60",
        "-keyint_min", "60",
        "-sc_threshold", "0",
        "-flags", "+cgop",
        "-force_key_frames", "expr:eq(n,0)",
        "-preset", preset,
        "-tune", "stillimage",
        "-crf", "22" if constrained else "20",
        "-x264-params", x264_params,
        "-threads", x264_threads,
        "-maxrate", "6M",
        "-bufsize", "6M",
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "48000",
        "-ac", "2",
        "-movflags", "+faststart",
        "-use_editlist", "0",
        "-t", f"{audio_dur_sec:.3f}",
        "-shortest",
    ]


def compute_slide_timeline(
    slide_specs: List[Dict[str, Any]],
    total_duration_sec: float,
) -> Tuple[List[Dict[str, float]], float]:
    """
    Computes chronological non-overlapping slide intervals across `total_duration_sec`
    weighted by spoken character count (with equal fallback when weights total 0,
    minimum 22% share per slide, and bounded non-overlapping crossfade).
    """
    total_dur = max(0.5, float(total_duration_sec or 0.5))
    n = len(slide_specs)
    if n <= 1:
        return ([{"index": 0, "start_sec": 0.0, "end_sec": round(total_dur, 4)}], 0.0)

    raw_weights: List[float] = []
    for item in slide_specs:
        mode = str((item or {}).get("overlay_mode") or "").strip().lower()
        if mode == "asis":
            raw_weights.append(0.0)
        else:
            raw_weights.append(float(max(0, int((item or {}).get("char_weight") or 0))))

    total_w = sum(raw_weights)
    if total_w <= 0.0:
        shares = [1.0 / n for _ in range(n)]
    else:
        shares = [w / total_w for w in raw_weights]

    min_share = min(0.22, 1.0 / float(n))
    clamped = [max(min_share, s) for s in shares]
    clamped_sum = sum(clamped)
    norm_shares = [c / clamped_sum for c in clamped]

    intervals: List[Dict[str, float]] = []
    cursor = 0.0
    for idx, share in enumerate(norm_shares):
        end_t = total_dur if idx == n - 1 else min(total_dur, cursor + total_dur * share)
        intervals.append({
            "index": idx,
            "start_sec": round(cursor, 4),
            "end_sec": round(end_t, 4),
        })
        cursor = end_t

    min_slide_dur = min(max(0.05, iv["end_sec"] - iv["start_sec"]) for iv in intervals)
    crossfade_sec = round(min(0.38, min_slide_dur * 0.35), 3)
    return intervals, crossfade_sec


def _finalize_filter_complex(*segments: str) -> str:
    """Strips empty/trailing `;` filter chains so FFmpeg 5.x (e.g. Render Linux) never throws `No such filter: ''`."""
    chains = [seg.strip() for part in segments for seg in str(part or "").split(";") if seg.strip()]
    return ";".join(chains)


def export_reel_mp4(
    *,
    frame_data_url: str,
    audio_url: str,
    accent_color: str = "#9A3412",
    include_waveform: bool = True,
    seamless_loop: bool = False,
    owner_user_id: str | None = None,
    cover_image_b64: Optional[str] = None,
    intro_card_b64: Optional[str] = None,
    timeline: Optional[Dict[str, Any]] = None,
    audio_fallback_url: Optional[str] = None,
    aspect_ratio: str = "9:16",
    poet_name: Optional[str] = None,
    slides: Optional[List[Dict[str, Any]]] = None,
    pre_stamped: bool = False,
) -> Dict[str, Any]:
    """
    Combines bright Frame-0 Cover, optional Intro Story Card, and Shayari Card
    at 9:16 (1080x1920), 3:4 (1080x1440), 16:9 (1920x1080), or 1:1 (1080x1080)
    with mastered audio into a 30fps H.264 Main@4.1/AAC MP4 Reel (+faststart, zero edit-list delay)
    and stages both MP4 and EXIF-stripped baseline JPEG cover on Cloudflare R2.
    """
    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
    ff_color = _sanitize_ffmpeg_color(accent_color)
    target_ratio = normalize_aspect_ratio(aspect_ratio)
    target_w, target_h = RATIO_DIMENSIONS[target_ratio]
    wave_w = max(480, int(round(target_w * 0.70)) // 2 * 2)
    wave_h = max(60, int(round(target_h * 0.047)) // 2 * 2)
    wave_y = int(round(target_h * 0.755))
    cover_scale_crop = f"scale={target_w}:{target_h}:force_original_aspect_ratio=increase,crop={target_w}:{target_h}"
    render_id = uuid.uuid4().hex[:10]
    out_internal_name = f"reel_{render_id}.mp4"
    out_path = OUTPUT_STATIC_DIR / out_internal_name
    constrained = _is_constrained_runtime()
    ff_thread_args = [
        "-threads", "1" if constrained else "2",
        "-filter_threads", "1",
        "-filter_complex_threads", "1",
    ]
    protected_names = {
        Path(urlparse(str(u).strip()).path).name
        for u in (audio_url, audio_fallback_url or "")
        if str(u or "").strip()
    }
    _cleanup_old_reels(max_age_seconds=1800, exclude_names=protected_names)

    def _loop_count(dur_s: float) -> int:
        return max(1, int(math.ceil(max(0.25, float(dur_s)) * 30.0)))

    with tempfile.TemporaryDirectory(prefix="mehfil_reel_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        audio_path, _ = _resolve_audio_path(
            audio_url,
            tmp_dir,
            fallback_audio_url=audio_fallback_url,
            owner_user_id=owner_user_id,
        )
        audio_dur_sec = _measure_audio_duration_pcm(ffmpeg_bin, audio_path)

        clean_poet = _sanitize_poet_signoff(poet_name)
        multi_slides = [s for s in (slides or [])[:3] if isinstance(s, dict) and str(s.get("image_b64") or "").strip()]
        has_intro = bool(intro_card_b64 and intro_card_b64.strip())
        has_distinct_cover = bool((not pre_stamped) and cover_image_b64 and cover_image_b64.strip() != frame_data_url.strip())

        from PIL import Image

        cover_jpg_path = tmp_dir / "cover.jpg"
        cover_path = tmp_dir / "cover.jpg"
        shayari_path = tmp_dir / "shayari.jpg"
        intro_path = tmp_dir / "intro.jpg"
        cover_luma = 128.0
        cover_jpg_bytes = b""

        if multi_slides and not has_intro:
            # Skip redundant frame_data_url / cover_image_b64 decodes; slide 0 is authoritative Frame 0
            cover_luma = 128.0
        else:
            cover_src = (cover_image_b64 or "").strip() or frame_data_url
            cover_luma, cover_jpg_bytes = _decode_frame_data_url(
                cover_src,
                cover_path,
                max_bytes=MAX_COVER_IMAGE_BYTES if cover_image_b64 else _MAX_FRAME_BYTES,
                min_mean_luma=15.0,
                output_format="JPEG",
                target_size=(target_w, target_h),
            )
            if has_intro or has_distinct_cover:
                _decode_frame_data_url(
                    frame_data_url,
                    shayari_path,
                    max_bytes=_MAX_FRAME_BYTES,
                    output_format="JPEG",
                    target_size=(target_w, target_h),
                )
            if has_intro:
                _decode_frame_data_url(
                    intro_card_b64 or "",
                    intro_path,
                    max_bytes=MAX_COVER_IMAGE_BYTES,
                    output_format="JPEG",
                    target_size=(target_w, target_h),
                )
            if clean_poet and not pre_stamped:
                if has_intro or has_distinct_cover:
                    _stamp_poet_name_on_frame(shayari_path, poet_name=clean_poet, aspect_ratio=target_ratio)
                _stamp_poet_name_on_frame(cover_path, poet_name=clean_poet, aspect_ratio=target_ratio)
                cover_jpg_bytes = cover_path.read_bytes()

        bounds = _parse_timeline_bounds(timeline, audio_dur_sec, has_intro_card=has_intro)
        cover_end = bounds["cover_end_sec"]
        intro_end = bounds["intro_end_sec"]
        poem_start = bounds["poem_start_sec"]

        def _run_ffmpeg_encode(cmd_args: List[str]) -> subprocess.CompletedProcess:
            with _get_reel_encode_semaphore():
                gc.collect()
                return subprocess.run(cmd_args, capture_output=True, text=True, timeout=180)

        t0 = time.perf_counter()
        enc_args = _social_ffmpeg_encoding_args(audio_dur_sec)

        if multi_slides and not has_intro:
            slide_paths: List[Path] = []
            for s_idx, s_item in enumerate(multi_slides):
                sp = tmp_dir / f"slide_{s_idx}.jpg"
                s_luma, s_bytes = _decode_frame_data_url(
                    str(s_item.get("image_b64") or ""),
                    sp,
                    max_bytes=_MAX_FRAME_BYTES,
                    min_mean_luma=15.0 if s_idx == 0 else None,
                    output_format="JPEG",
                    target_size=(target_w, target_h),
                )
                if clean_poet and not pre_stamped and str(s_item.get("overlay_mode") or "").lower() != "asis":
                    _stamp_poet_name_on_frame(sp, poet_name=clean_poet, aspect_ratio=target_ratio)
                    s_bytes = sp.read_bytes()
                if s_idx == 0:
                    cover_luma = s_luma
                    cover_jpg_bytes = s_bytes
                    if sp != cover_jpg_path:
                        cover_jpg_path.write_bytes(s_bytes)
                slide_paths.append(sp)

            slide_intervals, crossfade_sec = compute_slide_timeline(multi_slides, audio_dur_sec)

            def _resolve_wb(s_item: Dict[str, Any]) -> Tuple[int, int, int, int]:
                wb = s_item.get("waveform_box") if isinstance(s_item.get("waveform_box"), dict) else {}
                raw_w = int(round(float(wb.get("width") or wave_w)))
                raw_h = int(round(float(wb.get("height") or wave_h)))
                rw = max(240, min(target_w - 40, (raw_w // 2) * 2))
                rh = max(44, min(120, (raw_h // 2) * 2))
                rx = int(round(float(wb.get("x") if wb.get("x") is not None else (target_w - rw) / 2)))
                rx = max(20, min(target_w - rw - 20, (rx // 2) * 2))
                ry = int(round(float(wb.get("y") if wb.get("y") is not None else wave_y)))
                ry = max(40, min(target_h - rh - 40, (ry // 2) * 2))
                return rx, ry, rw, rh

            def _build_multislide_cmd(use_xfade: bool) -> List[str]:
                n_s = len(slide_paths)
                cmd_inputs: List[str] = []
                norm_parts: List[str] = []
                for idx in range(n_s):
                    iv = slide_intervals[idx]
                    iv_dur = max(0.25, iv["end_sec"] - iv["start_sec"])
                    if n_s == 1:
                        seg_t = audio_dur_sec + 0.25
                    elif use_xfade:
                        if idx == 0:
                            seg_t = iv["end_sec"]
                        elif idx < n_s - 1:
                            seg_t = iv_dur + crossfade_sec
                        else:
                            seg_t = iv_dur + crossfade_sec + 0.25
                    else:
                        seg_t = iv_dur + (0.25 if idx == n_s - 1 else 0.0)
                    cmd_inputs.extend(["-framerate", "30", "-i", str(slide_paths[idx])])
                    norm_parts.append(
                        f"[{idx}:v]{cover_scale_crop},format=yuv420p,fps=30,setsar=1,settb=AVTB,"
                        f"loop=loop={_loop_count(seg_t)}:size=1:start=0,setpts=N/30/TB[v{idx}];"
                    )

                audio_in_idx = n_s
                cmd_inputs.extend(["-i", str(audio_path)])

                if n_s == 1:
                    seq_part = f"[v0]trim=duration={audio_dur_sec:.3f},setpts=PTS-STARTPTS[vbase];"
                elif use_xfade and crossfade_sec >= 0.05:
                    chain = ""
                    prev_lbl = "v0"
                    for idx in range(1, n_s):
                        out_lbl = f"vx{idx}"
                        offset = max(0.05, slide_intervals[idx - 1]["end_sec"] - crossfade_sec)
                        chain += f"[{prev_lbl}][v{idx}]xfade=transition=fade:duration={crossfade_sec:.3f}:offset={offset:.3f}[{out_lbl}];"
                        prev_lbl = out_lbl
                    seq_part = chain + f"[{prev_lbl}]trim=duration={audio_dur_sec:.3f},setpts=PTS-STARTPTS[vbase];"
                else:
                    all_lbls = "".join(f"[v{i}]" for i in range(n_s))
                    seq_part = f"{all_lbls}concat=n={n_s}:v=1:a=0,trim=duration={audio_dur_sec:.3f},setpts=PTS-STARTPTS[vbase];"

                active_waves = [
                    (idx, slide_intervals[idx], multi_slides[idx])
                    for idx in range(n_s)
                    if str(multi_slides[idx].get("overlay_mode") or "").lower() != "asis"
                ]
                if include_waveform and active_waves:
                    # Group slides cleanly by exact safe-slot coordinates + light/dark polarity so
                    # multi-line slides (e.g. 2 lines on Slide 2 vs 1 line on Slide 1) never collide with waveform.
                    wave_groups: List[Tuple[int, int, int, int, bool, List[Dict[str, float]]]] = []
                    group_map: Dict[Tuple[int, int, int, int, bool], List[Dict[str, float]]] = {}
                    for _, iv, it in active_waves:
                        rx, ry, rw, rh = _resolve_wb(it)
                        is_dk = bool(it.get("is_dark_scene", True))
                        gkey = (rx, ry, rw, rh, is_dk)
                        if gkey not in group_map:
                            group_map[gkey] = []
                            wave_groups.append((rx, ry, rw, rh, is_dk, group_map[gkey]))
                        group_map[gkey].append(iv)

                    def _enable_expr(ranges: List[Dict[str, float]]) -> str:
                        terms = [f"between(t,{r['start_sec']:.3f},{r['end_sec']:.3f})" for r in ranges]
                        return "+".join(terms) if terms else "0"

                    n_wg = len(wave_groups)
                    audio_splits = "[a_mix]" + "".join(f"[a_w{k}]" for k in range(n_wg))
                    parts = [f"[{audio_in_idx}:a]asetpts=PTS-STARTPTS,asplit={n_wg + 1}{audio_splits};"]
                    prev_v = "vbase"
                    for k, (rx, ry, rw, rh, is_dk, ranges) in enumerate(wave_groups):
                        w_hex = "0xF0D39A@0.78" if is_dk else "0x8A5E2B@0.78"
                        next_v = "vout" if k == n_wg - 1 else f"vw{k}"
                        tail_fmt = ",setsar=1,format=yuv420p,setpts=PTS-STARTPTS" if k == n_wg - 1 else ""
                        sep = ";" if k < n_wg - 1 else ""
                        parts.append(
                            f"[a_w{k}]aformat=channel_layouts=mono,showwaves=s={rw}x{rh}:mode=cline:rate=30:colors={w_hex}:draw=full[waves_{k}];"
                            f"[{prev_v}][waves_{k}]overlay=x={rx}:y={ry}:enable='{_enable_expr(ranges)}':shortest=1{tail_fmt}[{next_v}]{sep}"
                        )
                        prev_v = next_v
                    wave_part = "".join(parts)
                else:
                    wave_part = (
                        f"[{audio_in_idx}:a]asetpts=PTS-STARTPTS[a_mix];"
                        f"[vbase]setsar=1,format=yuv420p,setpts=PTS-STARTPTS[vout]"
                    )

                return [
                    ffmpeg_bin, "-y",
                    *ff_thread_args,
                    *cmd_inputs,
                    "-filter_complex", _finalize_filter_complex("".join(norm_parts), seq_part, wave_part),
                    "-map", "[vout]",
                    "-map", "[a_mix]",
                    *enc_args,
                    str(out_path),
                ]

            want_xfade = bool(len(slide_paths) >= 2 and not constrained)
            proc = _run_ffmpeg_encode(_build_multislide_cmd(use_xfade=want_xfade))
            if proc.returncode != 0 and want_xfade:
                print(f"[REEL-EXPORT] multi-slide xfade fallback triggered: {(proc.stderr or '')[-220:]}")
                proc = _run_ffmpeg_encode(_build_multislide_cmd(use_xfade=False))
        elif has_intro:
            # Mode 3-Card Dual-Voice Choreography:
            # [0..cover_end] Cover (Frame 0 bright) -> [cover_end..poem_start] Intro -> transition -> Shayari
            handover_dur = max(0.35, poem_start - intro_end)
            xfade_dur = round(min(0.85, max(0.35, handover_dur * 0.70)), 3)
            xfade_offset = round(max(cover_end + 0.25, intro_end + max(0.05, (handover_dur - xfade_dur) * 0.5)), 3)
            intro_seg_dur = round((xfade_offset + xfade_dur) - cover_end, 3)
            shayari_seg_dur = round(max(0.5, audio_dur_sec - xfade_offset + 0.20), 3)

            def _build_3card_cmd(use_xfade: bool) -> List[str]:
                if use_xfade:
                    in1_dur = intro_seg_dur
                    in2_dur = shayari_seg_dur
                else:
                    in1_dur = round(max(0.4, poem_start - cover_end), 3)
                    in2_dur = round(max(0.5, audio_dur_sec - poem_start + 0.25), 3)

                norm_chain = (
                    f"[0:v]{cover_scale_crop},format=yuv420p,fps=30,setsar=1,settb=AVTB,loop=loop={_loop_count(cover_end)}:size=1:start=0,setpts=N/30/TB[v0];"
                    f"[1:v]{cover_scale_crop},format=yuv420p,fps=30,setsar=1,settb=AVTB,loop=loop={_loop_count(in1_dur)}:size=1:start=0,setpts=N/30/TB[v1];"
                    f"[2:v]{cover_scale_crop},format=yuv420p,fps=30,setsar=1,settb=AVTB,loop=loop={_loop_count(in2_dur)}:size=1:start=0,setpts=N/30/TB[v2];"
                )
                if use_xfade:
                    seq_chain = (
                        f"[v0][v1]concat=n=2:v=1:a=0[v_pre];"
                        f"[v_pre][v2]xfade=transition=fade:duration={xfade_dur:.3f}:offset={xfade_offset:.3f},"
                        f"trim=duration={audio_dur_sec:.3f},setpts=PTS-STARTPTS[vbase];"
                    )
                else:
                    seq_chain = (
                        f"[v0][v1][v2]concat=n=3:v=1:a=0,trim=duration={audio_dur_sec:.3f},setpts=PTS-STARTPTS[vbase];"
                    )

                if include_waveform:
                    wave_chain = (
                        f"[3:a]asetpts=PTS-STARTPTS,asplit=2[a_mix][a_wave];"
                        f"[a_wave]aformat=channel_layouts=mono,showwaves=s={wave_w}x{wave_h}:mode=cline:rate=30:colors={ff_color}@0.85:draw=full[waves];"
                        f"[vbase][waves]overlay=x=(W-w)/2:y={wave_y}:enable='gte(t,{cover_end:.3f})':shortest=1,setsar=1,format=yuv420p,setpts=PTS-STARTPTS[vout]"
                    )
                else:
                    wave_chain = (
                        f"[3:a]asetpts=PTS-STARTPTS[a_mix];"
                        f"[vbase]setsar=1,format=yuv420p,setpts=PTS-STARTPTS[vout]"
                    )

                return [
                    ffmpeg_bin, "-y",
                    *ff_thread_args,
                    "-framerate", "30", "-i", str(cover_path),
                    "-framerate", "30", "-i", str(intro_path),
                    "-framerate", "30", "-i", str(shayari_path),
                    "-i", str(audio_path),
                    "-filter_complex", _finalize_filter_complex(norm_chain, seq_chain, wave_chain),
                    "-map", "[vout]",
                    "-map", "[a_mix]",
                    *enc_args,
                    str(out_path),
                ]

            want_3_xfade = not constrained
            proc = _run_ffmpeg_encode(_build_3card_cmd(use_xfade=want_3_xfade))
            if proc.returncode != 0 and want_3_xfade:
                print(f"[REEL-EXPORT] xfade fallback triggered: {(proc.stderr or '')[-220:]}")
                proc = _run_ffmpeg_encode(_build_3card_cmd(use_xfade=False))

        elif has_distinct_cover and audio_dur_sec > 1.2:
            # 2-Card: Bright Cover locked on Frame 0 (0..cover_end) -> clean Shayari card
            shayari_dur = round(max(0.5, audio_dur_sec - cover_end + 0.25), 3)
            norm_2 = (
                f"[0:v]{cover_scale_crop},format=yuv420p,fps=30,setsar=1,settb=AVTB,loop=loop={_loop_count(cover_end)}:size=1:start=0,setpts=N/30/TB[v0];"
                f"[1:v]{cover_scale_crop},format=yuv420p,fps=30,setsar=1,settb=AVTB,loop=loop={_loop_count(shayari_dur)}:size=1:start=0,setpts=N/30/TB[v1];"
            )
            if include_waveform:
                fc = (
                    norm_2
                    + f"[v0][v1]concat=n=2:v=1:a=0,trim=duration={audio_dur_sec:.3f},setpts=PTS-STARTPTS[vbase];"
                    + "[2:a]asetpts=PTS-STARTPTS,asplit=2[a_mix][a_wave];"
                    + f"[a_wave]aformat=channel_layouts=mono,showwaves=s={wave_w}x{wave_h}:mode=cline:rate=30:colors={ff_color}@0.85:draw=full[waves];"
                    + f"[vbase][waves]overlay=x=(W-w)/2:y={wave_y}:enable='gte(t,{cover_end:.3f})':shortest=1,setsar=1,format=yuv420p,setpts=PTS-STARTPTS[vout]"
                )
            else:
                fc = (
                    norm_2
                    + f"[v0][v1]concat=n=2:v=1:a=0,trim=duration={audio_dur_sec:.3f},setpts=PTS-STARTPTS,setsar=1,format=yuv420p[vout];"
                    + "[2:a]asetpts=PTS-STARTPTS[a_mix]"
                )
            cmd = [
                ffmpeg_bin, "-y",
                *ff_thread_args,
                "-framerate", "30", "-i", str(cover_path),
                "-framerate", "30", "-i", str(shayari_path),
                "-i", str(audio_path),
                "-filter_complex", _finalize_filter_complex(fc),
                "-map", "[vout]",
                "-map", "[a_mix]",
                *enc_args,
                str(out_path),
            ]
            proc = _run_ffmpeg_encode(cmd)
        else:
            # 1-Card: Single bright Shayari Card / Cover Frame 0
            n_loop_1 = _loop_count(audio_dur_sec + 0.25)
            norm_1 = (
                f"[0:v]{cover_scale_crop},format=yuv420p,fps=30,setsar=1,settb=AVTB,"
                f"loop=loop={n_loop_1}:size=1:start=0,setpts=N/30/TB"
            )
            if include_waveform:
                fc = (
                    norm_1 + "[bg];"
                    "[1:a]asetpts=PTS-STARTPTS,asplit=2[a_mix][a_wave];"
                    f"[a_wave]aformat=channel_layouts=mono,showwaves=s={wave_w}x{wave_h}:mode=cline:rate=30:colors={ff_color}@0.85:draw=full[waves];"
                    f"[bg][waves]overlay=x=(W-w)/2:y={wave_y}:shortest=1,setsar=1,format=yuv420p,setpts=PTS-STARTPTS[vout]"
                )
            else:
                fc = (
                    norm_1 + "[vout];"
                    "[1:a]asetpts=PTS-STARTPTS[a_mix]"
                )
            cmd = [
                ffmpeg_bin, "-y",
                *ff_thread_args,
                "-framerate", "30", "-i", str(cover_path),
                "-i", str(audio_path),
                "-filter_complex", _finalize_filter_complex(fc),
                "-map", "[vout]",
                "-map", "[a_mix]",
                *enc_args,
                str(out_path),
            ]
            proc = _run_ffmpeg_encode(cmd)

        elapsed = time.perf_counter() - t0
        if proc.returncode != 0 or not out_path.is_file() or out_path.stat().st_size < 1000:
            err_tail = (proc.stderr or "").strip()[-400:]
            raise RuntimeError(f"FFmpeg Reel encode failed (rc={proc.returncode}): {err_tail}")

        _cleanup_old_reels(max_age_seconds=3600, exclude_names=protected_names | {out_internal_name})

        ts_label = time.strftime("%Y%m%d_%H%M%S")
        ts_ms = int(time.time() * 1000)
        friendly_name = f"mehfil_reel_{ts_label}.mp4"
        size_bytes = out_path.stat().st_size

        print(
            f"[REEL-EXPORT] rendered={out_internal_name} ({size_bytes / 1024:.1f} KB) "
            f"cover_luma={cover_luma:.1f} intro_card={has_intro} waveform={include_waveform} time={elapsed:.2f}s"
        )

        local_cover_name = f"cover_{render_id}.jpg"
        local_cover_path = OUTPUT_STATIC_DIR / local_cover_name
        local_cover_path.write_bytes(cover_jpg_bytes)

        size_mb = round(size_bytes / (1024 * 1024), 2)
        dur_rounded = round(audio_dur_sec, 2)
        compat_warnings: List[str] = []
        if size_mb > 16.0:
            compat_warnings.append(
                f"MP4 size ({size_mb:.2f} MB) exceeds WhatsApp direct video ceiling (16 MB); shorten script or share hosted link."
            )
        if not (5.0 <= dur_rounded <= 90.0) or target_ratio != "9:16":
            compat_warnings.append(
                "Instagram Reels discovery prefers 9:16 vertical MP4 between 5s and 90s."
            )

        local_owner = (owner_user_id or "studio").strip() or "studio"
        rt_mp4_qs = ""
        rt_cov_qs = ""
        try:
            from urllib.parse import quote as _url_quote
            from backend.services.crypto_service import seal_json_gcm

            rt_mp4_local = seal_json_gcm(
                {"f": out_internal_name, "u": local_owner},
                purpose="media_stream",
                ttl_seconds=7200,
            )
            rt_cov_local = seal_json_gcm(
                {"f": local_cover_name, "u": local_owner},
                purpose="media_stream",
                ttl_seconds=7200,
            )
            if rt_mp4_local:
                rt_mp4_qs = f"&rt={_url_quote(rt_mp4_local, safe='')}"
            if rt_cov_local:
                rt_cov_qs = f"&rt={_url_quote(rt_cov_local, safe='')}"
        except Exception:
            pass

        result: Dict[str, Any] = {
            "success": True,
            "reel_url": f"/static/output/{out_internal_name}?v={ts_ms}{rt_mp4_qs}",
            "local_cover_url": f"/static/output/{local_cover_name}?v={ts_ms}{rt_cov_qs}",
            "download_url": f"/api/download/{out_internal_name}?name={friendly_name}{rt_mp4_qs}",
            "filename": friendly_name,
            "file_size_bytes": size_bytes,
            "render_time_sec": round(elapsed, 2),
            "storage_provider": "local_tmp",
            "cover_mean_luma": cover_luma,
            "aspect_ratio": target_ratio,
            "ratio_used": target_ratio,
            "width": target_w,
            "height": target_h,
            "timeline": bounds,
            "platform_compat": {
                "size_mb": size_mb,
                "duration_sec": dur_rounded,
                "aspect_ratio": target_ratio,
                "whatsapp_video_ok": size_mb <= 16.0,
                "instagram_reels_discovery_ok": (5.0 <= dur_rounded <= 90.0 and target_ratio == "9:16"),
                "warnings": compat_warnings,
            },
        }

        # Stage MP4 + EXIF-stripped 1080x1920 JPEG Cover under user's R2 prefix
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
                if mp4_up.get("key") and mp4_up.get("public_https_ready"):
                    try:
                        from urllib.parse import quote as _url_quote
                        from backend.services.crypto_service import seal_json_gcm
                        rt_mp4 = seal_json_gcm(
                            {"f": out_internal_name, "k": mp4_up["key"]},
                            purpose="media_stream",
                            ttl_seconds=7200,
                        )
                        result["download_url"] = f"/api/download/{out_internal_name}?name={friendly_name}&rt={_url_quote(rt_mp4, safe='')}"
                    except Exception:
                        pass
                if mp4_up.get("public_https_ready") and mp4_up.get("url"):
                    result["reel_url"] = mp4_up["url"]

                cover_bytes, _, _ = prepare_branded_card_image(
                    cover_jpg_bytes,
                    aspect_ratio=target_ratio,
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
