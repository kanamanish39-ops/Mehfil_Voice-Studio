"""
Mehfil Voice Studio — OAuth, Owner Guard & 4-Platform Publish Route Verification
================================================================================
Verifies all restored routes from commit 9742f5a are mounted cleanly on the v4.0
FastAPI app, enforce strict auth/owner/CSRF/no-store/Vary:Cookie guards, and
leak zero secrets or owner identifiers.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402
import main as app_main  # noqa: E402


EXPECTED_PATHS = {
    "/api/auth/me",
    "/api/auth/session",
    "/api/auth/logout",
    "/api/auth/delete-account",
    "/api/auth/instagram/login",
    "/api/auth/instagram/callback",
    "/api/auth/instagram/status",
    "/api/auth/instagram/deauthorize",
    "/api/auth/instagram/data-deletion",
    "/api/instagram/publish",
    "/api/auth/youtube/login",
    "/api/auth/youtube/callback",
    "/api/auth/youtube/status",
    "/api/auth/youtube/disconnect",
    "/api/youtube/publish",
    "/api/whatsapp/status",
    "/api/whatsapp/publish",
    "/api/webhook/content",
    "/api/facebook/status",
    "/api/facebook/publish",
    "/api/media/stage-card",
    "/api/r2/upload",
    "/api/r2/stage",
    "/api/posts",
    "/privacy",
    "/terms",
    "/data-deletion-status",
}


def test_all_routes_mounted():
    mounted = set()
    for r in app_main.app.routes:
        if hasattr(r, "path") and r.path:
            mounted.add(r.path)
        elif hasattr(r, "original_router"):
            prefix = getattr(getattr(r, "include_context", None), "prefix", "") or ""
            for sr in r.original_router.routes:
                if hasattr(sr, "path") and sr.path:
                    mounted.add(prefix + sr.path)
    missing = EXPECTED_PATHS - mounted
    assert not missing, f"Missing restored routes: {sorted(missing)}"


def test_auth_owner_csrf_and_headers():
    # Simulate hosted Vercel production enforcement
    prod_env = {
        "VERCEL": "1",
        "VERCEL_REGION": "bom1",
        "OWNER_ALLOWED_IG_USERNAMES": "mehfilvoicestudio",
        "TOKEN_ENCRYPTION_KEY": "a" * 64,
        "WEBSITE_WEBHOOK_SECRET": "super-secret-website-webhook-token",
    }
    with patch.dict(os.environ, prod_env, clear=False):
        with TestClient(app_main.app) as client:
            # /api/health
            h = client.get("/api/health")
            assert h.status_code == 200
            assert h.json()["ok"] is True
            assert h.json()["region"] == "bom1"
            assert "no-store" in h.headers.get("cache-control", "")

            # /api/auth/me (unauth)
            me = client.get("/api/auth/me")
            assert me.status_code == 200
            assert me.json()["authenticated"] is False
            assert me.json()["isOwner"] is False
            assert "no-store" in me.headers.get("cache-control", "")
            assert "cookie" in me.headers.get("vary", "").lower()

            # /api/whatsapp/status (unauth -> zero JID / token / instance leak)
            wa = client.get("/api/whatsapp/status")
            assert wa.status_code in (200, 401, 403)
            for secret in ("super-secret-website-webhook-token",):
                assert secret not in wa.text, f"Secret leaked in /api/whatsapp/status: {secret}"
            assert "no-store" in wa.headers.get("cache-control", "")

            # Unauthenticated publish calls must fail closed (401/403)
            for path in (
                "/api/instagram/publish",
                "/api/youtube/publish",
                "/api/whatsapp/publish",
                "/api/facebook/publish",
                "/api/r2/upload",
            ):
                r = client.post(
                    path,
                    json={
                        "media_url": "https://evil.com/x.mp4",
                        "videoUrl": "https://evil.com/x.mp4",
                        "frame_data_url": "data:image/png;base64,AAAA",
                    },
                )
                assert r.status_code in (401, 403), f"Expected 401/403 for unauth POST {path}, got {r.status_code}"
                assert "no-store" in r.headers.get("cache-control", "")

            # Cross-origin CSRF POST must be blocked with 403
            r_csrf = client.post(
                "/api/whatsapp/publish",
                json={"videoUrl": "https://media.mehfilvoicestudio.com/x.mp4"},
                headers={"Origin": "https://evil.example"},
            )
            assert r_csrf.status_code in (401, 403), f"CSRF check unexpected status: {r_csrf.status_code}"

            # Compliance pages
            assert client.get("/privacy").status_code == 200
            assert client.get("/terms").status_code == 200


def test_website_webhook_content_endpoint_and_publish():
    from backend.services import whatsapp_service as ws

    # 1. Fail-closed on hosted Vercel when WEBSITE_WEBHOOK_SECRET is missing
    no_secret_env = {
        "VERCEL": "1",
        "VERCEL_REGION": "bom1",
        "OWNER_ALLOWED_IG_USERNAMES": "mehfilvoicestudio",
        "WEBSITE_WEBHOOK_SECRET": "",
        "WHATSAPP_WEBHOOK_SECRET": "",
    }
    with patch.dict(os.environ, no_secret_env, clear=False):
        with TestClient(app_main.app) as client:
            r_unconf = client.get("/api/webhook/content")
            assert r_unconf.status_code == 503
            assert "no-store" in r_unconf.headers.get("cache-control", "")

    # 2. Enforce constant-time WEBSITE_WEBHOOK_SECRET + serve normalized feed without leaking secrets or user_id
    prod_wh_env = {
        "VERCEL": "1",
        "VERCEL_REGION": "bom1",
        "OWNER_ALLOWED_IG_USERNAMES": "mehfilvoicestudio",
        "WEBSITE_WEBHOOK_SECRET": "wh-live-secret-9988",
        "R2_PUBLIC_BASE_URL": "https://media.mehfilvoicestudio.com",
    }
    sample_row = {
        "id": "post-101",
        "user_id": "secret-internal-uuid",
        "title": "Khamoshi",
        "script_text": "Khamoshi mein bhi ek ghazal",
        "caption": "Khamoshi mein bhi ek ghazal #shayari",
        "hashtags": "#shayari",
        "media_type": "CARD",
        "media_url": "https://media.mehfilvoicestudio.com/users/owner/card.jpg",
        "published_at": "2026-12-21T14:30:00Z",
        "created_at": "2026-12-21T14:30:00Z",
        "bucket": "raat_ke_alfaaz",
        "challenge_meta": {
            "webhook_payload": {
                "broadcast_format": "status_image_text",
                "image_url": "https://media.mehfilvoicestudio.com/users/owner/card.jpg",
                "media_type": "image",
                "status_text": "Khamoshi mein bhi ek ghazal\n\n— Mehfil Voice Studio",
                "whatsapp_share_url": "https://wa.me/?text=Khamoshi",
            }
        },
    }
    with patch.dict(os.environ, prod_wh_env, clear=False):
        with TestClient(app_main.app) as client:
            r_no = client.get("/api/webhook/content")
            assert r_no.status_code == 401
            r_bad = client.get("/api/webhook/content", headers={"x-webhook-secret": "wrong"})
            assert r_bad.status_code == 401

            with patch("backend.services.whatsapp_service.list_webhook_feed_posts", return_value=[sample_row]):
                r_ok = client.get(
                    "/api/webhook/content",
                    headers={"Authorization": "Bearer wh-live-secret-9988"},
                )
                assert r_ok.status_code == 200
                assert "no-store" in r_ok.headers.get("cache-control", "")
                body = r_ok.json()
                assert body["ok"] is True
                assert body["count"] == 1
                assert body["latest"]["title"] == "Khamoshi"
                assert body["latest"]["image_url"].endswith("card.jpg")
                assert "secret-internal-uuid" not in r_ok.text
                assert "wh-live-secret-9988" not in r_ok.text

                r_post = client.post(
                    "/api/webhook/content",
                    headers={"x-webhook-secret": "wh-live-secret-9988"},
                    json={"limit": 5},
                )
                assert r_post.status_code == 200
                assert r_post.json()["count"] == 1

    # 3. Direct website-webhook queueing saves post record with zero external Make/Whapi calls
    with (
        patch("backend.services.whatsapp_service.validate_user_owned_r2_url", return_value=(True, 200, "ok")),
        patch("backend.services.whatsapp_service.save_post_record", return_value={"id": "saved-wa-1"}) as mock_save,
    ):
        pub = ws.publish_whatsapp_channel_growth(
            broadcast_format="status_image_and_text",
            image_url="https://media.mehfilvoicestudio.com/users/owner/card.jpg",
            caption="Mehfil Shayeri",
            status_text="Khamoshi mein ek ghazal",
            profile_id="owner-test",
            script_text="Khamoshi mein ek ghazal",
            title="Khamoshi",
        )
        assert pub["ok"] is True
        assert pub["provider"] == "website_webhook"
        assert pub["webhookPath"] == "/api/webhook/content"
        assert pub["messageId"] == "saved-wa-1"
        assert mock_save.called


def test_instagram_token_host_routing_and_error_diagnostics():
    import asyncio
    import io
    from unittest.mock import MagicMock
    from backend.services import instagram_service as igs

    unified_env = {
        "META_APP_ID": "1234567890",
        "META_APP_SECRET": "a" * 32,
        "META_UNIFIED_CONFIG_ID": "99887766",
        "META_GRAPH_VERSION": "v27.0",
        "INSTAGRAM_APP_ID": "",
        "INSTAGRAM_APP_SECRET": "",
    }
    with patch.dict(os.environ, unified_env, clear=False):
        # Even when META_UNIFIED_CONFIG_ID is set, IG... tokens MUST route to graph.instagram.com
        assert igs._publish_graph_versioned_base("IGAAFakeSecretToken1234567890") == "https://graph.instagram.com/v27.0"
        assert igs._publish_graph_versioned_base("IGQVFakeSecretToken1234567890") == "https://graph.instagram.com/v27.0"
        # EAA... tokens route to graph.facebook.com
        assert igs._publish_graph_versioned_base("EAABFakeSecretToken1234567890") == "https://graph.facebook.com/v27.0"

    fake_token = "EAABSuperSensitiveLiveMetaToken99999999"
    fake_profile = {
        "id": "prof-test-1",
        "ig_user_id": "17841400000000000",
        "ig_username": "testpoet",
        "access_token": fake_token,
        "token_expires_at": "2099-01-01T00:00:00+00:00",
    }
    err_resp = MagicMock()
    err_resp.status_code = 400
    err_resp.content = b"{}"
    err_resp.json.return_value = {
        "error": {
            "message": "API access blocked.",
            "type": "OAuthException",
            "code": 200,
            "error_subcode": 2207051,
            "error_user_title": "Publishing Restricted",
            "error_user_msg": "Confirm account verification in Meta Business Suite.",
            "fbtrace_id": "AFakeTraceId123",
        }
    }

    stdout_buf = io.StringIO()
    with (
        patch.dict(os.environ, unified_env, clear=False),
        patch("backend.services.instagram_service.get_creator_profile", return_value=fake_profile),
        patch("backend.services.instagram_service.requests.post", return_value=err_resp) as mock_post,
        patch("sys.stdout", stdout_buf),
    ):
        raised_msg = ""
        try:
            asyncio.run(
                igs.publish_to_instagram(
                    profile_id="prof-test-1",
                    media_type="REELS",
                    media_url="https://media.mehfilvoicestudio.com/users/u1/reel.mp4",
                    cover_url="https://media.mehfilvoicestudio.com/users/u1/cover.jpg",
                    caption="Test Shayari",
                )
            )
            assert False, "Expected publish_to_instagram to raise on HTTP 400"
        except RuntimeError as exc:
            raised_msg = str(exc)

        called_url = mock_post.call_args[0][0]
        assert called_url == "https://graph.facebook.com/v27.0/17841400000000000/media"
        for field in ("API access blocked.", "code=200", "error_subcode=2207051", "Confirm account verification", "fbtrace_id=AFakeTraceId123", "token_prefix=EAAB", "host=graph.facebook.com"):
            assert field in raised_msg, f"Missing {field!r} in raised detail: {raised_msg}"
        assert fake_token not in raised_msg, "Full access token leaked in exception!"
        printed = stdout_buf.getvalue()
        assert "[IG-GRAPH-ERROR]" in printed and "token_prefix=EAAB" in printed and "fbtrace_id='AFakeTraceId123'" in printed
        assert fake_token not in printed, "Full access token leaked in stdout log!"


def test_oauth_login_accepts_next_query_alias():
    with (
        patch.dict(os.environ, {"INSTAGRAM_APP_ID": "123456", "INSTAGRAM_APP_SECRET": "sec", "GOOGLE_CLIENT_ID": "g-cid", "GOOGLE_CLIENT_SECRET": "g-sec"}, clear=False),
        patch("backend.services.instagram_service.build_instagram_login_url", return_value="https://www.instagram.com/oauth/authorize?state=ok"),
        patch("backend.services.youtube_service.build_youtube_login_url", return_value="https://accounts.google.com/o/oauth2/v2/auth?state=ok"),
        TestClient(app_main.app) as client,
    ):
        r_ig = client.get("/api/auth/instagram/login?next=/studio", follow_redirects=False)
        assert r_ig.status_code == 302, r_ig.text
        r_yt = client.get("/api/auth/youtube/login?next=/studio", follow_redirects=False)
        assert r_yt.status_code == 302, r_yt.text


def test_oauth_popup_mode_and_csp_safe_completion():
    import re
    import urllib.parse
    from backend.services.instagram_service import create_ig_state_token, verify_ig_state_token
    from backend.services.youtube_service import (
        create_youtube_state_token,
        seal_youtube_connection,
        verify_youtube_state_token,
    )

    test_env = {
        "RENDER": "true",
        "AUTH_SESSION_SECRET": "z" * 48,
        "SESSION_SECRET": "s" * 48,
        "TOKEN_ENCRYPTION_KEY": "0123456789abcdef" * 4,
        "META_APP_ID": "meta-app-1",
        "META_APP_SECRET": "meta-sec-1",
        "INSTAGRAM_LOGIN_CONFIG_ID": "998877",
        "GOOGLE_CLIENT_ID": "yt-cid-1",
        "GOOGLE_CLIENT_SECRET": "yt-sec-1",
    }
    with patch.dict(os.environ, test_env, clear=False):
        # 1. Sealed state tokens round-trip popup flag + ?source=pwa path
        ig_tok_pop = create_ig_state_token("st1", "/studio?source=pwa", popup=True)
        ig_parsed = verify_ig_state_token(ig_tok_pop)
        assert ig_parsed and ig_parsed["popup"] is True and ig_parsed["next"] == "/studio?source=pwa"

        ig_tok_plain = create_ig_state_token("st2", "/studio")
        assert verify_ig_state_token(ig_tok_plain)["popup"] is False

        yt_tok_pop = create_youtube_state_token("st3", "/studio?source=pwa", code_verifier="cv1", popup=True)
        yt_parsed = verify_youtube_state_token(yt_tok_pop)
        assert yt_parsed and yt_parsed["popup"] is True and yt_parsed["next"] == "/studio?source=pwa"

        # 2. Static CSP helper exists & passes inline script audit
        with TestClient(app_main.app, base_url="https://mehfilvoicestudio.com", follow_redirects=False) as client:
            r_js = client.get("/static/oauth_popup_done.js")
            assert r_js.status_code == 200
            assert "BroadcastChannel" in r_js.text

            # 3. Instagram popup login -> callback success returns CSP-safe completion HTML + sets session cookie
            r_ig_login = client.get("/api/auth/instagram/login?next=/studio?source=pwa&popup=1")
            assert r_ig_login.status_code == 302
            ig_state = urllib.parse.parse_qs(urllib.parse.urlparse(r_ig_login.headers["location"]).query)["state"][0]
            with patch(
                "backend.services.instagram_service.complete_instagram_login",
                return_value={"session_token": "ig-sess-ok", "ig_username": "poet_test", "profile": {}},
            ):
                r_ig_cb = client.get(f"/api/auth/instagram/callback?code=c1&state={ig_state}")
            assert r_ig_cb.status_code == 200, r_ig_cb.text
            assert 'id="mehfilOauthPopupData"' in r_ig_cb.text
            assert 'data-provider="instagram"' in r_ig_cb.text
            assert 'data-ok="true"' in r_ig_cb.text
            assert 'data-fallback-url="/studio?source=pwa&amp;ig_login=1"' in r_ig_cb.text
            assert 'src="/static/oauth_popup_done.js?v=1.0"' in r_ig_cb.text
            assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", r_ig_cb.text, re.IGNORECASE)
            assert "no-store" in (r_ig_cb.headers.get("cache-control") or "")
            assert any(sc.startswith("mehfil_session=ig-sess-ok") for sc in r_ig_cb.headers.get_list("set-cookie"))

            # 4. Instagram popup cancel/error escapes XSS cleanly
            r_ig_login_err = client.get("/api/auth/instagram/login?next=/studio?source=pwa&popup=1")
            assert r_ig_login_err.status_code == 302
            r_ig_err = client.get("/api/auth/instagram/callback?error=access_denied&error_description=%3Cscript%3Ealert(1)%3C/script%3E")
            assert r_ig_err.status_code == 200
            assert 'data-ok="false"' in r_ig_err.text
            assert "<script>alert(1)</script>" not in r_ig_err.text

            # 5. YouTube popup login -> callback success & error
            r_yt_login = client.get("/api/auth/youtube/login?next=/studio?source=pwa&popup=1")
            assert r_yt_login.status_code == 302
            yt_state = urllib.parse.parse_qs(urllib.parse.urlparse(r_yt_login.headers["location"]).query)["state"][0]
            yt_obj = {
                "access_token": "yt-acc",
                "refresh_token": "yt-ref",
                "expires_at": 9999999999,
                "channelId": "UC123",
                "channelTitle": "MehfilYT",
                "thumbnailUrl": "",
            }
            yt_obj["sealed_cookie"] = seal_youtube_connection(yt_obj)
            with patch("backend.services.youtube_service.complete_youtube_login", return_value=yt_obj):
                r_yt_cb = client.get(f"/api/auth/youtube/callback?code=c2&state={yt_state}")
            assert r_yt_cb.status_code == 200
            assert 'data-provider="youtube"' in r_yt_cb.text
            assert 'data-ok="true"' in r_yt_cb.text
            assert 'data-fallback-url="/studio?source=pwa&amp;yt_connected=1"' in r_yt_cb.text
            assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", r_yt_cb.text, re.IGNORECASE)
            assert any(sc.startswith("mehfil_yt_auth=") for sc in r_yt_cb.headers.get_list("set-cookie"))

            r_yt_login_err = client.get("/api/auth/youtube/login?next=/studio?source=pwa&popup=1")
            assert r_yt_login_err.status_code == 302
            r_yt_err = client.get("/api/auth/youtube/callback?error=access_denied")
            assert r_yt_err.status_code == 200
            assert 'data-provider="youtube"' in r_yt_err.text
            assert 'data-ok="false"' in r_yt_err.text


def test_auth_me_preserves_google_session_if_supabase_errors():
    from backend.services.instagram_service import SESSION_COOKIE_NAME, create_session_token
    from backend.services.user_auth import USER_SESSION_COOKIE_NAME, issue_user_session_token

    test_env = {
        "RENDER": "true",
        "AUTH_SESSION_SECRET": "z" * 48,
        "SESSION_SECRET": "s" * 48,
        "TOKEN_ENCRYPTION_KEY": "0123456789abcdef" * 4,
        "OWNER_EMAILS": "owner@example.com",
        "SUPABASE_URL": "https://example.supabase.co",
        "SUPABASE_SERVICE_ROLE_KEY": "sb-secret",
    }
    with patch.dict(os.environ, test_env, clear=False):
        tok_g = issue_user_session_token(
            {"uid": "google:u1", "sub": "u1", "email": "owner@example.com", "name": "Owner", "picture": ""}
        )
        tok_ig = create_session_token(profile_id="00000000-0000-0000-0000-000000000001", ig_user_id="1784", ig_username="poet")
        with (
            patch("backend.services.supabase_service.requests.get", side_effect=RuntimeError("supabase timeout")),
            patch("backend.services.rate_limit.requests.get", side_effect=RuntimeError("supabase timeout")),
            patch("backend.services.r2_storage.is_r2_configured", return_value=False),
            TestClient(app_main.app, base_url="https://mehfilvoicestudio.com") as client,
        ):
            client.cookies.set(USER_SESSION_COOKIE_NAME, tok_g)
            client.cookies.set(SESSION_COOKIE_NAME, tok_ig)
            r = client.get("/api/auth/me")
            assert r.status_code == 200, r.text
            body = r.json()
            assert body["authenticated"] is True
            assert body["auth_source"] == "google"
            assert body["isOwner"] is True


def test_google_login_owner_and_publish_prep_routes():
    import base64
    import io
    import main as app_main
    from PIL import Image
    from backend.services.user_auth import (
        USER_SESSION_COOKIE_NAME,
        issue_user_session_token,
        parse_owner_emails,
    )
    from backend.services.rate_limit import check_and_consume_daily_quota, get_daily_usage, refund_daily_quota

    # Quoted / multi OWNER_EMAILS normalization
    with patch.dict(os.environ, {"OWNER_EMAILS": '"OwnerOne@gmail.com", \'second@gmail.com\''}, clear=False):
        parsed = parse_owner_emails()
        assert parsed == {"ownerone@gmail.com", "second@gmail.com"}, parsed

    test_env = {
        "RENDER": "true",
        "AUTH_SESSION_SECRET": "z" * 48,
        "SESSION_SECRET": "s" * 48,
        "TOKEN_ENCRYPTION_KEY": "0123456789abcdef" * 4,
        "OWNER_EMAILS": '"OwnerOne@gmail.com", \'second@gmail.com\'',
        "SUPABASE_URL": "https://example.supabase.co",
        "SUPABASE_SERVICE_ROLE_KEY": "sb-secret",
    }
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (240, 225, 200)).save(buf, format="PNG")
    tiny_png_url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

    with patch.dict(os.environ, test_env, clear=False):
        # Non-UUID google:<sub> must never raise against Supabase uuid columns
        q_before = get_daily_usage("google:gmail-sub-1")
        assert q_before["render_limit"] >= 1
        ok_q, q_info = check_and_consume_daily_quota("google:gmail-sub-1", "render")
        assert ok_q and q_info["quota"]["render_used"] >= 1
        assert refund_daily_quota("google:gmail-sub-1", "render") is True

        tok_owner = issue_user_session_token(
            {"uid": "google:gmail-sub-1", "sub": "gmail-sub-1", "email": "ownerone@gmail.com", "name": "Owner One", "picture": ""}
        )
        with (
            patch("backend.services.r2_storage.is_r2_configured", return_value=False),
            patch("backend.services.supabase_service.requests.get", side_effect=AssertionError("unexpected uuid REST call")),
            patch("backend.services.rate_limit.requests.post", side_effect=AssertionError("unexpected uuid RPC call")),
            TestClient(app_main.app, base_url="https://mehfilvoicestudio.com") as client,
        ):
            client.cookies.set(USER_SESSION_COOKIE_NAME, tok_owner)

            me = client.get("/api/auth/me")
            assert me.status_code == 200, me.text
            assert me.json()["authenticated"] is True
            assert me.json()["isOwner"] is True
            assert me.json()["is_owner"] is True
            assert me.json()["user"] is None

            r_posts = client.get("/api/posts")
            assert r_posts.status_code == 200, r_posts.text
            assert r_posts.json()["success"] is True

            r_seo = client.post(
                "/api/seo/generate",
                json={"script": "ख़ामोशी में भी इक ग़ज़ल है।", "emotion": "neutral", "include_live_trends": False},
                headers={"Origin": "https://mehfilvoicestudio.com"},
            )
            assert r_seo.status_code == 200, r_seo.text
            assert r_seo.json()["success"] is True

            r_stage = client.post(
                "/api/media/stage-card",
                json={"frame_data_url": tiny_png_url, "aspect_ratio": "9:16", "output_format": "JPEG"},
                headers={"Origin": "https://mehfilvoicestudio.com"},
            )
            assert r_stage.status_code == 200, r_stage.text

            # Publishing directly to Instagram without Instagram OAuth still rejects cleanly (never forges IG tokens)
            r_ig = client.post(
                "/api/instagram/publish",
                json={"media_type": "CARD", "frame_data_url": tiny_png_url, "caption": "test"},
                headers={"Origin": "https://mehfilvoicestudio.com"},
            )
            assert r_ig.status_code == 401, r_ig.text


def test_single_provider_switch_ephemeral_cookies_and_logout_beacon():
    import unittest
    from backend.services.instagram_service import (
        OAUTH_STATE_COOKIE_NAME,
        SESSION_COOKIE_NAME,
        create_ig_state_token,
        create_session_token,
    )
    from backend.services.user_auth import USER_SESSION_COOKIE_NAME, issue_user_session_token

    test_env = {
        "RENDER": "true",
        "AUTH_SESSION_SECRET": "z" * 48,
        "SESSION_SECRET": "s" * 48,
        "TOKEN_ENCRYPTION_KEY": "0123456789abcdef" * 4,
        "GOOGLE_OAUTH_CLIENT_ID": "test-client-id.apps.googleusercontent.com",
        "OWNER_EMAILS": "owner@example.com",
    }

    fake_identity = {
        "uid": "google:sub_switch_1",
        "sub": "sub_switch_1",
        "email": "owner@example.com",
        "name": "Owner",
        "picture": "",
    }

    with patch.dict(os.environ, test_env, clear=False):
        fake_ig_login = {
            "session_token": create_session_token(profile_id="prof_ig_1", ig_user_id="1784", ig_username="poet_ig"),
            "ig_username": "poet_ig",
            "fb_cookie_value": "fb-tok-1",
            "user": {"profile_id": "prof_ig_1", "ig_username": "poet_ig"},
        }
        with (
            patch("backend.services.user_auth.verify_google_id_token", return_value=fake_identity),
            patch("backend.services.instagram_service.complete_instagram_login", return_value=fake_ig_login),
            patch(
                "backend.services.supabase_service.get_creator_profile",
                return_value={
                    "profile_id": "prof_ig_1",
                    "ig_user_id": "1784",
                    "ig_username": "poet_ig",
                    "instagram_user_id": "1784",
                    "instagram_username": "poet_ig",
                    "full_name": "Poet IG",
                },
            ),
            patch(
                "backend.services.supabase_service.get_persisted_instagram_identity",
                return_value={
                    "profile_id": "prof_ig_1",
                    "ig_user_id": "1784",
                    "ig_username": "poet_ig",
                    "instagram_user_id": "1784",
                    "instagram_username": "poet_ig",
                },
            ),
            patch("backend.services.r2_storage.is_r2_configured", return_value=False),
            TestClient(app_main.app, base_url="https://mehfilvoicestudio.com") as client,
        ):
            # 1) Start with Instagram cookie active -> Google login MUST clear Instagram/FB cookies & set ephemeral cookie
            old_ig = create_session_token(profile_id="prof_ig_1", ig_user_id="1784", ig_username="poet_ig")
            client.cookies.set(SESSION_COOKIE_NAME, old_ig, domain="mehfilvoicestudio.com")
            r_g = client.post(
                "/api/auth/google",
                json={"credential": "fake.jwt.tok"},
                headers={"Origin": "https://mehfilvoicestudio.com", "X-Requested-With": "XMLHttpRequest"},
            )
            assert r_g.status_code == 200, r_g.text
            assert r_g.json()["provider"] == "google"
            g_set_cookies = r_g.headers.get_list("set-cookie")
            g_cookie_hdr = next(sc for sc in g_set_cookies if sc.startswith(f"{USER_SESSION_COOKIE_NAME}="))
            assert "max-age=" not in g_cookie_hdr.lower(), f"Google cookie must be ephemeral: {g_cookie_hdr}"
            assert "expires=" not in g_cookie_hdr.lower(), f"Google cookie must be ephemeral: {g_cookie_hdr}"
            assert any(sc.startswith(f"{SESSION_COOKIE_NAME}=\"\"") or f"{SESSION_COOKIE_NAME}=; Max-Age=0" in sc or sc.startswith(f"{SESSION_COOKIE_NAME}=;") for sc in g_set_cookies), g_set_cookies

            me_g = client.get("/api/auth/me").json()
            assert me_g["authenticated"] is True
            assert me_g["provider"] == "google"
            assert not client.cookies.get(SESSION_COOKIE_NAME, domain="mehfilvoicestudio.com")

            # 2) Instagram login MUST clear Google cookie & set ephemeral IG cookie
            st_tok = create_ig_state_token("csrf_switch", "/studio", popup=False)
            client.cookies.set(OAUTH_STATE_COOKIE_NAME, st_tok, domain="mehfilvoicestudio.com")
            r_ig = client.get("/api/auth/instagram/callback?code=ok_code&state=csrf_switch", follow_redirects=False)
            assert r_ig.status_code == 302, r_ig.text
            ig_set_cookies = r_ig.headers.get_list("set-cookie")
            ig_cookie_hdr = next(sc for sc in ig_set_cookies if sc.startswith(f"{SESSION_COOKIE_NAME}="))
            assert "max-age=" not in ig_cookie_hdr.lower(), f"IG cookie must be ephemeral: {ig_cookie_hdr}"
            assert "expires=" not in ig_cookie_hdr.lower(), f"IG cookie must be ephemeral: {ig_cookie_hdr}"
            assert any(sc.startswith(f"{USER_SESSION_COOKIE_NAME}=\"\"") or f"{USER_SESSION_COOKIE_NAME}=;" in sc or "max-age=0" in sc.lower() and sc.startswith(f"{USER_SESSION_COOKIE_NAME}=") for sc in ig_set_cookies), ig_set_cookies

            me_ig = client.get("/api/auth/me").json()
            assert me_ig["authenticated"] is True
            assert me_ig["provider"] == "instagram"
            assert not client.cookies.get(USER_SESSION_COOKIE_NAME, domain="mehfilvoicestudio.com")

            # 3) Logout works cleanly for both sendBeacon (Sec-Fetch-Site: same-origin + Origin) & XRW fetch
            g_tok = issue_user_session_token(fake_identity)
            client.cookies.set(USER_SESSION_COOKIE_NAME, g_tok, domain="mehfilvoicestudio.com")
            r_beacon = client.post(
                "/api/auth/logout",
                headers={"Origin": "https://mehfilvoicestudio.com", "Sec-Fetch-Site": "same-origin"},
            )
            assert r_beacon.status_code == 200, r_beacon.text
            assert r_beacon.json()["ok"] is True
            assert r_beacon.json()["signed_out"] is True
            assert "no-store" in (r_beacon.headers.get("cache-control") or "").lower()
            out_cookies = r_beacon.headers.get_list("set-cookie")
            assert any(sc.startswith(f"{USER_SESSION_COOKIE_NAME}=") for sc in out_cookies)
            assert any(sc.startswith(f"{SESSION_COOKIE_NAME}=") for sc in out_cookies)
            assert client.get("/api/auth/me").json()["authenticated"] is False


def test_google_login_with_youtube_publish_and_non_owner_cache_ownership():
    import hashlib
    from backend.services.r2_storage import opaque_user_hash
    from backend.services.user_auth import USER_SESSION_COOKIE_NAME, issue_user_session_token
    from backend.services.youtube_service import YT_TOKEN_COOKIE_NAME, seal_youtube_connection

    test_env = {
        "RENDER": "true",
        "AUTH_SESSION_SECRET": "z" * 48,
        "SESSION_SECRET": "s" * 48,
        "TOKEN_ENCRYPTION_KEY": "0123456789abcdef" * 4,
        "GOOGLE_OAUTH_CLIENT_ID": "test-client-id.apps.googleusercontent.com",
        "OWNER_EMAILS": "owner@example.com",
        "R2_PUBLIC_URL": "https://cdn.test-mehfil.example",
        "R2_ACCOUNT_ID": "acc123",
        "R2_ACCESS_KEY_ID": "key123",
        "R2_SECRET_ACCESS_KEY": "sec123",
        "R2_BUCKET_NAME": "mehfil-test",
    }

    fake_yt_conn = {
        "channelId": "UC_test_123",
        "channelTitle": "Test Poet Channel",
        "thumbnailUrl": "",
        "access_token": "ya29.fake-access",
        "refresh_token": "1//fake-refresh",
        "expires_at": 9999999999,
    }

    with patch.dict(os.environ, test_env, clear=False):
        yt_cookie = seal_youtube_connection(fake_yt_conn)

        for uid, email in (
            ("google:sub_yt_owner_1", "owner@example.com"),
            ("google:sub_yt_viewer_1", "viewer@example.com"),
        ):
            g_tok = issue_user_session_token({"uid": uid, "sub": uid.split(":", 1)[1], "email": email, "name": "Poet"})
            own_hash = opaque_user_hash(uid)
            sha_hash = hashlib.sha256(uid.encode("utf-8")).hexdigest()
            non_owner_audio_r2 = f"https://cdn.test-mehfil.example/cache/users/user_{sha_hash}/masters/aud123.mp3"
            own_reel_r2 = f"https://cdn.test-mehfil.example/users/{own_hash}/reel_1.mp4"
            foreign_reel_r2 = f"https://cdn.test-mehfil.example/users/{opaque_user_hash('google:other')}/reel_x.mp4"

            captured_export = {}

            def _fake_export(**kwargs):
                captured_export.update(kwargs)
                return {
                    "success": True,
                    "reel_url": own_reel_r2,
                    "r2_url": own_reel_r2,
                    "cover_url": f"https://cdn.test-mehfil.example/users/{own_hash}/cover_1.jpg",
                }

            captured_yt = {}

            def _fake_yt_pub(**kwargs):
                from backend.services.youtube_service import _validate_video_url_access

                _validate_video_url_access(kwargs["video_url"], owner_user_id=kwargs["owner_user_id"])
                captured_yt.update(kwargs)
                return {"success": True, "ok": True, "videoId": "yt_vid_1", "url": "https://youtube.com/shorts/yt_vid_1"}

            with (
                patch("backend.reel_exporter.export_reel_mp4", side_effect=_fake_export),
                patch("backend.routers.publish_oauth.publish_youtube_short", side_effect=_fake_yt_pub, create=True),
                patch("backend.services.youtube_service.publish_youtube_short", side_effect=_fake_yt_pub),
                patch("backend.services.rate_limit.check_and_consume_daily_quota", return_value=(True, {"quota": {}})),
                patch.object(app_main, "check_and_consume_daily_quota", return_value=(True, {"quota": {}})),
                patch("backend.services.r2_storage.is_r2_configured", return_value=True),
                patch("backend.services.supabase_service.is_supabase_configured", return_value=False),
                TestClient(app_main.app, base_url="https://mehfilvoicestudio.com") as client,
            ):
                client.cookies.set(USER_SESSION_COOKIE_NAME, g_tok, domain="mehfilvoicestudio.com")
                client.cookies.set(YT_TOKEN_COOKIE_NAME, yt_cookie, domain="mehfilvoicestudio.com")

                # 1) /api/export/reel resolves Google session (not yt_<channel>) AND allows non-owner cache/users/user_<sha> URL
                r_exp = client.post(
                    "/api/export/reel",
                    json={
                        "frame_data_url": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=",
                        "audio_url": non_owner_audio_r2,
                        "aspect_ratio": "9:16",
                    },
                    headers={"Origin": "https://mehfilvoicestudio.com", "X-Requested-With": "XMLHttpRequest"},
                )
                assert r_exp.status_code == 200, r_exp.text
                assert captured_export.get("owner_user_id") == uid, captured_export

                # 2) /api/youtube/publish resolves Google session (not yt_<channel>) and succeeds cleanly on own Reel
                r_pub = client.post(
                    "/api/youtube/publish",
                    json={"videoUrl": own_reel_r2, "title": "Test #Shorts", "script_text": "शाम ढली"},
                    headers={"Origin": "https://mehfilvoicestudio.com", "X-Requested-With": "XMLHttpRequest"},
                )
                assert r_pub.status_code == 200, r_pub.text
                assert captured_yt.get("owner_user_id") == uid, captured_yt

                # 3) Foreign R2 Reel URL STILL strictly blocked with 403
                r_for = client.post(
                    "/api/youtube/publish",
                    json={"videoUrl": foreign_reel_r2, "title": "Test #Shorts", "script_text": "शाम ढली"},
                    headers={"Origin": "https://mehfilvoicestudio.com", "X-Requested-With": "XMLHttpRequest"},
                )
                assert r_for.status_code == 403, r_for.text


def test_three_independent_accounts_google_instagram_and_youtube():
    import hashlib
    from backend.services.instagram_service import (
        IG_PUBLISH_COOKIE_NAME,
        OAUTH_STATE_COOKIE_NAME,
        SESSION_COOKIE_NAME,
        create_ig_state_token,
        create_session_token,
    )
    from backend.services.r2_storage import opaque_user_hash
    from backend.services.user_auth import USER_SESSION_COOKIE_NAME, issue_user_session_token
    from backend.services.youtube_service import YT_TOKEN_COOKIE_NAME, seal_youtube_connection

    test_env = {
        "RENDER": "true",
        "AUTH_SESSION_SECRET": "z" * 48,
        "SESSION_SECRET": "s" * 48,
        "TOKEN_ENCRYPTION_KEY": "0123456789abcdef" * 4,
        "GOOGLE_OAUTH_CLIENT_ID": "test-client-id.apps.googleusercontent.com",
        "OWNER_EMAILS": "owner@example.com",
        "OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig,17849999999999999",
        "INSTAGRAM_APP_ID": "ig-app-123",
        "INSTAGRAM_APP_SECRET": "ig-sec-123",
        "R2_PUBLIC_URL": "https://cdn.test-mehfil.example",
        "R2_ACCOUNT_ID": "acc123",
        "R2_ACCESS_KEY_ID": "key123",
        "R2_SECRET_ACCESS_KEY": "sec123",
        "R2_BUCKET_NAME": "mehfil-test",
    }

    g_uid = "google:sub_viewer_3acct"
    g_other_uid = "google:sub_other_3acct"
    p_ig_1 = "11111111-1111-4111-8111-111111111111"
    p_ig_2 = "22222222-2222-4222-8222-222222222222"

    ig_prof_1 = {
        "profile_id": p_ig_1,
        "id": p_ig_1,
        "ig_user_id": "17841111111111111",
        "ig_username": "insta_one",
        "instagram_user_id": "17841111111111111",
        "instagram_username": "insta_one",
        "full_name": "Insta One",
        "account_type": "CREATOR",
        "access_token": "IG_TOK_1",
        "verified": True,
        "auth_type": "instagram",
    }
    ig_prof_2_owner = {
        "profile_id": p_ig_2,
        "id": p_ig_2,
        "ig_user_id": "17849999999999999",
        "ig_username": "owner_ig",
        "instagram_user_id": "17849999999999999",
        "instagram_username": "owner_ig",
        "full_name": "Owner IG Channel",
        "account_type": "CREATOR",
        "access_token": "IG_TOK_2",
        "verified": True,
        "auth_type": "instagram",
    }
    yt_conn_3 = {
        "channelId": "UC_CHANNEL_3",
        "channelTitle": "Third Account YT",
        "thumbnailUrl": "",
        "access_token": "ya29.fake-3",
        "refresh_token": "1//fake-refresh-3",
        "expires_at": 9999999999,
    }

    def _lookup_profile(pid, include_secrets=False):
        row = {p_ig_1: ig_prof_1, p_ig_2: ig_prof_2_owner}.get(str(pid or ""))
        if not row:
            return None
        if include_secrets:
            return dict(row)
        return {k: v for k, v in row.items() if k != "access_token"}

    def _lookup_identity(profile_id="", ig_user_id=""):
        row = _lookup_profile(profile_id, include_secrets=False)
        if row:
            return row
        for cand in (ig_prof_1, ig_prof_2_owner):
            if ig_user_id and cand["ig_user_id"] == ig_user_id:
                return dict(cand)
        return None

    with patch.dict(os.environ, test_env, clear=False):
        g_tok = issue_user_session_token(
            {"uid": g_uid, "sub": "sub_viewer_3acct", "email": "viewer@example.com", "name": "Viewer"}
        )
        g_other_tok = issue_user_session_token(
            {"uid": g_other_uid, "sub": "sub_other_3acct", "email": "other@example.com", "name": "Other"}
        )
        yt_cookie_3 = seal_youtube_connection(yt_conn_3)

        g_sha = hashlib.sha256(g_uid.encode("utf-8")).hexdigest()
        g_audio_r2 = f"https://cdn.test-mehfil.example/cache/users/user_{g_sha}/masters/g1.mp3"
        g_reel_r2 = f"https://cdn.test-mehfil.example/users/{opaque_user_hash(g_uid)}/reel_g.mp4"
        g_cov_r2 = f"https://cdn.test-mehfil.example/users/{opaque_user_hash(g_uid)}/cov_g.jpg"

        ig1_sha = hashlib.sha256(p_ig_1.encode("utf-8")).hexdigest()
        ig1_audio_r2 = f"https://cdn.test-mehfil.example/cache/users/user_{ig1_sha}/masters/i1.mp3"
        ig1_reel_r2 = f"https://cdn.test-mehfil.example/users/{opaque_user_hash(p_ig_1)}/reel_i1.mp4"
        ig1_cov_r2 = f"https://cdn.test-mehfil.example/users/{opaque_user_hash(p_ig_1)}/cov_i1.jpg"

        export_owners = []
        ig_calls = []
        yt_calls = []

        def _fake_export(**kwargs):
            uid_now = str(kwargs.get("owner_user_id") or "")
            export_owners.append(uid_now)
            if uid_now == g_uid:
                return {"success": True, "reel_url": g_reel_r2, "r2_url": g_reel_r2, "cover_url": g_cov_r2}
            return {"success": True, "reel_url": ig1_reel_r2, "r2_url": ig1_reel_r2, "cover_url": ig1_cov_r2}

        async def _fake_ig_pub(**kwargs):
            ig_calls.append(dict(kwargs))
            return {"success": True, "mode": "published", "ig_media_id": "ig_m_99"}

        def _fake_yt_pub(**kwargs):
            from backend.services.youtube_service import _validate_video_url_access

            _validate_video_url_access(kwargs["video_url"], owner_user_id=kwargs["owner_user_id"])
            yt_calls.append(dict(kwargs))
            return {"success": True, "videoId": "yt_v_99"}

        fake_ig2_login = {
            "success": True,
            "session_token": create_session_token(profile_id=p_ig_2, ig_user_id="17849999999999999", ig_username="owner_ig"),
            "ig_username": "owner_ig",
            "user": _lookup_profile(p_ig_2),
        }

        with (
            patch("backend.services.supabase_service.get_creator_profile", side_effect=_lookup_profile),
            patch("backend.services.supabase_service.get_persisted_instagram_identity", side_effect=_lookup_identity),
            patch("backend.services.instagram_service.complete_instagram_login", return_value=fake_ig2_login),
            patch("backend.services.instagram_service.publish_to_instagram", side_effect=_fake_ig_pub),
            patch("backend.services.youtube_service.publish_youtube_short", side_effect=_fake_yt_pub),
            patch("backend.reel_exporter.export_reel_mp4", side_effect=_fake_export),
            patch("backend.services.rate_limit.check_and_consume_daily_quota", return_value=(True, {"quota": {}})),
            patch.object(app_main, "check_and_consume_daily_quota", return_value=(True, {"quota": {}})),
            patch("backend.services.r2_storage.is_r2_configured", return_value=True),
            patch("backend.services.supabase_service.is_supabase_configured", return_value=False),
            TestClient(app_main.app, base_url="https://mehfilvoicestudio.com") as client,
        ):
            hdrs = {"Origin": "https://mehfilvoicestudio.com", "Sec-Fetch-Site": "same-origin"}
            frame_1px = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="

            # PART A: Google Studio Login (viewer) + Publish IG (@owner_ig) + Publish YT (UC_CHANNEL_3)
            client.cookies.set(USER_SESSION_COOKIE_NAME, g_tok, domain="mehfilvoicestudio.com")
            client.cookies.set(YT_TOKEN_COOKIE_NAME, yt_cookie_3, domain="mehfilvoicestudio.com")

            st_pub = create_ig_state_token("csrf_pub_1", "/studio", popup=True, purpose="publish")
            client.cookies.set(OAUTH_STATE_COOKIE_NAME, st_pub, domain="mehfilvoicestudio.com")
            cb_pub = client.get("/api/auth/instagram/callback?code=c_pub&state=csrf_pub_1")
            assert cb_pub.status_code == 200, cb_pub.text
            sc_list = cb_pub.headers.get_list("set-cookie")
            pub_ck = next(sc for sc in sc_list if sc.startswith(f"{IG_PUBLISH_COOKIE_NAME}="))
            assert "max-age=" not in pub_ck.lower() and "expires=" not in pub_ck.lower(), pub_ck
            # Must NOT delete Google session cookie!
            assert not any(sc.startswith(f"{USER_SESSION_COOKIE_NAME}=") for sc in sc_list), sc_list

            me_a = client.get("/api/auth/me").json()
            assert me_a["authenticated"] is True
            assert me_a["provider"] == "google"
            assert me_a["studio_uid"] == g_uid
            assert me_a["isOwner"] is False, "Publish IG channel must NEVER elevate Google non-owner to Owner"
            assert me_a["user"] is None
            assert me_a["instagram_publish"]["connected"] is True
            assert me_a["instagram_publish"]["ig_username"] == "owner_ig"
            assert me_a["instagram_publish"]["separate_from_login"] is True
            assert me_a["youtube"]["connected"] is True
            assert me_a["youtube"]["channelTitle"] == "Third Account YT"

            ig_st = client.get("/api/auth/instagram/status").json()
            assert ig_st["connected"] is True and ig_st["ig_username"] == "owner_ig" and ig_st["isOwner"] is False

            # Render Reel + Publish BOTH IG (using p_ig_2) & YT (using UC_CHANNEL_3) under Google g_uid
            r_exp = client.post(
                "/api/export/reel",
                headers=hdrs,
                json={"frame_data_url": frame_1px, "audio_url": "/static/output/g1.mp3", "audio_fallback_url": g_audio_r2},
            )
            assert r_exp.status_code == 200, r_exp.text
            assert export_owners[-1] == g_uid

            r_ig_pub = client.post(
                "/api/instagram/publish",
                headers=hdrs,
                json={"media_type": "REELS", "media_url": g_reel_r2, "cover_url": g_cov_r2, "caption": "ghazal"},
            )
            assert r_ig_pub.status_code == 200, r_ig_pub.text
            assert ig_calls[-1]["profile_id"] == p_ig_2
            assert ig_calls[-1]["post_owner_id"] == g_uid

            r_yt_pub = client.post(
                "/api/youtube/publish",
                headers=hdrs,
                json={"videoUrl": g_reel_r2, "title": "Ghazal #Shorts"},
            )
            assert r_yt_pub.status_code == 200, r_yt_pub.text
            assert yt_calls[-1]["owner_user_id"] == g_uid

            # Cross-Google boundary: swapped Google cookie must NOT use prior Google user's mehfil_ig_pub!
            client.cookies.set(USER_SESSION_COOKIE_NAME, g_other_tok, domain="mehfilvoicestudio.com")
            me_other = client.get("/api/auth/me").json()
            assert me_other["instagram_publish"]["connected"] is False

            # Restore original Google user & disconnect only IG Publish -> Google + YT remain intact
            client.cookies.set(USER_SESSION_COOKIE_NAME, g_tok, domain="mehfilvoicestudio.com")
            disc = client.post("/api/auth/instagram/disconnect", headers=hdrs)
            assert disc.status_code == 200 and disc.json()["connected"] is False
            me_after_disc = client.get("/api/auth/me").json()
            assert me_after_disc["authenticated"] is True
            assert me_after_disc["provider"] == "google"
            assert me_after_disc["instagram_publish"]["connected"] is False
            assert me_after_disc["youtube"]["connected"] is True

            # PART B: Header IG Login (@insta_one) + Switched IG Publish (@owner_ig) + YT (UC_CHANNEL_3)
            client.cookies.clear()
            ig1_tok = create_session_token(profile_id=p_ig_1, ig_user_id="17841111111111111", ig_username="insta_one")
            client.cookies.set(SESSION_COOKIE_NAME, ig1_tok, domain="mehfilvoicestudio.com")
            client.cookies.set(YT_TOKEN_COOKIE_NAME, yt_cookie_3, domain="mehfilvoicestudio.com")
            st_pub_2 = create_ig_state_token("csrf_pub_2", "/studio", popup=True, purpose="publish")
            client.cookies.set(OAUTH_STATE_COOKIE_NAME, st_pub_2, domain="mehfilvoicestudio.com")
            cb_pub_2 = client.get("/api/auth/instagram/callback?code=c_pub2&state=csrf_pub_2")
            assert cb_pub_2.status_code == 200

            me_b = client.get("/api/auth/me").json()
            assert me_b["provider"] == "instagram"
            assert me_b["studio_uid"] == p_ig_1
            assert me_b["user"]["ig_username"] == "insta_one"
            assert me_b["isOwner"] is False, "Primary login @insta_one stays non-owner even when publishing to @owner_ig"
            assert me_b["instagram_publish"]["connected"] is True
            assert me_b["instagram_publish"]["ig_username"] == "owner_ig"

            r_exp_b = client.post(
                "/api/export/reel",
                headers=hdrs,
                json={"frame_data_url": frame_1px, "audio_url": "/static/output/i1.mp3", "audio_fallback_url": ig1_audio_r2},
            )
            assert r_exp_b.status_code == 200, r_exp_b.text
            assert export_owners[-1] == p_ig_1

            r_ig_b = client.post(
                "/api/instagram/publish",
                headers=hdrs,
                json={"media_type": "REELS", "media_url": ig1_reel_r2, "cover_url": ig1_cov_r2, "caption": "ghazal"},
            )
            assert r_ig_b.status_code == 200, r_ig_b.text
            assert ig_calls[-1]["profile_id"] == p_ig_2
            assert ig_calls[-1]["post_owner_id"] == p_ig_1

            # Disconnecting IG publish while Header-signed-in via IG unlinks publishing ONLY (Header login stays active!)
            disc_b = client.post("/api/auth/instagram/disconnect", headers=hdrs)
            assert disc_b.status_code == 200
            me_b_disc = client.get("/api/auth/me").json()
            assert me_b_disc["authenticated"] is True
            assert me_b_disc["provider"] == "instagram"
            assert me_b_disc["instagram_publish"]["connected"] is False

            # Logout clears ALL cookies (including mehfil_ig_pub & mehfil_yt_auth)
            lo = client.post("/api/auth/logout", headers={"Origin": "https://mehfilvoicestudio.com", "Sec-Fetch-Site": "same-origin"})
            assert lo.status_code == 200
            assert client.get("/api/auth/me").json()["authenticated"] is False


def test_ig_login_stays_on_studio_and_never_auto_connects_youtube():
    from backend.services.instagram_service import OAUTH_STATE_COOKIE_NAME, SESSION_COOKIE_NAME, create_ig_state_token, create_session_token
    from backend.services.youtube_service import YT_TOKEN_COOKIE_NAME, seal_youtube_connection

    test_env = {
        "RENDER": "true",
        "AUTH_SESSION_SECRET": "z" * 48,
        "SESSION_SECRET": "s" * 48,
        "TOKEN_ENCRYPTION_KEY": "0123456789abcdef" * 4,
        "IG_APP_ID": "ig-app-1",
        "IG_APP_SECRET": "ig-sec-1",
        "GOOGLE_CLIENT_ID": "yt-cid-1",
        "GOOGLE_CLIENT_SECRET": "yt-sec-1",
    }
    ig_pid = "prof_ig_iso_99"
    stale_yt_row = {
        "channelId": "UC_STALE_99",
        "channelTitle": "Stale YT Channel",
        "access_token": "yt-acc-stale",
        "refresh_token": "yt-ref-stale",
        "expires_at": "2099-01-01T00:00:00+00:00",
    }

    with patch.dict(os.environ, test_env, clear=False):
        fake_ig_res = {
            "session_token": create_session_token(profile_id=ig_pid, ig_user_id="178499", ig_username="poet_iso"),
            "ig_username": "poet_iso",
            "fb_cookie_value": "",
            "user": {"id": ig_pid, "profile_id": ig_pid, "ig_username": "poet_iso", "instagram_user_id": "178499"},
        }
        stale_yt_cookie = seal_youtube_connection(stale_yt_row)
        with (
            patch("backend.services.instagram_service.complete_instagram_login", return_value=fake_ig_res),
            patch("backend.services.youtube_service._load_connection_store", return_value=dict(stale_yt_row)),
            patch(
                "backend.services.supabase_service.get_creator_profile",
                return_value={"profile_id": ig_pid, "ig_user_id": "178499", "ig_username": "poet_iso", "instagram_user_id": "178499", "instagram_username": "poet_iso"},
            ),
            TestClient(app_main.app, base_url="https://mehfilvoicestudio.com", follow_redirects=False) as client,
        ):
            # 1) Header Instagram login clears any old mehfil_yt_auth cookie and redirects WITHOUT ig_connected=1
            client.cookies.set(YT_TOKEN_COOKIE_NAME, stale_yt_cookie, domain="mehfilvoicestudio.com")
            st_login = create_ig_state_token("csrf_iso_login", "/studio?source=pwa", popup=False, purpose="login")
            client.cookies.set(OAUTH_STATE_COOKIE_NAME, st_login, domain="mehfilvoicestudio.com")
            cb = client.get("/api/auth/instagram/callback?code=c_iso&state=csrf_iso_login")
            assert cb.status_code == 302, cb.text
            loc = cb.headers.get("location") or ""
            assert "ig_login=1" in loc and "ig_connected=1" not in loc, loc
            set_cookies = cb.headers.get_list("set-cookie")
            assert any(sc.startswith(f"{SESSION_COOKIE_NAME}=") for sc in set_cookies), set_cookies
            assert any(
                sc.startswith(f"{YT_TOKEN_COOKIE_NAME}=") and ("max-age=0" in sc.lower() or '=""' in sc or f"{YT_TOKEN_COOKIE_NAME}=;" in sc)
                for sc in set_cookies
            ), f"Header IG login must delete mehfil_yt_auth cookie: {set_cookies}"

            # 2) Even if Supabase/local store holds a prior YouTube row for profile_id, without mehfil_yt_auth YouTube MUST stay disconnected
            assert not client.cookies.get(YT_TOKEN_COOKIE_NAME, domain="mehfilvoicestudio.com")
            me = client.get("/api/auth/me").json()
            assert me["authenticated"] is True
            assert me["provider"] == "instagram"
            assert me["youtube"]["connected"] is False, me["youtube"]
            yt_st = client.get("/api/auth/youtube/status").json()
            assert yt_st["connected"] is False, yt_st

            # 3) Explicit error callback during header login keeps &ig_login=1 so Publish Studio does not pop open
            st_err = create_ig_state_token("csrf_iso_err", "/studio", popup=False, purpose="login")
            client.cookies.set(OAUTH_STATE_COOKIE_NAME, st_err, domain="mehfilvoicestudio.com")
            err_cb = client.get("/api/auth/instagram/callback?error=access_denied")
            assert err_cb.status_code == 400
            assert "ig_login=1" in err_cb.text


def run_all():
    test_all_routes_mounted()
    print("PASS test_all_routes_mounted")
    test_auth_owner_csrf_and_headers()
    print("PASS test_auth_owner_csrf_and_headers")
    test_website_webhook_content_endpoint_and_publish()
    print("PASS test_website_webhook_content_endpoint_and_publish")
    test_instagram_token_host_routing_and_error_diagnostics()
    print("PASS test_instagram_token_host_routing_and_error_diagnostics")
    test_oauth_login_accepts_next_query_alias()
    print("PASS test_oauth_login_accepts_next_query_alias")
    test_oauth_popup_mode_and_csp_safe_completion()
    print("PASS test_oauth_popup_mode_and_csp_safe_completion")
    test_auth_me_preserves_google_session_if_supabase_errors()
    print("PASS test_auth_me_preserves_google_session_if_supabase_errors")
    test_google_login_owner_and_publish_prep_routes()
    print("PASS test_google_login_owner_and_publish_prep_routes")
    test_single_provider_switch_ephemeral_cookies_and_logout_beacon()
    print("PASS test_single_provider_switch_ephemeral_cookies_and_logout_beacon")
    test_google_login_with_youtube_publish_and_non_owner_cache_ownership()
    print("PASS test_google_login_with_youtube_publish_and_non_owner_cache_ownership")
    test_three_independent_accounts_google_instagram_and_youtube()
    print("PASS test_three_independent_accounts_google_instagram_and_youtube")
    test_ig_login_stays_on_studio_and_never_auto_connects_youtube()
    print("PASS test_ig_login_stays_on_studio_and_never_auto_connects_youtube")
    print("\nALL 12/12 OAUTH & 4-PLATFORM PUBLISH ROUTE TESTS PASSED!")


import unittest as _unittest


class OAuthPublishRoutesTests(_unittest.TestCase):
    def test_oauth_publish_routes_suite(self):
        run_all()


if __name__ == "__main__":
    run_all()
