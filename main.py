import os
import re
import time
import asyncio
from email.parser import BytesParser
from email.policy import default as email_default_policy
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request, Query
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ConfigDict
import uvicorn

from backend.config import (
    STATIC_DIR,
    EXPORTS_DIR,
    OUTPUT_STATIC_DIR,
    EMOTION_PRESETS,
    FFMPEG_PATH,
    IS_READONLY_FS,
)
from backend.processor import parse_into_recitation_units
from backend.soundscapes import (
    ensure_default_soundscapes,
    get_available_soundscapes,
    BGM_DIR,
    SOUNDSCAPE_CATALOG,
    resolve_soundscape_id,
)
from backend.tts_engine import synthesize_shayari_pipeline
from backend.jay_learner import jay_instance
from backend.voice_registry import (
    get_all_voices,
    refresh_voices_cache,
    generate_voice_preview
)
from backend.rhythmic_learner import (
    apply_user_cadence_feedback,
    load_all_profiles
)
from backend.services.auth_guard import (
    NO_STORE_HEADERS,
    assert_same_origin,
    get_session,
    is_production_auth_enforced,
    require_auth,
    require_kavya_access,
    require_owner,
)
from backend.services.rate_limit import (
    check_and_consume_daily_quota,
    refund_daily_quota,
)

_LOCKED_KAVYA_VOICES = {"veena-kavya", "kavya-mehfil-poetess"}


def _is_locked_kavya_voice(voice_id: Optional[str]) -> bool:
    raw = str(voice_id or "").strip().lower()
    return raw in _LOCKED_KAVYA_VOICES

@asynccontextmanager
async def lifespan(app: FastAPI):
    print("=" * 60)
    print("🌙 Mehfil Voice Studio Initializing...")
    print(f"🎵 FFmpeg status: {'FOUND at ' + FFMPEG_PATH if FFMPEG_PATH else 'NOT FOUND (Check PATH)'}")

    # Ensure default procedural soundscapes exist (skip disk writes on read-only serverless FS)
    try:
        if not IS_READONLY_FS:
            ensure_default_soundscapes()
        soundscapes = get_available_soundscapes()
        print(f"🎶 Soundscape Library: {len(soundscapes)} tracks ready (with -4.5dB envelope auto-ducking).")
    except Exception as e:
        print(f"⚠️ Soundscape initialization notice: {e}")

    # Initialize Indian-only voice registry (use cached catalog on serverless cold start for instant boot)
    try:
        catalog = await get_all_voices(force_refresh=not IS_READONLY_FS)
        print(f"🎙️ Native Indian Voice Registry: {catalog.get('total_count', len(catalog.get('voices', [])))} voices ready.")
    except Exception as e:
        print(f"⚠️ Voice registry startup note: {e}")

    # Run 15-word multi-engine pronunciation benchmark audit on local startup
    if not IS_READONLY_FS:
        try:
            from backend.phonetic_trainer import run_pronunciation_audit
            audit = run_pronunciation_audit()
            comps = audit.get("compilers", {})
            print(f"🔤 [Phonetic Audit] Verified {audit.get('benchmark_word_count', 0)} tricky words across 4 compilers:")
            print(f"   • Compiler A (XTTS-v2):   {comps.get('compiler_a_xtts_v2', {}).get('sample_output', '')}")
            print(f"   • Compiler B (hi-IN Jay): {comps.get('compiler_b_hi_in', {}).get('jay_dilli_awadhi_output', '')}")
            print(f"   • Compiler C (ur-IN/PK):  {comps.get('compiler_c_ur_script', {}).get('sample_output', '')}")
            print(f"   • Compiler D (en-IN):     {comps.get('compiler_d_en_in_roman', {}).get('sample_output', '')}")
        except Exception as e:
            print(f"⚠️ Phonetic audit startup note: {e}")

    # Initialize learned profiles cache
    try:
        profiles = load_all_profiles()
        print(f"🧠 Learned Cadence Profiles: {len(profiles)} voice profiles loaded.")
    except Exception as e:
        print(f"⚠️ Learned profiles note: {e}")

    # Initialize zero-latency background phonetic cache
    try:
        from backend.phonetic_background import init_phonetic_ram_cache
        p_count = init_phonetic_ram_cache()
        print(f"📖 Zero-Latency Phonetic RAM Cache: {p_count} words ready (< 2ms lookup).")
    except Exception as e:
        print(f"⚠️ Phonetic cache startup note: {e}")

    print("✨ Mehfil Voice Studio Ready.")
    print("=" * 60)
    yield

app = FastAPI(
    title="Mehfil Voice Studio",
    description="Dedicated Hindi/Urdu Shayari-to-Speech generator (taht-ul-lafz style) for Instagram Reels & Mehfil recitations",
    version="3.2.0",
    lifespan=lifespan
)

_PUBLIC_CACHEABLE_API_PATHS = {
    "/api/voices",
    "/api/soundscapes",
    "/api/soundscapes/preview",
}

_FAVICON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
    '<rect width="100" height="100" rx="22" fill="#EFE5D8"/>'
    '<text x="50%" y="54%" dominant-baseline="middle" text-anchor="middle" font-size="64">📜</text>'
    '</svg>'
)


# Smart cache separation & baseline security headers
_USER_SCOPED_API_PREFIXES = (
    "/api/auth/",
    "/api/instagram/",
    "/api/youtube/",
    "/api/whatsapp/",
    "/api/facebook/",
    "/api/r2/",
    "/api/media/",
    "/api/posts",
    "/api/seo/",
)

