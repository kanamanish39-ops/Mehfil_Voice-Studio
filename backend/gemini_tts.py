"""
Mehfil Voice Studio — Google Gemini 3.8 TTS Provider (Free Tier Cloud Voices)
=============================================================================
Integrates Google AI Studio's Gemini 3.8 Flash TTS (`gemini-3.8-flash-tts`)
and Flash-Lite fallback (`gemini-3.8-flash-lite-tts`) via the official REST
Interactions API (`POST /v1beta/interactions`).

Design goals:
- Zero extra Python dependencies (uses `requests`, already in requirements.txt).
- Works identically on local studio and Vercel serverless (`bom1`).
- Never leaks `GEMINI_API_KEY` to logs, responses, or client bundles.
- Graceful fallback to native Indian Edge-TTS if `GEMINI_API_KEY` is unset or
  hits free-tier rate limits (HTTP 429).
"""

from __future__ import annotations

import base64
import io
import os
import subprocess
from typing import Any, Dict, List, Optional, Tuple

import requests
from pydub import AudioSegment

from backend.config import FFMPEG_PATH

GEMINI_INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
DEFAULT_GEMINI_TTS_MODEL = "gemini-3.8-flash-tts"
FALLBACK_GEMINI_TTS_MODEL = "gemini-3.8-flash-lite-tts"

