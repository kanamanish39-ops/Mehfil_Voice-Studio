from __future__ import annotations

import io
import math
import subprocess
from typing import TYPE_CHECKING, List, Dict, Any, Optional, Tuple
from pydub import AudioSegment
from pydub.silence import detect_nonsilent

if TYPE_CHECKING:
    import numpy as np

from backend.config import BGM_DIR, FFMPEG_PATH, IS_READONLY_FS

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
    "bansuri_flute": "khamoshi",
    "bansuri_night": "khamoshi",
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
    - 10%  -> -22.0 dB below voice (whisper bed)
    - 25%  -> -15.5 dB below voice (soft subtle accompaniment)
    - 45%  -> -11.0 dB base -> -17.0 dB during active speech (~14% bed, crisp voiceover)
    - 75%  -> -6.0 dB base -> -12.0 dB during speech
    - 100% -> -1.5 dB max (ducks -6.0 dB under active speech)
    """
    if volume_pct <= 0:
        return -80.0
    pcts = [0.0, 5.0, 10.0, 25.0, 45.0, 60.0, 75.0, 90.0, 100.0]
    gains = [-80.0, -28.0, -22.0, -15.5, -11.0, -8.5, -6.0, -3.5, -1.5]
    v = float(volume_pct)
    if v >= 100.0:
        return gains[-1]
    for idx in range(len(pcts) - 1):
        if pcts[idx] <= v <= pcts[idx + 1]:
            span = max(1e-9, pcts[idx + 1] - pcts[idx])
            frac = (v - pcts[idx]) / span
            return gains[idx] + frac * (gains[idx + 1] - gains[idx])
    return gains[-1]


def ensure_default_soundscapes(force: bool = False):
    """Generates and masters all 7 default soundscapes in assets/bgm/ if missing."""
    from backend.bgm_generator import generate_all_soundscapes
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


def _soft_limit_float_array(arr: np.ndarray, threshold: float = 0.88) -> np.ndarray:
    """Applies transparent soft-knee limiting above threshold with <= 0.94 peak headroom."""
    import numpy as np
    abs_x = np.abs(arr)
    return np.where(
        abs_x > threshold,
        np.sign(arr) * (threshold + (0.94 - threshold) * np.tanh((abs_x - threshold) / 0.18)),
        arr
    )


def _numpy_to_audiosegment(left: np.ndarray, right: np.ndarray, sr: int = 44100) -> AudioSegment:
    """Safely converts stereo float32 arrays into a 16-bit PCM AudioSegment with soft-knee limiting."""
    import numpy as np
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


def mix_voice_with_soundscape(
    voice_audio: AudioSegment,
    soundscape_id: Optional[str] = "khamoshi",
    bgm_volume_pct: float = 45.0,
    is_sample: bool = False,
    auto_duck: bool = True,
    custom_intro_ms: Optional[int] = None,
    custom_outro_ms: Optional[int] = None,
    custom_intro_fade_ms: Optional[int] = None,
) -> Tuple[AudioSegment, Dict[str, Any]]:
    """
    Applies professional dynamic auto-ducking BGM mixing:
    - Adds natural poetic intro (1200ms on full / 600ms on sample) and outro (2200ms on full / 1200ms on sample)
    - Full calibrated BGM volume during intro, outro, and waqfa pauses
    - Smoothly ducked by -6.0dB during active speech lines (-17.0dB at 45% default = ~14% bed)
    - Preserves voice level and prevents clipping with clean <= 0.94 peak headroom
    """
    canonical_id = resolve_soundscape_id(soundscape_id)
    metadata = {
        "soundscape_id": canonical_id,
        "bgm_volume_pct": bgm_volume_pct,
        "auto_ducking_applied": False,
        "ducking_attenuation_db": -6.0 if auto_duck else 0.0,
        "is_sample": is_sample
    }

    if canonical_id == "none" or bgm_volume_pct <= 0:
        if len(voice_audio) > 0 and voice_audio.max_dBFS > -0.6:
            voice_audio = voice_audio - (voice_audio.max_dBFS - (-0.8))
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
    if not bgm_path.is_file() and not IS_READONLY_FS:
        ensure_default_soundscapes()

    if not bgm_path.is_file():
        return voice_audio, metadata

    from backend.processor import VOCAL_CRISPNESS_PROFILE
    pocket = VOCAL_CRISPNESS_PROFILE["soundscape_pocket"]
    demask_filter = (
        f"highpass=f={pocket['highpass_hz']},"
        f"equalizer=f={pocket.get('pocket_low_hz', 1500)}:t=q:w={pocket.get('pocket_low_q', 0.9)}:g={pocket.get('pocket_low_db', -2.4)},"
        f"equalizer=f={pocket['pocket_hz']}:t=q:w={pocket['pocket_q']}:g={pocket['pocket_db']},"
        f"treble=g={pocket['air_roll_db']}:f={pocket['air_roll_hz']}"
    )
    metadata["demask_filter"] = demask_filter

    try:
        # Decode directly via FFmpeg -> 44.1kHz stereo PCM WAV with subtle vocal-pocket de-masking
        # (serverless hosts without `ffprobe`, e.g. Vercel + imageio-ffmpeg, mix BGM cleanly in 1 pass).
        ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
        proc = subprocess.run(
            [
                ffmpeg_bin,
                "-v", "error",
                "-i", str(bgm_path),
                "-af", demask_filter,
                "-ar", "44100",
                "-ac", "2",
                "-c:a", "pcm_s16le",
                "-f", "wav",
                "pipe:1",
            ],
            capture_output=True,
            timeout=25,
        )
        if proc.returncode == 0 and len(proc.stdout) > 200:
            raw_bgm = AudioSegment.from_wav(io.BytesIO(proc.stdout))
        else:
            raw_bgm = AudioSegment.from_file(str(bgm_path), format=bgm_path.suffix.lstrip(".").lower() or "mp3")
    except Exception as e:
        print(f"⚠️ Error loading soundscape {bgm_path}: {e}")
        metadata["load_error"] = str(e)[:180]
        return voice_audio, metadata

    # Preserve exact EBU R128 perceived loudness (-3.01dB equal-power pan law) when centering mono speech into stereo
    was_mono_voice = (voice_audio.channels == 1)
    raw_bgm = raw_bgm.set_frame_rate(44100).set_channels(2)
    voice_audio = voice_audio.set_frame_rate(44100).set_channels(2)
    if was_mono_voice:
        voice_audio = voice_audio - 3.01

    # 1. Poetic padding: Intro & Outro margins (supports exact timeline override for Dual-Voice Master)
    if custom_intro_ms is not None or custom_outro_ms is not None:
        intro_ms = max(0, int(custom_intro_ms if custom_intro_ms is not None else 0))
        outro_ms = max(0, int(custom_outro_ms if custom_outro_ms is not None else 1350))
        intro_fade_ms = max(0, int(custom_intro_fade_ms if custom_intro_fade_ms is not None else 160))
        outro_fade_ms = min(max(300, int(round(outro_ms * 0.92))), 1350) if outro_ms >= 300 else outro_ms
    elif is_sample:
        intro_ms = 350
        outro_ms = 1150
        intro_fade_ms = 180
        outro_fade_ms = 1050
    else:
        intro_ms = 750
        outro_ms = 1400
        intro_fade_ms = 220
        outro_fade_ms = 1300

    padded_voice = AudioSegment.silent(duration=intro_ms, frame_rate=44100) + voice_audio + AudioSegment.silent(duration=outro_ms, frame_rate=44100)
    total_ms = len(padded_voice)

    # 2. Trim dead head/tail encoder silence & loop seamlessly with overlap crossfade (ZERO gaps or clicks)
    trimmed_bgm = raw_bgm
    try:
        ns_ranges = detect_nonsilent(raw_bgm, min_silence_len=40, silence_thresh=-52)
        if ns_ranges:
            head_ms = max(0, int(ns_ranges[0][0]))
            tail_ms = min(len(raw_bgm), int(ns_ranges[-1][1]))
            if (tail_ms - head_ms) >= 600:
                trimmed_bgm = raw_bgm[head_ms:tail_ms]
    except Exception:
        trimmed_bgm = raw_bgm

    if len(trimmed_bgm) >= 240:
        trimmed_bgm = trimmed_bgm.fade_in(20).fade_out(25)

    looped_bgm = trimmed_bgm
    if len(trimmed_bgm) > 0 and len(looped_bgm) < total_ms:
        xfade_ms = min(1400, max(80, len(trimmed_bgm) // 5))
        while len(looped_bgm) < total_ms:
            cur_xf = min(xfade_ms, len(looped_bgm) - 10, len(trimmed_bgm) - 10)
            if cur_xf >= 40:
                looped_bgm = looped_bgm.append(trimmed_bgm, crossfade=cur_xf)
            else:
                looped_bgm = looped_bgm + trimmed_bgm
    looped_bgm = looped_bgm[:total_ms]
    metadata["bgm_trimmed_ms"] = len(trimmed_bgm)
    metadata["bgm_total_ms"] = len(looped_bgm)

    sr = 44100
    total_samples = int((total_ms / 1000.0) * sr)

    try:
        import numpy as np
    except ImportError:
        np = None  # type: ignore[assignment]

    if np is not None:
        channels = looped_bgm.split_to_mono()
        left_samples = np.array(channels[0].get_array_of_samples(), dtype=np.float32) / 32768.0
        right_samples = np.array(channels[1].get_array_of_samples(), dtype=np.float32) / 32768.0

        actual_samples = min(len(left_samples), len(right_samples), total_samples)
        left_samples = left_samples[:actual_samples]
        right_samples = right_samples[:actual_samples]
    else:
        import array as _arr
        stereo_i16 = _arr.array("h", looped_bgm.set_frame_rate(sr).set_channels(2).set_sample_width(2).raw_data)
        actual_samples = min(len(stereo_i16) // 2, total_samples)

    # Match BGM level relative to active spoken syllables (not uncalibrated track RMS)
    speech_windows = detect_nonsilent(voice_audio, min_silence_len=120, silence_thresh=-45)
    if speech_windows:
        active_speech = AudioSegment.empty()
        for s_ms, e_ms in speech_windows:
            active_speech += voice_audio[s_ms:e_ms]
        voice_active_db = active_speech.dBFS if len(active_speech) > 50 and not math.isinf(active_speech.dBFS) else voice_audio.dBFS
    else:
        voice_active_db = voice_audio.dBFS
    voice_active_db = max(-24.0, min(-8.0, float(voice_active_db if not math.isinf(voice_active_db) else -14.5)))

    if np is not None:
        bgm_rms = float(np.sqrt(np.mean(0.5 * (left_samples ** 2 + right_samples ** 2)) + 1e-12))
    else:
        if actual_samples > 0:
            step = max(1, (actual_samples * 2) // 8192)
            sq_sum = sum((float(stereo_i16[i]) / 32768.0) ** 2 for i in range(0, actual_samples * 2, step))
            cnt = max(1, len(range(0, actual_samples * 2, step)))
            bgm_rms = math.sqrt(sq_sum / cnt + 1e-12)
        else:
            bgm_rms = 0.05
    bgm_raw_db = max(-32.0, min(-8.0, 20.0 * math.log10(max(1e-6, bgm_rms))))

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

    # -6.0dB gentle musical ducking during active speech (-17.0 dB at 45% default = ~14% bed)
    ducked_gain_db = base_gain_db - 6.0 if auto_duck else base_gain_db
    ducked_gain = 10.0 ** (ducked_gain_db / 20.0)

    speech_ranges = detect_nonsilent(padded_voice, min_silence_len=180, silence_thresh=-48)
    frame_ms = 10
    num_frames = max(2, int(math.ceil(total_ms / frame_ms)) + 1)
    smoothed_frames = [base_gain] * num_frames

    if auto_duck and speech_ranges:
        metadata["auto_ducking_applied"] = True
        metadata["speech_windows_count"] = len(speech_ranges)
        target_env_list = [base_gain] * num_frames
        for st_ms, end_ms in speech_ranges:
            f_start = max(0, int((st_ms - 55) // frame_ms))
            f_end = min(num_frames, int(math.ceil((end_ms + 90) / frame_ms)) + 1)
            for idx in range(f_start, f_end):
                target_env_list[idx] = ducked_gain
        alpha_atk = 1.0 - math.exp(-0.01 / 0.09)
        alpha_rel = 1.0 - math.exp(-0.01 / 0.24)
        cur = float(target_env_list[0])
        for idx in range(num_frames):
            tgt = float(target_env_list[idx])
            coeff = alpha_atk if tgt < cur else alpha_rel
            cur = cur + coeff * (tgt - cur)
            smoothed_frames[idx] = cur

    if np is not None:
        if auto_duck and speech_ranges:
            frame_x = np.arange(num_frames, dtype=np.float32) * (frame_ms * sr / 1000.0)
            sample_x = np.arange(actual_samples, dtype=np.float32)
            gain_envelope = np.interp(sample_x, frame_x, np.array(smoothed_frames, dtype=np.float32)).astype(np.float32)
        else:
            gain_envelope = np.full(actual_samples, base_gain, dtype=np.float32)

        in_fade_samples = int((intro_fade_ms / 1000.0) * sr)
        if in_fade_samples > 0 and actual_samples > in_fade_samples:
            gain_envelope[:in_fade_samples] *= np.linspace(0.0, 1.0, in_fade_samples)

        out_fade_samples = int((outro_fade_ms / 1000.0) * sr)
        if out_fade_samples > 0 and actual_samples > out_fade_samples:
            gain_envelope[-out_fade_samples:] *= np.linspace(1.0, 0.0, out_fade_samples)

        ducked_left = left_samples * gain_envelope
        ducked_right = right_samples * gain_envelope
        ducked_bgm_segment = _numpy_to_audiosegment(ducked_left, ducked_right, sr)
    else:
        import array as _arr
        in_fade_samples = max(0, int((intro_fade_ms / 1000.0) * sr))
        out_fade_samples = max(0, int((outro_fade_ms / 1000.0) * sr))
        samples_per_frame = max(1, int(frame_ms * sr / 1000.0))
        out_i16 = _arr.array("h", [0] * (actual_samples * 2))
        for i in range(actual_samples):
            f_idx = min(num_frames - 1, i // samples_per_frame)
            g = smoothed_frames[f_idx]
            if in_fade_samples > 0 and i < in_fade_samples:
                g *= (i / float(in_fade_samples))
            if out_fade_samples > 0 and i >= actual_samples - out_fade_samples:
                g *= max(0.0, (actual_samples - i) / float(out_fade_samples))
            l_val = (stereo_i16[2 * i] / 32768.0) * g
            r_val = (stereo_i16[2 * i + 1] / 32768.0) * g
            if abs(l_val) > 0.88:
                l_val = math.copysign(0.88 + (0.94 - 0.88) * math.tanh((abs(l_val) - 0.88) / 0.18), l_val)
            if abs(r_val) > 0.88:
                r_val = math.copysign(0.88 + (0.94 - 0.88) * math.tanh((abs(r_val) - 0.88) / 0.18), r_val)
            out_i16[2 * i] = max(-32767, min(32767, int(round(l_val * 32767.0))))
            out_i16[2 * i + 1] = max(-32767, min(32767, int(round(r_val * 32767.0))))
        ducked_bgm_segment = AudioSegment(out_i16.tobytes(), frame_rate=sr, sample_width=2, channels=2)

    # Overlay padded voice over ducked soundscape
    mixed_audio = padded_voice.overlay(ducked_bgm_segment)

    # Transparent peak ceiling protection (-1.5 dBFS) via alimiter (level=0 preserves exact loudnorm gain)
    if mixed_audio.max_dBFS > -1.5:
        ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
        try:
            buf = io.BytesIO()
            mixed_audio.export(buf, format="wav")
            proc = subprocess.Popen(
                [ffmpeg_bin, "-y", "-f", "wav", "-i", "pipe:0",
                 "-af", "alimiter=limit=0.841:attack=5:release=50:asc=1:level=0",
                 "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", "-f", "wav", "pipe:1"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE
            )
            try:
                out_bytes, _ = proc.communicate(input=buf.getvalue(), timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                raise RuntimeError("FFmpeg alimiter timed out after 30s")
            if proc.returncode == 0 and len(out_bytes) > 200:
                mixed_audio = AudioSegment.from_file(io.BytesIO(out_bytes), format="wav")
            else:
                mixed_audio = mixed_audio - (mixed_audio.max_dBFS - (-1.5))
        except Exception:
            mixed_audio = mixed_audio - (mixed_audio.max_dBFS - (-1.5))

    return mixed_audio, metadata
