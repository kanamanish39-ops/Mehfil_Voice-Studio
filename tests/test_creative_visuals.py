"""
Tests for Quota-Guarded Cloudflare Workers AI Literary Art Director (`Gemma 4` +
`FLUX.2 Klein 4B` multipart + `FLUX.1 Schnell` JSON `{prompt, steps}`) & Dual Fallback.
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
    def __init__(
        self,
        status_code: int,
        *,
        json_body=None,
        content: bytes = b"",
        content_type: str = "application/json",
    ):
        self.status_code = status_code
        self._json = json_body
        self.content = (
            content
            if content
            else (json.dumps(json_body).encode("utf-8") if json_body is not None else b"")
        )
        self.text = self.content.decode("utf-8", errors="ignore")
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

    def _signed_in_cookie(
        self,
        uid: str = "google:test-poet-42",
        email: str = "poet@example.com",
    ):
        secret = "unit-test-session-secret-0123456789abcdef"
        with patch.dict(os.environ, {"AUTH_SESSION_SECRET": secret}, clear=False):
            tok = issue_user_session_token(
                {"uid": uid, "email": email, "name": "Test Poet", "picture": ""}
            )
        return secret, tok

    def test_unconfigured_or_invalid_account_id_returns_200_dual_fallback(self):
        poem = "ख़ामोशी में भी इक ग़ज़ल छिपी होती है,\nदर्द-ए-दिल से शब-ए-ग़म सजी होती है।"
        with patch.dict(
            os.environ,
            {
                "CLOUDFLARE_ACCOUNT_ID": "",
                "CLOUDFLARE_AI_TOKEN": "",
                "CLOUDFLARE_API_TOKEN": "",
            },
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
            self.assertEqual(data["diagnostic_code"], "unconfigured")
            self.assertIn("CLOUDFLARE_ACCOUNT_ID", data["diagnostic_hint"])
            self.assertIn("ख़ामोशी", data["scenes"][0]["poem_line"])
            self.assertTrue(
                data["canva_url"].startswith("https://www.canva.com/templates/?query=")
            )
            self.assertTrue(
                data["adobe_express_url"].startswith("https://new.express.adobe.com/search?q=")
            )

        with patch.dict(
            os.environ,
            {"CLOUDFLARE_ACCOUNT_ID": "../../etc/passwd", "CLOUDFLARE_AI_TOKEN": "tok-abc"},
            clear=False,
        ):
            r_bad = self.client.post(
                "/api/visuals/render-scene",
                json={
                    "flux_prompt": "warm sandstone lamp",
                    "aspect_ratio": "1:1",
                    "scene_index": 1,
                    "poem_text": poem,
                },
            )
            self.assertEqual(r_bad.status_code, 200)
            self.assertTrue(r_bad.json()["fallback_mode"])
            self.assertEqual(r_bad.json()["diagnostic_code"], "unconfigured")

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
            json={
                "flux_prompt": "warm desert",
                "scene_index": 2,
                "slide_count": 2,
                "aspect_ratio": "1:1",
            },
        )
        self.assertEqual(r_render_guest_2.status_code, 403)
        self.assertTrue(r_render_guest_2.json().get("auth_required_for_carousel"))

    def test_gemma4_openai_envelope_and_klein4b_multipart_wire_format(self):
        fake_acct = "0123456789abcdef0123456789abcdef"
        fake_tok = "cf-secret-token-klein-999"
        poem = "रेगिस्तान की शाम में जब क़ाफ़िला रुका,\nरेत पर एक ख़ामोश दिया जल उठा।"
        secret, cookie_val = self._signed_in_cookie()

        # Gemma 4 OpenAI chat-completion envelope (`result.choices[0].message.content`)
        gemma_payload = {
            "result": {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "creative_rationale": "Paired golden desert dusk silhouette with a solitary brass diya mirroring quiet resolve.",
                                    "visual_medium": "35mm Warm Dusk Editorial Still",
                                    "global_palette": {
                                        "bg_hex": "#2C1D11",
                                        "accent_hex": "#F0D39A",
                                    },
                                    "recommended_frame": "mughal-filigree",
                                    "template_search_query": "golden desert twilight brass lamp",
                                    "continuity_bible": {
                                        "shared_world": "Thar dunes at blue-hour dusk",
                                        "lighting_progression": "amber dusk -> warm diya rim light",
                                        "camera_progression": "wide dune ridge -> intimate brass diya close-up",
                                    },
                                    "scenes": [
                                        {
                                            "scene_index": 1,
                                            "poem_line": "corrupted no-nuqta text ignored",
                                            "flux_prompt": "Wide solitary camel ridge small in lower third under vast Thar twilight sky, rain-streaked window, glowing brass lantern, " + ("rich sandstone grain texture, deep warm rim light across evening air, " * 14),
                                            "text_zone": "upper",
                                            "suggested_tint": "amber-dusk",
                                        },
                                        {
                                            "scene_index": 2,
                                            "poem_line": "ignored",
                                            "flux_prompt": "Close low-angle shot of brass diya resting on rippled desert sand at twilight",
                                            "text_zone": "lower",
                                            "suggested_tint": "golden-sand",
                                        },
                                    ],
                                }
                            )
                        }
                    }
                ]
            }
        }
        fake_jpeg = b"\xff\xd8\xff\xe0" + (b"\x01" * 420)
        captured_calls = []

        async def _fake_post(_self, url, **kwargs):
            captured_calls.append({"url": url, "headers": dict(kwargs.get("headers") or {}), "kwargs": kwargs})
            if "gemma-4" in url:
                return _FakeHttpxResponse(200, json_body=gemma_payload)
            return _FakeHttpxResponse(200, content=fake_jpeg, content_type="image/jpeg")

        with (
            patch.dict(
                os.environ,
                {
                    "CLOUDFLARE_ACCOUNT_ID": fake_acct,
                    "CLOUDFLARE_AI_TOKEN": fake_tok,
                    "AUTH_SESSION_SECRET": secret,
                    "CF_VISUALS_DAILY_SCENE_CAP": "85",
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
            self.assertEqual(d_json["director_model"], "@cf/google/gemma-4-26b-a4b-it")
            self.assertEqual(d_json["visual_medium"], "35mm Warm Dusk Editorial Still")
            self.assertEqual(d_json["recommended_frame"], "mughal-filigree")
            self.assertEqual(d_json["scenes"][0]["poem_line"], "रेगिस्तान की शाम में जब क़ाफ़िला रुका,")
            self.assertEqual(d_json["scenes"][1]["poem_line"], "रेत पर एक ख़ामोश दिया जल उठा।")
            self.assertEqual(d_json["scenes"][0]["text_zone"], "upper")
            self.assertEqual(d_json["scenes"][1]["text_zone"], "upper")
            self.assertNotIn("text_hex", d_json["global_palette"])
            self.assertLessEqual(len(d_json["scenes"][0]["flux_prompt"]), 850)
            self.assertNotIn("rain-streaked window", d_json["scenes"][0]["flux_prompt"].lower())
            self.assertIn("zero text", d_json["scenes"][0]["flux_prompt"].lower())
            self.assertNotIn(fake_tok, r_dir.text)

            # Render Slide 2 with Slide 1 reference image -> verify Klein 4B multipart + input_image_0 + NO steps/gateway
            ref_b64 = base64.b64encode(fake_jpeg).decode("ascii")
            try:
                self.client.cookies.set(USER_SESSION_COOKIE_NAME, cookie_val)
                r_img = self.client.post(
                    "/api/visuals/render-scene",
                    json={
                        "flux_prompt": d_json["scenes"][1]["flux_prompt"],
                        "aspect_ratio": "9:16",
                        "scene_index": 2,
                        "slide_count": 2,
                        "poem_text": poem,
                        "reference_image_data_url": f"data:image/jpeg;base64,{ref_b64}",
                    },
                )
            finally:
                self.client.cookies.clear()

            self.assertEqual(r_img.status_code, 200)
            img_json = r_img.json()
            self.assertFalse(img_json["fallback_mode"])
            self.assertEqual(img_json["model"], "@cf/black-forest-labs/flux-2-klein-4b")
            self.assertEqual(img_json["width"], 768)
            self.assertEqual(img_json["height"], 1344)
            self.assertTrue(img_json["image_data_url"].startswith("data:image/jpeg;base64,"))

            klein_call = [c for c in captured_calls if "flux-2-klein" in c["url"]][0]
            self.assertIsNone(klein_call["kwargs"].get("json"))
            self.assertIn("files", klein_call["kwargs"])
            field_names = [f[0] for f in klein_call["kwargs"]["files"]]
            self.assertIn("prompt", field_names)
            self.assertIn("width", field_names)
            self.assertIn("height", field_names)
            self.assertIn("input_image_0", field_names)
            self.assertNotIn("steps", field_names)
            self.assertNotIn("num_steps", field_names)
            self.assertNotIn("content-type", {k.lower() for k in klein_call["headers"]})
            self.assertNotIn("cf-aig-gateway-id", {k.lower() for k in klein_call["headers"]})

    def test_director_chain_and_flux1_schnell_fallback_strict_json_schema(self):
        fake_acct = "0123456789abcdef0123456789abcdef"
        fake_tok = "cf-secret-token-fallback-chain"
        poem = "चाँदनी रात में इक शमा जलती रही।"
        hit_models = []
        schnell_payloads = []
        fake_b64 = base64.b64encode(b"\xff\xd8\xff\xe0" + (b"\x01" * 400)).decode("ascii")

        glm_classic_payload = {
            "result": {
                "response": json.dumps(
                    {
                        "creative_rationale": "Brass oil flame warming nocturnal plaster arch.",
                        "visual_medium": "Hand-tinted Gouache Night Study",
                        "recommended_frame": "art-deco-brass",
                        "scenes": [
                            {
                                "scene_index": 1,
                                "flux_prompt": "Moonlit sandstone courtyard arch with warm brass oil lamp",
                                "text_zone": "lower",
                            }
                        ],
                    }
                )
            }
        }

        async def _fake_post(_self, url, **kwargs):
            hit_models.append(url.split("/ai/run/")[-1])
            if "gemma-4" in url:
                return _FakeHttpxResponse(403, json_body={"errors": [{"code": 5035, "message": "requires paid plan"}]})
            if "llama-4-scout" in url:
                return _FakeHttpxResponse(403, json_body={"errors": [{"code": 5016, "message": "accept terms"}]})
            if "glm-4.7-flash" in url:
                return _FakeHttpxResponse(200, json_body=glm_classic_payload)
            if "flux-2-klein" in url:
                return _FakeHttpxResponse(403, json_body={"errors": [{"code": 5035, "message": "paid tier required"}]})
            if "flux-1-schnell" in url:
                schnell_payloads.append(kwargs.get("json"))
                return _FakeHttpxResponse(200, json_body={"result": {"image": fake_b64}})
            return _FakeHttpxResponse(500)

        with (
            patch.dict(
                os.environ,
                {"CLOUDFLARE_ACCOUNT_ID": fake_acct, "CLOUDFLARE_AI_TOKEN": fake_tok},
                clear=False,
            ),
            patch("httpx.AsyncClient.post", new=_fake_post),
        ):
            r_dir = self.client.post(
                "/api/visuals/direct",
                json={"poem_text": poem, "aspect_ratio": "4:5", "slide_count": 1},
            )
            self.assertEqual(r_dir.status_code, 200)
            self.assertFalse(r_dir.json()["fallback_mode"])
            self.assertEqual(r_dir.json()["director_model"], "@cf/zai-org/glm-4.7-flash")
            self.assertEqual(
                hit_models[:3],
                [
                    "@cf/google/gemma-4-26b-a4b-it",
                    "@cf/meta/llama-4-scout-17b-16e-instruct",
                    "@cf/zai-org/glm-4.7-flash",
                ],
            )

            r_img = self.client.post(
                "/api/visuals/render-scene",
                json={"flux_prompt": "moonlit brass lamp", "aspect_ratio": "4:5", "scene_index": 1, "poem_text": poem},
            )
            self.assertEqual(r_img.status_code, 200)
            ij = r_img.json()
            self.assertFalse(ij["fallback_mode"])
            self.assertEqual(ij["model"], "@cf/black-forest-labs/flux-1-schnell")
            self.assertEqual(ij["width"], 1024)
            self.assertEqual(ij["height"], 1024)
            self.assertEqual(len(schnell_payloads), 1)
            # CRITICAL: flux-1-schnell payload MUST strictly contain ONLY `prompt` and `steps`
            self.assertEqual(set(schnell_payloads[0].keys()), {"prompt", "steps"})
            self.assertEqual(schnell_payloads[0]["steps"], 4)
            self.assertNotIn("width", schnell_payloads[0])
            self.assertNotIn("height", schnell_payloads[0])
            self.assertNotIn("seed", schnell_payloads[0])

    def test_cloudflare_error_codes_classified_with_zero_secret_leak_and_3040_retry(self):
        fake_acct = "0123456789abcdef0123456789abcdef"
        fake_tok = "cf-secret-token-errors-888"
        poem = "चाँदनी रात में इक शमा जलती रही।"
        scenario = {"status": 401, "body": {"errors": [{"code": 10000, "message": "Authentication error"}]}, "calls": 0}

        async def _fake_post(_self, url, **kwargs):
            scenario["calls"] += 1
            return _FakeHttpxResponse(scenario["status"], json_body=scenario["body"])

        with (
            patch.dict(
                os.environ,
                {"CLOUDFLARE_ACCOUNT_ID": fake_acct, "CLOUDFLARE_AI_TOKEN": fake_tok},
                clear=False,
            ),
            patch("httpx.AsyncClient.post", new=_fake_post),
        ):
            cases = [
                (401, {"errors": [{"code": 10000, "message": "Invalid token cf-secret-token-errors-888"}]}, "invalid_token_401", 1),
                (400, {"errors": [{"code": 3001, "message": "bad property"}]}, "bad_request_400", 2),
                (429, {"errors": [{"code": 3036, "message": "daily neurons exhausted"}]}, "daily_quota_exhausted_3036", 1),
                (403, {"errors": [{"code": 5016, "message": "license agreement required"}]}, "model_terms_5016", 3),
                (403, {"errors": [{"code": 5035, "message": "paid tier required"}]}, "paid_plan_required_5035", 3),
            ]
            for st, body, expected_code, expected_calls in cases:
                scenario["status"] = st
                scenario["body"] = body
                scenario["calls"] = 0
                r = self.client.post("/api/visuals/direct", json={"poem_text": poem, "aspect_ratio": "1:1", "slide_count": 1})
                self.assertEqual(r.status_code, 200)
                j = r.json()
                self.assertTrue(j["fallback_mode"])
                self.assertEqual(j["diagnostic_code"], expected_code)
                self.assertEqual(scenario["calls"], expected_calls)
                self.assertNotIn(fake_tok, r.text)
                self.assertNotIn(fake_acct, r.text)

            # Test 429/3040 on render-scene retries once and refunds quota
            scenario["status"] = 429
            scenario["body"] = {"errors": [{"code": 3040, "message": "capacity overloaded"}]}
            scenario["calls"] = 0
            r_3040 = self.client.post(
                "/api/visuals/render-scene",
                json={"flux_prompt": "warm sandstone arch", "aspect_ratio": "1:1", "scene_index": 1, "poem_text": poem},
            )
            self.assertEqual(r_3040.status_code, 200)
            self.assertEqual(r_3040.json()["diagnostic_code"], "capacity_busy_3040")
            self.assertEqual(scenario["calls"], 2)  # initial + 1 retry
            self.assertEqual(r_3040.json()["quota"]["global_used"], 0)

    def test_health_endpoint_and_owner_probe_guard(self):
        fake_acct = "0123456789abcdef0123456789abcdef"
        fake_tok = "cf-secret-token-health-777"
        with patch.dict(
            os.environ,
            {
                "CLOUDFLARE_ACCOUNT_ID": fake_acct,
                "CLOUDFLARE_AI_TOKEN": fake_tok,
                "OWNER_EMAILS": "owner@example.com",
            },
            clear=False,
        ):
            r_health = self.client.get("/api/visuals/health")
            self.assertEqual(r_health.status_code, 200)
            h = r_health.json()
            self.assertTrue(h["account_id_valid"])
            self.assertTrue(h["ai_token_set"])
            self.assertEqual(h["director_model"], "@cf/google/gemma-4-26b-a4b-it")
            self.assertEqual(h["image_model"], "@cf/black-forest-labs/flux-2-klein-4b")
            self.assertEqual(h["daily_scene_cap"], 85)
            self.assertNotIn(fake_tok, r_health.text)
            self.assertNotIn(fake_acct, r_health.text)

            # Non-owner blocked from `?probe=1` when prod auth enforced
            with patch("main.is_production_auth_enforced", return_value=True):
                r_unauth_probe = self.client.get("/api/visuals/health?probe=1")
                self.assertEqual(r_unauth_probe.status_code, 403)

                owner_sec, owner_cookie = self._signed_in_cookie(
                    uid="google:owner-1",
                    email="owner@example.com",
                )
                async def _ok_probe(_self, url, **kwargs):
                    return _FakeHttpxResponse(200, json_body={"result": {"choices": [{"message": {"content": "OK"}}]}})

                with (
                    patch.dict(os.environ, {"AUTH_SESSION_SECRET": owner_sec}, clear=False),
                    patch("httpx.AsyncClient.post", new=_ok_probe),
                ):
                    try:
                        self.client.cookies.set(USER_SESSION_COOKIE_NAME, owner_cookie)
                        r_owner_probe = self.client.get("/api/visuals/health?probe=1")
                    finally:
                        self.client.cookies.clear()
                    self.assertEqual(r_owner_probe.status_code, 200)
                    op = r_owner_probe.json()
                    self.assertTrue(op["probe_ok"])
                    self.assertEqual(op["status_code"], 200)
                    self.assertEqual(op["diagnostic_code"], "ok")
                    self.assertNotIn(fake_tok, r_owner_probe.text)

    def test_privacy_disclosure_and_studio_frontend_wiring(self):
        priv_html = self.client.get("/privacy-policy").text
        self.assertIn("Cloudflare Workers AI", priv_html)
        self.assertIn("zero-training retention", priv_html)

        studio_html = self.client.get("/studio").text
        for needle in (
            "app.js?v=29.1",
            "insta-card.js?v=2.5",
            "publish_ui.js?v=6.9",
            "voice_clone_studio.js?v=2.2",
            "style.css?v=29.0",
            'id="instaCardModal"',
            'id="openVisualStudioBtn"',
            'id="pubManualCoverDrawer"',
            'id="pubUnifiedPreviewSection"',
            'id="generateStopBtn"',
            'id="sampleStopBtn"',
            'id="quickSampleRestartBtn"',
            'id="composerMiniRestartBtn"',
            'id="recitRestartBtn"',
            'id="studioWizardNav"',
            'id="wizardStep1Panel"',
            'id="wizardStep2Panel"',
            'id="wizardStep3Panel"',
            'id="wizardSkipAudioBtn"',
            'id="wizardNextStep1Btn"',
            'id="wizardPrevStep2Btn"',
            'id="wizardNextStep2Btn"',
            'id="wizardPrevStep3BottomBtn"',
            'id="pubPreviewTabList"',
            'id="pubTabPostCoverBtn"',
            'id="pubTabReelBtn"',
            'id="pubPostCoverPreviewPane"',
            'id="pubReelPreviewPane"',
            'id="pubAttachedPreviewImg"',
            'id="pubReelFrame0Canvas"',
            'id="pubReelVideo"',
            'id="pubAudioReadinessBar"',
            'id="pubGoToVoiceStageBtn"',
            'id="pubDownloadPostPngBtn"',
            'id="pubRenderReelBtn"',
            'id="pubDownloadMp3Link"',
            'id="pubAlsoUseReelBgToggle"',
            'id="pubCoverSubtitle"',
            'id="instaApplyPublishStudioBtn"',
            'id="instaCraftBadge"',
            'id="instaPositionGroup"',
            'id="instaTabAiBtn"',
            'id="instaTabCustomBtn"',
            'id="instaTabFallbackBtn"',
            'id="instaOverlayModeGroup"',
            'id="instaCandidateStrip"',
            'id="instaPublishTray"',
            'id="instaTemplateImportInput"',
            'id="instaCustomDropZone"',
            'id="instaPinCoverSlideBtn"',
            'id="instaJumpCoverStudioBtn"',
            'id="instaCoverSyncBadge"',
            'id="pubCoverSyncBar"',
            'id="pubCoverSyncModeGroup"',
            'id="pubCoverResyncBtn"',
            'id="pubVisualSyncPill"',
            'accept="image/png,image/jpeg,image/webp"',
            "Charm:wght@400;700",
            "Great+Vibes",
            "Noto+Serif+Devanagari:wght@400;500;600;700",
        ):
            self.assertIn(needle, studio_html)

        self.assertEqual(studio_html.count('id="openVisualStudioBtn"'), 1)
        for removed_id in (
            'id="stageVisualStudioBtn"',
            'id="mainAttachedPostCard"',
            'id="stagePostThumbCanvas"',
            'id="stageReelVideoWrap"',
            'id="stageReelVideo"',
            'id="previewStageReelBtn"',
        ):
            self.assertNotIn(removed_id, studio_html)

        sw_js = (ROOT_DIR / "static" / "sw.js").read_text(encoding="utf-8")
        self.assertIn("mehfil-shell-v26", sw_js)
        app_js = (ROOT_DIR / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn('reciteMasterBtn: "🎙️ Recite & Master"', app_js)
        self.assertNotIn("Recite &amp; Master MP3", studio_html)
        self.assertNotIn("Recite & Master MP3", app_js)
        gen_m = re.search(r"async function generateSpeech\([^)]*\)\s*\{(?P<body>.*?)\n\}\n", app_js, re.DOTALL)
        self.assertIsNotNone(gen_m)
        gen_body = gen_m.group("body")
        self.assertNotIn("openRecitationModal", gen_body)
        self.assertNotIn("openReciteMasterHandoff", gen_body)
        self.assertNotIn("openPublishDialog", gen_body)
        self.assertNotIn("setStudioWizardStep(3", gen_body)

        ids = re.findall(r'\bid="([^"]+)"', studio_html)
        dups = {i for i in ids if ids.count(i) > 1}
        self.assertEqual(dups, set(), f"Duplicate HTML IDs found: {dups}")

        insta_js = (ROOT_DIR / "static" / "insta-card.js").read_text(encoding="utf-8")
        pub_js = (ROOT_DIR / "static" / "publish_ui.js").read_text(encoding="utf-8")
        self.assertNotIn("cursive", insta_js)
        for token in (
            "mehfil_visual_posts_v1",
            "from-image",
            "mehfil:post-asset-updated",
            "mehfil:visual-cover-sync",
            "getCoverSyncPayload",
            "renderVisualToCanvas",
            "coverSlideIndex",
            "_chooseCalmestTextZone",
            "renderAndAttachSlide",
            "overlayMode",
            "syncPoemEditsIfNeeded",
            "drawZeroTofuSignOff",
            "sanitizeSignOffText",
            "readySlides",
        ):
            self.assertIn(token, insta_js)
        for pub_token in (
            "MehfilCoverSync",
            "ensureFrameZeroReady",
            "_drawAmbientSoftBleedAsIs",
            "_closeBitmapSafely",
            "mehfil:visual-cover-sync",
            "setPreviewTab",
            "syncPostCoverPreviewPane",
            "syncAudioReadinessUi",
            "setRenderedReelPreview",
            "computeSlideTimeline",
            "drawSyncedReelFrame",
            "bakeAllSyncedSlides",
            "invalidateReelCache",
        ):
            self.assertIn(pub_token, pub_js)

    def test_reasoning_model_think_strip_null_content_and_400_minimal_retry(self):
        # 1) <think> block containing curly braces must NOT break JSON extraction
        think_wrapped = (
            "<think>Wait, let me consider {example: invalid json here} and colors.</think>\n"
            "Here is your scene plan:\n"
            "```json\n"
            '{"creative_rationale": "Muted brass courtyard glow.", "scenes": [{"scene_index": 1, "flux_prompt": "Calm desert sandstone courtyard", "text_zone": "upper"}]}\n'
            "```\nTrailing note {foo}."
        )
        parsed_t = cv._extract_json_object(think_wrapped)
        self.assertIsNotNone(parsed_t)
        self.assertEqual(parsed_t["creative_rationale"], "Muted brass courtyard glow.")
        self.assertEqual(parsed_t["scenes"][0]["text_zone"], "upper")

        # 2) content: null + JSON inside reasoning_content (and list content parts)
        glm_null_content = {
            "result": {
                "choices": [
                    {
                        "message": {
                            "content": None,
                            "reasoning_content": '{"creative_rationale": "From reasoning fallback", "scenes": [{"scene_index": 1, "flux_prompt": "Night verandah lantern", "text_zone": "lower"}]}',
                        },
                        "finish_reason": "stop",
                    }
                ]
            }
        }
        cands = cv._extract_ai_text_candidates(glm_null_content)
        self.assertEqual(len(cands), 1)
        self.assertEqual(cv._extract_json_object(cands[0])["scenes"][0]["text_zone"], "lower")

        # 3) Typed content list + 400 optional-param auto-strip retry on Gemma 4
        fake_acct = "0123456789abcdef0123456789abcdef"
        fake_tok = "cf-secret-token-reason-555"
        seen_bodies = []

        async def _fake_post(_self, url, **kwargs):
            body = kwargs.get("json") or {}
            seen_bodies.append(body)
            if "chat_template_kwargs" in body or "response_format" in body:
                return _FakeHttpxResponse(400, json_body={"errors": [{"code": 3001, "message": "unsupported optional kwarg"}]})
            return _FakeHttpxResponse(
                200,
                json_body={
                    "result": {
                        "choices": [
                            {
                                "message": {
                                    "content": [
                                        {"type": "thinking", "text": "internal scratchpad"},
                                        {
                                            "type": "text",
                                            "text": '{"creative_rationale": "Warm sandstone arch", "visual_medium": "35mm Film", "scenes": [{"scene_index": 1, "flux_prompt": "Sandstone arch dusk", "text_zone": "upper"}]}',
                                        },
                                    ]
                                }
                            }
                        ]
                    }
                },
            )

        with (
            patch.dict(
                os.environ,
                {"CLOUDFLARE_ACCOUNT_ID": fake_acct, "CLOUDFLARE_AI_TOKEN": fake_tok},
                clear=False,
            ),
            patch("httpx.AsyncClient.post", new=_fake_post),
        ):
            r = self.client.post(
                "/api/visuals/direct",
                json={"poem_text": "ख़ामोशी में भी इक ग़ज़ल छिपी होती है।", "aspect_ratio": "1:1", "slide_count": 1},
            )
            self.assertEqual(r.status_code, 200)
            j = r.json()
            self.assertFalse(j["fallback_mode"])
            self.assertEqual(j["director_model"], "@cf/google/gemma-4-26b-a4b-it")
            self.assertEqual(j["creative_rationale"], "Warm sandstone arch")
            self.assertEqual(len(seen_bodies), 2)
            self.assertFalse(seen_bodies[0]["chat_template_kwargs"]["enable_thinking"])
            self.assertGreaterEqual(seen_bodies[0]["max_tokens"], 2048)
            self.assertNotIn("chat_template_kwargs", seen_bodies[1])
            self.assertNotIn("response_format", seen_bodies[1])
            self.assertNotIn(fake_tok, cv._summarize_malformed_payload({"result": {"choices": [{"message": {"content": fake_tok}}]}}))

    def test_multislide_reel_timeline_sanitizer_and_ffmpeg_render(self):
        import io
        import math
        import tempfile
        import wave
        from PIL import Image
        from backend.config import OUTPUT_STATIC_DIR
        from backend.reel_exporter import compute_slide_timeline, _sanitize_poet_signoff, export_reel_mp4

        self.assertEqual(_sanitize_poet_signoff("✍️ — M4N15H"), "M4N15H")
        self.assertEqual(_sanitize_poet_signoff("  ✦ – Mir  "), "Mir")

        ivs_1, cf_1 = compute_slide_timeline([{"char_weight": 0, "overlay_mode": "asIs"}], 4.5)
        self.assertEqual(cf_1, 0.0)
        self.assertEqual(ivs_1, [{"index": 0, "start_sec": 0.0, "end_sec": 4.5}])

        ivs_asis, cf_asis = compute_slide_timeline(
            [{"char_weight": 0, "overlay_mode": "asIs"}] * 3,
            4.5,
        )
        self.assertEqual(len(ivs_asis), 3)
        self.assertTrue(all(not math.isnan(iv["start_sec"]) and not math.isnan(iv["end_sec"]) for iv in ivs_asis))
        self.assertAlmostEqual(ivs_asis[-1]["end_sec"], 4.5, places=3)
        self.assertLessEqual(cf_asis, 0.38)

        ivs_short, cf_short = compute_slide_timeline(
            [{"char_weight": 5}, {"char_weight": 20}, {"char_weight": 5}],
            1.5,
        )
        self.assertLessEqual(cf_short, 0.175)
        self.assertAlmostEqual(ivs_short[-1]["end_sec"], 1.5, places=3)

        def _solid_jpg_b64(rgb):
            im = Image.new("RGB", (360, 640), rgb)
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=88)
            return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

        with tempfile.TemporaryDirectory() as td:
            wav_p = Path(td) / "tone.wav"
            with wave.open(str(wav_p), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                wf.writeframes(b"\x01\x00" * (16000 * 3))
            audio_local = OUTPUT_STATIC_DIR / f"_test_ms_{os.getpid()}.wav"
            audio_local.write_bytes(wav_p.read_bytes())
            res = None
            try:
                s1 = _solid_jpg_b64((22, 34, 56))
                s2 = _solid_jpg_b64((19, 41, 36))
                s3 = _solid_jpg_b64((243, 231, 211))

                from backend import reel_exporter as re_mod

                seen_filtergraphs = []
                real_run = re_mod.subprocess.run

                def _spy_run(cmd_args, *args, **kwargs):
                    if isinstance(cmd_args, list) and "-filter_complex" in cmd_args:
                        fc_idx = cmd_args.index("-filter_complex")
                        seen_filtergraphs.append(str(cmd_args[fc_idx + 1]))
                    return real_run(cmd_args, *args, **kwargs)

                with (
                    patch.dict(os.environ, {"RENDER": "true"}, clear=False),
                    patch("backend.services.r2_storage.is_r2_configured", return_value=False),
                    patch.object(re_mod.subprocess, "run", side_effect=_spy_run),
                ):
                    res = export_reel_mp4(
                        frame_data_url=s1,
                        cover_image_b64=s1,
                        audio_url=f"/static/output/{audio_local.name}",
                        aspect_ratio="9:16",
                        include_waveform=True,
                        pre_stamped=True,
                        slides=[
                            {"image_b64": s1, "char_weight": 30, "overlay_mode": "calligraphy", "is_dark_scene": True, "waveform_box": {"x": 194, "y": 1006, "width": 692, "height": 64}},
                            {"image_b64": s2, "char_weight": 34, "overlay_mode": "calligraphy", "is_dark_scene": True, "waveform_box": {"x": 194, "y": 1060, "width": 692, "height": 64}},
                            {"image_b64": s3, "char_weight": 28, "overlay_mode": "calligraphy", "is_dark_scene": False, "waveform_box": {"x": 194, "y": 1006, "width": 692, "height": 64}},
                        ],
                    )
                self.assertTrue(res["success"])
                self.assertEqual((res["width"], res["height"]), (1080, 1920))
                self.assertGreater(res["file_size_bytes"], 3000)
                self.assertGreaterEqual(len(seen_filtergraphs), 1)
                for fc in seen_filtergraphs:
                    self.assertFalse(fc.startswith(";"), f"Leading semicolon in filtergraph: {fc}")
                    self.assertFalse(fc.endswith(";"), f"Trailing semicolon in filtergraph (FFmpeg 5.x fatal): {fc}")
                    self.assertNotIn(";;", fc, f"Empty filter chain in filtergraph: {fc}")
                    self.assertTrue(all(seg.strip() for seg in fc.split(";")))
            finally:
                audio_local.unlink(missing_ok=True)
                if isinstance(res, dict):
                    for key in ("reel_url", "local_cover_url"):
                        u = str(res.get(key) or "").split("?")[0]
                        if u:
                            (OUTPUT_STATIC_DIR / Path(u).name).unlink(missing_ok=True)

    def test_reel_exporter_protects_active_audio_and_low_mem_semaphore(self):
        import os
        import time
        from pathlib import Path
        from unittest.mock import patch
        from backend import reel_exporter as re_mod
        from backend.config import OUTPUT_STATIC_DIR

        with patch.dict(os.environ, {"MEHFIL_LOW_MEM_FFMPEG": "1"}, clear=False):
            self.assertTrue(re_mod._is_constrained_runtime())
            self.assertIs(re_mod._get_reel_encode_semaphore(), re_mod._CONSTRAINED_REEL_SEMAPHORE)
        with patch.dict(os.environ, {"MEHFIL_LOW_MEM_FFMPEG": "0", "RENDER": "true"}, clear=False):
            self.assertFalse(re_mod._is_constrained_runtime())

        protected = OUTPUT_STATIC_DIR / f"_test_active_{os.getpid()}.mp3"
        stale = OUTPUT_STATIC_DIR / f"_test_stale_{os.getpid()}.mp3"
        try:
            protected.write_bytes(b"ID3test")
            stale.write_bytes(b"ID3old")
            old_ts = time.time() - 7200
            os.utime(protected, (old_ts, old_ts))
            os.utime(stale, (old_ts, old_ts))

            re_mod._cleanup_old_reels(max_age_seconds=300, exclude_names={protected.name})
            self.assertTrue(protected.exists(), "Active input audio should never be purged mid-export")
            self.assertFalse(stale.exists(), "Unreferenced stale MP3 older than threshold should be cleaned")
        finally:
            protected.unlink(missing_ok=True)
            stale.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