# Curated Gemini 3.8 Studio Voices tuned for Hindi / Urdu / Hinglish Shayari
GEMINI_TTS_VOICES: List[Dict[str, Any]] = [
    {
        "id": "gemini-sulafat",
        "gemini_voice": "Sulafat",
        "name": "Noor (नूर) — Gemini Warm Ghazal",
        "short_name": "Noor (Gemini)",
        "display_name": "Noor (नूर) — Gemini Warm Ghazal",
        "gender": "female",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Hindi",
        "languages": ["hindi", "urdu", "hinglish"],
        "group": "Gemini 3.8 Studio Voices",
        "engine": "gemini_tts",
        "badge": "GEMINI 3.8 • FREE KEY",
        "persona": "Warm, intimate Gemini 3.8 poetic voice (Sulafat) crafted for ghazals, late-night nazms & Hinglish",
        "timbre": "Warm Lyric • Gemini 3.8",
        "timbre_profile": "expressive_soprano",
        "rate_offset": 0,
        "pitch_offset": 0,
        "base_rate": 0,
        "base_pitch": 0,
        "pitch_semitones": 0.0,
        "waqfa_scale": 1.00,
        "compiler": "hi_in_sahityik",
        "poetic_score": 97,
        "is_poetic_pick": True,
        "synthesis_voice_id": "Sulafat",
        "fallback_voice_id": "hi-IN-SwaraNeural",
        "tags": ["gemini", "hindi", "urdu", "hinglish", "warm", "female", "poetic_pick"],
    },
    {
        "id": "gemini-vindemiatrix",
        "gemini_voice": "Vindemiatrix",
        "name": "Zoya (ज़ोया) — Gemini Gentle Velvet",
        "short_name": "Zoya (Gemini)",
        "display_name": "Zoya (ज़ोया) — Gemini Gentle Velvet",
        "gender": "female",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Hindi",
        "languages": ["hindi", "urdu"],
        "group": "Gemini 3.8 Studio Voices",
        "engine": "gemini_tts",
        "badge": "GEMINI 3.8 • FREE KEY",
        "persona": "Gentle, soft-spoken Gemini 3.8 poetess (Vindemiatrix) ideal for emotional shers & whispers",
        "timbre": "Gentle Soft • Gemini 3.8",
        "timbre_profile": "expressive_soprano",
        "rate_offset": 0,
        "pitch_offset": 0,
        "base_rate": 0,
        "base_pitch": 0,
        "pitch_semitones": 0.0,
        "waqfa_scale": 1.05,
        "compiler": "hi_in_sahityik",
        "poetic_score": 96,
        "is_poetic_pick": False,
        "synthesis_voice_id": "Vindemiatrix",
        "fallback_voice_id": "hi-IN-SwaraNeural",
        "tags": ["gemini", "hindi", "urdu", "gentle", "soft", "female"],
    },
    {
        "id": "gemini-zephyr",
        "gemini_voice": "Zephyr",
        "name": "Aanya (आन्या) — Gemini Bright Soprano",
        "short_name": "Aanya (Gemini)",
        "display_name": "Aanya (आन्या) — Gemini Bright Soprano",
        "gender": "female",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Hindi",
        "languages": ["hindi", "hinglish"],
        "group": "Gemini 3.8 Studio Voices",
        "engine": "gemini_tts",
        "badge": "GEMINI 3.8 • FREE KEY",
        "persona": "Bright, clear Gemini 3.8 soprano (Zephyr) suited for lyrical poetry, reels & modern Hinglish",
        "timbre": "Bright Soprano • Gemini 3.8",
        "timbre_profile": "expressive_soprano",
        "rate_offset": 0,
        "pitch_offset": 0,
        "base_rate": 0,
        "base_pitch": 0,
        "pitch_semitones": 0.5,
        "waqfa_scale": 1.00,
        "compiler": "hi_in_sahityik",
        "poetic_score": 95,
        "is_poetic_pick": False,
        "synthesis_voice_id": "Zephyr",
        "fallback_voice_id": "hi-IN-SwaraNeural",
        "tags": ["gemini", "hindi", "hinglish", "bright", "soprano", "female"],
    },
    {
        "id": "gemini-erinome",
        "gemini_voice": "Erinome",
        "name": "Tara (तारा) — Gemini Clear Classical",
        "short_name": "Tara (Gemini)",
        "display_name": "Tara (तारा) — Gemini Clear Classical",
        "gender": "female",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Hindi",
        "languages": ["hindi", "urdu"],
        "group": "Gemini 3.8 Studio Voices",
        "engine": "gemini_tts",
        "badge": "GEMINI 3.8 • FREE KEY",
        "persona": "Crisp, articulate Gemini 3.8 narrator (Erinome) with refined Taht-ul-Lafz diction",
        "timbre": "Clear Literary • Gemini 3.8",
        "timbre_profile": "expressive_soprano",
        "rate_offset": 0,
        "pitch_offset": 0,
        "base_rate": 0,
        "base_pitch": 0,
        "pitch_semitones": 0.0,
        "waqfa_scale": 1.00,
        "compiler": "hi_in_sahityik",
        "poetic_score": 95,
        "is_poetic_pick": False,
        "synthesis_voice_id": "Erinome",
        "fallback_voice_id": "hi-IN-SwaraNeural",
        "tags": ["gemini", "hindi", "urdu", "clear", "classical", "female"],
    },
    {
        "id": "gemini-algieba",
        "gemini_voice": "Algieba",
        "name": "Aarish (आरिश) — Gemini Smooth Shayar",
        "short_name": "Aarish (Gemini)",
        "display_name": "Aarish (आरिश) — Gemini Smooth Shayar",
        "gender": "male",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Hindi",
        "languages": ["hindi", "urdu", "hinglish"],
        "group": "Gemini 3.8 Studio Voices",
        "engine": "gemini_tts",
        "badge": "GEMINI 3.8 • FREE KEY",
        "persona": "Smooth, velvety Gemini 3.8 male shayar (Algieba) with romantic late-night warmth",
        "timbre": "Smooth Baritone • Gemini 3.8",
        "timbre_profile": "poetic_tenor",
        "rate_offset": 0,
        "pitch_offset": 0,
        "base_rate": 0,
        "base_pitch": 0,
        "pitch_semitones": 0.0,
        "waqfa_scale": 1.02,
        "compiler": "hi_in_sahityik",
        "poetic_score": 97,
        "is_poetic_pick": True,
        "synthesis_voice_id": "Algieba",
        "fallback_voice_id": "hi-IN-MadhurNeural",
        "tags": ["gemini", "hindi", "urdu", "hinglish", "smooth", "male", "poetic_pick"],
    },
    {
        "id": "gemini-gacrux",
        "gemini_voice": "Gacrux",
        "name": "Zafar (ज़फ़र) — Gemini Mature Ustad",
        "short_name": "Zafar (Gemini)",
        "display_name": "Zafar (ज़फ़र) — Gemini Mature Ustad",
        "gender": "male",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Hindi",
        "languages": ["hindi", "urdu"],
        "group": "Gemini 3.8 Studio Voices",
        "engine": "gemini_tts",
        "badge": "GEMINI 3.8 • FREE KEY",
        "persona": "Mature, seasoned Gemini 3.8 mushaira voice (Gacrux) with deep reflective poise",
        "timbre": "Mature Deep • Gemini 3.8",
        "timbre_profile": "baritone_heavy",
        "rate_offset": 0,
        "pitch_offset": 0,
        "base_rate": 0,
        "base_pitch": 0,
        "pitch_semitones": -0.5,
        "waqfa_scale": 1.06,
        "compiler": "hi_in_sahityik",
        "poetic_score": 96,
        "is_poetic_pick": False,
        "synthesis_voice_id": "Gacrux",
        "fallback_voice_id": "hi-IN-MadhurNeural",
        "tags": ["gemini", "hindi", "urdu", "mature", "mushaira", "male"],
    },
    {
        "id": "gemini-charon",
        "gemini_voice": "Charon",
        "name": "Vikram (विक्रम) — Gemini Poised Narrator",
        "short_name": "Vikram (Gemini)",
        "display_name": "Vikram (विक्रम) — Gemini Poised Narrator",
        "gender": "male",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Hindi",
        "languages": ["hindi", "hinglish"],
        "group": "Gemini 3.8 Studio Voices",
        "engine": "gemini_tts",
        "badge": "GEMINI 3.8 • FREE KEY",
        "persona": "Balanced, grounded Gemini 3.8 storyteller (Charon) for nazms & spoken-word essays",
        "timbre": "Poised Storyteller • Gemini 3.8",
        "timbre_profile": "classical_orator",
        "rate_offset": 0,
        "pitch_offset": 0,
        "base_rate": 0,
        "base_pitch": 0,
        "pitch_semitones": 0.0,
        "waqfa_scale": 1.00,
        "compiler": "hi_in_sahityik",
        "poetic_score": 95,
        "is_poetic_pick": False,
        "synthesis_voice_id": "Charon",
        "fallback_voice_id": "hi-IN-MadhurNeural",
        "tags": ["gemini", "hindi", "hinglish", "storyteller", "male"],
    },
    {
        "id": "gemini-orus",
        "gemini_voice": "Orus",
        "name": "Raghav (राघव) — Gemini Stage Dramatic",
        "short_name": "Raghav (Gemini)",
        "display_name": "Raghav (राघव) — Gemini Stage Dramatic",
        "gender": "male",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Hindi",
        "languages": ["hindi", "urdu"],
        "group": "Gemini 3.8 Studio Voices",
        "engine": "gemini_tts",
        "badge": "GEMINI 3.8 • FREE KEY",
        "persona": "Firm, commanding Gemini 3.8 kavi-sammelan voice (Orus) for bold, resonant couplets",
        "timbre": "Firm Dramatic • Gemini 3.8",
        "timbre_profile": "baritone_heavy",
        "rate_offset": 0,
        "pitch_offset": 0,
        "base_rate": 0,
        "base_pitch": 0,
        "pitch_semitones": -0.5,
        "waqfa_scale": 1.02,
        "compiler": "hi_in_sahityik",
        "poetic_score": 94,
        "is_poetic_pick": False,
        "synthesis_voice_id": "Orus",
        "fallback_voice_id": "hi-IN-MadhurNeural",
        "tags": ["gemini", "hindi", "urdu", "dramatic", "firm", "male"],
    },
]

