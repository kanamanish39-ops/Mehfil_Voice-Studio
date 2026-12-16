"""
Verification suite for 100% Free Access + "Sign in with Instagram" (Instagram Login),
Supabase Postgres migration & RLS protection, Fair-Use Rate Limiting (50 TTS / 15 Renders),
Cloudflare R2 staging + optional badge toggle, Unified Graph Publishing, and Meta Compliance.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import os
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

import main
from backend.services import (
    instagram_service,
    poetry_studio,
    r2_storage,
    rate_limit,
    supabase_service,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _make_sample_png_data_url(width: int = 1080, height: int = 1350, color=(250, 246, 238)) -> str:
    img = Image.new("RGB", (width, height), color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def _build_signed_request(payload: dict, secret: str) -> str:
    payload_bytes = json.dumps({"algorithm": "HMAC-SHA256", **payload}, separators=(",", ":")).encode("utf-8")
    enc_payload = base64.urlsafe_b64encode(payload_bytes).rstrip(b"=").decode("ascii")
    sig = hmac.new(secret.encode("utf-8"), enc_payload.encode("ascii"), hashlib.sha256).digest()
    enc_sig = base64.urlsafe_b64encode(sig).rstrip(b"=").decode("ascii")
    return f"{enc_sig}.{enc_payload}"


class _MockResp:
    def __init__(self, status_code: int, data: dict):
        self.status_code = status_code
        self._data = data
        self.content = json.dumps(data).encode("utf-8")
        self.text = json.dumps(data)

    def json(self):
        return self._data


class TestFreeInstagramStudio(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self._tmp_path = Path(self._tmp_dir.name)
        self._orig_store_path = supabase_service._LOCAL_STORE_PATH
        supabase_service._LOCAL_STORE_PATH = self._tmp_path / "saas_local_store.json"
        self.client = TestClient(main.app)

    def tearDown(self) -> None:
        supabase_service._LOCAL_STORE_PATH = self._orig_store_path
        self._tmp_dir.cleanup()

    def test_schema_and_migration_remove_payments_and_lock_rls(self):
        migration_sql = (REPO_ROOT / "supabase" / "migrations" / "free_instagram_auth.sql").read_text(encoding="utf-8")
        schema_sql = (REPO_ROOT / "supabase" / "schema.sql").read_text(encoding="utf-8")

        for token in (
            "DROP TABLE IF EXISTS public.transactions CASCADE",
            "DROP FUNCTION IF EXISTS public.deduct_credit",
            "DROP FUNCTION IF EXISTS public.apply_payment_credit",
            "ADD COLUMN IF NOT EXISTS ig_user_id TEXT",
            "ADD COLUMN IF NOT EXISTS daily_render_count INTEGER NOT NULL DEFAULT 0",
            "CREATE OR REPLACE FUNCTION public.consume_daily_quota",
            "REVOKE ALL ON public.profiles, public.posts FROM PUBLIC, anon, authenticated",
            "GRANT SELECT, INSERT, UPDATE, DELETE ON public.profiles, public.posts TO service_role",
        ):
            self.assertIn(token, migration_sql, f"Missing migration SQL construct: {token}")

        for token in (
            "ig_user_id TEXT UNIQUE NOT NULL",
            "ig_username TEXT NOT NULL",
            "access_token TEXT",
            "daily_render_count INTEGER NOT NULL DEFAULT 0",
            "consume_daily_quota",
            "REVOKE ALL ON public.profiles, public.posts FROM PUBLIC, anon, authenticated",
        ):
            self.assertIn(token, schema_sql, f"Missing schema SQL construct: {token}")
        self.assertNotIn("public.transactions", schema_sql)
        self.assertNotIn("deduct_credit", schema_sql)

    def test_payment_routes_removed_and_zero_paywalls_in_code_and_ui(self):
        self.assertFalse((REPO_ROOT / "backend" / "services" / "payments_service.py").exists())
        for dead_route in (
            ("POST", "/api/payments/razorpay/order", {"package_id": "pro_inr"}),
            ("POST", "/api/payments/razorpay/verify", {}),
            ("POST", "/api/payments/dodo/checkout", {"package_id": "pro_usd"}),
            ("GET", "/api/wallet", None),
            ("POST", "/api/wallet/demo-plan", {"plan": "pro"}),
            ("POST", "/api/auth/signup", {"email": "a@b.com", "password": "123"}),
            ("POST", "/api/auth/login", {"email": "a@b.com", "password": "123"}),
        ):
            method, path, payload = dead_route
            resp = self.client.post(path, json=payload) if method == "POST" else self.client.get(path)
            self.assertEqual(resp.status_code, 404, f"Removed route still responded on {path}: {resp.status_code}")

        html = (REPO_ROOT / "static" / "index.html").read_text(encoding="utf-8")
        js = (REPO_ROOT / "static" / "saas_studio.js").read_text(encoding="utf-8")
        main_py = (REPO_ROOT / "main.py").read_text(encoding="utf-8")
        env_ex = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
        for forbidden in ("razorpay", "dodo", "deduct_credit", "headerCreditPill", "accountBillingDialog"):
            self.assertNotIn(forbidden.lower(), html.lower(), f"{forbidden} leaked in index.html")
            self.assertNotIn(forbidden.lower(), js.lower(), f"{forbidden} leaked in saas_studio.js")
            self.assertNotIn(forbidden.lower(), main_py.lower(), f"{forbidden} leaked in main.py")
            self.assertNotIn(forbidden.lower(), env_ex.lower(), f"{forbidden} leaked in .env.example")

    def test_instagram_login_csrf_callback_me_token_isolation_and_logout(self):
        with patch.dict(
            os.environ,
            {
                "VERCEL": "1",
                "INSTAGRAM_APP_ID": "ig_app_123",
                "INSTAGRAM_APP_SECRET": "ig_secret_abc",
                "INSTAGRAM_REDIRECT_URI": "https://mehfilvoicestudio.com/api/auth/instagram/callback",
                "SESSION_SECRET": "session_secret_test_0123456789abcdef",
                "SUPABASE_URL": "",
                "SUPABASE_SERVICE_ROLE_KEY": "",
            },
            clear=False,
        ):
            # Unauthenticated user is blocked from gated publish/export/synthesis when IG OAuth is configured
            unauth_pub = self.client.post("/api/instagram/publish", json={"media_type": "CARD", "caption": "hi"})
            self.assertEqual(unauth_pub.status_code, 401)
            unauth_synth = self.client.post("/api/tts/synthesize", json={"script": "ज़िंदगी एक ग़ज़ल है"})
            self.assertEqual(unauth_synth.status_code, 401)

            # /login generates CSRF state cookie + redirects to www.instagram.com/oauth/authorize
            login_resp = self.client.get("/api/auth/instagram/login", follow_redirects=False)
            self.assertEqual(login_resp.status_code, 302)
            self.assertEqual(
                login_resp.headers.get("cache-control"),
                "no-store, no-cache, must-revalidate, private",
            )
            loc = login_resp.headers["location"]
            self.assertTrue(loc.startswith("https://www.instagram.com/oauth/authorize?"))
            self.assertIn("instagram_business_basic%2Cinstagram_business_content_publish", loc)
            state = loc.split("state=")[1].split("&")[0]
            self.assertIn(instagram_service.OAUTH_STATE_COOKIE_NAME, login_resp.cookies)

            # Tampered / missing CSRF state must reject with 403
            bad_cb = self.client.get("/api/auth/instagram/callback?code=abc&state=wrong_state")
            self.assertEqual(bad_cb.status_code, 403)

            # Reflected XSS check in OAuth error response
            xss_cb = self.client.get(
                "/api/auth/instagram/callback?error=access_denied&error_description=<script>alert(1)</script>"
            )
            self.assertEqual(xss_cb.status_code, 400)
            self.assertNotIn("<script>alert(1)</script>", xss_cb.text)
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", xss_cb.text)
            self.assertIn("Creator or Business account", xss_cb.text)

            # Mock Meta token exchange + long-lived exchange + /v21.0/me
            def _fake_ig_post(url, data=None, **kwargs):
                if url == instagram_service.IG_SHORT_TOKEN_URL:
                    return _MockResp(200, {"access_token": "SHORT_IG_TOK", "user_id": "17841400999"})
                return _MockResp(200, {})

            def _fake_ig_get(url, params=None, **kwargs):
                if url == f"{instagram_service.IG_GRAPH_BASE}/access_token":
                    self.assertEqual(params.get("grant_type"), "ig_exchange_token")
                    return _MockResp(200, {"access_token": "LONG_60D_IG_SECRET_TOKEN", "expires_in": 5184000})
                if url.endswith("/me"):
                    return _MockResp(200, {
                        "user_id": "17841400999",
                        "username": "mehfil_shayar",
                        "name": "Mehfil Shayar",
                        "account_type": "MEDIA_CREATOR",
                        "profile_picture_url": "https://cdn.example.com/avatar.jpg",
                    })
                return _MockResp(200, {})

            with patch("backend.services.instagram_service.requests.post", side_effect=_fake_ig_post), \
                 patch("backend.services.instagram_service.requests.get", side_effect=_fake_ig_get):
                cb = self.client.get(
                    f"/api/auth/instagram/callback?code=auth_code_1&state={state}",
                    follow_redirects=False,
                )
            self.assertEqual(cb.status_code, 302)
            self.assertTrue(cb.headers["location"].endswith("/?ig_login=1"))
            session_cookie = cb.cookies.get(instagram_service.SESSION_COOKIE_NAME)
            self.assertTrue(session_cookie)
            # Cookie payload must NEVER store access_token
            self.assertNotIn("LONG_60D_IG_SECRET_TOKEN", session_cookie)
            parsed_sess = instagram_service.verify_session_token(session_cookie)
            self.assertEqual(parsed_sess["ig_username"], "mehfil_shayar")
            self.assertNotIn("access_token", parsed_sess)

            # /api/auth/me returns public profile + quota and NEVER leaks access_token
            me = self.client.get("/api/auth/me")
            self.assertEqual(me.status_code, 200)
            me_json = me.json()
            self.assertTrue(me_json["authenticated"])
            self.assertEqual(me_json["user"]["ig_username"], "mehfil_shayar")
            self.assertEqual(me_json["daily_usage"]["tts_limit"], 50)
            self.assertEqual(me_json["daily_usage"]["render_limit"], 15)
            self.assertNotIn("access_token", me.text)
            self.assertNotIn("LONG_60D_IG_SECRET_TOKEN", me.text)

            # Logout clears cookie & ends session
            lo = self.client.post("/api/auth/logout")
            self.assertEqual(lo.status_code, 200)
            me_after = self.client.get("/api/auth/me").json()
            self.assertFalse(me_after["authenticated"])
            self.assertIsNone(me_after["user"])

    def test_auto_token_refresh_unified_publish_and_toggleable_badge(self):
        # Verify optional attribution badge toggles cleanly
        raw_url = _make_sample_png_data_url(1080, 1350, color=(250, 246, 238))
        raw_bytes = r2_storage.decode_image_data_url(raw_url)
        badge_on, _, _ = r2_storage.prepare_branded_card_image(raw_bytes, aspect_ratio="4:5", apply_watermark=True)
        badge_off, _, _ = r2_storage.prepare_branded_card_image(raw_bytes, aspect_ratio="4:5", apply_watermark=False)
        self.assertNotEqual(badge_on, badge_off)

        with patch.dict(
            os.environ,
            {
                "INSTAGRAM_APP_ID": "ig_app_123",
                "INSTAGRAM_APP_SECRET": "ig_secret_abc",
                "SESSION_SECRET": "session_secret_test_0123456789abcdef",
                "R2_ACCOUNT_ID": "acct123",
                "R2_ACCESS_KEY_ID": "key123",
                "R2_SECRET_ACCESS_KEY": "sec456",
                "R2_BUCKET_NAME": "mehfil-media",
                "R2_PUBLIC_URL": "https://media.mehfilvoicestudio.com",
                "SUPABASE_URL": "",
                "SUPABASE_SERVICE_ROLE_KEY": "",
            },
            clear=False,
        ):
            # Seed a creator whose 60-day token expires in 4 days (within 10-day refresh window)
            soon_exp = (datetime.now(timezone.utc) + timedelta(days=4)).isoformat()
            saved = supabase_service.upsert_instagram_creator(
                ig_user_id="17841400888",
                ig_username="mehfilvoicestudio",
                full_name="Mehfil Official",
                account_type="BUSINESS",
                access_token="EXPIRING_SOON_TOK",
                token_expires_at=soon_exp,
            )
            sess_tok = instagram_service.create_session_token(
                profile_id=saved["id"],
                ig_user_id="17841400888",
                ig_username="mehfilvoicestudio",
            )
            self.client.cookies.set(instagram_service.SESSION_COOKIE_NAME, sess_tok)

            # Reject arbitrary third-party media_url (SSRF protection)
            ssrf = self.client.post(
                "/api/instagram/publish",
                json={"media_type": "CARD", "media_url": "https://evil.example.com/x.jpg", "caption": "test"},
            )
            self.assertEqual(ssrf.status_code, 400)

            observed_calls = []

            def _fake_ig_get(url, params=None, headers=None, **kwargs):
                observed_calls.append(("GET", url, params, headers))
                if url == f"{instagram_service.IG_GRAPH_BASE}/refresh_access_token":
                    return _MockResp(200, {"access_token": "REFRESHED_60D_TOK", "expires_in": 5184000})
                if (params or {}).get("fields") == "status_code,status":
                    self.assertEqual((headers or {}).get("Authorization"), "Bearer REFRESHED_60D_TOK")
                    return _MockResp(200, {"status_code": "FINISHED"})
                if (params or {}).get("fields") == "id,permalink":
                    return _MockResp(200, {"id": "ig_media_999", "permalink": "https://www.instagram.com/p/MEHFILFREE/"})
                return _MockResp(200, {})

            def _fake_ig_post(url, data=None, headers=None, **kwargs):
                observed_calls.append(("POST", url, data, headers))
                self.assertEqual((headers or {}).get("Authorization"), "Bearer REFRESHED_60D_TOK")
                if url.endswith("/17841400888/media"):
                    return _MockResp(200, {"id": "creation_777"})
                if url.endswith("/17841400888/media_publish"):
                    return _MockResp(200, {"id": "ig_media_999"})
                return _MockResp(200, {})

            with patch("backend.services.instagram_service.requests.get", side_effect=_fake_ig_get), \
                 patch("backend.services.instagram_service.requests.post", side_effect=_fake_ig_post), \
                 patch("backend.services.r2_storage.requests.put", return_value=_MockResp(200, {})):
                pub = self.client.post(
                    "/api/instagram/publish",
                    json={
                        "media_type": "CARD",
                        "aspect_ratio": "4:5",
                        "frame_data_url": raw_url,
                        "caption": "ख़ामोशी में ग़ज़ल",
                        "hashtags": "#mehfilvoicestudio",
                        "show_brand_badge": False,
                    },
                )
            self.assertEqual(pub.status_code, 200)
            pjson = pub.json()
            self.assertEqual(pjson["status"], "published")
            self.assertEqual(pjson["permalink"], "https://www.instagram.com/p/MEHFILFREE/")
            self.assertTrue(pjson["free_tier"])
            self.assertFalse(pjson["brand_badge_applied"])
            self.assertEqual(pjson["daily_usage"]["render_used"], 1)
            self.assertTrue(any(u == f"{instagram_service.IG_GRAPH_BASE}/refresh_access_token" for _, u, _, _ in observed_calls))

    def test_fair_use_daily_rate_limiter_50_tts_and_15_renders(self):
        with patch.dict(
            os.environ,
            {"SUPABASE_URL": "", "SUPABASE_SERVICE_ROLE_KEY": ""},
            clear=False,
        ):
            creator = supabase_service.upsert_instagram_creator(
                ig_user_id="quota_tester_1",
                ig_username="quota_shayar",
                access_token="tok",
            )
            pid = creator["id"]
            for _ in range(50):
                ok, info = rate_limit.check_and_consume_daily_quota(pid, "tts")
                self.assertTrue(ok)
            ok_51, info_51 = rate_limit.check_and_consume_daily_quota(pid, "tts")
            self.assertFalse(ok_51)
            self.assertEqual(info_51["quota"]["tts_remaining"], 0)
            self.assertIn("50", info_51["message"])

            for _ in range(15):
                ok, _ = rate_limit.check_and_consume_daily_quota(pid, "render")
                self.assertTrue(ok)
            ok_16, info_16 = rate_limit.check_and_consume_daily_quota(pid, "render")
            self.assertFalse(ok_16)
            self.assertEqual(info_16["quota"]["render_remaining"], 0)
            self.assertIn("15", info_16["message"])

    def test_meta_unified_login_config_id_flow_and_graph_facebook_publish(self):
        with patch.dict(
            os.environ,
            {
                "INSTAGRAM_APP_ID": "",
                "INSTAGRAM_APP_SECRET": "",
                "INSTAGRAM_REDIRECT_URI": "",
                "META_APP_ID": "2568283110247556",
                "META_APP_SECRET": "deadbeef1234567890abcdef12345678",
                "META_UNIFIED_CONFIG_ID": "1508098118078123",
                "META_REDIRECT_URI": "https://mehfilvoicestudio.com/api/auth/instagram/callback",
                "META_GRAPH_VERSION": "v27.0",
                "SESSION_SECRET": "session_secret_test_0123456789abcdef",
                "R2_ACCOUNT_ID": "acct123",
                "R2_ACCESS_KEY_ID": "key123",
                "R2_SECRET_ACCESS_KEY": "sec456",
                "R2_BUCKET_NAME": "mehfil-media",
                "R2_PUBLIC_URL": "https://media.mehfilvoicestudio.com",
                "SUPABASE_URL": "",
                "SUPABASE_SERVICE_ROLE_KEY": "",
            },
            clear=False,
        ):
            login_resp = self.client.get("/api/auth/instagram/login", follow_redirects=False)
            self.assertEqual(login_resp.status_code, 302)
            loc = login_resp.headers["location"]
            self.assertTrue(loc.startswith("https://www.facebook.com/v27.0/dialog/oauth?"))
            self.assertIn("client_id=2568283110247556", loc)
            self.assertIn("config_id=1508098118078123", loc)
            state = loc.split("state=")[1].split("&")[0]

            seen_urls = []

            def _fake_fb_get(url, params=None, headers=None, **kwargs):
                seen_urls.append(url)
                if url == "https://graph.facebook.com/v27.0/oauth/access_token":
                    return _MockResp(200, {"access_token": "EAA_BISU_UNIFIED_TOKEN"})
                if url == "https://graph.facebook.com/v27.0/me/assigned_instagram_accounts":
                    return _MockResp(200, {
                        "data": [{
                            "id": "17841400999",
                            "username": "mehfil_unified",
                            "name": "Mehfil Unified",
                            "profile_picture_url": "https://cdn.example.com/u.jpg",
                        }]
                    })
                if (params or {}).get("fields") == "status_code,status":
                    self.assertTrue(url.startswith("https://graph.facebook.com/v27.0/"))
                    return _MockResp(200, {"status_code": "FINISHED"})
                if (params or {}).get("fields") == "id,permalink":
                    return _MockResp(200, {"id": "ig_media_uni_1", "permalink": "https://www.instagram.com/p/UNIFIED1/"})
                return _MockResp(200, {})

            def _fake_fb_post(url, data=None, headers=None, **kwargs):
                seen_urls.append(url)
                if url == "https://graph.facebook.com/v27.0/17841400999/media":
                    return _MockResp(200, {"id": "creation_uni_1"})
                if url == "https://graph.facebook.com/v27.0/17841400999/media_publish":
                    return _MockResp(200, {"id": "ig_media_uni_1"})
                return _MockResp(200, {})

            with patch("backend.services.instagram_service.requests.get", side_effect=_fake_fb_get), \
                 patch("backend.services.instagram_service.requests.post", side_effect=_fake_fb_post), \
                 patch("backend.services.r2_storage.requests.put", return_value=_MockResp(200, {})):
                cb = self.client.get(f"/api/auth/instagram/callback?code=uni_code_1&state={state}", follow_redirects=False)
                self.assertEqual(cb.status_code, 302)
                self.assertTrue(cb.headers["location"].endswith("/?ig_login=1"))

                me = self.client.get("/api/auth/me").json()
                self.assertTrue(me["authenticated"])
                self.assertEqual(me["user"]["ig_username"], "mehfil_unified")
                self.assertNotIn("EAA_BISU_UNIFIED_TOKEN", json.dumps(me))

                pub = self.client.post(
                    "/api/instagram/publish",
                    json={
                        "media_type": "CARD",
                        "aspect_ratio": "4:5",
                        "frame_data_url": _make_sample_png_data_url(1080, 1350),
                        "caption": "Unified Login Test",
                    },
                )
                self.assertEqual(pub.status_code, 200)
                self.assertEqual(pub.json()["permalink"], "https://www.instagram.com/p/UNIFIED1/")
                self.assertIn("https://graph.facebook.com/v27.0/17841400999/media", seen_urls)

    def test_meta_compliance_pages_deauthorize_and_data_deletion(self):
        with patch.dict(
            os.environ,
            {
                "INSTAGRAM_APP_ID": "",
                "INSTAGRAM_APP_SECRET": "",
                "INSTAGRAM_REDIRECT_URI": "",
                "META_APP_ID": "meta_id_999",
                "META_APP_SECRET": "meta_sec_999",
                "META_REDIRECT_URI": "https://mehfilvoicestudio.com/api/auth/instagram/callback",
                "META_GRAPH_VERSION": "v27.0",
            },
            clear=False,
        ):
            cfg = instagram_service.get_instagram_public_config()
            self.assertTrue(cfg["configured"])
            self.assertEqual(cfg["redirect_uri"], "https://mehfilvoicestudio.com/api/auth/instagram/callback")
            self.assertEqual(cfg["graph_version"], "v27.0")
            self.assertEqual(instagram_service._ig_graph_versioned_base(), "https://graph.instagram.com/v27.0")

        p_resp = self.client.get("/privacy")
        t_resp = self.client.get("/terms")
        self.assertEqual(p_resp.status_code, 200)
        self.assertEqual(t_resp.status_code, 200)
        self.assertIn("instagram_business_content_publish", p_resp.text)
        self.assertIn("Free Forever", t_resp.text)

        with patch.dict(
            os.environ,
            {
                "INSTAGRAM_APP_ID": "ig_app_123",
                "INSTAGRAM_APP_SECRET": "ig_secret_abc",
                "SUPABASE_URL": "",
                "SUPABASE_SERVICE_ROLE_KEY": "",
            },
            clear=False,
        ):
            created = supabase_service.upsert_instagram_creator(
                ig_user_id="del_user_555",
                ig_username="del_poet",
                access_token="SECRET_TO_REVOKE",
            )
            supabase_service.save_post_record(
                user_id=created["id"],
                title="Test Post",
                script_text="ग़ज़ल",
                caption="cap",
                hashtags="#shayari",
                media_type="CARD",
                media_url="https://media.mehfilvoicestudio.com/x.jpg",
            )

            # Tampered signature rejected
            bad_deauth = self.client.post("/api/auth/instagram/deauthorize", data={"signed_request": "bad.payload"})
            self.assertEqual(bad_deauth.status_code, 403)

            sr = _build_signed_request({"user_id": "del_user_555"}, "ig_secret_abc")
            deauth = self.client.post("/api/auth/instagram/deauthorize", data={"signed_request": sr})
            self.assertEqual(deauth.status_code, 200)
            self.assertTrue(deauth.json()["revoked"])
            after_deauth = supabase_service.get_creator_by_ig_user_id("del_user_555", include_secrets=True)
            self.assertEqual(after_deauth["access_token"], "")

            del_res = self.client.post("/api/auth/instagram/data-deletion", data={"signed_request": sr})
            self.assertEqual(del_res.status_code, 200)
            djson = del_res.json()
            self.assertIn("confirmation_code", djson)
            self.assertIn(f"/data-deletion-status?code={djson['confirmation_code']}", djson["url"])
            self.assertIsNone(supabase_service.get_creator_by_ig_user_id("del_user_555", include_secrets=True))
            self.assertEqual(supabase_service.list_posts(created["id"]), [])

            status_page = self.client.get(f"/data-deletion-status?code={djson['confirmation_code']}")
            self.assertEqual(status_page.status_code, 200)
            self.assertIn(djson["confirmation_code"], status_page.text)

    def test_starter_kalam_library_caption_and_free_ui_hooks(self):
        res = self.client.get("/api/content/starter-scripts")
        self.assertEqual(res.status_code, 200)
        scripts = res.json()["scripts"]
        self.assertEqual(len(scripts), 5)

        html = (REPO_ROOT / "static" / "index.html").read_text(encoding="utf-8")
        js = (REPO_ROOT / "static" / "saas_studio.js").read_text(encoding="utf-8")
        for el_id in (
            "headerKalamBtn",
            "headerAuthPill",
            "creatorAccountDialog",
            "continueWithInstagramBtn",
            "brandCreditBadgeToggle",
            "starterKalamDialog",
            "cardRatioBtn-916",
            "cardRatioBtn-45",
            "toggleIgPublishDrawerBtn",
            "igPublishDrawer",
            "igPublishSubmitBtn",
        ):
            self.assertIn(f'id="{el_id}"', html)
        self.assertIn("Switch to professional account", html)
        self.assertIn("Free Forever", html)
        self.assertIn("/privacy", html)
        self.assertIn("/terms", html)
        self.assertIn("shouldIncludeBrandBadge", js)
        self.assertIn("startInstagramLogin", js)

        # Broadcast dock default prompt labels while preserving underlying default values
        self.assertIn('>Select Voice<', html)
        self.assertIn('>Select Emotion<', html)
        self.assertIn('>Select Mix<', html)
        self.assertIn('Default: Madhur', html)
        app_js = (REPO_ROOT / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn('let hasUserChosenVoice = false;', app_js)
        self.assertIn('let hasUserChosenEmotion = false;', app_js)
        self.assertIn('let hasUserChosenMix = false;', app_js)

        # Verify valid JavaScript syntax on edited scripts
        for js_name in ("app.js", "saas_studio.js", "script_studio.js", "ime_keyboard.js"):
            chk = subprocess.run(["node", "--check", str(REPO_ROOT / "static" / js_name)], capture_output=True, text=True)
            self.assertEqual(chk.returncode, 0, f"Syntax error in {js_name}: {chk.stderr}")

    def test_railway_container_config_health_caching_and_auth_enforcement(self):
        # Lightweight health endpoints + public CDN cache headers
        for h_path in ("/api/health", "/healthz"):
            h_res = self.client.get(h_path)
            self.assertEqual(h_res.status_code, 200)
            self.assertEqual(h_res.json().get("status"), "ok")
            self.assertEqual(
                h_res.headers.get("cache-control"),
                "public, s-maxage=3600, stale-while-revalidate=86400",
            )
            head_res = self.client.head(h_path)
            self.assertEqual(head_res.status_code, 200)
            self.assertEqual(
                head_res.headers.get("cache-control"),
                "public, s-maxage=3600, stale-while-revalidate=86400",
            )

        for pub_path in ("/api/voices", "/api/soundscapes", "/api/content/starter-scripts"):
            pub_res = self.client.get(pub_path)
            self.assertEqual(pub_res.status_code, 200)
            self.assertEqual(
                pub_res.headers.get("cache-control"),
                "public, s-maxage=3600, stale-while-revalidate=86400",
            )

        # Fail-closed no-store, private on HTML view & auth/session routes
        for priv_path in ("/", "/api/auth/me", "/api/posts"):
            priv_res = self.client.get(priv_path)
            self.assertEqual(priv_res.status_code, 200)
            self.assertEqual(
                priv_res.headers.get("cache-control"),
                "no-store, no-cache, must-revalidate, private",
            )

        js_res = self.client.get("/static/saas_studio.js?v=2.3", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(js_res.status_code, 200)
        self.assertEqual(
            js_res.headers.get("cache-control"),
            "public, max-age=31536000, s-maxage=31536000, immutable",
        )

        # Vercel config pinned to Mumbai (bom1) with extended 300s duration for Reel rendering & IG polling
        vercel_cfg = json.loads((REPO_ROOT / "vercel.json").read_text(encoding="utf-8"))
        self.assertEqual(vercel_cfg.get("regions"), ["bom1"])
        self.assertEqual(vercel_cfg.get("functions", {}).get("main.py", {}).get("maxDuration"), 300)

        # Hosted Railway container enforces Instagram auth just like Vercel
        with patch.dict(
            os.environ,
            {
                "VERCEL": "",
                "VERCEL_ENV": "",
                "RAILWAY_ENVIRONMENT": "production",
                "META_APP_ID": "2568283110247556",
                "META_APP_SECRET": "meta_secret_abc",
                "META_UNIFIED_CONFIG_ID": "1508098118078123",
                "SESSION_SECRET": "session_secret_test_0123456789abcdef",
            },
            clear=False,
        ):
            unauth_tts = self.client.post("/api/tts/synthesize", json={"script": "ज़िंदगी एक ग़ज़ल है"})
            self.assertEqual(unauth_tts.status_code, 401)

        # Docker & Railway files present and exclude secrets
        dockerignore = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8")
        self.assertIn(".env.local", dockerignore)
        self.assertIn("!.env.example", dockerignore)

        dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("--proxy-headers", dockerfile)

        railway_toml = (REPO_ROOT / "railway.toml").read_text(encoding="utf-8")
        self.assertIn('builder = "DOCKERFILE"', railway_toml)
        self.assertIn('healthcheckPath = "/api/health"', railway_toml)
        self.assertIn("sleepApplication = false", railway_toml)

        # Bundled voice cache loads cleanly without KeyError on retired personas
        from backend.voice_registry import load_voices_from_cache
        cached = load_voices_from_cache()
        self.assertIsNotNone(cached)
        self.assertGreater(len(cached.get("voices", [])), 5)

        # Every bundled BGM asset fits cleanly under Vercel's 4.5 MB function payload limit
        bgm_dir = REPO_ROOT / "assets" / "bgm"
        for mp3_file in bgm_dir.glob("*.mp3"):
            self.assertLess(
                mp3_file.stat().st_size,
                4_500_000,
                f"{mp3_file.name} exceeds 4.5 MB Vercel payload threshold ({mp3_file.stat().st_size} bytes)",
            )

        # Preview endpoint serves bounded snippet (<1 MB) with public CDN caching and supports HEAD
        bgm_prev = self.client.get("/api/soundscapes/preview?soundscape_id=sad-lofi")
        self.assertEqual(bgm_prev.status_code, 200)
        self.assertEqual(bgm_prev.headers.get("content-type"), "audio/mpeg")
        self.assertLess(len(bgm_prev.content), 1_000_000)
        self.assertEqual(
            bgm_prev.headers.get("cache-control"),
            "public, s-maxage=3600, stale-while-revalidate=86400",
        )
        bgm_head = self.client.head("/api/soundscapes/preview?soundscape_id=sad-lofi")
        self.assertEqual(bgm_head.status_code, 200)

    def test_cross_instance_r2_audio_staging_hydration_and_download(self):
        from backend import config as cfg
        from backend import reel_exporter
        from backend.services import instagram_service

        fake_mp3 = b"ID3\x04\x00\x00" + (b"\x55" * 2048)
        test_name = "9fa61f8a6750_test.mp3"
        local_mp3 = cfg.OUTPUT_STATIC_DIR / test_name
        local_mp3.unlink(missing_ok=True)
        (cfg.EXPORTS_DIR / test_name).unlink(missing_ok=True)

        class _BytesResp:
            def __init__(self, status_code: int, content: bytes = b""):
                self.status_code = status_code
                self.content = content
                self.headers = {"Content-Length": str(len(content))}

        with patch.dict(
            os.environ,
            {
                "VERCEL": "1",
                "R2_ACCOUNT_ID": "acct123",
                "R2_ACCESS_KEY_ID": "key123",
                "R2_SECRET_ACCESS_KEY": "sec456",
                "R2_BUCKET_NAME": "mehfil-media",
                "R2_PUBLIC_URL": "https://media.mehfilvoicestudio.com",
                "META_APP_ID": "2568283110247556",
                "META_APP_SECRET": "meta_secret_abc",
                "META_UNIFIED_CONFIG_ID": "1508098118078123",
                "SESSION_SECRET": "session_secret_test_0123456789abcdef",
                "SUPABASE_URL": "",
                "SUPABASE_SERVICE_ROLE_KEY": "",
            },
            clear=False,
        ):
            uid = "00000000-0000-4000-8000-000000000001"
            user_hash = r2_storage.opaque_user_hash(uid)
            called_urls = []

            def _fake_r2_get(url, **kwargs):
                called_urls.append(url)
                if url == f"https://media.mehfilvoicestudio.com/users/{user_hash}/{test_name}":
                    return _BytesResp(200, fake_mp3)
                return _BytesResp(404, b"")

            def _fake_r2_head(url, **kwargs):
                if url == f"https://media.mehfilvoicestudio.com/users/{user_hash}/{test_name}":
                    return _BytesResp(200, fake_mp3)
                return _BytesResp(404, b"")

            try:
                # 1. Cross-instance Reel export hydrates caller-owned MP3 cleanly from Cloudflare R2
                with patch("requests.get", side_effect=_fake_r2_get):
                    hydrated = reel_exporter._resolve_audio_path(
                        f"/static/output/{test_name}?v=12345",
                        owner_user_id=uid,
                    )
                    self.assertTrue(hydrated.is_file())
                    self.assertEqual(hydrated.read_bytes(), fake_mp3)
                local_mp3.unlink(missing_ok=True)

                # 2. Untrusted external origin is never fetched via SSRF
                called_urls.clear()
                with patch("requests.get", side_effect=_fake_r2_get):
                    with self.assertRaises(ValueError):
                        reel_exporter._resolve_audio_path(
                            "https://evil.example.com/audio/missing_evil.mp3",
                            owner_user_id=uid,
                        )
                    self.assertFalse(any("evil.example.com" in u for u in called_urls))

                # 3. Unauthenticated /api/download is blocked (401); signed-in resolves user-scoped R2 key
                unauth_dl = self.client.get(f"/api/download/{test_name}?name=mehfil_master.mp3")
                self.assertEqual(unauth_dl.status_code, 401)

                tok = instagram_service.create_session_token(
                    profile_id=uid,
                    ig_user_id="local_mehfil_creator",
                    ig_username="mehfil_creator",
                )
                self.client.cookies.set(instagram_service.SESSION_COOKIE_NAME, tok)
                with patch("requests.get", side_effect=_fake_r2_get), patch("requests.head", side_effect=_fake_r2_head):
                    dl_res = self.client.get(f"/api/download/{test_name}?name=mehfil_master.mp3")
                    self.assertEqual(dl_res.status_code, 200)
                    self.assertEqual(dl_res.content, fake_mp3)
                    self.assertIn("mehfil_master.mp3", dl_res.headers.get("content-disposition", ""))

                # 4. Hosted synthesis stages MP3 under opaque per-user R2 prefix
                synth_out = cfg.OUTPUT_STATIC_DIR / "staged_tts_test.mp3"
                synth_out.write_bytes(fake_mp3)
                put_urls = []

                def _fake_r2_put(url, **kwargs):
                    put_urls.append(url)
                    return _BytesResp(200, b"")

                async def _fake_synth(**kwargs):
                    return synth_out, 3.2, len(fake_mp3), {"voice_rendered": "Madhur", "speed": 0.9, "pitch": -5}

                with (
                    patch("main.synthesize_shayari_pipeline", side_effect=_fake_synth),
                    patch("backend.services.r2_storage.requests.put", side_effect=_fake_r2_put),
                ):
                    s_res = self.client.post("/api/tts/synthesize", json={"script": "ज़िंदगी एक ग़ज़ल है"})
                    self.assertEqual(s_res.status_code, 200, s_res.text)
                    s_json = s_res.json()
                    self.assertTrue(
                        s_json["audio_url"].startswith(f"https://media.mehfilvoicestudio.com/users/{user_hash}/")
                    )
                    self.assertTrue(
                        s_json["r2_audio_url"].startswith(f"https://media.mehfilvoicestudio.com/users/{user_hash}/")
                    )
                    self.assertTrue(any(f"/mehfil-media/users/{user_hash}/" in u for u in put_urls))
                synth_out.unlink(missing_ok=True)

                # 5. Pre-staged Reel media_url publish skips re-encode and avoids double render quota charge
                store_before = supabase_service._load_local_store()
                prof_before = store_before["profiles"][uid]
                renders_before = int(prof_before.get("daily_render_count") or 0)
                supabase_service.update_creator_token(
                    uid,
                    access_token="IG_OK_TOK",
                    token_expires_at=(datetime.now(timezone.utc) + timedelta(days=45)).isoformat(),
                )
                def _pub_get(url, params=None, **kwargs):
                    if (params or {}).get("fields") == "status_code,status":
                        return _MockResp(200, {"status_code": "FINISHED"})
                    if (params or {}).get("fields") == "id,permalink":
                        return _MockResp(200, {"id": "ig_reel_1", "permalink": "https://www.instagram.com/reel/PRE1/"})
                    return _MockResp(200, {})
                def _pub_post(url, data=None, **kwargs):
                    if url.endswith("/media"):
                        return _MockResp(200, {"id": "cre_pre_1"})
                    if url.endswith("/media_publish"):
                        return _MockResp(200, {"id": "ig_reel_1"})
                    return _MockResp(200, {})
                with (
                    patch("backend.services.instagram_service.requests.get", side_effect=_pub_get),
                    patch("backend.services.instagram_service.requests.post", side_effect=_pub_post),
                ):
                    pre_pub = self.client.post(
                        "/api/instagram/publish",
                        json={
                            "media_type": "REELS",
                            "media_url": f"https://media.mehfilvoicestudio.com/users/{user_hash}/reel_prestaged.mp4",
                            "caption": "Pre-staged Reel test",
                        },
                    )
                self.assertEqual(pre_pub.status_code, 200, pre_pub.text)
                self.assertEqual(pre_pub.json()["daily_usage"]["render_used"], renders_before)
            finally:
                self.client.cookies.clear()
                local_mp3.unlink(missing_ok=True)
                (cfg.OUTPUT_STATIC_DIR / "staged_tts_test.mp3").unlink(missing_ok=True)

    def test_export_reel_stage_card_caption_and_large_download(self):
        import base64
        import io
        from PIL import Image
        from pydub import AudioSegment
        from backend import config as cfg
        from backend.services import instagram_service, supabase_service

        buf = io.BytesIO()
        Image.new("RGB", (270, 480), (24, 18, 14)).save(buf, format="PNG")
        frame_b64 = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

        test_audio_name = "test_reel_e2e_audio.mp3"
        test_audio_path = cfg.OUTPUT_STATIC_DIR / test_audio_name
        cfg.OUTPUT_STATIC_DIR.mkdir(parents=True, exist_ok=True)
        AudioSegment.silent(duration=800, frame_rate=44100).export(str(test_audio_path), format="mp3", bitrate="64k")

        class _MockR2Resp:
            def __init__(self, status_code: int, content: bytes = b"", headers: dict | None = None):
                self.status_code = status_code
                self.content = content
                self.headers = headers or {"Content-Length": str(len(content))}
                self.text = ""

        rendered_reel_name = None
        put_keys = []

        def _fake_r2_put(url, **kwargs):
            put_keys.append(url)
            return _MockR2Resp(200, b"")

        created_card_path = None
        profile_id = "00000000-0000-4000-8000-000000000001"
        try:
            with patch.dict(
                os.environ,
                {
                    "VERCEL": "1",
                    "R2_ACCOUNT_ID": "acct123",
                    "R2_ACCESS_KEY_ID": "key123",
                    "R2_SECRET_ACCESS_KEY": "sec456",
                    "R2_BUCKET_NAME": "mehfil-media",
                    "R2_PUBLIC_URL": "https://media.mehfilvoicestudio.com",
                    "META_APP_ID": "2568283110247556",
                    "META_APP_SECRET": "meta_secret_abc",
                    "META_UNIFIED_CONFIG_ID": "1508098118078123",
                    "SESSION_SECRET": "session_secret_test_0123456789abcdef",
                    "SUPABASE_URL": "",
                    "SUPABASE_SERVICE_ROLE_KEY": "",
                },
                clear=False,
            ):
                # 1. Unauthenticated export/stage-card must return 401 cleanly (never 500 NameError)
                self.client.cookies.clear()
                unauth_reel = self.client.post(
                    "/api/export/reel",
                    json={"frame_data_url": frame_b64, "audio_url": f"/static/output/{test_audio_name}"},
                )
                self.assertEqual(unauth_reel.status_code, 401)
                unauth_card = self.client.post(
                    "/api/media/stage-card",
                    json={"frame_data_url": frame_b64},
                )
                self.assertEqual(unauth_card.status_code, 401)

                # 2. Signed-in POST /api/export/reel renders real MP4, stages to R2, increments quota
                tok = instagram_service.create_session_token(
                    profile_id=profile_id,
                    ig_user_id="local_mehfil_creator",
                    ig_username="mehfil_creator",
                )
                self.client.cookies.set(instagram_service.SESSION_COOKIE_NAME, tok)
                renders_before = int(
                    supabase_service._load_local_store()["profiles"][profile_id].get("daily_render_count") or 0
                )

                with patch("backend.services.r2_storage.requests.put", side_effect=_fake_r2_put):
                    reel_res = self.client.post(
                        "/api/export/reel",
                        json={
                            "frame_data_url": frame_b64,
                            "audio_url": f"/static/output/{test_audio_name}",
                            "accent_color": "#9A3412",
                            "include_waveform": False,
                            "upload_to_r2": True,
                            "show_brand_badge": True,
                        },
                    )
                    self.assertEqual(reel_res.status_code, 200, reel_res.text)
                    reel_json = reel_res.json()
                    self.assertTrue(reel_json["success"])
                    self.assertTrue(reel_json["brand_badge_applied"])
                    self.assertTrue(reel_json["public_https_ready"])
                    self.assertEqual(reel_json["daily_usage"]["render_used"], renders_before + 1)
                    user_hash = r2_storage.opaque_user_hash(profile_id)
                    self.assertIn(f"/users/{user_hash}/", reel_json["r2_url"])
                    rendered_reel_name = reel_json["r2_url"].rsplit("/", 1)[-1]
                    self.assertTrue(any(f"/mehfil-media/users/{user_hash}/{rendered_reel_name}" in u for u in put_keys))

                    # 3. Signed-in POST /api/media/stage-card succeeds cleanly & increments render quota
                    card_res = self.client.post(
                        "/api/media/stage-card",
                        json={
                            "frame_data_url": frame_b64,
                            "aspect_ratio": "4:5",
                            "output_format": "JPEG",
                            "upload_to_r2": True,
                            "show_brand_badge": True,
                        },
                    )
                    self.assertEqual(card_res.status_code, 200, card_res.text)
                    card_json = card_res.json()
                    self.assertTrue(card_json["success"])
                    self.assertEqual((card_json["width"], card_json["height"]), (1080, 1350))
                    self.assertEqual(card_json["daily_usage"]["render_used"], renders_before + 2)
                    self.assertIn(f"/users/{user_hash}/", card_json["url"])

                # 4. Cross-instance & >3.8 MB /api/download/reel_*.mp4 resolves user-scoped R2 key with 302
                large_name = "reel_large_6mb_test.mp4"
                user_hash = r2_storage.opaque_user_hash(profile_id)
                def _large_r2_head(url, **kwargs):
                    if url == f"https://media.mehfilvoicestudio.com/users/{user_hash}/{large_name}":
                        return _MockR2Resp(200, b"", headers={"Content-Length": "6200000"})
                    return _MockR2Resp(404, b"")

                with patch("requests.head", side_effect=_large_r2_head):
                    dl_redirect = self.client.get(
                        f"/api/download/{large_name}?name=mehfil_reel_6mb.mp4",
                        follow_redirects=False,
                    )
                    self.assertEqual(dl_redirect.status_code, 302, dl_redirect.text)
                    self.assertEqual(
                        dl_redirect.headers.get("location"),
                        f"https://media.mehfilvoicestudio.com/users/{user_hash}/{large_name}",
                    )
                    self.assertEqual(
                        dl_redirect.headers.get("cache-control"),
                        "no-store, no-cache, must-revalidate, private",
                    )

                # 5. /api/content/generate-caption handles Hinglish, Hindi, Urdu, and null optional fields
                samples = [
                    ("Tum agar raadhaa ho toh main tumhara shyaam hoon\njitnaa door jaaoge phir bhi main tere paas hoon", "hinglish"),
                    ("ज़िंदगी की राहों में ख़ामोशी ही सहारा है", "hindi"),
                    ("زندگی کی راہوں میں خاموشی ہی سہارا ہے", "urdu"),
                ]
                for poem_txt, _lang in samples:
                    cap_res = self.client.post(
                        "/api/content/generate-caption",
                        json={
                            "script": poem_txt,
                            "emotion": None,
                            "voice_name": None,
                            "poet_handle": None,
                            "preset": None,
                            "script_mode": None,
                        },
                    )
                    self.assertEqual(cap_res.status_code, 200, cap_res.text)
                    cap_json = cap_res.json()
                    self.assertTrue(cap_json["success"])
                    self.assertTrue(bool(cap_json.get("caption_body")))
                    self.assertTrue(bool(cap_json.get("hashtags_str")))

                # 6. Pure ASGI middleware preserves HEAD/GET caching and security headers
                head_home = self.client.head("/")
                self.assertEqual(head_home.status_code, 200)
                self.assertEqual(
                    head_home.headers.get("cache-control"),
                    "no-store, no-cache, must-revalidate, private",
                )
                self.assertEqual(head_home.headers.get("x-content-type-options"), "nosniff")
        finally:
            self.client.cookies.clear()
            test_audio_path.unlink(missing_ok=True)
            if rendered_reel_name:
                (cfg.OUTPUT_STATIC_DIR / rendered_reel_name).unlink(missing_ok=True)
                cover_from_reel = rendered_reel_name.replace("reel_", "cover_").replace(".mp4", ".jpg")
                (cfg.OUTPUT_STATIC_DIR / cover_from_reel).unlink(missing_ok=True)
            if created_card_path:
                created_card_path.unlink(missing_ok=True)

    def test_youtube_oauth_resumable_upload_ssrf_refresh_and_dual_ui(self):
        from urllib.parse import parse_qs, urlparse
        from backend.services import youtube_service as yt

        class _MockResp:
            def __init__(self, status_code=200, payload=None, content=b"", headers=None):
                self.status_code = status_code
                self._payload = payload
                self.headers = headers or {}
                if content:
                    self.content = content
                elif payload is not None:
                    self.content = json.dumps(payload).encode("utf-8")
                else:
                    self.content = b""
                self.text = self.content.decode("utf-8", errors="ignore")

            def json(self):
                return self._payload if self._payload is not None else json.loads(self.content.decode("utf-8"))

        fake_mp4 = b"\x00\x00\x00\x20ftypisom" + (b"\xAB" * 2048)
        yt_env = {
            "GOOGLE_CLIENT_ID": "735520631119-testclient.apps.googleusercontent.com",
            "GOOGLE_CLIENT_SECRET": "GOCSPX-test-secret-never-leaked",
            "YOUTUBE_REDIRECT_URI": "https://mehfilvoicestudio.com/api/auth/youtube/callback",
            "R2_PUBLIC_URL": "https://media.mehfilvoicestudio.com",
            "SESSION_SECRET": "test-session-secret-0123456789abcdef0123456789",
            "SUPABASE_URL": "",
            "SUPABASE_SERVICE_ROLE_KEY": "",
        }
        try:
            self.client.cookies.clear()
            with patch.dict(os.environ, yt_env, clear=False):
                # 1. Login generates CSRF state + blocks open-redirect ?next=
                login_res = self.client.get(
                    "/api/auth/youtube/login?next=https://evil.example/steal",
                    follow_redirects=False,
                )
                self.assertEqual(login_res.status_code, 302)
                self.assertEqual(
                    login_res.headers.get("cache-control"),
                    "no-store, no-cache, must-revalidate, private",
                )
                loc = login_res.headers.get("location") or ""
                self.assertTrue(loc.startswith("https://accounts.google.com/o/oauth2/v2/auth?"))
                q = parse_qs(urlparse(loc).query)
                self.assertEqual(q.get("client_id"), ["735520631119-testclient.apps.googleusercontent.com"])
                self.assertEqual(q.get("redirect_uri"), ["https://mehfilvoicestudio.com/api/auth/youtube/callback"])
                self.assertEqual(q.get("access_type"), ["offline"])
                self.assertEqual(q.get("prompt"), ["consent"])
                self.assertIn("https://www.googleapis.com/auth/youtube.upload", (q.get("scope") or [""])[0])
                self.assertIn("https://www.googleapis.com/auth/youtube.readonly", (q.get("scope") or [""])[0])
                oauth_state = (q.get("state") or [""])[0]
                self.assertTrue(oauth_state)

                # 2. Invalid CSRF state is rejected (403); ?error=access_denied redirects safely to /?yt_error=access_denied
                bad_cb = self.client.get(f"/api/auth/youtube/callback?code=c1&state=wrong", follow_redirects=False)
                self.assertEqual(bad_cb.status_code, 403)
                denied_cb = self.client.get(f"/api/auth/youtube/callback?error=access_denied&state={oauth_state}", follow_redirects=False)
                self.assertEqual(denied_cb.status_code, 302)
                self.assertEqual(denied_cb.headers.get("location"), "/?yt_error=access_denied")

                # Re-initiate OAuth state for valid login
                login_res2 = self.client.get("/api/auth/youtube/login?next=/", follow_redirects=False)
                state2 = parse_qs(urlparse(login_res2.headers["location"]).query)["state"][0]

                token_responses = [
                    {
                        "access_token": "ya29.initial_secret_token",
                        "refresh_token": "1//persistent_refresh_secret",
                        "expires_in": 3600,
                    },
                    {
                        "access_token": "ya29.second_token_no_refresh",
                        # refresh_token omitted on repeat auth — must preserve original!
                        "expires_in": 3600,
                    },
                ]

                def _mock_post(url, **kwargs):
                    if url == yt.GOOGLE_OAUTH_TOKEN_URL:
                        gt = (kwargs.get("data") or {}).get("grant_type")
                        if gt == "authorization_code":
                            return _MockResp(200, token_responses.pop(0))
                    if url == yt.GOOGLE_OAUTH_REVOKE_URL:
                        return _MockResp(200, {})
                    return _MockResp(404, {"error": "unexpected post"})

                def _mock_get(url, **kwargs):
                    if url == yt.YT_CHANNELS_URL:
                        return _MockResp(
                            200,
                            {
                                "items": [
                                    {
                                        "id": "UC_MEHFIL_TEST_123",
                                        "snippet": {
                                            "title": "Mehfil Poetry Channel",
                                            "thumbnails": {"default": {"url": "https://yt3.ggpht.com/mehfil.jpg"}},
                                        },
                                    }
                                ]
                            },
                        )
                    return _MockResp(404, {})

                with patch("backend.services.youtube_service.requests.post", side_effect=_mock_post), patch(
                    "backend.services.youtube_service.requests.get", side_effect=_mock_get
                ):
                    cb_ok = self.client.get(
                        f"/api/auth/youtube/callback?code=auth_code_1&state={state2}",
                        follow_redirects=False,
                    )
                    self.assertEqual(cb_ok.status_code, 302)
                    self.assertEqual(cb_ok.headers.get("location"), "/?yt_connected=1")
                    self.assertEqual(cb_ok.headers.get("cache-control"), "no-store, no-cache, must-revalidate, private")

                    # Status exposes sanitized channel info ONLY — zero raw tokens!
                    st_res = self.client.get("/api/auth/youtube/status")
                    self.assertEqual(st_res.status_code, 200)
                    self.assertEqual(st_res.headers.get("cache-control"), "no-store, no-cache, must-revalidate, private")
                    st_json = st_res.json()
                    self.assertTrue(st_json["connected"])
                    self.assertEqual(st_json["channelId"], "UC_MEHFIL_TEST_123")
                    self.assertEqual(st_json["channelTitle"], "Mehfil Poetry Channel")
                    self.assertNotIn("access_token", json.dumps(st_json))
                    self.assertNotIn("refresh_token", json.dumps(st_json))
                    self.assertNotIn("ya29.", json.dumps(st_json))

                    # Repeat login without new refresh_token preserves existing refresh_token
                    login_res3 = self.client.get("/api/auth/youtube/login", follow_redirects=False)
                    state3 = parse_qs(urlparse(login_res3.headers["location"]).query)["state"][0]
                    cb_repeat = self.client.get(
                        f"/api/auth/youtube/callback?code=auth_code_2&state={state3}",
                        follow_redirects=False,
                    )
                    self.assertEqual(cb_repeat.status_code, 302)
                    unsealed = yt.unseal_youtube_connection(self.client.cookies.get(yt.YT_TOKEN_COOKIE_NAME))
                    self.assertIsNotNone(unsealed)
                    self.assertEqual(unsealed["refresh_token"], "1//persistent_refresh_secret")

                # 3. SSRF & Cross-User IDOR Rejection: non-R2 external -> 400; another user's R2 -> 403
                yt_user_hash = r2_storage.opaque_user_hash("yt_UC_MEHFIL_TEST_123")
                yt_r2_url = f"https://media.mehfilvoicestudio.com/users/{yt_user_hash}/mehfil_test_short.mp4"
                other_r2_url = f"https://media.mehfilvoicestudio.com/users/{r2_storage.opaque_user_hash('other-user-id')}/mehfil_test_short.mp4"

                ssrf_res = self.client.post(
                    "/api/youtube/publish",
                    json={"videoUrl": "https://evil.example/internal.mp4", "title": "Test #Shorts"},
                )
                self.assertEqual(ssrf_res.status_code, 400)

                idor_res = self.client.post(
                    "/api/youtube/publish",
                    json={"videoUrl": other_r2_url, "title": "Steal #Shorts"},
                )
                self.assertEqual(idor_res.status_code, 403)

                # 4. Near-expiry auto-refresh (<5 min) + 2-Step Resumable Upload (with transient 503 PUT retry)
                orig_ck = next(c for c in self.client.cookies.jar if c.name == yt.YT_TOKEN_COOKIE_NAME)
                near_exp_conn = yt.unseal_youtube_connection(orig_ck.value)
                near_exp_conn["expires_at"] = "2020-01-01T00:00:00+00:00"
                self.client.cookies.clear()
                self.client.cookies.set(yt.YT_TOKEN_COOKIE_NAME, yt.seal_youtube_connection(near_exp_conn), domain=orig_ck.domain)

                put_attempts = {"count": 0}
                captured_init = {}

                def _mock_upload_post(url, **kwargs):
                    if url == yt.GOOGLE_OAUTH_TOKEN_URL:
                        return _MockResp(200, {"access_token": "ya29.refreshed_live_token", "expires_in": 3600})
                    if url.startswith(yt.YT_RESUMABLE_UPLOAD_URL):
                        captured_init["headers"] = dict(kwargs.get("headers") or {})
                        captured_init["json"] = dict(kwargs.get("json") or {})
                        return _MockResp(
                            200,
                            {},
                            headers={"Location": "https://www.googleapis.com/upload/youtube/v3/videos?upload_id=up123"},
                        )
                    return _MockResp(404, {})

                def _mock_upload_get(url, **kwargs):
                    if url == yt_r2_url:
                        return _MockResp(200, content=fake_mp4)
                    return _MockResp(404, {})

                def _mock_upload_put(url, **kwargs):
                    put_attempts["count"] += 1
                    if put_attempts["count"] == 1:
                        return _MockResp(503, {"error": {"message": "Backend transient error"}})
                    return _MockResp(200, {"id": "ytShort999"})

                with patch("backend.services.youtube_service.requests.post", side_effect=_mock_upload_post), patch(
                    "backend.services.youtube_service.requests.get", side_effect=_mock_upload_get
                ), patch("backend.services.youtube_service.requests.put", side_effect=_mock_upload_put), patch(
                    "backend.services.youtube_service.time.sleep", return_value=None
                ):
                    pub_res = self.client.post(
                        "/api/youtube/publish",
                        json={
                            "videoUrl": yt_r2_url,
                            "title": "ख़ामोशी में बसी एक ग़ज़ल बहुत लम्बी पंक्ति है " + ("अ" * 110),
                            "description": "मेरी शायरी का नया सफ़र",
                            "tags": ["shayari", "#urdupoetry", "shorts"],
                            "privacyStatus": "unlisted",
                        },
                    )
                    self.assertEqual(pub_res.status_code, 200, pub_res.text)
                    self.assertEqual(pub_res.headers.get("cache-control"), "no-store, no-cache, must-revalidate, private")
                    pub_json = pub_res.json()
                    self.assertTrue(pub_json["ok"])
                    self.assertEqual(pub_json["videoId"], "ytShort999")
                    self.assertEqual(pub_json["shortsUrl"], "https://youtube.com/shorts/ytShort999")
                    self.assertEqual(put_attempts["count"], 2)
                    self.assertEqual(captured_init["headers"]["Authorization"], "Bearer ya29.refreshed_live_token")
                    self.assertEqual(captured_init["headers"]["X-Upload-Content-Length"], str(len(fake_mp4)))
                    self.assertLessEqual(len(captured_init["json"]["snippet"]["title"]), 100)
                    self.assertIn("#Shorts", captured_init["json"]["snippet"]["description"])
                    self.assertEqual(captured_init["json"]["snippet"]["categoryId"], "22")
                    self.assertEqual(captured_init["json"]["status"]["privacyStatus"], "unlisted")
                    self.assertFalse(captured_init["json"]["status"]["selfDeclaredMadeForKids"])

                # 5. Invalid refresh grant surfaces REAUTH_REQUIRED (401)
                cur_ck = next(c for c in self.client.cookies.jar if c.name == yt.YT_TOKEN_COOKIE_NAME)
                expired_conn = yt.unseal_youtube_connection(cur_ck.value)
                expired_conn["expires_at"] = "2020-01-01T00:00:00+00:00"
                self.client.cookies.clear()
                self.client.cookies.set(yt.YT_TOKEN_COOKIE_NAME, yt.seal_youtube_connection(expired_conn), domain=cur_ck.domain)
                with patch(
                    "backend.services.youtube_service.requests.post",
                    return_value=_MockResp(400, {"error": "invalid_grant", "error_description": "Token expired"}),
                ):
                    reauth_res = self.client.post(
                        "/api/youtube/publish",
                        json={"videoUrl": yt_r2_url, "title": "T"},
                    )
                    self.assertEqual(reauth_res.status_code, 401)
                    self.assertEqual(reauth_res.json().get("code"), "REAUTH_REQUIRED")

                # 6. Disconnect clears status & revokes token
                with patch("backend.services.youtube_service.requests.post", return_value=_MockResp(200, {})):
                    disc_res = self.client.post("/api/auth/youtube/disconnect")
                    self.assertEqual(disc_res.status_code, 200)
                    self.assertFalse(disc_res.json()["connected"])
                    self.assertFalse(self.client.get("/api/auth/youtube/status").json()["connected"])

            # 7. UI, Service Worker & Secret Hygiene Invariants
            html = (REPO_ROOT / "static" / "index.html").read_text(encoding="utf-8")
            sw = (REPO_ROOT / "static" / "sw.js").read_text(encoding="utf-8")
            saas_js = (REPO_ROOT / "static" / "saas_studio.js").read_text(encoding="utf-8")

            for ui_id in (
                "publishDestIgCheckbox",
                "publishDestYtCheckbox",
                "ytPublishTitleInput",
                "ytPublishPrivacySelect",
                "ytTitleCharCount",
                "publishSubmitBtnText",
                "ytPublishResultRow",
                "ytPublishViewLink",
            ):
                self.assertIn(ui_id, html)
            self.assertIn("/api/auth/youtube/", sw)
            self.assertIn("/api/youtube/", sw)
            self.assertIn("Promise.allSettled", saas_js)
            for static_file in (REPO_ROOT / "static").glob("*.js"):
                txt = static_file.read_text(encoding="utf-8")
                self.assertNotIn("GOCSPX-", txt)
                self.assertNotIn("GOOGLE_CLIENT_SECRET", txt)
            self.assertNotIn("GOCSPX-", html)
            self.assertNotIn("GOOGLE_CLIENT_SECRET", html)
        finally:
            self.client.cookies.clear()
            yt._delete_connection_store(channel_id="UC_MEHFIL_TEST_123")

    def test_reel_frame_zero_not_black_and_cover_url_publish(self):
        import base64
        import io
        import subprocess
        from datetime import datetime, timedelta, timezone
        from PIL import Image, ImageStat
        from pydub import AudioSegment
        from backend import config as cfg
        from backend.reel_exporter import export_reel_mp4
        from backend.services import instagram_service, supabase_service

        # Build a bright Parchment/Custom BG test frame (non-black) at 540x960 -> scaled cleanly to 1080x1920
        bright_img = Image.new("RGB", (540, 960), (246, 238, 222))
        buf = io.BytesIO()
        bright_img.save(buf, format="JPEG", quality=92)
        bright_frame_b64 = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

        test_audio_name = "test_frame0_audio.mp3"
        test_audio_path = cfg.OUTPUT_STATIC_DIR / test_audio_name
        cfg.OUTPUT_STATIC_DIR.mkdir(parents=True, exist_ok=True)
        AudioSegment.silent(duration=900, frame_rate=44100).export(str(test_audio_path), format="mp3", bitrate="64k")

        profile_id = "00000000-0000-4000-8000-000000000001"
        created_files = [test_audio_path]

        class _MockResp:
            def __init__(self, status_code: int, payload=None, content: bytes = b""):
                self.status_code = status_code
                self._payload = payload or {}
                self.content = content or json.dumps(self._payload).encode("utf-8")
                self.text = json.dumps(self._payload)
                self.headers = {"Content-Length": str(len(self.content))}

            def json(self):
                return self._payload

        r2_uploads = []

        def _capture_r2_put(url, data=None, headers=None, **kwargs):
            r2_uploads.append({
                "url": url,
                "data": data or b"",
                "content_type": (headers or {}).get("Content-Type") or (headers or {}).get("content-type", ""),
            })
            return _MockResp(200, {}, b"")

        ffmpeg_bin = cfg.FFMPEG_PATH or "ffmpeg"

        try:
            # 1. Both include_waveform=True and False must produce a non-black Frame 0 at t=0.00s + 1080x1920 JPEG cover
            for wave_flag in (False, True):
                direct_res = export_reel_mp4(
                    frame_data_url=bright_frame_b64,
                    audio_url=f"/static/output/{test_audio_name}",
                    accent_color="#9A3412",
                    include_waveform=wave_flag,
                )
                mp4_rel = direct_res["reel_url"].split("?")[0].rsplit("/", 1)[-1]
                cover_rel = direct_res["cover_local_url"].split("?")[0].rsplit("/", 1)[-1]
                mp4_file = cfg.OUTPUT_STATIC_DIR / mp4_rel
                cover_file = cfg.OUTPUT_STATIC_DIR / cover_rel
                created_files.extend([mp4_file, cover_file])

                self.assertTrue(mp4_file.is_file())
                self.assertTrue(cover_file.is_file())

                with Image.open(cover_file) as cov_img:
                    self.assertEqual(cov_img.format, "JPEG")
                    self.assertEqual(cov_img.size, (1080, 1920))

                # Extract exact Frame 0 (t=0.00s) using FFmpeg and verify zero black fade-in
                frame0_proc = subprocess.run(
                    [
                        ffmpeg_bin,
                        "-v", "error",
                        "-ss", "0",
                        "-i", str(mp4_file),
                        "-vframes", "1",
                        "-f", "image2pipe",
                        "-vcodec", "png",
                        "-",
                    ],
                    capture_output=True,
                    check=True,
                )
                with Image.open(io.BytesIO(frame0_proc.stdout)) as f0_img:
                    self.assertEqual(f0_img.size, (1080, 1920))
                    # Sample upper/center hero region (above waveform overlay y=1465)
                    hero_crop = f0_img.convert("L").crop((100, 200, 980, 1400))
                    mean_luma = ImageStat.Stat(hero_crop).mean[0]
                    self.assertGreater(
                        mean_luma,
                        200.0,
                        f"Expected bright non-black Frame 0 (waveform={wave_flag}), got mean luma {mean_luma:.1f}",
                    )

            # 2. Verify /api/export/reel uploads 1080x1920 JPEG cover to Cloudflare R2 and returns cover_url / coverUrl
            with patch.dict(
                os.environ,
                {
                    "VERCEL": "1",
                    "R2_ACCOUNT_ID": "acct123",
                    "R2_ACCESS_KEY_ID": "key123",
                    "R2_SECRET_ACCESS_KEY": "sec456",
                    "R2_BUCKET_NAME": "mehfil-media",
                    "R2_PUBLIC_URL": "https://media.mehfilvoicestudio.com",
                    "META_APP_ID": "2568283110247556",
                    "META_APP_SECRET": "meta_secret_abc",
                    "META_UNIFIED_CONFIG_ID": "1508098118078123",
                    "SESSION_SECRET": "session_secret_test_0123456789abcdef",
                    "SUPABASE_URL": "",
                    "SUPABASE_SERVICE_ROLE_KEY": "",
                },
                clear=False,
            ):
                tok = instagram_service.create_session_token(
                    profile_id=profile_id,
                    ig_user_id="local_mehfil_creator",
                    ig_username="mehfil_creator",
                )
                self.client.cookies.set(instagram_service.SESSION_COOKIE_NAME, tok)
                supabase_service.update_creator_token(
                    profile_id,
                    access_token="IG_OK_TOK",
                    token_expires_at=(datetime.now(timezone.utc) + timedelta(days=45)).isoformat(),
                )

                with patch("backend.services.r2_storage.requests.put", side_effect=_capture_r2_put):
                    exp_res = self.client.post(
                        "/api/export/reel",
                        json={
                            "frame_data_url": bright_frame_b64,
                            "audio_url": f"/static/output/{test_audio_name}",
                            "accent_color": "#9A3412",
                            "include_waveform": True,
                            "upload_to_r2": True,
                            "show_brand_badge": False,
                        },
                    )
                self.assertEqual(exp_res.status_code, 200, exp_res.text)
                exp_json = exp_res.json()
                exp_mp4_name = exp_json["r2_url"].rsplit("/", 1)[-1]
                exp_cover_url = exp_json.get("coverUrl") or ""
                exp_cover_name = exp_cover_url.rsplit("/", 1)[-1]
                created_files.extend([
                    cfg.OUTPUT_STATIC_DIR / exp_mp4_name,
                    cfg.OUTPUT_STATIC_DIR / exp_cover_name,
                ])
                user_hash = r2_storage.opaque_user_hash(profile_id)
                self.assertTrue(exp_cover_url.startswith(f"https://media.mehfilvoicestudio.com/users/{user_hash}/cover_"))
                self.assertTrue(exp_cover_url.endswith(".jpg"))
                self.assertEqual(exp_json.get("cover_url"), exp_cover_url)

                cover_puts = [u for u in r2_uploads if f"/users/{user_hash}/cover_" in u["url"]]
                self.assertTrue(cover_puts, "Expected companion JPEG cover upload to Cloudflare R2")
                self.assertEqual(cover_puts[-1]["content_type"], "image/jpeg")
                with Image.open(io.BytesIO(cover_puts[-1]["data"])) as uploaded_cov:
                    self.assertEqual(uploaded_cov.format, "JPEG")
                    self.assertEqual(uploaded_cov.size, (1080, 1920))

                # 3. /api/instagram/publish forwards cover_url when present and thumb_offset=2000 fallback when omitted
                captured_media_posts = []

                def _pub_get(url, params=None, **kwargs):
                    if (params or {}).get("fields") == "status_code,status":
                        return _MockResp(200, {"status_code": "FINISHED"})
                    if (params or {}).get("fields") == "id,permalink":
                        return _MockResp(200, {"id": "ig_reel_cov_1", "permalink": "https://www.instagram.com/reel/COV1/"})
                    return _MockResp(200, {})

                def _pub_post(url, data=None, **kwargs):
                    if url.endswith("/media"):
                        captured_media_posts.append(dict(data or {}))
                        return _MockResp(200, {"id": f"cre_cov_{len(captured_media_posts)}"})
                    if url.endswith("/media_publish"):
                        return _MockResp(200, {"id": "ig_reel_cov_1"})
                    return _MockResp(200, {})

                with (
                    patch("backend.services.instagram_service.requests.get", side_effect=_pub_get),
                    patch("backend.services.instagram_service.requests.post", side_effect=_pub_post),
                ):
                    pub_with_cover = self.client.post(
                        "/api/instagram/publish",
                        json={
                            "media_type": "REELS",
                            "media_url": exp_json["r2_url"],
                            "cover_url": exp_cover_url,
                            "caption": "Bright cover Reel test",
                        },
                    )
                    self.assertEqual(pub_with_cover.status_code, 200, pub_with_cover.text)
                    self.assertEqual(
                        pub_with_cover.headers.get("cache-control"),
                        "no-store, no-cache, must-revalidate, private",
                    )
                    self.assertEqual(captured_media_posts[-1].get("media_type"), "REELS")
                    self.assertEqual(captured_media_posts[-1].get("share_to_feed"), "true")
                    self.assertEqual(captured_media_posts[-1].get("cover_url"), exp_cover_url)
                    self.assertNotIn("thumb_offset", captured_media_posts[-1])

                    pub_no_cover = self.client.post(
                        "/api/instagram/publish",
                        json={
                            "media_type": "REELS",
                            "media_url": exp_json["r2_url"],
                            "caption": "Fallback thumb_offset Reel test",
                        },
                    )
                    self.assertEqual(pub_no_cover.status_code, 200, pub_no_cover.text)
                    self.assertEqual(captured_media_posts[-1].get("share_to_feed"), "true")
                    self.assertEqual(captured_media_posts[-1].get("thumb_offset"), "2000")
                    self.assertNotIn("cover_url", captured_media_posts[-1])

                # SSRF guard: reject non-R2 external cover_url
                bad_cov = self.client.post(
                    "/api/instagram/publish",
                    json={
                        "media_type": "REELS",
                        "media_url": exp_json["r2_url"],
                        "cover_url": "https://evil.example.com/spoof.jpg",
                        "caption": "Blocked SSRF cover test",
                    },
                )
                self.assertEqual(bad_cov.status_code, 400)

            # 4. Client canvas pre-render & JPEG toBlob invariants
            app_js = (REPO_ROOT / "static" / "app.js").read_text(encoding="utf-8")
            saas_js = (REPO_ROOT / "static" / "saas_studio.js").read_text(encoding="utf-8")
            self.assertIn("postCustomBgImage.decode()", app_js)
            self.assertIn("requestAnimationFrame", app_js)
            self.assertIn('_canvasToJpegDataUrl', app_js)
            self.assertIn('canvas.toBlob', app_js)
            self.assertIn('"image/jpeg"', app_js)
            self.assertIn("igPayload.cover_url = stagedCoverUrl", saas_js)
        finally:
            self.client.cookies.clear()
            for p in created_files:
                try:
                    p.unlink(missing_ok=True)
                except Exception:
                    pass

    def test_whatsapp_channel_status_publish_and_security(self):
        from backend.services import instagram_service

        class _MockResp:
            def __init__(self, status_code: int, payload=None, headers: dict | None = None, text: str = ""):
                self.status_code = status_code
                self._payload = payload if payload is not None else {}
                self.headers = headers or {}
                self.content = json.dumps(self._payload).encode("utf-8") if payload is not None else text.encode("utf-8")
                self.text = text or (json.dumps(self._payload) if payload is not None else "")

            def json(self):
                return self._payload

        test_tok = "whapi_unit_test_secret_token_987"
        default_jid = "120363411180493636@newsletter"
        custom_jid = "120363999888777666@newsletter"
        owner_id = "00000000-0000-4000-8000-000000000001"
        non_owner_id = "00000000-0000-4000-8000-000000000099"

        try:
            # 1. Strict Owner-Only WhatsApp gate:
            #    unauthenticated -> 401, non-owner -> 403 (zero JID/instance/reason leak),
            #    verified owner when unconfigured -> 200 configured=False / publish=503.
            with patch.dict(
                os.environ,
                {
                    "WHATSAPP_GATEWAY_URL": "https://gate.whapi.cloud/",
                    "WHATSAPP_GATEWAY_TOKEN": "",
                    "WHATSAPP_INSTANCE_ID": "PUNISH-FL8XS",
                    "WHATSAPP_CHANNEL_JID": "",
                    "OWNER_ALLOWED_IG_USERNAMES": "mehfilvoicestudio",
                    "OWNER_ALLOWED_EMAILS": "",
                    "META_APP_ID": "2568283110247556",
                    "META_APP_SECRET": "meta_secret_abc",
                    "SESSION_SECRET": "session_secret_test_0123456789abcdef",
                    "TOKEN_ENCRYPTION_KEY": "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2",
                    "R2_PUBLIC_URL": "https://media.mehfilvoicestudio.com",
                    "SUPABASE_URL": "",
                    "SUPABASE_SERVICE_ROLE_KEY": "",
                },
                clear=False,
            ):
                owner_hash = r2_storage.opaque_user_hash(owner_id)
                r2_video_url = f"https://media.mehfilvoicestudio.com/users/{owner_hash}/reel_wa_test.mp4"

                st_unauth = self.client.get("/api/whatsapp/status")
                self.assertEqual(st_unauth.status_code, 401)
                self.assertEqual(
                    st_unauth.headers.get("cache-control"),
                    "no-store, no-cache, must-revalidate, private",
                )
                self.assertFalse(st_unauth.json()["configured"])
                self.assertFalse(st_unauth.json()["authorized"])

                # Seed profiles so verify_session_token resolves each caller
                exp_iso = (datetime.now(timezone.utc) + timedelta(days=45)).isoformat()
                supabase_service.upsert_instagram_creator(
                    ig_user_id="ig_owner_99",
                    ig_username="mehfilvoicestudio",
                    full_name="Studio Owner",
                    avatar_url="",
                    account_type="BUSINESS",
                    access_token="IG_OWNER_TOK",
                    token_expires_at=exp_iso,
                )
                owner_profile = supabase_service._load_local_store()["profiles"]
                owner_pid = next(
                    str(p.get("profile_id") or p.get("id"))
                    for p in owner_profile.values()
                    if p.get("ig_username") == "mehfilvoicestudio"
                )
                owner_hash = r2_storage.opaque_user_hash(owner_pid)
                r2_video_url = f"https://media.mehfilvoicestudio.com/users/{owner_hash}/reel_wa_test.mp4"

                supabase_service.upsert_instagram_creator(
                    ig_user_id="ig_random_poet",
                    ig_username="random_poet",
                    full_name="Random Poet",
                    avatar_url="",
                    account_type="CREATOR",
                    access_token="IG_RAND_TOK",
                    token_expires_at=exp_iso,
                )
                non_owner_pid = next(
                    str(p.get("profile_id") or p.get("id"))
                    for p in supabase_service._load_local_store()["profiles"].values()
                    if p.get("ig_username") == "random_poet"
                )

                non_owner_tok = instagram_service.create_session_token(
                    profile_id=non_owner_pid,
                    ig_user_id="ig_random_poet",
                    ig_username="random_poet",
                )
                self.client.cookies.set(instagram_service.SESSION_COOKIE_NAME, non_owner_tok)
                st_non_owner = self.client.get("/api/whatsapp/status")
                self.assertEqual(st_non_owner.status_code, 403)
                self.assertFalse(st_non_owner.json()["authorized"])
                self.assertNotIn("channelJid", st_non_owner.text)
                self.assertNotIn("instanceId", st_non_owner.text)
                pub_non_owner = self.client.post(
                    "/api/whatsapp/publish",
                    json={"videoUrl": r2_video_url, "caption": "Forbidden non-owner"},
                )
                self.assertEqual(pub_non_owner.status_code, 403)

                owner_tok = instagram_service.create_session_token(
                    profile_id=owner_pid,
                    ig_user_id="ig_owner_99",
                    ig_username="mehfilvoicestudio",
                )
                self.client.cookies.set(instagram_service.SESSION_COOKIE_NAME, owner_tok)
                st_missing = self.client.get("/api/whatsapp/status")
                self.assertEqual(st_missing.status_code, 200)
                self.assertEqual(
                    st_missing.headers.get("cache-control"),
                    "no-store, no-cache, must-revalidate, private",
                )
                self.assertFalse(st_missing.json()["configured"])
                self.assertFalse(st_missing.json()["connected"])
                self.assertNotIn("instanceId", st_missing.json())
                self.assertNotIn("channelJid", st_missing.json())

                pub_missing = self.client.post(
                    "/api/whatsapp/publish",
                    json={"videoUrl": r2_video_url, "caption": "Missing config"},
                )
                self.assertEqual(pub_missing.status_code, 503)
                self.assertEqual(
                    pub_missing.headers.get("cache-control"),
                    "no-store, no-cache, must-revalidate, private",
                )

            # 2. Configured gateway status, owner-only auth, SSRF, cross-user IDOR, >16MB block, 429 retry, & locked JID
            with patch.dict(
                os.environ,
                {
                    "WHATSAPP_GATEWAY_URL": "https://gate.whapi.cloud///",
                    "WHATSAPP_GATEWAY_TOKEN": test_tok,
                    "WHATSAPP_INSTANCE_ID": "PUNISH-FL8XS",
                    "WHATSAPP_CHANNEL_JID": default_jid,
                    "OWNER_ALLOWED_IG_USERNAMES": "mehfilvoicestudio",
                    "OWNER_ALLOWED_EMAILS": "",
                    "META_APP_ID": "2568283110247556",
                    "META_APP_SECRET": "meta_secret_abc",
                    "META_UNIFIED_CONFIG_ID": "1508098118078123",
                    "SESSION_SECRET": "session_secret_test_0123456789abcdef",
                    "TOKEN_ENCRYPTION_KEY": "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2",
                    "R2_PUBLIC_URL": "https://media.mehfilvoicestudio.com",
                    "SUPABASE_URL": "",
                    "SUPABASE_SERVICE_ROLE_KEY": "",
                },
                clear=False,
            ):
                health_calls = []

                def _fake_health_get(url, headers=None, **kwargs):
                    health_calls.append({"url": url, "headers": dict(headers or {})})
                    return _MockResp(200, {"status": {"code": 4, "text": "AUTH"}, "uptime": 120})

                self.client.cookies.set(instagram_service.SESSION_COOKIE_NAME, owner_tok)
                with patch("backend.services.whatsapp_service.requests.get", side_effect=_fake_health_get):
                    st_ok = self.client.get("/api/whatsapp/status")
                self.assertEqual(st_ok.status_code, 200)
                self.assertEqual(
                    st_ok.headers.get("cache-control"),
                    "no-store, no-cache, must-revalidate, private",
                )
                st_json = st_ok.json()
                self.assertTrue(st_json["configured"])
                self.assertTrue(st_json["connected"])
                self.assertTrue(st_json["authorized"])
                self.assertNotIn("instanceId", st_json)
                self.assertNotIn("channelJid", st_json)
                self.assertNotIn(test_tok, st_ok.text)
                self.assertNotIn(default_jid, st_ok.text)
                self.assertNotIn("PUNISH-FL8XS", st_ok.text)
                self.assertEqual(health_calls[0]["url"], "https://gate.whapi.cloud/health")
                self.assertEqual(health_calls[0]["headers"]["Authorization"], f"Bearer {test_tok}")

                # Unauthenticated /api/whatsapp/publish -> 401
                self.client.cookies.clear()
                unauth_pub = self.client.post(
                    "/api/whatsapp/publish",
                    json={"videoUrl": r2_video_url, "caption": "Unauthorized"},
                )
                self.assertEqual(unauth_pub.status_code, 401)
                self.assertEqual(
                    unauth_pub.headers.get("cache-control"),
                    "no-store, no-cache, must-revalidate, private",
                )

                # Owner signed-in checks
                self.client.cookies.set(instagram_service.SESSION_COOKIE_NAME, owner_tok)

                # SSRF guard: non-R2 external videoUrl rejected cleanly (400, zero outgoing HEAD/POST)
                ssrf_calls = []
                with (
                    patch("backend.services.whatsapp_service.requests.head", side_effect=lambda *a, **k: ssrf_calls.append(a)),
                    patch("backend.services.whatsapp_service.requests.post", side_effect=lambda *a, **k: ssrf_calls.append(a)),
                ):
                    bad_url_res = self.client.post(
                        "/api/whatsapp/publish",
                        json={"videoUrl": "https://evil.example.com/spoof.mp4", "caption": "Bad origin"},
                    )
                self.assertEqual(bad_url_res.status_code, 400)
                self.assertEqual(ssrf_calls, [])

                # Cross-user IDOR guard: owner cannot publish another user's R2 key (403)
                other_url = f"https://media.mehfilvoicestudio.com/users/{r2_storage.opaque_user_hash(non_owner_pid)}/reel_wa_test.mp4"
                idor_wa = self.client.post(
                    "/api/whatsapp/publish",
                    json={"videoUrl": other_url, "caption": "IDOR attempt"},
                )
                self.assertEqual(idor_wa.status_code, 403)

                # >16 MB video size rejected via HEAD Content-Length check
                oversized_bytes = str(16 * 1024 * 1024 + 1024)
                with patch(
                    "backend.services.whatsapp_service.requests.head",
                    return_value=_MockResp(200, headers={"Content-Length": oversized_bytes}),
                ):
                    big_res = self.client.post(
                        "/api/whatsapp/publish",
                        json={"videoUrl": r2_video_url, "caption": "Too big"},
                    )
                self.assertEqual(big_res.status_code, 400)
                self.assertIn("16 MB", big_res.text)

                # Valid owner R2 <16 MB + transient 429 retry + exact Whapi payload + locked server JID
                wa_posts = []
                post_attempts = {"count": 0}

                def _fake_wa_post(url, headers=None, json=None, **kwargs):
                    post_attempts["count"] += 1
                    wa_posts.append({"url": url, "headers": dict(headers or {}), "body": dict(json or {})})
                    if post_attempts["count"] == 1:
                        return _MockResp(429, {"error": {"message": "Rate limit"}}, headers={"Retry-After": "0.1"})
                    return _MockResp(200, {"sent": True, "message": {"id": "wa_msg_777"}})

                with (
                    patch(
                        "backend.services.whatsapp_service.requests.head",
                        return_value=_MockResp(200, headers={"Content-Length": str(2_500_000)}),
                    ),
                    patch("backend.services.whatsapp_service.requests.post", side_effect=_fake_wa_post),
                    patch("backend.services.whatsapp_service.time.sleep"),
                ):
                    # Even if client sends another channelJid, backend MUST target server WHATSAPP_CHANNEL_JID only
                    ok_res = self.client.post(
                        "/api/whatsapp/publish",
                        json={
                            "videoUrl": r2_video_url,
                            "caption": "ज़िंदगी एक ग़ज़ल है\n\nhttps://instagram.com/reel/XYZ",
                            "channelJid": custom_jid,
                        },
                    )
                self.assertEqual(ok_res.status_code, 200, ok_res.text)
                self.assertEqual(
                    ok_res.headers.get("cache-control"),
                    "no-store, no-cache, must-revalidate, private",
                )
                ok_json = ok_res.json()
                self.assertTrue(ok_json["ok"])
                self.assertEqual(ok_json["messageId"], "wa_msg_777")
                self.assertNotIn("channelJid", ok_json)
                self.assertNotIn(default_jid, ok_res.text)
                self.assertNotIn(custom_jid, ok_res.text)
                self.assertEqual(post_attempts["count"], 2)
                self.assertEqual(wa_posts[-1]["url"], "https://gate.whapi.cloud/messages/video")
                self.assertEqual(wa_posts[-1]["headers"]["Authorization"], f"Bearer {test_tok}")
                self.assertEqual(wa_posts[-1]["headers"]["Content-Type"], "application/json")
                self.assertEqual(wa_posts[-1]["headers"]["Accept"], "application/json")
                self.assertEqual(
                    wa_posts[-1]["body"],
                    {
                        "to": default_jid,
                        "media": r2_video_url,
                        "mime_type": "video/mp4",
                        "width": 1080,
                        "height": 1920,
                        "caption": "ज़िंदगी एक ग़ज़ल है\n\nhttps://instagram.com/reel/XYZ",
                    },
                )

                with (
                    patch(
                        "backend.services.whatsapp_service.requests.head",
                        return_value=_MockResp(200, headers={"Content-Length": str(1_200_000)}),
                    ),
                    patch(
                        "backend.services.whatsapp_service.requests.post",
                        return_value=_MockResp(429, {"error": {"message": "Too many"}}, headers={"Retry-After": "5"}),
                    ),
                    patch("backend.services.whatsapp_service.time.sleep"),
                ):
                    rl_res = self.client.post(
                        "/api/whatsapp/publish",
                        json={"videoUrl": r2_video_url, "caption": "429 test"},
                    )
                self.assertEqual(rl_res.status_code, 429)
                self.assertEqual(
                    rl_res.headers.get("cache-control"),
                    "no-store, no-cache, must-revalidate, private",
                )

            # 3. UI, Service Worker & Client Secret Hygiene checks
            html = (REPO_ROOT / "static" / "index.html").read_text(encoding="utf-8")
            sw = (REPO_ROOT / "static" / "sw.js").read_text(encoding="utf-8")
            saas_js = (REPO_ROOT / "static" / "saas_studio.js").read_text(encoding="utf-8")
            for ui_id in (
                "whatsappPublishDestCard",
                "publishDestWaCheckbox",
                "waPublishAccountStatus",
                "waPublishResultRow",
                "waMessageIdBadge",
                "deleteAccountDataBtn",
            ):
                self.assertIn(ui_id, html)
            self.assertIn("/api/whatsapp/", sw)
            self.assertIn("/api/r2/", sw)
            self.assertIn("MEHFIL_CLEAR_RUNTIME_CACHES", sw)
            self.assertIn("isOwnerSession", saas_js)
            self.assertIn("/api/whatsapp/publish", saas_js)
            self.assertIn("Promise.allSettled", saas_js)
            for static_file in (REPO_ROOT / "static").glob("*.js"):
                txt = static_file.read_text(encoding="utf-8")
                for secret_name in (
                    "WHATSAPP_GATEWAY_TOKEN",
                    "WHATSAPP_CHANNEL_JID",
                    "WHATSAPP_INSTANCE_ID",
                    "TOKEN_ENCRYPTION_KEY",
                    "META_APP_SECRET",
                    "GOOGLE_CLIENT_SECRET",
                    "SUPABASE_SERVICE_ROLE_KEY",
                    "R2_SECRET_ACCESS_KEY",
                    "OWNER_ALLOWED_EMAILS",
                ):
                    self.assertNotIn(secret_name, txt)
            for secret_name in (
                "WHATSAPP_GATEWAY_TOKEN",
                "WHATSAPP_CHANNEL_JID",
                "WHATSAPP_INSTANCE_ID",
                "TOKEN_ENCRYPTION_KEY",
                "META_APP_SECRET",
                "GOOGLE_CLIENT_SECRET",
                "SUPABASE_SERVICE_ROLE_KEY",
            ):
                self.assertNotIn(secret_name, html)
        finally:
            self.client.cookies.clear()

    def test_end_to_end_security_isolation_encryption_idor_and_deletion(self):
        """
        Comprehensive security verification across all hardening pillars:
        headers/caching, AES-256-GCM encryption + tamper rejection, PKCE S256 & open-redirect
        guards, CSRF Origin checks, fail-closed owner gates, EXIF/GPS stripping,
        account deletion cleanup, and sensitive log redaction.
        """
        from urllib.parse import parse_qs, urlparse
        from PIL import Image
        from backend.services import (
            auth_guard,
            crypto_service,
            security_logger,
            youtube_service as yt,
        )

        try:
            with patch.dict(
                os.environ,
                {
                    "VERCEL": "1",
                    "TOKEN_ENCRYPTION_KEY": "f0e1d2c3b4a5968778695a4b3c2d1e0ff0e1d2c3b4a5968778695a4b3c2d1e0f",
                    "SESSION_SECRET": "sec_hardening_test_secret_0123456789abcdef",
                    "OWNER_ALLOWED_IG_USERNAMES": "",
                    "OWNER_ALLOWED_EMAILS": "",
                    "GOOGLE_CLIENT_ID": "test_google_client_id",
                    "GOOGLE_CLIENT_SECRET": "GOCSPX-test-secret-xyz",
                    "YOUTUBE_REDIRECT_URI": "https://mehfilvoicestudio.com/api/auth/youtube/callback",
                    "META_APP_ID": "2568283110247556",
                    "META_APP_SECRET": "meta_secret_abc",
                    "R2_ACCOUNT_ID": "acct123",
                    "R2_ACCESS_KEY_ID": "key123",
                    "R2_SECRET_ACCESS_KEY": "sec456",
                    "R2_BUCKET_NAME": "mehfil-media",
                    "R2_PUBLIC_URL": "https://media.mehfilvoicestudio.com",
                    "SUPABASE_URL": "",
                    "SUPABASE_SERVICE_ROLE_KEY": "",
                },
                clear=False,
            ):
                # 1. Security & Privacy Headers + Zero secrets in /api/config
                home_res = self.client.get("/")
                self.assertEqual(home_res.status_code, 200)
                self.assertIn("max-age=63072000", home_res.headers.get("strict-transport-security", ""))
                self.assertEqual(home_res.headers.get("x-content-type-options"), "nosniff")
                self.assertEqual(home_res.headers.get("x-frame-options"), "DENY")
                self.assertEqual(home_res.headers.get("referrer-policy"), "strict-origin-when-cross-origin")
                self.assertIn("geolocation=()", home_res.headers.get("permissions-policy", ""))
                self.assertIn("default-src 'self'", home_res.headers.get("content-security-policy", ""))
                self.assertEqual(
                    home_res.headers.get("cache-control"),
                    "no-store, no-cache, must-revalidate, private",
                )
                self.assertIn("Cookie", home_res.headers.get("vary", ""))

                cfg_res = self.client.get("/api/config")
                self.assertEqual(cfg_res.status_code, 200)
                cfg_txt = cfg_res.text
                self.assertNotIn("has_service_role", cfg_txt)
                self.assertNotIn("token_expires_at", cfg_txt)
                self.assertNotIn("channelJid", cfg_txt)
                self.assertNotIn("instanceId", cfg_txt)

                # 2. AES-256-GCM Encryption + Unique 12-byte IV + Tamper Rejection + At-rest DB storage
                ct1 = crypto_service.encrypt_secret("EAA_SUPER_SECRET_TOKEN")
                ct2 = crypto_service.encrypt_secret("EAA_SUPER_SECRET_TOKEN")
                self.assertTrue(ct1.startswith("enc:gcm:v1:"))
                self.assertNotEqual(ct1, ct2)
                self.assertEqual(crypto_service.decrypt_secret(ct1), "EAA_SUPER_SECRET_TOKEN")
                # Tamper last character -> fail closed (decrypt_secret raises ValueError; unseal returns None)
                tampered = ct1[:-1] + ("A" if ct1[-1] != "A" else "B")
                with self.assertRaises(ValueError):
                    crypto_service.decrypt_secret(tampered)
                self.assertIsNone(crypto_service.unseal_json_gcm(tampered))

                prof_a = supabase_service.upsert_instagram_creator(
                    ig_user_id="sec_user_a",
                    ig_username="poet_alpha",
                    full_name="Poet Alpha",
                    avatar_url="",
                    account_type="CREATOR",
                    access_token="EAA_PLAIN_DB_TEST",
                    token_expires_at=(datetime.now(timezone.utc) + timedelta(days=45)).isoformat(),
                )
                prof_a_pid = str(prof_a.get("profile_id") or prof_a["id"])
                raw_store = supabase_service._load_local_store()
                raw_row = raw_store["profiles"][prof_a_pid]
                self.assertTrue(str(raw_row["access_token"]).startswith("enc:gcm:v1:"))
                self.assertNotIn("EAA_PLAIN_DB_TEST", str(raw_row["access_token"]))
                public_prof = supabase_service.sanitize_public_profile(raw_row)
                self.assertNotIn("access_token", public_prof)
                self.assertNotIn("token_expires_at", public_prof)

                # 3. Fail-Closed Owner Gate when OWNER_ALLOWED_* allowlists are unset
                tok_a = instagram_service.create_session_token(
                    profile_id=prof_a_pid,
                    ig_user_id="sec_user_a",
                    ig_username="poet_alpha",
                )
                self.client.cookies.set(instagram_service.SESSION_COOKIE_NAME, tok_a)
                self.assertFalse(auth_guard.is_owner_session({"verified": True, "ig_username": "poet_alpha"}))
                self.assertEqual(self.client.post("/api/voices/refresh").status_code, 403)
                self.assertEqual(self.client.post("/api/r2/upload", json={"frame_data_url": _make_sample_png_data_url()}).status_code, 403)

                # Unauthenticated /api/tts/synthesize, /api/sample, /api/posts blocked (401)
                self.client.cookies.clear()
                self.assertEqual(self.client.post("/api/tts/synthesize", json={"script": "दिल"}).status_code, 401)
                self.assertEqual(self.client.post("/api/sample", json={"script": "दिल"}).status_code, 401)
                self.assertEqual(self.client.get("/api/posts").status_code, 401)

                # 4. Cross-Origin CSRF Rejection (403)
                self.assertEqual(
                    self.client.post(
                        "/api/tts/synthesize",
                        json={"script": "दिल"},
                        headers={"Origin": "https://evil-attacker.example"},
                    ).status_code,
                    403,
                )

                # 5. Open-Redirect & Google OAuth PKCE S256 check
                self.assertEqual(auth_guard.sanitize_redirect_path("//evil.com"), "/")
                self.assertEqual(auth_guard.sanitize_redirect_path("https://evil.com/phish"), "/")
                self.assertEqual(auth_guard.sanitize_redirect_path("javascript:alert(1)"), "/")
                self.assertEqual(auth_guard.sanitize_redirect_path("/?tab=studio"), "/?tab=studio")

                yt_login = self.client.get("/api/auth/youtube/login?next=//evil.com", follow_redirects=False)
                self.assertEqual(yt_login.status_code, 302)
                yt_q = parse_qs(urlparse(yt_login.headers["location"]).query)
                self.assertEqual(yt_q.get("code_challenge_method"), ["S256"])
                self.assertTrue(bool(yt_q.get("code_challenge", [""])[0]))
                state_cookie = yt_login.cookies.get(yt.YT_STATE_COOKIE_NAME) or ""
                self.assertIsNone(yt.unseal_youtube_connection(state_cookie))  # AAD purpose binding prevents token confusion
                sealed_state = yt.verify_youtube_state_token(state_cookie)
                self.assertIsNotNone(sealed_state)
                self.assertEqual(sealed_state.get("next"), "/")
                self.assertTrue(bool(sealed_state.get("code_verifier")))

                # 6. EXIF / GPS stripping in Card/Reel preparation
                exif_img = Image.new("RGB", (1080, 1350), (245, 236, 220))
                exif_obj = Image.Exif()
                exif_obj[0x010F] = "Apple"       # Make
                exif_obj[0x0110] = "iPhone 15"   # Model
                exif_obj[0x010E] = "GPS 28.6139N 77.2090E"  # ImageDescription
                exif_obj[0x8825] = {1: "N", 2: (28.0, 36.0, 0.0)}  # GPSInfo
                exif_buf = io.BytesIO()
                exif_img.save(exif_buf, format="JPEG", exif=exif_obj.tobytes())
                cleaned_bytes, _, _ = r2_storage.prepare_branded_card_image(
                    exif_buf.getvalue(),
                    aspect_ratio="4:5",
                    output_format="JPEG",
                    apply_watermark=False,
                )
                with Image.open(io.BytesIO(cleaned_bytes)) as out_clean:
                    self.assertEqual(dict(out_clean.getexif()), {})

                # 7. Log Redaction
                raw_log = (
                    "Authorization: Bearer test-whapi-gateway-tok-never-real-9876 "
                    "token=EAAtestDummyMetaTokenNeverReal123456 "
                    "jid=999999999999999999@newsletter "
                    "email=owner@mehfilvoicestudio.com phone=+919876543210"
                )
                scrubbed = security_logger.redact_sensitive_text(raw_log)
                for forbidden in (
                    "test-whapi-gateway-tok-never-real-9876",
                    "EAAtestDummyMetaTokenNeverReal123456",
                    "999999999999999999@newsletter",
                    "owner@mehfilvoicestudio.com",
                    "+919876543210",
                ):
                    self.assertNotIn(forbidden, scrubbed)

                # 8. Account & Data Deletion removes profile, purges user R2 prefix, & clears cookies
                self.client.cookies.clear()
                self.assertEqual(self.client.post("/api/auth/delete-account").status_code, 401)

                self.client.cookies.set(instagram_service.SESSION_COOKIE_NAME, tok_a)
                with patch("backend.services.r2_storage.delete_user_r2_objects", return_value=2) as mock_r2_del:
                    del_res = self.client.post("/api/auth/delete-account")
                self.assertEqual(del_res.status_code, 200, del_res.text)
                self.assertTrue(del_res.json()["deleted"])
                self.assertEqual(del_res.json()["r2_deleted"], 2)
                mock_r2_del.assert_called_once_with(prof_a_pid)
                self.assertEqual(
                    del_res.headers.get("cache-control"),
                    "no-store, no-cache, must-revalidate, private",
                )
                after_store = supabase_service._load_local_store()
                self.assertNotIn(prof_a_pid, after_store.get("profiles", {}))
        finally:
            self.client.cookies.clear()


if __name__ == "__main__":
    unittest.main()
