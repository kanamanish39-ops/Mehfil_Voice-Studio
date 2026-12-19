"""
Mehfil Voice Studio - Direct WhatsApp Channel Auto-Publishing Service (Whapi.Cloud)
===================================================================================
Publishes 9:16 1080x1920 poetry MP4 Reels directly from Cloudflare R2 to a
configured WhatsApp Channel (`@newsletter`) via Whapi.Cloud REST API.

Security & Guardrails:
1. Never exposes `WHATSAPP_GATEWAY_TOKEN` to client bundles, responses, or logs.
2. Enforces SSRF protection via `is_allowed_staged_media_url(video_url)` (trusted R2 HTTPS only).
3. Validates MP4 `Content-Length < 16 MB` (16 * 1024 * 1024 bytes) via HEAD before posting.
4. Restricts optional `channelJid` override strictly to valid `@newsletter` JIDs.
5. Retries transient HTTP 429 cleanly once with bounded delay, or surfaces structured 429 errors.
"""

from __future__ import annotations

import logging
import os
import re
import time
from typing import Any, Dict, Optional

import requests

from backend.services.r2_storage import validate_user_owned_r2_url
from backend.services.security_logger import redact_sensitive_text
from backend.services.supabase_service import save_post_record

DEFAULT_WHATSAPP_GATEWAY_URL = "https://gate.whapi.cloud"
_log = logging.getLogger("mehfil.whatsapp_service")
MAX_WHATSAPP_CHANNEL_VIDEO_BYTES = 16 * 1024 * 1024  # 16 MB WhatsApp Channel video limit
_NEWSLETTER_JID_RE = re.compile(r"^[A-Za-z0-9._-]{4,64}@newsletter$")


class WhatsAppConfigError(RuntimeError):
    """Raised when required WhatsApp gateway environment variables are missing."""


class WhatsAppRateLimitError(RuntimeError):
    """Raised when the upstream WhatsApp gateway responds with HTTP 429."""

    def __init__(self, message: str, retry_after: Optional[int] = None):
        super().__init__(message)
        self.retry_after = retry_after


class WhatsAppGatewayError(RuntimeError):
    """Raised when the upstream WhatsApp gateway rejects or fails a broadcast."""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _whatsapp_base_url() -> str:
    raw = _env("WHATSAPP_GATEWAY_URL", DEFAULT_WHATSAPP_GATEWAY_URL).rstrip("/")
    if not raw.lower().startswith(("https://", "http://")):
        return DEFAULT_WHATSAPP_GATEWAY_URL
    return raw


def _whatsapp_token() -> str:
    return _env("WHATSAPP_GATEWAY_TOKEN")


def _default_channel_jid() -> str:
    return _env("WHATSAPP_CHANNEL_JID")


def is_whatsapp_configured() -> bool:
    return bool(_whatsapp_token() and _default_channel_jid())


def get_whatsapp_public_config() -> Dict[str, Any]:
    """Returns minimal WhatsApp broadcast flag for owner UI without exposing JID/instanceId/token."""
    return {
        "configured": is_whatsapp_configured(),
    }


def resolve_target_channel_jid() -> str:
    """Strictly resolves WhatsApp broadcast channel ONLY from server env WHATSAPP_CHANNEL_JID."""
    return _default_channel_jid()


def _redact_secret(text: str, secret: str) -> str:
    cleaned = text.replace(secret, "[REDACTED]") if (secret and secret in text) else text
    return redact_sensitive_text(cleaned)