GEMINI_TTS_VOICES_BY_ID: Dict[str, Dict[str, Any]] = {v["id"]: v for v in GEMINI_TTS_VOICES}

_EMOTION_STYLE_MAP: Dict[str, str] = {
    "neutral": "poised, literary, warm Taht-ul-Lafz poetry recitation",
    "sad": "tender, melancholic, quiet heartbreak with soft lingering endings",
    "romantic": "intimate, velvety, affectionate late-night ghazal delivery",
    "calm": "serene, contemplative, Sufi-inspired unhurried recitation",
    "whispering": "soft close-mic whisper, delicate and deeply intimate",
    "serious": "solemn, dignified, reflective literary gravity",
    "happy": "warm, luminous, gently smiling poetic tone",
    "angry": "intense, passionate, controlled poetic conviction without shouting",
    "excited": "bright, uplifted, heartfelt enthusiasm",
    "friendly": "approachable, warm, conversational storytelling",
    "fearful": "hushed, fragile, trembling suspense",
    "narration": "classic radio broadcast storyteller with crisp diction",
}


class GeminiTTSUnavailableError(RuntimeError):
    """Raised when Gemini TTS cannot run (missing API key, quota exhaustion, or network error)."""


def get_gemini_api_key() -> str:
    return (os.environ.get("GEMINI_API_KEY") or "").strip()


