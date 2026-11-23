import os
import io
import math
import random
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
import numpy as np
from scipy import signal
from pydub import AudioSegment

from backend.config import setup_ffmpeg, BASE_DIR

setup_ffmpeg()

BGM_DIR = BASE_DIR / "assets" / "bgm"
BGM_DIR.mkdir(parents=True, exist_ok=True)

SOUNDSCAPE_CATALOG = [
    {
        "id": "rain_night",
        "name": "Midnight Rain & Distant Thunder",
        "hindi_name": "मध्यरात्रि वर्षा व गड़गड़ाहट",
        "icon": "🌧️",
        "filename": "rain_night.mp3",
        "description": "Gentle continuous rainfall with distant low-frequency rolling thunder",
        "default_volume_pct": 20
    },
    {
        "id": "tanpura_mehfil",
        "name": "Classical Tanpura & Sarangi Swell",
        "hindi_name": "तानपूरा व सारंगी की गूंज",
        "icon": "🪕",
        "filename": "tanpura_mehfil.mp3",
        "description": "Meditative Indian classical Tanpura drone in D with soulful sarangi bowing",
        "default_volume_pct": 22
    },
    {
        "id": "guitar_vinyl",
        "name": "Acoustic Guitar & Vintage Vinyl",
        "hindi_name": "विंटेज विनाइल व गिटार",
        "icon": "🎸",
        "filename": "guitar_vinyl.mp3",
        "description": "Warm lo-fi fingerpicked acoustic guitar arpeggios with vintage vinyl dust",
        "default_volume_pct": 18
    },
    {
        "id": "bansuri_night",
        "name": "Bansuri Flute & Night Breeze",
        "hindi_name": "बाँसुरी व शांत पवन",
        "icon": "🎋",
        "filename": "bansuri_night.mp3",
        "description": "Breathy Indian bamboo flute notes floating over a soothing night breeze",
        "default_volume_pct": 20
    },
    {
        "id": "sad_piano",
        "name": "Melancholic Felt Piano",
        "hindi_name": "दर्द भरा फेल्ट पियानो",
        "icon": "🎹",
        "filename": "sad_piano.mp3",
        "description": "Intimate felt upright piano progression in D minor with deep emotional warmth",
        "default_volume_pct": 20
    },
    {
        "id": "cello_dramatic",
        "name": "Deep Cello & Cinematic Pulse",
        "hindi_name": "गहरा चेलो व सिनेमैटिक ताल",
        "icon": "🎻",
        "filename": "cello_dramatic.mp3",
        "description": "Resonant low cello legato tones with a subtle cinematic heartbeat pulse",
        "default_volume_pct": 20
    }
]

def _numpy_to_audiosegment(left: np.ndarray, right: np.ndarray, sr: int = 44100) -> AudioSegment:
    """Converts normalized float32 stereo numpy arrays to a pydub AudioSegment."""
    peak = max(np.max(np.abs(left)), np.max(np.abs(right)), 1e-6)
    if peak > 0.95:
        left = left * (0.95 / peak)
        right = right * (0.95 / peak)

    # 16-bit PCM conversion
    left_int16 = (left * 32767.0).astype(np.int16)
    right_int16 = (right * 32767.0).astype(np.int16)

    # Interleave stereo
    stereo = np.empty((len(left) * 2,), dtype=np.int16)
    stereo[0::2] = left_int16
    stereo[1::2] = right_int16

    return AudioSegment(
        stereo.tobytes(),
        frame_rate=sr,
        sample_width=2,
        channels=2
    )

