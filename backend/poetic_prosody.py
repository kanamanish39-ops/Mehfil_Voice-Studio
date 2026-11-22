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
    Formant-safe physical vocal tract formant EQ for studio crystal clarity.
    Phase-vocoder pitch-shifting (rubberband) is completely omitted on human vocals
    to eliminate metallic comb-filtering and robotic resonance.
    """
    if not FFMPEG_PATH or len(segment) < 150:
        return segment

    filters = []

    # Physical human vocal tract & crystal clarity formant EQ
    if timbre_profile == "baritone_heavy":
        # Deep chest fundamental + de-mud cut at 340Hz + presence at 3.8kHz + air sheen
        filters.append("equalizer=f=105:t=q:w=1.2:g=3.2,equalizer=f=340:t=q:w=1.8:g=-2.5,equalizer=f=3800:t=q:w=1.5:g=2.2,treble=g=2.2:f=10000")
    elif timbre_profile == "storyteller_warm":
        # Intimate proximity warmth + de-mud + clear presence + air sheen
        filters.append("equalizer=f=160:t=q:w=1.2:g=2.2,equalizer=f=360:t=q:w=1.8:g=-2.0,equalizer=f=3200:t=q:w=1.5:g=2.2,treble=g=2.2:f=10500")
    elif timbre_profile == "romantic_tenor":
        # Youthful romantic tenor: sub-rumble cut, de-mud, bright forward sheen, breath air
        filters.append("highpass=f=110,equalizer=f=340:t=q:w=1.8:g=-2.2,equalizer=f=2800:t=q:w=1.5:g=3.0,treble=g=2.8:f=10500")
    elif timbre_profile == "classical_orator":
        # Lucknow Tehzeeb / Orator: tight low-end, vowel clarity, crisp nuqta friction at 4.5kHz, brilliant air
        filters.append("highpass=f=90,equalizer=f=1400:t=q:w=1.5:g=2.0,equalizer=f=4500:t=q:w=1.5:g=3.2,treble=g=2.6:f=11000")
    elif timbre_profile == "lyrical_soprano":
        # Sweet Lyrical Soprano: highpass bass rumble, open vocal air & silky presence
        filters.append("highpass=f=125,equalizer=f=3600:t=q:w=1.5:g=3.2,treble=g=3.5:f=11000")
    elif timbre_profile == "expressive_alto":
        # Deep Contralto / Melancholic Shayara: deep warm body, de-mud cut at 420Hz, crystalline presence at 4.2kHz, air sheen
        filters.append("equalizer=f=210:t=q:w=1.2:g=2.8,equalizer=f=420:t=q:w=1.8:g=-2.5,equalizer=f=4200:t=q:w=1.5:g=2.8,treble=g=2.5:f=10000")
    elif timbre_profile == "expressive_soprano":
        # Classic Expressive Hindi Soprano: balanced vocal body, clear articulation, crystal sheen
        filters.append("highpass=f=95,equalizer=f=280:t=q:w=1.2:g=1.8,equalizer=f=3800:t=q:w=1.5:g=2.8,treble=g=2.8:f=10500")

    if not filters:
        return segment

    filter_chain = ",".join(filters)
    try:
        in_io = io.BytesIO()
        segment.export(in_io, format="wav")
        cmd = [
            FFMPEG_PATH, "-y",
            "-f", "wav", "-i", "pipe:0",
            "-af", filter_chain,
            "-f", "wav", "pipe:1"
        ]
        proc = subprocess.run(
            cmd,
            input=in_io.getvalue(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=14
        )
        if proc.returncode == 0 and len(proc.stdout) > 200:
            return AudioSegment.from_file(io.BytesIO(proc.stdout), format="wav")
    except Exception as e:
        print(f"⚠️ apply_dsp_pitch_and_time error: {e}")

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
    Mastering chain for poetry voice track:
    1. WSOLA time stretch via atempo if dsp_stretch_ratio differs from 1.0
    2. High-pass filter at 75Hz (strips mic rumble / sub-bass pops)
    3. Warm broadcast chest EQ (+3.0dB boost at 135Hz, Q=1.2)
    4. Subtle de-essing (-2.5dB dip at 6500Hz, Q=2.0)
    5. Gentle leveling compression (-18dB threshold, 2.5:1 ratio, 15ms attack, 120ms release)
    """
    if not FFMPEG_PATH or len(segment) < 200:
        return segment
        
    filters = []
    
    # 1. DSP atempo if needed
    if abs(dsp_stretch_ratio - 1.0) > 0.01:
        ratio = max(0.65, min(1.40, dsp_stretch_ratio))
        # atempo supports 0.5 to 2.0 per instance
        filters.append(f"atempo={ratio:.3f}")
        
    # 2. Studio Crystal Clarity EQ & Compressor chain
    filters.extend([
        "highpass=f=80",
        "equalizer=f=340:t=q:w=1.8:g=-2.2",
        "equalizer=f=4200:t=q:w=1.5:g=2.2",
        "treble=g=2.2:f=10000:t=q:w=1.0",
        "acompressor=threshold=-19dB:ratio=2.2:attack=12:release=140:makeup=1.2"
    ])
    
    filter_chain = ",".join(filters)
    
    try:
        in_io = io.BytesIO()
        segment.export(in_io, format="wav")
        in_bytes = in_io.getvalue()
        
        cmd = [
            FFMPEG_PATH, "-y",
            "-f", "wav", "-i", "pipe:0",
            "-af", filter_chain,
            "-f", "wav", "pipe:1"
        ]
        
        proc = subprocess.run(
            cmd,
            input=in_bytes,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=12
        )
        
        if proc.returncode == 0 and len(proc.stdout) > 200:
            return AudioSegment.from_file(io.BytesIO(proc.stdout), format="wav")
    except Exception as e:
        print(f"⚠️ Studio vocal chain notice: {e}")
        
    return segment
