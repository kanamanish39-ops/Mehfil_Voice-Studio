import asyncio
import json
import os
import re
import subprocess
import time
from email.parser import BytesParser
from email.policy import default as email_default_policy
from pathlib import Path
from typing import Any, Dict, List, Optional
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request, Query
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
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

    # Initialize Indian-only voice registry from local/bundled cache without blocking startup on Edge-TTS
    try:
        catalog = await get_all_voices(force_refresh=False, allow_stale=True)
        print(f"🎙️ Native Indian Voice Registry: {catalog.get('total_count', len(catalog.get('voices', [])))} voices ready.")
    except Exception as e:
        print(f"⚠️ Voice registry startup note: {e}")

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

app.add_middleware(GZipMiddleware, minimum_size=512)

_PUBLIC_CDN_READ_PATHS = frozenset({
    "/api/health",
    "/healthz",
    "/api/voices",
    "/api/soundscapes",
    "/api/soundscapes/preview",
    "/api/content/starter-scripts",
    "/api/growth/metadata",
    "/api/ime/lexicon-bundle",
    "/privacy",
    "/privacy-policy",
    "/terms",
    "/terms-of-service",
})

_CSRF_EXEMPT_PATHS = frozenset({
    "/api/auth/instagram/deauthorize",
    "/api/auth/instagram/data-deletion",
})

_MEHFIL_CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://cdn.tailwindcss.com; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com data:; "
    "img-src 'self' data: blob: https:; "
    "media-src 'self' data: blob: https:; "
    "connect-src 'self' blob: https://media.mehfilvoicestudio.com https://*.r2.cloudflarestorage.com https://cdn.tailwindcss.com; "
    "form-action 'self' https://www.instagram.com https://www.facebook.com https://accounts.google.com; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "object-src 'none'"
)


def _check_asgi_same_origin(scope: Dict[str, Any]) -> Optional[str]:
    """
    Zero-body-read pure ASGI Origin/Referer/Sec-Fetch-Site CSRF guard for mutating API routes.
    """
    from urllib.parse import urlparse as _urlparse
    from starlette.datastructures import Headers
    from backend.services.auth_guard import (
        _allowed_origins,
        _normalize_origin,
        is_production_auth_enforced,
    )

    method = (scope.get("method") or "GET").upper()
    path = scope.get("path") or ""
    if method not in ("POST", "PUT", "PATCH", "DELETE"):
        return None
    if not path.startswith("/api/") or path in _CSRF_EXEMPT_PATHS:
        return None

    hdrs = Headers(scope=scope)
    sec_fetch = (hdrs.get("sec-fetch-site") or "").strip().lower()
    if sec_fetch == "cross-site":
        return "Forbidden: cross-site request blocked."

    allowed = _allowed_origins()
    req_host = (hdrs.get("host") or "").strip().lower()
    proto = (hdrs.get("x-forwarded-proto") or scope.get("scheme") or "http").lower()
    is_https = ("https" in proto) or ("mehfilvoicestudio.com" in req_host) or req_host.endswith((".vercel.app", ".railway.app"))
    if req_host:
        req_scheme = "https" if is_https else (scope.get("scheme") or "http").lower()
        if req_host.startswith(("localhost", "127.0.0.1")) or req_host.endswith(("mehfilvoicestudio.com", ".vercel.app", ".railway.app")):
            allowed.add(f"{req_scheme}://{req_host}")

    origin_hdr = hdrs.get("origin")
    if origin_hdr is not None:
        norm = _normalize_origin(origin_hdr)
        if not norm or norm not in allowed:
            return "Forbidden: origin mismatch."
        return None

    referer_hdr = hdrs.get("referer")
    if referer_hdr is not None:
        norm = _normalize_origin(referer_hdr)
        if not norm or norm not in allowed:
            return "Forbidden: referer mismatch."
        return None

    ua = (hdrs.get("user-agent") or "").lower()
    srv = scope.get("server") or ("", 80)
    srv_host = str(srv[0] if isinstance(srv, (list, tuple)) and srv else "").lower()
    is_testclient = ("testclient" in ua) and (srv_host in ("testserver", "localhost", "127.0.0.1", "")) and (not req_host or req_host == "testserver")
    if is_testclient:
        return None

    if is_production_auth_enforced():
        if sec_fetch in ("same-origin", "same-site", "none"):
            return None
        return "Forbidden: missing origin header."
    return None


# Fail-closed caching & security headers rules: never cache auth/session/mutation/dynamic routes;
# edge-cache only strictly public read-only catalogs and immutable versioned static bundles.
# Uses pure ASGI middleware to prevent task-group/disconnect crashes and preserve streaming/FileResponse.
class CacheAndSecurityHeadersMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        from starlette.datastructures import MutableHeaders

        csrf_err = _check_asgi_same_origin(scope)
        if csrf_err:
            err_body = json.dumps({"error": "Forbidden", "detail": csrf_err}).encode("utf-8")
            await send({
                "type": "http.response.start",
                "status": 403,
                "headers": [
                    (b"content-type", b"application/json; charset=utf-8"),
                    (b"content-length", str(len(err_body)).encode("ascii")),
                    (b"cache-control", b"no-store, no-cache, must-revalidate, private"),
                    (b"pragma", b"no-cache"),
                    (b"expires", b"0"),
                    (b"vary", b"Cookie"),
                    (b"strict-transport-security", b"max-age=63072000; includeSubDomains; preload"),
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"strict-origin-when-cross-origin"),
                    (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), payment=()"),
                ],
            })
            await send({"type": "http.response.body", "body": err_body})
            return

        method = (scope.get("method") or "GET").upper()
        path = scope.get("path") or ""
        query_bytes = scope.get("query_string") or b""

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                status_code = int(message.get("status", 200))
                is_cacheable_method = method in ("GET", "HEAD")
                has_set_cookie = "set-cookie" in headers

                if (
                    not is_cacheable_method
                    or status_code >= 300
                    or has_set_cookie
                    or path == "/"
                    or path == "/login"
                    or path == "/static/index.html"
                    or path == "/sw.js"
                    or path.startswith("/static/output/")
                    or path.startswith("/exports/")
                    or path.startswith("/api/auth/")
                    or path.startswith("/api/instagram/")
                    or path.startswith("/api/youtube/")
                    or path.startswith("/api/whatsapp/")
                    or path.startswith("/api/facebook/")
                    or path.startswith("/api/compilations/")
                    or path.startswith("/api/scripts")
                    or path.startswith("/api/r2/")
                ):
                    headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
                    headers["Pragma"] = "no-cache"
                    headers["Expires"] = "0"
                    headers["Vary"] = "Cookie"
                elif path == "/manifest.webmanifest" or path == "/apple-touch-icon.png" or path.startswith("/icons/"):
                    headers["Cache-Control"] = "public, max-age=86400, s-maxage=86400, stale-while-revalidate=604800"
                elif path.startswith("/static/"):
                    qs_parts = query_bytes.split(b"&") if query_bytes else []
                    has_v = any(p == b"v" or p.startswith(b"v=") for p in qs_parts)
                    if has_v:
                        headers["Cache-Control"] = "public, max-age=31536000, s-maxage=31536000, immutable"
                    else:
                        headers["Cache-Control"] = "public, max-age=3600, s-maxage=86400, stale-while-revalidate=86400"
                elif path in _PUBLIC_CDN_READ_PATHS and status_code == 200:
                    headers["Cache-Control"] = "public, s-maxage=3600, stale-while-revalidate=86400"
                else:
                    headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
                    headers["Pragma"] = "no-cache"
                    headers["Expires"] = "0"
                    headers["Vary"] = "Cookie"

                headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains; preload"
                headers["X-Content-Type-Options"] = "nosniff"
                headers["X-Frame-Options"] = "DENY"
                headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
                headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
                headers.setdefault("Content-Security-Policy", _MEHFIL_CSP_POLICY)
            await send(message)

        await self.app(scope, receive, send_wrapper)


app.add_middleware(CacheAndSecurityHeadersMiddleware)

# Mount static files and exports (mount /static/output first so serverless /tmp media resolves cleanly)
app.mount("/static/output", StaticFiles(directory=str(OUTPUT_STATIC_DIR)), name="static_output")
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
    mehfil_emphasis: Optional[bool] = False
    speed: Optional[float] = 0.91
    pitch: Optional[int] = 4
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
    performance_mode: Optional[str] = "auto"
    layer_pitch_speed_enabled: Optional[bool] = None
    layer_ambient_enabled: Optional[bool] = None
    accepted_spelling_fixes: Optional[Dict[str, str]] = None
    rejected_spelling_words: Optional[List[str]] = None
    apply_medium_spelling_ids: Optional[List[str]] = None


class ApplyLayersRequest(BaseModel):
    dry_filename: str
    dry_r2_url: Optional[str] = None
    voice: Optional[str] = "pandit_madhur"
    emotion: Optional[str] = "neutral"
    layer_pitch_speed_enabled: bool = False
    speed: Optional[float] = 1.0
    pitch: Optional[int] = 0
    layer_ambient_enabled: bool = False
    soundscape_id: Optional[str] = "none"
    soundscape_volume: Optional[float] = 45.0
    auto_duck: Optional[bool] = True
    is_sample: Optional[bool] = False


class AnalyzePoeticFlowRequest(BaseModel):
    script: str
    voice: Optional[str] = "pandit_madhur"
    emotion: Optional[str] = "neutral"
    emotion_intensity: Optional[str] = "balanced"
    performance_mode: Optional[str] = "auto"
    flow_director_enabled: Optional[bool] = True
    accepted_spelling_fixes: Optional[Dict[str, str]] = None
    rejected_spelling_words: Optional[List[str]] = None
    apply_medium_spelling_ids: Optional[List[str]] = None


class AgentFeedbackRequest(BaseModel):
    voice_id: str
    feedback: str
    performance_mode: Optional[str] = "poetry"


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
    rate: Optional[float] = 1.0
    pitch: Optional[int] = 0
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
    seamless_loop: Optional[bool] = False
    aspect_ratio: Optional[str] = "9:16"
    upload_to_r2: Optional[bool] = False
    show_brand_badge: Optional[bool] = True
    clean_export: Optional[bool] = False


class StageCardRequest(BaseModel):
    frame_data_url: str
    aspect_ratio: Optional[str] = "9:16"
    output_format: Optional[str] = "JPEG"
    upload_to_r2: Optional[bool] = True
    show_brand_badge: Optional[bool] = True
    clean_export: Optional[bool] = False


class InstagramPublishRequest(BaseModel):
    media_type: str = "REELS"
    media_url: Optional[str] = ""
    cover_url: Optional[str] = ""
    coverUrl: Optional[str] = ""
    carousel_urls: Optional[List[str]] = None
    carousel_frames: Optional[List[str]] = None
    frame_data_url: Optional[str] = ""
    audio_url: Optional[str] = ""
    aspect_ratio: Optional[str] = "9:16"
    include_waveform: Optional[bool] = True
    seamless_loop: Optional[bool] = False
    accent_color: Optional[str] = "#9A3412"
    caption: str = ""
    hashtags: Optional[str] = ""
    script_text: Optional[str] = ""
    title: Optional[str] = ""
    bucket: Optional[str] = ""
    follower_handle: Optional[str] = ""
    challenge_word: Optional[str] = ""
    scheduled_for: Optional[str] = ""
    show_brand_badge: Optional[bool] = True
    clean_export: Optional[bool] = False


class YouTubePublishRequest(BaseModel):
    videoUrl: Optional[str] = ""
    video_url: Optional[str] = ""
    title: Optional[str] = ""
    description: Optional[str] = ""
    tags: Optional[List[str]] = None
    privacyStatus: Optional[str] = "public"
    privacy_status: Optional[str] = ""
    script_text: Optional[str] = ""
    format: Optional[str] = "shorts"
    video_format: Optional[str] = ""
    chapters: Optional[List[Dict[str, Any]]] = None
    bucket: Optional[str] = ""
    follower_handle: Optional[str] = ""
    challenge_word: Optional[str] = ""


class WhatsAppPublishRequest(BaseModel):
    videoUrl: Optional[str] = ""
    video_url: Optional[str] = ""
    imageUrl: Optional[str] = ""
    image_url: Optional[str] = ""
    broadcast_format: Optional[str] = "video_only"
    broadcastFormat: Optional[str] = ""
    statusText: Optional[str] = ""
    status_text: Optional[str] = ""
    caption: Optional[str] = ""
    channelJid: Optional[str] = ""
    channel_jid: Optional[str] = ""
    script_text: Optional[str] = ""
    title: Optional[str] = ""
    bucket: Optional[str] = ""
    follower_handle: Optional[str] = ""
    challenge_word: Optional[str] = ""


class FacebookPublishRequest(BaseModel):
    media_type: str = "PHOTO"
    media_url: Optional[str] = ""
    mediaUrl: Optional[str] = ""
    caption: Optional[str] = ""
    title: Optional[str] = ""
    script_text: Optional[str] = ""
    bucket: Optional[str] = ""
    follower_handle: Optional[str] = ""
    challenge_word: Optional[str] = ""


class SavedScriptRequest(BaseModel):
    id: Optional[str] = None
    title: Optional[str] = ""
    script_text: str
    bucket: Optional[str] = "raat_ke_alfaaz"
    follower_handle: Optional[str] = ""
    challenge_word: Optional[str] = ""
    audio_url: Optional[str] = ""
    voice_id: Optional[str] = ""
    emotion: Optional[str] = ""
    soundscape_id: Optional[str] = ""
    duration_sec: Optional[float] = 0.0


class CompilationTrackInput(BaseModel):
    id: Optional[str] = None
    title: Optional[str] = ""
    script_text: str = ""
    audio_url: str = ""
    bucket: Optional[str] = ""


class CompilationExportRequest(BaseModel):
    title: Optional[str] = "Mehfil Midnight Shayari Compilation"
    tracks: List[CompilationTrackInput]
    bg_preset: Optional[str] = "rain_parchment"
    custom_bg_data_url: Optional[str] = ""
    soundscape_id: Optional[str] = "none"
    bgm_volume: Optional[float] = 0.16
    pause_ms: Optional[int] = 2800
    upload_to_r2: Optional[bool] = True


class ContentCaptionRequest(BaseModel):
    script: str
    emotion: Optional[str] = "neutral"
    voice_name: Optional[str] = ""
    poet_handle: Optional[str] = ""
    preset: Optional[str] = "late_night"
    script_mode: Optional[str] = None
    bucket: Optional[str] = "raat_ke_alfaaz"
    follower_handle: Optional[str] = ""
    challenge_word: Optional[str] = ""
    growth_cta: Optional[str] = ""
    include_whatsapp_funnel: Optional[bool] = False
    title: Optional[str] = ""
    video_format: Optional[str] = "shorts"
    chapters: Optional[List[Dict[str, Any]]] = None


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


class SpellcheckWordRequest(BaseModel):
    word: str = Field(..., min_length=1, max_length=64)
    script: str = Field("hi", max_length=12)

@app.api_route("/api/health", methods=["GET", "HEAD"])
@app.api_route("/healthz", methods=["GET", "HEAD"])
async def healthcheck():
    """Lightweight health check for Railway/Docker/Vercel probes."""
    return {"status": "ok", "service": "mehfil-voice-studio"}


@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
async def serve_index():
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        return HTMLResponse("<h1>Mehfil Voice Studio: static/index.html not found</h1>", status_code=404)
    return FileResponse(str(index_file))


@app.api_route("/manifest.webmanifest", methods=["GET", "HEAD"])
async def serve_webmanifest():
    mf = STATIC_DIR / "manifest.webmanifest"
    if not mf.is_file():
        raise HTTPException(status_code=404, detail="manifest.webmanifest not found")
    return FileResponse(str(mf), media_type="application/manifest+json")


@app.api_route("/sw.js", methods=["GET", "HEAD"])
async def serve_service_worker():
    sw = STATIC_DIR / "sw.js"
    if not sw.is_file():
        raise HTTPException(status_code=404, detail="sw.js not found")
    return FileResponse(
        str(sw),
        media_type="application/javascript",
        headers={"Service-Worker-Allowed": "/"},
    )


@app.api_route("/apple-touch-icon.png", methods=["GET", "HEAD"])
async def serve_root_apple_touch_icon():
    icon_file = STATIC_DIR / "icons" / "apple-touch-icon.png"
    if not icon_file.is_file():
        raise HTTPException(status_code=404, detail="apple-touch-icon.png not found")
    return FileResponse(str(icon_file), media_type="image/png")


@app.api_route("/icons/{icon_name}", methods=["GET", "HEAD"])
async def serve_pwa_icon(icon_name: str):
    safe_name = Path(icon_name).name
    if safe_name not in ("icon-192.png", "icon-512.png", "icon-maskable-512.png", "apple-touch-icon.png"):
        raise HTTPException(status_code=404, detail="Icon not found")
    icon_file = STATIC_DIR / "icons" / safe_name
    if not icon_file.is_file():
        raise HTTPException(status_code=404, detail="Icon file missing")
    return FileResponse(str(icon_file), media_type="image/png")

@app.get("/api/config")
async def get_config():
    """Returns available voice options, emotion presets, soundscapes, and Free Instagram Creator studio config."""
    from backend.services.instagram_service import get_instagram_public_config
    from backend.services.r2_storage import is_r2_configured
    from backend.services.rate_limit import DAILY_RENDER_LIMIT, DAILY_TTS_LIMIT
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
            "free_forever": True,
            "supabase": get_supabase_public_config(),
            "r2_configured": is_r2_configured(),
            "instagram": get_instagram_public_config(),
            "fair_use_limits": {
                "tts_daily_limit": DAILY_TTS_LIMIT,
                "render_daily_limit": DAILY_RENDER_LIMIT,
                "window_hours": 24,
            },
        },
    }