def synthesize_rain_night(duration: float = 35.0, sr: int = 44100) -> AudioSegment:
    """Synthesizes Midnight Rain & Distant Thunder."""
    total_samples = int(sr * duration)
    t = np.linspace(0, duration, total_samples, endpoint=False)

    # 1. Pink-filtered rain noise
    white_noise = np.random.normal(0, 0.15, total_samples).astype(np.float32)
    # 2nd-order Butterworth bandpass for rain
    sos_rain = signal.butter(2, [300, 7000], btype='bandpass', fs=sr, output='sos')
    rain_base = signal.sosfilt(sos_rain, white_noise)

    left = rain_base * 0.4
    right = np.roll(rain_base, int(0.015 * sr)) * 0.4

    # 2. Rain drops (sporadic resonant clicks)
    n_drops = int(duration * 25)
    drop_indices = np.random.randint(0, total_samples - 2000, n_drops)
    for idx in drop_indices:
        drop_len = int(sr * 0.03)
        t_d = np.linspace(0, 0.03, drop_len, endpoint=False)
        f_d = random.uniform(1800, 3200)
        drop_wave = np.sin(2 * np.pi * f_d * t_d) * np.exp(-t_d * 140) * random.uniform(0.04, 0.09)
        pan = random.uniform(-0.6, 0.6)
        l_g = math.cos((pan + 1) * math.pi / 4)
        r_g = math.sin((pan + 1) * math.pi / 4)
        left[idx:idx+drop_len] += (drop_wave * l_g).astype(np.float32)
        right[idx:idx+drop_len] += (drop_wave * r_g).astype(np.float32)

    # 3. Rolling distant thunder at ~6s and ~22s
    thunder_times = [6.0, 22.0]
    sos_thunder = signal.butter(3, [35, 160], btype='bandpass', fs=sr, output='sos')
    for th_t in thunder_times:
        th_idx = int(th_t * sr)
        th_dur = 4.5
        th_len = int(th_dur * sr)
        if th_idx + th_len < total_samples:
            th_noise = np.random.normal(0, 0.8, th_len).astype(np.float32)
            th_filtered = signal.sosfilt(sos_thunder, th_noise)
            t_th = np.linspace(0, th_dur, th_len, endpoint=False)
            env_th = (t_th / 0.8) * np.exp(-t_th * 0.8)
            env_th /= (np.max(env_th) + 1e-6)
            th_wave = th_filtered * env_th * 0.55
            left[th_idx:th_idx+th_len] += th_wave * 0.65
            right[th_idx:th_idx+th_len] += th_wave * 0.85

    return _numpy_to_audiosegment(left, right, sr)

def synthesize_tanpura_mehfil(duration: float = 35.0, sr: int = 44100) -> AudioSegment:
    """Synthesizes Classical Tanpura Drone in D with Sarangi Swells."""
    total_samples = int(sr * duration)
    t = np.linspace(0, duration, total_samples, endpoint=False)
    left = np.zeros(total_samples, dtype=np.float32)
    right = np.zeros(total_samples, dtype=np.float32)

    # Tanpura cycle: Pa (A2 = 110Hz), Sa (D3 = 146.83Hz), Sa (D3 = 146.83Hz), Sa low (D2 = 73.41Hz)
    strings = [
        (0.0, 110.0, 4.5, -0.3),
        (1.2, 146.83, 4.5, 0.2),
        (2.4, 146.83, 4.5, -0.1),
        (3.6, 73.41, 5.5, 0.3)
    ]
    cycle_len = 5.0
    n_cycles = int(duration / cycle_len) + 1

    for c in range(n_cycles):
        for offset, f0, dur_s, pan in strings:
            start_t = c * cycle_len + offset
            start_idx = int(start_t * sr)
            if start_idx >= total_samples:
                continue
            seg_len = min(int(dur_s * sr), total_samples - start_idx)
            t_s = np.linspace(0, seg_len / sr, seg_len, endpoint=False)

            # Pluck harmonics with jawari buzz
            harmonics = [
                (1, 1.0, 1.0),
                (2, 0.6, 1.3),
                (3, 0.45, 1.6),
                (4, 0.3, 1.9),
                (5, 0.2, 2.2),
                (6, 0.15, 2.6),
                (7, 0.1, 3.0)
            ]
            wave = np.zeros(seg_len, dtype=np.float32)
            for h, amp, dec in harmonics:
                wave += amp * np.sin(2 * np.pi * (f0 * h) * t_s) * np.exp(-t_s * dec)

            env = np.ones(seg_len, dtype=np.float32)
            att = int(0.02 * sr)
            env[:att] = np.linspace(0, 1, att)
            wave = wave * env * 0.25

            l_g = math.cos((pan + 1) * math.pi / 4)
            r_g = math.sin((pan + 1) * math.pi / 4)
            left[start_idx:start_idx+seg_len] += wave * l_g
            right[start_idx:start_idx+seg_len] += wave * r_g

    # Sarangi melodic swell (D, F, A, D)
    sarangi_notes = [
        (4.0, 220.0, 6.0),    # A3
        (11.0, 293.66, 7.0),  # D4
        (19.0, 349.23, 6.5),  # F4
        (26.5, 293.66, 7.0)   # D4
    ]
    for st_t, f0, n_dur in sarangi_notes:
        s_idx = int(st_t * sr)
        n_len = min(int(n_dur * sr), total_samples - s_idx)
        if n_len <= 0 or s_idx >= total_samples:
            continue
        t_n = np.linspace(0, n_len / sr, n_len, endpoint=False)
        # Vibrato LFO
        vib = 1.0 + 0.008 * np.sin(2 * np.pi * 4.6 * t_n)
        s_wave = (
            np.sin(2 * np.pi * f0 * vib * t_n) +
            0.4 * np.sin(2 * np.pi * 2 * f0 * vib * t_n) +
            0.2 * np.sin(2 * np.pi * 3 * f0 * vib * t_n)
        )
        # Swell envelope
        env_s = np.sin(np.pi * t_n / (n_dur)) ** 1.5
        s_wave = s_wave * env_s * 0.16
        left[s_idx:s_idx+n_len] += s_wave * 0.5
        right[s_idx:s_idx+n_len] += s_wave * 0.5

    return _numpy_to_audiosegment(left, right, sr)

