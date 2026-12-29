import os
import io
import re
import json
import time
import asyncio
import base64
import threading
from collections import OrderedDict
from email.parser import BytesParser
from email.policy import default as email_default_policy
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote, urlparse
from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI, HTTPException, Request, Query
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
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
    is_render_runtime,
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
    is_https_request,
    is_owner_request,
    is_production_auth_enforced,
    parse_model_after_auth,
    require_auth,
    require_kavya_access,
    require_owner,
)
from backend.services.rate_limit import (
    check_and_consume_daily_quota,
    refund_daily_quota,
)
from backend.services.security_logger import redact_sensitive_text

_LOCKED_KAVYA_VOICES = {"veena-kavya", "kavya-mehfil-poetess"}


def _is_locked_kavya_voice(voice_id: Optional[str]) -> bool:
    raw = str(voice_id or "").strip().lower()
    return raw in _LOCKED_KAVYA_VOICES


def _creator_dict_from_google(g_sess: Dict[str, Any], *, is_owner: bool) -> Dict[str, Any]:
    return {
        "verified": True,
        "is_local_fallback": False,
        "auth_type": "google",
        "profile_id": str(g_sess["uid"]),
        "user_id": str(g_sess["uid"]),
        "email": str(g_sess.get("email") or ""),
        "full_name": str(g_sess.get("name") or ""),
        "avatar_url": str(g_sess.get("picture") or ""),
        "isOwner": bool(is_owner),
    }


def _filter_supported_kwargs(fn: Any, extra_kwargs: Dict[str, Any]) -> Dict[str, Any]:
    import inspect
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return dict(extra_kwargs)
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return dict(extra_kwargs)
    return {k: v for k, v in extra_kwargs.items() if k in params}


async def _dep_require_studio_auth(request: Request) -> Dict[str, Any]:
    """Enforce same-origin + authenticated creator (IG/YT or Google Sign-In, or local dev fallback) before body/query parsing."""
    assert_same_origin(request)
    from backend.services.user_auth import build_actor_context, verify_google_session_cookie

    g_sess = verify_google_session_cookie(request)
    if g_sess is not None:
        ig_verified = await asyncio.to_thread(get_session, request, allow_yt_session=True, allow_local_fallback=False)
        if ig_verified and not ig_verified.get("is_local_fallback"):
            return ig_verified
        actor = await asyncio.to_thread(build_actor_context, request, ig_session=None)
        return _creator_dict_from_google(g_sess, is_owner=actor.is_owner)

    prod_enforced = is_production_auth_enforced()
    return await asyncio.to_thread(
        require_auth,
        request,
        allow_yt_session=True,
        allow_local_fallback_in_dev=not prod_enforced,
    )


async def _dep_require_owner(request: Request) -> Dict[str, Any]:
    """Enforce same-origin + server-verified owner session (IG/YT or OWNER_EMAILS Google Sign-In) before body parsing."""
    assert_same_origin(request)
    from backend.services.user_auth import build_actor_context, verify_google_session_cookie

    g_sess = verify_google_session_cookie(request)
    if g_sess is not None:
        ig_verified = await asyncio.to_thread(get_session, request, allow_yt_session=True, allow_local_fallback=False)
        actor = await asyncio.to_thread(
            build_actor_context,
            request,
            ig_session=ig_verified if (isinstance(ig_verified, dict) and not ig_verified.get("is_local_fallback")) else None,
        )
        if actor.is_owner:
            return (
                ig_verified
                if (ig_verified and not ig_verified.get("is_local_fallback"))
                else _creator_dict_from_google(g_sess, is_owner=True)
            )
        raise HTTPException(
            status_code=403,
            detail="This action is restricted to authorized Mehfil Studio Owners.",
            headers=NO_STORE_HEADERS,
        )

    return await asyncio.to_thread(require_owner, request)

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

_disable_openapi_docs = is_production_auth_enforced()
app = FastAPI(
    title="Mehfil Voice Studio",
    description="Dedicated Hindi/Urdu Shayari-to-Speech generator (taht-ul-lafz style) for Instagram Reels & Mehfil recitations",
    version="3.2.0",
    docs_url=None if _disable_openapi_docs else "/docs",
    redoc_url=None if _disable_openapi_docs else "/redoc",
    openapi_url=None if _disable_openapi_docs else "/openapi.json",
    lifespan=lifespan,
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
    "/api/byok/",
    "/api/owner/",
    "/api/studio/",
    "/api/user/",
    "/api/rewrite/",
    "/api/dictionary/",
    "/api/trainer/",
    "/api/voices/custom",
    "/api/instagram/",
    "/api/youtube/",
    "/api/whatsapp/",
    "/api/facebook/",
    "/api/r2/",
    "/api/media/",
    "/api/posts",
    "/api/seo/",
)

_LOCAL_MEDIA_OWNERS_LOCK = threading.Lock()
_LOCAL_MEDIA_OWNERS: OrderedDict[str, str] = OrderedDict()


def register_local_media_owner(filename: str, owner_user_id: Optional[str]) -> None:
    clean_name = Path(str(filename or "")).name
    clean_owner = str(owner_user_id or "").strip()
    if not clean_name or not clean_owner:
        return
    with _LOCAL_MEDIA_OWNERS_LOCK:
        _LOCAL_MEDIA_OWNERS[clean_name] = clean_owner
        _LOCAL_MEDIA_OWNERS.move_to_end(clean_name)
        while len(_LOCAL_MEDIA_OWNERS) > 2048:
            _LOCAL_MEDIA_OWNERS.popitem(last=False)


def _build_content_security_policy(path: str) -> str:
    clean_path = (path or "/").strip() or "/"
    is_editorial = clean_path == "/" or clean_path == "/guides" or clean_path.startswith("/guides/")

    r2_origins: List[str] = ["https://media.mehfilvoicestudio.com"]
    raw_r2 = (os.environ.get("R2_PUBLIC_URL") or "").strip().rstrip("/")
    if raw_r2:
        parsed_r2 = urlparse(raw_r2)
        if parsed_r2.scheme.lower() == "https" and parsed_r2.netloc:
            cand = f"https://{parsed_r2.netloc.lower()}"
            if cand not in r2_origins:
                r2_origins.append(cand)
    r2_str = " ".join(r2_origins)

    if is_editorial:
        adsense_origins = (
            "https://pagead2.googlesyndication.com "
            "https://fundingchoicesmessages.google.com "
            "https://googleads.g.doubleclick.net "
            "https://tpc.googlesyndication.com "
            "https://ep1.adtrafficquality.google "
            "https://ep2.adtrafficquality.google"
        )
        directives = [
            "default-src 'self'",
            "base-uri 'self'",
            "object-src 'none'",
            "frame-ancestors 'none'",
            "form-action 'self'",
            f"script-src 'self' {adsense_origins} https://static.cloudflareinsights.com 'unsafe-inline'",
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
            "font-src 'self' data: https://fonts.gstatic.com",
            f"img-src 'self' data: blob: {r2_str} {adsense_origins}",
            f"media-src 'self' blob: data: {r2_str}",
            f"connect-src 'self' blob: data: {r2_str} https://cloudflareinsights.com https://static.cloudflareinsights.com {adsense_origins}",
            "frame-src 'self' https://googleads.g.doubleclick.net https://tpc.googlesyndication.com https://ep2.adtrafficquality.google https://fundingchoicesmessages.google.com",
            "worker-src 'self' blob:",
        ]
        return "; ".join(directives) + ";"

    directives = [
        "default-src 'self'",
        "base-uri 'self'",
        "object-src 'none'",
        "frame-ancestors 'none'",
        "form-action 'self'",
        "script-src 'self' https://accounts.google.com https://static.cloudflareinsights.com",
        "script-src-attr 'unsafe-inline'",
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
        "font-src 'self' data: https://fonts.gstatic.com",
        f"img-src 'self' data: blob: {r2_str} https://*.googleusercontent.com",
        f"media-src 'self' blob: data: {r2_str}",
        f"connect-src 'self' blob: data: {r2_str} https://accounts.google.com https://cloudflareinsights.com https://static.cloudflareinsights.com",
        "frame-src 'self' https://accounts.google.com",
        "worker-src 'self' blob:",
    ]
    return "; ".join(directives) + ";"


@app.middleware("http")
async def apply_cache_and_security_headers(request: Request, call_next):
    path = request.url.path
    if path in ("/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json") and is_production_auth_enforced():
        return Response(
            status_code=404,
            headers={
                **NO_STORE_HEADERS,
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "strict-origin-when-cross-origin",
            },
        )

    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin-allow-popups")
    response.headers.setdefault("Permissions-Policy", "microphone=(self), camera=(), geolocation=()")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    ct_lower = (response.headers.get("content-type") or "").lower()
    is_html_page = (
        ct_lower.startswith("text/html")
        or path in ("/", "/studio", "/guides", "/privacy-policy", "/terms", "/contact", "/privacy", "/data-deletion-status")
        or path.startswith("/guides/")
    )
    if is_html_page and response.status_code < 500:
        response.headers.setdefault("Content-Security-Policy", _build_content_security_policy(path))
    if is_https_request(request) or is_production_auth_enforced():
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")

    if path == "/studio":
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
        has_version = bool(str(request.query_params.get("v") or "").strip())
        if request.method in ("GET", "HEAD") and has_version and response.status_code == 200 and path != "/static/sw.js":
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        elif (path.startswith("/static/media/") or path.startswith("/static/images/")) and response.status_code in (200, 206):
            response.headers["Cache-Control"] = "public, max-age=86400, stale-while-revalidate=604800"
        else:
            response.headers["Cache-Control"] = "public, max-age=3600, stale-while-revalidate=86400"
    return response

def _build_ranged_media_response(
    raw_bytes: bytes,
    *,
    media_type: str,
    range_header: Optional[str] = None,
    download_filename: Optional[str] = None,
) -> Response:
    total = len(raw_bytes)
    headers: Dict[str, str] = {"Accept-Ranges": "bytes"}
    if download_filename:
        headers["Content-Disposition"] = f'attachment; filename="{download_filename}"'

    rng = (range_header or "").strip()
    if rng.lower().startswith("bytes=") and total > 0:
        spec = rng[6:].split(",", 1)[0].strip()
        if "-" in spec:
            s_part, e_part = spec.split("-", 1)
            try:
                if not s_part and e_part:
                    suffix = int(e_part)
                    if suffix <= 0:
                        return Response(status_code=416, headers={"Content-Range": f"bytes */{total}"})
                    start = max(0, total - suffix)
                    end = total - 1
                else:
                    start = int(s_part)
                    end = int(e_part) if e_part else total - 1
                    if end >= total:
                        end = total - 1
                if start < 0 or start > end or start >= total:
                    return Response(status_code=416, headers={"Content-Range": f"bytes */{total}"})
                chunk = raw_bytes[start:end + 1]
                headers["Content-Range"] = f"bytes {start}-{end}/{total}"
                headers["Content-Length"] = str(len(chunk))
                return Response(content=chunk, status_code=206, media_type=media_type, headers=headers)
            except ValueError:
                pass

    headers["Content-Length"] = str(total)
    return Response(content=raw_bytes, status_code=200, media_type=media_type, headers=headers)


async def _serve_local_or_r2_media(
    filename: str,
    *,
    request: Request,
    local_candidates: List[Path],
    rt: Optional[str],
    as_attachment: bool = False,
    out_filename: Optional[str] = None,
    not_found_detail: str = "Generated media not found",
) -> Response:
    if not re.match(r"^[A-Za-z0-9_.\-]+$", filename) or ".." in filename:
        raise HTTPException(status_code=400, detail="Invalid filename")

    safe_filename = Path(filename).name
    target = next((c for c in local_candidates if c.is_file()), None)
    ext = Path(safe_filename).suffix.lower()
    if ext == ".mp4":
        media_type = "video/mp4"
    elif ext == ".png":
        media_type = "image/png"
    elif ext in (".jpg", ".jpeg"):
        media_type = "image/jpeg"
    else:
        media_type = "audio/mpeg"

    # Strict capability-token (`rt`) or verified-owner verification for BOTH local & R2 media
    r2_key: Optional[str] = None
    has_valid_rt = False
    if rt:
        from backend.services.crypto_service import unseal_json_gcm
        tok = unseal_json_gcm(rt, expected_purpose="media_stream", check_exp=True)
        if isinstance(tok, dict) and tok.get("f") == safe_filename:
            has_valid_rt = True
            cand_key = str(tok.get("k") or "").strip().lstrip("/")
            if cand_key.startswith(("users/", "cache/users/")) and ".." not in cand_key:
                r2_key = cand_key

    sess_uid = ""
    if not has_valid_rt:
        sess = await asyncio.to_thread(get_session, request, allow_yt_session=True, allow_local_fallback=False)
        if sess and not sess.get("is_local_fallback"):
            sess_uid = str(sess.get("profile_id") or "").strip()
        if not sess_uid:
            from backend.services.user_auth import verify_google_session_cookie
            g_sess = verify_google_session_cookie(request)
            if g_sess:
                sess_uid = str(g_sess.get("uid") or "").strip()
        if not sess_uid:
            raise HTTPException(
                status_code=401,
                detail="Authentication or valid media token required.",
                headers={**NO_STORE_HEADERS, "X-Mehfil-Auth": "required"},
            )

    if target is not None:
        if has_valid_rt:
            if as_attachment and out_filename:
                return FileResponse(path=str(target), media_type=media_type, filename=out_filename)
            return FileResponse(str(target), media_type=media_type)
        with _LOCAL_MEDIA_OWNERS_LOCK:
            recorded_owner = _LOCAL_MEDIA_OWNERS.get(safe_filename)
        if recorded_owner and recorded_owner == sess_uid:
            if as_attachment and out_filename:
                return FileResponse(path=str(target), media_type=media_type, filename=out_filename)
            return FileResponse(str(target), media_type=media_type)
        from backend.services.r2_storage import download_media_bytes_by_key, is_r2_configured, opaque_user_hash
        if is_r2_configured():
            try:
                user_r2_key = f"users/{opaque_user_hash(sess_uid)}/{safe_filename}"
                raw_bytes = await asyncio.to_thread(download_media_bytes_by_key, user_r2_key)
                if raw_bytes:
                    return _build_ranged_media_response(
                        raw_bytes,
                        media_type=media_type,
                        range_header=request.headers.get("range"),
                        download_filename=(out_filename if as_attachment else None),
                    )
            except FileNotFoundError:
                pass
            except Exception as r2_err:
                print(f"[MEDIA-PROXY] R2 ownership verify skipped for {safe_filename}: {redact_sensitive_text(r2_err)}")
        raise HTTPException(
            status_code=403,
            detail="Forbidden: you do not have access to this media file.",
            headers=NO_STORE_HEADERS,
        )

    # Cross-container serverless fallback: resolve sealed R2 object via rt token or verified caller session
    from backend.services.r2_storage import download_media_bytes_by_key, is_r2_configured, opaque_user_hash
    if is_r2_configured():
        if not r2_key and sess_uid:
            r2_key = f"users/{opaque_user_hash(sess_uid)}/{safe_filename}"

        if r2_key:
            try:
                raw_bytes = await asyncio.to_thread(download_media_bytes_by_key, r2_key)
                if raw_bytes:
                    return _build_ranged_media_response(
                        raw_bytes,
                        media_type=media_type,
                        range_header=request.headers.get("range"),
                        download_filename=(out_filename if as_attachment else None),
                    )
            except FileNotFoundError:
                pass
            except Exception as r2_err:
                print(f"[MEDIA-PROXY] R2 fallback read skipped for {safe_filename}: {redact_sensitive_text(r2_err)}")

    raise HTTPException(status_code=404, detail=not_found_detail)


# Serve dynamically generated audio/video outputs from OUTPUT_STATIC_DIR (/tmp on Vercel, static/output locally)
@app.get("/static/output/{filename}")
async def serve_generated_output(filename: str, request: Request, rt: Optional[str] = Query(None)):
    return await _serve_local_or_r2_media(
        filename,
        request=request,
        local_candidates=[OUTPUT_STATIC_DIR / Path(filename).name],
        rt=rt,
        as_attachment=False,
        not_found_detail="Generated media not found",
    )


# Mount static files and exports (literal "static" enables Vercel FastAPI CDN promotion)
app.mount("/static", StaticFiles(directory="static"), name="static")
app.mount("/exports", StaticFiles(directory=str(EXPORTS_DIR)), name="exports")

# Schemas
class IntroStoryRequest(BaseModel):
    enabled: bool = False
    text: str = Field(default="", max_length=1500)
    voice_id: Optional[str] = None
    intro_voice: Optional[str] = None
    handover_pause_ms: int = Field(default=1200, ge=600, le=1600)


class SynthesizeRequest(BaseModel):
    script: str = Field(..., max_length=10000)
    voice: Optional[str] = Field(default="hi-IN-MadhurNeural", max_length=120)
    engine: Optional[str] = Field(default="edge_tts", max_length=40)
    engine_override: Optional[str] = Field(default=None, max_length=40)
    engine_mode: Optional[str] = Field(default="manual", max_length=24)
    studio_voice_id: Optional[str] = Field(default=None, max_length=120)
    studio_pace_bias: Optional[str] = Field(default="poetic", max_length=32)
    emotion: Optional[str] = Field(default="neutral", max_length=48)
    emotion_intensity: Optional[str] = Field(default="balanced", max_length=32)
    reciter_style: Optional[str] = Field(default=None, max_length=64)
    speed: Optional[float] = Field(default=None, ge=0.5, le=2.0)
    pitch: Optional[int] = Field(default=None, ge=-12, le=12)
    pitch_hz: Optional[int] = Field(default=None, ge=-6, le=6)
    tempo: Optional[float] = Field(default=None, ge=0.80, le=1.20)
    pause_scale: Optional[float] = Field(default=1.00, ge=0.55, le=1.80)
    soundscape_id: Optional[str] = Field(default="none", max_length=64)
    soundscape_volume: Optional[float] = Field(default=45.0, ge=0.0, le=100.0)
    auto_duck: Optional[bool] = True
    add_ambient: Optional[bool] = True
    ambient_volume_db: Optional[float] = -20.0
    bypass_cache: Optional[bool] = False
    source_script: Optional[str] = Field(default=None, max_length=10000)
    script_mode: Optional[str] = Field(default=None, max_length=32)
    content_mode: Optional[str] = Field(default="auto", max_length=32)
    auto_emotional_flow: Optional[bool] = False
    voice_role: Optional[str] = Field(default=None, max_length=64)
    intro_voice: Optional[str] = Field(default=None, max_length=120)
    include_rhythm_critique: bool = False
    pronunciation_lexicon: Optional[List[Dict[str, Any]]] = None
    poem_overrides: Optional[Any] = None
    expected_lexicon_hash: Optional[str] = Field(default=None, max_length=64)
    pacing_preset_id: Optional[str] = Field(default="auto", max_length=64)
    intro_story: Optional[IntroStoryRequest] = None


class TransliterateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    script: str = Field(..., max_length=10000)
    source_script: Optional[str] = Field(default=None, max_length=32)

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
    pitch_hz: Optional[int] = Field(default=None, ge=-6, le=6)
    tempo: Optional[float] = Field(default=None, ge=0.80, le=1.20)

class VoiceWordPreviewRequest(BaseModel):
    word: str = Field(..., max_length=220)
    pronunciation: Optional[str] = Field(default="", max_length=220)
    voice: Optional[str] = Field(default="hi-IN-MadhurNeural", max_length=120)
    voice_id: Optional[str] = Field(default=None, max_length=120)
    emotion: Optional[str] = Field(default="neutral", max_length=48)
    emotion_intensity: Optional[str] = Field(default="balanced", max_length=32)
    speed: Optional[float] = Field(default=None, ge=0.5, le=2.0)
    pitch: Optional[int] = Field(default=None, ge=-12, le=12)
    pitch_hz: Optional[int] = Field(default=None, ge=-6, le=6)
    tempo: Optional[float] = Field(default=None, ge=0.80, le=1.20)
    pronunciation_mode: Optional[str] = Field(default=None, max_length=48)
    raw_baseline: Optional[bool] = False
    literal_spelling: Optional[bool] = False
    pronunciation_lexicon: Optional[List[Dict[str, Any]]] = None

class VoiceTeachWordRequest(BaseModel):
    word: str
    pronunciation: str

class StudioFavoriteToggleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    voice_id: str = Field(..., min_length=1, max_length=120)


class JayRegisterRequest(BaseModel):
    register_mode: str = Field(default="auto", alias="register")
    model_config = ConfigDict(populate_by_name=True)

class RhythmFeedbackRequest(BaseModel):
    voice_id: str
    action: str  # "perfect" or "retune"
    score: Optional[float] = None


class ReelExportSlideItem(BaseModel):
    image_b64: str
    char_weight: Optional[int] = 0
    overlay_mode: Optional[str] = "calligraphy"
    is_dark_scene: Optional[bool] = True
    waveform_box: Optional[Dict[str, Any]] = None


class ReelExportRequest(BaseModel):
    frame_data_url: str
    audio_url: str
    audio_fallback_url: Optional[str] = None
    accent_color: Optional[str] = "#9A3412"
    include_waveform: Optional[bool] = True
    cover_image_b64: Optional[str] = None
    intro_card_b64: Optional[str] = None
    timeline: Optional[Dict[str, Any]] = None
    aspect_ratio: Optional[str] = "9:16"
    platform: Optional[str] = None
    poet_name: Optional[str] = None
    slides: Optional[List[ReelExportSlideItem]] = None
    pre_stamped: Optional[bool] = False


class UserPreferencesRequest(BaseModel):
    voice_id: Optional[str] = None
    pitch_hz: Optional[int] = None
    tempo: Optional[float] = None
    soundscape_id: Optional[str] = None
    soundscape_volume: Optional[int] = None
    aspect_ratio: Optional[str] = None
    favorites: Optional[List[Dict[str, Any]]] = None
    poet_name: Optional[str] = None
    websites: Optional[List[Dict[str, str]]] = None


class DictionaryListenRequest(BaseModel):
    word: str = Field(..., min_length=1, max_length=64)
    script: Optional[str] = Field(default="auto", max_length=24)
    voice_id: Optional[str] = Field(default=None, max_length=120)
    spoken_override: Optional[str] = Field(default=None, max_length=120)
    draft_spoken: Optional[str] = Field(default=None, max_length=120)
    spoken_hi: Optional[str] = Field(default=None, max_length=120)
    spoken_ur: Optional[str] = Field(default=None, max_length=120)
    spoken_en: Optional[str] = Field(default=None, max_length=120)
    slow: Optional[bool] = False
    bypass_cache: Optional[bool] = False
    expected_lexicon_hash: Optional[str] = Field(default=None, max_length=64)
    poem_overrides: Optional[Any] = None


class DictionarySyncRequest(BaseModel):
    word: str
    display_word: Optional[str] = None
    canonical: Optional[str] = None
    script: Optional[str] = "auto"
    spoken_hi: Optional[str] = None
    spoken_ur: Optional[str] = None
    spoken_en: Optional[str] = None
    overrides: Optional[Dict[str, str]] = None
    meaning: Optional[str] = None


class CartesiaTrainerRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=240)
    locale: Optional[str] = Field(default="hi-IN", max_length=24)
    voice_id: Optional[str] = Field(default=None, max_length=120)


class LiveTrainerTestRequest(BaseModel):
    word: str = Field(..., min_length=1, max_length=120)
    respelling: Optional[str] = ""
    ipa: Optional[str] = ""
    voice_id: Optional[str] = "hi-IN-MadhurNeural"
    locale: Optional[str] = "hi-IN"
    provider: Optional[str] = "edge-tts"


class DictionarySaveRequest(BaseModel):
    word: str = Field(..., min_length=1, max_length=120)
    display_word: Optional[str] = ""
    locale: Optional[str] = "hi-IN"
    respelling: Optional[str] = ""
    spoken_hi: Optional[str] = ""
    spoken_ur: Optional[str] = ""
    spoken_en: Optional[str] = ""
    ipa: Optional[str] = ""
    notes: Optional[str] = ""
    meaning: Optional[str] = ""
    lock_exact: Optional[bool] = False


class DictionarySuggestTweaksRequest(BaseModel):
    word: str = Field(default="", max_length=80)
    locale: Optional[str] = "hi-IN"


class PacingPresetSaveRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    intra_sher_ms: int = Field(default=420, ge=280, le=650)
    inter_sher_ms: int = Field(default=920, ge=700, le=1300)
    rate: Any = "-6%"


class RewriteResolveRequest(BaseModel):
    word: str = Field(..., min_length=1, max_length=120)
    script: Optional[str] = "auto"
    context_line: Optional[str] = ""


class RewriteApplyRequest(BaseModel):
    word: str = Field(..., min_length=1, max_length=120)
    display_word: Optional[str] = None
    script: Optional[str] = "auto"
    ipa: Optional[str] = ""
    spoken_hi: Optional[str] = ""
    spoken_ur: Optional[str] = ""
    spoken_en: Optional[str] = ""
    meaning: Optional[str] = ""
    promote_global: Optional[bool] = None
    lock_exact: Optional[bool] = False


class OwnerSettingsUpdateRequest(BaseModel):
    google_api_key: Optional[str] = None
    azure_speech_key: Optional[str] = None
    cartesia_api_key: Optional[str] = None
    clear_google_key: Optional[bool] = False
    clear_azure_key: Optional[bool] = False
    clear_cartesia_key: Optional[bool] = False
    azure_speech_region: Optional[str] = None
    cartesia_default_voice_id: Optional[str] = None
    google_monthly_char_cap: Optional[Any] = None
    azure_monthly_char_cap: Optional[Any] = None
    cartesia_monthly_char_cap: Optional[Any] = None


class OwnerProviderTestRequest(BaseModel):
    provider: str = Field(..., min_length=3, max_length=32)
    candidate_key: Optional[str] = Field(default=None, max_length=512)
    azure_speech_region: Optional[str] = Field(default=None, max_length=40)
    cartesia_default_voice_id: Optional[str] = Field(default=None, max_length=120)

@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
async def serve_about_homepage(request: Request):
    if (request.query_params.get("source") or "").strip().lower() == "pwa":
        return RedirectResponse(
            url="/studio?source=pwa",
            status_code=302,
            headers={"Cache-Control": "no-store, private"},
        )
    from backend.services.seo_pages import PUBLIC_SEO_CACHE_HEADERS, render_about_homepage_html

    return HTMLResponse(
        content=render_about_homepage_html(),
        headers=PUBLIC_SEO_CACHE_HEADERS,
    )


@app.api_route("/studio/", methods=["GET", "HEAD"], include_in_schema=False)
async def redirect_studio_trailing_slash():
    return RedirectResponse(url="/studio", status_code=301, headers={"Cache-Control": "public, max-age=300"})


@app.api_route("/studio", methods=["GET", "HEAD"], response_class=HTMLResponse)
async def serve_studio():
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        return HTMLResponse("<h1>Mehfil Voice Studio: static/index.html not found</h1>", status_code=404)
    return FileResponse(
        str(index_file),
        headers={"Cache-Control": "no-cache, must-revalidate"},
    )


@app.api_route("/guides/", methods=["GET", "HEAD"], include_in_schema=False)
async def redirect_guides_trailing_slash():
    return RedirectResponse(url="/guides", status_code=301, headers={"Cache-Control": "public, max-age=300"})


