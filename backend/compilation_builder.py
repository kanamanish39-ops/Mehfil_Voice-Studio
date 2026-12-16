"""
Horizontal 16:9 (1920x1080) YouTube Shayari Compilation Builder.
Stitches 1..20 saved Shayari audio tracks with 2.8s breathing pauses, smooth fades,
optional continuous calm ambient soundscape, 16:9 visuals (Gentle Rain on Parchment,
Warm Fireplace Glow, or EXIF-stripped Custom BG), and auto-generated chapter timestamps.
"""

from __future__ import annotations

import io
import math
import os
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps
from pydub import AudioSegment

from backend.config import ASSETS_DIR, EXPORTS_DIR, FFMPEG_PATH, OUTPUT_STATIC_DIR, STATIC_DIR
from backend.reel_exporter import _decode_frame_data_url, _resolve_audio_path
from backend.services.growth_engine import COMPILATION_BG_PRESETS, format_youtube_chapters
from backend.services.r2_storage import decode_image_data_url, validate_user_owned_r2_url


def _hex_to_rgb(hex_str: str, fallback: Tuple[int, int, int] = (239, 229, 214)) -> Tuple[int, int, int]:
    cleaned = (hex_str or "").strip().lstrip("#")
    if len(cleaned) == 6:
        try:
            return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))
        except ValueError:
            pass
    return fallback


def _pick_unicode_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        # Linux / Docker Noto fonts
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf" if bold else "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
        # Windows system fonts supporting Devanagari & Urdu/Arabic
        "C:/Windows/Fonts/NirmalaB.ttf" if bold else "C:/Windows/Fonts/Nirmala.ttf",
        "C:/Windows/Fonts/Nirmala.ttc",
        "C:/Windows/Fonts/mangal.ttf",
        "C:/Windows/Fonts/seguisb.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
    ]
    for path_str in candidates:
        p = Path(path_str)
        if p.is_file():
            try:
                return ImageFont.truetype(str(p), size=size)
            except Exception:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _wrap_poetry_lines(draw: ImageDraw.ImageDraw, lines: List[str], font: Any, max_width: int, max_lines: int = 8) -> List[str]:
    wrapped: List[str] = []
    for raw in lines:
        s = raw.strip()
        if not s:
            if wrapped and wrapped[-1] != "":
                wrapped.append("")
            continue
        words = s.split()
        cur = ""
        for w in words:
            cand = f"{cur} {w}".strip() if cur else w
            bbox = draw.textbbox((0, 0), cand, font=font)
            if (bbox[2] - bbox[0]) <= max_width or not cur:
                cur = cand
            else:
                wrapped.append(cur)
                cur = w
                if len(wrapped) >= max_lines:
                    return wrapped[:max_lines]
        if cur:
            wrapped.append(cur)
            if len(wrapped) >= max_lines:
                return wrapped[:max_lines]
    return wrapped[:max_lines]


