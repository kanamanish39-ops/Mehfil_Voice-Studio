"""
Facebook Page Publishing & Status Service for Mehfil Voice Studio.
Works with linked Facebook Page metadata obtained from Meta Unified Login
and strictly enforces user-owned R2 URLs, AES-GCM encrypted tokens, and zero secret leaks.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any, Dict, Optional

import requests

from backend.services.crypto_service import decrypt_secret, seal_json_gcm, unseal_json_gcm
from backend.services.r2_storage import validate_user_owned_r2_url
from backend.services.security_logger import redact_sensitive_text
from backend.services.supabase_service import get_creator_profile, save_post_record

FB_CONN_COOKIE = "mehfil_fb_conn"
FB_GRAPH_BASE = "https://graph.facebook.com"
_log = logging.getLogger("mehfil.facebook_service")


class FacebookNotConnectedError(ValueError):
    """Raised when the Owner has no linked Facebook Page OAuth token."""


def _parse_json_safe(resp: Optional[requests.Response]) -> Dict[str, Any]:
    if resp is None or not getattr(resp, "content", None):
        return {}
    try:
        parsed = resp.json()
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _fb_graph_version() -> str:
    v = (os.environ.get("META_GRAPH_VERSION") or "v21.0").strip()
    if not v.startswith("v"):
        v = f"v{v}"
    return v


def seal_facebook_cookie(
    *,
    profile_id: str,
    page_id: str,
    page_name: str,
    page_access_token: str,
) -> str:
    if not page_id or not page_access_token:
        return ""
    payload = {
        "pid": profile_id,
        "page_id": page_id.strip(),
        "page_name": page_name.strip(),
        "page_token": page_access_token.strip(),
    }
    return seal_json_gcm(payload, purpose="fb_conn", ttl_seconds=30 * 86400)


def read_facebook_cookie(cookie_val: Optional[str], *, expected_profile_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    raw = (cookie_val or "").strip()
    if not raw:
        return None
    data = unseal_json_gcm(raw, expected_purpose="fb_conn", check_exp=True)
    if data is None and raw.startswith("enc:gcm:v1:"):
        try:
            data = json.loads(decrypt_secret(raw))
        except Exception:
            data = None
    if not isinstance(data, dict):
        return None
    if expected_profile_id and data.get("pid") and data.get("pid") != expected_profile_id:
        return None
    if not data.get("page_id") or not data.get("page_token"):
        return None
    return {
        "page_id": str(data["page_id"]),
        "page_name": str(data.get("page_name") or "Facebook Page"),
        "page_token": str(data["page_token"]),
    }


def resolve_facebook_page_connection(
    *,
    profile_id: str,
    cookie_val: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Resolves Facebook Page status (`{connected, pageId, pageName}`) cleanly without
    exposing page tokens. Reads stored creator profile first, falling back to sealed cookie
    or live Graph `/me/accounts` query if user signed in via Meta Unified Login.
    """
    prof = get_creator_profile(profile_id, include_secrets=True) if profile_id else None
    if prof and prof.get("fb_page_id") and prof.get("fb_page_access_token"):
        return {
            "connected": True,
            "pageId": str(prof["fb_page_id"]),
            "pageName": str(prof.get("fb_page_name") or "Facebook Page"),
            "_page_token": str(prof["fb_page_access_token"]),
        }

    ck = read_facebook_cookie(cookie_val, expected_profile_id=profile_id)
    if ck:
        return {
            "connected": True,
            "pageId": ck["page_id"],
            "pageName": ck["page_name"],
            "_page_token": ck["page_token"],
        }

    return {
        "connected": False,
        "pageId": "",
        "pageName": "",
        "_page_token": "",
    }


def sanitize_facebook_status(conn: Dict[str, Any]) -> Dict[str, Any]:
    page_id = str(conn.get("pageId") or "")
    page_name = str(conn.get("pageName") or "")
    return {
        "configured": bool(os.environ.get("META_UNIFIED_CONFIG_ID") or conn.get("connected")),
        "connected": bool(conn.get("connected")),
        "pageId": page_id,
        "pageName": page_name,
        "page_id": page_id,
        "page_name": page_name,
    }


