"""
Mehfil Voice Studio - CPU-Only Dry-Vocal Reference Sample Cleaner (T6)
======================================================================
Runs strictly inside `tempfile.TemporaryDirectory()` with zero heavyweight ML
imports (`COLD_START_HEAVY` safe) and zero `ffprobe` calls:
  1. High-pass filter (`85 Hz`) to strip fan, AC & mic handling rumble.
  2. Narrow India mains-hum notch cuts at `50 Hz`, `100 Hz`, and `150 Hz`.
  3. Neural RNNoise (`arnndn`) when both FFmpeg filter support and a compact
     `.rnnn` model file are present, automatically falling back cleanly to
     conservative adaptive `afftdn=nr=12:nf=-40:tn=1` when unavailable.
  4. Leading & trailing silence trim (`silenceremove`) + gentle noise gate (`agate`).
  5. Subtle low-mid de-mud (`300 Hz -1.2 dB`), consonant clarity (`3200 Hz +1.2 dB`),
     gentle studio compressor (`acompressor`), and `loudnorm=I=-16:TP=-1.5:LRA=7`
     placed LAST with explicit `-ar 48000` (preventing 192 kHz upsampling bloat).
"""

from __future__ import annotations

import array
import math
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from backend.config import BASE_DIR, FFMPEG_PATH

MAX_VOICE_UPLOAD_BYTES = int(3.5 * 1024 * 1024)  # 3.5 MB Vercel-safe payload limit
_RNNOISE_ASSETS_DIR = BASE_DIR / "backend" / "assets" / "rnnoise"
_FFMPEG_FILTER_CACHE: Dict[str, bool] = {}


def detect_ffmpeg_filter(ffmpeg_bin: Optional[str], filter_name: str) -> bool:
    """Checks at runtime whether the active FFmpeg binary supports a named audio filter."""
    bin_path = str(ffmpeg_bin or FFMPEG_PATH or "ffmpeg")
    cache_key = f"{bin_path}|{filter_name}"
    if cache_key in _FFMPEG_FILTER_CACHE:
        return _FFMPEG_FILTER_CACHE[cache_key]
    supported = False
    try:
        proc = subprocess.run(
            [bin_path, "-hide_banner", "-filters"],
            capture_output=True,
            text=True,
            timeout=6,
        )
        txt = (proc.stdout or "") + "\n" + (proc.stderr or "")
        supported = bool(re.search(rf"\b{re.escape(filter_name)}\b", txt))
    except Exception:
        supported = False
    _FFMPEG_FILTER_CACHE[cache_key] = supported
    return supported


def _find_rnnoise_model_path() -> Optional[Path]:
    """Finds a compact bundled `.rnnn` speech model (<= 512 KB) if present."""
    preferred = _RNNOISE_ASSETS_DIR / "bd.rnnn"
    if preferred.is_file() and 1024 <= preferred.stat().st_size <= 512 * 1024:
        return preferred
    if _RNNOISE_ASSETS_DIR.is_dir():
        for cand in sorted(_RNNOISE_ASSETS_DIR.glob("*.rnnn")):
            try:
                if cand.is_file() and 1024 <= cand.stat().st_size <= 512 * 1024:
                    return cand
            except Exception:
                continue
    return None


