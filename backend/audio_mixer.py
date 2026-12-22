from __future__ import annotations

from pydub import AudioSegment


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

    try:
        import numpy as np
        from scipy import signal
    except ImportError:
        import array
        import math

        sr = max(8000, int(audio_segment.frame_rate or 44100))
        samples = array.array("h", audio_segment.raw_data)
        if not samples:
            return audio_segment
        wet_mix = 0.11 if acoustic_profile == "dark_melancholy" else (0.14 if acoustic_profile == "mushaira_resonant" else 0.08)
        delay_frames = max(1, int(sr * 0.038))
        ch = max(1, int(audio_segment.channels or 1))
        step = delay_frames * ch
        hp_a = math.exp(-2.0 * math.pi * 350.0 / sr)
        prev_in = [0.0] * ch
        prev_hp = [0.0] * ch
        out = array.array("h", [0] * len(samples))
        for i in range(len(samples)):
            c = i % ch
            x = float(samples[i])
            hp = hp_a * (prev_hp[c] + x - prev_in[c])
            prev_in[c] = x
            prev_hp[c] = hp
            echo = float(samples[i - step]) * 0.08 if i >= step else 0.0
            val = x * (1.0 - wet_mix) + (hp * 0.06 + echo) * wet_mix
            out[i] = max(-32767, min(32767, int(round(val))))
        return audio_segment._spawn(out.tobytes())

    sr = audio_segment.frame_rate
    samples = np.array(audio_segment.get_array_of_samples(), dtype=np.float32)
    is_stereo = audio_segment.channels == 2
    if is_stereo:
        samples = samples.reshape((-1, 2))

    # The direct voice stays 100% full-bandwidth and crystal clear (no low-pass cutoff).
    direct_voice = samples

    # Calibrated acoustic reflection parameters matched to reciting method
    if acoustic_profile == "dark_melancholy":
        taps = [(int(sr * 0.046), 0.08), (int(sr * 0.095), 0.05)]
        wet_mix = 0.11
    elif acoustic_profile == "mushaira_resonant":
        taps = [(int(sr * 0.036), 0.10), (int(sr * 0.078), 0.07), (int(sr * 0.128), 0.04)]
        wet_mix = 0.14
    else:
        # Classic Mehfil
        taps = [(int(sr * 0.038), 0.07), (int(sr * 0.072), 0.04)]
        wet_mix = 0.08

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