@app.api_route("/guides", methods=["GET", "HEAD"], response_class=HTMLResponse)
async def serve_guides_index():
    from backend.services.seo_pages import PUBLIC_SEO_CACHE_HEADERS, render_guides_index_html

    return HTMLResponse(
        content=render_guides_index_html(),
        headers=PUBLIC_SEO_CACHE_HEADERS,
    )


@app.api_route("/guides/{slug}", methods=["GET", "HEAD"], response_class=HTMLResponse)
async def serve_guide_detail(slug: str):
    from backend.services.seo_pages import (
        PUBLIC_SEO_CACHE_HEADERS,
        render_guide_detail_html,
        render_guide_not_found_html,
    )

    rendered = render_guide_detail_html(slug)
    if rendered is None:
        return HTMLResponse(
            content=render_guide_not_found_html(slug),
            status_code=404,
            headers={"Cache-Control": "no-cache, must-revalidate", "X-Content-Type-Options": "nosniff"},
        )
    return HTMLResponse(content=rendered, headers=PUBLIC_SEO_CACHE_HEADERS)


@app.api_route("/privacy-policy", methods=["GET", "HEAD"], response_class=HTMLResponse)
@app.api_route("/privacy", methods=["GET", "HEAD"], response_class=HTMLResponse, include_in_schema=False)
async def serve_privacy_policy_page():
    from backend.services.seo_pages import PUBLIC_SEO_CACHE_HEADERS, render_privacy_policy_html

    return HTMLResponse(content=render_privacy_policy_html(), headers=PUBLIC_SEO_CACHE_HEADERS)


@app.api_route("/terms", methods=["GET", "HEAD"], response_class=HTMLResponse)
@app.api_route("/terms-of-service", methods=["GET", "HEAD"], response_class=HTMLResponse, include_in_schema=False)
async def serve_terms_page():
    from backend.services.seo_pages import PUBLIC_SEO_CACHE_HEADERS, render_terms_html

    return HTMLResponse(content=render_terms_html(), headers=PUBLIC_SEO_CACHE_HEADERS)


@app.api_route("/contact", methods=["GET", "HEAD"], response_class=HTMLResponse)
async def serve_contact_page():
    from backend.services.seo_pages import PUBLIC_SEO_CACHE_HEADERS, render_contact_html

    return HTMLResponse(content=render_contact_html(), headers=PUBLIC_SEO_CACHE_HEADERS)


@app.api_route("/sitemap.xml", methods=["GET", "HEAD"], include_in_schema=False)
async def serve_sitemap_xml():
    from backend.services.seo_pages import PUBLIC_SEO_CACHE_HEADERS, build_sitemap_xml

    return Response(
        content=build_sitemap_xml(),
        media_type="application/xml; charset=utf-8",
        headers=PUBLIC_SEO_CACHE_HEADERS,
    )


@app.api_route("/robots.txt", methods=["GET", "HEAD"], include_in_schema=False)
async def serve_robots_txt():
    from backend.services.seo_pages import PUBLIC_SEO_CACHE_HEADERS, build_robots_txt

    return PlainTextResponse(content=build_robots_txt(), headers=PUBLIC_SEO_CACHE_HEADERS)


@app.api_route("/llms.txt", methods=["GET", "HEAD"], include_in_schema=False)
async def serve_llms_txt():
    from backend.services.seo_pages import PUBLIC_SEO_CACHE_HEADERS, build_llms_txt

    return PlainTextResponse(content=build_llms_txt(), headers=PUBLIC_SEO_CACHE_HEADERS)


@app.api_route("/ads.txt", methods=["GET", "HEAD"], include_in_schema=False)
async def serve_ads_txt():
    from backend.services.seo_pages import PUBLIC_SEO_CACHE_HEADERS, build_ads_txt

    return PlainTextResponse(content=build_ads_txt(), headers=PUBLIC_SEO_CACHE_HEADERS)


@app.post("/api/seo/ping-indexnow")
async def ping_indexnow(
    request: Request,
    _owner: Dict[str, Any] = Depends(_dep_require_owner),
):
    """Owner-only CSRF-protected helper submitting all public sitemap URLs to IndexNow."""
    import httpx
    from urllib.parse import urlparse
    from backend.services.seo_pages import (
        get_public_base_url,
        get_public_sitemap_entries,
        get_validated_indexnow_key,
    )
    from backend.services.user_auth import require_csrf_same_origin

    require_csrf_same_origin(request)
    key = get_validated_indexnow_key()
    if not key:
        raise HTTPException(
            status_code=400,
            detail="INDEXNOW_KEY is not configured or invalid.",
            headers=NO_STORE_HEADERS,
        )

    base_url = get_public_base_url()
    host = urlparse(base_url).netloc
    url_list = [entry["loc"] for entry in get_public_sitemap_entries()]
    payload = {
        "host": host,
        "key": key,
        "keyLocation": f"{base_url}/{key}.txt",
        "urlList": url_list,
    }
    try:
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=False) as client:
            resp = await client.post("https://api.indexnow.org/indexnow", json=payload)
        return JSONResponse(
            {
                "success": resp.status_code in (200, 202),
                "status_code": resp.status_code,
                "submitted_urls": len(url_list),
            },
            headers=NO_STORE_HEADERS,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"IndexNow submission failed ({type(exc).__name__}).",
            headers=NO_STORE_HEADERS,
        )


@app.api_route("/manifest.webmanifest", methods=["GET", "HEAD"], include_in_schema=False)
async def serve_webmanifest():
    manifest_file = STATIC_DIR / "manifest.webmanifest"
    if not manifest_file.is_file():
        raise HTTPException(status_code=404, detail="manifest.webmanifest not found")
    return FileResponse(
        str(manifest_file),
        media_type="application/manifest+json; charset=utf-8",
        headers={
            "Cache-Control": "public, max-age=3600",
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.api_route("/sw.js", methods=["GET", "HEAD"], include_in_schema=False)
async def serve_service_worker():
    sw_file = STATIC_DIR / "sw.js"
    if not sw_file.is_file():
        raise HTTPException(status_code=404, detail="sw.js not found")
    return FileResponse(
        str(sw_file),
        media_type="application/javascript; charset=utf-8",
        headers={
            "Service-Worker-Allowed": "/",
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff",
        },
    )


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
    render_rt = is_render_runtime()
    vercel_rt = bool((os.environ.get("VERCEL") or "").strip() or (os.environ.get("VERCEL_ENV") or "").strip())
    return {
        "ok": True,
        "status": "ok",
        "service": "Mehfil Voice Studio",
        "platform": "render" if render_rt else ("vercel" if vercel_rt else "local"),
        "region": os.environ.get("RENDER_REGION") or os.environ.get("VERCEL_REGION") or "bom1",
        "mode": ("render-r2" if r2_ok else "render-tmp") if render_rt else ("vercel-r2" if r2_ok else "vercel-tmp"),
        "r2Configured": r2_ok,
        "ffmpeg_installed": bool(FFMPEG_PATH),
        "soundscapes_ready": ready_bgm,
        "soundscapes_catalog": max(0, len(SOUNDSCAPE_CATALOG) - 1),
        "serverless": IS_READONLY_FS,
        "ephemeral_fs": IS_READONLY_FS,
        "persistence_mode": persist_health["mode"],
        "persistence_degraded": persist_health["degraded"],
        "persistence_warnings": persist_health["reasons"],
    }


@app.get("/api/config")
async def get_config():
    """Returns available voice options, emotion presets, pitch delivery zones, soundscapes, and system capabilities."""
    from backend.emotion_engine import load_best_human_voice_pairs
    from backend.pitch_delivery import get_pitch_zones_catalog

    catalog = await get_all_voices(force_refresh=False)
    return {
        "ffmpeg_installed": bool(FFMPEG_PATH),
        "emotions": EMOTION_PRESETS,
        "pitch_delivery": get_pitch_zones_catalog(),
        "voices": catalog.get("voices", []),
        "soundscapes": get_available_soundscapes(),
        "best_human_pairs": load_best_human_voice_pairs(),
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

def _resolve_studio_actor_sync(
    request: Request,
    *,
    creator: Optional[Dict[str, Any]] = None,
    allow_local_owner_fallback: bool = True,
):
    """
    Resolves `(actor, ig_sess, caller_is_owner)` cleanly across Google Sign-In,
    Instagram/YouTube OAuth, and optional unauthenticated local dev fallback.
    Whenever a verified Google Sign-In cookie is present, local dev fallback is
    strictly disabled so signed-in non-owners cannot elevate on localhost.
    """
    from backend.services.auth_guard import is_owner_user
    from backend.services.r2_storage import opaque_user_hash
    from backend.services.user_auth import ActorContext, build_actor_context, verify_google_session_cookie

    g_sess = verify_google_session_cookie(request)
    use_fallback = bool(allow_local_owner_fallback and (g_sess is None) and (not is_production_auth_enforced()))
    ig_sess = (
        creator
        if creator is not None
        else get_session(request, allow_yt_session=True, allow_local_fallback=use_fallback)
    )
    ig_verified = (
        ig_sess
        if (isinstance(ig_sess, dict) and not ig_sess.get("is_local_fallback") and ig_sess.get("auth_type") != "google")
        else None
    )
    actor = build_actor_context(request, ig_session=ig_verified)
    caller_is_owner = bool(actor.is_owner or (ig_sess and is_owner_user(ig_sess)))
    if caller_is_owner and not actor.is_owner:
        eff_uid = str(
            (ig_sess or {}).get("profile_id")
            or (ig_sess or {}).get("user_id")
            or actor.user_id
            or "local_dev_owner"
        )
        actor = ActorContext(
            is_authenticated=bool(actor.is_authenticated or (ig_sess and not ig_sess.get("is_local_fallback"))),
            is_owner=True,
            user_id=eff_uid,
            uid_hash=actor.uid_hash or opaque_user_hash(eff_uid),
            auth_source=actor.auth_source if actor.auth_source != "none" else "instagram",
            email=actor.email,
            name=actor.name,
            picture=actor.picture,
        )
    return actor, ig_sess, caller_is_owner


def _resolve_caller_uid_sync(request: Request, creator: Optional[Dict[str, Any]] = None) -> str:
    if creator and creator.get("profile_id"):
        return str(creator["profile_id"]).strip()
    try:
        from backend.services.user_auth import verify_google_session_cookie

        g_sess = verify_google_session_cookie(request)
        if g_sess is not None:
            ig_strict = get_session(request, allow_yt_session=True, allow_local_fallback=False)
            return str((ig_strict or {}).get("profile_id") or g_sess.get("uid") or "").strip()
        sess = get_session(
            request,
            allow_yt_session=True,
            allow_local_fallback=not is_production_auth_enforced(),
        )
        return str((sess or {}).get("profile_id") or "").strip()
    except Exception:
        return ""


def _get_caller_custom_voices_sync(request: Request, creator: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    uid = _resolve_caller_uid_sync(request, creator=creator)
    if not uid:
        return []
    try:
        from backend.services.supabase_service import list_user_custom_voices
        return list_user_custom_voices(uid) or []
    except Exception:
        return []


def _get_caller_merged_lexicon_sync(
    req_lexicon: Optional[List[Dict[str, Any]]],
    request: Request,
    creator: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    # Server-persisted overrides (Supabase + R2) take priority so fresh reloads / other devices apply immediately
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    uid = _resolve_caller_uid_sync(request, creator=creator)
    if uid:
        try:
            from backend.services.supabase_service import get_user_dictionary_syncs
            sync_map = get_user_dictionary_syncs(uid)
            for k, entry in sync_map.items():
                if not isinstance(entry, dict):
                    continue
                w = str(entry.get("display_word") or entry.get("word") or entry.get("display") or k or "").strip()
                if w and w.lower() not in seen:
                    out.append(entry)
                    seen.add(w.lower())
        except Exception:
            pass
    for x in (req_lexicon or []):
        if not isinstance(x, dict):
            continue
        w = str(x.get("display_word") or x.get("word") or x.get("display") or x.get("hindi") or "").strip()
        if w and w.lower() not in seen:
            out.append(dict(x))
            seen.add(w.lower())
    return out


def _filter_voices_for_request(
    voices: List[Dict[str, Any]],
    request: Request,
    extra_voices: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Ensures owner-scoped uploaded voices are only returned to their authenticated owner."""
    prod_enforced = is_production_auth_enforced()
    try:
        from backend.services.r2_storage import opaque_user_hash
        session = get_session(request, allow_yt_session=True, allow_local_fallback=not prod_enforced)
        caller_hash = opaque_user_hash(session["profile_id"]) if session and session.get("profile_id") else ""
    except Exception:
        caller_hash = ""
    merged: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()
    for v in list(voices or []) + list(extra_voices or []):
        if not isinstance(v, dict):
            continue
        vid = str(v.get("id") or "").strip()
        if not vid or vid in seen_ids:
            continue
        v_owner = str(v.get("owner_hash") or "").strip()
        if prod_enforced and v.get("owner_scoped") and v_owner and v_owner != caller_hash:
            continue
        seen_ids.add(vid)
        merged.append(v)
    return merged


def _assert_voice_owner_access(
    voice_id: Optional[str],
    request: Request,
    creator: Optional[Dict[str, Any]] = None,
    extra_voices: Optional[List[Dict[str, Any]]] = None,
) -> None:
    """Rejects cross-user access to another user's private uploaded voice clone."""
    if not voice_id or not is_production_auth_enforced():
        return
    try:
        from backend.voice_registry import resolve_voice_info
        from backend.services.r2_storage import opaque_user_hash
        c_extra = extra_voices if extra_voices is not None else _get_caller_custom_voices_sync(request, creator=creator)
        v_info = resolve_voice_info(voice_id, extra_voices=c_extra)
        v_owner = str(v_info.get("owner_hash") or "").strip()
        if not v_info.get("owner_scoped") or not v_owner:
            return
        sess = creator or get_session(request, allow_yt_session=True, allow_local_fallback=False)
        caller_hash = opaque_user_hash(sess["profile_id"]) if sess and sess.get("profile_id") else ""
        if not caller_hash or caller_hash != v_owner:
            raise HTTPException(status_code=403, detail="Access denied: private cloned voice belongs to another account.", headers=NO_STORE_HEADERS)
    except HTTPException:
        raise
    except Exception as exc:
        print(f"[AUTH-GUARD] Voice owner check failed closed: {redact_sensitive_text(exc)}")
        raise HTTPException(
            status_code=403,
            detail="Access denied: unable to verify private voice ownership.",
            headers=NO_STORE_HEADERS,
        )


@app.get("/api/voices")
async def api_get_voices(request: Request):
    """Returns the complete searchable catalog of Indian neural voices with poetic metadata."""
    catalog = await get_all_voices(force_refresh=False)
    extra_custom = await asyncio.to_thread(_get_caller_custom_voices_sync, request)
    voices = _filter_voices_for_request(list(catalog.get("voices", [])), request, extra_voices=extra_custom)
    return {
        "success": True,
        "last_updated": catalog.get("last_updated"),
        "total_count": len(voices),
        "voices": voices,
    }


class GoogleSignInRequest(BaseModel):
    credential: Optional[str] = Field(None, max_length=8192)
    id_token: Optional[str] = Field(None, max_length=8192)


class ByokTestRequest(BaseModel):
    provider: str = Field(..., min_length=2, max_length=32)
    api_key: Optional[str] = Field(None, max_length=512)
    region: Optional[str] = Field(None, max_length=64)


class ByokSaveRequest(BaseModel):
    provider: str = Field(..., min_length=2, max_length=32)
    api_key: str = Field(..., min_length=1, max_length=512)
    region: Optional[str] = Field(None, max_length=64)


@app.post("/api/auth/google")
async def api_auth_google_signin(request: Request):
    """Verifies a Google ID token strictly via RS256 JWKS and issues an HttpOnly HMAC session cookie."""
    assert_same_origin(request)
    from backend.services.rate_limit import check_ip_user_rate_limit
    from backend.services.user_auth import (
        AuthVerificationError,
        SessionConfigError,
        issue_user_session_token,
        parse_owner_emails,
        set_user_session_cookie,
        verify_google_id_token,
    )

    sec_fetch = (request.headers.get("sec-fetch-site") or "").strip().lower()
    if sec_fetch == "cross-site":
        raise HTTPException(status_code=403, detail="Forbidden: cross-site request blocked.", headers=NO_STORE_HEADERS)

    allowed, retry_after = check_ip_user_rate_limit(
        request,
        "auth_google",
        max_requests=10,
        window_seconds=60,
    )
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many sign-in attempts. Please wait a minute and try again.",
            headers={**NO_STORE_HEADERS, "Retry-After": str(retry_after)},
        )

    req = await parse_model_after_auth(request, GoogleSignInRequest)
    raw_token = str(req.credential or req.id_token or "").strip()
    if not raw_token:
        raise HTTPException(status_code=400, detail="Google credential token is required.", headers=NO_STORE_HEADERS)

    try:
        identity = await asyncio.to_thread(verify_google_id_token, raw_token)
        sess_token = await asyncio.to_thread(issue_user_session_token, identity)
    except SessionConfigError as cfg_exc:
        raise HTTPException(status_code=503, detail=redact_sensitive_text(cfg_exc), headers=NO_STORE_HEADERS)
    except AuthVerificationError as auth_exc:
        raise HTTPException(status_code=401, detail=redact_sensitive_text(auth_exc), headers=NO_STORE_HEADERS)

    is_owner = bool(str(identity.get("email") or "").strip().lower() in parse_owner_emails())
    resp = JSONResponse(
        {
            "success": True,
            "authenticated": True,
            "isOwner": is_owner,
            "is_owner": is_owner,
            "auth_source": "google",
            "email": identity.get("email") or "",
            "name": identity.get("name") or "",
            "picture": identity.get("picture") or "",
        },
        headers=NO_STORE_HEADERS,
    )
    set_user_session_cookie(resp, request, sess_token)
    return resp


@app.get("/api/byok/status")
async def api_byok_status(request: Request):
    """Returns strictly masked per-user BYOK vault status (never plaintext keys)."""
    from backend.services.byok_vault import ALLOWED_AZURE_SPEECH_REGIONS, get_byok_status

    actor, _, _ = await asyncio.to_thread(
        _resolve_studio_actor_sync,
        request,
        allow_local_owner_fallback=False,
    )
    if not actor.is_authenticated or not actor.user_id:
        raise HTTPException(status_code=401, detail="Sign in required to view your Studio Keys.", headers=NO_STORE_HEADERS)

    status = await asyncio.to_thread(get_byok_status, actor.user_id)
    return JSONResponse(
        {
            "success": True,
            "authenticated": True,
            "byok": status,
            "allowed_azure_regions": sorted(ALLOWED_AZURE_SPEECH_REGIONS),
        },
        headers=NO_STORE_HEADERS,
    )


@app.post("/api/byok/test")
async def api_byok_test(request: Request):
    """Verifies a user's Google Cloud TTS or Azure Speech BYOK key live at 0 billed characters."""
    from backend.services.byok_vault import ByokConfigError, ByokValidationError, verify_byok_key_live
    from backend.services.credential_resolver import scrub_secrets
    from backend.services.rate_limit import check_ip_user_rate_limit
    from backend.services.user_auth import require_csrf_same_origin

    require_csrf_same_origin(request)
    actor, _, _ = await asyncio.to_thread(
        _resolve_studio_actor_sync,
        request,
        allow_local_owner_fallback=False,
    )
    if not actor.is_authenticated or not actor.user_id:
        raise HTTPException(status_code=401, detail="Sign in required to verify Studio Keys.", headers=NO_STORE_HEADERS)

    allowed, retry_after = check_ip_user_rate_limit(
        request,
        "byok_test",
        user_id=actor.uid_hash,
        max_requests=10,
        window_seconds=60,
    )
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Rate limit reached for key verification. Please wait a minute.",
            headers={**NO_STORE_HEADERS, "Retry-After": str(retry_after)},
        )

    req = await parse_model_after_auth(request, ByokTestRequest)
    try:
        res = await verify_byok_key_live(
            user_id=actor.user_id,
            provider=req.provider,
            candidate_key=req.api_key,
            region=req.region,
        )
        return JSONResponse({"success": bool(res.get("valid")), **res}, headers=NO_STORE_HEADERS)
    except ByokValidationError as ve:
        raise HTTPException(
            status_code=400,
            detail=scrub_secrets(ve, [req.api_key or ""]),
            headers=NO_STORE_HEADERS,
        )
    except ByokConfigError as ce:
        raise HTTPException(
            status_code=503,
            detail=scrub_secrets(ce, [req.api_key or ""]),
            headers=NO_STORE_HEADERS,
        )


@app.post("/api/byok/keys")
async def api_byok_save_key(request: Request):
    """Encrypts and persists the caller's own Studio AI key via AES-256-GCM in per-user R2 storage."""
    from backend.services.byok_vault import ByokConfigError, ByokValidationError, save_user_byok_key
    from backend.services.credential_resolver import scrub_secrets
    from backend.services.user_auth import require_csrf_same_origin

    require_csrf_same_origin(request)
    actor, _, _ = await asyncio.to_thread(
        _resolve_studio_actor_sync,
        request,
        allow_local_owner_fallback=False,
    )
    if not actor.is_authenticated or not actor.user_id:
        raise HTTPException(status_code=401, detail="Sign in required to save Studio Keys.", headers=NO_STORE_HEADERS)

    req = await parse_model_after_auth(request, ByokSaveRequest)
    try:
        res = await asyncio.to_thread(
            save_user_byok_key,
            actor.user_id,
            provider=req.provider,
            api_key=req.api_key,
            region=req.region,
        )
        return JSONResponse(
            {
                "success": True,
                "r2_persisted": bool(res.get("r2_persisted")),
                "byok": res.get("status"),
            },
            headers=NO_STORE_HEADERS,
        )
    except ByokValidationError as ve:
        raise HTTPException(
            status_code=400,
            detail=scrub_secrets(ve, [req.api_key]),
            headers=NO_STORE_HEADERS,
        )
    except ByokConfigError as ce:
        raise HTTPException(
            status_code=503,
            detail=scrub_secrets(ce, [req.api_key]),
            headers=NO_STORE_HEADERS,
        )


@app.delete("/api/byok/keys/{provider}")
async def api_byok_delete_key(request: Request, provider: str):
    """Removes a saved BYOK provider key from the caller's isolated R2 vault."""
    from backend.services.byok_vault import ByokConfigError, ByokValidationError, delete_user_byok_key
    from backend.services.user_auth import require_csrf_same_origin

    require_csrf_same_origin(request)
    actor, _, _ = await asyncio.to_thread(
        _resolve_studio_actor_sync,
        request,
        allow_local_owner_fallback=False,
    )
    if not actor.is_authenticated or not actor.user_id:
        raise HTTPException(status_code=401, detail="Sign in required to manage Studio Keys.", headers=NO_STORE_HEADERS)

    try:
        res = await asyncio.to_thread(delete_user_byok_key, actor.user_id, provider=provider)
        return JSONResponse(
            {
                "success": True,
                "removed": bool(res.get("removed")),
                "r2_persisted": bool(res.get("r2_persisted")),
                "byok": res.get("status"),
            },
            headers=NO_STORE_HEADERS,
        )
    except ByokValidationError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve), headers=NO_STORE_HEADERS)
    except ByokConfigError as ce:
        raise HTTPException(status_code=503, detail=redact_sensitive_text(ce), headers=NO_STORE_HEADERS)


@app.get("/api/studio/voices")
async def api_get_studio_voices(request: Request):
    """Returns curated Auto-mode Studio AI catalog, actor-scoped availability, and actor-scoped favorites."""
    from backend.services.credential_resolver import resolve_studio_availability_for_actor
    from backend.services.studio_favorites import load_owner_favorite_voices, load_user_favorite_voices
    from backend.voice_registry import list_studio_voices_catalog

    actor, _, caller_is_owner = await asyncio.to_thread(
        _resolve_studio_actor_sync,
        request,
        allow_local_owner_fallback=True,
    )
    avail = await asyncio.to_thread(resolve_studio_availability_for_actor, actor)
    if caller_is_owner:
        favorite_voices = await asyncio.to_thread(load_owner_favorite_voices)
    elif actor.is_authenticated and actor.uid_hash and avail.get("can_use_auto_mode"):
        favorite_voices = await asyncio.to_thread(load_user_favorite_voices, actor.uid_hash)
    else:
        favorite_voices = []

    return JSONResponse(
        {
            "success": True,
            "authenticated": bool(actor.is_authenticated or caller_is_owner),
            "is_owner": bool(caller_is_owner),
            "voices": list_studio_voices_catalog(),
            "favorite_voices": list(favorite_voices),
            "chirp_available": bool(avail.get("chirp_available")),
            "azure_available": bool(avail.get("azure_available")),
            "can_use_auto_mode": bool(avail.get("can_use_auto_mode")),
            "key_source": str(avail.get("key_source") or "none"),
            "auto_ready": bool(
                avail.get("can_use_auto_mode") and (avail.get("chirp_available") or avail.get("azure_available"))
            ),
        },
        headers={**NO_STORE_HEADERS, "Vary": "Cookie"},
    )


@app.post("/api/studio/favorites/toggle")
async def api_toggle_studio_favorite_voice(request: Request):
    """Adds/removes a Studio AI voice in Owner's R2 store OR the caller's isolated per-user R2 store."""
    from backend.pronunciation_store import R2PersistenceError
    from backend.services.credential_resolver import resolve_studio_availability_for_actor
    from backend.services.studio_favorites import toggle_owner_favorite_voice, toggle_user_favorite_voice
    from backend.services.user_auth import require_csrf_same_origin

    require_csrf_same_origin(request)
    actor, _, caller_is_owner = await asyncio.to_thread(
        _resolve_studio_actor_sync,
        request,
        allow_local_owner_fallback=True,
    )
    avail = await asyncio.to_thread(resolve_studio_availability_for_actor, actor)
    if not (caller_is_owner or (actor.is_authenticated and actor.uid_hash and avail.get("can_use_auto_mode"))):
        raise HTTPException(
            status_code=403,
            detail="Only authenticated Studio Owners or signed-in BYOK Studio users may manage saved favorites.",
            headers=NO_STORE_HEADERS,
        )

    req = await parse_model_after_auth(request, StudioFavoriteToggleRequest)
    try:
        if caller_is_owner:
            res = await asyncio.to_thread(toggle_owner_favorite_voice, req.voice_id)
        else:
            res = await asyncio.to_thread(toggle_user_favorite_voice, actor.uid_hash, req.voice_id)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve), headers=NO_STORE_HEADERS)
    except R2PersistenceError as r2_exc:
        raise HTTPException(status_code=503, detail=str(r2_exc), headers=NO_STORE_HEADERS)
    return JSONResponse({"success": True, **res}, headers=NO_STORE_HEADERS)


