import os
import shutil
from pathlib import Path
from typing import Optional
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request, Query
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import uvicorn

from backend.config import (
    BASE_DIR,
    STATIC_DIR,
    EXPORTS_DIR,
    AMBIENT_PIANO_PATH,
    EMOTION_PRESETS,
    CLIPCHAMP_PITCH_PRESETS,
    VOICE_OPTIONS,
    FFMPEG_PATH
)
from backend.processor import (
    is_latin_or_hinglish,
    format_shayar_breathing_script,
    parse_into_recitation_units
)
from backend.audio_mixer import generate_ambient_piano_loop
from backend.soundscapes import ensure_default_soundscapes, get_available_soundscapes, BGM_DIR
from backend.tts_engine import synthesize_shayari_pipeline
from backend.voice_registry import (
    get_all_voices,
    refresh_voices_cache,
    generate_voice_preview,
    DATA_DIR
)
from backend.rhythmic_learner import (
    apply_user_cadence_feedback,
    get_voice_learned_profile,
    load_all_profiles,
    save_all_profiles
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    print("=" * 60)
    print("🌙 Mehfil Voice Studio Initializing...")
    print(f"🎵 FFmpeg status: {'FOUND at ' + FFMPEG_PATH if FFMPEG_PATH else 'NOT FOUND (Check PATH)'}")

    # Ensure default procedural soundscapes exist
    try:
        ensure_default_soundscapes()
        soundscapes = get_available_soundscapes()
        print(f"🎶 Soundscape Library: {len(soundscapes)} tracks ready (with envelope auto-ducking).")
    except Exception as e:
        print(f"⚠️ Soundscape initialization notice: {e}")

    # Generate procedural ambient piano if not existing
    if not AMBIENT_PIANO_PATH.exists():
        print("🎹 Synthesizing procedural melancholic ambient piano track...")
        generate_ambient_piano_loop(AMBIENT_PIANO_PATH, duration=40.0)
        print(f"✅ Ambient track generated at: {AMBIENT_PIANO_PATH}")
    else:
        print(f"✅ Ambient track verified at: {AMBIENT_PIANO_PATH}")

    # Initialize Indian-only voice registry
    try:
        catalog = await get_all_voices(force_refresh=False)
        print(f"🎙️ Native Indian Voice Registry: {catalog.get('total_count', len(catalog.get('voices', [])))} voices ready.")
    except Exception as e:
        print(f"⚠️ Voice registry startup note: {e}")

    # Initialize learned profiles cache
    try:
        profiles = load_all_profiles()
        print(f"🧠 Learned Cadence Profiles: {len(profiles)} voice profiles loaded.")
    except Exception as e:
        print(f"⚠️ Learned profiles note: {e}")

    print("✨ Mehfil Voice Studio Ready.")
    print("=" * 60)
    yield

app = FastAPI(
    title="Mehfil Voice Studio",
    description="Dedicated Hindi/Urdu Shayari-to-Speech generator (taht-ul-lafz style) for Instagram Reels & Mehfil recitations",
    version="3.2.0",
    lifespan=lifespan
)

# Disable caching for static files so UI updates immediately
@app.middleware("http")
async def add_no_cache_headers(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/static/") or request.url.path == "/":
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response

# Mount static files and exports
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/exports", StaticFiles(directory=str(EXPORTS_DIR)), name="exports")

# Schemas
class FormatScriptRequest(BaseModel):
    text: str

class SynthesizeRequest(BaseModel):
    script: str
    voice: Optional[str] = "hi-IN-MadhurNeural"
    engine: Optional[str] = "edge_tts"
    emotion: Optional[str] = "late_night_mehfil"
    speed: Optional[float] = 0.85
    pitch: Optional[int] = -4
    sarvam_api_key: Optional[str] = None
    soundscape_id: Optional[str] = "rain_night"
    soundscape_volume: Optional[float] = 20.0
    add_ambient: Optional[bool] = True
    ambient_volume_db: Optional[float] = -20.0
    auto_format_enabled: Optional[bool] = False
    use_auto_format: Optional[bool] = False

class RhythmFeedbackRequest(BaseModel):
    voice_id: str
    action: str  # "perfect" or "retune"
    score: Optional[float] = None

@app.get("/", response_class=HTMLResponse)
async def serve_index():
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        return HTMLResponse("<h1>Mehfil Voice Studio: static/index.html not found</h1>", status_code=404)
    return FileResponse(str(index_file))

@app.get("/api/config")
async def get_config():
    """Returns available voice options, emotion presets, Clipchamp presets, and system capabilities."""
    has_env_sarvam = bool(os.environ.get("SARVAM_API_KEY", "").strip())
    catalog = await get_all_voices(force_refresh=False)
    return {
        "ffmpeg_installed": bool(FFMPEG_PATH),
        "ffmpeg_path": FFMPEG_PATH,
        "ambient_available": AMBIENT_PIANO_PATH.exists(),
        "has_env_sarvam": has_env_sarvam,
        "emotions": EMOTION_PRESETS,
        "clipchamp_presets": CLIPCHAMP_PITCH_PRESETS,
        "voices": catalog.get("voices", []),
        "soundscapes": get_available_soundscapes(),
        "last_updated": catalog.get("last_updated")
    }

@app.get("/api/soundscapes")
async def api_get_soundscapes():
    """Returns the full 6-track Soundscape Library + custom tracks."""
    return {
        "success": True,
        "soundscapes": get_available_soundscapes()
    }

@app.get("/api/soundscapes/preview")
async def api_preview_soundscape(
    soundscape_id: str = Query("rain_night", description="Soundscape ID to test")
):
    """Returns preview snippet of the chosen soundscape for the Test BGM button."""
    soundscapes = get_available_soundscapes()
    chosen = None
    for s in soundscapes:
        if s["id"] == soundscape_id:
            chosen = s
            break

    if not chosen and soundscapes:
        chosen = soundscapes[0]

    bgm_path = BGM_DIR / (chosen["filename"] if chosen else "rain_night.mp3")
    if not bgm_path.exists():
        ensure_default_soundscapes()

    if not bgm_path.exists():
        raise HTTPException(status_code=404, detail="Soundscape file not found.")

    return FileResponse(
        path=str(bgm_path),
        media_type="audio/mpeg",
        filename=f"preview_{bgm_path.name}"
    )

@app.get("/api/voices")
async def api_get_voices():
    """Returns the complete searchable catalog of Indian neural voices with poetic metadata."""
    catalog = await get_all_voices(force_refresh=False)
    return {
        "success": True,
        "last_updated": catalog.get("last_updated"),
        "total_count": catalog.get("total_count", len(catalog.get("voices", []))),
        "voices": catalog.get("voices", [])
    }

@app.post("/api/voices/refresh")
async def api_refresh_voices():
    """Forces an immediate Edge-TTS Indian voice discovery and Sarvam AI catalog refresh."""
    try:
        catalog = await refresh_voices_cache()
        return {
            "success": True,
            "message": f"Successfully updated voice registry ({catalog.get('total_count', len(catalog.get('voices', [])))} Indian voices available).",
            "last_updated": catalog.get("last_updated"),
            "total_count": catalog.get("total_count", len(catalog.get("voices", []))),
            "voices": catalog.get("voices", [])
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to refresh voice registry: {str(e)}")

@app.get("/api/voices/preview")
async def api_preview_voice(
    voice_id: str = Query("hi-IN-MadhurNeural", description="Voice ID to preview"),
    sarvam_api_key: Optional[str] = Query(None, description="Optional Sarvam API key for audition")
):
    """
    Returns a cached 3-second signature shayari line audio audition:
    'मेरी मुस्कान के पीछे भी, एक राज़ है...'
    """
    try:
        preview_path = await generate_voice_preview(voice_id, sarvam_api_key=sarvam_api_key)
        return FileResponse(
            path=str(preview_path),
            media_type="audio/mpeg",
            filename=f"preview_{preview_path.name}"
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Audition generation failed: {str(e)}")

@app.post("/api/format-script")
async def api_format_script(req: FormatScriptRequest):
    """
    Two-Stage Formatter:
    1. Transliterates Hinglish using casual poetic dictionary & phonetic rules.
    2. Inserts natural Shayar breathing pauses, commas on long lines, and couplet waqfa formatting.
    """
    raw_text = req.text.strip()
    if not raw_text:
        raise HTTPException(status_code=400, detail="Shayari text cannot be empty.")

    hinglish_detected = is_latin_or_hinglish(raw_text)
    formatted_script = format_shayar_breathing_script(raw_text)
    units = parse_into_recitation_units(formatted_script)

    phrases_count = sum(1 for u in units if u["type"] == "phrase")
    stanzas_count = len([s for s in formatted_script.split("\n\n") if s.strip()])
    pauses_count = sum(1 for u in units if u["type"] == "pause")

    estimated_duration = round(phrases_count * 1.8 + pauses_count * 0.6, 1)

    return {
        "success": True,
        "is_hinglish": hinglish_detected,
        "formatted_script": formatted_script,
        "phrases_count": phrases_count,
        "couplets_count": stanzas_count,
        "pauses_count": pauses_count,
        "estimated_duration_sec": estimated_duration,
        "recitation_units": units
    }

@app.post("/api/synthesize")
async def api_synthesize(req: SynthesizeRequest):
    """
    Sub-Line Phrase Synthesis with Self-Learning Rhythmic Optimization:
    Parses recitation units, applies anti-sentence punctuation and couplet pitch contour,
    iteratively auto-tunes cadence, applies broadcast vocal chain, mixes soundscape with auto-ducking,
    and exports MP3.
    """
    script = req.script.strip()
    if not script:
        raise HTTPException(status_code=400, detail="Script text cannot be empty.")

    # Script selection based on auto-format toggle
    is_auto = bool(req.use_auto_format or req.auto_format_enabled)
    effective_script = script
    if is_auto:
        effective_script = format_shayar_breathing_script(script)

    units = parse_into_recitation_units(effective_script, is_auto_format=is_auto)
    if not units or not any(u["type"] == "phrase" for u in units):
        raise HTTPException(status_code=400, detail="No readable poetic lines found in script.")

    print(f"🎙️ [SYNTHESIS]: Voice={req.voice} | Style={req.emotion} | Speed={req.speed} | Pitch={req.pitch} | AutoFormat={is_auto} | Soundscape={req.soundscape_id} ({req.soundscape_volume}%)")

    try:
        output_path, duration_sec, file_size, playback_meta = await synthesize_shayari_pipeline(
            units=units,
            engine=req.engine or "edge_tts",
            voice_key=req.voice or "hi-IN-MadhurNeural",
            emotion_key=req.emotion or "late_night_mehfil",
            speed=req.speed if req.speed is not None else 0.85,
            pitch=req.pitch if req.pitch is not None else -4,
            sarvam_api_key=req.sarvam_api_key,
            soundscape_id=req.soundscape_id or "rain_night",
            soundscape_volume=req.soundscape_volume if req.soundscape_volume is not None else 20.0,
            add_ambient=req.add_ambient if req.add_ambient is not None else True,
            ambient_volume_db=req.ambient_volume_db if req.ambient_volume_db is not None else -20.0,
            full_script=effective_script,
            auto_format_enabled=is_auto,
            use_auto_format=is_auto
        )

        filename = output_path.name
        return {
            "success": True,
            "filename": filename,
            "audio_url": f"/exports/{filename}",
            "download_url": f"/api/download/{filename}",
            "duration_sec": duration_sec,
            "file_size_bytes": file_size,
            "units_processed": len(units),
            "playback_meta": playback_meta
        }
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/rhythm/feedback")
async def api_rhythm_feedback(req: RhythmFeedbackRequest):
    """
    User reinforcement endpoint:
    - 'perfect': Reinforces the current cadence profile parameters.
    - 'retune': Nudges profile parameters towards deeper poetic dramatic cadence.
    """
    try:
        updated = apply_user_cadence_feedback(req.voice_id, req.action)
        return {
            "success": True,
            "message": f"Successfully updated cadence learning profile for {req.voice_id}.",
            "profile": updated
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/download/{filename}")
async def download_file(filename: str):
    """Provides a one-click download with proper attachment headers for Reels."""
    safe_filename = Path(filename).name
    file_path = EXPORTS_DIR / safe_filename
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Requested audio file not found.")

    return FileResponse(
        path=str(file_path),
        media_type="audio/mpeg",
        filename="shayari_voiceover.mp3"
    )

@app.get("/api/ambient-track")
async def get_ambient_track():
    """Serves the ambient piano track for in-browser preview."""
    if not AMBIENT_PIANO_PATH.exists():
        generate_ambient_piano_loop(AMBIENT_PIANO_PATH)
    return FileResponse(
        path=str(AMBIENT_PIANO_PATH),
        media_type="audio/mpeg",
        filename="ambient_piano.mp3"
    )

if __name__ == "__main__":
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