@app.middleware("http")
async def apply_cache_and_security_headers(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")

    if path == "/":
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    elif path == "/api/health":
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    elif request.method in ("GET", "HEAD") and path in _PUBLIC_CACHEABLE_API_PATHS:
        response.headers["Cache-Control"] = "public, s-maxage=3600, stale-while-revalidate=86400"
    elif path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
        if path.startswith(_USER_SCOPED_API_PREFIXES):
            response.headers["Vary"] = "Cookie"
    elif path.startswith("/static/output/") or path.startswith("/exports/"):
        response.headers["Cache-Control"] = "private, max-age=600"
    elif path.startswith("/static/"):
        response.headers["Cache-Control"] = "public, max-age=3600, stale-while-revalidate=86400"
    return response

# Serve dynamically generated audio/video outputs from OUTPUT_STATIC_DIR (/tmp on Vercel, static/output locally)
@app.get("/static/output/{filename}")
async def serve_generated_output(filename: str):
    if not re.match(r"^[A-Za-z0-9_.\-]+$", filename) or ".." in filename:
        raise HTTPException(status_code=400, detail="Invalid filename")
    target = OUTPUT_STATIC_DIR / filename
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Generated media not found")
    media_type = "video/mp4" if filename.lower().endswith(".mp4") else "audio/mpeg"
    return FileResponse(str(target), media_type=media_type)


# Mount static files and exports
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/exports", StaticFiles(directory=str(EXPORTS_DIR)), name="exports")

# Schemas
class SynthesizeRequest(BaseModel):
    script: str = Field(..., max_length=10000)
    voice: Optional[str] = "hi-IN-MadhurNeural"
    engine: Optional[str] = "edge_tts"
    emotion: Optional[str] = "neutral"
    emotion_intensity: Optional[str] = "balanced"
    reciter_style: Optional[str] = None
    speed: Optional[float] = Field(default=1.00, ge=0.5, le=2.0)
    pitch: Optional[int] = Field(default=0, ge=-12, le=12)
    pause_scale: Optional[float] = Field(default=1.00, ge=0.55, le=1.80)
    soundscape_id: Optional[str] = "khamoshi"
    soundscape_volume: Optional[float] = Field(default=45.0, ge=0.0, le=100.0)
    auto_duck: Optional[bool] = True
    add_ambient: Optional[bool] = True
    ambient_volume_db: Optional[float] = -20.0
    bypass_cache: Optional[bool] = False
    source_script: Optional[str] = Field(default=None, max_length=10000)
    script_mode: Optional[str] = None
    pronunciation_lexicon: Optional[List[Dict[str, Any]]] = None


class TransliterateRequest(BaseModel):
    script: str = Field(..., max_length=10000)
    source_script: Optional[str] = None

class JayFeedbackRequest(BaseModel):
    action: str  # "reinforce" | "retune"
    style: Optional[str] = "late_night_mehfil"
    speed: Optional[float] = None
    pitch: Optional[int] = None
    score: Optional[float] = None

class JayTeachWordRequest(BaseModel):
    word: str
    pronunciation: str

class VoicePreviewRequest(BaseModel):
    voice_id: Optional[str] = "hi-IN-MadhurNeural"
    emotion: Optional[str] = "neutral"
    emotion_intensity: Optional[str] = "balanced"

class VoiceWordPreviewRequest(BaseModel):
    word: str
    pronunciation: Optional[str] = ""
    voice: Optional[str] = "hi-IN-MadhurNeural"
    voice_id: Optional[str] = None
    emotion: Optional[str] = "neutral"
    emotion_intensity: Optional[str] = "balanced"
    speed: Optional[float] = Field(default=1.00, ge=0.5, le=2.0)
    pitch: Optional[int] = Field(default=0, ge=-12, le=12)
    pronunciation_mode: Optional[str] = None
    raw_baseline: Optional[bool] = False
    literal_spelling: Optional[bool] = False
    pronunciation_lexicon: Optional[List[Dict[str, Any]]] = None

class VoiceTeachWordRequest(BaseModel):
    word: str
    pronunciation: str

class JayRegisterRequest(BaseModel):
    register_mode: str = Field(default="auto", alias="register")
    model_config = ConfigDict(populate_by_name=True)

class RhythmFeedbackRequest(BaseModel):
    voice_id: str
    action: str  # "perfect" or "retune"
    score: Optional[float] = None


class ReelExportRequest(BaseModel):
    frame_data_url: str
    audio_url: str
    accent_color: Optional[str] = "#9A3412"
    include_waveform: Optional[bool] = True

@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
async def serve_index():
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        return HTMLResponse("<h1>Mehfil Voice Studio: static/index.html not found</h1>", status_code=404)
    return FileResponse(str(index_file))


@app.get("/favicon.ico", include_in_schema=False)
async def serve_favicon():
    favicon_png = STATIC_DIR / "images" / "favicon-64.png"
    if favicon_png.is_file():
        return FileResponse(
            str(favicon_png),
            media_type="image/png",
            headers={"Cache-Control": "public, max-age=86400"},
        )
    return Response(
        content=_FAVICON_SVG,
        media_type="image/svg+xml",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.api_route("/api/health", methods=["GET", "HEAD"])
async def api_health():
    """Lightweight health check for uptime probes and edge verification."""
    from backend.services.r2_storage import is_r2_configured
    from backend.services.supabase_service import get_persistence_health

    soundscapes = get_available_soundscapes()
    ready_bgm = sum(1 for s in soundscapes if s.get("id") != "none" and s.get("exists"))
    r2_ok = is_r2_configured()
    persist_health = get_persistence_health()
    return {
        "ok": True,
        "status": "ok",
        "service": "Mehfil Voice Studio",
        "region": os.environ.get("VERCEL_REGION") or "bom1",
        "mode": "vercel-r2" if r2_ok else "vercel-tmp",
        "r2Configured": r2_ok,
        "ffmpeg_installed": bool(FFMPEG_PATH),
        "soundscapes_ready": ready_bgm,
        "soundscapes_catalog": max(0, len(SOUNDSCAPE_CATALOG) - 1),
        "serverless": IS_READONLY_FS,
        "persistence_mode": persist_health["mode"],
        "persistence_degraded": persist_health["degraded"],
        "persistence_warnings": persist_health["reasons"],
    }


@app.get("/api/config")
async def get_config():
    """Returns available voice options, emotion presets, soundscapes, and system capabilities."""
    catalog = await get_all_voices(force_refresh=False)
    return {
        "ffmpeg_installed": bool(FFMPEG_PATH),
        "emotions": EMOTION_PRESETS,
        "voices": catalog.get("voices", []),
        "soundscapes": get_available_soundscapes(),
        "jay": jay_instance.get_profile(),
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
    soundscape_id: str = Query("khamoshi", description="Soundscape ID to test")
):
    """Returns preview audio of the chosen soundscape for the Test BGM button."""
    resolved_id = resolve_soundscape_id(soundscape_id)
    if resolved_id == "none":
        raise HTTPException(status_code=400, detail="Soundscape is set to None. Select an ambient theme first.")

    soundscapes = get_available_soundscapes()
    chosen = None
    for s in soundscapes:
        if s["id"] == resolved_id or s["id"] == soundscape_id:
            chosen = s
            break

    filename = chosen.get("filename") if chosen else "khamoshi.mp3"
    if not filename:
        raise HTTPException(status_code=400, detail="Soundscape is set to None. Select an ambient theme first.")

    bgm_path = BGM_DIR / filename
    if not bgm_path.is_file() and not IS_READONLY_FS:
        ensure_default_soundscapes()

    if not bgm_path.is_file():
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

@app.get("/api/voices/audit-pronunciation")
async def api_audit_pronunciation():
    """Runs the 15-word tricky Hindi/Urdu benchmark across all 4 Phonetic Compilers."""
    from backend.phonetic_trainer import run_pronunciation_audit
    from backend.voice_cloner import is_coqui_xtts_available
    catalog = await get_all_voices(force_refresh=False)
    audit = run_pronunciation_audit()
    audit["xtts_v2_available"] = is_coqui_xtts_available()
    audit["active_voices"] = [
        {
            "id": v.get("id"),
            "name": v.get("short_name") or v.get("name"),
            "engine": v.get("engine"),
            "synthesis_voice_id": v.get("synthesis_voice_id"),
            "language": v.get("language"),
            "compiler": v.get("compiler"),
        }
        for v in catalog.get("voices", [])
    ]
    return audit


@app.post("/api/voices/refresh")
async def api_refresh_voices(request: Request):
    """Forces an immediate Edge-TTS Indian voice discovery and Crikk-style personas refresh."""
    assert_same_origin(request)
    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)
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


def _parse_multipart_upload(content_type: str, body_bytes: bytes) -> tuple[dict[str, str], Optional[tuple[str, bytes]]]:
    """Parses multipart/form-data using Python's stdlib email parser (zero extra dependencies)."""
    if "multipart/form-data" not in (content_type or "").lower():
        raise HTTPException(status_code=400, detail="Expected multipart/form-data upload.")
    header = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1")
    msg = BytesParser(policy=email_default_policy).parsebytes(header + body_bytes)
    fields: dict[str, str] = {}
    uploaded: Optional[tuple[str, bytes]] = None
    if msg.is_multipart():
        for part in msg.iter_parts():
            field_name = part.get_param("name", header="content-disposition")
            filename = part.get_filename()
            payload = part.get_payload(decode=True) or b""
            if filename:
                uploaded = (filename, payload)
            elif field_name:
                fields[field_name] = payload.decode("utf-8", errors="ignore").strip()
    return fields, uploaded


@app.post("/api/voices/upload")
async def api_upload_custom_voice(request: Request):
    """
    Uploads a user reference audio sample (.mp3/.wav/.flac/.ogg/.m4a/.aac <= 25 MB),
    conditions it to canonical 24kHz mono PCM via voice_cloner (Gentle Master),
    registers it in manifest + voice registry, and returns the updated catalog.
    """
    assert_same_origin(request)
    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)

    from backend.voice_cloner import (
        VOICES_DIR,
        AUDIO_EXTENSIONS,
        is_coqui_xtts_available,
        scan_and_condition_voices,
        load_manifest,
        save_manifest,
    )

    if IS_READONLY_FS and not is_coqui_xtts_available():
        raise HTTPException(
            status_code=400,
            detail="Custom voice cloning requires local studio XTTS-v2 mode (unavailable on serverless cloud)."
        )

    content_len = request.headers.get("content-length")
    if content_len and content_len.isdigit() and int(content_len) > 26 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Audio sample exceeds 25 MB limit.")

    body_bytes = await request.body()
    fields, uploaded = _parse_multipart_upload(request.headers.get("content-type", ""), body_bytes)
    voice_name = fields.get("voice_name", "")
    gender = fields.get("gender", "Male")
    language = fields.get("language", "Hindi")
    orig_filename, raw_bytes = uploaded if uploaded else ("", b"")

    clean_title = (voice_name or "").strip()
    if len(clean_title) < 2 or len(clean_title) > 40:
        raise HTTPException(status_code=400, detail="Voice name must be between 2 and 40 characters.")

    slug = re.sub(r'[^a-z0-9_]+', '_', clean_title.lower()).strip('_')
    reserved = {"dhruv", "dhruv_indian_narrator", "jay", "jay_poetic_ai", "kabir", "kabir_dramatic_narrator", "madhur", "swara", "meera", "salman", "gul", "asad", "uzma", "prabhat", "rohan", "aarav", "ananya", "neerja"}
    if not slug or slug in reserved:
        raise HTTPException(status_code=400, detail="Please choose a unique custom voice name (cannot overwrite built-in studio actors).")

    ext = Path(orig_filename or "").suffix.lower()
    if ext not in AUDIO_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"Unsupported audio format '{ext}'. Upload MP3, WAV, FLAC, OGG, M4A, or AAC.")

    if len(raw_bytes) < 2048:
        raise HTTPException(status_code=400, detail="Uploaded audio file is too short or empty.")
    if len(raw_bytes) > 25 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Audio sample exceeds 25 MB limit.")

    VOICES_DIR.mkdir(parents=True, exist_ok=True)
    target_path = VOICES_DIR / f"{slug}{ext}"
    manifest_id = "arjun-clipchamp" if "arjun" in slug else slug
    try:
        with open(target_path, "wb") as f_out:
            f_out.write(raw_bytes)

        conditioned = scan_and_condition_voices(force_refresh=True)
        resolved_id = manifest_id if manifest_id in conditioned else (slug if slug in conditioned else None)
        if not resolved_id:
            target_path.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail="Could not decode or condition uploaded audio sample.")

        clean_gender = "Female" if str(gender).strip().lower().startswith("f") else "Male"
        lang_low = str(language).strip().lower()
        if "urdu" in lang_low:
            clean_lang, locale = "Urdu", "ur-IN"
        elif "hinglish" in lang_low or "english" in lang_low:
            clean_lang, locale = "Hinglish", "en-IN"
        else:
            clean_lang, locale = "Hindi", "hi-IN"

        manifest = load_manifest()
        if resolved_id in manifest:
            is_arjun = (resolved_id == "arjun-clipchamp")
            manifest[resolved_id]["name"] = f"Arjun (अर्जुन) — Clipchamp Clone" if is_arjun else f"{clean_title} (Custom Clone)"
            manifest[resolved_id]["short_name"] = "Arjun" if is_arjun else clean_title
            manifest[resolved_id]["display_name"] = f"Arjun (अर्जुन) — Clipchamp Voice Clone" if is_arjun else f"{clean_title} — Custom Reference"
            manifest[resolved_id]["gender"] = clean_gender
            manifest[resolved_id]["language"] = clean_lang
            manifest[resolved_id]["language_label"] = clean_lang
            manifest[resolved_id]["languages"] = ["hindi", "hinglish"] if is_arjun else [clean_lang.lower()]
            manifest[resolved_id]["locale"] = locale
            manifest[resolved_id]["is_cloned"] = True
            manifest[resolved_id]["fallback_voice_id"] = "hi-IN-SwaraNeural" if clean_gender == "Female" else "hi-IN-MadhurNeural"
            save_manifest(manifest)

        catalog = await refresh_voices_cache()
        created_voice = catalog.get("voices_dict", {}).get(resolved_id) or manifest.get(resolved_id)
        return {
            "success": True,
            "voice_id": resolved_id,
            "voice": created_voice,
            "message": f"Uploaded and conditioned '{clean_title}' successfully!",
            "voices": catalog.get("voices", [])
        }
    except HTTPException:
        raise
    except Exception as e:
        target_path.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail=f"Voice upload failed: {str(e)}")

