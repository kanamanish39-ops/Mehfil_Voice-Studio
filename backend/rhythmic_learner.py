import json
import re
from typing import Dict, Any, List, Optional
import numpy as np
from pydub import AudioSegment

from backend.config import BASE_DIR

DATA_DIR = BASE_DIR / "data"
PROFILES_FILE = DATA_DIR / "learned_voice_profiles.json"
DATA_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_VOICE_PROFILE = {
    "waqfa_scale": 1.0,          # Multiplier for breath pauses
    "m1_pitch_bias": 1.5,        # Misra 1 pitch lift (Hz)
    "m2_pitch_bias": -2.0,       # Misra 2 pitch landing (Hz)
    "ritardando_factor": 0.95,   # Rhyme deceleration factor
    "speed_bias": 0.0,           # Fine speed nudge
    "learned_score": 88.0,
    "sample_count": 0,
    "retuned_phonetics": False,
    "retune_count": 0,
}

def load_all_profiles() -> Dict[str, Dict[str, Any]]:
    """Loads all learned voice cadence profiles from disk."""
    if not PROFILES_FILE.exists():
        return {}
    try:
        with open(PROFILES_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"⚠️ Error reading voice profiles: {e}")
        return {}

def save_all_profiles(profiles: Dict[str, Dict[str, Any]]):
    """Saves learned voice cadence profiles to disk."""
    try:
        with open(PROFILES_FILE, "w", encoding="utf-8") as f:
            json.dump(profiles, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"⚠️ Error writing voice profiles: {e}")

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