@app.api_route("/api/soundscapes", methods=["GET", "HEAD"])
async def api_get_soundscapes():
    """Returns the full 6-track Soundscape Library + custom tracks."""
    return {
        "success": True,
        "soundscapes": get_available_soundscapes()
    }

def _get_or_build_bgm_preview_clip(bgm_path: Path) -> Path:
    """
    Returns a lightweight (<= ~250 KB, 15s) preview snippet for large BGM tracks
    so /api/soundscapes/preview never approaches Vercel's 4.5 MB payload limit.
    """
    try:
        st = bgm_path.stat()
    except OSError:
        return bgm_path
    if st.st_size <= 950_000 or not FFMPEG_PATH:
        return bgm_path

    preview_dir = EXPORTS_DIR / "_bgm_previews"
    preview_dir.mkdir(parents=True, exist_ok=True)
    safe_stem = re.sub(r"[^a-zA-Z0-9._-]+", "_", bgm_path.stem).strip("._-") or "bgm"
    clip_path = preview_dir / f"{safe_stem}_{int(st.st_mtime)}_{st.st_size}.mp3"
    if clip_path.is_file() and clip_path.stat().st_size > 4096:
        return clip_path

    tmp_clip = preview_dir / f".tmp_{safe_stem}_{int(time.time() * 1000)}.mp3"
    cmd = [
        FFMPEG_PATH,
        "-y",
        "-i", str(bgm_path),
        "-t", "15",
        "-af", "afade=t=in:st=0:d=0.4,afade=t=out:st=13.5:d=1.5",
        "-vn",
        "-codec:a", "libmp3lame",
        "-b:a", "128k",
        "-ar", "44100",
        "-ac", "2",
        str(tmp_clip),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        if proc.returncode == 0 and tmp_clip.is_file() and tmp_clip.stat().st_size > 4096:
            tmp_clip.replace(clip_path)
            return clip_path
    except Exception:
        pass
    tmp_clip.unlink(missing_ok=True)
    return bgm_path


@app.api_route("/api/soundscapes/preview", methods=["GET", "HEAD"])
async def api_preview_soundscape(
    soundscape_id: str = Query("khamoshi", description="Soundscape ID to test")
):
    """Returns lightweight preview snippet of the chosen soundscape for the Test BGM button."""
    resolved_id = resolve_soundscape_id(soundscape_id)
    soundscapes = get_available_soundscapes()
    chosen = None
    for s in soundscapes:
        if (s["id"] == resolved_id or s["id"] == soundscape_id) and s.get("filename"):
            chosen = s
            break

    if not chosen:
        chosen = next((s for s in soundscapes if s.get("filename")), None)

    bgm_filename = chosen.get("filename") if chosen else "khamoshi.mp3"
    bgm_path = BGM_DIR / bgm_filename
    if not bgm_path.is_file():
        ensure_default_soundscapes()

    if not bgm_path.is_file():
        raise HTTPException(status_code=404, detail="Soundscape file not found.")

    preview_path = await asyncio.to_thread(_get_or_build_bgm_preview_clip, bgm_path)
    return FileResponse(
        path=str(preview_path),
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


@app.api_route("/api/voices", methods=["GET", "HEAD"])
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
        "timbre_label": kavya_meta.get("timbre_label", "Soprano — High & Clear"),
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
async def api_refresh_voices(request: Request):
    """Owner-only: forces an immediate Edge-TTS Indian voice discovery and persona refresh."""
    from backend.services.auth_guard import require_owner
    from backend.services.security_logger import redact_sensitive_text

    require_owner(request)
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
        raise HTTPException(status_code=500, detail=f"Failed to refresh voice registry: {redact_sensitive_text(e)}")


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
    Owner-only: uploads a reference audio sample (.mp3/.wav/.flac/.ogg/.m4a/.aac <= 25 MB),
    conditions it to canonical 24kHz mono PCM via voice_cloner (Gentle Master),
    registers it in manifest + voice registry, and returns the updated catalog.
    """
    from backend.services.auth_guard import require_owner
    from backend.services.security_logger import redact_sensitive_text
    from backend.voice_cloner import VOICES_DIR, AUDIO_EXTENSIONS, scan_and_condition_voices, load_manifest, save_manifest

    require_owner(request)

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

def _enforce_kavya_voice_access(
    request: Optional[Request],
    voice_id_or_meta: Any,
    *,
    raw_voice_id: str = "",
    creator: Optional[Dict[str, Any]] = None,
    is_owner: bool = False,
) -> None:
    """Rejects Kavya synthesis/preview requests unless caller holds owner IG session (or verified local loopback)."""
    from backend.kavya_profile import is_owner_locked_kavya_voice
    from backend.services.auth_guard import NO_STORE_HEADERS, require_kavya_access
    from backend.voice_registry import resolve_voice_info

    matched = is_owner_locked_kavya_voice(voice_id_or_meta) or (
        bool(raw_voice_id) and is_owner_locked_kavya_voice(raw_voice_id)
    )
    if not matched:
        candidate = raw_voice_id or (
            str(voice_id_or_meta.get("id") or "")
            if isinstance(voice_id_or_meta, dict)
            else str(voice_id_or_meta or "")
        )
        if candidate.strip():
            try:
                resolved = resolve_voice_info(candidate)
                matched = is_owner_locked_kavya_voice(resolved)
            except Exception:
                matched = False

    if not matched:
        return
    if request is not None:
        require_kavya_access(request, creator=creator)
    elif not is_owner:
        raise HTTPException(
            status_code=403,
            detail="Kavya is locked and available exclusively to the owner's Instagram account.",
            headers=NO_STORE_HEADERS,
        )


@app.get("/api/voices/preview")
async def api_preview_voice(
    request: Request,
    voice_id: str = Query("pandit_madhur", description="Voice ID to preview"),
    emotion: Optional[str] = Query("neutral", description="Emotion to audition"),
    emotion_intensity: Optional[str] = Query("balanced", description="Emotion intensity"),
    sample_sher: Optional[bool] = Query(False, description="When true, recites canonical comparison sher dry"),
    reciter_style: Optional[str] = Query("taht_ul_lafz", description="Kavya Taht-ul-Lafz recitation preset"),
    mehfil_emphasis: Optional[bool] = Query(False, description="Optional Mehfil Emphasis repeat toggle"),
):
    """
    Returns a cached signature audition sample (or canonical comparison sher when sample_sher=true).
    Refuses silent fallback to Madhur if a clone worker is Offline.
    """
    from backend.poetry_voice_trainer import VoiceWorkerOfflineError
    _enforce_kavya_voice_access(request, voice_id, raw_voice_id=voice_id)
    try:
        preview_path = await generate_voice_preview(
            voice_id,
            emotion=emotion or "neutral",
            emotion_intensity=emotion_intensity or "balanced",
            sample_sher=bool(sample_sher),
            reciter_style=reciter_style or "taht_ul_lafz",
            mehfil_emphasis=bool(mehfil_emphasis),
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
    request: Request,
    voice_id: str = Query(..., description="Persona or voice ID to audition on canonical dry sher"),
    force_refresh: bool = Query(False),
    reciter_style: str = Query("taht_ul_lafz"),
    mehfil_emphasis: bool = Query(False),
):
    """Dry-vocal side-by-side sample sher audition for Voice Character Cards."""
    from backend.poetry_voice_trainer import VoiceWorkerOfflineError
    from backend.voice_registry import generate_canonical_sher_audition
    _enforce_kavya_voice_access(request, voice_id, raw_voice_id=voice_id)
    try:
        preview_path = await generate_canonical_sher_audition(
            voice_id,
            force_refresh=force_refresh,
            reciter_style=reciter_style,
            mehfil_emphasis=mehfil_emphasis,
        )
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
    request: Request,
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
    _enforce_kavya_voice_access(request, target_voice, raw_voice_id=target_voice)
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

async def _execute_recitation(
    req: SynthesizeRequest,
    is_sample: bool = False,
    *,
    owner_user_id: Optional[str] = None,
    is_owner: bool = False,
    request: Optional[Request] = None,
    creator: Optional[Dict[str, Any]] = None,
) -> dict:
    """Shared synthesis handler for both Full-Poem Sample Preview and downloadable Master MP3 generation."""
    from backend.services.security_logger import redact_sensitive_text

    raw_script = (req.script or "").strip()
    if not raw_script:
        detail = "Please paste your shayari first to preview a sample." if is_sample else "Script text cannot be empty."
        raise HTTPException(status_code=400, detail=detail)

    lines = [l.strip() for l in raw_script.splitlines() if l.strip()]
    if is_sample and not lines:
        raise HTTPException(status_code=400, detail="Please paste your shayari first to preview a sample.")
    couplet_lines = lines if is_sample else None
    from backend.kavya_profile import KAVYA_PROFILE, is_kavya_mehfil_voice
    from backend.poetry_voice_trainer import VoiceWorkerOfflineError, is_kavya_persona, parse_poetic_meter_units
    from backend.processor import prepare_kavya_mehfil_recitation
    from backend.voice_registry import resolve_voice_info

    try:
        resolved_voice_meta = resolve_voice_info(req.voice or "")
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    if resolved_voice_meta.get("engine") == "azure_speech" and not is_owner:
        raise HTTPException(status_code=403, detail="Forbidden")
    _enforce_kavya_voice_access(
        request,
        resolved_voice_meta,
        raw_voice_id=req.voice or "",
        creator=creator,
        is_owner=is_owner,
    )

    fields_set = getattr(req, "model_fields_set", set()) or set()
    is_kavya_mehfil = is_kavya_mehfil_voice(resolved_voice_meta)
    effective_script = raw_script
    eff_reciter_style = req.reciter_style
    eff_mehfil_emphasis = bool(req.mehfil_emphasis)
    kavya_director_meta: Optional[Dict[str, Any]] = None

    if is_kavya_mehfil:
        req_speed_val = req.speed if ("speed" in fields_set and req.speed is not None) else None
        req_pitch_val = req.pitch if ("pitch" in fields_set and req.pitch is not None) else None
        k_speed_override = (
            1.0 + (float(req_speed_val) - 0.95)
            if (req_speed_val is not None and abs(float(req_speed_val) - 0.95) > 0.005)
            else None
        )
        k_pitch_override = (
            int(req_pitch_val) - KAVYA_PROFILE.base_pitch
            if (req_pitch_val is not None and int(req_pitch_val) != KAVYA_PROFILE.base_pitch)
            else None
        )
        kavya_plan = prepare_kavya_mehfil_recitation(
            raw_script,
            speed_override=k_speed_override,
            pitch_override=k_pitch_override,
        )
        units = kavya_plan["units"]
        effective_script = kavya_plan["spoken_script"] or raw_script
        healer_res = {"applied": False, "suggestions": [], "corrections": []}
        pre_mem_applied = []
        tutor_report = {
            "target_script": "hindi",
            "engine_voice": kavya_plan["actor"],
            "kavya_locked": False,
            "kavya_mehfil_poetess": True,
            "final_text": effective_script,
            "vocalized_urdu_text": "",
            "pause_sculpted_text": effective_script,
            "corrections": [],
            "memory_applied": [],
            "unknown_urdu_words": [],
        }
        flow_enabled = False
        flow_plan = {
            "poem_structure": "kavya_mehfil_couplets",
            "couplet_count": kavya_plan["stanza_count"],
            "phrase_count": kavya_plan["phrase_count"],
            "actor": kavya_plan["actor"],
            "talaffuz_fixes": kavya_plan["talaffuz_fixes"],
        }
        if not units or not any(u["type"] == "phrase" for u in units):
            raise HTTPException(status_code=400, detail="No readable poetic lines found in script.")
        eff_soundscape = req.soundscape_id or "khamoshi"
        eff_bgm_vol = req.soundscape_volume if req.soundscape_volume is not None else 45.0
        eff_speed_param = float(req_speed_val) if req_speed_val is not None else 0.95
        eff_pitch_param = int(req_pitch_val) if req_pitch_val is not None else KAVYA_PROFILE.base_pitch
    else:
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

        from backend.agent_style_learner import detect_performance_genre, get_agent_style_profile

        flow_enabled = True if req.flow_director_enabled is None else bool(req.flow_director_enabled)
        is_kavya = is_kavya_persona(resolved_voice_meta)
        _res_vid_low = str(resolved_voice_meta.get("id") or "").strip().lower()
        is_kavya_sig_voice = _res_vid_low == "veena-kavya" or _res_vid_low.startswith(("kavya_clone", "kavya-clone"))
        flow_input_script = effective_script if _pre_meta.get("hinglish_mapped") else (healer_res["healed_script"] or effective_script)

        req_perf_mode = str(req.performance_mode or "auto").strip().lower()
        genre_info = detect_performance_genre(flow_input_script, requested_mode=req_perf_mode)
        resolved_perf_mode = genre_info["mode"]
        agent_style_profile = get_agent_style_profile(
            str(resolved_voice_meta.get("id") or req.voice or "pandit_madhur"),
            mode=resolved_perf_mode,
        )

        eff_soundscape = req.soundscape_id or "khamoshi"
        eff_bgm_vol = req.soundscape_volume if req.soundscape_volume is not None else 45.0
        if is_kavya_sig_voice and resolved_perf_mode != "storytelling":
            from backend.kavya_director_prompt import get_kavya_recitation_style_preset, resolve_kavya_recitation_style
            from backend.kavya_recitation_director import plan_kavya_recitation
            eff_reciter_style = resolve_kavya_recitation_style(req.reciter_style)
            k_style_preset = get_kavya_recitation_style_preset(eff_reciter_style)
            eff_speed_param = float(req.speed) if ("speed" in fields_set and req.speed is not None) else float(k_style_preset["base_speed"])
            eff_pitch_param = int(req.pitch) if ("pitch" in fields_set and req.pitch is not None) else int(k_style_preset["base_pitch_hz"])
            k_dir_plan = plan_kavya_recitation(
                flow_input_script,
                style_key=eff_reciter_style,
                emotion_key=req.emotion or "neutral",
                emotion_intensity=req.emotion_intensity or "balanced",
                manual_speed=eff_speed_param,
                manual_pitch=eff_pitch_param,
                mehfil_emphasis=eff_mehfil_emphasis,
                apply_memory=True,
                increment_memory_usage=False,
            )
            units = k_dir_plan["units"]
            effective_script = k_dir_plan["normalized_script"] or effective_script
            flow_plan = {
                "poem_structure": k_dir_plan["poem_form"],
                "performance_mode": "poetry",
                "genre_info": genre_info,
                "line_count": k_dir_plan["line_count"],
                "stanza_count": k_dir_plan["stanza_count"],
                "lines": k_dir_plan["lines"],
            }
            kavya_director_meta = {
                "recitation_style": eff_reciter_style,
                "style_label": k_dir_plan["style_label"],
                "style_subtitle": k_dir_plan["style_subtitle"],
                "mehfil_emphasis": bool(k_dir_plan["mehfil_emphasis"]),
                "poem_form": k_dir_plan["poem_form"],
                "radif": k_dir_plan["radif"],
                "qafiya_words": k_dir_plan["qafiya_words"],
                "pauses_ms": k_dir_plan["pauses_ms"],
                "ssml_preview": (k_dir_plan["ssml"] or "")[:1200],
            }
        else:
            flow_plan = plan_poetic_flow(
                flow_input_script,
                emotion_key=req.emotion or "neutral",
                emotion_intensity=req.emotion_intensity or "balanced",
                is_kavya=is_kavya,
                performance_mode=resolved_perf_mode,
                agent_style_profile=agent_style_profile,
            )
            if flow_enabled or resolved_perf_mode == "storytelling":
                units = build_flow_recitation_units(flow_plan)
            else:
                units = parse_poetic_meter_units(
                    effective_script,
                    resolved_voice_meta,
                    emotion_key=req.emotion or "neutral",
                    intensity_key=req.emotion_intensity or "balanced",
                )
            if is_kavya_sig_voice:
                eff_speed_param = float(req.speed) if ("speed" in fields_set and req.speed is not None) else 0.91
                eff_pitch_param = int(req.pitch) if ("pitch" in fields_set and req.pitch is not None) else 4
            else:
                eff_speed_param = float(req.speed) if ("speed" in fields_set and req.speed is not None) else 1.0
                eff_pitch_param = int(req.pitch) if ("pitch" in fields_set and req.pitch is not None) else 0
        if not units or not any(u["type"] == "phrase" for u in units):
            raise HTTPException(status_code=400, detail="No readable poetic lines found in script.")

    spelling_sig = json.dumps({
        "acc": sorted((req.accepted_spelling_fixes or {}).items()),
        "rej": sorted(str(x) for x in (req.rejected_spelling_words or [])),
        "med": sorted(str(x) for x in (req.apply_medium_spelling_ids or [])),
        "healed": healer_res.get("healed_script", effective_script),
    }, ensure_ascii=False, sort_keys=True)

    mode_label = "SAMPLE" if is_sample else "SYNTHESIS"
    print(f"🎙️ [{mode_label}]: Voice={req.voice} | Reciting Method={req.emotion} ({req.emotion_intensity}) | FlowDirector={flow_enabled} ({flow_plan.get('poem_structure')}) | Speed={eff_speed_param} | Pitch={eff_pitch_param} | Soundscape={eff_soundscape} ({eff_bgm_vol}%)")

    effective_source_script = req.source_script

    try:
        output_path, duration_sec, file_size, playback_meta = await synthesize_shayari_pipeline(
            units=units,
            engine=req.engine or "edge_tts",
            voice_key=req.voice or "hi-IN-MadhurNeural",
            emotion_key=req.emotion or "neutral",
            emotion_intensity=req.emotion_intensity or "balanced",
            reciter_style=eff_reciter_style if not is_kavya_mehfil else req.reciter_style,
            speed=eff_speed_param,
            pitch=eff_pitch_param,
            soundscape_id=("none" if req.layer_ambient_enabled is False else eff_soundscape),
            soundscape_volume=eff_bgm_vol,
            auto_duck=req.auto_duck if req.auto_duck is not None else True,
            add_ambient=(False if req.layer_ambient_enabled is False else (req.add_ambient if req.add_ambient is not None else True)),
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
            mehfil_emphasis=eff_mehfil_emphasis if not is_kavya_mehfil else False,
            kavya_director_meta=kavya_director_meta if not is_kavya_mehfil else None,
            performance_mode=resolved_perf_mode,
            agent_style_profile=agent_style_profile,
            layer_pitch_speed_enabled=req.layer_pitch_speed_enabled,
            layer_ambient_enabled=req.layer_ambient_enabled,
        )

        filename = output_path.name
        ts_ms = int(time.time() * 1000)
        cache_busted_url = f"/static/output/{filename}?v={ts_ms}"
        playback_url = cache_busted_url
        r2_audio_url = None
        dry_filename = str(playback_meta.get("dry_filename") or "")
        dry_audio_url = f"/static/output/{dry_filename}?v={ts_ms}" if dry_filename else None
        dry_r2_url = None
        storage_provider = "local_static"
        dl_filename = filename
        try:
            from backend.config import IS_READONLY_FS
            from backend.services.r2_storage import build_user_r2_key, is_r2_configured, upload_media_bytes
            if is_r2_configured() and (_is_production_auth_enforced() or IS_READONLY_FS):
                r2_key = build_user_r2_key(owner_user_id or "anonymous", ext="mp3")
                dl_filename = Path(r2_key).name
                staged_audio = await asyncio.to_thread(
                    upload_media_bytes,
                    output_path.read_bytes(),
                    key=r2_key,
                    content_type="audio/mpeg",
                )
                if staged_audio.get("public_https_ready") and staged_audio.get("url"):
                    r2_audio_url = staged_audio["url"]
                    playback_url = f"{r2_audio_url}?v={ts_ms}"
                    storage_provider = staged_audio.get("storage_provider") or "cloudflare_r2"
                # Also stage Layer 1 dry vocal stem to user-scoped R2 so serverless remixing works across containers
                if dry_filename:
                    dry_local_p = output_path.parent / dry_filename
                    if dry_local_p.is_file() and dry_local_p.stat().st_size > 200:
                        dry_r2_key = build_user_r2_key(owner_user_id or "anonymous", ext="mp3", filename=dry_filename)
                        staged_dry = await asyncio.to_thread(
                            upload_media_bytes,
                            dry_local_p.read_bytes(),
                            key=dry_r2_key,
                            content_type="audio/mpeg",
                        )
                        if staged_dry.get("public_https_ready") and staged_dry.get("url"):
                            dry_r2_url = staged_dry["url"]
                            dry_audio_url = f"{dry_r2_url}?v={ts_ms}"
                            playback_meta["dry_r2_url"] = dry_r2_url
                            playback_meta["dry_audio_url"] = dry_audio_url
        except Exception as r2_err:
            print(f"[R2-AUDIO-WARN] Continuing with local audio URL: {redact_sensitive_text(r2_err)}")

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
            print(f"[SEO-WARN] Failed generating Instagram SEO pack: {redact_sensitive_text(seo_err)}")
        payload = {
            "success": True,
            "filename": filename,
            "audio_url": playback_url,
            "local_audio_url": cache_busted_url,
            "r2_audio_url": r2_audio_url,
            "dry_filename": dry_filename or None,
            "dry_audio_url": dry_audio_url,
            "dry_r2_url": dry_r2_url,
            "audio_layers": playback_meta.get("audio_layers"),
            "storage_provider": storage_provider,
            "download_url": f"/api/download/{dl_filename}",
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
            payload["sample_url"] = playback_url
            payload["lines"] = couplet_lines
            payload["full_poem"] = True
        return payload
    except VoiceWorkerOfflineError as woff:
        print(f"[TTS-WORKER-OFFLINE] {redact_sensitive_text(woff)}")
        raise HTTPException(status_code=503, detail=redact_sensitive_text(woff))
    except ValueError as ve:
        print(f"[TTS-ERROR] Validation/Voice error in _execute_recitation: {redact_sensitive_text(ve)}")
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve))
    except Exception as e:
        print(f"[TTS-ERROR] Synthesis failed in _execute_recitation: {redact_sensitive_text(e)}")
        raise HTTPException(status_code=500, detail="TTS synthesis failed.")


@app.post("/api/poetry/analyze-flow")
async def api_analyze_poetic_flow(req: AnalyzePoeticFlowRequest):
    """
    Runs Stage A (Contextual Spelling Healer) and Stage B (Holistic Poetic & Storytelling Flow Director)
    immediately for the Auto-Healed Spelling interactive strip & Poetic/Story Flow Map preview.
    """
    from backend.agent_style_learner import detect_performance_genre, get_agent_style_profile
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
    target_script = healer["healed_script"] or (req.script or "")
    genre_info = detect_performance_genre(target_script, requested_mode=req.performance_mode or "auto")
    agent_style_profile = get_agent_style_profile(req.voice or "pandit_madhur", mode=genre_info["mode"])
    flow_plan = plan_poetic_flow(
        target_script,
        emotion_key=req.emotion or "neutral",
        emotion_intensity=req.emotion_intensity or "balanced",
        is_kavya=is_kavya,
        performance_mode=genre_info["mode"],
        agent_style_profile=agent_style_profile,
    )
    return {
        "success": True,
        "healing": healer,
        "flow_plan": flow_plan,
        "performance_mode": genre_info["mode"],
        "genre_info": genre_info,
        "agent_mastery": agent_style_profile,
        "kavya_locked": is_kavya,
        "flow_director_enabled": True if req.flow_director_enabled is None else bool(req.flow_director_enabled),
    }


@app.get("/api/agents/mastery")
async def api_get_agents_mastery():
    """Returns Poetry & Storytelling self-learning mastery profiles for every voice agent."""
    from fastapi.responses import JSONResponse
    from backend.agent_style_learner import get_all_agents_mastery
    from backend.services.auth_guard import NO_STORE_HEADERS

    return JSONResponse(
        content={"success": True, "agents": get_all_agents_mastery()},
        headers=NO_STORE_HEADERS,
    )


@app.post("/api/agents/feedback")
async def api_post_agent_feedback(req: AgentFeedbackRequest, request: Request):
    """Applies 1-click creator reinforcement feedback to tune a specific agent's poetry/storytelling craft."""
    from fastapi.responses import JSONResponse
    from backend.agent_style_learner import apply_user_style_feedback
    from backend.services.auth_guard import NO_STORE_HEADERS, assert_same_origin, is_production_auth_enforced, require_auth
    from backend.tts_engine import invalidate_tts_audio_cache

    assert_same_origin(request)
    if is_production_auth_enforced():
        await asyncio.to_thread(require_auth, request)

    try:
        updated = apply_user_style_feedback(
            req.voice_id,
            req.feedback,
            mode=req.performance_mode or "poetry",
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve), headers=NO_STORE_HEADERS)

    invalidate_tts_audio_cache(reason=f"agent_style_feedback:{updated['agent_id']}")
    return JSONResponse(
        content={"success": True, "mastery": updated},
        headers=NO_STORE_HEADERS,
    )


@app.post("/api/tts/apply-layers")
async def api_apply_audio_layers(req: ApplyLayersRequest, request: Request):
    """
    Non-destructive 3-Layer instant remixer:
    Applies optional Layer 2 (Pitch & Speed) and/or optional Layer 3 (Ambient Soundscape & Mix)
    directly onto an already-generated Layer 1 Dry Vocal stem without re-synthesizing TTS.
    """
    from fastapi.responses import JSONResponse
    from backend.config import IS_READONLY_FS
    from backend.services.auth_guard import (
        NO_STORE_HEADERS,
        assert_same_origin,
        get_session,
        is_owner_session,
        is_production_auth_enforced,
        require_auth,
    )
    from backend.tts_engine import OUTPUT_STATIC_DIR, _DRY_FILENAME_RE, remix_layers_from_dry_stem

    assert_same_origin(request)
    owner_user_id = "local_dev"
    creator = None
    is_owner = False
    if is_production_auth_enforced():
        sess = await asyncio.to_thread(require_auth, request)
        owner_user_id = str(sess.get("user_id") or "")
        creator = sess.get("profile")
        is_owner = is_owner_session(sess)
    else:
        sess = await asyncio.to_thread(get_session, request, allow_yt_session=True, allow_local_fallback=True)
        owner_user_id = str((sess or {}).get("user_id") or "local_dev")
        creator = (sess or {}).get("profile")
        is_owner = is_owner_session(sess)

    _enforce_kavya_voice_access(
        request,
        req.voice or "",
        raw_voice_id=req.voice or "",
        creator=creator,
        is_owner=is_owner,
    )

    clean_dry = str(req.dry_filename or "").strip()
    if not _DRY_FILENAME_RE.match(clean_dry):
        raise HTTPException(status_code=400, detail="Invalid dry vocal stem filename.", headers=NO_STORE_HEADERS)

    dry_local_path = OUTPUT_STATIC_DIR / clean_dry
    # Serverless cross-container fallback: validate user-owned R2 dry stem URL (Anti-IDOR & Anti-SSRF)
    if (not dry_local_path.is_file() or dry_local_path.stat().st_size < 200) and req.dry_r2_url:
        try:
            import requests as _req
            from backend.services.r2_storage import validate_user_owned_r2_url

            safe_dry_url = validate_user_owned_r2_url(
                req.dry_r2_url,
                user_id=owner_user_id,
                allow_unscoped_owner=is_owner,
            )
            r = await asyncio.to_thread(_req.get, safe_dry_url, timeout=15)
            if r.status_code == 200 and len(r.content) > 200 and len(r.content) <= 15 * 1024 * 1024:
                OUTPUT_STATIC_DIR.mkdir(parents=True, exist_ok=True)
                dry_local_path.write_bytes(r.content)
        except Exception as fetch_err:
            print(f"[LAYERS-R2-NOTE] Could not hydrate dry stem from R2: {redact_sensitive_text(fetch_err)}")

    try:
        out_path, duration_sec, file_size, playback_meta = await asyncio.to_thread(
            remix_layers_from_dry_stem,
            clean_dry,
            voice_key=req.voice or "pandit_madhur",
            emotion_key=req.emotion or "neutral",
            layer_pitch_speed_enabled=bool(req.layer_pitch_speed_enabled),
            speed=float(req.speed if req.speed is not None else 1.0),
            pitch=int(req.pitch if req.pitch is not None else 0),
            layer_ambient_enabled=bool(req.layer_ambient_enabled),
            soundscape_id=req.soundscape_id or "none",
            soundscape_volume=float(req.soundscape_volume if req.soundscape_volume is not None else 45.0),
            auto_duck=bool(req.auto_duck if req.auto_duck is not None else True),
            is_sample=bool(req.is_sample),
        )
    except FileNotFoundError as fnf:
        raise HTTPException(status_code=404, detail=str(fnf), headers=NO_STORE_HEADERS)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve), headers=NO_STORE_HEADERS)

    filename = out_path.name
    ts_ms = int(time.time() * 1000)
    cache_busted_url = f"/static/output/{filename}?v={ts_ms}"
    playback_url = cache_busted_url
    r2_audio_url = None
    storage_provider = "local_static"
    dl_filename = filename
    try:
        from backend.services.r2_storage import build_user_r2_key, is_r2_configured, upload_media_bytes
        if is_r2_configured() and (_is_production_auth_enforced() or IS_READONLY_FS):
            r2_key = build_user_r2_key(owner_user_id or "anonymous", ext="mp3")
            dl_filename = Path(r2_key).name
            staged_audio = await asyncio.to_thread(
                upload_media_bytes,
                out_path.read_bytes(),
                key=r2_key,
                content_type="audio/mpeg",
            )
            if staged_audio.get("public_https_ready") and staged_audio.get("url"):
                r2_audio_url = staged_audio["url"]
                playback_url = f"{r2_audio_url}?v={ts_ms}"
                storage_provider = staged_audio.get("storage_provider") or "cloudflare_r2"
    except Exception as r2_err:
        print(f"[R2-REMIX-WARN] Continuing with local audio URL: {redact_sensitive_text(r2_err)}")

    return JSONResponse(
        content={
            "success": True,
            "filename": filename,
            "audio_url": playback_url,
            "local_audio_url": cache_busted_url,
            "r2_audio_url": r2_audio_url,
            "dry_filename": clean_dry,
            "dry_audio_url": req.dry_r2_url or f"/static/output/{clean_dry}?v={ts_ms}",
            "dry_r2_url": req.dry_r2_url,
            "audio_layers": playback_meta.get("audio_layers"),
            "storage_provider": storage_provider,
            "download_url": f"/api/download/{dl_filename}",
            "duration_sec": duration_sec,
            "file_size_bytes": file_size,
            "playback_meta": playback_meta,
            "metadata": playback_meta,
        },
        headers=NO_STORE_HEADERS,
    )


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
async def api_transliterate_reverse(req: ReverseTransliterateRequest, request: Request):
    """Syncs Hindi edits into reciter-friendly Hinglish + Urdu and cross-learns word pairs."""
    from backend.cross_learning import convert_hindi_to_hinglish_and_urdu
    from backend.services.auth_guard import get_session, is_owner_session, is_production_auth_enforced

    allow_learn = True if req.learn is None else bool(req.learn)
    if allow_learn and is_production_auth_enforced():
        sess = await asyncio.to_thread(get_session, request, allow_yt_session=False, allow_local_fallback=False)
        if not is_owner_session(sess):
            allow_learn = False
    return convert_hindi_to_hinglish_and_urdu(
        req.hindi or "",
        previous_hindi=req.previous_hindi or "",
        hinglish_text=req.hinglish or "",
        learn=allow_learn,
    )


