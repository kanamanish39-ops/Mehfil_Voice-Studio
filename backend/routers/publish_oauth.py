"""
Mehfil Voice Studio — OAuth, Owner Guard & 4-Platform Publish Router
====================================================================
Restored cleanly from pre-rollback commit 9742f5a without touching ANY
v4.0 voice, TTS, SSML, prosody, emotion, or mastering modules.

Routes included:
- Auth & Owner Session: /api/auth/me, /api/auth/session, /api/auth/logout, /api/auth/delete-account
- Instagram OAuth & Publish: /api/auth/instagram/*, /api/instagram/publish
- YouTube OAuth & Publish: /api/auth/youtube/*, /api/youtube/publish
- WhatsApp Channel (Owner-only): /api/whatsapp/status, /api/whatsapp/publish
- Facebook Page (Owner-only): /api/facebook/status, /api/facebook/publish
- R2 Staging & Growth Metadata: /api/media/stage-card, /api/r2/upload, /api/r2/stage, /api/posts, /api/growth/metadata
- Meta Compliance Pages: /privacy, /terms, /data-deletion-status
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote as _quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel

from backend.config import OUTPUT_STATIC_DIR
from backend.reel_exporter import export_reel_mp4
from backend.services.auth_guard import (
    NO_STORE_HEADERS,
    assert_same_origin,
    get_session,
    is_https_request,
    is_owner_request,
    is_production_auth_enforced,
    parse_model_after_auth,
    require_owner,
    resolve_studio_creator_session,
    sanitize_redirect_path,
)
from backend.services.security_logger import redact_sensitive_text

_log = logging.getLogger("mehfil.publish_oauth")

router = APIRouter()


async def _dep_require_studio_auth(request: Request) -> Dict[str, Any]:
    """Enforce same-origin + authenticated creator (IG/YT, Google Sign-In, or local dev fallback) before body/query parsing."""
    assert_same_origin(request)
    prod_enforced = _is_production_auth_enforced()
    sess = await asyncio.to_thread(
        resolve_studio_creator_session,
        request,
        allow_yt_session=True,
        allow_google_session=True,
        allow_local_fallback=not prod_enforced,
    )
    if not sess:
        raise HTTPException(
            status_code=401,
            detail="Authentication required. Please sign in with Google or Instagram first.",
            headers={**NO_STORE_HEADERS, "X-Mehfil-Auth": "required"},
        )
    return sess


async def _dep_require_strict_auth(request: Request) -> Dict[str, Any]:
    """Enforce same-origin + verified session (IG/YT or Google Sign-In) without dev fallback."""
    assert_same_origin(request)
    sess = await asyncio.to_thread(
        resolve_studio_creator_session,
        request,
        allow_yt_session=True,
        allow_google_session=True,
        allow_local_fallback=False,
    )
    if not sess:
        raise HTTPException(
            status_code=401,
            detail="Authentication required. Please sign in with Google or Instagram first.",
            headers={**NO_STORE_HEADERS, "X-Mehfil-Auth": "required"},
        )
    return sess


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
    cover_image_b64: Optional[str] = None
    intro_card_b64: Optional[str] = None
    timeline: Optional[Dict[str, Any]] = None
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
    user_tags: Optional[List[str]] = None


class SeoGenerateRequest(BaseModel):
    script: str = ""
    emotion: Optional[str] = "neutral"
    top_handles: Optional[List[str]] = None
    include_live_trends: Optional[bool] = True
    hook_override: Optional[str] = ""
    poet_name: Optional[str] = None
    websites: Optional[List[Dict[str, str]]] = None


class SeoSyncInsightsRequest(BaseModel):
    saved_handles: Optional[List[str]] = None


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
    aspect_ratio: Optional[str] = None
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
    aspect_ratio: Optional[str] = None
    script_text: Optional[str] = ""
    title: Optional[str] = ""
    bucket: Optional[str] = ""
    follower_handle: Optional[str] = ""
    challenge_word: Optional[str] = ""


class FacebookPublishRequest(BaseModel):
    media_type: str = "PHOTO"
    media_url: Optional[str] = ""
    mediaUrl: Optional[str] = ""
    cover_url: Optional[str] = ""
    coverUrl: Optional[str] = ""
    aspect_ratio: Optional[str] = None
    caption: Optional[str] = ""
    title: Optional[str] = ""
    script_text: Optional[str] = ""
    bucket: Optional[str] = ""
    follower_handle: Optional[str] = ""
    challenge_word: Optional[str] = ""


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


class IntroStoryGenerateRequest(BaseModel):
    poem_text: Optional[str] = ""
    script: Optional[str] = ""
    script_mode: Optional[str] = None
    mood: Optional[str] = "neutral"
    angle: Optional[str] = "scene"


def _is_https_request(request: Request) -> bool:
    return is_https_request(request)


def _is_production_auth_enforced() -> bool:
    return is_production_auth_enforced()


def _resolve_badge_flag(show_brand_badge: Optional[bool], clean_export: Optional[bool]) -> bool:
    if show_brand_badge is not None:
        return bool(show_brand_badge)
    if clean_export is True:
        return False
    return True


def _resolve_creator_session(
    request: Request,
    *,
    require_auth_if_oauth_configured: bool = True,
    allow_local_fallback: bool = True,
    allow_google_session: bool = False,
) -> Optional[Dict[str, Any]]:
    from backend.services.instagram_service import is_instagram_oauth_configured

    session = (
        resolve_studio_creator_session(
            request,
            allow_yt_session=True,
            allow_google_session=True,
            allow_local_fallback=False,
        )
        if allow_google_session
        else get_session(
            request,
            allow_yt_session=True,
            allow_local_fallback=False,
        )
    )
    if session:
        return session

    if require_auth_if_oauth_configured and (_is_production_auth_enforced() or is_instagram_oauth_configured()):
        raise HTTPException(
            status_code=401,
            detail="Please sign in with Google or 'Continue with Instagram' to render full audio, export HD Reels/Cards, or publish (100% free).",
            headers={**NO_STORE_HEADERS, "X-Mehfil-Auth": "required"},
        )

    if allow_local_fallback and not _is_production_auth_enforced():
        return get_session(request, allow_yt_session=False, allow_local_fallback=True)
    return None


async def _refund_daily_quota_after_failure(user_id: Optional[str], kind: str) -> None:
    from backend.services.rate_limit import refund_daily_quota

    try:
        await asyncio.to_thread(refund_daily_quota, user_id or "", kind)
    except Exception as exc:
        print(f"Daily {kind} quota refund failed: {type(exc).__name__}")


async def _build_auth_status_payload(request: Request) -> Dict[str, Any]:
    from backend.services.auth_guard import can_access_kavya_voice, is_owner_request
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

    try:
        creator = await asyncio.to_thread(
            _resolve_creator_session,
            request,
            require_auth_if_oauth_configured=False,
            allow_local_fallback=False,
            allow_google_session=True,
        )
    except Exception:
        creator = None
    ig_pub_channel = None
    try:
        from backend.services.auth_guard import resolve_instagram_publish_channel

        ig_pub_channel = await asyncio.to_thread(
            resolve_instagram_publish_channel,
            request,
            primary_creator=creator,
        )
    except Exception:
        ig_pub_channel = None
    is_owner = bool(is_owner_request(request, creator))
    try:
        can_use_kavya, _, _ = await asyncio.to_thread(can_access_kavya_voice, request, creator=creator)
    except Exception:
        can_use_kavya = bool(is_owner)
    yt_pid = None
    if creator and not str(creator.get("profile_id") or "").startswith("yt_"):
        yt_pid = creator["profile_id"]
    try:
        yt_conn = await asyncio.to_thread(
            resolve_youtube_connection,
            cookie_value=request.cookies.get(YT_TOKEN_COOKIE_NAME) or "",
            profile_id=yt_pid,
        )
    except Exception:
        yt_conn = None
    yt_status = sanitize_youtube_status(yt_conn)
    default_usage = {
        "tts_used": 0,
        "tts_limit": DAILY_TTS_LIMIT,
        "tts_remaining": DAILY_TTS_LIMIT,
        "render_used": 0,
        "render_limit": DAILY_RENDER_LIMIT,
        "render_remaining": DAILY_RENDER_LIMIT,
        "reset_at": None,
    }
    if creator:
        try:
            daily_usage = await asyncio.to_thread(get_daily_usage, creator["profile_id"])
        except Exception:
            daily_usage = default_usage
    else:
        daily_usage = default_usage
    from backend.services.byok_vault import get_byok_status
    from backend.services.user_auth import build_actor_context, get_google_client_id

    actor = await asyncio.to_thread(build_actor_context, request, ig_session=creator)
    if not creator and actor.is_authenticated and actor.user_id:
        try:
            daily_usage = await asyncio.to_thread(get_daily_usage, actor.user_id)
        except Exception:
            daily_usage = default_usage
    is_owner = bool(is_owner or actor.is_owner)
    wa_public = (
        {**get_whatsapp_public_config(), "authorized": True}
        if is_owner
        else {"configured": False, "authorized": False}
    )
    ig_uname = ""
    if creator:
        ig_uname = str(
            creator.get("instagram_username") or creator.get("ig_username") or ""
        ).lstrip("@").strip()
    can_use_kavya = bool(can_use_kavya or is_owner)
    auth_authenticated = bool(creator or actor.is_authenticated)

    byok_status: Optional[Dict[str, Any]] = None
    byok_configured = False
    if actor.is_authenticated and actor.user_id and not is_owner:
        try:
            byok_status = await asyncio.to_thread(get_byok_status, actor.user_id)
            byok_configured = bool(
                (byok_status.get("chirp3_hd") or {}).get("configured")
                or (byok_status.get("azure_f0") or {}).get("configured")
            )
        except Exception:
            byok_status = None
            byok_configured = False

    google_client_id = get_google_client_id()

    if actor.is_authenticated and actor.auth_source == "google":
        active_provider = "google"
        effective_ig_uname = ""
        effective_creator = None
    elif creator and str(creator.get("auth_type") or "").lower() == "instagram":
        active_provider = "instagram"
        effective_ig_uname = ig_uname
        effective_creator = creator
    elif creator and str(creator.get("auth_type") or "").lower() == "youtube":
        active_provider = "youtube"
        effective_ig_uname = ""
        effective_creator = creator
    elif creator and str(creator.get("auth_type") or "").lower() == "instagram_publish":
        active_provider = "instagram_publish"
        effective_ig_uname = str(creator.get("ig_username") or "").lstrip("@").strip()
        effective_creator = creator
    else:
        active_provider = "none"
        effective_ig_uname = ig_uname
        effective_creator = creator

    studio_uid = str(
        (creator or {}).get("profile_id")
        or (actor.user_id if actor.is_authenticated else "")
        or ""
    ).strip()

    display_name = ""
    if active_provider == "google":
        display_name = str(actor.name or actor.email or "")
    elif effective_creator:
        display_name = str(effective_creator.get("full_name") or effective_ig_uname or "")
    if not display_name and actor.is_authenticated:
        display_name = str(actor.name or actor.email or "")

    ig_pub_payload = {
        "connected": bool(ig_pub_channel and ig_pub_channel.get("ig_username")),
        "ig_username": str((ig_pub_channel or {}).get("ig_username") or ""),
        "account_type": str((ig_pub_channel or {}).get("account_type") or ""),
        "separate_from_login": bool(ig_pub_channel and ig_pub_channel.get("from_publish_cookie")),
    }

    return {
        "success": True,
        "authenticated": auth_authenticated,
        "provider": active_provider,
        "studio_uid": studio_uid,
        "isOwner": is_owner,
        "is_owner": is_owner,
        "auth_source": actor.auth_source if actor.is_authenticated else (active_provider if effective_creator else "none"),
        "email": actor.email if actor.auth_source == "google" else "",
        "name": actor.name or display_name,
        "picture": actor.picture if actor.auth_source == "google" else "",
        "byok_configured": byok_configured,
        "byok": byok_status,
        "google_signin_enabled": bool(google_client_id),
        "google_client_id": google_client_id,
        "instagram_username": effective_ig_uname,
        "instagram_publish": ig_pub_payload,
        "canUseKavya": bool(can_use_kavya),
        "displayName": display_name,
        "user": effective_creator,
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


@router.api_route("/api/auth/me", methods=["GET", "HEAD"])
@router.api_route("/api/auth/session", methods=["GET", "HEAD"])
async def api_auth_me(request: Request):
    """Returns signed-in creator minimal metadata (never raw allowlists/tokens/email) + fair-use quota."""
    from fastapi.responses import JSONResponse
    from backend.services.auth_guard import NO_STORE_HEADERS

    payload = await _build_auth_status_payload(request)
    return JSONResponse(payload, headers=NO_STORE_HEADERS)


@router.api_route("/api/auth/instagram/status", methods=["GET", "HEAD"])
async def api_instagram_status(request: Request):
    """Returns minimal caller-scoped Instagram login & publish channel status without raw tokens."""
    from backend.services.auth_guard import (
        is_owner_request,
        resolve_instagram_publish_channel,
        resolve_studio_creator_session,
    )

    primary = await asyncio.to_thread(
        resolve_studio_creator_session,
        request,
        allow_yt_session=True,
        allow_google_session=True,
        allow_ig_pub_session=True,
        allow_local_fallback=False,
    )
    ig_pub = await asyncio.to_thread(resolve_instagram_publish_channel, request, primary_creator=primary)
    if not primary and not ig_pub:
        return {"success": True, "authenticated": False, "connected": False, "isOwner": False}
    return {
        "success": True,
        "authenticated": bool(primary or ig_pub),
        "connected": bool(ig_pub and ig_pub.get("ig_username")),
        "ig_username": (ig_pub or {}).get("ig_username") or "",
        "full_name": (primary or {}).get("full_name") or "",
        "account_type": (ig_pub or primary or {}).get("account_type") or "",
        "isOwner": bool(is_owner_request(request, primary)),
    }


@router.post("/api/auth/instagram/disconnect")
async def api_instagram_disconnect(request: Request):
    """Disconnects the Instagram publishing channel without logging out primary Google/Studio sessions."""
    from fastapi.responses import JSONResponse
    from backend.services.auth_guard import NO_STORE_HEADERS, resolve_studio_creator_session
    from backend.services.instagram_service import (
        IG_PUBLISH_COOKIE_NAME,
        OAUTH_STATE_COOKIE_NAME,
        seal_ig_publish_channel,
    )

    assert_same_origin(request)
    primary = await asyncio.to_thread(
        resolve_studio_creator_session,
        request,
        allow_yt_session=False,
        allow_google_session=True,
        allow_ig_pub_session=False,
        allow_local_fallback=False,
    )
    resp = JSONResponse({"success": True, "connected": False}, headers=NO_STORE_HEADERS)
    secure_flag = _is_https_request(request)
    resp.delete_cookie(OAUTH_STATE_COOKIE_NAME, path="/", httponly=True, samesite="lax", secure=secure_flag)
    if primary and str(primary.get("auth_type") or "") == "instagram" and primary.get("profile_id"):
        resp.set_cookie(
            key=IG_PUBLISH_COOKIE_NAME,
            value=seal_ig_publish_channel(owner_uid=str(primary["profile_id"]), unlinked=True),
            httponly=True,
            samesite="lax",
            secure=secure_flag,
            path="/",
        )
    else:
        resp.delete_cookie(IG_PUBLISH_COOKIE_NAME, path="/", httponly=True, samesite="lax", secure=secure_flag)
    return resp


def _clear_all_auth_cookies(resp: Response, request: Request) -> None:
    from backend.services.auth_guard import clear_social_auth_cookies

    clear_social_auth_cookies(resp, request, include_youtube=True)


@router.post("/api/auth/logout")
async def api_auth_logout(request: Request):
    from fastapi.responses import JSONResponse
    from backend.services.auth_guard import NO_STORE_HEADERS
    from backend.services.user_auth import clear_user_session_cookie, require_logout_csrf_same_origin

    require_logout_csrf_same_origin(request)
    resp = JSONResponse(
        {"ok": True, "success": True, "signed_out": True, "authenticated": False},
        headers=NO_STORE_HEADERS,
    )
    _clear_all_auth_cookies(resp, request)
    clear_user_session_cookie(resp, request)
    return resp


@router.post("/api/auth/delete-account")
async def api_auth_delete_account(request: Request):
    """
    Revokes connected OAuth tokens best-effort, deletes caller's Supabase profile/posts/
    youtube_connections rows + Cloudflare R2 `users/<opaque_user_hash>/` assets, and clears cookies.
    """
    from fastapi.responses import JSONResponse
    from backend.services.auth_guard import NO_STORE_HEADERS, resolve_studio_creator_session
    from backend.services.rate_limit import check_ip_user_rate_limit
    from backend.services.supabase_service import delete_creator_by_profile_id
    from backend.services.youtube_service import (
        YT_TOKEN_COOKIE_NAME,
        disconnect_youtube_connection,
        resolve_youtube_connection,
    )

    assert_same_origin(request)

    creator = await asyncio.to_thread(
        resolve_studio_creator_session,
        request,
        allow_yt_session=True,
        allow_google_session=True,
        allow_ig_pub_session=False,
        allow_local_fallback=False,
    )
    if not creator:
        raise HTTPException(
            status_code=401,
            detail="Authentication required.",
            headers={**NO_STORE_HEADERS, "X-Mehfil-Auth": "required"},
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

    from backend.services.user_auth import clear_user_session_cookie

    del_res = await asyncio.to_thread(delete_creator_by_profile_id, pid)
    resp = JSONResponse(
        {"success": True, "authenticated": False, **del_res},
        headers=NO_STORE_HEADERS,
    )
    _clear_all_auth_cookies(resp, request)
    clear_user_session_cookie(resp, request)
    return resp


def _is_popup_oauth_request(popup: Optional[str]) -> bool:
    return str(popup or "").strip().lower() in ("1", "true", "yes")


def _render_oauth_popup_result_html(
    *,
    provider: str,
    ok: bool,
    detail: str = "",
    hint: str = "",
    fallback_url: str = "/studio",
    status_code: int = 200,
) -> HTMLResponse:
    """Renders a strict CSP-safe popup completion page that notifies the PWA/opener without inline JS."""
    import html as _html
    from backend.services.auth_guard import NO_STORE_HEADERS, sanitize_redirect_path

    clean_provider = "youtube" if str(provider).strip().lower() == "youtube" else "instagram"
    provider_label = "YouTube" if clean_provider == "youtube" else "Instagram"
    safe_fallback = sanitize_redirect_path(fallback_url)
    title = f"{provider_label} Connected" if ok else f"{provider_label} Sign-In Notice"
    heading = f"{provider_label} Connected" if ok else f"{provider_label} Sign-In Did Not Complete"
    body_text = detail or (
        f"Your {provider_label} publishing connection is active. Returning to Mehfil Voice Studio…"
        if ok
        else f"Could not complete {provider_label} sign-in."
    )
    hint_block = (
        f'<p style="font-size:12px;line-height:1.55;color:#98A0B3;background:rgba(228,180,101,0.08);border:1px solid rgba(228,180,101,0.22);border-radius:10px;padding:12px;margin:0 0 18px;">{_html.escape(hint)}</p>'
        if hint
        else ""
    )
    heading_color = "#E4B465" if ok else "#F87171"
    return HTMLResponse(
        f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_html.escape(title)} • Mehfil Voice Studio</title></head>
<body style="font-family:system-ui,sans-serif;background:#080A12;color:#F5EFE4;display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;padding:24px;">
  <main id="mehfilOauthPopupData" data-provider="{clean_provider}" data-ok="{'true' if ok else 'false'}" data-error="{_html.escape('' if ok else str(body_text)[:240], quote=True)}" data-detail="{_html.escape(str(body_text)[:240], quote=True)}" data-fallback-url="{_html.escape(safe_fallback, quote=True)}" style="max-width:460px;width:100%;background:#101422;border:1px solid rgba(228,180,101,0.35);border-radius:16px;padding:28px;box-sizing:border-box;">
    <h2 style="margin:0 0 10px;color:{heading_color};font-size:20px;">{_html.escape(heading)}</h2>
    <p id="mehfilPopupStatusMsg" style="font-size:14px;line-height:1.6;margin:0 0 14px;">{_html.escape(body_text)}</p>
    {hint_block}
    <div style="display:flex;flex-wrap:wrap;gap:10px;align-items:center;">
      <button type="button" id="mehfilPopupCloseBtn" style="padding:10px 18px;border-radius:10px;border:none;background:#E4B465;color:#0D101B;font-weight:700;font-size:14px;cursor:pointer;">Close Window</button>
      <a id="mehfilPopupContinueLink" href="{_html.escape(safe_fallback, quote=True)}" style="display:inline-block;padding:10px 16px;border-radius:10px;border:1px solid rgba(228,180,101,0.35);color:#F5EFE4;text-decoration:none;font-size:13px;font-weight:600;">Open Mehfil Studio</a>
    </div>
  </main>
  <script defer src="/static/oauth_popup_done.js?v=1.0"></script>
</body></html>""",
        status_code=status_code,
        headers=NO_STORE_HEADERS,
    )