@app.get("/api/voices/teleprompter")
async def api_get_voice_teleprompter():
    """Returns the 4-stage Hindi/Urdu phonetic teleprompter script and runtime capabilities."""
    from backend.voice_cloner import get_clone_runtime_status, get_teleprompter_payload
    payload = get_teleprompter_payload()
    payload["success"] = True
    payload["clone_runtime"] = get_clone_runtime_status()
    return payload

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
async def api_refresh_voices(
    request: Request,
    _owner: Dict[str, Any] = Depends(_dep_require_owner),
):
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
        raise HTTPException(status_code=500, detail=f"Failed to refresh voice registry: {redact_sensitive_text(e)}", headers=NO_STORE_HEADERS)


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
    Uploads or records a user reference audio sample (<= 3.5 MB Vercel-safe),
    runs CPU-only dry-vocal denoising (85Hz HPF, 50/100/150Hz hum notch, arnndn/afftdn,
    48kHz -16 LUFS loudnorm), stores private stems under R2 `users/<hash>/voices/` +
    Supabase persistence for 24/7 Vercel playback, and returns Original vs Dry A/B preview URLs.
    """
    assert_same_origin(request)
    prod_enforced = is_production_auth_enforced()
    creator = await asyncio.to_thread(
        require_auth,
        request,
        allow_yt_session=True,
        allow_local_fallback_in_dev=not prod_enforced,
    )
    owner_uid = str((creator or {}).get("profile_id") or "local").strip() or "local"

    from backend.services.r2_storage import (
        is_r2_configured,
        opaque_user_hash,
        upload_media_bytes,
    )
    from backend.services.supabase_service import list_user_custom_voices, save_user_custom_voice
    from backend.services.voice_sample_cleaner import MAX_VOICE_UPLOAD_BYTES, clean_voice_sample_dry
    from backend.voice_cloner import (
        AUDIO_EXTENSIONS,
        get_clone_runtime_status,
        validate_audio_magic_bytes,
    )
    import base64
    import time

    content_len = request.headers.get("content-length")
    if content_len and content_len.isdigit() and int(content_len) > MAX_VOICE_UPLOAD_BYTES + 262_144:
        raise HTTPException(
            status_code=400,
            detail="Audio sample exceeds 3.5 MB upload limit for fast cloud cleaning. Keep recording ~10-20s.",
            headers=NO_STORE_HEADERS,
        )

    body_bytes = await request.body()
    fields, uploaded = _parse_multipart_upload(request.headers.get("content-type", ""), body_bytes)
    voice_name = fields.get("voice_name", "")
    gender = fields.get("gender", "Male")
    language = fields.get("language", "Hindi")
    confirm_consent = fields.get("confirm_consent", "").strip().lower() in ("1", "true", "yes", "on")
    reference_transcript = fields.get("reference_transcript", "").strip()
    orig_filename, raw_bytes = uploaded if uploaded else ("", b"")

    if not confirm_consent:
        raise HTTPException(
            status_code=400,
            detail="Consent confirmation required: tick the checkbox confirming this is your own voice or you have explicit speaker permission.",
        )

    clean_title = (voice_name or "").strip()
    if len(clean_title) < 2 or len(clean_title) > 40:
        raise HTTPException(status_code=400, detail="Voice name must be between 2 and 40 characters.")

    slug = re.sub(r"[^a-z0-9_]+", "_", clean_title.lower()).strip("_")
    reserved = {"dhruv", "dhruv_indian_narrator", "jay", "jay_poetic_ai", "kabir", "kabir_dramatic_narrator", "madhur", "swara", "meera", "salman", "gul", "asad", "uzma", "prabhat", "rohan", "aarav", "ananya", "neerja"}
    if not slug or slug in reserved:
        raise HTTPException(status_code=400, detail="Please choose a unique custom voice name (cannot overwrite built-in studio actors).")

    ext = Path(orig_filename or "").suffix.lower() or ".webm"
    if ext not in AUDIO_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"Unsupported audio format '{ext}'. Upload WAV, MP3, M4A, OGG, FLAC, AAC, or WebM.")

    if len(raw_bytes) < 2048:
        raise HTTPException(status_code=400, detail="Uploaded audio file is too short or empty.")
    if len(raw_bytes) > MAX_VOICE_UPLOAD_BYTES:
        raise HTTPException(
            status_code=400,
            detail=f"Audio sample exceeds 3.5 MB limit ({len(raw_bytes) / (1024 * 1024):.2f} MB). Keep recording ~10-20s.",
            headers=NO_STORE_HEADERS,
        )

    magic_ok, magic_reason = validate_audio_magic_bytes(raw_bytes, ext)
    if not magic_ok:
        raise HTTPException(status_code=400, detail=f"Audio container check failed: {magic_reason}")

    owner_hash = opaque_user_hash(owner_uid)
    ts_tag = int(time.time())
    voice_id = f"custom_{owner_hash[:8]}_{slug}"[:64]

    try:
        clean_res = await asyncio.to_thread(clean_voice_sample_dry, raw_bytes, ext=ext, filename=orig_filename)
        dry_mp3_bytes: bytes = clean_res["dry_mp3_bytes"]
        denoiser_used = str(clean_res.get("denoiser_used") or "afftdn")
        duration_sec = float(clean_res.get("duration_sec") or 0.0)
        estimated_pitch_offset = int(clean_res.get("estimated_pitch_offset") or 0)
        quality_report = dict(clean_res.get("quality_report") or {})
        quality_score = int(clean_res.get("quality_score") or quality_report.get("score") or 75)

        clean_gender = "Female" if str(gender).strip().lower().startswith("f") else "Male"
        lang_low = str(language).strip().lower()
        if "urdu" in lang_low:
            clean_lang, locale = "Urdu", "ur-IN"
            fb_voice = "ur-PK-UzmaNeural" if clean_gender == "Female" else "ur-IN-SalmanNeural"
        elif "hinglish" in lang_low or "english" in lang_low:
            clean_lang, locale = "Hinglish", "en-IN"
            fb_voice = "en-IN-NeerjaNeural" if clean_gender == "Female" else "en-IN-PrabhatNeural"
        else:
            clean_lang, locale = "Hindi", "hi-IN"
            fb_voice = "hi-IN-SwaraNeural" if clean_gender == "Female" else "hi-IN-MadhurNeural"

        orig_preview_bytes = clean_res.get("original_preview_bytes") or raw_bytes
        orig_preview_mime = str(clean_res.get("original_preview_mime") or {
            ".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4",
            ".ogg": "audio/ogg", ".flac": "audio/flac", ".aac": "audio/aac", ".webm": "audio/webm",
        }.get(ext, "audio/mpeg"))
        r2_orig_ext = ".mp3" if orig_preview_mime == "audio/mpeg" else ext
        r2_dry_key = f"users/{owner_hash}/voices/{slug}_{ts_tag}_dry.mp3"
        r2_orig_key = f"users/{owner_hash}/voices/{slug}_{ts_tag}_orig{r2_orig_ext}"

        dry_res = await asyncio.to_thread(
            upload_media_bytes,
            dry_mp3_bytes,
            key=r2_dry_key,
            content_type="audio/mpeg",
        )
        orig_res = await asyncio.to_thread(
            upload_media_bytes,
            orig_preview_bytes,
            key=r2_orig_key,
            content_type=orig_preview_mime,
        )
        cleaned_dry_url = str((dry_res or {}).get("url") or "").strip()
        original_preview_url = str((orig_res or {}).get("url") or "").strip()
        if len(dry_mp3_bytes) <= 1_400_000 and (not cleaned_dry_url or cleaned_dry_url.startswith("/exports/")):
            cleaned_dry_url = f"data:audio/mpeg;base64,{base64.b64encode(dry_mp3_bytes).decode('ascii')}"
        if len(orig_preview_bytes) <= 1_400_000 and (not original_preview_url or original_preview_url.startswith("/exports/")):
            original_preview_url = f"data:{orig_preview_mime};base64,{base64.b64encode(orig_preview_bytes).decode('ascii')}"

        from backend.voice_registry import is_cloud_only_mode
        cloud_only = is_cloud_only_mode()
        runtime_status = get_clone_runtime_status() if not cloud_only else {"can_synthesize_clones": False}
        pitch_calibrated = max(-4, min(4, estimated_pitch_offset))
        timbre_prof = "Custom Studio Soft Female" if clean_gender == "Female" else "Custom Studio Rich Baritone"
        created_voice: Dict[str, Any] = {
            "id": voice_id,
            "name": f"{clean_title} (My Voice)",
            "short_name": clean_title,
            "display_name": f"{clean_title} — Dry Studio Custom Voice",
            "group": "My Cloned Voices",
            "gender": clean_gender,
            "language": clean_lang,
            "language_label": clean_lang,
            "languages": [clean_lang.lower()],
            "locale": locale,
            "engine": "edge_tts",
            "synthesis_voice_id": fb_voice,
            "fallback_voice_id": fb_voice,
            "is_cloned": True,
            "is_custom_voice": True,
            "is_cloud_fallback": True,
            "pitch_offset": pitch_calibrated,
            "rate_offset": -2,
            "timbre_profile": timbre_prof,
            "owner_hash": owner_hash,
            "owner_scoped": True,
            "consent_confirmed": True,
            "reference_transcript": reference_transcript,
            "r2_conditioned_url": cleaned_dry_url if cleaned_dry_url.startswith("http") else "",
            "r2_raw_url": original_preview_url if original_preview_url.startswith("http") else "",
            "r2_dry_key": r2_dry_key if is_r2_configured() else "",
            "r2_orig_key": r2_orig_key if is_r2_configured() else "",
            "cleaned_dry_url": cleaned_dry_url,
            "original_preview_url": original_preview_url,
            "denoiser_used": denoiser_used,
            "duration_sec": duration_sec,
            "estimated_pitch_offset": estimated_pitch_offset,
            "quality_score": quality_score,
            "quality_report": quality_report,
            "badge": "STUDIO DRY • 24/7",
        }
        await asyncio.to_thread(save_user_custom_voice, owner_uid, created_voice)

        catalog = await get_all_voices(force_refresh=False)
        extra_custom = await asyncio.to_thread(list_user_custom_voices, owner_uid)
        voices_filtered = _filter_voices_for_request(list(catalog.get("voices", [])), request, extra_voices=extra_custom)
        return JSONResponse(
            {
                "success": True,
                "voice_id": voice_id,
                "voice": created_voice,
                "quality_score": quality_score,
                "quality_report": quality_report,
                "denoiser_used": denoiser_used,
                "duration_sec": duration_sec,
                "estimated_pitch_offset": estimated_pitch_offset,
                "r2_conditioned_url": created_voice["r2_conditioned_url"],
                "cleaned_dry_url": cleaned_dry_url,
                "original_preview_url": original_preview_url,
                "clone_runtime": runtime_status,
                "message": f"Custom voice '{clean_title}' cleaned ({denoiser_used}) and saved for 24/7 recitation!",
                "voices": voices_filtered,
            },
            headers=NO_STORE_HEADERS,
        )
    except HTTPException:
        raise
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve), headers=NO_STORE_HEADERS)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Voice upload failed: {redact_sensitive_text(e)}", headers=NO_STORE_HEADERS)


@app.delete("/api/voices/custom/{voice_id}")
async def api_delete_custom_voice(voice_id: str, request: Request):
    """Deletes caller's custom voice from Supabase/R2/local store and returns updated catalog."""
    assert_same_origin(request)
    prod_enforced = is_production_auth_enforced()
    creator = await asyncio.to_thread(
        require_auth,
        request,
        allow_yt_session=True,
        allow_local_fallback_in_dev=not prod_enforced,
    )
    owner_uid = str((creator or {}).get("profile_id") or "local").strip() or "local"

    from backend.services.r2_storage import delete_media_by_key
    from backend.services.supabase_service import delete_user_custom_voice, list_user_custom_voices

    removed = await asyncio.to_thread(delete_user_custom_voice, owner_uid, voice_id)
    if not removed:
        raise HTTPException(status_code=404, detail="Custom voice not found or not owned by caller.", headers=NO_STORE_HEADERS)

    for rk in (removed.get("r2_dry_key"), removed.get("r2_orig_key")):
        if rk:
            await asyncio.to_thread(delete_media_by_key, str(rk))

    catalog = await get_all_voices(force_refresh=False)
    extra_custom = await asyncio.to_thread(list_user_custom_voices, owner_uid)
    voices_filtered = _filter_voices_for_request(list(catalog.get("voices", [])), request, extra_voices=extra_custom)
    return JSONResponse(
        {
            "success": True,
            "deleted_voice_id": voice_id,
            "voices": voices_filtered,
            "message": "Custom voice deleted.",
        },
        headers=NO_STORE_HEADERS,
    )

async def _serve_cached_voice_preview(
    request: Request,
    *,
    voice_id: str,
    emotion: str,
    emotion_intensity: str,
    pitch_hz: int = 0,
    tempo: Optional[float] = None,
) -> Response:
    extra_custom_voices = await asyncio.to_thread(_get_caller_custom_voices_sync, request)
    is_kavya = _is_locked_kavya_voice(voice_id)
    if is_kavya:
        await asyncio.to_thread(require_kavya_access, request)
    else:
        _assert_voice_owner_access(voice_id, request, extra_voices=extra_custom_voices)

    from backend.emotion_engine import get_emotion_sample_line
    from backend.pitch_delivery import clamp_pitch_hz, clamp_tempo
    from backend.services.r2_audio_cache import (
        build_audio_cache_key,
        r2_cache_get_bytes,
        r2_cache_put_bytes,
    )
    from backend.services.r2_storage import is_r2_configured
    from backend.voice_registry import _has_local_indic_runtime, resolve_voice_info

    safe_emo = re.sub(r"[^a-zA-Z0-9_\-]", "_", (emotion or "neutral").lower())
    safe_int = re.sub(r"[^a-zA-Z0-9_\-]", "_", (emotion_intensity or "balanced").lower())
    safe_pitch_hz = clamp_pitch_hz(pitch_hz)
    safe_tempo = clamp_tempo(tempo) if tempo is not None else None
    preview_key: Optional[str] = None
    is_restricted = is_kavya

    try:
        v_meta = resolve_voice_info(voice_id, extra_voices=extra_custom_voices)
        eng = str(v_meta.get("engine") or "")
        is_owner_scoped = bool(v_meta.get("owner_scoped"))
        is_restricted = is_kavya or is_owner_scoped
        if eng in ("local_veena", "local_svara"):
            runtime_mode = "gpu" if _has_local_indic_runtime() else "cloud_fallback"
        else:
            runtime_mode = eng or "edge_tts"
        preview_key, _, _ = build_audio_cache_key(
            "preview",
            voice_id=voice_id,
            owner_scoped=is_owner_scoped,
            user_hash=str(v_meta.get("owner_hash") or "") or None,
            runtime_mode=runtime_mode,
            preview_text=get_emotion_sample_line(safe_emo),
            script=str(v_meta.get("locale") or "hi-IN"),
            mood=safe_emo,
            emotion_intensity=safe_int,
            pitch=safe_pitch_hz,
            pitch_hz=safe_pitch_hz,
            tempo=safe_tempo if safe_tempo is not None else 0.96,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve), headers=NO_STORE_HEADERS)
    except Exception:
        preview_key = None

    if preview_key and is_r2_configured():
        cached_bytes = await asyncio.to_thread(r2_cache_get_bytes, preview_key)
        if cached_bytes:
            is_wav = cached_bytes[:4] == b"RIFF"
            safe_v = re.sub(r"[^A-Za-z0-9_.\-]+", "_", voice_id) or "voice"
            ext = "wav" if is_wav else "mp3"
            headers: Dict[str, str] = {
                "Content-Disposition": f'inline; filename="preview_{safe_v}_{safe_emo}_{safe_int}.{ext}"',
                "X-Mehfil-Cache": "HIT",
                "X-Mehfil-Cache-Layer": "r2_preview",
            }
            if is_restricted:
                headers.update(NO_STORE_HEADERS)
            return Response(
                content=cached_bytes,
                media_type="audio/wav" if is_wav else "audio/mpeg",
                headers=headers,
            )

    try:
        preview_kwargs: Dict[str, Any] = {
            "emotion": safe_emo,
            "emotion_intensity": safe_int,
        }
        if extra_custom_voices:
            preview_kwargs["extra_voices"] = extra_custom_voices
        if safe_pitch_hz != 0:
            preview_kwargs["pitch_hz"] = safe_pitch_hz
        if safe_tempo is not None:
            preview_kwargs["tempo"] = safe_tempo
        actor_prev, _, prev_is_owner = await asyncio.to_thread(
            _resolve_studio_actor_sync,
            request,
            allow_local_owner_fallback=True,
        )
        if prev_is_owner:
            from backend.services.credential_resolver import resolve_tts_credentials

            cg_prev, ca_prev = await asyncio.gather(
                asyncio.to_thread(resolve_tts_credentials, actor_prev, "google-chirp3-hd"),
                asyncio.to_thread(resolve_tts_credentials, actor_prev, "azure-f0"),
            )
            preview_kwargs["allow_paid_fallback"] = True
            preview_kwargs.update({
                "google_api_key": cg_prev.api_key if cg_prev else None,
                "azure_api_key": ca_prev.api_key if ca_prev else None,
                "azure_region": ca_prev.region if ca_prev else None,
                "allow_quota_debit": True,
            })
        try:
            preview_path = await generate_voice_preview(
                voice_id,
                **_filter_supported_kwargs(generate_voice_preview, preview_kwargs),
            )
        except TypeError:
            for opt_k in ("allow_paid_fallback", "google_api_key", "azure_api_key", "azure_region", "allow_quota_debit"):
                preview_kwargs.pop(opt_k, None)
            preview_path = await generate_voice_preview(voice_id, **preview_kwargs)
        raw_bytes = await asyncio.to_thread(preview_path.read_bytes)
        is_wav = str(preview_path).lower().endswith(".wav") or raw_bytes[:4] == b"RIFF"
        media_type = "audio/wav" if is_wav else "audio/mpeg"
        if preview_key and is_r2_configured() and raw_bytes:
            await asyncio.to_thread(
                r2_cache_put_bytes,
                preview_key,
                raw_bytes,
                content_type=media_type,
            )
        miss_headers: Dict[str, str] = {
            "X-Mehfil-Cache": "MISS",
            "X-Mehfil-Cache-Layer": "miss",
        }
        if is_restricted:
            miss_headers.update(NO_STORE_HEADERS)
        return FileResponse(
            path=str(preview_path),
            media_type=media_type,
            filename=f"preview_{preview_path.name}",
            headers=miss_headers,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve), headers=NO_STORE_HEADERS)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Audition generation unavailable: {redact_sensitive_text(e)}", headers=NO_STORE_HEADERS)


@app.get("/api/voices/preview")
async def api_preview_voice(
    request: Request,
    voice_id: str = Query("hi-IN-MadhurNeural", description="Voice ID to preview"),
    emotion: Optional[str] = Query("neutral", description="Emotion to audition"),
    emotion_intensity: Optional[str] = Query("balanced", description="Emotion intensity"),
    pitch_hz: Optional[int] = Query(0, ge=-6, le=6, description="Pitch shift in Hz (-6 to +6)"),
    tempo: Optional[float] = Query(None, ge=0.80, le=1.20, description="Tempo multiplier (0.80 to 1.20)")
):
    """
    Returns a cached signature audition sample:
    For cloned reference voices, serves the conditioned audio.
    For neural voices, returns a crisp pitch-tuned preview.
    """
    return await _serve_cached_voice_preview(
        request,
        voice_id=voice_id,
        emotion=emotion or "neutral",
        emotion_intensity=emotion_intensity or "balanced",
        pitch_hz=pitch_hz if pitch_hz is not None else 0,
        tempo=tempo,
    )


@app.post("/api/voices/preview")
async def api_preview_voice_post(
    request: Request,
    req: Optional[VoicePreviewRequest] = None,
    voice_id: Optional[str] = Query(None),
    emotion: Optional[str] = Query(None),
    emotion_intensity: Optional[str] = Query(None),
    pitch_hz: Optional[int] = Query(None, ge=-6, le=6),
    tempo: Optional[float] = Query(None, ge=0.80, le=1.20)
):
    """
    POST endpoint for previewing voices with optional Pitch & Tempo.
    """
    assert_same_origin(request)
    target_voice = (req.voice_id if req and req.voice_id else None) or voice_id or "hi-IN-MadhurNeural"
    target_emotion = (req.emotion if req and req.emotion else None) or emotion or "neutral"
    target_intensity = (req.emotion_intensity if req and req.emotion_intensity else None) or emotion_intensity or "balanced"
    target_pitch = req.pitch_hz if (req and req.pitch_hz is not None) else (pitch_hz if pitch_hz is not None else 0)
    target_tempo = req.tempo if (req and req.tempo is not None) else tempo
    return await _serve_cached_voice_preview(
        request,
        voice_id=target_voice,
        emotion=target_emotion,
        emotion_intensity=target_intensity,
        pitch_hz=target_pitch,
        tempo=target_tempo,
    )

def _compute_spoken_inspector_fields(
    *,
    units: List[Dict[str, Any]],
    voice_id: str,
    lexicon_entries: Optional[List[Dict[str, Any]]] = None,
    poem_overrides: Optional[Any] = None,
    protected_terms: Optional[List[str]] = None,
    engine_used: str = "edge-tts",
    voice_meta: Optional[Dict[str, Any]] = None,
    content_mode: str = "poem",
    source_script: Optional[str] = None,
    intro_story: Optional[Any] = None,
    extra_voices: Optional[List[Dict[str, Any]]] = None,
) -> tuple[str, List[Dict[str, str]]]:
    """Pure-Python (<1 ms) inspector calculation for exact text sent to TTS + overrides applied."""
    from backend.edge_tts_diction import prepare_edge_tts_spoken_text
    from backend.pronunciation_engine import apply_pronunciation_rules
    from backend.reader_accent import prepare_professional_reading
    from backend.voice_registry import resolve_cloud_voice_mapping, resolve_voice_info

    v_info = dict(voice_meta) if isinstance(voice_meta, dict) else resolve_voice_info(voice_id, extra_voices=extra_voices)
    canonical_vid = str(v_info.get("id") or voice_id or "hi-IN-MadhurNeural").strip()
    cmap = resolve_cloud_voice_mapping(canonical_vid, v_info)
    edge_actor = str(cmap.get("edge_voice_name") or v_info.get("synthesis_voice_id") or canonical_vid)
    resolved_cm = str(content_mode or "poem").strip().lower()
    if resolved_cm == "auto":
        resolved_cm = next((str(u.get("content_mode")) for u in units if u.get("content_mode")), "poem")

    eng_low = str(engine_used or "edge-tts").strip().lower()
    is_chirp_eng = eng_low in ("chirp3_hd", "google-chirp3-hd", "google", "chirp3")
    is_cloud_paid = is_chirp_eng or eng_low in ("azure-f0", "azure", "azure_speech")

    spoken_lines: List[str] = []
    raw_events: List[Dict[str, str]] = []

    def _eval_units(seq_units: List[Dict[str, Any]], eff_vid: str, eff_actor: str, eff_meta: Dict[str, Any], cm: str) -> None:
        if is_chirp_eng:
            from backend.tts_engine import build_chirp_clean_text, build_chirp_poetic_text

            clean_src = source_script or "\n".join(
                str(u.get("text") or "").strip()
                for u in seq_units
                if u.get("type") == "phrase" and str(u.get("text") or "").strip()
            )
            cmap_u = resolve_cloud_voice_mapping(eff_vid, eff_meta)
            c_loc = str(cmap_u.get("google_language_code") or "hi-IN")
            poetic_txt, _, chirp_rules = build_chirp_poetic_text(
                clean_src,
                locale=c_loc,
                voice_id=eff_vid,
                lexicon_entries=lexicon_entries,
                poem_overrides=poem_overrides,
                voice_meta=eff_meta,
                units=seq_units,
            )
            spoken_lines.append(str(poetic_txt or build_chirp_clean_text(clean_src, units=seq_units)))
            for r in chirp_rules or []:
                src_raw = str(r.get("source") or "base")
                short_src = (
                    "poem"
                    if src_raw in ("poem", "poem_override")
                    else (
                        "auto_learned"
                        if src_raw == "auto_learned"
                        else (
                            "mehfil_pack"
                            if src_raw == "mehfil_pack"
                            else ("owner" if ("owner" in src_raw or "learned" in src_raw or "per_voice" in src_raw) else "base")
                        )
                    )
                )
                raw_events.append({
                    "from": str(r.get("from") or r.get("display") or ""),
                    "to": str(r.get("to") or r.get("spoken") or ""),
                    "source": short_src,
                })
            return

        if is_cloud_paid:
            from backend.tts_engine import build_chirp_clean_text, build_chirp_poetic_text

            clean_src = source_script or "\n".join(
                str(u.get("text") or "").strip()
                for u in seq_units
                if u.get("type") == "phrase" and str(u.get("text") or "").strip()
            )
            cloud_clean = build_chirp_clean_text(clean_src, units=seq_units) or clean_src.strip()
            if not cloud_clean:
                return
            cmap_u = resolve_cloud_voice_mapping(eff_vid, eff_meta)
            az_v_name = str(cmap_u.get("azure_voice_name") or eff_vid or "")
            c_loc = str(
                cmap_u.get("locale")
                or (
                    "ur-PK"
                    if az_v_name.startswith("ur-PK")
                    else ("ur-IN" if az_v_name.startswith("ur-") else ("en-IN" if az_v_name.startswith("en-") else "hi-IN"))
                )
            )
            az_txt, _, az_rules = build_chirp_poetic_text(
                cloud_clean,
                locale=c_loc,
                voice_id=az_v_name,
                lexicon_entries=lexicon_entries,
                poem_overrides=poem_overrides,
                voice_meta=eff_meta,
                units=seq_units,
                allow_urdu_ipa=True,
            )
            spoken_lines.append(str(az_txt or cloud_clean))
            for r in az_rules or []:
                src_raw = str(r.get("source") or "base")
                short_src = (
                    "poem"
                    if src_raw in ("poem", "poem_override")
                    else (
                        "auto_learned"
                        if src_raw == "auto_learned"
                        else (
                            "mehfil_pack"
                            if src_raw == "mehfil_pack"
                            else ("owner" if ("owner" in src_raw or "learned" in src_raw or "per_voice" in src_raw) else "base")
                        )
                    )
                )
                raw_events.append({
                    "from": str(r.get("from") or r.get("display") or ""),
                    "to": str(r.get("to") or r.get("spoken") or ""),
                    "source": short_src,
                })
            return

        for u in seq_units:
            if u.get("type") != "phrase":
                continue
            pt = str(u.get("text") or "").strip()
            if not pt:
                continue
            res = prepare_edge_tts_spoken_text(
                pt,
                voice=eff_actor,
                voice_meta=eff_meta,
                lexicon_entries=lexicon_entries,
                protected_terms=protected_terms,
                content_mode=cm,
                is_misra_e_sani=bool(u.get("is_misra_e_sani", False)),
                source_text=source_script,
                poem_overrides=poem_overrides,
                return_meta=True,
            )
            sp = str(res.get("spoken_text_sent") or "").strip()
            if sp:
                spoken_lines.append(sp)
            for ov in res.get("overrides_applied") or []:
                raw_events.append({
                    "from": str(ov.get("from") or ""),
                    "to": str(ov.get("to") or ""),
                    "source": str(ov.get("source") or "base"),
                })

    if intro_story and getattr(intro_story, "enabled", False) and str(getattr(intro_story, "text", "") or "").strip():
        intro_txt = str(getattr(intro_story, "text", "") or "").strip()
        i_voice = (
            str(getattr(intro_story, "voice_id", "") or getattr(intro_story, "intro_voice", "") or canonical_vid).strip()
            or canonical_vid
        )
        i_meta = resolve_voice_info(i_voice, extra_voices=extra_voices)
        i_cmap = resolve_cloud_voice_mapping(str(i_meta.get("id") or i_voice), i_meta)
        i_units = parse_into_recitation_units(intro_txt, is_auto_format=False, content_mode="story")
        _eval_units(i_units, str(i_meta.get("id") or i_voice), str(i_cmap.get("edge_voice_name") or i_voice), i_meta, "story")

    _eval_units(units, canonical_vid, edge_actor, v_info, resolved_cm)

    dedup_events: List[Dict[str, str]] = []
    seen_ev = set()
    for ev in raw_events:
        k = (ev.get("from", ""), ev.get("to", ""), ev.get("source", ""))
        if k not in seen_ev and (k[0] or k[1]):
            seen_ev.add(k)
            dedup_events.append({"from": k[0], "to": k[1], "source": k[2]})
    return "\n".join(spoken_lines).strip(), dedup_events


