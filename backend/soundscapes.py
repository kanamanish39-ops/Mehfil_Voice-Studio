import os
import io
import math
import random
import subprocess
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
import numpy as np
from scipy import signal
from pydub import AudioSegment
from pydub.silence import detect_nonsilent

from backend.config import setup_ffmpeg, BASE_DIR, FFMPEG_PATH
from backend.bgm_generator import BGM_DIR, generate_all_soundscapes, master_to_lufs

setup_ffmpeg()

# Cached seamless loop geometry keyed by (resolved_path, mtime_ns, size_bytes)
_BGM_LOOP_CACHE: Dict[Tuple[str, int, int], Tuple[int, int, int, int, float]] = {}

# Curated Poetic Background Soundscapes + None
SOUNDSCAPE_CATALOG: List[Dict[str, Any]] = [
    {
        "id": "none",
        "name": "No Music",
        "hindi_name": "बिना संगीत (A Cappella)",
        "icon": "🔇",
        "filename": "",
        "description": "Zero background music (pure vocal recitation only)",
        "default_volume_pct": 0
    },
    {
        "id": "khamoshi",
        "name": "khamoshi",
        "hindi_name": "khamoshi",
        "icon": "🌫️",
        "filename": "khamoshi.mp3",
        "description": "khamoshi background soundscape",
        "default_volume_pct": 45
    },
    {
        "id": "rain-and-tears",
        "name": "rain-and-tears",
        "hindi_name": "rain-and-tears",
        "icon": "🌧️",
        "filename": "rain-and-tears.mp3",
        "description": "rain-and-tears background soundscape",
        "default_volume_pct": 45
    },
    {
        "id": "real_shayari",
        "name": "Real Shayari",
        "hindi_name": "Real Shayari",
        "icon": "🎙️",
        "filename": "Real Shayari.mp3",
        "description": "Real Shayari background soundscape",
        "default_volume_pct": 45
    },
    {
        "id": "sad_piano",
        "name": "Sad Piano",
        "hindi_name": "Sad Piano",
        "icon": "🎹",
        "filename": "Sad Piano.mp3",
        "description": "Sad Piano background soundscape",
        "default_volume_pct": 45
    },
    {
        "id": "sad-lofi",
        "name": "sad-lofi",
        "hindi_name": "sad-lofi",
        "icon": "🎧",
        "filename": "sad-lofi.mp3",
        "description": "sad-lofi background soundscape",
        "default_volume_pct": 45
    },
    {
        "id": "when-it-rains",
        "name": "when-it-rains",
        "hindi_name": "when-it-rains",
        "icon": "☔",
        "filename": "when-it-rains.mp3",
        "description": "when-it-rains background soundscape",
        "default_volume_pct": 45
    },
    {
        "id": "bansuri_flute",
        "name": "Bansuri Flute",
        "hindi_name": "🪈 बाँसुरी (Bansuri Flute)",
        "icon": "🪈",
        "filename": "bansuri_flute.mp3",
        "description": "Soulful classical bamboo flute in slow Raga Yaman/Bhupali",
        "default_volume_pct": 45
    },
    {
        "id": "acoustic_guitar",
        "name": "Acoustic Guitar",
        "hindi_name": "विंटेज अकूस्टिक गिटार",
        "icon": "🎸",
        "filename": "acoustic_guitar.mp3",
        "description": "Pure, warm fingerpicked acoustic guitar arpeggios",
        "default_volume_pct": 45
    },
    {
        "id": "mehfil_piano",
        "name": "Soft Mehfil Piano",
        "hindi_name": "महफ़िल फेल्ट पियानो",
        "icon": "🎹",
        "filename": "mehfil_piano.mp3",
        "description": "Warm, intimate felt-piano chords in D-minor progression",
        "default_volume_pct": 45
    },
    {
        "id": "sitar_tanpura",
        "name": "Sad Sitar",
        "hindi_name": "दर्द सितार आलाप",
        "icon": "🪕",
        "filename": "sitar_tanpura.mp3",
        "description": "Soulful, melancholic solo Sitar phrases in Raga Bhairavi (pure Sitar, no Tanpura)",
        "default_volume_pct": 45
    }
]

