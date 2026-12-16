import numpy as np
from scipy import signal
from pydub import AudioSegment
from backend.config import setup_ffmpeg

# Ensure ffmpeg is configured for pydub
setup_ffmpeg()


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

    # Calibrated acoustic reflection parameters matched to reciting method
    if acoustic_profile in ("studio_kavya", "studio_kavya_melancholy", "studio_kavya_intimate"):
        # Intimate Signature Studio room reverb: 13-17% wet mix, 0.85-1.0s warm smooth exponential decay
        wet_mix = (
            0.17 if acoustic_profile == "studio_kavya_melancholy"
            else (0.13 if acoustic_profile == "studio_kavya_intimate" else 0.15)
        )
        tap_times_s = (0.028, 0.049, 0.074, 0.106, 0.145, 0.195, 0.255, 0.330, 0.420, 0.530, 0.655, 0.790, 0.920)
        taps = [(int(sr * t_s), round(0.24 * float(np.exp(-t_s / 0.32)), 4)) for t_s in tap_times_s]
        hp_hz, lp_hz = 240.0, 5200.0
    elif acoustic_profile == "dark_melancholy":
        taps = [(int(sr * 0.046), 0.08), (int(sr * 0.095), 0.05)]
        wet_mix = 0.11
        hp_hz, lp_hz = 350.0, 6000.0
    elif acoustic_profile == "mushaira_resonant":
        taps = [(int(sr * 0.036), 0.10), (int(sr * 0.078), 0.07), (int(sr * 0.128), 0.04)]
        wet_mix = 0.14
        hp_hz, lp_hz = 350.0, 6000.0
    else:
        # Classic Mehfil
        taps = [(int(sr * 0.038), 0.07), (int(sr * 0.072), 0.04)]
        wet_mix = 0.08
        hp_hz, lp_hz = 350.0, 6000.0

    # Band-pass the reflection send only to prevent low-end mud and harsh sibilant splash
    b_hp, a_hp = signal.butter(1, hp_hz / (sr / 2.0), btype='high')
    b_lp, a_lp = signal.butter(1, lp_hz / (sr / 2.0), btype='low')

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
