"""
Mehfil Voice Studio - Website Webhook Feed & WhatsApp Share Publisher
=====================================================================
Publishes owner-approved Shayari text, captions, cover image URLs, and 9:16
1080x1920 MP4 Reel URLs directly onto your website's own webhook feed endpoint
(`https://mehfilvoicestudio.com/api/webhook/content`), ready for Make.com or any
automation tool to fetch/poll without storing external Make.com URLs or Whapi
tokens in the backend.

Security & Guardrails:
1. Protects `/api/webhook/content` with constant-time `WEBSITE_WEBHOOK_SECRET`
   verification (or verified owner session) and `NO_STORE_HEADERS`.
2. Never exposes `WEBSITE_WEBHOOK_SECRET`, OAuth tokens, emails, or internal
   profile IDs in responses or logs.
3. Enforces caller-owned R2 HTTPS URL validation (`validate_user_owned_r2_url`)
   and `< 16 MB` MP4 size checks when staging Reels for the webhook feed.
"""

from __future__ import annotations

import hmac
import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import requests

from backend.services.auth_guard import is_production_auth_enforced, parse_owner_instagram_ids
from backend.services.r2_storage import validate_user_owned_r2_url
from backend.services.security_logger import redact_sensitive_text
from backend.services.supabase_service import (
    _resolve_owner_profile_ids,
    is_supabase_configured,
    list_webhook_feed_posts,
    save_post_record,
)

WEBSITE_WEBHOOK_PATH = "/api/webhook/content"
MAX_WHATSAPP_CHANNEL_VIDEO_BYTES = 16 * 1024 * 1024  # 16 MB WhatsApp Channel video limit
_log = logging.getLogger("mehfil.whatsapp_service")


class WhatsAppConfigError(RuntimeError):
    """Raised when website webhook configuration requirements are unmet."""


class WhatsAppRateLimitError(RuntimeError):
    """Raised when rate limits apply."""

    def __init__(self, message: str, retry_after: Optional[int] = None):
        super().__init__(message)
        self.retry_after = retry_after


class WhatsAppGatewayError(RuntimeError):
    """Raised when staging media for the webhook feed fails."""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _website_webhook_secret() -> str:
    return _env("WEBSITE_WEBHOOK_SECRET") or _env("WHATSAPP_WEBHOOK_SECRET")


def is_website_webhook_secret_configured() -> bool:
    return bool(_website_webhook_secret())


def verify_website_webhook_secret(candidate: str) -> bool:
    expected = _website_webhook_secret()
    given = (candidate or "").strip()
    if not expected or not given:
        return False
    return hmac.compare_digest(expected.encode("utf-8"), given.encode("utf-8"))


def is_whatsapp_configured() -> bool:
    """Website webhook feed is built into Mehfil Voice Studio."""
    return True


def get_whatsapp_public_config() -> Dict[str, Any]:
    """Minimal safe flag for owner UI without leaking webhook secrets."""
    return {
        "configured": True,
        "provider": "website_webhook",
        "webhookPath": WEBSITE_WEBHOOK_PATH,
        "secretConfigured": is_website_webhook_secret_configured(),
    }


def check_whatsapp_status() -> Dict[str, Any]:
    """Returns ready state for saving posts onto `/api/webhook/content`."""
    return {
        "configured": True,
        "authorized": True,
        "connected": True,
        "provider": "website_webhook",
        "channelState": "WEBHOOK_READY",
        "webhookPath": WEBSITE_WEBHOOK_PATH,
        "secretConfigured": is_website_webhook_secret_configured(),
    }


def _validate_video_r2_asset(video_url: str, profile_id: Optional[str]) -> str:
    clean_video_url = (video_url or "").strip()
    if not clean_video_url:
        raise ValueError("videoUrl is required for WhatsApp video publishing.")

    ok, status_code, reason = validate_user_owned_r2_url(
        clean_video_url,
        user_id=profile_id,
        allow_local_offline=False,
    )
    if not ok:
        if status_code == 403:
            raise PermissionError(reason)
        raise ValueError(reason)

    try:
        head_resp = requests.head(clean_video_url, timeout=12, allow_redirects=False)
    except requests.RequestException as exc:
        raise WhatsAppGatewayError(
            f"Could not verify staged R2 MP4 before saving to Website Webhook: {redact_sensitive_text(str(exc))}",
            status_code=502,
        ) from exc

    if head_resp.status_code >= 400:
        raise ValueError(
            f"Staged R2 video URL could not be accessed (HTTP {head_resp.status_code}). Please render/stage the Reel again."
        )

    raw_cl = (head_resp.headers or {}).get("Content-Length") or (head_resp.headers or {}).get("content-length")
    if raw_cl is not None and str(raw_cl).strip():
        try:
            content_len = int(str(raw_cl).strip())
        except ValueError:
            content_len = 0
        if content_len >= MAX_WHATSAPP_CHANNEL_VIDEO_BYTES:
            size_mb = content_len / (1024 * 1024)
            raise ValueError(
                f"Video size ({size_mb:.1f} MB) exceeds WhatsApp Channel's 16 MB limit."
            )

    return clean_video_url