async def _run_auto_skill_harvest_if_owner(
    *,
    is_owner: bool,
    engine_mode_used: str,
    raw_script: str,
    locale: str,
    merged_lexicon: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Triggers $0 pure-Python 4-language skill harvesting on Owner Auto recitations (miss or hit)."""
    if not (is_owner and engine_mode_used == "auto" and raw_script.strip()):
        return None
    try:
        from backend.pronunciation_store import harvest_and_persist_auto_skills
        return await asyncio.to_thread(
            harvest_and_persist_auto_skills,
            raw_script,
            locale,
            is_owner=True,
            lexicon_entries=merged_lexicon,
        )
    except Exception as exc:
        print(f"[SKILL-HARVEST] Non-fatal harvest note: {redact_sensitive_text(exc)}")
        return None


async def _build_recitation_payload(
    *,
    filename: str,
    audio_bytes: bytes,
    duration_sec: float,
    file_size: int,
    units_count: int,
    playback_meta: Dict[str, Any],
    applied_pron_rules: List[Dict[str, Any]],
    r2_audio_url: Optional[str],
    r2_audio_key: Optional[str],
    quota_info: Optional[Dict[str, Any]],
    is_sample: bool,
    cache_hit: bool,
    cache_layer: str,
    tts_engine: str = "edge-tts",
    lexicon_hash: str = "",
    pacing_preset_id: str = "auto",
    detected_format: str = "poem",
    raw_script_text: str = "",
    active_diag_locale: str = "hi-IN",
    is_owner: bool = False,
    spoken_text_sent: Optional[str] = None,
    overrides_applied: Optional[List[Dict[str, str]]] = None,
    owner_diagnostics: Optional[Dict[str, Any]] = None,
    engine_mode_used: str = "manual",
    poem_overrides_count: int = 0,
    harvest_stats: Optional[Dict[str, Any]] = None,
    r2_audio_cached: Optional[bool] = None,
    key_source: str = "free",
    owner_user_id: Optional[str] = None,
) -> dict:
    if owner_user_id:
        register_local_media_owner(filename, owner_user_id)
    ts_ms = int(time.time() * 1000)
    rt_token = ""
    try:
        from backend.services.crypto_service import seal_json_gcm
        tok_payload: Dict[str, Any] = {"f": filename}
        if r2_audio_key:
            tok_payload["k"] = r2_audio_key
        else:
            tok_payload["u"] = str(owner_user_id or "sample")
        rt_token = seal_json_gcm(
            tok_payload,
            purpose="media_stream",
            ttl_seconds=7200,
        )
    except Exception:
        rt_token = ""
    rt_suffix = f"&rt={quote(rt_token, safe='')}" if rt_token else ""
    cache_busted_url = f"/static/output/{filename}?v={ts_ms}{rt_suffix}"
    download_url = f"/api/download/{filename}" + (f"?rt={quote(rt_token, safe='')}" if rt_token else "")
    resolved_engine = str(tts_engine or playback_meta.get("tts_engine") or "edge-tts")
    norm_eng_low = resolved_engine.strip().lower()
    engine_used = "chirp3_hd" if norm_eng_low in ("google-chirp3-hd", "chirp3_hd", "chirp3", "google") else (
        "azure-f0" if norm_eng_low in ("azure-f0", "azure", "azure_speech") else "edge-tts"
    )
    chars_billed = 0
    if (not cache_hit) and engine_used in ("chirp3_hd", "azure-f0"):
        chars_billed = int(playback_meta.get("chars_billed") or 0)

    safe_meta = dict(playback_meta or {})
    if not is_owner:
        safe_meta.pop("spoken_text_sent", None)
        safe_meta.pop("overrides_applied", None)
        safe_meta.pop("tuning_summary", None)
        safe_meta.pop("studio_fallback_reason", None)
        safe_meta.pop("ssml_pitch", None)
        safe_meta.pop("ssml_style", None)
        safe_meta.pop("chirp_input_mode", None)
        safe_meta.pop("studio_pace_bias", None)
    eff_detected_fmt = str(safe_meta.get("detected_format") or detected_format or "poem")

    payload: Dict[str, Any] = {
        "success": True,
        "filename": filename,
        "audio_url": cache_busted_url,
        "download_url": download_url,
        "duration_sec": duration_sec,
        "file_size_bytes": file_size,
        "units_processed": units_count,
        "playback_meta": safe_meta,
        "metadata": safe_meta,
        "rhythm_critique": safe_meta.get("rhythm_critique"),
        "pronunciation_applied": applied_pron_rules,
        "cache_hit": bool(cache_hit),
        "cache_layer": cache_layer,
        "tts_engine": resolved_engine,
        "engine_used": engine_used,
        "engine_mode_used": engine_mode_used,
        "key_source": str(key_source or "free"),
        "chars_billed": chars_billed,
        "lexicon_hash": lexicon_hash,
        "pacing_preset_id": pacing_preset_id or "auto",
        "detected_format": eff_detected_fmt,
        "studio_quota_exhausted": bool(safe_meta.get("studio_quota_exhausted", False)),
    }
    if is_owner:
        eff_spoken_sent = str(
            spoken_text_sent if spoken_text_sent is not None else safe_meta.get("spoken_text_sent") or ""
        )
        raw_ov_list = list(
            overrides_applied if overrides_applied is not None else safe_meta.get("overrides_applied") or []
        )
        eff_ov_list: List[Dict[str, str]] = []
        _seen_payload_ov = set()
        for ov_item in raw_ov_list:
            if not isinstance(ov_item, dict):
                continue
            _fk = str(ov_item.get("from") or ov_item.get("word") or "")
            _tk = str(ov_item.get("to") or ov_item.get("spoken") or "")
            _sk = str(ov_item.get("source") or "base")
            if (_fk, _tk, _sk) not in _seen_payload_ov and (_fk or _tk):
                _seen_payload_ov.add((_fk, _tk, _sk))
                eff_ov_list.append({"from": _fk, "to": _tk, "source": _sk})
        payload["spoken_text_sent"] = eff_spoken_sent
        payload["overrides_applied"] = eff_ov_list
        payload["dsp_mode"] = str(
            safe_meta.get("dsp_mode")
            or ("clean_hd_normalize_only" if engine_used in ("chirp3_hd", "azure-f0") else "edge_dsp")
        )
        if engine_used in ("chirp3_hd", "azure-f0"):
            sel_v = str(
                safe_meta.get("studio_voice_selected")
                or safe_meta.get("chirp_voice")
                or safe_meta.get("azure_voice")
                or safe_meta.get("actual_voice")
                or safe_meta.get("cloud_voice_id")
                or ""
            )
            if sel_v:
                payload["studio_voice_selected"] = sel_v
                if engine_used == "chirp3_hd":
                    payload["chirp_voice"] = str(safe_meta.get("chirp_voice") or sel_v)
                else:
                    payload["azure_voice"] = str(safe_meta.get("azure_voice") or sel_v)
            if safe_meta.get("speaking_rate") is not None:
                payload["speaking_rate"] = float(safe_meta["speaking_rate"])
            if safe_meta.get("ssml_pitch") is not None:
                payload["ssml_pitch"] = str(safe_meta["ssml_pitch"])
            if safe_meta.get("ssml_style") is not None:
                payload["ssml_style"] = str(safe_meta["ssml_style"])
            if safe_meta.get("chunk_count") is not None:
                payload["chunk_count"] = int(safe_meta["chunk_count"])
            if engine_used == "chirp3_hd" and safe_meta.get("chirp_input_mode"):
                payload["chirp_input_mode"] = str(safe_meta["chirp_input_mode"])
            if safe_meta.get("studio_pace_bias"):
                payload["studio_pace_bias"] = str(safe_meta["studio_pace_bias"])
            if safe_meta.get("tuning_summary"):
                payload["tuning_summary"] = str(safe_meta["tuning_summary"])
        if safe_meta.get("studio_fallback_reason"):
            payload["studio_fallback_reason"] = str(safe_meta["studio_fallback_reason"])
        diag = owner_diagnostics or {}
        payload["owner_overlay_count"] = int(diag.get("owner_overlay_count") or 0)
        payload["owner_overlay_preview"] = list(diag.get("owner_overlay_preview") or [])
        payload["r2_status"] = str(diag.get("r2_status") or "unconfigured")
        payload["r2_error"] = diag.get("r2_error")
        payload["active_locale_field"] = str(diag.get("active_locale_field") or "spoken_hi")
        pack_cnt = int(diag.get("mehfil_pack_count") or 0)
        if pack_cnt <= 0:
            try:
                from backend.pronunciation_engine import get_mehfil_pack_count
                pack_cnt = get_mehfil_pack_count()
            except Exception:
                pack_cnt = 0
        payload["mehfil_pack_count"] = pack_cnt
        ov_c = int(diag.get("owner_overlay_count") or 0)
        auto_learned_cnt = int(
            (harvest_stats or {}).get("auto_learned_count")
            if isinstance(harvest_stats, dict) and "auto_learned_count" in harvest_stats
            else (diag.get("auto_learned_count") or 0)
        )
        newly_cnt = int((harvest_stats or {}).get("newly_learned_count") or 0)
        newly_words = list((harvest_stats or {}).get("newly_learned_words") or [])
        from backend.pacing_presets import get_learned_pacing_count
        from backend.pronunciation_store import MAX_AUTO_LEARNED_ENTRIES
        learned_pacing_cnt = await asyncio.to_thread(get_learned_pacing_count)
        payload["skill_bank_stats"] = {
            "base_pack_count": pack_cnt,
            "auto_learned_count": auto_learned_cnt,
            "owner_vault_count": ov_c,
            "total_verified_words": pack_cnt + auto_learned_cnt + ov_c,
            "target_cap": MAX_AUTO_LEARNED_ENTRIES,
            "newly_learned_this_run": newly_cnt,
            "newly_learned_words": newly_words,
            "learned_pacing_count": learned_pacing_cnt,
            "r2_audio_cached": bool(r2_audio_cached if r2_audio_cached is not None else (cache_hit or r2_audio_key)),
        }
        payload["r2_skills_summary"] = (
            f"R2 Overlay ({ov_c}) · +Auto ({auto_learned_cnt}) · 720+ Pack ({pack_cnt}) · Pacing ({pacing_preset_id or 'auto'}) · Piece ({int(poem_overrides_count or 0)})"
        )
        try:
            from backend.quota_guard import get_quota_snapshot_compact
            payload["quota_snapshot"] = get_quota_snapshot_compact(refresh_remote=False)
        except Exception:
            payload["quota_snapshot"] = {
                "chirp_used": 0, "chirp_cap": 950_000,
                "azure_used": 0, "azure_cap": 475_000,
                "cartesia_used": 0, "cartesia_cap": 18_500,
            }
        try:
            from backend.edge_tts_diction import detect_unseen_candidates
            payload["unseen_words"] = detect_unseen_candidates(
                raw_script_text or eff_spoken_sent,
                locale=active_diag_locale,
                applied_overrides=eff_ov_list,
                max_items=5,
            )
        except Exception:
            payload["unseen_words"] = []
    if safe_meta.get("extracted_pacing_preset") is not None:
        payload["extracted_pacing_preset"] = safe_meta["extracted_pacing_preset"]
    if len(audio_bytes) <= 1_200_000:
        payload["audio_data_url"] = "data:audio/mpeg;base64," + base64.b64encode(audio_bytes).decode("ascii")
    if r2_audio_url:
        payload["r2_audio_url"] = r2_audio_url
        payload["r2_audio_key"] = r2_audio_key
    if playback_meta.get("timeline"):
        payload["timeline"] = playback_meta["timeline"]
    if playback_meta.get("flow_plan_summary") is not None:
        payload["flow_plan_summary"] = playback_meta["flow_plan_summary"]
    if playback_meta.get("delivery_meta") is not None:
        payload["delivery_meta"] = playback_meta["delivery_meta"]
    if playback_meta.get("pitch_hz") is not None:
        payload["pitch_hz"] = playback_meta["pitch_hz"]
    if playback_meta.get("tempo") is not None:
        payload["tempo"] = playback_meta["tempo"]
    if playback_meta.get("voice1_storyteller_dsp") is not None:
        payload["voice1_storyteller_dsp"] = playback_meta["voice1_storyteller_dsp"]
    if quota_info and quota_info.get("quota"):
        payload["daily_usage"] = quota_info["quota"]
    if is_sample:
        payload["sample_url"] = cache_busted_url
    return payload


async def _execute_recitation(
    req: SynthesizeRequest,
    request: Request,
    is_sample: bool = False,
    response: Optional[Response] = None,
    creator: Optional[Dict[str, Any]] = None,
) -> dict:
    """Shared synthesis handler for both Sample (First 2 Lines) and Master MP3 generation."""
    assert_same_origin(request)

    from backend.services.r2_audio_cache import normalize_text_for_tts_and_cache
    raw_script = normalize_text_for_tts_and_cache(req.script or "")
    if not raw_script:
        detail = "Please paste your shayari first to preview a sample." if is_sample else "Script text cannot be empty."
        raise HTTPException(status_code=400, detail=detail)

    prod_enforced = is_production_auth_enforced()
    if creator is None:
        from backend.services.user_auth import build_actor_context, verify_google_session_cookie

        g_sess_pre = verify_google_session_cookie(request)
        if g_sess_pre is not None:
            ig_pre = await asyncio.to_thread(get_session, request, allow_yt_session=True, allow_local_fallback=False)
            if ig_pre and not ig_pre.get("is_local_fallback"):
                creator = ig_pre
            else:
                pre_actor = await asyncio.to_thread(build_actor_context, request, ig_session=None)
                creator = _creator_dict_from_google(g_sess_pre, is_owner=pre_actor.is_owner)
        elif prod_enforced:
            creator = await asyncio.to_thread(require_auth, request, allow_yt_session=True, allow_local_fallback_in_dev=False)
        else:
            creator = await asyncio.to_thread(get_session, request, allow_yt_session=True, allow_local_fallback=True)

    extra_custom_voices = await asyncio.to_thread(_get_caller_custom_voices_sync, request, creator=creator)
    if _is_locked_kavya_voice(req.voice):
        await asyncio.to_thread(require_kavya_access, request, creator=creator)
    else:
        _assert_voice_owner_access(req.voice, request, creator=creator, extra_voices=extra_custom_voices)

    intro_cfg = req.intro_story
    use_dual_intro = bool(intro_cfg and intro_cfg.enabled and (intro_cfg.text or "").strip())
    unified_voice = (req.voice or "hi-IN-MadhurNeural").strip() or "hi-IN-MadhurNeural"
    explicit_intro_voice = (
        str(req.intro_voice or "").strip()
        or str((intro_cfg.voice_id if intro_cfg else "") or "").strip()
        or str((intro_cfg.intro_voice if intro_cfg else "") or "").strip()
    )
    resolved_intro_voice = explicit_intro_voice or unified_voice
    if use_dual_intro and resolved_intro_voice != unified_voice:
        if _is_locked_kavya_voice(resolved_intro_voice):
            await asyncio.to_thread(require_kavya_access, request, creator=creator)
        else:
            _assert_voice_owner_access(resolved_intro_voice, request, creator=creator, extra_voices=extra_custom_voices)
    from backend.services.credential_resolver import (
        resolve_studio_availability_for_actor,
        resolve_tts_credentials,
        scrub_secrets,
    )
    actor, _caller_sess, caller_is_owner = await asyncio.to_thread(
        _resolve_studio_actor_sync,
        request,
        creator=creator,
        allow_local_owner_fallback=True,
    )
    req_engine_ov = str(req.engine_override or "").strip().lower()
    req_engine_base = str(req.engine or "").strip().lower()
    req_mode_raw = str(req.engine_mode if req.engine_mode is not None else "manual").strip().lower() or "manual"
    if req_mode_raw not in ("auto", "manual"):
        raise HTTPException(
            status_code=400,
            detail=f"Invalid engine_mode '{req.engine_mode}'. Must be 'auto' or 'manual'.",
            headers=NO_STORE_HEADERS,
        )
    req_studio_vid = str(req.studio_voice_id or "").strip() or None
    explicit_paid_req = (
        req_engine_ov in ("chirp3_hd", "google-chirp3-hd", "google", "chirp3", "azure-f0", "azure", "azure_speech")
        or req_engine_base in ("chirp3_hd", "google-chirp3-hd", "google", "chirp3", "azure-f0", "azure", "azure_speech")
    )

    is_auto_or_cloud_intent = bool(explicit_paid_req or req_mode_raw == "auto" or req_studio_vid)
    actor_studio_avail = (
        await asyncio.to_thread(resolve_studio_availability_for_actor, actor)
        if is_auto_or_cloud_intent
        else {
            "can_use_auto_mode": bool(caller_is_owner),
            "key_source": "free",
            "chirp_available": False,
            "azure_available": False,
        }
    )
    can_use_auto = bool(caller_is_owner or actor_studio_avail.get("can_use_auto_mode"))
    if is_auto_or_cloud_intent and not can_use_auto:
        raise HTTPException(
            status_code=403,
            detail="Sign in with Google and save your own Studio AI key (BYOK), or switch to free Manual Edge-TTS mode.",
            headers=NO_STORE_HEADERS,
        )

    from backend.pacing_presets import detect_content_format
    from backend.pronunciation_store import get_store_diagnostics, sync_store_if_stale
    from backend.quota_guard import can_spend, is_provider_configured
    from backend.services.rate_limit import get_daily_usage
    from backend.tts_engine import resolve_active_primary_cloud_engine
    from backend.voice_registry import normalize_studio_pace_bias, resolve_studio_voice_profile, resolve_voice_info

    paid_req_for_router = req_engine_ov or (
        req_engine_base
        if req_engine_base in ("chirp3_hd", "google-chirp3-hd", "google", "chirp3", "azure-f0", "azure", "azure_speech")
        else None
    )
    want_auto_creds = bool(can_use_auto and (paid_req_for_router or req_mode_raw == "auto"))
    need_owner_provider_checks = bool(caller_is_owner and not paid_req_for_router and req_mode_raw == "auto")
    is_smart_sel = (not req_studio_vid) or req_studio_vid.lower() in ("smart_auto", "auto", "smart_auto_male", "smart_auto_female")
    want_google_spend = bool(need_owner_provider_checks and (is_smart_sel or "chirp" in (req_studio_vid or "").lower()))
    want_azure_spend = bool(need_owner_provider_checks and is_smart_sel)
    is_supabase_creator = bool(creator and str(creator.get("auth_type") or "") != "google")
    want_daily_usage = bool(prod_enforced and is_supabase_creator)

    async def _noop_none() -> Any:
        return None

    (
        merged_lexicon,
        cur_u_pre,
        cred_google,
        cred_azure,
        owner_chirp_cfg_pre,
        owner_azure_cfg_pre,
        can_google_owner_pre,
        can_azure_owner_pre,
    ) = await asyncio.gather(
        asyncio.to_thread(_get_caller_merged_lexicon_sync, req.pronunciation_lexicon, request, creator=creator),
        asyncio.to_thread(get_daily_usage, creator["profile_id"]) if want_daily_usage else _noop_none(),
        asyncio.to_thread(resolve_tts_credentials, actor, "google-chirp3-hd") if want_auto_creds else _noop_none(),
        asyncio.to_thread(resolve_tts_credentials, actor, "azure-f0") if want_auto_creds else _noop_none(),
        asyncio.to_thread(is_provider_configured, "google") if need_owner_provider_checks else _noop_none(),
        asyncio.to_thread(is_provider_configured, "azure") if need_owner_provider_checks else _noop_none(),
        asyncio.to_thread(can_spend, "google", len(raw_script)) if want_google_spend else _noop_none(),
        asyncio.to_thread(can_spend, "azure", len(raw_script)) if want_azure_spend else _noop_none(),
    )
    has_chirp_cfg_pre = bool(owner_chirp_cfg_pre or (cred_google is not None)) if caller_is_owner else bool(cred_google is not None)
    has_azure_cfg_pre = bool(owner_azure_cfg_pre or (cred_azure is not None)) if caller_is_owner else bool(cred_azure is not None)
    can_google_pre = can_google_owner_pre if caller_is_owner else bool(cred_google is not None)
    can_azure_pre = can_azure_owner_pre if caller_is_owner else bool(cred_azure is not None)
    _secret_bag: List[str] = []
    for _cr in (cred_google, cred_azure):
        if _cr is not None:
            _secret_bag.extend(_cr.scrub_values)

    # Guarantee read-your-own-writes across stateless Vercel containers
    synced_lex_hash = await asyncio.to_thread(
        sync_store_if_stale,
        req.expected_lexicon_hash,
        merged_lexicon,
        is_owner=caller_is_owner,
    )

    eff_pace_bias = normalize_studio_pace_bias(getattr(req, "studio_pace_bias", "poetic"))
    v_meta_resolved: Optional[Dict[str, Any]] = None
    try:
        v_meta_resolved = resolve_voice_info(unified_voice, extra_voices=extra_custom_voices)
    except Exception:
        v_meta_resolved = None
    active_diag_locale = str((v_meta_resolved or {}).get("locale") or unified_voice or "hi-IN")
    req_content_mode = str(req.content_mode or "auto").strip().lower()
    detected_format = detect_content_format(raw_script, requested_mode=req_content_mode)

    studio_profile: Optional[Dict[str, Any]] = None
    engine_mode_used = "manual"
    pre_can_spend_google: Optional[bool] = None
    if can_use_auto and paid_req_for_router:
        engine_mode_used = "auto"
        if paid_req_for_router in ("chirp3_hd", "google-chirp3-hd", "google", "chirp3"):
            active_tts_engine = "google-chirp3-hd"
        else:
            active_tts_engine = "azure-f0"
        if req_studio_vid and req_studio_vid.lower() not in ("smart_auto", "auto", "smart_auto_male", "smart_auto_female"):
            try:
                studio_profile = resolve_studio_voice_profile(
                    req_studio_vid,
                    language=str(req.script_mode or active_diag_locale),
                    content_format=detected_format,
                    mood=req.emotion or "neutral",
                    has_chirp_key=True if caller_is_owner else has_chirp_cfg_pre,
                    has_azure_key=True if caller_is_owner else has_azure_cfg_pre,
                    gender_hint=str((v_meta_resolved or {}).get("gender") or ""),
                    pace_bias=eff_pace_bias,
                )
                active_tts_engine = str(studio_profile.get("engine") or active_tts_engine)
            except ValueError as sve:
                raise HTTPException(status_code=400, detail=str(sve), headers=NO_STORE_HEADERS)
    elif can_use_auto and req_mode_raw == "auto":
        engine_mode_used = "auto"
        if caller_is_owner:
            if is_smart_sel:
                eff_chirp_smart = bool(has_chirp_cfg_pre and can_google_pre)
                eff_azure_smart = bool(has_azure_cfg_pre and can_azure_pre)
                pre_can_spend_google = bool(can_google_pre)
            else:
                eff_chirp_smart = True
                eff_azure_smart = True
                pre_can_spend_google = bool(can_google_pre)
        else:
            eff_chirp_smart = bool(has_chirp_cfg_pre)
            eff_azure_smart = bool(has_azure_cfg_pre)
            pre_can_spend_google = bool(has_chirp_cfg_pre)
        s_mode_str = str(req.script_mode or "").strip().lower()
        studio_lang = (
            "ur"
            if (s_mode_str.startswith("ur") or active_diag_locale.lower().startswith("ur"))
            else ("en" if (s_mode_str in ("hinglish", "english", "en") or active_diag_locale.lower().startswith("en")) else "hi")
        )
        try:
            studio_profile = resolve_studio_voice_profile(
                req_studio_vid or "smart_auto",
                language=studio_lang,
                content_format=detected_format,
                mood=req.emotion or "neutral",
                has_chirp_key=eff_chirp_smart,
                has_azure_key=eff_azure_smart,
                gender_hint=str((v_meta_resolved or {}).get("gender") or ""),
                pace_bias=eff_pace_bias,
            )
        except ValueError as sve:
            raise HTTPException(status_code=400, detail=str(sve), headers=NO_STORE_HEADERS)
        active_tts_engine = str(studio_profile.get("engine") or "edge-tts")
    else:
        engine_mode_used = "manual"
        active_tts_engine = resolve_active_primary_cloud_engine(
            estimated_chars=max(1, len(raw_script)),
            engine_override=None,
            is_owner=False,
        )

    if not caller_is_owner:
        if active_tts_engine == "google-chirp3-hd" and cred_google is None:
            raise HTTPException(
                status_code=403,
                detail="Save your Google Cloud TTS BYOK key (or pick a voice for your configured provider).",
                headers=NO_STORE_HEADERS,
            )
        if active_tts_engine == "azure-f0" and cred_azure is None:
            raise HTTPException(
                status_code=403,
                detail="Save your Azure Speech BYOK key (or pick a voice for your configured provider).",
                headers=NO_STORE_HEADERS,
            )

    recitation_key_source = (
        "owner"
        if caller_is_owner
        else ("user_byok" if active_tts_engine in ("google-chirp3-hd", "azure-f0") else "free")
    )
    runtime_mode = active_tts_engine

    # Collect explicit override telemetry WITHOUT pre-mutating raw_script before Two-Phase placeholder locking
    from backend.pronunciation_engine import (
        apply_explicit_overrides_locked,
        apply_pronunciation_rules,
        normalize_poem_overrides,
    )
    norm_poem_ov = normalize_poem_overrides(req.poem_overrides)
    pron_res = apply_pronunciation_rules(
        display_text=raw_script,
        voice_id=unified_voice,
        lexicon_entries=merged_lexicon,
        provider="plain",
        include_curated_defaults=False,
        voice_meta=v_meta_resolved,
        poem_overrides=norm_poem_ov or None,
    )
    effective_script = raw_script
    applied_pron_rules = pron_res["applied_rules"]
    _, _, locked_ov_rules = apply_explicit_overrides_locked(
        raw_script,
        voice_id=unified_voice,
        lexicon_entries=merged_lexicon,
        voice_meta=v_meta_resolved,
        poem_overrides=norm_poem_ov or None,
    )
    protected_pron_terms = [
        r["from"] for r in locked_ov_rules if r.get("from")
    ] + [
        r["to"] for r in locked_ov_rules if r.get("to")
    ]

    effective_cm_for_units = detected_format if req_content_mode in ("", "auto") or req_content_mode not in ("poem", "story") else req_content_mode
    units = parse_into_recitation_units(raw_script, is_auto_format=False, content_mode=effective_cm_for_units)
    if not units or not any(u["type"] == "phrase" for u in units):
        raise HTTPException(status_code=400, detail="No readable poetic lines found in script.")

    from backend.services.rate_limit import get_daily_usage
    from backend.services.r2_audio_cache import (
        build_audio_cache_key,
        compute_lexicon_fingerprint,
        decode_dry_stem_bytes,
        encode_dry_stem_bytes,
        get_dsp_version_fingerprint,
        r2_cache_get_bytes,
        r2_cache_get_json,
        r2_cache_put_bytes,
        r2_cache_put_json,
    )
    from backend.services.r2_storage import build_user_r2_key, is_r2_configured, opaque_user_hash, upload_media_bytes

    uid_for_r2 = (
        (creator or {}).get("profile_id")
        or (actor.user_id if actor.is_authenticated else ("anonymous" if not prod_enforced else ""))
    )
    r2_ready = bool(is_r2_configured() and uid_for_r2)
    has_poem_overrides = bool(norm_poem_ov)
    want_cache = bool(r2_ready and not req.bypass_cache and not has_poem_overrides)
    eff_pacing_preset_id = str(req.pacing_preset_id or "auto").strip() or "auto"
    lex_fp = synced_lex_hash or compute_lexicon_fingerprint(merged_lexicon)
    studio_lex_fp = compute_lexicon_fingerprint(merged_lexicon, include_auto_learned=False)
    cache_lex_fp = studio_lex_fp if active_tts_engine in ("google-chirp3-hd", "azure-f0") else lex_fp
    pre_quota_info: Optional[Dict[str, Any]] = None
    if want_daily_usage and creator:
        cur_u = cur_u_pre if cur_u_pre is not None else await asyncio.to_thread(get_daily_usage, creator["profile_id"])
        pre_quota_info = {"allowed": int(cur_u.get("tts_remaining", 0)) > 0, "quota": cur_u}
        if not pre_quota_info["allowed"]:
            from backend.services.rate_limit import _polite_limit_message
            raise HTTPException(status_code=429, detail=_polite_limit_message("tts", cur_u), headers=NO_STORE_HEADERS)

    from backend.pitch_delivery import TEMPO_DEFAULT, clamp_pitch_hz, clamp_tempo
    eff_flow = False if req.auto_emotional_flow is None else bool(req.auto_emotional_flow)
    eff_emotion = (req.emotion or "neutral") if eff_flow else "neutral"
    eff_intensity = (req.emotion_intensity or "balanced") if eff_flow else "balanced"
    eff_speed = clamp_tempo(req.tempo if req.tempo is not None else (req.speed if req.speed is not None else TEMPO_DEFAULT))
    eff_pitch = clamp_pitch_hz(req.pitch_hz if req.pitch_hz is not None else (req.pitch if req.pitch is not None else 0))
    eff_pause = req.pause_scale if req.pause_scale is not None else 1.00
    eff_soundscape = req.soundscape_id or "khamoshi"
    eff_vol = req.soundscape_volume if req.soundscape_volume is not None else 45.0
    eff_duck = True if req.auto_duck is None else bool(req.auto_duck)
    eff_ambient = True if req.add_ambient is None else bool(req.add_ambient)
    eff_role = str(req.voice_role).strip() if req.voice_role else None
    intro_spec = {
        "enabled": True,
        "text": (intro_cfg.text or "").strip()[:1500],
        "voice_id": resolved_intro_voice,
        "handover_pause_ms": int(intro_cfg.handover_pause_ms or 1200),
    } if (use_dual_intro and intro_cfg) else None

    master_mp3_key = master_meta_key = dry_meta_key = master_sha = ""
    cache_common: Dict[str, Any] = {}
    if want_cache:
        dsp_fp = get_dsp_version_fingerprint()
        u_hash = (
            opaque_user_hash(uid_for_r2)
            if caller_is_owner
            else (f"user_{actor.uid_hash}" if (actor.is_authenticated and actor.uid_hash) else opaque_user_hash(uid_for_r2))
        )
        cache_common = {
            "voice_id": unified_voice,
            "user_hash": u_hash,
            "runtime_mode": runtime_mode,
            "engine": active_tts_engine,
            "tts_engine": active_tts_engine,
            "text": raw_script,
            "script": req.script_mode or "auto",
            "content_mode": effective_cm_for_units,
            "is_sample": is_sample,
            "mood": eff_emotion,
            "emotion_intensity": eff_intensity,
            "reciter_style": req.reciter_style,
            "tempo": eff_speed,
            "pitch": eff_pitch,
            "pitch_hz": eff_pitch,
            "pause_scale": eff_pause,
            "auto_emotional_flow": eff_flow,
            "voice_role": eff_role,
            "intro_story": intro_spec,
            "lexicon_hash": cache_lex_fp,
            "pacing_preset_id": eff_pacing_preset_id,
            "poem_overrides": norm_poem_ov or None,
            "dsp_version": dsp_fp,
            "studio_voice_id": str(studio_profile["voice_id"]) if (studio_profile and active_tts_engine in ("google-chirp3-hd", "azure-f0")) else None,
            "content_format": detected_format if (engine_mode_used == "auto") else None,
            "pace_bias": eff_pace_bias if (engine_mode_used == "auto" or active_tts_engine in ("google-chirp3-hd", "azure-f0")) else None,
        }
        master_mp3_key, master_meta_key, master_sha = build_audio_cache_key(
            "master",
            soundscape_id=eff_soundscape,
            soundscape_volume=eff_vol,
            auto_duck=eff_duck,
            add_ambient=eff_ambient,
            **cache_common,
        )
        _, dry_meta_key, dry_sha = build_audio_cache_key("dry_stem", **cache_common)

        # Tier 1: Master Cache lookup
        # Strict Manual Determinism: NEVER hijack `engine_mode == "manual"` with a cached Chirp/Azure master!
        async def _try_master_hit(mp3_k: str, meta_k: str, sha_v: str):
            if not (mp3_k and meta_k):
                return None
            c_mp3, c_meta = await asyncio.gather(
                asyncio.to_thread(r2_cache_get_bytes, mp3_k),
                asyncio.to_thread(r2_cache_get_json, meta_k),
            )
            if c_mp3 and isinstance(c_meta, dict) and isinstance(c_meta.get("playback_meta"), dict):
                return c_mp3, c_meta, sha_v, mp3_k
            return None

        hit_res = await _try_master_hit(master_mp3_key, master_meta_key, master_sha)
        if hit_res is None and (caller_is_owner or (engine_mode_used == "auto" and can_use_auto)) and (
            (engine_mode_used == "auto" and not paid_req_for_router)
            or active_tts_engine == "google-chirp3-hd"
        ):
            # Gather all unique Studio fallback cache candidates strictly inside caller's namespace & allowed engines
            studio_fb_candidates = []
            seen_studio_mp3_keys = {master_mp3_key}
            if engine_mode_used == "auto" and not paid_req_for_router:
                allowed_fb_engines: List[str] = []
                if caller_is_owner or (cred_google is not None):
                    allowed_fb_engines.append("google-chirp3-hd")
                if caller_is_owner or (cred_azure is not None):
                    allowed_fb_engines.append("azure-f0")
                for studio_eng in allowed_fb_engines:
                    cand_sv = (
                        str(studio_profile.get("voice_id") or "")
                        if (studio_profile and studio_profile.get("engine") == studio_eng)
                        else (str(studio_profile.get("fallback_voice_id") or "") if (studio_profile and studio_profile.get("fallback_engine") == studio_eng) else None)
                    )
                    for try_sv in (([cand_sv, None] if cand_sv else [None])):
                        for try_cf in (detected_format, None):
                            st_common = {
                                **cache_common,
                                "engine": studio_eng,
                                "tts_engine": studio_eng,
                                "runtime_mode": studio_eng,
                                "lexicon_hash": studio_lex_fp,
                                "studio_voice_id": try_sv,
                                "content_format": try_cf,
                                "pace_bias": eff_pace_bias,
                            }
                            s_mp3_k, s_meta_k, s_sha = build_audio_cache_key(
                                "master",
                                soundscape_id=eff_soundscape,
                                soundscape_volume=eff_vol,
                                auto_duck=eff_duck,
                                add_ambient=eff_ambient,
                                **st_common,
                            )
                            if s_mp3_k not in seen_studio_mp3_keys:
                                seen_studio_mp3_keys.add(s_mp3_k)
                                studio_fb_candidates.append((s_mp3_k, s_meta_k, s_sha))
            if caller_is_owner and active_tts_engine == "google-chirp3-hd":
                can_google_spend = (
                    pre_can_spend_google
                    if pre_can_spend_google is not None
                    else await asyncio.to_thread(can_spend, "google", len(raw_script))
                )
                if not can_google_spend:
                    fb_az_sv = (
                        str(studio_profile.get("fallback_voice_id") or "")
                        if (studio_profile and studio_profile.get("fallback_engine") == "azure-f0")
                        else None
                    )
                    az_common = {
                        **cache_common,
                        "engine": "azure-f0",
                        "tts_engine": "azure-f0",
                        "runtime_mode": "azure-f0",
                        "lexicon_hash": studio_lex_fp,
                        "studio_voice_id": fb_az_sv,
                        "pace_bias": eff_pace_bias,
                    }
                    az_mp3_k, az_meta_k, az_sha = build_audio_cache_key(
                        "master",
                        soundscape_id=eff_soundscape,
                        soundscape_volume=eff_vol,
                        auto_duck=eff_duck,
                        add_ambient=eff_ambient,
                        **az_common,
                    )
                    if az_mp3_k not in seen_studio_mp3_keys:
                        seen_studio_mp3_keys.add(az_mp3_k)
                        studio_fb_candidates.append((az_mp3_k, az_meta_k, az_sha))
            if studio_fb_candidates:
                fb_results = await asyncio.gather(
                    *(_try_master_hit(k1, k2, sh) for k1, k2, sh in studio_fb_candidates)
                )
                hit_res = next((r for r in fb_results if r is not None), None)

        if hit_res is not None:
            cached_mp3, cached_meta, hit_sha, hit_mp3_key = hit_res
            cached_filename = f"{'dual_' if use_dual_intro else ''}cached_{hit_sha[:12]}.mp3"
            try:
                await asyncio.to_thread((OUTPUT_STATIC_DIR / cached_filename).write_bytes, cached_mp3)
            except Exception:
                pass
            r2_pub = (os.environ.get("R2_PUBLIC_URL") or "").strip().rstrip("/")
            r2_url = f"{r2_pub}/{hit_mp3_key}" if r2_pub else None
            cached_engine = str(cached_meta["playback_meta"].get("tts_engine") or active_tts_engine)
            cached_voice_for_insp = str(cached_meta["playback_meta"].get("studio_voice_selected") or cached_meta["playback_meta"].get("cloud_voice_id") or unified_voice)
            if response is not None:
                response.headers["X-Mehfil-Cache"] = "HIT"
                response.headers["X-Mehfil-Cache-Layer"] = "r2_master"
                response.headers["X-TTS-Engine"] = f"r2-cache:{cached_engine}"
            harvest_hit = await _run_auto_skill_harvest_if_owner(
                is_owner=caller_is_owner,
                engine_mode_used=engine_mode_used,
                raw_script=raw_script,
                locale=active_diag_locale,
                merged_lexicon=merged_lexicon,
            )
            if isinstance(harvest_hit, dict) and harvest_hit.get("lexicon_hash"):
                lex_fp = str(harvest_hit["lexicon_hash"])
            insp_spoken: Optional[str] = None
            insp_ov: Optional[List[Dict[str, str]]] = None
            owner_diag_hit: Optional[Dict[str, Any]] = None
            if caller_is_owner:
                insp_spoken, insp_ov = _compute_spoken_inspector_fields(
                    units=units,
                    voice_id=cached_voice_for_insp,
                    lexicon_entries=merged_lexicon,
                    poem_overrides=norm_poem_ov or None,
                    protected_terms=protected_pron_terms,
                    engine_used=cached_engine,
                    voice_meta=v_meta_resolved,
                    content_mode=effective_cm_for_units,
                    source_script=req.source_script,
                    intro_story=intro_cfg if use_dual_intro else None,
                    extra_voices=extra_custom_voices,
                )
                owner_diag_hit = await asyncio.to_thread(get_store_diagnostics, active_diag_locale)
            return await _build_recitation_payload(
                filename=cached_filename,
                audio_bytes=cached_mp3,
                duration_sec=float(cached_meta.get("duration_sec") or 0.0),
                file_size=len(cached_mp3),
                units_count=int(cached_meta.get("units_processed") or len(units)),
                playback_meta=cached_meta["playback_meta"],
                applied_pron_rules=cached_meta.get("pronunciation_applied") or applied_pron_rules,
                r2_audio_url=r2_url,
                r2_audio_key=hit_mp3_key,
                quota_info=pre_quota_info,
                is_sample=is_sample,
                cache_hit=True,
                cache_layer="r2_master",
                tts_engine=cached_engine,
                lexicon_hash=lex_fp,
                pacing_preset_id=eff_pacing_preset_id,
                detected_format=detected_format,
                raw_script_text=raw_script,
                active_diag_locale=active_diag_locale,
                is_owner=caller_is_owner,
                spoken_text_sent=insp_spoken,
                overrides_applied=insp_ov,
                owner_diagnostics=owner_diag_hit,
                engine_mode_used=engine_mode_used,
                poem_overrides_count=len(norm_poem_ov),
                harvest_stats=harvest_hit,
                r2_audio_cached=True,
                key_source=(
                    "owner"
                    if caller_is_owner
                    else ("user_byok" if cached_engine in ("google-chirp3-hd", "azure-f0") else "free")
                ),
                owner_user_id=uid_for_r2,
            )

    quota_info: Optional[Dict[str, Any]] = None
    consumed_tts_quota = False
    if want_daily_usage and creator:
        allowed, quota_info = await asyncio.to_thread(check_and_consume_daily_quota, creator["profile_id"], "tts")
        if not allowed:
            raise HTTPException(status_code=429, detail=quota_info["message"], headers=NO_STORE_HEADERS)
        consumed_tts_quota = True

    mode_label = "SAMPLE" if is_sample else "SYNTHESIS"
    print(f"🎙️ [{mode_label}]: Voice={req.voice} | Pitch={eff_pitch:+d}Hz | Tempo={eff_speed:.2f}x | AutoFlow={eff_flow} | Soundscape={req.soundscape_id} ({req.soundscape_volume}%)")

    effective_source_script = req.source_script

    try:
        cache_hit = False
        cache_layer = "miss"
        dry_stem_segment = None

        # Tier 2: Dry-Vocal Stem Cache lookup (skips TTS + vocal DSP; only remixes soundscape)
        dry_hit_loaded = False
        if want_cache and dry_meta_key:
            dry_meta_doc = await asyncio.to_thread(r2_cache_get_json, dry_meta_key)
            if isinstance(dry_meta_doc, dict) and dry_meta_doc.get("stem_key") and isinstance(dry_meta_doc.get("playback_meta"), dict):
                stem_bytes = await asyncio.to_thread(r2_cache_get_bytes, str(dry_meta_doc["stem_key"]))
                if stem_bytes:
                    try:
                        from backend.tts_engine import master_from_dry_stem_segment
                        dry_seg = await asyncio.to_thread(
                            decode_dry_stem_bytes,
                            stem_bytes,
                            str(dry_meta_doc.get("stem_ext") or "flac"),
                        )
                        output_path, duration_sec, file_size, playback_meta = await master_from_dry_stem_segment(
                            dry_segment=dry_seg,
                            dry_meta=dry_meta_doc["playback_meta"],
                            soundscape_id=eff_soundscape,
                            soundscape_volume=eff_vol,
                            auto_duck=eff_duck,
                            add_ambient=eff_ambient,
                            is_sample=is_sample,
                            is_dual_voice=bool(dry_meta_doc.get("is_dual_voice")),
                            content_mode=effective_cm_for_units,
                        )
                        dry_hit_loaded = True
                        cache_hit = True
                        cache_layer = "r2_dry_stem"
                    except Exception as stem_exc:
                        print(f"[TTS-R2] Dry-stem reuse skipped: {redact_sensitive_text(stem_exc)}")

        if not dry_hit_loaded:
            _synth_extra = {
                "google_api_key": cred_google.api_key if cred_google else None,
                "azure_api_key": cred_azure.api_key if cred_azure else None,
                "azure_region": cred_azure.region if cred_azure else None,
                "allow_quota_debit": bool(caller_is_owner),
                "allow_owner_learning": bool(caller_is_owner),
            }
            if use_dual_intro and intro_cfg:
                from backend.tts_engine import synthesize_dual_voice_master
                output_path, duration_sec, file_size, playback_meta = await synthesize_dual_voice_master(
                    intro_text=(intro_cfg.text or "").strip()[:1500],
                    intro_voice_key=resolved_intro_voice,
                    handover_pause_ms=int(intro_cfg.handover_pause_ms or 1200),
                    poem_units=units,
                    poem_voice_key=unified_voice,
                    emotion_key=eff_emotion,
                    emotion_intensity=eff_intensity,
                    reciter_style=req.reciter_style,
                    speed=eff_speed,
                    pitch=eff_pitch,
                    pitch_hz=eff_pitch,
                    tempo=eff_speed,
                    pause_scale=eff_pause,
                    soundscape_id=eff_soundscape,
                    soundscape_volume=eff_vol,
                    auto_duck=eff_duck,
                    add_ambient=eff_ambient,
                    ambient_volume_db=req.ambient_volume_db if req.ambient_volume_db is not None else -20.0,
                    full_script=effective_script,
                    bypass_cache=bool(req.bypass_cache),
                    is_sample=is_sample,
                    source_script=effective_source_script,
                    script_mode=req.script_mode,
                    protected_terms=protected_pron_terms,
                    pronunciation_lexicon=merged_lexicon,
                    content_mode=effective_cm_for_units,
                    auto_emotional_flow=eff_flow,
                    voice_role=eff_role,
                    capture_dry_stem=want_cache,
                    extra_voices=extra_custom_voices,
                    include_rhythm_critique=bool(req.include_rhythm_critique),
                    engine=active_tts_engine,
                    poem_overrides=norm_poem_ov or None,
                    pacing_preset_id=eff_pacing_preset_id,
                    studio_profile=studio_profile,
                    pace_bias=eff_pace_bias,
                    **_filter_supported_kwargs(synthesize_dual_voice_master, _synth_extra),
                )
            else:
                output_path, duration_sec, file_size, playback_meta = await synthesize_shayari_pipeline(
                    units=units,
                    engine=active_tts_engine,
                    voice_key=unified_voice,
                    emotion_key=eff_emotion,
                    emotion_intensity=eff_intensity,
                    reciter_style=req.reciter_style,
                    speed=eff_speed,
                    pitch=eff_pitch,
                    pitch_hz=eff_pitch,
                    tempo=eff_speed,
                    pause_scale=eff_pause,
                    soundscape_id=eff_soundscape,
                    soundscape_volume=eff_vol,
                    auto_duck=eff_duck,
                    add_ambient=eff_ambient,
                    ambient_volume_db=req.ambient_volume_db if req.ambient_volume_db is not None else -20.0,
                    full_script=effective_script,
                    bypass_cache=bool(req.bypass_cache),
                    is_sample=is_sample,
                    source_script=effective_source_script,
                    script_mode=req.script_mode,
                    protected_terms=protected_pron_terms,
                    pronunciation_lexicon=merged_lexicon,
                    content_mode=effective_cm_for_units,
                    auto_emotional_flow=eff_flow,
                    voice_role=eff_role,
                    capture_dry_stem=want_cache,
                    extra_voices=extra_custom_voices,
                    include_rhythm_critique=bool(req.include_rhythm_critique),
                    poem_overrides=norm_poem_ov or None,
                    pacing_preset_id=eff_pacing_preset_id,
                    studio_profile=studio_profile,
                    pace_bias=eff_pace_bias,
                    **_filter_supported_kwargs(synthesize_shayari_pipeline, _synth_extra),
                )
            dry_stem_segment = playback_meta.pop("_dry_stem_segment", None)

        filename = output_path.name
        audio_bytes = await asyncio.to_thread(output_path.read_bytes)
        r2_audio_url = None
        r2_audio_key = None

        rendered_engine = str(playback_meta.get("tts_engine") or active_tts_engine or "edge-tts")
        if want_cache and not cache_hit and rendered_engine != active_tts_engine and cache_common:
            # Ensure a transient failover render never poisons a higher-tier engine's cache key
            fb_sv = (
                str(playback_meta.get("cloud_voice_id") or "")
                if rendered_engine in ("google-chirp3-hd", "azure-f0")
                else None
            )
            cache_common = {
                **cache_common,
                "engine": rendered_engine,
                "tts_engine": rendered_engine,
                "runtime_mode": rendered_engine,
                "lexicon_hash": studio_lex_fp if rendered_engine in ("google-chirp3-hd", "azure-f0") else lex_fp,
                "studio_voice_id": fb_sv,
            }
            master_mp3_key, master_meta_key, master_sha = build_audio_cache_key(
                "master",
                soundscape_id=eff_soundscape,
                soundscape_volume=eff_vol,
                auto_duck=eff_duck,
                add_ambient=eff_ambient,
                **cache_common,
            )
            _, dry_meta_key, dry_sha = build_audio_cache_key("dry_stem", **cache_common)

        r2_audio_cached_live = bool(cache_hit)
        try:
            if want_cache and master_mp3_key and master_meta_key:
                master_meta_payload = {
                    "duration_sec": duration_sec,
                    "units_processed": len(units),
                    "playback_meta": playback_meta,
                    "pronunciation_applied": applied_pron_rules,
                }
                upload_tasks = [
                    asyncio.to_thread(r2_cache_put_bytes, master_mp3_key, audio_bytes, content_type="audio/mpeg"),
                    asyncio.to_thread(r2_cache_put_json, master_meta_key, master_meta_payload),
                ]
                has_bgm_now = bool(eff_ambient and eff_soundscape and eff_soundscape != "none" and float(eff_vol or 0) > 0)
                if not dry_hit_loaded and dry_stem_segment is not None and dry_meta_key and has_bgm_now:
                    stem_bytes, stem_ext, stem_ct = await asyncio.to_thread(encode_dry_stem_bytes, dry_stem_segment)
                    stem_key, _, _ = build_audio_cache_key(
                        "dry_stem",
                        stem_ext=stem_ext,
                        **{**cache_common},  # type: ignore[arg-type]
                    )
                    dry_meta_payload = {
                        "stem_key": stem_key,
                        "stem_ext": stem_ext,
                        "is_dual_voice": bool(use_dual_intro and intro_cfg),
                        "playback_meta": playback_meta,
                    }
                    upload_tasks.append(asyncio.to_thread(r2_cache_put_bytes, stem_key, stem_bytes, content_type=stem_ct))
                    upload_tasks.append(asyncio.to_thread(r2_cache_put_json, dry_meta_key, dry_meta_payload))
                results = await asyncio.gather(*upload_tasks, return_exceptions=True)
                mp3_up = results[0] if results and isinstance(results[0], dict) else None
                if mp3_up and mp3_up.get("key") and mp3_up.get("storage_provider") != "local_exports":
                    r2_audio_cached_live = True
                    r2_audio_key = mp3_up["key"]
                    if mp3_up.get("public_https_ready") and mp3_up.get("url"):
                        r2_audio_url = mp3_up["url"]
            elif r2_ready and not has_poem_overrides:
                mp3_key = build_user_r2_key(uid_for_r2, ext="mp3", filename=filename)
                mp3_up = await asyncio.to_thread(
                    upload_media_bytes,
                    audio_bytes,
                    key=mp3_key,
                    content_type="audio/mpeg",
                )
                if mp3_up.get("key") and mp3_up.get("storage_provider") != "local_exports":
                    r2_audio_cached_live = True
                    r2_audio_key = mp3_up["key"]
                    if mp3_up.get("public_https_ready") and mp3_up.get("url"):
                        r2_audio_url = mp3_up["url"]
        except Exception as r2_exc:
            print(f"[TTS-R2] Audio staging/cache skipped: {redact_sensitive_text(r2_exc)}")

        harvest_live = await _run_auto_skill_harvest_if_owner(
            is_owner=caller_is_owner,
            engine_mode_used=engine_mode_used,
            raw_script=raw_script,
            locale=active_diag_locale,
            merged_lexicon=merged_lexicon,
        )
        if isinstance(harvest_live, dict) and harvest_live.get("lexicon_hash"):
            lex_fp = str(harvest_live["lexicon_hash"])

        if response is not None:
            response.headers["X-Mehfil-Cache"] = "HIT" if cache_hit else "MISS"
            response.headers["X-Mehfil-Cache-Layer"] = cache_layer
            response.headers["X-TTS-Engine"] = f"r2-cache:{rendered_engine}" if cache_hit else rendered_engine

        insp_spoken_live: Optional[str] = None
        insp_ov_live: Optional[List[Dict[str, str]]] = None
        owner_diag_live: Optional[Dict[str, Any]] = None
        if caller_is_owner:
            if (not cache_hit) and playback_meta.get("spoken_text_sent") is not None:
                insp_spoken_live = str(playback_meta.get("spoken_text_sent") or "")
                insp_ov_live = list(playback_meta.get("overrides_applied") or [])
            else:
                insp_spoken_live, insp_ov_live = _compute_spoken_inspector_fields(
                    units=units,
                    voice_id=unified_voice,
                    lexicon_entries=merged_lexicon,
                    poem_overrides=norm_poem_ov or None,
                    protected_terms=protected_pron_terms,
                    engine_used=rendered_engine,
                    voice_meta=v_meta_resolved,
                    content_mode=effective_cm_for_units,
                    source_script=req.source_script,
                    intro_story=intro_cfg if use_dual_intro else None,
                    extra_voices=extra_custom_voices,
                )
            owner_diag_live = await asyncio.to_thread(get_store_diagnostics, active_diag_locale)

        return await _build_recitation_payload(
            filename=filename,
            audio_bytes=audio_bytes,
            duration_sec=duration_sec,
            file_size=file_size,
            units_count=len(units),
            playback_meta=playback_meta,
            applied_pron_rules=applied_pron_rules,
            r2_audio_url=r2_audio_url,
            r2_audio_key=r2_audio_key,
            quota_info=quota_info,
            is_sample=is_sample,
            cache_hit=cache_hit,
            cache_layer=cache_layer,
            tts_engine=rendered_engine,
            lexicon_hash=lex_fp,
            pacing_preset_id=eff_pacing_preset_id,
            detected_format=detected_format,
            raw_script_text=raw_script,
            active_diag_locale=active_diag_locale,
            is_owner=caller_is_owner,
            spoken_text_sent=insp_spoken_live,
            overrides_applied=insp_ov_live,
            owner_diagnostics=owner_diag_live,
            engine_mode_used=engine_mode_used,
            poem_overrides_count=len(norm_poem_ov),
            harvest_stats=harvest_live,
            r2_audio_cached=r2_audio_cached_live,
            key_source=(
                "owner"
                if caller_is_owner
                else ("user_byok" if rendered_engine in ("google-chirp3-hd", "azure-f0") else recitation_key_source)
            ),
            owner_user_id=uid_for_r2,
        )
    except ValueError as ve:
        if consumed_tts_quota and creator:
            await asyncio.to_thread(refund_daily_quota, creator["profile_id"], "tts")
        safe_ve = scrub_secrets(ve, _secret_bag)
        print(f"[TTS-ERROR] Validation/Voice error in _execute_recitation: {safe_ve}")
        raise HTTPException(status_code=400, detail=safe_ve, headers=NO_STORE_HEADERS)
    except Exception as e:
        if consumed_tts_quota and creator:
            await asyncio.to_thread(refund_daily_quota, creator["profile_id"], "tts")
        safe_e = scrub_secrets(e, _secret_bag)
        print(f"[TTS-ERROR] Synthesis failed in _execute_recitation: {safe_e}")
        raise HTTPException(status_code=500, detail=safe_e, headers=NO_STORE_HEADERS)


def _enforce_route_rate_limit(
    request: Request,
    bucket: str,
    *,
    user_id: Optional[str] = None,
    max_requests: int = 60,
    window_seconds: int = 60,
    detail: str = "Too many requests right now. Please wait a moment and try again.",
) -> None:
    from backend.services.rate_limit import check_ip_user_rate_limit

    allowed, retry_after = check_ip_user_rate_limit(
        request,
        bucket,
        user_id=user_id,
        max_requests=max_requests,
        window_seconds=window_seconds,
    )
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=detail,
            headers={**NO_STORE_HEADERS, "Retry-After": str(retry_after)},
        )


@app.post("/api/transliterate")
async def api_transliterate(req: TransliterateRequest, request: Request):
    """Bidirectionally converts Hindi, Hinglish, or Urdu input across all three scripts preserving exact spacing."""
    assert_same_origin(request)
    _enforce_route_rate_limit(
        request,
        "transliterate",
        user_id=None,
        max_requests=90,
        window_seconds=60,
        detail="Too many transliteration requests. Please wait a moment.",
    )
    from backend.script_sync import convert_poem_all_scripts
    res = convert_poem_all_scripts(req.script or "", source_script=req.source_script)
    return {"success": True, **res}


@app.post("/api/synthesize")
async def api_synthesize(
    request: Request,
    response: Response,
    creator: Dict[str, Any] = Depends(_dep_require_studio_auth),
):
    """Synthesizes full Shayari master MP3 with selected voice, emotion, style, and soundscape."""
    _enforce_route_rate_limit(
        request,
        "studio_recite",
        user_id=str((creator or {}).get("profile_id") or "local"),
        max_requests=60,
        window_seconds=60,
        detail="Too many synthesis requests. Please pause a few seconds and try again.",
    )
    req = await parse_model_after_auth(request, SynthesizeRequest)
    return await _execute_recitation(req, request, is_sample=False, response=response, creator=creator)


@app.post("/api/recite")
async def api_recite(
    request: Request,
    response: Response,
    creator: Dict[str, Any] = Depends(_dep_require_studio_auth),
):
    """Primary recitation endpoint alias routing to the edge-tts-first 3-stage pipeline."""
    _enforce_route_rate_limit(
        request,
        "studio_recite",
        user_id=str((creator or {}).get("profile_id") or "local"),
        max_requests=60,
        window_seconds=60,
        detail="Too many recitation requests. Please pause a few seconds and try again.",
    )
    req = await parse_model_after_auth(request, SynthesizeRequest)
    return await _execute_recitation(req, request, is_sample=False, response=response, creator=creator)


@app.post("/api/sample")
async def api_sample(
    request: Request,
    response: Response,
    creator: Dict[str, Any] = Depends(_dep_require_studio_auth),
):
    """Sample Recitation (First 2 Lines / Opening Couplet) reading live from Paste Shayari."""
    _enforce_route_rate_limit(
        request,
        "studio_sample",
        user_id=str((creator or {}).get("profile_id") or "local"),
        max_requests=60,
        window_seconds=60,
        detail="Too many sample preview requests. Please wait a moment.",
    )
    req = await parse_model_after_auth(request, SynthesizeRequest)
    return await _execute_recitation(req, request, is_sample=True, response=response, creator=creator)

# --- Universal Pronunciation & Voice Word Fixer Endpoints ---

def _persist_word_preview_file(out_file: Path, mp3_bytes: bytes) -> None:
    from backend.tts_engine import cleanup_stale_exports

    cleanup_stale_exports(OUTPUT_STATIC_DIR, max_age_seconds=3600)
    cleanup_stale_exports(EXPORTS_DIR, max_age_seconds=3600)
    out_file.write_bytes(mp3_bytes)

@app.get("/api/voice/fixes")
async def api_get_voice_fixes():
    """Returns all universal pronunciation corrections."""
    from backend.universal_phonetics import load_all_pronunciation_fixes
    fixes = load_all_pronunciation_fixes()
    return {"success": True, "fixes": fixes, "count": len(fixes)}

@app.post("/api/voice/teach-word")
async def api_voice_teach_word(
    request: Request,
    owner: Dict[str, Any] = Depends(_dep_require_owner),
):
    """Saves a pronunciation correction rule applied across all voice models."""
    req = await parse_model_after_auth(request, VoiceTeachWordRequest)
    from backend.universal_phonetics import save_pronunciation_fix
    res = save_pronunciation_fix(req.word, req.pronunciation)
    return res

@app.delete("/api/voice/teach-word")
async def api_voice_delete_word(
    request: Request,
    owner: Dict[str, Any] = Depends(_dep_require_owner),
    word: str = Query(..., min_length=1, max_length=64),
):
    """Deletes a pronunciation correction rule."""
    from backend.universal_phonetics import delete_pronunciation_fix
    ok = delete_pronunciation_fix(word)
    return {"success": ok, "word": word}

@app.post("/api/voice/preview-word")
async def api_voice_preview_word(
    request: Request,
    response: Response,
    creator: Dict[str, Any] = Depends(_dep_require_studio_auth),
):
    """
    Auditions a word or corrected pronunciation in the currently selected voice, active emotion,
    emotion intensity, pitch, and full user Tempo slider (0.80x-1.25x, unclamped).
    When literal_spelling=True (spelling comparison mode), preserves exact native-script spelling
    so the user can hear genuine pronunciation differences between competing spellings.
    """
    _enforce_route_rate_limit(
        request,
        "voice_preview_word",
        user_id=str((creator or {}).get("profile_id") or "local"),
        max_requests=60,
        window_seconds=60,
        detail="Too many word preview requests. Please wait a moment.",
    )
    req = await parse_model_after_auth(request, VoiceWordPreviewRequest)
    v_id = req.voice_id or req.voice or "hi-IN-MadhurNeural"
    extra_custom_voices = await asyncio.to_thread(_get_caller_custom_voices_sync, request, creator=creator)
    if _is_locked_kavya_voice(v_id):
        await asyncio.to_thread(require_kavya_access, request, creator=creator)
    else:
        _assert_voice_owner_access(v_id, request, creator=creator, extra_voices=extra_custom_voices)

    try:
        from backend.voice_registry import _has_local_indic_runtime, resolve_voice_info, resolve_local_indic_cloud_fallback
        from backend.voice_profiles import apply_voice_profile_acoustic_signature, get_voice_acoustic_profile
        from backend.reader_accent import prepare_professional_reading
        from backend.tts_engine import (
            apply_clean_atempo,
            apply_universal_crisp_warmth_dsp,
            synthesize_short_preview_with_fallback,
        )
        from backend.emotion_engine import compute_emotion_prosody
        from backend.pronunciation_engine import apply_pronunciation_rules
        from backend.services.r2_audio_cache import (
            build_audio_cache_key,
            r2_cache_get_bytes,
            r2_cache_put_bytes,
        )
        from backend.services.r2_storage import is_r2_configured
        import base64
        import io
        import unicodedata

        merged_word_lexicon = await asyncio.to_thread(_get_caller_merged_lexicon_sync, req.pronunciation_lexicon, request, creator=creator)
        v_info = resolve_voice_info(v_id, extra_voices=extra_custom_voices)
        v_eng = str(v_info.get("engine") or "")
        if v_eng in ("local_veena", "local_svara") and not _has_local_indic_runtime():
            v_info = resolve_local_indic_cloud_fallback(v_info)
            v_eng = "edge_tts"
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
                lexicon_entries=merged_word_lexicon,
                provider="plain",
                include_curated_defaults=True,
                forced_mode=forced_mode,
                voice_meta=v_info,
            )
            text_to_speak = (pron_res["plain_text"] or explicit_pron or display_word).strip()
            ssml_preview = pron_res["ssml_text"]
            applied_pron_rules = pron_res["applied_rules"]
        if not text_to_speak:
            raise HTTPException(status_code=400, detail="Word text is required.", headers=NO_STORE_HEADERS)

        protected_word_terms = [
            r["spoken"]
            for r in applied_pron_rules
            if r.get("spoken")
            and (
                r.get("source") in ("explicit_test", "per_voice_override", "learned_global", "user_per_voice", "user_global")
                or str(r.get("source") or "").startswith("user_engine_")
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
            if str(target_info.get("engine") or "edge_tts") in ("edge_tts", "edge-tts", ""):
                from backend.edge_tts_diction import prepare_edge_tts_spoken_text
                e_voice = str(target_info.get("synthesis_voice_id") or target_info.get("id") or v_id)
                prep_edge, _ = prepare_edge_tts_spoken_text(
                    prep_in,
                    voice=e_voice,
                    voice_meta=target_info,
                    lexicon_entries=merged_word_lexicon,
                    protected_terms=protected_word_terms,
                    content_mode="word",
                )
                return prep_edge
            if (target_info.get("id") == "jay-poetic-ai" or v_id == "jay-poetic-ai") and not protected_word_terms:
                prep_in = jay_instance.apply_talaffuz(prep_in)
            prep, _ = prepare_professional_reading(prep_in, target_info, protected_terms=protected_word_terms)
            if target_loc.startswith("en-IN") and re.search(r"[\u0900-\u097F\u0600-\u06FF]", prep):
                from backend.phonetic_trainer import compile_en_in_indian_romanizer
                prep = compile_en_in_indian_romanizer(prep)
            return prep

        from backend.pitch_delivery import TEMPO_DEFAULT, clamp_pitch_hz, clamp_tempo
        resolved_emo = "neutral"
        resolved_int = "balanced"
        effective_speed = clamp_tempo(req.tempo if req.tempo is not None else (req.speed if req.speed is not None else TEMPO_DEFAULT))
        effective_pitch = clamp_pitch_hz(req.pitch_hz if req.pitch_hz is not None else (req.pitch if req.pitch is not None else 0))

        vp_sig = get_voice_acoustic_profile(v_info.get("id") or actual_voice)
        v_rate = int(vp_sig.get("rate_offset", v_info.get("rate_offset", v_info.get("base_rate", 0))) or 0)
        v_pitch = int(vp_sig.get("pitch_offset", v_info.get("pitch_offset", v_info.get("base_pitch", 0))) or 0)

        compute_emotion_prosody(
            emotion_key=resolved_emo,
            intensity_key=resolved_int,
            is_misra_e_sani=False,
            base_rate=v_rate,
            base_pitch=v_pitch,
            manual_speed=1.00,
            manual_pitch=effective_pitch,
        )
        desired_mult = max(0.72, min(1.32, max(0.75, 1.0 + (v_rate / 100.0)) * effective_speed))
        desired_rate_pct = int(round((desired_mult - 1.0) * 100))
        edge_rate_pct = max(-24, min(24, desired_rate_pct))
        rate_str = f"{edge_rate_pct:+d}%"
        edge_mult = 1.0 + (edge_rate_pct / 100.0)
        residual_atempo = round(desired_mult / edge_mult, 4) if edge_mult > 0 else 1.0
        word_pitch_val = max(-10, min(10, int(v_pitch) + int(effective_pitch)))
        pitch_str = f"{word_pitch_val:+d}Hz"
        vol_str = "+0%"
        applied_atempo = 1.0

        prepared_text = _prepare_text_for_target_voice(text_to_speak, v_info)
        if v_info.get("is_cloud_fallback"):
            word_runtime_mode = "cloud_fallback"
        elif v_eng in ("local_veena", "local_svara"):
            word_runtime_mode = "gpu"
        elif v_info.get("is_cloned") or v_info.get("use_xtts"):
            word_runtime_mode = "cloned"
        else:
            word_runtime_mode = v_eng or "edge_tts"

        word_cache_key, _, word_cache_sha = build_audio_cache_key(
            "word",
            voice_id=v_id,
            owner_scoped=bool(v_info.get("owner_scoped")),
            user_hash=str(v_info.get("owner_hash") or "") or None,
            runtime_mode=word_runtime_mode,
            word=display_word or text_to_speak,
            spoken_override=prepared_text,
            is_raw=is_raw_baseline,
            literal_spelling=literal_spelling,
            pronunciation_mode=forced_mode or "",
            mood=resolved_emo,
            emotion_intensity=resolved_int,
            tempo=effective_speed,
            pitch=effective_pitch,
            pitch_hz=effective_pitch,
            script=str(v_info.get("locale") or "hi-IN"),
            lexicon_entries=None if is_raw_baseline else merged_word_lexicon,
        )

        if is_r2_configured() and word_cache_key:
            cached_word_bytes = await asyncio.to_thread(r2_cache_get_bytes, word_cache_key)
            if cached_word_bytes:
                out_file = EXPORTS_DIR / f"word_preview_{word_cache_sha[:12]}.mp3"
                try:
                    await asyncio.to_thread(out_file.write_bytes, cached_word_bytes)
                except Exception:
                    pass
                audio_data_url = f"data:audio/mpeg;base64,{base64.b64encode(cached_word_bytes).decode('ascii')}"
                response.headers["X-Mehfil-Cache"] = "HIT"
                response.headers["X-Mehfil-Cache-Layer"] = "r2_word"
                response.headers["X-TTS-Engine"] = "r2-cache"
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
                    "cache_hit": True,
                    "cache_layer": "r2_word",
                    "tts_engine": "r2-cache",
                }

        # 100% Cloud-only single-word previews: $0 edge-tts primary -> Azure F0 -> Google Chirp 3: HD
        from backend.voice_registry import resolve_cloud_voice_mapping
        cmap = resolve_cloud_voice_mapping(v_id, v_info)
        edge_actor = cmap["edge_voice_name"]
        v_info = {
            **v_info,
            "is_cloud_fallback": bool(v_info.get("is_cloned") or v_eng in ("local_veena", "local_svara", "cloned", "XTTS-v2-Clone")),
            "engine": "edge_tts",
            "synthesis_voice_id": edge_actor,
            "locale": cmap["locale"] or v_info.get("locale", "hi-IN"),
        }
        is_xtts_preview = False
        prepared_text = _prepare_text_for_target_voice(text_to_speak, v_info)
        word_preview_meta: Dict[str, Any] = {}
        actor_wp, _, preview_is_owner = await asyncio.to_thread(
            _resolve_studio_actor_sync,
            request,
            creator=creator,
            allow_local_owner_fallback=True,
        )
        wp_google_key = wp_azure_key = wp_azure_region = None
        if preview_is_owner:
            from backend.services.credential_resolver import resolve_tts_credentials

            cw_g, cw_a = await asyncio.gather(
                asyncio.to_thread(resolve_tts_credentials, actor_wp, "google-chirp3-hd"),
                asyncio.to_thread(resolve_tts_credentials, actor_wp, "azure-f0"),
            )
            wp_google_key = cw_g.api_key if cw_g else None
            wp_azure_key = cw_a.api_key if cw_a else None
            wp_azure_region = cw_a.region if cw_a else None
        wp_extra = _filter_supported_kwargs(
            synthesize_short_preview_with_fallback,
            {
                "google_api_key": wp_google_key,
                "azure_api_key": wp_azure_key,
                "azure_region": wp_azure_region,
                "allow_quota_debit": bool(preview_is_owner),
            },
        )
        phrase_seg, preview_engine, preview_actor = await synthesize_short_preview_with_fallback(
            text=prepared_text,
            voice_id=v_id,
            edge_voice=edge_actor,
            voice_meta=v_info,
            rate_str=rate_str,
            pitch_str=pitch_str,
            volume_str=vol_str,
            source_text=display_word or text_to_speak,
            speaking_rate=round(desired_mult, 3),
            lexicon_entries=None if (is_raw_baseline or literal_spelling) else merged_word_lexicon,
            include_curated_defaults=not (is_raw_baseline or literal_spelling),
            keep_tail_ms=180,
            edge_timeout_s=26.0,
            append_terminal_stop=True,
            edge_mode_timeouts={"rate_only": 12.0, "bare": 12.0},
            meta_out=word_preview_meta,
            allow_paid_fallback=preview_is_owner,
            **wp_extra,
        )
        if abs(residual_atempo - 1.0) >= 0.03:
            phrase_seg = apply_clean_atempo(phrase_seg, residual_atempo)
            applied_atempo = residual_atempo

        phrase_seg = apply_voice_profile_acoustic_signature(phrase_seg, v_info, using_xtts=is_xtts_preview)
        word_sr = 48000 if preview_engine in ("edge-tts", "azure-f0", "google-chirp3-hd") else 44100
        out_file = EXPORTS_DIR / f"word_preview_{word_cache_sha[:12]}.mp3"
        if len(phrase_seg) < 2500:
            from backend.tts_engine import master_short_word_clip_mp3

            mp3_bytes, _, _ = master_short_word_clip_mp3(
                phrase_seg,
                voice_meta=v_info,
                pitch_hz=effective_pitch,
                tts_engine=preview_engine,
                lead_ms=220,
                tail_ms=240,
                sample_rate=48000,
                apply_eq=(not is_raw_baseline),
            )
        else:
            if not is_raw_baseline:
                phrase_seg, _, _ = apply_universal_crisp_warmth_dsp(
                    phrase_seg,
                    voice_meta=v_info,
                    pitch_hz=effective_pitch,
                    tts_engine=preview_engine,
                    sample_rate=word_sr,
                )
            from pydub import AudioSegment as _PySegment
            phrase_seg = (
                _PySegment.silent(duration=220, frame_rate=word_sr).set_channels(1).set_sample_width(2)
                + phrase_seg.set_frame_rate(word_sr).set_channels(1).set_sample_width(2)
                + _PySegment.silent(duration=240, frame_rate=word_sr).set_channels(1).set_sample_width(2)
            )
            mp3_buf = io.BytesIO()
            phrase_seg.export(mp3_buf, format="mp3", bitrate="192k")
            mp3_bytes = mp3_buf.getvalue()
        actual_word_rate = str(word_preview_meta.get("rate_applied") or rate_str)
        try:
            await asyncio.to_thread(_persist_word_preview_file, out_file, mp3_bytes)
        except Exception:
            pass
        if is_r2_configured() and word_cache_key and mp3_bytes and not (preview_engine == "edge-tts" and actual_word_rate == "0%" and rate_str not in ("+0%", "0%")):
            await asyncio.to_thread(r2_cache_put_bytes, word_cache_key, mp3_bytes, content_type="audio/mpeg")
        audio_data_url = f"data:audio/mpeg;base64,{base64.b64encode(mp3_bytes).decode('ascii')}"
        response.headers["X-Mehfil-Cache"] = "MISS"
        response.headers["X-Mehfil-Cache-Layer"] = "miss"
        response.headers["X-TTS-Engine"] = preview_engine

        return {
            "success": True,
            "word": req.word,
            "pronunciation": text_to_speak,
            "spoken": prepared_text,
            "ssml_text": ssml_preview,
            "raw_baseline": is_raw_baseline,
            "literal_spelling": literal_spelling,
            "voice": v_id,
            "voice_used": preview_actor or edge_actor,
            "speed_applied": effective_speed,
            "rate_applied": actual_word_rate,
            "pitch_applied": pitch_str,
            "atempo_applied": applied_atempo,
            "audio_url": f"/exports/{out_file.name}",
            "audio_data_url": audio_data_url,
            "pronunciation_applied": applied_pron_rules,
            "cache_hit": False,
            "cache_layer": "miss",
            "tts_engine": preview_engine,
        }
    except HTTPException:
        raise
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve), headers=NO_STORE_HEADERS)
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Word preview unavailable: {redact_sensitive_text(e)}", headers=NO_STORE_HEADERS)


@app.get("/api/dictionary/lookup")
async def api_dictionary_lookup(
    request: Request,
    creator: Dict[str, Any] = Depends(_dep_require_studio_auth),
    word: str = Query(..., min_length=1, max_length=64),
    script: str = Query("auto", max_length=24),
):
    """Zero-waste lookup (Tier 0 trained store -> Tier 1 R2 shard -> Tier 2A keyless free online)."""
    from backend.services.rate_limit import check_ip_user_rate_limit
    from backend.services.rewrite_dictionary import lookup_rewrite_free

    uid = await asyncio.to_thread(_resolve_caller_uid_sync, request)
    allowed, retry_after = check_ip_user_rate_limit(
        request,
        "dictionary_lookup",
        user_id=str((creator or {}).get("profile_id") or uid or "local"),
        max_requests=60,
        window_seconds=60,
    )
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many dictionary lookups. Please wait a moment.",
            headers={**NO_STORE_HEADERS, "Retry-After": str(retry_after)},
        )
    try:
        res = await asyncio.to_thread(lookup_rewrite_free, word, script=script, user_id=uid)
        return JSONResponse(res, headers=NO_STORE_HEADERS)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve), headers=NO_STORE_HEADERS)


@app.get("/api/rewrite/lookup")
async def api_rewrite_lookup(
    request: Request,
    creator: Dict[str, Any] = Depends(_dep_require_studio_auth),
    word: str = Query(..., min_length=1, max_length=64),
    script: str = Query("auto", max_length=24),
):
    """4-tier zero-waste Rewrite lookup (Tier 0 -> Tier 1 R2 -> Tier 2A free online; NEVER fires Gemini)."""
    from backend.services.rate_limit import check_ip_user_rate_limit
    from backend.services.rewrite_dictionary import lookup_rewrite_free

    uid = await asyncio.to_thread(_resolve_caller_uid_sync, request)
    allowed, retry_after = check_ip_user_rate_limit(
        request,
        "rewrite_lookup",
        user_id=str((creator or {}).get("profile_id") or uid or "local"),
        max_requests=60,
        window_seconds=60,
    )
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many rewrite lookups. Please wait a moment.",
            headers={**NO_STORE_HEADERS, "Retry-After": str(retry_after)},
        )
    try:
        res = await asyncio.to_thread(lookup_rewrite_free, word, script=script, user_id=uid)
        return JSONResponse(res, headers=NO_STORE_HEADERS)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve), headers=NO_STORE_HEADERS)


@app.post("/api/rewrite/resolve-capped")
async def api_rewrite_resolve_capped(
    request: Request,
    creator: Dict[str, Any] = Depends(_dep_require_studio_auth),
):
    """Explicit-click ONLY Tier 2B AI fallback (R2 AI cache -> 15/day non-owner cap -> Gemini header auth)."""
    req = await parse_model_after_auth(request, RewriteResolveRequest)
    uid = str((creator or {}).get("profile_id") or "local").strip() or "local"
    owner_flag = bool(is_owner_request(request, creator))

    from backend.services.rewrite_dictionary import (
        RewriteQuotaError,
        RewriteUnavailableError,
        resolve_rewrite_capped,
    )

    try:
        res = await asyncio.to_thread(
            resolve_rewrite_capped,
            req.word,
            script=req.script or "auto",
            context_line=req.context_line or "",
            user_id=uid,
            is_owner=owner_flag,
        )
        return JSONResponse(res, headers=NO_STORE_HEADERS)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve), headers=NO_STORE_HEADERS)
    except RewriteQuotaError as qe:
        raise HTTPException(status_code=429, detail=redact_sensitive_text(qe), headers=NO_STORE_HEADERS)
    except RewriteUnavailableError as ue:
        raise HTTPException(status_code=503, detail=redact_sensitive_text(ue), headers=NO_STORE_HEADERS)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=redact_sensitive_text(exc), headers=NO_STORE_HEADERS)


def _raise_if_empty_ipa_identity_noop(
    *,
    word: str,
    display_word: str = "",
    target_lang: str = "hi",
    respelling: str = "",
    spoken_hi: str = "",
    spoken_ur: str = "",
    spoken_en: str = "",
    ipa: str = "",
    lock_exact: bool = False,
) -> None:
    """Rejects accidental empty-IPA identity no-op saves (`HTTP 400`) unless `lock_exact=True`."""
    if bool(lock_exact) or str(ipa or "").strip():
        return
    from backend.pronunciation_engine import normalize_indic_nfc

    w_norm = normalize_indic_nfc(word or "").strip().casefold()
    d_norm = normalize_indic_nfc(display_word or "").strip().casefold()
    tl = str(target_lang or "hi").strip().lower()
    if tl.startswith("ur"):
        cand = str(spoken_ur or respelling or "").strip()
    elif tl.startswith("en") or tl == "hinglish":
        cand = str(spoken_en or respelling or "").strip()
    else:
        cand = str(spoken_hi or respelling or "").strip()
    cand_norm = normalize_indic_nfc(cand).strip().casefold()
    has_any_spoken = any(
        str(x or "").strip()
        for x in (respelling, spoken_hi, spoken_ur, spoken_en)
    )
    if not has_any_spoken:
        raise HTTPException(
            status_code=400,
            detail="Pronunciation override requires a changed phonetic spelling or valid IPA.",
            headers=NO_STORE_HEADERS,
        )
    if cand and cand_norm == w_norm and (not d_norm or d_norm == w_norm):
        raise HTTPException(
            status_code=400,
            detail="Identity pronunciation override requires a changed phonetic spelling or non-empty IPA.",
            headers=NO_STORE_HEADERS,
        )


@app.post("/api/rewrite/apply")
async def api_rewrite_apply(
    request: Request,
    creator: Dict[str, Any] = Depends(_dep_require_studio_auth),
):
    """
    Tier 3 scoped write-back: regular users persist strictly into user-scoped pronunciation_store;
    verified owners may additionally promote into shared owner_overlay.json + global pronunciation_store.
    """
    req = await parse_model_after_auth(request, RewriteApplyRequest)
    uid = str((creator or {}).get("profile_id") or "local").strip() or "local"
    _, _, owner_flag = await asyncio.to_thread(
        _resolve_studio_actor_sync,
        request,
        creator=creator,
        allow_local_owner_fallback=False,
    )

    from backend.pronunciation_store import R2PersistenceError
    from backend.services.rewrite_dictionary import _resolve_target_lang, apply_rewrite_entry

    t_lang = _resolve_target_lang(req.script or "auto", req.display_word or req.word)
    _raise_if_empty_ipa_identity_noop(
        word=req.word,
        display_word=req.display_word or "",
        target_lang=t_lang,
        spoken_hi=req.spoken_hi or "",
        spoken_ur=req.spoken_ur or "",
        spoken_en=req.spoken_en or "",
        ipa=req.ipa or "",
        lock_exact=bool(getattr(req, "lock_exact", False)),
    )

    try:
        res = await asyncio.to_thread(
            apply_rewrite_entry,
            user_id=uid,
            is_owner=owner_flag,
            promote_global=req.promote_global if owner_flag else False,
            word=req.word,
            display_word=req.display_word or req.word,
            script=req.script or "auto",
            ipa=req.ipa or "",
            spoken_hi=req.spoken_hi or "",
            spoken_ur=req.spoken_ur or "",
            spoken_en=req.spoken_en or "",
            meaning=req.meaning or "",
            lock_exact=bool(getattr(req, "lock_exact", False)),
        )
        return JSONResponse(res, headers=NO_STORE_HEADERS)
    except R2PersistenceError as r2e:
        raise HTTPException(status_code=503, detail=redact_sensitive_text(r2e), headers=NO_STORE_HEADERS)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve), headers=NO_STORE_HEADERS)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=redact_sensitive_text(exc), headers=NO_STORE_HEADERS)


@app.post("/api/dictionary/listen")
async def api_dictionary_listen(
    request: Request,
    creator: Dict[str, Any] = Depends(_dep_require_studio_auth),
):
    """
    Standalone neutral pronunciation audition playing the script-matched phonetic string
    (`spoken_hi` / `spoken_ur` / `spoken_en` or explicit `spoken_override`) rather than raw text.
    """
    req = await parse_model_after_auth(request, DictionaryListenRequest)

    from backend.edge_tts_diction import append_native_terminal_stop, sanitize_edge_tts_text
    from backend.pronunciation_engine import normalize_indic_nfc, normalize_poem_overrides, resolve_engine_group
    from backend.pronunciation_store import sync_store_if_stale
    from backend.services.auth_guard import is_owner_user
    from backend.services.dictionary_service import lookup_dictionary_word
    from backend.services.rewrite_dictionary import lookup_rewrite_free
    from backend.services.r2_audio_cache import (
        build_audio_cache_key,
        r2_cache_get_bytes,
        r2_cache_put_bytes,
    )
    from backend.services.r2_storage import is_r2_configured
    from backend.tts_engine import (
        apply_universal_crisp_warmth_dsp,
        master_short_word_clip_mp3,
        synthesize_short_preview_with_fallback,
    )
    from backend.voice_registry import _has_local_indic_runtime, resolve_local_indic_cloud_fallback, resolve_voice_info
    import base64
    import io
    import unicodedata

    clean_word = str(req.word or "").strip()[:64]
    if not clean_word:
        raise HTTPException(status_code=400, detail="Word is required.", headers=NO_STORE_HEADERS)

    actor_dl, _, caller_is_owner = await asyncio.to_thread(
        _resolve_studio_actor_sync,
        request,
        creator=creator,
        allow_local_owner_fallback=True,
    )
    raw_draft = normalize_indic_nfc(str(req.draft_spoken or "")).strip()
    want_bypass_cache = bool(getattr(req, "bypass_cache", False))
    if (want_bypass_cache or raw_draft) and not caller_is_owner:
        raise HTTPException(
            status_code=403,
            detail="Only authenticated Studio Owners may run live draft auditions with bypass_cache.",
            headers=NO_STORE_HEADERS,
        )

    caller_uid = await asyncio.to_thread(_resolve_caller_uid_sync, request, creator=creator)
    _enforce_route_rate_limit(
        request,
        "dictionary_listen",
        user_id=str((creator or {}).get("profile_id") or caller_uid or "local"),
        max_requests=30,
        window_seconds=60,
        detail="Too many word audition requests. Please wait a moment.",
    )

    try:
        synced_lex_hash = await asyncio.to_thread(
            sync_store_if_stale,
            getattr(req, "expected_lexicon_hash", None),
            is_owner=caller_is_owner,
        )
        info = await asyncio.to_thread(lookup_rewrite_free, clean_word, script=req.script or "auto", user_id=caller_uid)
        if not info.get("found"):
            info = await asyncio.to_thread(lookup_dictionary_word, clean_word, script=req.script or "auto", allow_gemini=False)
        disp_word = str(info.get("display_word") or info.get("canonical") or clean_word).strip()
        spoken_hi = str(req.spoken_hi or info.get("spoken_hi") or disp_word).strip()
        spoken_ur = str(req.spoken_ur or info.get("spoken_ur") or "").strip()
        spoken_en = str(req.spoken_en or info.get("spoken_en") or "").strip()

        norm_poem_ov = normalize_poem_overrides(getattr(req, "poem_overrides", None))
        if norm_poem_ov:
            clean_key_norm = normalize_indic_nfc(clean_word).strip().lower()
            disp_key_norm = normalize_indic_nfc(disp_word).strip().lower()
            for po in norm_poem_ov:
                po_w = normalize_indic_nfc(str(po.get("word") or "")).strip().lower()
                if po_w and po_w in (clean_key_norm, disp_key_norm):
                    if po.get("spoken_hi") or po.get("spoken") or po.get("respelling"):
                        spoken_hi = str(po.get("spoken_hi") or po.get("spoken") or po.get("respelling")).strip()
                    if po.get("spoken_ur"):
                        spoken_ur = str(po.get("spoken_ur")).strip()
                    if po.get("spoken_en"):
                        spoken_en = str(po.get("spoken_en")).strip()
                    break

        req_sc = str(req.script or "auto").strip().lower()
        target_voice_id = str(req.voice_id or "").strip()
        extra_custom_voices = await asyncio.to_thread(_get_caller_custom_voices_sync, request, creator=creator)
        v_meta: Optional[Dict[str, Any]] = None
        if target_voice_id:
            try:
                v_meta = resolve_voice_info(target_voice_id, extra_voices=extra_custom_voices)
                if str(v_meta.get("engine") or "") in ("local_veena", "local_svara") and not _has_local_indic_runtime():
                    v_meta = resolve_local_indic_cloud_fallback(v_meta)
            except Exception:
                v_meta = None

        # Resolve target script/engine from explicit script mode or active voice engine
        if "urdu" in req_sc or req_sc.startswith("ur"):
            sc = "ur-PK"
        elif "hinglish" in req_sc or "english" in req_sc or req_sc.startswith("en"):
            sc = "en-IN"
        elif "hindi" in req_sc or req_sc.startswith("hi"):
            sc = "hi-IN"
        elif v_meta is not None:
            v_loc = str(v_meta.get("locale") or "").lower()
            eg = resolve_engine_group(target_voice_id, voice_meta=v_meta)
            if v_loc.startswith("ur-") or eg == "ur-PK":
                sc = "ur-PK"
            elif v_loc.startswith("en-in") or eg == "en-IN":
                sc = "en-IN"
            else:
                sc = "hi-IN"
        else:
            sc = str(info.get("script") or "hi-IN")

        if sc == "ur-PK":
            neutral_voice = str((v_meta or {}).get("synthesis_voice_id") or "")
            if not neutral_voice.startswith("ur-"):
                neutral_voice = "ur-PK-UzmaNeural"
            default_spoken = spoken_ur or spoken_hi or disp_word
            voice_gender = str((v_meta or {}).get("gender") or "Female")
        elif sc == "en-IN":
            neutral_voice = str((v_meta or {}).get("synthesis_voice_id") or "")
            if not neutral_voice.startswith("en-IN"):
                neutral_voice = "en-IN-NeerjaNeural"
            default_spoken = spoken_en or disp_word
            voice_gender = str((v_meta or {}).get("gender") or "Female")
        else:
            neutral_voice = str((v_meta or {}).get("synthesis_voice_id") or "")
            if not neutral_voice.startswith("hi-"):
                from backend.services.phonetic_guard import is_protected_plain_homograph
                neutral_voice = (
                    "hi-IN-MadhurNeural"
                    if (not target_voice_id and is_protected_plain_homograph(disp_word))
                    else "hi-IN-SwaraNeural"
                )
            default_spoken = spoken_hi or disp_word
            voice_gender = str((v_meta or {}).get("gender") or ("Male" if neutral_voice == "hi-IN-MadhurNeural" else "Female"))

        if neutral_voice in ("jay-poetic-ai", ""):
            neutral_voice = "hi-IN-MadhurNeural"

        explicit_ov = normalize_indic_nfc(raw_draft or str(req.spoken_override or "")).strip()
        if explicit_ov:
            # Guard strictly against IPA/XML or cross-script bleed
            has_dev = bool(re.search(r"[\u0900-\u097F]", explicit_ov))
            has_ur = bool(re.search(r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]", explicit_ov))
            if sc == "ur-PK" and has_ur and not has_dev:
                spoken_to_speak = explicit_ov
            elif sc == "en-IN" and not has_dev and not has_ur:
                spoken_to_speak = explicit_ov
            elif sc == "hi-IN" and has_dev:
                spoken_to_speak = explicit_ov
            else:
                spoken_to_speak = default_spoken
        else:
            spoken_to_speak = default_spoken

        is_slow = bool(getattr(req, "slow", False))
        listen_tempo = 0.78 if is_slow else 0.90
        listen_rate_str = "-22%" if is_slow else "-10%"
        is_draft_audition = bool(raw_draft and want_bypass_cache)
        if is_draft_audition:
            # Skip automatic ghazal diction completely so Owner hears the exact sanitized draft typed
            spoken_clean = sanitize_edge_tts_text(spoken_to_speak, neutral_voice) or spoken_to_speak
            prepared_listen_spoken = spoken_clean
            tts_spoken = append_native_terminal_stop(spoken_clean, voice=neutral_voice, locale=sc)
        else:
            from backend.edge_tts_diction import prepare_edge_tts_spoken_text
            listen_povs = list(norm_poem_ov) if norm_poem_ov else []
            if explicit_ov and not raw_draft and explicit_ov != disp_word:
                listen_povs.insert(0, {"word": spoken_to_speak, "spoken": spoken_to_speak, "lock_exact": True})
            listen_prep = prepare_edge_tts_spoken_text(
                spoken_to_speak,
                voice=neutral_voice,
                voice_meta=v_meta or {"id": target_voice_id or neutral_voice, "locale": sc},
                poem_overrides=listen_povs or None,
                content_mode="word",
                return_meta=True,
            )
            prepared_listen_spoken = str(listen_prep.get("spoken_text_sent") or spoken_to_speak)
            tts_spoken = append_native_terminal_stop(prepared_listen_spoken, voice=neutral_voice, locale=sc)

        skip_r2_word_cache = want_bypass_cache or is_draft_audition or bool(norm_poem_ov)
        cache_key, _, cache_sha = build_audio_cache_key(
            "word",
            voice_id=neutral_voice,
            owner_scoped=False,
            runtime_mode="edge_tts_dict_neutral",
            engine="edge-tts",
            tts_engine="edge-tts",
            word=clean_word,
            spoken_override=prepared_listen_spoken,
            is_raw=False,
            script=sc,
            tempo=listen_tempo,
            pitch=0,
            pitch_hz=0,
            lexicon_hash=synced_lex_hash,
            poem_overrides=norm_poem_ov or None,
        )
        if (not skip_r2_word_cache) and is_r2_configured() and cache_key:
            cached = await asyncio.to_thread(r2_cache_get_bytes, cache_key)
            if cached:
                return JSONResponse(
                    {
                        "success": True,
                        "word": clean_word,
                        "display_word": disp_word,
                        "canonical": disp_word,
                        "spoken_used": prepared_listen_spoken,
                        "tts_spoken": tts_spoken,
                        "spoken_text_sent": tts_spoken,
                        "spoken_hi": spoken_hi,
                        "spoken_ur": spoken_ur,
                        "spoken_en": spoken_en,
                        "script": sc,
                        "voice_used": neutral_voice,
                        "cache_key_sha": cache_sha,
                        "lexicon_hash": synced_lex_hash,
                        "slow": is_slow,
                        "rate_applied": listen_rate_str,
                        "audio_data_url": f"data:audio/mpeg;base64,{base64.b64encode(cached).decode('ascii')}",
                        "cache_hit": True,
                        "tts_engine": "r2-cache",
                    },
                    headers={**NO_STORE_HEADERS, "X-Mehfil-Cache": "HIT", "X-TTS-Engine": "r2-cache"},
                )

        dsp_meta = {"locale": sc, "gender": voice_gender, "id": target_voice_id or neutral_voice}
        preview_meta: Dict[str, Any] = {}
        dl_allow_paid = bool(caller_is_owner and not is_draft_audition)
        dl_g_key = dl_a_key = dl_a_reg = None
        if dl_allow_paid:
            from backend.services.credential_resolver import resolve_tts_credentials

            cdl_g, cdl_a = await asyncio.gather(
                asyncio.to_thread(resolve_tts_credentials, actor_dl, "google-chirp3-hd"),
                asyncio.to_thread(resolve_tts_credentials, actor_dl, "azure-f0"),
            )
            dl_g_key = cdl_g.api_key if cdl_g else None
            dl_a_key = cdl_a.api_key if cdl_a else None
            dl_a_reg = cdl_a.region if cdl_a else None
        dl_extra = _filter_supported_kwargs(
            synthesize_short_preview_with_fallback,
            {
                "google_api_key": dl_g_key,
                "azure_api_key": dl_a_key,
                "azure_region": dl_a_reg,
                "allow_quota_debit": dl_allow_paid,
            },
        )
        seg, preview_engine, preview_actor = await synthesize_short_preview_with_fallback(
            text=prepared_listen_spoken,
            voice_id=target_voice_id or neutral_voice,
            edge_voice=neutral_voice,
            voice_meta=v_meta or dsp_meta,
            rate_str=listen_rate_str,
            pitch_str="+0Hz",
            volume_str="+0%",
            source_text=disp_word,
            speaking_rate=listen_tempo,
            lexicon_entries=None,
            include_curated_defaults=False,
            keep_tail_ms=180,
            edge_timeout_s=26.0,
            append_terminal_stop=True,
            edge_mode_timeouts={"rate_only": 12.0, "bare": 12.0},
            meta_out=preview_meta,
            allow_paid_fallback=dl_allow_paid,
            **dl_extra,
        )
        actual_rate_str = str(preview_meta.get("rate_applied") or listen_rate_str)
        final_tts_spoken = tts_spoken if is_draft_audition else str(preview_meta.get("tts_spoken") or tts_spoken)
        if len(seg) < 2500:
            mp3_bytes, dur_ms, _ = master_short_word_clip_mp3(
                seg,
                voice_meta=dsp_meta,
                pitch_hz=0,
                tts_engine=preview_engine,
                lead_ms=220,
                tail_ms=240,
                sample_rate=48000,
                apply_eq=True,
            )
        else:
            dict_sr = 48000
            seg, _, _ = apply_universal_crisp_warmth_dsp(
                seg,
                voice_meta=dsp_meta,
                pitch_hz=0,
                tts_engine=preview_engine,
                sample_rate=dict_sr,
            )
            from pydub import AudioSegment as _PySegment
            seg = (
                _PySegment.silent(duration=220, frame_rate=dict_sr).set_channels(1).set_sample_width(2)
                + seg.set_frame_rate(dict_sr).set_channels(1).set_sample_width(2)
                + _PySegment.silent(duration=240, frame_rate=dict_sr).set_channels(1).set_sample_width(2)
            )
            buf = io.BytesIO()
            seg.export(buf, format="mp3", bitrate="192k")
            mp3_bytes = buf.getvalue()
            dur_ms = len(seg)

        if (not skip_r2_word_cache) and is_r2_configured() and cache_key and mp3_bytes and not (preview_engine == "edge-tts" and actual_rate_str == "0%"):
            await asyncio.to_thread(r2_cache_put_bytes, cache_key, mp3_bytes, content_type="audio/mpeg")
        return JSONResponse(
            {
                "success": True,
                "word": clean_word,
                "display_word": disp_word,
                "canonical": disp_word,
                "spoken_used": prepared_listen_spoken,
                "tts_spoken": final_tts_spoken,
                "spoken_text_sent": final_tts_spoken,
                "spoken_hi": spoken_hi,
                "spoken_ur": spoken_ur,
                "spoken_en": spoken_en,
                "script": sc,
                "voice_used": preview_actor or neutral_voice,
                "cache_key_sha": cache_sha,
                "lexicon_hash": synced_lex_hash,
                "slow": is_slow,
                "duration_ms": dur_ms,
                "rate_applied": actual_rate_str,
                "edge_mode": preview_meta.get("edge_mode", ""),
                "audio_data_url": f"data:audio/mpeg;base64,{base64.b64encode(mp3_bytes).decode('ascii')}",
                "cache_hit": False,
                "tts_engine": preview_engine,
            },
            headers={**NO_STORE_HEADERS, "X-Mehfil-Cache": "MISS", "X-TTS-Engine": preview_engine},
        )
    except HTTPException:
        raise
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve), headers=NO_STORE_HEADERS)
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Dictionary audio preview unavailable: {redact_sensitive_text(e)}", headers=NO_STORE_HEADERS)


@app.post("/api/dictionary/sync-word")
async def api_dictionary_sync_word(
    request: Request,
    creator: Dict[str, Any] = Depends(_dep_require_studio_auth),
):
    """Commits verified display spelling + script-isolated tri-engine phonetics for all 21 voices."""
    req = await parse_model_after_auth(request, DictionarySyncRequest)
    uid = str((creator or {}).get("profile_id") or "local").strip() or "local"

    from backend.services.dictionary_service import build_tri_engine_sync_entry
    from backend.services.supabase_service import save_user_dictionary_sync

    clean_word = str(req.word or "").strip()[:120]
    if not clean_word:
        raise HTTPException(status_code=400, detail="Word is required.", headers=NO_STORE_HEADERS)

    entry = await asyncio.to_thread(
        build_tri_engine_sync_entry,
        word=clean_word,
        display_word=req.display_word or req.canonical,
        canonical=req.canonical,
        script=req.script or "auto",
        spoken_hi=req.spoken_hi,
        spoken_ur=req.spoken_ur,
        spoken_en=req.spoken_en,
        overrides=req.overrides,
        meaning=req.meaning,
    )
    sync_map = await asyncio.to_thread(save_user_dictionary_sync, uid, entry.get("display_word") or clean_word, entry)
    return JSONResponse(
        {
            "success": True,
            "word": clean_word,
            "display_word": entry.get("display_word") or clean_word,
            "entry": entry,
            "lexicon_entries": list(sync_map.values()),
            "message": "Synced spelling & pronunciation for all 21 voices",
        },
        headers=NO_STORE_HEADERS,
    )


# --- Owner-Only Encrypted Runtime API Key & Monthly Quota Vault Endpoints ---

@app.get("/api/owner/settings")
async def api_get_owner_settings(
    request: Request,
    owner: Dict[str, Any] = Depends(_dep_require_owner),
):
    """Owner-only sanitized runtime vault view (`force_refresh=True`, never returns plaintext keys)."""
    _ = (request, owner)
    from backend.services.owner_settings_vault import get_owner_settings_public_view

    view = await asyncio.to_thread(get_owner_settings_public_view, force_refresh=True)
    return JSONResponse(view, headers=NO_STORE_HEADERS)


@app.put("/api/owner/settings")
async def api_put_owner_settings(
    request: Request,
    owner: Dict[str, Any] = Depends(_dep_require_owner),
):
    """Owner-only update saving encrypted keys/caps to Supabase + private R2 mirror immediately."""
    req = await parse_model_after_auth(request, OwnerSettingsUpdateRequest)
    from backend.services.owner_settings_vault import (
        SettingsEncryptionRequiredError,
        SettingsValidationError,
        update_owner_settings,
    )

    owner_ig = str(
        owner.get("instagram_username")
        or owner.get("ig_username")
        or owner.get("instagram_user_id")
        or owner.get("ig_user_id")
        or owner.get("profile_id")
        or ""
    )
    payload = req.model_dump(exclude_unset=True)
    try:
        view = await asyncio.to_thread(update_owner_settings, payload, updated_by_ig=owner_ig)
        return JSONResponse(view, headers=NO_STORE_HEADERS)
    except SettingsValidationError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve), headers=NO_STORE_HEADERS)
    except SettingsEncryptionRequiredError as se:
        raise HTTPException(status_code=503, detail=redact_sensitive_text(se), headers=NO_STORE_HEADERS)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed saving owner settings: {redact_sensitive_text(exc)}", headers=NO_STORE_HEADERS)


@app.post("/api/owner/settings/test-provider")
async def api_test_owner_settings_provider(
    request: Request,
    owner: Dict[str, Any] = Depends(_dep_require_owner),
):
    """Owner-only <=4-char live provider connectivity test (force_refresh=True, 0 quota charged)."""
    req = await parse_model_after_auth(request, OwnerProviderTestRequest)
    from backend.services.rate_limit import check_ip_user_rate_limit
    from backend.services.owner_settings_vault import SettingsValidationError, test_provider_live

    allowed, retry_after = check_ip_user_rate_limit(
        request,
        "owner_test_provider",
        user_id=owner["profile_id"],
        max_requests=10,
        window_seconds=60,
    )
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many provider connection tests. Please wait a minute.",
            headers={**NO_STORE_HEADERS, "Retry-After": str(retry_after)},
        )

    try:
        res = await test_provider_live(
            req.provider,
            candidate_key=req.candidate_key,
            azure_speech_region=req.azure_speech_region,
            cartesia_default_voice_id=req.cartesia_default_voice_id,
        )
        return JSONResponse(res, headers=NO_STORE_HEADERS)
    except SettingsValidationError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve), headers=NO_STORE_HEADERS)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=redact_sensitive_text(exc), headers=NO_STORE_HEADERS)


# --- Owner-Only Cloud TTS Quota Status & Pronunciation Dictionary Trainer Endpoints ---

@app.get("/api/tts/quota-status")
async def api_tts_quota_status(
    request: Request,
    _owner: Dict[str, Any] = Depends(_dep_require_owner),
):
    """Owner-only live monthly character quota and provider configuration telemetry."""
    from backend.quota_guard import get_quota_status
    status_doc = await asyncio.to_thread(get_quota_status, force_refresh_config=True)
    return JSONResponse(status_doc, headers=NO_STORE_HEADERS)


@app.post("/api/trainer/cartesia-word")
async def api_trainer_cartesia_word(
    request: Request,
    owner: Dict[str, Any] = Depends(_dep_require_owner),
):
    """Owner-only Cartesia Sonic 3.6 reference synthesizer strictly capped at <= 60 characters."""
    req = await parse_model_after_auth(request, CartesiaTrainerRequest)
    from backend.cartesia_trainer import CARTESIA_TRAINER_MAX_CHARS, synthesize_cartesia_trainer_word
    from backend.services.credential_resolver import resolve_tts_credentials, scrub_secrets

    clean_text = str(req.text or "").strip()
    if not clean_text:
        raise HTTPException(status_code=400, detail="Text is required.", headers=NO_STORE_HEADERS)
    if len(clean_text) > CARTESIA_TRAINER_MAX_CHARS:
        raise HTTPException(
            status_code=400,
            detail=f"Cartesia Word Trainer allows at most {CARTESIA_TRAINER_MAX_CHARS} characters.",
            headers=NO_STORE_HEADERS,
        )
    actor_cart, _, _ = await asyncio.to_thread(_resolve_studio_actor_sync, request, creator=owner, allow_local_owner_fallback=True)
    cred_cart = await asyncio.to_thread(resolve_tts_credentials, actor_cart, "cartesia")
    cart_key = cred_cart.api_key if cred_cart else None
    cart_secrets = cred_cart.scrub_values if cred_cart else ()
    try:
        res = await synthesize_cartesia_trainer_word(
            clean_text,
            locale=req.locale or "hi-IN",
            voice_id=req.voice_id,
            **_filter_supported_kwargs(
                synthesize_cartesia_trainer_word,
                {"api_key": cart_key, "allow_quota_debit": True},
            ),
        )
        return JSONResponse(
            {
                "success": True,
                "provider": "cartesia-sonic-3.6",
                "locale": res["locale"],
                "voice_id": res["voice_id"],
                "chars_charged": res["chars_charged"],
                "monthly_used": res["monthly_used"],
                "cache_hit": bool(res.get("cache_hit", False)),
                "audio_data_url": f"data:audio/mpeg;base64,{base64.b64encode(res['audio_bytes']).decode('ascii')}",
            },
            headers=NO_STORE_HEADERS,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=scrub_secrets(ve, cart_secrets), headers=NO_STORE_HEADERS)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=scrub_secrets(exc, cart_secrets), headers=NO_STORE_HEADERS)


@app.post("/api/trainer/test-live")
async def api_trainer_test_live(
    request: Request,
    owner: Dict[str, Any] = Depends(_dep_require_owner),
):
    """
    Owner-only side-by-side live TTS pronunciation audition on `edge-tts`, `azure-f0`,
    or `google-chirp3-hd` using a temporary respelling/IPA override without saving yet.
    """
    req = await parse_model_after_auth(request, LiveTrainerTestRequest)
    from backend.pronunciation_store import normalize_store_locale
    from backend.services.credential_resolver import resolve_tts_credentials, scrub_secrets
    from backend.tts_engine import (
        CloudProviderFailover,
        apply_universal_crisp_warmth_dsp,
        compute_chirp3_speaking_rate,
        master_clean_studio_hd_segment,
        synthesize_azure_f0,
        synthesize_google_chirp3_hd,
        synthesize_phrase_edge_tts,
    )
    from backend.voice_registry import resolve_cloud_voice_mapping, resolve_voice_info

    clean_word = str(req.word or "").strip()
    if not clean_word or len(clean_word) > 60:
        raise HTTPException(status_code=400, detail="Phrase must be 1-60 characters.", headers=NO_STORE_HEADERS)

    clean_resp = str(req.respelling or "").strip() or clean_word
    clean_ipa = str(req.ipa or "").strip().strip("/[] ")
    prov = str(req.provider or "edge-tts").strip().lower()
    if prov not in ("edge-tts", "azure-f0", "google-chirp3-hd"):
        prov = "edge-tts"

    extra_custom_voices = await asyncio.to_thread(_get_caller_custom_voices_sync, request, creator=owner)
    target_vid = str(req.voice_id or "hi-IN-MadhurNeural").strip() or "hi-IN-MadhurNeural"
    try:
        v_info = resolve_voice_info(target_vid, extra_voices=extra_custom_voices)
    except Exception:
        v_info = {"id": target_vid, "locale": req.locale or "hi-IN", "gender": "Male"}

    cmap = resolve_cloud_voice_mapping(target_vid, v_info)
    loc = normalize_store_locale(req.locale or cmap["locale"])
    temp_entry = {
        "display_word": clean_word,
        "hindi": clean_word,
        "spokenHindi": clean_resp,
        "spoken_hi": clean_resp if loc == "hi-IN" else "",
        "spoken_ur": clean_resp if loc == "ur-IN" else "",
        "spoken_en": clean_resp if loc == "en-IN" else "",
        "ipa": clean_ipa,
        "pronunciationMode": "ipa" if (clean_ipa and prov != "edge-tts") else "nuqta",
        "pronunciationTaught": True,
        "perEngineOverrides": {
            "hi-IN" if loc == "hi-IN" else ("ur-PK" if loc == "ur-IN" else "en-IN"): clean_resp,
        },
    }

    actor_lt, _, _ = await asyncio.to_thread(_resolve_studio_actor_sync, request, creator=owner, allow_local_owner_fallback=True)
    cred_lt = await asyncio.to_thread(resolve_tts_credentials, actor_lt, prov) if prov in ("google-chirp3-hd", "azure-f0") else None
    lt_secrets = cred_lt.scrub_values if cred_lt else ()
    try:
        if prov == "google-chirp3-hd":
            seg, _, used_actor = await synthesize_google_chirp3_hd(
                text=clean_word,
                voice_id=target_vid,
                voice_meta=v_info,
                speaking_rate=compute_chirp3_speaking_rate(content_mode="poem", locale=cmap["google_language_code"]),
                lexicon_entries=[temp_entry],
                **_filter_supported_kwargs(
                    synthesize_google_chirp3_hd,
                    {"api_key": cred_lt.api_key if cred_lt else None, "allow_quota_debit": True},
                ),
            )
            seg = master_clean_studio_hd_segment(seg, sample_rate=48000)
        elif prov == "azure-f0":
            seg, _, used_actor = await synthesize_azure_f0(
                text=clean_resp,
                voice_id=target_vid,
                voice_meta=v_info,
                rate_str="-4%",
                pitch_str="+0Hz",
                lexicon_entries=[temp_entry],
                **_filter_supported_kwargs(
                    synthesize_azure_f0,
                    {
                        "api_key": cred_lt.api_key if cred_lt else None,
                        "azure_region": cred_lt.region if cred_lt else None,
                        "allow_quota_debit": True,
                    },
                ),
            )
            seg = master_clean_studio_hd_segment(seg, sample_rate=48000)
        else:
            used_actor = cmap["edge_voice_name"]
            seg = await synthesize_phrase_edge_tts(
                text=clean_resp,
                voice=used_actor,
                rate_str="-4%",
                pitch_str="+0Hz",
                volume_str="+0%",
                source_text=clean_word,
            )
            seg, _, _ = apply_universal_crisp_warmth_dsp(seg, voice_meta=v_info, tts_engine="edge-tts", sample_rate=48000)

        buf = io.BytesIO()
        await asyncio.to_thread(seg.export, buf, format="mp3", bitrate="192k")
        mp3_bytes = buf.getvalue()
        return JSONResponse(
            {
                "success": True,
                "provider": prov,
                "voice_used": used_actor,
                "spoken_text": clean_resp,
                "ipa": clean_ipa,
                "audio_data_url": f"data:audio/mpeg;base64,{base64.b64encode(mp3_bytes).decode('ascii')}",
            },
            headers={**NO_STORE_HEADERS, "X-TTS-Engine": prov},
        )
    except CloudProviderFailover as fail:
        raise HTTPException(status_code=503, detail=scrub_secrets(fail.reason, lt_secrets), headers=NO_STORE_HEADERS)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=scrub_secrets(exc, lt_secrets), headers=NO_STORE_HEADERS)


@app.post("/api/dictionary/save")
async def api_dictionary_save(
    request: Request,
    owner: Dict[str, Any] = Depends(_dep_require_owner),
):
    """Owner-only persistent save into pronunciation_store + R2 owner_overlay.json, invalidating cached audio."""
    req = await parse_model_after_auth(request, DictionarySaveRequest)
    from backend.pronunciation_store import R2PersistenceError, normalize_store_locale, save_store_entry
    from backend.services.r2_audio_cache import compute_lexicon_fingerprint

    norm_loc = normalize_store_locale(req.locale or "hi-IN")
    _raise_if_empty_ipa_identity_noop(
        word=req.word,
        display_word=req.display_word or "",
        target_lang=norm_loc,
        respelling=req.respelling or "",
        spoken_hi=req.spoken_hi or "",
        spoken_ur=req.spoken_ur or "",
        spoken_en=req.spoken_en or "",
        ipa=req.ipa or "",
        lock_exact=bool(getattr(req, "lock_exact", False)),
    )

    try:
        res = await asyncio.to_thread(
            save_store_entry,
            word=req.word,
            display_word=req.display_word or "",
            locale=req.locale or "hi-IN",
            respelling=req.respelling or "",
            spoken_hi=req.spoken_hi or "",
            spoken_ur=req.spoken_ur or "",
            spoken_en=req.spoken_en or "",
            ipa=req.ipa or "",
            notes=req.notes or "",
            meaning=req.meaning or "",
            lock_exact=bool(getattr(req, "lock_exact", False)),
        )
        lex_fp = str(res.get("lexicon_hash") or await asyncio.to_thread(compute_lexicon_fingerprint))
        return JSONResponse(
            {
                **res,
                "lexicon_hash": lex_fp,
            },
            headers=NO_STORE_HEADERS,
        )
    except R2PersistenceError as r2e:
        raise HTTPException(status_code=503, detail=redact_sensitive_text(r2e), headers=NO_STORE_HEADERS)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve), headers=NO_STORE_HEADERS)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=redact_sensitive_text(exc), headers=NO_STORE_HEADERS)


@app.post("/api/dictionary/suggest-tweaks")
async def api_dictionary_suggest_tweaks(
    request: Request,
    owner: Dict[str, Any] = Depends(_dep_require_owner),
):
    """Owner-only $0 deterministic Edge-TTS phonetic spelling tweak suggestions (< 5ms)."""
    req = await parse_model_after_auth(request, DictionarySuggestTweaksRequest)
    from backend.edge_tts_diction import clean_word_for_tweak_suggestions, generate_edge_tts_spelling_tweaks
    from backend.pronunciation_store import normalize_store_locale

    loc = normalize_store_locale(req.locale or "hi-IN")
    cleaned = clean_word_for_tweak_suggestions(req.word)
    tweaks = generate_edge_tts_spelling_tweaks(cleaned, locale=loc) if cleaned else []
    return JSONResponse(
        {"word": cleaned, "locale": loc, "tweaks": tweaks},
        headers=NO_STORE_HEADERS,
    )


@app.get("/api/pacing-presets")
async def api_get_pacing_presets():
    """Returns built-in + saved Edge-TTS Ghazal Pacing Presets."""
    from backend.pacing_presets import list_pacing_presets
    presets = await asyncio.to_thread(list_pacing_presets)
    return JSONResponse({"success": True, "presets": presets}, headers=NO_STORE_HEADERS)


@app.post("/api/pacing-presets")
async def api_save_pacing_preset(
    request: Request,
    owner: Dict[str, Any] = Depends(_dep_require_owner),
):
    """Owner-only endpoint to persist an extracted Ghazal Pacing Preset into R2."""
    req = await parse_model_after_auth(request, PacingPresetSaveRequest)
    from backend.pacing_presets import list_pacing_presets, save_pacing_preset

    try:
        saved = await asyncio.to_thread(
            save_pacing_preset,
            name=req.name,
            intra_sher_ms=req.intra_sher_ms,
            inter_sher_ms=req.inter_sher_ms,
            rate=req.rate,
        )
        all_presets = await asyncio.to_thread(list_pacing_presets)
        return JSONResponse(
            {"success": True, "preset": saved, "presets": all_presets},
            headers=NO_STORE_HEADERS,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve), headers=NO_STORE_HEADERS)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=redact_sensitive_text(exc), headers=NO_STORE_HEADERS)


@app.get("/api/owner/dictionary/status")
async def api_owner_dictionary_status(
    request: Request,
    _owner: Dict[str, Any] = Depends(_dep_require_owner),
):
    """Owner-only live R2 dictionary manifest & custom overlay telemetry."""
    from backend.services.rewrite_dictionary import get_owner_dictionary_status

    status_doc = await asyncio.to_thread(get_owner_dictionary_status)
    return JSONResponse(status_doc, headers=NO_STORE_HEADERS)


@app.post("/api/owner/dictionary/upload")
async def api_owner_dictionary_upload(
    request: Request,
    _owner: Dict[str, Any] = Depends(_dep_require_owner),
):
    """Owner-only custom CSV / JSON dictionary uploader (`<= 2 MB`, UTF-8 BOM safe)."""
    from backend.services.rewrite_dictionary import _MAX_UPLOAD_BYTES, ingest_owner_custom_dictionary

    ct = (request.headers.get("content-type") or "").lower()
    content_len = request.headers.get("content-length")
    if content_len and content_len.isdigit() and int(content_len) > _MAX_UPLOAD_BYTES + 262_144:
        raise HTTPException(status_code=413, detail="Custom dictionary file must be <= 2 MB.", headers=NO_STORE_HEADERS)

    body_bytes = await request.body()
    if len(body_bytes) > _MAX_UPLOAD_BYTES + 262_144:
        raise HTTPException(status_code=413, detail="Custom dictionary file must be <= 2 MB.", headers=NO_STORE_HEADERS)

    filename = "custom_dictionary.json"
    promote_global = True
    payload_bytes = body_bytes
    if "multipart/form-data" in ct:
        fields, uploaded = _parse_multipart_upload(request.headers.get("content-type", ""), body_bytes)
        if not uploaded:
            raise HTTPException(status_code=400, detail="Select a .csv or .json dictionary file to upload.", headers=NO_STORE_HEADERS)
        filename, payload_bytes = uploaded
        if str(fields.get("promote_global") or "").strip().lower() in ("0", "false", "no"):
            promote_global = False
    elif "application/json" in ct:
        try:
            obj = json.loads(body_bytes.decode("utf-8-sig"))
            if isinstance(obj, dict) and "csv" in obj:
                filename = str(obj.get("filename") or "custom.csv")
                payload_bytes = str(obj["csv"]).encode("utf-8")
            elif isinstance(obj, dict):
                promote_global = bool(obj.get("promote_global", True))
                filename = str(obj.get("filename") or "custom.json")
                entries_payload = obj.get("entries") if "entries" in obj else obj
                payload_bytes = json.dumps(entries_payload, ensure_ascii=False).encode("utf-8")
        except Exception:
            pass

    if len(payload_bytes) > _MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Custom dictionary file must be <= 2 MB.", headers=NO_STORE_HEADERS)

    try:
        from backend.pronunciation_store import R2PersistenceError
        res = await asyncio.to_thread(
            ingest_owner_custom_dictionary,
            payload_bytes,
            filename=filename,
            promote_global=promote_global,
        )
        return JSONResponse(res, headers=NO_STORE_HEADERS)
    except R2PersistenceError as r2e:
        raise HTTPException(status_code=503, detail=redact_sensitive_text(r2e), headers=NO_STORE_HEADERS)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve), headers=NO_STORE_HEADERS)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=redact_sensitive_text(exc), headers=NO_STORE_HEADERS)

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
async def api_jay_feedback(
    request: Request,
    owner: Dict[str, Any] = Depends(_dep_require_owner),
):
    """
    Explicit Reinforcement for Jay:
    - 'reinforce': Locks winning speed/pitch parameters, boosts confidence, increments level.
    - 'retune': Generates a distinct alternate poetic cadence candidate.
    """
    req = await parse_model_after_auth(request, JayFeedbackRequest)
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
        raise HTTPException(status_code=500, detail=redact_sensitive_text(e), headers=NO_STORE_HEADERS)

@app.post("/api/jay/teach-word")
async def api_jay_teach_word(
    request: Request,
    owner: Dict[str, Any] = Depends(_dep_require_owner),
):
    """Adds or updates a custom Hindi/Urdu talaffuz pronunciation rule for Jay."""
    req = await parse_model_after_auth(request, JayTeachWordRequest)
    try:
        taught = jay_instance.teach_word(req.word, req.pronunciation)
        return {
            "success": True,
            "message": f"Learned pronunciation for '{req.word}' → '{req.pronunciation}'",
            "taught": taught,
            "profile": jay_instance.get_profile()
        }
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve), headers=NO_STORE_HEADERS)
    except Exception as e:
        raise HTTPException(status_code=500, detail=redact_sensitive_text(e), headers=NO_STORE_HEADERS)

@app.delete("/api/jay/teach-word")
async def api_jay_delete_word(
    request: Request,
    _owner: Dict[str, Any] = Depends(_dep_require_owner),
    word: Optional[str] = Query(None, description="Word to delete from Jay's talaffuz memory"),
):
    """Deletes a taught word from Jay's custom vocabulary."""
    clean_word = str(word or "").strip()
    if not clean_word:
        raise HTTPException(status_code=422, detail="word query parameter is required.", headers=NO_STORE_HEADERS)
    try:
        deleted = jay_instance.remove_taught_word(clean_word)
        return {
            "success": deleted,
            "word": clean_word,
            "profile": jay_instance.get_profile()
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=redact_sensitive_text(e), headers=NO_STORE_HEADERS)

@app.post("/api/jay/set-register")
async def api_jay_set_register(
    request: Request,
    owner: Dict[str, Any] = Depends(_dep_require_owner),
):
    """Sets Jay's preferred poetic register: 'auto' | 'hindi' | 'urdu'."""
    req = await parse_model_after_auth(request, JayRegisterRequest)
    try:
        reg = jay_instance.set_register(req.register_mode)
        return {
            "success": True,
            "register": reg,
            "profile": jay_instance.get_profile()
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=redact_sensitive_text(e), headers=NO_STORE_HEADERS)

@app.post("/api/jay/reset")
async def api_jay_reset(
    request: Request,
    _owner: Dict[str, Any] = Depends(_dep_require_owner),
):
    """Resets Jay's learned memory to factory fresh defaults."""
    try:
        prof = jay_instance.reset()
        return {
            "success": True,
            "message": "Jay's self-learning memory has been reset to factory fresh defaults.",
            "profile": prof
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=redact_sensitive_text(e), headers=NO_STORE_HEADERS)

@app.post("/api/rhythm/feedback")
async def api_rhythm_feedback(
    request: Request,
    owner: Dict[str, Any] = Depends(_dep_require_owner),
):
    """
    User reinforcement endpoint:
    - 'perfect': Reinforces the current cadence profile parameters.
    - 'retune': Nudges profile parameters towards deeper poetic dramatic cadence.
    """
    req = await parse_model_after_auth(request, RhythmFeedbackRequest)
    try:
        updated = apply_user_cadence_feedback(req.voice_id, req.action)
        return {
            "success": True,
            "message": f"Successfully updated cadence learning profile for {req.voice_id}.",
            "profile": updated
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=redact_sensitive_text(e), headers=NO_STORE_HEADERS)

@app.post("/api/export/reel")
async def api_export_reel(
    request: Request,
    creator: Dict[str, Any] = Depends(_dep_require_studio_auth),
):
    """Exports a 1080x1920 24fps H.264/AAC MP4 Reel staged under caller's R2 user prefix."""
    from backend.reel_exporter import export_reel_mp4

    req = await parse_model_after_auth(request, ReelExportRequest)
    prod_enforced = is_production_auth_enforced()

    owner_uid = (creator or {}).get("profile_id") or None
    raw_audio_url = (req.audio_url or "").strip()
    fb_audio_url = (req.audio_fallback_url or "").strip() or None
    for cand_url in (raw_audio_url, fb_audio_url or ""):
        if cand_url.lower().startswith(("http://", "https://")):
            from backend.services.r2_storage import validate_user_owned_r2_url
            ok_own, st_own, reason_own = validate_user_owned_r2_url(
                cand_url,
                user_id=owner_uid or "studio",
                allow_local_offline=not prod_enforced,
            )
            if not ok_own:
                raise HTTPException(status_code=st_own, detail=reason_own, headers=NO_STORE_HEADERS)

    consumed_render_quota = False
    quota_info: Optional[Dict[str, Any]] = None
    if prod_enforced and owner_uid:
        allowed, quota_info = await asyncio.to_thread(check_and_consume_daily_quota, owner_uid, "render")
        if not allowed:
            raise HTTPException(status_code=429, detail=quota_info["message"], headers=NO_STORE_HEADERS)
        consumed_render_quota = True

    try:
        from backend.reel_exporter import resolve_platform_aspect_ratio
        resolved_ratio = resolve_platform_aspect_ratio(req.platform, req.aspect_ratio)
        res = await asyncio.to_thread(
            export_reel_mp4,
            frame_data_url=req.frame_data_url,
            audio_url=req.audio_url,
            accent_color=req.accent_color or "#9A3412",
            include_waveform=True if req.include_waveform is None else bool(req.include_waveform),
            owner_user_id=owner_uid,
            cover_image_b64=req.cover_image_b64,
            intro_card_b64=req.intro_card_b64,
            timeline=req.timeline,
            audio_fallback_url=fb_audio_url,
            aspect_ratio=resolved_ratio,
            poet_name=req.poet_name,
            slides=[s.model_dump() for s in (req.slides or [])] if req.slides else None,
            pre_stamped=bool(req.pre_stamped),
        )
        if isinstance(res, dict) and owner_uid:
            for k in ("reel_url", "local_cover_url", "download_url"):
                raw_u = str(res.get(k) or "").split("?", 1)[0]
                if raw_u.startswith("/static/output/") or raw_u.startswith("/api/download/"):
                    register_local_media_owner(Path(raw_u).name, owner_uid)
        if quota_info and quota_info.get("quota") and isinstance(res, dict):
            res["daily_usage"] = quota_info["quota"]
        return res
    except PermissionError as pe:
        if consumed_render_quota and owner_uid:
            await asyncio.to_thread(refund_daily_quota, owner_uid, "render")
        raise HTTPException(status_code=403, detail=redact_sensitive_text(pe), headers=NO_STORE_HEADERS)
    except ValueError as ve:
        if consumed_render_quota and owner_uid:
            await asyncio.to_thread(refund_daily_quota, owner_uid, "render")
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve), headers=NO_STORE_HEADERS)
    except FileNotFoundError as fnf:
        if consumed_render_quota and owner_uid:
            await asyncio.to_thread(refund_daily_quota, owner_uid, "render")
        raise HTTPException(status_code=404, detail=redact_sensitive_text(fnf), headers=NO_STORE_HEADERS)
    except Exception as e:
        if consumed_render_quota and owner_uid:
            await asyncio.to_thread(refund_daily_quota, owner_uid, "render")
        raise HTTPException(status_code=500, detail=f"Reel export failed: {redact_sensitive_text(e)}", headers=NO_STORE_HEADERS)


