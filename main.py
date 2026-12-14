import asyncio
import json
import os
import re
import time
from email.parser import BytesParser
from email.policy import default as email_default_policy
from pathlib import Path
from typing import Any, Dict, List, Optional
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request, Query
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ConfigDict
import uvicorn

from backend.config import (
    STATIC_DIR,
    OUTPUT_STATIC_DIR,
    EXPORTS_DIR,
    EMOTION_PRESETS,
    FFMPEG_PATH
)
from backend.processor import parse_into_recitation_units
from backend.soundscapes import ensure_default_soundscapes, get_available_soundscapes, BGM_DIR, resolve_soundscape_id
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

@asynccontextmanager
async def lifespan(app: FastAPI):
    print("=" * 60)
    print("🌙 Mehfil Voice Studio Initializing...")
    print(f"🎵 FFmpeg status: {'FOUND at ' + FFMPEG_PATH if FFMPEG_PATH else 'NOT FOUND (Check PATH)'}")

    # Ensure default procedural soundscapes exist
    try:
        ensure_default_soundscapes()
        soundscapes = get_available_soundscapes()
        print(f"🎶 Soundscape Library: {len(soundscapes)} tracks ready (with -4.5dB envelope auto-ducking).")
    except Exception as e:
        print(f"⚠️ Soundscape initialization notice: {e}")

    # Initialize Indian-only voice registry & audit live Edge-TTS actors
    try:
        catalog = await get_all_voices(force_refresh=True)
        print(f"🎙️ Native Indian Voice Registry: {catalog.get('total_count', len(catalog.get('voices', [])))} voices ready.")
    except Exception as e:
        print(f"⚠️ Voice registry startup note: {e}")

    # Run 15-word multi-engine pronunciation benchmark audit on startup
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

    # Run Hindustani Unicode & Nuqta (\u093C / \u0958-\u095F) cleaner assertion, Talaffuz Tutor shield & tokenizer audit
    try:
        from backend.talaffuz_cleaner import audit_local_tokenizers
        from backend.talaffuz_tutor import PoetryTalaffuzTutor, get_lexicon_summary
        tok_audit = audit_local_tokenizers()
        tutor_shield = PoetryTalaffuzTutor.run_nuqta_shield_assertions()
        lex_sum = get_lexicon_summary()
        print(
            f"🛡️ [Talaffuz Cleaner & Tutor] Nuqta assertions OK ({len(tutor_shield['verified_words'])} protected) | "
            f"Lexicon: {lex_sum['count']} entries | Local tokenizers checked: {len(tok_audit['tokenizers_audited'])}"
        )
    except Exception as e:
        print(f"⚠️ Talaffuz cleaner/tutor audit note: {e}")

    # Initialize learned profiles cache
    try:
        profiles = load_all_profiles()
        print(f"🧠 Learned Cadence Profiles: {len(profiles)} voice profiles loaded.")
    except Exception as e:
        print(f"⚠️ Learned profiles note: {e}")

    # Initialize zero-latency background phonetic cache + 4-tier Hinglish cache + unified sync
    try:
        from backend.universal_phonetics import _persist_unified_rules, sync_all_phonetic_agents, load_all_pronunciation_fixes
        from backend.hinglish_engine import init_hinglish_engine_cache
        # Hydrate standalone pronunciation_fixes.json cleanly with merged Jay/user rules on boot
        merged_fixes = load_all_pronunciation_fixes()
        _persist_unified_rules(merged_fixes)
        sync_stats = sync_all_phonetic_agents(flush_disk=False)
        h_count = init_hinglish_engine_cache()
        print(
            f"📖 Unified Phonetic Sync: {sync_stats['rules_synced']} trained rules | "
            f"{sync_stats['voice_ram_tokens']} voice RAM tokens | "
            f"{sync_stats['translator_lexicon']} translator entries | {h_count} cached lines ready (< 1ms)."
        )
    except Exception as e:
        print(f"⚠️ Phonetic cache startup note: {e}")

    try:
        from backend.ime_predictor import get_ime_lexicon_bundle
        ime_bundle = get_ime_lexicon_bundle()
        print(
            f"⌨️ [Hindustani IME Predictor] Indexed {len(ime_bundle['hi'])} Hindi + {len(ime_bundle['ur'])} Urdu entries "
            f"({ime_bundle['memory_count']} Tier-1 Memory rules) in {ime_bundle['build_ms']}ms."
        )
    except Exception as e:
        print(f"⚠️ IME Predictor warm-up note: {e}")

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

# Mount static files and exports (mount /static/output first so serverless /tmp media resolves cleanly)
app.mount("/static/output", StaticFiles(directory=str(OUTPUT_STATIC_DIR)), name="static_output")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/exports", StaticFiles(directory=str(EXPORTS_DIR)), name="exports")

# Schemas
class SynthesizeRequest(BaseModel):
    script: str
    voice: Optional[str] = "hi-IN-MadhurNeural"
    engine: Optional[str] = "edge_tts"
    emotion: Optional[str] = "neutral"
    emotion_intensity: Optional[str] = "balanced"
    reciter_style: Optional[str] = None
    speed: Optional[float] = 0.90
    pitch: Optional[int] = -5
    soundscape_id: Optional[str] = "khamoshi"
    soundscape_volume: Optional[float] = 45.0
    auto_duck: Optional[bool] = True
    add_ambient: Optional[bool] = True
    ambient_volume_db: Optional[float] = -20.0
    bypass_cache: Optional[bool] = False
    retune_phonetics: Optional[bool] = False
    source_script: Optional[str] = None
    script_mode: Optional[str] = None
    poet_handle: Optional[str] = None
    flow_director_enabled: Optional[bool] = True
    accepted_spelling_fixes: Optional[Dict[str, str]] = None
    rejected_spelling_words: Optional[List[str]] = None
    apply_medium_spelling_ids: Optional[List[str]] = None


class AnalyzePoeticFlowRequest(BaseModel):
    script: str
    voice: Optional[str] = "pandit_madhur"
    emotion: Optional[str] = "neutral"
    emotion_intensity: Optional[str] = "balanced"
    flow_director_enabled: Optional[bool] = True
    accepted_spelling_fixes: Optional[Dict[str, str]] = None
    rejected_spelling_words: Optional[List[str]] = None
    apply_medium_spelling_ids: Optional[List[str]] = None


class TransliterateRequest(BaseModel):
    script: str


class ReverseTransliterateRequest(BaseModel):
    hindi: str
    previous_hindi: Optional[str] = ""
    hinglish: Optional[str] = ""
    source_mode: Optional[str] = "hindi"
    learn: Optional[bool] = True


class CrossLearnRequest(BaseModel):
    hindi_text: Optional[str] = ""
    prev_hinglish: Optional[str] = ""
    new_hinglish: Optional[str] = ""
    hindi_word: Optional[str] = ""
    hinglish_word: Optional[str] = ""
    note: Optional[str] = ""


class DebugHinglishRequest(BaseModel):
    script: str
    target_script: Optional[str] = "all"
    voice: Optional[str] = None


class SeoHashtagsRequest(BaseModel):
    script: str
    emotion: Optional[str] = "neutral"
    voice: Optional[str] = ""
    poet_handle: Optional[str] = ""
    script_mode: Optional[str] = None
    max_hashtags: Optional[int] = None
    seo_mode: Optional[str] = "reels"

class JayFeedbackRequest(BaseModel):
    action: str  # "reinforce" | "retune" | "perfect"
    style: Optional[str] = "late_night_mehfil"
    speed: Optional[float] = None
    pitch: Optional[int] = None
    score: Optional[float] = None
    audio_url: Optional[str] = None
    script: Optional[str] = None
    source_script: Optional[str] = None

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

class TtsWordPreviewRequest(BaseModel):
    phonetic_text: str
    voice_id: Optional[str] = "hi-IN-MadhurNeural"
    rate: Optional[float] = 0.90
    pitch: Optional[int] = -5
    style: Optional[str] = "neutral"
    intensity: Optional[str] = "balanced"

class PhoneticsSuggestRequest(BaseModel):
    word: str
    context_line: Optional[str] = ""
    voice_engine: Optional[str] = ""
    voice_id: Optional[str] = ""

class PhoneticsMemoryCreateRequest(BaseModel):
    original_word: Optional[str] = None
    verified_phonetic: Optional[str] = None
    original: Optional[str] = None
    phonetic_tts: Optional[str] = None
    rule_note: Optional[str] = None
    voice_locale: Optional[str] = None
    language: Optional[str] = None
    script: Optional[str] = None
    voice_engine: Optional[str] = None
    voice_id: Optional[str] = None

class PhoneticsMemoryUpdateRequest(BaseModel):
    phonetic_tts: Optional[str] = None
    verified_phonetic: Optional[str] = None
    original: Optional[str] = None
    original_word: Optional[str] = None
    rule_note: Optional[str] = None
    voice_locale: Optional[str] = None
    voice_engine: Optional[str] = None
    voice_id: Optional[str] = None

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
    audio_url: Optional[str] = None
    script: Optional[str] = None
    source_script: Optional[str] = None
    style: Optional[str] = None


class ReelExportRequest(BaseModel):
    frame_data_url: str
    audio_url: str
    accent_color: Optional[str] = "#9A3412"
    include_waveform: Optional[bool] = True
    aspect_ratio: Optional[str] = "9:16"
    upload_to_r2: Optional[bool] = False
    consume_credit: Optional[bool] = False
    clean_export: Optional[bool] = False


class AuthCredentialsRequest(BaseModel):
    email: str
    password: str
    full_name: Optional[str] = ""


class DemoPlanRequest(BaseModel):
    plan: str = "free"
    credits: Optional[int] = None


class StageCardRequest(BaseModel):
    frame_data_url: str
    aspect_ratio: Optional[str] = "9:16"
    output_format: Optional[str] = "JPEG"
    upload_to_r2: Optional[bool] = True
    consume_credit: Optional[bool] = False
    clean_export: Optional[bool] = False


class RazorpayOrderRequest(BaseModel):
    package_id: str