def check_whatsapp_status() -> Dict[str, Any]:
    """
    Checks configuration completeness and queries `GET {base_url}/health`
    without leaking `WHATSAPP_GATEWAY_TOKEN`, `WHATSAPP_INSTANCE_ID`, or `WHATSAPP_CHANNEL_JID`.
    """
    token = _whatsapp_token()
    channel_jid = _default_channel_jid()
    configured = bool(token and channel_jid)

    if not configured:
        missing = []
        if not token:
            missing.append("WHATSAPP_GATEWAY_TOKEN")
        if not channel_jid:
            missing.append("WHATSAPP_CHANNEL_JID")
        return {
            "configured": False,
            "authorized": True,
            "connected": False,
            "missing_keys": missing,
        }

    base_url = _whatsapp_base_url()
    connected = False
    try:
        resp = requests.get(
            f"{base_url}/health",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
            },
            timeout=10,
        )
        if 200 <= resp.status_code < 300:
            try:
                data = resp.json() if resp.content else {}
            except ValueError:
                data = {}
            if isinstance(data, dict):
                st = data.get("status")
                if isinstance(st, dict):
                    st_text = str(st.get("text") or "").strip().upper()
                    st_code = st.get("code")
                    if st_text:
                        connected = st_text not in (
                            "INIT", "QR", "LOGOUT", "STOP", "ERROR", "DISCONNECTED", "SYNC_ERROR"
                        )
                    elif st_code is not None:
                        connected = str(st_code) in ("4", "AUTH", "READY")
                    else:
                        connected = True
                elif isinstance(st, str):
                    connected = st.strip().upper() not in (
                        "INIT", "QR", "LOGOUT", "STOP", "ERROR", "DISCONNECTED"
                    )
                elif "connected" in data:
                    connected = bool(data.get("connected"))
                else:
                    connected = True
            else:
                connected = True
    except requests.RequestException:
        connected = False

    return {
        "configured": True,
        "authorized": True,
        "connected": connected,
    }


def _extract_message_id(resp_data: Any) -> str:
    if not isinstance(resp_data, dict):
        return ""
    sent_msg = resp_data.get("sent_message")
    msg_obj = resp_data.get("message")
    if isinstance(sent_msg, dict) and sent_msg.get("id"):
        return str(sent_msg["id"]).strip()
    if isinstance(msg_obj, dict) and msg_obj.get("id"):
        return str(msg_obj["id"]).strip()
    if resp_data.get("id"):
        return str(resp_data["id"]).strip()
    return ""


def _parse_retry_after(resp: requests.Response, default_sec: float = 1.0) -> float:
    raw = (resp.headers or {}).get("Retry-After") or (resp.headers or {}).get("retry-after") or ""
    try:
        val = float(str(raw).strip())
        if 0.1 <= val <= 2.0:
            return val
        if val > 2.0:
            return 2.0
    except (TypeError, ValueError):
        pass
    return default_sec


def publish_whatsapp_channel_video(
    *,
    video_url: str,
    caption: str = "",
    profile_id: Optional[str] = None,
    script_text: str = "",
    title: str = "",
    _skip_post_record: bool = False,
) -> Dict[str, Any]:
    """
    Validates a caller-owned Cloudflare R2 9:16 MP4 (`< 16 MB`) and broadcasts it
    strictly to server-configured WHATSAPP_CHANNEL_JID (`@newsletter`) via Whapi.Cloud.
    NEVER exposes WHATSAPP_GATEWAY_TOKEN, WHATSAPP_INSTANCE_ID, or WHATSAPP_CHANNEL_JID.
    """
    token = _whatsapp_token()
    target_jid = resolve_target_channel_jid()
    if not token or not target_jid:
        raise WhatsAppConfigError(
            "WhatsApp Channel publishing is not configured on this server."
        )

    if not _NEWSLETTER_JID_RE.fullmatch(target_jid):
        raise WhatsAppConfigError("Server WhatsApp channel configuration is invalid.")

    clean_video_url = (video_url or "").strip()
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
            f"Could not verify staged R2 MP4 before WhatsApp broadcast: {_redact_secret(str(exc), token)}",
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

    clean_caption = (caption or "").strip()[:4096]
    base_url = _whatsapp_base_url()
    endpoint = f"{base_url}/messages/video"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    body = {
        "to": target_jid,
        "media": clean_video_url,
        "mime_type": "video/mp4",
        "width": 1080,
        "height": 1920,
        "caption": clean_caption,
    }

    resp: Optional[requests.Response] = None
    for attempt in range(2):
        try:
            resp = requests.post(endpoint, headers=headers, json=body, timeout=30)
        except requests.RequestException as exc:
            if attempt == 0:
                time.sleep(0.5)
                continue
            raise WhatsAppGatewayError(
                f"WhatsApp gateway request failed: {_redact_secret(str(exc), token)}",
                status_code=502,
            ) from exc

        if resp.status_code == 429 and attempt == 0:
            time.sleep(_parse_retry_after(resp, default_sec=1.0))
            continue
        break

    assert resp is not None
    if resp.status_code == 429:
        retry_hdr = (resp.headers or {}).get("Retry-After") or (resp.headers or {}).get("retry-after")
        retry_sec: Optional[int] = None
        try:
            retry_sec = int(float(str(retry_hdr).strip())) if retry_hdr else None
        except (TypeError, ValueError):
            retry_sec = None
        raise WhatsAppRateLimitError(
            "WhatsApp gateway rate-limited (HTTP 429). Please retry in a few seconds.",
            retry_after=retry_sec,
        )

    if resp.status_code >= 400:
        err_msg = ""
        try:
            err_json = resp.json() if resp.content else {}
            if isinstance(err_json, dict):
                err_obj = err_json.get("error")
                if isinstance(err_obj, dict) and err_obj.get("message"):
                    err_msg = str(err_obj["message"])
                elif err_json.get("message"):
                    err_msg = str(err_json["message"])
        except ValueError:
            err_msg = ""
        if not err_msg:
            err_msg = (resp.text or "").strip()[:200] or f"Gateway returned HTTP {resp.status_code}."
        raise WhatsAppGatewayError(
            f"WhatsApp gateway error (HTTP {resp.status_code}): {_redact_secret(err_msg, token)}",
            status_code=502,
        )

    try:
        resp_data = resp.json() if resp.content else {}
    except ValueError:
        resp_data = {}

    message_id = _extract_message_id(resp_data)

    if profile_id and not _skip_post_record:
        try:
            save_post_record(
                user_id=profile_id,
                title=(title or "Mehfil WhatsApp Broadcast")[:80],
                script_text=script_text or clean_caption,
                caption=clean_caption,
                hashtags="",
                media_type="REELS",
                media_url=clean_video_url,
                status="published",
                ig_media_id=f"wa:{message_id or 'broadcast'}",
                permalink=None,
            )
        except Exception as exc:
            _log.warning("WhatsApp video post history save skipped: %s", redact_sensitive_text(str(exc)))

    return {
        "ok": True,
        "success": True,
        "broadcastTarget": "WhatsApp Channel",
        "messageId": message_id,
    }


