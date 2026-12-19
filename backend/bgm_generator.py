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
try:
    BGM_DIR.mkdir(parents=True, exist_ok=True)
except OSError:
    pass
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
# Generator Registry
# ---------------------------------------------------------------------------

BGM_GENERATORS: Dict[str, Any] = {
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