def synthesize_guitar_vinyl(duration: float = 35.0, sr: int = 44100) -> AudioSegment:
    """Synthesizes Lo-Fi Acoustic Guitar Arpeggio & Vintage Vinyl."""
    total_samples = int(sr * duration)
    t = np.linspace(0, duration, total_samples, endpoint=False)

    # 1. Vinyl surface noise and crackle
    noise = np.random.normal(0, 0.02, total_samples).astype(np.float32)
    sos_vinyl = signal.butter(2, [800, 4500], btype='bandpass', fs=sr, output='sos')
    vinyl_hiss = signal.sosfilt(sos_vinyl, noise) * 0.25

    # Random vinyl pops
    n_pops = int(duration * 12)
    pop_indices = np.random.randint(0, total_samples - 500, n_pops)
    for p_idx in pop_indices:
        p_len = min(40, total_samples - p_idx)
        vinyl_hiss[p_idx:p_idx+p_len] += random.choice([-1, 1]) * random.uniform(0.12, 0.35) * np.linspace(1, 0, p_len)

    left = vinyl_hiss.copy()
    right = np.roll(vinyl_hiss, int(0.008 * sr))

    # 2. Acoustic guitar arpeggio notes (Dm: D3, F3, A3, D4; Bb: Bb2, D3, F3, Bb3; C: C3, E3, G3, C4; Am: A2, C3, E3, A3)
    def midi_to_freq(m):
        return 440.0 * (2.0 ** ((m - 69) / 12.0))

    chords = [
        (0.0, [50, 53, 57, 62]),   # Dm
        (8.5, [46, 50, 53, 58]),   # Bb
        (17.0, [48, 52, 55, 60]),  # C
        (25.5, [45, 48, 52, 57])   # Am
    ]

    for c_start, pitches in chords:
        for p_i, pitch in enumerate(pitches):
            note_start = c_start + p_i * 0.95
            n_idx = int(note_start * sr)
            if n_idx >= total_samples:
                continue
            n_dur = 4.8
            n_len = min(int(n_dur * sr), total_samples - n_idx)
            t_p = np.linspace(0, n_len / sr, n_len, endpoint=False)
            f0 = midi_to_freq(pitch)

            # Plucked acoustic guitar wave (rich warm harmonics)
            wave = (
                1.0 * np.sin(2 * np.pi * f0 * t_p) * np.exp(-t_p * 1.5) +
                0.5 * np.sin(2 * np.pi * 2 * f0 * t_p) * np.exp(-t_p * 2.5) +
                0.25 * np.sin(2 * np.pi * 3 * f0 * t_p) * np.exp(-t_p * 3.8) +
                0.12 * np.sin(2 * np.pi * 4 * f0 * t_p) * np.exp(-t_p * 5.0)
            )
            # Soft attack
            att = int(0.008 * sr)
            wave[:att] *= np.linspace(0, 1, att)
            wave *= 0.28

            pan = -0.3 + (p_i / 3.0) * 0.6
            l_g = math.cos((pan + 1) * math.pi / 4)
            r_g = math.sin((pan + 1) * math.pi / 4)
            left[n_idx:n_idx+n_len] += wave * l_g
            right[n_idx:n_idx+n_len] += wave * r_g

    return _numpy_to_audiosegment(left, right, sr)