def _load_custom_16x9_bg(custom_bg_data_url: str) -> Optional[Image.Image]:
    if not (custom_bg_data_url or "").strip():
        return None
    raw_bytes, _ext = decode_image_data_url(custom_bg_data_url)
    with Image.open(io.BytesIO(raw_bytes)) as src:
        src = ImageOps.exif_transpose(src).convert("RGB")
        # Cover crop 1920x1080
        sw, sh = src.size
        target_ratio = 1920.0 / 1080.0
        src_ratio = sw / max(1, sh)
        if src_ratio > target_ratio:
            new_w = int(sh * target_ratio)
            left = max(0, (sw - new_w) // 2)
            src = src.crop((left, 0, left + new_w, sh))
        else:
            new_h = int(sw / target_ratio)
            top = max(0, (sh - new_h) // 2)
            src = src.crop((0, top, sw, top + new_h))
        return src.resize((1920, 1080), Image.Resampling.LANCZOS)


def _render_compilation_slide(
    *,
    out_path: Path,
    track_index: int,
    total_tracks: int,
    compilation_title: str,
    track_title: str,
    script_text: str,
    bg_preset: str = "rain_parchment",
    custom_bg_img: Optional[Image.Image] = None,
) -> None:
    preset = COMPILATION_BG_PRESETS.get(bg_preset, COMPILATION_BG_PRESETS["rain_parchment"])
    bg_rgb = _hex_to_rgb(preset["bg_hex"])
    card_rgb = _hex_to_rgb(preset["card_hex"])
    ink_rgb = _hex_to_rgb(preset["ink_hex"])
    accent_rgb = _hex_to_rgb(preset["accent_hex"])
    muted_rgb = _hex_to_rgb(preset["muted_hex"])
    is_dark = bg_preset == "fireplace_glow"

    W, H = 1920, 1080
    if custom_bg_img is not None:
        img = custom_bg_img.copy().convert("RGBA")
        # Subtle veil so lyrics remain crisp & readable
        veil = Image.new("RGBA", (W, H), (18, 13, 10, 135) if is_dark else (246, 238, 224, 165))
        img = Image.alpha_composite(img, veil)
        if not is_dark:
            ink_rgb = (31, 26, 23)
            accent_rgb = (154, 52, 18)
            muted_rgb = (90, 74, 60)
        else:
            ink_rgb = (250, 243, 232)
            accent_rgb = (245, 158, 11)
            muted_rgb = (226, 210, 194)
    else:
        img = Image.new("RGBA", (W, H), (*bg_rgb, 255))
        draw_bg = ImageDraw.Draw(img)
        # Soft radial ambiance rings & rain/glow motif
        for step in range(6):
            inset = 40 + step * 35
            alpha = 18 if is_dark else 14
            ring_col = (*accent_rgb, alpha)
            draw_bg.ellipse(
                [W // 2 - 760 + inset, H // 2 - 420 + inset // 2, W // 2 + 760 - inset, H // 2 + 420 - inset // 2],
                outline=ring_col,
                width=2,
            )
        if bg_preset == "rain_parchment":
            # Delicate diagonal parchment rain streaks
            for rx in range(80, W, 110):
                for ry in range(60, H, 150):
                    draw_bg.line([(rx, ry), (rx - 14, ry + 34)], fill=(122, 104, 88, 36), width=2)

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Architectural outer frame (1920x1080 YouTube safe zone)
    pad_x, pad_y = 140, 88
    card_alpha = 175 if custom_bg_img is not None else 210
    draw.rounded_rectangle(
        [pad_x, pad_y, W - pad_x, H - pad_y],
        radius=36,
        fill=(*card_rgb, card_alpha),
        outline=(*accent_rgb, 95),
        width=2,
    )

    f_badge = _pick_unicode_font(26, bold=True)
    f_title = _pick_unicode_font(44, bold=True)
    f_body = _pick_unicode_font(42, bold=False)
    f_footer = _pick_unicode_font(24, bold=True)

    # Top badge row
    header_txt = f"MEHFIL VOICE STUDIO  •  TRACK {track_index + 1} / {total_tracks}"
    if compilation_title.strip():
        header_txt = f"{compilation_title.strip()[:48]}  •  TRACK {track_index + 1}/{total_tracks}"
    hb = draw.textbbox((0, 0), header_txt, font=f_badge)
    draw.text(((W - (hb[2] - hb[0])) // 2, pad_y + 42), header_txt, fill=(*accent_rgb, 240), font=f_badge)

    # Track Title
    clean_track_title = re.sub(r"[\r\n]+", " ", track_title or f"Kalam #{track_index + 1}").strip()[:64]
    tb = draw.textbbox((0, 0), clean_track_title, font=f_title)
    draw.text(((W - (tb[2] - tb[0])) // 2, pad_y + 98), clean_track_title, fill=(*ink_rgb, 250), font=f_title)

    # Subtle rule divider
    draw.line([(W // 2 - 140, pad_y + 168), (W // 2 + 140, pad_y + 168)], fill=(*accent_rgb, 140), width=2)

    # Poem lines
    raw_lines = [ln.strip() for ln in (script_text or "").splitlines() if ln.strip()][:8]
    wrapped_lines = _wrap_poetry_lines(draw, raw_lines, f_body, max_width=W - (pad_x * 2) - 180, max_lines=8)
    line_heights = 66
    block_h = len(wrapped_lines) * line_heights
    start_y = max(pad_y + 215, (H - block_h) // 2 + 24)

    for idx, line in enumerate(wrapped_lines):
        if not line:
            continue
        lb = draw.textbbox((0, 0), line, font=f_body)
        lw = lb[2] - lb[0]
        draw.text(((W - lw) // 2, start_y + idx * line_heights), line, fill=(*ink_rgb, 255), font=f_body)

    footer_txt = "Mehfil Voice Studio  •  @mehfilvoicestudio"
    fb = draw.textbbox((0, 0), footer_txt, font=f_footer)
    draw.text(((W - (fb[2] - fb[0])) // 2, H - pad_y - 56), footer_txt, fill=(*muted_rgb, 235), font=f_footer)

    final_img = Image.alpha_composite(img, overlay).convert("RGB")
    final_img.save(str(out_path), format="JPEG", quality=92, optimize=True)


def _load_track_audio(
    track: Dict[str, Any],
    *,
    owner_user_id: Optional[str],
    tmp_dir: Path,
    render_id: str,
    idx: int,
) -> AudioSegment:
    audio_url = str(track.get("audio_url") or "").strip()
    if audio_url:
        if audio_url.startswith("/static/output/"):
            p = _resolve_audio_path(audio_url, owner_user_id=owner_user_id)
            ext = p.suffix.lstrip(".").lower() or None
            with open(p, "rb") as f:
                return AudioSegment.from_file(f, format=ext)
        if audio_url.startswith("https://"):
            ok, status_code, reason = validate_user_owned_r2_url(
                audio_url,
                user_id=owner_user_id,
                allow_local_offline=False,
            )
            if not ok:
                raise PermissionError(reason) if status_code == 403 else ValueError(reason)
            resp = requests.get(audio_url, timeout=30)
            if resp.status_code >= 400 or not resp.content:
                raise ValueError(f"Could not fetch staged R2 track audio (HTTP {resp.status_code}).")
            tmp_track = tmp_dir / f"_tmp_comp_src_{render_id}_{idx}.mp3"
            try:
                tmp_track.write_bytes(resp.content)
                return AudioSegment.from_file(str(tmp_track))
            finally:
                tmp_track.unlink(missing_ok=True)
    raise ValueError(f"Track {idx + 1} ('{track.get('title') or 'Untitled'}') does not have a staged audio_url yet.")


def export_compilation_mp4(
    *,
    tracks: List[Dict[str, Any]],
    compilation_title: str = "Mehfil Midnight Shayari Compilation",
    bg_preset: str = "rain_parchment",
    custom_bg_data_url: str = "",
    soundscape_id: str = "none",
    bgm_volume: float = 0.16,
    pause_ms: int = 2800,
    owner_user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Stitches 1..20 Poetry tracks into a 16:9 (1920x1080) horizontal H.264/AAC MP4 compilation
    with 2.5s-3.5s pauses, gentle fades, continuous optional BGM, chapter timestamps, and cover JPEG.
    """
    if not tracks or not isinstance(tracks, list):
        raise ValueError("At least 1 track is required to build a compilation.")
    if len(tracks) > 20:
        raise ValueError("A compilation supports at most 20 tracks per render.")

    ffmpeg_bin = FFMPEG_PATH or shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise FileNotFoundError("FFmpeg binary not found.")

    clamped_pause_ms = max(2500, min(3500, int(pause_ms or 2800)))
    render_id = uuid.uuid4().hex[:10]
    tmp_files: List[Path] = []
    slide_paths: List[Tuple[Path, float]] = []
    chapters: List[Dict[str, Any]] = []

    try:
        custom_bg_img = _load_custom_16x9_bg(custom_bg_data_url) if custom_bg_data_url else None

        combined_voice = AudioSegment.silent(duration=0, frame_rate=44100).set_channels(2)
        cursor_ms = 0
        total_n = len(tracks)

        for idx, tr in enumerate(tracks):
            raw_seg = _load_track_audio(
                tr,
                owner_user_id=owner_user_id,
                tmp_dir=EXPORTS_DIR,
                render_id=render_id,
                idx=idx,
            )
            seg = raw_seg.set_frame_rate(44100).set_channels(2)
            # Gentle peak normalization (-1.5 dBFS headroom) and smooth cross-edges
            if seg.max_dBFS != float("-inf") and seg.max_dBFS > -2.0:
                seg = seg.apply_gain(-2.0 - seg.max_dBFS)
            elif seg.max_dBFS != float("-inf") and seg.max_dBFS < -12.0:
                seg = seg.apply_gain(min(9.0, -4.0 - seg.max_dBFS))
            seg = seg.fade_in(min(120, max(20, len(seg) // 10))).fade_out(min(180, max(30, len(seg) // 8)))

            start_sec = round(cursor_ms / 1000.0, 2)
            tr_title = str(tr.get("title") or "").strip()
            if not tr_title:
                first_line = next((ln.strip() for ln in str(tr.get("script_text") or "").splitlines() if ln.strip()), "")
                tr_title = first_line[:48] or f"Kalam {idx + 1}"

            slide_path = EXPORTS_DIR / f"_tmp_comp_slide_{render_id}_{idx}.jpg"
            tmp_files.append(slide_path)
            _render_compilation_slide(
                out_path=slide_path,
                track_index=idx,
                total_tracks=total_n,
                compilation_title=compilation_title,
                track_title=tr_title,
                script_text=str(tr.get("script_text") or ""),
                bg_preset=bg_preset,
                custom_bg_img=custom_bg_img,
            )

            combined_voice += seg
            seg_dur_ms = len(seg)
            if idx < total_n - 1:
                combined_voice += AudioSegment.silent(duration=clamped_pause_ms, frame_rate=44100).set_channels(2)
                seg_dur_ms += clamped_pause_ms
            else:
                # 1.2s gentle outro tail
                outro_ms = 1200
                combined_voice += AudioSegment.silent(duration=outro_ms, frame_rate=44100).set_channels(2)
                seg_dur_ms += outro_ms

            chapters.append({
                "index": idx + 1,
                "start_sec": start_sec,
                "duration_sec": round(seg_dur_ms / 1000.0, 2),
                "title": tr_title,
                "bucket": str(tr.get("bucket") or ""),
            })
            slide_paths.append((slide_path, seg_dur_ms / 1000.0))
            cursor_ms += seg_dur_ms

        total_ms = len(combined_voice)
        if total_ms < 500:
            raise ValueError("Compilation total duration is too short.")

        # Optional continuous ambient soundscape bed
        clean_bgm_id = re.sub(r"[^a-zA-Z0-9_-]", "", (soundscape_id or "none").strip())
        if clean_bgm_id and clean_bgm_id != "none":
            bgm_cand = ASSETS_DIR / "bgm" / f"{clean_bgm_id}.mp3"
            if bgm_cand.is_file():
                bgm_raw = AudioSegment.from_file(str(bgm_cand)).set_frame_rate(44100).set_channels(2)
                if len(bgm_raw) > 500:
                    repeats = max(1, math.ceil(total_ms / len(bgm_raw)))
                    bgm_loop = (bgm_raw * repeats)[:total_ms]
                    vol = max(0.04, min(0.45, float(bgm_volume or 0.16)))
                    gain_db = 20.0 * math.log10(vol) - 6.0
                    bgm_loop = bgm_loop.apply_gain(gain_db).fade_in(1500).fade_out(2000)
                    combined_voice = combined_voice.overlay(bgm_loop)

        stitched_audio_path = EXPORTS_DIR / f"_tmp_comp_audio_{render_id}.wav"
        tmp_files.append(stitched_audio_path)
        combined_voice.export(str(stitched_audio_path), format="wav")

        concat_txt_path = EXPORTS_DIR / f"_tmp_comp_concat_{render_id}.txt"
        tmp_files.append(concat_txt_path)
        concat_lines: List[str] = ["ffconcat version 1.0"]
        for sp, dur_sec in slide_paths:
            safe_p = str(sp.resolve()).replace("\\", "/").replace("'", r"\'")
            concat_lines.append(f"file '{safe_p}'")
            concat_lines.append(f"duration {dur_sec:.3f}")
        last_safe = str(slide_paths[-1][0].resolve()).replace("\\", "/").replace("'", r"\'")
        concat_lines.append(f"file '{last_safe}'")
        concat_txt_path.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

        out_internal_name = f"compilation_{render_id}.mp4"
        out_path = OUTPUT_STATIC_DIR / out_internal_name
        cover_internal_name = f"compilation_cover_{render_id}.jpg"
        cover_path = OUTPUT_STATIC_DIR / cover_internal_name
        shutil.copy2(str(slide_paths[0][0]), str(cover_path))

        cmd = [
            ffmpeg_bin,
            "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", str(concat_txt_path),
            "-i", str(stitched_audio_path),
            "-vf", "fps=24,scale=1920:1080:flags=lanczos,format=yuv420p",
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-preset", "superfast",
            "-crf", "23",
            "-tune", "stillimage",
            "-threads", "0",
            "-g", "48",
            "-force_key_frames", "expr:eq(n,0)",
            "-c:a", "aac",
            "-b:a", "160k",
            "-ac", "2",
            "-ar", "44100",
            "-movflags", "+faststart",
            "-shortest",
            str(out_path),
        ]

        t0 = time.perf_counter()
        proc = subprocess.run(cmd, capture_output=True, text=True)
        elapsed = time.perf_counter() - t0
        if proc.returncode != 0 or not out_path.is_file() or out_path.stat().st_size < 1000:
            err_tail = (proc.stderr or "").strip()[-400:]
            raise RuntimeError(f"FFmpeg 16:9 compilation encode failed (rc={proc.returncode}): {err_tail}")

        ts_label = time.strftime("%Y%m%d_%H%M%S")
        ts_ms = int(time.time() * 1000)
        size_bytes = out_path.stat().st_size
        chapters_text = format_youtube_chapters(chapters)
        friendly_name = f"mehfil_compilation_{ts_label}.mp4"

        return {
            "success": True,
            "compilation_url": f"/static/output/{out_internal_name}?v={ts_ms}",
            "download_url": f"/api/download/{out_internal_name}?name={friendly_name}",
            "filename": friendly_name,
            "cover_url": f"/static/output/{cover_internal_name}?v={ts_ms}",
            "cover_filename": f"mehfil_compilation_cover_{ts_label}.jpg",
            "duration_sec": round(total_ms / 1000.0, 2),
            "file_size_bytes": size_bytes,
            "track_count": total_n,
            "chapters": chapters,
            "chapters_text": chapters_text,
            "render_time_sec": round(elapsed, 2),
        }
    finally:
        for p in tmp_files:
            try:
                p.unlink(missing_ok=True)
            except Exception:
                pass