def is_gemini_tts_configured() -> bool:
    return bool(get_gemini_api_key())


def get_gemini_tts_models() -> Tuple[str, ...]:
    primary = (os.environ.get("GEMINI_TTS_MODEL") or DEFAULT_GEMINI_TTS_MODEL).strip() or DEFAULT_GEMINI_TTS_MODEL
    if primary == FALLBACK_GEMINI_TTS_MODEL:
        return (primary,)
    return (primary, FALLBACK_GEMINI_TTS_MODEL)


def get_gemini_voice_catalog() -> List[Dict[str, Any]]:
    return [dict(v) for v in GEMINI_TTS_VOICES]


def build_gemini_style_direction(
    emotion_key: str = "neutral",
    intensity_key: str = "balanced",
    is_misra_e_sani: bool = False,
) -> str:
    base = _EMOTION_STYLE_MAP.get((emotion_key or "neutral").strip().lower(), _EMOTION_STYLE_MAP["neutral"])
    intensity = (intensity_key or "balanced").strip().lower()
    if intensity == "subtle":
        nuance = "subtle restrained nuance"
    elif intensity == "expressive":
        nuance = "deeply expressive emotional phrasing"
    else:
        nuance = "balanced poetic restraint"

    cadence = (
        "gentle downward resolution on the final rhyme word"
        if is_misra_e_sani
        else "softly lifted expectant ending"
    )
    return f"Indian Hindi/Urdu poetry reciter, {base}, {nuance}, {cadence}"


def extract_audio_bytes_from_interaction(payload: Dict[str, Any]) -> bytes:
    """
    Extracts base64-encoded audio bytes from a Gemini REST `POST /v1beta/interactions`
    JSON response (`steps[].content[]` where `type == "audio"`).
    """
    last_b64: Optional[str] = None
    for step in payload.get("steps") or []:
        if not isinstance(step, dict):
            continue
        if step.get("type") not in ("model_output", None):
            continue
        for item in step.get("content") or []:
            if isinstance(item, dict) and item.get("type") == "audio" and item.get("data"):
                last_b64 = str(item["data"])

    if not last_b64:
        out_audio = payload.get("output_audio")
        if isinstance(out_audio, dict) and out_audio.get("data"):
            last_b64 = str(out_audio["data"])

    if not last_b64:
        raise GeminiTTSUnavailableError("Gemini TTS response did not include audio output bytes.")

    try:
        audio_bytes = base64.b64decode(last_b64)
    except Exception as exc:
        raise GeminiTTSUnavailableError(f"Failed to decode Gemini TTS audio payload: {exc}") from exc

    if len(audio_bytes) < 128:
        raise GeminiTTSUnavailableError("Gemini TTS returned empty/corrupt audio bytes.")
    return audio_bytes