@app.get("/api/cross-learn")
async def api_cross_learn_summary():
    """Returns cross-learned Hindi <-> reciter-friendly Hinglish vocabulary summary."""
    from backend.cross_learning import get_cross_learned_summary
    return {"success": True, **get_cross_learned_summary()}


@app.post("/api/cross-learn")
async def api_cross_learn_update(req: CrossLearnRequest, request: Request):
    """Cross-learns explicit or diff-detected Hindi <-> reciter-friendly Hinglish pairs."""
    from backend.cross_learning import (
        get_cross_learned_summary,
        learn_from_hinglish_edit,
        learn_hindi_hinglish_pair,
    )
    from backend.services.auth_guard import is_production_auth_enforced, require_owner

    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)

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
async def api_debug_transliterate_hinglish(req: DebugHinglishRequest, request: Request):
    """
    Owner-only in hosted prod: lightweight verification utility inspecting Tier 1-4 Hinglish translation.
    """
    from backend.services.auth_guard import is_production_auth_enforced, require_owner

    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)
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


def _is_production_auth_enforced() -> bool:
    from backend.services.auth_guard import is_production_auth_enforced
    return is_production_auth_enforced()


def _is_owner_only_tts() -> bool:
    return (os.environ.get("OWNER_ONLY_TTS") or "").strip().lower() in ("1", "true", "yes")


async def _refund_daily_quota_after_failure(user_id: Optional[str], kind: str) -> None:
    from backend.services.rate_limit import refund_daily_quota

    try:
        refunded = await asyncio.to_thread(refund_daily_quota, user_id or "", kind)
    except Exception as exc:
        print(f"Daily {kind} quota refund failed: {type(exc).__name__}")
        return
    if not refunded:
        print(f"Daily {kind} quota refund could not be confirmed.")


@app.post("/api/tts/synthesize")
@app.post("/api/synthesize")
async def api_synthesize(req: SynthesizeRequest, request: Request):
    """Synthesizes full Shayari master MP3 with verified session gate (production), IP+user rate limit & 50/day quota."""
    from backend.services.auth_guard import NO_STORE_HEADERS, is_owner_session
    from backend.services.rate_limit import check_and_consume_daily_quota, check_ip_user_rate_limit

    creator = await asyncio.to_thread(
        _resolve_creator_session,
        request,
        require_auth_if_oauth_configured=_is_production_auth_enforced(),
    )
    is_owner = is_owner_session(creator)
    if _is_owner_only_tts() and not is_owner:
        raise HTTPException(status_code=403, detail="Forbidden", headers=NO_STORE_HEADERS)
    _enforce_kavya_voice_access(request, req.voice or "", raw_voice_id=req.voice or "", creator=creator, is_owner=is_owner)

    ip_ok, retry_after = check_ip_user_rate_limit(
        request, "tts", user_id=(creator or {}).get("profile_id"), max_requests=25, window_seconds=60
    )
    if not ip_ok:
        raise HTTPException(
            status_code=429,
            detail="Too many synthesis requests. Please wait a moment and try again.",
            headers={**NO_STORE_HEADERS, "Retry-After": str(retry_after)},
        )

    allowed, quota_info = await asyncio.to_thread(check_and_consume_daily_quota, creator["profile_id"], "tts")
    if not allowed:
        raise HTTPException(status_code=429, detail=quota_info["message"], headers=NO_STORE_HEADERS)
    try:
        res = await _execute_recitation(
            req,
            is_sample=False,
            owner_user_id=creator["profile_id"],
            is_owner=is_owner,
            request=request,
            creator=creator,
        )
    except Exception:
        await _refund_daily_quota_after_failure(creator["profile_id"], "tts")
        raise
    res["daily_usage"] = quota_info["quota"]
    return res