def _whapi_post_with_retry(
    *,
    endpoint: str,
    headers: Dict[str, str],
    body: Dict[str, Any],
    token: str,
    max_attempts: int = 3,
) -> Dict[str, Any]:
    resp: Optional[requests.Response] = None
    for attempt in range(max_attempts):
        try:
            resp = requests.post(endpoint, headers=headers, json=body, timeout=30)
        except requests.RequestException as exc:
            if attempt < max_attempts - 1:
                time.sleep(0.5 * (2 ** attempt))
                continue
            raise WhatsAppGatewayError(
                f"WhatsApp gateway request failed: {_redact_secret(str(exc), token)}",
                status_code=502,
            ) from exc

        if resp.status_code == 429 and attempt < max_attempts - 1:
            default_wait = 1.0 * (2 ** attempt)
            time.sleep(_parse_retry_after(resp, default_sec=default_wait))
            continue
        break

    assert resp is not None
    if resp.status_code == 429:
        retry_hdr = (resp.headers or {}).get("Retry-After") or (resp.headers or {}).get("retry-after")
        retry_sec: Optional[int] = None
        try:
            retry_sec = int(float(str(retry_hdr).strip())) if retry_hdr else None
        except (TypeError, ValueError):
            retry_sec = None
        raise WhatsAppRateLimitError(
            "WhatsApp gateway rate-limited (HTTP 429). Please retry in a few seconds.",
            retry_after=retry_sec,
        )

    if resp.status_code >= 400:
        err_msg = ""
        try:
            err_json = resp.json() if resp.content else {}
            if isinstance(err_json, dict):
                err_obj = err_json.get("error")
                if isinstance(err_obj, dict) and err_obj.get("message"):
                    err_msg = str(err_obj["message"])
                elif err_json.get("message"):
                    err_msg = str(err_json["message"])
        except ValueError:
            err_msg = ""
        if not err_msg:
            err_msg = (resp.text or "").strip()[:200] or f"Gateway returned HTTP {resp.status_code}."
        raise WhatsAppGatewayError(
            f"WhatsApp gateway error (HTTP {resp.status_code}): {_redact_secret(err_msg, token)}",
            status_code=502,
        )

    try:
        return resp.json() if resp.content else {}
    except ValueError:
        return {}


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
    Broadcasts WhatsApp Channel content in the chosen Growth Engine format:
      - 'status_image_text': 1080x1920 JPEG via /messages/image + copy-paste poem via /messages/text
      - 'video_text': <16MB MP4 via /messages/video + copy-paste poem via /messages/text
      - 'image_only': 1080x1920 JPEG via /messages/image
      - 'video_only': <16MB MP4 via /messages/video
    All media URLs must belong strictly to caller-owned Cloudflare R2 prefix.
    """
    fmt = (broadcast_format or "video_only").strip().lower()
    format_aliases = {
        "status_image_and_text": "status_image_text",
        "video_and_text": "video_text",
    }
    fmt = format_aliases.get(fmt, fmt)
    if fmt == "video_only":
        return publish_whatsapp_channel_video(
            video_url=video_url,
            caption=caption,
            profile_id=profile_id,
            script_text=script_text,
            title=title,
        )

    token = _whatsapp_token()
    target_jid = resolve_target_channel_jid()
    if not token or not target_jid:
        raise WhatsAppConfigError("WhatsApp Channel publishing is not configured on this server.")
    if not _NEWSLETTER_JID_RE.fullmatch(target_jid):
        raise WhatsAppConfigError("Server WhatsApp channel configuration is invalid.")

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    base_url = _whatsapp_base_url()

    primary_msg_id = ""
    text_msg_id = ""
    used_media_url = ""

    if fmt in ("status_image_text", "image_only"):
        clean_img = (image_url or "").strip()
        if not clean_img:
            raise ValueError("imageUrl is required for HD Status Image broadcast.")
        ok, sc, reason = validate_user_owned_r2_url(clean_img, user_id=profile_id, allow_local_offline=False)
        if not ok:
            if sc == 403:
                raise PermissionError(reason)
            raise ValueError(reason)
        img_resp = _whapi_post_with_retry(
            endpoint=f"{base_url}/messages/image",
            headers=headers,
            body={
                "to": target_jid,
                "media": clean_img,
                "mime_type": "image/jpeg",
                "caption": (caption or "").strip()[:1024],
            },
            token=token,
        )
        primary_msg_id = _extract_message_id(img_resp)
        used_media_url = clean_img
    elif fmt == "video_text":
        vid_res = publish_whatsapp_channel_video(
            video_url=video_url,
            caption=caption,
            profile_id=profile_id,
            script_text=script_text,
            title=title,
            _skip_post_record=True,
        )
        primary_msg_id = str(vid_res.get("messageId") or "")
        used_media_url = (video_url or "").strip()
    else:
        raise ValueError(f"Unsupported WhatsApp broadcast_format '{fmt}'.")

    if fmt in ("status_image_text", "video_text"):
        copy_body = (status_text or script_text or caption or "").strip()
        if copy_body:
            if "Mehfil Voice Studio" not in copy_body:
                copy_body = f"{copy_body}\n\n— Mehfil Voice Studio"
            txt_resp = _whapi_post_with_retry(
                endpoint=f"{base_url}/messages/text",
                headers=headers,
                body={
                    "to": target_jid,
                    "body": copy_body[:4096],
                },
                token=token,
            )
            text_msg_id = _extract_message_id(txt_resp)

    if profile_id and not _skip_post_record:
        try:
            save_post_record(
                user_id=profile_id,
                title=(title or "Mehfil WhatsApp Broadcast")[:80],
                script_text=script_text or status_text or caption,
                caption=caption or status_text,
                hashtags="",
                media_type="CARD" if "image" in fmt else "REELS",
                media_url=used_media_url,
                status="published",
                ig_media_id=f"wa:{primary_msg_id or text_msg_id or 'broadcast'}",
                permalink=None,
                bucket=bucket,
                challenge_meta=challenge_meta,
            )
        except Exception as exc:
            _log.warning("WhatsApp broadcast post history save skipped: %s", redact_sensitive_text(str(exc)))

    return {
        "ok": True,
        "success": True,
        "broadcastTarget": "WhatsApp Channel",
        "broadcastFormat": fmt,
        "messageId": primary_msg_id,
        "textMessageId": text_msg_id,
    }
