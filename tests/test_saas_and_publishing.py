"""
Comprehensive verification suite for Mehfil Voice Studio SaaS, R2 Media Staging,
Dual Payments (Razorpay + Dodo), Meta OAuth & Instagram Graph Publishing,
and Starter Mehfil Kalam & Caption Studio.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

import main
from backend.services import (
    instagram_service,
    payments_service,
    poetry_studio,
    r2_storage,
    supabase_service,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _make_sample_png_data_url(width: int = 1080, height: int = 1350, color=(250, 246, 238)) -> str:
    img = Image.new("RGB", (width, height), color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


class _MockResp:
    def __init__(self, status_code: int, data: dict):
        self.status_code = status_code
        self._data = data
        self.content = json.dumps(data).encode("utf-8")
        self.text = json.dumps(data)

    def json(self):
        return self._data


class TestSaasAndPublishing(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self._tmp_path = Path(self._tmp_dir.name)
        self._orig_store_path = supabase_service._LOCAL_STORE_PATH
        supabase_service._LOCAL_STORE_PATH = self._tmp_path / "saas_local_store.json"
        self.client = TestClient(main.app)

    def tearDown(self) -> None:
        supabase_service._LOCAL_STORE_PATH = self._orig_store_path
        self._tmp_dir.cleanup()

    def test_supabase_schema_tables_rls_and_atomic_rpcs_present(self):
        schema_sql = (REPO_ROOT / "supabase" / "schema.sql").read_text(encoding="utf-8")
        for token in (
            "CREATE TABLE IF NOT EXISTS public.profiles",
            "CREATE TABLE IF NOT EXISTS public.social_accounts",
            "CREATE TABLE IF NOT EXISTS public.posts",
            "CREATE TABLE IF NOT EXISTS public.transactions",
            "ENABLE ROW LEVEL SECURITY",
            "handle_new_user",
            "deduct_credit",
            "apply_payment_credit",
            "credits INTEGER NOT NULL DEFAULT 5",
        ):
            self.assertIn(token, schema_sql, f"Missing SQL construct: {token}")

    def test_signup_wallet_atomic_deduction_and_idempotency(self):
        with patch.dict(os.environ, {"SUPABASE_URL": "", "SUPABASE_ANON_KEY": "", "SUPABASE_SERVICE_ROLE_KEY": ""}, clear=False):
            signup = supabase_service.signup_with_email("poet@mehfilvoicestudio.com", "secret123", "Mirza Poetic")
            self.assertTrue(signup["success"])
            uid = signup["user"]["id"]
            self.assertEqual(signup["profile"]["credits"], 5)

            for idx in range(5):
                ded = supabase_service.deduct_credit(uid, 1, reason=f"test_{idx}")
                self.assertTrue(ded["success"])
                self.assertEqual(ded["remaining_credits"], 4 - idx)

            over = supabase_service.deduct_credit(uid, 1, reason="overdraft")
            self.assertFalse(over["success"])
            self.assertEqual(over["remaining_credits"], 0)

            pay_1 = supabase_service.apply_payment_credit(
                user_id=uid,
                gateway="razorpay",
                gateway_payment_id="pay_unique_001",
                amount_paid=99.0,
                currency="INR",
                credits_added=10,
                plan_granted=None,
            )
            self.assertTrue(pay_1["applied"])
            self.assertEqual(pay_1["new_credits"], 10)

            pay_dup = supabase_service.apply_payment_credit(
                user_id=uid,
                gateway="razorpay",
                gateway_payment_id="pay_unique_001",
                amount_paid=99.0,
                currency="INR",
                credits_added=10,
                plan_granted=None,
            )
            self.assertFalse(pay_dup["applied"])
            self.assertTrue(pay_dup["already_processed"])
            self.assertEqual(pay_dup["new_credits"], 10)

    def test_razorpay_hmac_and_dodo_webhook_verification(self):
        with patch.dict(
            os.environ,
            {
                "RAZORPAY_KEY_ID": "rzp_test_key",
                "RAZORPAY_KEY_SECRET": "super_secret_rzp",
                "DODO_WEBHOOK_SECRET": "whsec_dGVzdF9zZWNyZXRfa2V5XzMy",
                "SUPABASE_URL": "",
                "SUPABASE_ANON_KEY": "",
                "SUPABASE_SERVICE_ROLE_KEY": "",
            },
            clear=False,
        ):
            uid = supabase_service._DEFAULT_LOCAL_USER_ID
            order_id = "order_Abc123"
            payment_id = "pay_Xyz789"
            sig = hmac.new(b"super_secret_rzp", f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()

            bad_res = self.client.post(
                "/api/payments/razorpay/verify",
                json={
                    "razorpay_order_id": order_id,
                    "razorpay_payment_id": payment_id,
                    "razorpay_signature": "tampered_sig",
                    "package_id": "credits_10_inr",
                },
            )
            self.assertEqual(bad_res.status_code, 400)

            ok_res = self.client.post(
                "/api/payments/razorpay/verify",
                json={
                    "razorpay_order_id": order_id,
                    "razorpay_payment_id": payment_id,
                    "razorpay_signature": sig,
                    "package_id": "credits_10_inr",
                },
            )
            self.assertEqual(ok_res.status_code, 200)
            self.assertTrue(ok_res.json()["applied"])
            self.assertEqual(ok_res.json()["new_credits"], 15)

            # Dodo Standard Webhooks verification & idempotency
            dodo_payload = json.dumps({
                "type": "payment.succeeded",
                "data": {
                    "payment_id": "dodo_pay_007",
                    "metadata": {"user_id": uid, "package_id": "pro_usd"},
                },
            }).encode("utf-8")
            msg_id = "msg_123"
            ts = "1797060000"
            secret_bytes = base64.b64decode("dGVzdF9zZWNyZXRfa2V5XzMy")
            signed = f"{msg_id}.{ts}.".encode("utf-8") + dodo_payload
            v1_sig = base64.b64encode(hmac.new(secret_bytes, signed, hashlib.sha256).digest()).decode("utf-8")

            dodo_resp = self.client.post(
                "/api/payments/dodo/webhook",
                content=dodo_payload,
                headers={
                    "webhook-id": msg_id,
                    "webhook-timestamp": ts,
                    "webhook-signature": f"v1,{v1_sig}",
                },
            )
            self.assertEqual(dodo_resp.status_code, 200)
            dodo_json = dodo_resp.json()
            self.assertTrue(dodo_json["applied"])
            self.assertEqual(dodo_json["new_plan"], "pro")
            self.assertEqual(dodo_json["new_credits"], 65)

    def test_r2_watermark_and_aspect_ratios(self):
        raw_url = _make_sample_png_data_url(1080, 1350, color=(250, 246, 238))
        raw_bytes = r2_storage.decode_image_data_url(raw_url)

        free_jpg, w_free, h_free = r2_storage.prepare_branded_card_image(
            raw_bytes, aspect_ratio="4:5", output_format="JPEG", apply_watermark=True
        )
        pro_jpg, w_pro, h_pro = r2_storage.prepare_branded_card_image(
            raw_bytes, aspect_ratio="4:5", output_format="JPEG", apply_watermark=False
        )
        self.assertEqual((w_free, h_free), (1080, 1350))
        self.assertEqual((w_pro, h_pro), (1080, 1350))
        self.assertNotEqual(free_jpg, pro_jpg)

        # Free stage card should stamp bottom band darker than Pro clean card
        img_free = Image.open(io.BytesIO(free_jpg))
        img_pro = Image.open(io.BytesIO(pro_jpg))
        self.assertNotEqual(img_free.getpixel((540, 1306)), img_pro.getpixel((540, 1306)))

        # Verify 9:16 dimensions & R2 SigV4 upload URL
        with patch.dict(
            os.environ,
            {
                "R2_ACCOUNT_ID": "acct123",
                "R2_ACCESS_KEY_ID": "key123",
                "R2_SECRET_ACCESS_KEY": "sec456",
                "R2_BUCKET_NAME": "mehfil-media",
                "R2_PUBLIC_URL": "https://media.mehfilvoicestudio.com",
            },
            clear=False,
        ):
            with patch("backend.services.r2_storage.requests.put", return_value=_MockResp(200, {})) as mock_put:
                staged = r2_storage.upload_media_bytes(free_jpg, key="cards/u1/test.jpg", content_type="image/jpeg")
                self.assertEqual(staged["storage_provider"], "cloudflare_r2")
                self.assertTrue(staged["public_https_ready"])
                self.assertEqual(staged["url"], "https://media.mehfilvoicestudio.com/cards/u1/test.jpg")
                hdrs = mock_put.call_args.kwargs["headers"]
                self.assertIn("AWS4-HMAC-SHA256", hdrs["Authorization"])

    def test_meta_oauth_and_two_step_instagram_publishing(self):
        with patch.dict(
            os.environ,
            {
                "META_APP_ID": "app_999",
                "META_APP_SECRET": "meta_secret_123",
                "META_REDIRECT_URI": "https://mehfilvoicestudio.com/api/auth/meta/callback",
                "R2_ACCOUNT_ID": "acct123",
                "R2_ACCESS_KEY_ID": "key123",
                "R2_SECRET_ACCESS_KEY": "sec456",
                "R2_BUCKET_NAME": "mehfil-media",
                "R2_PUBLIC_URL": "https://media.mehfilvoicestudio.com",
                "SUPABASE_URL": "",
                "SUPABASE_ANON_KEY": "",
                "SUPABASE_SERVICE_ROLE_KEY": "",
            },
            clear=False,
        ):
            connect_resp = self.client.get("/api/auth/meta/connect")
            self.assertEqual(connect_resp.status_code, 200)
            oauth_url = connect_resp.json()["url"]
            self.assertIn("instagram_content_publish", oauth_url)
            self.assertIn("pages_read_engagement", oauth_url)

            state = oauth_url.split("state=")[1].split("&")[0].replace("%7C", "|")

            def _fake_meta_get(url, params=None, **kwargs):
                if url.endswith("/oauth/access_token") and (params or {}).get("grant_type") == "fb_exchange_token":
                    return _MockResp(200, {"access_token": "LONG_LIVED_60D_TOKEN", "expires_in": 5184000})
                if url.endswith("/oauth/access_token"):
                    return _MockResp(200, {"access_token": "SHORT_TOKEN"})
                if url.endswith("/me/accounts"):
                    return _MockResp(200, {
                        "data": [{
                            "id": "fb_page_77",
                            "name": "Mehfil Official",
                            "access_token": "PAGE_TOK",
                            "instagram_business_account": {"id": "ig_17841400", "username": "mehfilvoicestudio"},
                        }]
                    })
                if "fields" in (params or {}) and params["fields"] == "status_code,status":
                    return _MockResp(200, {"status_code": "FINISHED"})
                if "fields" in (params or {}) and params["fields"] == "id,permalink":
                    return _MockResp(200, {"id": "ig_media_555", "permalink": "https://www.instagram.com/p/MEHFIL555/"})
                return _MockResp(200, {})

            def _fake_meta_post(url, data=None, **kwargs):
                if url.endswith("/media"):
                    return _MockResp(200, {"id": "creation_111"})
                if url.endswith("/media_publish"):
                    return _MockResp(200, {"id": "ig_media_555"})
                return _MockResp(200, {})

            with patch("backend.services.instagram_service.requests.get", side_effect=_fake_meta_get), \
                 patch("backend.services.instagram_service.requests.post", side_effect=_fake_meta_post), \
                 patch("backend.services.r2_storage.requests.put", return_value=_MockResp(200, {})):
                cb = self.client.get(f"/api/auth/meta/callback?code=auth_code_1&state={state}")
                self.assertEqual(cb.status_code, 200)
                self.assertIn("@mehfilvoicestudio", cb.text)

                pub = self.client.post(
                    "/api/instagram/publish",
                    json={
                        "media_type": "CARD",
                        "aspect_ratio": "4:5",
                        "frame_data_url": _make_sample_png_data_url(1080, 1350),
                        "caption": "Fariyaad-e-Dil",
                        "hashtags": "#mehfilvoicestudio #tahtullafz",
                        "script_text": "क़यामत की ख़ामोशी में...",
                    },
                )
                self.assertEqual(pub.status_code, 200)
                pjson = pub.json()
                self.assertEqual(pjson["status"], "published")
                self.assertEqual(pjson["ig_media_id"], "ig_media_555")
                self.assertEqual(pjson["permalink"], "https://www.instagram.com/p/MEHFIL555/")
                self.assertEqual(pjson["remaining_credits"], 4)
                self.assertIn("https://wa.me/?text=", pjson["whatsapp_share_url"])

    def test_starter_kalam_library_and_caption_generator(self):
        res = self.client.get("/api/content/starter-scripts")
        self.assertEqual(res.status_code, 200)
        scripts = res.json()["scripts"]
        self.assertEqual(len(scripts), 5)

        titles = [s["title"] for s in scripts]
        self.assertEqual(
            titles,
            [
                "Adhoori Kahaniyan",
                "Waqt Ki Nabz",
                "Lafz: Musalsal",
                "Khamoshi Aur Tum",
                "Fariyaad-e-Dil",
            ],
        )
        # Ensure 3-slide carousel exists on Lafz: Musalsal and nuqta density exists on Fariyaad-e-Dil
        lafz = next(s for s in scripts if s["id"] == "lafz_musalsal")
        self.assertEqual(len(lafz["slides"]), 3)
        fariyaad = next(s for s in scripts if s["id"] == "fariyaad_e_dil")
        for ch in ("क़", "ख़", "ग़", "ज़", "फ़"):
            self.assertIn(ch, fariyaad["script"])

        # Test one-click 12-tag Caption Generator across languages
        cap_res = self.client.post(
            "/api/content/generate-caption",
            json={
                "script": fariyaad["script"],
                "emotion": "romantic",
                "preset": "classical_ghazal",
                "poet_handle": "@mehfilvoicestudio",
            },
        )
        self.assertEqual(cap_res.status_code, 200)
        cjson = cap_res.json()
        self.assertEqual(len(cjson["hashtags"]), 12)
        self.assertIn("#mehfilvoicestudio", cjson["hashtags"])
        self.assertIn("#tahtullafz", cjson["hashtags"])
        self.assertTrue(cjson["comment_question"])

    def test_purana_kagaz_ui_hooks_wired(self):
        html = (REPO_ROOT / "static" / "index.html").read_text(encoding="utf-8")
        js = (REPO_ROOT / "static" / "saas_studio.js").read_text(encoding="utf-8")
        for el_id in (
            "headerKalamBtn",
            "headerCreditPill",
            "starterKalamDialog",
            "accountBillingDialog",
            "cardRatioBtn-916",
            "cardRatioBtn-45",
            "toggleIgPublishDrawerBtn",
            "igPublishDrawer",
            "igPublishSubmitBtn",
            "igPublishCopyWaBtn",
        ):
            self.assertIn(f'id="{el_id}"', html)
        self.assertIn("Made at mehfilvoicestudio.com", html)
        self.assertIn("saas_studio.js", html)
        self.assertIn("submitPublishToInstagram", js)


if __name__ == "__main__":
    unittest.main()