@app.post("/api/tts/sample")
@app.post("/api/sample")
async def api_sample(req: SynthesizeRequest, request: Request):
    """Full-Poem Sample Preview with auth gate in production + IP/user rate limit."""
    from backend.services.auth_guard import NO_STORE_HEADERS, is_owner_session
    from backend.services.rate_limit import check_and_consume_daily_quota, check_ip_user_rate_limit

    creator = await asyncio.to_thread(
        _resolve_creator_session,
        request,
        require_auth_if_oauth_configured=_is_production_auth_enforced(),
    )
    is_owner = is_owner_session(creator)
    if _is_owner_only_tts() and not is_owner:
        raise HTTPException(status_code=403, detail="Forbidden", headers=NO_STORE_HEADERS)
    _enforce_kavya_voice_access(request, req.voice or "", raw_voice_id=req.voice or "", creator=creator, is_owner=is_owner)

    ip_ok, retry_after = check_ip_user_rate_limit(
        request, "sample", user_id=(creator or {}).get("profile_id"), max_requests=25, window_seconds=60
    )
    if not ip_ok:
        raise HTTPException(
            status_code=429,
            detail="Too many preview requests. Please wait a moment.",
            headers={**NO_STORE_HEADERS, "Retry-After": str(retry_after)},
        )
    allowed, quota_info = await asyncio.to_thread(
        check_and_consume_daily_quota, (creator or {}).get("profile_id"), "tts"
    )
    if not allowed:
        raise HTTPException(status_code=429, detail=quota_info["message"], headers=NO_STORE_HEADERS)
    try:
        res = await _execute_recitation(
            req,
            is_sample=True,
            owner_user_id=(creator or {}).get("profile_id"),
            is_owner=is_owner,
            request=request,
            creator=creator,
        )
    except Exception:
        await _refund_daily_quota_after_failure((creator or {}).get("profile_id"), "tts")
        raise
    res["daily_usage"] = quota_info["quota"]
    return res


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
async def api_voice_teach_word(req: VoiceTeachWordRequest, request: Request):
    """Saves a pronunciation correction rule applied across all voice models and translators."""
    from backend.services.auth_guard import is_production_auth_enforced, require_owner
    from backend.universal_phonetics import save_pronunciation_fix

    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)
    res = save_pronunciation_fix(req.word, req.pronunciation)
    return res

@app.delete("/api/voice/teach-word")
async def api_voice_delete_word(request: Request, word: str = Query(...)):
    """Deletes a pronunciation correction rule."""
    from backend.services.auth_guard import is_production_auth_enforced, require_owner
    from backend.universal_phonetics import delete_pronunciation_fix

    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)
    ok = delete_pronunciation_fix(word)
    return {"success": ok, "word": word}

@app.get("/api/phonetics/profile")
async def api_phonetics_profile():
    """Inspects unified phonetic training profile across Kavya, all voices, and Hinglish translator."""
    from backend.universal_phonetics import get_phonetic_training_status
    return get_phonetic_training_status()

@app.post("/api/phonetics/train")
async def api_phonetics_train(req: VoiceTeachWordRequest, request: Request):
    """Unified endpoint: trains Kavya, all voice agents, and Hinglish-to-Hindi/Urdu translator together."""
    from backend.services.auth_guard import is_production_auth_enforced, require_owner
    from backend.universal_phonetics import train_phonetic_rule

    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)
    try:
        res = train_phonetic_rule(req.word, req.pronunciation)
        return {**res, "profile": jay_instance.get_profile()}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

@app.delete("/api/phonetics/train")
async def api_phonetics_untrain(request: Request, word: str = Query(...)):
    """Removes a custom trained phonetic rule across all voice agents and Hinglish translator."""
    from backend.services.auth_guard import is_production_auth_enforced, require_owner
    from backend.universal_phonetics import untrain_phonetic_rule

    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)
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

    from backend.poetry_voice_trainer import is_kavya_persona
    is_kavya_sig_word = is_kavya_persona(v_info)
    def_aud_speed = 0.91 if is_kavya_sig_word else 1.0
    def_aud_pitch = 4 if is_kavya_sig_word else 0
    base_speed = max(0.80, min(1.25, float(speed if speed is not None else def_aud_speed)))
    aud_speed = max(0.75, min(1.25, base_speed * float(plan["speed_scale"])))
    safe_pitch = max(-6, min(6, int(round(pitch if pitch is not None else def_aud_pitch))))
    if v_info.get("is_cloud_fallback"):
        v_rate = int(v_info.get("rate_offset", -9 if is_kavya_sig_word else -5))
        v_pitch = int(v_info.get("pitch_offset", 4 if is_kavya_sig_word else 2))
    else:
        v_rate = int(vp_sig.get("rate_offset", v_info.get("rate_offset", 0)) or 0)
        v_pitch = int(vp_sig.get("pitch_offset", v_info.get("pitch_offset", 0)) or 0)
    if is_kavya_sig_word:
        from backend.emotion_engine import compute_kavya_signature_prosody
        prosody = compute_kavya_signature_prosody(
            emotion_key=style or "neutral",
            intensity_key=intensity or "balanced",
            is_misra_e_sani=False,
            base_rate=v_rate,
            base_pitch=v_pitch,
            manual_speed=aud_speed,
            manual_pitch=safe_pitch,
            slider_centered_on_soprano=True,
        )
    else:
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
async def api_tutor_lookup(req: UrduTutorLookupRequest, request: Request):
    """Consults Online Urdu Tutor for a single word and trains voices if discovered."""
    from backend.services.auth_guard import is_production_auth_enforced, require_owner
    from backend.urdu_tutor import lookup_urdu_tutor_word

    auto_learn_flag = True if req.auto_learn is None else bool(req.auto_learn)
    if auto_learn_flag and is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)
    return await asyncio.to_thread(
        lookup_urdu_tutor_word,
        req.word,
        fetch_online=True if req.fetch_online is None else bool(req.fetch_online),
        auto_learn=auto_learn_flag,
    )


@app.post("/api/tutor/self-learn")
async def api_tutor_self_learn(req: UrduTutorSelfLearnRequest, request: Request):
    """Owner-locked in hosted prod: runs an active Online Urdu Tutor batch self-learning cycle."""
    from backend.services.auth_guard import is_production_auth_enforced, require_owner
    from backend.urdu_tutor import self_learn_from_text

    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)
    return await asyncio.to_thread(
        self_learn_from_text,
        req.script or "",
        fetch_online=True if req.fetch_online is None else bool(req.fetch_online),
        auto_save=True if req.auto_save is None else bool(req.auto_save),
        source=req.source or "studio_manual",
    )


@app.delete("/api/tutor/word")
async def api_tutor_delete_word(request: Request, word: str = Query(...)):
    """Removes an auto-learned Urdu tutor rule and updates all downstream voice caches."""
    from backend.services.auth_guard import is_production_auth_enforced, require_owner
    from backend.urdu_tutor import delete_tutor_learned_word

    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)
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
async def api_training_capture_correction(req: TrainingCorrectionCaptureRequest, request: Request):
    """
    Captures manual word edits or alternate-suggestion flips from Hinglish conversion
    immediately into local context n-grams + Supabase `transliteration_training_memory`.
    """
    from backend.contextual_transliterator import capture_training_correction
    from backend.services.auth_guard import is_production_auth_enforced, require_owner

    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)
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
async def api_training_run_daily(request: Request, req: Optional[DailyTrainRunRequest] = None):
    """Owner-only in hosted prod: runs the quarantined Daily Web-Learning Trainer on demand."""
    from backend.services.auth_guard import is_production_auth_enforced, require_owner
    from scripts.daily_web_trainer import run_daily_training
    from backend.contextual_transliterator import get_training_status

    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)
    offline = bool(req.offline) if req else False
    dry_run = bool(req.dry_run) if req else False
    report = await asyncio.to_thread(run_daily_training, offline=offline, dry_run=dry_run)
    status = get_training_status()
    return {**report, "training_status": status}


@app.post("/api/training/pending/resolve")
async def api_training_pending_resolve(req: PendingWordResolveRequest, request: Request):
    """Owner-only in hosted prod: promotes or dismisses a Pending Review item."""
    from backend.services.auth_guard import is_production_auth_enforced, require_owner
    from scripts.daily_web_trainer import resolve_pending_word
    from backend.contextual_transliterator import get_training_status

    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)
    res = resolve_pending_word(req.pending_id, action=req.action or "approve")
    if not res.get("success"):
        raise HTTPException(status_code=404, detail=res.get("error") or "Pending item not found")
    return {**res, "training_status": get_training_status()}


@app.post("/api/phonetics/memory")
async def api_phonetics_memory_save(req: PhoneticsMemoryCreateRequest, request: Request):
    """Saves a verified word -> phonetic_tts rule persistently (JSON + SQLite) and busts caches."""
    from backend.phonetic_memory import save_memory_rule
    from backend.services.auth_guard import is_production_auth_enforced, require_owner

    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)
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
async def api_phonetics_memory_update(rule_id: str, req: PhoneticsMemoryUpdateRequest, request: Request):
    """Updates an existing Pronunciation Memory rule in JSON + SQLite and busts caches."""
    from backend.phonetic_memory import update_memory_rule
    from backend.services.auth_guard import is_production_auth_enforced, require_owner

    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)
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
async def api_phonetics_memory_delete(rule_id: str, request: Request):
    """Deletes a persisted Pronunciation Memory entry by id and clears caches."""
    from backend.phonetic_memory import delete_memory_rule
    from backend.services.auth_guard import is_production_auth_enforced, require_owner

    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)
    res = delete_memory_rule(rule_id)
    if not res.get("deleted"):
        raise HTTPException(status_code=404, detail=f"Memory rule '{rule_id}' not found.")
    return res


@app.post("/api/tts/preview-word")
async def api_tts_preview_word(req: TtsWordPreviewRequest, request: Request):
    """
    Single-word dry vocal audition endpoint using active voice_id, rate, pitch, and style.
    Bypasses ambient background tracks so nuqta/schwa distinctions remain crystal clear.
    """
    from backend.services.auth_guard import NO_STORE_HEADERS, is_owner_session
    from backend.services.rate_limit import check_ip_user_rate_limit
    from backend.services.security_logger import redact_sensitive_text

    creator = await asyncio.to_thread(
        _resolve_creator_session,
        request,
        require_auth_if_oauth_configured=_is_production_auth_enforced(),
    )
    is_owner_req = is_owner_session(creator)
    if _is_owner_only_tts() and not is_owner_req:
        raise HTTPException(status_code=403, detail="Forbidden", headers=NO_STORE_HEADERS)
    _enforce_kavya_voice_access(
        request,
        req.voice_id or "hi-IN-MadhurNeural",
        raw_voice_id=req.voice_id or "",
        creator=creator,
        is_owner=is_owner_req,
    )
    ip_ok, retry_after = check_ip_user_rate_limit(
        request, "preview_word", user_id=(creator or {}).get("profile_id"), max_requests=30, window_seconds=60
    )
    if not ip_ok:
        raise HTTPException(
            status_code=429,
            detail="Too many audition requests. Please wait a moment.",
            headers={**NO_STORE_HEADERS, "Retry-After": str(retry_after)},
        )
    try:
        from backend.poetry_voice_trainer import is_kavya_persona as _is_kavya_wd
        _is_kw = _is_kavya_wd(req.voice_id or "hi-IN-MadhurNeural")
        _wd_fields = getattr(req, "model_fields_set", set()) or set()
        _wd_rate = float(req.rate) if ("rate" in _wd_fields and req.rate is not None) else (0.91 if _is_kw else 1.0)
        _wd_pitch = int(req.pitch) if ("pitch" in _wd_fields and req.pitch is not None) else (4 if _is_kw else 0)
        result = await _synthesize_dry_word_audition(
            text_to_speak=req.phonetic_text,
            voice_id=req.voice_id or "hi-IN-MadhurNeural",
            speed=_wd_rate,
            pitch=_wd_pitch,
            style=req.style or "neutral",
            intensity=req.intensity or "balanced",
            faithful_candidate=True,
        )
        return {**result, "phonetic_text": req.phonetic_text}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Word audition failed: {redact_sensitive_text(e)}")