@router.api_route("/api/auth/instagram/login", methods=["GET", "HEAD"])
async def api_instagram_login(
    request: Request,
    next_path: Optional[str] = Query("/studio", alias="next"),
    popup: Optional[str] = Query(None),
    purpose: Optional[str] = Query("login"),
):
    """
    Generates a cryptographically random CSRF `state`, sanitized `?next=`,
    and flow purpose (`login` vs `publish`), stores them in an HttpOnly SameSite=Lax
    cookie (10 min TTL), and redirects 302 to Instagram Login.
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
    safe_next = sanitize_redirect_path(next_path)
    is_popup = _is_popup_oauth_request(popup)
    clean_purpose = "publish" if str(purpose or "").strip().lower() == "publish" else "login"
    fallback_cb = f"{str(request.base_url).rstrip('/')}/api/auth/instagram/callback"
    try:
        oauth_url = build_instagram_login_url(state=state, fallback_redirect_uri=fallback_cb)
    except RuntimeError as re_err:
        raise HTTPException(status_code=400, detail=str(re_err))

    resp = RedirectResponse(url=oauth_url, status_code=302)
    resp.set_cookie(
        key=OAUTH_STATE_COOKIE_NAME,
        value=create_ig_state_token(state, safe_next, popup=is_popup, purpose=clean_purpose),
        max_age=600,
        httponly=True,
        samesite="lax",
        secure=_is_https_request(request),
        path="/",
    )
    return resp


@router.get("/api/auth/instagram/callback")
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

    state_payload = verify_ig_state_token(request.cookies.get(OAUTH_STATE_COOKIE_NAME))
    cookie_state = (state_payload or {}).get("state") or ""
    safe_next = sanitize_redirect_path((state_payload or {}).get("next"))
    is_popup = bool((state_payload or {}).get("popup"))
    purpose = str((state_payload or {}).get("purpose") or "login").strip().lower()
    sep = "&" if "?" in safe_next else "?"
    err_login_suffix = "&ig_login=1" if purpose != "publish" else ""

    if error:
        raw_reason = redact_sensitive_text(error_description or error_reason or error)
        fallback_err_url = f"{safe_next}{sep}ig_error={_quote(str(raw_reason)[:180])}&ig_auth_error={_quote(str(raw_reason)[:180])}{err_login_suffix}"
        if is_popup:
            pop_err = _render_oauth_popup_result_html(
                provider="instagram",
                ok=False,
                detail=str(raw_reason),
                hint=PERSONAL_ACCOUNT_HINT,
                fallback_url=fallback_err_url,
                status_code=200,
            )
            pop_err.delete_cookie(OAUTH_STATE_COOKIE_NAME, path="/")
            return pop_err
        safe_reason = _html.escape(str(raw_reason))
        safe_hint = _html.escape(PERSONAL_ACCOUNT_HINT)
        cancel_resp = HTMLResponse(
            f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Instagram Sign-In Notice</title></head>
<body style="font-family:system-ui,sans-serif;background:#080A12;color:#F5EFE4;display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;padding:24px;">
  <div style="max-width:480px;background:#101422;border:1px solid rgba(228,180,101,0.35);border-radius:16px;padding:28px;">
    <h2 style="margin:0 0 10px;color:#E4B465;">Instagram Sign-In Cancelled</h2>
    <p style="font-size:14px;line-height:1.6;margin:0 0 14px;">{safe_reason}</p>
    <p style="font-size:12px;line-height:1.55;color:#98A0B3;background:rgba(228,180,101,0.08);border:1px solid rgba(228,180,101,0.22);border-radius:10px;padding:12px;margin:0 0 18px;">{safe_hint}</p>
    <a href="{_html.escape(fallback_err_url, quote=True)}" style="display:inline-block;padding:10px 18px;border-radius:10px;background:#E4B465;color:#0D101B;text-decoration:none;font-weight:700;font-size:14px;">Return to Mehfil Voice Studio</a>
  </div>
</body></html>""",
            status_code=400,
        )
        cancel_resp.delete_cookie(OAUTH_STATE_COOKIE_NAME, path="/")
        return cancel_resp

    if not state or not cookie_state or not _hmac.compare_digest(cookie_state, state):
        raise HTTPException(status_code=403, detail="Invalid or expired Instagram OAuth CSRF state parameter.")

    if not code:
        raise HTTPException(status_code=400, detail="Missing Instagram authorization code.")

    fallback_cb = f"{str(request.base_url).rstrip('/')}/api/auth/instagram/callback"
    try:
        from backend.services.auth_guard import resolve_studio_creator_session
        from backend.services.facebook_service import FB_CONN_COOKIE
        from backend.services.instagram_service import (
            IG_PUBLISH_COOKIE_NAME,
            seal_ig_publish_channel,
        )

        res = await asyncio.to_thread(complete_instagram_login, code=code, fallback_redirect_uri=fallback_cb)
        ig_user_obj = res.get("user") if isinstance(res.get("user"), dict) else {}
        ig_handle = str(res.get("ig_username") or ig_user_obj.get("ig_username") or "").lstrip("@").strip()
        success_url = (
            f"{safe_next}{sep}ig_connected=1"
            if purpose == "publish"
            else f"{safe_next}{sep}ig_login=1"
        )
        if is_popup:
            if purpose == "publish":
                detail_msg = (
                    f"Connected @{ig_handle} for Instagram publishing."
                    if ig_handle
                    else "Connected Instagram for publishing."
                )
            else:
                detail_msg = (
                    f"Signed in with Instagram as @{ig_handle}."
                    if ig_handle
                    else "Signed in with Instagram."
                )
            resp = _render_oauth_popup_result_html(
                provider="instagram",
                ok=True,
                detail=detail_msg,
                fallback_url=success_url,
                status_code=200,
            )
        else:
            resp = RedirectResponse(url=success_url, status_code=302)

        secure_flag = _is_https_request(request)
        resp.delete_cookie(
            OAUTH_STATE_COOKIE_NAME,
            path="/",
            httponly=True,
            samesite="lax",
            secure=secure_flag,
        )

        if purpose == "publish":
            primary_creator = await asyncio.to_thread(
                resolve_studio_creator_session,
                request,
                allow_yt_session=True,
                allow_google_session=True,
                allow_ig_pub_session=False,
                allow_local_fallback=False,
            )
            ig_pid = str(ig_user_obj.get("id") or ig_user_obj.get("profile_id") or "").strip()
            ig_uid = str(
                ig_user_obj.get("instagram_user_id")
                or ig_user_obj.get("ig_user_id")
                or ""
            ).strip()
            if not ig_pid or not ig_uid:
                from backend.services.instagram_service import verify_session_token as _verify_ig_jwt

                tok_data = _verify_ig_jwt(str(res.get("session_token") or ""))
                if tok_data:
                    ig_pid = ig_pid or str(tok_data.get("profile_id") or "").strip()
                    ig_uid = ig_uid or str(tok_data.get("ig_user_id") or "").strip()
                    ig_handle = ig_handle or str(tok_data.get("ig_username") or "").lstrip("@").strip()
            pub_cookie_val = seal_ig_publish_channel(
                profile_id=ig_pid,
                ig_user_id=ig_uid,
                ig_username=ig_handle,
                account_type=str(ig_user_obj.get("account_type") or ""),
                owner_uid=(primary_creator or {}).get("profile_id") or "",
            )
            resp.set_cookie(
                key=IG_PUBLISH_COOKIE_NAME,
                value=pub_cookie_val,
                httponly=True,
                samesite="lax",
                secure=secure_flag,
                path="/",
            )
            return resp

        from backend.services.user_auth import clear_user_session_cookie
        from backend.services.youtube_service import YT_STATE_COOKIE_NAME, YT_TOKEN_COOKIE_NAME

        clear_user_session_cookie(resp, request)
        for stale_ck in (IG_PUBLISH_COOKIE_NAME, YT_TOKEN_COOKIE_NAME, YT_STATE_COOKIE_NAME):
            resp.delete_cookie(
                stale_ck,
                path="/",
                httponly=True,
                samesite="lax",
                secure=secure_flag,
            )
        resp.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=res["session_token"],
            httponly=True,
            samesite="lax",
            secure=secure_flag,
            path="/",
        )
        if res.get("fb_cookie_value"):
            resp.set_cookie(
                key=FB_CONN_COOKIE,
                value=res["fb_cookie_value"],
                httponly=True,
                samesite="lax",
                secure=secure_flag,
                path="/",
            )
        return resp
    except Exception as exc:
        clean_err = redact_sensitive_text(exc)
        fallback_err_url = f"{safe_next}{sep}ig_error={_quote(clean_err[:180])}&ig_auth_error={_quote(clean_err[:180])}{err_login_suffix}"
        if is_popup:
            err_resp = _render_oauth_popup_result_html(
                provider="instagram",
                ok=False,
                detail=clean_err,
                hint=PERSONAL_ACCOUNT_HINT,
                fallback_url=fallback_err_url,
                status_code=200,
            )
            err_resp.delete_cookie(OAUTH_STATE_COOKIE_NAME, path="/")
            return err_resp
        safe_msg = _html.escape(clean_err)
        safe_hint = _html.escape(PERSONAL_ACCOUNT_HINT)
        err_resp = HTMLResponse(
            f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Instagram Sign-In Error</title></head>
<body style="font-family:system-ui,sans-serif;background:#080A12;color:#F5EFE4;display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;padding:24px;">
  <div style="max-width:480px;background:#101422;border:1px solid rgba(228,180,101,0.35);border-radius:16px;padding:28px;">
    <h2 style="margin:0 0 10px;color:#F87171;">Could Not Complete Instagram Sign-In</h2>
    <p style="font-size:14px;line-height:1.6;margin:0 0 14px;">{safe_msg}</p>
    <p style="font-size:12px;line-height:1.55;color:#98A0B3;background:rgba(228,180,101,0.08);border:1px solid rgba(228,180,101,0.22);border-radius:10px;padding:12px;margin:0 0 18px;">{safe_hint}</p>
    <a href="{_html.escape(fallback_err_url, quote=True)}" style="display:inline-block;padding:10px 18px;border-radius:10px;background:#E4B465;color:#0D101B;text-decoration:none;font-weight:700;font-size:14px;">Return to Studio</a>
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
        except Exception as exc:
            _log.debug("signed_request JSON body decode fallback: %s", exc)
    if body:
        from urllib.parse import parse_qs
        parsed = parse_qs(body.decode("utf-8", errors="ignore"))
        if parsed.get("signed_request"):
            return str(parsed["signed_request"][0])
    return str(request.query_params.get("signed_request") or "")


@router.post("/api/auth/instagram/deauthorize")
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


@router.post("/api/auth/instagram/data-deletion")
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


@router.get("/data-deletion-status", response_class=HTMLResponse)
async def serve_data_deletion_status(code: str = Query("")):
    import html as _html
    from backend.services.auth_guard import NO_STORE_HEADERS

    safe_code = _html.escape(code or "completed")
    return HTMLResponse(
        f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Data Deletion Status • Mehfil Voice Studio</title></head>
<body style="font-family:system-ui,sans-serif;background:#080A12;color:#F5EFE4;padding:40px 20px;margin:0;">
  <main style="max-width:640px;margin:0 auto;background:#101422;border:1px solid rgba(228,180,101,0.3);border-radius:16px;padding:32px;">
    <h1 style="margin:0 0 12px;color:#E4B465;font-size:22px;">Instagram Data Deletion Confirmed</h1>
    <p style="line-height:1.65;color:#F5EFE4;">All stored Instagram tokens, creator profile fields, and post history linked to this request have been deleted from Mehfil Voice Studio.</p>
    <p style="font-family:monospace;background:#0D101B;padding:12px;border-radius:8px;border:1px solid rgba(228,180,101,0.2);">Confirmation Code: <strong>{safe_code}</strong></p>
    <p style="margin-top:20px;"><a href="/studio" style="color:#E4B465;">← Return to Mehfil Voice Studio</a></p>
  </main>
</body></html>""",
        headers=NO_STORE_HEADERS,
    )


@router.post("/api/media/stage-card")
async def api_stage_card_media(request: Request):
    """
    Normalizes an exported 1080x1920 (9:16) or 1080x1350 (4:5) poetry card,
    strips EXIF/GPS metadata, enforces daily quota + rate limit, and uploads to
    Cloudflare R2 under caller-scoped `users/<opaque_user_hash>/`.
    """
    from backend.services.auth_guard import NO_STORE_HEADERS, is_owner_request
    from backend.services.r2_storage import build_user_r2_key, decode_image_data_url, prepare_branded_card_image, upload_media_bytes
    from backend.services.rate_limit import check_and_consume_daily_quota, check_ip_user_rate_limit
    from backend.services.security_logger import redact_sensitive_text

    assert_same_origin(request)
    creator = await asyncio.to_thread(
        _resolve_creator_session,
        request,
        require_auth_if_oauth_configured=_is_production_auth_enforced(),
        allow_google_session=True,
    )
    if (os.environ.get("OWNER_ONLY_R2") or "").strip().lower() in ("1", "true", "yes") and not is_owner_request(request, creator):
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

    req = await parse_model_after_auth(request, StageCardRequest)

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


@router.post("/api/r2/upload")
@router.post("/api/r2/stage")
async def api_r2_owner_stage(request: Request):
    """Owner-only R2 staging endpoint (`require_owner` + `assert_same_origin` + EXIF strip)."""
    from backend.services.auth_guard import require_owner
    from backend.services.r2_storage import build_user_r2_key, decode_image_data_url, prepare_branded_card_image, upload_media_bytes
    from backend.services.security_logger import redact_sensitive_text

    assert_same_origin(request)
    owner = await asyncio.to_thread(require_owner, request)
    req = await parse_model_after_auth(request, StageCardRequest)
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


@router.post("/api/instagram/publish")
async def api_instagram_publish(request: Request):
    """
    Stages media to Cloudflare R2 under caller's `users/<opaque_user_hash>/` prefix
    and publishes directly to caller's authenticated Instagram account with strict
    anti-SSRF & anti-IDOR media URL ownership validation.
    """
    import base64
    from backend.services.auth_guard import NO_STORE_HEADERS, is_owner_request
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

    assert_same_origin(request)
    creator = await asyncio.to_thread(
        _resolve_creator_session,
        request,
        require_auth_if_oauth_configured=True,
        allow_google_session=True,
    )
    if (os.environ.get("OWNER_ONLY_INSTAGRAM") or "").strip().lower() in ("1", "true", "yes") and not is_owner_request(request, creator):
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

    req = await parse_model_after_auth(request, InstagramPublishRequest)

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

    # Validate connected Instagram publish channel token BEFORE consuming daily render quota
    from backend.services.auth_guard import resolve_instagram_publish_channel

    ig_channel = await asyncio.to_thread(
        resolve_instagram_publish_channel,
        request,
        primary_creator=creator,
    )
    ig_target_pid = (ig_channel or {}).get("profile_id") or ""
    if not is_scheduled:
        full_creator = (
            await asyncio.to_thread(get_creator_profile, ig_target_pid, include_secrets=True)
            if ig_target_pid
            else None
        )
        if not full_creator or not full_creator.get("access_token") or not full_creator.get("ig_user_id"):
            raise HTTPException(
                status_code=401,
                detail="Please connect a free Instagram Creator or Business account in Publish before posting.",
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

    consumed_render_quota = False
    if media_url or len(slides_urls) >= 2:
        # Already rendered & quota-checked via /api/export/reel or /api/media/stage-card
        quota_now = await asyncio.to_thread(get_daily_usage, creator["profile_id"])
        quota_info = {"allowed": True, "quota": quota_now, "message": "OK"}
    else:
        allowed, quota_info = await asyncio.to_thread(check_and_consume_daily_quota, creator["profile_id"], "render")
        if not allowed:
            raise HTTPException(status_code=429, detail=quota_info["message"], headers=NO_STORE_HEADERS)
        consumed_render_quota = True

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

        from backend.reel_exporter import resolve_platform_aspect_ratio
        ratio_used = resolve_platform_aspect_ratio(
            "instagram_reels" if clean_type == "REELS" else "instagram_feed",
            req.aspect_ratio,
        )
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
                    aspect_ratio=ratio_used,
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
                    cover_image_b64=req.cover_image_b64,
                    intro_card_b64=req.intro_card_b64,
                    timeline=req.timeline,
                    aspect_ratio=ratio_used,
                )
                if (
                    reel_res.get("storage_provider") == "cloudflare_r2"
                    and str(reel_res.get("reel_url") or "").startswith("https://")
                ):
                    media_url = str(reel_res["reel_url"])
                    if not cover_url and str(reel_res.get("cover_url") or "").startswith("https://"):
                        cover_url = str(reel_res["cover_url"])
                else:
                    local_src = str(reel_res.get("download_url") or reel_res["reel_url"]).split("?")[0]
                    rel_name = Path(local_src).name
                    mp4_path = OUTPUT_STATIC_DIR / rel_name
                    staged = await asyncio.to_thread(
                        upload_media_bytes,
                        await asyncio.to_thread(mp4_path.read_bytes),
                        key=build_user_r2_key(creator["profile_id"], ext="mp4", filename=rel_name),
                        content_type="video/mp4",
                        public_base_url=str(request.base_url).rstrip("/"),
                    )
                    media_url = staged["url"]
                    cover_cand = str(reel_res.get("cover_url") or "")
                    if not cover_url and cover_cand.startswith("https://"):
                        cover_url = cover_cand
            else:
                raw_img = decode_image_data_url(req.frame_data_url)
                card_ratio = req.aspect_ratio if (req.aspect_ratio or "").strip() in ("9:16", "3:4", "4:5", "1:1", "16:9") else "4:5"
                jpg_bytes, _, _ = await asyncio.to_thread(
                    prepare_branded_card_image,
                    raw_img,
                    aspect_ratio=card_ratio,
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

        if clean_type == "REELS" and not cover_url and ((req.cover_image_b64 or "").strip() or (req.frame_data_url or "").strip()):
            raw_cover = decode_image_data_url((req.cover_image_b64 or "").strip() or req.frame_data_url)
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
            profile_id=ig_target_pid or creator["profile_id"],
            post_owner_id=creator["profile_id"],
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
            user_tags=req.user_tags,
        )
        pub_res["media_url"] = media_url
        pub_res["ratio_used"] = ratio_used
        if clean_type == "REELS":
            pub_res["cover_url"] = cover_url
            pub_res["coverUrl"] = cover_url
        pub_res["brand_badge_applied"] = apply_badge
        pub_res["watermarked"] = apply_badge
        pub_res["free_tier"] = True
        pub_res["daily_usage"] = quota_info["quota"]
        return pub_res
    except PermissionError as pe:
        if consumed_render_quota:
            await _refund_daily_quota_after_failure(creator["profile_id"], "render")
        raise HTTPException(status_code=403, detail=str(pe), headers=NO_STORE_HEADERS)
    except ValueError as ve:
        if consumed_render_quota:
            await _refund_daily_quota_after_failure(creator["profile_id"], "render")
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve))
    except FileNotFoundError as fnf:
        if consumed_render_quota:
            await _refund_daily_quota_after_failure(creator["profile_id"], "render")
        raise HTTPException(status_code=404, detail=redact_sensitive_text(fnf))
    except Exception as exc:
        if consumed_render_quota:
            await _refund_daily_quota_after_failure(creator["profile_id"], "render")
        raise HTTPException(status_code=500, detail=f"Instagram publish failed: {redact_sensitive_text(exc)}")


# ==============================================================================
# YouTube Shorts OAuth + Resumable Upload Routes (Google OAuth 2.0 + PKCE + AES-GCM)
# ==============================================================================

@router.api_route("/api/auth/youtube/login", methods=["GET", "HEAD"])
async def api_youtube_login(
    request: Request,
    next_path: Optional[str] = Query("/studio", alias="next"),
    popup: Optional[str] = Query(None),
):
    """
    Generates cryptographically random CSRF `state` + PKCE S256 verifier/challenge,
    seals them in an AES-256-GCM HttpOnly cookie, and redirects to Google OAuth consent.
    """
    from backend.services.auth_guard import resolve_studio_creator_session, sanitize_redirect_path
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
    safe_next = sanitize_redirect_path(next_path)
    is_popup = _is_popup_oauth_request(popup)
    code_verifier, code_challenge = generate_pkce_pair()
    assert_same_origin(request)
    creator = await asyncio.to_thread(
        resolve_studio_creator_session,
        request,
        allow_yt_session=False,
        allow_google_session=True,
        allow_ig_pub_session=False,
        allow_local_fallback=False,
    )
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
            popup=is_popup,
        ),
        max_age=600,
        httponly=True,
        samesite="lax",
        secure=_is_https_request(request),
        path="/",
    )
    return resp


@router.get("/api/auth/youtube/callback")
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
    from backend.services.auth_guard import resolve_studio_creator_session, sanitize_redirect_path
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
    is_popup = bool((state_payload or {}).get("popup"))
    sep = "&" if "?" in next_path else "?"

    if error:
        fallback_err_url = f"{next_path}{sep}yt_error={_quote(str(error)[:120])}"
        if is_popup:
            resp = _render_oauth_popup_result_html(
                provider="youtube",
                ok=False,
                detail=f"YouTube authorization returned: {str(error)[:120]}",
                fallback_url=fallback_err_url,
                status_code=200,
            )
        else:
            resp = RedirectResponse(url=fallback_err_url, status_code=302)
        resp.delete_cookie(YT_STATE_COOKIE_NAME, path="/")
        return resp

    expected_state = (state_payload or {}).get("state") or ""
    if not state or not expected_state or not _hmac.compare_digest(expected_state, state):
        raise HTTPException(status_code=403, detail="Invalid or expired YouTube OAuth CSRF state parameter.")

    if not code:
        raise HTTPException(status_code=400, detail="Missing Google authorization code.")

    creator = await asyncio.to_thread(
        resolve_studio_creator_session,
        request,
        allow_yt_session=False,
        allow_google_session=True,
        allow_ig_pub_session=False,
        allow_local_fallback=False,
    )
    bound_pid = (creator or {}).get("profile_id") or ((state_payload or {}).get("profile_id") or None)
    existing_conn = await asyncio.to_thread(
        resolve_youtube_connection,
        cookie_value=request.cookies.get(YT_TOKEN_COOKIE_NAME) or "",
        profile_id=bound_pid,
        allow_store_fallback=True,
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
        success_url = f"{next_path}{sep}yt_connected=1"
        if is_popup:
            ch_title = str(res.get("channelTitle") or "").strip()
            detail_msg = (
                f"Connected YouTube channel {ch_title} for Shorts & Video publishing."
                if ch_title
                else "Connected YouTube for Shorts & Video publishing."
            )
            resp = _render_oauth_popup_result_html(
                provider="youtube",
                ok=True,
                detail=detail_msg,
                fallback_url=success_url,
                status_code=200,
            )
        else:
            resp = RedirectResponse(url=success_url, status_code=302)
        resp.delete_cookie(
            YT_STATE_COOKIE_NAME,
            path="/",
            httponly=True,
            samesite="lax",
            secure=_is_https_request(request),
        )
        resp.set_cookie(
            key=YT_TOKEN_COOKIE_NAME,
            value=res["sealed_cookie"],
            httponly=True,
            samesite="lax",
            secure=_is_https_request(request),
            path="/",
        )
        return resp
    except Exception as exc:
        clean_err = redact_sensitive_text(exc)
        fallback_err_url = f"{next_path}{sep}yt_error={_quote(clean_err[:180])}"
        if is_popup:
            resp = _render_oauth_popup_result_html(
                provider="youtube",
                ok=False,
                detail=clean_err,
                fallback_url=fallback_err_url,
                status_code=200,
            )
        else:
            resp = RedirectResponse(url=fallback_err_url, status_code=302)
        resp.delete_cookie(YT_STATE_COOKIE_NAME, path="/")
        return resp


@router.api_route("/api/auth/youtube/status", methods=["GET", "HEAD"])
async def api_youtube_status(request: Request):
    """Returns `{ connected, channelTitle?, channelId?, thumbnailUrl? }` without exposing raw tokens."""
    from backend.services.auth_guard import resolve_studio_creator_session
    from backend.services.youtube_service import (
        YT_TOKEN_COOKIE_NAME,
        resolve_youtube_connection,
        sanitize_youtube_status,
    )

    assert_same_origin(request)
    creator = await asyncio.to_thread(
        resolve_studio_creator_session,
        request,
        allow_yt_session=False,
        allow_google_session=True,
        allow_ig_pub_session=False,
        allow_local_fallback=False,
    )
    conn = await asyncio.to_thread(
        resolve_youtube_connection,
        cookie_value=request.cookies.get(YT_TOKEN_COOKIE_NAME) or "",
        profile_id=(creator or {}).get("profile_id"),
    )
    status_payload = sanitize_youtube_status(conn)
    return {"success": True, **status_payload}


@router.post("/api/auth/youtube/disconnect")
async def api_youtube_disconnect(request: Request):
    """Revokes YouTube token best-effort and clears encrypted cookie + server storage."""
    from fastapi.responses import JSONResponse
    from backend.services.auth_guard import NO_STORE_HEADERS, resolve_studio_creator_session
    from backend.services.youtube_service import (
        YT_STATE_COOKIE_NAME,
        YT_TOKEN_COOKIE_NAME,
        disconnect_youtube_connection,
        resolve_youtube_connection,
    )

    assert_same_origin(request)
    creator = await asyncio.to_thread(
        resolve_studio_creator_session,
        request,
        allow_yt_session=False,
        allow_google_session=True,
        allow_ig_pub_session=False,
        allow_local_fallback=False,
    )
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
    for ck in (YT_TOKEN_COOKIE_NAME, YT_STATE_COOKIE_NAME):
        resp.delete_cookie(
            ck,
            path="/",
            httponly=True,
            samesite="lax",
            secure=_is_https_request(request),
        )
    return resp


@router.post("/api/youtube/publish")
async def api_youtube_publish(request: Request):
    """
    Uploads caller's staged Cloudflare R2 9:16 MP4 directly to YouTube Shorts
    with strict authenticated session, per-user R2 anti-IDOR check, and rate limiting.
    """
    from fastapi.responses import JSONResponse
    from backend.services.auth_guard import NO_STORE_HEADERS, is_owner_request, resolve_studio_creator_session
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

    assert_same_origin(request)
    creator = await asyncio.to_thread(
        resolve_studio_creator_session,
        request,
        allow_yt_session=True,
        allow_google_session=True,
        allow_ig_pub_session=False,
        allow_local_fallback=False,
    )
    if not creator:
        raise HTTPException(
            status_code=401,
            detail="Authentication required. Please sign in with Google, Instagram, or YouTube first.",
            headers={**NO_STORE_HEADERS, "X-Mehfil-Auth": "required"},
        )
    if (os.environ.get("OWNER_ONLY_YOUTUBE") or "").strip().lower() in ("1", "true", "yes") and not is_owner_request(request, creator):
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

    req = await parse_model_after_auth(request, YouTubePublishRequest)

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
        from backend.reel_exporter import resolve_platform_aspect_ratio
        yt_ratio_used = resolve_platform_aspect_ratio(
            "youtube_video" if video_fmt == "long_form" else "youtube_shorts",
            req.aspect_ratio,
        )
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
        if isinstance(pub_res, dict):
            pub_res["ratio_used"] = yt_ratio_used
        updated_conn = pub_res.pop("updated_connection", None)
        token_refreshed = bool(pub_res.pop("token_refreshed", False))
        resp = JSONResponse(pub_res, headers=NO_STORE_HEADERS)
        if token_refreshed and updated_conn:
            resp.set_cookie(
                key=YT_TOKEN_COOKIE_NAME,
                value=seal_youtube_connection(updated_conn),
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
# Owner-Only WhatsApp Channel & Website Webhook Feed (`/api/webhook/content`)
# ==============================================================================

@router.api_route("/api/webhook/content", methods=["GET", "HEAD", "POST"])
async def api_website_webhook_content(request: Request):
    """
    Website-hosted JSON Webhook endpoint (`https://mehfilvoicestudio.com/api/webhook/content`)
    for Make.com / external automations to fetch latest Shayari, Reel MP4 URLs,
    HD Cover images, and WhatsApp captions without storing external Make URLs in backend.
    Protected by `WEBSITE_WEBHOOK_SECRET` (Authorization Bearer / `x-webhook-secret` header)
    or verified Owner session on production (`NO_STORE_HEADERS`).
    Query-string secrets (`?token=` / `?secret=`) are deprecated and rejected.
    """
    from fastapi.responses import JSONResponse, Response
    from backend.services.auth_guard import (
        NO_STORE_HEADERS,
        get_session,
        is_owner_request,
        is_production_auth_enforced,
    )
    from backend.services.rate_limit import check_ip_user_rate_limit
    from backend.services.whatsapp_service import (
        build_website_webhook_response,
        is_website_webhook_secret_configured,
        verify_website_webhook_secret,
    )

    ip_ok, retry_after = check_ip_user_rate_limit(request, "website_webhook", max_requests=60, window_seconds=60)
    if not ip_ok:
        raise HTTPException(
            status_code=429,
            detail="Too many webhook requests.",
            headers={**NO_STORE_HEADERS, "Retry-After": str(retry_after)},
        )

    if (request.query_params.get("token") or "").strip() or (request.query_params.get("secret") or "").strip():
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "detail": "Webhook secrets in URL query parameters (?token= / ?secret=) are deprecated and rejected. Pass the secret via Authorization: Bearer or x-webhook-secret header.",
            },
            headers=NO_STORE_HEADERS,
        )

    auth_hdr = (request.headers.get("authorization") or "").strip()
    bearer = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else ""
    candidate_secret = (
        bearer
        or (request.headers.get("x-webhook-secret") or "").strip()
        or (request.headers.get("x-api-key") or "").strip()
    )

    secret_configured = is_website_webhook_secret_configured()
    secret_valid = verify_website_webhook_secret(candidate_secret) if secret_configured else False

    owner_sess_ok = False
    if not secret_valid:
        sess = await asyncio.to_thread(get_session, request, allow_yt_session=False, allow_local_fallback=False)
        owner_sess_ok = is_owner_request(request, sess)

    if secret_configured:
        if not (secret_valid or owner_sess_ok):
            return JSONResponse(
                status_code=401,
                content={"ok": False, "detail": "Invalid or missing website webhook secret."},
                headers=NO_STORE_HEADERS,
            )
    elif is_production_auth_enforced():
        if not owner_sess_ok:
            return JSONResponse(
                status_code=503,
                content={
                    "ok": False,
                    "detail": "WEBSITE_WEBHOOK_SECRET is not configured on Vercel for external webhook calls.",
                },
                headers=NO_STORE_HEADERS,
            )

    if request.method == "HEAD":
        return Response(status_code=200, headers=NO_STORE_HEADERS)

    raw_limit = request.query_params.get("limit") or "10"
    since = (request.query_params.get("since") or "").strip()
    if request.method == "POST":
        try:
            body_obj = await request.json()
            if isinstance(body_obj, dict):
                if body_obj.get("limit") is not None:
                    raw_limit = str(body_obj.get("limit"))
                if body_obj.get("since"):
                    since = str(body_obj.get("since")).strip()
        except Exception:
            pass

    try:
        parsed_limit = max(1, min(25, int(raw_limit)))
    except ValueError:
        parsed_limit = 10

    payload = await asyncio.to_thread(build_website_webhook_response, limit=parsed_limit, since=since)
    return JSONResponse(payload, headers=NO_STORE_HEADERS)


@router.api_route("/api/whatsapp/status", methods=["GET", "HEAD"])
async def api_whatsapp_status(request: Request):
    """
    Strictly Owner-Only WhatsApp status check.
    Returns 401/403 with `{configured: false, authorized: false}` (never leaking JID/instance/token)
    for anyone except verified owner sessions.
    """
    from fastapi.responses import JSONResponse
    from backend.services.auth_guard import NO_STORE_HEADERS, get_session, is_owner_request
    from backend.services.user_auth import verify_google_session_cookie
    from backend.services.whatsapp_service import check_whatsapp_status

    sess = await asyncio.to_thread(get_session, request, allow_yt_session=False, allow_local_fallback=False)
    g_sess = verify_google_session_cookie(request)
    if not sess and g_sess is None:
        return JSONResponse(
            status_code=401,
            content={"configured": False, "authorized": False, "connected": False, "error": "Authentication required", "detail": "Authentication required"},
            headers={**NO_STORE_HEADERS, "X-Mehfil-Auth": "required"},
        )
    if not is_owner_request(request, sess):
        return JSONResponse(
            status_code=403,
            content={"configured": False, "authorized": False, "connected": False, "error": "Forbidden", "detail": "Forbidden"},
            headers=NO_STORE_HEADERS,
        )

    status_payload = await asyncio.to_thread(check_whatsapp_status)
    return JSONResponse(status_payload, headers=NO_STORE_HEADERS)


@router.post("/api/whatsapp/publish")
async def api_whatsapp_publish(request: Request):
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

    assert_same_origin(request)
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

    req = await parse_model_after_auth(request, WhatsAppPublishRequest)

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
        from backend.reel_exporter import resolve_platform_aspect_ratio
        wa_ratio_used = resolve_platform_aspect_ratio(
            "whatsapp_channel" if image_url or "channel" in b_fmt else "whatsapp_status",
            req.aspect_ratio,
        )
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
        if isinstance(pub_res, dict):
            pub_res["ratio_used"] = wa_ratio_used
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


@router.get("/api/posts")
async def api_list_posts(request: Request):
    from backend.services.auth_guard import is_production_auth_enforced
    from backend.services.supabase_service import list_posts

    creator = await asyncio.to_thread(
        _resolve_creator_session,
        request,
        require_auth_if_oauth_configured=is_production_auth_enforced(),
        allow_local_fallback=False,
        allow_google_session=True,
    )
    if not creator:
        return {"success": True, "posts": []}
    posts = await asyncio.to_thread(list_posts, creator["profile_id"], limit=25)
    return {"success": True, "posts": posts}


@router.api_route("/api/content/starter-scripts", methods=["GET", "HEAD"])
async def api_starter_scripts():
    from backend.services.poetry_studio import list_starter_scripts

    scripts = list_starter_scripts()
    return {"success": True, "count": len(scripts), "scripts": scripts}


@router.api_route("/api/growth/metadata", methods=["GET", "HEAD"])
async def api_growth_metadata():
    from backend.services.growth_engine import get_bucket_metadata
    return {"success": True, **get_bucket_metadata()}


@router.post("/api/content/generate-caption")
async def api_content_generate_caption(request: Request):
    from backend.services.rate_limit import check_ip_user_rate_limit

    assert_same_origin(request)
    ip_ok, retry_after = check_ip_user_rate_limit(
        request, "content_caption", max_requests=25, window_seconds=60
    )
    if not ip_ok:
        return JSONResponse(
            status_code=429,
            content={"ok": False, "detail": "Too many caption generation requests. Please wait a moment."},
            headers={**NO_STORE_HEADERS, "Retry-After": str(retry_after)},
        )
    req = await parse_model_after_auth(request, ContentCaptionRequest)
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
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve), headers=NO_STORE_HEADERS)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Caption generation failed: {redact_sensitive_text(e)}", headers=NO_STORE_HEADERS)


@router.post("/api/content/generate-intro-story")
async def api_content_generate_intro_story(
    request: Request,
    creator: Dict[str, Any] = Depends(_dep_require_studio_auth),
):
    """
    Generates a poem-grounded ~30-second backstory (58-72 body words + script-matched
    "Yeh Kalam Suniye" closer) + matching 2-4 word Cover Headline via Tier 1 Gemini
    (if GEMINI_API_KEY present) or Tier 2 keyless cross-script poetic motif engine.
    """
    from fastapi.responses import JSONResponse
    from backend.services.auth_guard import NO_STORE_HEADERS
    from backend.services.poetry_studio import generate_poem_intro_story

    req = await parse_model_after_auth(request, IntroStoryGenerateRequest)
    if not _is_production_auth_enforced() and not creator:
        await asyncio.to_thread(
            _resolve_creator_session,
            request,
            require_auth_if_oauth_configured=False,
        )

    poem_text = (req.poem_text or req.script or "").strip()
    if len(poem_text) < 6:
        raise HTTPException(
            status_code=400,
            detail="Please enter at least 6 characters of poetry before generating an intro story.",
            headers=NO_STORE_HEADERS,
        )

    try:
        res = await asyncio.to_thread(
            generate_poem_intro_story,
            poem_text=poem_text,
            script_mode=req.script_mode,
            mood=req.mood or "neutral",
            angle=req.angle or "scene",
        )
        return JSONResponse(res, headers=NO_STORE_HEADERS)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve), headers=NO_STORE_HEADERS)


@router.get("/api/facebook/status")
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


@router.post("/api/facebook/publish")
async def api_facebook_publish(request: Request):
    """Owner-only Facebook Page publish (`PHOTO` 1:1 card or `REELS` 9:16 MP4) with `NO_STORE_HEADERS`."""
    from fastapi.responses import JSONResponse
    from backend.services.auth_guard import NO_STORE_HEADERS, require_owner
    from backend.services.facebook_service import (
        FB_CONN_COOKIE,
        FacebookNotConnectedError,
        publish_to_facebook_page,
    )
    from backend.services.rate_limit import check_ip_user_rate_limit
    from backend.services.security_logger import redact_sensitive_text

    assert_same_origin(request)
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

    req = await parse_model_after_auth(request, FacebookPublishRequest)

    media_url = (req.mediaUrl or req.media_url or "").strip()
    cover_url = (req.coverUrl or req.cover_url or "").strip()
    if cover_url:
        from backend.services.r2_storage import validate_user_owned_r2_url
        ok_fc, st_fc, reason_fc = validate_user_owned_r2_url(cover_url, user_id=owner["profile_id"], allow_local_offline=False)
        if not ok_fc:
            raise HTTPException(status_code=st_fc, detail=reason_fc, headers=NO_STORE_HEADERS)
    challenge_meta = (
        {"follower_handle": (req.follower_handle or "").strip(), "challenge_word": (req.challenge_word or "").strip()}
        if ((req.follower_handle or "").strip() or (req.challenge_word or "").strip())
        else {}
    )
    try:
        from backend.reel_exporter import resolve_platform_aspect_ratio
        fb_ratio_used = resolve_platform_aspect_ratio(
            "facebook_reels" if str(req.media_type or "").upper() == "REELS" else "facebook_feed",
            req.aspect_ratio,
        )
        res = await publish_to_facebook_page(
            profile_id=owner["profile_id"],
            media_type=req.media_type or "PHOTO",
            media_url=media_url,
            cover_url=cover_url,
            caption=req.caption or "",
            title=req.title or "",
            script_text=req.script_text or "",
            cookie_val=request.cookies.get(FB_CONN_COOKIE) or "",
            bucket=req.bucket or "",
            challenge_meta=challenge_meta,
        )
        if isinstance(res, dict):
            res["ratio_used"] = fb_ratio_used
        return JSONResponse(res, headers=NO_STORE_HEADERS)
    except FacebookNotConnectedError as fce:
        return JSONResponse(
            status_code=409,
            content={
                "ok": False,
                "success": False,
                "code": "FACEBOOK_NOT_CONNECTED",
                "detail": redact_sensitive_text(fce),
            },
            headers=NO_STORE_HEADERS,
        )
    except PermissionError as pe:
        raise HTTPException(status_code=403, detail=redact_sensitive_text(pe), headers=NO_STORE_HEADERS)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve), headers=NO_STORE_HEADERS)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Facebook Page publish failed: {redact_sensitive_text(exc)}", headers=NO_STORE_HEADERS)


# ==============================================================================
# Self-Learning Viral Reels & Multi-Platform SEO Engine (2026 Algorithm)
# ==============================================================================

@router.post("/api/seo/generate")
async def api_seo_generate(
    request: Request,
    creator: Dict[str, Any] = Depends(_dep_require_studio_auth),
):
    """
    Generates a 2026-algorithm-aligned, self-adapted SEO package for Instagram Reels,
    YouTube Shorts, WhatsApp Channel, and Facebook Page using live search trends
    and the creator's learned engagement profile.
    """
    from backend.services.seo_trend_engine import generate_viral_seo_pack

    req = await parse_model_after_auth(request, SeoGenerateRequest)
    uid = (creator or {}).get("profile_id")
    try:
        pack = await asyncio.to_thread(
            generate_viral_seo_pack,
            script_text=req.script or "",
            emotion=req.emotion or "neutral",
            user_id=uid,
            top_handles=req.top_handles,
            include_live_trends=True if req.include_live_trends is None else bool(req.include_live_trends),
            hook_override=req.hook_override or None,
            poet_name=req.poet_name,
            websites=req.websites,
        )
        return JSONResponse(pack, headers=NO_STORE_HEADERS)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"SEO generation failed: {redact_sensitive_text(exc)}", headers=NO_STORE_HEADERS)


@router.get("/api/seo/learning-profile")
async def api_seo_learning_profile(request: Request):
    """Returns caller's adaptive SEO learning weights, live trends, and saved top-3 handles."""
    from backend.services.seo_trend_engine import get_learning_summary

    sess = await asyncio.to_thread(
        resolve_studio_creator_session,
        request,
        allow_yt_session=True,
        allow_google_session=True,
        allow_local_fallback=False,
    )
    uid = sess.get("profile_id") if sess else None
    summary = await asyncio.to_thread(get_learning_summary, uid)
    return JSONResponse(summary, headers=NO_STORE_HEADERS)


@router.post("/api/seo/sync-insights")
async def api_seo_sync_insights(
    request: Request,
    sess: Dict[str, Any] = Depends(_dep_require_strict_auth),
):
    """
    Pulls real performance metrics from connected Instagram & YouTube accounts +
    live Google/YouTube search trends and adapts hook, CTA, hashtag, IST posting-time,
    and top-3 tagged handle weights automatically.
    """
    req = await parse_model_after_auth(request, SeoSyncInsightsRequest)
    from backend.services.seo_trend_engine import sync_platform_insights_and_learn
    from backend.services.supabase_service import get_creator_profile
    from backend.services.youtube_service import (
        YT_TOKEN_COOKIE_NAME,
        ensure_fresh_youtube_token,
        resolve_youtube_connection,
    )

    uid = sess["profile_id"]
    ig_token = None
    ig_user_id = None
    yt_token = None

    # Fetch caller's encrypted IG token (server-side only, never returned)
    if not str(uid).startswith("yt_"):
        prof = await asyncio.to_thread(get_creator_profile, uid, include_secrets=True)
        if prof and prof.get("access_token") and prof.get("ig_user_id"):
            ig_token = str(prof["access_token"])
            ig_user_id = str(prof["ig_user_id"])

    # Fetch caller's YouTube access token (auto-refreshes if near expiry)
    yt_pid = None if str(uid).startswith("yt_") else uid
    yt_conn = await asyncio.to_thread(
        resolve_youtube_connection,
        cookie_value=request.cookies.get(YT_TOKEN_COOKIE_NAME) or "",
        profile_id=yt_pid,
    )
    if yt_conn and (yt_conn.get("access_token") or yt_conn.get("refresh_token")):
        try:
            refreshed = await asyncio.to_thread(ensure_fresh_youtube_token, yt_conn, profile_id=yt_pid)
            yt_token = str(refreshed.get("access_token") or "")
        except Exception:
            yt_token = str(yt_conn.get("access_token") or "")

    try:
        res = await asyncio.to_thread(
            sync_platform_insights_and_learn,
            user_id=uid,
            ig_access_token=ig_token,
            ig_user_id=ig_user_id,
            yt_access_token=yt_token,
            saved_handles=req.saved_handles,
        )
        return JSONResponse(res, headers=NO_STORE_HEADERS)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Insights sync failed: {redact_sensitive_text(exc)}", headers=NO_STORE_HEADERS)