def synthesize_bansuri_night(duration: float = 35.0, sr: int = 44100) -> AudioSegment:
    """Synthesizes Bansuri Bamboo Flute & Night Breeze."""
    total_samples = int(sr * duration)
    t = np.linspace(0, duration, total_samples, endpoint=False)

    # 1. Night breeze (sweeping filtered noise)
    breeze_noise = np.random.normal(0, 0.1, total_samples).astype(np.float32)
    sos_breeze = signal.butter(2, [120, 1100], btype='bandpass', fs=sr, output='sos')
    breeze = signal.sosfilt(sos_breeze, breeze_noise) * 0.35

    left = breeze.copy()
    right = np.roll(breeze, int(0.02 * sr))

    # 2. Bansuri melodic phrases in Raag Darbari / Yaman D minor mood
    phrases = [
        (1.5, 293.66, 5.0),   # D4
        (7.0, 349.23, 4.5),   # F4
        (12.5, 392.00, 5.2),  # G4
        (18.5, 440.00, 5.8),  # A4
        (25.0, 349.23, 4.2),  # F4
        (29.5, 293.66, 5.5)   # D4
    ]

    for p_t, f0, dur_s in phrases:
        s_idx = int(p_t * sr)
        n_len = min(int(dur_s * sr), total_samples - s_idx)
        if n_len <= 0 or s_idx >= total_samples:
            continue
        t_flute = np.linspace(0, n_len / sr, n_len, endpoint=False)

        # Flute breathiness + subtle vibrato
        vib = 1.0 + 0.006 * np.sin(2 * np.pi * 5.0 * t_flute)
        breath = np.random.normal(0, 0.04, n_len).astype(np.float32)
        flute_core = (
            np.sin(2 * np.pi * f0 * vib * t_flute) +
            0.25 * np.sin(2 * np.pi * 2 * f0 * vib * t_flute) +
            0.08 * np.sin(2 * np.pi * 3 * f0 * vib * t_flute) +
            breath
        )
        # Gentle swell envelope
        att_len = int(0.6 * sr)
        rel_len = int(1.2 * sr)
        env = np.ones(n_len, dtype=np.float32)
        if n_len > att_len + rel_len:
            env[:att_len] = np.linspace(0, 1, att_len)
            env[-rel_len:] = np.linspace(1, 0, rel_len)
        else:
            env = np.sin(np.pi * t_flute / (dur_s))

        flute_wave = flute_core * env * 0.26
        left[s_idx:s_idx+n_len] += flute_wave * 0.55
        right[s_idx:s_idx+n_len] += flute_wave * 0.45

    return _numpy_to_audiosegment(left, right, sr)

def synthesize_sad_piano(duration: float = 35.0, sr: int = 44100) -> AudioSegment:
    """Synthesizes Melancholic Felt Piano in D minor."""
    from backend.audio_mixer import generate_ambient_piano_loop
    # Re-use or customize the warm piano generator
    buf_path = BGM_DIR / "_temp_piano.mp3"
    generate_ambient_piano_loop(buf_path, duration=duration)
    seg = AudioSegment.from_file(buf_path, format="mp3")
    try:
        buf_path.unlink(missing_ok=True)
    except Exception:
        pass
    return seg