@app.post("/api/voice/preview-word")
async def api_voice_preview_word(req: VoiceWordPreviewRequest, request: Request):
    """
    Auditions a word or corrected pronunciation in the currently selected voice and active emotion.
    """
    from backend.services.auth_guard import NO_STORE_HEADERS, is_owner_session
    from backend.services.rate_limit import check_ip_user_rate_limit
    from backend.services.security_logger import redact_sensitive_text

    creator = await asyncio.to_thread(
        _resolve_creator_session,
        request,
        require_auth_if_oauth_configured=_is_production_auth_enforced(),
    )
    is_owner_req = is_owner_session(creator)
    if _is_owner_only_tts() and not is_owner_req:
        raise HTTPException(status_code=403, detail="Forbidden", headers=NO_STORE_HEADERS)
    v_id = req.voice_id or req.voice or "hi-IN-MadhurNeural"
    _enforce_kavya_voice_access(
        request,
        v_id,
        raw_voice_id=v_id,
        creator=creator,
        is_owner=is_owner_req,
    )
    ip_ok, retry_after = check_ip_user_rate_limit(
        request, "preview_word", user_id=(creator or {}).get("profile_id"), max_requests=30, window_seconds=60
    )
    if not ip_ok:
        raise HTTPException(
            status_code=429,
            detail="Too many preview requests. Please wait a moment.",
            headers={**NO_STORE_HEADERS, "Retry-After": str(retry_after)},
        )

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
        raise HTTPException(status_code=500, detail=f"Word preview failed: {redact_sensitive_text(e)}")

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
async def api_jay_feedback(req: JayFeedbackRequest, request: Request):
    """
    Explicit Reinforcement & Post-Retune Verification for Jay.
    """
    from backend.rhythmic_learner import apply_user_cadence_feedback, verify_rhythm_flow
    from backend.services.auth_guard import is_production_auth_enforced, require_owner

    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)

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
async def api_jay_teach_word(req: JayTeachWordRequest, request: Request):
    """Adds or updates a custom Hindi/Urdu talaffuz pronunciation rule for Jay."""
    from backend.services.auth_guard import is_production_auth_enforced, require_owner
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
    from backend.services.auth_guard import is_production_auth_enforced, require_owner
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
    from backend.services.auth_guard import is_production_auth_enforced, require_owner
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
    """Owner-only in hosted prod: resets Jay's learned memory to factory fresh defaults."""
    from backend.services.auth_guard import is_production_auth_enforced, require_owner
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
    User reinforcement & post-retune verification endpoint.
    """
    from backend.services.auth_guard import is_production_auth_enforced, require_owner
    from backend.voice_registry import resolve_voice_info

    if is_production_auth_enforced():
        await asyncio.to_thread(require_owner, request)

    try:
        audio_path, snap = _resolve_safe_feedback_audio(req.audio_url)
        v_meta = resolve_voice_info(req.voice_id)
        _enforce_kavya_voice_access(request, v_meta, raw_voice_id=req.voice_id)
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

def _is_https_request(request: Request) -> bool:
    proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if proto == "https":
        return True
    return str(request.url.scheme or "").lower() == "https"


def _resolve_creator_session(
    request: Request,
    *,
    require_auth_if_oauth_configured: bool = True,
    allow_local_fallback: bool = True,
) -> Optional[Dict[str, Any]]:
    """
    Resolves the logged-in creator from verified HMAC/GCM HttpOnly cookies via auth_guard.
    Fails strictly closed (401) in hosted production whenever authentication is required.
    """
    from backend.services.auth_guard import NO_STORE_HEADERS, get_session, is_production_auth_enforced
    from backend.services.instagram_service import is_instagram_oauth_configured

    session = get_session(
        request,
        allow_yt_session=True,
        allow_local_fallback=False,
    )
    if session:
        return session

    if require_auth_if_oauth_configured and (is_production_auth_enforced() or is_instagram_oauth_configured()):
        raise HTTPException(
            status_code=401,
            detail="Please sign in with 'Continue with Instagram' to render full audio, export HD Reels/Cards, or publish (100% free).",
            headers={**NO_STORE_HEADERS, "X-Mehfil-Auth": "required"},
        )

    if allow_local_fallback and not is_production_auth_enforced():
        return get_session(request, allow_yt_session=False, allow_local_fallback=True)
    return None


def _resolve_badge_flag(show_brand_badge: Optional[bool], clean_export: Optional[bool]) -> bool:
    if show_brand_badge is not None:
        return bool(show_brand_badge)
    if clean_export is True:
        return False
    return True


@app.post("/api/export/reel")
async def api_export_reel(req: ReelExportRequest, request: Request):
    """Exports a 1080x1920 30fps H.264/AAC MP4 Reel with per-user opaque R2 isolation, rate limit, and EXIF strip."""
    import base64
    from backend.reel_exporter import export_reel_mp4
    from backend.services.auth_guard import NO_STORE_HEADERS, is_owner_session
    from backend.services.r2_storage import build_user_r2_key, decode_image_data_url, prepare_branded_card_image, upload_media_bytes
    from backend.services.rate_limit import check_and_consume_daily_quota, check_ip_user_rate_limit
    from backend.services.security_logger import redact_sensitive_text

    creator = await asyncio.to_thread(
        _resolve_creator_session,
        request,
        require_auth_if_oauth_configured=_is_production_auth_enforced(),
    )
    if (os.environ.get("OWNER_ONLY_R2") or "").strip().lower() in ("1", "true", "yes") and not is_owner_session(creator):
        raise HTTPException(status_code=403, detail="Forbidden", headers=NO_STORE_HEADERS)

    ip_ok, retry_after = check_ip_user_rate_limit(
        request, "render", user_id=creator["profile_id"], max_requests=15, window_seconds=60
    )
    if not ip_ok:
        raise HTTPException(
            status_code=429,
            detail="Too many render requests. Please wait a moment.",
            headers={**NO_STORE_HEADERS, "Retry-After": str(retry_after)},
        )

    allowed, quota_info = await asyncio.to_thread(check_and_consume_daily_quota, creator["profile_id"], "render")
    if not allowed:
        raise HTTPException(status_code=429, detail=quota_info["message"], headers=NO_STORE_HEADERS)

    apply_badge = _resolve_badge_flag(req.show_brand_badge, req.clean_export)
    frame_to_render = req.frame_data_url
    try:
        raw_img = decode_image_data_url(req.frame_data_url)
        branded_png, _, _ = await asyncio.to_thread(
            prepare_branded_card_image,
            raw_img,
            aspect_ratio="9:16",
            output_format="PNG",
            apply_watermark=apply_badge,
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
            seamless_loop=bool(req.seamless_loop),
            owner_user_id=creator["profile_id"],
        )
        res["brand_badge_applied"] = apply_badge
        res["watermarked"] = apply_badge
        res["free_tier"] = True
        res["daily_usage"] = quota_info["quota"]

        from backend.config import IS_READONLY_FS
        from backend.services.r2_storage import is_r2_configured
        should_stage_reel = bool(req.upload_to_r2) or (
            is_r2_configured() and (_is_production_auth_enforced() or IS_READONLY_FS)
        )
        cover_local = res.get("cover_local_url") or ""
        if should_stage_reel:
            rel_name = Path(res["reel_url"].split("?")[0]).name
            mp4_path = OUTPUT_STATIC_DIR / rel_name
            if mp4_path.exists():
                key = build_user_r2_key(creator["profile_id"], ext="mp4", filename=rel_name)
                staged = await asyncio.to_thread(
                    upload_media_bytes,
                    mp4_path.read_bytes(),
                    key=key,
                    content_type="video/mp4",
                    public_base_url=str(request.base_url).rstrip("/"),
                )
                res["r2_url"] = staged["url"]
                res["r2_key"] = staged["key"]
                res["storage_provider"] = staged["storage_provider"]
                res["public_https_ready"] = staged["public_https_ready"]
                if staged.get("public_https_ready") and staged.get("url"):
                    res["reel_url"] = staged["url"]
            if cover_local:
                cover_rel = Path(cover_local.split("?")[0]).name
                cover_path = OUTPUT_STATIC_DIR / cover_rel
                if cover_path.exists():
                    cover_key = build_user_r2_key(creator["profile_id"], ext="jpg", filename=cover_rel)
                    staged_cover = await asyncio.to_thread(
                        upload_media_bytes,
                        cover_path.read_bytes(),
                        key=cover_key,
                        content_type="image/jpeg",
                        public_base_url=str(request.base_url).rstrip("/"),
                    )
                    res["cover_r2_url"] = staged_cover["url"]
                    if staged_cover.get("public_https_ready") and staged_cover.get("url"):
                        res["cover_url"] = staged_cover["url"]
        res["coverUrl"] = res.get("cover_url") or ""
        return res
    except PermissionError as pe:
        await _refund_daily_quota_after_failure(creator["profile_id"], "render")
        raise HTTPException(status_code=403, detail=str(pe), headers=NO_STORE_HEADERS)
    except ValueError as ve:
        await _refund_daily_quota_after_failure(creator["profile_id"], "render")
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve))
    except FileNotFoundError as fnf:
        await _refund_daily_quota_after_failure(creator["profile_id"], "render")
        raise HTTPException(status_code=404, detail=redact_sensitive_text(fnf))
    except Exception as e:
        await _refund_daily_quota_after_failure(creator["profile_id"], "render")
        raise HTTPException(status_code=500, detail=f"Reel export failed: {redact_sensitive_text(e)}")


# ==============================================================================
# 100% Free "Sign in with Instagram" OAuth, Fair-Use Quotas, R2 Media & Compliance
# ==============================================================================

async def _build_auth_status_payload(request: Request) -> Dict[str, Any]:
    from backend.services.auth_guard import can_access_kavya_voice, is_owner_session
    from backend.services.instagram_service import get_instagram_public_config
    from backend.services.r2_storage import is_r2_configured
    from backend.services.rate_limit import DAILY_RENDER_LIMIT, DAILY_TTS_LIMIT, get_daily_usage
    from backend.services.supabase_service import get_supabase_public_config
    from backend.services.youtube_service import (
        YT_TOKEN_COOKIE_NAME,
        get_youtube_public_config,
        resolve_youtube_connection,
        sanitize_youtube_status,
    )
    from backend.services.whatsapp_service import get_whatsapp_public_config

    creator = await asyncio.to_thread(
        _resolve_creator_session,
        request,
        require_auth_if_oauth_configured=False,
        allow_local_fallback=False,
    )
    is_owner = is_owner_session(creator)
    can_use_kavya, _, _ = await asyncio.to_thread(can_access_kavya_voice, request, creator=creator)
    yt_pid = None
    if creator and not str(creator.get("profile_id") or "").startswith("yt_"):
        yt_pid = creator["profile_id"]
    yt_conn = await asyncio.to_thread(
        resolve_youtube_connection,
        cookie_value=request.cookies.get(YT_TOKEN_COOKIE_NAME) or "",
        profile_id=yt_pid,
    )
    yt_status = sanitize_youtube_status(yt_conn)
    daily_usage = (
        await asyncio.to_thread(get_daily_usage, creator["profile_id"])
        if creator
        else {
            "tts_used": 0,
            "tts_limit": DAILY_TTS_LIMIT,
            "tts_remaining": DAILY_TTS_LIMIT,
            "render_used": 0,
            "render_limit": DAILY_RENDER_LIMIT,
            "render_remaining": DAILY_RENDER_LIMIT,
            "reset_at": None,
        }
    )
    wa_public = (
        {**get_whatsapp_public_config(), "authorized": True}
        if is_owner
        else {"configured": False, "authorized": False}
    )
    display_name = ""
    if creator:
        display_name = str(creator.get("full_name") or creator.get("ig_username") or "")

    return {
        "success": True,
        "authenticated": bool(creator),
        "isOwner": is_owner,
        "canUseKavya": bool(can_use_kavya),
        "displayName": display_name,
        "user": creator,
        "daily_usage": daily_usage,
        "youtube": yt_status,
        "saas": {
            "free_forever": True,
            "supabase": get_supabase_public_config(),
            "r2_configured": is_r2_configured(),
            "instagram": get_instagram_public_config(),
            "youtube": get_youtube_public_config(),
            "whatsapp": wa_public,
            "fair_use_limits": {
                "tts_daily_limit": DAILY_TTS_LIMIT,
                "render_daily_limit": DAILY_RENDER_LIMIT,
                "window_hours": 24,
            },
        },
    }


@app.api_route("/api/auth/me", methods=["GET", "HEAD"])
@app.api_route("/api/auth/session", methods=["GET", "HEAD"])
async def api_auth_me(request: Request):
    """Returns signed-in creator minimal metadata (never raw tokens/email/phone/JID) + fair-use quota."""
    return await _build_auth_status_payload(request)


@app.api_route("/api/auth/instagram/status", methods=["GET", "HEAD"])
async def api_instagram_status(request: Request):
    """Returns minimal caller-scoped Instagram login status without raw tokens or expiry internals."""
    from backend.services.auth_guard import get_session
    sess = await asyncio.to_thread(get_session, request, allow_yt_session=False, allow_local_fallback=False)
    if not sess:
        return {"success": True, "authenticated": False, "connected": False, "isOwner": False}
    return {
        "success": True,
        "authenticated": True,
        "connected": bool(sess.get("ig_connected")),
        "ig_username": sess.get("ig_username") or "",
        "full_name": sess.get("full_name") or "",
        "account_type": sess.get("account_type") or "",
        "isOwner": bool(sess.get("isOwner")),
    }


def _clear_all_auth_cookies(resp: Response) -> None:
    from backend.services.facebook_service import FB_CONN_COOKIE
    from backend.services.instagram_service import OAUTH_STATE_COOKIE_NAME, SESSION_COOKIE_NAME
    from backend.services.youtube_service import YT_STATE_COOKIE_NAME, YT_TOKEN_COOKIE_NAME
    for ck in (SESSION_COOKIE_NAME, OAUTH_STATE_COOKIE_NAME, YT_TOKEN_COOKIE_NAME, YT_STATE_COOKIE_NAME, FB_CONN_COOKIE):
        resp.delete_cookie(ck, path="/")


@app.post("/api/auth/logout")
async def api_auth_logout():
    from fastapi.responses import JSONResponse
    from backend.services.auth_guard import NO_STORE_HEADERS

    resp = JSONResponse({"success": True, "authenticated": False}, headers=NO_STORE_HEADERS)
    _clear_all_auth_cookies(resp)
    return resp


@app.post("/api/auth/delete-account")
async def api_auth_delete_account(request: Request):
    """
    Revokes connected OAuth tokens best-effort, deletes caller's Supabase profile/posts/
    youtube_connections rows + Cloudflare R2 `users/<opaque_user_hash>/` assets, and clears cookies.
    """
    from fastapi.responses import JSONResponse
    from backend.services.auth_guard import NO_STORE_HEADERS, require_auth
    from backend.services.rate_limit import check_ip_user_rate_limit
    from backend.services.supabase_service import delete_creator_by_profile_id
    from backend.services.youtube_service import (
        YT_TOKEN_COOKIE_NAME,
        disconnect_youtube_connection,
        resolve_youtube_connection,
    )

    creator = await asyncio.to_thread(
        require_auth, request, allow_yt_session=True, allow_local_fallback_in_dev=False
    )
    ip_ok, retry_after = check_ip_user_rate_limit(
        request, "delete_acct", user_id=creator["profile_id"], max_requests=5, window_seconds=60
    )
    if not ip_ok:
        raise HTTPException(
            status_code=429,
            detail="Too many deletion requests. Please try again later.",
            headers={**NO_STORE_HEADERS, "Retry-After": str(retry_after)},
        )

    pid = creator["profile_id"]
    yt_pid = None if pid.startswith("yt_") else pid
    yt_conn = await asyncio.to_thread(
        resolve_youtube_connection,
        cookie_value=request.cookies.get(YT_TOKEN_COOKIE_NAME) or "",
        profile_id=yt_pid,
    )
    if yt_conn or yt_pid:
        await asyncio.to_thread(disconnect_youtube_connection, yt_conn, profile_id=yt_pid)

    del_res = await asyncio.to_thread(delete_creator_by_profile_id, pid)
    resp = JSONResponse(
        {"success": True, "authenticated": False, **del_res},
        headers=NO_STORE_HEADERS,
    )
    _clear_all_auth_cookies(resp)
    return resp


@app.api_route("/api/auth/instagram/login", methods=["GET", "HEAD"])
async def api_instagram_login(request: Request, next: Optional[str] = Query("/")):
    """
    Generates a cryptographically random CSRF `state` + sanitized `?next=`,
    stores them in an HttpOnly SameSite=Lax cookie (10 min TTL), and redirects 302 to Instagram Login.
    """
    from backend.services.auth_guard import sanitize_redirect_path
    from backend.services.instagram_service import (
        OAUTH_STATE_COOKIE_NAME,
        build_instagram_login_url,
        create_ig_state_token,
        generate_oauth_state,
    )
    from backend.services.rate_limit import check_ip_user_rate_limit

    ip_ok, retry_after = check_ip_user_rate_limit(request, "ig_login", max_requests=30, window_seconds=60)
    if not ip_ok:
        raise HTTPException(status_code=429, detail="Too many login attempts.", headers={"Retry-After": str(retry_after)})

    state = generate_oauth_state()
    safe_next = sanitize_redirect_path(next)
    fallback_cb = f"{str(request.base_url).rstrip('/')}/api/auth/instagram/callback"
    try:
        oauth_url = build_instagram_login_url(state=state, fallback_redirect_uri=fallback_cb)
    except RuntimeError as re_err:
        raise HTTPException(status_code=400, detail=str(re_err))

    resp = RedirectResponse(url=oauth_url, status_code=302)
    resp.set_cookie(
        key=OAUTH_STATE_COOKIE_NAME,
        value=create_ig_state_token(state, safe_next),
        max_age=600,
        httponly=True,
        samesite="lax",
        secure=_is_https_request(request),
        path="/",
    )
    return resp


@app.get("/api/auth/instagram/callback")
async def api_instagram_callback(
    request: Request,
    code: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
    error: Optional[str] = Query(None),
    error_reason: Optional[str] = Query(None),
    error_description: Optional[str] = Query(None),
):
    """
    Validates CSRF `state` against the HttpOnly cookie (403 on mismatch), exchanges code ->
    60-day long-lived token -> /me profile, upserts AES-256-GCM encrypted token in `profiles`,
    and sets signed HttpOnly `mehfil_session` cookie without exposing `access_token`.
    """
    import hmac as _hmac
    import html as _html
    from urllib.parse import quote as _quote
    from backend.services.auth_guard import sanitize_redirect_path
    from backend.services.instagram_service import (
        OAUTH_STATE_COOKIE_NAME,
        PERSONAL_ACCOUNT_HINT,
        SESSION_COOKIE_NAME,
        SESSION_TTL_SECONDS,
        complete_instagram_login,
        verify_ig_state_token,
    )
    from backend.services.security_logger import redact_sensitive_text

    if error:
        raw_reason = redact_sensitive_text(error_description or error_reason or error)
        safe_reason = _html.escape(str(raw_reason))
        safe_hint = _html.escape(PERSONAL_ACCOUNT_HINT)
        return HTMLResponse(
            f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Instagram Sign-In Notice</title></head>
<body style="font-family:system-ui,sans-serif;background:#080A12;color:#F5EFE4;display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;padding:24px;">
  <div style="max-width:480px;background:#101422;border:1px solid rgba(228,180,101,0.35);border-radius:16px;padding:28px;">
    <h2 style="margin:0 0 10px;color:#E4B465;">Instagram Sign-In Cancelled</h2>
    <p style="font-size:14px;line-height:1.6;margin:0 0 14px;">{safe_reason}</p>
    <p style="font-size:12px;line-height:1.55;color:#98A0B3;background:rgba(228,180,101,0.08);border:1px solid rgba(228,180,101,0.22);border-radius:10px;padding:12px;margin:0 0 18px;">{safe_hint}</p>
    <a href="/?ig_auth_error={_quote(str(raw_reason)[:180])}" style="display:inline-block;padding:10px 18px;border-radius:10px;background:#E4B465;color:#0D101B;text-decoration:none;font-weight:700;font-size:14px;">Return to Mehfil Voice Studio</a>
  </div>
</body></html>""",
            status_code=400,
        )

    state_payload = verify_ig_state_token(request.cookies.get(OAUTH_STATE_COOKIE_NAME))
    cookie_state = (state_payload or {}).get("state") or ""
    safe_next = sanitize_redirect_path((state_payload or {}).get("next"))
    if not state or not cookie_state or not _hmac.compare_digest(cookie_state, state):
        raise HTTPException(status_code=403, detail="Invalid or expired Instagram OAuth CSRF state parameter.")

    if not code:
        raise HTTPException(status_code=400, detail="Missing Instagram authorization code.")

    fallback_cb = f"{str(request.base_url).rstrip('/')}/api/auth/instagram/callback"
    try:
        from backend.services.facebook_service import FB_CONN_COOKIE

        res = await asyncio.to_thread(complete_instagram_login, code=code, fallback_redirect_uri=fallback_cb)
        sep = "&" if "?" in safe_next else "?"
        resp = RedirectResponse(url=f"{safe_next}{sep}ig_login=1", status_code=302)
        resp.delete_cookie(OAUTH_STATE_COOKIE_NAME, path="/")
        resp.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=res["session_token"],
            max_age=SESSION_TTL_SECONDS,
            httponly=True,
            samesite="lax",
            secure=_is_https_request(request),
            path="/",
        )
        if res.get("fb_cookie_value"):
            resp.set_cookie(
                key=FB_CONN_COOKIE,
                value=res["fb_cookie_value"],
                max_age=SESSION_TTL_SECONDS,
                httponly=True,
                samesite="lax",
                secure=_is_https_request(request),
                path="/",
            )
        return resp
    except Exception as exc:
        clean_err = redact_sensitive_text(exc)
        safe_msg = _html.escape(clean_err)
        safe_hint = _html.escape(PERSONAL_ACCOUNT_HINT)
        err_resp = HTMLResponse(
            f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Instagram Sign-In Error</title></head>
<body style="font-family:system-ui,sans-serif;background:#080A12;color:#F5EFE4;display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;padding:24px;">
  <div style="max-width:480px;background:#101422;border:1px solid rgba(228,180,101,0.35);border-radius:16px;padding:28px;">
    <h2 style="margin:0 0 10px;color:#F87171;">Could Not Complete Instagram Sign-In</h2>
    <p style="font-size:14px;line-height:1.6;margin:0 0 14px;">{safe_msg}</p>
    <p style="font-size:12px;line-height:1.55;color:#98A0B3;background:rgba(228,180,101,0.08);border:1px solid rgba(228,180,101,0.22);border-radius:10px;padding:12px;margin:0 0 18px;">{safe_hint}</p>
    <a href="/?ig_auth_error={_quote(clean_err[:180])}" style="display:inline-block;padding:10px 18px;border-radius:10px;background:#E4B465;color:#0D101B;text-decoration:none;font-weight:700;font-size:14px;">Return to Studio</a>
  </div>
</body></html>""",
            status_code=400,
        )
        err_resp.delete_cookie(OAUTH_STATE_COOKIE_NAME, path="/")
        return err_resp


async def _extract_signed_request_param(request: Request) -> str:
    content_type = (request.headers.get("content-type") or "").lower()
    body = await request.body()
    if "application/json" in content_type and body:
        try:
            payload = json.loads(body.decode("utf-8"))
            if isinstance(payload, dict) and payload.get("signed_request"):
                return str(payload["signed_request"])
        except Exception:
            pass
    if body:
        from urllib.parse import parse_qs
        parsed = parse_qs(body.decode("utf-8", errors="ignore"))
        if parsed.get("signed_request"):
            return str(parsed["signed_request"][0])
    return str(request.query_params.get("signed_request") or "")


@app.post("/api/auth/instagram/deauthorize")
async def api_instagram_deauthorize(request: Request):
    """Meta Deauthorize Callback: verifies HMAC `signed_request` and revokes stored IG tokens."""
    from backend.services.instagram_service import parse_meta_signed_request
    from backend.services.supabase_service import revoke_creator_token_by_ig_user_id

    signed_req = await _extract_signed_request_param(request)
    try:
        payload = parse_meta_signed_request(signed_req)
    except ValueError as ve:
        raise HTTPException(status_code=403, detail=str(ve))
    except RuntimeError as re_err:
        raise HTTPException(status_code=500, detail=str(re_err))

    ig_user_id = str(payload.get("user_id") or "").strip()
    revoked = await asyncio.to_thread(revoke_creator_token_by_ig_user_id, ig_user_id)
    return {"success": True, "deauthorized": True, "user_id": ig_user_id, "revoked": revoked}


@app.post("/api/auth/instagram/data-deletion")
async def api_instagram_data_deletion(request: Request):
    """
    Meta Data Deletion Request Callback (Mandatory for Live Mode): verifies `signed_request`,
    deletes the creator's Instagram tokens, profile, and post records, and returns `{url, confirmation_code}`.
    """
    import hashlib as _hashlib
    from backend.services.instagram_service import parse_meta_signed_request
    from backend.services.supabase_service import delete_creator_by_ig_user_id

    signed_req = await _extract_signed_request_param(request)
    try:
        payload = parse_meta_signed_request(signed_req)
    except ValueError as ve:
        raise HTTPException(status_code=403, detail=str(ve))
    except RuntimeError as re_err:
        raise HTTPException(status_code=500, detail=str(re_err))

    ig_user_id = str(payload.get("user_id") or "").strip()
    await asyncio.to_thread(delete_creator_by_ig_user_id, ig_user_id)
    confirmation_code = f"mvs_del_{_hashlib.sha256(f'{ig_user_id}:{int(time.time())}'.encode('utf-8')).hexdigest()[:12]}"
    base_url = str(request.base_url).rstrip("/")
    return {
        "url": f"{base_url}/data-deletion-status?code={confirmation_code}",
        "confirmation_code": confirmation_code,
    }


@app.get("/data-deletion-status", response_class=HTMLResponse)
async def serve_data_deletion_status(code: str = Query("")):
    import html as _html

    safe_code = _html.escape(code or "completed")
    return HTMLResponse(
        f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Data Deletion Status • Mehfil Voice Studio</title></head>
<body style="font-family:system-ui,sans-serif;background:#080A12;color:#F5EFE4;padding:40px 20px;margin:0;">
  <main style="max-width:640px;margin:0 auto;background:#101422;border:1px solid rgba(228,180,101,0.3);border-radius:16px;padding:32px;">
    <h1 style="margin:0 0 12px;color:#E4B465;font-size:22px;">Instagram Data Deletion Confirmed</h1>
    <p style="line-height:1.65;color:#F5EFE4;">All stored Instagram tokens, creator profile fields, and post history linked to this request have been deleted from Mehfil Voice Studio.</p>
    <p style="font-family:monospace;background:#0D101B;padding:12px;border-radius:8px;border:1px solid rgba(228,180,101,0.2);">Confirmation Code: <strong>{safe_code}</strong></p>
    <p style="margin-top:20px;"><a href="/" style="color:#E4B465;">← Return to Mehfil Voice Studio</a></p>
  </main>
</body></html>"""
    )