# Backward Compatibility Alias Mapping
SOUNDSCAPE_ALIASES: Dict[str, str] = {
    "khamoshi.mp3": "khamoshi",
    "rain-and-tears.mp3": "rain-and-tears",
    "real shayari": "real_shayari",
    "real shayari.mp3": "real_shayari",
    "real-shayari": "real_shayari",
    "sad piano": "sad_piano",
    "sad piano.mp3": "sad_piano",
    "sad-piano": "sad_piano",
    "sad-lofi.mp3": "sad-lofi",
    "when-it-rains.mp3": "when-it-rains",
    "guitar_vinyl": "acoustic_guitar",
    "tanpura_mehfil": "sitar_tanpura",
    "sad_sitar": "sitar_tanpura",
    "rain_night": "khamoshi",
    "midnight_rain": "khamoshi",
    "bansuri": "bansuri_flute",
    "bansuri_night": "bansuri_flute",
    "bansuri_flute.mp3": "bansuri_flute",
    "dard_sarangi": "khamoshi",
    "santoor_twilight": "khamoshi",
    "default": "khamoshi"
}


def resolve_soundscape_id(soundscape_id: Optional[str]) -> str:
    """Resolves legacy IDs or aliases into active canonical soundscape IDs."""
    if not soundscape_id:
        return "khamoshi"
    s_low = soundscape_id.strip().lower()
    if s_low in [s["id"] for s in SOUNDSCAPE_CATALOG]:
        return s_low
    if s_low in SOUNDSCAPE_ALIASES:
        return SOUNDSCAPE_ALIASES[s_low]
    if s_low.startswith("custom_"):
        return s_low
    return "khamoshi"


def calculate_bgm_gain_db(volume_pct: float) -> float:
    """
    Calibrated slider-to-dB curve relative to active spoken voice RMS (~ -14 dBFS):
    - 0%   -> Mute (-80.0 dB)
    - 10%  -> -19.0 dB below voice (whisper bed)
    - 25%  -> -12.5 dB below voice (soft subtle accompaniment)
    - 45%  -> -7.5 dB below voice (clear, warm poetic bed - Studio Default)
    - 75%  -> -3.2 dB below voice (rich cinematic presence)
    - 100% -> +0.0 dB equal to voice RMS (full foreground music; ducks -4.5dB under speech)
    """
    if volume_pct <= 0:
        return -80.0
    pcts = [0.0, 5.0, 10.0, 25.0, 45.0, 60.0, 75.0, 90.0, 100.0]
    gains = [-80.0, -25.0, -19.0, -12.5, -7.5, -5.0, -3.2, -1.4, 0.0]
    return float(np.interp(volume_pct, pcts, gains))


def ensure_default_soundscapes(force: bool = False):
    """Generates and masters all 7 default soundscapes in assets/bgm/ if missing."""
    generate_all_soundscapes(force=force)