@app.get("/api/user/preferences")
async def api_get_user_preferences(request: Request):
    """Loads caller's saved studio voice/pitch/tempo/soundscape/aspect_ratio defaults."""
    from fastapi.responses import JSONResponse
    from backend.services.auth_guard import NO_STORE_HEADERS, is_production_auth_enforced, require_auth
    from backend.services.supabase_service import get_user_preferences

    prod_enforced = is_production_auth_enforced()
    creator = await asyncio.to_thread(
        require_auth,
        request,
        allow_yt_session=True,
        allow_local_fallback_in_dev=not prod_enforced,
    )
    uid = (creator or {}).get("profile_id") or ""
    prefs = await asyncio.to_thread(get_user_preferences, uid)
    return JSONResponse(
        {"success": True, "preferences": prefs, "favorites": prefs.get("favorites", [])},
        headers={**NO_STORE_HEADERS, "Vary": "Cookie"},
    )


@app.put("/api/user/preferences")
async def api_put_user_preferences(request: Request):
    """Persists caller's studio preferences across reloads/devices with safe clamping."""
    from fastapi.responses import JSONResponse
    from backend.services.auth_guard import NO_STORE_HEADERS, assert_same_origin, is_production_auth_enforced, require_auth
    from backend.services.supabase_service import get_user_preferences, save_user_preferences

    assert_same_origin(request)
    prod_enforced = is_production_auth_enforced()
    creator = await asyncio.to_thread(
        require_auth,
        request,
        allow_yt_session=True,
        allow_local_fallback_in_dev=not prod_enforced,
    )
    req = await parse_model_after_auth(request, UserPreferencesRequest)
    uid = (creator or {}).get("profile_id") or ""
    current = await asyncio.to_thread(get_user_preferences, uid)
    merged = {
        **current,
        **{k: v for k, v in req.model_dump(exclude_none=True).items()},
    }
    saved = await asyncio.to_thread(save_user_preferences, uid, merged)
    return JSONResponse(
        {"success": True, "preferences": saved, "favorites": saved.get("favorites", [])},
        headers={**NO_STORE_HEADERS, "Vary": "Cookie"},
    )