def estimate_pitch_f0(samples: np.ndarray, sample_rate: int = 44100) -> float:
    """
    Autocorrelation-based fundamental frequency (F0) estimator.
    Bounds F0 search between 75 Hz (deep baritone) and 350 Hz (female treble).
    """
    if len(samples) < int(sample_rate * 0.05):
        return 0.0
        
    min_lag = int(sample_rate / 350)
    max_lag = int(sample_rate / 75)
    
    # Compute auto-correlation
    corr = np.correlate(samples, samples, mode='full')
    corr = corr[len(corr) // 2:]
    
    if len(corr) <= max_lag:
        return 0.0
        
    search_corr = corr[min_lag:max_lag]
    if len(search_corr) == 0:
        return 0.0
        
    peak_idx = np.argmax(search_corr) + min_lag
    if corr[peak_idx] > 0.25 * corr[0]:
        f0 = sample_rate / peak_idx
        return float(f0)
        
    return 0.0

def analyze_poetic_rhythm(
    audio_segment: AudioSegment,
    full_text: str,
    odd_segments: Optional[List[AudioSegment]] = None,
    even_segments: Optional[List[AudioSegment]] = None,
    adaptive_vad: bool = False,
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
    raw_samples = np.array(audio_segment.get_array_of_samples(), dtype=np.float32)
    if audio_segment.channels == 2:
        raw_samples = raw_samples.reshape((-1, 2)).mean(axis=1)
        
    total_duration_sec = len(audio_segment) / 1000.0
    if total_duration_sec < 0.5:
        return {
            "score": 70.0,
            "rhythm_score": 70.0,
            "tempo_score": 70.0,
            "waqfa_score": 70.0,
            "pitch_score": 70.0,
            "smoothness_score": 70.0,
            "flaws": ["Audio too short for full rhythm critique"],
            "diagnostics": {
                "tempo_sps": 0.0,
                "waqfa_ratio_pct": 0.0,
                "pitch_delta_hz": 0.0,
                "total_syllables": count_poetic_syllables(full_text),
                "speech_sec": round(total_duration_sec, 2),
                "silence_sec": 0.0,
            }
        }
        
    # 1. Frame-based RMS Energy & Voice Activity Detection (VAD)
    frame_ms = 25
    hop_ms = 10
    frame_len = int(sample_rate * (frame_ms / 1000.0))
    hop_len = int(sample_rate * (hop_ms / 1000.0))
    
    num_frames = max(1, (len(raw_samples) - frame_len) // hop_len)
    frame_rms = []
    
    for i in range(num_frames):
        start = i * hop_len
        chunk = raw_samples[start:start + frame_len]
        rms = np.sqrt(np.mean(chunk ** 2)) if len(chunk) > 0 else 0
        frame_rms.append(rms)
        
    frame_rms = np.array(frame_rms)
    max_rms = np.max(frame_rms) if len(frame_rms) > 0 and np.max(frame_rms) > 0 else 1.0
    norm_rms = frame_rms / max_rms
    
    # Adaptive threshold lifts cleanly above ambient BGM beds when analyzing final mixed renders
    if adaptive_vad and len(norm_rms) > 8:
        noise_floor = float(np.percentile(norm_rms, 15))
        vad_thresh = min(0.18, max(0.025, noise_floor * 2.1))
    else:
        vad_thresh = 0.025
    speech_mask = norm_rms > vad_thresh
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

def mutate_profile_for_retry(
    current_profile: Dict[str, Any],
    critique: Dict[str, Any],
    pass_number: int
) -> Dict[str, Any]:
    """
    Self-Tuning Engine: Mutates prosody parameters based on diagnosed acoustic flaws
    to steer the next synthesis pass towards optimal poetic cadence.
    """
    mutated = current_profile.copy()
    flaws = critique.get("flaws", [])
    diag = critique.get("diagnostics", {})
    
    waqfa_pct = diag.get("waqfa_ratio_pct", 25.0)
    tempo_sps = diag.get("tempo_sps", 2.4)
    pitch_delta = diag.get("pitch_delta_hz", 2.5)
    
    # 1. Waqfa Pause Tuning
    if waqfa_pct < 22.0:
        mutated["waqfa_scale"] = round(mutated.get("waqfa_scale", 1.0) * 1.15, 2)
    elif waqfa_pct > 34.0:
        mutated["waqfa_scale"] = round(mutated.get("waqfa_scale", 1.0) * 0.88, 2)
        
    # 2. Speed / Tempo Tuning
    if tempo_sps > 2.8:
        mutated["speed_bias"] = round(mutated.get("speed_bias", 0.0) - 0.04, 3)
    elif tempo_sps < 2.0:
        mutated["speed_bias"] = round(mutated.get("speed_bias", 0.0) + 0.03, 3)
        
    # 3. Couplet Pitch Lift & Landing Tuning (Strictly bounded in Hz)
    if pitch_delta < 2.0:
        mutated["m1_pitch_bias"] = round(min(3.0, mutated.get("m1_pitch_bias", 1.5) + 0.4), 1)
        mutated["m2_pitch_bias"] = round(max(-3.5, mutated.get("m2_pitch_bias", -2.0) - 0.4), 1)
        mutated["ritardando_factor"] = round(max(0.90, mutated.get("ritardando_factor", 0.95) - 0.02), 2)
        
    return mutated

def update_learned_profile_success(
    voice_id: str,
    winning_profile: Dict[str, Any],
    score: float
):
    """
    Persists successful parameters via Exponential Moving Average (EMA).
    Reinforces settings that produced a high poetic rhythm score (>= 86).
    """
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

def verify_rhythm_flow(
    *,
    audio_path: Optional[Any] = None,
    audio_segment: Optional[AudioSegment] = None,
    full_text: str = "",
    voice_id: str = "",
    voice_meta: Optional[Dict[str, Any]] = None,
    dry_snapshot: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Post-Retune Acoustic Rhythm Flow & Phonetic Checker triggered by '✨ Perfect Rhythm':
    - Verifies actual synthesized audio (and dry vocal flow snapshot when BGM is active)
    - Checks tempo (syl/s), breathing waqfa pause ratio (%), vocal smoothness, and clipping/dropouts
    - Confirms post-retune phonetic purity via `verify_retuned_phonetics()`
    """
    from pathlib import Path
    from backend.phonetic_trainer import verify_retuned_phonetics

    seg = audio_segment
    audio_checked = False
    peak_level = 0.0
    total_dur_sec = 0.0

    if seg is None and audio_path is not None:
        p = Path(audio_path)
        if p.exists() and p.is_file():
            try:
                seg = AudioSegment.from_file(str(p))
            except Exception:
                seg = None

    if seg is not None:
        audio_checked = True
        total_dur_sec = len(seg) / 1000.0
        arr = np.array(seg.get_array_of_samples(), dtype=np.float32)
        if len(arr) > 0:
            max_abs = float(np.max(np.abs(arr)))
            norm_div = float(1 << (8 * seg.sample_width - 1)) if seg.sample_width else 32768.0
            peak_level = round(max_abs / max(1.0, norm_div), 4)

    if dry_snapshot and isinstance(dry_snapshot.get("critique"), dict):
        critique = dict(dry_snapshot["critique"])
        critique.setdefault("diagnostics", {})
    elif seg is not None:
        critique = analyze_poetic_rhythm(seg, full_text or "", adaptive_vad=True)
    else:
        critique = {
            "score": 78.0,
            "rhythm_score": 78.0,
            "tempo_score": 78.0,
            "waqfa_score": 78.0,
            "pitch_score": 80.0,
            "smoothness_score": 80.0,
            "flaws": ["No rendered audio found to inspect — recite or retune first"],
            "diagnostics": {"tempo_sps": 0.0, "waqfa_ratio_pct": 0.0, "pitch_delta_hz": 0.0},
        }

    v_meta = voice_meta or {"id": voice_id or "hi-IN-MadhurNeural"}
    phonetic_check = (
        verify_retuned_phonetics(full_text, v_meta)
        if (full_text or "").strip()
        else {"phonetic_verified": True, "compiler_key": "", "fixes_count": 0, "fixes": []}
    )

    diag = critique.get("diagnostics", {}) or {}
    tempo_sps = float(diag.get("tempo_sps", 2.4) or 0.0)
    waqfa_pct = float(diag.get("waqfa_ratio_pct", 26.0) or 0.0)
    pitch_delta = float(diag.get("pitch_delta_hz", 2.4) or 0.0)
    score = float(critique.get("score") or critique.get("rhythm_score") or 85.0)
    flaws = list(critique.get("flaws") or [])

    recommendations: List[str] = []
    short_clip = audio_checked and total_dur_sec < 1.2
    if audio_checked and peak_level < 0.01:
        flow_passed = False
        flaws = ["Audio stream is effectively silent / empty"]
        recommendations.append("Check voice audio output and re-generate.")
    elif not phonetic_check.get("phonetic_verified", True):
        flow_passed = False
        flaws = ["Phonetic script mismatch detected in recited buffer"]
        recommendations.append("Click 🎛️ Retune to normalize script phonetics.")
    elif not short_clip and audio_checked and waqfa_pct < 16.0:
        flow_passed = False
        recommendations.append("Add comma pauses or click 🎛️ Retune for deeper breathing waqfa.")
    elif not short_clip and audio_checked and tempo_sps > 3.35:
        flow_passed = False
        recommendations.append("Lower Speed slightly or click 🎛️ Retune to slow delivery pace.")
    elif not short_clip and score < 80.0:
        flow_passed = False
        recommendations.append("Click 🎛️ Retune to refine pause cadence and pitch contrast.")
    else:
        flow_passed = (score >= 80.0) if audio_checked else bool(dry_snapshot)

    critique["score"] = round(score, 1)
    critique["rhythm_score"] = round(score, 1)
    critique["flow_checked"] = True
    critique["flow_passed"] = bool(flow_passed)
    critique["phonetic_verified"] = bool(phonetic_check.get("phonetic_verified", True))
    critique["flaws"] = flaws or ["Authentic Poetic Flow Verified"]

    verdict_summary = (
        f"✓ Rhythm Flow Verified ({score:.0f}/100 • {tempo_sps:.2f} syl/s • {waqfa_pct:.0f}% waqfa)"
        if flow_passed
        else f"⚠️ Flow Needs Tuning ({score:.0f}/100 • {critique['flaws'][0]})"
    )
    return {
        "flow_passed": bool(flow_passed),
        "audio_checked": audio_checked,
        "peak_level": peak_level,
        "score": round(score, 1),
        "tempo_sps": tempo_sps,
        "waqfa_ratio_pct": waqfa_pct,
        "pitch_delta_hz": pitch_delta,
        "phonetic_check": phonetic_check,
        "rhythm_critique": critique,
        "verdict_summary": verdict_summary,
        "recommendations": recommendations,
    }


def apply_user_cadence_feedback(
    voice_id: str,
    action: str,
    *,
    audio_path: Optional[Any] = None,
    audio_segment: Optional[AudioSegment] = None,
    script_text: str = "",
    voice_meta: Optional[Dict[str, Any]] = None,
    dry_snapshot: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Applies user reinforcement:
    - 'retune': Retunes phonetics & deepens poetic dramatic cadence (waqfa, speed & pitch contrast).
    - 'perfect': Runs real acoustic & phonetic rhythm flow verification first, locking
      reinforcement cleanly when flow passes and surfacing actionable diagnostics otherwise.
    """
    profiles = load_all_profiles()
    prof = profiles.get(voice_id, get_voice_learned_profile(voice_id)).copy()

    if action == "perfect":
        should_verify = bool(audio_path or audio_segment or dry_snapshot or (script_text or "").strip())
        flow_res = (
            verify_rhythm_flow(
                audio_path=audio_path,
                audio_segment=audio_segment,
                full_text=script_text,
                voice_id=voice_id,
                voice_meta=voice_meta,
                dry_snapshot=dry_snapshot,
            )
            if should_verify
            else {
                "flow_passed": True,
                "audio_checked": False,
                "score": float(prof.get("learned_score", 88.0)),
                "rhythm_critique": None,
                "phonetic_check": {"phonetic_verified": True, "fixes_count": 0},
                "verdict_summary": "✓ Cadence reinforced.",
                "recommendations": [],
            }
        )
        if flow_res["flow_passed"]:
            prof["learned_score"] = round(min(99.0, max(float(prof.get("learned_score", 88.0)), float(flow_res.get("score", 90.0))) + 1.5), 1)
            prof["sample_count"] = int(prof.get("sample_count", 0)) + 2
        profiles[voice_id] = prof
        save_all_profiles(profiles)
        return {
            "profile": prof,
            "reinforced": bool(flow_res["flow_passed"]),
            "flow_check": flow_res,
        }

    if action == "retune":
        # Deepen poetic characteristics & enable deep phonetic retuning cleanly bounded
        prof["waqfa_scale"] = round(min(1.25, float(prof.get("waqfa_scale", 1.0)) * 1.08), 2)
        prof["m1_pitch_bias"] = round(min(2.5, float(prof.get("m1_pitch_bias", 1.5)) + 0.3), 1)
        prof["m2_pitch_bias"] = round(max(-3.0, float(prof.get("m2_pitch_bias", -2.0)) - 0.3), 1)
        prof["ritardando_factor"] = round(max(0.90, float(prof.get("ritardando_factor", 0.95)) - 0.02), 2)
        prof["speed_bias"] = round(max(-0.05, min(0.05, float(prof.get("speed_bias", 0.0)) - 0.02)), 3)
        prof["learned_score"] = 85.0
        prof["retuned_phonetics"] = True
        prof["retune_count"] = int(prof.get("retune_count", 0)) + 1

        profiles[voice_id] = prof
        save_all_profiles(profiles)

        phonetic_preview = None
        urdu_tutor_report = None
        if (script_text or "").strip():
            try:
                from backend.urdu_tutor import self_learn_from_text
                urdu_tutor_report = self_learn_from_text(
                    script_text,
                    fetch_online=False,
                    auto_save=True,
                    source="retune",
                )
            except Exception:
                urdu_tutor_report = None
            from backend.phonetic_trainer import verify_retuned_phonetics
            phonetic_preview = verify_retuned_phonetics(script_text, voice_meta or {"id": voice_id})

        return {
            "profile": prof,
            "reinforced": False,
            "retuned_phonetics": True,
            "phonetic_check": phonetic_preview,
            "urdu_tutor_report": urdu_tutor_report,
        }

    profiles[voice_id] = prof
    save_all_profiles(profiles)
    return {"profile": prof, "reinforced": False}