@app.get("/api/voices/preview")
async def api_preview_voice(
    request: Request,
    voice_id: str = Query("hi-IN-MadhurNeural", description="Voice ID to preview"),
    emotion: Optional[str] = Query("neutral", description="Emotion to audition"),
    emotion_intensity: Optional[str] = Query("balanced", description="Emotion intensity")
):
    """
    Returns a cached signature audition sample:
    For cloned reference voices, serves the conditioned audio.
    For neural voices, returns an expressive emotion audition.
    """
    if _is_locked_kavya_voice(voice_id):
        await asyncio.to_thread(require_kavya_access, request)
    try:
        preview_path = await generate_voice_preview(
            voice_id,
            emotion=emotion or "neutral",
            emotion_intensity=emotion_intensity or "balanced"
        )
        media_type = "audio/wav" if str(preview_path).endswith(".wav") else "audio/mpeg"
        return FileResponse(
            path=str(preview_path),
            media_type=media_type,
            filename=f"preview_{preview_path.name}"
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Audition generation failed: {str(e)}")

@app.post("/api/voices/preview")
async def api_preview_voice_post(
    request: Request,
    req: Optional[VoicePreviewRequest] = None,
    voice_id: Optional[str] = Query(None),
    emotion: Optional[str] = Query(None),
    emotion_intensity: Optional[str] = Query(None)
):
    """
    POST endpoint for previewing voices with emotion selection.
    Accepts JSON body {"voice_id": "dhruv", "emotion": "sad", "emotion_intensity": "expressive"}
    """
    assert_same_origin(request)
    target_voice = (req.voice_id if req and req.voice_id else None) or voice_id or "hi-IN-MadhurNeural"
    if _is_locked_kavya_voice(target_voice):
        await asyncio.to_thread(require_kavya_access, request)
    target_emotion = (req.emotion if req and req.emotion else None) or emotion or "neutral"
    target_intensity = (req.emotion_intensity if req and req.emotion_intensity else None) or emotion_intensity or "balanced"
    try:
        preview_path = await generate_voice_preview(
            target_voice,
            emotion=target_emotion,
            emotion_intensity=target_intensity
        )
        media_type = "audio/wav" if str(preview_path).endswith(".wav") else "audio/mpeg"
        return FileResponse(
            path=str(preview_path),
            media_type=media_type,
            filename=f"preview_{preview_path.name}"
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Audition generation failed: {str(e)}")

async def _execute_recitation(req: SynthesizeRequest, request: Request, is_sample: bool = False) -> dict:
    """Shared synthesis handler for both Sample (First 2 Lines) and Master MP3 generation."""
    assert_same_origin(request)

    raw_script = (req.script or "").strip()
    if not raw_script:
        detail = "Please paste your shayari first to preview a sample." if is_sample else "Script text cannot be empty."
        raise HTTPException(status_code=400, detail=detail)

    prod_enforced = is_production_auth_enforced()
    if prod_enforced:
        creator = await asyncio.to_thread(require_auth, request, allow_yt_session=True, allow_local_fallback_in_dev=False)
    else:
        creator = await asyncio.to_thread(get_session, request, allow_yt_session=True, allow_local_fallback=True)

    if _is_locked_kavya_voice(req.voice):
        await asyncio.to_thread(require_kavya_access, request, creator=creator)

    # Pre-synthesis pronunciation correction layer (never mutates visible poem, subtitles, or Reel text)
    from backend.pronunciation_engine import apply_pronunciation_rules
    pron_res = apply_pronunciation_rules(
        display_text=raw_script,
        voice_id=req.voice or "hi-IN-MadhurNeural",
        lexicon_entries=req.pronunciation_lexicon,
        provider="plain",
        include_curated_defaults=True,
    )
    effective_script = pron_res["plain_text"] or raw_script
    applied_pron_rules = pron_res["applied_rules"]
    protected_pron_terms = [
        r["spoken"]
        for r in applied_pron_rules
        if r.get("spoken")
        and (
            r.get("source") in ("per_voice_override", "learned_global", "user_per_voice", "user_global", "explicit_test")
            or r.get("mode") in ("syllable_break", "soft_breath", "ipa")
        )
    ]

    units = parse_into_recitation_units(effective_script, is_auto_format=False)
    if not units or not any(u["type"] == "phrase" for u in units):
        raise HTTPException(status_code=400, detail="No readable poetic lines found in script.")

    quota_info: Optional[Dict[str, Any]] = None
    consumed_tts_quota = False
    if prod_enforced and creator:
        allowed, quota_info = await asyncio.to_thread(check_and_consume_daily_quota, creator["profile_id"], "tts")
        if not allowed:
            raise HTTPException(status_code=429, detail=quota_info["message"], headers=NO_STORE_HEADERS)
        consumed_tts_quota = True

    mode_label = "SAMPLE" if is_sample else "SYNTHESIS"
    print(f"🎙️ [{mode_label}]: Voice={req.voice} | Reciting Method={req.emotion} ({req.emotion_intensity}) | Speed={req.speed} | Pitch={req.pitch} | Soundscape={req.soundscape_id} ({req.soundscape_volume}%)")

    effective_source_script = req.source_script

    try:
        output_path, duration_sec, file_size, playback_meta = await synthesize_shayari_pipeline(
            units=units,
            engine=req.engine or "edge_tts",
            voice_key=req.voice or "hi-IN-MadhurNeural",
            emotion_key=req.emotion or "neutral",
            emotion_intensity=req.emotion_intensity or "balanced",
            reciter_style=req.reciter_style,
            speed=req.speed if req.speed is not None else 1.00,
            pitch=req.pitch if req.pitch is not None else 0,
            pause_scale=req.pause_scale if req.pause_scale is not None else 1.00,
            soundscape_id=req.soundscape_id or "khamoshi",
            soundscape_volume=req.soundscape_volume if req.soundscape_volume is not None else 45.0,
            auto_duck=req.auto_duck if req.auto_duck is not None else True,
            add_ambient=req.add_ambient if req.add_ambient is not None else True,
            ambient_volume_db=req.ambient_volume_db if req.ambient_volume_db is not None else -20.0,
            full_script=effective_script,
            bypass_cache=bool(req.bypass_cache),
            is_sample=is_sample,
            source_script=effective_source_script,
            script_mode=req.script_mode,
            protected_terms=protected_pron_terms,
            pronunciation_lexicon=req.pronunciation_lexicon,
        )

        filename = output_path.name
        ts_ms = int(time.time() * 1000)
        cache_busted_url = f"/static/output/{filename}?v={ts_ms}"
        payload = {
            "success": True,
            "filename": filename,
            "audio_url": cache_busted_url,
            "download_url": f"/api/download/{filename}",
            "duration_sec": duration_sec,
            "file_size_bytes": file_size,
            "units_processed": len(units),
            "playback_meta": playback_meta,
            "metadata": playback_meta,
            "rhythm_critique": playback_meta.get("rhythm_critique"),
            "pronunciation_applied": applied_pron_rules,
        }
        if quota_info and quota_info.get("quota"):
            payload["daily_usage"] = quota_info["quota"]
        if is_sample:
            payload["sample_url"] = cache_busted_url
        return payload
    except ValueError as ve:
        if consumed_tts_quota and creator:
            await asyncio.to_thread(refund_daily_quota, creator["profile_id"], "tts")
        print(f"[TTS-ERROR] Validation/Voice error in _execute_recitation: {ve}")
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        if consumed_tts_quota and creator:
            await asyncio.to_thread(refund_daily_quota, creator["profile_id"], "tts")
        import traceback
        traceback.print_exc()
        print(f"[TTS-ERROR] Synthesis failed in _execute_recitation: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/transliterate")
async def api_transliterate(req: TransliterateRequest, request: Request):
    """Bidirectionally converts Hindi, Hinglish, or Urdu input across all three scripts preserving exact spacing."""
    assert_same_origin(request)
    from backend.script_sync import convert_poem_all_scripts
    res = convert_poem_all_scripts(req.script or "", source_script=req.source_script)
    return {"success": True, **res}


@app.post("/api/synthesize")
async def api_synthesize(req: SynthesizeRequest, request: Request):
    """Synthesizes full Shayari master MP3 with selected voice, emotion, style, and soundscape."""
    return await _execute_recitation(req, request, is_sample=False)


@app.post("/api/sample")
async def api_sample(req: SynthesizeRequest, request: Request):
    """Sample Recitation (First 2 Lines / Opening Couplet) reading live from Paste Shayari."""
    return await _execute_recitation(req, request, is_sample=True)

# --- Universal Pronunciation & Voice Word Fixer Endpoints ---

@app.get("/api/voice/fixes")
async def api_get_voice_fixes():
    """Returns all universal pronunciation corrections."""
    from backend.universal_phonetics import load_all_pronunciation_fixes
    fixes = load_all_pronunciation_fixes()
    return {"success": True, "fixes": fixes, "count": len(fixes)}

@app.post("/api/voice/teach-word")
async def api_voice_teach_word(req: VoiceTeachWordRequest, request: Request):
    """Saves a pronunciation correction rule applied across all voice models."""
    assert_same_origin(request)
    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)
    from backend.universal_phonetics import save_pronunciation_fix
    res = save_pronunciation_fix(req.word, req.pronunciation)
    return res

@app.delete("/api/voice/teach-word")
async def api_voice_delete_word(request: Request, word: str = Query(...)):
    """Deletes a pronunciation correction rule."""
    assert_same_origin(request)
    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)
    from backend.universal_phonetics import delete_pronunciation_fix
    ok = delete_pronunciation_fix(word)
    return {"success": ok, "word": word}