def synthesize_cello_dramatic(duration: float = 35.0, sr: int = 44100) -> AudioSegment:
    """Synthesizes Deep Cello & Cinematic Heartbeat Pulse."""
    total_samples = int(sr * duration)
    t = np.linspace(0, duration, total_samples, endpoint=False)
    left = np.zeros(total_samples, dtype=np.float32)
    right = np.zeros(total_samples, dtype=np.float32)

    # 1. Subtle rhythmic heartbeat pulse at ~54 bpm (every 1.11s)
    beat_interval = 1.11
    n_beats = int(duration / beat_interval)
    for b in range(n_beats):
        b_idx = int(b * beat_interval * sr)
        # double beat: thump-thump
        for sub_offset, vol in [(0.0, 0.18), (0.18, 0.12)]:
            sub_idx = b_idx + int(sub_offset * sr)
            if sub_idx + int(0.25 * sr) < total_samples:
                sub_len = int(0.25 * sr)
                t_sub = np.linspace(0, 0.25, sub_len, endpoint=False)
                pulse = np.sin(2 * np.pi * 52 * t_sub) * np.exp(-t_sub * 16) * vol
                left[sub_idx:sub_idx+sub_len] += pulse
                right[sub_idx:sub_idx+sub_len] += pulse

    # 2. Resonant bowed cello notes (D2 = 73.4Hz, F2 = 87.3Hz, Bb1 = 58.27Hz, A1 = 55.0Hz)
    cello_phrases = [
        (0.5, 73.41, 7.5),    # D2
        (8.5, 87.31, 7.0),    # F2
        (16.0, 58.27, 8.0),   # Bb1
        (24.5, 55.00, 9.5)    # A1
    ]

    for st_t, f0, n_dur in cello_phrases:
        c_idx = int(st_t * sr)
        c_len = min(int(n_dur * sr), total_samples - c_idx)
        if c_len <= 0 or c_idx >= total_samples:
            continue
        t_c = np.linspace(0, c_len / sr, c_len, endpoint=False)
        vib = 1.0 + 0.005 * np.sin(2 * np.pi * 4.2 * t_c)

        # Saw-like cello string harmonics
        cello_wave = (
            1.0 * np.sin(2 * np.pi * f0 * vib * t_c) +
            0.65 * np.sin(2 * np.pi * 2 * f0 * vib * t_c) +
            0.35 * np.sin(2 * np.pi * 3 * f0 * vib * t_c) +
            0.18 * np.sin(2 * np.pi * 4 * f0 * vib * t_c)
        )
        # Bowing envelope
        att = int(0.8 * sr)
        rel = int(1.5 * sr)
        env = np.ones(c_len, dtype=np.float32)
        if c_len > att + rel:
            env[:att] = np.linspace(0, 1, att)
            env[-rel:] = np.linspace(1, 0, rel)
        else:
            env = np.sin(np.pi * t_c / n_dur)

        cello_wave = cello_wave * env * 0.28
        left[c_idx:c_idx+c_len] += cello_wave * 0.52
        right[c_idx:c_idx+c_len] += cello_wave * 0.48

    return _numpy_to_audiosegment(left, right, sr)

GENERATORS = {
    "rain_night": synthesize_rain_night,
    "tanpura_mehfil": synthesize_tanpura_mehfil,
    "guitar_vinyl": synthesize_guitar_vinyl,
    "bansuri_night": synthesize_bansuri_night,
    "sad_piano": synthesize_sad_piano,
    "cello_dramatic": synthesize_cello_dramatic
}

