import io
import math
from pathlib import Path
import numpy as np
from scipy import signal
from pydub import AudioSegment
from backend.config import setup_ffmpeg, AMBIENT_PIANO_PATH

# Ensure ffmpeg is configured for pydub
setup_ffmpeg()

def generate_ambient_piano_loop(output_path: Path = AMBIENT_PIANO_PATH, duration: float = 40.0) -> Path:
    """
    Procedurally synthesizes a warm, melancholic ambient piano and cello pad loop
    in D minor / A minor using multi-harmonic synthesis, low-pass filtering,
    gentle stereo width, and natural acoustic decay.
    """
    sr = 44100
    total_samples = int(sr * duration)
    t = np.linspace(0, duration, total_samples, endpoint=False)

    # Stereo audio buffers
    left_channel = np.zeros(total_samples, dtype=np.float32)
    right_channel = np.zeros(total_samples, dtype=np.float32)

    def note_freq(midi_pitch):
        return 440.0 * (2.0 ** ((midi_pitch - 69) / 12.0))

    # Helper to generate a single warm piano note
    def generate_piano_note(pitch, start_time, duration_s, vel=0.6, pan=0.0):
        start_idx = int(start_time * sr)
        n_samples = int(duration_s * sr)
        if start_idx >= total_samples:
            return

        end_idx = min(start_idx + n_samples, total_samples)
        actual_n = end_idx - start_idx
        if actual_n <= 0:
            return

        t_note = np.linspace(0, actual_n / sr, actual_n, endpoint=False)
        f0 = note_freq(pitch)

        # Harmonics for a soft, felt upright piano
        harmonics = [
            (1.0, 1.0),
            (2.0, 0.45),
            (3.0, 0.20),
            (4.0, 0.08),
            (5.0, 0.03),
            (6.0, 0.01)
        ]

        wave = np.zeros(actual_n, dtype=np.float32)
        for h_mult, h_amp in harmonics:
            detune = 1.0 + (np.random.rand() - 0.5) * 0.003
            freq = f0 * h_mult * detune
            decay = np.exp(-t_note * (1.2 + h_mult * 0.8))
            wave += (h_amp * np.sin(2 * np.pi * freq * t_note) * decay).astype(np.float32)

        attack_time = 0.015
        attack_samples = int(attack_time * sr)
        envelope = np.ones(actual_n, dtype=np.float32)
        if actual_n > attack_samples:
            envelope[:attack_samples] = np.linspace(0, 1, attack_samples)
        else:
            envelope[:] = np.linspace(0, 1, actual_n)

        envelope *= np.exp(-t_note * 0.65).astype(np.float32)

        release_samples = min(int(0.3 * sr), actual_n)
        if release_samples > 0:
            envelope[-release_samples:] *= np.linspace(1, 0, release_samples)

        note_signal = wave * envelope * vel

        left_gain = math.cos((pan + 1.0) * math.pi / 4.0)
        right_gain = math.sin((pan + 1.0) * math.pi / 4.0)

        left_channel[start_idx:end_idx] += note_signal * left_gain
        right_channel[start_idx:end_idx] += note_signal * right_gain

    # Progression (Soulful D minor Mehfil progression):
    chords = [
        (0.0, 38, [50, 53, 57, 62], [(0.6, 65, 0.4), (1.8, 69, 0.35), (3.2, 62, 0.4), (5.0, 57, 0.35)]),
        (8.0, 34, [46, 50, 53, 57], [(8.6, 60, 0.4), (9.8, 65, 0.35), (11.2, 57, 0.4), (13.0, 53, 0.35)]),
        (16.0, 31, [43, 46, 50, 53], [(16.6, 57, 0.4), (17.8, 62, 0.35), (19.2, 53, 0.4), (21.0, 50, 0.35)]),
        (24.0, 33, [45, 48, 52, 57], [(24.6, 57, 0.4), (25.8, 60, 0.35), (27.2, 64, 0.4), (29.0, 57, 0.35)]),
        (32.0, 38, [50, 53, 57, 62], [(32.6, 65, 0.4), (33.8, 69, 0.35), (35.2, 62, 0.4), (37.0, 57, 0.35)])
    ]

    for start_t, bass_pitch, chord_pitches, arps in chords:
        generate_piano_note(bass_pitch, start_t, 7.8, vel=0.75, pan=-0.2)
        generate_piano_note(bass_pitch + 12, start_t + 0.05, 7.5, vel=0.55, pan=0.1)

        for i, cp in enumerate(chord_pitches):
            pan_val = -0.4 + (i / max(1, len(chord_pitches) - 1)) * 0.8
            delay = 0.03 * (i + 1)
            generate_piano_note(cp, start_t + delay, 7.2, vel=0.45, pan=pan_val)

        for arp_t, arp_p, arp_v in arps:
            generate_piano_note(arp_p, arp_t, 3.5, vel=arp_v, pan=0.3)

    pad_sig_left = np.zeros(total_samples, dtype=np.float32)
    pad_sig_right = np.zeros(total_samples, dtype=np.float32)

    for start_t, bass_pitch, chord_pitches, _ in chords:
        s_idx = int(start_t * sr)
        e_idx = min(s_idx + int(8.0 * sr), total_samples)
        n = e_idx - s_idx
        if n <= 0:
            continue
        t_pad = np.linspace(0, n / sr, n, endpoint=False)

        pad_f0 = note_freq(bass_pitch + 12)
        pad_wave = 0.5 * np.sin(2 * np.pi * pad_f0 * t_pad) + 0.3 * np.sin(2 * np.pi * pad_f0 * 1.5 * t_pad)

        env = np.sin(np.pi * np.linspace(0, 1, n)) ** 1.5
        pad_sig_left[s_idx:e_idx] += (pad_wave * env * 0.15).astype(np.float32)
        pad_sig_right[s_idx:e_idx] += (pad_wave * env * 0.15).astype(np.float32)

    left_total = left_channel + pad_sig_left
    right_total = right_channel + pad_sig_right

    b, a = signal.butter(2, 2800.0 / (sr / 2.0), btype='low')
    left_filtered = signal.lfilter(b, a, left_total)
    right_filtered = signal.lfilter(b, a, right_total)

    delay_samples = int(0.24 * sr)
    feedback = 0.3
    left_reverb = np.copy(left_filtered)
    right_reverb = np.copy(right_filtered)
    for i in range(delay_samples, total_samples):
        left_reverb[i] += right_filtered[i - delay_samples] * feedback
        right_reverb[i] += left_filtered[i - delay_samples] * feedback

    final_left = left_filtered * 0.75 + left_reverb * 0.25
    final_right = right_filtered * 0.75 + right_reverb * 0.25

    peak = max(np.max(np.abs(final_left)), np.max(np.abs(final_right)), 1e-6)
    target_peak = 0.65
    final_left = (final_left / peak) * target_peak
    final_right = (final_right / peak) * target_peak

    interleaved = np.empty((total_samples * 2,), dtype=np.int16)
    interleaved[0::2] = np.clip(final_left * 32767.0, -32767, 32767).astype(np.int16)
    interleaved[1::2] = np.clip(final_right * 32767.0, -32767, 32767).astype(np.int16)

    audio_segment = AudioSegment(
        interleaved.tobytes(),
        frame_rate=sr,
        sample_width=2,
        channels=2
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    audio_segment.export(str(output_path), format="mp3", bitrate="192k")
    return output_path

def mix_voice_with_ambient(
    voice_audio: AudioSegment,
    ambient_path: Path = AMBIENT_PIANO_PATH,
    ambient_gain_db: float = -20.0,
    intro_swell_ms: int = 1000,
    outro_fade_ms: int = 2000
) -> AudioSegment:
    """
    Softly mixes the voiceover with ambient piano at -20 dB so the voice
    remains crystal clear and emotionally grounded.
    """
    if not ambient_path.exists():
        generate_ambient_piano_loop(ambient_path)

    ambient_raw = AudioSegment.from_file(ambient_path)
    if ambient_raw.channels == 1:
        ambient_raw = ambient_raw.set_channels(2)
    if ambient_raw.frame_rate != 44100:
        ambient_raw = ambient_raw.set_frame_rate(44100)

    voice = voice_audio.set_frame_rate(44100)
    if voice.channels == 1:
        voice = voice.set_channels(2)

    total_voice_duration = len(voice)
    total_target_duration = intro_swell_ms + total_voice_duration + outro_fade_ms

    ambient_loop = ambient_raw
    while len(ambient_loop) < total_target_duration:
        ambient_loop = ambient_loop.append(ambient_raw, crossfade=1500)

    ambient_loop = ambient_loop[:total_target_duration]
    ambient_loop = ambient_loop + ambient_gain_db

    ambient_processed = ambient_loop.fade_in(intro_swell_ms).fade_out(outro_fade_ms)

    silence_intro = AudioSegment.silent(duration=intro_swell_ms, frame_rate=44100)
    silence_outro = AudioSegment.silent(duration=outro_fade_ms, frame_rate=44100)
    positioned_voice = silence_intro + voice + silence_outro

    mixed_audio = ambient_processed.overlay(positioned_voice)

    from pydub.effects import normalize
    mixed_audio = normalize(mixed_audio, headroom=0.5)

    return mixed_audio

def apply_warm_mehfil_acoustics(
    audio_segment: AudioSegment,
    acoustic_profile: str = "classic_mehfil",
    pitch_hz: int = -3
) -> AudioSegment:
    """
    Applies crystalline acoustic staging tailored to the chosen reciter style (अंदाज़-ए-बयाँ):
    - 'close_mic_intimate': 100% dry, pristine direct vocal with maximum crystalline presence.
    - 'classic_mehfil': Warm acoustic room depth (95% dry) keeping full 20kHz bandwidth and consonant crispness.
    - 'dark_melancholy': Deep, intimate midnight atmosphere with velvet clarity and zero high-frequency truncation.
    - 'mushaira_resonant': Dynamic stage projection with spacious mushaira hall depth and crisp articulation.
    """
    if len(audio_segment) < 200 or acoustic_profile == "close_mic_intimate":
        return audio_segment

    sr = audio_segment.frame_rate
    samples = np.array(audio_segment.get_array_of_samples(), dtype=np.float32)
    is_stereo = audio_segment.channels == 2
    if is_stereo:
        samples = samples.reshape((-1, 2))

    # The direct voice stays 100% full-bandwidth and crystal clear (no low-pass cutoff).
    direct_voice = samples

    # Subtle acoustic reflection parameters (subtle room aura at -22dB to -26dB)
    if acoustic_profile == "dark_melancholy":
        taps = [(int(sr * 0.042), 0.05), (int(sr * 0.085), 0.03)]
        wet_mix = 0.06
    elif acoustic_profile == "mushaira_resonant":
        taps = [(int(sr * 0.035), 0.07), (int(sr * 0.075), 0.05), (int(sr * 0.120), 0.03)]
        wet_mix = 0.08
    else:
        # Classic Mehfil
        taps = [(int(sr * 0.036), 0.06), (int(sr * 0.068), 0.04)]
        wet_mix = 0.05

    # Band-pass the reflection send only (350Hz - 6000Hz) to prevent low-end mud and harsh sibilant splash
    b_hp, a_hp = signal.butter(1, 350.0 / (sr / 2.0), btype='high')
    b_lp, a_lp = signal.butter(1, 6000.0 / (sr / 2.0), btype='low')

    if is_stereo:
        send = np.zeros_like(direct_voice)
        send[:, 0] = signal.lfilter(b_lp, a_lp, signal.lfilter(b_hp, a_hp, direct_voice[:, 0]))
        send[:, 1] = signal.lfilter(b_lp, a_lp, signal.lfilter(b_hp, a_hp, direct_voice[:, 1]))
    else:
        send = signal.lfilter(b_lp, a_lp, signal.lfilter(b_hp, a_hp, direct_voice))

    reverb = np.zeros_like(send)
    for delay, gain in taps:
        if len(send) > delay:
            reverb[delay:] += send[:-delay] * gain

    dry_mix = 1.0 - wet_mix
    final = direct_voice * dry_mix + reverb * wet_mix
    max_val = np.max(np.abs(final))
    if max_val > 0:
        final = final / max_val * 31500.0
    final = np.clip(final, -32767, 32767).astype(np.int16)

    return AudioSegment(
        final.tobytes(),
        frame_rate=sr,
        sample_width=2,
        channels=audio_segment.channels
    )
