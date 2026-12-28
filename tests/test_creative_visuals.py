"""
Tests for Quota-Guarded Cloudflare Workers AI Literary Art Director & Dual Zero-Cost Fallback.
Mocks all external Workers AI HTTP calls cleanly (`httpx`) — zero live AI quota consumed.
"""

from __future__ import annotations

import base64
import json
import os
import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import main  # noqa: E402
from backend.services import creative_visuals as cv  # noqa: E402
from backend.services import rate_limit  # noqa: E402
from backend.services.user_auth import USER_SESSION_COOKIE_NAME, issue_user_session_token  # noqa: E402


class _FakeHttpxResponse:
    def __init__(self, status_code: int, *, json_body=None, content: bytes = b"", content_type: str = "application/json"):
        self.status_code = status_code
        self._json = json_body
        self.content = content if content else (json.dumps(json_body).encode("utf-8") if json_body is not None else b"")
        self.headers = {"content-type": content_type}

    def json(self):
        if self._json is not None:
            return self._json
        return json.loads(self.content.decode("utf-8"))


class CreativeVisualsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(main.app)

    def setUp(self):
        cv.reset_visuals_quota_state_for_tests()
        with rate_limit._SLIDING_LOCK:
            rate_limit._SLIDING_BUCKETS.clear()

    def _signed_in_cookie(self, uid: str = "google:test-poet-42", email: str = "poet@example.com"):
        secret = "unit-test-session-secret-0123456789abcdef"
        with patch.dict(os.environ, {"AUTH_SESSION_SECRET": secret}, clear=False):
            tok = issue_user_session_token({"uid": uid, "email": email, "name": "Test Poet", "picture": ""})
        return secret, tok

    def test_unconfigured_or_invalid_account_id_returns_200_dual_fallback(self):
        poem = "ख़ामोशी में भी इक ग़ज़ल छिपी होती है,\nदर्द-ए-दिल से शब-ए-ग़म सजी होती है।"
        # 1) Unconfigured env
        with patch.dict(
            os.environ,
            {"CLOUDFLARE_ACCOUNT_ID": "", "CLOUDFLARE_AI_TOKEN": "", "CLOUDFLARE_API_TOKEN": ""},
            clear=False,
        ):
            r = self.client.post(
                "/api/visuals/direct",
                json={"poem_text": poem, "aspect_ratio": "4:5", "slide_count": 1},
            )
            self.assertEqual(r.status_code, 200)
            data = r.json()
            self.assertTrue(data["fallback_mode"])
            self.assertEqual(data["fallback_provider"], "photo_or_canva_adobe_express")
            self.assertEqual(data["fallback_reason"], "unconfigured")
            self.assertIn("ख़ामोशी", data["scenes"][0]["poem_line"])
            self.assertTrue(data["canva_url"].startswith("https://www.canva.com/templates/?query="))
            self.assertTrue(data["adobe_express_url"].startswith("https://new.express.adobe.com/search?q="))

        # 2) Malformed account ID (SSRF / path traversal rejected -> fallback)
        with patch.dict(
            os.environ,
            {"CLOUDFLARE_ACCOUNT_ID": "../../etc/passwd", "CLOUDFLARE_AI_TOKEN": "tok-abc"},
            clear=False,
        ):
            r_bad = self.client.post(
                "/api/visuals/render-scene",
                json={"flux_prompt": "warm sandstone lamp", "aspect_ratio": "1:1", "scene_index": 1, "poem_text": poem},
            )
            self.assertEqual(r_bad.status_code, 200)
            self.assertTrue(r_bad.json()["fallback_mode"])
            self.assertEqual(r_bad.json()["fallback_reason"], "unconfigured")

    def test_guest_carousel_blocked_and_slide_count_4_rejected(self):
        poem = "रेगिस्तान में चलते क़ाफ़िले रुकते नहीं।\nदिल के चिराग़ हवाओं से बुझते नहीं।"
        r4 = self.client.post(
            "/api/visuals/direct",
            json={"poem_text": poem, "slide_count": 4, "aspect_ratio": "1:1"},
        )
        self.assertEqual(r4.status_code, 422)

        r_guest_2 = self.client.post(
            "/api/visuals/direct",
            json={"poem_text": poem, "slide_count": 2, "aspect_ratio": "1:1"},
        )
        self.assertEqual(r_guest_2.status_code, 403)
        self.assertTrue(r_guest_2.json().get("auth_required_for_carousel"))

        r_render_guest_2 = self.client.post(
            "/api/visuals/render-scene",
            json={"flux_prompt": "warm desert", "scene_index": 2, "slide_count": 2, "aspect_ratio": "1:1"},
        )
        self.assertEqual(r_render_guest_2.status_code, 403)
        self.assertTrue(r_render_guest_2.json().get("auth_required_for_carousel"))

    def test_primary_ai_director_and_render_with_mocked_httpx(self):
        fake_acct = "0123456789abcdef0123456789abcdef"
        fake_tok = "cf-secret-token-never-echo-999"
        poem = "रेगिस्तान की शाम में जब क़ाफ़िला रुका,\nरेत पर एक ख़ामोश दिया जल उठा।"
        secret, cookie_val = self._signed_in_cookie()

        llm_payload = {
            "result": {
                "response": json.dumps(
                    {
                        "director_rationale": "Paired golden Thar desert dunes at twilight with the warm brass lamp motif.",
                        "dominant_palette": {"bg_hex": "#2C1D11", "accent_hex": "#D9A462", "text_hex": "#F8EFE2"},
                        "recommended_frame": "mughal-filigree",
                        "template_search_query": "golden desert twilight brass lamp",
                        "scenes": [
                            {
                                "scene_index": 1,
                                "poem_line": "corrupted no-nuqta line that server must ignore",
                                "flux_prompt": "Warm Rajasthani desert dunes at twilight, rain-streaked window, glowing ember lamp",
                                "text_zone": "lower",
                                "suggested_tint": "amber-dusk",
                            },
                            {
                                "scene_index": 2,
                                "poem_line": "line 2",
                                "flux_prompt": "Close low-angle shot of small brass diya on warm sand dunes at dusk",
                                "text_zone": "upper",
                                "suggested_tint": "golden-sand",
                            },
                        ],
                    }
                )
            }
        }
        fake_png = b"\x89PNG\r\n\x1a\n" + (b"\x00" * 400)

        async def _fake_post(_self, url, **kwargs):
            if "llama" in url:
                return _FakeHttpxResponse(200, json_body=llm_payload)
            return _FakeHttpxResponse(200, content=fake_png, content_type="image/png")

        with (
            patch.dict(
                os.environ,
                {
                    "CLOUDFLARE_ACCOUNT_ID": fake_acct,
                    "CLOUDFLARE_AI_TOKEN": fake_tok,
                    "AUTH_SESSION_SECRET": secret,
                    "CF_VISUALS_DAILY_SCENE_CAP": "140",
                },
                clear=False,
            ),
            patch("httpx.AsyncClient.post", new=_fake_post),
        ):
            try:
                self.client.cookies.set(USER_SESSION_COOKIE_NAME, cookie_val)
                r_dir = self.client.post(
                    "/api/visuals/direct",
                    json={
                        "poem_text": poem,
                        "aspect_ratio": "9:16",
                        "slide_count": 2,
                        "voice_name": "Kabir",
                        "voice_tone": "Deep Nostalgic",
                        "voice_gender": "male",
                        "mood_hint": "warm twilight\ndunes",
                    },
                )
            finally:
                self.client.cookies.clear()
            self.assertEqual(r_dir.status_code, 200)
            d_json = r_dir.json()
            self.assertFalse(d_json["fallback_mode"])
            self.assertEqual(d_json["recommended_frame"], "mughal-filigree")
            self.assertEqual(len(d_json["scenes"]), 2)
            # Server enforces verbatim NFC poem beats (including nuqta) AND enforces center on 9:16
            self.assertEqual(d_json["scenes"][0]["poem_line"], "रेगिस्तान की शाम में जब क़ाफ़िला रुका,")
            self.assertEqual(d_json["scenes"][1]["poem_line"], "रेत पर एक ख़ामोश दिया जल उठा।")
            self.assertEqual(d_json["scenes"][0]["text_zone"], "center")
            self.assertEqual(d_json["scenes"][1]["text_zone"], "center")
            self.assertNotIn("rain-streaked window", d_json["scenes"][0]["flux_prompt"].lower())
            self.assertIn("no text", d_json["scenes"][0]["flux_prompt"].lower())
            self.assertNotIn(fake_tok, r_dir.text)

            try:
                self.client.cookies.set(USER_SESSION_COOKIE_NAME, cookie_val)
                r_img = self.client.post(
                    "/api/visuals/render-scene",
                    json={
                        "flux_prompt": d_json["scenes"][0]["flux_prompt"],
                        "aspect_ratio": "9:16",
                        "scene_index": 1,
                        "slide_count": 2,
                        "poem_text": poem,
                    },
                )
            finally:
                self.client.cookies.clear()
            self.assertEqual(r_img.status_code, 200)
            img_json = r_img.json()
            self.assertFalse(img_json["fallback_mode"])
            self.assertEqual(img_json["width"], 768)
            self.assertEqual(img_json["height"], 1344)
            self.assertTrue(img_json["image_data_url"].startswith("data:image/png;base64,"))
            self.assertNotIn(fake_tok, r_img.text)

    def test_daily_cap_and_429_refund_trigger_graceful_200_fallback(self):
        fake_acct = "0123456789abcdef0123456789abcdef"
        fake_tok = "cf-secret-token-cap-test"
        poem = "चाँदनी रात में इक शमा जलती रही।"
        fake_b64 = base64.b64encode(b"\xff\xd8\xff\xe0" + (b"\x01" * 400)).decode("ascii")
        calls = {"count": 0, "mode": "ok"}

        async def _fake_post(_self, url, **kwargs):
            calls["count"] += 1
            if calls["mode"] == "429":
                return _FakeHttpxResponse(429, json_body={"success": False, "errors": [{"message": "rate limit"}]})
            return _FakeHttpxResponse(200, json_body={"result": {"image": fake_b64}})

        with (
            patch.dict(
                os.environ,
                {
                    "CLOUDFLARE_ACCOUNT_ID": fake_acct,
                    "CLOUDFLARE_AI_TOKEN": fake_tok,
                    "CF_VISUALS_DAILY_SCENE_CAP": "2",
                },
                clear=False,
            ),
            patch("httpx.AsyncClient.post", new=_fake_post),
        ):
            # 1) Upstream 429 refunds reservation cleanly & returns HTTP 200 fallback
            calls["mode"] = "429"
            r_429 = self.client.post(
                "/api/visuals/render-scene",
                json={"flux_prompt": "moonlit brass lamp", "aspect_ratio": "1:1", "scene_index": 1, "poem_text": poem},
            )
            self.assertEqual(r_429.status_code, 200)
            self.assertTrue(r_429.json()["fallback_mode"])
            self.assertEqual(r_429.json()["fallback_reason"], "upstream_rate_limit")
            self.assertEqual(r_429.json()["quota"]["global_used"], 0)

            # 2) Consume the 2 daily slots
            calls["mode"] = "ok"
            for idx in range(2):
                r_ok = self.client.post(
                    "/api/visuals/render-scene",
                    json={"flux_prompt": "moonlit brass lamp", "aspect_ratio": "4:5", "scene_index": 1, "poem_text": poem},
                )
                self.assertEqual(r_ok.status_code, 200, idx)
                self.assertFalse(r_ok.json()["fallback_mode"])
                self.assertEqual(r_ok.json()["mime"], "image/jpeg")

            # 3) 3rd request hits daily cap BEFORE making external call
            before_calls = calls["count"]
            r_cap = self.client.post(
                "/api/visuals/render-scene",
                json={"flux_prompt": "moonlit brass lamp", "aspect_ratio": "4:5", "scene_index": 1, "poem_text": poem},
            )
            self.assertEqual(r_cap.status_code, 200)
            self.assertTrue(r_cap.json()["fallback_mode"])
            self.assertEqual(r_cap.json()["fallback_reason"], "daily_quota_exhausted")
            self.assertEqual(calls["count"], before_calls)

    def test_privacy_disclosure_and_studio_frontend_wiring(self):
        priv_html = self.client.get("/privacy-policy").text
        self.assertIn("Cloudflare Workers AI", priv_html)
        self.assertIn("zero-training retention", priv_html)
        self.assertIn("never sold or used for third-party AI model training", priv_html)

        studio_html = self.client.get("/studio").text
        for needle in (
            "insta-card.js?v=1.0",
            "id=\"instaCardModal\"",
            "id=\"openVisualStudioBtn\"",
            "id=\"stageVisualStudioBtn\"",
            "Charm:wght@400;700",
            "Great+Vibes",
        ):
            self.assertIn(needle, studio_html)

        # Zero duplicate HTML IDs
        ids = re.findall(r'\bid="([^"]+)"', studio_html)
        dups = {i for i in ids if ids.count(i) > 1}
        self.assertEqual(dups, set(), f"Duplicate HTML IDs found: {dups}")

        # Zero bare `cursive` CSS generic fallback in insta-card.js or style.css
        insta_js = (ROOT_DIR / "static" / "insta-card.js").read_text(encoding="utf-8")
        self.assertNotIn("cursive", insta_js)


if __name__ == "__main__":
    unittest.main()