async def publish_to_facebook_page(
    *,
    profile_id: str,
    media_type: str,
    media_url: str,
    cover_url: str = "",
    caption: str = "",
    title: str = "",
    script_text: str = "",
    cookie_val: Optional[str] = None,
    bucket: str = "",
    challenge_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Publishes a 1:1 Quote Card (`/{page-id}/photos`) or 9:16 Reel (`/{page-id}/video_reels`)
    to the connected Facebook Page. Strictly validates caller-owned R2 URLs.
    """
    conn = await asyncio.to_thread(
        resolve_facebook_page_connection,
        profile_id=profile_id,
        cookie_val=cookie_val,
    )
    if not conn.get("connected") or not conn.get("_page_token") or not conn.get("pageId"):
        raise FacebookNotConnectedError(
            "No linked Facebook Page with publish permission was found. "
            "Reconnect via Meta Login granting `pages_manage_posts`, or use Facebook Group Kit."
        )

    clean_media_url = (media_url or "").strip()
    ok, status_code, reason = validate_user_owned_r2_url(
        clean_media_url,
        user_id=profile_id,
        allow_local_offline=False,
    )
    if not ok:
        if status_code == 403:
            raise PermissionError(reason)
        raise ValueError(reason)

    page_id = conn["pageId"]
    page_name = conn["pageName"]
    page_token = conn["_page_token"]
    ver = _fb_graph_version()
    clean_caption = (caption or "").strip()[:2200]
    mode_upper = str(media_type or "PHOTO").strip().upper()

    if mode_upper in ("REEL", "REELS", "VIDEO"):
        # 2-step Page Reels flow via Graph API: start -> file_url finish
        init_resp = await asyncio.to_thread(
            requests.post,
            f"{FB_GRAPH_BASE}/{ver}/{page_id}/video_reels",
            data={"upload_phase": "start", "access_token": page_token},
            timeout=20,
        )
        init_data = _parse_json_safe(init_resp)
        video_id = str(init_data.get("video_id") or "").strip()
        upload_url = str(init_data.get("upload_url") or f"https://rupload.facebook.com/video-upload/{ver}/{video_id}").strip()
        if init_resp.status_code >= 400 or not video_id:
            err = ((init_data.get("error") or {}).get("message")) or "Facebook Page Reel upload init failed."
            raise RuntimeError(redact_sensitive_text(err))

        up_resp = await asyncio.to_thread(
            requests.post,
            upload_url,
            headers={
                "Authorization": f"OAuth {page_token}",
                "file_url": clean_media_url,
            },
            timeout=45,
        )
        if up_resp.status_code >= 400:
            up_data = _parse_json_safe(up_resp)
            err = ((up_data.get("error") or {}).get("message")) or "Facebook Reel media ingest failed."
            raise RuntimeError(redact_sensitive_text(err))

        fin_resp = await asyncio.to_thread(
            requests.post,
            f"{FB_GRAPH_BASE}/{ver}/{page_id}/video_reels",
            data={
                "upload_phase": "finish",
                "video_id": video_id,
                "video_state": "PUBLISHED",
                "description": clean_caption,
                "access_token": page_token,
            },
            timeout=30,
        )
        fin_data = _parse_json_safe(fin_resp)
        if fin_resp.status_code >= 400 or not fin_data.get("success", True) and not fin_data.get("post_id"):
            err = ((fin_data.get("error") or {}).get("message")) or "Facebook Reel finish publish failed."
            raise RuntimeError(redact_sensitive_text(err))
        fb_post_id = str(fin_data.get("post_id") or video_id)
        permalink = f"https://www.facebook.com/reel/{video_id}"
        post_kind = "REELS"

        clean_cover = (cover_url or "").strip()
        if clean_cover:
            ok_cov, _, _ = validate_user_owned_r2_url(clean_cover, user_id=profile_id, allow_local_offline=False)
            if ok_cov:
                try:
                    thumb_resp = await asyncio.to_thread(
                        requests.post,
                        f"{FB_GRAPH_BASE}/{ver}/{video_id}/thumbnails",
                        data={"source": clean_cover, "is_preferred": "true", "access_token": page_token},
                        timeout=15,
                    )
                    if thumb_resp.status_code >= 400:
                        _log.warning("Facebook thumbnail attach warning: %s", redact_sensitive_text(thumb_resp.text[:180]))
                except Exception as thumb_exc:
                    _log.warning("Facebook thumbnail attach skipped: %s", redact_sensitive_text(str(thumb_exc)))
    else:
        photo_resp = await asyncio.to_thread(
            requests.post,
            f"{FB_GRAPH_BASE}/{ver}/{page_id}/photos",
            data={
                "url": clean_media_url,
                "caption": clean_caption,
                "published": "true",
                "access_token": page_token,
            },
            timeout=25,
        )
        photo_data = _parse_json_safe(photo_resp)
        fb_post_id = str(photo_data.get("post_id") or photo_data.get("id") or "").strip()
        if photo_resp.status_code >= 400 or not fb_post_id:
            err = ((photo_data.get("error") or {}).get("message")) or "Facebook Page photo publish failed."
            raise RuntimeError(redact_sensitive_text(err))
        permalink = f"https://www.facebook.com/{fb_post_id}"
        post_kind = "CARD"

    try:
        await asyncio.to_thread(
            save_post_record,
            user_id=profile_id,
            title=title or "Mehfil Facebook Page Post",
            script_text=script_text or clean_caption,
            caption=clean_caption,
            hashtags="",
            media_type=post_kind,
            media_url=clean_media_url,
            status="published",
            ig_media_id=f"fb:{fb_post_id}",
            permalink=permalink,
            bucket=bucket,
            challenge_meta=challenge_meta,
        )
    except Exception as exc:
        _log.warning("Facebook post history save skipped: %s", redact_sensitive_text(str(exc)))

    return {
        "ok": True,
        "success": True,
        "pageId": page_id,
        "pageName": page_name,
        "postId": fb_post_id,
        "permalink": permalink,
        "mediaType": post_kind,
    }