@app.get("/api/download/{filename}")
async def download_file(
    filename: str,
    request: Request,
    name: Optional[str] = Query(None, description="Optional clean download filename"),
    rt: Optional[str] = Query(None),
):
    """Provides a one-click download with proper attachment headers for MP3/MP4/PNG Reels & Audio."""
    if not re.match(r"^[A-Za-z0-9_.\-]+$", filename) or ".." in filename:
        raise HTTPException(status_code=400, detail="Invalid filename.")

    safe_filename = Path(filename).name
    ext = Path(safe_filename).suffix.lower()
    if ext == ".mp4":
        default_name = "mehfil_reel.mp4"
    elif ext == ".png":
        default_name = "mehfil_post.png"
    else:
        default_name = "shayari_voiceover.mp3"

    out_name = Path(name).name if name else default_name
    out_name = re.sub(r"[^a-zA-Z0-9._\-]", "_", out_name) or default_name

    return await _serve_local_or_r2_media(
        safe_filename,
        request=request,
        local_candidates=[
            OUTPUT_STATIC_DIR / safe_filename,
            STATIC_DIR / "output" / safe_filename,
            EXPORTS_DIR / safe_filename,
        ],
        rt=rt,
        as_attachment=True,
        out_filename=out_name,
        not_found_detail="Requested media file not found.",
    )