@app.get("/privacy", response_class=HTMLResponse)
@app.get("/privacy-policy", response_class=HTMLResponse)
async def serve_privacy_policy():
    return HTMLResponse(
        """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Privacy Policy • Mehfil Voice Studio</title></head>
<body style="font-family:system-ui,sans-serif;background:#080A12;color:#F5EFE4;padding:40px 20px;margin:0;line-height:1.65;">
  <main style="max-width:760px;margin:0 auto;background:#101422;border:1px solid rgba(228,180,101,0.3);border-radius:16px;padding:32px;">
    <h1 style="margin:0 0 8px;color:#E4B465;font-size:26px;">Privacy Policy — Mehfil Voice Studio</h1>
    <p style="color:#98A0B3;font-size:13px;margin:0 0 24px;">Effective Date: December 15, 2026 • 100% Free Creator Studio</p>
    <h2 style="color:#E4B465;font-size:17px;">1. Instagram Login & Permissions</h2>
    <p>Mehfil Voice Studio is 100% free and does not collect credit cards or payment credentials. When you sign in using <strong>Continue with Instagram</strong>, we request only <code>instagram_business_basic</code> and <code>instagram_business_content_publish</code> to read your Creator/Business profile (@username, avatar, account type) and publish poetry Cards or Reels you explicitly ask to post.</p>
    <h2 style="color:#E4B465;font-size:17px;">2. Server-Side Token Security & Session Cookies</h2>
    <p>Your Instagram User Access Token is stored strictly server-side in access-controlled storage so your browser never receives or stores OAuth tokens. Authentication uses a signed, HTTP-only session cookie (<code>mehfil_session</code>).</p>
    <h2 style="color:#E4B465;font-size:17px;">3. Temporary Cloudflare R2 Media Staging</h2>
    <p>When exporting cards or publishing Reels to Instagram Graph API, rendered PNG/JPG/MP4 files are staged via Cloudflare R2 HTTPS URLs so Meta servers can ingest them securely.</p>
    <h2 style="color:#E4B465;font-size:17px;">4. Revoking Access & Data Deletion</h2>
    <p>You may sign out anytime or remove Mehfil Voice Studio from Instagram Settings → Apps and Websites. Automated Meta deauthorize and data-deletion requests immediately revoke tokens and purge your creator profile and post logs.</p>
    <p style="margin-top:24px;"><a href="/" style="color:#E4B465;">← Back to Mehfil Voice Studio</a> • <a href="/terms" style="color:#E4B465;">Terms of Use</a></p>
  </main>
</body></html>"""
    )


@app.get("/terms", response_class=HTMLResponse)
@app.get("/terms-of-service", response_class=HTMLResponse)
async def serve_terms_of_service():
    return HTMLResponse(
        """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Terms of Use • Mehfil Voice Studio</title></head>
<body style="font-family:system-ui,sans-serif;background:#080A12;color:#F5EFE4;padding:40px 20px;margin:0;line-height:1.65;">
  <main style="max-width:760px;margin:0 auto;background:#101422;border:1px solid rgba(228,180,101,0.3);border-radius:16px;padding:32px;">
    <h1 style="margin:0 0 8px;color:#E4B465;font-size:26px;">Terms of Use — Mehfil Voice Studio</h1>
    <p style="color:#98A0B3;font-size:13px;margin:0 0 24px;">Effective Date: December 15, 2026 • Free Creator Access</p>
    <h2 style="color:#E4B465;font-size:17px;">1. Free Forever Studio & Fair-Use Limits</h2>
    <p>Mehfil Voice Studio is provided free to poets, storytellers, and spoken-word creators. To prevent automated abuse and keep hosting free for everyone, accounts operate within generous 24-hour fair-use limits (50 full-poem previews or recitations and 15 Reel/Card renders per day).</p>
    <h2 style="color:#E4B465;font-size:17px;">2. Creator Ownership & Attribution</h2>
    <p>You retain full rights to your poetry scripts, recitations, cards, and Reels. Optional attribution badges ("Made at mehfilvoicestudio.com") can be toggled ON or OFF freely before export or publish.</p>
    <h2 style="color:#E4B465;font-size:17px;">3. Meta & Instagram Compliance</h2>
    <p>Direct publishing requires a free Instagram Creator or Business account per Meta Platform rules. Creators are responsible for ensuring uploaded imagery, poetry, and captions comply with Instagram Community Guidelines.</p>
    <p style="margin-top:24px;"><a href="/" style="color:#E4B465;">← Back to Mehfil Voice Studio</a> • <a href="/privacy" style="color:#E4B465;">Privacy Policy</a></p>
  </main>
</body></html>"""
    )


@app.post("/api/media/stage-card")
async def api_stage_card_media(req: StageCardRequest, request: Request):
    """
    Normalizes an exported 1080x1920 (9:16) or 1080x1350 (4:5) poetry card,
    strips EXIF/GPS metadata, enforces daily quota + rate limit, and uploads to
    Cloudflare R2 under caller-scoped `users/<opaque_user_hash>/`.
    """
    import uuid
    from backend.services.auth_guard import NO_STORE_HEADERS, is_owner_session
    from backend.services.r2_storage import build_user_r2_key, decode_image_data_url, prepare_branded_card_image, upload_media_bytes
    from backend.services.rate_limit import check_and_consume_daily_quota, check_ip_user_rate_limit
    from backend.services.security_logger import redact_sensitive_text

    creator = await asyncio.to_thread(
        _resolve_creator_session,
        request,
        require_auth_if_oauth_configured=_is_production_auth_enforced(),
    )
    if (os.environ.get("OWNER_ONLY_R2") or "").strip().lower() in ("1", "true", "yes") and not is_owner_session(creator):
        raise HTTPException(status_code=403, detail="Forbidden", headers=NO_STORE_HEADERS)

    ip_ok, retry_after = check_ip_user_rate_limit(
        request, "r2_stage", user_id=creator["profile_id"], max_requests=15, window_seconds=60
    )
    if not ip_ok:
        raise HTTPException(
            status_code=429,
            detail="Too many upload requests. Please wait a moment.",
            headers={**NO_STORE_HEADERS, "Retry-After": str(retry_after)},
        )

    allowed, quota_info = await asyncio.to_thread(check_and_consume_daily_quota, creator["profile_id"], "render")
    if not allowed:
        raise HTTPException(status_code=429, detail=quota_info["message"], headers=NO_STORE_HEADERS)

    apply_badge = _resolve_badge_flag(req.show_brand_badge, req.clean_export)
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
            apply_watermark=apply_badge,
        )
        r2_key = build_user_r2_key(creator["profile_id"], ext=ext)
        fname = Path(r2_key).name
        staged = await asyncio.to_thread(
            upload_media_bytes,
            rendered_bytes,
            key=r2_key,
            content_type=mime,
            public_base_url=str(request.base_url).rstrip("/"),
        )
        return {
            **staged,
            "filename": fname,
            "width": out_w,
            "height": out_h,
            "aspect_ratio": req.aspect_ratio or "9:16",
            "brand_badge_applied": apply_badge,
            "watermarked": apply_badge,
            "free_tier": True,
            "daily_usage": quota_info["quota"],
        }
    except ValueError as ve:
        await _refund_daily_quota_after_failure(creator["profile_id"], "render")
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve))
    except Exception as e:
        await _refund_daily_quota_after_failure(creator["profile_id"], "render")
        raise HTTPException(status_code=500, detail=f"Card staging failed: {redact_sensitive_text(e)}")


@app.post("/api/r2/upload")
@app.post("/api/r2/stage")
async def api_r2_owner_stage(req: StageCardRequest, request: Request):
    """Owner-only R2 staging endpoint (`require_owner` + `assert_same_origin` + EXIF strip)."""
    from backend.services.auth_guard import require_owner
    from backend.services.r2_storage import build_user_r2_key, decode_image_data_url, prepare_branded_card_image, upload_media_bytes
    from backend.services.security_logger import redact_sensitive_text

    owner = await asyncio.to_thread(require_owner, request)
    apply_badge = _resolve_badge_flag(req.show_brand_badge, req.clean_export)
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
            apply_watermark=apply_badge,
        )
        r2_key = build_user_r2_key(owner["profile_id"], ext=ext)
        staged = await asyncio.to_thread(
            upload_media_bytes,
            rendered_bytes,
            key=r2_key,
            content_type=mime,
            public_base_url=str(request.base_url).rstrip("/"),
        )
        return {**staged, "width": out_w, "height": out_h}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"R2 upload failed: {redact_sensitive_text(e)}")


@app.post("/api/instagram/publish")
async def api_instagram_publish(req: InstagramPublishRequest, request: Request):
    """
    Stages media to Cloudflare R2 under caller's `users/<opaque_user_hash>/` prefix
    and publishes directly to caller's authenticated Instagram account with strict
    anti-SSRF & anti-IDOR media URL ownership validation.
    """
    import base64
    from backend.reel_exporter import export_reel_mp4
    from backend.services.auth_guard import NO_STORE_HEADERS, is_owner_session
    from backend.services.instagram_service import publish_to_instagram
    from backend.services.r2_storage import (
        build_user_r2_key,
        decode_image_data_url,
        prepare_branded_card_image,
        upload_media_bytes,
        validate_user_owned_r2_url,
    )
    from backend.services.rate_limit import check_and_consume_daily_quota, check_ip_user_rate_limit, get_daily_usage
    from backend.services.security_logger import redact_sensitive_text
    from backend.services.supabase_service import get_creator_profile

    creator = await asyncio.to_thread(_resolve_creator_session, request, require_auth_if_oauth_configured=True)
    if (os.environ.get("OWNER_ONLY_INSTAGRAM") or "").strip().lower() in ("1", "true", "yes") and not is_owner_session(creator):
        raise HTTPException(status_code=403, detail="Forbidden", headers=NO_STORE_HEADERS)

    ip_ok, retry_after = check_ip_user_rate_limit(
        request, "ig_publish", user_id=creator["profile_id"], max_requests=12, window_seconds=60
    )
    if not ip_ok:
        raise HTTPException(
            status_code=429,
            detail="Too many publish requests. Please wait a moment.",
            headers={**NO_STORE_HEADERS, "Retry-After": str(retry_after)},
        )

    raw_mode = (req.media_type or "").strip().upper()
    slides_urls = [str(u or "").strip() for u in (req.carousel_urls or []) if str(u or "").strip()]
    slides_frames = [str(f or "").strip() for f in (req.carousel_frames or []) if str(f or "").strip()]
    if raw_mode == "CAROUSEL" or len(slides_urls) >= 2 or len(slides_frames) >= 2:
        clean_type = "CAROUSEL"
    elif raw_mode in ("REEL", "REELS", "VIDEO"):
        clean_type = "REELS"
    else:
        clean_type = "CARD"
    is_scheduled = bool((req.scheduled_for or "").strip())

    # Validate Instagram login session token & payload URLs BEFORE consuming daily render quota
    if not is_scheduled:
        full_creator = await asyncio.to_thread(get_creator_profile, creator["profile_id"], include_secrets=True)
        if not full_creator or not full_creator.get("access_token") or not full_creator.get("ig_user_id"):
            raise HTTPException(
                status_code=401,
                detail="Please click 'Continue with Instagram' using a free Instagram Creator or Business account before publishing.",
                headers={**NO_STORE_HEADERS, "X-Mehfil-Auth": "required"},
            )

    apply_badge = _resolve_badge_flag(req.show_brand_badge, req.clean_export)
    media_url = (req.media_url or "").strip()
    if media_url:
        ok_m, st_m, reason_m = validate_user_owned_r2_url(media_url, user_id=creator["profile_id"], allow_local_offline=False)
        if not ok_m:
            raise HTTPException(status_code=st_m, detail=reason_m, headers=NO_STORE_HEADERS)

    for s_url in slides_urls:
        ok_s, st_s, reason_s = validate_user_owned_r2_url(s_url, user_id=creator["profile_id"], allow_local_offline=False)
        if not ok_s:
            raise HTTPException(status_code=st_s, detail=reason_s, headers=NO_STORE_HEADERS)

    cover_url = (req.coverUrl or req.cover_url or "").strip()
    if cover_url:
        ok_c, st_c, reason_c = validate_user_owned_r2_url(cover_url, user_id=creator["profile_id"], allow_local_offline=False)
        if not ok_c:
            raise HTTPException(status_code=st_c, detail=reason_c, headers=NO_STORE_HEADERS)

    if media_url or len(slides_urls) >= 2:
        # Already rendered & quota-checked via /api/export/reel or /api/media/stage-card
        quota_now = await asyncio.to_thread(get_daily_usage, creator["profile_id"])
        quota_info = {"allowed": True, "quota": quota_now, "message": "OK"}
    else:
        allowed, quota_info = await asyncio.to_thread(check_and_consume_daily_quota, creator["profile_id"], "render")
        if not allowed:
            raise HTTPException(status_code=429, detail=quota_info["message"], headers=NO_STORE_HEADERS)

    try:
        if clean_type == "CAROUSEL" and len(slides_urls) < 2:
            if len(slides_frames) < 2:
                raise ValueError("Instagram Carousel requires at least 2 staged slide URLs or frames.")
            staged_slides: List[str] = []
            for frame_b64 in slides_frames[:10]:
                raw_s = decode_image_data_url(frame_b64)
                jpg_bytes, _, _ = await asyncio.to_thread(
                    prepare_branded_card_image,
                    raw_s,
                    aspect_ratio="4:5",
                    output_format="JPEG",
                    apply_watermark=apply_badge,
                )
                staged_s = await asyncio.to_thread(
                    upload_media_bytes,
                    jpg_bytes,
                    key=build_user_r2_key(creator["profile_id"], ext="jpg"),
                    content_type="image/jpeg",
                    public_base_url=str(request.base_url).rstrip("/"),
                )
                staged_slides.append(staged_s["url"])
            slides_urls = staged_slides
            media_url = slides_urls[0]

        if clean_type != "CAROUSEL" and not media_url:
            if not (req.frame_data_url or "").strip():
                raise ValueError("Provide either media_url or frame_data_url to publish.")
            if clean_type == "REELS":
                if not (req.audio_url or "").strip():
                    raise ValueError("audio_url is required to render and publish an Instagram Reel MP4.")
                frame_to_render = req.frame_data_url
                raw_img = decode_image_data_url(req.frame_data_url)
                branded_png, _, _ = await asyncio.to_thread(
                    prepare_branded_card_image,
                    raw_img,
                    aspect_ratio="9:16",
                    output_format="PNG",
                    apply_watermark=apply_badge,
                )
                frame_to_render = "data:image/png;base64," + base64.b64encode(branded_png).decode("ascii")
                reel_res = await asyncio.to_thread(
                    export_reel_mp4,
                    frame_data_url=frame_to_render,
                    audio_url=req.audio_url,
                    accent_color=req.accent_color or "#9A3412",
                    include_waveform=True if req.include_waveform is None else bool(req.include_waveform),
                    seamless_loop=bool(req.seamless_loop),
                    owner_user_id=creator["profile_id"],
                )
                rel_name = Path(reel_res["reel_url"].split("?")[0]).name
                mp4_path = OUTPUT_STATIC_DIR / rel_name
                staged = await asyncio.to_thread(
                    upload_media_bytes,
                    mp4_path.read_bytes(),
                    key=build_user_r2_key(creator["profile_id"], ext="mp4", filename=rel_name),
                    content_type="video/mp4",
                    public_base_url=str(request.base_url).rstrip("/"),
                )
                media_url = staged["url"]
                cover_local = reel_res.get("cover_local_url") or ""
                if not cover_url and cover_local:
                    cover_rel = Path(cover_local.split("?")[0]).name
                    cover_path = OUTPUT_STATIC_DIR / cover_rel
                    if cover_path.exists():
                        staged_cover = await asyncio.to_thread(
                            upload_media_bytes,
                            cover_path.read_bytes(),
                            key=build_user_r2_key(creator["profile_id"], ext="jpg", filename=cover_rel),
                            content_type="image/jpeg",
                            public_base_url=str(request.base_url).rstrip("/"),
                        )
                        cover_url = staged_cover["url"]
            else:
                raw_img = decode_image_data_url(req.frame_data_url)
                jpg_bytes, w, h = await asyncio.to_thread(
                    prepare_branded_card_image,
                    raw_img,
                    aspect_ratio=req.aspect_ratio or "4:5",
                    output_format="JPEG",
                    apply_watermark=apply_badge,
                )
                staged = await asyncio.to_thread(
                    upload_media_bytes,
                    jpg_bytes,
                    key=build_user_r2_key(creator["profile_id"], ext="jpg"),
                    content_type="image/jpeg",
                    public_base_url=str(request.base_url).rstrip("/"),
                )
                media_url = staged["url"]

        if clean_type == "REELS" and not cover_url and (req.frame_data_url or "").strip():
            raw_cover = decode_image_data_url(req.frame_data_url)
            cover_bytes, _, _ = await asyncio.to_thread(
                prepare_branded_card_image,
                raw_cover,
                aspect_ratio="9:16",
                output_format="JPEG",
                apply_watermark=apply_badge,
            )
            staged_cover = await asyncio.to_thread(
                upload_media_bytes,
                cover_bytes,
                key=build_user_r2_key(creator["profile_id"], ext="jpg"),
                content_type="image/jpeg",
                public_base_url=str(request.base_url).rstrip("/"),
            )
            cover_url = staged_cover["url"]

        challenge_meta = (
            {"follower_handle": (req.follower_handle or "").strip(), "challenge_word": (req.challenge_word or "").strip()}
            if ((req.follower_handle or "").strip() or (req.challenge_word or "").strip())
            else {}
        )
        pub_res = await publish_to_instagram(
            profile_id=creator["profile_id"],
            media_type=clean_type,
            media_url=media_url or (slides_urls[0] if slides_urls else ""),
            cover_url=cover_url if clean_type == "REELS" else "",
            carousel_urls=slides_urls if clean_type == "CAROUSEL" else None,
            caption=req.caption,
            hashtags=req.hashtags or "",
            script_text=req.script_text or "",
            title=req.title or "",
            scheduled_for=req.scheduled_for or None,
            bucket=req.bucket or "",
            challenge_meta=challenge_meta,
        )
        pub_res["media_url"] = media_url
        if clean_type == "REELS":
            pub_res["cover_url"] = cover_url
            pub_res["coverUrl"] = cover_url
        pub_res["brand_badge_applied"] = apply_badge
        pub_res["watermarked"] = apply_badge
        pub_res["free_tier"] = True
        pub_res["daily_usage"] = quota_info["quota"]
        return pub_res
    except PermissionError as pe:
        raise HTTPException(status_code=403, detail=str(pe), headers=NO_STORE_HEADERS)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve))
    except FileNotFoundError as fnf:
        raise HTTPException(status_code=404, detail=redact_sensitive_text(fnf))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Instagram publish failed: {redact_sensitive_text(exc)}")