def get_available_soundscapes() -> List[Dict[str, Any]]:
    """Returns curated list of soundscapes + any user custom files discovered in assets/bgm/."""
    result = []
    seen_files = set()

    for item in SOUNDSCAPE_CATALOG:
        entry = item.copy()
        if entry["id"] == "none":
            entry["exists"] = True
            entry["size_bytes"] = 0
            result.append(entry)
            continue

        file_path = BGM_DIR / item["filename"]
        entry["exists"] = file_path.exists()
        entry["size_bytes"] = file_path.stat().st_size if file_path.exists() else 0
        result.append(entry)
        seen_files.add(item["filename"].lower())

    # Scan for custom user-added .mp3 and .wav files
    if BGM_DIR.exists():
        for custom_file in sorted(BGM_DIR.iterdir()):
            if custom_file.is_file() and custom_file.name.lower() not in seen_files:
                ext = custom_file.suffix.lower()
                if ext in [".mp3", ".wav"]:
                    clean_title = custom_file.stem.replace("_", " ").title()
                    result.append({
                        "id": f"custom_{custom_file.stem}",
                        "name": f"{clean_title} (Custom)",
                        "hindi_name": clean_title,
                        "icon": "🎶",
                        "filename": custom_file.name,
                        "description": f"User audio in assets/bgm/{custom_file.name}",
                        "default_volume_pct": 45,
                        "exists": True,
                        "is_custom": True,
                        "size_bytes": custom_file.stat().st_size
                    })

    return result


def _soft_limit_float_array(arr: np.ndarray, threshold: float = 0.90) -> np.ndarray:
    """Applies transparent soft-knee limiting above threshold without reducing overall track loudness."""
    abs_x = np.abs(arr)
    return np.where(
        abs_x > threshold,
        np.sign(arr) * (threshold + (0.98 - threshold) * np.tanh((abs_x - threshold) / 0.18)),
        arr
    )


def _numpy_to_audiosegment(left: np.ndarray, right: np.ndarray, sr: int = 44100) -> AudioSegment:
    """Safely converts stereo float32 arrays into a 16-bit PCM AudioSegment with soft-knee limiting."""
    left = _soft_limit_float_array(left)
    right = _soft_limit_float_array(right)

    left_i16 = (np.clip(left, -1.0, 1.0) * 32767.0).astype(np.int16)
    right_i16 = (np.clip(right, -1.0, 1.0) * 32767.0).astype(np.int16)

    stereo = np.empty((len(left_i16) * 2,), dtype=np.int16)
    stereo[0::2] = left_i16
    stereo[1::2] = right_i16

    return AudioSegment(
        stereo.tobytes(),
        frame_rate=sr,
        sample_width=2,
        channels=2
    )