class VisualDirectionRequest(BaseModel):
    poem_text: str = Field(..., min_length=1, max_length=6000)
    mode: str = Field("poem", max_length=16)
    language: str = Field("hindi", max_length=24)
    aspect_ratio: str = Field("1:1", max_length=12)
    slide_count: int = Field(1, ge=1, le=3)
    voice_name: str = Field("Mehfil Studio", max_length=80)
    voice_tone: str = Field("Warm Poetic", max_length=80)
    voice_gender: str = Field("neutral", max_length=24)
    mood_hint: str = Field("", max_length=240)


class SceneRenderRequest(BaseModel):
    flux_prompt: str = Field(..., min_length=1, max_length=900)
    aspect_ratio: str = Field("1:1", max_length=12)
    scene_index: int = Field(1, ge=1, le=3)
    slide_count: int = Field(1, ge=1, le=3)
    poem_text: str = Field("", max_length=6000)
    mode: str = Field("poem", max_length=16)
    mood_hint: str = Field("", max_length=240)
    reference_image_data_url: str = Field("", max_length=6000000)


@app.get("/api/visuals/health")
async def api_visuals_health(request: Request, probe: int = 0):
    """Secret-free Cloudflare Workers AI readiness check; `?probe=1` runs 16-token Owner check."""
    from backend.services.creative_visuals import get_visuals_health_status, probe_director_live
    from backend.services.rate_limit import _hashed_client_ip

    actor, _, caller_is_owner = await asyncio.to_thread(
        _resolve_studio_actor_sync,
        request,
        allow_local_owner_fallback=not is_production_auth_enforced(),
    )
    _enforce_route_rate_limit(
        request,
        "visuals_health",
        user_id=actor.user_id or None,
        max_requests=20,
        window_seconds=60,
        detail="Too many visual health checks. Please wait a moment.",
    )
    client_ip = _hashed_client_ip(request)
    status_payload = get_visuals_health_status(client_ip=client_ip, is_authenticated=bool(actor.is_authenticated))

    if probe:
        if not caller_is_owner:
            raise HTTPException(
                status_code=403,
                detail="Live Cloudflare Workers AI probe (`?probe=1`) requires Owner access.",
                headers=NO_STORE_HEADERS,
            )
        probe_res = await probe_director_live()
        status_payload.update(probe_res)

    return JSONResponse(status_payload, headers=NO_STORE_HEADERS)


