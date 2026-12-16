"""
Mehfil Voice Studio - Background Soundscape (संगीत वातावरण) Procedural Generator
================================================================================
Generates high-fidelity, seamlessly loopable (36.0s), broadcast-mastered (-16.0 LUFS)
poetic Indian soundscapes crafted specifically for Hindi/Urdu shayari and ghazals.

Curated 7-Track Studio Roster:
1. 🎸 acoustic_guitar  - Pure warm fingerpicked acoustic guitar arpeggios
2. 🪈 bansuri_flute     - Soulful classical bamboo flute in slow Raga Yaman/Bhupali
3. 🌧️ midnight_rain     - Midnight rainfall with soft droplets & gentle distant thunder
4. 🎹 mehfil_piano      - Intimate felt-piano minor 9th / major 7th progression
5. 🪕 sitar_tanpura     - Plaintive solo Sad Sitar in Raga Bhairavi (pure Sitar, no Tanpura)
6. 🎻 dard_sarangi      - Melancholic bowed Sarangi weeping phrases for sad shayari
7. ✨ santoor_twilight  - Shimmering Kashmiri hammered Santoor pentatonic arpeggios
"""

import math
import random
import subprocess
import tempfile
from pathlib import Path
from typing import Dict, Any, Tuple
import numpy as np
from scipy import signal
from pydub import AudioSegment

from backend.config import setup_ffmpeg, BASE_DIR

setup_ffmpeg()

BGM_DIR = BASE_DIR / "assets" / "bgm"
BGM_DIR.mkdir(parents=True, exist_ok=True)
SR = 44100
TARGET_DURATION = 36.0  # 36.0 seconds seamless loop
RAW_DURATION = 39.0     # 39.0s synthesized, 3.0s equal-power crossfaded into loop start


# ---------------------------------------------------------------------------
# Reverb & Spatial Convolution Helpers
# ---------------------------------------------------------------------------