class RazorpayVerifyRequest(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str
    package_id: str


class DodoCheckoutRequest(BaseModel):
    package_id: str
    return_url: Optional[str] = ""


class InstagramPublishRequest(BaseModel):
    media_type: str = "REELS"
    media_url: Optional[str] = ""
    frame_data_url: Optional[str] = ""
    audio_url: Optional[str] = ""
    aspect_ratio: Optional[str] = "9:16"
    include_waveform: Optional[bool] = True
    accent_color: Optional[str] = "#9A3412"
    caption: str = ""
    hashtags: Optional[str] = ""
    script_text: Optional[str] = ""
    title: Optional[str] = ""
    scheduled_for: Optional[str] = ""
    clean_export: Optional[bool] = False


class ContentCaptionRequest(BaseModel):
    script: str
    emotion: Optional[str] = "neutral"
    voice_name: Optional[str] = ""
    poet_handle: Optional[str] = ""
    preset: Optional[str] = "late_night"
    script_mode: Optional[str] = None


class ScriptConvertRequest(BaseModel):
    text: Optional[str] = None
    script: Optional[str] = None
    target_mode: Optional[str] = "keep_original"
    target_script: Optional[str] = None
    apply_memory_check: Optional[bool] = True


class UrduTutorLookupRequest(BaseModel):
    word: str
    fetch_online: Optional[bool] = True
    auto_learn: Optional[bool] = True


class UrduTutorSelfLearnRequest(BaseModel):
    script: str
    fetch_online: Optional[bool] = True
    auto_save: Optional[bool] = True
    source: Optional[str] = "studio_manual"


class TutorXrayRequest(BaseModel):
    script: str = ""
    voice_id: Optional[str] = "pandit_madhur"
    retune_phonetics: Optional[bool] = False


class TutorCalibrateRequest(BaseModel):
    script: Optional[str] = None


class IMEPredictRequest(BaseModel):
    token: str = ""
    context_before: Optional[str] = ""
    script: Optional[str] = "hi"
    limit: Optional[int] = 5

@app.get("/", response_class=HTMLResponse)
async def serve_index():
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        return HTMLResponse("<h1>Mehfil Voice Studio: static/index.html not found</h1>", status_code=404)
    return FileResponse(str(index_file))

@app.get("/api/config")
async def get_config():
    """Returns available voice options, emotion presets, soundscapes, and SaaS capability flags."""
    from backend.services.instagram_service import get_meta_public_config
    from backend.services.payments_service import get_payments_public_config
    from backend.services.r2_storage import is_r2_configured
    from backend.services.supabase_service import get_supabase_public_config

    catalog = await get_all_voices(force_refresh=False)
    return {
        "ffmpeg_installed": bool(FFMPEG_PATH),
        "ffmpeg_path": FFMPEG_PATH,
        "emotions": EMOTION_PRESETS,
        "voices": catalog.get("voices", []),
        "canonical_sample_sher": _get_canonical_sample_sher_safe(),
        "voice_health": _get_voice_health_summary_safe(),
        "soundscapes": get_available_soundscapes(),
        "jay": jay_instance.get_profile(),
        "last_updated": catalog.get("last_updated"),
        "saas": {
            "supabase": get_supabase_public_config(),
            "r2_configured": is_r2_configured(),
            "payments": get_payments_public_config(),
            "meta": get_meta_public_config(),
            "auth_mode": "hybrid",
        },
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
    """Returns preview snippet of the chosen soundscape for the Test BGM button."""
    resolved_id = resolve_soundscape_id(soundscape_id)
    soundscapes = get_available_soundscapes()
    chosen = None
    for s in soundscapes:
        if s["id"] == resolved_id or s["id"] == soundscape_id:
            chosen = s
            break

    if not chosen and soundscapes:
        chosen = soundscapes[0]

    bgm_path = BGM_DIR / (chosen["filename"] if chosen else "khamoshi.mp3")
    if not bgm_path.exists():
        ensure_default_soundscapes()

    if not bgm_path.exists():
        raise HTTPException(status_code=404, detail="Soundscape file not found.")

    return FileResponse(
        path=str(bgm_path),
        media_type="audio/mpeg",
        filename=f"preview_{bgm_path.name}"
    )

def _get_canonical_sample_sher_safe() -> str:
    try:
        from backend.poetry_voice_trainer import get_canonical_sample_sher
        return get_canonical_sample_sher()
    except Exception:
        return "क़यामत की ख़ामोशी में एक ग़ज़ल सुनाऊँ,\nइश्क़ की मंज़िल पर फ़रियाद लिख जाऊँ।"


def _get_voice_health_summary_safe(force_probe: bool = False) -> dict:
    try:
        from backend.poetry_voice_trainer import get_female_personas, get_male_personas
        from backend.voice_cloner import get_clone_worker_status
        clone_stat = get_clone_worker_status(force_probe=force_probe)
        return {
            "clone_worker": clone_stat,
            "male_personas_count": len(get_male_personas()),
            "female_personas_count": len(get_female_personas()) + 1,
            "kavya_locked": True,
            "canonical_sample_sher": _get_canonical_sample_sher_safe(),
        }
    except Exception as exc:
        return {"clone_worker": {"online": False, "status": "Offline", "message": str(exc)}}


@app.get("/api/voices")
async def api_get_voices():
    """Returns the complete searchable catalog of Indian neural voices with poetic metadata."""
    catalog = await get_all_voices(force_refresh=False)
    return {
        "success": True,
        "last_updated": catalog.get("last_updated"),
        "total_count": catalog.get("total_count", len(catalog.get("voices", []))),
        "voices": catalog.get("voices", []),
        "canonical_sample_sher": _get_canonical_sample_sher_safe(),
        "health": _get_voice_health_summary_safe(force_probe=False),
    }


@app.get("/api/voices/health")
async def api_get_voices_health(force: bool = Query(False)):
    """Live health-check endpoint for local/remote clone workers and curated male & female poetic personas."""
    from backend.poetry_voice_trainer import get_female_personas, get_male_personas
    from backend.voice_cloner import get_clone_worker_status
    from backend.voice_registry import CURATED_POETIC_METADATA

    clone_stat = get_clone_worker_status(force_probe=force)
    def _serialize_persona(p: dict) -> dict:
        return {
            "id": p["id"],
            "short_name": p["short_name"],
            "gender": p.get("gender", "male"),
            "timbre_label": p.get("timbre_label"),
            "native_script_label": p.get("native_script_label"),
            "target_script": p.get("target_script"),
            "engine_voice": p.get("engine_voice"),
            "locked": (p["id"] == "veena-kavya"),
            "status": clone_stat["status"] if p.get("is_cloned") else "Online",
        }

    kavya_meta = dict(CURATED_POETIC_METADATA.get("veena-kavya") or {"id": "veena-kavya", "short_name": "Kavya"})
    kavya_entry = {
        "id": "veena-kavya",
        "short_name": kavya_meta.get("short_name", "Kavya"),
        "gender": "female",
        "timbre_label": "Signature Studio",
        "native_script_label": "Dotted Devanagari / Veena",
        "target_script": "devanagari",
        "engine_voice": kavya_meta.get("synthesis_voice_id", "kavya"),
        "locked": True,
        "status": "Online",
    }
    male_list = [_serialize_persona(p) for p in get_male_personas()]
    female_list = [kavya_entry] + [_serialize_persona(p) for p in get_female_personas()]

    return {
        "success": True,
        "clone_worker": clone_stat,
        "kavya_locked": True,
        "canonical_sample_sher": _get_canonical_sample_sher_safe(),
        "personas": male_list,
        "female_personas": female_list,
        "all_personas": male_list + female_list,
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
async def api_refresh_voices():
    """Forces an immediate Edge-TTS Indian voice discovery and Crikk-style personas refresh."""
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
    from backend.voice_cloner import VOICES_DIR, AUDIO_EXTENSIONS, scan_and_condition_voices, load_manifest, save_manifest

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
    reserved = {"jay", "jay_poetic_ai", "kabir", "kabir_dramatic_narrator", "madhur", "swara", "meera", "salman", "gul", "asad", "uzma", "prabhat", "rohan", "aarav", "ananya", "neerja"}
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
            manifest[resolved_id]["languages"] = ["hindi"] if is_arjun else [clean_lang.lower()]
            manifest[resolved_id]["locale"] = locale
            manifest[resolved_id]["is_cloned"] = True
            manifest[resolved_id]["fallback_voice_id"] = None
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
    voice_id: str = Query("pandit_madhur", description="Voice ID to preview"),
    emotion: Optional[str] = Query("neutral", description="Emotion to audition"),
    emotion_intensity: Optional[str] = Query("balanced", description="Emotion intensity"),
    sample_sher: Optional[bool] = Query(False, description="When true, recites canonical comparison sher dry")
):
    """
    Returns a cached signature audition sample (or canonical comparison sher when sample_sher=true).
    Refuses silent fallback to Madhur if a clone worker is Offline.
    """
    from backend.poetry_voice_trainer import VoiceWorkerOfflineError
    try:
        preview_path = await generate_voice_preview(
            voice_id,
            emotion=emotion or "neutral",
            emotion_intensity=emotion_intensity or "balanced",
            sample_sher=bool(sample_sher),
        )
        media_type = "audio/wav" if str(preview_path).endswith(".wav") else "audio/mpeg"
        return FileResponse(
            path=str(preview_path),
            media_type=media_type,
            filename=f"preview_{preview_path.name}"
        )
    except VoiceWorkerOfflineError as woff:
        raise HTTPException(status_code=503, detail=str(woff))
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Audition generation failed: {str(e)}")


@app.get("/api/voices/sample-audition")
async def api_voice_sample_audition(
    voice_id: str = Query(..., description="Persona or voice ID to audition on canonical dry sher"),
    force_refresh: bool = Query(False)
):
    """Dry-vocal side-by-side sample sher audition for Voice Character Cards."""
    from backend.poetry_voice_trainer import VoiceWorkerOfflineError
    from backend.voice_registry import generate_canonical_sher_audition
    try:
        preview_path = await generate_canonical_sher_audition(voice_id, force_refresh=force_refresh)
        media_type = "audio/wav" if str(preview_path).endswith(".wav") else "audio/mpeg"
        return FileResponse(
            path=str(preview_path),
            media_type=media_type,
            filename=f"sher_audition_{preview_path.name}"
        )
    except VoiceWorkerOfflineError as woff:
        raise HTTPException(status_code=503, detail=str(woff))
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Canonical sample sher audition failed: {str(e)}")

@app.post("/api/voices/preview")
async def api_preview_voice_post(
    req: Optional[VoicePreviewRequest] = None,
    voice_id: Optional[str] = Query(None),
    emotion: Optional[str] = Query(None),
    emotion_intensity: Optional[str] = Query(None),
    sample_sher: Optional[bool] = Query(False)
):
    """
    POST endpoint for previewing voices with emotion selection.
    Accepts JSON body {"voice_id": "ustad_salman", "emotion": "sad", "emotion_intensity": "expressive"}
    """
    from backend.poetry_voice_trainer import VoiceWorkerOfflineError
    target_voice = (req.voice_id if req and req.voice_id else None) or voice_id or "pandit_madhur"
    target_emotion = (req.emotion if req and req.emotion else None) or emotion or "neutral"
    target_intensity = (req.emotion_intensity if req and req.emotion_intensity else None) or emotion_intensity or "balanced"
    try:
        preview_path = await generate_voice_preview(
            target_voice,
            emotion=target_emotion,
            emotion_intensity=target_intensity,
            sample_sher=bool(sample_sher),
        )
        media_type = "audio/wav" if str(preview_path).endswith(".wav") else "audio/mpeg"
        return FileResponse(
            path=str(preview_path),
            media_type=media_type,
            filename=f"preview_{preview_path.name}"
        )
    except VoiceWorkerOfflineError as woff:
        raise HTTPException(status_code=503, detail=str(woff))
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Audition generation failed: {str(e)}")

async def _execute_recitation(req: SynthesizeRequest, is_sample: bool = False) -> dict:
    """Shared synthesis handler for both Full-Poem Sample Preview and downloadable Master MP3 generation."""
    raw_script = (req.script or "").strip()
    if not raw_script:
        detail = "Please paste your shayari first to preview a sample." if is_sample else "Script text cannot be empty."
        raise HTTPException(status_code=400, detail=detail)

    lines = [l.strip() for l in raw_script.splitlines() if l.strip()]
    if is_sample and not lines:
        raise HTTPException(status_code=400, detail="Please paste your shayari first to preview a sample.")
    couplet_lines = lines if is_sample else None
    effective_script = raw_script

    # Stage A — Context-Aware Poetic Spelling & Word Healer (User Memory & Poetic License protected)
    from backend.poetic_flow_director import (
        build_flow_recitation_units,
        heal_poetic_spelling,
        plan_poetic_flow,
    )
    from backend.inference_preprocessor import preprocess_for_inference
    from backend.talaffuz_tutor import PoetryTalaffuzTutor

    healer_res = heal_poetic_spelling(
        effective_script,
        rejected_words=req.rejected_spelling_words,
        accepted_fixes=req.accepted_spelling_fixes,
        apply_medium_ids=req.apply_medium_spelling_ids,
        honor_memory=True,
    )
    effective_script = healer_res["healed_script"]

    # Mandatory 5-Stage Poetry & Talaffuz Tutor + Inference Preprocessor:
    # 1. Canonical NFC & Nuqta cleanup (HindustaniTextCleaner)
    # 2. Persistent Pronunciation Memory lookup (dual Devanagari + Urdu Nastaliq sync)
    # 3. Master 500+ Word Hindustani Nuqta/Izafat/Schwa restoration
    # 4. Hinglish-to-Dotted-Devanagari smart nuqta mapper (user memory rules always override)
    effective_script, _pre_meta = preprocess_for_inference(
        effective_script,
        voice_id=req.voice or "hi-IN-MadhurNeural",
        engine=req.engine or "",
        increment_memory_usage=True,
        enable_hinglish_nuqta_map=True,
        allow_single_word_hinglish=False,
    )
    if _pre_meta.get("hinglish_mapped"):
        post_heal = heal_poetic_spelling(
            effective_script,
            rejected_words=req.rejected_spelling_words,
            accepted_fixes=req.accepted_spelling_fixes,
            apply_medium_ids=req.apply_medium_spelling_ids,
            honor_memory=True,
        )
        if post_heal["healed_script"] != effective_script:
            effective_script = post_heal["healed_script"]
            existing_keys = {(c["line_index"], c["original"], c["corrected"]) for c in healer_res["suggestions"]}
            for item in post_heal["suggestions"]:
                k = (item["line_index"], item["original"], item["corrected"])
                if k not in existing_keys:
                    healer_res["suggestions"].append(item)
                    if item.get("applied_to_tts"):
                        healer_res["corrections"].append(item)

    pre_mem_applied = _pre_meta["memory_applied"]
    tutor_report = PoetryTalaffuzTutor.prepare(
        healer_res["healed_script"],
        req.voice or "hi-IN-MadhurNeural",
        apply_memory=True,
        increment_memory_usage=False,
        retune_phonetics=bool(req.retune_phonetics),
    )

    # Non-blocking background Urdu Self-Learning: enriches unseen Urdu vocabulary
    # asynchronously via Online Urdu Tutor without delaying audio generation.
    try:
        from backend.urdu_tutor import schedule_async_urdu_self_learning
        schedule_async_urdu_self_learning(f"{req.source_script or ''} {raw_script}", source="auto_recite")
    except Exception:
        pass

    from backend.poetry_voice_trainer import VoiceWorkerOfflineError, is_kavya_persona, parse_poetic_meter_units
    from backend.voice_registry import resolve_voice_info

    try:
        resolved_voice_meta = resolve_voice_info(req.voice or "")
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    flow_enabled = True if req.flow_director_enabled is None else bool(req.flow_director_enabled)
    is_kavya = is_kavya_persona(resolved_voice_meta)
    flow_input_script = effective_script if _pre_meta.get("hinglish_mapped") else (healer_res["healed_script"] or effective_script)
    flow_plan = plan_poetic_flow(
        flow_input_script,
        emotion_key=req.emotion or "neutral",
        emotion_intensity=req.emotion_intensity or "balanced",
        is_kavya=is_kavya,
    )
    if flow_enabled:
        units = build_flow_recitation_units(flow_plan)
    else:
        units = parse_poetic_meter_units(
            effective_script,
            resolved_voice_meta,
            emotion_key=req.emotion or "neutral",
            intensity_key=req.emotion_intensity or "balanced",
        )
    if not units or not any(u["type"] == "phrase" for u in units):
        raise HTTPException(status_code=400, detail="No readable poetic lines found in script.")

    spelling_sig = json.dumps({
        "acc": sorted((req.accepted_spelling_fixes or {}).items()),
        "rej": sorted(str(x) for x in (req.rejected_spelling_words or [])),
        "med": sorted(str(x) for x in (req.apply_medium_spelling_ids or [])),
        "healed": healer_res["healed_script"],
    }, ensure_ascii=False, sort_keys=True)

    mode_label = "SAMPLE" if is_sample else "SYNTHESIS"
    print(f"🎙️ [{mode_label}]: Voice={req.voice} | Reciting Method={req.emotion} ({req.emotion_intensity}) | FlowDirector={flow_enabled} ({flow_plan.get('poem_structure')}) | Speed={req.speed} | Pitch={req.pitch} | Soundscape={req.soundscape_id} ({req.soundscape_volume}%)")

    effective_source_script = req.source_script

    try:
        output_path, duration_sec, file_size, playback_meta = await synthesize_shayari_pipeline(
            units=units,
            engine=req.engine or "edge_tts",
            voice_key=req.voice or "hi-IN-MadhurNeural",
            emotion_key=req.emotion or "neutral",
            emotion_intensity=req.emotion_intensity or "balanced",
            reciter_style=req.reciter_style,
            speed=req.speed if req.speed is not None else 0.90,
            pitch=req.pitch if req.pitch is not None else -5,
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
            pre_applied_memory=pre_mem_applied,
            retune_phonetics=bool(req.retune_phonetics),
            flow_director_enabled=flow_enabled,
            flow_plan=flow_plan,
            spelling_healer=healer_res,
            spelling_override_signature=spelling_sig,
        )

        filename = output_path.name
        ts_ms = int(time.time() * 1000)
        cache_busted_url = f"/static/output/{filename}?v={ts_ms}"
        try:
            from backend.seo_hashtags import generate_instagram_seo_pack
            playback_meta["seo_pack"] = generate_instagram_seo_pack(
                script=effective_source_script or effective_script,
                emotion=req.emotion or "neutral",
                voice_name=str(playback_meta.get("voice_rendered") or req.voice or ""),
                poet_handle=req.poet_handle or "",
                script_mode=req.script_mode,
            )
        except Exception as seo_err:
            print(f"[SEO-WARN] Failed generating Instagram SEO pack: {seo_err}")
        payload = {
            "success": True,
            "filename": filename,
            "audio_url": cache_busted_url,
            "download_url": f"/api/download/{filename}",
            "duration_sec": duration_sec,
            "file_size_bytes": file_size,
            "units_processed": len(units),
            "playback_meta": {
                **playback_meta,
                "talaffuz_tutor": {
                    "target_script": tutor_report.get("target_script"),
                    "engine_voice": tutor_report.get("engine_voice"),
                    "kavya_locked": tutor_report.get("kavya_locked"),
                    "final_text": tutor_report.get("final_text"),
                    "vocalized_urdu_text": tutor_report.get("vocalized_urdu_text"),
                    "pause_sculpted_text": tutor_report.get("pause_sculpted_text"),
                    "corrections": tutor_report.get("corrections"),
                    "pause_summary": tutor_report.get("pause_summary"),
                    "nuqta_inventory": tutor_report.get("nuqta_inventory"),
                },
            },
            "metadata": playback_meta
        }
        if is_sample:
            payload["sample_url"] = cache_busted_url
            payload["lines"] = couplet_lines
            payload["full_poem"] = True
        return payload
    except VoiceWorkerOfflineError as woff:
        print(f"[TTS-WORKER-OFFLINE] {woff}")
        raise HTTPException(status_code=503, detail=str(woff))
    except ValueError as ve:
        print(f"[TTS-ERROR] Validation/Voice error in _execute_recitation: {ve}")
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"[TTS-ERROR] Synthesis failed in _execute_recitation: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/poetry/analyze-flow")
async def api_analyze_poetic_flow(req: AnalyzePoeticFlowRequest):
    """
    Runs Stage A (Contextual Spelling Healer) and Stage B (Holistic Poetic Flow Director)
    immediately for the Auto-Healed Spelling interactive strip & Poetic Flow Map preview.
    """
    from backend.poetic_flow_director import heal_poetic_spelling, plan_poetic_flow
    from backend.poetry_voice_trainer import is_kavya_persona

    healer = heal_poetic_spelling(
        req.script or "",
        rejected_words=req.rejected_spelling_words,
        accepted_fixes=req.accepted_spelling_fixes,
        apply_medium_ids=req.apply_medium_spelling_ids,
        honor_memory=True,
    )
    is_kavya = is_kavya_persona(req.voice or "")
    flow_plan = plan_poetic_flow(
        healer["healed_script"] or (req.script or ""),
        emotion_key=req.emotion or "neutral",
        emotion_intensity=req.emotion_intensity or "balanced",
        is_kavya=is_kavya,
    )
    return {
        "success": True,
        "healing": healer,
        "flow_plan": flow_plan,
        "kavya_locked": is_kavya,
        "flow_director_enabled": True if req.flow_director_enabled is None else bool(req.flow_director_enabled),
    }


@app.post("/api/transliterate")
async def api_transliterate(req: TransliterateRequest):
    """Converts detected Hinglish input into both Hindi (Devanagari) and Urdu (Nastaliq) scripts."""
    from backend.universal_phonetics import convert_hinglish_to_hindi_and_urdu
    res = convert_hinglish_to_hindi_and_urdu(req.script or "")
    try:
        from backend.urdu_tutor import schedule_async_urdu_self_learning
        schedule_async_urdu_self_learning(req.script or "", source="transliterate")
    except Exception:
        pass
    return {"success": True, **res}


@app.post("/api/transliterate/reverse")
async def api_transliterate_reverse(req: ReverseTransliterateRequest):
    """Syncs Hindi edits into reciter-friendly Hinglish + Urdu and cross-learns word pairs."""
    from backend.cross_learning import convert_hindi_to_hinglish_and_urdu
    return convert_hindi_to_hinglish_and_urdu(
        req.hindi or "",
        previous_hindi=req.previous_hindi or "",
        hinglish_text=req.hinglish or "",
        learn=True if req.learn is None else bool(req.learn),
    )


@app.get("/api/cross-learn")
async def api_cross_learn_summary():
    """Returns cross-learned Hindi <-> reciter-friendly Hinglish vocabulary summary."""
    from backend.cross_learning import get_cross_learned_summary
    return {"success": True, **get_cross_learned_summary()}


@app.post("/api/cross-learn")
async def api_cross_learn_update(req: CrossLearnRequest):
    """Cross-learns explicit or diff-detected Hindi <-> reciter-friendly Hinglish pairs."""
    from backend.cross_learning import (
        get_cross_learned_summary,
        learn_from_hinglish_edit,
        learn_hindi_hinglish_pair,
    )

    if (req.hindi_word or "").strip() and (req.hinglish_word or "").strip():
        pair = learn_hindi_hinglish_pair(
            req.hindi_word or "",
            req.hinglish_word or "",
            note=(req.note or "").strip() or "Manual Hindi <-> Hinglish cross-learn",
        )
        summary = get_cross_learned_summary()
        return {
            "success": True,
            "learned_pairs": [pair] if pair else [],
            "cross_learned_count": summary["hindi_to_hinglish_count"],
        }

    return learn_from_hinglish_edit(
        hindi_text=req.hindi_text or "",
        prev_hinglish=req.prev_hinglish or "",
        new_hinglish=req.new_hinglish or "",
    )


@app.post("/api/debug/transliterate-hinglish")
async def api_debug_transliterate_hinglish(req: DebugHinglishRequest):
    """
    Lightweight verification utility inspecting Tier 1-4 Hinglish translation across
    Hindi (`hi-IN-*`), XTTS-v2, Urdu (`ur-*`), and Hinglish (`en-IN-*`), plus voice preparation.
    """
    import time
    from backend.hinglish_engine import (
        init_hinglish_engine_cache,
        score_clause_hinglish,
        transliterate_hinglish_line,
    )

    t0 = time.perf_counter()
    raw = req.script or ""
    lines = [ln for ln in raw.splitlines()] if raw else [""]
    hindi_out = "\n".join(transliterate_hinglish_line(ln, "hindi") if ln.strip() else "" for ln in lines)
    xtts_out = "\n".join(transliterate_hinglish_line(ln, "xtts") if ln.strip() else "" for ln in lines)
    urdu_out = "\n".join(transliterate_hinglish_line(ln, "urdu") if ln.strip() else "" for ln in lines)
    hinglish_out = "\n".join(transliterate_hinglish_line(ln, "hinglish") if ln.strip() else "" for ln in lines)
    clause_analysis = [
        {"line": ln, **score_clause_hinglish(ln)}
        for ln in lines if ln.strip()
    ]
    voice_prepared = None
    if req.voice:
        from backend.reader_accent import prepare_professional_reading
        catalog = await get_all_voices()
        vmeta = catalog.get("voices_dict", {}).get(req.voice) or {"id": req.voice}
        voice_prepared = "\n".join(
            prepare_professional_reading(ln, vmeta)[0] if ln.strip() else ""
            for ln in lines
        )

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    return {
        "success": True,
        "raw": raw,
        "hindi": hindi_out,
        "xtts": xtts_out,
        "urdu": urdu_out,
        "hinglish": hinglish_out,
        "voice_prepared": voice_prepared,
        "clause_analysis": clause_analysis,
        "cache_entries": init_hinglish_engine_cache(),
        "elapsed_ms": elapsed_ms,
    }


@app.post("/api/tts/synthesize")
@app.post("/api/synthesize")
async def api_synthesize(req: SynthesizeRequest):
    """Synthesizes full Shayari master MP3 with selected voice, emotion, style, and soundscape."""
    return await _execute_recitation(req, is_sample=False)


@app.post("/api/tts/sample")
@app.post("/api/sample")
async def api_sample(req: SynthesizeRequest):
    """Full-Poem Sample Preview so users hear the entire poem before generating Master downloads."""
    return await _execute_recitation(req, is_sample=True)


@app.post("/api/seo-hashtags")
async def api_seo_hashtags(req: SeoHashtagsRequest):
    """Generates poem-grounded Instagram SEO keywords, caption, and tiered viral hashtags."""
    from backend.seo_hashtags import generate_instagram_seo_pack
    pack = generate_instagram_seo_pack(
        script=req.script or "",
        emotion=req.emotion or "neutral",
        voice_name=req.voice or "",
        poet_handle=req.poet_handle or "",
        script_mode=req.script_mode,
        max_hashtags=req.max_hashtags,
        seo_mode=req.seo_mode or "reels",
    )
    return {"success": True, **pack}

# --- Universal Pronunciation & Voice Word Fixer Endpoints ---

@app.get("/api/voice/fixes")
async def api_get_voice_fixes():
    """Returns all universal pronunciation corrections."""
    from backend.universal_phonetics import load_all_pronunciation_fixes
    fixes = load_all_pronunciation_fixes()
    return {"success": True, "fixes": fixes, "count": len(fixes)}

@app.post("/api/voice/teach-word")
async def api_voice_teach_word(req: VoiceTeachWordRequest):
    """Saves a pronunciation correction rule applied across all voice models and translators."""
    from backend.universal_phonetics import save_pronunciation_fix
    res = save_pronunciation_fix(req.word, req.pronunciation)
    return res

@app.delete("/api/voice/teach-word")
async def api_voice_delete_word(word: str = Query(...)):
    """Deletes a pronunciation correction rule."""
    from backend.universal_phonetics import delete_pronunciation_fix
    ok = delete_pronunciation_fix(word)
    return {"success": ok, "word": word}

@app.get("/api/phonetics/profile")
async def api_phonetics_profile():
    """Inspects unified phonetic training profile across Kavya, all voices, and Hinglish translator."""
    from backend.universal_phonetics import get_phonetic_training_status
    return get_phonetic_training_status()

@app.post("/api/phonetics/train")
async def api_phonetics_train(req: VoiceTeachWordRequest):
    """Unified endpoint: trains Kavya, all voice agents, and Hinglish-to-Hindi/Urdu translator together."""
    from backend.universal_phonetics import train_phonetic_rule
    try:
        res = train_phonetic_rule(req.word, req.pronunciation)
        return {**res, "profile": jay_instance.get_profile()}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

@app.delete("/api/phonetics/train")
async def api_phonetics_untrain(word: str = Query(...)):
    """Removes a custom trained phonetic rule across all voice agents and Hinglish translator."""
    from backend.universal_phonetics import untrain_phonetic_rule
    ok = untrain_phonetic_rule(word)
    return {"success": ok, "word": word, "profile": jay_instance.get_profile()}

_ROMAN_AUDITION_CUE_MAP: Dict[str, str] = {
    "zoo": "ज़ू",
    "zebra": "ज़ेबरा",
    "zero": "ज़ीरो",
    "jug": "जग",
    "jam": "जैम",
    "manzil": "मंज़िल",
    "khaamoshee": "ख़ामोशी",
    "khamoshi": "ख़ामोशी",
    "zindagee": "ज़िंदगी",
    "zindagi": "ज़िंदगी",
    "hamaare": "हमारे",
    "humare": "हमारे",
    "musalsal": "मुसलसल",
    "qayamat": "क़यामत",
    "qayaamat": "क़यामत",
    "khuda": "ख़ुदा",
    "khudaa": "ख़ुदा",
    "ghazal": "ग़ज़ल",
    "nazm": "नज़्म",
    "waqt": "वक़्त",
    "ishq": "इश्क़",
    "aks": "अक्स",
    "berahem": "बेरेह्म",
    "beraham": "बेरेह्म",
    "bereham": "बेरेह्म",
    "bayrehem": "बेरेह्म",
    "bayrehm": "बेरेह्म",
    "be-reham": "बेरेह्म",
    "be-rahm": "बेरेह्म",
}


def _latin_audition_to_devanagari(text: str) -> str:
    """
    Converts Roman/Hinglish phonetic cues (e.g. 'khaamoshee', 'man-zil', 'zero', 'jug')
    into unambiguous dotted Devanagari so non-English TTS voices never misspell English phonetics.
    """
    from backend.hinglish_engine import _syllabic_word_to_devanagari, transliterate_hinglish_line
    from backend.reader_accent import NUQTA_CANONICAL_PATTERNS, canonicalize_poetic_devanagari

    def _conv_piece(piece: str) -> str:
        low = piece.lower().strip()
        if not low:
            return ""
        if low in _ROMAN_AUDITION_CUE_MAP:
            return _ROMAN_AUDITION_CUE_MAP[low]
        trans = transliterate_hinglish_line(piece, target_script="hindi", use_cache=False, poetic_pauses=False)
        if re.search(r"[A-Za-z]", trans):
            trans = _syllabic_word_to_devanagari(piece)
        out = canonicalize_poetic_devanagari(trans)
        if any(marker in low for marker in ("z", "f", "q", "kh", "gh")):
            for pat, repl in NUQTA_CANONICAL_PATTERNS:
                out = pat.sub(repl, out)
            if "z" not in low:
                out = re.sub(r"\u095b|\u091c\u093c", "ज", out)
        return out

    tokens = [tok.strip() for tok in str(text or "").strip().split() if tok.strip()]
    converted_tokens: List[str] = []
    for tok in tokens:
        if not re.search(r"[A-Za-z]", tok):
            converted_tokens.append(tok)
            continue
        low_tok = tok.lower()
        if low_tok in _ROMAN_AUDITION_CUE_MAP:
            converted_tokens.append(_ROMAN_AUDITION_CUE_MAP[low_tok])
            continue
        if "-" in tok:
            parts = [_conv_piece(p) for p in tok.split("-") if p.strip()]
            converted_tokens.append(" ".join(p for p in parts if p))
        else:
            converted_tokens.append(_conv_piece(tok))
    return " ".join(t for t in converted_tokens if t).strip()


def _prepare_dry_audition_render_plan(
    clean_input: str,
    v_info: Dict[str, Any],
    voice_id: str,
    faithful_candidate: bool = False,
) -> Dict[str, Any]:
    """
    Separates UI `spoken_label` from engine-specific `tts_render_text` so every
    active voice receives crisp native-script phonetics without OOV avagraha crashes,
    ignored Devanagari hyphens, Azure pesh corruption, or skipped local-Veena BPE mapping.
    """
    from backend.inference_preprocessor import preprocess_for_inference
    from backend.jay_scripts import urdu_to_jay_devanagari
    from backend.phonetic_trainer import (
        apply_kavya_trained_phonetics,
        compile_en_in_indian_romanizer,
        compile_local_indic_script,
        compile_urdu_script,
    )
    from backend.reader_accent import normalize_urdu_for_neural, prepare_professional_reading

    v_eng = str(v_info.get("engine") or "edge_tts")
    actual_voice = str(v_info.get("synthesis_voice_id") or v_info.get("id") or voice_id or "hi-IN-MadhurNeural")
    if actual_voice.startswith("en-IN"):
        actual_voice = "ur-IN-GulNeural" if any(t in actual_voice.lower() for t in ("neerja", "ananya")) else "ur-IN-SalmanNeural"
    use_xtts = bool(v_info.get("use_xtts")) or v_eng in ("XTTS-v2-Clone", "xtts") or actual_voice == "XTTS-v2-Clone"
    is_local_indic = v_eng in ("local_veena", "local_svara")

    has_dev = bool(re.search(r"[\u0900-\u097F]", clean_input))
    has_ur = bool(re.search(r"[\u0600-\u06FF]", clean_input))
    has_lat = bool(re.search(r"[A-Za-z]", clean_input))

    from backend.talaffuz_tutor import PoetryTalaffuzTutor, assert_native_recitation_script

    if faithful_candidate:
        if actual_voice.startswith("ur-"):
            if has_dev and not has_ur:
                dev_for_ur = re.sub(r"\u093d+", "", clean_input).strip()
                spoken_text = compile_urdu_script(dev_for_ur).rstrip("۔.")
            elif has_lat and not has_ur and not has_dev:
                dev_bridge = _latin_audition_to_devanagari(clean_input)
                spoken_text = compile_urdu_script(dev_bridge).rstrip("۔.")
            else:
                spoken_text = clean_input
        elif has_ur and not has_dev:
            spoken_text = urdu_to_jay_devanagari(clean_input)
        elif has_lat and not has_dev and not has_ur:
            spoken_text = _latin_audition_to_devanagari(clean_input)
        elif (actual_voice.startswith("hi-IN") or use_xtts or v_eng == "azure_speech" or is_local_indic) and has_dev and has_lat:
            spoken_text = apply_kavya_trained_phonetics(
                clean_input,
                target_compiler="xtts_v2" if use_xtts else "hi_in_sahityik",
            )
        else:
            spoken_text = clean_input
    else:
        tutor_prep = PoetryTalaffuzTutor.prepare(
            clean_input,
            v_info,
            apply_memory=True,
            increment_memory_usage=True,
            allow_single_word_hinglish=True,
        )
        pre_text, _ = preprocess_for_inference(
            tutor_prep["stage3_text"] or clean_input,
            voice_id=voice_id or "",
            engine=v_eng,
            increment_memory_usage=False,
            enable_hinglish_nuqta_map=True,
            allow_single_word_hinglish=True,
        )
        spoken_text, _ = prepare_professional_reading(pre_text, v_info)

    spoken_label = spoken_text
    render = spoken_text
    speed_scale = 1.0
    had_avagraha = "\u093d" in render
    if had_avagraha:
        # Avagraha (ऽ) triggers OOV/failure in Edge-TTS and local BPE; replace with gentle sustained pacing
        render = re.sub(r"\u093d+", "", render).strip()
        speed_scale = 0.88

    if actual_voice.startswith("ur-"):
        render = normalize_urdu_for_neural(render)
        render = re.sub(r"(?<=[\u0600-\u06FF])\s*-\s*(?=[\u0600-\u06FF])", " ", render)
    elif is_local_indic or use_xtts:
        # Keep Kavya/local/XTTS auditions strictly NFC Dotted Devanagari (zero Roman BPE anchors)
        render = re.sub(r"(?<=[\u0900-\u097F\u093c\u094d\u0901-\u0903])\s*-\s*(?=[\u0900-\u097F])", " ", render)
    else:
        # Microsoft Edge/Azure Hindi voices ignore hyphens inside Devanagari words; space breaks force distinct syllables
        render = re.sub(r"(?<=[\u0900-\u097F\u093c\u094d\u0901-\u0903])\s*-\s*(?=[\u0900-\u097F])", " ", render)

    render, _ = assert_native_recitation_script(
        render,
        target_script=("urdu" if actual_voice.startswith("ur-") else "hindi"),
        agent_id=actual_voice,
    )
    render = re.sub(r"\s+", " ", render).strip() or spoken_label
    if render and not re.search(r"[।.?!,…۔]$", render):
        if re.search(r"[\u0600-\u06FF]", render) and actual_voice.startswith("ur-"):
            tts_render_text = f"{render}۔"
        else:
            tts_render_text = f"{render}।"
    else:
        tts_render_text = render

    return {
        "v_eng": v_eng,
        "actual_voice": actual_voice,
        "use_xtts": use_xtts,
        "spoken_label": spoken_label,
        "tts_render_text": tts_render_text,
        "speed_scale": speed_scale,
        "had_avagraha": had_avagraha,
    }


async def _synthesize_dry_word_audition(
    *,
    text_to_speak: str,
    voice_id: str,
    speed: float = 0.90,
    pitch: int = -5,
    style: str = "neutral",
    intensity: str = "balanced",
    faithful_candidate: bool = False,
) -> Dict[str, Any]:
    """
    Shared dry single-word vocal synthesis helper (zero ambient background tracks)
    honoring active voice profile, rate, pitch, and emotion preset.
    When `faithful_candidate=True`, preserves candidate orthography cleanly so nuanced
    nuqta / schwa / script differences are directly audible.
    """
    import asyncio
    import hashlib
    from pydub import AudioSegment
    from backend.crikk_voices import find_local_clone_reference
    from backend.emotion_engine import compute_emotion_prosody
    from backend.talaffuz_cleaner import DEFAULT_CLEANER
    from backend.tts_engine import (
        is_azure_speech_available,
        standardize_pcm_44100_mono,
        strip_dead_air_silence,
        synthesize_phrase_azure_tts,
        synthesize_phrase_edge_tts,
    )
    from backend.voice_cloner import (
        _prepare_xtts_terminal_text,
        get_conditioned_voice_path,
        get_clone_worker_status,
        is_coqui_xtts_available,
        resolve_clone_cloud_fallback_profile,
        synthesize_via_remote_clone_worker,
        synthesize_with_xtts_clone,
    )
    from backend.voice_profiles import apply_voice_profile_acoustic_signature, get_voice_acoustic_profile
    from backend.voice_registry import resolve_local_indic_cloud_fallback, resolve_voice_info

    clean_input = DEFAULT_CLEANER.clean(text_to_speak or "")
    if not clean_input:
        raise HTTPException(status_code=400, detail="Phonetic text is required.")

    v_info = resolve_voice_info(voice_id or "")
    if v_info.get("engine") in ("local_veena", "local_svara"):
        from backend.local_indic_tts import is_local_indic_tts_available

        if not is_local_indic_tts_available():
            v_info = resolve_local_indic_cloud_fallback(v_info, script_text=clean_input)
    elif bool(v_info.get("use_xtts")) or v_info.get("engine") == "XTTS-v2-Clone":
        worker_stat = get_clone_worker_status(slug=str(v_info.get("slug") or v_info.get("id") or ""))
        if not worker_stat["online"]:
            print(f"[TTS-CLOUD-FALLBACK] Word audition clone worker Offline ({worker_stat['message']}) — using Close-Mic non-Madhur Cloud Neural actor.")
            v_info = resolve_clone_cloud_fallback_profile(v_info)
    vp_sig = get_voice_acoustic_profile(v_info.get("id") or v_info.get("synthesis_voice_id") or voice_id or "")

    plan = _prepare_dry_audition_render_plan(
        clean_input=clean_input,
        v_info=v_info,
        voice_id=voice_id or "hi-IN-MadhurNeural",
        faithful_candidate=faithful_candidate,
    )
    v_eng = plan["v_eng"]
    actual_voice = plan["actual_voice"]
    use_xtts = plan["use_xtts"]
    spoken_label = plan["spoken_label"]
    tts_render_text = plan["tts_render_text"]

    base_speed = max(0.80, min(1.25, float(speed if speed is not None else 0.90)))
    aud_speed = max(0.75, min(1.25, base_speed * float(plan["speed_scale"])))
    safe_pitch = max(-5, min(5, int(round(pitch if pitch is not None else -5))))
    if v_info.get("is_cloud_fallback"):
        v_rate = int(v_info.get("rate_offset", -5))
        v_pitch = int(v_info.get("pitch_offset", 2))
    else:
        v_rate = int(vp_sig.get("rate_offset", v_info.get("rate_offset", 0)) or 0)
        v_pitch = int(vp_sig.get("pitch_offset", v_info.get("pitch_offset", 0)) or 0)
    prosody = compute_emotion_prosody(
        emotion_key=style or "neutral",
        intensity_key=intensity or "balanced",
        is_misra_e_sani=False,
        base_rate=v_rate,
        base_pitch=v_pitch,
        manual_speed=aud_speed,
        manual_pitch=safe_pitch,
    )

    if use_xtts:
        slug = str(v_info.get("slug") or v_info.get("id") or "custom")
        worker_stat = get_clone_worker_status(slug=slug)
        if not worker_stat["online"]:
            raise HTTPException(
                status_code=503,
                detail=f"Clone worker Offline for word preview ({worker_stat['message']}). Silent fallback to Madhur disabled.",
            )
        if worker_stat["backend"] == "remote_worker":
            phrase_seg = await asyncio.to_thread(
                synthesize_via_remote_clone_worker,
                text=tts_render_text,
                slug=slug,
                speed=prosody.xtts_speed,
                pitch=prosody.final_pitch,
                language="hi",
            )
        else:
            ref_clip = get_conditioned_voice_path(slug) or find_local_clone_reference(slug)
            decode_cfg = v_info.get("xtts_decode_config") or {}
            xtts_txt = _prepare_xtts_terminal_text(tts_render_text)
            phrase_seg = synthesize_with_xtts_clone(
                text=xtts_txt,
                latent_slug=slug,
                wav_path=ref_clip,
                temperature=prosody.xtts_temp,
                top_k=int(decode_cfg.get("top_k", 45)),
                top_p=float(decode_cfg.get("top_p", 0.82)),
                repetition_penalty=float(decode_cfg.get("repetition_penalty", 8.0)),
                length_penalty=float(decode_cfg.get("length_penalty", 1.0)),
                speed=prosody.xtts_speed,
                language=str(decode_cfg.get("language", "hi")),
            )
    elif v_eng in ("local_veena", "local_svara"):
        from backend.local_indic_tts import apply_clean_atempo, synthesize_with_local_indic_llm
        family = "veena" if v_eng == "local_veena" else "svara"
        phrase_seg = await asyncio.to_thread(
            synthesize_with_local_indic_llm,
            family=family,
            speaker=actual_voice,
            text=tts_render_text,
            emotion_key=style or "neutral",
        )
        phrase_seg = apply_clean_atempo(phrase_seg, aud_speed)
    elif v_eng == "azure_speech" and is_azure_speech_available():
        phrase_seg = synthesize_phrase_azure_tts(
            text=tts_render_text,
            voice=actual_voice,
            rate_str=prosody.rate_str,
            pitch_str=prosody.pitch_str,
            volume_str=getattr(prosody, "vol_str", "+0%"),
        )
    else:
        synth_voice = "hi-IN-MadhurNeural" if actual_voice == "jay-poetic-ai" else actual_voice
        phrase_seg = await synthesize_phrase_edge_tts(
            text=tts_render_text,
            voice=synth_voice,
            rate_str=prosody.rate_str,
            pitch_str=prosody.pitch_str,
            volume_str=getattr(prosody, "vol_str", "+0%"),
            source_text=spoken_label,
        )

    keep_tail = 160 if plan["had_avagraha"] else 120
    phrase_seg = strip_dead_air_silence(
        standardize_pcm_44100_mono(phrase_seg),
        keep_tail_ms=keep_tail,
        silence_thresh=-54,
    )
    phrase_seg = apply_voice_profile_acoustic_signature(phrase_seg, v_info, using_xtts=use_xtts)
    # 150ms silence lead-in & lead-out micro-padding prevents initial/final phoneme clipping in browser playback
    pad_lead = AudioSegment.silent(duration=150, frame_rate=phrase_seg.frame_rate).set_channels(phrase_seg.channels).set_sample_width(phrase_seg.sample_width)
    pad_tail = AudioSegment.silent(duration=150, frame_rate=phrase_seg.frame_rate).set_channels(phrase_seg.channels).set_sample_width(phrase_seg.sample_width)
    phrase_seg = pad_lead + phrase_seg + pad_tail

    safe_hash = hashlib.sha256(
        f"{voice_id}_{actual_voice}_{prosody.rate_str}_{prosody.pitch_str}_{getattr(prosody, 'vol_str', '+0%')}_{style}_{intensity}_{tts_render_text}".encode("utf-8")
    ).hexdigest()[:14]
    ts_ms = int(time.time() * 1000)
    out_file = EXPORTS_DIR / f"word_preview_{safe_hash}.mp3"
    phrase_seg.export(str(out_file), format="mp3", bitrate="192k")

    return {
        "success": True,
        "spoken": spoken_label,
        "tts_render_text": tts_render_text,
        "voice_id": v_info.get("id") or voice_id,
        "voice_engine": v_eng,
        "rate": base_speed,
        "pitch": safe_pitch,
        "style": style,
        "dry_vocal": True,
        "lead_pad_ms": 150,
        "tail_pad_ms": 150,
        "audio_url": f"/exports/{out_file.name}?v={ts_ms}",
    }


@app.post("/api/phonetics/suggest")
async def api_phonetics_suggest(req: PhoneticsSuggestRequest):
    """Generates 4-5 TTS-playable Hindustani acoustic pronunciation candidates for Hindi/Urdu/Hinglish."""
    from backend.phonetic_memory import suggest_phonetic_candidates
    try:
        from backend.urdu_tutor import get_tutor_entry, lookup_urdu_tutor_word
        if not get_tutor_entry(req.word or ""):
            await asyncio.wait_for(
                asyncio.to_thread(lookup_urdu_tutor_word, req.word or "", fetch_online=True, auto_learn=True),
                timeout=3.0,
            )
    except Exception:
        pass
    res = suggest_phonetic_candidates(
        word=req.word,
        context_line=req.context_line or "",
        voice_engine=req.voice_engine or "",
        voice_id=req.voice_id or "",
    )
    return res


@app.get("/api/tutor/status")
async def api_tutor_status():
    """Returns Online Urdu Tutor vocabulary counts, recent auto-learned words, and synced voices."""
    from backend.urdu_tutor import get_urdu_tutor_status
    return get_urdu_tutor_status()


@app.post("/api/tutor/lookup")
async def api_tutor_lookup(req: UrduTutorLookupRequest):
    """Consults Online Urdu Tutor for a single word and trains all 21 voices if discovered."""
    from backend.urdu_tutor import lookup_urdu_tutor_word
    return await asyncio.to_thread(
        lookup_urdu_tutor_word,
        req.word,
        fetch_online=True if req.fetch_online is None else bool(req.fetch_online),
        auto_learn=True if req.auto_learn is None else bool(req.auto_learn),
    )


@app.post("/api/tutor/self-learn")
async def api_tutor_self_learn(req: UrduTutorSelfLearnRequest):
    """Runs an active Online Urdu Tutor batch self-learning cycle on the provided poetry script."""
    from backend.urdu_tutor import self_learn_from_text
    return await asyncio.to_thread(
        self_learn_from_text,
        req.script or "",
        fetch_online=True if req.fetch_online is None else bool(req.fetch_online),
        auto_save=True if req.auto_save is None else bool(req.auto_save),
        source=req.source or "studio_manual",
    )


@app.delete("/api/tutor/word")
async def api_tutor_delete_word(word: str = Query(...)):
    """Removes an auto-learned Urdu tutor rule and updates all downstream voice caches."""
    from backend.urdu_tutor import delete_tutor_learned_word
    return delete_tutor_learned_word(word)


@app.post("/api/tutor/xray")
async def api_tutor_xray(req: TutorXrayRequest):
    """
    Pre-Recitation 'Talaffuz X-Ray' Preview: returns all 5 sequential stages
    (NFC shield, Pronunciation Memory, 500+ Word Nuqta/Izafat Lexicon corrections,
    voice-specific script/vocalization, and Beher breath-pause markers).
    """
    from backend.talaffuz_tutor import PoetryTalaffuzTutor
    res = PoetryTalaffuzTutor.prepare(
        req.script or "",
        agent_id=req.voice_id or "pandit_madhur",
        apply_memory=True,
        increment_memory_usage=False,
        retune_phonetics=bool(req.retune_phonetics),
    )
    return {"success": True, **res}


@app.get("/api/tutor/lexicon")
async def api_tutor_lexicon(q: Optional[str] = Query(None), category: Optional[str] = Query(None), limit: int = Query(50)):
    """Inspects built-in 500+ word Hindustani Talaffuz Lexicon summary & searchable entries."""
    from backend.talaffuz_tutor import _load_lexicon_index, get_lexicon_summary
    summary = get_lexicon_summary()
    lex = _load_lexicon_index()
    items = lex.get("entries") or []
    if category:
        cat_l = category.strip().lower()
        items = [e for e in items if str(e.get("category") or "").lower() == cat_l]
    if q:
        ql = q.strip().lower()
        items = [
            e for e in items
            if ql in str(e.get("canonical_hi") or "").lower()
            or ql in str(e.get("tts_hi") or "").lower()
            or ql in str(e.get("ur") or "")
            or ql in str(e.get("ur_vocalized") or "")
            or ql in str(e.get("roman") or "").lower()
            or any(ql in str(a).lower() for a in (e.get("aliases_hi") or []) + (e.get("aliases_lat") or []))
        ]
    safe_limit = max(1, min(200, int(limit or 50)))
    return {
        "success": True,
        **summary,
        "matched_count": len(items),
        "entries": items[:safe_limit],
    }


@app.get("/api/tutor/calibrate-all")
@app.post("/api/tutor/calibrate-all")
async def api_tutor_calibrate_all(req: Optional[TutorCalibrateRequest] = None, script: Optional[str] = Query(None)):
    """Runs the benchmark nuqta + izafat sher across every registered male, female, and cloned agent."""
    from backend.talaffuz_tutor import PoetryTalaffuzTutor
    chosen_sher = (req.script if req and req.script else None) or script
    return PoetryTalaffuzTutor.calibrate_all_voices(benchmark_sher=chosen_sher)


class TrainingCorrectionCaptureRequest(BaseModel):
    hinglish_source: str
    normalized_hinglish: Optional[str] = None
    left_context: Optional[List[str]] = None
    right_context: Optional[List[str]] = None
    rejected_output: Optional[str] = ""
    accepted_hindi: str
    accepted_urdu: Optional[str] = ""
    source: Optional[str] = "user_verified"


class DailyTrainRunRequest(BaseModel):
    offline: Optional[bool] = False
    dry_run: Optional[bool] = False


class PendingWordResolveRequest(BaseModel):
    pending_id: str
    action: Optional[str] = "approve"


@app.post("/api/training/capture-correction")
async def api_training_capture_correction(req: TrainingCorrectionCaptureRequest):
    """
    Captures manual word edits or alternate-suggestion flips from Hinglish conversion
    immediately into local context n-grams + Supabase `transliteration_training_memory`.
    User-verified overrides outrank defaults on every future conversion.
    """
    from backend.contextual_transliterator import capture_training_correction
    try:
        res = capture_training_correction(
            hinglish_source=req.hinglish_source,
            accepted_hindi=req.accepted_hindi,
            accepted_urdu=req.accepted_urdu or "",
            rejected_output=req.rejected_output or "",
            left_context=req.left_context or [],
            right_context=req.right_context or [],
            source=req.source or "user_verified",
        )
        return res
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@app.get("/api/training/status")
async def api_training_status():
    """Returns Self-Training Status metrics, user-taught fixes, daily web logs, and pending review queue."""
    from backend.contextual_transliterator import get_training_status
    return get_training_status()


@app.post("/api/training/run-daily")
async def api_training_run_daily(req: Optional[DailyTrainRunRequest] = None):
    """Runs the quarantined & regression-gated Daily Web-Learning Trainer on demand."""
    from scripts.daily_web_trainer import run_daily_training
    from backend.contextual_transliterator import get_training_status

    offline = bool(req.offline) if req else False
    dry_run = bool(req.dry_run) if req else False
    report = await asyncio.to_thread(run_daily_training, offline=offline, dry_run=dry_run)
    status = get_training_status()
    return {**report, "training_status": status}


@app.post("/api/training/pending/resolve")
async def api_training_pending_resolve(req: PendingWordResolveRequest):
    """Promotes or dismisses a single-occurrence web discovery queued in Pending Review."""
    from scripts.daily_web_trainer import resolve_pending_word
    from backend.contextual_transliterator import get_training_status

    res = resolve_pending_word(req.pending_id, action=req.action or "approve")
    if not res.get("success"):
        raise HTTPException(status_code=404, detail=res.get("error") or "Pending item not found")
    return {**res, "training_status": get_training_status()}


@app.post("/api/phonetics/memory")
async def api_phonetics_memory_save(req: PhoneticsMemoryCreateRequest):
    """Saves a verified word -> phonetic_tts rule persistently (JSON + SQLite) and busts caches."""
    from backend.phonetic_memory import save_memory_rule
    orig = (req.original or req.original_word or "").strip()
    phon = (req.phonetic_tts or req.verified_phonetic or "").strip()
    try:
        return save_memory_rule(
            original_word=orig,
            verified_phonetic=phon,
            rule_note=req.rule_note,
            voice_locale=req.voice_locale,
            language=req.language,
            script=req.script,
            voice_engine=req.voice_engine,
            voice_id=req.voice_id,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@app.put("/api/phonetics/memory/{rule_id}")
async def api_phonetics_memory_update(rule_id: str, req: PhoneticsMemoryUpdateRequest):
    """Updates an existing Pronunciation Memory rule in JSON + SQLite and busts caches."""
    from backend.phonetic_memory import update_memory_rule
    new_phon = (req.phonetic_tts or req.verified_phonetic or "").strip()
    try:
        res = update_memory_rule(
            rule_id=rule_id,
            phonetic_tts=new_phon,
            original=req.original or req.original_word,
            rule_note=req.rule_note,
            voice_locale=req.voice_locale,
            voice_engine=req.voice_engine,
            voice_id=req.voice_id,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    if not res.get("updated"):
        raise HTTPException(status_code=404, detail=f"Memory rule '{rule_id}' not found.")
    return res


@app.get("/api/phonetics/memory")
async def api_phonetics_memory_list():
    """Lists all persisted Pronunciation Memory entries."""
    from backend.phonetic_memory import list_memory_rules
    items = list_memory_rules()
    return {"success": True, "items": items, "count": len(items)}


@app.delete("/api/phonetics/memory/{rule_id}")
async def api_phonetics_memory_delete(rule_id: str):
    """Deletes a persisted Pronunciation Memory entry by id and clears caches."""
    from backend.phonetic_memory import delete_memory_rule
    res = delete_memory_rule(rule_id)
    if not res.get("deleted"):
        raise HTTPException(status_code=404, detail=f"Memory rule '{rule_id}' not found.")
    return res


@app.post("/api/tts/preview-word")
async def api_tts_preview_word(req: TtsWordPreviewRequest):
    """
    Single-word dry vocal audition endpoint using active voice_id, rate, pitch, and style.
    Bypasses ambient background tracks so nuqta/schwa distinctions remain crystal clear.
    """
    try:
        result = await _synthesize_dry_word_audition(
            text_to_speak=req.phonetic_text,
            voice_id=req.voice_id or "hi-IN-MadhurNeural",
            speed=req.rate if req.rate is not None else 0.90,
            pitch=req.pitch if req.pitch is not None else -5,
            style=req.style or "neutral",
            intensity=req.intensity or "balanced",
            faithful_candidate=True,
        )
        return {**result, "phonetic_text": req.phonetic_text}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Word audition failed: {str(e)}")


@app.post("/api/voice/preview-word")
async def api_voice_preview_word(req: VoiceWordPreviewRequest):
    """
    Auditions a word or corrected pronunciation in the currently selected voice and active emotion.
    """
    v_id = req.voice_id or req.voice or "hi-IN-MadhurNeural"
    text_to_speak = (req.pronunciation or req.word).strip()
    if not text_to_speak:
        raise HTTPException(status_code=400, detail="Word text is required.")

    try:
        result = await _synthesize_dry_word_audition(
            text_to_speak=text_to_speak,
            voice_id=v_id,
            speed=0.95,
            pitch=-1,
            style=req.emotion or "neutral",
            intensity="balanced",
            faithful_candidate=False,
        )
        return {
            **result,
            "word": req.word,
            "pronunciation": req.pronunciation,
            "voice": v_id,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Word preview failed: {str(e)}")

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

def _resolve_safe_feedback_audio(audio_url: Optional[str]):
    """Safely maps a studio audio URL inside static/output or exports plus its dry flow snapshot."""
    from urllib.parse import urlparse
    from backend.tts_engine import get_dry_rhythm_snapshot

    if not audio_url:
        return None, None
    raw_path = urlparse(str(audio_url)).path
    fname = Path(raw_path).name
    if not fname:
        return None, None

    snap = get_dry_rhythm_snapshot(fname)
    for base_dir in (OUTPUT_STATIC_DIR, EXPORTS_DIR):
        base_res = base_dir.resolve()
        cand = (base_res / fname).resolve()
        if str(cand).startswith(str(base_res)) and cand.exists() and cand.is_file():
            return cand, snap
    return None, snap


@app.post("/api/jay/feedback")
async def api_jay_feedback(req: JayFeedbackRequest):
    """
    Explicit Reinforcement & Post-Retune Verification for Jay:
    - 'retune': Retunes Jay's phonetics & generates deeper poetic cadence weights.
    - 'reinforce' / 'perfect': Verifies acoustic rhythm flow & phonetics after retuning first,
      locking reinforcement only when flow passes.
    """
    from backend.rhythmic_learner import apply_user_cadence_feedback, verify_rhythm_flow

    try:
        audio_path, snap = _resolve_safe_feedback_audio(req.audio_url)
        jay_meta = {"id": "jay-poetic-ai", "engine": "edge_tts", "synthesis_voice_id": "hi-IN-MadhurNeural", "language": "Hindi"}
        act = (req.action or "").strip().lower()
        effective_text = (req.script or "").strip() or ((snap or {}).get("full_script") or "")

        if act in ("reinforce", "perfect"):
            flow_res = verify_rhythm_flow(
                audio_path=audio_path,
                full_text=effective_text,
                voice_id="jay-poetic-ai",
                voice_meta=jay_meta,
                dry_snapshot=snap,
            )
            if flow_res["flow_passed"]:
                result = jay_instance.process_feedback(
                    action="reinforce",
                    style_key=req.style or "late_night_mehfil",
                    manual_speed=req.speed,
                    manual_pitch=req.pitch,
                    score=flow_res.get("score") or req.score,
                )
            else:
                result = {
                    "success": True,
                    "action": "reinforce",
                    "message": flow_res["verdict_summary"],
                    "profile": jay_instance.get_profile(),
                }
            return {
                **result,
                "reinforced": bool(flow_res["flow_passed"]),
                "flow_passed": bool(flow_res["flow_passed"]),
                "flow_check": flow_res,
                "rhythm_critique": flow_res.get("rhythm_critique"),
                "phonetic_check": flow_res.get("phonetic_check"),
                "message": flow_res["verdict_summary"],
            }

        cadence_res = apply_user_cadence_feedback(
            "jay-poetic-ai",
            "retune",
            script_text=effective_text,
            voice_meta=jay_meta,
        )
        result = jay_instance.process_feedback(
            action=act,
            style_key=req.style or "late_night_mehfil",
            manual_speed=req.speed,
            manual_pitch=req.pitch,
            score=req.score,
        )
        return {
            **result,
            "retuned_phonetics": True,
            "phonetic_check": cadence_res.get("phonetic_check"),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/jay/teach-word")
async def api_jay_teach_word(req: JayTeachWordRequest):
    """Adds or updates a custom Hindi/Urdu talaffuz pronunciation rule for Jay."""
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
async def api_jay_delete_word(word: str = Query(..., description="Word to delete from Jay's talaffuz memory")):
    """Deletes a taught word from Jay's custom vocabulary."""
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
async def api_jay_set_register(req: JayRegisterRequest):
    """Sets Jay's preferred poetic register: 'auto' | 'hindi' | 'urdu'."""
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
async def api_jay_reset():
    """Resets Jay's learned memory to factory fresh defaults."""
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
async def api_rhythm_feedback(req: RhythmFeedbackRequest):
    """
    User reinforcement & post-retune verification endpoint:
    - 'retune': Retunes phonetics deeply + nudges cadence parameters toward poetic flow.
    - 'perfect': Verifies acoustic rhythm flow & phonetics on the synthesized take before reinforcing.
    """
    from backend.voice_registry import resolve_voice_info

    try:
        audio_path, snap = _resolve_safe_feedback_audio(req.audio_url)
        v_meta = resolve_voice_info(req.voice_id)
        effective_text = (req.script or "").strip() or ((snap or {}).get("full_script") or "")
        online_tutor_res = None
        if req.action == "retune" and effective_text:
            try:
                from backend.urdu_tutor import self_learn_from_text
                online_tutor_res = await asyncio.wait_for(
                    asyncio.to_thread(
                        self_learn_from_text,
                        effective_text,
                        fetch_online=True,
                        auto_save=True,
                        source="retune_online_tutor",
                    ),
                    timeout=4.5,
                )
            except Exception:
                online_tutor_res = None
        res = apply_user_cadence_feedback(
            req.voice_id,
            req.action,
            audio_path=audio_path,
            script_text=effective_text,
            voice_meta=v_meta,
            dry_snapshot=snap,
        )
        flow_check = res.get("flow_check") or {}
        phon_check = res.get("phonetic_check") or flow_check.get("phonetic_check")
        msg = (
            flow_check.get("verdict_summary")
            if req.action == "perfect" and flow_check.get("verdict_summary")
            else f"Retuned phonetics & cadence profile for {req.voice_id}."
            if req.action == "retune"
            else f"Updated cadence learning profile for {req.voice_id}."
        )
        return {
            "success": True,
            "message": msg,
            "profile": res["profile"],
            "reinforced": res.get("reinforced", False),
            "retuned_phonetics": res.get("retuned_phonetics", False),
            "flow_passed": flow_check.get("flow_passed"),
            "flow_check": flow_check or None,
            "rhythm_critique": flow_check.get("rhythm_critique"),
            "phonetic_check": phon_check,
            "urdu_tutor_report": online_tutor_res or res.get("urdu_tutor_report"),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

def _resolve_studio_user(request: Request, require_auth_if_configured: bool = False) -> Dict[str, Any]:
    """Resolves active Supabase user or Hybrid Local Studio creator."""
    from backend.services.supabase_service import is_supabase_configured, verify_access_token

    auth_header = request.headers.get("authorization")
    profile = verify_access_token(auth_header)
    if profile:
        return profile
    if is_supabase_configured() and require_auth_if_configured:
        raise HTTPException(status_code=401, detail="Please sign in with Email or Google to export or publish.")
    if is_supabase_configured():
        raise HTTPException(status_code=401, detail="Invalid or expired Supabase session.")
    raise HTTPException(status_code=401, detail="Could not resolve studio user.")


@app.post("/api/export/reel")
async def api_export_reel(req: ReelExportRequest, request: Request):
    """Exports a 1080x1920 30fps H.264/AAC MP4 Reel with optional R2 upload, credit check, and free-plan watermark."""
    import base64
    from backend.reel_exporter import export_reel_mp4
    from backend.services.r2_storage import decode_image_data_url, prepare_branded_card_image, upload_media_bytes
    from backend.services.supabase_service import deduct_credit, get_wallet, is_supabase_configured, verify_access_token

    has_auth_hdr = bool(request.headers.get("authorization"))
    enforce_auth = bool(req.consume_credit or req.upload_to_r2)
    user = None
    wallet = {"plan": "free", "credits": 5, "is_pro_active": False}
    if enforce_auth or has_auth_hdr or not is_supabase_configured():
        user = verify_access_token(request.headers.get("authorization"))
        if enforce_auth and is_supabase_configured() and not user:
            raise HTTPException(status_code=401, detail="Please sign in to export or stage Reels.")
        if user:
            wallet = get_wallet(user["id"])

    is_pro = bool(wallet.get("is_pro_active"))
    want_clean = bool(is_pro or req.clean_export)
    credit_spent = False
    remaining_credits = int(wallet.get("credits", 0))

    if (req.consume_credit or (req.clean_export and not is_pro)) and user:
        ded = deduct_credit(user["id"], 1, reason="reel_export")
        if not ded.get("success"):
            raise HTTPException(status_code=402, detail=ded.get("message") or "Insufficient credits. Upgrade to Pro or buy a credit pack.")
        credit_spent = ded.get("plan") != "pro"
        remaining_credits = int(ded.get("remaining_credits", 0))

    # Stamp subtle "Made at mehfilvoicestudio.com" in Pillow before FFmpeg when on free plan
    frame_to_render = req.frame_data_url
    apply_watermark = (not is_pro) and (not credit_spent) and bool(req.upload_to_r2 or has_auth_hdr or req.consume_credit)
    if apply_watermark:
        try:
            raw_img = decode_image_data_url(req.frame_data_url)
            branded_png, _, _ = prepare_branded_card_image(
                raw_img,
                aspect_ratio="9:16",
                output_format="PNG",
                apply_watermark=True,
            )
            frame_to_render = "data:image/png;base64," + base64.b64encode(branded_png).decode("ascii")
        except Exception:
            frame_to_render = req.frame_data_url

    try:
        res = await asyncio.to_thread(
            export_reel_mp4,
            frame_data_url=frame_to_render,
            audio_url=req.audio_url,
            accent_color=req.accent_color or "#9A3412",
            include_waveform=True if req.include_waveform is None else bool(req.include_waveform),
        )
        res["watermarked"] = apply_watermark
        res["plan"] = wallet.get("plan", "free")
        res["remaining_credits"] = remaining_credits

        if req.upload_to_r2:
            rel_name = Path(res["reel_url"].split("?")[0]).name
            mp4_path = OUTPUT_STATIC_DIR / rel_name
            if mp4_path.exists():
                key = f"reels/{(user or {}).get('id', 'studio')}/{rel_name}"
                staged = await asyncio.to_thread(
                    upload_media_bytes,
                    mp4_path.read_bytes(),
                    key=key,
                    content_type="video/mp4",
                    public_base_url=str(request.base_url).rstrip("/"),
                )
                res["r2_url"] = staged["url"]
                res["storage_provider"] = staged["storage_provider"]
                res["public_https_ready"] = staged["public_https_ready"]
        return res
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except FileNotFoundError as fnf:
        raise HTTPException(status_code=404, detail=str(fnf))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Reel export failed: {str(e)}")


# ==============================================================================
# Pillar 1, 2 & 3: SaaS Auth, Wallet, R2 Media, Payments, Meta IG & Kalam Studio
# ==============================================================================

@app.get("/api/auth/session")
async def api_auth_session(request: Request):
    from backend.services.instagram_service import get_meta_public_config
    from backend.services.payments_service import get_payments_public_config
    from backend.services.r2_storage import is_r2_configured
    from backend.services.supabase_service import (
        get_social_accounts,
        get_supabase_public_config,
        get_wallet,
        is_supabase_configured,
        verify_access_token,
    )

    supa_cfg = get_supabase_public_config()
    auth_header = request.headers.get("authorization")
    user = verify_access_token(auth_header)
    if is_supabase_configured() and not auth_header:
        return {
            "success": True,
            "authenticated": False,
            "wallet": None,
            "social_accounts": [],
            "saas": {
                "supabase": supa_cfg,
                "r2_configured": is_r2_configured(),
                "payments": get_payments_public_config(),
                "meta": get_meta_public_config(),
            },
        }
    if not user:
        return {
            "success": True,
            "authenticated": False,
            "wallet": None,
            "social_accounts": [],
            "saas": {
                "supabase": supa_cfg,
                "r2_configured": is_r2_configured(),
                "payments": get_payments_public_config(),
                "meta": get_meta_public_config(),
            },
        }

    wallet = get_wallet(user["id"])
    accounts = get_social_accounts(user["id"], include_secrets=False)
    return {
        "success": True,
        "authenticated": True,
        "wallet": wallet,
        "social_accounts": accounts,
        "saas": {
            "supabase": supa_cfg,
            "r2_configured": is_r2_configured(),
            "payments": get_payments_public_config(),
            "meta": get_meta_public_config(),
        },
    }


@app.post("/api/auth/signup")
async def api_auth_signup(req: AuthCredentialsRequest):
    from backend.services.supabase_service import signup_with_email

    try:
        return signup_with_email(req.email, req.password, req.full_name or "")
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Signup failed: {str(e)}")


@app.post("/api/auth/login")
async def api_auth_login(req: AuthCredentialsRequest):
    from backend.services.supabase_service import login_with_email

    try:
        return login_with_email(req.email, req.password)
    except ValueError as ve:
        raise HTTPException(status_code=401, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Login failed: {str(e)}")


@app.get("/api/auth/google")
async def api_auth_google(request: Request, redirect_to: Optional[str] = Query(None)):
    from backend.services.supabase_service import get_google_oauth_url

    target = redirect_to or str(request.base_url).rstrip("/")
    try:
        return {"success": True, "url": get_google_oauth_url(target)}
    except RuntimeError as re_err:
        raise HTTPException(status_code=400, detail=str(re_err))


@app.get("/api/wallet")
async def api_get_wallet(request: Request):
    from backend.services.payments_service import PRICING_CATALOG
    from backend.services.supabase_service import get_social_accounts, get_wallet, list_posts

    user = _resolve_studio_user(request, require_auth_if_configured=True)
    return {
        "success": True,
        "wallet": get_wallet(user["id"]),
        "social_accounts": get_social_accounts(user["id"], include_secrets=False),
        "posts": list_posts(user["id"], limit=15),
        "pricing": PRICING_CATALOG,
    }


@app.post("/api/wallet/demo-plan")
async def api_wallet_demo_plan(req: DemoPlanRequest, request: Request):
    from backend.services.supabase_service import set_local_demo_plan

    user = _resolve_studio_user(request, require_auth_if_configured=False)
    try:
        wallet = set_local_demo_plan(user["id"], req.plan, credits=req.credits)
        return {"success": True, "wallet": wallet}
    except RuntimeError as re_err:
        raise HTTPException(status_code=403, detail=str(re_err))


@app.post("/api/media/stage-card")
async def api_stage_card_media(req: StageCardRequest, request: Request):
    """
    Normalizes an exported 1080x1920 (9:16) or 1080x1350 (4:5) poetry card, applies
    free-tier branding ('Made at mehfilvoicestudio.com') unless Pro/paid credit,
    and uploads to Cloudflare R2 (or local /exports fallback).
    """
    import uuid
    from backend.services.r2_storage import decode_image_data_url, prepare_branded_card_image, upload_media_bytes
    from backend.services.supabase_service import deduct_credit, get_wallet, is_supabase_configured, verify_access_token

    enforce_auth = bool(req.consume_credit or req.upload_to_r2)
    user = verify_access_token(request.headers.get("authorization"))
    if enforce_auth and is_supabase_configured() and not user:
        raise HTTPException(status_code=401, detail="Please sign in to export or stage media cards.")

    wallet = get_wallet(user["id"]) if user else {"plan": "free", "credits": 5, "is_pro_active": False}
    is_pro = bool(wallet.get("is_pro_active"))
    remaining_credits = int(wallet.get("credits", 0))
    credit_spent = False

    if (req.consume_credit or (req.clean_export and not is_pro)) and user:
        ded = deduct_credit(user["id"], 1, reason="card_export")
        if not ded.get("success"):
            raise HTTPException(status_code=402, detail=ded.get("message") or "Insufficient credits.")
        credit_spent = ded.get("plan") != "pro"
        remaining_credits = int(ded.get("remaining_credits", 0))

    apply_watermark = (not is_pro) and (not credit_spent)
    fmt = "PNG" if (req.output_format or "JPEG").upper() == "PNG" else "JPEG"
    ext = "png" if fmt == "PNG" else "jpg"
    mime = "image/png" if fmt == "PNG" else "image/jpeg"

    try:
        raw_bytes = decode_image_data_url(req.frame_data_url)
        rendered_bytes, out_w, out_h = await asyncio.to_thread(
            prepare_branded_card_image,
            raw_bytes,
            aspect_ratio=req.aspect_ratio or "9:16",
            output_format=fmt,
            apply_watermark=apply_watermark,
        )
        uid_seg = (user or {}).get("id", "studio")
        fname = f"card_{out_w}x{out_h}_{uuid.uuid4().hex[:10]}.{ext}"
        staged = await asyncio.to_thread(
            upload_media_bytes,
            rendered_bytes,
            key=f"cards/{uid_seg}/{fname}",
            content_type=mime,
            public_base_url=str(request.base_url).rstrip("/"),
        )
        return {
            **staged,
            "filename": fname,
            "width": out_w,
            "height": out_h,
            "aspect_ratio": req.aspect_ratio or "9:16",
            "watermarked": apply_watermark,
            "plan": wallet.get("plan", "free"),
            "remaining_credits": remaining_credits,
        }
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Card staging failed: {str(e)}")


@app.post("/api/payments/razorpay/order")
async def api_razorpay_order(req: RazorpayOrderRequest, request: Request):
    from backend.services.payments_service import create_razorpay_order

    user = _resolve_studio_user(request, require_auth_if_configured=True)
    try:
        return create_razorpay_order(user["id"], req.package_id)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except RuntimeError as re_err:
        raise HTTPException(status_code=400, detail=str(re_err))


@app.post("/api/payments/razorpay/verify")
async def api_razorpay_verify(req: RazorpayVerifyRequest, request: Request):
    from backend.services.payments_service import verify_and_credit_razorpay

    user = _resolve_studio_user(request, require_auth_if_configured=True)
    try:
        return verify_and_credit_razorpay(
            user_id=user["id"],
            razorpay_order_id=req.razorpay_order_id,
            razorpay_payment_id=req.razorpay_payment_id,
            razorpay_signature=req.razorpay_signature,
            package_id=req.package_id,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except RuntimeError as re_err:
        raise HTTPException(status_code=400, detail=str(re_err))


@app.post("/api/payments/dodo/checkout")
async def api_dodo_checkout(req: DodoCheckoutRequest, request: Request):
    from backend.services.payments_service import create_dodo_checkout

    user = _resolve_studio_user(request, require_auth_if_configured=True)
    fallback_return = f"{str(request.base_url).rstrip('/')}/?payment=dodo_complete"
    try:
        return create_dodo_checkout(
            user_id=user["id"],
            email=user.get("email", ""),
            full_name=user.get("full_name", ""),
            package_id=req.package_id,
            return_url=req.return_url or fallback_return,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except RuntimeError as re_err:
        raise HTTPException(status_code=400, detail=str(re_err))


@app.post("/api/payments/dodo/webhook")
async def api_dodo_webhook(request: Request):
    from backend.services.payments_service import handle_dodo_webhook

    raw_body = await request.body()
    try:
        return handle_dodo_webhook(raw_body, dict(request.headers))
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except RuntimeError as re_err:
        raise HTTPException(status_code=400, detail=str(re_err))


@app.get("/api/auth/meta/connect")
async def api_meta_connect(
    request: Request,
    redirect: bool = Query(False, description="When true, redirects HTTP 302 directly to Meta OAuth"),
):
    from backend.services.instagram_service import build_meta_oauth_url

    user = _resolve_studio_user(request, require_auth_if_configured=True)
    callback_uri = f"{str(request.base_url).rstrip('/')}/api/auth/meta/callback"
    try:
        oauth_url = build_meta_oauth_url(user_id=user["id"], redirect_uri=callback_uri)
        if redirect:
            return RedirectResponse(url=oauth_url, status_code=302)
        return {"success": True, "url": oauth_url, "redirect_uri": callback_uri}
    except RuntimeError as re_err:
        raise HTTPException(status_code=400, detail=str(re_err))


@app.get("/api/auth/meta/callback")
async def api_meta_callback(
    request: Request,
    code: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
    error: Optional[str] = Query(None),
    error_description: Optional[str] = Query(None),
):
    from backend.services.instagram_service import complete_meta_oauth, verify_signed_oauth_state

    if error:
        return HTMLResponse(
            f"<h2>Meta Connection Cancelled</h2><p>{error_description or error}</p>"
            "<script>if(window.opener){window.opener.postMessage({type:'mehfil_meta_error',error:'cancelled'},'*');setTimeout(()=>window.close(),1200);}</script>",
            status_code=400,
        )
    user_id = verify_signed_oauth_state(state or "")
    if not code or not user_id:
        raise HTTPException(status_code=400, detail="Invalid or expired Meta OAuth state parameter.")

    callback_uri = f"{str(request.base_url).rstrip('/')}/api/auth/meta/callback"
    try:
        res = complete_meta_oauth(code=code, redirect_uri=callback_uri, user_id=user_id)
        ig_handle = res.get("ig_username") or "mehfilvoicestudio"
        return HTMLResponse(
            "<!DOCTYPE html><html><body style='font-family:sans-serif;background:#FAF6EE;color:#1F1A17;padding:32px;text-align:center'>"
            f"<h2>✅ Connected @{ig_handle}</h2><p>You can close this window and return to Mehfil Voice Studio.</p>"
            f"<script>if(window.opener){{window.opener.postMessage({{type:'mehfil_meta_connected',ig_username:'{ig_handle}'}},'*');setTimeout(()=>window.close(),900);}}else{{window.location.href='/?meta_connected=1';}}</script>"
            "</body></html>"
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Meta OAuth callback failed: {str(e)}")


@app.get("/api/social-accounts")
async def api_list_social_accounts(request: Request):
    from backend.services.supabase_service import get_social_accounts

    user = _resolve_studio_user(request, require_auth_if_configured=True)
    return {"success": True, "accounts": get_social_accounts(user["id"], include_secrets=False)}


@app.delete("/api/social-accounts/{platform}")
async def api_delete_social_account(platform: str, request: Request):
    from backend.services.supabase_service import delete_social_account

    user = _resolve_studio_user(request, require_auth_if_configured=True)
    removed = delete_social_account(user["id"], platform)
    return {"success": True, "removed": removed, "platform": platform}


@app.post("/api/instagram/publish")
async def api_instagram_publish(req: InstagramPublishRequest, request: Request):
    """
    Stages media to Cloudflare R2 (1080x1350/1080x1920 .jpg Card or 1080x1920 .mp4 Reel),
    deducts 1 credit atomically on free plan, and publishes via Meta Graph API v21.0
    (or saves scheduled post when scheduled_for is set).
    """
    import base64
    import uuid
    from backend.reel_exporter import export_reel_mp4
    from backend.services.instagram_service import publish_to_instagram
    from backend.services.r2_storage import decode_image_data_url, prepare_branded_card_image, upload_media_bytes
    from backend.services.supabase_service import apply_payment_credit, deduct_credit, get_social_accounts, get_wallet

    user = _resolve_studio_user(request, require_auth_if_configured=True)
    wallet = get_wallet(user["id"])
    is_pro = bool(wallet.get("is_pro_active"))
    clean_type = "REELS" if (req.media_type or "").upper() in ("REEL", "REELS", "VIDEO") else "CARD"
    is_scheduled = bool((req.scheduled_for or "").strip())

    # Validate Meta connection before deducting credit when publishing immediately
    if not is_scheduled:
        accounts = get_social_accounts(user["id"], include_secrets=True)
        ig_acct = next((a for a in accounts if a.get("platform") == "instagram" and a.get("access_token")), None)
        if not ig_acct or not ig_acct.get("ig_user_id"):
            raise HTTPException(
                status_code=400,
                detail="Instagram Business account is not connected yet. Open Account & Social Connections and click 'Connect Instagram & Facebook'.",
            )

    ded = deduct_credit(user["id"], 1, reason="instagram_publish")
    if not ded.get("success"):
        raise HTTPException(status_code=402, detail=ded.get("message") or "Insufficient credits to publish.")
    credit_spent = ded.get("plan") != "pro"
    remaining_credits = int(ded.get("remaining_credits", 0))
    apply_watermark = (not is_pro) and (not credit_spent) and (not req.clean_export)

    media_url = (req.media_url or "").strip()
    try:
        if not media_url:
            if not (req.frame_data_url or "").strip():
                raise ValueError("Provide either media_url or frame_data_url to publish.")
            if clean_type == "REELS":
                if not (req.audio_url or "").strip():
                    raise ValueError("audio_url is required to render and publish an Instagram Reel MP4.")
                frame_to_render = req.frame_data_url
                if apply_watermark:
                    raw_img = decode_image_data_url(req.frame_data_url)
                    branded_png, _, _ = prepare_branded_card_image(raw_img, aspect_ratio="9:16", output_format="PNG", apply_watermark=True)
                    frame_to_render = "data:image/png;base64," + base64.b64encode(branded_png).decode("ascii")
                reel_res = await asyncio.to_thread(
                    export_reel_mp4,
                    frame_data_url=frame_to_render,
                    audio_url=req.audio_url,
                    accent_color=req.accent_color or "#9A3412",
                    include_waveform=True if req.include_waveform is None else bool(req.include_waveform),
                )
                rel_name = Path(reel_res["reel_url"].split("?")[0]).name
                mp4_path = OUTPUT_STATIC_DIR / rel_name
                staged = await asyncio.to_thread(
                    upload_media_bytes,
                    mp4_path.read_bytes(),
                    key=f"reels/{user['id']}/{rel_name}",
                    content_type="video/mp4",
                    public_base_url=str(request.base_url).rstrip("/"),
                )
                media_url = staged["url"]
            else:
                raw_img = decode_image_data_url(req.frame_data_url)
                jpg_bytes, w, h = await asyncio.to_thread(
                    prepare_branded_card_image,
                    raw_img,
                    aspect_ratio=req.aspect_ratio or "4:5",
                    output_format="JPEG",
                    apply_watermark=apply_watermark,
                )
                fname = f"card_{w}x{h}_{uuid.uuid4().hex[:10]}.jpg"
                staged = await asyncio.to_thread(
                    upload_media_bytes,
                    jpg_bytes,
                    key=f"cards/{user['id']}/{fname}",
                    content_type="image/jpeg",
                    public_base_url=str(request.base_url).rstrip("/"),
                )
                media_url = staged["url"]

        pub_res = await publish_to_instagram(
            user_id=user["id"],
            media_type=clean_type,
            media_url=media_url,
            caption=req.caption,
            hashtags=req.hashtags or "",
            script_text=req.script_text or "",
            title=req.title or "",
            scheduled_for=req.scheduled_for or None,
        )
        pub_res["remaining_credits"] = remaining_credits
        pub_res["media_url"] = media_url
        pub_res["watermarked"] = apply_watermark
        return pub_res
    except Exception as exc:
        # Refund 1 credit safely if publishing failed before posting
        if credit_spent:
            try:
                apply_payment_credit(
                    user_id=user["id"],
                    gateway="system",
                    gateway_payment_id=f"refund_{uuid.uuid4().hex[:12]}",
                    amount_paid=0,
                    currency="INR",
                    credits_added=1,
                    plan_granted=None,
                    metadata={"refund_reason": str(exc)[:180]},
                )
            except Exception:
                pass
        if isinstance(exc, ValueError):
            raise HTTPException(status_code=400, detail=str(exc))
        raise HTTPException(status_code=500, detail=f"Instagram publish failed: {str(exc)}")


@app.get("/api/posts")
async def api_list_posts(request: Request):
    from backend.services.supabase_service import list_posts

    user = _resolve_studio_user(request, require_auth_if_configured=True)
    return {"success": True, "posts": list_posts(user["id"], limit=25)}


@app.get("/api/content/starter-scripts")
async def api_starter_scripts():
    from backend.services.poetry_studio import list_starter_scripts

    scripts = list_starter_scripts()
    return {"success": True, "count": len(scripts), "scripts": scripts}


@app.post("/api/content/generate-caption")
async def api_content_generate_caption(req: ContentCaptionRequest):
    from backend.services.poetry_studio import generate_mehfil_caption_pack

    try:
        return generate_mehfil_caption_pack(
            script_text=req.script,
            emotion=req.emotion or "neutral",
            voice_name=req.voice_name or "",
            poet_handle=req.poet_handle or "",
            preset=req.preset or "late_night",
            script_mode=req.script_mode,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Caption generation failed: {str(e)}")


@app.post("/api/ime/predict")
async def api_ime_predict(req: IMEPredictRequest):
    """3-Tier sub-30ms poetic word prediction (Memory -> Talaffuz Lexicon -> Phonetic Fallback + Izafat)."""
    from backend.ime_predictor import predict_words
    return predict_words(
        token=req.token or "",
        context_before=req.context_before or "",
        script=req.script or "hi",
        limit=req.limit or 5,
    )


@app.get("/api/ime/predict")
async def api_ime_predict_get(
    token: str = Query(""),
    context_before: str = Query(""),
    script: str = Query("hi"),
    limit: int = Query(5),
):
    """GET variant of 3-Tier poetic IME predictor."""
    from backend.ime_predictor import predict_words
    return predict_words(
        token=token,
        context_before=context_before,
        script=script,
        limit=limit,
    )


@app.get("/api/ime/lexicon-bundle")
async def api_ime_lexicon_bundle():
    """Returns compact Tier-1 + Tier-2 trie bundle for instant 0ms client-side keystroke suggestions."""
    from backend.ime_predictor import get_ime_lexicon_bundle
    return get_ime_lexicon_bundle()


@app.post("/api/script/convert")
async def api_script_convert(req: ScriptConvertRequest):
    """
    Bidirectional Hindustani Script Studio endpoint (Keep Original / Hindi / Urdu / Hinglish).
    Guarantees NFC normalization, line/stanza preservation, Pronunciation Memory sync,
    schema-validated JSON output with retries, and recommended TTS voice pairing.
    """
    from backend.services.script_converter import convert_script

    raw_text = req.text if req.text is not None else (req.script or "")
    target = req.target_script or req.target_mode or "keep_original"
    try:
        return convert_script(
            raw_text,
            target_mode=target,
            apply_memory_check=True if req.apply_memory_check is None else bool(req.apply_memory_check),
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Script conversion failed: {str(e)}")


@app.get("/api/download/{filename}")
async def download_file(filename: str, name: Optional[str] = Query(None, description="Optional clean download filename")):
    """Provides a one-click download with proper attachment headers for MP3/MP4/PNG Reels & Audio."""
    safe_filename = Path(filename).name
    output_cand = OUTPUT_STATIC_DIR / safe_filename
    file_path = output_cand if output_cand.exists() else (EXPORTS_DIR / safe_filename)
    if not file_path.exists():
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

if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=int(os.environ.get("PORT", "8000")), reload=False)
