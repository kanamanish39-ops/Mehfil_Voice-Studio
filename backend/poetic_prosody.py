import io
import re
import subprocess
import numpy as np
from pydub import AudioSegment
from backend.config import FFMPEG_PATH

def shape_anti_sentence_punctuation(lines: list[str]) -> list[dict]:
    """
    Shayars do not read flat grammatical sentences; poetry recitation (Taht-ul-lafz)
    requires anti-sentence punctuation shaping:
    - Misra-e-Oola (odd lines: line 0, 2, 4...): Replace full stops with suspense ellipsis '...'
      or soft breath comma ',' to preserve emotional anticipation and vocal lift.
    - Misra-e-Sani (even lines: line 1, 3, 5...): Conclude with a decisive poetic purna-viram '।'
      or rhetorical question mark '?' to anchor the couplet's punchline resolution.
    """
    shaped_units = []
    
    for idx, raw_line in enumerate(lines):
        line = raw_line.strip()
        if not line:
            continue
            
        is_misra_e_sani = (idx % 2 == 1)
        
        # Clean existing excessive trailing punctuation
        cleaned = re.sub(r'[\.।!]+$', '', line).strip()
        has_question = '?' in line or '?' in cleaned or bool(re.search(r'\b(क्यों|कहाँ|कैसे|कब|किधर|किसका|किसकी|क्या)\b', cleaned))
        
        if not is_misra_e_sani:
            # Misra-e-Oola: Setup line, suspense contour
            # Never let it end in a terminal period; end with '...' or ','
            if cleaned.endswith(','):
                shaped_text = cleaned
            else:
                shaped_text = f"{cleaned}..."
        else:
            # Misra-e-Sani: Landing line, poetic resolution
            if has_question:
                cleaned_no_q = re.sub(r'\?+$', '', cleaned).strip()
                shaped_text = f"{cleaned_no_q}?"
            else:
                shaped_text = f"{cleaned}।"
                
        shaped_units.append({
            "line_index": idx,
            "is_misra_e_sani": is_misra_e_sani,
            "raw_text": raw_line,
            "shaped_text": shaped_text
        })
        
    return shaped_units

def clamp_neural_safe_zone(
    target_speed: float,
    target_pitch_semitones: float = 0.0
) -> tuple[int, int, float, float]:
    """
    Direct Neural Vocoder Prosody:
    - Rate: [-25%, +15%] (handled natively by Edge-TTS neural vocoder with zero robotic artifacts)
    - Pitch: [-16Hz, +16Hz] (handled natively by Edge-TTS neural vocoder with zero phase distortion)
    DSP stretch ratio and pitch scale are kept 1.0 (phase-vocoder pitch-shifting disabled to preserve 100% human vocal warmth).
    Returns:
    - (safe_rate_pct, safe_pitch_hz, dsp_stretch_ratio, dsp_pitch_scale)
    """
    req_rate_pct = int(round((target_speed - 1.0) * 100))
    safe_rate_pct = max(-25, min(15, req_rate_pct))

    pitch_val = float(target_pitch_semitones)
    # If passed as semitones (|val| <= 4.5 and is float), convert to Hz (~2Hz per semitone)
    # Otherwise if already in Hz (e.g. -6, -8, +3), keep as Hz
    if abs(pitch_val) <= 4.5 and not isinstance(target_pitch_semitones, int):
        pitch_hz = pitch_val * 2.0
    else:
        pitch_hz = pitch_val

    safe_pitch_hz = max(-16, min(16, int(round(pitch_hz))))

    # Keep DSP stretch and pitch at 1.0 - phase vocoder pitch-shifting is completely omitted
    dsp_stretch_ratio = 1.0
    dsp_pitch_scale = 1.0

    return safe_rate_pct, safe_pitch_hz, dsp_stretch_ratio, dsp_pitch_scale

def apply_dsp_pitch_and_time(
    segment: AudioSegment,
    stretch_ratio: float = 1.0,
    pitch_scale: float = 1.0,
    timbre_profile: str = "default"
) -> AudioSegment:
    """
    Formant-safe physical vocal tract formant EQ:
    Clean transparent no-op to preserve pure original neural TTS vocoder quality
    without unnatural phase artifacts or robotic resonance.
    """
    return segment

def apply_rhyme_landing_ritardando(
    segment: AudioSegment,
    ritardando_factor: float = 0.95,
    taper_db: float = -1.0
) -> AudioSegment:
    """
    Rhyme-Landing Cadence:
    Landing pace is handled naturally by the neural TTS engine across the full line.
    Avoid mid-word slicing and time-stretching to prevent phase glitching and stutter on rhyme words.
    """
    return segment

def apply_studio_vocal_chain(
    segment: AudioSegment,
    dsp_stretch_ratio: float = 1.0
) -> AudioSegment:
    """
    Clean transparent no-op: Preserves natural neural vocal timbre, dynamics, and breath.
    Eliminates all destructive EQ filters, compression, and phase distortions.
    """
    return segment