def ensure_default_soundscapes():
    """Generates and caches all 6 default soundscapes in assets/bgm/ if not present."""
    for entry in SOUNDSCAPE_CATALOG:
        target_path = BGM_DIR / entry["filename"]
        if not target_path.exists() or target_path.stat().st_size < 1000:
            gen_fn = GENERATORS.get(entry["id"])
            if gen_fn:
                try:
                    print(f"🎵 Generating soundscape [{entry['name']}] -> {target_path.name}...")
                    seg = gen_fn(duration=35.0)
                    seg.export(str(target_path), format="mp3", bitrate="192k")
                    print(f"✅ Generated {target_path.name} ({target_path.stat().st_size} bytes)")
                except Exception as e:
                    print(f"⚠️ Error generating {entry['id']}: {e}")

def get_available_soundscapes() -> List[Dict[str, Any]]:
    """Returns curated list of soundscapes + any user custom files discovered in assets/bgm/."""
    result = []
    seen_files = set()

    for item in SOUNDSCAPE_CATALOG:
        file_path = BGM_DIR / item["filename"]
        entry = item.copy()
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
                        "name": f"{clean_title} (Custom Track)",
                        "hindi_name": clean_title,
                        "icon": "🎶",
                        "filename": custom_file.name,
                        "description": f"Custom user audio in assets/bgm/{custom_file.name}",
                        "default_volume_pct": 20,
                        "exists": True,
                        "is_custom": True,
                        "size_bytes": custom_file.stat().st_size
                    })

    return result