def publish_whatsapp_channel_video(
    *,
    video_url: str,
    caption: str = "",
    profile_id: Optional[str] = None,
    script_text: str = "",
    title: str = "",
    _skip_post_record: bool = False,
) -> Dict[str, Any]:
    """Saves a verified R2 9:16 MP4 Reel onto the `/api/webhook/content` feed."""
    return publish_whatsapp_channel_growth(
        broadcast_format="video_only",
        video_url=video_url,
        caption=caption,
        profile_id=profile_id,
        script_text=script_text,
        title=title,
        _skip_post_record=_skip_post_record,
    )


def publish_whatsapp_channel_growth(
    *,
    broadcast_format: str = "status_image_text",
    video_url: str = "",
    image_url: str = "",
    caption: str = "",
    status_text: str = "",
    profile_id: Optional[str] = None,
    script_text: str = "",
    title: str = "",
    bucket: str = "",
    challenge_meta: Optional[Dict[str, Any]] = None,
    _skip_post_record: bool = False,
) -> Dict[str, Any]:
    """
    Validates owner R2 media & publishes the item into the website's
    `/api/webhook/content` feed so Make.com can pull/use it directly.
    """
    fmt = (broadcast_format or "video_only").strip().lower()
    format_aliases = {
        "status_image_and_text": "status_image_text",
        "video_and_text": "video_text",
    }
    fmt = format_aliases.get(fmt, fmt)
    if fmt not in ("status_image_text", "video_text", "image_only", "video_only"):
        raise ValueError(f"Unsupported WhatsApp broadcast_format '{fmt}'.")

    clean_video_url = ""
    clean_img_url = ""
    primary_media_url = ""
    media_type = "video"

    if fmt in ("status_image_text", "image_only"):
        clean_img_url = (image_url or "").strip()
        if not clean_img_url:
            raise ValueError("imageUrl is required for HD Status Image broadcast.")
        ok, sc, reason = validate_user_owned_r2_url(clean_img_url, user_id=profile_id, allow_local_offline=False)
        if not ok:
            if sc == 403:
                raise PermissionError(reason)
            raise ValueError(reason)
        primary_media_url = clean_img_url
        media_type = "image"
        if (video_url or "").strip():
            ok_v, _, _ = validate_user_owned_r2_url(video_url.strip(), user_id=profile_id, allow_local_offline=False)
            if ok_v:
                clean_video_url = video_url.strip()
    else:
        clean_video_url = _validate_video_r2_asset(video_url, profile_id)
        primary_media_url = clean_video_url
        media_type = "video"
        if (image_url or "").strip():
            ok_i, _, _ = validate_user_owned_r2_url(image_url.strip(), user_id=profile_id, allow_local_offline=False)
            if ok_i:
                clean_img_url = image_url.strip()

    clean_caption = (caption or "").strip()[:4096]
    copy_body = (status_text or script_text or clean_caption or "").strip()
    if fmt in ("status_image_text", "video_text") and copy_body and "Mehfil Voice Studio" not in copy_body:
        copy_body = f"{copy_body}\n\n— Mehfil Voice Studio"

    wa_share_url = f"https://wa.me/?text={quote(copy_body[:2048])}" if copy_body else ""
    entry_id = f"wa-webhook:{uuid.uuid4().hex[:12]}"

    merged_meta = dict(challenge_meta or {})
    merged_meta["webhook_payload"] = {
        "broadcast_format": fmt,
        "video_url": clean_video_url,
        "image_url": clean_img_url,
        "media_type": media_type,
        "status_text": copy_body[:4096],
        "whatsapp_share_url": wa_share_url,
    }

    saved_id = entry_id
    if profile_id and not _skip_post_record:
        save_user_id = profile_id
        if str(profile_id).startswith("google:"):
            merged_meta["owner_google_webhook"] = True
        try:
            uuid.UUID(str(save_user_id))
            is_uuid_id = True
        except Exception:
            is_uuid_id = False
        if not is_uuid_id and is_supabase_configured():
            owner_ids = _resolve_owner_profile_ids(parse_owner_instagram_ids())
            if owner_ids:
                save_user_id = owner_ids[0]
        saved = save_post_record(
            user_id=save_user_id,
            title=(title or "Mehfil Shayari Broadcast")[:80],
            script_text=script_text or copy_body or clean_caption,
            caption=clean_caption or copy_body,
            hashtags="",
            media_type="CARD" if media_type == "image" else "REELS",
            media_url=primary_media_url,
            status="published",
            ig_media_id=entry_id,
            permalink=None,
            bucket=bucket,
            challenge_meta=merged_meta,
        )
        saved_id = str(saved.get("id") or entry_id)

    return {
        "ok": True,
        "success": True,
        "provider": "website_webhook",
        "broadcastTarget": "Website Webhook",
        "broadcastFormat": fmt,
        "webhookPath": WEBSITE_WEBHOOK_PATH,
        "messageId": saved_id,
        "shareUrl": wa_share_url,
    }


