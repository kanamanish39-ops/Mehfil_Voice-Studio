def clamp_neural_safe_zone(
    target_speed: float,
    target_pitch_semitones: float = 0.0
) -> tuple[int, int, float, float]:
    """
    Direct Neural Vocoder Prosody (Clean Calibrated Zone):
    - Rate: [-12%, +16%]
    - Pitch: [-4Hz, +4Hz]
    DSP stretch ratio and pitch scale stay 1.0 (phase-vocoder stretching omitted).
    """
    req_rate_pct = int(round((target_speed - 1.0) * 100))
    safe_rate_pct = max(-12, min(16, req_rate_pct))

    pitch_val = float(target_pitch_semitones)
    if abs(pitch_val) <= 4.5 and not isinstance(target_pitch_semitones, int):
        pitch_hz = pitch_val * 2.0
    else:
        pitch_hz = pitch_val

    safe_pitch_hz = max(-4, min(4, int(round(pitch_hz))))
    return safe_rate_pct, safe_pitch_hz, 1.0, 1.0