# ==============================================================================
# YouTube Shorts OAuth + Resumable Upload Routes (Google OAuth 2.0 + PKCE + AES-GCM)
# ==============================================================================

@app.api_route("/api/auth/youtube/login", methods=["GET", "HEAD"])
async def api_youtube_login(request: Request, next: Optional[str] = Query("/")):
    """
    Generates cryptographically random CSRF `state` + PKCE S256 verifier/challenge,
    seals them in an AES-256-GCM HttpOnly cookie, and redirects to Google OAuth consent.
    """
    from backend.services.auth_guard import get_session, sanitize_redirect_path
    from backend.services.instagram_service import generate_oauth_state
    from backend.services.rate_limit import check_ip_user_rate_limit
    from backend.services.youtube_service import (
        YT_STATE_COOKIE_NAME,
        build_youtube_login_url,
        create_youtube_state_token,
        generate_pkce_pair,
    )

    ip_ok, retry_after = check_ip_user_rate_limit(request, "yt_login", max_requests=30, window_seconds=60)
    if not ip_ok:
        raise HTTPException(status_code=429, detail="Too many login attempts.", headers={"Retry-After": str(retry_after)})

    state = generate_oauth_state()
    safe_next = sanitize_redirect_path(next)
    code_verifier, code_challenge = generate_pkce_pair()
    creator = await asyncio.to_thread(get_session, request, allow_yt_session=False, allow_local_fallback=False)
    fallback_cb = f"{str(request.base_url).rstrip('/')}/api/auth/youtube/callback"
    try:
        oauth_url = build_youtube_login_url(
            state=state,
            fallback_redirect_uri=fallback_cb,
            code_challenge=code_challenge,
        )
    except RuntimeError as re_err:
        raise HTTPException(status_code=400, detail=str(re_err))

    resp = RedirectResponse(url=oauth_url, status_code=302)
    resp.set_cookie(
        key=YT_STATE_COOKIE_NAME,
        value=create_youtube_state_token(
            state,
            safe_next,
            code_verifier=code_verifier,
            profile_id=(creator or {}).get("profile_id"),
        ),
        max_age=600,
        httponly=True,
        samesite="lax",
        secure=_is_https_request(request),
        path="/",
    )
    return resp


@app.get("/api/auth/youtube/callback")
async def api_youtube_callback(
    request: Request,
    code: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
    error: Optional[str] = Query(None),
):
    """
    Validates CSRF `state` + PKCE `code_verifier`, handles `?error=access_denied`,
    exchanges code at oauth2.googleapis.com/token, stores AES-256-GCM encrypted
    HttpOnly cookie & DB record scoped to caller's verified session, and redirects cleanly.
    """
    import hmac as _hmac
    from urllib.parse import quote as _quote
    from backend.services.auth_guard import get_session, sanitize_redirect_path
    from backend.services.security_logger import redact_sensitive_text
    from backend.services.youtube_service import (
        YT_COOKIE_TTL_SECONDS,
        YT_STATE_COOKIE_NAME,
        YT_TOKEN_COOKIE_NAME,
        complete_youtube_login,
        resolve_youtube_connection,
        verify_youtube_state_token,
    )

    state_payload = verify_youtube_state_token(request.cookies.get(YT_STATE_COOKIE_NAME))
    next_path = sanitize_redirect_path((state_payload or {}).get("next"))
    sep = "&" if "?" in next_path else "?"

    if error:
        resp = RedirectResponse(url=f"{next_path}{sep}yt_error={_quote(str(error)[:120])}", status_code=302)
        resp.delete_cookie(YT_STATE_COOKIE_NAME, path="/")
        return resp

    expected_state = (state_payload or {}).get("state") or ""
    if not state or not expected_state or not _hmac.compare_digest(expected_state, state):
        raise HTTPException(status_code=403, detail="Invalid or expired YouTube OAuth CSRF state parameter.")

    if not code:
        raise HTTPException(status_code=400, detail="Missing Google authorization code.")

    creator = await asyncio.to_thread(
        get_session,
        request,
        allow_yt_session=False,
        allow_local_fallback=False,
    )
    bound_pid = (creator or {}).get("profile_id") or ((state_payload or {}).get("profile_id") or None)
    existing_conn = await asyncio.to_thread(
        resolve_youtube_connection,
        cookie_value=request.cookies.get(YT_TOKEN_COOKIE_NAME) or "",
        profile_id=bound_pid,
    )
    fallback_cb = f"{str(request.base_url).rstrip('/')}/api/auth/youtube/callback"
    try:
        res = await asyncio.to_thread(
            complete_youtube_login,
            code=code,
            fallback_redirect_uri=fallback_cb,
            code_verifier=(state_payload or {}).get("code_verifier") or "",
            existing_connection=existing_conn,
            profile_id=bound_pid,
        )
        resp = RedirectResponse(url=f"{next_path}{sep}yt_connected=1", status_code=302)
        resp.delete_cookie(YT_STATE_COOKIE_NAME, path="/")
        resp.set_cookie(
            key=YT_TOKEN_COOKIE_NAME,
            value=res["sealed_cookie"],
            max_age=YT_COOKIE_TTL_SECONDS,
            httponly=True,
            samesite="lax",
            secure=_is_https_request(request),
            path="/",
        )
        return resp
    except Exception as exc:
        clean_err = redact_sensitive_text(exc)
        resp = RedirectResponse(url=f"{next_path}{sep}yt_error={_quote(clean_err[:180])}", status_code=302)
        resp.delete_cookie(YT_STATE_COOKIE_NAME, path="/")
        return resp


@app.api_route("/api/auth/youtube/status", methods=["GET", "HEAD"])
async def api_youtube_status(request: Request):
    """Returns `{ connected, channelTitle?, channelId?, thumbnailUrl? }` without exposing raw tokens."""
    from backend.services.auth_guard import get_session
    from backend.services.youtube_service import (
        YT_TOKEN_COOKIE_NAME,
        resolve_youtube_connection,
        sanitize_youtube_status,
    )

    creator = await asyncio.to_thread(get_session, request, allow_yt_session=False, allow_local_fallback=False)
    conn = await asyncio.to_thread(
        resolve_youtube_connection,
        cookie_value=request.cookies.get(YT_TOKEN_COOKIE_NAME) or "",
        profile_id=(creator or {}).get("profile_id"),
    )
    status_payload = sanitize_youtube_status(conn)
    return {"success": True, **status_payload}


@app.post("/api/auth/youtube/disconnect")
async def api_youtube_disconnect(request: Request):
    """Revokes YouTube token best-effort and clears encrypted cookie + server storage."""
    from fastapi.responses import JSONResponse
    from backend.services.auth_guard import NO_STORE_HEADERS, get_session
    from backend.services.youtube_service import (
        YT_STATE_COOKIE_NAME,
        YT_TOKEN_COOKIE_NAME,
        disconnect_youtube_connection,
        resolve_youtube_connection,
    )

    creator = await asyncio.to_thread(get_session, request, allow_yt_session=False, allow_local_fallback=False)
    conn = await asyncio.to_thread(
        resolve_youtube_connection,
        cookie_value=request.cookies.get(YT_TOKEN_COOKIE_NAME) or "",
        profile_id=(creator or {}).get("profile_id"),
    )
    await asyncio.to_thread(
        disconnect_youtube_connection,
        conn,
        profile_id=(creator or {}).get("profile_id"),
    )
    resp = JSONResponse({"success": True, "connected": False}, headers=NO_STORE_HEADERS)
    resp.delete_cookie(YT_TOKEN_COOKIE_NAME, path="/")
    resp.delete_cookie(YT_STATE_COOKIE_NAME, path="/")
    return resp


@app.post("/api/youtube/publish")
async def api_youtube_publish(req: YouTubePublishRequest, request: Request):
    """
    Uploads caller's staged Cloudflare R2 9:16 MP4 directly to YouTube Shorts
    with strict authenticated session, per-user R2 anti-IDOR check, and rate limiting.
    """
    from fastapi.responses import JSONResponse
    from backend.services.auth_guard import NO_STORE_HEADERS, is_owner_session, require_auth
    from backend.services.rate_limit import check_ip_user_rate_limit
    from backend.services.security_logger import redact_sensitive_text
    from backend.services.youtube_service import (
        YT_COOKIE_TTL_SECONDS,
        YT_TOKEN_COOKIE_NAME,
        YouTubeAuthError,
        publish_youtube_short,
        resolve_youtube_connection,
        seal_youtube_connection,
    )

    creator = await asyncio.to_thread(require_auth, request, allow_yt_session=True, allow_local_fallback_in_dev=False)
    if (os.environ.get("OWNER_ONLY_YOUTUBE") or "").strip().lower() in ("1", "true", "yes") and not is_owner_session(creator):
        raise HTTPException(status_code=403, detail="Forbidden", headers=NO_STORE_HEADERS)

    ip_ok, retry_after = check_ip_user_rate_limit(
        request, "yt_publish", user_id=creator["profile_id"], max_requests=12, window_seconds=60
    )
    if not ip_ok:
        raise HTTPException(
            status_code=429,
            detail="Too many YouTube publish requests. Please wait a moment.",
            headers={**NO_STORE_HEADERS, "Retry-After": str(retry_after)},
        )

    ig_pid = None if str(creator["profile_id"]).startswith("yt_") else creator["profile_id"]
    conn = await asyncio.to_thread(
        resolve_youtube_connection,
        cookie_value=request.cookies.get(YT_TOKEN_COOKIE_NAME) or "",
        profile_id=ig_pid,
    )
    if not conn:
        raise HTTPException(
            status_code=401,
            detail="Please connect your YouTube channel before publishing a Short (REAUTH_REQUIRED).",
            headers={**NO_STORE_HEADERS, "X-Mehfil-YouTube-Auth": "REAUTH_REQUIRED"},
        )

    video_url = (req.videoUrl or req.video_url or "").strip()
    privacy = (req.privacyStatus or req.privacy_status or "public").strip().lower()
    if privacy not in ("public", "unlisted", "private"):
        privacy = "public"
    video_fmt = "long_form" if (req.video_format or req.format or "shorts").strip().lower() == "long_form" else "shorts"
    challenge_meta = (
        {"follower_handle": (req.follower_handle or "").strip(), "challenge_word": (req.challenge_word or "").strip()}
        if ((req.follower_handle or "").strip() or (req.challenge_word or "").strip())
        else {}
    )

    try:
        pub_res = await asyncio.to_thread(
            publish_youtube_short,
            connection=conn,
            video_url=video_url,
            title=req.title or "",
            description=req.description or "",
            tags=req.tags,
            privacy_status=privacy,
            profile_id=ig_pid,
            owner_user_id=creator["profile_id"],
            script_text=req.script_text or "",
            video_format=video_fmt,
            chapters=req.chapters,
            bucket=req.bucket or "",
            challenge_meta=challenge_meta,
        )
        updated_conn = pub_res.pop("updated_connection", None)
        token_refreshed = bool(pub_res.pop("token_refreshed", False))
        resp = JSONResponse(pub_res, headers=NO_STORE_HEADERS)
        if token_refreshed and updated_conn:
            resp.set_cookie(
                key=YT_TOKEN_COOKIE_NAME,
                value=seal_youtube_connection(updated_conn),
                max_age=YT_COOKIE_TTL_SECONDS,
                httponly=True,
                samesite="lax",
                secure=_is_https_request(request),
                path="/",
            )
        return resp
    except YouTubeAuthError as auth_err:
        return JSONResponse(
            status_code=401,
            content={"ok": False, "success": False, "code": auth_err.code, "detail": redact_sensitive_text(auth_err.message)},
            headers={**NO_STORE_HEADERS, "X-Mehfil-YouTube-Auth": auth_err.code},
        )
    except PermissionError as pe:
        raise HTTPException(status_code=403, detail=str(pe), headers=NO_STORE_HEADERS)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"YouTube Shorts publish failed: {redact_sensitive_text(exc)}")


# ==============================================================================
# Owner-Only WhatsApp Channel Auto-Publishing Routes (Whapi.Cloud @newsletter)
# ==============================================================================

@app.api_route("/api/whatsapp/status", methods=["GET", "HEAD"])
async def api_whatsapp_status(request: Request):
    """
    Strictly Owner-Only WhatsApp status check.
    Returns 401/403 with `{configured: false, authorized: false}` (never leaking JID/instance/token)
    for anyone except verified owner sessions.
    """
    from fastapi.responses import JSONResponse
    from backend.services.auth_guard import NO_STORE_HEADERS, get_session, is_owner_session
    from backend.services.whatsapp_service import check_whatsapp_status

    sess = await asyncio.to_thread(get_session, request, allow_yt_session=False, allow_local_fallback=False)
    if not sess:
        return JSONResponse(
            status_code=401,
            content={"configured": False, "authorized": False, "connected": False, "error": "Authentication required", "detail": "Authentication required"},
            headers={**NO_STORE_HEADERS, "X-Mehfil-Auth": "required"},
        )
    if not is_owner_session(sess):
        return JSONResponse(
            status_code=403,
            content={"configured": False, "authorized": False, "connected": False, "error": "Forbidden", "detail": "Forbidden"},
            headers=NO_STORE_HEADERS,
        )

    status_payload = await asyncio.to_thread(check_whatsapp_status)
    return JSONResponse(status_payload, headers=NO_STORE_HEADERS)