def _normalize_webhook_item(row: Dict[str, Any]) -> Dict[str, Any]:
    meta = row.get("challenge_meta") if isinstance(row.get("challenge_meta"), dict) else {}
    wp = meta.get("webhook_payload") if isinstance(meta.get("webhook_payload"), dict) else {}

    media_url = str(row.get("media_url") or "").strip()
    raw_type = str(row.get("media_type") or "").strip().upper()
    resolved_type = str(wp.get("media_type") or ("image" if raw_type in ("CARD", "IMAGE", "PHOTO") else "video")).lower()

    video_url = str(wp.get("video_url") or (media_url if resolved_type == "video" else "")).strip()
    image_url = str(wp.get("image_url") or (media_url if resolved_type == "image" else "")).strip()
    script_text = str(row.get("script_text") or "").strip()
    caption = str(row.get("caption") or "").strip()
    status_text = str(wp.get("status_text") or script_text or caption).strip()
    if status_text and "Mehfil Voice Studio" not in status_text:
        status_text = f"{status_text}\n\n— Mehfil Voice Studio"
    wa_share_url = str(wp.get("whatsapp_share_url") or (f"https://wa.me/?text={quote(status_text[:2048])}" if status_text else "")).strip()

    return {
        "id": str(row.get("id") or ""),
        "event": "mehfil.whatsapp.publish",
        "title": str(row.get("title") or "Mehfil Shayari"),
        "broadcast_format": str(wp.get("broadcast_format") or ("status_image_text" if resolved_type == "image" else "video_text")),
        "script_text": script_text,
        "caption": caption,
        "hashtags": str(row.get("hashtags") or ""),
        "status_text": status_text,
        "whatsapp_share_url": wa_share_url,
        "media_type": resolved_type,
        "media_url": media_url or video_url or image_url,
        "video_url": video_url,
        "image_url": image_url,
        "bucket": str(row.get("bucket") or ""),
        "follower_handle": str(meta.get("follower_handle") or ""),
        "challenge_word": str(meta.get("challenge_word") or ""),
        "permalink": str(row.get("permalink") or ""),
        "published_at": str(row.get("published_at") or row.get("created_at") or ""),
        "created_at": str(row.get("created_at") or ""),
    }


def build_website_webhook_response(*, limit: int = 10, since: str = "") -> Dict[str, Any]:
    """Builds the clean JSON feed payload served at `/api/webhook/content`."""
    allowed_ig = parse_owner_instagram_ids()
    allow_all_local = not is_production_auth_enforced() and not allowed_ig
    rows = list_webhook_feed_posts(
        allowed_ig=allowed_ig,
        limit=limit,
        since=since,
        allow_all_local=allow_all_local,
    )
    items: List[Dict[str, Any]] = [_normalize_webhook_item(r) for r in rows]
    return {
        "ok": True,
        "source": "Mehfil Voice Studio",
        "webhook": WEBSITE_WEBHOOK_PATH,
        "count": len(items),
        "latest": items[0] if items else None,
        "items": items,
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