def _analyze_bgm_loop_geometry(
    left: np.ndarray,
    right: np.ndarray,
    sr: int = 44100,
    cache_key: Optional[Tuple[str, int, int]] = None,
) -> Tuple[int, int, int, int, float]:
    """
    Analyzes a background track to find dead-air edge trims and the most musical,
    beat- and harmony-aligned loop seam (lead_idx, loop_start, loop_end, xf_samples, score).
    """
    if cache_key is not None and cache_key in _BGM_LOOP_CACHE:
        return _BGM_LOOP_CACHE[cache_key]

    n_samples = min(len(left), len(right))
    if n_samples <= sr * 2:
        geom = (0, 0, max(1, n_samples), max(1, min(int(0.25 * sr), n_samples // 4)), 1.0)
        if cache_key is not None:
            _BGM_LOOP_CACHE[cache_key] = geom
        return geom

    l_sub = left[:n_samples]
    r_sub = right[:n_samples]
    mono = 0.5 * (l_sub + r_sub)
    peak_env = np.maximum(np.abs(l_sub), np.abs(r_sub))

    # Trim dead leading/trailing silence (< -42 dB) so loops never drop into encoder padding
    win = max(64, int(0.01 * sr))
    rms = np.sqrt(np.convolve(peak_env ** 2, np.ones(win, dtype=np.float32) / win, mode="same") + 1e-12)
    nz = np.where(rms > 10.0 ** (-42.0 / 20.0))[0]
    lead_idx = int(nz[0]) if len(nz) else 0
    trail_idx = int(nz[-1]) + 1 if len(nz) else n_samples

    # Also trim baked-in trailing fade-outs (>14 dB below body median) before looping back up
    if trail_idx > lead_idx + int(4 * sr):
        body_med_db = 20.0 * math.log10(float(np.median(rms[lead_idx:trail_idx])) + 1e-12)
        nz_loud = np.where(rms[:trail_idx] > 10.0 ** ((body_med_db - 14.0) / 20.0))[0]
        if len(nz_loud) and int(nz_loud[-1]) > lead_idx + int(3 * sr):
            trail_idx = min(trail_idx, int(nz_loud[-1]) + 1)

    body_len = trail_idx - lead_idx
    if body_len < int(4.5 * sr):
        xf_s = min(0.8, (body_len / sr) * 0.2)
        xf_samples = max(1, min(int(xf_s * sr), body_len // 4))
        geom = (lead_idx, lead_idx, trail_idx, xf_samples, 0.5)
        if cache_key is not None:
            _BGM_LOOP_CACHE[cache_key] = geom
        return geom

    lead_s = lead_idx / sr
    trail_s = trail_idx / sr
    body_s = body_len / sr

    # Fast 8x downsampled STFT + onset flux matching for phase-safe beat/chord loop alignment
    mono_ds = signal.resample_poly(mono, 1, 8)
    sr_ds = sr / 8.0
    _, t_bins, Z = signal.stft(mono_ds, fs=sr_ds, nperseg=1024, noverlap=896)
    hop_s = float(t_bins[1] - t_bins[0]) if len(t_bins) > 1 else (128.0 / sr_ds)
    mag = np.log1p(np.abs(Z[:320, :]))
    mag_norm = mag / (np.linalg.norm(mag, axis=0, keepdims=True) + 1e-9)
    e_curve = np.sum(np.abs(Z[:320, :]), axis=0)
    onset = np.concatenate([[0.0], np.maximum(0.0, np.diff(np.log1p(e_curve)))])

    xf_s = min(3.2, max(0.5, body_s * 0.14))
    xf_f = max(4, int(xf_s / hop_s))

    h_start_f = int(lead_s / hop_s)
    h_max_s = lead_s + min(2.5, body_s * 0.15)
    h_max_f = min(int(h_max_s / hop_s), mag_norm.shape[1] - xf_f - 1)
    t_min_s = max(h_max_s + xf_s + 2.0, trail_s - min(5.0, body_s * 0.25))
    t_min_end_f = int(t_min_s / hop_s)
    t_max_end_f = min(mag_norm.shape[1] - 1, int(trail_s / hop_s))

    best: Optional[Tuple[float, int, int]] = None
    for h_f in range(h_start_f, max(h_start_f + 1, h_max_f + 1), 2):
        B = mag_norm[:, h_f:h_f + xf_f]
        oB = onset[h_f:h_f + xf_f]
        noB = float(np.linalg.norm(oB)) + 1e-9
        eB = float(np.mean(e_curve[h_f:h_f + xf_f]))
        for t_end_f in range(t_min_end_f, t_max_end_f + 1, 2):
            t_st_f = t_end_f - xf_f
            if t_st_f <= h_f + xf_f:
                continue
            A = mag_norm[:, t_st_f:t_end_f]
            sim = float(np.mean(np.sum(A * B, axis=0)))
            oA = onset[t_st_f:t_end_f]
            o_corr = float(np.dot(oA, oB) / ((float(np.linalg.norm(oA)) + 1e-9) * noB))
            eA = float(np.mean(e_curve[t_st_f:t_end_f]))
            e_ratio = min(eA, eB) / (max(eA, eB) + 1e-9)
            score = 0.55 * sim + 0.25 * o_corr + 0.20 * e_ratio
            if best is None or score > best[0]:
                best = (score, h_f, t_end_f)

    xf_samples = int(round(xf_s * sr))
    if best is None:
        loop_start = lead_idx
        loop_end = trail_idx
        xf_samples = min(xf_samples, max(1, (loop_end - loop_start) // 4))
        score_val = 0.5
    else:
        score_val = float(best[0])
        loop_start = max(lead_idx, min(trail_idx - 2 * xf_samples - 1, int(round(best[1] * hop_s * sr))))
        loop_end = max(loop_start + 2 * xf_samples + sr, min(trail_idx, int(round(best[2] * hop_s * sr))))
        loop_end = min(n_samples, loop_end)

    geom = (lead_idx, loop_start, loop_end, xf_samples, round(score_val, 3))
    if cache_key is not None:
        _BGM_LOOP_CACHE[cache_key] = geom
    return geom


def build_seamless_bgm_bed(
    left: np.ndarray,
    right: np.ndarray,
    total_samples: int,
    sr: int = 44100,
    cache_key: Optional[Tuple[str, int, int]] = None,
) -> Tuple[np.ndarray, np.ndarray, Dict[str, Any]]:
    """
    Constructs a continuous, distortion-free stereo BGM bed of exact `total_samples` length.
    Uses equal-power sin/cos crossfades across beat/chord-aligned loop seams so long
    recitations flow smoothly without pauses, clicks, or abrupt restarts.
    """
    lead_idx, loop_start, loop_end, xf, seam_score = _analyze_bgm_loop_geometry(
        left, right, sr=sr, cache_key=cache_key
    )
    meta = {
        "lead_trim_ms": round((lead_idx / sr) * 1000.0, 1),
        "loop_start_sec": round(loop_start / sr, 2),
        "loop_end_sec": round(loop_end / sr, 2),
        "crossfade_sec": round(xf / sr, 2),
        "loop_period_sec": round((loop_end - loop_start - xf) / sr, 2),
        "loop_seam_score": seam_score,
        "loop_seams_crossed": 0,
    }

    if total_samples <= (loop_end - lead_idx):
        return (
            left[lead_idx:lead_idx + total_samples].copy(),
            right[lead_idx:lead_idx + total_samples].copy(),
            meta,
        )

    # Interior equal-power points avoid 0/1 endpoint duplication so sample-to-sample steps stay clean
    t = np.linspace(0.0, np.pi / 2.0, xf + 2, dtype=np.float32)[1:-1]
    fade_out = np.cos(t)
    fade_in = np.sin(t)

    first_end = max(lead_idx + 1, loop_end - xf)
    ov_l = left[loop_end - xf:loop_end] * fade_out + left[loop_start:loop_start + xf] * fade_in
    ov_r = right[loop_end - xf:loop_end] * fade_out + right[loop_start:loop_start + xf] * fade_in
    body_l = left[loop_start + xf:loop_end - xf]
    body_r = right[loop_start + xf:loop_end - xf]

    pieces_l = [left[lead_idx:first_end]]
    pieces_r = [right[lead_idx:first_end]]
    cur_len = first_end - lead_idx
    seams = 0

    while cur_len < total_samples:
        pieces_l.append(ov_l)
        pieces_r.append(ov_r)
        cur_len += xf
        seams += 1
        if cur_len >= total_samples:
            break
        if len(body_l) > 0:
            pieces_l.append(body_l)
            pieces_r.append(body_r)
            cur_len += len(body_l)

    meta["loop_seams_crossed"] = seams
    out_l = np.concatenate(pieces_l)[:total_samples].astype(np.float32, copy=False)
    out_r = np.concatenate(pieces_r)[:total_samples].astype(np.float32, copy=False)
    return out_l, out_r, meta


def mix_voice_with_soundscape(
    voice_audio: AudioSegment,
    soundscape_id: Optional[str] = "khamoshi",
    bgm_volume_pct: float = 45.0,
    is_sample: bool = False,
    auto_duck: bool = True,
    duck_db: float = -17.0,
) -> Tuple[AudioSegment, Dict[str, Any]]:
    """
    Applies seamless looping & dynamic auto-ducking BGM mixing:
    - Trims dead BGM encoder air and seamlessly equal-power crossfades repeated cycles
      for continuous musical flow across poems of any length (zero clicks/breaks)
    - Adds poetic intro (1200ms full / 600ms sample) with gentle cosine swell
    - Lingers warmly after the final spoken word and applies a slow perceptual outro fade-out
      (3.5s fade across ~4.6s tail on full recitations / 1.6s fade across ~2.4s tail on samples)
    - Smoothly ducks by `-17.0 dB` (-16 dB to -18 dB zone) during active vocal phrases and
      swells gently back during 2.4s inter-couplet pauses (attack=180ms, release=650ms)
    """
    canonical_id = resolve_soundscape_id(soundscape_id)
    duck_attenuation_db = -abs(float(duck_db)) if duck_db is not None else -17.0
    metadata = {
        "soundscape_id": canonical_id,
        "bgm_volume_pct": bgm_volume_pct,
        "auto_ducking_applied": False,
        "ducking_attenuation_db": round(duck_attenuation_db, 2) if auto_duck else 0.0,
        "is_sample": is_sample
    }

    if canonical_id == "none" or bgm_volume_pct <= 0:
        return voice_audio, metadata

    # Find matching soundscape entry
    target_entry = None
    for item in SOUNDSCAPE_CATALOG:
        if item["id"] == canonical_id:
            target_entry = item
            break

    # If custom file
    bgm_filename = None
    if target_entry and target_entry["filename"]:
        bgm_filename = target_entry["filename"]
        metadata["soundscape_name"] = target_entry["name"]
    elif canonical_id.startswith("custom_"):
        clean_stem = canonical_id.replace("custom_", "")
        for f in BGM_DIR.iterdir():
            if f.stem == clean_stem:
                bgm_filename = f.name
                metadata["soundscape_name"] = f.stem.replace("_", " ").title()
                break

    if not bgm_filename:
        # Fallback to khamoshi
        bgm_filename = "khamoshi.mp3"
        metadata["soundscape_name"] = "khamoshi"

    bgm_path = BGM_DIR / bgm_filename
    if not bgm_path.exists():
        ensure_default_soundscapes()

    if not bgm_path.exists():
        return voice_audio, metadata

    try:
        raw_bgm = AudioSegment.from_file(str(bgm_path))
    except Exception as e:
        print(f"⚠️ Error loading soundscape {bgm_path}: {e}")
        return voice_audio, metadata

    # Ensure 44100Hz Stereo
    sr = 44100
    raw_bgm = raw_bgm.set_frame_rate(sr).set_channels(2)
    voice_audio = voice_audio.set_frame_rate(sr).set_channels(2)

    # Measure active vocal RMS (-45 dB) and true speech end (-48 dB) before adding slow outro
    speech_windows = detect_nonsilent(voice_audio, min_silence_len=120, silence_thresh=-45)
    speech_tail_windows = detect_nonsilent(voice_audio, min_silence_len=180, silence_thresh=-48)
    if speech_tail_windows:
        voice_active_end_ms = max(e_ms for _, e_ms in speech_tail_windows)
    elif speech_windows:
        voice_active_end_ms = max(e_ms for _, e_ms in speech_windows)
    else:
        voice_active_end_ms = len(voice_audio)

    if speech_windows:
        active_speech = AudioSegment.empty()
        for s_ms, e_ms in speech_windows:
            active_speech += voice_audio[s_ms:e_ms]
        voice_active_db = active_speech.dBFS if len(active_speech) > 50 and not math.isinf(active_speech.dBFS) else voice_audio.dBFS
    else:
        voice_active_db = voice_audio.dBFS
    voice_active_db = max(-24.0, min(-8.0, float(voice_active_db if not math.isinf(voice_active_db) else -14.5)))

    existing_tail_ms = max(0, len(voice_audio) - voice_active_end_ms)

    # 1. Poetic padding: Gentle Intro & Slow Post-Recitation Outro
    if is_sample:
        intro_ms = 600
        target_post_speech_ms = 2400
        intro_fade_ms = 500
        outro_fade_ms = 1600
    else:
        intro_ms = 1200
        target_post_speech_ms = 4600
        intro_fade_ms = 1000
        outro_fade_ms = 3500

    outro_ms = max(1000, target_post_speech_ms - existing_tail_ms)
    padded_voice = (
        AudioSegment.silent(duration=intro_ms, frame_rate=sr)
        + voice_audio
        + AudioSegment.silent(duration=outro_ms, frame_rate=sr)
    )
    total_ms = len(padded_voice)
    total_samples = int((total_ms / 1000.0) * sr)

    # 2. Extract stereo arrays from source BGM once & build seamless crossfaded flow for exact poem length
    raw_channels = raw_bgm.split_to_mono()
    raw_left = np.array(raw_channels[0].get_array_of_samples(), dtype=np.float32) / 32768.0
    raw_right = np.array(raw_channels[1].get_array_of_samples(), dtype=np.float32) / 32768.0

    try:
        st = bgm_path.stat()
        cache_key: Optional[Tuple[str, int, int]] = (str(bgm_path.resolve()), st.st_mtime_ns, st.st_size)
    except OSError:
        cache_key = None

    left_samples, right_samples, loop_meta = build_seamless_bgm_bed(
        raw_left, raw_right, total_samples=total_samples, sr=sr, cache_key=cache_key
    )
    actual_samples = min(len(left_samples), len(right_samples), total_samples)
    left_samples = left_samples[:actual_samples]
    right_samples = right_samples[:actual_samples]
    metadata.update(loop_meta)
    metadata["outro_fade_ms"] = outro_fade_ms
    metadata["post_speech_tail_ms"] = existing_tail_ms + outro_ms

    bgm_rms = float(np.sqrt(np.mean(0.5 * (left_samples ** 2 + right_samples ** 2)) + 1e-12))
    bgm_raw_db = max(-32.0, min(-8.0, 20.0 * math.log10(bgm_rms)))

    rel_gain_db = calculate_bgm_gain_db(bgm_volume_pct)
    target_bgm_db = voice_active_db + rel_gain_db
    base_gain_db = max(-45.0, min(10.0, target_bgm_db - bgm_raw_db))
    base_gain = 10.0 ** (base_gain_db / 20.0)
    metadata["voice_active_db"] = round(voice_active_db, 2)
    metadata["bgm_raw_db"] = round(bgm_raw_db, 2)
    metadata["target_bgm_db"] = round(target_bgm_db, 2)
    metadata["base_gain_db"] = round(rel_gain_db, 2)
    metadata["applied_gain_db"] = round(base_gain_db, 2)
    metadata["auto_ducking_applied"] = bool(auto_duck)

    # Musical ducking (-16 dB to -18 dB default: -17.0 dB) during active speech, swelling smoothly in 2.4s pauses
    ducked_gain_db = base_gain_db + duck_attenuation_db if auto_duck else base_gain_db
    ducked_gain = 10.0 ** (ducked_gain_db / 20.0)

    gain_envelope = np.full(actual_samples, base_gain, dtype=np.float32)

    # Detect speech intervals in padded voice
    speech_ranges = detect_nonsilent(padded_voice, min_silence_len=180, silence_thresh=-48)

    attack_samples = int(sr * (180 / 1000.0))   # 180ms smooth attack ramp down into ducking
    release_samples = int(sr * (650 / 1000.0))  # 650ms warm musical swell back up into 2.4s couplet pause

    if auto_duck and speech_ranges:
        metadata["auto_ducking_applied"] = True
        metadata["speech_windows_count"] = len(speech_ranges)
        # Merge intra-phrase micro-gaps under 320ms while preserving 550ms misra and 2400ms sher breath swells
        merged_ranges: List[Tuple[int, int]] = []
        for st_ms, end_ms in speech_ranges:
            if merged_ranges and (st_ms - merged_ranges[-1][1]) < 320:
                merged_ranges[-1] = (merged_ranges[-1][0], max(merged_ranges[-1][1], end_ms))
            else:
                merged_ranges.append((st_ms, end_ms))

        attenuation_env = np.ones(actual_samples, dtype=np.float32)
        for st_ms, end_ms in merged_ranges:
            duck_st = max(0, int(((st_ms - 60) / 1000.0) * sr))
            duck_end = min(actual_samples, int(((end_ms + 140) / 1000.0) * sr))
            if duck_end <= duck_st:
                continue

            ramp_down_st = max(0, duck_st - attack_samples)
            if duck_st > ramp_down_st:
                x_atk = np.linspace(0.0, 1.0, duck_st - ramp_down_st, dtype=np.float32)
                atk_curve = 0.5 * (1.0 + np.cos(np.pi * x_atk))
                attenuation_env[ramp_down_st:duck_st] = np.minimum(attenuation_env[ramp_down_st:duck_st], atk_curve)

            attenuation_env[duck_st:duck_end] = 0.0

            ramp_up_end = min(actual_samples, duck_end + release_samples)
            if ramp_up_end > duck_end:
                x_rel = np.linspace(0.0, 1.0, ramp_up_end - duck_end, dtype=np.float32)
                rel_curve = 0.5 * (1.0 - np.cos(np.pi * x_rel))
                attenuation_env[duck_end:ramp_up_end] = np.minimum(attenuation_env[duck_end:ramp_up_end], rel_curve)

        gain_envelope = ducked_gain + (base_gain - ducked_gain) * attenuation_env

    # 3. Intro fade-in (smooth raised-cosine swell at start)
    in_fade_samples = min(actual_samples, int((intro_fade_ms / 1000.0) * sr))
    if in_fade_samples > 0:
        x_in = np.linspace(0.0, 1.0, in_fade_samples, dtype=np.float32)
        in_curve = 0.5 * (1.0 - np.cos(np.pi * x_in))
        gain_envelope[:in_fade_samples] *= in_curve

    # 4. Slow, silky outro fade-out (lingers post-speech release swell, then tapers slowly to silence)
    out_fade_samples = min(actual_samples, int((outro_fade_ms / 1000.0) * sr))
    if out_fade_samples > 0:
        x_out = np.linspace(0.0, 1.0, out_fade_samples, dtype=np.float32)
        out_curve = (0.5 * (1.0 + np.cos(np.pi * x_out))) ** 1.35
        gain_envelope[-out_fade_samples:] *= out_curve

    # Apply gain envelope to stereo soundscape
    ducked_left = left_samples * gain_envelope
    ducked_right = right_samples * gain_envelope

    ducked_bgm_segment = _numpy_to_audiosegment(ducked_left, ducked_right, sr)

    # Overlay padded voice over ducked soundscape
    mixed_audio = padded_voice.overlay(ducked_bgm_segment)

    # Transparent peak ceiling protection (-1.0 dBFS) via alimiter so strong BGM never attenuates the voice
    if mixed_audio.max_dBFS > -1.0:
        ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
        try:
            buf = io.BytesIO()
            mixed_audio.export(buf, format="wav")
            proc = subprocess.Popen(
                [ffmpeg_bin, "-y", "-f", "wav", "-i", "pipe:0",
                 "-af", "alimiter=limit=0.89:attack=3:release=40:asc=1",
                 "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", "-f", "wav", "pipe:1"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE
            )
            out_bytes, _ = proc.communicate(input=buf.getvalue())
            if proc.returncode == 0 and len(out_bytes) > 200:
                mixed_audio = AudioSegment.from_file(io.BytesIO(out_bytes), format="wav")
            else:
                mixed_audio = mixed_audio - (mixed_audio.max_dBFS - (-1.0))
        except Exception:
            mixed_audio = mixed_audio - (mixed_audio.max_dBFS - (-1.0))

    return mixed_audio, metadata