def mix_voice_with_soundscape(
    voice_audio: AudioSegment,
    soundscape_id: Optional[str] = "rain_night",
    bgm_volume_pct: float = 20.0
) -> Tuple[AudioSegment, Dict[str, Any]]:
    """
    Applies professional dynamic auto-ducking BGM mixing:
    - Adds natural poetic intro (1200ms) and outro (1800ms) padding
    - Full BGM volume during intro, outro, and waqfa pauses
    - Smoothly ducked by -6dB during active speech lines
    - Natural 200ms click-free crossfade transitions
    - Gentle 1.5s fade-out at the end
    """
    metadata = {
        "soundscape_id": soundscape_id or "none",
        "bgm_volume_pct": bgm_volume_pct,
        "auto_ducking_applied": False,
        "ducking_attenuation_db": -6.0
    }

    if not soundscape_id or soundscape_id.lower() in ["none", "off", "disabled", "false"] or bgm_volume_pct <= 0:
        return voice_audio, metadata

    # Find matching soundscape entry
    target_entry = None
    for item in SOUNDSCAPE_CATALOG:
        if item["id"] == soundscape_id:
            target_entry = item
            break

    # If custom file
    bgm_filename = None
    if target_entry:
        bgm_filename = target_entry["filename"]
        metadata["soundscape_name"] = target_entry["name"]
    elif soundscape_id.startswith("custom_"):
        clean_stem = soundscape_id.replace("custom_", "")
        for f in BGM_DIR.iterdir():
            if f.stem == clean_stem:
                bgm_filename = f.name
                metadata["soundscape_name"] = f.stem.replace("_", " ").title()
                break

    if not bgm_filename:
        # Default fallback to rain_night
        target_entry = SOUNDSCAPE_CATALOG[0]
        bgm_filename = target_entry["filename"]
        metadata["soundscape_name"] = target_entry["name"]

    bgm_path = BGM_DIR / bgm_filename
    if not bgm_path.exists():
        ensure_default_soundscapes()

    if not bgm_path.exists():
        # If still missing, return voice audio without BGM
        return voice_audio, metadata

    try:
        raw_bgm = AudioSegment.from_file(str(bgm_path))
    except Exception as e:
        print(f"⚠️ Error loading soundscape {bgm_path}: {e}")
        return voice_audio, metadata

    # Ensure 44100Hz Stereo
    raw_bgm = raw_bgm.set_frame_rate(44100).set_channels(2)
    voice_audio = voice_audio.set_frame_rate(44100).set_channels(2)

    # 1. Poetic padding: 1.2s intro for atmosphere, 1.8s outro for lingering reflection
    intro_ms = 1200
    outro_ms = 1800
    padded_voice = AudioSegment.silent(duration=intro_ms, frame_rate=44100) + voice_audio + AudioSegment.silent(duration=outro_ms, frame_rate=44100)
    total_ms = len(padded_voice)

    # 2. Loop BGM to match total duration
    if len(raw_bgm) < total_ms:
        loops_needed = math.ceil(total_ms / len(raw_bgm)) + 1
        looped_bgm = (raw_bgm * loops_needed)[:total_ms]
    else:
        looped_bgm = raw_bgm[:total_ms]

    sr = 44100
    total_samples = int((total_ms / 1000.0) * sr)

    # Convert BGM to float32 stereo numpy arrays
    channels = looped_bgm.split_to_mono()
    left_samples = np.array(channels[0].get_array_of_samples(), dtype=np.float32) / 32768.0
    right_samples = np.array(channels[1].get_array_of_samples(), dtype=np.float32) / 32768.0

    # Ensure correct array length
    left_samples = left_samples[:total_samples]
    right_samples = right_samples[:total_samples]
    actual_samples = min(len(left_samples), len(right_samples))
    left_samples = left_samples[:actual_samples]
    right_samples = right_samples[:actual_samples]

    # Calculate gain levels
    # User volume slider (5% to 45%, default 20%) mapped to base gain
    base_gain_db = 20.0 * math.log10(max(bgm_volume_pct, 1.0) / 100.0) + 2.0
    base_gain = 10.0 ** (base_gain_db / 20.0)

    # Ducking: -6dB reduction during speech
    ducked_gain_db = base_gain_db - 6.0
    ducked_gain = 10.0 ** (ducked_gain_db / 20.0)

    # Build continuous gain envelope
    gain_envelope = np.full(actual_samples, base_gain, dtype=np.float32)

    # Detect speech intervals in padded voice with sensitive threshold to preserve tails
    from pydub.silence import detect_nonsilent
    from pydub.effects import normalize as pydub_normalize
    speech_ranges = detect_nonsilent(padded_voice, min_silence_len=200, silence_thresh=-50)

    ramp_ms = 180
    ramp_samples = int(sr * (ramp_ms / 1000.0))

    if speech_ranges:
        metadata["auto_ducking_applied"] = True
        metadata["speech_windows_count"] = len(speech_ranges)

        for st_ms, end_ms in speech_ranges:
            # Add subtle margins around speech: 80ms attack margin, 350ms release hold
            # to let consonant tails and vocal resonance decay naturally without BGM surge
            duck_st = max(0, int(((st_ms - 80) / 1000.0) * sr))
            duck_end = min(actual_samples, int(((end_ms + 350) / 1000.0) * sr))
            if duck_end <= duck_st:
                continue

            # Ramp down into ducking
            ramp_down_st = max(0, duck_st - ramp_samples)
            if duck_st > ramp_down_st:
                gain_envelope[ramp_down_st:duck_st] = np.linspace(base_gain, ducked_gain, duck_st - ramp_down_st)

            # Ducked region
            gain_envelope[duck_st:duck_end] = ducked_gain

            # Ramp up back to full volume after speech ends
            ramp_up_end = min(actual_samples, duck_end + ramp_samples)
            if ramp_up_end > duck_end:
                gain_envelope[duck_end:ramp_up_end] = np.linspace(ducked_gain, base_gain, ramp_up_end - duck_end)

    # Gentle 1.5s outro fade-out
    fade_samples = int(1.5 * sr)
    if actual_samples > fade_samples:
        fade_curve = np.linspace(1.0, 0.0, fade_samples)
        gain_envelope[-fade_samples:] *= fade_curve

    # Apply gain envelope to stereo soundscape
    ducked_left = left_samples * gain_envelope
    ducked_right = right_samples * gain_envelope

    ducked_bgm_segment = _numpy_to_audiosegment(ducked_left, ducked_right, sr)

    # Overlay padded voice over ducked soundscape and normalize with headroom to eliminate DAC clipping
    mixed_audio = ducked_bgm_segment.overlay(padded_voice)
    mixed_audio = pydub_normalize(mixed_audio, headroom=1.2)
    return mixed_audio, metadata