def _measure_pcm_stats_and_pitch(ffmpeg_bin: str, audio_path: Path) -> Tuple[float, float, int]:
    """
    Measures mono duration (sec), RMS loudness (dBFS), and lightweight estimated
    speaking pitch offset (`-4`..`+4` Hz adjustment vs gender baseline) using pure-Python
    PCM analysis (ZERO numpy/scipy/ffprobe).
    """
    proc = subprocess.run(
        [
            ffmpeg_bin, "-y", "-v", "error",
            "-i", str(audio_path),
            "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", "-f", "s16le", "pipe:1",
        ],
        capture_output=True,
        timeout=25,
    )
    pcm = proc.stdout or b""
    sample_rate = 16000
    n_samples = len(pcm) // 2
    if proc.returncode != 0 or n_samples < 800:
        return 0.0, -60.0, 0

    dur_sec = round(n_samples / float(sample_rate), 2)
    samples = array.array("h")
    samples.frombytes(pcm[: n_samples * 2])

    sq_sum = 0.0
    for s in samples:
        sq_sum += s * s
    rms = math.sqrt(sq_sum / max(1, n_samples)) / 32768.0
    dbfs = round(20.0 * math.log10(max(1e-6, rms)), 1)

    # Lightweight zero-crossing rate on voiced frames to estimate tonal brightness -> subtle pitch trim
    zcr_rates = []
    win = 400  # 25 ms at 16 kHz
    step = 400
    for start in range(0, min(len(samples) - win, sample_rate * 20), step):
        frame = samples[start: start + win]
        frame_rms = math.sqrt(sum(v * v for v in frame) / float(win)) / 32768.0
        if frame_rms < 0.025:
            continue
        crossings = 0
        prev = frame[0]
        for cur in frame[1:]:
            if (prev < 0 <= cur) or (prev >= 0 > cur):
                crossings += 1
            prev = cur
        zcr_rates.append(crossings * (sample_rate / float(win)))

    pitch_trim = 0
    if zcr_rates:
        zcr_rates.sort()
        med_zcr = zcr_rates[len(zcr_rates) // 2]
        if med_zcr < 420:
            pitch_trim = -2
        elif med_zcr < 650:
            pitch_trim = -1
        elif med_zcr > 1350:
            pitch_trim = 2
        elif med_zcr > 1050:
            pitch_trim = 1

    return dur_sec, dbfs, pitch_trim


def build_dry_clean_filtergraph(ffmpeg_bin: str) -> Tuple[str, str]:
    """
    Constructs the CPU-fast zero-noise dry-vocal filtergraph and returns `(filtergraph, denoiser_used)`.
    """
    arnndn_ok = detect_ffmpeg_filter(ffmpeg_bin, "arnndn")
    rnnn_model = _find_rnnoise_model_path() if arnndn_ok else None
    if rnnn_model is not None:
        safe_model_path = str(rnnn_model).replace("\\", "/").replace(":", "\\:")
        denoiser_filter = f"arnndn=m='{safe_model_path}'"
        denoiser_used = f"arnndn ({rnnn_model.name})"
    elif detect_ffmpeg_filter(ffmpeg_bin, "afftdn"):
        denoiser_filter = "afftdn=nr=12:nf=-40:tn=1"
        denoiser_used = "afftdn (fallback)"
    else:
        denoiser_filter = "anlmdn=s=0.002"
        denoiser_used = "anlmdn (fallback)"

    trim_silence = (
        "silenceremove=start_periods=1:start_duration=0.08:start_threshold=-42dB:detection=peak,"
        "areverse,"
        "silenceremove=start_periods=1:start_duration=0.08:start_threshold=-42dB:detection=peak,"
        "areverse"
    )

    af = ",".join([
        "highpass=f=85",
        "bandreject=f=50:width_type=h:w=8",
        "bandreject=f=100:width_type=h:w=10",
        "bandreject=f=150:width_type=h:w=12",
        denoiser_filter,
        trim_silence,
        "agate=threshold=-42dB:ratio=2.5:attack=10:release=140",
        "equalizer=f=300:width_type=o:width=1.0:g=-1.2",
        "equalizer=f=3200:width_type=o:width=1.2:g=1.2",
        "acompressor=threshold=-20dB:ratio=2.2:attack=12:release=160:makeup=1.5",
        "loudnorm=I=-16:TP=-1.5:LRA=7",
    ])
    return af, denoiser_used


def clean_voice_sample_dry(
    raw_bytes: bytes,
    *,
    src_ext: str = ".webm",
    ext: Optional[str] = None,
    filename: Optional[str] = None,
    ffmpeg_bin: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Processes uploaded/recorded reference audio strictly inside `tempfile.TemporaryDirectory()`
    and returns crisp mono dry MP3 (`192k`, `48 kHz`) + original normalized metadata,
    with ZERO permanent disk side-effects outside caller storage.
    """
    if not raw_bytes or len(raw_bytes) < 512:
        raise ValueError("Uploaded voice sample is empty or too short.")

    bin_path = str(ffmpeg_bin or FFMPEG_PATH or "ffmpeg")
    inferred_ext = Path(str(filename or "")).suffix if filename else ""
    clean_ext = str(ext or inferred_ext or src_ext or ".webm").strip().lower()
    if not clean_ext.startswith("."):
        clean_ext = f".{clean_ext}"

    with tempfile.TemporaryDirectory(prefix="mehfil_clean_voice_") as tmp_str:
        tmp_dir = Path(tmp_str)
        in_path = tmp_dir / f"raw_input{clean_ext}"
        in_path.write_bytes(raw_bytes)

        orig_dur, orig_dbfs, est_pitch_trim = _measure_pcm_stats_and_pitch(bin_path, in_path)
        af, denoiser_used = build_dry_clean_filtergraph(bin_path)

        dry_mp3 = tmp_dir / "cleaned_dry.mp3"
        proc = subprocess.run(
            [
                bin_path, "-y", "-v", "error",
                "-i", str(in_path),
                "-vn", "-sn", "-dn",
                "-af", af,
                "-ar", "48000",
                "-ac", "1",
                "-c:a", "libmp3lame",
                "-b:a", "192k",
                str(dry_mp3),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if proc.returncode != 0 or not dry_mp3.is_file() or dry_mp3.stat().st_size < 1000:
            err_tail = (proc.stderr or "").strip()[-320:]
            raise RuntimeError(f"Dry vocal cleanup failed: {err_tail or 'ffmpeg error'}")

        dry_wav = tmp_dir / "cleaned_dry_48k.wav"
        wav_proc = subprocess.run(
            [
                bin_path, "-y", "-v", "error",
                "-i", str(dry_mp3),
                "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le",
                str(dry_wav),
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        dry_dur, dry_dbfs, _ = _measure_pcm_stats_and_pitch(bin_path, dry_mp3)

        orig_mp3 = tmp_dir / "orig_preview.mp3"
        orig_proc = subprocess.run(
            [
                bin_path, "-y", "-v", "error",
                "-i", str(in_path),
                "-vn", "-ar", "44100", "-ac", "1", "-c:a", "libmp3lame", "-b:a", "128k",
                str(orig_mp3),
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )

        clean_bytes = dry_mp3.read_bytes()
        clean_wav_bytes = dry_wav.read_bytes() if (wav_proc.returncode == 0 and dry_wav.is_file()) else b""
        orig_preview_bytes = orig_mp3.read_bytes() if (orig_proc.returncode == 0 and orig_mp3.is_file()) else raw_bytes
        orig_preview_mime = "audio/mpeg" if (orig_proc.returncode == 0 and orig_mp3.is_file()) else {
            ".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4",
            ".ogg": "audio/ogg", ".flac": "audio/flac", ".aac": "audio/aac", ".webm": "audio/webm",
        }.get(clean_ext, "audio/mpeg")

        dur = dry_dur or orig_dur
        if dur < 1.5:
            quality_score = 48
        elif dur < 5.0:
            quality_score = 68
        elif dur < 8.0:
            quality_score = 80
        else:
            quality_score = 92 if -20.0 <= dry_dbfs <= -12.0 else 86

        return {
            "cleaned_mp3_bytes": clean_bytes,
            "dry_mp3_bytes": clean_bytes,
            "cleaned_wav_bytes": clean_wav_bytes,
            "original_preview_bytes": orig_preview_bytes,
            "original_preview_mime": orig_preview_mime,
            "denoiser_used": denoiser_used,
            "sample_rate": 48000,
            "channels": 1,
            "duration_sec": round(dur, 2),
            "original_duration_sec": round(orig_dur, 2),
            "cleaned_dbfs": dry_dbfs,
            "original_dbfs": orig_dbfs,
            "estimated_pitch_offset": est_pitch_trim,
            "quality_score": quality_score,
            "quality_report": {
                "score": quality_score,
                "duration_sec": round(dur, 2),
                "denoiser_used": denoiser_used,
                "sample_rate_hz": 48000,
                "target_lufs": -16.0,
                "cleaned_dbfs": dry_dbfs,
                "tips": [
                    f"Cleaned via {denoiser_used} + 50/100/150 Hz hum cut + 48 kHz dry master"
                ],
            },
        }