@app.get("/api/visuals/status")
async def api_visuals_status(request: Request):
    """Returns non-sensitive Cloudflare Workers AI availability + daily scene quota snapshot."""
    from backend.services.creative_visuals import is_cf_visuals_configured, peek_visuals_quota
    from backend.services.rate_limit import _hashed_client_ip

    actor, _, _ = await asyncio.to_thread(
        _resolve_studio_actor_sync,
        request,
        allow_local_owner_fallback=False,
    )
    client_ip = _hashed_client_ip(request)
    return JSONResponse(
        {
            "success": True,
            "configured": is_cf_visuals_configured(),
            "is_authenticated": bool(actor.is_authenticated),
            "quota": peek_visuals_quota(client_ip, bool(actor.is_authenticated)),
        },
        headers=NO_STORE_HEADERS,
    )


@app.post("/api/visuals/direct")
async def api_visuals_direct(request: Request):
    """Stage 1+2 Literary Art Director with quota guard and graceful Canva/Adobe/Photo fallback."""
    assert_same_origin(request)
    from backend.services.creative_visuals import direct_visuals_with_workers_ai
    from backend.services.rate_limit import _hashed_client_ip

    actor, _, _ = await asyncio.to_thread(
        _resolve_studio_actor_sync,
        request,
        allow_local_owner_fallback=False,
    )
    _enforce_route_rate_limit(
        request,
        "visuals_direct",
        user_id=actor.user_id or None,
        max_requests=20,
        window_seconds=60,
        detail="Too many Visual Art Director requests right now. Please wait a few seconds.",
    )
    req = await parse_model_after_auth(request, VisualDirectionRequest)
    if req.slide_count > 1 and not actor.is_authenticated:
        return JSONResponse(
            {
                "success": False,
                "auth_required_for_carousel": True,
                "detail": "Sign in with Google or Instagram to unlock 2–3 slide Evolving Flow carousels. Free 1-card Hero generation is open to everyone.",
            },
            status_code=403,
            headers=NO_STORE_HEADERS,
        )

    client_ip = _hashed_client_ip(request)
    result = await direct_visuals_with_workers_ai(
        poem_text=req.poem_text,
        mode=req.mode,
        language=req.language,
        aspect_ratio=req.aspect_ratio,
        slide_count=req.slide_count,
        voice_name=req.voice_name,
        voice_tone=req.voice_tone,
        voice_gender=req.voice_gender,
        mood_hint=req.mood_hint,
        client_ip=client_ip,
        is_authenticated=bool(actor.is_authenticated),
    )
    return JSONResponse(result, headers=NO_STORE_HEADERS)


@app.post("/api/visuals/render-scene")
async def api_visuals_render_scene(request: Request):
    """Stage 3 FLUX backdrop generator (1 image/call) with strict daily/IP caps and dual fallback."""
    assert_same_origin(request)
    from backend.services.creative_visuals import render_scene_with_workers_ai
    from backend.services.rate_limit import _hashed_client_ip

    actor, _, _ = await asyncio.to_thread(
        _resolve_studio_actor_sync,
        request,
        allow_local_owner_fallback=False,
    )
    _enforce_route_rate_limit(
        request,
        "visuals_render",
        user_id=actor.user_id or None,
        max_requests=18,
        window_seconds=60,
        detail="Too many visual scene renders in a minute. Please wait a moment.",
    )
    req = await parse_model_after_auth(request, SceneRenderRequest)
    if (req.slide_count > 1 or req.scene_index > 1) and not actor.is_authenticated:
        return JSONResponse(
            {
                "success": False,
                "auth_required_for_carousel": True,
                "detail": "Sign in to render multi-slide Evolving Flow carousel scenes.",
            },
            status_code=403,
            headers=NO_STORE_HEADERS,
        )

    client_ip = _hashed_client_ip(request)
    result = await render_scene_with_workers_ai(
        flux_prompt=req.flux_prompt,
        aspect_ratio=req.aspect_ratio,
        scene_index=req.scene_index,
        poem_text=req.poem_text,
        mode=req.mode,
        mood_hint=req.mood_hint,
        client_ip=client_ip,
        is_authenticated=bool(actor.is_authenticated),
        reference_image_data_url=req.reference_image_data_url,
    )
    return JSONResponse(result, headers=NO_STORE_HEADERS)


from backend.routers.publish_oauth import router as publish_oauth_router
app.include_router(publish_oauth_router)


@app.api_route("/{key_file}", methods=["GET", "HEAD"], include_in_schema=False)
async def serve_indexnow_key_file(key_file: str):
    """Serves `{INDEXNOW_KEY}.txt` ONLY when INDEXNOW_KEY matches a validated token."""
    from backend.services.seo_pages import PUBLIC_SEO_CACHE_HEADERS, get_validated_indexnow_key

    key = get_validated_indexnow_key()
    if key and key_file == f"{key}.txt":
        return PlainTextResponse(content=key, headers=PUBLIC_SEO_CACHE_HEADERS)
    raise HTTPException(status_code=404, detail="Not Found")

if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
