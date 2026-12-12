"""
Mehfil Voice Studio - Meta OAuth & Direct Instagram/Facebook Publishing Service
=============================================================================
Implements:
1. Meta OAuth connect + callback (/api/auth/meta/connect, /api/auth/meta/callback)
   exchanging short-lived tokens for 60-day long-lived tokens and resolving
   connected Instagram Business Account ID + Facebook Page ID.
2. Two-step Meta Graph API v21.0 publishing (/media container -> exponential backoff
   status_code polling until FINISHED -> /media_publish) for both Cards & Reels.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import quote, urlencode

import requests

from backend.services.supabase_service import (
    get_social_accounts,
    save_post_record,
    upsert_social_account,
)

GRAPH_API_BASE = "https://graph.facebook.com/v21.0"
META_OAUTH_DIALOG = "https://www.facebook.com/v21.0/dialog/oauth"
META_SCOPES = "instagram_basic,instagram_content_publish,pages_show_list,pages_read_engagement"
_FALLBACK_STATE_KEY = os.urandom(24).hex()


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def is_meta_configured() -> bool:
    return bool(_env("META_APP_ID") and _env("META_APP_SECRET"))


def get_meta_public_config() -> Dict[str, Any]:
    return {
        "configured": is_meta_configured(),
        "has_app_id": bool(_env("META_APP_ID")),
        "redirect_uri": _env("META_REDIRECT_URI"),
        "scopes": META_SCOPES.split(","),
    }


def _state_secret() -> str:
    return _env("META_APP_SECRET") or _env("SUPABASE_SERVICE_ROLE_KEY") or _FALLBACK_STATE_KEY


def create_signed_oauth_state(user_id: str) -> str:
    ts = str(int(time.time()))
    payload = f"{user_id}|{ts}"
    sig = hmac.new(_state_secret().encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()[:24]
    return f"{payload}|{sig}"


def verify_signed_oauth_state(state: str, max_age_sec: int = 900) -> Optional[str]:
    parts = (state or "").split("|")
    if len(parts) != 3:
        return None
    user_id, ts_str, sig = parts
    try:
        ts_val = int(ts_str)
    except ValueError:
        return None
    if abs(int(time.time()) - ts_val) > max_age_sec:
        return None
    expected = hmac.new(
        _state_secret().encode("utf-8"),
        f"{user_id}|{ts_str}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:24]
    if not hmac.compare_digest(expected, sig):
        return None
    return user_id


def build_meta_oauth_url(*, user_id: str, redirect_uri: str) -> str:
    app_id = _env("META_APP_ID")
    if not app_id or not _env("META_APP_SECRET"):
        raise RuntimeError("META_APP_ID and META_APP_SECRET must be set in .env.local to connect Instagram & Facebook.")
    resolved_redirect = _env("META_REDIRECT_URI") or redirect_uri
    state = create_signed_oauth_state(user_id)
    params = urlencode({
        "client_id": app_id,
        "redirect_uri": resolved_redirect,
        "scope": META_SCOPES,
        "response_type": "code",
        "state": state,
    })
    return f"{META_OAUTH_DIALOG}?{params}"


def complete_meta_oauth(*, code: str, redirect_uri: str, user_id: str) -> Dict[str, Any]:
    app_id = _env("META_APP_ID")
    app_secret = _env("META_APP_SECRET")
    if not app_id or not app_secret:
        raise RuntimeError("META_APP_ID and META_APP_SECRET are not configured.")
    resolved_redirect = _env("META_REDIRECT_URI") or redirect_uri

    # 1. Exchange authorization code for short-lived token
    token_resp = requests.get(
        f"{GRAPH_API_BASE}/oauth/access_token",
        params={
            "client_id": app_id,
            "client_secret": app_secret,
            "redirect_uri": resolved_redirect,
            "code": code,
        },
        timeout=15,
    )
    token_data = token_resp.json() if token_resp.content else {}
    short_token = token_data.get("access_token")
    if token_resp.status_code >= 400 or not short_token:
        err = (token_data.get("error") or {}).get("message") or "Failed exchanging Meta authorization code."
        raise RuntimeError(err)

    # 2. Exchange short-lived token -> 60-day long-lived token
    ll_resp = requests.get(
        f"{GRAPH_API_BASE}/oauth/access_token",
        params={
            "grant_type": "fb_exchange_token",
            "client_id": app_id,
            "client_secret": app_secret,
            "fb_exchange_token": short_token,
        },
        timeout=15,
    )
    ll_data = ll_resp.json() if ll_resp.content else {}
    long_token = ll_data.get("access_token") or short_token
    expires_in = int(ll_data.get("expires_in") or (60 * 86400))
    expires_at = (datetime.now(timezone.utc) + timedelta(seconds=expires_in)).isoformat()

    # 3. Resolve linked Facebook Pages + Instagram Business Accounts
    pages_resp = requests.get(
        f"{GRAPH_API_BASE}/me/accounts",
        params={
            "fields": "id,name,access_token,instagram_business_account{id,username}",
            "access_token": long_token,
        },
        timeout=15,
    )
    pages_data = pages_resp.json() if pages_resp.content else {}
    pages = pages_data.get("data") or []

    ig_user_id = ""
    ig_username = ""
    fb_page_id = ""
    page_token = long_token
    for page in pages:
        ig_biz = page.get("instagram_business_account") or {}
        if ig_biz.get("id"):
            ig_user_id = str(ig_biz["id"])
            ig_username = str(ig_biz.get("username") or "").lstrip("@")
            fb_page_id = str(page.get("id") or "")
            page_token = str(page.get("access_token") or long_token)
            break
    if not fb_page_id and pages:
        fb_page_id = str(pages[0].get("id") or "")
        page_token = str(pages[0].get("access_token") or long_token)

    if not ig_user_id:
        raise RuntimeError(
            "No linked Instagram Business/Creator account found on your Facebook Pages. "
            "Link an Instagram Professional account to a Facebook Page and retry."
        )

    saved = upsert_social_account(
        user_id=user_id,
        platform="instagram",
        ig_user_id=ig_user_id,
        ig_username=ig_username or "mehfilvoicestudio",
        fb_page_id=fb_page_id,
        access_token=long_token,
        token_expires_at=expires_at,
    )
    if fb_page_id:
        upsert_social_account(
            user_id=user_id,
            platform="facebook",
            ig_user_id=ig_user_id,
            ig_username=ig_username or "mehfilvoicestudio",
            fb_page_id=fb_page_id,
            access_token=page_token,
            token_expires_at=expires_at,
        )

    return {
        "success": True,
        "ig_user_id": ig_user_id,
        "ig_username": ig_username,
        "fb_page_id": fb_page_id,
        "token_expires_at": expires_at,
        "account": {k: v for k, v in saved.items() if k != "access_token"},
    }


def build_whatsapp_share_bundle(caption: str, permalink: Optional[str] = None, media_url: Optional[str] = None) -> Dict[str, str]:
    link = (permalink or media_url or "https://mehfilvoicestudio.com").strip()
    status_text = f"{caption.strip()}\n\n🎧 Listen / Watch: {link}\n🎙️ Created at mehfilvoicestudio.com".strip()
    return {
        "whatsapp_status_text": status_text,
        "whatsapp_share_url": f"https://wa.me/?text={quote(status_text)}",
    }


def _poll_container_until_finished(creation_id: str, access_token: str, max_attempts: int = 8) -> str:
    delays = [2, 3, 5, 8, 10, 12, 15, 15]
    last_status = "IN_PROGRESS"
    for idx in range(max_attempts):
        resp = requests.get(
            f"{GRAPH_API_BASE}/{creation_id}",
            params={"fields": "status_code,status", "access_token": access_token},
            timeout=15,
        )
        data = resp.json() if resp.content else {}
        if resp.status_code >= 400:
            err = (data.get("error") or {}).get("message") or "Failed checking Instagram container status."
            raise RuntimeError(err)
        last_status = str(data.get("status_code") or "IN_PROGRESS").upper()
        if last_status == "FINISHED":
            return "FINISHED"
        if last_status in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram container processing failed with status={last_status}: {data.get('status', '')}")
        time.sleep(delays[min(idx, len(delays) - 1)])
    raise TimeoutError(f"Instagram media container '{creation_id}' remained {last_status} after polling.")


async def publish_to_instagram(
    *,
    user_id: str,
    media_type: str,
    media_url: str,
    caption: str,
    hashtags: str = "",
    script_text: str = "",
    title: str = "",
    scheduled_for: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Publishes a staged public HTTPS image (.jpg) or Reel (.mp4) to the user's
    connected Instagram Business Account using the Meta v21.0 two-step container API,
    or saves a scheduled/draft post when scheduled_for is set or Meta isn't linked yet.
    """
    full_caption = caption.strip()
    if hashtags.strip() and hashtags.strip() not in full_caption:
        full_caption = f"{full_caption}\n\n{hashtags.strip()}".strip()

    clean_type = "REELS" if str(media_type).upper() in ("REEL", "REELS", "VIDEO") else "CARD"
    share_bundle = build_whatsapp_share_bundle(full_caption, media_url=media_url)

    # Scheduled mode: store post with scheduled_for timestamp without publishing immediately
    if (scheduled_for or "").strip():
        post = save_post_record(
            user_id=user_id,
            title=title or "Scheduled Mehfil Post",
            script_text=script_text,
            caption=caption,
            hashtags=hashtags,
            media_type=clean_type,
            media_url=media_url,
            status="scheduled",
            scheduled_for=scheduled_for,
        )
        return {
            "success": True,
            "mode": "scheduled",
            "status": "scheduled",
            "post": post,
            **share_bundle,
        }

    accounts = get_social_accounts(user_id, include_secrets=True)
    ig_acct = next((a for a in accounts if a.get("platform") == "instagram" and a.get("access_token")), None)
    if not ig_acct or not ig_acct.get("ig_user_id"):
        raise RuntimeError(
            "Instagram Business account not connected. Connect @mehfilvoicestudio or your creator account via 'Connect Instagram & Facebook' first."
        )

    if not media_url.lower().startswith("https://"):
        raise ValueError(
            "Instagram Graph API requires a public HTTPS media URL (configure Cloudflare R2 credentials in .env.local)."
        )

    ig_user_id = ig_acct["ig_user_id"]
    access_token = ig_acct["access_token"]

    def _sync_publish() -> Dict[str, Any]:
        create_params: Dict[str, Any] = {
            "caption": full_caption,
            "access_token": access_token,
        }
        if clean_type == "REELS":
            create_params.update({
                "media_type": "REELS",
                "video_url": media_url,
                "share_to_feed": "true",
            })
        else:
            create_params.update({
                "image_url": media_url,
            })

        create_resp = requests.post(f"{GRAPH_API_BASE}/{ig_user_id}/media", data=create_params, timeout=25)
        create_data = create_resp.json() if create_resp.content else {}
        creation_id = create_data.get("id")
        if create_resp.status_code >= 400 or not creation_id:
            err_msg = (create_data.get("error") or {}).get("message") or "Meta /media container creation failed."
            raise RuntimeError(err_msg)

        _poll_container_until_finished(creation_id, access_token)

        pub_resp = requests.post(
            f"{GRAPH_API_BASE}/{ig_user_id}/media_publish",
            data={"creation_id": creation_id, "access_token": access_token},
            timeout=25,
        )
        pub_data = pub_resp.json() if pub_resp.content else {}
        ig_media_id = pub_data.get("id")
        if pub_resp.status_code >= 400 or not ig_media_id:
            err_msg = (pub_data.get("error") or {}).get("message") or "Meta /media_publish failed."
            raise RuntimeError(err_msg)

        permalink = f"https://www.instagram.com/{ig_acct.get('ig_username') or 'mehfilvoicestudio'}/"
        perm_resp = requests.get(
            f"{GRAPH_API_BASE}/{ig_media_id}",
            params={"fields": "id,permalink", "access_token": access_token},
            timeout=15,
        )
        if perm_resp.status_code == 200 and perm_resp.content:
            perm_data = perm_resp.json()
            if perm_data.get("permalink"):
                permalink = perm_data["permalink"]

        return {
            "creation_id": creation_id,
            "ig_media_id": str(ig_media_id),
            "permalink": permalink,
        }

    pub_result = await asyncio.to_thread(_sync_publish)
    post = save_post_record(
        user_id=user_id,
        title=title or "Published Mehfil Post",
        script_text=script_text,
        caption=caption,
        hashtags=hashtags,
        media_type=clean_type,
        media_url=media_url,
        status="published",
        ig_media_id=pub_result["ig_media_id"],
        permalink=pub_result["permalink"],
    )
    final_share = build_whatsapp_share_bundle(full_caption, permalink=pub_result["permalink"], media_url=media_url)
    return {
        "success": True,
        "mode": "published",
        "status": "published",
        "ig_username": ig_acct.get("ig_username", ""),
        "ig_media_id": pub_result["ig_media_id"],
        "permalink": pub_result["permalink"],
        "post": post,
        **final_share,
    }