@app.post("/api/whatsapp/publish")
async def api_whatsapp_publish(req: WhatsAppPublishRequest, request: Request):
    """
    Owner-Only WhatsApp Channel broadcast: requires verified owner allowlist,
    validates owner-owned R2 URL (< 16 MB), and never exposes JID/instanceId/token.
    """
    from fastapi.responses import JSONResponse
    from backend.services.auth_guard import NO_STORE_HEADERS, require_owner
    from backend.services.rate_limit import check_ip_user_rate_limit
    from backend.services.security_logger import redact_sensitive_text
    from backend.services.whatsapp_service import (
        WhatsAppConfigError,
        WhatsAppGatewayError,
        WhatsAppRateLimitError,
        publish_whatsapp_channel_growth,
        publish_whatsapp_channel_video,
    )

    owner = await asyncio.to_thread(require_owner, request)
    ip_ok, retry_after = check_ip_user_rate_limit(
        request, "wa_publish", user_id=owner["profile_id"], max_requests=12, window_seconds=60
    )
    if not ip_ok:
        raise HTTPException(
            status_code=429,
            detail="Too many WhatsApp publish requests.",
            headers={**NO_STORE_HEADERS, "Retry-After": str(retry_after)},
        )

    video_url = (req.videoUrl or req.video_url or "").strip()
    image_url = (req.imageUrl or req.image_url or "").strip()
    b_fmt = (req.broadcastFormat or req.broadcast_format or "video_only").strip().lower()
    s_text = (req.statusText or req.status_text or "").strip()
    challenge_meta = (
        {"follower_handle": (req.follower_handle or "").strip(), "challenge_word": (req.challenge_word or "").strip()}
        if ((req.follower_handle or "").strip() or (req.challenge_word or "").strip())
        else {}
    )

    try:
        if b_fmt == "video_only" and not s_text:
            pub_res = await asyncio.to_thread(
                publish_whatsapp_channel_video,
                video_url=video_url,
                caption=req.caption or "",
                profile_id=owner["profile_id"],
                script_text=req.script_text or "",
                title=req.title or "",
            )
        else:
            pub_res = await asyncio.to_thread(
                publish_whatsapp_channel_growth,
                broadcast_format=b_fmt,
                video_url=video_url,
                image_url=image_url,
                caption=req.caption or "",
                status_text=s_text,
                profile_id=owner["profile_id"],
                script_text=req.script_text or "",
                title=req.title or "",
                bucket=req.bucket or "",
                challenge_meta=challenge_meta,
            )
        return JSONResponse(pub_res, headers=NO_STORE_HEADERS)
    except WhatsAppConfigError as cfg_err:
        return JSONResponse(
            status_code=503,
            content={"ok": False, "success": False, "code": "NOT_CONFIGURED", "detail": redact_sensitive_text(cfg_err)},
            headers=NO_STORE_HEADERS,
        )
    except WhatsAppRateLimitError as rl_err:
        headers = {**NO_STORE_HEADERS, **({"Retry-After": str(rl_err.retry_after)} if rl_err.retry_after else {})}
        return JSONResponse(
            status_code=429,
            content={"ok": False, "success": False, "code": "RATE_LIMITED", "detail": redact_sensitive_text(rl_err)},
            headers=headers,
        )
    except WhatsAppGatewayError as gw_err:
        return JSONResponse(
            status_code=gw_err.status_code,
            content={"ok": False, "success": False, "code": "GATEWAY_ERROR", "detail": redact_sensitive_text(gw_err)},
            headers=NO_STORE_HEADERS,
        )
    except PermissionError as pe:
        raise HTTPException(status_code=403, detail=str(pe), headers=NO_STORE_HEADERS)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"WhatsApp publish failed: {redact_sensitive_text(exc)}")


@app.get("/api/posts")
async def api_list_posts(request: Request):
    from backend.services.auth_guard import NO_STORE_HEADERS, is_production_auth_enforced
    from backend.services.supabase_service import list_posts

    creator = await asyncio.to_thread(
        _resolve_creator_session,
        request,
        require_auth_if_oauth_configured=is_production_auth_enforced(),
        allow_local_fallback=False,
    )
    if not creator:
        return {"success": True, "posts": []}
    posts = await asyncio.to_thread(list_posts, creator["profile_id"], limit=25)
    return {"success": True, "posts": posts}


@app.api_route("/api/content/starter-scripts", methods=["GET", "HEAD"])
async def api_starter_scripts():
    from backend.services.poetry_studio import list_starter_scripts

    scripts = list_starter_scripts()
    return {"success": True, "count": len(scripts), "scripts": scripts}


@app.api_route("/api/growth/metadata", methods=["GET", "HEAD"])
async def api_growth_metadata():
    from backend.services.growth_engine import get_bucket_metadata
    return {"success": True, **get_bucket_metadata()}


@app.post("/api/content/generate-caption")
async def api_content_generate_caption(req: ContentCaptionRequest):
    try:
        from backend.services.poetry_studio import generate_mehfil_caption_pack

        return generate_mehfil_caption_pack(
            script_text=req.script,
            emotion=req.emotion or "neutral",
            voice_name=req.voice_name or "",
            poet_handle=req.poet_handle or "",
            preset=req.preset or "late_night",
            script_mode=req.script_mode,
            bucket=req.bucket or "raat_ke_alfaaz",
            follower_handle=req.follower_handle or "",
            challenge_word=req.challenge_word or "",
            growth_cta=req.growth_cta or "",
            include_whatsapp_funnel=bool(req.include_whatsapp_funnel),
            title=req.title or "",
            video_format=req.video_format or "shorts",
            chapters=req.chapters,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Caption generation failed: {str(e)}")


@app.get("/api/facebook/status")
async def api_facebook_status(request: Request):
    """Owner-only Facebook Page status check (`require_owner` + `NO_STORE_HEADERS`)."""
    from fastapi.responses import JSONResponse
    from backend.services.auth_guard import NO_STORE_HEADERS, require_owner
    from backend.services.facebook_service import (
        FB_CONN_COOKIE,
        resolve_facebook_page_connection,
        sanitize_facebook_status,
    )

    owner = await asyncio.to_thread(require_owner, request)
    conn = await asyncio.to_thread(
        resolve_facebook_page_connection,
        profile_id=owner["profile_id"],
        cookie_val=request.cookies.get(FB_CONN_COOKIE) or "",
    )
    return JSONResponse(sanitize_facebook_status(conn), headers=NO_STORE_HEADERS)


@app.post("/api/facebook/publish")
async def api_facebook_publish(req: FacebookPublishRequest, request: Request):
    """Owner-only Facebook Page publish (`PHOTO` 1:1 card or `REELS` 9:16 MP4) with `NO_STORE_HEADERS`."""
    from fastapi.responses import JSONResponse
    from backend.services.auth_guard import NO_STORE_HEADERS, require_owner
    from backend.services.facebook_service import FB_CONN_COOKIE, publish_to_facebook_page
    from backend.services.rate_limit import check_ip_user_rate_limit
    from backend.services.security_logger import redact_sensitive_text

    owner = await asyncio.to_thread(require_owner, request)
    ip_ok, retry_after = check_ip_user_rate_limit(
        request, "fb_publish", user_id=owner["profile_id"], max_requests=12, window_seconds=60
    )
    if not ip_ok:
        raise HTTPException(
            status_code=429,
            detail="Too many Facebook publish requests.",
            headers={**NO_STORE_HEADERS, "Retry-After": str(retry_after)},
        )

    media_url = (req.mediaUrl or req.media_url or "").strip()
    challenge_meta = (
        {"follower_handle": (req.follower_handle or "").strip(), "challenge_word": (req.challenge_word or "").strip()}
        if ((req.follower_handle or "").strip() or (req.challenge_word or "").strip())
        else {}
    )
    try:
        res = await publish_to_facebook_page(
            profile_id=owner["profile_id"],
            media_type=req.media_type or "PHOTO",
            media_url=media_url,
            caption=req.caption or "",
            title=req.title or "",
            script_text=req.script_text or "",
            cookie_val=request.cookies.get(FB_CONN_COOKIE) or "",
            bucket=req.bucket or "",
            challenge_meta=challenge_meta,
        )
        return JSONResponse(res, headers=NO_STORE_HEADERS)
    except PermissionError as pe:
        raise HTTPException(status_code=403, detail=redact_sensitive_text(pe), headers=NO_STORE_HEADERS)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve), headers=NO_STORE_HEADERS)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Facebook Page publish failed: {redact_sensitive_text(exc)}", headers=NO_STORE_HEADERS)


@app.get("/api/scripts")
async def api_list_saved_scripts(request: Request, bucket: Optional[str] = Query(None)):
    from fastapi.responses import JSONResponse
    from backend.services.auth_guard import NO_STORE_HEADERS, is_production_auth_enforced
    from backend.services.supabase_service import list_saved_scripts

    creator = await asyncio.to_thread(
        _resolve_creator_session,
        request,
        require_auth_if_oauth_configured=is_production_auth_enforced(),
    )
    scripts = await asyncio.to_thread(list_saved_scripts, creator["profile_id"], bucket=bucket)
    return JSONResponse({"success": True, "scripts": scripts}, headers=NO_STORE_HEADERS)


@app.post("/api/scripts")
async def api_save_script(req: SavedScriptRequest, request: Request):
    from fastapi.responses import JSONResponse
    from backend.services.auth_guard import NO_STORE_HEADERS, is_production_auth_enforced
    from backend.services.growth_engine import normalize_bucket
    from backend.services.supabase_service import save_script_record

    creator = await asyncio.to_thread(
        _resolve_creator_session,
        request,
        require_auth_if_oauth_configured=is_production_auth_enforced(),
    )
    try:
        saved = await asyncio.to_thread(
            save_script_record,
            user_id=creator["profile_id"],
            script_id=req.id,
            title=req.title or "",
            script_text=req.script_text,
            bucket=normalize_bucket(req.bucket),
            follower_handle=req.follower_handle or "",
            challenge_word=req.challenge_word or "",
            audio_url=req.audio_url or "",
            voice_id=req.voice_id or "",
            emotion=req.emotion or "",
            soundscape_id=req.soundscape_id or "",
            duration_sec=req.duration_sec or 0.0,
        )
        return JSONResponse({"success": True, "script": saved}, headers=NO_STORE_HEADERS)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve), headers=NO_STORE_HEADERS)


@app.delete("/api/scripts/{script_id}")
async def api_delete_saved_script(script_id: str, request: Request):
    from fastapi.responses import JSONResponse
    from backend.services.auth_guard import NO_STORE_HEADERS, is_production_auth_enforced
    from backend.services.supabase_service import delete_script_record

    creator = await asyncio.to_thread(
        _resolve_creator_session,
        request,
        require_auth_if_oauth_configured=is_production_auth_enforced(),
    )
    deleted = await asyncio.to_thread(delete_script_record, creator["profile_id"], script_id)
    return JSONResponse({"success": True, "deleted": deleted}, headers=NO_STORE_HEADERS)


@app.post("/api/compilations/export")
async def api_export_compilation(req: CompilationExportRequest, request: Request):
    """Owner-only 16:9 Horizontal YouTube Shayari Compilation exporter (`require_owner` + `NO_STORE_HEADERS`)."""
    from fastapi.responses import JSONResponse
    from backend.compilation_builder import export_compilation_mp4
    from backend.services.auth_guard import NO_STORE_HEADERS, require_owner
    from backend.services.r2_storage import build_user_r2_key, is_r2_configured, upload_media_bytes
    from backend.services.rate_limit import check_ip_user_rate_limit
    from backend.services.security_logger import redact_sensitive_text

    owner = await asyncio.to_thread(require_owner, request)
    ip_ok, retry_after = check_ip_user_rate_limit(
        request, "compilation", user_id=owner["profile_id"], max_requests=6, window_seconds=60
    )
    if not ip_ok:
        raise HTTPException(
            status_code=429,
            detail="Too many compilation requests. Please wait a moment.",
            headers={**NO_STORE_HEADERS, "Retry-After": str(retry_after)},
        )

    track_dicts = [t.model_dump() for t in (req.tracks or [])]
    try:
        res = await asyncio.to_thread(
            export_compilation_mp4,
            tracks=track_dicts,
            compilation_title=req.title or "Mehfil Midnight Shayari Compilation",
            bg_preset=req.bg_preset or "rain_parchment",
            custom_bg_data_url=req.custom_bg_data_url or "",
            soundscape_id=req.soundscape_id or "none",
            bgm_volume=float(req.bgm_volume if req.bgm_volume is not None else 0.16),
            pause_ms=int(req.pause_ms if req.pause_ms is not None else 2800),
            owner_user_id=owner["profile_id"],
        )
        if req.upload_to_r2 or is_r2_configured():
            rel_name = Path(res["compilation_url"].split("?")[0]).name
            mp4_path = OUTPUT_STATIC_DIR / rel_name
            if mp4_path.exists():
                key = build_user_r2_key(owner["profile_id"], ext="mp4", filename=rel_name)
                staged = await asyncio.to_thread(
                    upload_media_bytes,
                    mp4_path.read_bytes(),
                    key=key,
                    content_type="video/mp4",
                    public_base_url=str(request.base_url).rstrip("/"),
                )
                res["r2_url"] = staged["url"]
                if staged.get("public_https_ready") and staged.get("url"):
                    res["compilation_url"] = staged["url"]
        return JSONResponse(res, headers=NO_STORE_HEADERS)
    except PermissionError as pe:
        raise HTTPException(status_code=403, detail=redact_sensitive_text(pe), headers=NO_STORE_HEADERS)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve), headers=NO_STORE_HEADERS)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Compilation export failed: {redact_sensitive_text(exc)}", headers=NO_STORE_HEADERS)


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


@app.post("/api/ime/spellcheck")
async def api_ime_spellcheck(req: SpellcheckWordRequest):
    """Returns close word-level Hindi/Urdu spellings from the studio poetry lexicon."""
    from backend.ime_predictor import suggest_spelling_corrections
    return suggest_spelling_corrections(req.word, script=req.script or "hi")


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


@app.api_route("/api/ime/lexicon-bundle", methods=["GET", "HEAD"])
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
async def download_file(
    filename: str,
    request: Request,
    name: Optional[str] = Query(None, description="Optional clean download filename"),
):
    """Provides a one-click download with proper attachment headers (and R2 serverless fallback) for MP3/MP4/PNG."""
    safe_filename = Path(filename).name
    output_cand = OUTPUT_STATIC_DIR / safe_filename
    file_path = output_cand if output_cand.is_file() else (EXPORTS_DIR / safe_filename)

    ext = Path(safe_filename).suffix.lower()
    if ext == ".mp4":
        media_type = "video/mp4"
        default_name = "mehfil_reel.mp4"
        r2_prefix = "reels"
    elif ext in (".png", ".jpg", ".jpeg"):
        media_type = "image/jpeg" if ext in (".jpg", ".jpeg") else "image/png"
        default_name = f"mehfil_post{ext}"
        r2_prefix = "cards"
    else:
        media_type = "audio/mpeg"
        default_name = "shayari_voiceover.mp3"
        r2_prefix = "audio"

    out_name = Path(name).name if name else default_name
    out_name = re.sub(r"[^a-zA-Z0-9._\-]", "_", out_name) or default_name

    from backend.services.auth_guard import get_session, is_production_auth_enforced
    from backend.services.r2_storage import is_allowed_staged_media_url, is_r2_configured, opaque_user_hash

    creator = await asyncio.to_thread(
        get_session,
        request,
        allow_yt_session=True,
        allow_local_fallback=not is_production_auth_enforced(),
    )
    if is_production_auth_enforced() and not creator:
        raise HTTPException(status_code=401, detail="Authentication required to download media.")

    if file_path.is_file():
        if file_path.stat().st_size <= 3_800_000:
            return FileResponse(path=str(file_path), media_type=media_type, filename=out_name)

    # Stateless serverless fallback: serve cleanly ONLY from caller-owned Cloudflare R2 prefix `users/<opaque_user_hash>/`
    if is_r2_configured() and creator and creator.get("profile_id"):
        import requests as _req
        r2_base = (os.environ.get("R2_PUBLIC_URL") or "").strip().rstrip("/")
        user_r2_url = f"{r2_base}/users/{opaque_user_hash(creator['profile_id'])}/{safe_filename}"
        if is_allowed_staged_media_url(user_r2_url):
            try:
                head_r = await asyncio.to_thread(_req.head, user_r2_url, timeout=8)
                if head_r.status_code == 200:
                    c_len = int(head_r.headers.get("Content-Length") or "0")
                    if c_len > 3_800_000:
                        return RedirectResponse(url=user_r2_url, status_code=302)
                    get_r = await asyncio.to_thread(_req.get, user_r2_url, timeout=20)
                    if get_r.status_code == 200 and get_r.content:
                        if len(get_r.content) > 3_800_000:
                            return RedirectResponse(url=user_r2_url, status_code=302)
                        return Response(
                            content=get_r.content,
                            media_type=media_type,
                            headers={"Content-Disposition": f'attachment; filename="{out_name}"'},
                        )
            except Exception:
                pass

    if file_path.is_file():
        if os.environ.get("VERCEL") and file_path.stat().st_size > 3_800_000:
            raise HTTPException(
                status_code=502,
                detail="Exported media exceeds Vercel's 4MB direct transfer limit and Cloudflare R2 staging URL was unavailable.",
            )
        return FileResponse(path=str(file_path), media_type=media_type, filename=out_name)
    raise HTTPException(status_code=404, detail="Requested media file not found.")

if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=int(os.environ.get("PORT", "8000")), reload=False)