@app.post("/api/voice/preview-word")
async def api_voice_preview_word(req: VoiceWordPreviewRequest, request: Request):
    """
    Auditions a word or corrected pronunciation in the currently selected voice, active emotion,
    emotion intensity, pitch, and full user Tempo slider (0.80x-1.25x, unclamped).
    When literal_spelling=True (spelling comparison mode), preserves exact native-script spelling
    so the user can hear genuine pronunciation differences between competing spellings.
    """
    assert_same_origin(request)
    v_id = req.voice_id or req.voice or "hi-IN-MadhurNeural"
    if _is_locked_kavya_voice(v_id):
        await asyncio.to_thread(require_kavya_access, request)
    elif is_production_auth_enforced():
        await asyncio.to_thread(require_auth, request, allow_yt_session=True, allow_local_fallback_in_dev=False)

    from backend.voice_registry import resolve_voice_info, resolve_local_indic_cloud_fallback
    from backend.voice_profiles import apply_voice_profile_acoustic_signature, get_voice_acoustic_profile
    from backend.reader_accent import prepare_professional_reading
    from backend.tts_engine import synthesize_phrase_edge_tts
    from backend.emotion_engine import apply_emotion_dsp, compute_emotion_prosody, resolve_emotion_key
    from backend.pronunciation_engine import apply_pronunciation_rules
    from backend.local_indic_tts import apply_clean_atempo
    import base64
    import hashlib
    import io
    import unicodedata

    v_info = resolve_voice_info(v_id)
    actual_voice = v_info.get("synthesis_voice_id", v_id)

    explicit_pron = (req.pronunciation or "").strip()
    display_word = (req.word or "").strip()
    is_raw_baseline = bool(req.raw_baseline)
    literal_spelling = bool(req.literal_spelling)
    forced_mode = (req.pronunciation_mode or "").strip() or None
    ssml_preview = ""

    if is_raw_baseline:
        pron_res = apply_pronunciation_rules(
            display_text=explicit_pron or display_word,
            voice_id=v_id,
            lexicon_entries=[],
            provider="plain",
            include_curated_defaults=False,
            raw_baseline=True,
        )
        text_to_speak = (pron_res["plain_text"] or explicit_pron or display_word).strip()
        ssml_preview = pron_res["ssml_text"]
        applied_pron_rules = pron_res["applied_rules"]
    elif literal_spelling and not forced_mode:
        text_to_speak = unicodedata.normalize("NFC", explicit_pron or display_word).strip()
        ssml_preview = text_to_speak
        applied_pron_rules = [{"display": display_word or text_to_speak, "spoken": text_to_speak, "source": "literal_spelling"}]
    elif explicit_pron and explicit_pron != display_word and not forced_mode:
        text_to_speak = unicodedata.normalize("NFC", explicit_pron).strip()
        ssml_preview = text_to_speak
        applied_pron_rules = [{"display": display_word or explicit_pron, "spoken": text_to_speak, "source": "explicit_test"}]
    else:
        source_for_rules = display_word or explicit_pron
        pron_res = apply_pronunciation_rules(
            display_text=source_for_rules,
            voice_id=v_id,
            lexicon_entries=req.pronunciation_lexicon,
            provider="plain",
            include_curated_defaults=True,
            forced_mode=forced_mode,
        )
        text_to_speak = (pron_res["plain_text"] or explicit_pron or display_word).strip()
        ssml_preview = pron_res["ssml_text"]
        applied_pron_rules = pron_res["applied_rules"]
    if not text_to_speak:
        raise HTTPException(status_code=400, detail="Word text is required.")

    protected_word_terms = [
        r["spoken"]
        for r in applied_pron_rules
        if r.get("spoken")
        and (
            r.get("source") in ("explicit_test", "per_voice_override", "learned_global", "user_per_voice", "user_global")
            or r.get("mode") in ("syllable_break", "soft_breath", "ipa")
        )
    ]

    def _prepare_text_for_target_voice(raw_txt: str, target_info: Dict[str, Any]) -> str:
        norm_txt = unicodedata.normalize("NFC", raw_txt or "").strip()
        if is_raw_baseline:
            return norm_txt
        target_loc = str(target_info.get("locale") or target_info.get("synthesis_voice_id") or "hi-IN")
        if literal_spelling:
            has_dev = bool(re.search(r"[\u0900-\u097F]", norm_txt))
            has_ur = bool(re.search(r"[\u0600-\u06FF]", norm_txt))
            has_lat = bool(re.search(r"[A-Za-z]", norm_txt))
            if target_loc.startswith("ur-"):
                if has_ur:
                    return norm_txt
                prep, _ = prepare_professional_reading(norm_txt, target_info)
                return prep
            if target_loc.startswith("en-IN"):
                if has_lat and not has_dev and not has_ur:
                    return norm_txt
                from backend.phonetic_trainer import compile_en_in_indian_romanizer
                return compile_en_in_indian_romanizer(norm_txt)
            # Hindi voices: keep exact literal Devanagari (never mask spelling/nuqta/matra differences!)
            if has_dev:
                return norm_txt
            prep, _ = prepare_professional_reading(norm_txt, target_info)
            return prep
        prep_in = norm_txt
        if (target_info.get("id") == "jay-poetic-ai" or v_id == "jay-poetic-ai") and not protected_word_terms:
            prep_in = jay_instance.apply_talaffuz(prep_in)
        prep, _ = prepare_professional_reading(prep_in, target_info, protected_terms=protected_word_terms)
        if target_loc.startswith("en-IN") and re.search(r"[\u0900-\u097F\u0600-\u06FF]", prep):
            from backend.phonetic_trainer import compile_en_in_indian_romanizer
            prep = compile_en_in_indian_romanizer(prep)
        return prep

    # Full fidelity to active Voice profile, Emotion, Intensity, Pitch, and Tempo slider
    resolved_emo = resolve_emotion_key(req.emotion or "neutral")
    resolved_int = (req.emotion_intensity or "balanced").strip().lower()
    if resolved_int not in ("subtle", "balanced", "expressive"):
        resolved_int = "balanced"
    effective_speed = max(0.50, min(2.00, round(float(req.speed if req.speed is not None else 1.00), 2)))
    effective_pitch = max(-12, min(12, int(round(req.pitch if req.pitch is not None else 0))))

    vp_sig = get_voice_acoustic_profile(v_info.get("id") or actual_voice)
    v_rate = int(vp_sig.get("rate_offset", v_info.get("rate_offset", v_info.get("base_rate", 0))) or 0)
    v_pitch = int(vp_sig.get("pitch_offset", v_info.get("pitch_offset", v_info.get("base_pitch", 0))) or 0)

    # Compute baseline voice + mood prosody at 1.00x, then scale proportionally by user Tempo slider
    # so EVERY 0.05x Tempo step (0.80x..1.25x) is distinctly audible even under Sad/Romantic/Meera/Jay
    base_prosody = compute_emotion_prosody(
        emotion_key=resolved_emo,
        intensity_key=resolved_int,
        is_misra_e_sani=False,
        base_rate=v_rate,
        base_pitch=v_pitch,
        manual_speed=1.00,
        manual_pitch=effective_pitch,
    )
    base_mult = max(0.75, 1.0 + (base_prosody.final_rate / 100.0))
    desired_mult = max(0.65, min(1.50, base_mult * effective_speed))
    desired_rate_pct = int(round((desired_mult - 1.0) * 100))
    edge_rate_pct = max(-24, min(24, desired_rate_pct))
    rate_str = f"{edge_rate_pct:+d}%"
    edge_mult = 1.0 + (edge_rate_pct / 100.0)
    residual_atempo = round(desired_mult / edge_mult, 4) if edge_mult > 0 else 1.0
    pitch_str = base_prosody.pitch_str
    vol_str = getattr(base_prosody, "vol_str", "+0%")
    applied_atempo = 1.0

    prepared_text = _prepare_text_for_target_voice(text_to_speak, v_info)

    try:
        v_eng = str(v_info.get("engine") or "")
        is_xtts_preview = bool(v_info.get("is_cloned") or v_info.get("use_xtts") or v_eng in ("cloned", "XTTS-v2-Clone"))
        if is_xtts_preview:
            from backend.crikk_voices import find_local_clone_reference
            from backend.voice_cloner import (
                _prepare_xtts_terminal_text,
                get_conditioned_voice_path,
                is_coqui_xtts_available,
                synthesize_with_xtts_clone,
            )

            if not is_coqui_xtts_available():
                raise HTTPException(status_code=400, detail="XTTS-v2 not installed in active venv for cloned word preview.")
            x_meta = {**v_info, "use_xtts": True, "engine": "XTTS-v2-Clone", "compiler": "xtts_v2"}
            prepared_text = _prepare_text_for_target_voice(text_to_speak, x_meta)
            xtts_text = _prepare_xtts_terminal_text(prepared_text)
            slug = str(v_info.get("slug") or v_info.get("id") or "custom").strip()
            ref_clip = get_conditioned_voice_path(slug) or find_local_clone_reference(slug)
            decode_cfg = v_info.get("xtts_decode_config") or {}
            phrase_seg = await asyncio.to_thread(
                synthesize_with_xtts_clone,
                text=xtts_text,
                latent_slug=slug,
                wav_path=ref_clip,
                temperature=base_prosody.xtts_temp,
                top_k=int(decode_cfg.get("top_k", 45)),
                top_p=float(decode_cfg.get("top_p", 0.82)),
                repetition_penalty=float(decode_cfg.get("repetition_penalty", 8.0)),
                length_penalty=float(decode_cfg.get("length_penalty", 1.0)),
                speed=max(0.75, min(1.35, base_prosody.xtts_speed * effective_speed)),
                language=str(decode_cfg.get("language", "hi")),
            )
            phrase_seg = phrase_seg.set_frame_rate(44100).set_channels(1)
        elif v_eng in ("local_veena", "local_svara"):
            from backend.local_indic_tts import is_local_indic_tts_available, synthesize_with_local_indic_llm
            if is_local_indic_tts_available():
                family = "veena" if v_eng == "local_veena" else "svara"
                phrase_seg = await asyncio.to_thread(
                    synthesize_with_local_indic_llm,
                    family=family,
                    speaker=actual_voice,
                    text=prepared_text,
                    emotion_key=resolved_emo,
                )
                if abs(effective_speed - 1.0) >= 0.03:
                    phrase_seg = apply_clean_atempo(phrase_seg, effective_speed)
                    applied_atempo = effective_speed
            else:
                cloud_info = resolve_local_indic_cloud_fallback(v_info)
                v_info = cloud_info
                prepared_text = _prepare_text_for_target_voice(text_to_speak, v_info)
                phrase_seg = await synthesize_phrase_edge_tts(
                    text=prepared_text,
                    voice=str(cloud_info["synthesis_voice_id"]),
                    rate_str=rate_str,
                    pitch_str=pitch_str,
                    volume_str=vol_str,
                )
                if abs(residual_atempo - 1.0) >= 0.03:
                    phrase_seg = apply_clean_atempo(phrase_seg, residual_atempo)
                    applied_atempo = residual_atempo
        elif v_eng == "azure_speech":
            from backend.tts_engine import synthesize_phrase_azure_tts

            azure_ssml = (
                None
                if (is_raw_baseline or literal_spelling)
                else (
                    apply_pronunciation_rules(
                        display_text=prepared_text,
                        voice_id=v_id,
                        lexicon_entries=req.pronunciation_lexicon,
                        provider="ssml",
                        include_curated_defaults=True,
                        forced_mode=forced_mode,
                    ).get("ssml_text")
                )
            )
            phrase_seg = await asyncio.to_thread(
                synthesize_phrase_azure_tts,
                text=prepared_text,
                voice=str(actual_voice),
                rate_str=rate_str,
                pitch_str=pitch_str,
                volume_str=vol_str,
                ssml_body=azure_ssml,
            )
            if abs(residual_atempo - 1.0) >= 0.03:
                phrase_seg = apply_clean_atempo(phrase_seg, residual_atempo)
                applied_atempo = residual_atempo
        else:
            synth_voice = "hi-IN-MadhurNeural" if actual_voice == "jay-poetic-ai" else actual_voice
            phrase_seg = await synthesize_phrase_edge_tts(
                text=prepared_text,
                voice=synth_voice,
                rate_str=rate_str,
                pitch_str=pitch_str,
                volume_str=vol_str,
                source_text=display_word or text_to_speak,
            )
            if abs(residual_atempo - 1.0) >= 0.03:
                phrase_seg = apply_clean_atempo(phrase_seg, residual_atempo)
                applied_atempo = residual_atempo

        phrase_seg = apply_voice_profile_acoustic_signature(phrase_seg, v_info, using_xtts=is_xtts_preview)
        if not is_raw_baseline and resolved_emo != "neutral":
            phrase_seg = apply_emotion_dsp(
                phrase_seg,
                emotion_key=resolved_emo,
                intensity_key=resolved_int,
            )

        hash_key = (
            f"{v_id}_{resolved_emo}_{resolved_int}_{effective_speed:.2f}_{effective_pitch}_"
            f"{int(literal_spelling)}_{int(is_raw_baseline)}_{forced_mode or ''}_{prepared_text}"
        )
        safe_hash = hashlib.sha256(hash_key.encode("utf-8")).hexdigest()[:12]
        out_file = EXPORTS_DIR / f"word_preview_{safe_hash}.mp3"
        mp3_buf = io.BytesIO()
        phrase_seg.export(mp3_buf, format="mp3", bitrate="192k")
        mp3_bytes = mp3_buf.getvalue()
        try:
            from backend.tts_engine import cleanup_stale_exports

            cleanup_stale_exports(OUTPUT_STATIC_DIR, max_age_seconds=3600)
            cleanup_stale_exports(EXPORTS_DIR, max_age_seconds=3600)
            out_file.write_bytes(mp3_bytes)
        except Exception:
            pass
        audio_data_url = f"data:audio/mpeg;base64,{base64.b64encode(mp3_bytes).decode('ascii')}"

        return {
            "success": True,
            "word": req.word,
            "pronunciation": text_to_speak,
            "spoken": prepared_text,
            "ssml_text": ssml_preview,
            "raw_baseline": is_raw_baseline,
            "literal_spelling": literal_spelling,
            "voice": v_id,
            "speed_applied": effective_speed,
            "rate_applied": rate_str,
            "pitch_applied": pitch_str,
            "atempo_applied": applied_atempo,
            "audio_url": f"/exports/{out_file.name}",
            "audio_data_url": audio_data_url,
            "pronunciation_applied": applied_pron_rules,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Word preview failed: {str(e)}")


@app.get("/api/pronunciation/reference")
async def api_pronunciation_reference(request: Request, word: str = Query(..., min_length=1, max_length=80)):
    """
    Owner-protected Poetry / Storyteller pronunciation reference lookup.
    Strictly allowlists https://www.howtopronounce.com/hindi/<slug>, filters any returned
    community clips strictly to Poetry / Storyteller context keywords, and degrades
    gracefully with a direct reference link + 4 built-in Poetry/Storyteller audition modes.
    """
    import html as html_lib
    import unicodedata
    import urllib.request
    from urllib.parse import quote, urlparse
    from backend.services.auth_guard import NO_STORE_HEADERS, require_owner
    from backend.poetic_pronunciation_seed import find_seed_entry
    from backend.pronunciation_engine import build_poetry_storyteller_modes

    require_owner(request)

    clean_word = unicodedata.normalize("NFC", str(word or "")).strip()
    if not clean_word or any(ch in clean_word for ch in ("/", "\\", "..", "?", "#", "@", "\r", "\n")):
        raise HTTPException(status_code=400, detail="Invalid word parameter.", headers=NO_STORE_HEADERS)

    seed_entry = find_seed_entry(clean_word)
    lookup_slug = (seed_entry.get("displayHindi") if seed_entry else None) or clean_word
    encoded_slug = quote(lookup_slug, safe="")
    ref_url = f"https://www.howtopronounce.com/hindi/{encoded_slug}"

    # Strict SSRF allowlist validation before any outbound request
    parsed_ref = urlparse(ref_url)
    if (
        parsed_ref.scheme != "https"
        or parsed_ref.netloc != "www.howtopronounce.com"
        or not parsed_ref.path.startswith("/hindi/")
    ):
        raise HTTPException(status_code=400, detail="Reference URL failed allowlist check.", headers=NO_STORE_HEADERS)

    POETRY_STORY_KEYWORDS = (
        "poetry", "poet", "shayari", "ghazal", "nazm",
        "story", "storyteller", "literary", "recitation", "narrative",
    )

    curated_entries: List[Dict[str, str]] = []
    remote_status = "fallback"

    def _fetch_reference_html() -> Tuple[int, str]:
        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None

        opener = urllib.request.build_opener(_NoRedirect())
        req_obj = urllib.request.Request(
            ref_url,
            headers={
                "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "hi-IN,hi;q=0.9,en-US;q=0.8,en;q=0.7",
            },
            method="GET",
        )
        try:
            with opener.open(req_obj, timeout=4.5) as resp:
                raw_bytes = resp.read(250_000)
                return int(getattr(resp, "status", 200)), raw_bytes.decode("utf-8", errors="ignore")
        except urllib.error.HTTPError as he:
            return int(he.code), ""

    try:
        status_code, body_text = await asyncio.to_thread(_fetch_reference_html)
        if status_code == 200 and body_text:
            # Extract candidate audio snippets with nearby context & STRICTLY filter to poetry/storyteller tags
            audio_matches = list(re.finditer(r'https://www\.howtopronounce\.com/[^"\'\s<>]+\.(?:mp3|ogg|wav)', body_text, re.I))
            seen_urls = set()
            for am in audio_matches[:30]:
                aurl = am.group(0)
                if aurl in seen_urls:
                    continue
                ctx_slice = body_text[max(0, am.start() - 350): min(len(body_text), am.end() + 350)]
                plain_ctx = html_lib.unescape(re.sub(r"<[^>]+>", " ", ctx_slice)).lower()
                matched_tags = [kw for kw in POETRY_STORY_KEYWORDS if kw in plain_ctx]
                if not matched_tags:
                    continue
                seen_urls.add(aurl)
                curated_entries.append({
                    "audioUrl": aurl,
                    "style": "Poetry / Storyteller",
                    "matchedTags": ", ".join(matched_tags[:3]),
                    "source": "howtopronounce.com",
                })
                if len(curated_entries) >= 4:
                    break
            remote_status = "matched" if curated_entries else "no_poetry_tagged_clips"
        else:
            remote_status = f"http_{status_code}"
    except Exception:
        remote_status = "unreachable_fallback"

    payload = {
        "success": True,
        "word": clean_word,
        "lookupWord": lookup_slug,
        "referenceUrl": ref_url,
        "referenceLabel": "Open in HowToPronounce (Hindi)",
        "filterPolicy": "poetry_storyteller_only",
        "remoteStatus": remote_status,
        "fallback": len(curated_entries) == 0,
        "curatedEntries": curated_entries,
        "seedEntry": seed_entry,
        "auditionModes": build_poetry_storyteller_modes(clean_word),
    }
    return JSONResponse(content=payload, headers=NO_STORE_HEADERS)

# --- Jay Self-Learning Endpoints ---

@app.get("/api/jay/profile")
async def api_get_jay_profile():
    """Returns Jay's learned memory state, style profiles, and taught talaffuz vocabulary."""
    prof = jay_instance.get_profile()
    return {
        "success": True,
        "profile": prof,
        **prof
    }

@app.post("/api/jay/feedback")
async def api_jay_feedback(req: JayFeedbackRequest, request: Request):
    """
    Explicit Reinforcement for Jay:
    - 'reinforce': Locks winning speed/pitch parameters, boosts confidence, increments level.
    - 'retune': Generates a distinct alternate poetic cadence candidate.
    """
    assert_same_origin(request)
    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)
    try:
        result = jay_instance.process_feedback(
            action=req.action,
            style_key=req.style or "late_night_mehfil",
            manual_speed=req.speed,
            manual_pitch=req.pitch,
            score=req.score
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/jay/teach-word")
async def api_jay_teach_word(req: JayTeachWordRequest, request: Request):
    """Adds or updates a custom Hindi/Urdu talaffuz pronunciation rule for Jay."""
    assert_same_origin(request)
    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)
    try:
        taught = jay_instance.teach_word(req.word, req.pronunciation)
        return {
            "success": True,
            "message": f"Learned pronunciation for '{req.word}' → '{req.pronunciation}'",
            "taught": taught,
            "profile": jay_instance.get_profile()
        }
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.delete("/api/jay/teach-word")
async def api_jay_delete_word(request: Request, word: str = Query(..., description="Word to delete from Jay's talaffuz memory")):
    """Deletes a taught word from Jay's custom vocabulary."""
    assert_same_origin(request)
    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)
    try:
        deleted = jay_instance.remove_taught_word(word)
        return {
            "success": deleted,
            "word": word,
            "profile": jay_instance.get_profile()
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/jay/set-register")
async def api_jay_set_register(req: JayRegisterRequest, request: Request):
    """Sets Jay's preferred poetic register: 'auto' | 'hindi' | 'urdu'."""
    assert_same_origin(request)
    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)
    try:
        reg = jay_instance.set_register(req.register_mode)
        return {
            "success": True,
            "register": reg,
            "profile": jay_instance.get_profile()
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/jay/reset")
async def api_jay_reset(request: Request):
    """Resets Jay's learned memory to factory fresh defaults."""
    assert_same_origin(request)
    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)
    try:
        prof = jay_instance.reset()
        return {
            "success": True,
            "message": "Jay's self-learning memory has been reset to factory fresh defaults.",
            "profile": prof
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/rhythm/feedback")
async def api_rhythm_feedback(req: RhythmFeedbackRequest, request: Request):
    """
    User reinforcement endpoint:
    - 'perfect': Reinforces the current cadence profile parameters.
    - 'retune': Nudges profile parameters towards deeper poetic dramatic cadence.
    """
    assert_same_origin(request)
    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)
    try:
        updated = apply_user_cadence_feedback(req.voice_id, req.action)
        return {
            "success": True,
            "message": f"Successfully updated cadence learning profile for {req.voice_id}.",
            "profile": updated
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/export/reel")
async def api_export_reel(req: ReelExportRequest, request: Request):
    """Exports a 1080x1920 24fps H.264/AAC MP4 Reel staged under caller's R2 user prefix."""
    from backend.reel_exporter import export_reel_mp4

    assert_same_origin(request)
    prod_enforced = is_production_auth_enforced()
    if prod_enforced:
        creator = await asyncio.to_thread(require_auth, request, allow_yt_session=True, allow_local_fallback_in_dev=False)
    else:
        creator = await asyncio.to_thread(get_session, request, allow_yt_session=True, allow_local_fallback=True)

    owner_uid = (creator or {}).get("profile_id") or None
    consumed_render_quota = False
    quota_info: Optional[Dict[str, Any]] = None
    if prod_enforced and owner_uid:
        allowed, quota_info = await asyncio.to_thread(check_and_consume_daily_quota, owner_uid, "render")
        if not allowed:
            raise HTTPException(status_code=429, detail=quota_info["message"], headers=NO_STORE_HEADERS)
        consumed_render_quota = True

    try:
        res = await asyncio.to_thread(
            export_reel_mp4,
            frame_data_url=req.frame_data_url,
            audio_url=req.audio_url,
            accent_color=req.accent_color or "#9A3412",
            include_waveform=True if req.include_waveform is None else bool(req.include_waveform),
            owner_user_id=owner_uid,
        )
        if quota_info and quota_info.get("quota") and isinstance(res, dict):
            res["daily_usage"] = quota_info["quota"]
        return res
    except ValueError as ve:
        if consumed_render_quota and owner_uid:
            await asyncio.to_thread(refund_daily_quota, owner_uid, "render")
        raise HTTPException(status_code=400, detail=str(ve))
    except FileNotFoundError as fnf:
        if consumed_render_quota and owner_uid:
            await asyncio.to_thread(refund_daily_quota, owner_uid, "render")
        raise HTTPException(status_code=404, detail=str(fnf))
    except Exception as e:
        if consumed_render_quota and owner_uid:
            await asyncio.to_thread(refund_daily_quota, owner_uid, "render")
        raise HTTPException(status_code=500, detail=f"Reel export failed: {str(e)}")


@app.get("/api/download/{filename}")
async def download_file(filename: str, name: Optional[str] = Query(None, description="Optional clean download filename")):
    """Provides a one-click download with proper attachment headers for MP3/MP4/PNG Reels & Audio."""
    if not re.match(r"^[A-Za-z0-9_.\-]+$", filename) or ".." in filename:
        raise HTTPException(status_code=400, detail="Invalid filename.")

    safe_filename = Path(filename).name
    candidates = [
        OUTPUT_STATIC_DIR / safe_filename,
        STATIC_DIR / "output" / safe_filename,
        EXPORTS_DIR / safe_filename,
    ]
    file_path = next((c for c in candidates if c.is_file()), None)
    if file_path is None:
        raise HTTPException(status_code=404, detail="Requested media file not found.")

    ext = file_path.suffix.lower()
    if ext == ".mp4":
        media_type = "video/mp4"
        default_name = "mehfil_reel.mp4"
    elif ext == ".png":
        media_type = "image/png"
        default_name = "mehfil_post.png"
    else:
        media_type = "audio/mpeg"
        default_name = "shayari_voiceover.mp3"

    out_name = Path(name).name if name else default_name
    out_name = re.sub(r"[^a-zA-Z0-9._\-]", "_", out_name) or default_name

    return FileResponse(
        path=str(file_path),
        media_type=media_type,
        filename=out_name
    )

from backend.routers.publish_oauth import router as publish_oauth_router
app.include_router(publish_oauth_router)

if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
