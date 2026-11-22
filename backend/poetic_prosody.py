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
    target_pitch_hz: float
) -> tuple[int, int, float, float]:
    """
    Clamps raw Edge-TTS neural prosody strictly inside its vocoder sweet spot:
    - Rate: [-10%, +8%] (prevents metallic warble and phoneme clipping)
    - Pitch: [-4Hz, +4Hz] (prevents unnatural vocoder distortion)
    Calculates remaining time-stretch and musical pitch-shift scale factor for FFmpeg DSP.
    Returns:
    - (safe_rate_pct, safe_pitch_hz, dsp_stretch_ratio, dsp_pitch_scale)
    """
    req_rate_pct = int(round((target_speed - 1.0) * 100))
    req_pitch_hz = int(round(target_pitch_hz))

    safe_rate_pct = max(-10, min(8, req_rate_pct))
    safe_pitch_hz = max(-4, min(4, int(round(req_pitch_hz / 3.0))))

    # Remaining speed time-stretch ratio for DSP
    s_neural = 1.0 + (safe_rate_pct / 100.0)
    if s_neural > 0.05:
        dsp_stretch_ratio = float(target_speed / s_neural)
    else:
        dsp_stretch_ratio = 1.0

    # Remaining musical semitones for DSP pitch shifting
    # Total semitone target: req_pitch_hz / 5.0 semitones
    # Neural shift handles approximately safe_pitch_hz / 3.5 semitones
    total_semitones = req_pitch_hz / 5.0
    neural_semitones = safe_pitch_hz / 3.5
    rem_semitones = total_semitones - neural_semitones
    dsp_pitch_scale = float(2.0 ** (rem_semitones / 12.0))

    return safe_rate_pct, safe_pitch_hz, dsp_stretch_ratio, dsp_pitch_scale

def apply_dsp_pitch_and_time(
    segment: AudioSegment,
    stretch_ratio: float = 1.0,
    pitch_scale: float = 1.0,
    timbre_profile: str = "default"
) -> AudioSegment:
    """
    High-fidelity formant-safe time-stretching, pitch-shifting, and timbre EQ using FFmpeg librubberband.
    """
    if not FFMPEG_PATH or len(segment) < 150:
        return segment

    ratio = max(0.60, min(1.35, stretch_ratio))
    pitch = max(0.70, min(1.40, pitch_scale))

    filters = []
    need_dsp = (abs(ratio - 1.0) > 0.015 or abs(pitch - 1.0) > 0.015)

    if need_dsp:
        filters.append(f"rubberband=pitch={pitch:.4f}:tempo={ratio:.4f}")

    # Timbre coloration EQ per distinct voice personality
    if timbre_profile == "baritone_heavy":
        filters.append("equalizer=f=110:t=q:w=1.2:g=3.5,equalizer=f=3200:t=q:w=1.5:g=-1.0")
    elif timbre_profile == "storyteller_warm":
        filters.append("equalizer=f=180:t=q:w=1.4:g=2.8,equalizer=f=2800:t=q:w=1.5:g=1.2")
    elif timbre_profile == "romantic_tenor":
        filters.append("equalizer=f=2200:t=q:w=1.5:g=2.5,equalizer=f=90:t=q:w=1.0:g=-1.5")
    elif timbre_profile == "classical_orator":
        filters.append("equalizer=f=140:t=q:w=1.0:g=2.2,equalizer=f=1400:t=q:w=1.5:g=1.8")
    elif timbre_profile == "lyrical_soprano":
        filters.append("equalizer=f=3400:t=q:w=1.5:g=2.8,highpass=f=110")
    elif timbre_profile == "expressive_alto":
        filters.append("equalizer=f=240:t=q:w=1.5:g=2.6,equalizer=f=5000:t=q:w=2.0:g=-1.0")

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
            timeout=12
        )
        if proc.returncode == 0 and len(proc.stdout) > 200:
            return AudioSegment.from_file(io.BytesIO(proc.stdout), format="wav")
    except Exception as e:
        print(f"⚠️ apply_dsp_pitch_and_time error: {e}")

    return segment

def apply_rhyme_landing_ritardando(
    segment: AudioSegment,
    ritardando_factor: float = 0.92,
    taper_db: float = -1.5
) -> AudioSegment:
    """
    Rhyme-Landing Ritardando:
    On the closing 30% of even lines (misra-e-sani), decelerates speed by ~8% (factor 0.92)
    and applies a -1.5dB breath taper crossfaded back into the line.
    This creates the authentic human Shayar cadence where the qafiya and radeef linger in the air.
    """
    if len(segment) < 1200 or not FFMPEG_PATH:
        return segment
        
    total_len = len(segment)
    split_point = int(total_len * 0.70)
    
    head_seg = segment[:split_point]
    tail_seg = segment[split_point:]
    
    # Ritardando factor clamped to safe musical limits [0.85, 0.98]
    factor = max(0.85, min(0.98, ritardando_factor))
    
    # Process tail via FFmpeg atempo and volume filter
    try:
        in_io = io.BytesIO()
        tail_seg.export(in_io, format="wav")
        in_bytes = in_io.getvalue()
        
        filter_str = f"atempo={factor:.3f},volume={taper_db:.1f}dB"
        cmd = [
            FFMPEG_PATH, "-y",
            "-f", "wav", "-i", "pipe:0",
            "-af", filter_str,
            "-f", "wav", "pipe:1"
        ]
        
        proc = subprocess.run(
            cmd,
            input=in_bytes,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=8
        )
        
        if proc.returncode == 0 and len(proc.stdout) > 200:
            stretched_tail = AudioSegment.from_file(io.BytesIO(proc.stdout), format="wav")
            # Smooth 25ms crossfade between head and stretched tail
            combined = head_seg.append(stretched_tail, crossfade=min(25, len(head_seg) // 2))
            return combined
    except Exception as e:
        print(f"⚠️ Ritardando notice: {e}")
        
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
        
    # 2. Studio EQ & Compressor chain
    filters.extend([
        "highpass=f=75",
        "equalizer=f=135:t=q:w=1.2:g=3.0",
        "equalizer=f=6500:t=q:w=2.0:g=-2.5",
        "acompressor=threshold=-18dB:ratio=2.5:attack=15:release=120"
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