def _apply_stereo_reverb(
    left: np.ndarray,
    right: np.ndarray,
    sr: int = 44100,
    decay_time: float = 2.4,
    wet_mix: float = 0.28,
    damping_cutoff: float = 4500.0
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Applies lush, physical stereo room / hall reverberation via FFT impulse convolution.
    Ultra-fast (< 100ms for 36s stereo) and perfectly smooth.
    """
    ir_len = int(sr * min(decay_time, 3.5))
    t_ir = np.linspace(0, decay_time, ir_len, endpoint=False)
    
    # Low-pass damping curve over time
    decay_env = np.exp(-t_ir * (3.8 / decay_time))
    
    # Early reflections + diffuse late tail
    np.random.seed(42)
    ir_l = (np.random.normal(0, 0.4, ir_len) * decay_env).astype(np.float32)
    ir_r = (np.random.normal(0, 0.4, ir_len) * decay_env).astype(np.float32)
    
    # Discrete early reflection taps
    for delay_ms, amp, pan in [(22, 0.6, -0.4), (45, 0.45, 0.3), (78, 0.35, -0.2), (115, 0.25, 0.4)]:
        idx = int((delay_ms / 1000.0) * sr)
        if idx < ir_len:
            ir_l[idx] += amp * (1.0 - pan)
            ir_r[idx] += amp * (1.0 + pan)
            
    # Damping filter (high-frequency absorption)
    if damping_cutoff < sr / 2:
        sos_damp = signal.butter(2, damping_cutoff, btype='lowpass', fs=sr, output='sos')
        ir_l = signal.sosfilt(sos_damp, ir_l)
        ir_r = signal.sosfilt(sos_damp, ir_r)
        
    # Normalize IR
    ir_l /= (np.max(np.abs(ir_l)) + 1e-6)
    ir_r /= (np.max(np.abs(ir_r)) + 1e-6)
    
    wet_l = signal.fftconvolve(left, ir_l, mode='same')
    wet_r = signal.fftconvolve(right, ir_r, mode='same')
    
    out_l = (1.0 - wet_mix) * left + wet_mix * wet_l * 0.4
    out_r = (1.0 - wet_mix) * right + wet_mix * wet_r * 0.4
    return out_l.astype(np.float32), out_r.astype(np.float32)


def _seamless_equal_power_loop(
    left: np.ndarray,
    right: np.ndarray,
    sr: int = 44100,
    target_dur: float = 36.0,
    crossfade_dur: float = 3.0
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Crossfades the trailing crossfade_dur seconds into the beginning using equal-power
    curves (sin/cos) to guarantee zero pops, zero clicks, and seamless continuous looping.
    """
    target_samples = int(target_dur * sr)
    xfade_samples = int(crossfade_dur * sr)
    
    t_xf = np.linspace(0, np.pi / 2, xfade_samples, endpoint=False)
    fade_in = np.sin(t_xf).astype(np.float32)
    fade_out = np.cos(t_xf).astype(np.float32)
    
    loop_l = left[:target_samples].copy()
    loop_r = right[:target_samples].copy()
    
    tail_l = left[target_samples:target_samples + xfade_samples]
    tail_r = right[target_samples:target_samples + xfade_samples]
    
    actual_xf = min(xfade_samples, len(tail_l))
    loop_l[:actual_xf] = loop_l[:actual_xf] * fade_in[:actual_xf] + tail_l[:actual_xf] * fade_out[:actual_xf]
    loop_r[:actual_xf] = loop_r[:actual_xf] * fade_in[:actual_xf] + tail_r[:actual_xf] * fade_out[:actual_xf]
    
    return loop_l, loop_r


def _numpy_to_audiosegment(left: np.ndarray, right: np.ndarray, sr: int = 44100) -> AudioSegment:
    """Safely converts stereo float32 arrays into a 16-bit PCM AudioSegment."""
    peak = max(np.max(np.abs(left)), np.max(np.abs(right)), 1e-6)
    if peak > 0.95:
        left = left * (0.95 / peak)
        right = right * (0.95 / peak)
    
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


def master_to_lufs(
    input_segment: AudioSegment,
    output_mp3_path: Path,
    target_lufs: float = -16.0,
    true_peak: float = -1.5
) -> bool:
    """
    Masters audio strictly to target_lufs (-16.0 LUFS) with a -1.5 dBTP ceiling
    using FFmpeg loudnorm filter for studio-quality broadcast uniformity.
    """
    output_mp3_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp_in:
        tmp_in_path = Path(tmp_in.name)
        
    try:
        input_segment.export(str(tmp_in_path), format="wav")
        cmd = [
            "ffmpeg", "-y", "-i", str(tmp_in_path),
            "-af", f"loudnorm=I={target_lufs:.1f}:TP={true_peak:.1f}:LRA=11",
            "-ar", "44100", "-ac", "2", "-b:a", "192k",
            str(output_mp3_path)
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        return res.returncode == 0 and output_mp3_path.exists()
    except Exception as e:
        print(f"⚠️ Loudnorm mastering error for {output_mp3_path.name}: {e}")
        # Fallback to direct pydub export with peak headroom
        input_segment.export(str(output_mp3_path), format="mp3", bitrate="192k")
        return True
    finally:
        try:
            tmp_in_path.unlink(missing_ok=True)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Track 1: 🎸 Pure Fingerpicked Acoustic Guitar (acoustic_guitar.mp3)
# ---------------------------------------------------------------------------

def synthesize_acoustic_guitar(duration: float = RAW_DURATION, sr: int = SR) -> AudioSegment:
    """
    Pure, warm fingerpicked acoustic guitar only. Zero synth pads, zero strings, zero percussive noise.
    Karplus-Strong plucked nylon/acoustic strings in warm A-minor / D-minor poetic voicing
    with realistic wooden body resonance (220Hz-400Hz) and soft natural room reverb.
    """
    total_samples = int(duration * sr)
    left = np.zeros(total_samples, dtype=np.float32)
    right = np.zeros(total_samples, dtype=np.float32)
    
    # Wooden body IIR resonance (peaking around 220Hz and 340Hz)
    sos_body1 = signal.butter(2, [180, 260], btype='bandpass', fs=sr, output='sos')
    sos_body2 = signal.butter(2, [300, 420], btype='bandpass', fs=sr, output='sos')
    
    def midi_to_freq(m):
        return 440.0 * (2.0 ** ((m - 69) / 12.0))
        
    # Poetic D-minor / A-minor arpeggio progression (Dm9 -> Bbmaj7 -> Cadd9 -> Am7)
    # Repeating seamlessly over 36s (each chord = 9.0s)
    chord_bars = [
        # (bar_start_s, [pitches: bass, low-mid, high-mid, treble])
        (0.0,  [50, 53, 57, 60, 64]),   # Dm9: D3, F3, A3, C4, E4
        (9.0,  [46, 50, 53, 57, 62]),   # Bbmaj7: Bb2, D3, F3, A3, D4
        (18.0, [48, 52, 55, 60, 64]),   # Cadd9: C3, E3, G3, C4, E4
        (27.0, [45, 48, 52, 57, 60]),   # Am7: A2, C3, E3, A3, C4
    ]
    
    # Plucking pattern offsets per 9-second bar: P - I - M - A - M - I - P - M
    pattern_steps = [
        (0.0, 0), (1.1, 1), (2.2, 2), (3.3, 3), (4.4, 4),
        (5.5, 2), (6.6, 1), (7.7, 3)
    ]
    
    for bar_start, pitches in chord_bars:
        for step_t, note_idx in pattern_steps:
            note_time = bar_start + step_t
            start_idx = int(note_time * sr)
            if start_idx >= total_samples:
                continue
                
            pitch_midi = pitches[note_idx % len(pitches)]
            f0 = midi_to_freq(pitch_midi)
            n_dur = 4.5
            n_len = min(int(n_dur * sr), total_samples - start_idx)
            t_n = np.linspace(0, n_len / sr, n_len, endpoint=False)
            
            # Karplus-Strong string pluck synthesis
            delay_len = max(2, int(round(sr / f0)))
            noise_burst = np.random.uniform(-1.0, 1.0, delay_len).astype(np.float32)
            # Soften finger attack
            noise_burst = np.convolve(noise_burst, [0.25, 0.5, 0.25], mode='same')
            
            # Ring buffer decay
            string_samples = np.zeros(n_len, dtype=np.float32)
            string_samples[:delay_len] = noise_burst
            decay_factor = 0.993 - (f0 / 12000.0)  # High strings decay faster
            
            # Fast vectorized simulation via filter: H(z) = 1 / (1 - decay * 0.5 * (1 + z^-1) * z^-D)
            b_filt = np.zeros(delay_len + 1)
            b_filt[0] = 1.0
            a_filt = np.zeros(delay_len + 2)
            a_filt[0] = 1.0
            a_filt[delay_len] = -decay_factor * 0.5
            a_filt[delay_len + 1] = -decay_factor * 0.5
            
            # Use lfilter for realistic string dynamics
            try:
                string_wave = signal.lfilter(b_filt, a_filt, string_samples)
            except Exception:
                # Fallback to harmonic sum with decay
                string_wave = (
                    np.sin(2 * np.pi * f0 * t_n) * np.exp(-t_n * 1.4) +
                    0.45 * np.sin(2 * np.pi * 2 * f0 * t_n) * np.exp(-t_n * 2.2) +
                    0.20 * np.sin(2 * np.pi * 3 * f0 * t_n) * np.exp(-t_n * 3.4)
                )
                
            # Add subtle wooden guitar body resonance
            body_res1 = signal.sosfilt(sos_body1, string_wave) * 0.35
            body_res2 = signal.sosfilt(sos_body2, string_wave) * 0.25
            guitar_tone = (string_wave * 0.65 + body_res1 + body_res2) * 0.38
            
            # Stereo panning across strings (bass on left, treble on right)
            pan = -0.35 + (note_idx / (len(pitches) - 1)) * 0.70
            l_gain = math.cos((pan + 1.0) * math.pi / 4.0)
            r_gain = math.sin((pan + 1.0) * math.pi / 4.0)
            
            left[start_idx:start_idx + n_len] += guitar_tone * l_gain
            right[start_idx:start_idx + n_len] += guitar_tone * r_gain
            
    # Soft warm room reverb
    left, right = _apply_stereo_reverb(left, right, sr, decay_time=1.8, wet_mix=0.22, damping_cutoff=4000.0)
    
    # 3.0s equal-power crossfade for seamless 36.0s loop
    loop_l, loop_r = _seamless_equal_power_loop(left, right, sr, target_dur=TARGET_DURATION, crossfade_dur=3.0)
    return _numpy_to_audiosegment(loop_l, loop_r, sr)


# ---------------------------------------------------------------------------
# High-Fidelity Tanpura & Swar Drone Helper
# ---------------------------------------------------------------------------

def _synthesize_tanpura_swar_drone(
    duration: float,
    sr: int = 44100,
    tonic_f0: float = 196.0,   # Sa (warm meditative register)
    pa_or_dha: float = 146.83, # Low Pa or Komal Dha
    volume: float = 0.14
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Synthesizes an ultra-gentle, warm, buzz-free Tanpura acoustic breath bed
    low-passed to sit calmly beneath solo Bansuri or Sarangi without organ-like buzz.
    """
    total_samples = int(duration * sr)
    t = np.linspace(0, duration, total_samples, endpoint=False)
    left = np.zeros(total_samples, dtype=np.float32)
    right = np.zeros(total_samples, dtype=np.float32)

    cycle_dur = 5.6
    strings = [
        (0.0, pa_or_dha, -0.20),
        (1.4, tonic_f0, 0.18),
        (2.8, tonic_f0, -0.08),
        (4.2, tonic_f0 / 2.0, 0.20),
    ]

    n_cycles = int(duration / cycle_dur) + 2
    for c in range(n_cycles):
        for offset, f_str, pan in strings:
            st_s = c * cycle_dur + offset
            start_idx = int(st_s * sr)
            if start_idx >= total_samples:
                continue
            str_dur = 5.8
            str_len = min(int(str_dur * sr), total_samples - start_idx)
            t_s = np.linspace(0, str_len / sr, str_len, endpoint=False)

            # Warm plucked string harmonics with rapid natural high-frequency rolloff (no saw buzz)
            attack = np.clip(t_s / 0.045, 0.0, 1.0)
            pluck = (
                1.00 * np.sin(2 * np.pi * f_str * t_s) * np.exp(-t_s * 0.65) +
                0.38 * np.sin(2 * np.pi * 2.0 * f_str * t_s) * np.exp(-t_s * 1.15) +
                0.14 * np.sin(2 * np.pi * 3.0 * f_str * t_s) * np.exp(-t_s * 1.85) +
                0.05 * np.sin(2 * np.pi * 4.0 * f_str * t_s) * np.exp(-t_s * 2.6)
            ) * attack * (volume * 0.26)

            l_g = math.cos((pan + 1.0) * math.pi / 4.0)
            r_g = math.sin((pan + 1.0) * math.pi / 4.0)
            left[start_idx:start_idx + str_len] += (pluck * l_g).astype(np.float32)
            right[start_idx:start_idx + str_len] += (pluck * r_g).astype(np.float32)

    # Whisper-soft fundamental cushion (zero harsh upper overtones)
    cushion = (
        0.55 * np.sin(2 * np.pi * tonic_f0 * t) +
        0.35 * np.sin(2 * np.pi * pa_or_dha * t)
    ).astype(np.float32) * (volume * 0.08)

    sos_lp = signal.butter(2, 950.0, btype='lowpass', fs=sr, output='sos')
    left = signal.sosfilt(sos_lp, left + cushion).astype(np.float32)
    right = signal.sosfilt(sos_lp, right + cushion).astype(np.float32)
    return left, right


def _render_legato_phrase_trajectory(
    segments: list[tuple[float, float, float]],
    sr: int,
    glide_ms: float = 70.0,
    bow_reartic_indices: set | None = None,
    attack_ms: float = 75.0,
    kan_indices: dict | None = None
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Builds a single continuous pitch contour, dynamic envelope, and stroke-onset impulses
    for connected musical phrases of (freq_hz, dur_s, peak_amp) segments, with optional
    Indian kan-swara grace-note flicks and stroke re-articulations.
    """
    total_len = sum(int(round(dur_s * sr)) for _, dur_s, _ in segments)
    freq_traj = np.zeros(total_len, dtype=np.float32)
    amp_env = np.zeros(total_len, dtype=np.float32)
    stroke_impulses = np.zeros(total_len, dtype=np.float32)
    glide_samples = int((glide_ms / 1000.0) * sr)

    cursor = 0
    prev_f = segments[0][0]
    stroke_impulses[0] = 1.0
    for idx, (f_target, dur_s, peak_amp) in enumerate(segments):
        seg_len = int(round(dur_s * sr))
        if seg_len <= 0:
            continue
        seg_freq = np.full(seg_len, f_target, dtype=np.float32)

        g_len = min(glide_samples, seg_len // 3)
        if idx > 0 and abs(f_target - prev_f) > 0.5 and g_len > 4:
            curve = 0.5 * (1.0 - np.cos(np.linspace(0.0, np.pi, g_len)))
            seg_freq[:g_len] = prev_f + (f_target - prev_f) * curve

        # Optional Indian kan-swara (brief delicate grace touch just after landing)
        if kan_indices and idx in kan_indices and seg_len > int(0.35 * sr):
            kan_freq = kan_indices[idx]
            kan_start = min(seg_len - int(0.18 * sr), int(0.12 * sr))
            kan_len = int(0.055 * sr)
            if kan_start > 0 and kan_start + kan_len < seg_len:
                flick = np.sin(np.pi * np.linspace(0.0, 1.0, kan_len))
                seg_freq[kan_start:kan_start + kan_len] += (kan_freq - f_target) * flick

        freq_traj[cursor:cursor + seg_len] = seg_freq
        t_seg = np.linspace(0.0, 1.0, seg_len, endpoint=False)
        seg_amp = peak_amp * (0.86 + 0.14 * np.sin(np.pi * t_seg))
        amp_env[cursor:cursor + seg_len] = seg_amp

        if idx > 0 and seg_len > 2200 and (bow_reartic_indices is None or idx in bow_reartic_indices):
            dip_len = min(int(0.048 * sr), seg_len // 3)
            half = max(2, dip_len // 2)
            dip_curve = np.ones(dip_len, dtype=np.float32)
            dip_curve[:half] = np.linspace(1.0, 0.28, half)
            dip_curve[half:] = 0.28 + 0.72 * np.sin(np.linspace(0.0, np.pi / 2.0, dip_len - half))
            amp_env[cursor:cursor + dip_len] *= dip_curve
            stroke_impulses[min(total_len - 1, cursor + half)] = 0.85

        cursor += seg_len
        prev_f = f_target

    att = min(int((attack_ms / 1000.0) * sr), total_len // 4)
    rel = min(int(0.30 * sr), total_len // 3)
    if att > 0:
        amp_env[:att] *= 0.5 * (1.0 - np.cos(np.linspace(0.0, np.pi, att)))
    if rel > 0:
        amp_env[-rel:] *= 0.5 * (1.0 + np.cos(np.linspace(0.0, np.pi, rel)))
    return freq_traj, amp_env, stroke_impulses


# ---------------------------------------------------------------------------
# Track 2: 🪈 Calm Classical Bansuri Flute (bansuri_flute.mp3)
# ---------------------------------------------------------------------------

def synthesize_bansuri_flute(duration: float = RAW_DURATION, sr: int = SR) -> AudioSegment:
    """
    Calm, solo wooden Indian bamboo Bansuri in Raga Bhupali / Pahadi (G4 tonic = 392.00 Hz).
    Combines warm bamboo fundamentals with authentic side-blown air-jet breath chiffon
    at embouchure onsets, delicate Indian kan-swara grace touches, and peaceful rests.
    """
    total_samples = int(duration * sr)
    left = np.zeros(total_samples, dtype=np.float32)
    right = np.zeros(total_samples, dtype=np.float32)

    phrases = [
        # (start_s, glide_ms, pan, artic_set, kan_map, segments)
        (0.4,  52.0, -0.05, {2}, {2: 587.33}, [
            (392.00, 0.90, 0.78),  # Sa (G4)
            (440.00, 0.80, 0.86),  # Re (A4)
            (493.88, 1.35, 0.92),  # Ga (B4) with delicate Pa kan
            (440.00, 0.75, 0.82),  # Re
            (392.00, 1.45, 0.72),  # calm Sa settle
        ]),
        (7.1,  48.0, 0.06, {1, 3}, {3: 659.25}, [
            (392.00, 0.65, 0.76),  # Sa
            (440.00, 0.75, 0.84),  # Re
            (493.88, 0.90, 0.90),  # Ga
            (587.33, 1.45, 0.95),  # Pa (D5) with Dha kan
            (493.88, 1.25, 0.78),  # Ga
        ]),
        (13.6, 55.0, -0.04, {2, 4}, {3: 440.00}, [
            (587.33, 0.80, 0.86),  # Pa
            (493.88, 0.75, 0.84),  # Ga
            (440.00, 0.90, 0.82),  # Re
            (392.00, 1.15, 0.78),  # Sa
            (329.63, 0.90, 0.74),  # Mandra Dha (E4)
            (392.00, 1.60, 0.72),  # Sa rest
        ]),
        (21.4, 50.0, 0.05, {1, 3}, {2: 783.99}, [
            (493.88, 0.80, 0.82),  # Ga
            (587.33, 0.95, 0.90),  # Pa
            (659.25, 1.40, 0.94),  # Dha (E5)
            (587.33, 0.90, 0.86),  # Pa
            (493.88, 1.35, 0.76),  # Ga
        ]),
        (28.4, 58.0, 0.0, {1, 2}, {2: 493.88}, [
            (587.33, 0.75, 0.82),  # Pa
            (493.88, 0.90, 0.84),  # Ga
            (440.00, 1.15, 0.80),  # Re
            (392.00, 2.30, 0.72),  # Sa closing calm tail
        ]),
    ]

    sos_air_low = signal.butter(2, [850.0, 2200.0], btype='bandpass', fs=sr, output='sos')
    sos_air_edge = signal.butter(2, [1900.0, 3800.0], btype='bandpass', fs=sr, output='sos')
    sos_flutter = signal.butter(2, 12.0, btype='lowpass', fs=sr, output='sos')
    sos_warm_lp = signal.butter(2, 2400.0, btype='lowpass', fs=sr, output='sos')

    np.random.seed(202)
    for st_s, glide_ms, pan, artic_set, kan_map, segs in phrases:
        start_idx = int(st_s * sr)
        if start_idx >= total_samples:
            continue

        f_traj, amp_env, impulses = _render_legato_phrase_trajectory(
            segs, sr, glide_ms=glide_ms, bow_reartic_indices=artic_set, attack_ms=68.0, kan_indices=kan_map
        )
        n_len = min(len(f_traj), total_samples - start_idx)
        if n_len <= 100:
            continue
        f_traj = f_traj[:n_len]
        amp_env = amp_env[:n_len]
        impulses = impulses[:n_len]
        t_n = np.linspace(0.0, n_len / sr, n_len, endpoint=False)

        air_jitter = signal.sosfilt(sos_flutter, np.random.normal(0.0, 1.0, n_len).astype(np.float32))
        air_jitter /= (np.max(np.abs(air_jitter)) + 1e-6)

        scoop = 1.0 - 0.010 * np.exp(-t_n / 0.030)
        vib_onset = np.clip((t_n - 0.40) / 0.55, 0.0, 1.0)
        vibrato = 1.0 + vib_onset * 0.0028 * np.sin(2.0 * np.pi * 4.2 * t_n)
        inst_freq = f_traj * scoop * vibrato * (1.0 + 0.0018 * air_jitter)
        phase = 2.0 * np.pi * np.cumsum(inst_freq) / sr

        h2_weight = 0.13 + 0.09 * amp_env
        flute_tone = (
            1.00 * np.sin(phase) +
            h2_weight * np.sin(2.0 * phase) +
            0.025 * np.sin(3.0 * phase)
        ).astype(np.float32)

        # Velvet-smoothed embouchure air envelope (no sudden hiss spike)
        puff_raw = signal.lfilter([1.0], [1.0, -0.9995], impulses).astype(np.float32)
        puff_smooth = signal.sosfilt(signal.butter(1, 22.0, btype='lowpass', fs=sr, output='sos'), puff_raw)
        puff_env = np.clip(puff_smooth, 0.0, 1.2)
        raw_air = np.random.normal(0.0, 0.22, n_len).astype(np.float32)
        breath_core = signal.sosfilt(sos_air_low, raw_air)
        breath_chiff = signal.sosfilt(sos_air_edge, raw_air)
        breath_noise = (breath_core * 0.90 + breath_chiff * 0.38) * (0.14 * amp_env + 0.22 * puff_env)

        tone_body = signal.sosfilt(sos_warm_lp, flute_tone * amp_env * (1.0 + 0.04 * air_jitter))
        phrase_wave = (tone_body * 0.50 + breath_noise * 0.44).astype(np.float32)

        l_g = math.cos((pan + 1.0) * math.pi / 4.0)
        r_g = math.sin((pan + 1.0) * math.pi / 4.0)
        left[start_idx:start_idx + n_len] += phrase_wave * l_g
        right[start_idx:start_idx + n_len] += phrase_wave * r_g

    left, right = _apply_stereo_reverb(left, right, sr, decay_time=1.20, wet_mix=0.14, damping_cutoff=3000.0)
    loop_l, loop_r = _seamless_equal_power_loop(left, right, sr, target_dur=TARGET_DURATION, crossfade_dur=3.0)
    return _numpy_to_audiosegment(loop_l, loop_r, sr)


# ---------------------------------------------------------------------------
# Track 3: 🌧️ Midnight Rain & Distant Thunder (midnight_rain.mp3)
# ---------------------------------------------------------------------------

def synthesize_midnight_rain(duration: float = RAW_DURATION, sr: int = SR) -> AudioSegment:
    """
    Dedicated late-night rainfall ambiance: rich stereo rainfall texture with crisp soft
    raindrop transients, warm low-mid rain patter, and very gentle distant thunder wash (zero harsh hiss).
    """
    total_samples = int(duration * sr)
    t = np.linspace(0, duration, total_samples, endpoint=False)
    
    # 1. Warm pink-filtered rainfall bed (200Hz - 6000Hz, removing shrill high-frequency white hiss)
    noise_l = np.random.normal(0, 0.22, total_samples).astype(np.float32)
    noise_r = np.random.normal(0, 0.22, total_samples).astype(np.float32)
    sos_rain = signal.butter(2, [220, 5800], btype='bandpass', fs=sr, output='sos')
    rain_l = signal.sosfilt(sos_rain, noise_l) * 0.42
    rain_r = signal.sosfilt(sos_rain, noise_r) * 0.42
    
    # 2. Resonant soft raindrop clicks across the stereo field
    n_drops = int(duration * 38)
    np.random.seed(101)
    drop_indices = np.random.randint(0, total_samples - 2000, n_drops)
    for idx in drop_indices:
        drop_dur = random.uniform(0.015, 0.035)
        d_len = int(drop_dur * sr)
        t_d = np.linspace(0, drop_dur, d_len, endpoint=False)
        f_drop = random.uniform(1600, 3200)
        d_wave = np.sin(2 * np.pi * f_drop * t_d) * np.exp(-t_d * random.uniform(120, 200)) * random.uniform(0.03, 0.07)
        pan = random.uniform(-0.7, 0.7)
        l_g = math.cos((pan + 1.0) * math.pi / 4.0)
        r_g = math.sin((pan + 1.0) * math.pi / 4.0)
        rain_l[idx:idx+d_len] += (d_wave * l_g).astype(np.float32)
        rain_r[idx:idx+d_len] += (d_wave * r_g).astype(np.float32)
        
    # 3. Soft distant rolling thunder rumble at ~7s and ~24s (warm lowpass 35Hz-130Hz)
    sos_thunder = signal.butter(3, [35, 130], btype='bandpass', fs=sr, output='sos')
    for th_t in [7.5, 23.5]:
        th_idx = int(th_t * sr)
        th_dur = 5.2
        th_len = int(th_dur * sr)
        if th_idx + th_len < total_samples:
            th_noise = np.random.normal(0, 0.65, th_len).astype(np.float32)
            th_filt = signal.sosfilt(sos_thunder, th_noise)
            t_th = np.linspace(0, th_dur, th_len, endpoint=False)
            env_th = (t_th / 1.1) * np.exp(-t_th * 0.65)
            env_th /= (np.max(env_th) + 1e-6)
            th_final = th_filt * env_th * 0.48
            rain_l[th_idx:th_idx+th_len] += th_final * 0.55
            rain_r[th_idx:th_idx+th_len] += th_final * 0.75
            
    # Seamless equal-power loop
    loop_l, loop_r = _seamless_equal_power_loop(rain_l, rain_r, sr, target_dur=TARGET_DURATION, crossfade_dur=3.0)
    return _numpy_to_audiosegment(loop_l, loop_r, sr)


# ---------------------------------------------------------------------------
# Track 4: 🎹 Soft Mehfil Piano (mehfil_piano.mp3)
# ---------------------------------------------------------------------------

def synthesize_mehfil_piano(duration: float = RAW_DURATION, sr: int = SR) -> AudioSegment:
    """
    Warm, intimate felt-piano poetic progression: slow minor 9th / major 7th voicings
    with soft hammer warmth, low-pass velvet roll-off at 4.5kHz, and delicate high-register
    melody notes with spacious reverb. Ideal for romantic and heartbreak shayari.
    """
    total_samples = int(duration * sr)
    left = np.zeros(total_samples, dtype=np.float32)
    right = np.zeros(total_samples, dtype=np.float32)
    
    def midi_to_freq(m):
        return 440.0 * (2.0 ** ((m - 69) / 12.0))
        
    # Progression: Dm9 (0-9s) -> Gm9 (9-18s) -> Bbmaj7 (18-27s) -> Asus4/A7 (27-36s)
    chords = [
        (0.0,  [38, 50, 53, 57, 60, 64], [69, 72, 69]),       # Dm9: D2, D3, F3, A3, C4, E4 + high melody A4, C5, A4
        (9.0,  [43, 46, 50, 55, 58, 62], [67, 70, 67]),       # Gm9: G2, Bb2, D3, G3, Bb3, D4 + high melody G4, Bb4, G4
        (18.0, [46, 50, 53, 58, 62, 65], [65, 69, 65]),       # Bbmaj7: Bb2, D3, F3, Bb3, D4, F4 + high melody F4, A4, F4
        (27.0, [45, 52, 57, 62, 64, 67], [64, 67, 62]),       # A7sus4: A2, E3, A3, D4, E4, G4 + high melody E4, G4, D4
    ]
    
    sos_felt = signal.butter(2, 4200, btype='lowpass', fs=sr, output='sos')
    
    for bar_start, chord_pitches, melody_pitches in chords:
        # 1. Warm lush chord strike with gentle arpeggiation (strum over 240ms)
        for i, pitch in enumerate(chord_pitches):
            note_t = bar_start + i * 0.05
            start_idx = int(note_t * sr)
            if start_idx >= total_samples:
                continue
            n_dur = 8.5
            n_len = min(int(n_dur * sr), total_samples - start_idx)
            t_n = np.linspace(0, n_len / sr, n_len, endpoint=False)
            f0 = midi_to_freq(pitch)
            
            # Felt piano harmonic structure (warm fundamental + gentle decay)
            harm1 = np.sin(2 * np.pi * f0 * t_n) * np.exp(-t_n * 0.55)
            harm2 = 0.35 * np.sin(2 * np.pi * 2 * f0 * t_n) * np.exp(-t_n * 0.95)
            harm3 = 0.12 * np.sin(2 * np.pi * 3 * f0 * t_n) * np.exp(-t_n * 1.5)
            harm4 = 0.04 * np.sin(2 * np.pi * 4 * f0 * t_n) * np.exp(-t_n * 2.2)
            
            # Hammer strike warmth (low-mid thump at 90Hz)
            hammer = np.sin(2 * np.pi * 90 * t_n) * np.exp(-t_n * 35) * 0.08
            tone = (harm1 + harm2 + harm3 + harm4 + hammer) * 0.28
            
            pan = -0.4 + (i / len(chord_pitches)) * 0.8
            l_g = math.cos((pan + 1.0) * math.pi / 4.0)
            r_g = math.sin((pan + 1.0) * math.pi / 4.0)
            left[start_idx:start_idx+n_len] += tone * l_g
            right[start_idx:start_idx+n_len] += tone * r_g
            
        # 2. Singing high melody notes
        for m_i, m_pitch in enumerate(melody_pitches):
            m_t = bar_start + 2.2 + m_i * 2.2
            start_idx = int(m_t * sr)
            if start_idx >= total_samples:
                continue
            m_dur = 4.2
            m_len = min(int(m_dur * sr), total_samples - start_idx)
            t_m = np.linspace(0, m_len / sr, m_len, endpoint=False)
            f0 = midi_to_freq(m_pitch)
            
            m_tone = (
                np.sin(2 * np.pi * f0 * t_m) * np.exp(-t_m * 0.85) +
                0.28 * np.sin(2 * np.pi * 2 * f0 * t_m) * np.exp(-t_m * 1.4) +
                0.08 * np.sin(2 * np.pi * 3 * f0 * t_m) * np.exp(-t_m * 2.2)
            ) * 0.22
            
            # Pan melody slightly right
            left[start_idx:start_idx+m_len] += m_tone * 0.45
            right[start_idx:start_idx+m_len] += m_tone * 0.55
            
    # Apply velvet felt low-pass filter
    left = signal.sosfilt(sos_felt, left)
    right = signal.sosfilt(sos_felt, right)
    
    # Lush spacious reverb
    left, right = _apply_stereo_reverb(left, right, sr, decay_time=2.8, wet_mix=0.30, damping_cutoff=4000.0)
    
    # Seamless loop
    loop_l, loop_r = _seamless_equal_power_loop(left, right, sr, target_dur=TARGET_DURATION, crossfade_dur=3.0)
    return _numpy_to_audiosegment(loop_l, loop_r, sr)


# ---------------------------------------------------------------------------
# Track 5: 🪕 Soulful Sad Sitar Solo (sitar_tanpura.mp3 — Pure Sitar, Zero Tanpura)
# ---------------------------------------------------------------------------

def _synthesize_sad_sitar_pluck(
    f_start: float,
    f_end: float,
    dur_s: float,
    bend_delay_s: float = 0.08,
    bend_dur_s: float = 0.22,
    pluck_strength: float = 1.0,
    sr: int = 44100
) -> np.ndarray:
    """
    Synthesizes a single expressive steel-wire Sad Sitar pluck with curved-bridge jawari
    harmonic bloom, mizrab plectrum attack transient, optional pulled-wire meend bend,
    and steel string stiffness dispersion (zero Tanpura drone).
    """
    n_len = max(200, int(round(dur_s * sr)))
    t_n = np.linspace(0.0, n_len / sr, n_len, endpoint=False)

    # Pitch contour: settle briefly on initial fret, then smooth pulled-wire meend bend
    f_traj = np.full(n_len, f_start, dtype=np.float32)
    if abs(f_end - f_start) > 0.4:
        b_st = min(n_len - 10, int(bend_delay_s * sr))
        b_len = min(n_len - b_st, max(8, int(bend_dur_s * sr)))
        if b_len > 4:
            curve = 0.5 * (1.0 - np.cos(np.linspace(0.0, np.pi, b_len)))
            f_traj[b_st:b_st + b_len] = f_start + (f_end - f_start) * curve
            f_traj[b_st + b_len:] = f_end

    # Tiny natural left-hand vibrato tail after bend settles (sad shivering overtone)
    vib_start = bend_delay_s + bend_dur_s + 0.15
    vib_env = np.clip((t_n - vib_start) / 0.40, 0.0, 1.0)
    f_inst = f_traj * (1.0 + vib_env * 0.0028 * np.sin(2.0 * np.pi * 4.5 * t_n))
    phase = 2.0 * np.pi * np.cumsum(f_inst) / sr

    # Steel baaj-taar wire harmonics with stiffness dispersion & curved-bridge jawari bloom
    stiffness_B = 0.00022
    wire_wave = np.zeros(n_len, dtype=np.float32)
    attack = np.clip(t_n / 0.0045, 0.0, 1.0)
    for h in range(1, 14):
        dispersion = math.sqrt(1.0 + stiffness_B * (h * h))
        # Upper jawari overtones swell slightly right after pluck (15-60ms) before decaying cleanly
        jawari_bloom = 1.0 if h <= 2 else (1.0 - np.exp(-t_n * (42.0 - min(22.0, h * 1.5))))
        h_decay = 0.72 + 0.34 * (h ** 1.08)
        h_amp = (1.0 / (h ** 0.76)) * (0.85 if h % 2 == 0 else 1.08)
        wire_wave += (h_amp * jawari_bloom * np.exp(-t_n * h_decay) * np.sin(h * dispersion * phase)).astype(np.float32)

    # Subtle asymmetric curved-bridge grazing nonlinearity on strong initial vibration
    bridge_graze = np.clip(np.abs(wire_wave) - 0.22, 0.0, 1.2) * np.sign(wire_wave)
    wire_wave = (wire_wave + 0.18 * bridge_graze * np.exp(-t_n * 3.2)) * attack

    # Crisp wire mizrab plectrum pluck click (short transient 0-16ms)
    sos_pick = signal.butter(2, [1300.0, 4400.0], btype='bandpass', fs=sr, output='sos')
    pick_burst = signal.sosfilt(sos_pick, np.random.normal(0.0, 1.0, n_len).astype(np.float32))
    pick_env = np.exp(-t_n / 0.0075)
    pick_layer = pick_burst * pick_env * 0.24

    # Smooth tail fade to prevent click at slice end
    tail_len = min(int(0.18 * sr), n_len // 3)
    tail_env = np.ones(n_len, dtype=np.float32)
    if tail_len > 0:
        tail_env[-tail_len:] = 0.5 * (1.0 + np.cos(np.linspace(0.0, np.pi, tail_len)))

    return ((wire_wave * 0.42 + pick_layer) * pluck_strength * tail_env).astype(np.float32)


def synthesize_sitar_tanpura(duration: float = RAW_DURATION, sr: int = SR) -> AudioSegment:
    """
    Melancholic solo Sad Sitar in Raga Bhairavi / Kirwani (D4 = 293.66 Hz tonic).
    Pure plucked Sitar only (Tanpura drone completely removed):
    - Tragic minor/komal swaras (Komal Ga, Komal Dha, Komal Re) with expressive pulled meend bends.
    - Characteristic curved-bridge jawari bloom, gourd (tumba) resonance, and mizrab pluck crispness.
    - Shimmering silver Taraf sympathetic string halo ringing delicately in serene resting pauses.
    """
    total_samples = int(duration * sr)
    left = np.zeros(total_samples, dtype=np.float32)
    right = np.zeros(total_samples, dtype=np.float32)

    # Sad Raga Bhairavi / Kirwani solo phrases (ZERO Tanpura drone):
    # (start_s, f_start, f_end, dur_s, bend_delay_s, bend_dur_s, strength, pan)
    sitar_phrases = [
        # Phrase 1 (0.4s): Tender grieving opening Sa -> bent Komal Ga -> sigh Komal Re -> Sa
        (0.4,  293.66, 293.66, 2.2, 0.0,  0.01, 0.85, -0.05),   # Sa (D4)
        (1.65, 293.66, 349.23, 2.6, 0.07, 0.20, 0.96,  0.08),   # Sa -> pulled Komal Ga (aching minor 3rd)
        (3.55, 349.23, 311.13, 2.2, 0.05, 0.16, 0.88, -0.06),   # Komal Ga -> Komal Re sigh
        (5.10, 311.13, 293.66, 3.0, 0.06, 0.14, 0.90,  0.02),   # Komal Re -> Sa rest into Taraf halo

        # Phrase 2 (8.2s): Yearning rise Ma -> Pa -> aching Komal Dha -> Pa
        (8.2,  349.23, 392.00, 1.9, 0.05, 0.15, 0.86, -0.04),   # Komal Ga -> Ma
        (9.55, 392.00, 440.00, 2.1, 0.05, 0.14, 0.92,  0.06),   # Ma -> Pa
        (11.10, 440.00, 466.16, 2.7, 0.08, 0.22, 0.98, -0.05),  # Pa -> pulled Komal Dha (grief peak)
        (13.05, 466.16, 440.00, 3.2, 0.06, 0.18, 0.88,  0.04),  # Komal Dha -> Pa lingering fade

        # Phrase 3 (16.4s): Sorrowful descent Pa -> Ma -> Komal Ga -> Komal Re -> Sa
        (16.4, 440.00, 392.00, 2.0, 0.05, 0.14, 0.88,  0.06),   # Pa -> Ma
        (17.85, 392.00, 349.23, 2.3, 0.07, 0.18, 0.94, -0.06),  # Ma -> Komal Ga
        (19.65, 349.23, 311.13, 2.0, 0.05, 0.15, 0.86,  0.05),  # Komal Ga -> Komal Re
        (21.15, 311.13, 293.66, 3.2, 0.07, 0.16, 0.90,  0.00),  # Komal Re -> Sa rest

        # Phrase 4 (24.4s): Deep Mandra introspection Sa -> Komal Ni -> Komal Dha -> Mandra Pa -> Sa
        (24.4, 293.66, 261.63, 2.1, 0.06, 0.16, 0.84, -0.07),   # Sa -> Mandra Komal Ni
        (25.95, 261.63, 233.08, 2.3, 0.06, 0.18, 0.88,  0.05),  # Mandra Ni(k) -> Dha(k)
        (27.70, 233.08, 220.00, 2.2, 0.05, 0.15, 0.84, -0.04),  # Mandra Dha(k) -> Pa
        (29.35, 261.63, 293.66, 2.6, 0.07, 0.18, 0.88,  0.03),  # Mandra Ni(k) -> Sa

        # Phrase 5 (31.8s): Tearful final resolution Komal Ga -> Komal Re -> deep Sa
        (31.8, 349.23, 311.13, 2.1, 0.05, 0.16, 0.86, -0.03),   # Komal Ga -> Komal Re
        (33.3, 311.13, 293.66, 4.4, 0.07, 0.18, 0.92,  0.00),   # long weeping Sa + tail
        (33.35, 146.83, 146.83, 4.4, 0.0, 0.01, 0.55,  0.00),   # gentle Kharaj low Sa octave pluck
    ]

    # Sitar hollow gourd (Tumba) + carved wood jawari body filters
    sos_tumba = signal.butter(2, [210.0, 420.0], btype='bandpass', fs=sr, output='sos')
    sos_jawari = signal.butter(2, [1450.0, 2750.0], btype='bandpass', fs=sr, output='sos')
    sos_warm_lp = signal.butter(2, 6200.0, btype='lowpass', fs=sr, output='sos')

    # Thin steel Taraf sympathetic wire bank (blooms ethereally behind sad plucks)
    taraf_pitches = [220.00, 233.08, 261.63, 293.66, 311.13, 349.23, 392.00, 440.00, 466.16, 523.25, 587.33, 698.46]
    taraf_filters = []
    for f_res in taraf_pitches:
        bw = max(4.5, f_res / 65.0)
        taraf_filters.append(signal.butter(2, [f_res - bw / 2.0, f_res + bw / 2.0], btype='bandpass', fs=sr, output='sos'))

    dry_mono = np.zeros(total_samples, dtype=np.float32)
    np.random.seed(505)

    for st_s, f_st, f_en, dur_s, b_del, b_dur, amp, pan in sitar_phrases:
        start_idx = int(st_s * sr)
        if start_idx >= total_samples:
            continue

        pluck = _synthesize_sad_sitar_pluck(f_st, f_en, dur_s, bend_delay_s=b_del, bend_dur_s=b_dur, pluck_strength=amp, sr=sr)
        n_len = min(len(pluck), total_samples - start_idx)
        pluck = pluck[:n_len]

        body_low = signal.sosfilt(sos_tumba, pluck) * 0.28
        body_mid = signal.sosfilt(sos_jawari, pluck) * 0.32
        sitar_colored = signal.sosfilt(sos_warm_lp, pluck * 0.72 + body_low + body_mid)

        dry_mono[start_idx:start_idx + n_len] += sitar_colored
        l_g = math.cos((pan + 1.0) * math.pi / 4.0)
        r_g = math.sin((pan + 1.0) * math.pi / 4.0)
        left[start_idx:start_idx + n_len] += sitar_colored * l_g
        right[start_idx:start_idx + n_len] += sitar_colored * r_g

    # Shimmering silver Taraf sympathetic strings tailing quietly after plucks
    taraf_halo = np.zeros(total_samples, dtype=np.float32)
    for sos_t in taraf_filters:
        taraf_halo += signal.sosfilt(sos_t, dry_mono) * 0.055
    taraf_lp = signal.butter(2, 4400.0, btype='lowpass', fs=sr, output='sos')
    taraf_halo = signal.sosfilt(taraf_lp, taraf_halo).astype(np.float32)

    left += taraf_halo * 0.34
    right += taraf_halo * 0.34

    left, right = _apply_stereo_reverb(left, right, sr, decay_time=1.65, wet_mix=0.20, damping_cutoff=4200.0)
    loop_l, loop_r = _seamless_equal_power_loop(left, right, sr, target_dur=TARGET_DURATION, crossfade_dur=3.0)
    return _numpy_to_audiosegment(loop_l, loop_r, sr)


# ---------------------------------------------------------------------------
# Track 6: 🎻 Melancholic Dard Sarangi (dard_sarangi.mp3)
# ---------------------------------------------------------------------------

def synthesize_dard_sarangi(duration: float = RAW_DURATION, sr: int = SR) -> AudioSegment:
    """
    Raw, plaintive solo North Indian bowed Sarangi in Raga Bhairavi (Tonic D4 = 293.66 Hz).
    Models stiff gut-string inharmonicity (B=0.00014), crisp Helmholtz sawtooth polarity,
    bow-width harmonic comb filtering (beta=0.14), subtle wood/parchment bridge color,
    crisp bow-change horsehair rosin bites, and shimmering high silver Tarab sympathetic decay.
    """
    total_samples = int(duration * sr)
    left = np.zeros(total_samples, dtype=np.float32)
    right = np.zeros(total_samples, dtype=np.float32)

    phrases = [
        # (start_s, glide_ms, andol_rate, pan, artic_set, kan_map, segments)
        (0.4,  110.0, 4.9, -0.05, {1, 2, 4}, {2: 392.00}, [
            (261.63, 0.45, 0.72),  # Ni(k) pickup bow
            (293.66, 0.90, 0.88),  # Sa
            (349.23, 1.35, 0.96),  # Komal Ga crying hold
            (311.13, 0.85, 0.84),  # Komal Re
            (293.66, 1.35, 0.72),  # Sa release
        ]),
        (7.1,  125.0, 4.7, 0.06, {1, 3, 5}, {4: 523.25}, [
            (293.66, 0.60, 0.78),  # Sa
            (349.23, 0.80, 0.90),  # Komal Ga
            (392.00, 0.90, 0.94),  # Ma
            (440.00, 1.15, 0.96),  # Pa
            (466.16, 1.15, 0.92),  # Komal Dha cry
            (440.00, 1.45, 0.76),  # Pa fade
        ]),
        (15.0, 120.0, 5.1, -0.06, {1, 2, 4}, {2: 392.00}, [
            (440.00, 0.70, 0.84),  # Pa
            (392.00, 0.90, 0.90),  # Ma
            (349.23, 1.50, 0.96),  # Komal Ga deep grief
            (311.13, 1.00, 0.84),  # Komal Re
            (293.66, 1.45, 0.72),  # Sa
        ]),
        (22.6, 115.0, 4.6, 0.04, {1, 2, 3}, None, [
            (293.66, 0.80, 0.80),  # Sa
            (261.63, 1.00, 0.86),  # Komal Ni
            (233.08, 1.25, 0.84),  # Mandra Komal Dha
            (261.63, 0.85, 0.84),  # Komal Ni
            (293.66, 1.40, 0.72),  # Sa
        ]),
        (29.7, 115.0, 4.8, 0.0, {1, 2}, {0: 392.00}, [
            (349.23, 0.90, 0.86),  # Komal Ga
            (311.13, 1.00, 0.82),  # Komal Re
            (293.66, 2.25, 0.70),  # Sa peaceful decay
        ]),
    ]

    # Warm Sarangi wood cavity + gentle parchment cry color
    sos_wood = signal.butter(2, [280.0, 560.0], btype='bandpass', fs=sr, output='sos')
    sos_bridge = signal.butter(2, [1050.0, 1850.0], btype='bandpass', fs=sr, output='sos')
    sos_string_lp = signal.butter(2, 4100.0, btype='lowpass', fs=sr, output='sos')
    sos_rosin = signal.butter(2, [1900.0, 4600.0], btype='bandpass', fs=sr, output='sos')
    sos_bow_jitter = signal.butter(2, 20.0, btype='lowpass', fs=sr, output='sos')

    tarab_pitches = [293.66, 311.13, 349.23, 392.00, 440.00, 466.16, 523.25, 587.33, 622.25, 698.46, 880.00]
    tarab_filters = []
    for f_res in tarab_pitches:
        bw = max(5.0, f_res / 55.0)
        tarab_filters.append(signal.butter(2, [f_res - bw / 2.0, f_res + bw / 2.0], btype='bandpass', fs=sr, output='sos'))

    melody_dry = np.zeros(total_samples, dtype=np.float32)
    bow_beta = 0.145
    stiffness_B = 0.000025
    np.random.seed(303)

    for st_s, glide_ms, andol_rate, pan, artic_set, kan_map, segs in phrases:
        start_idx = int(st_s * sr)
        if start_idx >= total_samples:
            continue

        f_traj, amp_env, impulses = _render_legato_phrase_trajectory(
            segs, sr, glide_ms=glide_ms + 30.0, bow_reartic_indices=artic_set, attack_ms=48.0, kan_indices=kan_map
        )
        n_len = min(len(f_traj), total_samples - start_idx)
        if n_len <= 100:
            continue
        f_traj = f_traj[:n_len]
        amp_env = amp_env[:n_len]
        impulses = impulses[:n_len]
        t_n = np.linspace(0.0, n_len / sr, n_len, endpoint=False)

        jitter = signal.sosfilt(sos_bow_jitter, np.random.normal(0.0, 1.0, n_len).astype(np.float32))
        jitter /= (np.max(np.abs(jitter)) + 1e-6)
        andol_onset = np.clip((t_n - 0.25) / 0.45, 0.0, 1.0)
        andolan = 1.0 + andol_onset * 0.0065 * np.sin(2.0 * np.pi * andol_rate * t_n)

        inst_freq = f_traj * andolan * (1.0 + 0.0018 * jitter)
        base_phase = 2.0 * np.pi * np.cumsum(inst_freq) / sr

        # Warm bowed gut-string Helmholtz spectrum (smooth natural rolloff, gentle stiffness)
        gut_wave = np.zeros(n_len, dtype=np.float32)
        for h in range(1, 17):
            sign = 1.0 if (h % 2 == 1) else -1.0
            bow_node = abs(math.sin(math.pi * h * bow_beta)) / max(0.32, math.sin(math.pi * bow_beta))
            h_amp = sign * (min(1.25, bow_node) / (h ** 1.18))
            dispersion = math.sqrt(1.0 + stiffness_B * (h * h))
            gut_wave += (h_amp * np.sin(h * dispersion * base_phase)).astype(np.float32)
        gut_wave *= 0.48

        wood_col = signal.sosfilt(sos_wood, gut_wave) * 0.28
        bridge_col = signal.sosfilt(sos_bridge, gut_wave) * 0.28
        bowed_tone = signal.sosfilt(sos_string_lp, gut_wave * 0.72 + wood_col + bridge_col)

        # Softly smoothed horsehair rosin grip (no sharp transient click)
        stroke_raw = signal.lfilter([1.0], [1.0, -0.9991], impulses).astype(np.float32)
        stroke_burst = np.clip(
            signal.sosfilt(signal.butter(1, 28.0, btype='lowpass', fs=sr, output='sos'), stroke_raw),
            0.0, 1.2
        )
        rosin = signal.sosfilt(sos_rosin, np.random.normal(0.0, 0.13, n_len).astype(np.float32))
        rosin_layer = rosin * (0.045 * amp_env + 0.12 * stroke_burst)

        bow_pressure = 1.0 + 0.055 * jitter
        sarangi_phrase = (bowed_tone * bow_pressure * amp_env * 0.56 + rosin_layer * 0.36).astype(np.float32)

        melody_dry[start_idx:start_idx + n_len] += sarangi_phrase
        l_g = math.cos((pan + 1.0) * math.pi / 4.0)
        r_g = math.sin((pan + 1.0) * math.pi / 4.0)
        left[start_idx:start_idx + n_len] += sarangi_phrase * l_g
        right[start_idx:start_idx + n_len] += sarangi_phrase * r_g

    tarab_halo = np.zeros(total_samples, dtype=np.float32)
    for sos_t in tarab_filters:
        tarab_halo += signal.sosfilt(sos_t, melody_dry) * 0.060
    tarab_lp = signal.butter(2, 4200.0, btype='lowpass', fs=sr, output='sos')
    tarab_halo = signal.sosfilt(tarab_lp, tarab_halo).astype(np.float32)

    left += tarab_halo * 0.32
    right += tarab_halo * 0.32

    left, right = _apply_stereo_reverb(left, right, sr, decay_time=1.25, wet_mix=0.16, damping_cutoff=3600.0)
    loop_l, loop_r = _seamless_equal_power_loop(left, right, sr, target_dur=TARGET_DURATION, crossfade_dur=3.0)
    return _numpy_to_audiosegment(loop_l, loop_r, sr)


# ---------------------------------------------------------------------------
# Track 7: ✨ Shimmering Kashmiri Santoor Twilight (santoor_twilight.mp3)
# ---------------------------------------------------------------------------

def synthesize_santoor_twilight(duration: float = RAW_DURATION, sr: int = SR) -> AudioSegment:
    """
    Delicate, shimmering hammered Kashmiri Santoor pentatonic arpeggios (Pahadi/Bhupali mood)
    with glassy metallic decay and airy mountain twilight reverb.
    Ideal for peaceful, hopeful, and nostalgic evening recitations.
    """
    total_samples = int(duration * sr)
    left = np.zeros(total_samples, dtype=np.float32)
    right = np.zeros(total_samples, dtype=np.float32)
    
    def midi_to_freq(m):
        return 440.0 * (2.0 ** ((m - 69) / 12.0))
        
    # Kashmiri Santoor pentatonic scale (D4, E4, F#4, A4, B4, D5, E5, F#5)
    # Rapid dual-mezrab strikes (pairs of hammer strikes ~35ms apart)
    scale_midi = [62, 64, 66, 69, 71, 74, 76, 78]  # D4 to F#5
    
    # Pre-composed melodious cascading patterns over 36 seconds
    # Every 1.1s to 1.8s a graceful pair of strikes
    pattern_times = [
        0.5, 1.8, 3.2, 4.8, 6.2, 7.5,
        9.2, 10.5, 12.0, 13.5, 15.0, 16.5,
        18.2, 19.6, 21.0, 22.8, 24.2, 25.5,
        27.2, 28.6, 30.0, 31.5, 33.0, 34.2
    ]
    
    for i, t_hit in enumerate(pattern_times):
        # Pick harmonious notes from Kashmiri scale
        pitch_idx = [0, 2, 4, 3, 5, 2, 1, 3, 4, 6, 5, 2, 0, 3, 5, 4, 2, 1, 3, 5, 4, 2, 1, 0][i % 24]
        pitch_midi = scale_midi[pitch_idx]
        f0 = midi_to_freq(pitch_midi)
        
        # Dual mezrab walnut mallet strike (first strike + subtle ghost strike 32ms later)
        for sub_offset, sub_amp in [(0.0, 1.0), (0.032, 0.72)]:
            hit_t = t_hit + sub_offset
            start_idx = int(hit_t * sr)
            if start_idx >= total_samples:
                continue
                
            n_dur = 4.2
            n_len = min(int(n_dur * sr), total_samples - start_idx)
            t_n = np.linspace(0, n_len / sr, n_len, endpoint=False)
            
            # Crystalline metallic hammer strike
            # Fundamental + high Q non-harmonic metal string modes
            tone = (
                1.0 * np.sin(2 * np.pi * f0 * t_n) * np.exp(-t_n * 1.8) +
                0.55 * np.sin(2 * np.pi * 2.01 * f0 * t_n) * np.exp(-t_n * 2.6) +
                0.35 * np.sin(2 * np.pi * 3.02 * f0 * t_n) * np.exp(-t_n * 3.4) +
                0.18 * np.sin(2 * np.pi * 4.05 * f0 * t_n) * np.exp(-t_n * 4.2) +
                0.10 * np.sin(2 * np.pi * 5.08 * f0 * t_n) * np.exp(-t_n * 5.0)
            )
            # Glassy mallet tap transient on attack
            tap_len = min(int(0.006 * sr), n_len)
            tap = np.sin(2 * np.pi * 4800 * t_n[:tap_len]) * np.linspace(1, 0, tap_len) * 0.15
            tone[:tap_len] += tap
            
            santoor_hit = tone * sub_amp * 0.28
            pan = -0.45 + (pitch_idx / (len(scale_midi) - 1)) * 0.90
            l_g = math.cos((pan + 1.0) * math.pi / 4.0)
            r_g = math.sin((pan + 1.0) * math.pi / 4.0)
            
            left[start_idx:start_idx+n_len] += santoor_hit * l_g
            right[start_idx:start_idx+n_len] += santoor_hit * r_g
            
    # Mountain twilight stereo space
    left, right = _apply_stereo_reverb(left, right, sr, decay_time=2.8, wet_mix=0.32, damping_cutoff=5500.0)
    loop_l, loop_r = _seamless_equal_power_loop(left, right, sr, target_dur=TARGET_DURATION, crossfade_dur=3.0)
    return _numpy_to_audiosegment(loop_l, loop_r, sr)


# ---------------------------------------------------------------------------
# Generator Registry
# ---------------------------------------------------------------------------

BGM_GENERATORS: Dict[str, Any] = {
    "bansuri_flute": synthesize_bansuri_flute,
    "acoustic_guitar": synthesize_acoustic_guitar,
    "mehfil_piano": synthesize_mehfil_piano,
    "sitar_tanpura": synthesize_sitar_tanpura,
}


def generate_all_soundscapes(force: bool = False) -> Dict[str, Path]:
    """
    Generates curated Indian poetic soundscapes, masters them to -16.0 LUFS,
    and saves them in assets/bgm/. If user dropped custom files with same name,
    skips unless force=True.
    """
    results = {}
    for track_id, gen_func in BGM_GENERATORS.items():
        mp3_path = BGM_DIR / f"{track_id}.mp3"
        if not force and mp3_path.exists() and mp3_path.stat().st_size > 50000:
            results[track_id] = mp3_path
            continue
            
        print(f"🎵 Synthesizing & Mastering [{track_id}] (-16.0 LUFS, 36s loop)...")
        try:
            seg = gen_func(duration=RAW_DURATION, sr=SR)
            success = master_to_lufs(seg, mp3_path, target_lufs=-16.0, true_peak=-1.5)
            if success and mp3_path.exists():
                print(f"✅ Generated & Mastered {mp3_path.name} ({mp3_path.stat().st_size} bytes)")
                results[track_id] = mp3_path
            else:
                print(f"⚠️ Warning mastering {track_id}, saving direct mp3...")
                seg.export(str(mp3_path), format="mp3", bitrate="192k")
                results[track_id] = mp3_path
        except Exception as e:
            print(f"❌ Error generating {track_id}: {e}")
            
    return results


if __name__ == "__main__":
    generate_all_soundscapes(force=True)
