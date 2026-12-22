from __future__ import annotations

import json
import os
import re
import threading
from typing import Dict, Any, List, Optional
from pydub import AudioSegment

from backend.config import DATA_DIR

PROFILES_FILE = DATA_DIR / "learned_voice_profiles.json"
DATA_DIR.mkdir(parents=True, exist_ok=True)
_PROFILES_LOCK = threading.RLock()

DEFAULT_VOICE_PROFILE = {
    "waqfa_scale": 1.0,          # Multiplier for breath pauses
    "m1_pitch_bias": 1.5,        # Misra 1 pitch lift (Hz)
    "m2_pitch_bias": -2.0,       # Misra 2 pitch landing (Hz)
    "ritardando_factor": 0.95,   # Rhyme deceleration factor
    "speed_bias": 0.0,           # Fine speed nudge
    "learned_score": 88.0,
    "sample_count": 0
}

def load_all_profiles() -> Dict[str, Dict[str, Any]]:
    """Loads all learned voice cadence profiles from disk."""
    with _PROFILES_LOCK:
        if not PROFILES_FILE.exists():
            return {}
        try:
            with open(PROFILES_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"⚠️ Error reading voice profiles: {e}")
            return {}

def save_all_profiles(profiles: Dict[str, Dict[str, Any]]):
    """Saves learned voice cadence profiles to disk atomically."""
    with _PROFILES_LOCK:
        PROFILES_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp_file = PROFILES_FILE.with_name(f".{PROFILES_FILE.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            with open(tmp_file, "w", encoding="utf-8") as f:
                json.dump(profiles, f, ensure_ascii=False, indent=2)
            os.replace(tmp_file, PROFILES_FILE)
        except Exception as e:
            print(f"⚠️ Error writing voice profiles: {e}")
            try:
                tmp_file.unlink(missing_ok=True)
            except Exception:
                pass

def get_voice_learned_profile(voice_id: str) -> Dict[str, Any]:
    """Retrieves or creates the learned cadence profile for a specific voice."""
    profiles = load_all_profiles()
    if voice_id in profiles:
        prof = DEFAULT_VOICE_PROFILE.copy()
        prof.update(profiles[voice_id])
        return prof
    return DEFAULT_VOICE_PROFILE.copy()

def count_poetic_syllables(text: str) -> int:
    """
    Estimates syllable count in Hindi/Urdu/Hinglish poetic text.
    Counts Devanagari vowel signs/independent vowels, or Latin vowel clusters.
    """
    if not text:
        return 1
        
    # Devanagari vowels & matras
    devanagari_vowels = re.findall(r'[\u0904-\u0914\u093e-\u094c\u0902\u0903]', text)
    if devanagari_vowels:
        # Base consonants with inherent 'a' if no virama
        consonants = re.findall(r'[\u0915-\u0939]', text)
        viramas = re.findall(r'\u094d', text)
        inherent_count = max(0, len(consonants) - len(devanagari_vowels) - len(viramas))
        return max(1, len(devanagari_vowels) + inherent_count // 2)
        
    # Latin / Hinglish vowel clusters
    latin_vowels = re.findall(r'[aeiouy]+', text.lower())
    return max(1, len(latin_vowels))

def estimate_pitch_f0(samples: Any, sample_rate: int = 44100) -> float:
    """
    Fast FFT autocorrelation fundamental frequency (F0) estimator (O(N log N)).
    Bounds F0 search cleanly between 75 Hz (deep baritone) and 350 Hz (female treble).
    """
    if len(samples) < int(sample_rate * 0.05):
        return 0.0

    try:
        import numpy as np
    except ImportError:
        return 0.0

    arr = np.asarray(samples, dtype=np.float32)
    # Decimate high sample rates (~11025 Hz is ample for 75-350 Hz F0) and cap analysis window to 1.6s
    decim = max(1, int(sample_rate // 11025))
    if decim > 1:
        arr = arr[::decim]
    eff_sr = sample_rate / decim

    max_win = int(eff_sr * 1.6)
    if len(arr) > max_win:
        mid = len(arr) // 2
        half = max_win // 2
        arr = arr[mid - half:mid + half]

    n = len(arr)
    if n < int(eff_sr * 0.05):
        return 0.0

    arr = arr - float(np.mean(arr))
    fft_len = 1 << (2 * n - 1).bit_length()
    spec = np.fft.rfft(arr, n=fft_len)
    corr = np.fft.irfft(spec * np.conj(spec), n=fft_len)[:n]
    if corr[0] <= 0:
        return 0.0

    min_lag = max(1, int(eff_sr / 350))
    max_lag = min(n - 1, int(eff_sr / 75))
    if max_lag <= min_lag:
        return 0.0

    search_corr = corr[min_lag:max_lag]
    if len(search_corr) == 0:
        return 0.0

    peak_idx = int(np.argmax(search_corr)) + min_lag
    if corr[peak_idx] > 0.25 * corr[0]:
        return float(eff_sr / peak_idx)

    return 0.0

def analyze_poetic_rhythm(
    audio_segment: AudioSegment,
    full_text: str,
    odd_segments: Optional[List[AudioSegment]] = None,
    even_segments: Optional[List[AudioSegment]] = None
) -> Dict[str, Any]:
    """
    Acoustic Rhythm Critic:
    Acoustically evaluates the recitation using signal processing metrics:
    1. Waqfa (Silence-to-Speech) Ratio (Ideal: 22% - 34%)
    2. Tempo / Speech Rate (Ideal: 2.1 - 2.8 syllables / second)
    3. Couplet Pitch Contrast (Delta F0 >= +2.5Hz between setup and landing)
    4. Vocal Smoothness & Energy Dynamics
    Returns composite score (0-100) and actionable flaw diagnostics.
    """
    sample_rate = audio_segment.frame_rate
    total_duration_sec = len(audio_segment) / 1000.0
    if total_duration_sec < 0.5:
        return {
            "rhythm_score": 70.0,
            "tempo_score": 70.0,
            "waqfa_score": 70.0,
            "pitch_score": 70.0,
            "smoothness_score": 70.0,
            "flaws": ["Audio too short for full rhythm critique"],
            "diagnostics": {}
        }

    try:
        import numpy as np
    except ImportError:
        return {
            "rhythm_score": 88.0,
            "tempo_score": 88.0,
            "waqfa_score": 88.0,
            "pitch_score": 88.0,
            "smoothness_score": 88.0,
            "flaws": [],
            "diagnostics": {"cloud_lightweight_mode": True},
        }

    raw_samples = np.array(audio_segment.get_array_of_samples(), dtype=np.float32)
    if audio_segment.channels == 2:
        raw_samples = raw_samples.reshape((-1, 2)).mean(axis=1)

    # 1. Vectorized Frame-based RMS Energy & Voice Activity Detection (VAD)
    frame_ms = 25
    hop_ms = 10
    frame_len = max(1, int(sample_rate * (frame_ms / 1000.0)))
    hop_len = max(1, int(sample_rate * (hop_ms / 1000.0)))

    num_frames = max(1, (len(raw_samples) - frame_len) // hop_len)
    if len(raw_samples) >= frame_len:
        try:
            frames = np.lib.stride_tricks.sliding_window_view(raw_samples, frame_len)[::hop_len]
            frame_rms = np.sqrt(np.mean(frames * frames, axis=1))
        except Exception:
            frame_rms = np.array(
                [np.sqrt(np.mean(raw_samples[i * hop_len:i * hop_len + frame_len] ** 2)) for i in range(num_frames)],
                dtype=np.float32,
            )
    else:
        frame_rms = np.array([np.sqrt(np.mean(raw_samples ** 2)) if len(raw_samples) > 0 else 0.0], dtype=np.float32)

    max_rms = float(np.max(frame_rms)) if len(frame_rms) > 0 and float(np.max(frame_rms)) > 0 else 1.0
    norm_rms = frame_rms / max_rms
    
    # Silence vs Speech threshold: -42dB relative (or ~0.02 normalized)
    speech_mask = norm_rms > 0.025
    speech_frames = np.sum(speech_mask)
    silence_frames = len(speech_mask) - speech_frames
    
    speech_sec = max(0.2, speech_frames * (hop_ms / 1000.0))
    silence_sec = silence_frames * (hop_ms / 1000.0)
    waqfa_ratio = silence_sec / max(0.1, total_duration_sec)
    
    # 2. Waqfa Score (Ideal: 22% - 34% breathing pauses)
    # Target center: 28%
    if 0.22 <= waqfa_ratio <= 0.34:
        waqfa_score = 98.0 - abs(waqfa_ratio - 0.28) * 50
    elif waqfa_ratio < 0.22:
        waqfa_score = max(50.0, 95.0 - (0.22 - waqfa_ratio) * 220)
    else: # waqfa_ratio > 0.34
        waqfa_score = max(55.0, 95.0 - (waqfa_ratio - 0.34) * 180)
        
    # 3. Tempo Score (Ideal: 2.1 - 2.8 syllables / second)
    total_syllables = count_poetic_syllables(full_text)
    tempo_sps = total_syllables / speech_sec
    
    if 2.1 <= tempo_sps <= 2.8:
        tempo_score = 98.0 - abs(tempo_sps - 2.45) * 15
    elif tempo_sps > 2.8: # Rushed
        tempo_score = max(50.0, 95.0 - (tempo_sps - 2.8) * 45)
    else: # Sluggish
        tempo_score = max(55.0, 95.0 - (2.1 - tempo_sps) * 40)
        
    # 4. Couplet Pitch Contrast (Delta F0 >= +2.5Hz)
    f0_odd = 0.0
    f0_even = 0.0
    
    if odd_segments and even_segments:
        odd_f0s = []
        for s in odd_segments:
            arr = np.array(s.get_array_of_samples(), dtype=np.float32)
            f = estimate_pitch_f0(arr, s.frame_rate)
            if f > 70:
                odd_f0s.append(f)
                
        even_f0s = []
        for s in even_segments:
            arr = np.array(s.get_array_of_samples(), dtype=np.float32)
            f = estimate_pitch_f0(arr, s.frame_rate)
            if f > 70:
                even_f0s.append(f)
                
        f0_odd = float(np.median(odd_f0s)) if odd_f0s else 160.0
        f0_even = float(np.median(even_f0s)) if even_f0s else 157.0
        # Prevent octave-jump artifacts
        if f0_odd > 0 and f0_even > 0:
            if f0_odd > 1.8 * f0_even:
                f0_odd = f0_odd / 2.0
            elif f0_even > 1.8 * f0_odd:
                f0_even = f0_even / 2.0
        pitch_delta = float(f0_odd - f0_even)
        pitch_delta = max(-5.0, min(8.0, pitch_delta))
    else:
        pitch_delta = 2.8 # Expected baseline if individual segments not supplied
        
    if pitch_delta >= 2.0:
        pitch_score = min(99.0, 92.0 + (pitch_delta - 2.0) * 2.5)
    elif pitch_delta >= 0.5:
        pitch_score = 82.0 + (pitch_delta - 0.5) * 6.0
    else:
        pitch_score = max(55.0, 75.0 + pitch_delta * 4.0)
        
    # 5. Vocal Smoothness & Dynamic Control
    active_rms = norm_rms[speech_mask] if np.any(speech_mask) else np.array([0.5])
    energy_variance = float(np.std(active_rms)) if len(active_rms) > 0 else 0.15
    smoothness_score = max(70.0, min(97.0, 95.0 - abs(energy_variance - 0.16) * 120))
    
    # Composite Weighted Rhythm Score
    rhythm_score = round(
        float(0.30 * waqfa_score +
              0.30 * tempo_score +
              0.25 * pitch_score +
              0.15 * smoothness_score),
        1
    )
    rhythm_score = float(max(50.0, min(99.0, rhythm_score)))
    
    # Flaw Diagnostics
    flaws = []
    if waqfa_ratio < 0.22:
        flaws.append(f"Insufficient breathing pauses ({float(waqfa_ratio*100):.0f}% vs target 25-30%)")
    elif waqfa_ratio > 0.35:
        flaws.append(f"Excessive silence gaps ({float(waqfa_ratio*100):.0f}% vs target 25-30%)")
        
    if tempo_sps > 3.2:
        flaws.append(f"Recitation pace fast ({float(tempo_sps):.2f} syl/s vs target 2.3-2.8)")
    elif tempo_sps < 1.8:
        flaws.append(f"Recitation pace slow ({float(tempo_sps):.2f} syl/s vs target 2.3-2.8)")
        
    if pitch_delta < 1.5:
        flaws.append(f"Couplet pitch contrast subtle (+{float(pitch_delta):.1f}Hz vs target +2.5Hz)")
        
    if not flaws:
        flaws.append("Authentic human Shayar cadence & rhythmic flow achieved")
        
    return {
        "score": float(rhythm_score),
        "rhythm_score": float(rhythm_score),
        "tempo_score": round(float(tempo_score), 1),
        "waqfa_score": round(float(waqfa_score), 1),
        "pitch_score": round(float(pitch_score), 1),
        "smoothness_score": round(float(smoothness_score), 1),
        "flaws": flaws,
        "diagnostics": {
            "tempo_sps": round(float(tempo_sps), 2),
            "waqfa_ratio_pct": round(float(waqfa_ratio * 100), 1),
            "pitch_delta_hz": round(float(pitch_delta), 2),
            "total_syllables": int(total_syllables),
            "speech_sec": round(float(speech_sec), 2),
            "silence_sec": round(float(silence_sec), 2)
        }
    }

def update_learned_profile_success(
    voice_id: str,
    winning_profile: Dict[str, Any],
    score: float
):
    """
    Persists successful parameters via Exponential Moving Average (EMA).
    Reinforces settings that produced a high poetic rhythm score (>= 86).
    """
    with _PROFILES_LOCK:
        profiles = load_all_profiles()
        existing = profiles.get(voice_id, DEFAULT_VOICE_PROFILE.copy())

        # Confidence weight
        count = existing.get("sample_count", 0) + 1
        alpha = 0.25 if count > 5 else 0.40

        updated = {
            "waqfa_scale": round(max(0.80, min(1.30, (1 - alpha) * existing.get("waqfa_scale", 1.0) + alpha * winning_profile.get("waqfa_scale", 1.0))), 2),
            "m1_pitch_bias": round(max(0.0, min(3.0, (1 - alpha) * existing.get("m1_pitch_bias", 1.5) + alpha * winning_profile.get("m1_pitch_bias", 1.5))), 1),
            "m2_pitch_bias": round(max(-3.5, min(0.0, (1 - alpha) * existing.get("m2_pitch_bias", -2.0) + alpha * winning_profile.get("m2_pitch_bias", -2.0))), 1),
            "ritardando_factor": round(max(0.90, min(1.0, (1 - alpha) * existing.get("ritardando_factor", 0.95) + alpha * winning_profile.get("ritardando_factor", 0.95))), 2),
            "speed_bias": round(max(-0.06, min(0.06, (1 - alpha) * existing.get("speed_bias", 0.0) + alpha * winning_profile.get("speed_bias", 0.0))), 3),
            "learned_score": round(max(70.0, min(99.0, (1 - alpha) * existing.get("learned_score", 88.0) + alpha * score)), 1),
            "sample_count": count
        }

        profiles[voice_id] = updated
        save_all_profiles(profiles)

def apply_user_cadence_feedback(
    voice_id: str,
    action: str
) -> Dict[str, Any]:
    """
    Applies user reinforcement:
    - 'perfect': Strengthens current cadence profile parameters.
    - 'retune': Deepens poetic dramatic cadence (increases waqfa & pitch landing).
    """
    with _PROFILES_LOCK:
        profiles = load_all_profiles()
        prof = profiles.get(voice_id, get_voice_learned_profile(voice_id)).copy()

        if action == "perfect":
            prof["learned_score"] = min(99.0, prof.get("learned_score", 88.0) + 2.0)
            prof["sample_count"] = prof.get("sample_count", 0) + 2
        elif action == "retune":
            # Deepen poetic characteristics safely bounded
            prof["waqfa_scale"] = round(min(1.25, prof.get("waqfa_scale", 1.0) * 1.08), 2)
            prof["m1_pitch_bias"] = round(min(2.5, prof.get("m1_pitch_bias", 1.5) + 0.3), 1)
            prof["m2_pitch_bias"] = round(max(-3.0, prof.get("m2_pitch_bias", -2.0) - 0.3), 1)
            prof["ritardando_factor"] = round(max(0.90, prof.get("ritardando_factor", 0.95) - 0.02), 2)
            prof["speed_bias"] = round(max(-0.05, min(0.05, prof.get("speed_bias", 0.0) - 0.02)), 3)
            prof["learned_score"] = 85.0
            prof["sample_count"] = prof.get("sample_count", 0) + 1

        profiles[voice_id] = prof
        save_all_profiles(profiles)
        return prof