def _apply_speed_atempo(segment: AudioSegment, speed: float) -> AudioSegment:
    clamped = max(0.75, min(1.35, float(speed or 1.0)))
    if abs(clamped - 1.0) < 0.03:
        return segment
    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
    try:
        buf = io.BytesIO()
        segment.export(buf, format="wav")
        proc = subprocess.Popen(
            [
                ffmpeg_bin, "-y", "-f", "wav", "-i", "pipe:0",
                "-af", f"atempo={clamped:.3f}",
                "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le",
                "-f", "wav", "pipe:1",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        out_bytes, _ = proc.communicate(input=buf.getvalue())
        if proc.returncode == 0 and len(out_bytes) > 200:
            return AudioSegment.from_file(io.BytesIO(out_bytes), format="wav")
    except Exception:
        pass
    return segment


def synthesize_phrase_gemini_tts(
    text: str,
    voice: str = "Sulafat",
    emotion_key: str = "neutral",
    intensity_key: str = "balanced",
    is_misra_e_sani: bool = False,
    speed: float = 1.0,
    timeout_sec: int = 25,
) -> Tuple[AudioSegment, str]:
    """
    Synthesizes a single poetic line via Gemini 3.8 TTS REST API (`v1beta/interactions`).
    Returns `(AudioSegment_44100_mono, model_used)`.
    Raises `GeminiTTSUnavailableError` when the key is missing or quota/API fails so
    callers can gracefully fall back to native Indian Edge-TTS.
    """
    api_key = get_gemini_api_key()
    if not api_key:
        raise GeminiTTSUnavailableError("GEMINI_API_KEY is not configured.")

    clean_text = (text or "").strip()
    if not clean_text:
        raise ValueError("Cannot synthesize empty text with Gemini TTS.")

    style_dir = build_gemini_style_direction(
        emotion_key=emotion_key,
        intensity_key=intensity_key,
        is_misra_e_sani=is_misra_e_sani,
    )

    headers = {
        "x-goog-api-key": api_key,
        "Content-Type": "application/json",
    }

    last_err: Optional[str] = None
    for model_name in get_gemini_tts_models():
        body = {
            "model": model_name,
            "input": [{
                "type": "user_input",
                "content": [{
                    "type": "text",
                    "text": clean_text,
                    "annotations": [{
                        "type": "speech_metadata",
                        "style": style_dir,
                    }],
                }],
            }],
            "response_format": {
                "type": "audio",
                "mime_type": "audio/wav",
                "sample_rate": 24000,
            },
            "generation_config": {
                "speech_config": [{"voice": voice}],
            },
        }

        try:
            resp = requests.post(
                GEMINI_INTERACTIONS_URL,
                headers=headers,
                json=body,
                timeout=timeout_sec,
            )
        except Exception as exc:
            last_err = f"Gemini TTS network error ({model_name}): {exc}"
            continue

        if resp.status_code == 200:
            payload = resp.json()
            wav_bytes = extract_audio_bytes_from_interaction(payload)
            seg = AudioSegment.from_file(io.BytesIO(wav_bytes), format="wav")
            seg = seg.set_frame_rate(44100).set_channels(1).set_sample_width(2)
            seg = _apply_speed_atempo(seg, speed)
            return seg, model_name

        # Never echo request headers/key — keep only safe HTTP status & truncated error detail
        err_snippet = (resp.text or "")[:180].replace("\n", " ")
        last_err = f"Gemini TTS HTTP {resp.status_code} ({model_name}): {err_snippet}"

        # Retry on alternate model only for quota/rate-limit/transient server/model errors
        if resp.status_code not in (404, 429, 500, 502, 503, 504):
            break

    raise GeminiTTSUnavailableError(last_err or "Gemini TTS synthesis failed.")
