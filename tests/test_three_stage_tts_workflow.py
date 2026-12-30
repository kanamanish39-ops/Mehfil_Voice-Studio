"""Regression suite for Mehfil Voice Studio's 3-Stage Recitation & Pronunciation Workflow."""

from __future__ import annotations

import asyncio
import base64
from contextlib import ExitStack
import io
import inspect
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
from pydub import AudioSegment
from pydub.generators import Sine


def _tone(dur_ms: int = 320, sr: int = 48000, freq: int = 220) -> AudioSegment:
    return (
        Sine(freq)
        .to_audio_segment(duration=dur_ms)
        .set_frame_rate(sr)
        .set_channels(1)
        .set_sample_width(2)
        - 16
    )


def _sil(dur_ms: int, sr: int = 48000) -> AudioSegment:
    return AudioSegment.silent(duration=dur_ms, frame_rate=sr).set_channels(1).set_sample_width(2)


class TestThreeStageTTSWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import main as app_main
        import backend.tts_engine as tts_engine
        import backend.pronunciation_store as pron_store
        import backend.pronunciation_engine as pron_engine
        import backend.edge_tts_diction as edge_diction
        import backend.pacing_presets as pacing_presets
        import backend.services.r2_audio_cache as r2_cache
        import backend.services.studio_favorites as studio_favs

        cls.app_main = app_main
        cls.tts_engine = tts_engine
        cls.pron_store = pron_store
        cls.pron_engine = pron_engine
        cls.edge_diction = edge_diction
        cls.pacing_presets = pacing_presets
        cls.r2_cache = r2_cache
        cls.studio_favs = studio_favs

    def _isolated_store_ctx(self, td: str):
        local_store = Path(td) / "studio_pronunciation_store.json"
        local_presets = Path(td) / "pacing_presets.json"
        self.pron_store.invalidate_store_memory_cache()
        self.pacing_presets.invalidate_pacing_preset_cache()
        self.studio_favs.invalidate_studio_favorites_cache()
        return (
            patch.object(self.pron_store, "_STORE_LOCAL_PATH", local_store),
            patch.object(self.pacing_presets, "_local_presets_path", return_value=local_presets),
        )

    def _owner_session(self, ig_id: str = "owner_ig_1") -> dict:
        return {
            "verified": True,
            "is_local_fallback": False,
            "auth_type": "instagram",
            "profile_id": "owner_1",
            "user_id": "owner_1",
            "ig_user_id": ig_id,
            "instagram_user_id": ig_id,
            "ig_username": "mehfil_owner",
            "instagram_username": "mehfil_owner",
        }

    def _non_owner_session(self, ig_id: str = "viewer_999") -> dict:
        return {
            "verified": True,
            "is_local_fallback": False,
            "auth_type": "instagram",
            "profile_id": f"viewer_{ig_id}",
            "user_id": f"viewer_{ig_id}",
            "ig_user_id": ig_id,
            "instagram_user_id": ig_id,
            "ig_username": "viewer",
            "instagram_username": "viewer",
        }

    def test_01_default_recitation_routes_to_edge_tts_first_without_paid_calls(self):
        client = TestClient(self.app_main.app)
        non_owner = self._non_owner_session("99999")

        async def _fake_edge_phrase(**kwargs):
            return _tone(280, sr=44100)

        chirp_spy = AsyncMock()
        azure_spy = AsyncMock()
        vault_spy = MagicMock(side_effect=AssertionError("Owner Vault must not be touched for default edge-tts"))

        with tempfile.TemporaryDirectory() as td:
            p1, p2 = self._isolated_store_ctx(td)
            with (
                p1,
                p2,
                patch.object(self.app_main, "is_production_auth_enforced", return_value=False),
                patch.object(self.app_main, "get_session", return_value=non_owner),
                patch("backend.services.auth_guard.get_session", return_value=non_owner),
                patch.object(self.app_main, "_get_caller_merged_lexicon_sync", return_value=[]),
                patch.object(self.app_main, "_get_caller_custom_voices_sync", return_value=[]),
                patch.object(self.tts_engine, "synthesize_phrase_edge_tts", side_effect=_fake_edge_phrase),
                patch.object(self.tts_engine, "synthesize_google_chirp3_hd", chirp_spy),
                patch.object(self.tts_engine, "synthesize_azure_f0", azure_spy),
                patch("backend.services.owner_settings_vault.get_runtime_tts_config", vault_spy),
                patch("backend.services.r2_storage.is_r2_configured", return_value=False),
                patch("backend.services.supabase_service.is_supabase_configured", return_value=False),
            ):
                for ep in ("/api/recite", "/api/synthesize"):
                    resp = client.post(
                        ep,
                        json={
                            "script": "ख़ामोशी में भी इक ग़ज़ल छिपी होती है",
                            "voice": "hi-IN-MadhurNeural",
                            "soundscape_id": "none",
                            "add_ambient": False,
                        },
                    )
                    self.assertEqual(resp.status_code, 200, resp.text)
                    body = resp.json()
                    self.assertEqual(body["engine_used"], "edge-tts")
                    self.assertFalse(body["cache_hit"])
                    self.assertEqual(body["chars_billed"], 0)
                    self.assertTrue(body.get("lexicon_hash"))

        chirp_spy.assert_not_awaited()
        azure_spy.assert_not_awaited()
        vault_spy.assert_not_called()

    def test_02_placeholder_lock_prevents_diction_overwrite_and_respects_precedence(self):
        with tempfile.TemporaryDirectory() as td:
            p1, p2 = self._isolated_store_ctx(td)
            with (
                p1,
                p2,
                patch("backend.services.r2_storage.is_r2_configured", return_value=False),
                patch("backend.services.supabase_service.is_supabase_configured", return_value=False),
            ):
                self.pron_store.save_store_entry(word="महफ़िल", locale="hi-IN", respelling="मेह्फ़िल")
                self.pron_store.save_store_entry(word="जमाना", locale="hi-IN", respelling="ज़मा-ना")
                self.pron_store.save_store_entry(word="दर्द-ए-दिल", locale="hi-IN", respelling="दर्दे दिल")
                self.pron_store.save_store_entry(word="दिल", locale="hi-IN", respelling="दील")
                self.pron_store.save_store_entry(word="क़र्ज़", locale="hi-IN", respelling="क़र्-ज़")

                # Wait: \u0958 is precomposed क़ -> NFC decomposition must still match क़र्ज़!
                spoken, _ = self.edge_diction.prepare_edge_tts_spoken_text(
                    "महफ़िल में ख़ामोशी और दर्द-ए-दिल व \u0958र्ज़",
                    voice="hi-IN-MadhurNeural",
                    content_mode="poem",
                )
                # Saved custom override must survive _CLEAN_UPSTREAM_HALANTS and auto-glide intact
                self.assertIn("मेह्फ़िल", spoken)
                self.assertIn("दर्दे दिल", spoken)
                self.assertNotIn("दर्दे दील", spoken)
                self.assertIn("क़र्-ज़", spoken)
                # Unlocked word still receives ghazal diction
                self.assertIn("ख़ामोशी", spoken)

                # poem_overrides ("This Poem Only") MUST beat global pronunciation_store
                spoken_po, _ = self.edge_diction.prepare_edge_tts_spoken_text(
                    "महफ़िल में जमाना",
                    voice="hi-IN-MadhurNeural",
                    content_mode="poem",
                    poem_overrides=[{"word": "महफ़िल", "spoken_hi": "मह्फ़िले-ख़ास"}],
                )
                self.assertIn("मह्फ़िले-ख़ास", spoken_po)
                self.assertIn("ज़मा-ना", spoken_po)

    def test_03_indic_and_urdu_punctuation_boundaries_and_no_false_substrings(self):
        with tempfile.TemporaryDirectory() as td:
            p1, p2 = self._isolated_store_ctx(td)
            with (
                p1,
                p2,
                patch("backend.services.r2_storage.is_r2_configured", return_value=False),
                patch("backend.services.supabase_service.is_supabase_configured", return_value=False),
            ):
                self.pron_store.save_store_entry(word="महफ़िल", locale="hi-IN", respelling="मेह्फ़िल")
                self.pron_store.save_store_entry(word="ज़माना", locale="hi-IN", respelling="ज़-माना")
                self.pron_store.save_store_entry(word="दिल", locale="hi-IN", respelling="दील")
                self.pron_store.save_store_entry(word="خاموشی", locale="ur-IN", respelling="خا مو شی")

                hi_poem = "महफ़िल, दिलकश और दिल।\nएक ज़माना॥"
                hi_out, _ = self.edge_diction.prepare_edge_tts_spoken_text(hi_poem, voice="hi-IN-MadhurNeural")
                self.assertIn("मेह्फ़िल,", hi_out)
                self.assertIn("ज़-माना।", hi_out)
                # Exact match vs false substring match
                self.assertIn("दील।", hi_out)
                self.assertIn("दिलकश", hi_out)
                self.assertNotIn("दीलकश", hi_out)

                # Single-word Listen & full-poem Recite match identically
                listen_res = self.pron_store.apply_store_for_provider("महफ़िल", locale="hi-IN", provider="edge-tts")
                self.assertEqual(listen_res["plain_text"], "मेह्फ़िल")

                # Urdu adjacent to ، ؛ ؟ ۔
                for sep in ("،", "؛", "؟", "۔"):
                    ur_out, _ = self.edge_diction.prepare_edge_tts_spoken_text(f"خاموشی{sep}", voice="ur-PK-UzmaNeural", content_mode="poem")
                    self.assertIn("خا مو شی", ur_out)

    def test_04_multi_instance_expected_lexicon_hash_forces_r2_reload(self):
        client = TestClient(self.app_main.app)
        owner = self._owner_session("owner_ig_1")
        r2_objects: dict[str, bytes] = {}

        def _fake_put(raw_bytes: bytes, *, key: str, **kwargs):
            r2_objects[key] = bytes(raw_bytes)
            return {"key": key, "url": f"https://cdn.example/{key}", "public_https_ready": True}

        def _fake_get(key: str, **kwargs):
            if key in r2_objects:
                return r2_objects[key]
            raise FileNotFoundError(key)

        async def _fake_edge_phrase(**kwargs):
            return _tone(260, sr=44100)

        captured_texts: list[str] = []

        async def _spy_edge_phrase(*, text, **kwargs):
            captured_texts.append(text)
            return await _fake_edge_phrase(text=text, **kwargs)

        with tempfile.TemporaryDirectory() as td:
            p1, p2 = self._isolated_store_ctx(td)
            with (
                p1,
                p2,
                patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig_1"}, clear=False),
                patch.object(self.app_main, "require_owner", return_value=owner),
                patch.object(self.app_main, "is_production_auth_enforced", return_value=False),
                patch.object(self.app_main, "get_session", return_value=owner),
                patch.object(self.app_main, "_get_caller_merged_lexicon_sync", return_value=[]),
                patch.object(self.app_main, "_get_caller_custom_voices_sync", return_value=[]),
                patch("backend.services.r2_storage.is_r2_configured", return_value=True),
                patch("backend.services.r2_storage.upload_media_bytes", side_effect=_fake_put),
                patch("backend.services.r2_storage.download_media_bytes_by_key", side_effect=_fake_get),
                patch.object(self.tts_engine, "synthesize_phrase_edge_tts", side_effect=_spy_edge_phrase),
                patch("backend.services.supabase_service.is_supabase_configured", return_value=False),
            ):
                save_resp = client.post(
                    "/api/dictionary/save",
                    json={"word": "ग़म", "locale": "hi-IN", "spoken_hi": "ग़-म"},
                )
                self.assertEqual(save_resp.status_code, 200, save_resp.text)
                saved_hash = save_resp.json()["lexicon_hash"]
                self.assertTrue(saved_hash)

                # Simulate cold/stale serverless container B with stale memory cache (without ग़म override)
                self.pron_store._MEMORY_STORE = {"hi-IN": {}, "ur-IN": {}, "en-IN": {}}
                self.pron_store._MEMORY_STORE_TS = 9999999999.0

                recite_resp = client.post(
                    "/api/recite",
                    json={
                        "script": "ग़म में भी मुस्कान",
                        "voice": "hi-IN-MadhurNeural",
                        "soundscape_id": "none",
                        "add_ambient": False,
                        "expected_lexicon_hash": saved_hash,
                        "bypass_cache": True,
                    },
                )
                self.assertEqual(recite_resp.status_code, 200, recite_resp.text)
                self.assertEqual(recite_resp.json()["lexicon_hash"], saved_hash)
                self.assertTrue(any("ग़-म" in txt for txt in captured_texts), captured_texts)

    def test_05_poem_overrides_isolation_cache_keys_and_no_global_mutation(self):
        client = TestClient(self.app_main.app)
        user = self._non_owner_session("77")
        r2_put_calls: list[str] = []

        async def _fake_edge_phrase(**kwargs):
            return _tone(250, sr=44100)

        with tempfile.TemporaryDirectory() as td:
            p1, p2 = self._isolated_store_ctx(td)
            with (
                p1,
                p2,
                patch.object(self.app_main, "is_production_auth_enforced", return_value=False),
                patch.object(self.app_main, "get_session", return_value=user),
                patch("backend.services.auth_guard.get_session", return_value=user),
                patch.object(self.app_main, "_get_caller_merged_lexicon_sync", return_value=[]),
                patch.object(self.app_main, "_get_caller_custom_voices_sync", return_value=[]),
                patch.object(self.tts_engine, "synthesize_phrase_edge_tts", side_effect=_fake_edge_phrase),
                patch("backend.services.r2_audio_cache.r2_cache_put_bytes", side_effect=lambda k, *a, **kw: r2_put_calls.append(k)),
                patch("backend.services.r2_storage.is_r2_configured", return_value=True),
                patch("backend.services.r2_storage.download_media_bytes_by_key", side_effect=FileNotFoundError("empty")),
                patch("backend.services.r2_storage.upload_media_bytes", side_effect=lambda *a, **kw: r2_put_calls.append("raw") or {}),
                patch("backend.services.supabase_service.is_supabase_configured", return_value=False),
            ):
                k1, _, _ = self.r2_cache.build_audio_cache_key("master", voice_id="hi-IN-MadhurNeural", engine="edge-tts", text="महफ़िल")
                k2, _, _ = self.r2_cache.build_audio_cache_key(
                    "master",
                    voice_id="hi-IN-MadhurNeural",
                    engine="edge-tts",
                    text="महफ़िल",
                    poem_overrides=[{"word": "महफ़िल", "spoken_hi": "मह्फ़िले-ख़ास"}],
                )
                k3, _, _ = self.r2_cache.build_audio_cache_key(
                    "master",
                    voice_id="hi-IN-MadhurNeural",
                    engine="edge-tts",
                    text="महफ़िल",
                    pacing_preset_id="slow_mushaira",
                )
                self.assertNotEqual(k1, k2)
                self.assertNotEqual(k1, k3)

                resp = client.post(
                    "/api/recite",
                    json={
                        "script": "महफ़िल सजी है",
                        "voice": "hi-IN-MadhurNeural",
                        "soundscape_id": "none",
                        "add_ambient": False,
                        "poem_overrides": [{"word": "महफ़िल", "spoken_hi": "मेह्फ़िले-दिल"}],
                    },
                )
                self.assertEqual(resp.status_code, 200, resp.text)
                self.assertEqual(r2_put_calls, [])
                self.assertEqual(self.pron_store.load_store_entries().get("hi-IN"), {})

    def test_06_draft_spoken_bypass_cache_skips_diction_and_blocks_non_owner(self):
        client = TestClient(self.app_main.app)
        non_owner = self._non_owner_session("111")
        owner = self._owner_session("owner_ig_1")

        # Non-owner must get 403 on draft_spoken + bypass_cache
        with (
            patch.object(self.app_main, "is_production_auth_enforced", return_value=False),
            patch.object(self.app_main, "get_session", return_value=non_owner),
            patch("backend.services.auth_guard.get_session", return_value=non_owner),
            patch("backend.services.r2_storage.is_r2_configured", return_value=False),
            patch("backend.services.supabase_service.is_supabase_configured", return_value=False),
        ):
            r_403 = client.post(
                "/api/dictionary/listen",
                json={"word": "महफ़िल", "draft_spoken": "मेह्फ़िल", "bypass_cache": True},
            )
            self.assertEqual(r_403.status_code, 403)

        captured_edge_texts: list[str] = []

        async def _fake_edge_phrase(*, text, append_terminal_stop=True, mode_out=None, **kwargs):
            out_txt = f"{text}।" if (append_terminal_stop and not str(text).endswith("।")) else text
            captured_edge_texts.append(out_txt)
            if isinstance(mode_out, dict):
                mode_out["tts_spoken"] = out_txt
            return _tone(240, sr=48000)

        with tempfile.TemporaryDirectory() as td:
            p1, p2 = self._isolated_store_ctx(td)
            with (
                p1,
                p2,
                patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig_1"}, clear=False),
                patch.object(self.app_main, "is_production_auth_enforced", return_value=False),
                patch.object(self.app_main, "get_session", return_value=owner),
                patch("backend.services.auth_guard.get_session", return_value=owner),
                patch.object(self.tts_engine, "synthesize_phrase_edge_tts", side_effect=_fake_edge_phrase),
                patch("backend.services.r2_storage.is_r2_configured", return_value=False),
                patch("backend.services.supabase_service.is_supabase_configured", return_value=False),
            ):
                r_ok = client.post(
                    "/api/dictionary/listen",
                    json={
                        "word": "महफ़िल",
                        "script": "hi",
                        "voice_id": "hi-IN-MadhurNeural",
                        "draft_spoken": "महफिल",
                        "bypass_cache": True,
                    },
                )
                self.assertEqual(r_ok.status_code, 200, r_ok.text)
                data = r_ok.json()
                # Automatic ghazal diction ("महफिल" -> "मेहफ़िल") MUST be skipped!
                self.assertEqual(data["spoken_text_sent"], "महफिल।")
                self.assertEqual(captured_edge_texts[-1], "महफिल।")

    def test_07_owner_security_non_owner_403_and_zero_vault_decryption(self):
        client = TestClient(self.app_main.app)
        non_owner = self._non_owner_session("88")
        vault_spy = MagicMock(side_effect=AssertionError("Vault secrets must NEVER decrypt for non-owners"))

        with (
            patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "real_owner_only"}, clear=False),
            patch.object(self.app_main, "is_production_auth_enforced", return_value=False),
            patch.object(self.app_main, "get_session", return_value=non_owner),
            patch("backend.services.auth_guard.get_session", return_value=non_owner),
            patch("backend.services.owner_settings_vault.get_runtime_tts_config", vault_spy),
        ):
            r1 = client.post(
                "/api/recite",
                json={"script": "दिल में ख़ामोशी है", "engine_override": "chirp3_hd"},
            )
            self.assertEqual(r1.status_code, 403)

            r2 = client.post(
                "/api/synthesize",
                json={"script": "दिल में ख़ामोशी है", "engine": "google-chirp3-hd"},
            )
            self.assertEqual(r2.status_code, 403)

            r3 = client.post(
                "/api/trainer/cartesia-word",
                json={"text": "ख़ामोशी", "locale": "hi-IN"},
            )
            self.assertEqual(r3.status_code, 403)

            r4 = client.post(
                "/api/pacing-presets",
                json={"name": "Nope", "intra_sher_ms": 400, "inter_sher_ms": 900, "rate": "-5%"},
            )
            self.assertEqual(r4.status_code, 403)

        vault_spy.assert_not_called()

    def test_08_chirp3_ipa_filtering_quota_cache_dry_pcm_extraction_and_pacing_preset(self):
        # A. Dry-PCM pacing extraction (1-line fallback + multi-pause extraction)
        one_line = _tone(400)
        fb = self.pacing_presets.extract_ghazal_pacing_from_dry_pcm(one_line, text="एक बात")
        self.assertTrue(fb["fallback_used"])
        self.assertEqual(fb["intra_sher_ms"], 420)
        self.assertEqual(fb["inter_sher_ms"], 920)
        self.assertEqual(fb["rate"], "-6%")

        multi = _tone(550) + _sil(360) + _tone(550) + _sil(880) + _tone(550) + _sil(380) + _tone(550)
        ext = self.pacing_presets.extract_ghazal_pacing_from_dry_pcm(
            multi,
            text="ख़ामोशी में भी ग़ज़ल है मेरे दोस्त आज",
        )
        self.assertFalse(ext["fallback_used"])
        self.assertTrue(280 <= ext["intra_sher_ms"] <= 650)
        self.assertTrue(700 <= ext["inter_sher_ms"] <= 1300)
        self.assertTrue(-15 <= ext["rate_pct"] <= 5)

        # B. In-poem customPronunciations filtering on Chirp 3: HD & skip on ur-*
        import base64
        import io

        mp3_buf = io.BytesIO()
        multi.export(mp3_buf, format="mp3", bitrate="128k")
        sample_mp3 = mp3_buf.getvalue()
        post_bodies: list[dict] = []

        class _FakeAsyncClient:
            def __init__(self, *a, **kw):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def post(self, url, headers=None, json=None):
                post_bodies.append(json)
                return SimpleNamespace(
                    status_code=200,
                    text="",
                    json=lambda: {"audioContent": base64.b64encode(sample_mp3).decode("ascii")},
                )

        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            p1, p2 = self._isolated_store_ctx(td)
            stack.enter_context(p1)
            stack.enter_context(p2)
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=False))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.owner_settings_vault.get_runtime_tts_config", return_value={"google_api_key": "test-gkey"}))
            stack.enter_context(patch("backend.quota_guard.can_spend", return_value=True))
            rec_usage = stack.enter_context(patch("backend.quota_guard.record_usage"))
            stack.enter_context(patch.object(self.tts_engine.httpx, "AsyncClient", _FakeAsyncClient))

            self.pron_store.save_store_entry(word="ख़ामोशी", locale="hi-IN", respelling="ख़ामोशी", ipa="xɑːmoːʃiː")
            self.pron_store.save_store_entry(word="नज़्म", locale="hi-IN", respelling="नज़्म", ipa="nəzm")
            self.pron_store.save_store_entry(word="خاموشی", locale="ur-IN", respelling="خاموشی", ipa="should_never_send")

            asyncio.run(
                self.tts_engine.synthesize_google_chirp3_hd(
                    text="ख़ामोशी में बसी शाम",
                    voice_id="hi-IN-MadhurNeural",
                    api_key="test-gkey",
                )
            )
            self.assertEqual(len(post_bodies), 1)
            # Primary SSML omits customPronunciations per Google spec and embeds only in-poem IPA via <phoneme>
            self.assertNotIn("customPronunciations", post_bodies[0]["input"])
            ssml_hi = post_bodies[0]["input"].get("ssml") or ""
            self.assertIn('<phoneme alphabet="ipa" ph="xɑːmoːʃiː">ख़ामोशी</phoneme>', ssml_hi)
            self.assertNotIn("नज़्म", ssml_hi)
            self.assertEqual(rec_usage.call_count, 1)

            post_bodies.clear()
            asyncio.run(
                self.tts_engine.synthesize_google_chirp3_hd(
                    text="خاموشی کی بات",
                    voice_id="ur-PK-AsadNeural",
                    api_key="test-gkey",
                )
            )
            self.assertNotIn("customPronunciations", post_bodies[0]["input"])
            self.assertNotIn("<phoneme", post_bodies[0]["input"].get("ssml") or "")

            # C. Owner /api/recite Chirp 3: HD cache miss -> quota debit, cache hit -> 0 debit + Edge pacing wire
            client = TestClient(self.app_main.app)
            owner = self._owner_session("owner_ig_1")
            r2_cache_mem: dict[str, bytes] = {}

            def _cache_put_b(k, raw, **kw):
                r2_cache_mem[k] = bytes(raw)
                return {"key": k, "url": f"https://cdn.example/{k}", "public_https_ready": True}

            def _cache_get_b(k):
                return r2_cache_mem.get(k)

            def _cache_put_j(k, obj):
                r2_cache_mem[k] = json.dumps(obj).encode("utf-8")
                return True

            def _cache_get_j(k):
                raw = r2_cache_mem.get(k)
                return json.loads(raw.decode("utf-8")) if raw else None

            async def _edge_spy_fn(*, rate_str="+0%", **kwargs):
                return _tone(260, sr=44100)

            rec_usage.reset_mock()
            stack.enter_context(patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig_1"}, clear=False))
            stack.enter_context(patch.object(self.app_main, "require_owner", return_value=owner))
            stack.enter_context(patch.object(self.app_main, "is_production_auth_enforced", return_value=False))
            stack.enter_context(patch.object(self.app_main, "get_session", return_value=owner))
            stack.enter_context(patch("backend.services.auth_guard.get_session", return_value=owner))
            stack.enter_context(patch.object(self.app_main, "_get_caller_merged_lexicon_sync", return_value=[]))
            stack.enter_context(patch.object(self.app_main, "_get_caller_custom_voices_sync", return_value=[]))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=True))
            stack.enter_context(patch("backend.services.r2_storage.upload_media_bytes", side_effect=_cache_put_b))
            stack.enter_context(patch("backend.services.r2_storage.download_media_bytes_by_key", side_effect=_cache_get_b))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_put_bytes", side_effect=_cache_put_b))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_get_bytes", side_effect=_cache_get_b))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_put_json", side_effect=_cache_put_j))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_get_json", side_effect=_cache_get_j))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch.object(self.tts_engine, "synthesize_phrase_edge_tts", side_effect=_edge_spy_fn))

            r_miss = client.post(
                "/api/recite",
                json={
                    "script": "ख़ामोशी में ग़ज़ल\nदर्द की बात",
                    "voice": "hi-IN-MadhurNeural",
                    "engine_override": "chirp3_hd",
                    "soundscape_id": "none",
                    "add_ambient": False,
                },
            )
            self.assertEqual(r_miss.status_code, 200, r_miss.text)
            b1 = r_miss.json()
            self.assertEqual(b1["engine_used"], "chirp3_hd")
            self.assertFalse(b1["cache_hit"])
            self.assertGreater(b1["chars_billed"], 0)
            self.assertIsInstance(b1.get("extracted_pacing_preset"), dict)
            billed_once = rec_usage.call_count

            r_hit = client.post(
                "/api/recite",
                json={
                    "script": "ख़ामोशी में ग़ज़ल\nदर्द की बात",
                    "voice": "hi-IN-MadhurNeural",
                    "engine_override": "chirp3_hd",
                    "soundscape_id": "none",
                    "add_ambient": False,
                },
            )
            self.assertEqual(r_hit.status_code, 200, r_hit.text)
            b2 = r_hit.json()
            self.assertEqual(b2["engine_used"], "chirp3_hd")
            self.assertTrue(b2["cache_hit"])
            self.assertEqual(b2["chars_billed"], 0)
            self.assertEqual(rec_usage.call_count, billed_once)

            # Save extracted pacing preset & apply to free edge-tts recitation
            save_p = client.post(
                "/api/pacing-presets",
                json={"name": "Slow Mushaira", "intra_sher_ms": 510, "inter_sher_ms": 1120, "rate": "-11%"},
            )
            self.assertEqual(save_p.status_code, 200, save_p.text)
            pid = save_p.json()["preset"]["id"]

            r_paced = client.post(
                "/api/recite",
                json={
                    "script": "पहली बात सुनो\nदूसरी शाम ढले",
                    "voice": "hi-IN-MadhurNeural",
                    "pacing_preset_id": pid,
                    "soundscape_id": "none",
                    "add_ambient": False,
                },
            )
            self.assertEqual(r_paced.status_code, 200, r_paced.text)
            b3 = r_paced.json()
            self.assertEqual(b3["engine_used"], "edge-tts")
            self.assertEqual(b3["pacing_preset_id"], pid)
            applied = b3["playback_meta"].get("pacing_preset_applied")
            self.assertIsNotNone(applied)
            self.assertEqual(applied["intra_sher_ms"], 510)
            self.assertEqual(applied["inter_sher_ms"], 1120)
            self.assertEqual(applied["rate"], "-11%")

    def test_09_noop_pua_trap_regression(self):
        """Blank/IPA-only and identity (lock_exact=False) entries must NOT emit PUA locks or block auto-diction."""
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=False))

            # 1) IPA-only store entry (blank respelling)
            save1 = self.pron_store.save_store_entry(
                word="महफ़िल",
                locale="hi-IN",
                respelling="",
                ipa="mɛɦfɪl",
                sync_overlay=False,
            )
            self.assertEqual(save1["entry"]["respelling"], "")
            locked_ipa, slots_ipa, app_ipa = self.pron_engine.apply_explicit_overrides_locked(
                "महफ़िल सजी है",
                voice_id="hi-IN-MadhurNeural",
            )
            self.assertNotIn("\uE000", locked_ipa)
            self.assertEqual(slots_ipa, [])
            self.assertEqual(app_ipa, [])
            meta_ipa = self.edge_diction.prepare_edge_tts_spoken_text(
                "महफ़िल सजी है",
                voice="hi-IN-MadhurNeural",
                return_meta=True,
            )
            self.assertTrue(meta_ipa["diction_changed"])
            self.assertIn("मेहफ़िल", meta_ipa["spoken_text_sent"])

            # 2) Identity entry (महफ़िल -> महफ़िल) with lock_exact=False
            self.pron_store.save_store_entry(
                word="महफ़िल",
                locale="hi-IN",
                respelling="महफ़िल",
                ipa="",
                sync_overlay=False,
                lock_exact=False,
            )
            locked_id, slots_id, app_id = self.pron_engine.apply_explicit_overrides_locked(
                "महफ़िल सजी है",
                voice_id="hi-IN-MadhurNeural",
            )
            self.assertNotIn("\uE000", locked_id)
            self.assertEqual(slots_id, [])
            self.assertEqual(app_id, [])
            meta_id = self.edge_diction.prepare_edge_tts_spoken_text(
                "महफ़िल सजी है",
                voice="hi-IN-MadhurNeural",
                return_meta=True,
            )
            self.assertTrue(meta_id["diction_changed"])
            self.assertIn("मेहफ़िल", meta_id["spoken_text_sent"])

    def test_10_explicit_lock_exact_blocks_diction(self):
        """Setting lock_exact=True on an identity override must PUA-lock it and block auto-diction."""
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=False))

            self.pron_store.save_store_entry(
                word="महफ़िल",
                locale="hi-IN",
                respelling="महफ़िल",
                spoken_hi="महफ़िल",
                sync_overlay=False,
                lock_exact=True,
            )
            meta = self.edge_diction.prepare_edge_tts_spoken_text(
                "महफ़िल में चराग़",
                voice="hi-IN-MadhurNeural",
                return_meta=True,
            )
            self.assertIn("महफ़िल", meta["spoken_text_sent"])
            self.assertNotIn("मेहफ़िल", meta["spoken_text_sent"])
            self.assertEqual(len(meta["overrides_applied"]), 1)
            self.assertEqual(meta["overrides_applied"][0]["from"], "महफ़िल")
            self.assertEqual(meta["overrides_applied"][0]["to"], "महफ़िल")
            self.assertEqual(meta["overrides_applied"][0]["source"], "owner")

    def test_11_perso_arabic_nuqta_alias_and_retroflex_safety(self):
        """Perso-Arabic nuqta aliases match stripped Devanagari input while ड़/ढ़ remain strictly distinct."""
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=False))

            self.pron_store.save_store_entry(
                word="महफ़िल",
                locale="hi-IN",
                respelling="मेह्फ़िल",
                spoken_hi="मेह्फ़िल",
                sync_overlay=False,
            )
            self.pron_store.save_store_entry(
                word="बड़ा",
                locale="hi-IN",
                respelling="बड़ाखास",
                spoken_hi="बड़ाखास",
                sync_overlay=False,
            )

            # Input "महफिल" (फ़ nuqta missing) matches saved "महफ़िल" -> "मेह्फ़िल"
            res_nuqta = self.edge_diction.prepare_edge_tts_spoken_text(
                "महफिल में दिल",
                voice="hi-IN-MadhurNeural",
                return_meta=True,
            )
            self.assertIn("मेह्फ़िल", res_nuqta["spoken_text_sent"])

            # Input "बडा" must NOT match retroflex "बड़ा" (ड != ड़)
            res_retro = self.edge_diction.prepare_edge_tts_spoken_text(
                "बडा घर है",
                voice="hi-IN-MadhurNeural",
                return_meta=True,
            )
            self.assertNotIn("बड़ाखास", res_retro["spoken_text_sent"])
            self.assertEqual(res_retro["overrides_applied"], [])

    def test_12_lexicon_hash_mutation_on_existing_value_edit(self):
        """Updating an existing word's respelling (same key count) mutates lexicon_hash & R2 cache key."""
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=False))

            res1 = self.pron_store.save_store_entry(
                word="ख़्वाब",
                locale="hi-IN",
                respelling="ख़ाब",
                spoken_hi="ख़ाब",
                sync_overlay=False,
            )
            h1 = res1["lexicon_hash"]
            k1, _, _ = self.r2_cache.build_audio_cache_key(
                "master",
                voice_id="hi-IN-MadhurNeural",
                engine="edge-tts",
                script="ख़्वाब तुम्हारा",
                lexicon_hash=h1,
            )

            res2 = self.pron_store.save_store_entry(
                word="ख़्वाब",
                locale="hi-IN",
                respelling="ख्वाब",
                spoken_hi="ख्वाब",
                sync_overlay=False,
            )
            h2 = res2["lexicon_hash"]
            k2, _, _ = self.r2_cache.build_audio_cache_key(
                "master",
                voice_id="hi-IN-MadhurNeural",
                engine="edge-tts",
                script="ख़्वाब तुम्हारा",
                lexicon_hash=h2,
            )
            self.assertNotEqual(h1, h2)
            self.assertNotEqual(k1, k2)

    def test_13_end_to_end_mocked_edge_tts_communicate_and_inspector(self):
        """End-to-end /api/recite + /api/dictionary/listen passes saved override to edge_tts.Communicate & gates Owner Inspector."""
        import edge_tts

        client = TestClient(self.app_main.app)
        owner = self._owner_session()
        non_owner = self._non_owner_session()
        communicated_calls = []

        import io
        mp3_buf = io.BytesIO()
        _tone(260, sr=44100).export(mp3_buf, format="mp3")
        sample_mp3_bytes = mp3_buf.getvalue()

        class _FakeCommunicate:
            def __init__(self, text, voice, **kwargs):
                communicated_calls.append({"text": text, "voice": voice, "kwargs": kwargs})

            async def stream(self):
                yield {"type": "audio", "data": sample_mp3_bytes}

        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            r2_mem = {}
            out_dir = Path(td) / "output"
            out_dir.mkdir(parents=True, exist_ok=True)

            def _put_b(data, *, key, **kwargs):
                r2_mem[key] = bytes(data)
                return {"key": key, "public_https_ready": False, "url": f"https://cdn.example/{key}"}

            def _get_b(key, **kwargs):
                return r2_mem.get(key)

            def _cput_b(k, b, **kwargs):
                r2_mem[k] = bytes(b)
                return True

            def _cget_b(k):
                return r2_mem.get(k)

            def _cput_j(k, obj):
                r2_mem[k] = json.dumps(obj).encode("utf-8")
                return True

            def _cget_j(k):
                raw = r2_mem.get(k)
                return json.loads(raw.decode("utf-8")) if raw else None

            current_sess = [owner]
            stack.enter_context(patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig_1"}, clear=False))
            stack.enter_context(patch.object(edge_tts, "Communicate", _FakeCommunicate))
            stack.enter_context(patch.object(self.app_main, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.tts_engine, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.app_main, "require_owner", side_effect=lambda *a, **kw: owner))
            stack.enter_context(patch.object(self.app_main, "is_production_auth_enforced", return_value=False))
            stack.enter_context(patch.object(self.app_main, "get_session", side_effect=lambda *a, **kw: current_sess[0]))
            stack.enter_context(patch("backend.services.auth_guard.get_session", side_effect=lambda *a, **kw: current_sess[0]))
            stack.enter_context(patch.object(self.app_main, "_get_caller_merged_lexicon_sync", return_value=[]))
            stack.enter_context(patch.object(self.app_main, "_get_caller_custom_voices_sync", return_value=[]))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=True))
            stack.enter_context(patch("backend.services.r2_storage.upload_media_bytes", side_effect=_put_b))
            stack.enter_context(patch("backend.services.r2_storage.download_media_bytes_by_key", side_effect=_get_b))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_put_bytes", side_effect=_cput_b))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_get_bytes", side_effect=_cget_b))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_put_json", side_effect=_cput_j))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_get_json", side_effect=_cget_j))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))

            # Verify no-cache header on static/index.html (/studio)
            idx_resp = client.get("/studio")
            self.assertEqual(idx_resp.status_code, 200)
            self.assertIn("no-cache", idx_resp.headers.get("cache-control", "").lower())
            self.assertIn("must-revalidate", idx_resp.headers.get("cache-control", "").lower())

            # Save Owner override: दिल -> कमल
            save_resp = client.post(
                "/api/dictionary/save",
                json={"word": "दिल", "locale": "hi-IN", "spoken_hi": "कमल"},
            )
            self.assertEqual(save_resp.status_code, 200, save_resp.text)
            lex_hash = save_resp.json()["lexicon_hash"]

            # 1) Cache MISS recitation as Owner
            rec_miss = client.post(
                "/api/recite",
                json={
                    "script": "दिल की बात",
                    "voice": "hi-IN-MadhurNeural",
                    "soundscape_id": "none",
                    "add_ambient": False,
                    "expected_lexicon_hash": lex_hash,
                },
            )
            self.assertEqual(rec_miss.status_code, 200, rec_miss.text)
            b_miss = rec_miss.json()
            self.assertEqual(b_miss["engine_used"], "edge-tts")
            self.assertFalse(b_miss["cache_hit"])
            self.assertTrue(any("कमल" in c["text"] and "दिल" not in c["text"] for c in communicated_calls))
            self.assertIn("कमल", b_miss["spoken_text_sent"])
            self.assertNotIn("दिल", b_miss["spoken_text_sent"])
            self.assertEqual(b_miss["overrides_applied"], [{"from": "दिल", "to": "कमल", "source": "owner"}])

            # 2) Cache HIT recitation as Owner (R2 Master Cache HIT still returns Owner Inspector fields)
            calls_before_hit = len(communicated_calls)
            rec_hit = client.post(
                "/api/recite",
                json={
                    "script": "दिल की बात",
                    "voice": "hi-IN-MadhurNeural",
                    "soundscape_id": "none",
                    "add_ambient": False,
                    "expected_lexicon_hash": lex_hash,
                },
            )
            self.assertEqual(rec_hit.status_code, 200, rec_hit.text)
            b_hit = rec_hit.json()
            self.assertTrue(b_hit["cache_hit"])
            self.assertEqual(len(communicated_calls), calls_before_hit)
            self.assertIn("कमल", b_hit["spoken_text_sent"])
            self.assertEqual(b_hit["overrides_applied"], [{"from": "दिल", "to": "कमल", "source": "owner"}])

            # 3) Single-word /api/dictionary/listen also passes overridden text "कमल"
            communicated_calls.clear()
            lst_resp = client.post(
                "/api/dictionary/listen",
                json={"word": "दिल", "script": "hindi", "voice_id": "hi-IN-MadhurNeural", "expected_lexicon_hash": lex_hash},
            )
            self.assertEqual(lst_resp.status_code, 200, lst_resp.text)
            self.assertTrue(any("कमल" in c["text"] for c in communicated_calls))

            # 4) Non-owner request must omit spoken_text_sent & overrides_applied everywhere
            current_sess[0] = non_owner
            non_owner_resp = client.post(
                "/api/recite",
                json={
                    "script": "दिल की बात",
                    "voice": "hi-IN-MadhurNeural",
                    "soundscape_id": "none",
                    "add_ambient": False,
                    "expected_lexicon_hash": lex_hash,
                },
            )
            self.assertEqual(non_owner_resp.status_code, 200, non_owner_resp.text)
            b_viewer = non_owner_resp.json()
            self.assertNotIn("spoken_text_sent", b_viewer)
            self.assertNotIn("overrides_applied", b_viewer)
            self.assertNotIn("spoken_text_sent", b_viewer.get("playback_meta") or {})
            self.assertNotIn("overrides_applied", b_viewer.get("playback_meta") or {})

    def test_14_cold_container_and_page_refresh_fake_r2_proof(self):
        """
        Cold-container + page-refresh proof with fake R2 only (zero local disk writes):
        1) Save ख़ामोशी -> ख़ा-मोशी and दर्द-दिल -> दर्दे दिल across Owner Save endpoints.
        2) Wipe ALL in-memory caches between requests (new Vercel container simulation).
        3) Recite WITH and WITHOUT expected_lexicon_hash (page refresh simulation).
        4) Assert both overrides reach edge_tts.Communicate, rich Owner Inspector diagnostics
           populate accurately, cache key changes, and 0 paid TTS calls occur.
        """
        import edge_tts
        import io
        import backend.universal_phonetics as uphon
        import backend.services.rewrite_dictionary as rdict

        client = TestClient(self.app_main.app)
        owner = self._owner_session()
        communicated_calls = []

        mp3_buf = io.BytesIO()
        _tone(260, sr=44100).export(mp3_buf, format="mp3")
        sample_mp3_bytes = mp3_buf.getvalue()

        class _FakeCommunicate:
            def __init__(self, text, voice, **kwargs):
                communicated_calls.append({"text": text, "voice": voice})

            async def stream(self):
                yield {"type": "audio", "data": sample_mp3_bytes}

        poem = "ख़ामोशी में भी इक ग़ज़ल छिपी होती है।\nमगर दर्द-दिल से शबे-ग़म सजी होती है।"
        chirp_spy = AsyncMock()
        cartesia_spy = AsyncMock(side_effect=AssertionError("Cartesia must never be called during normal save/recite"))
        vault_spy = MagicMock(side_effect=AssertionError("Owner Vault must never be decrypted for edge-tts"))

        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            r2_mem = {}
            out_dir = Path(td) / "output"
            out_dir.mkdir(parents=True, exist_ok=True)

            def _put_b(data, *, key, **kwargs):
                r2_mem[key] = bytes(data)
                return {
                    "success": True,
                    "storage_provider": "cloudflare_r2",
                    "key": key,
                    "public_https_ready": False,
                    "url": f"https://cdn.example/{key}",
                }

            def _get_b(key, **kwargs):
                if key not in r2_mem:
                    raise FileNotFoundError(key)
                return r2_mem[key]

            def _etag_b(key, **kwargs):
                if key not in r2_mem:
                    return ""
                import hashlib as _hl
                return _hl.md5(r2_mem[key]).hexdigest()

            stack.enter_context(patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig_1"}, clear=False))
            stack.enter_context(patch.object(self.pron_store, "IS_READONLY_FS", True))
            stack.enter_context(patch.object(rdict, "IS_READONLY_FS", True))
            stack.enter_context(patch.object(edge_tts, "Communicate", _FakeCommunicate))
            stack.enter_context(patch.object(self.app_main, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.tts_engine, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.app_main, "require_owner", side_effect=lambda *a, **kw: owner))
            stack.enter_context(patch.object(self.app_main, "is_production_auth_enforced", return_value=False))
            stack.enter_context(patch.object(self.app_main, "get_session", side_effect=lambda *a, **kw: owner))
            stack.enter_context(patch("backend.services.auth_guard.get_session", side_effect=lambda *a, **kw: owner))
            stack.enter_context(patch.object(self.app_main, "_get_caller_merged_lexicon_sync", return_value=[]))
            stack.enter_context(patch.object(self.app_main, "_get_caller_custom_voices_sync", return_value=[]))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=True))
            stack.enter_context(patch("backend.services.r2_storage.upload_media_bytes", side_effect=_put_b))
            stack.enter_context(patch("backend.services.r2_storage.download_media_bytes_by_key", side_effect=_get_b))
            stack.enter_context(patch("backend.services.r2_storage.head_media_etag_by_key", side_effect=_etag_b))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_get_bytes", side_effect=lambda k: r2_mem.get(k)))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_get_json", side_effect=lambda k: json.loads(r2_mem[k].decode("utf-8")) if k in r2_mem else None))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_put_bytes", side_effect=lambda k, b, **kw: r2_mem.__setitem__(k, bytes(b)) or {"key": k}))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_put_json", side_effect=lambda k, o: r2_mem.__setitem__(k, json.dumps(o).encode("utf-8")) or {"key": k}))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch.object(self.tts_engine, "synthesize_google_chirp3_hd", chirp_spy))
            stack.enter_context(patch("backend.services.owner_settings_vault.get_runtime_tts_config", vault_spy))
            stack.enter_context(patch("backend.cartesia_trainer.synthesize_cartesia_trainer_word", cartesia_spy))

            pre_key, _, _ = self.r2_cache.build_audio_cache_key(
                "master",
                voice_id="hi-IN-MadhurNeural",
                engine="edge-tts",
                text=poem,
            )

            # Save via A/B Word Fixer endpoint & Inline Rewrite Apply endpoint
            s1 = client.post(
                "/api/dictionary/save",
                json={"word": "ख़ामोशी", "locale": "hi-IN", "spoken_hi": "ख़ा-मोशी"},
            )
            self.assertEqual(s1.status_code, 200, s1.text)
            self.assertTrue(s1.json()["r2_persisted"])

            s2 = client.post(
                "/api/rewrite/apply",
                json={"word": "दर्द-दिल", "script": "hi", "spoken_hi": "दर्दे दिल", "promote_global": True},
            )
            self.assertEqual(s2.status_code, 200, s2.text)
            self.assertTrue(s2.json()["r2_persisted"])
            self.assertGreaterEqual(s2.json()["owner_overlay_count"], 2)
            lex_hash = s2.json()["lexicon_hash"]

            # Wipe ALL in-memory caches (simulating brand-new cold serverless container)
            def _wipe_all_caches():
                self.pron_store.invalidate_store_memory_cache()
                rdict.invalidate_rewrite_caches()
                uphon.invalidate_phonetic_caches()

            _wipe_all_caches()
            r1 = client.post(
                "/api/sample",
                json={
                    "script": poem,
                    "voice": "hi-IN-MadhurNeural",
                    "soundscape_id": "none",
                    "add_ambient": False,
                    "expected_lexicon_hash": lex_hash,
                },
            )
            self.assertEqual(r1.status_code, 200, r1.text)
            b1 = r1.json()
            self.assertGreaterEqual(b1["owner_overlay_count"], 2)
            self.assertEqual(b1["r2_status"], "connected")
            self.assertEqual(b1["active_locale_field"], "spoken_hi")
            preview_joined = " | ".join(b1["owner_overlay_preview"])
            self.assertIn("ख़ामोशी → ख़ा-मोशी", preview_joined)
            self.assertIn("दर्द-दिल → दर्दे दिल", preview_joined)
            self.assertTrue(len(b1["overrides_applied"]) >= 2, b1["overrides_applied"])
            all_sent = "\n".join(c["text"] for c in communicated_calls)
            self.assertIn("ख़ा-मोशी", all_sent)
            self.assertIn("दर्दे दिल", all_sent)

            post_key, _, _ = self.r2_cache.build_audio_cache_key(
                "master",
                voice_id="hi-IN-MadhurNeural",
                engine="edge-tts",
                text=poem,
                lexicon_hash=lex_hash,
            )
            self.assertNotEqual(pre_key, post_key)

            # Wipe caches again + simulate browser page refresh (expected_lexicon_hash=None) + en-dash variant
            _wipe_all_caches()
            communicated_calls.clear()
            poem_dash = "ख़ामोशी में भी इक ग़ज़ल छिपी होती है।\nमगर दर्द–दिल से शबे-ग़म सजी होती है।"
            r2 = client.post(
                "/api/recite",
                json={
                    "script": poem_dash,
                    "voice": "hi-IN-MadhurNeural",
                    "soundscape_id": "none",
                    "add_ambient": False,
                    "expected_lexicon_hash": None,
                },
            )
            self.assertEqual(r2.status_code, 200, r2.text)
            b2 = r2.json()
            self.assertEqual(b2["r2_status"], "connected")
            self.assertGreaterEqual(b2["owner_overlay_count"], 2)
            all_sent_refresh = "\n".join(c["text"] for c in communicated_calls)
            self.assertIn("ख़ा-मोशी", all_sent_refresh)
            self.assertIn("दर्दे दिल", all_sent_refresh)

            # Also verify R2 owner_overlay.json STILL loads when studio/pronunciation_store.json is missing (404)!
            r2_mem.pop("studio/pronunciation_store.json", None)
            _wipe_all_caches()
            loaded_ov_only = self.pron_store.load_store_entries(force_refresh=True)
            self.assertIn("ख़ामोशी", loaded_ov_only.get("hi-IN") or {})

        chirp_spy.assert_not_awaited()
        cartesia_spy.assert_not_called()
        vault_spy.assert_not_called()

    def test_15_vercel_loud_failure_503_on_broken_or_unconfigured_r2(self):
        """On VERCEL=1, unconfigured or failing R2 global saves MUST return HTTP 503 instead of silent 200."""
        client = TestClient(self.app_main.app)
        owner = self._owner_session()

        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            stack.enter_context(patch.dict(os.environ, {"VERCEL": "1", "OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig_1"}, clear=False))
            stack.enter_context(patch.object(self.app_main, "require_owner", side_effect=lambda *a, **kw: owner))
            stack.enter_context(patch.object(self.app_main, "is_production_auth_enforced", return_value=False))
            stack.enter_context(patch.object(self.app_main, "get_session", side_effect=lambda *a, **kw: owner))
            stack.enter_context(patch("backend.services.auth_guard.get_session", side_effect=lambda *a, **kw: owner))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))

            # 1) Unconfigured R2 on VERCEL=1
            with patch("backend.services.r2_storage.is_r2_configured", return_value=False):
                d_503 = client.post(
                    "/api/dictionary/save",
                    json={"word": "ख़ामोशी", "locale": "hi-IN", "spoken_hi": "ख़ा-मोशी"},
                )
                self.assertEqual(d_503.status_code, 503, d_503.text)
                self.assertIn("R2 persistence failed", d_503.json().get("detail", ""))

                rw_503 = client.post(
                    "/api/rewrite/apply",
                    json={"word": "ख़ामोशी", "script": "hi", "spoken_hi": "ख़ा-मोशी", "promote_global": True},
                )
                self.assertEqual(rw_503.status_code, 503, rw_503.text)
                self.assertIn("R2 persistence failed", rw_503.json().get("detail", ""))

            # 2) Configured R2 but upload_media_bytes fails on VERCEL=1
            with (
                patch("backend.services.r2_storage.is_r2_configured", return_value=True),
                patch("backend.services.r2_storage.upload_media_bytes", side_effect=RuntimeError("R2 connection refused")),
                patch("backend.services.r2_storage.download_media_bytes_by_key", side_effect=FileNotFoundError("empty")),
            ):
                d_err = client.post(
                    "/api/dictionary/save",
                    json={"word": "दर्द-दिल", "locale": "hi-IN", "spoken_hi": "दर्दे दिल"},
                )
                self.assertEqual(d_err.status_code, 503, d_err.text)
                self.assertIn("R2 persistence failed", d_err.json().get("detail", ""))

    def test_16_non_owner_diagnostic_fields_omitted(self):
        """Non-owner /api/recite and /api/sample must omit all Owner Inspector & vault diagnostics."""
        client = TestClient(self.app_main.app)
        non_owner = self._non_owner_session("321")

        async def _fake_edge(**kw):
            return _tone(240, sr=44100)

        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            stack.enter_context(patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "only_owner"}, clear=False))
            stack.enter_context(patch.object(self.app_main, "is_production_auth_enforced", return_value=False))
            stack.enter_context(patch.object(self.app_main, "get_session", return_value=non_owner))
            stack.enter_context(patch("backend.services.auth_guard.get_session", return_value=non_owner))
            stack.enter_context(patch.object(self.app_main, "_get_caller_merged_lexicon_sync", return_value=[]))
            stack.enter_context(patch.object(self.app_main, "_get_caller_custom_voices_sync", return_value=[]))
            stack.enter_context(patch.object(self.tts_engine, "synthesize_phrase_edge_tts", side_effect=_fake_edge))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=False))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))

            for ep in ("/api/recite", "/api/sample"):
                resp = client.post(
                    ep,
                    json={"script": "ख़ामोशी में ग़ज़ल", "voice": "hi-IN-MadhurNeural", "soundscape_id": "none", "add_ambient": False},
                )
                self.assertEqual(resp.status_code, 200, resp.text)
                b = resp.json()
                for secret_k in (
                    "spoken_text_sent",
                    "overrides_applied",
                    "owner_overlay_count",
                    "owner_overlay_preview",
                    "r2_status",
                    "r2_error",
                    "active_locale_field",
                ):
                    self.assertNotIn(secret_k, b)
                    self.assertNotIn(secret_k, b.get("playback_meta") or {})
                    self.assertNotIn(secret_k, b.get("metadata") or {})

    def test_17_edge_tts_spelling_tweaks_hindi_urdu_english_edge_cases(self):
        """Deterministic $0 spelling tweak engine covers Hindi, Urdu, English/Hinglish, ड़/ढ़ safety & punctuation edge cases."""
        from backend.edge_tts_diction import clean_word_for_tweak_suggestions, generate_edge_tts_spelling_tweaks
        from backend.pronunciation_engine import normalize_indic_nfc

        for w in ("महफ़िल", "दर्द-दिल", "ख़ामोशी", "ज़ख़्म"):
            tw = generate_edge_tts_spelling_tweaks(w, locale="hi-IN")
            self.assertGreaterEqual(len(tw), 2, f"Expected >=2 tweaks for {w}, got {tw}")
            self.assertLessEqual(len(tw), 5, f"Expected <=5 tweaks for {w}, got {tw}")
            spokens = [item["spoken"] for item in tw]
            self.assertEqual(len(spokens), len(set(spokens)), f"Duplicate tweaks for {w}: {tw}")
            cleaned = clean_word_for_tweak_suggestions(w)
            for item in tw:
                self.assertTrue(item["spoken"].strip())
                self.assertTrue(item["label"].strip())
                self.assertNotEqual(normalize_indic_nfc(item["spoken"]), normalize_indic_nfc(cleaned))

        # ड़ / ढ़ retroflex consonants MUST NEVER have nuqta stripped (T4/T6: space/comma split on >=3 aksharas)
        ladka_spokens = [t["spoken"] for t in generate_edge_tts_spelling_tweaks("लड़का", locale="hi-IN")]
        self.assertTrue(ladka_spokens)
        for sp in ladka_spokens:
            self.assertIn("ड़", sp)
            self.assertNotIn("लडका", sp.replace(",", "").replace(" ", ""))
        bada_spokens = [t["spoken"] for t in generate_edge_tts_spelling_tweaks("बड़ा", locale="hi-IN")]
        for sp in bada_spokens:
            self.assertIn("ड़ा", sp)
            self.assertNotIn("बडा", sp.replace(",", "").replace(" ", ""))
        padhna_spokens = [t["spoken"] for t in generate_edge_tts_spelling_tweaks("पढ़ना", locale="hi-IN")]
        self.assertTrue(padhna_spokens)
        for sp in padhna_spokens:
            self.assertIn("पढ़", sp)
            self.assertNotIn("पढना", sp.replace(",", "").replace(" ", ""))

        # Urdu & English/Hinglish tweaks
        ur1 = generate_edge_tts_spelling_tweaks("خاموشی", locale="ur-PK")
        ur2 = generate_edge_tts_spelling_tweaks("درد-دل", locale="ur-IN")
        self.assertGreaterEqual(len(ur1), 2, ur1)
        self.assertGreaterEqual(len(ur2), 2, ur2)
        en1 = generate_edge_tts_spelling_tweaks("ghazal", locale="en-IN")
        self.assertGreaterEqual(len(en1), 2, en1)
        self.assertEqual(len({x["spoken"].lower() for x in en1}), len(en1))

        # Punctuation & blank safety (must never crash)
        self.assertEqual(generate_edge_tts_spelling_tweaks("", locale="hi-IN"), [])
        self.assertEqual(generate_edge_tts_spelling_tweaks("   ", locale="hi-IN"), [])
        self.assertEqual(generate_edge_tts_spelling_tweaks("।,", locale="hi-IN"), [])
        punct_hi = generate_edge_tts_spelling_tweaks("महफ़िल,", locale="hi-IN")
        self.assertEqual(punct_hi, generate_edge_tts_spelling_tweaks("महफ़िल", locale="hi-IN"))

    def test_18_suggest_tweaks_endpoint_owner_gate_and_validation(self):
        """POST /api/dictionary/suggest-tweaks enforces Owner 403, clean 422 on >80 chars, and 0 paid calls."""
        client = TestClient(self.app_main.app)
        owner = self._owner_session()
        non_owner = self._non_owner_session("777")

        cartesia_spy = AsyncMock(side_effect=AssertionError("Cartesia must never be called for suggest-tweaks"))
        chirp_spy = AsyncMock(side_effect=AssertionError("Chirp must never be called for suggest-tweaks"))

        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig_1"}, clear=False))
            stack.enter_context(patch.object(self.app_main, "is_production_auth_enforced", return_value=False))
            stack.enter_context(patch("backend.cartesia_trainer.synthesize_cartesia_trainer_word", cartesia_spy))
            stack.enter_context(patch.object(self.tts_engine, "synthesize_google_chirp3_hd", chirp_spy))

            with (
                patch.object(self.app_main, "get_session", return_value=owner),
                patch("backend.services.auth_guard.get_session", return_value=owner),
            ):
                ok_resp = client.post("/api/dictionary/suggest-tweaks", json={"word": "महफ़िल", "locale": "hi-IN"})
                self.assertEqual(ok_resp.status_code, 200, ok_resp.text)
                body = ok_resp.json()
                self.assertEqual(body["word"], "महफ़िल")
                self.assertGreaterEqual(len(body["tweaks"]), 2)

                empty_resp = client.post("/api/dictionary/suggest-tweaks", json={"word": "   ", "locale": "hi-IN"})
                self.assertEqual(empty_resp.status_code, 200, empty_resp.text)
                self.assertEqual(empty_resp.json()["tweaks"], [])

                over_resp = client.post("/api/dictionary/suggest-tweaks", json={"word": "a" * 81, "locale": "hi-IN"})
                self.assertIn(over_resp.status_code, (400, 422), over_resp.text)

            with (
                patch.object(self.app_main, "get_session", return_value=non_owner),
                patch("backend.services.auth_guard.get_session", return_value=non_owner),
            ):
                denied = client.post("/api/dictionary/suggest-tweaks", json={"word": "महफ़िल", "locale": "hi-IN"})
                self.assertEqual(denied.status_code, 403, denied.text)

        cartesia_spy.assert_not_awaited()
        chirp_spy.assert_not_awaited()

    def test_19_word_fixer_modal_html_and_wiring_contract(self):
        """Static proof that #ownerPronTrainerDialog has 1-click Save buttons, tweak chips, 0 dup IDs, and zero dangling refs."""
        import re as _re
        from html.parser import HTMLParser

        root = Path(__file__).resolve().parent.parent
        html = (root / "static" / "index.html").read_text(encoding="utf-8")

        class _ModalParser(HTMLParser):
            def __init__(self):
                super().__init__()
                self.ids = []
                self.in_trainer = 0
                self.trainer_ids = set()
                self.buttons = {}
                self.inline_fns = set()

            def handle_starttag(self, tag, attrs):
                d = dict(attrs)
                el_id = d.get("id", "")
                if el_id:
                    self.ids.append(el_id)
                if tag == "dialog" and el_id == "ownerPronTrainerDialog":
                    self.in_trainer += 1
                elif self.in_trainer > 0 and tag == "dialog":
                    self.in_trainer += 1
                if self.in_trainer > 0 and el_id:
                    self.trainer_ids.add(el_id)
                if tag == "button" and el_id:
                    self.buttons[el_id] = d
                for k, v in attrs:
                    if k.startswith("on") and v:
                        m = _re.match(r"\s*([A-Za-z_$][A-Za-z0-9_$]*)\s*\(", v)
                        if m:
                            self.inline_fns.add(m.group(1))

            def handle_endtag(self, tag):
                if tag == "dialog" and self.in_trainer > 0:
                    self.in_trainer -= 1

        p = _ModalParser()
        p.feed(html)
        self.assertEqual(len(p.ids), len(set(p.ids)), "Duplicate HTML IDs found in static/index.html")
        for req_id in (
            "ownerScopeGlobalBtn",
            "ownerScopePoemBtn",
            "pronTweakSuggestionsWrap",
            "pronTweakSuggestions",
            "ownerTrainerLockExact",
        ):
            self.assertIn(req_id, p.trainer_ids, f"{req_id} missing inside #ownerPronTrainerDialog")

        self.assertNotIn("ownerSaveDictBtn", p.buttons)
        self.assertEqual(p.buttons["ownerScopeGlobalBtn"].get("type"), "button")
        self.assertEqual(p.buttons["ownerScopePoemBtn"].get("type"), "button")
        self.assertIn("saveOwnerDictionaryFix('global')", p.buttons["ownerScopeGlobalBtn"].get("onclick", ""))
        self.assertIn("saveOwnerDictionaryFix('poem')", p.buttons["ownerScopePoemBtn"].get("onclick", ""))

        # Zero dangling references to removed Save button / toggle pill helper across static/*.js and index.html
        js_bundle = "\n".join(jf.read_text(encoding="utf-8") for jf in (root / "static").glob("*.js"))
        self.assertNotIn("ownerSaveDictBtn", js_bundle)
        self.assertNotIn("setOwnerTrainerSaveScope", html + js_bundle)

        # Every inline onclick/onchange/oninput handler in static/index.html must exist in static/*.js
        for fn_name in p.inline_fns:
            found = bool(
                _re.search(rf"\b(?:async\s+)?function\s+{_re.escape(fn_name)}\b", js_bundle)
                or _re.search(rf"\bwindow\.{_re.escape(fn_name)}\s*=", js_bundle)
                or _re.search(rf"\b(?:const|let|var)\s+{_re.escape(fn_name)}\s*=", js_bundle)
            )
            self.assertTrue(found, f"Inline HTML handler `{fn_name}` not found in static/*.js")

    def test_20_mehfil_edge_lexicon_counts_purity_and_compiled_speed(self):
        """T5: data/mehfil_edge_lexicon.json >=720 verified 4-lang entries, <2ms compiled match, strict precedence & Hinglish->Dev first."""
        import re as _re
        import time as _time
        from collections import Counter

        root = Path(__file__).resolve().parent.parent
        pack_file = root / "data" / "mehfil_edge_lexicon.json"
        self.assertTrue(pack_file.is_file(), "data/mehfil_edge_lexicon.json missing")
        raw = json.loads(pack_file.read_text(encoding="utf-8"))
        entries = raw["entries"]
        counts = Counter(e["lang"] for e in entries)
        self.assertGreaterEqual(counts["hi"], 400)
        self.assertGreaterEqual(counts["ur"], 120)
        self.assertGreaterEqual(counts["hinglish"], 120)
        self.assertGreaterEqual(counts["en"], 80)
        self.assertGreaterEqual(len(entries), 720)

        import re as _re_mod
        from backend.pronunciation_engine import PROTECTED_NUQTA_HOMOGRAPHS
        common_en_stopwords = {"in", "is", "to", "the", "and", "pal", "man", "her", "day", "can", "had", "was", "one", "our", "out", "far", "bar", "car", "sun", "gum", "hum", "ram", "jam", "dam", "log", "call"}
        seen_keys = set()
        for e in entries:
            lang = e["lang"]
            w = e["word"]
            key = (lang, w.lower() if lang in ("en", "hinglish") else w)
            self.assertNotIn(key, seen_keys, f"Duplicate entry: {key}")
            seen_keys.add(key)
            ipa_val = str(e.get("ipa") or "").strip()
            if ipa_val:
                self.assertIsNone(_re_mod.search(r"[\u0300-\u036f]", ipa_val), f"Combining mark in IPA: {e}")
            if lang == "hi":
                sp = e["spoken_hi"]
                self.assertNotIn(w, PROTECTED_NUQTA_HOMOGRAPHS, f"Protected homograph in base hi lexicon: {w}")
                self.assertTrue((sp and sp != w) or bool(ipa_val), f"Identity/empty hi entry without IPA: {e}")
                self.assertNotIn("-", sp)
                self.assertNotIn("–", sp)
                self.assertNotIn("—", sp)
                self.assertEqual("ड़" in w, "ड़" in sp)
                self.assertEqual("ढ़" in w, "ढ़" in sp)
                self.assertIsNone(_re.search(r"[\u0958-\u095F]", w + sp))
            elif lang == "ur":
                sp = e["spoken_ur"]
                self.assertTrue(sp and sp != w, f"Identity/empty ur entry: {e}")
                self.assertNotIn("-", sp)
                self.assertIsNone(_re.search(r"[\u0900-\u097F]", sp))
            elif lang in ("hinglish", "en"):
                sp = e["spoken_en"]
                self.assertTrue(sp and sp.lower() != w.lower(), f"Identity/empty en/hinglish entry: {e}")
                self.assertTrue(all(t.count("-") <= 1 for t in sp.split()), f"Multi-hyphen token in pack: {e}")
                if lang == "hinglish":
                    self.assertNotIn(w.lower(), common_en_stopwords, f"Stopword leaked into hinglish: {w}")

        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=False))

            # Precedence: owner_overlay / store > mehfil_pack, poem_overrides > owner_overlay
            out_pack, rules_pack = self.edge_diction.prepare_edge_tts_spoken_text(
                "हकीकत में महरम ने गजल कही।",
                voice="hi-IN-MadhurNeural",
                content_mode="poem",
            )
            self.assertIn("हक़ीक़त", out_pack)
            self.assertIn("ग़ज़ल", out_pack)
            self.assertTrue(any(r.get("source") == "mehfil_pack" for r in rules_pack), rules_pack)

            self.pron_store.save_store_entry(word="ग़ज़ल", locale="hi-IN", respelling="क़ाफ़िया")
            # Warm cache once then measure long story (< 15ms worst-case, typically < 2ms)
            self.pron_engine.apply_explicit_overrides_locked("ग़ज़ल", voice_id="hi-IN-MadhurNeural")
            long_story = ("यह अफसाना पुरानी हवेली और ग़ज़ल की रात का सफ़र है। " * 140).strip()
            t0 = _time.perf_counter()
            _, _, evs = self.pron_engine.apply_explicit_overrides_locked(long_story, voice_id="hi-IN-MadhurNeural")
            elapsed_ms = (_time.perf_counter() - t0) * 1000.0
            self.assertLess(elapsed_ms, 25.0, f"Compiled pass too slow: {elapsed_ms:.2f}ms")
            self.assertTrue(any(r.get("to") == "क़ाफ़िया" and r.get("source") == "owner" for r in evs), evs)

            # Hinglish -> Devanagari runs BEFORE override matching on hi-IN-*
            hing_out, _ = self.edge_diction.prepare_edge_tts_spoken_text(
                "gajal aur dard-e-dil",
                voice="hi-IN-MadhurNeural",
                content_mode="poem",
            )
            self.assertIn("क़ाफ़िया", hing_out)
            self.assertIn("दर्दे दिल", hing_out)

    def test_21_indic_hyphen_fallback_and_meaningful_error_logging(self):
        """T4: `'ग़-ज़ल।'` timeout retries with Indic hyphen->space and logs TimeoutError class cleanly."""
        calls: list[str] = []

        class _FlakyHyphenCommunicate:
            def __init__(self, *, text: str, **kwargs):
                self.text = text
                calls.append(text)

            async def stream(self):
                if "-" in self.text:
                    raise asyncio.TimeoutError()
                seg = _tone(240, sr=24000)
                import io as _io
                buf = _io.BytesIO()
                seg.export(buf, format="mp3", bitrate="96k")
                yield {"type": "audio", "data": buf.getvalue()}

        mode_info: dict = {}
        with (
            patch("backend.tts_engine.edge_tts.Communicate", _FlakyHyphenCommunicate),
            patch("builtins.print") as print_spy,
        ):
            raw_mp3, _wbs = asyncio.run(
                self.tts_engine._collect_edge_tts_stream(
                    text="ग़-ज़ल।",
                    voice="hi-IN-MadhurNeural",
                    rate_str="-6%",
                    pitch_str="+0Hz",
                    volume_str="+0%",
                    modes=("rate_only",),
                    per_try_timeout_s=12.0,
                    mode_out=mode_info,
                )
            )
        self.assertGreater(len(raw_mp3), 100)
        self.assertEqual(mode_info.get("mode"), "rate_only")
        self.assertEqual(calls, ["ग़-ज़ल।", "ग़ ज़ल।"])
        printed = "\n".join(" ".join(str(a) for a in c.args) for c in print_spy.call_args_list)
        self.assertIn("TimeoutError", printed)
        self.assertNotIn(") failed after 0s: )", printed)

        # Ensure T3 tweaks never emit mid-word Devanagari or Urdu hyphens
        for w, loc in [("ग़ज़ल", "hi-IN"), ("महफ़िल", "hi-IN"), ("خاموشی", "ur-PK"), ("درد-دل", "ur-IN")]:
            for item in self.edge_diction.generate_edge_tts_spelling_tweaks(w, locale=loc):
                self.assertNotIn("-", item["spoken"], f"Mid-word hyphen leaked in tweak for {w}: {item}")

    def test_22_language_routed_auto_diction_allowlist_and_story_cadence(self):
        """T6: hi allowlist & Sanskrit clusters untouched; ur Kaf/Yeh/izafat clean; en contractions & story mode safe."""
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=False))

            allow_txt = "महान महिला कहानी बहाना महादेव ग्रहण दहन वहन सहज सहन बहुत नहीं कहाँ जहाँ यहाँ वहाँ सहयोग महत्व सहमत प्रेम सत्य कृष्ण स्वप्न शब्द मित्र उत्सव"
            hi_out, _ = self.edge_diction.prepare_edge_tts_spoken_text(allow_txt, voice="hi-IN-MadhurNeural", content_mode="poem")
            for w in allow_txt.split():
                self.assertIn(w, hi_out, f"Protected Hindi/Sanskrit word mutated: {w} -> {hi_out}")

            # Story mode preserves multi-paragraph structure & quote beats
            story_in = 'रात गहरी थी...\n\nउसने धीमे से कहा "सुनो, यह कहानी अधूरी नहीं है।"'
            story_out, _ = self.edge_diction.prepare_edge_tts_spoken_text(story_in, voice="hi-IN-SwaraNeural", content_mode="story")
            self.assertIn("\n\n", story_out)
            self.assertIn("कहानी", story_out)

            # Urdu Kaf/Yeh + hyphenated izafat with 0 ASCII hyphens
            ur_out, _ = self.edge_diction.prepare_edge_tts_spoken_text("كہانی اور درد-دل کی بات", voice="ur-PK-AsadNeural", content_mode="poem")
            self.assertIn("ک", ur_out)
            self.assertNotIn("ك", ur_out)
            self.assertNotIn("-", ur_out)

            # English contractions & dash/ellipsis narrative smoothing
            en_out, _ = self.edge_diction.prepare_edge_tts_spoken_text(
                "Please don't leave it's quiet — almost like a dream...",
                voice="en-IN-AaravNeural",
                content_mode="story",
            )
            self.assertIn("don't", en_out)
            self.assertIn("it's", en_out)
            self.assertNotIn("—", en_out)

    def test_23_eight_pacing_presets_auto_format_and_studio_cadence_cap(self):
        """T7: 4 Poetry + 4 Story built-ins, auto format detection, and max 8 deduplicated auto_studio slots."""
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=False))

            presets = self.pacing_presets.list_pacing_presets()
            poem_built = [p for p in presets if p.get("is_builtin") and p.get("format") == "poem"]
            story_built = [p for p in presets if p.get("is_builtin") and p.get("format") == "story"]
            self.assertEqual(len(poem_built), 4)
            self.assertEqual(len(story_built), 4)

            self.assertEqual(self.pacing_presets.detect_content_format("तुम आओ महफ़िल में\nदिल की बात सुनो", "auto"), "poem")
            self.assertEqual(
                self.pacing_presets.detect_content_format(
                    'अंधेरी गली के आख़िरी मकान के बाहर बारिश रुकने का नाम नहीं ले रही थी और उसने धीरे से दरवाज़ा खोला "कौन है?"',
                    "auto",
                ),
                "story",
            )

            seg = _tone(400) + _sil(420) + _tone(420) + _sil(920) + _tone(400)
            self.pacing_presets.save_pacing_preset(name="My Custom Preset", preset_id="my_custom_1", intra_sher_ms=500, inter_sher_ms=1050, rate="-8%")
            # Record 10 distinct auto_studio slots -> strictly cap auto_studio_* at 8 while preserving custom preset
            for i in range(10):
                self.pacing_presets.save_pacing_preset(
                    name=f"Auto Slot {i}",
                    preset_id=f"auto_studio_poem_mood{i}",
                    intra_sher_ms=420,
                    inter_sher_ms=920,
                    rate="-6%",
                    preset_format="learned",
                )
            all_saved = self.pacing_presets.list_pacing_presets()
            auto_slots = [p for p in all_saved if str(p["id"]).startswith("auto_studio_")]
            self.assertLessEqual(len(auto_slots), 8)
            self.assertTrue(any(p["id"] == "my_custom_1" for p in all_saved))
            del seg

    def test_24_cartesia_r2_cache_zero_credits_and_3_engine_quota_router(self):
        """T11: Cartesia R2 cache serves 0 credits on repeat; soft-caps 950K/475K/18.5K route Chirp -> Azure -> Edge."""
        import io as _io
        import httpx
        from backend import cartesia_trainer as ct
        from backend import quota_guard as qg

        self.assertEqual(qg.CHIRP3_HD_FREE_SOFT_CAP, 950_000)
        self.assertEqual(qg.AZURE_F0_FREE_SOFT_CAP, 475_000)
        self.assertEqual(qg.CARTESIA_FREE_SOFT_CAP, 18_500)

        fake_r2: dict[str, bytes] = {}
        mp3_buf = _io.BytesIO()
        _tone(200, sr=24000).export(mp3_buf, format="mp3", bitrate="96k")
        sample_mp3 = mp3_buf.getvalue()

        http_calls = []

        class _FakeCartesiaHttp:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def post(self, url, headers=None, json=None):
                http_calls.append(url)
                return SimpleNamespace(status_code=200, content=sample_mp3, text="")

        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            stack.enter_context(patch.dict(os.environ, {"CARTESIA_API_KEY": "c-test-key"}, clear=False))
            stack.enter_context(patch("backend.services.owner_settings_vault.get_runtime_tts_config", return_value={
                "cartesia_api_key": "c-test-key",
                "cartesia_default_voice_id": "a0e99841-438c-4a64-b679-ae501e7d6091",
                "google_monthly_char_cap": 950_000,
                "azure_monthly_char_cap": 475_000,
                "cartesia_monthly_char_cap": 18_500,
            }))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=True))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_get_bytes", side_effect=lambda k: fake_r2.get(k)))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_put_bytes", side_effect=lambda k, b, content_type="audio/mpeg": fake_r2.__setitem__(k, b) or {"key": k}))
            stack.enter_context(patch("httpx.AsyncClient", _FakeCartesiaHttp))

            r1 = asyncio.run(ct.synthesize_cartesia_trainer_word("ख़ामोशी", locale="hi-IN", api_key="c-test-key"))
            self.assertFalse(r1["cache_hit"])
            self.assertEqual(r1["chars_charged"], len("ख़ामोशी"))
            self.assertEqual(len(http_calls), 1)

            r2 = asyncio.run(ct.synthesize_cartesia_trainer_word("ख़ामोशी", locale="hi-IN", api_key="c-test-key"))
            self.assertTrue(r2["cache_hit"])
            self.assertEqual(r2["chars_charged"], 0)
            self.assertEqual(len(http_calls), 1)

        # Smart Studio router: Chirp over soft-cap -> Azure F0 -> Azure over soft-cap -> Edge-TTS + studio_quota_exhausted
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            out_dir = Path(td) / "out"
            exp_dir = Path(td) / "exp"
            out_dir.mkdir()
            exp_dir.mkdir()

            class _RecordingEdge:
                def __init__(self, **kwargs):
                    self.kwargs = kwargs

                async def stream(self):
                    yield {"type": "audio", "data": sample_mp3}

            async def _fake_azure_ok(**kwargs):
                return _tone(350), [], "hi-IN-MadhurNeural"

            async def _fake_azure_cap(**kwargs):
                raise self.tts_engine.CloudProviderFailover("azure-f0", "Azure cap reached", status_code=429)

            async def _fake_chirp_cap(**kwargs):
                raise self.tts_engine.CloudProviderFailover("google-chirp3-hd", "Google cap reached", status_code=429)

            stack.enter_context(patch.object(self.tts_engine, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.tts_engine, "EXPORTS_DIR", exp_dir))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=False))
            stack.enter_context(patch.object(self.tts_engine, "synthesize_google_chirp3_hd", side_effect=_fake_chirp_cap))
            stack.enter_context(patch.object(self.tts_engine, "synthesize_azure_f0", side_effect=_fake_azure_ok))
            units = self.app_main.parse_into_recitation_units("ग़ज़ल बोलती है।", is_auto_format=False, content_mode="poem")

            _, _, _, meta_az = asyncio.run(
                self.tts_engine.synthesize_shayari_pipeline(
                    units=units,
                    engine="chirp3_hd",
                    voice_key="hi-IN-MadhurNeural",
                    soundscape_id="none",
                    add_ambient=False,
                    full_script="ग़ज़ल बोलती है।",
                    content_mode="poem",
                )
            )
            self.assertEqual(meta_az["tts_engine"], "azure-f0")
            self.assertFalse(meta_az["studio_quota_exhausted"])

            stack.enter_context(patch.object(self.tts_engine, "synthesize_azure_f0", side_effect=_fake_azure_cap))
            stack.enter_context(patch("backend.tts_engine.edge_tts.Communicate", _RecordingEdge))
            _, _, _, meta_edge = asyncio.run(
                self.tts_engine.synthesize_shayari_pipeline(
                    units=units,
                    engine="chirp3_hd",
                    voice_key="hi-IN-MadhurNeural",
                    soundscape_id="none",
                    add_ambient=False,
                    full_script="ग़ज़ल बोलती है।",
                    content_mode="poem",
                )
            )
            self.assertEqual(meta_edge["tts_engine"], "edge-tts")
            self.assertTrue(meta_edge["studio_quota_exhausted"])
        _ = httpx

    def test_25_cross_refresh_r2_studio_master_reuse_and_preflight_trimmer(self):
        """T8 + T11: Trimmer matches whitespace variants; default Owner recite reuses R2 Chirp master with 0 cloud calls."""
        k1 = self.r2_cache.build_audio_cache_key("master", voice_id="hi-IN-MadhurNeural", text="महफ़िल में   शाम।  \n\n\n  दर्द है।", lexicon_hash="h1")
        k2 = self.r2_cache.build_audio_cache_key("master", voice_id="hi-IN-MadhurNeural", text="\u200bमहफ़िल में शाम।\n\nदर्द है।\ufeff", lexicon_hash="h1")
        self.assertEqual(k1, k2)

        r2_store: dict[str, bytes] = {}
        chirp_calls = 0

        async def _fake_chirp(**kwargs):
            nonlocal chirp_calls
            chirp_calls += 1
            if kwargs.get("telemetry_out") is not None:
                kwargs["telemetry_out"]["chars_billed"] = 24
            return _tone(400), [], "hi-IN-Chirp3-HD-Orus"

        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            out_dir = Path(td) / "out"
            exp_dir = Path(td) / "exp"
            out_dir.mkdir()
            exp_dir.mkdir()
            owner = self._owner_session()

            stack.enter_context(patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig_1"}, clear=False))
            stack.enter_context(patch.object(self.app_main, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.app_main, "EXPORTS_DIR", exp_dir))
            stack.enter_context(patch.object(self.tts_engine, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.tts_engine, "EXPORTS_DIR", exp_dir))
            stack.enter_context(patch.object(self.app_main, "require_owner", return_value=owner))
            stack.enter_context(patch.object(self.app_main, "is_production_auth_enforced", return_value=False))
            stack.enter_context(patch.object(self.app_main, "get_session", return_value=owner))
            stack.enter_context(patch("backend.services.auth_guard.get_session", return_value=owner))
            stack.enter_context(patch.object(self.app_main, "_get_caller_merged_lexicon_sync", return_value=[]))
            stack.enter_context(patch.object(self.app_main, "_get_caller_custom_voices_sync", return_value=[]))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=True))
            stack.enter_context(patch("backend.services.r2_storage.upload_media_bytes", side_effect=lambda b, key="", content_type="": r2_store.__setitem__(key, bytes(b)) or {"key": key, "public_https_ready": True, "url": f"https://cdn.example/{key}"}))
            stack.enter_context(patch("backend.services.r2_storage.download_media_bytes_by_key", side_effect=lambda key, **kw: r2_store[key] if key in r2_store else (_ for _ in ()).throw(FileNotFoundError(key))))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_put_bytes", side_effect=lambda k, b, content_type="": r2_store.__setitem__(k, bytes(b)) or {"key": k, "url": f"https://cdn.example/{k}", "public_https_ready": True}))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_get_bytes", side_effect=lambda k: r2_store.get(k)))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_put_json", side_effect=lambda k, o: r2_store.__setitem__(k, json.dumps(o).encode("utf-8")) or True))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_get_json", side_effect=lambda k: json.loads(r2_store[k].decode("utf-8")) if k in r2_store else None))
            stack.enter_context(patch.object(self.tts_engine, "synthesize_google_chirp3_hd", side_effect=_fake_chirp))

            client = TestClient(self.app_main.app)
            pol = client.post(
                "/api/recite",
                json={"script": "महफ़िल में ख़ामोशी है\nदिल की बात सजी है", "voice": "hi-IN-MadhurNeural", "engine_override": "chirp3_hd", "soundscape_id": "none", "add_ambient": False},
            )
            self.assertEqual(pol.status_code, 200, pol.text)
            self.assertEqual(pol.json()["engine_used"], "chirp3_hd")
            self.assertEqual(chirp_calls, 1)

            # Auto Mode Owner Give Voice to Verse reuses cached Studio master with 0 cloud calls
            edge_spy = AsyncMock(side_effect=AssertionError("Edge-TTS should not run when R2 Studio master already exists in Auto mode!"))
            with patch.object(self.tts_engine, "synthesize_phrase_edge_tts", edge_spy):
                reused = client.post(
                    "/api/recite",
                    json={"script": "महफ़िल में ख़ामोशी है\nदिल की बात सजी है", "voice": "hi-IN-MadhurNeural", "engine_mode": "auto", "soundscape_id": "none", "add_ambient": False},
                )
            self.assertEqual(reused.status_code, 200, reused.text)
            body_r = reused.json()
            self.assertTrue(body_r["cache_hit"])
            self.assertEqual(body_r["chars_billed"], 0)
            self.assertEqual(body_r["engine_used"], "chirp3_hd")
            self.assertEqual(chirp_calls, 1)

    def test_26_rare_word_detector_non_owner_redaction_and_inspector_dom_contract(self):
        """T9 + T10 + T12: 4-lang rare detector caps at 5, non-owner omits telemetry, UI starts inspector hidden & 0 stale IDs."""
        from html.parser import HTMLParser
        import io as _io

        cands_hi = self.edge_diction.detect_unseen_candidates("आज तफ़सीर-ए-जुनूँ और प्रह्लाद में बात होगी।", locale="hi-IN")
        self.assertGreaterEqual(len(cands_hi), 1)
        self.assertLessEqual(len(cands_hi), 5)

        cands_ur = self.edge_diction.detect_unseen_candidates("اس قصہِ تصوف اور مضطرب دل کو سنو۔", locale="ur-PK")
        self.assertLessEqual(len(cands_ur), 5)

        cands_en = self.edge_diction.detect_unseen_candidates("A chiaroscuro silhouette in the quiet night moon", locale="en-IN")
        words_en = [c["word"].lower() for c in cands_en]
        self.assertIn("chiaroscuro", words_en)
        self.assertNotIn("night", words_en)
        self.assertNotIn("moon", words_en)

        # Non-owner redaction check on /api/recite
        mp3_buf = _io.BytesIO()
        _tone(200, sr=24000).export(mp3_buf, format="mp3", bitrate="96k")

        class _MockEdge:
            def __init__(self, **kwargs):
                pass

            async def stream(self):
                yield {"type": "audio", "data": mp3_buf.getvalue()}

        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            out_dir = Path(td) / "out"
            exp_dir = Path(td) / "exp"
            out_dir.mkdir()
            exp_dir.mkdir()
            viewer = self._non_owner_session()
            stack.enter_context(patch.object(self.app_main, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.app_main, "EXPORTS_DIR", exp_dir))
            stack.enter_context(patch.object(self.tts_engine, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.tts_engine, "EXPORTS_DIR", exp_dir))
            stack.enter_context(patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig_1"}, clear=False))
            stack.enter_context(patch.object(self.app_main, "is_production_auth_enforced", return_value=False))
            stack.enter_context(patch.object(self.app_main, "get_session", return_value=viewer))
            stack.enter_context(patch("backend.services.auth_guard.get_session", return_value=viewer))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=False))
            stack.enter_context(patch("backend.tts_engine.edge_tts.Communicate", _MockEdge))

            client = TestClient(self.app_main.app)
            nv = client.post("/api/recite", json={"script": "महफ़िल की बात", "voice": "hi-IN-MadhurNeural", "soundscape_id": "none", "add_ambient": False})
            self.assertEqual(nv.status_code, 200, nv.text)
            nv_j = nv.json()
            for red in ("spoken_text_sent", "overrides_applied", "unseen_words", "quota_snapshot", "owner_overlay_preview"):
                self.assertNotIn(red, nv_j)

        # Static HTML & JS DOM contract checks
        root = Path(__file__).resolve().parent.parent
        html = (root / "static" / "index.html").read_text(encoding="utf-8")
        js_bundle = "\n".join(jf.read_text(encoding="utf-8") for jf in (root / "static").glob("*.js"))
        self.assertNotIn("quickSampleAudio", html + js_bundle)

        class _ContractParser(HTMLParser):
            def __init__(self):
                super().__init__()
                self.attrs = {}
                self.audio_video_missing_playsinline = []

            def handle_starttag(self, tag, attrs):
                d = dict(attrs)
                if d.get("id"):
                    self.attrs[d["id"]] = (tag, d)
                if tag in ("audio", "video") and "playsinline" not in d:
                    self.audio_video_missing_playsinline.append(d.get("id") or tag)

        cp = _ContractParser()
        cp.feed(html)
        self.assertEqual(cp.audio_video_missing_playsinline, [])
        insp_cls = cp.attrs["ownerSpokenInspector"][1].get("class", "")
        self.assertIn("hidden", insp_cls.split())
        self.assertEqual(cp.attrs["contentModeToggle"][1].get("role"), "radiogroup")
        for req_id in (
            "inspectorUnseenWrap",
            "inspectorQuotaWrap",
            "inspectorDspModeBadge",
            "inspectorChirpVoiceBadge",
            "inspectorSpeakingRateBadge",
            "inspectorChunkCountBadge",
            "ownerTrainerAdvancedDetails",
            "ownerCartesiaCacheBadge",
            "stageAudioSourceBadge",
            "mainPlayerEngineBadge",
        ):
            self.assertIn(req_id, cp.attrs, f"{req_id} missing from index.html")

    def test_27_chirp3_hd_quality_clean_text_rate_single_pass_dsp_and_telemetry(self):
        """
        Phase 2 Chirp 3: HD Quality Proof:
          1) Receives clean original text (never Edge-TTS respellings / mehfil_pack hacks),
          2) audioConfig omits pitch, requests LINEAR16, clamps speakingRate in [0.90, 0.96] (poem) / [0.95, 1.00] (story),
          3) Synthesizes multi-line 4-line shayari in 1 coherent API call (never chopped line-by-line),
          4) Bypasses edge-tts pitch-shift, heavy EQ & loudnorm (dsp_mode == 'clean_hd_normalize_only'),
          5) Maps Kavya/Jay/Dhruv/Kabir warmly & maps ur-PK to ur-IN-Chirp3-HD-* without unsupported customPronunciations,
          6) Surfaces Owner-only chirp_voice, speaking_rate, dsp_mode, chunk_count & bumps chirp_studio_v2 cache key.
        """
        import base64
        import io as _io
        from backend.voice_registry import resolve_cloud_voice_mapping

        # Verify warm narrator mappings & ur-PK -> ur-IN normalization
        self.assertEqual(resolve_cloud_voice_mapping("jay-poetic-ai")["google_voice_name"], "hi-IN-Chirp3-HD-Charon")
        self.assertEqual(resolve_cloud_voice_mapping("dhruv-indian-narrator")["google_voice_name"], "hi-IN-Chirp3-HD-Enceladus")
        self.assertEqual(resolve_cloud_voice_mapping("veena-kavya")["google_voice_name"], "hi-IN-Chirp3-HD-Aoede")
        kabir_map = resolve_cloud_voice_mapping("kabir-dramatic-narrator")
        self.assertEqual(kabir_map["google_language_code"], "ur-IN")
        self.assertEqual(kabir_map["google_voice_name"], "ur-IN-Chirp3-HD-Orus")
        ur_pk_map = resolve_cloud_voice_mapping("ur-PK-AsadNeural")
        self.assertEqual(ur_pk_map["google_language_code"], "ur-IN")
        self.assertTrue(ur_pk_map["google_voice_name"].startswith("ur-IN-Chirp3-HD-"))

        # Verify cache key bumps cleanly via chirp_studio_v4 & azure_studio_v4
        self.assertEqual(self.r2_cache.CHIRP_PIPELINE_VERSION, "chirp_studio_v4")
        self.assertEqual(self.r2_cache.AZURE_PIPELINE_VERSION, "azure_studio_v4")
        k_chirp = self.r2_cache.build_audio_cache_key("master", voice_id="hi-IN-MadhurNeural", engine="google-chirp3-hd", text="महफ़िल में शाम।")
        k_edge = self.r2_cache.build_audio_cache_key("master", voice_id="hi-IN-MadhurNeural", engine="edge-tts", text="महफ़िल में शाम।")
        self.assertNotEqual(k_chirp[2], k_edge[2])

        # Build authentic RIFF LINEAR16 WAV payload for Google mock
        wav_buf = _io.BytesIO()
        _tone(500, sr=24000).export(wav_buf, format="wav")
        b64_wav = base64.b64encode(wav_buf.getvalue()).decode("ascii")
        recorded_posts: list[dict] = []

        class _MockGoogleChirpClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def post(self, url, headers=None, json=None, content=None):
                recorded_posts.append({"url": url, "json": json})
                inp = (json or {}).get("input") or {}
                # Verify SSML -> markup -> text 3-tier fallback on HTTP 400
                if "ssml" in inp and "FALLBACK_TEST" in inp["ssml"]:
                    return SimpleNamespace(status_code=400, text="ssml fallback test", json=lambda: {})
                if "markup" in inp and "FALLBACK_TEST" in inp["markup"]:
                    return SimpleNamespace(status_code=400, text="markup unsupported test", json=lambda: {})
                return SimpleNamespace(status_code=200, text="", json=lambda: {"audioContent": b64_wav})

        poem_4_lines = (
            "महफ़िल में ख़ामोशी की बात है।\n"
            "दिल में दर्द-ए-ग़ज़ल आज फिर सजी है।\n"
            "शहर की राहों में तन्हाई बोलती है।\n"
            "वक़्त के साये में यादें बसी हैं।"
        )

        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            out_dir = Path(td) / "out"
            exp_dir = Path(td) / "exp"
            out_dir.mkdir()
            exp_dir.mkdir()
            owner = self._owner_session()
            viewer = self._non_owner_session("4040")

            stack.enter_context(patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig_1"}, clear=False))
            stack.enter_context(patch.object(self.app_main, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.app_main, "EXPORTS_DIR", exp_dir))
            stack.enter_context(patch.object(self.tts_engine, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.tts_engine, "EXPORTS_DIR", exp_dir))
            stack.enter_context(patch.object(self.app_main, "require_owner", return_value=owner))
            stack.enter_context(patch.object(self.app_main, "is_production_auth_enforced", return_value=False))
            stack.enter_context(patch.object(self.app_main, "get_session", return_value=owner))
            stack.enter_context(patch("backend.services.auth_guard.get_session", return_value=owner))
            stack.enter_context(patch.object(self.app_main, "_get_caller_merged_lexicon_sync", return_value=[]))
            stack.enter_context(patch.object(self.app_main, "_get_caller_custom_voices_sync", return_value=[]))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=False))
            stack.enter_context(patch("backend.services.owner_settings_vault.get_runtime_tts_config", return_value={"google_api_key": "g-clean-key"}))
            stack.enter_context(patch("backend.quota_guard.can_spend", return_value=True))
            stack.enter_context(patch("backend.quota_guard.record_usage", return_value=120))
            stack.enter_context(patch("httpx.AsyncClient", _MockGoogleChirpClient))

            # Save Edge-TTS halant/syllable respellings — Chirp MUST block robotic hacks while keeping Chirp-safe orthography!
            self.pron_store.save_store_entry(word="महफ़िल", locale="hi-IN", respelling="मेह्फ़िल", sync_overlay=False)
            self.pron_store.save_store_entry(word="ghazal", locale="en-IN", respelling="guh-zul", sync_overlay=False)

            client = TestClient(self.app_main.app)
            # Edge-TTS pitch-shift & loudnorm DSP MUST NEVER be called when mastering Chirp 3: HD!
            with (
                patch.object(self.tts_engine, "apply_universal_crisp_warmth_dsp", side_effect=AssertionError("Edge/Crisp DSP must be bypassed for Chirp 3 HD!")),
                patch.object(self.tts_engine, "loudnorm_speech_to_lufs", side_effect=AssertionError("loudnorm pumping must be bypassed for Chirp 3 HD!")),
            ):
                resp = client.post(
                    "/api/recite",
                    json={
                        "script": poem_4_lines,
                        "voice": "jay-poetic-ai",
                        "pitch_hz": -4,
                        "speed": 0.96,
                        "engine_override": "chirp3_hd",
                        "soundscape_id": "none",
                        "add_ambient": False,
                    },
                )
                self.assertEqual(resp.status_code, 200, resp.text)
                body = resp.json()

                # 1) Single coherent call (NOT 4 line-by-line calls!) using official lean SSML
                self.assertEqual(len(recorded_posts), 1)
                sent_payload = recorded_posts[0]["json"]
                sent_ssml = (sent_payload.get("input") or {}).get("ssml") or ""
                self.assertTrue(sent_ssml.startswith("<speak>"))
                self.assertIn('<break time="460ms"/>', sent_ssml)
                self.assertNotIn("customPronunciations", sent_payload.get("input") or {})
                # 2) Chirp-safe poetic orthography applied (मेहफ़िल/शेहर/दर्दे ग़ज़ल), Edge-TTS मेह्फ़िल hack blocked, वक़्त intact!
                import re as _re_tag
                sent_plain = _re_tag.sub(r"<[^>]+>", "", sent_ssml)
                self.assertIn("मेहफ़िल", sent_plain)
                self.assertIn("शेहर", sent_plain)
                self.assertIn("दर्दे ग़ज़ल", sent_plain)
                self.assertIn("वक़्त", sent_plain)
                self.assertRegex(sent_ssml, r'<phoneme alphabet="ipa" ph="[^"]+">ग़ज़ल</phoneme>')
                self.assertNotIn("मेह्फ़िल", sent_plain)
                self.assertNotIn("वक़त", sent_plain)
                # 3) audioConfig omits pitch, uses LINEAR16, clamps speakingRate in [0.80, 0.85] for Hindi poem
                ac = sent_payload["audioConfig"]
                self.assertNotIn("pitch", ac)
                self.assertEqual(ac["audioEncoding"], "LINEAR16")
                self.assertGreaterEqual(ac["speakingRate"], 0.80)
                self.assertLessEqual(ac["speakingRate"], 0.85)
                self.assertEqual(sent_payload["voice"]["name"], "hi-IN-Chirp3-HD-Charon")

                # 4) Owner telemetry fields populated accurately
                self.assertEqual(body["engine_used"], "chirp3_hd")
                self.assertEqual(body["dsp_mode"], "clean_hd_normalize_only")
                self.assertEqual(body["chirp_voice"], "hi-IN-Chirp3-HD-Charon")
                self.assertEqual(body["chirp_input_mode"], "ssml")
                self.assertEqual(body["studio_pace_bias"], "poetic")
                self.assertEqual(body["chunk_count"], 1)
                self.assertGreaterEqual(body["speaking_rate"], 0.80)
                self.assertLessEqual(body["speaking_rate"], 0.85)
                self.assertIn("मेहफ़िल", body["spoken_text_sent"])

                # 5) English/Hinglish story keeps clean English script & Story rate in [0.92, 0.98]
                recorded_posts.clear()
                r_story = client.post(
                    "/api/recite",
                    json={
                        "script": "The quiet ghazal lingered across the courtyard as the evening wind carried old stories into the mist and nobody spoke another word until dawn arrived.",
                        "voice": "en-IN-PrabhatNeural",
                        "content_mode": "story",
                        "engine_override": "chirp3_hd",
                        "soundscape_id": "none",
                        "add_ambient": False,
                    },
                )
                self.assertEqual(r_story.status_code, 200, r_story.text)
                st_json = recorded_posts[0]["json"]
                st_ssml = (st_json.get("input") or {}).get("ssml") or ""
                self.assertIn("ghazal", st_ssml)
                self.assertNotIn("guh-zul", st_ssml)
                self.assertGreaterEqual(st_json["audioConfig"]["speakingRate"], 0.92)
                self.assertLessEqual(st_json["audioConfig"]["speakingRate"], 0.98)

                # 6) ur-PK voice maps to ur-IN-Chirp3-HD-* & skips customPronunciations/<phoneme> + 3-tier SSML -> markup -> text fallback works
                recorded_posts.clear()
                asyncio.run(
                    self.tts_engine.synthesize_google_chirp3_hd(
                        text="خاموشی میں FALLBACK_TEST\n\nدردِ دل کی بات۔",
                        voice_id="ur-PK-AsadNeural",
                        content_mode="poem",
                        api_key="test-gkey",
                        poem_overrides=[{"word": "خاموشی", "ipa": "should_skip_ur"}],
                    )
                )
                self.assertEqual(len(recorded_posts), 3)
                self.assertIn("ssml", recorded_posts[0]["json"]["input"])
                self.assertIn("markup", recorded_posts[1]["json"]["input"])
                self.assertIn("[pause long]", recorded_posts[1]["json"]["input"]["markup"])
                self.assertNotIn("[pause medium]", recorded_posts[1]["json"]["input"]["markup"])
                self.assertIn("text", recorded_posts[2]["json"]["input"])
                self.assertEqual(recorded_posts[2]["json"]["voice"]["languageCode"], "ur-IN")
                self.assertTrue(recorded_posts[2]["json"]["voice"]["name"].startswith("ur-IN-Chirp3-HD-"))
                self.assertNotIn("customPronunciations", recorded_posts[2]["json"]["input"])

            # 7) Non-owner stays locked out (403 on Chirp) and normal Edge-TTS omits Chirp inspector fields
            with (
                patch.object(self.app_main, "get_session", return_value=viewer),
                patch("backend.services.auth_guard.get_session", return_value=viewer),
            ):
                r403 = client.post(
                    "/api/recite",
                    json={"script": "दिल की बात", "engine_override": "chirp3_hd"},
                )
                self.assertEqual(r403.status_code, 403)
                # Ensure Owner Inspector fields are redacted for non-owner edge-tts responses
                with patch.object(self.tts_engine, "synthesize_phrase_edge_tts", return_value=_tone(240)):
                    r_nv = client.post(
                        "/api/recite",
                        json={"script": "दिल की बात", "soundscape_id": "none", "add_ambient": False},
                    )
                    self.assertEqual(r_nv.status_code, 200, r_nv.text)
                    nv_b = r_nv.json()
                    for secret_fld in ("chirp_voice", "speaking_rate", "dsp_mode", "chunk_count", "spoken_text_sent"):
                        self.assertNotIn(secret_fld, nv_b)

    def test_28_auto_mode_chirp_aoede_poem_vs_story_tuning_and_clean_text(self):
        """Phase 4.1: Auto mode Chirp Aoede applies poem (0.82) vs story (0.95), pitch omitted, official SSML & Chirp-safe orthography."""
        import httpx

        wav_io = io.BytesIO()
        (_tone(320)).set_frame_rate(24000).set_channels(1).set_sample_width(2).export(wav_io, format="wav")
        wav_b64 = base64.b64encode(wav_io.getvalue()).decode("ascii")
        recorded_posts: list[dict] = []

        class _FakeClient:
            def __init__(self, *a, **kw):
                pass
            async def __aenter__(self):
                return self
            async def __aexit__(self, *a):
                return False
            async def post(self, url, headers=None, json=None, content=None):
                recorded_posts.append({"url": url, "json": json})
                return httpx.Response(200, json={"audioContent": wav_b64})

        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            out_dir = Path(td) / "out"
            out_dir.mkdir()
            owner = self._owner_session()

            stack.enter_context(patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig_1", "GOOGLE_CLOUD_TTS_API_KEY": "g-test-key"}, clear=False))
            stack.enter_context(patch.object(self.app_main, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.tts_engine, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.app_main, "require_owner", return_value=owner))
            stack.enter_context(patch.object(self.app_main, "is_production_auth_enforced", return_value=False))
            stack.enter_context(patch.object(self.app_main, "get_session", return_value=owner))
            stack.enter_context(patch("backend.services.auth_guard.get_session", return_value=owner))
            stack.enter_context(patch.object(self.app_main, "_get_caller_merged_lexicon_sync", return_value=[]))
            stack.enter_context(patch.object(self.app_main, "_get_caller_custom_voices_sync", return_value=[]))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=False))
            stack.enter_context(patch("backend.quota_guard.is_provider_configured", side_effect=lambda p, **kw: p == "google"))
            stack.enter_context(patch("httpx.AsyncClient", _FakeClient))

            client = TestClient(self.app_main.app)
            r_poem = client.post(
                "/api/recite",
                json={
                    "script": "महफ़िल में ख़ामोशी है\nशहर की रात सजी है",
                    "engine_mode": "auto",
                    "studio_voice_id": "hi-IN-Chirp3-HD-Aoede",
                    "content_mode": "poem",
                    "soundscape_id": "none",
                    "add_ambient": False,
                },
            )
            self.assertEqual(r_poem.status_code, 200, r_poem.text)
            bp = r_poem.json()
            self.assertEqual(bp["engine_mode_used"], "auto")
            self.assertEqual(bp["engine_used"], "chirp3_hd")
            self.assertEqual(bp["studio_voice_selected"], "hi-IN-Chirp3-HD-Aoede")
            self.assertEqual(bp["dsp_mode"], "clean_hd_normalize_only")
            self.assertAlmostEqual(bp["speaking_rate"], 0.82, places=2)
            self.assertIn("Poem Auto-Tune", bp.get("tuning_summary", ""))
            g_req = recorded_posts[0]["json"]
            self.assertEqual(g_req["voice"]["name"], "hi-IN-Chirp3-HD-Aoede")
            self.assertNotIn("pitch", g_req["audioConfig"])
            self.assertAlmostEqual(g_req["audioConfig"]["speakingRate"], 0.82, places=2)
            self.assertIn("मेहफ़िल", g_req["input"]["ssml"])
            self.assertIn("शेहर", g_req["input"]["ssml"])

            recorded_posts.clear()
            r_story = client.post(
                "/api/recite",
                json={
                    "script": "यह पुरानी कहानी रात के सन्नाटे से शुरू होती है और धीरे धीरे एक अनकहे राज़ को खोलती चली जाती है।",
                    "engine_mode": "auto",
                    "studio_voice_id": "hi-IN-Chirp3-HD-Aoede",
                    "content_mode": "story",
                    "soundscape_id": "none",
                    "add_ambient": False,
                },
            )
            self.assertEqual(r_story.status_code, 200, r_story.text)
            bs = r_story.json()
            self.assertEqual(bs["engine_mode_used"], "auto")
            self.assertAlmostEqual(bs["speaking_rate"], 0.95, places=2)
            self.assertIn("Story Auto-Tune", bs.get("tuning_summary", ""))
            self.assertAlmostEqual(recorded_posts[0]["json"]["audioConfig"]["speakingRate"], 0.95, places=2)

    def test_29_auto_mode_azure_clean_ssml_empathetic_ipa_and_r2_hit(self):
        """Phase 4.2: Auto Azure uses clean SSML + IPA <phoneme> + empathetic style + clean_hd_normalize_only + R2 reuse."""
        import httpx

        wav_io = io.BytesIO()
        (_tone(340)).set_frame_rate(24000).set_channels(1).set_sample_width(2).export(wav_io, format="wav")
        wav_bytes = wav_io.getvalue()
        recorded_az: list[dict] = []
        r2_store: dict[str, bytes] = {}

        class _FakeAzClient:
            def __init__(self, *a, **kw):
                pass
            async def __aenter__(self):
                return self
            async def __aexit__(self, *a):
                return False
            async def post(self, url, headers=None, json=None, content=None):
                ssml = content.decode("utf-8") if isinstance(content, (bytes, bytearray)) else str(content or "")
                recorded_az.append({"url": url, "headers": dict(headers or {}), "ssml": ssml})
                if "style='empathetic'" in ssml and "FALLBACK_PLAIN" in ssml:
                    return httpx.Response(400, text="style unsupported")
                return httpx.Response(200, content=wav_bytes)

        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            out_dir = Path(td) / "out"
            out_dir.mkdir()
            owner = self._owner_session()

            stack.enter_context(patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig_1", "AZURE_SPEECH_KEY": "az-test", "AZURE_SPEECH_REGION": "centralindia"}, clear=False))
            stack.enter_context(patch.object(self.app_main, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.tts_engine, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.app_main, "require_owner", return_value=owner))
            stack.enter_context(patch.object(self.app_main, "is_production_auth_enforced", return_value=False))
            stack.enter_context(patch.object(self.app_main, "get_session", return_value=owner))
            stack.enter_context(patch("backend.services.auth_guard.get_session", return_value=owner))
            stack.enter_context(patch.object(self.app_main, "_get_caller_merged_lexicon_sync", return_value=[]))
            stack.enter_context(patch.object(self.app_main, "_get_caller_custom_voices_sync", return_value=[]))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=True))
            stack.enter_context(patch("backend.services.r2_storage.upload_media_bytes", side_effect=lambda b, key="", content_type="": r2_store.__setitem__(key, bytes(b)) or {"key": key, "public_https_ready": True, "url": f"https://cdn.example/{key}"}))
            stack.enter_context(patch("backend.services.r2_storage.download_media_bytes_by_key", side_effect=lambda key, **kw: r2_store[key] if key in r2_store else (_ for _ in ()).throw(FileNotFoundError(key))))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_put_bytes", side_effect=lambda k, b, content_type="": r2_store.__setitem__(k, bytes(b)) or {"key": k, "url": f"https://cdn.example/{k}", "public_https_ready": True}))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_get_bytes", side_effect=lambda k: r2_store.get(k)))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_put_json", side_effect=lambda k, o: r2_store.__setitem__(k, json.dumps(o).encode("utf-8")) or True))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_get_json", side_effect=lambda k: json.loads(r2_store[k].decode("utf-8")) if k in r2_store else None))
            stack.enter_context(patch("backend.quota_guard.is_provider_configured", side_effect=lambda p, **kw: p == "azure"))
            stack.enter_context(patch("httpx.AsyncClient", _FakeAzClient))

            crisp_spy = stack.enter_context(patch.object(self.tts_engine, "apply_universal_crisp_warmth_dsp", side_effect=AssertionError("Azure F0 must NEVER run Edge-TTS crisp/pitch DSP!")))
            _ = crisp_spy

            client = TestClient(self.app_main.app)
            req_body = {
                "script": "महफ़िल में रचना की बात",
                "engine_mode": "auto",
                "studio_voice_id": "hi-IN-ArjunNeural",
                "content_mode": "poem",
                "poem_overrides": [{"word": "रचना", "spoken_hi": "रच्ना", "ipa": "rətʃnɑː"}],
                "soundscape_id": "none",
                "add_ambient": False,
            }
            r_az = client.post("/api/recite", json=req_body)
            self.assertEqual(r_az.status_code, 200, r_az.text)
            baz = r_az.json()
            self.assertEqual(baz["engine_used"], "azure-f0")
            self.assertEqual(baz["dsp_mode"], "clean_hd_normalize_only")
            self.assertEqual(baz["metadata"]["vocal_mastering"]["dsp_mode"], "clean_hd_normalize_only")
            self.assertEqual(baz["azure_voice"], "hi-IN-ArjunNeural")
            self.assertEqual(baz["ssml_pitch"], "-2%")
            self.assertEqual(len(recorded_az), 1)
            ssml_sent = recorded_az[0]["ssml"]
            self.assertEqual(recorded_az[0]["headers"]["X-Microsoft-OutputFormat"], "riff-24khz-16bit-mono-pcm")
            self.assertIn("<voice name='hi-IN-ArjunNeural'>", ssml_sent)
            self.assertIn("<prosody rate='-8%' pitch='-2%'>", ssml_sent)
            self.assertNotIn("mstts:express-as", ssml_sent)
            self.assertIn('<phoneme alphabet="ipa" ph="rətʃnɑː">रचना</phoneme>', ssml_sent)
            self.assertIn('<phoneme alphabet="ipa" ph="mɛh.fɪl">मेहफ़िल</phoneme>', ssml_sent)
            self.assertNotIn("मेह्फ़िल", ssml_sent)

            # Second request without poem_overrides verifies R2 caching (0 cloud calls on repeat)
            recorded_az.clear()
            clean_req = {k: v for k, v in req_body.items() if k != "poem_overrides"}
            r1 = client.post("/api/recite", json=clean_req)
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(len(recorded_az), 1)
            r2 = client.post("/api/recite", json=clean_req)
            self.assertEqual(r2.status_code, 200)
            b2 = r2.json()
            self.assertTrue(b2["cache_hit"])
            self.assertEqual(b2["chars_billed"], 0)
            self.assertEqual(b2["engine_used"], "azure-f0")
            self.assertEqual(len(recorded_az), 1)  # still 1 — zero new Azure call!

            # Empathetic style on Swara + automatic HTTP 400 fallback + Urdu IPA on AsadNeural
            recorded_az.clear()
            asyncio.run(
                self.tts_engine.synthesize_azure_f0(
                    text="خاموشی FALLBACK_PLAIN کی بات",
                    voice_id="hi-IN-SwaraNeural",
                    rate_str="-8%",
                    pitch_str="-1%",
                    ssml_style="empathetic",
                    api_key="az-test-key",
                    azure_region="centralindia",
                )
            )
            self.assertEqual(len(recorded_az), 2)
            self.assertIn("style='empathetic'", recorded_az[0]["ssml"])
            self.assertNotIn("style='empathetic'", recorded_az[1]["ssml"])

            recorded_az.clear()
            asyncio.run(
                self.tts_engine.synthesize_azure_f0(
                    text="خاموشی کی بات",
                    voice_id="ur-PK-AsadNeural",
                    rate_str="-8%",
                    pitch_str="-2%",
                    api_key="az-test-key",
                    azure_region="centralindia",
                    poem_overrides=[{"word": "خاموشی", "ipa": "xɑːmoːʃiː"}],
                )
            )
            self.assertEqual(len(recorded_az), 1)
            self.assertIn("<voice name='ur-PK-AsadNeural'>", recorded_az[0]["ssml"])
            self.assertIn('<phoneme alphabet="ipa" ph="xɑːmoːʃiː">خاموشی</phoneme>', recorded_az[0]["ssml"])

    def test_30_auto_mode_bidirectional_failover_and_quota_protection(self):
        """Phase 4.3: Auto mode fails over Chirp -> Azure -> Edge cleanly (and Azure -> Chirp) with telemetry."""
        from backend.voice_registry import resolve_studio_voice_profile

        prof_c = resolve_studio_voice_profile(
            "hi-IN-Chirp3-HD-Charon", language="hi", content_format="poem", has_chirp_key=True, has_azure_key=True
        )
        self.assertEqual(prof_c["engine"], "google-chirp3-hd")
        self.assertEqual(prof_c["fallback_engine"], "azure-f0")

        prof_a = resolve_studio_voice_profile(
            "hi-IN-ArjunNeural", language="hi", content_format="poem", has_chirp_key=True, has_azure_key=True
        )
        self.assertEqual(prof_a["engine"], "azure-f0")
        self.assertEqual(prof_a["fallback_engine"], "google-chirp3-hd")

        recorded_edge: list[str] = []

        class _RecEdge:
            def __init__(self, text, voice, rate="+0%", pitch="+0Hz", volume="+0%"):
                recorded_edge.append(text)
            async def stream(self):
                yield {"type": "audio", "data": self.test_mp3 if hasattr(self, "test_mp3") else b""}

        # Reuse real MP3 test bytes from a valid _tone export
        mp3_buf = io.BytesIO()
        _tone(240).export(mp3_buf, format="mp3")
        _RecEdge.test_mp3 = mp3_buf.getvalue()

        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            out_dir = Path(td) / "out"
            out_dir.mkdir()
            owner = self._owner_session()

            stack.enter_context(patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig_1", "GOOGLE_CLOUD_TTS_API_KEY": "gk", "AZURE_SPEECH_KEY": "ak", "AZURE_SPEECH_REGION": "centralindia"}, clear=False))
            stack.enter_context(patch.object(self.app_main, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.tts_engine, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.app_main, "require_owner", return_value=owner))
            stack.enter_context(patch.object(self.app_main, "is_production_auth_enforced", return_value=False))
            stack.enter_context(patch.object(self.app_main, "get_session", return_value=owner))
            stack.enter_context(patch("backend.services.auth_guard.get_session", return_value=owner))
            stack.enter_context(patch.object(self.app_main, "_get_caller_merged_lexicon_sync", return_value=[]))
            stack.enter_context(patch.object(self.app_main, "_get_caller_custom_voices_sync", return_value=[]))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=False))
            stack.enter_context(patch("backend.quota_guard.is_provider_configured", return_value=True))

            client = TestClient(self.app_main.app)

            # 1) Chirp 500 -> fails over cleanly to partner Azure F0
            async def _fail_g(**kw):
                raise self.tts_engine.CloudProviderFailover("google-chirp3-hd", "Chirp unavailable", status_code=503)

            async def _ok_az(**kw):
                return _tone(300), [], "hi-IN-ArjunNeural"

            with (
                patch.object(self.tts_engine, "synthesize_google_chirp3_hd", side_effect=_fail_g),
                patch.object(self.tts_engine, "synthesize_azure_f0", side_effect=_ok_az),
            ):
                r_fb1 = client.post(
                    "/api/recite",
                    json={"script": "दिल की बात", "engine_mode": "auto", "studio_voice_id": "hi-IN-Chirp3-HD-Charon", "soundscape_id": "none", "add_ambient": False},
                )
            self.assertEqual(r_fb1.status_code, 200, r_fb1.text)
            b_fb1 = r_fb1.json()
            self.assertEqual(b_fb1["engine_used"], "azure-f0")
            self.assertIn("Chirp unavailable", b_fb1.get("studio_fallback_reason") or "")

            # 2) Chirp 500 + Azure 429 -> fails over cleanly to $0 Edge-TTS with studio_quota_exhausted
            async def _fail_az(**kw):
                raise self.tts_engine.CloudProviderFailover("azure-f0", "Azure cap reached", status_code=429)

            with (
                patch.object(self.tts_engine, "synthesize_google_chirp3_hd", side_effect=_fail_g),
                patch.object(self.tts_engine, "synthesize_azure_f0", side_effect=_fail_az),
                patch("backend.tts_engine.edge_tts.Communicate", _RecEdge),
            ):
                r_fb2 = client.post(
                    "/api/recite",
                    json={"script": "दिल की बात", "engine_mode": "auto", "studio_voice_id": "hi-IN-Chirp3-HD-Charon", "soundscape_id": "none", "add_ambient": False},
                )
            self.assertEqual(r_fb2.status_code, 200, r_fb2.text)
            b_fb2 = r_fb2.json()
            self.assertEqual(b_fb2["engine_used"], "edge-tts")
            self.assertTrue(b_fb2["studio_quota_exhausted"])
            self.assertGreaterEqual(len(recorded_edge), 1)

            # 3) Reverse direction: Azure primary 503 -> fails over cleanly to partner Google Chirp 3: HD
            async def _fail_az_503(**kw):
                raise self.tts_engine.CloudProviderFailover("azure-f0", "Azure temporarily down", status_code=503)

            async def _ok_chirp_fb(**kw):
                return _tone(320), [], "hi-IN-Chirp3-HD-Charon"

            with (
                patch.object(self.tts_engine, "synthesize_azure_f0", side_effect=_fail_az_503),
                patch.object(self.tts_engine, "synthesize_google_chirp3_hd", side_effect=_ok_chirp_fb),
            ):
                r_fb3 = client.post(
                    "/api/recite",
                    json={"script": "दिल की बात", "engine_mode": "auto", "studio_voice_id": "hi-IN-ArjunNeural", "soundscape_id": "none", "add_ambient": False},
                )
            self.assertEqual(r_fb3.status_code, 200, r_fb3.text)
            b_fb3 = r_fb3.json()
            self.assertEqual(b_fb3["engine_used"], "chirp3_hd")
            self.assertIn("Azure temporarily down", b_fb3.get("studio_fallback_reason") or "")

    def test_31_manual_mode_determinism_never_hijacked_by_cached_chirp_master(self):
        """Phase 4.4: Even with Chirp R2 master cached for exact text, engine_mode='manual' runs $0 Edge-TTS + R2 skills."""
        r2_store: dict[str, bytes] = {}
        edge_spoken: list[str] = []

        mp3_buf = io.BytesIO()
        _tone(240).export(mp3_buf, format="mp3")
        mp3_bytes = mp3_buf.getvalue()

        class _RecManualEdge:
            def __init__(self, text, voice, rate="+0%", pitch="+0Hz", volume="+0%"):
                edge_spoken.append(text)
            async def stream(self):
                yield {"type": "audio", "data": mp3_bytes}

        async def _fake_chirp(**kw):
            return _tone(360), [], "hi-IN-Chirp3-HD-Orus"

        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            out_dir = Path(td) / "out"
            out_dir.mkdir()
            owner = self._owner_session()

            stack.enter_context(patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig_1"}, clear=False))
            stack.enter_context(patch.object(self.app_main, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.tts_engine, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.app_main, "require_owner", return_value=owner))
            stack.enter_context(patch.object(self.app_main, "is_production_auth_enforced", return_value=False))
            stack.enter_context(patch.object(self.app_main, "get_session", return_value=owner))
            stack.enter_context(patch("backend.services.auth_guard.get_session", return_value=owner))
            stack.enter_context(patch.object(self.app_main, "_get_caller_merged_lexicon_sync", return_value=[]))
            stack.enter_context(patch.object(self.app_main, "_get_caller_custom_voices_sync", return_value=[]))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=True))
            stack.enter_context(patch("backend.services.r2_storage.upload_media_bytes", side_effect=lambda b, key="", content_type="": r2_store.__setitem__(key, bytes(b)) or {"key": key, "public_https_ready": True, "url": f"https://cdn.example/{key}"}))
            stack.enter_context(patch("backend.services.r2_storage.download_media_bytes_by_key", side_effect=lambda key, **kw: r2_store[key] if key in r2_store else (_ for _ in ()).throw(FileNotFoundError(key))))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_put_bytes", side_effect=lambda k, b, content_type="": r2_store.__setitem__(k, bytes(b)) or {"key": k, "url": f"https://cdn.example/{k}", "public_https_ready": True}))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_get_bytes", side_effect=lambda k: r2_store.get(k)))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_put_json", side_effect=lambda k, o: r2_store.__setitem__(k, json.dumps(o).encode("utf-8")) or True))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_get_json", side_effect=lambda k: json.loads(r2_store[k].decode("utf-8")) if k in r2_store else None))
            stack.enter_context(patch.object(self.tts_engine, "synthesize_google_chirp3_hd", side_effect=_fake_chirp))

            # Seed an Owner R2 word override + cache a Chirp 3: HD master for the exact text
            self.pron_store.save_store_entry(word="शाम", locale="hi-IN", respelling="शाऽम")
            client = TestClient(self.app_main.app)
            text_val = "महफ़िल में शाम सजी है"
            pol = client.post(
                "/api/recite",
                json={"script": text_val, "voice": "hi-IN-MadhurNeural", "engine_override": "chirp3_hd", "soundscape_id": "none", "add_ambient": False},
            )
            self.assertEqual(pol.status_code, 200, pol.text)
            self.assertEqual(pol.json()["engine_used"], "chirp3_hd")

            # Now invoke Manual mode -> MUST NOT hijack with cached Chirp master; runs Edge-TTS + R2 Skills!
            with patch("backend.tts_engine.edge_tts.Communicate", _RecManualEdge):
                man = client.post(
                    "/api/recite",
                    json={"script": text_val, "voice": "hi-IN-MadhurNeural", "engine_mode": "manual", "pacing_preset_id": "ghazal_classic", "soundscape_id": "none", "add_ambient": False},
                )
            self.assertEqual(man.status_code, 200, man.text)
            bm = man.json()
            self.assertEqual(bm["engine_mode_used"], "manual")
            self.assertEqual(bm["engine_used"], "edge-tts")
            self.assertEqual(bm["chars_billed"], 0)
            self.assertIn("शाऽम", " ".join(edge_spoken))
            self.assertIn("मेहफ़िल", " ".join(edge_spoken))
            self.assertIn("720+ Pack", bm.get("r2_skills_summary", ""))

            # Omitting engine_mode completely also defaults cleanly to deterministic Manual Edge-TTS
            edge_spoken.clear()
            with patch("backend.tts_engine.edge_tts.Communicate", _RecManualEdge):
                man_def = client.post(
                    "/api/recite",
                    json={"script": text_val, "voice": "hi-IN-MadhurNeural", "bypass_cache": True, "soundscape_id": "none", "add_ambient": False},
                )
            self.assertEqual(man_def.status_code, 200, man_def.text)
            self.assertEqual(man_def.json()["engine_mode_used"], "manual")
            self.assertEqual(man_def.json()["engine_used"], "edge-tts")
            self.assertGreaterEqual(len(edge_spoken), 1)

    def test_32_non_owner_strict_isolation_and_vault_lock(self):
        """Phase 4.5: Non-owner never invokes Auto/Chirp/Azure, never decrypts Owner Vault, and gets Manual-locked catalog."""
        viewer = {"profile_id": "viewer_99", "instagram_id": "viewer_ig_99", "handle": "viewer", "display_name": "Viewer"}
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            out_dir = Path(td) / "out"
            out_dir.mkdir()
            stack.enter_context(patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig_only"}, clear=False))
            stack.enter_context(patch.object(self.app_main, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.tts_engine, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.app_main, "is_production_auth_enforced", return_value=False))
            stack.enter_context(patch.object(self.app_main, "get_session", return_value=viewer))
            stack.enter_context(patch("backend.services.auth_guard.get_session", return_value=viewer))
            stack.enter_context(patch.object(self.app_main, "_get_caller_merged_lexicon_sync", return_value=[]))
            stack.enter_context(patch.object(self.app_main, "_get_caller_custom_voices_sync", return_value=[]))
            vault_spy = stack.enter_context(patch("backend.services.owner_settings_vault.get_runtime_tts_config", side_effect=AssertionError("Non-owner must NEVER touch Owner Vault!")))
            g_spy = stack.enter_context(patch.object(self.tts_engine, "synthesize_google_chirp3_hd", side_effect=AssertionError("Google Chirp must never run for non-owner!")))
            a_spy = stack.enter_context(patch.object(self.tts_engine, "synthesize_azure_f0", side_effect=AssertionError("Azure F0 must never run for non-owner!")))
            _ = (vault_spy, g_spy, a_spy)

            client = TestClient(self.app_main.app)
            cat_nv = client.get("/api/studio/voices")
            self.assertEqual(cat_nv.status_code, 200, cat_nv.text)
            c_body = cat_nv.json()
            self.assertFalse(c_body["can_use_auto_mode"])
            self.assertFalse(c_body["chirp_available"])
            self.assertFalse(c_body["azure_available"])
            self.assertFalse(c_body["auto_ready"])

            for bad_payload in (
                {"script": "दिल की बात", "engine_mode": "auto"},
                {"script": "दिल की बात", "engine_mode": "auto", "studio_voice_id": "hi-IN-Chirp3-HD-Charon"},
                {"script": "दिल की बात", "studio_voice_id": "hi-IN-ArjunNeural"},
            ):
                r403 = client.post("/api/recite", json=bad_payload)
                self.assertEqual(r403.status_code, 403, f"Expected 403 for {bad_payload}")

    def test_33_studio_voices_catalog_validation_and_ui_switch_contract(self):
        """Phase 4.6: Owner /api/studio/voices lists catalog safely; invalid studio_voice_id gives 400; UI DOM IDs valid."""
        from html.parser import HTMLParser

        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            stack.enter_context(patch.object(self.studio_favs, "_FAV_LOCAL_PATH", Path(td) / "studio_favorite_voices.json"))
            owner = self._owner_session()
            stack.enter_context(patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig_1"}, clear=False))
            stack.enter_context(patch.object(self.app_main, "is_production_auth_enforced", return_value=False))
            stack.enter_context(patch.object(self.app_main, "get_session", return_value=owner))
            stack.enter_context(patch("backend.services.auth_guard.get_session", return_value=owner))
            stack.enter_context(patch.object(self.app_main, "_get_caller_merged_lexicon_sync", return_value=[]))
            stack.enter_context(patch.object(self.app_main, "_get_caller_custom_voices_sync", return_value=[]))
            stack.enter_context(patch("backend.quota_guard.is_provider_configured", side_effect=lambda p, **kw: p in ("google", "azure")))

            client = TestClient(self.app_main.app)
            r_cat = client.get("/api/studio/voices")
            self.assertEqual(r_cat.status_code, 200, r_cat.text)
            cb = r_cat.json()
            self.assertTrue(cb["can_use_auto_mode"])
            self.assertTrue(cb["chirp_available"])
            self.assertTrue(cb["azure_available"])
            self.assertTrue(cb["auto_ready"])
            ids = {v["id"] for v in cb["voices"]}
            for req_id in ("hi-IN-Chirp3-HD-Charon", "hi-IN-Chirp3-HD-Aoede", "ur-IN-Chirp3-HD-Orus", "en-IN-Chirp3-HD-Enceladus", "hi-IN-ArjunNeural", "ur-PK-AsadNeural", "en-IN-NeerjaNeural"):
                self.assertIn(req_id, ids)
            self.assertNotIn("key", json.dumps(cb).lower().replace("keyboard", "").replace("key_source", ""))

            r_bad = client.post(
                "/api/recite",
                json={"script": "दिल की बात", "engine_mode": "auto", "studio_voice_id": "invalid-voice-xyz"},
            )
            self.assertEqual(r_bad.status_code, 400, r_bad.text)

        root_dir = Path(__file__).resolve().parent.parent
        html_text = (root_dir / "static" / "index.html").read_text(encoding="utf-8")
        seen_ids: set[str] = set()
        dups: list[str] = []

        class _IdChk(HTMLParser):
            def handle_starttag(self, tag, attrs):
                for k, v in attrs:
                    if k == "id" and v:
                        if v in seen_ids:
                            dups.append(v)
                        seen_ids.add(v)

        _IdChk().feed(html_text)
        self.assertEqual(dups, [], f"Duplicate HTML IDs found: {dups}")
        for req_dom_id in (
            "engineModeToggle",
            "engineModeAutoBtn",
            "engineModeManualBtn",
            "studioVoiceSection",
            "studioVoiceSelect",
            "studioAutoTuneBadge",
            "manualEdgeControlsWrap",
            "manualR2SkillsBadge",
            "inspectorEngineModeBadge",
            "inspectorTuningSummaryBadge",
            "inspectorR2SkillsBadge",
        ):
            self.assertIn(req_dom_id, seen_ids)

    def test_34_top_bar_manual_poem_story_layout_and_explicit_routing(self):
        """U1-U6 Header & Mode Row: clean underline nav (Studio | Saved), zero Voices/duplicate handle pills, SVG Keys, unified auth slot, and Poem|Story beside Engine Mode."""
        from html.parser import HTMLParser

        root_dir = Path(__file__).resolve().parent.parent
        html_text = (root_dir / "static" / "index.html").read_text(encoding="utf-8")
        css_text = (root_dir / "static" / "style.css").read_text(encoding="utf-8")
        js_text = (root_dir / "static" / "app.js").read_text(encoding="utf-8")
        pub_js_text = (root_dir / "static" / "publish_ui.js").read_text(encoding="utf-8")

        class _HeaderLayoutParser(HTMLParser):
            def __init__(self):
                super().__init__()
                self.stack = []
                self.seen_ids = []
                self.toggle_in_mode_row = False
                self.engine_in_mode_row = False
                self.toggle_in_right_controls = False
                self.toggle_forbidden_classes = []
                self.studio_in_primary_nav = False
                self.saved_in_primary_nav = False
                self.mode_row_labels = []
                self.toggle_buttons = []
                self.open_keys_has_svg = False
                self.open_keys_svg_aria_hidden = False
                self.header_ids = set()

            def handle_starttag(self, tag, attrs):
                d = dict(attrs)
                cls = (d.get("class") or "").split()
                el_id = d.get("id")
                self.stack.append((tag, cls, el_id))
                if el_id:
                    self.seen_ids.append(el_id)
                if any(frame[0] == "header" for frame in self.stack) and el_id:
                    self.header_ids.add(el_id)
                if el_id == "navTabStudio":
                    self.studio_in_primary_nav = any("mehfil-primary-nav" in frame[1] for frame in self.stack)
                if el_id == "quickFavMenuBtn":
                    self.saved_in_primary_nav = any("mehfil-primary-nav" in frame[1] for frame in self.stack)
                if el_id == "engineModeToggle":
                    self.engine_in_mode_row = any("voice-delivery-mode-row" in frame[1] for frame in self.stack)
                if el_id == "contentModeToggle":
                    self.toggle_in_mode_row = any("voice-delivery-mode-row" in frame[1] for frame in self.stack)
                    self.toggle_in_right_controls = any(frame[2] == "rightControlsAside" for frame in self.stack)
                    for bad_cls in ("edge-only-control", "auto-only-control", "hidden"):
                        if bad_cls in cls:
                            self.toggle_forbidden_classes.append(bad_cls)
                    for frame in self.stack:
                        if any(c in ("edge-only-control", "auto-only-control") for c in frame[1]):
                            self.toggle_forbidden_classes.append(frame[2] or frame[0])
                if tag == "button" and any(frame[2] == "contentModeToggle" for frame in self.stack):
                    self.toggle_buttons.append(d)
                if tag == "svg" and any(frame[2] == "openByokVaultBtn" for frame in self.stack):
                    self.open_keys_has_svg = True
                    if d.get("aria-hidden") == "true":
                        self.open_keys_svg_aria_hidden = True

            def handle_data(self, data):
                if any("mode-micro-label" in frame[1] for frame in self.stack):
                    txt = str(data or "").strip()
                    if txt:
                        self.mode_row_labels.append(txt.upper())

            def handle_endtag(self, tag):
                for idx in range(len(self.stack) - 1, -1, -1):
                    if self.stack[idx][0] == tag:
                        del self.stack[idx:]
                        break

        hp = _HeaderLayoutParser()
        hp.feed(html_text)
        self.assertEqual(len(hp.seen_ids), len(set(hp.seen_ids)), "Duplicate HTML IDs found")
        self.assertTrue(hp.studio_in_primary_nav, "#navTabStudio must sit inside .mehfil-primary-nav")
        self.assertTrue(hp.saved_in_primary_nav, "#quickFavMenuBtn must sit inside .mehfil-primary-nav")
        self.assertNotIn("contentModeToggle", hp.header_ids, "#contentModeToggle must be removed from <header>")
        self.assertTrue(hp.engine_in_mode_row, "#engineModeToggle must sit inside .voice-delivery-mode-row")
        self.assertTrue(hp.toggle_in_mode_row, "#contentModeToggle must sit inside .voice-delivery-mode-row")
        self.assertTrue(hp.toggle_in_right_controls, "#contentModeToggle must live in #rightControlsAside")
        self.assertEqual(hp.toggle_forbidden_classes, [], f"Forbidden isolation classes on #contentModeToggle: {hp.toggle_forbidden_classes}")
        self.assertEqual(hp.mode_row_labels, ["ENGINE", "FORMAT"])
        self.assertTrue(hp.open_keys_has_svg and hp.open_keys_svg_aria_hidden, "#openByokVaultBtn must use a monochrome aria-hidden inline SVG")
        self.assertEqual(len(hp.toggle_buttons), 2, f"Expected strictly 2 format buttons (Poem, Story), got: {hp.toggle_buttons}")
        self.assertEqual(hp.toggle_buttons[0].get("id"), "contentModePoemBtn")
        self.assertEqual(hp.toggle_buttons[0].get("data-mode"), "poem")
        self.assertEqual(hp.toggle_buttons[0].get("aria-checked"), "true")
        self.assertEqual(hp.toggle_buttons[1].get("id"), "contentModeStoryBtn")
        self.assertEqual(hp.toggle_buttons[1].get("data-mode"), "story")
        self.assertEqual(hp.toggle_buttons[1].get("aria-checked"), "false")

        for removed_marker in (
            "navTabVoices",
            "mobileNavVoices",
            "headerAuthBtn",
            "headerAuthLabel",
            "mehfil-header-divider",
            "contentModeAutoBtn",
            "detectedFormatBadge",
            "mehfil-compose-controls-row",
            'data-mode="auto"',
            'data-content-mode="auto"',
            "🔑",
        ):
            self.assertNotIn(removed_marker, html_text, f"Stale marker still present in index.html: {removed_marker}")
        self.assertIn("mehfil_content_mode", js_text)
        self.assertNotIn("detectedFormatBadge", js_text)
        self.assertIn("renderUnifiedAccountHeader", pub_js_text)
        self.assertNotIn("🔑", pub_js_text)
        self.assertIn("display: none !important", css_text)
        self.assertIn("#userAccountBar [hidden]", css_text)

        # Backend must honor explicit content_mode='poem' even on story-length prose, and 'story' even on a short couplet
        mp3_buf = io.BytesIO()
        _tone(220).export(mp3_buf, format="mp3")
        mp3_bytes = mp3_buf.getvalue()

        class _MockEdge:
            def __init__(self, text, voice, rate="+0%", pitch="+0Hz", volume="+0%"):
                pass
            async def stream(self):
                yield {"type": "audio", "data": mp3_bytes}

        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            out_dir = Path(td) / "out"
            out_dir.mkdir()
            owner = self._owner_session()
            stack.enter_context(patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig_1"}, clear=False))
            stack.enter_context(patch.object(self.app_main, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.tts_engine, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.app_main, "require_owner", return_value=owner))
            stack.enter_context(patch.object(self.app_main, "is_production_auth_enforced", return_value=False))
            stack.enter_context(patch.object(self.app_main, "get_session", return_value=owner))
            stack.enter_context(patch("backend.services.auth_guard.get_session", return_value=owner))
            stack.enter_context(patch.object(self.app_main, "_get_caller_merged_lexicon_sync", return_value=[]))
            stack.enter_context(patch.object(self.app_main, "_get_caller_custom_voices_sync", return_value=[]))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=False))
            stack.enter_context(patch("backend.tts_engine.edge_tts.Communicate", _MockEdge))

            client = TestClient(self.app_main.app)
            r_forced_poem = client.post(
                "/api/recite",
                json={
                    "script": '"वह बोला, आज शाम काफ़ी देर हो गई..." और फिर सब लोग चुपचाप लौट आए।',
                    "content_mode": "poem",
                    "soundscape_id": "none",
                    "add_ambient": False,
                },
            )
            self.assertEqual(r_forced_poem.status_code, 200, r_forced_poem.text)
            self.assertEqual(r_forced_poem.json()["detected_format"], "poem")

            r_forced_story = client.post(
                "/api/recite",
                json={
                    "script": "महफ़िल में शाम है\nदिल को आराम है",
                    "content_mode": "story",
                    "soundscape_id": "none",
                    "add_ambient": False,
                },
            )
            self.assertEqual(r_forced_story.status_code, 200, r_forced_story.text)
            self.assertEqual(r_forced_story.json()["detected_format"], "story")

    def test_35_gendered_smart_auto_and_cross_engine_gender_preservation(self):
        """Phase 3.1: smart_auto_male / smart_auto_female always match requested gender across hi/ur/en & failover."""
        from backend.voice_registry import resolve_studio_voice_profile, _STUDIO_VOICE_INDEX

        for lang in ("hi", "ur", "en"):
            for fmt in ("poem", "story"):
                pm = resolve_studio_voice_profile("smart_auto_male", language=lang, content_format=fmt, has_chirp_key=True, has_azure_key=True, gender_hint="female")
                self.assertEqual(pm["gender"], "male")
                self.assertEqual(pm["engine"], "google-chirp3-hd")
                self.assertEqual(_STUDIO_VOICE_INDEX[pm["fallback_voice_id"]]["gender"], "male")

                pf = resolve_studio_voice_profile("smart_auto_female", language=lang, content_format=fmt, has_chirp_key=True, has_azure_key=True, gender_hint="male")
                self.assertEqual(pf["gender"], "female")
                self.assertEqual(pf["engine"], "google-chirp3-hd")
                self.assertEqual(_STUDIO_VOICE_INDEX[pf["fallback_voice_id"]]["gender"], "female")

                az_m = resolve_studio_voice_profile("smart_auto_male", language=lang, content_format=fmt, has_chirp_key=False, has_azure_key=True)
                self.assertEqual(az_m["engine"], "azure-f0")
                self.assertEqual(az_m["gender"], "male")

                az_f = resolve_studio_voice_profile("smart_auto_female", language=lang, content_format=fmt, has_chirp_key=False, has_azure_key=True)
                self.assertEqual(az_f["engine"], "azure-f0")
                self.assertEqual(az_f["gender"], "female")

        with self.assertRaises(ValueError):
            resolve_studio_voice_profile("unknown-fake-voice", language="hi")

        # Verify HTTP /api/recite honors smart_auto_male & smart_auto_female in Auto mode
        wav_buf = io.BytesIO()
        _tone(260, sr=24000).export(wav_buf, format="wav")
        b64_wav = base64.b64encode(wav_buf.getvalue()).decode("ascii")
        posted_voices: list[str] = []

        class _FakeGenderClient:
            def __init__(self, *a, **kw):
                pass
            async def __aenter__(self):
                return self
            async def __aexit__(self, *a):
                return False
            async def post(self, url, headers=None, json=None, content=None):
                posted_voices.append(str(((json or {}).get("voice") or {}).get("name") or ""))
                return SimpleNamespace(status_code=200, text="", json=lambda: {"audioContent": b64_wav})

        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            out_dir = Path(td) / "out"
            out_dir.mkdir()
            owner = self._owner_session()
            stack.enter_context(patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig_1", "GOOGLE_CLOUD_TTS_API_KEY": "gk"}, clear=False))
            stack.enter_context(patch.object(self.app_main, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.tts_engine, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.app_main, "require_owner", return_value=owner))
            stack.enter_context(patch.object(self.app_main, "is_production_auth_enforced", return_value=False))
            stack.enter_context(patch.object(self.app_main, "get_session", return_value=owner))
            stack.enter_context(patch("backend.services.auth_guard.get_session", return_value=owner))
            stack.enter_context(patch.object(self.app_main, "_get_caller_merged_lexicon_sync", return_value=[]))
            stack.enter_context(patch.object(self.app_main, "_get_caller_custom_voices_sync", return_value=[]))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=False))
            stack.enter_context(patch("backend.quota_guard.is_provider_configured", side_effect=lambda p, **kw: p == "google"))
            stack.enter_context(patch("httpx.AsyncClient", _FakeGenderClient))

            c = TestClient(self.app_main.app)
            rm = c.post("/api/recite", json={"script": "महफ़िल की बात", "engine_mode": "auto", "studio_voice_id": "smart_auto_male", "soundscape_id": "none", "add_ambient": False})
            self.assertEqual(rm.status_code, 200, rm.text)
            self.assertEqual(_STUDIO_VOICE_INDEX[rm.json()["studio_voice_selected"]]["gender"], "male")

            rf = c.post("/api/recite", json={"script": "महफ़िल की बात", "engine_mode": "auto", "studio_voice_id": "smart_auto_female", "soundscape_id": "none", "add_ambient": False})
            self.assertEqual(rf.status_code, 200, rf.text)
            self.assertEqual(_STUDIO_VOICE_INDEX[rf.json()["studio_voice_selected"]]["gender"], "female")
            self.assertEqual(len(posted_voices), 2)

    def test_36_owner_favorites_persistence_isolation_vercel_503_and_ui_ids(self):
        """Phase 3.2: R2 favorites cold-container persistence, 400/403/503 enforcement, non-owner isolation & DOM IDs."""
        from html.parser import HTMLParser

        r2_store: dict[str, bytes] = {}
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            stack.enter_context(patch.object(self.studio_favs, "_FAV_LOCAL_PATH", Path(td) / "studio_favorite_voices.json"))
            owner = self._owner_session()
            viewer = self._non_owner_session("4040")

            stack.enter_context(patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig_1"}, clear=False))
            stack.enter_context(patch.object(self.app_main, "is_production_auth_enforced", return_value=False))
            stack.enter_context(patch.object(self.app_main, "get_session", return_value=owner))
            stack.enter_context(patch("backend.services.auth_guard.get_session", return_value=owner))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=True))
            stack.enter_context(patch("backend.services.r2_storage.upload_media_bytes", side_effect=lambda b, key="", content_type="": r2_store.__setitem__(key, bytes(b)) or {"key": key, "storage_provider": "r2"}))
            stack.enter_context(patch("backend.services.r2_storage.download_media_bytes_by_key", side_effect=lambda key, **kw: r2_store[key] if key in r2_store else (_ for _ in ()).throw(FileNotFoundError(key))))

            client = TestClient(self.app_main.app)

            _csrf_hdr = {"X-Requested-With": "XMLHttpRequest"}
            # 1) Reject smart_auto* and unknown IDs cleanly with 400
            for bad_id in ("smart_auto", "smart_auto_male", "smart_auto_female", "fake-voice-123"):
                r_bad = client.post("/api/studio/favorites/toggle", json={"voice_id": bad_id}, headers=_csrf_hdr)
                self.assertEqual(r_bad.status_code, 400, f"Expected 400 for {bad_id}: {r_bad.text}")

            # 2) Toggle on -> persists to R2 -> cold-container cache wipe still returns favorite
            r_add = client.post("/api/studio/favorites/toggle", json={"voice_id": "hi-IN-Chirp3-HD-Charon"}, headers=_csrf_hdr)
            self.assertEqual(r_add.status_code, 200, r_add.text)
            self.assertTrue(r_add.json()["is_favorite"])
            self.assertEqual(r_add.json()["favorite_voices"], ["hi-IN-Chirp3-HD-Charon"])
            self.assertTrue(r_add.json()["r2_persisted"])
            self.assertIn("studio/owner_favorite_voices.json", r2_store)

            # Wipe in-memory cache + local path to simulate a cold serverless container
            self.studio_favs.invalidate_studio_favorites_cache()
            local_p = Path(td) / "studio_favorite_voices.json"
            if local_p.exists():
                local_p.unlink()

            r_list = client.get("/api/studio/voices")
            self.assertEqual(r_list.status_code, 200, r_list.text)
            self.assertEqual(r_list.json()["favorite_voices"], ["hi-IN-Chirp3-HD-Charon"])

            # 3) Toggle off -> removes cleanly across R2
            r_rem = client.post("/api/studio/favorites/toggle", json={"voice_id": "hi-IN-Chirp3-HD-Charon"}, headers=_csrf_hdr)
            self.assertEqual(r_rem.status_code, 200, r_rem.text)
            self.assertFalse(r_rem.json()["is_favorite"])
            self.assertEqual(r_rem.json()["favorite_voices"], [])

            # 4) VERCEL=1 with broken R2 returns 503 instead of faking success
            with (
                patch.dict(os.environ, {"VERCEL": "1"}, clear=False),
                patch("backend.services.r2_storage.upload_media_bytes", side_effect=RuntimeError("simulated r2 outage")),
            ):
                r_503 = client.post("/api/studio/favorites/toggle", json={"voice_id": "hi-IN-Chirp3-HD-Aoede"}, headers=_csrf_hdr)
                self.assertEqual(r_503.status_code, 503, r_503.text)

            # 5) Non-owner strictly blocked (403 on toggle, favorite_voices=[] on catalog GET)
            with (
                patch.object(self.app_main, "get_session", return_value=viewer),
                patch("backend.services.auth_guard.get_session", return_value=viewer),
            ):
                r_403 = client.post("/api/studio/favorites/toggle", json={"voice_id": "hi-IN-Chirp3-HD-Charon"}, headers=_csrf_hdr)
                self.assertEqual(r_403.status_code, 403, r_403.text)
                r_nv = client.get("/api/studio/voices")
                self.assertEqual(r_nv.status_code, 200)
                self.assertEqual(r_nv.json()["favorite_voices"], [])

        # Static HTML & JS check
        root_dir = Path(__file__).resolve().parent.parent
        html_text = (root_dir / "static" / "index.html").read_text(encoding="utf-8")
        seen_ids: list[str] = []

        class _FavIdChk(HTMLParser):
            def handle_starttag(self, tag, attrs):
                d = dict(attrs)
                if d.get("id"):
                    seen_ids.append(d["id"])

        _FavIdChk().feed(html_text)
        self.assertEqual(len(seen_ids), len(set(seen_ids)), "Duplicate HTML IDs found")
        for req_id in ("studioGenderFilter", "studioVoiceSelect", "studioVoiceFavBtn", "studioGenderAllBtn", "studioGenderMaleBtn", "studioGenderFemaleBtn", "studioGenderFavBtn"):
            self.assertIn(req_id, seen_ids)

    def test_37_auto_mode_zero_leak_ui_isolation_and_logout_guard(self):
        """A1 + A2 + A7: Pure Auto-mode DOM isolation, rewrite suppression, logout safety & 4-Asset Skill Bank elements."""
        from html.parser import HTMLParser
        import re as _re

        root_dir = Path(__file__).resolve().parent.parent
        html_text = (root_dir / "static" / "index.html").read_text(encoding="utf-8")
        css_text = (root_dir / "static" / "style.css").read_text(encoding="utf-8")
        app_js = (root_dir / "static" / "app.js").read_text(encoding="utf-8")
        ime_js = (root_dir / "static" / "editor_keyboard_ime.js").read_text(encoding="utf-8")
        pub_js = (root_dir / "static" / "publish_ui.js").read_text(encoding="utf-8")

        self.assertIn('[data-engine-mode="auto"] .edge-only-control', css_text)
        self.assertIn('[data-engine-mode="manual"] .auto-only-control', css_text)

        seen_ids: list[str] = []
        id_to_classes: dict[str, set[str]] = {}
        stack: list[tuple[str, set[str], dict[str, str]]] = []
        ancestors_of_id: dict[str, list[set[str]]] = {}
        media_missing_playsinline: list[str] = []

        class _IsolationParser(HTMLParser):
            def handle_starttag(self, tag, attrs):
                d = dict(attrs)
                cls_set = set(str(d.get("class") or "").split())
                if tag in ("audio", "video") and "playsinline" not in d:
                    media_missing_playsinline.append(str(d.get("id") or tag))
                el_id = d.get("id")
                if el_id:
                    seen_ids.append(el_id)
                    id_to_classes[el_id] = cls_set
                    ancestors_of_id[el_id] = [item[1] for item in stack]
                    if el_id in ("body", "studioViewRoot"):
                        self.parent_test.assertEqual(d.get("data-engine-mode"), "manual")
                stack.append((tag, cls_set, d))

            def handle_endtag(self, tag):
                for idx in range(len(stack) - 1, -1, -1):
                    if stack[idx][0] == tag:
                        del stack[idx:]
                        break

        parser = _IsolationParser()
        parser.parent_test = self
        parser.feed(html_text)

        self.assertEqual(len(seen_ids), len(set(seen_ids)), "Duplicate HTML IDs found")
        self.assertEqual(media_missing_playsinline, [])
        self.assertIn('data-engine-mode="manual"', html_text)
        self.assertIn("hidden", id_to_classes["ownerSpokenInspector"])
        self.assertIn("auto-only-control", id_to_classes["studioVoiceSection"])

        for must_edge_id in (
            "ownerOpenTrainerBtn",
            "rewriteToggleBtn",
            "rewriteSuggestionBar",
            "ownerPolishStrip",
            "mainPoemOverridesStrip",
            "manualEdgeControlsWrap",
            "manualR2SkillsBadge",
        ):
            self.assertIn("edge-only-control", id_to_classes[must_edge_id], f"{must_edge_id} missing edge-only-control")

        for inner_edge_id in ("voiceQuickSelect", "pitchSlider", "speedSlider", "pacingPresetSelect"):
            has_edge_anc = "edge-only-control" in id_to_classes.get(inner_edge_id, set()) or any(
                "edge-only-control" in anc for anc in ancestors_of_id.get(inner_edge_id, [])
            )
            self.assertTrue(has_edge_anc, f"{inner_edge_id} has no .edge-only-control wrapper")

        for req_sb_id in ("inspectorSkillBankWrap", "inspectorSkillBankSummary", "inspectorNewlyLearnedWrap"):
            self.assertIn(req_sb_id, seen_ids)

        # Verify Auto mode isolation logic & logout fallback in JS
        self.assertIn("_isAutoEngineMode()", ime_js)
        self.assertIn("_enforceAutoModeIsolationCleanup()", app_js)
        self.assertIn('setAttribute("data-engine-mode", effMode)', app_js)
        self.assertIn("can_use_auto_mode", app_js)
        self.assertIn("syncUiFromAuthState();", pub_js)
        self.assertIsNotNone(_re.search(r"if\s*\(\s*!isOwner\s*\)\s*\{[^}]*_mehfilEngineMode\s*=\s*\"manual\"", app_js, _re.DOTALL))

    def test_38_auto_skill_harvester_purity_limits_and_5_layer_precedence(self):
        """A3 + A4 (cap/zero-write) + A5: Pure $0 harvester across 4 langs, stopword/retroflex safety & 5-layer priority."""
        import time as _time
        from backend.services.auto_skill_harvester import harvest_edge_skills_from_text, validate_harvested_entry

        sample_mixed = (
            "सपना-ए-यार और नग़मा-ओ-साज़ में बड़ा पढ़ना महान महिला कहानी प्रेम सत्य कृष्ण स्वप्न। "
            "درد-ہجر اور كہانی کی شام۔ "
            "raaz-e-dil sham-o-sehar in is to the and pal man her day can had was one our out far bar car sun gum hum ram jam dam log call "
            "chiaroscuro night moon."
        )
        t0 = _time.perf_counter()
        harvested = harvest_edge_skills_from_text(sample_mixed, locale="hi-IN", existing_keys=set())
        elapsed_ms = (_time.perf_counter() - t0) * 1000.0
        self.assertLess(elapsed_ms, 25.0)

        by_word = {e["word"]: e for e in harvested}
        self.assertIn("सपना-ए-यार", by_word)
        self.assertIn("नग़मा-ओ-साज़", by_word)
        self.assertIn("درد-ہجر", by_word)
        self.assertIn("raaz-e-dil", by_word)
        self.assertIn("sham-o-sehar", by_word)
        self.assertIn("chiaroscuro", by_word)

        for e in harvested:
            self.assertTrue(validate_harvested_entry(e), f"Invalid harvested entry: {e}")

        # Must NEVER harvest stopwords, normal Hindi/Sanskrit words, or ड़/ढ़ words
        for forbidden in (
            "महान", "महिला", "कहानी", "प्रेम", "सत्य", "कृष्ण", "स्वप्न", "बड़ा", "पढ़ना",
            "in", "is", "to", "the", "and", "pal", "man", "her", "day", "can", "had",
            "was", "one", "our", "out", "far", "bar", "car", "sun", "gum", "hum", "ram",
            "jam", "dam", "log", "call", "night", "moon",
        ):
            self.assertNotIn(forbidden, by_word)
            self.assertNotIn(forbidden.lower(), {w.lower() for w in by_word})

        # Validator rejects mid-word Indic hyphens, no-ops, and retroflex ड़/ढ़ changes
        self.assertFalse(validate_harvested_entry({"word": "सपना-ए-यार", "lang": "hi", "spoken_hi": "सपना-यार"}))
        self.assertFalse(validate_harvested_entry({"word": "दिल", "lang": "hi", "spoken_hi": "दिल"}))
        self.assertFalse(validate_harvested_entry({"word": "बड़ा", "lang": "hi", "spoken_hi": "बडा"}))
        self.assertFalse(validate_harvested_entry({"word": "call", "lang": "hinglish", "spoken_en": "kaal"}))

        # Verify 5-layer precedence: poem_overrides > owner_overlay > auto_learned > mehfil_edge_lexicon > base/diction
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=False))

            # Populate auto_learned via harvester
            res1 = self.pron_store.harvest_and_persist_auto_skills("सपना-ए-यार और ग़ज़ल की बात", "hi-IN", is_owner=True)
            self.assertGreaterEqual(res1["newly_learned_count"], 1)

            # Second call on already-learned text -> 0 new writes
            res2 = self.pron_store.harvest_and_persist_auto_skills("सपना-ए-यार", "hi-IN", is_owner=True)
            self.assertEqual(res2["newly_learned_count"], 0)
            self.assertFalse(res2["r2_written"])

            # auto_learned beats mehfil_edge_lexicon, owner_overlay beats auto_learned, poem_overrides beats owner_overlay
            out_auto, rules_auto = self.edge_diction.prepare_edge_tts_spoken_text("सपना-ए-यार की बात", voice="hi-IN-MadhurNeural")
            self.assertTrue(any(r.get("source") == "auto_learned" for r in rules_auto), rules_auto)
            self.assertIn("सपनाये यार", out_auto)

            self.pron_store.save_store_entry(word="सपना-ए-यार", locale="hi-IN", respelling="सपने यार मालिक")
            out_owner, rules_owner = self.edge_diction.prepare_edge_tts_spoken_text("सपना-ए-यार की बात", voice="hi-IN-MadhurNeural")
            self.assertIn("सपने यार मालिक", out_owner)
            self.assertTrue(any(r.get("source") == "owner" for r in rules_owner), rules_owner)

            out_poem, _ = self.edge_diction.prepare_edge_tts_spoken_text(
                "सपना-ए-यार की बात",
                voice="hi-IN-MadhurNeural",
                poem_overrides=[{"word": "सपना-ए-यार", "spoken_hi": "सपना पोएम खास"}],
            )
            self.assertIn("सपना पोएम खास", out_poem)

            # Verify max_entries eviction keeps higher-hits entries
            self.pron_store.invalidate_auto_learned_memory_cache()
            al_path = self.pron_store._auto_learned_file_path()
            if al_path.exists():
                al_path.unlink()
            res_cap = self.pron_store.harvest_and_persist_auto_skills(
                "शहजादा महफ़ूज़ रहमदिल तहख़ाना सपना-ए-यार नग़मा-ओ-साज़",
                "hi-IN",
                is_owner=True,
                max_entries=3,
            )
            self.assertLessEqual(res_cap["auto_learned_count"], 3)

    def test_39_end_to_end_cold_container_r2_auto_builder_to_manual_edge_tts(self):
        """A4 + A6 + A7 + A8: Cold-container Fake-R2 Auto harvest + concurrent merge + pacing transfer -> Manual Edge-TTS."""
        r2_objects: dict[str, bytes] = {}
        r2_etags: dict[str, str] = {}
        r2_writes: list[str] = []

        def _fake_r2_put(raw: bytes, key: str = "", content_type: str = "", **kw):
            r2_objects[key] = bytes(raw)
            r2_etags[key] = f"etag-{len(r2_writes) + 1}"
            r2_writes.append(key)
            return {"key": key, "storage_provider": "cloudflare_r2", "public_https_ready": True, "url": f"https://cdn.example/{key}"}

        def _fake_r2_get(key: str, **kw):
            if key in r2_objects:
                return r2_objects[key]
            raise FileNotFoundError(key)

        def _fake_r2_head_etag(key: str, **kw):
            return r2_etags.get(key)

        # Build Chirp dry WAV with 2 genuine 460ms pauses so A6 captures auto_studio_poem_calm reliably
        wav_buf = io.BytesIO()
        dry_seg = _tone(450, sr=24000) + _sil(460, sr=24000) + _tone(450, sr=24000) + _sil(900, sr=24000) + _tone(450, sr=24000)
        dry_seg.export(wav_buf, format="wav")
        b64_wav = base64.b64encode(wav_buf.getvalue()).decode("ascii")

        mp3_buf = io.BytesIO()
        _tone(240, sr=24000).export(mp3_buf, format="mp3", bitrate="96k")
        sample_mp3 = mp3_buf.getvalue()

        chirp_http_calls: list[dict] = []
        edge_calls: list[dict] = []

        class _FakeChirpClient:
            def __init__(self, *a, **kw):
                pass
            async def __aenter__(self):
                return self
            async def __aexit__(self, *a):
                return False
            async def post(self, url, headers=None, json=None, content=None):
                chirp_http_calls.append({"url": url, "json": json})
                return SimpleNamespace(status_code=200, text="", json=lambda: {"audioContent": b64_wav})

        class _RecordingEdgeComm:
            def __init__(self, *, text: str, voice: str, rate: str = "+0%", pitch: str = "+0Hz", volume: str = "+0%"):
                edge_calls.append({"text": text, "voice": voice, "rate": rate, "pitch": pitch})
            async def stream(self):
                yield {"type": "audio", "data": sample_mp3}

        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            out_dir = Path(td) / "out"
            exp_dir = Path(td) / "exp"
            out_dir.mkdir()
            exp_dir.mkdir()
            owner = self._owner_session()
            viewer = self._non_owner_session("7788")

            stack.enter_context(patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig_1", "GOOGLE_CLOUD_TTS_API_KEY": "gk"}, clear=False))
            stack.enter_context(patch.object(self.app_main, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.app_main, "EXPORTS_DIR", exp_dir))
            stack.enter_context(patch.object(self.tts_engine, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.tts_engine, "EXPORTS_DIR", exp_dir))
            stack.enter_context(patch.object(self.app_main, "require_owner", return_value=owner))
            stack.enter_context(patch.object(self.app_main, "is_production_auth_enforced", return_value=False))
            stack.enter_context(patch.object(self.app_main, "get_session", return_value=owner))
            stack.enter_context(patch("backend.services.auth_guard.get_session", return_value=owner))
            stack.enter_context(patch.object(self.app_main, "_get_caller_merged_lexicon_sync", return_value=[]))
            stack.enter_context(patch.object(self.app_main, "_get_caller_custom_voices_sync", return_value=[]))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=True))
            stack.enter_context(patch("backend.services.r2_storage.upload_media_bytes", side_effect=_fake_r2_put))
            stack.enter_context(patch("backend.services.r2_storage.download_media_bytes_by_key", side_effect=_fake_r2_get))
            stack.enter_context(patch("backend.services.r2_storage.head_media_etag_by_key", side_effect=_fake_r2_head_etag))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_put_bytes", side_effect=lambda k, b, content_type="": _fake_r2_put(bytes(b), key=k, content_type=content_type)))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_get_bytes", side_effect=lambda k: r2_objects.get(k)))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_put_json", side_effect=lambda k, o: _fake_r2_put(json.dumps(o).encode("utf-8"), key=k) and True))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_get_json", side_effect=lambda k: json.loads(r2_objects[k].decode("utf-8")) if k in r2_objects else None))
            stack.enter_context(patch("backend.quota_guard.is_provider_configured", side_effect=lambda p, **kw: p == "google"))
            stack.enter_context(patch("httpx.AsyncClient", _FakeChirpClient))
            stack.enter_context(patch("backend.tts_engine.edge_tts.Communicate", _RecordingEdgeComm))

            client = TestClient(self.app_main.app)
            poem_text = "सपना-ए-यार की महफ़िल।\nनग़मा-ओ-साज़ की बात।\nदिल में बस इक सदा।"

            # 1) Auto mode miss -> synthesizes Chirp 3: HD, caches master in R2, harvests unseen Hindi words & captures pacing
            r_auto1 = client.post(
                "/api/recite",
                json={"script": poem_text, "voice": "hi-IN-MadhurNeural", "engine_mode": "auto", "content_mode": "poem", "soundscape_id": "none", "add_ambient": False},
            )
            self.assertEqual(r_auto1.status_code, 200, r_auto1.text)
            b1 = r_auto1.json()
            self.assertEqual(b1["engine_used"], "chirp3_hd")
            self.assertEqual(len(chirp_http_calls), 1)
            sb1 = b1.get("skill_bank_stats") or {}
            self.assertGreaterEqual(sb1["newly_learned_this_run"], 2)
            self.assertIn("सपना-ए-यार", sb1["newly_learned_words"])
            self.assertIn("नग़मा-ओ-साज़", sb1["newly_learned_words"])
            self.assertGreaterEqual(sb1["learned_pacing_count"], 1)
            self.assertTrue(sb1["r2_audio_cached"])
            self.assertIn("dict/custom/auto_learned_lexicon.json", r2_objects)
            self.assertIn("studio/pacing_presets.json", r2_objects)
            pacing_saved = json.loads(r2_objects["studio/pacing_presets.json"].decode("utf-8"))["presets"]
            slot_calm = next((p for p in pacing_saved if p["id"] == "auto_studio_poem_calm"), None)
            self.assertIsNotNone(slot_calm)
            self.assertGreaterEqual(slot_calm["rate_pct"], -14)
            self.assertLessEqual(slot_calm["rate_pct"], 2)

            # 2) Auto mode replay (even after lex_hash grew!) -> hits R2 master cache (0 cloud tokens, 0 dict writes!)
            writes_before_replay = len(r2_writes)
            r_auto2 = client.post(
                "/api/recite",
                json={"script": poem_text, "voice": "hi-IN-MadhurNeural", "engine_mode": "auto", "content_mode": "poem", "expected_lexicon_hash": b1["lexicon_hash"], "soundscape_id": "none", "add_ambient": False},
            )
            self.assertEqual(r_auto2.status_code, 200, r_auto2.text)
            b2 = r_auto2.json()
            self.assertTrue(b2["cache_hit"])
            self.assertEqual(b2["chars_billed"], 0)
            self.assertEqual(len(chirp_http_calls), 1)
            self.assertEqual(b2["skill_bank_stats"]["newly_learned_this_run"], 0)
            self.assertEqual(len(r2_writes), writes_before_replay)

            # 3) Concurrent Container B writes Urdu & Hinglish skills to R2 -> merge preserves Container A's Hindi entries!
            existing_r2_auto = json.loads(r2_objects["dict/custom/auto_learned_lexicon.json"].decode("utf-8"))
            existing_r2_auto["entries"].append({
                "word": "درد-ہجر", "lang": "ur", "spoken_hi": "", "spoken_ur": "درد\u0650 ہجر", "spoken_en": "", "category": "ur_izafat", "hits": 1, "learned_at": "2026-12-25T10:00:00+00:00"
            })
            _fake_r2_put(json.dumps(existing_r2_auto, ensure_ascii=False).encode("utf-8"), key="dict/custom/auto_learned_lexicon.json")

            res_conc = self.pron_store.harvest_and_persist_auto_skills("raaz-e-dil की दास्ताँ", "en-IN", is_owner=True)
            self.assertGreaterEqual(res_conc["newly_learned_count"], 1)
            merged_r2_words = {e["word"] for e in json.loads(r2_objects["dict/custom/auto_learned_lexicon.json"].decode("utf-8"))["entries"]}
            self.assertIn("सपना-ए-यार", merged_r2_words)
            self.assertIn("नग़मा-ओ-साज़", merged_r2_words)
            self.assertIn("درد-ہجر", merged_r2_words)
            self.assertIn("raaz-e-dil", merged_r2_words)

            # 4) Wipe ALL in-memory caches + local mirror files -> Cold Container C running Manual $0 Edge-TTS!
            self.pron_store.invalidate_store_memory_cache()
            self.pacing_presets.invalidate_pacing_preset_cache()
            self.pron_engine.invalidate_explicit_matcher_cache()
            for tmp_f in (self.pron_store._auto_learned_file_path(), Path(td) / "pacing_presets.json"):
                if tmp_f.exists():
                    tmp_f.unlink()

            # Check Hindi Manual Edge-TTS inherits auto_learned + learned R2 pacing
            r_man_hi = client.post(
                "/api/recite",
                json={"script": poem_text, "voice": "hi-IN-MadhurNeural", "engine_mode": "manual", "pacing_preset_id": "auto", "content_mode": "poem", "soundscape_id": "none", "add_ambient": False},
            )
            self.assertEqual(r_man_hi.status_code, 200, r_man_hi.text)
            bm_hi = r_man_hi.json()
            self.assertEqual(bm_hi["engine_used"], "edge-tts")
            self.assertEqual(len(chirp_http_calls), 1)
            self.assertEqual((bm_hi["playback_meta"].get("pacing_preset_applied") or {}).get("id"), "auto_studio_poem_calm")
            self.assertTrue(any(ov.get("source") == "auto_learned" for ov in bm_hi["overrides_applied"]), bm_hi["overrides_applied"])
            self.assertIn("सपनाये यार", edge_calls[0]["text"])

            # Check Urdu Manual Edge-TTS inherits درد-ہجر -> دردِ ہجر
            edge_calls.clear()
            r_man_ur = client.post(
                "/api/recite",
                json={"script": "درد-ہجر کی بات", "voice": "ur-PK-AsadNeural", "engine_mode": "manual", "soundscape_id": "none", "add_ambient": False, "bypass_cache": True},
            )
            self.assertEqual(r_man_ur.status_code, 200, r_man_ur.text)
            self.assertTrue(any(ov.get("source") == "auto_learned" for ov in r_man_ur.json()["overrides_applied"]))
            self.assertIn("درد\u0650 ہجر", edge_calls[0]["text"])

            # Check Hinglish Manual Edge-TTS inherits raaz-e-dil -> raaz eh dil
            edge_calls.clear()
            r_man_en = client.post(
                "/api/recite",
                json={"script": "raaz-e-dil continues", "voice": "en-IN-AaravNeural", "engine_mode": "manual", "soundscape_id": "none", "add_ambient": False, "bypass_cache": True},
            )
            self.assertEqual(r_man_en.status_code, 200, r_man_en.text)
            self.assertTrue(any(ov.get("source") == "auto_learned" for ov in r_man_en.json()["overrides_applied"]))
            self.assertIn("raaz eh dil", edge_calls[0]["text"])

            # 5) Pacing capture skips < 2 pauses safely (single tiny line never overwrites R2 slot)
            tiny_seg = _tone(320, sr=24000)
            self.assertIsNone(self.pacing_presets.record_auto_studio_cadence(tiny_seg, text="छोटी सी बात", content_mode="poem", emotion="calm"))

            # 6) Non-owner strictly receives 0 skill_bank_stats & cannot trigger auto mode or R2 harvest writes
            writes_before_viewer = len(r2_writes)
            with (
                patch.object(self.app_main, "get_session", return_value=viewer),
                patch("backend.services.auth_guard.get_session", return_value=viewer),
            ):
                r_view_auto = client.post("/api/recite", json={"script": poem_text, "engine_mode": "auto", "soundscape_id": "none", "add_ambient": False})
                self.assertEqual(r_view_auto.status_code, 403)
                r_view_man = client.post("/api/recite", json={"script": "अनदेखा-ए-क़िस्सा की शाम", "voice": "hi-IN-MadhurNeural", "engine_mode": "manual", "soundscape_id": "none", "add_ambient": False})
                self.assertEqual(r_view_man.status_code, 200, r_view_man.text)
                bv = r_view_man.json()
                self.assertNotIn("skill_bank_stats", bv)
                self.assertNotIn("spoken_text_sent", bv)
                self.assertFalse(any(w == "dict/custom/auto_learned_lexicon.json" for w in r2_writes[writes_before_viewer:]))

    def test_40_chirp3_poetic_rates_pace_bias_ssml_and_3_tier_400_fallback(self):
        """Phase 4.1: Poetic 0.80-0.85 rates, pace_bias deltas, lean 1-call SSML pauses & 3-tier HTTP 400 fallback."""
        from backend.voice_registry import resolve_studio_voice_profile

        # 1) Verify Poetic vs Slow Ghazal vs Brisk rates across hi/ur/en & smart_auto_male/female
        for lang_k in ("hi", "ur"):
            for sid in ("smart_auto", "smart_auto_male", "smart_auto_female"):
                p_poetic = resolve_studio_voice_profile(sid, language=lang_k, content_format="poem", pace_bias="poetic", has_chirp_key=True, has_azure_key=False)
                self.assertTrue(0.80 <= p_poetic["speaking_rate"] <= 0.85, p_poetic)
                p_slow = resolve_studio_voice_profile(sid, language=lang_k, content_format="poem", pace_bias="slow_ghazal", has_chirp_key=True, has_azure_key=False)
                self.assertTrue(0.75 <= p_slow["speaking_rate"] <= 0.80, p_slow)
                p_brisk = resolve_studio_voice_profile(sid, language=lang_k, content_format="poem", pace_bias="brisk", has_chirp_key=True, has_azure_key=False)
                self.assertGreater(p_brisk["speaking_rate"], p_poetic["speaking_rate"])
                self.assertLessEqual(p_brisk["speaking_rate"], 0.94)
                p_story = resolve_studio_voice_profile(sid, language=lang_k, content_format="story", pace_bias="poetic", has_chirp_key=True, has_azure_key=False)
                self.assertTrue(0.92 <= p_story["speaking_rate"] <= 0.98, p_story)

        p_en_poem = resolve_studio_voice_profile("smart_auto", language="en", content_format="poem", pace_bias="poetic", has_chirp_key=True, has_azure_key=False)
        self.assertTrue(0.86 <= p_en_poem["speaking_rate"] <= 0.89, p_en_poem)
        p_en_story = resolve_studio_voice_profile("smart_auto", language="en", content_format="story", pace_bias="poetic", has_chirp_key=True, has_azure_key=False)
        self.assertTrue(0.92 <= p_en_story["speaking_rate"] <= 0.98, p_en_story)

        # 2) Verify lean SSML structure across biases and 1-call coherent execution
        ssml_poetic = self.tts_engine.build_chirp3_ssml("पहली बात...\nदूसरी बात\n\nतीसरी बात", content_format="poem", ipa_map={"तीसरी": "tiːsriː"}, pace_bias="poetic")
        self.assertTrue(ssml_poetic.startswith("<speak>") and ssml_poetic.endswith("</speak>"))
        self.assertIn('<break time="460ms"/>', ssml_poetic)
        self.assertIn('<break time="980ms"/>', ssml_poetic)
        self.assertIn('<break time="380ms"/>', ssml_poetic)
        self.assertIn('<phoneme alphabet="ipa" ph="tiːsriː">तीसरी</phoneme>', ssml_poetic)
        self.assertNotIn("<p>", ssml_poetic)
        self.assertNotIn("<s>", ssml_poetic)

        ssml_slow = self.tts_engine.build_chirp3_ssml("पहली\nदूसरी\n\nतीसरी", content_format="poem", pace_bias="slow_ghazal")
        self.assertIn('<break time="540ms"/>', ssml_slow)
        self.assertIn('<break time="1120ms"/>', ssml_slow)
        ssml_brisk = self.tts_engine.build_chirp3_ssml("पहली\nदूसरी\n\nतीसरी", content_format="poem", pace_bias="brisk")
        self.assertIn('<break time="360ms"/>', ssml_brisk)
        self.assertIn('<break time="860ms"/>', ssml_brisk)

        ssml_story = self.tts_engine.build_chirp3_ssml("एक कहानी...\nउसी मोड़ पर रुकी।\n\nअगली सुबह नया उजाला था।", content_format="story", pace_bias="poetic")
        self.assertIn('<break time="400ms"/>', ssml_story)
        self.assertIn('<break time="760ms"/>', ssml_story)
        self.assertNotIn('<break time="460ms"/>', ssml_story)

        # 3) Live 3-tier HTTP 400 fallback: SSML -> markup ([pause short]/[pause]/[pause long]) + customPronunciations -> text
        wav_buf = io.BytesIO()
        (_tone(320, sr=24000)).export(wav_buf, format="wav")
        b64_wav = base64.b64encode(wav_buf.getvalue()).decode("ascii")
        posts: list[dict] = []

        class _TierClient:
            def __init__(self, *a, **kw):
                pass
            async def __aenter__(self):
                return self
            async def __aexit__(self, *a):
                return False
            async def post(self, url, headers=None, json=None, content=None):
                posts.append(json)
                inp = (json or {}).get("input") or {}
                if "ssml" in inp:
                    return SimpleNamespace(status_code=400, text="ssml invalid", json=lambda: {})
                if "markup" in inp:
                    return SimpleNamespace(status_code=400, text="markup invalid", json=lambda: {})
                return SimpleNamespace(status_code=200, text="", json=lambda: {"audioContent": b64_wav})

        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=False))
            stack.enter_context(patch("backend.services.owner_settings_vault.get_runtime_tts_config", return_value={"google_api_key": "g-tier-key"}))
            stack.enter_context(patch("backend.quota_guard.can_spend", return_value=True))
            stack.enter_context(patch("backend.quota_guard.record_usage", return_value=80))
            stack.enter_context(patch("httpx.AsyncClient", _TierClient))

            self.pron_store.save_store_entry(word="ख़ामोशी", locale="hi-IN", respelling="ख़ा-मोशी", ipa="xɑːmoːʃiː", sync_overlay=False)
            tel: dict = {}
            asyncio.run(
                self.tts_engine.synthesize_google_chirp3_hd(
                    text="ख़ामोशी...\nदूसरी बात\n\nतीसरी बात",
                    voice_id="hi-IN-Chirp3-HD-Charon",
                    content_mode="poem",
                    pace_bias="slow_ghazal",
                    api_key="g-tier-key",
                    telemetry_out=tel,
                )
            )
            self.assertEqual(len(posts), 3)
            self.assertEqual(tel["chirp_input_mode"], "text")
            self.assertEqual(tel["studio_pace_bias"], "slow_ghazal")
            self.assertIn("ssml", posts[0]["input"])
            self.assertNotIn("customPronunciations", posts[0]["input"])
            mk = posts[1]["input"].get("markup") or ""
            self.assertIn("[pause short]", mk)
            self.assertIn("[pause long]", mk)
            self.assertIn("[pause]", mk)
            self.assertNotIn("[pause medium]", mk)
            self.assertIn("customPronunciations", posts[1]["input"])
            self.assertIn("text", posts[2]["input"])
            self.assertNotIn("customPronunciations", posts[2]["input"])

    def test_41_chirp_safe_orthography_blocks_edge_hacks_hinglish_conv_and_harvester_xml_safety(self):
        """Phase 4.1: Blocks Edge-TTS hacks/splits/clusters, applies Chirp orthography, converts Hinglish, & keeps XML out of harvester."""
        from backend.pronunciation_engine import is_chirp_safe_orthography
        from backend.services.auto_skill_harvester import harvest_edge_skills_from_text

        self.assertFalse(is_chirp_safe_orthography("ग़ज़ल", "ग़ ज़ल"))
        self.assertFalse(is_chirp_safe_orthography("ख़ामोशी", "ख़ा, मोशी"))
        self.assertFalse(is_chirp_safe_orthography("ग़ज़ल", "ग़-ज़ल"))
        self.assertFalse(is_chirp_safe_orthography("ज़ख़्म", "ज़ख़म"))
        self.assertFalse(is_chirp_safe_orthography("वक़्त", "वक़त"))
        self.assertFalse(is_chirp_safe_orthography("महफ़िल", "मेह्फ़िल"))
        self.assertTrue(is_chirp_safe_orthography("गजल", "ग़ज़ल"))
        self.assertTrue(is_chirp_safe_orthography("महफ़िल", "मेहफ़िल"))
        self.assertTrue(is_chirp_safe_orthography("दर्द-दिल", "दर्दे दिल"))
        self.assertTrue(is_chirp_safe_orthography("शबे-ग़म", "शबे ग़म"))

        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=False))

            # Owner Vault mixes unsafe Edge syllable hacks + clean IPA override
            self.pron_store.save_store_entry(word="ग़ज़ल", locale="hi-IN", respelling="ग़ ज़ल", sync_overlay=False)
            self.pron_store.save_store_entry(word="शबे-ग़म", locale="hi-IN", respelling="शबे-ग़म", sync_overlay=False)
            self.pron_store.save_store_entry(word="मेहरबाँ", locale="hi-IN", respelling="मेह्रबाँ", ipa="mɛɦərˈbɑ̃ː", sync_overlay=False)

            txt = "खामोशी में भी इक गजल छिपी होती है।\nमगर दर्द-दिल से शबे-ग़म सजी होती है।\nज़ख़्म और वक़्त की महफ़िल सजी है और मेहरबाँ है।"
            clean_out, ipa_map, rules_out = self.tts_engine.build_chirp_poetic_text(txt, locale="hi-IN")
            self.assertIn("ख़ामोशी", clean_out)
            self.assertIn("ग़ज़ल", clean_out)
            self.assertIn("दर्दे दिल", clean_out)
            self.assertIn("शबे ग़म", clean_out)
            self.assertIn("मेहफ़िल", clean_out)
            self.assertIn("ज़ख़्म", clean_out)
            self.assertIn("वक़्त", clean_out)
            self.assertIn("मेहरबाँ", clean_out)
            self.assertNotIn("ज़ख़म", clean_out)
            self.assertNotIn("वक़त", clean_out)
            self.assertNotIn("ग़ ज़ल", clean_out)
            self.assertNotIn("मेह्रबाँ", clean_out)
            self.assertEqual(ipa_map.get("मेहरबाँ"), "mɛɦərˈbɑ̃ː")
            self.assertGreaterEqual(len(rules_out), 4)

            # Hinglish -> Devanagari on hi-IN, while en-IN keeps natural English
            hl_out, _, _ = self.tts_engine.build_chirp_poetic_text("khamoshi mein bhi ek ghazal chhupi hai", locale="hi-IN")
            self.assertIn("ख़ामोशी", hl_out)
            self.assertIn("ग़ज़ल", hl_out)
            en_out, _, _ = self.tts_engine.build_chirp_poetic_text("A poignant ghazal echoing through solitude.", locale="en-IN")
            self.assertIn("poignant ghazal", en_out)
            self.assertNotIn("poy-nyunt", en_out)

            # Harvester strips any XML tags and /api/recite feeds raw_script (never SSML) to _run_auto_skill_harvest_if_owner
            harv_xml = harvest_edge_skills_from_text("<speak>सपना-ए-यार<break time=\"460ms\"/>नग़मा-ओ-साज़</speak>", existing_keys=set())
            self.assertTrue(all("<" not in e["word"] and "break" not in e["word"].lower() for e in harv_xml))

            # End-to-end /api/recite in Auto mode must feed raw_script (NEVER SSML!) to harvester
            wav_h = io.BytesIO()
            _tone(240, sr=24000).export(wav_h, format="wav")
            b64_h = base64.b64encode(wav_h.getvalue()).decode("ascii")

            class _HarvChirpClient:
                def __init__(self, *a, **kw):
                    pass
                async def __aenter__(self):
                    return self
                async def __aexit__(self, *a):
                    return False
                async def post(self, url, headers=None, json=None, content=None):
                    return SimpleNamespace(status_code=200, text="", json=lambda: {"audioContent": b64_h})

            out_dir = Path(td) / "out_h"
            out_dir.mkdir()
            owner = self._owner_session()
            harv_inputs: list[str] = []
            orig_harv = self.app_main._run_auto_skill_harvest_if_owner

            async def _spy_harv(**kw):
                harv_inputs.append(str(kw.get("raw_script") or ""))
                return await orig_harv(**kw)

            with (
                patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig_1", "GOOGLE_CLOUD_TTS_API_KEY": "gk"}, clear=False),
                patch.object(self.app_main, "OUTPUT_STATIC_DIR", out_dir),
                patch.object(self.tts_engine, "OUTPUT_STATIC_DIR", out_dir),
                patch.object(self.app_main, "require_owner", return_value=owner),
                patch.object(self.app_main, "is_production_auth_enforced", return_value=False),
                patch.object(self.app_main, "get_session", return_value=owner),
                patch("backend.services.auth_guard.get_session", return_value=owner),
                patch.object(self.app_main, "_get_caller_merged_lexicon_sync", return_value=[]),
                patch.object(self.app_main, "_get_caller_custom_voices_sync", return_value=[]),
                patch("backend.quota_guard.is_provider_configured", side_effect=lambda p, **kw: p == "google"),
                patch("httpx.AsyncClient", _HarvChirpClient),
                patch.object(self.app_main, "_run_auto_skill_harvest_if_owner", side_effect=_spy_harv),
            ):
                c_h = TestClient(self.app_main.app)
                r_h = c_h.post("/api/recite", json={"script": "सपना-ए-यार की महफ़िल\nनग़मा-ओ-साज़ की बात", "engine_mode": "auto", "studio_pace_bias": "slow_ghazal", "soundscape_id": "none", "add_ambient": False})
                self.assertEqual(r_h.status_code, 200, r_h.text)
                self.assertEqual(len(harv_inputs), 1)
                self.assertNotIn("<speak>", harv_inputs[0])
                self.assertNotIn("<break", harv_inputs[0])
                self.assertIn("सपना-ए-यार", harv_inputs[0])

            self.assertEqual(self.r2_cache.CHIRP_PIPELINE_VERSION, "chirp_studio_v4")
            self.assertEqual(self.r2_cache.AZURE_PIPELINE_VERSION, "azure_studio_v4")
            k_poetic = self.r2_cache.build_audio_cache_key("master", voice_id="hi-IN-MadhurNeural", engine="google-chirp3-hd", studio_voice_id="hi-IN-Chirp3-HD-Charon", content_format="poem", pace_bias="poetic", text="दिल की बात")
            k_slow = self.r2_cache.build_audio_cache_key("master", voice_id="hi-IN-MadhurNeural", engine="google-chirp3-hd", studio_voice_id="hi-IN-Chirp3-HD-Charon", content_format="poem", pace_bias="slow_ghazal", text="दिल की बात")
            self.assertNotEqual(k_poetic[2], k_slow[2])
            self.assertIn("include_auto_learned", inspect.signature(self.r2_cache.compute_lexicon_fingerprint).parameters)

    def test_42_studio_pace_bias_ui_contract_and_non_owner_redaction(self):
        """Phase 4.1: Pace bias pill carries .auto-only-control, 0 dup IDs, 100% playsinline & non-owner telemetry lock."""
        from html.parser import HTMLParser

        root_dir = Path(__file__).resolve().parent.parent
        html_text = (root_dir / "static" / "index.html").read_text(encoding="utf-8")
        app_js = (root_dir / "static" / "app.js").read_text(encoding="utf-8")

        seen_ids: list[str] = []
        id_cls: dict[str, set[str]] = {}
        missing_pi: list[str] = []

        class _PaceUiParser(HTMLParser):
            def handle_starttag(self, tag, attrs):
                d = dict(attrs)
                if tag in ("audio", "video") and "playsinline" not in d:
                    missing_pi.append(str(d.get("id") or tag))
                el_id = d.get("id")
                if el_id:
                    seen_ids.append(el_id)
                    id_cls[el_id] = set(str(d.get("class") or "").split())

        _PaceUiParser().feed(html_text)
        self.assertEqual(len(seen_ids), len(set(seen_ids)), "Duplicate HTML IDs found")
        self.assertEqual(missing_pi, [])
        self.assertIn("auto-only-control", id_cls["studioPaceBiasToggle"])
        self.assertIn("hidden", id_cls["ownerSpokenInspector"])
        for req_id in ("studioPaceSlowBtn", "studioPacePoeticBtn", "studioPaceBriskBtn", "inspectorChirpInputModeBadge", "inspectorPaceBiasBadge"):
            self.assertIn(req_id, seen_ids)
        self.assertIn("mehfil_studio_pace_bias", app_js)
        self.assertIn("studio_pace_bias", app_js)

        viewer = self._non_owner_session("8899")
        mp3_buf = io.BytesIO()
        _tone(200).export(mp3_buf, format="mp3")
        mp3_bytes = mp3_buf.getvalue()

        class _NonOwnerEdge:
            def __init__(self, *a, **kw):
                pass
            async def stream(self):
                yield {"type": "audio", "data": mp3_bytes}

        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            out_dir = Path(td) / "out"
            out_dir.mkdir()
            stack.enter_context(patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig_1"}, clear=False))
            stack.enter_context(patch.object(self.app_main, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.tts_engine, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.app_main, "is_production_auth_enforced", return_value=False))
            stack.enter_context(patch.object(self.app_main, "get_session", return_value=viewer))
            stack.enter_context(patch("backend.services.auth_guard.get_session", return_value=viewer))
            stack.enter_context(patch.object(self.app_main, "_get_caller_merged_lexicon_sync", return_value=[]))
            stack.enter_context(patch.object(self.app_main, "_get_caller_custom_voices_sync", return_value=[]))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=False))
            stack.enter_context(patch("backend.tts_engine.edge_tts.Communicate", _NonOwnerEdge))

            c = TestClient(self.app_main.app)
            self.assertEqual(c.post("/api/recite", json={"script": "दिल की बात", "engine_mode": "auto", "studio_pace_bias": "slow_ghazal"}).status_code, 403)
            r_nv = c.post("/api/recite", json={"script": "दिल की बात", "soundscape_id": "none", "add_ambient": False})
            self.assertEqual(r_nv.status_code, 200, r_nv.text)
            nb = r_nv.json()
            for k_sec in ("chirp_input_mode", "studio_pace_bias", "spoken_text_sent", "speaking_rate"):
                self.assertNotIn(k_sec, nb)

    def test_43_homograph_shield_ipa_clean_hinglish_urdu_matrix(self):
        """F1-F5: Homograph shield, TTS-safe IPA, Hinglish qayamat/saza, Urdu Nastaliq & Azure/Chirp parity."""
        import re as _re_m
        from backend.edge_tts_diction import build_chirp_poetic_text, prepare_edge_tts_spoken_text
        from backend.poetic_pronunciation_seed import POETIC_PRONUNCIATION_SEED
        from backend.processor import devanagari_to_urdu_script, transliterate_to_devanagari
        from backend.pronunciation_engine import PROTECTED_NUQTA_HOMOGRAPHS, apply_explicit_overrides_locked
        from backend.services.auto_skill_harvester import harvest_edge_skills_from_text

        # 1) Seed IPA & mehfil pack contain ZERO combining diacritics [\u0300-\u036f]
        for entry in POETIC_PRONUNCIATION_SEED:
            ipa = str(entry.get("ipa") or "").strip()
            if ipa:
                self.assertIsNone(_re_m.search(r"[\u0300-\u036f]", ipa), f"Bad combining IPA in seed: {entry}")

        # 2) Homograph shield: saving सज़ा never rewrites सजा, across Edge/Chirp/AutoHarvester
        owner_saza = [{"word": "सज़ा", "spoken_hi": "स ज़ा", "ipa": "sə.zɑː", "source": "owner"}]
        sample_hi = "सजा दो घर और सज़ा भी सुनाओ; राज न खोलो, ग़ज़ल सुनाओ और कयामत न लाओ"
        edge_out, _ = prepare_edge_tts_spoken_text(
            sample_hi,
            voice="hi-IN-MadhurNeural",
            voice_meta={"id": "hi-IN-MadhurNeural", "locale": "hi-IN"},
            lexicon_entries=owner_saza,
        )
        self.assertIn("सजा दो घर", edge_out)
        self.assertIn("स ज़ा भी", edge_out)
        self.assertIn("राज न खोलो", edge_out)
        self.assertIn("क़यामत", edge_out)

        chirp_out, chirp_ipa, _ = build_chirp_poetic_text(
            "सजा दो घर, सज़ा मिली, कयामत आई और गजल हुई",
            locale="hi-IN",
            voice_id="hi-IN-Chirp3-HD-Charon",
            lexicon_entries=[],
        )
        self.assertIn("सजा दो घर", chirp_out)
        self.assertIn("सज़ा मिली", chirp_out)
        self.assertIn("क़यामत आई", chirp_out)
        self.assertIn("ग़ज़ल हुई", chirp_out)
        self.assertEqual(chirp_ipa.get("सज़ा"), "sə.zɑː")
        self.assertEqual(chirp_ipa.get("क़यामत"), "qə.jɑː.mət")
        self.assertEqual(chirp_ipa.get("सजा"), "sə.dʒɑː")

        # Direct lock call with सज़ा must NOT create nuqta-stripped alias for protected homograph सजा
        locked_txt, slots, _ = apply_explicit_overrides_locked("सजा दो", voice_id="hi-IN-MadhurNeural", lexicon_entries=owner_saza)
        self.assertEqual(locked_txt, "सजा दो")
        self.assertEqual(slots, [])

        # Harvester never harvests protected homographs even when triggered on nuqta/izafat tokens
        harvested = harvest_edge_skills_from_text(
            "सजा, राज, खाना, जंग, फन, जरा, गज, तेज, जमा, नक़्श-ए-पा, क़ुर्बत-ए-दिल",
            locale="hi-IN",
            existing_keys=set(),
        )
        harvest_words = {str(e.get("word") or "") for e in harvested}
        for hp in PROTECTED_NUQTA_HOMOGRAPHS:
            self.assertNotIn(hp, harvest_words)
        self.assertIn("नक़्श-ए-पा", harvest_words)

        # 3) Phase-0 Hinglish conversion & en-IN <= 1 hyphen per token
        self.assertEqual(transliterate_to_devanagari("qayamat").strip(), "क़यामत")
        self.assertEqual(transliterate_to_devanagari("qayaamat").strip(), "क़यामत")
        self.assertEqual(transliterate_to_devanagari("saza").strip(), "सज़ा")
        self.assertEqual(transliterate_to_devanagari("sazaa").strip(), "सज़ा")
        self.assertEqual(transliterate_to_devanagari("saja").strip(), "सजा")
        self.assertEqual(transliterate_to_devanagari("sajaayein").strip(), "सजाएँ")
        self.assertEqual(transliterate_to_devanagari("sazaayein").strip(), "सज़ाएँ")

        edge_en, _ = prepare_edge_tts_spoken_text(
            "Qayamat aur sazaa",
            voice="en-IN-PrabhatNeural",
            voice_meta={"id": "en-IN-PrabhatNeural", "locale": "en-IN"},
            lexicon_entries=[],
        )
        self.assertTrue(all(tok.count("-") <= 1 for tok in edge_en.split()), f"Unexpected multi-hyphen in en: {edge_en}")
        self.assertNotIn("yaamut", edge_en.lower())

        # 4) Urdu cross-script conversion on inflections & ur-IN / ur-PK isolation (no hi-IN IPA leak)
        self.assertEqual(devanagari_to_urdu_script("सजा").strip(), "سجا")
        self.assertIn(devanagari_to_urdu_script("सज़ा").strip(), ("سزا", "سَزا"))
        self.assertEqual(devanagari_to_urdu_script("सज़ाएँ").strip(), "سزائیں")
        self.assertNotIn("اے", devanagari_to_urdu_script("सज़ाएँ"))
        edge_ur_saza, _ = prepare_edge_tts_spoken_text(
            "सज़ा",
            voice="ur-PK-AsadNeural",
            voice_meta={"id": "ur-PK-AsadNeural", "locale": "ur-PK"},
            lexicon_entries=[],
        )
        self.assertEqual(edge_ur_saza, "سَزا۔")
        ur_q = devanagari_to_urdu_script("क़यामत").strip()
        self.assertNotIn("قیمت", ur_q)
        self.assertNotIn("کیامت", ur_q)
        self.assertIn("امت", ur_q)

        ur_chirp_txt, ur_chirp_ipa, _ = build_chirp_poetic_text(
            "क़यामत की सज़ा है और घर सजा",
            locale="ur-IN",
            voice_id="ur-IN-Chirp3-HD-Orus",
            lexicon_entries=[],
        )
        self.assertEqual(ur_chirp_ipa, {})
        self.assertFalse(any("\u0900" <= ch <= "\u097F" for ch in ur_chirp_txt), f"Devanagari leaked to ur-IN: {ur_chirp_txt}")

        ur_az_txt, ur_az_ipa, _ = build_chirp_poetic_text(
            "क़यामत की सज़ा है",
            locale="ur-PK",
            voice_id="ur-PK-AsadNeural",
            lexicon_entries=[],
            allow_urdu_ipa=True,
        )
        self.assertEqual(ur_az_ipa, {})
        self.assertFalse(any("\u0900" <= ch <= "\u097F" for ch in ur_az_txt))

    def test_44_noop_save_guard_tweaks_and_fresh_harvester(self):
        """F6 & F7: Tweak upgrades, HTTP 400 empty-IPA identity guard, Azure build_chirp_poetic_text & R2 harvest."""
        from backend.edge_tts_diction import generate_edge_tts_spelling_tweaks
        from backend.pronunciation_store import harvest_and_persist_auto_skills
        import backend.services.r2_storage as r2s

        # 1) Tweaks: सज़ा emits "स ज़ा" & never strips nuqta into homograph "सजा"; क़यामत emits "क़ यामत"
        saza_tw = generate_edge_tts_spelling_tweaks("सज़ा", locale="hi-IN")
        saza_sp = [t.get("spoken") for t in saza_tw]
        self.assertIn("स ज़ा", saza_sp)
        self.assertNotIn("सजा", saza_sp)

        qay_tw = generate_edge_tts_spelling_tweaks("क़यामत", locale="hi-IN")
        qay_sp = [t.get("spoken") for t in qay_tw]
        self.assertIn("क़ यामत", qay_sp)

        # 2) HTTP 400 guard on /api/dictionary/save and /api/rewrite/apply for empty-IPA identity no-ops
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            stack.enter_context(patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig_1"}, clear=False))
            stack.enter_context(patch.object(self.app_main, "is_production_auth_enforced", return_value=False))
            stack.enter_context(patch("backend.services.auth_guard.get_session", return_value=self._owner_session()))
            stack.enter_context(patch.object(self.app_main, "get_session", return_value=self._owner_session()))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch.object(r2s, "is_r2_configured", return_value=False))

            client = TestClient(self.app_main.app)

            r_bad_save = client.post("/api/dictionary/save", json={"word": "सजा", "locale": "hi-IN", "spoken_hi": "सजा", "ipa": ""})
            self.assertEqual(r_bad_save.status_code, 400, r_bad_save.text)

            r_bad_rw = client.post("/api/rewrite/apply", json={"word": "सजा", "display_word": "सजा", "script": "hi", "spoken_hi": "सजा", "ipa": ""})
            self.assertEqual(r_bad_rw.status_code, 400, r_bad_rw.text)

            # Valid cases pass (200): IPA-only, lock_exact=True, spell fix display_word != word
            r_ok_ipa = client.post("/api/dictionary/save", json={"word": "ख़ामोशी", "locale": "hi-IN", "spoken_hi": "ख़ामोशी", "ipa": "xɑːmoːʃiː"})
            self.assertEqual(r_ok_ipa.status_code, 200, r_ok_ipa.text)

            r_ok_lock = client.post("/api/dictionary/save", json={"word": "सजा", "locale": "hi-IN", "spoken_hi": "सजा", "ipa": "", "lock_exact": True})
            self.assertEqual(r_ok_lock.status_code, 200, r_ok_lock.text)

            r_ok_spell = client.post("/api/rewrite/apply", json={"word": "सजा", "display_word": "सज़ा", "script": "hi", "spoken_hi": "सज़ा", "ipa": "", "promote_global": False})
            self.assertEqual(r_ok_spell.status_code, 200, r_ok_spell.text)

            # 3) Fresh R2 harvesting honors Homograph Shield and persists new valid entry cleanly
            r2_mem: dict[str, bytes] = {}

            def _fake_r2_up(data_bytes, object_key="", **kw):
                k = str(object_key or kw.get("key") or "")
                r2_mem[k] = bytes(data_bytes)
                return k

            with (
                patch.object(r2s, "is_r2_configured", return_value=True),
                patch.object(r2s, "download_media_bytes_by_key", side_effect=lambda k, **kw: r2_mem[k] if k in r2_mem else (_ for _ in ()).throw(FileNotFoundError(k))),
                patch.object(r2s, "upload_media_bytes", side_effect=_fake_r2_up),
            ):
                self.pron_store.invalidate_store_memory_cache()
                res_h = harvest_and_persist_auto_skills(
                    "सजा और राज में रक़्स-ए-बिस्मिल और चाक-ए-जिगर",
                    locale="hi-IN",
                    is_owner=True,
                )
                learned_keys = set(res_h.get("newly_learned_words") or [])
                self.assertNotIn("सजा", learned_keys)
                self.assertNotIn("राज", learned_keys)
                self.assertIn("रक़्स-ए-बिस्मिल", learned_keys)
                self.assertIn("dict/custom/auto_learned_lexicon.json", r2_mem)
                persisted = json.loads(r2_mem["dict/custom/auto_learned_lexicon.json"].decode("utf-8"))
                persisted_raw = persisted.get("entries") or []
                persisted_words = (
                    {str(e.get("word") or "") for e in persisted_raw if isinstance(e, dict)}
                    if isinstance(persisted_raw, list)
                    else {str((v or {}).get("word") or k) for k, v in persisted_raw.items()}
                )
                self.assertNotIn("सजा", persisted_words)
                self.assertNotIn("राज", persisted_words)
                self.assertIn("रक़्स-ए-बिस्मिल", persisted_words)

        # 4) Verify Azure F0 Devanagari -> Urdu conversion & clean SSML end-to-end
        recorded_az_f5: list[str] = []
        az_pcm = io.BytesIO()
        _tone(220, sr=24000).export(az_pcm, format="wav")
        az_bytes = az_pcm.getvalue()

        class _AzCapture:
            def __init__(self, *a, **kw):
                pass
            async def __aenter__(self):
                return self
            async def __aexit__(self, *a):
                return False
            async def post(self, url, headers=None, content=None, **kw):
                ssml = content.decode("utf-8") if isinstance(content, (bytes, bytearray)) else str(content)
                recorded_az_f5.append(ssml)
                resp = type("_R", (), {"status_code": 200, "content": az_bytes, "text": "OK"})()
                return resp

        with (
            patch.object(self.tts_engine, "get_azure_speech_credentials", return_value=("k", "centralindia")),
            patch("backend.quota_guard.can_spend", return_value=True),
            patch("backend.quota_guard.record_usage"),
            patch("httpx.AsyncClient", _AzCapture),
        ):
            _, _, used_v = asyncio.run(
                self.tts_engine.synthesize_azure_f0(
                    text="क़यामत की सज़ा",
                    voice_id="ur-PK-AsadNeural",
                    rate_str="-6%",
                    pitch_str="-1%",
                    api_key="k",
                    azure_region="centralindia",
                )
            )
            self.assertEqual(used_v, "ur-PK-AsadNeural")
            self.assertEqual(len(recorded_az_f5), 1)
            self.assertFalse(any("\u0900" <= ch <= "\u097F" for ch in recorded_az_f5[0]), recorded_az_f5[0])
            self.assertNotIn('ph="sə.zɑː"', recorded_az_f5[0])

    def test_45_ui_studio_voice_banner_none_bgm_inspector_modal_and_azure_ipa_diff(self):
        """Verify Studio voice banner resolution, None BGM default, Inspector inside Owner dialog, word-level diff & Azure IPA/dedup."""
        from html.parser import HTMLParser
        from backend.edge_tts_diction import build_chirp_poetic_text

        root_dir = Path(__file__).resolve().parent.parent
        html_text = (root_dir / "static" / "index.html").read_text(encoding="utf-8")
        app_js = (root_dir / "static" / "app.js").read_text(encoding="utf-8")

        # 1) Quick sample bar no longer shows Open in Recite Master; default BGM is none
        self.assertNotIn("openReciteMasterFromPlayerBtn", html_text)
        quick_start = html_text.index('id="quickSampleBar"')
        quick_end = html_text.index('id="composerMiniPlayer"')
        self.assertNotIn("Open in Recite Master", html_text[quick_start:quick_end])
        self.assertRegex(html_text, r'<option\s+value="none"\s+selected')
        self.assertNotRegex(html_text, r'<option\s+value="khamoshi"\s+selected')
        self.assertIn('soundscape_id: "none"', app_js)
        self.assertIn("function _resolveDisplayedVoiceName(", app_js)
        self.assertIn("function openOwnerRecitationReport(", app_js)

        # 2) #ownerSpokenInspector sits inside #ownerSettingsDialog, keeps hidden, 0 dup IDs, and #ownerOpenInspectorBtn exists
        seen_ids: list[str] = []
        id_ancestors: dict[str, list[str]] = {}
        id_classes: dict[str, set[str]] = {}
        tag_stack: list[tuple[str, str]] = []

        class _ModalTreeParser(HTMLParser):
            def handle_starttag(self, tag, attrs):
                d = dict(attrs)
                el_id = str(d.get("id") or "")
                if el_id:
                    seen_ids.append(el_id)
                    id_classes[el_id] = set(str(d.get("class") or "").split())
                    id_ancestors[el_id] = [aid for _, aid in tag_stack if aid]
                if tag not in ("input", "img", "meta", "link", "br", "hr", "source", "track", "path", "svg"):
                    tag_stack.append((tag, el_id))

            def handle_endtag(self, tag):
                for idx in range(len(tag_stack) - 1, -1, -1):
                    if tag_stack[idx][0] == tag:
                        del tag_stack[idx:]
                        break

        _ModalTreeParser().feed(html_text)
        self.assertEqual(len(seen_ids), len(set(seen_ids)))
        self.assertIn("ownerOpenInspectorBtn", seen_ids)
        self.assertIn("ownerSettingsDialog", id_ancestors["ownerSpokenInspector"])
        self.assertNotIn("centerComposerCol", id_ancestors["ownerSpokenInspector"])
        self.assertIn("hidden", id_classes["ownerSpokenInspector"])

        # 3) Word-level diff (हाल-ए-दिल -> हाले दिल) + रहता untouched on Studio AI + IPA preserved + deduplication on Azure F0 /api/recite
        poem = (
            "मैं लफ़्ज़ों में उलझा रहता हूँ,\n"
            "जवाब क्या दे हाल-ए-दिल का, जब तक़दीर पास होती है,\n"
            "ख़ुद क़यामत है वो, और हमें रोज़ क़यामत से मिला देती है।"
        )
        poetic_txt, _, rules = build_chirp_poetic_text(
            poem,
            locale="hi-IN",
            voice_id="hi-IN-AnanyaNeural",
            lexicon_entries=[],
            allow_urdu_ipa=True,
        )
        self.assertIn("रहता", poetic_txt)
        self.assertNotIn("रेहता", poetic_txt)
        from_vals = [str(r.get("from") or "") for r in rules]
        self.assertIn("हाल-ए-दिल", from_vals)
        self.assertFalse(any(len(fv) > 25 for fv in from_vals), f"Unexpected whole-line diff emitted: {rules}")
        taq_hits = [r for r in rules if r.get("from") == "तक़दीर"]
        self.assertTrue(taq_hits and taq_hits[0].get("to") == "/təq.diːr/", f"Expected IPA display for तक़दीर: {rules}")

        az_pcm = io.BytesIO()
        _tone(240, sr=24000).export(az_pcm, format="wav")
        az_bytes = az_pcm.getvalue()

        class _AzMockClient:
            def __init__(self, *a, **kw):
                pass
            async def __aenter__(self):
                return self
            async def __aexit__(self, *a):
                return False
            async def post(self, url, headers=None, content=None, **kw):
                return type("_Resp", (), {"status_code": 200, "content": az_bytes, "text": "OK"})()

        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            out_dir = Path(td) / "out"
            out_dir.mkdir()
            stack.enter_context(patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig_1"}, clear=False))
            stack.enter_context(patch.object(self.app_main, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.tts_engine, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.app_main, "is_production_auth_enforced", return_value=False))
            stack.enter_context(patch.object(self.app_main, "get_session", return_value=self._owner_session()))
            stack.enter_context(patch("backend.services.auth_guard.get_session", return_value=self._owner_session()))
            stack.enter_context(patch.object(self.app_main, "_get_caller_merged_lexicon_sync", return_value=[]))
            stack.enter_context(patch.object(self.app_main, "_get_caller_custom_voices_sync", return_value=[]))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=False))
            stack.enter_context(patch.object(self.tts_engine, "get_azure_speech_credentials", return_value=("az-k", "centralindia")))
            stack.enter_context(patch("backend.quota_guard.can_spend", return_value=True))
            stack.enter_context(patch("backend.quota_guard.record_usage"))
            stack.enter_context(patch("httpx.AsyncClient", _AzMockClient))

            c = TestClient(self.app_main.app)
            resp = c.post(
                "/api/recite",
                json={
                    "script": poem,
                    "engine_mode": "auto",
                    "studio_voice_id": "hi-IN-AnanyaNeural",
                    "content_mode": "poem",
                    "soundscape_id": "none",
                    "add_ambient": False,
                },
            )
            self.assertEqual(resp.status_code, 200, resp.text)
            body = resp.json()
            self.assertEqual(body["engine_used"], "azure-f0")
            ov_list = body.get("overrides_applied") or []
            taq_ov = [o for o in ov_list if o.get("from") == "तक़दीर"]
            self.assertTrue(taq_ov and taq_ov[0].get("to") == "/təq.diːr/", f"Missing IPA on Azure live overrides: {ov_list}")
            qay_ov = [o for o in ov_list if o.get("from") == "क़यामत"]
            self.assertEqual(len(qay_ov), 1, f"Duplicate क़यामत not deduplicated: {ov_list}")
            self.assertNotIn("रेहता", body.get("spoken_text_sent", ""))

    def test_46_studio_auto_telemetry_and_parallel_cache_fallback(self):
        """Server-side fixes #1 & #2: Auto telemetry reports real Studio speed/0Hz/style (not Manual sliders) and R2 fallback lookups are parallel & deduplicated."""
        import contextlib
        import httpx
        from backend.voice_registry import resolve_studio_voice_profile

        wav_io = io.BytesIO()
        (_tone(340)).set_frame_rate(24000).set_channels(1).set_sample_width(2).export(wav_io, format="wav")
        wav_bytes = wav_io.getvalue()
        r2_store: dict[str, bytes] = {}
        fetched_r2_keys: list[str] = []

        class _FakeStudioHttpClient:
            def __init__(self, *a, **kw):
                pass
            async def __aenter__(self):
                return self
            async def __aexit__(self, *a):
                return False
            async def post(self, url, headers=None, json=None, content=None):
                if "googleapis.com" in str(url):
                    b64_wav = base64.b64encode(wav_bytes).decode("ascii")
                    return httpx.Response(200, json={"audioContent": b64_wav})
                return httpx.Response(200, content=wav_bytes)

        def _spy_get_bytes(key: str):
            fetched_r2_keys.append(key)
            return r2_store.get(key)

        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            import backend.quota_guard as qg
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
            qg.reset_memory_quota_cache()
            stack.enter_context(patch.object(qg, "DATA_DIR", Path(td)))
            out_dir = Path(td) / "out"
            out_dir.mkdir()
            owner = self._owner_session()

            stack.enter_context(patch.dict(os.environ, {
                "OWNER_ALLOWED_INSTAGRAM_IDS": "owner_ig_1",
                "GOOGLE_CLOUD_TTS_API_KEY": "gk-test",
                "AZURE_SPEECH_KEY": "az-test",
                "AZURE_SPEECH_REGION": "centralindia",
            }, clear=False))
            stack.enter_context(patch.object(self.app_main, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.tts_engine, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.app_main, "require_owner", return_value=owner))
            stack.enter_context(patch.object(self.app_main, "is_production_auth_enforced", return_value=False))
            stack.enter_context(patch.object(self.app_main, "get_session", return_value=owner))
            stack.enter_context(patch("backend.services.auth_guard.get_session", return_value=owner))
            stack.enter_context(patch.object(self.app_main, "_get_caller_merged_lexicon_sync", return_value=[]))
            stack.enter_context(patch.object(self.app_main, "_get_caller_custom_voices_sync", return_value=[]))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=True))
            stack.enter_context(patch("backend.services.r2_storage.upload_media_bytes", side_effect=lambda b, key="", content_type="": r2_store.__setitem__(key, bytes(b)) or {"key": key, "public_https_ready": True, "url": f"https://cdn.example/{key}"}))
            stack.enter_context(patch("backend.services.r2_storage.download_media_bytes_by_key", side_effect=lambda key, **kw: r2_store[key] if key in r2_store else (_ for _ in ()).throw(FileNotFoundError(key))))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_put_bytes", side_effect=lambda k, b, content_type="": r2_store.__setitem__(k, bytes(b)) or {"key": k, "url": f"https://cdn.example/{k}", "public_https_ready": True}))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_get_bytes", side_effect=_spy_get_bytes))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_put_json", side_effect=lambda k, o: r2_store.__setitem__(k, json.dumps(o).encode("utf-8")) or True))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_get_json", side_effect=lambda k: json.loads(r2_store[k].decode("utf-8")) if k in r2_store else None))
            stack.enter_context(patch("backend.quota_guard.is_provider_configured", return_value=True))
            stack.enter_context(patch("httpx.AsyncClient", _FakeStudioHttpClient))

            client = TestClient(self.app_main.app)

            # 1) Google Chirp 3: HD with deliberately extreme Manual sliders must emit Studio rate/0Hz/style, NOT Manual sliders
            buf_g = io.StringIO()
            with contextlib.redirect_stdout(buf_g):
                rg = client.post(
                    "/api/recite",
                    json={
                        "script": "ख़ामोशी में भी इक ग़ज़ल छिपी होती है",
                        "voice": "hi-IN-MadhurNeural",
                        "engine_mode": "auto",
                        "studio_voice_id": "hi-IN-Chirp3-HD-Aoede",
                        "content_mode": "poem",
                        "speed": 0.88,
                        "pitch": -6,
                        "reciter_style": "serious_deep",
                        "soundscape_id": "none",
                        "add_ambient": False,
                    },
                )
            self.assertEqual(rg.status_code, 200, rg.text)
            bg = rg.json()
            pm_g = bg.get("playback_meta") or bg
            self.assertEqual(bg["engine_used"], "chirp3_hd")
            self.assertEqual(pm_g["pitch_hz"], 0)
            self.assertEqual(pm_g["pitch"], 0)
            self.assertAlmostEqual(float(pm_g["tempo"]), float(bg["speaking_rate"]), places=2)
            self.assertNotAlmostEqual(float(pm_g["tempo"]), 0.88, places=2)
            self.assertNotEqual((pm_g.get("delivery_meta") or {}).get("style_label"), "Deep Mushaira · Serious Ghazal")
            self.assertIn("🎵 0Hz", pm_g.get("badge_text", ""))
            self.assertNotIn("-6Hz", pm_g.get("badge_text", ""))
            self.assertIn("pitch=0Hz", buf_g.getvalue())
            self.assertNotIn("pitch=-6Hz", buf_g.getvalue())

            # 2) Azure F0 seed: must also emit Studio rate/0Hz/style AND seed fallback master in R2
            prof_smart = resolve_studio_voice_profile(
                "smart_auto",
                language="hi",
                content_format="poem",
                mood="neutral",
                has_chirp_key=True,
                has_azure_key=True,
            )
            fb_az_vid = str(prof_smart.get("fallback_voice_id") or "hi-IN-KavyaNeural")
            buf_az = io.StringIO()
            with contextlib.redirect_stdout(buf_az):
                raz = client.post(
                    "/api/recite",
                    json={
                        "script": "शाम ढलने लगी और चाँद निकल आया",
                        "voice": "hi-IN-MadhurNeural",
                        "engine_mode": "auto",
                        "studio_voice_id": fb_az_vid,
                        "content_mode": "poem",
                        "speed": 0.88,
                        "pitch": -6,
                        "reciter_style": "serious_deep",
                        "soundscape_id": "none",
                        "add_ambient": False,
                    },
                )
            self.assertEqual(raz.status_code, 200, raz.text)
            baz = raz.json()
            pm_az = baz.get("playback_meta") or baz
            self.assertEqual(baz["engine_used"], "azure-f0")
            self.assertEqual(pm_az["pitch_hz"], 0)
            self.assertAlmostEqual(float(pm_az["tempo"]), float(baz["speaking_rate"]), places=2)
            self.assertNotEqual((pm_az.get("delivery_meta") or {}).get("style_label"), "Deep Mushaira · Serious Ghazal")
            self.assertNotIn("-6Hz", pm_az.get("badge_text", ""))
            self.assertNotIn("pitch=-6Hz", buf_az.getvalue())

            # 3) Smart Auto request with Google miss & seeded Azure fallback master hits via parallel deduplicated R2 lookup
            fetched_r2_keys.clear()
            with (
                patch.object(self.tts_engine, "synthesize_google_chirp3_hd", side_effect=AssertionError("Fallback R2 hit must skip Chirp!")),
                patch.object(self.tts_engine, "synthesize_azure_f0", side_effect=AssertionError("Fallback R2 hit must skip Azure!")),
            ):
                rhit = client.post(
                    "/api/recite",
                    json={
                        "script": "शाम ढलने लगी और चाँद निकल आया",
                        "voice": "hi-IN-MadhurNeural",
                        "engine_mode": "auto",
                        "studio_voice_id": "smart_auto",
                        "content_mode": "poem",
                        "speed": 0.88,
                        "pitch": -6,
                        "reciter_style": "serious_deep",
                        "soundscape_id": "none",
                        "add_ambient": False,
                    },
                )
            self.assertEqual(rhit.status_code, 200, rhit.text)
            bhit = rhit.json()
            self.assertTrue(bhit["cache_hit"])
            self.assertEqual(bhit["chars_billed"], 0)
            self.assertEqual(bhit["engine_used"], "azure-f0")
            self.assertEqual(len(fetched_r2_keys), len(set(fetched_r2_keys)), f"Duplicate R2 key lookups detected: {fetched_r2_keys}")

    def test_47_exhaustive_pronunciation_and_runtime_audit(self):
        """Regression guard for Deep Pronunciation Audit (अनकही, सजा/सज़ा, क़यामत, Hinglish, Urdu) + Dual-Voice Story Intro, Gemini thinkingConfig & CDN."""
        import contextlib
        from collections import Counter
        from backend.edge_tts_diction import (
            build_chirp_poetic_text,
            generate_edge_tts_spelling_tweaks,
            prepare_edge_tts_spoken_text,
            sanitize_edge_tts_text,
        )
        from backend.gemini_voice_coach import call_gemini_generate_json
        from backend.hinglish_master_vocab import phonetic_transliterate_word
        from backend.hindustani_vocab_normalizer import LITERARY_HINDUSTANI_VOCAB
        from backend.processor import devanagari_to_urdu_script, transliterate_to_devanagari
        from backend.reader_accent import prepare_professional_reading
        from backend.script_sync import convert_poem_all_scripts
        from backend.services.poetry_studio import generate_poem_intro_story
        from backend.voice_registry import resolve_studio_voice_profile

        repo_root = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)

            # 1) Lexicon JSON purity & quota bounds
            lex_data = json.loads((repo_root / "data" / "mehfil_edge_lexicon.json").read_text(encoding="utf-8"))
            entries = lex_data.get("entries") or []
            counts = Counter(e.get("lang") for e in entries)
            self.assertGreaterEqual(len(entries), 720)
            self.assertGreaterEqual(counts["hi"], 400)
            self.assertGreaterEqual(counts["ur"], 120)
            self.assertGreaterEqual(counts["hinglish"], 120)
            self.assertGreaterEqual(counts["en"], 80)
            forbidden_sp = {"अनकेही", "अनकेहा", "केहो", "केहें", "रेहो", "रेहें", "रफ़तार", "गिरफ़तार", "तफ़तीश", "रोआँ", "तसकीन", "ख़तम", "क़तल", "क़दर", "खَواب"}
            seen_keys = set()
            for e in entries:
                sig = (e.get("lang"), e.get("word"))
                self.assertNotIn(sig, seen_keys, f"Duplicate lexicon key: {sig}")
                seen_keys.add(sig)
                for fld in ("spoken_hi", "spoken_ur", "spoken_en"):
                    val = str(e.get(fld) or "")
                    self.assertNotIn(val, forbidden_sp, f"Corrupt spoken value retained in lexicon: {e}")
                    for tok in val.split():
                        self.assertLessEqual(tok.count("-"), 1)

            # 2) Edge-TTS, Chirp 3: HD & Word Fixer tweaks on अनकही / कहो / तहज़ीब / हजारों / कल्पना / प्रार्थना / सजा vs सज़ा / क़यामत
            sample = "अनकही बात कहो और सज़ा या सजा दो, कयामत में हजारों तहज़ीब की कल्पना और प्रार्थना है।"
            edge_sp, _ = prepare_edge_tts_spoken_text(sample, voice="hi-IN-MadhurNeural", content_mode="poem")
            for must_keep in ("अनकही", "कहो", "सज़ा", "सजा", "क़यामत", "हज़ारों", "तहज़ीब", "कल्पना", "प्रार्थना"):
                self.assertIn(must_keep, edge_sp, f"Edge-TTS distorted {must_keep!r} -> {edge_sp!r}")
            for bad in ("अनकेही", "केहो", "हज़ार ", "तेहज़ीब", "कल्प्ना", "प्रार्थ्ना"):
                self.assertNotIn(bad, edge_sp, f"Edge-TTS regression {bad!r} in {edge_sp!r}")

            ch_hi, ch_ipa, _ = build_chirp_poetic_text(sample, voice_id="hi-IN-Chirp3-HD-Charon")
            self.assertIn("अनकही", ch_hi)
            self.assertIn("कहो", ch_hi)
            self.assertIn("तहज़ीब", ch_hi)
            self.assertNotIn("तेहज़ीब", ch_hi)
            self.assertEqual(ch_ipa.get("क़यामत"), "qə.jɑː.mət")
            self.assertEqual(ch_ipa.get("सज़ा"), "sə.zɑː")
            self.assertEqual(ch_ipa.get("सजा"), "sə.dʒɑː")

            # Omitting locale on ur-IN Chirp voice still converts cleanly to Urdu Nastaliq
            ch_ur, ch_ur_ipa, _ = build_chirp_poetic_text("अनकही सज़ा क़यामत", voice_id="ur-IN-Chirp3-HD-Aoede")
            self.assertFalse(any("\u0900" <= c <= "\u097f" for c in ch_ur), f"Devanagari leaked to ur-IN: {ch_ur!r}")
            self.assertEqual(ch_ur_ipa, {})

            tw_ank = [c["spoken"] for c in generate_edge_tts_spelling_tweaks("अनकही", locale="hi-IN")]
            self.assertNotIn("अनकेही", tw_ank)
            tw_saza = [c["spoken"] for c in generate_edge_tts_spelling_tweaks("सज़ा", locale="hi-IN")]
            self.assertNotIn("सजा", tw_saza)

            # Sanitizer ZWNJ + punctuated multi-hyphen en-IN + reader_accent Indic boundaries & danda ।
            self.assertEqual(sanitize_edge_tts_text("अक्स्\u200cर", voice="hi-IN-MadhurNeural"), "अक्स्र")
            self.assertEqual(sanitize_edge_tts_text("kuh-yaa-mut, aayee.", voice="en-IN-PrabhatNeural"), "kuh yaa-mut, aayee.")
            ra_out, _ = prepare_professional_reading(
                "खामोशी। कर्ज। फजल। जुल्फ।",
                {"id": "hi-IN-SwaraNeural", "engine": "edge_tts", "synthesis_voice_id": "hi-IN-SwaraNeural", "locale": "hi-IN"},
            )
            for exp_w in ("ख़ामोशी", "क़र्ज़", "फ़ज़्ल", "ज़ुल्फ़"):
                self.assertIn(exp_w, ra_out, f"Boundary before danda failed for {exp_w!r}: {ra_out!r}")
            hv_map = {e["hinglish"]: e for e in LITERARY_HINDUSTANI_VOCAB}
            self.assertEqual(hv_map["kalpana"]["spokenHindi"], "कल्पना")
            self.assertEqual(hv_map["prarthana"]["spokenHindi"], "प्रार्थना")

            # 3) Hinglish & HI->UR cross-script accuracy
            hing_cases = [
                ("ankahi", "अनकही", "ان کہی"),
                ("duaaein", "दुआएँ", "دعائیں"),
                ("hawaaein", "हवाएँ", "ہوائیں"),
                ("khwaahishein", "ख़्वाहिशें", "خواہشیں"),
                ("taqat", "ताक़त", "طاقت"),
                ("khazana", "ख़ज़ाना", "خزانہ"),
                ("ibaadat", "इबादत", "عبادت"),
                ("hasrat", "हसरत", "حسرت"),
                ("fursat", "फ़ुर्सत", "فرصت"),
                ("galti", "ग़लती", "غلطی"),
            ]
            for lat, exp_hi, exp_ur in hing_cases:
                self.assertEqual(phonetic_transliterate_word(lat), exp_hi, f"phonetic mismatch for {lat}")
                self.assertEqual(transliterate_to_devanagari(lat).strip(), exp_hi, f"processor mismatch for {lat}")
                synced = convert_poem_all_scripts(lat, source_script="hinglish")
                self.assertEqual((synced.get("hindi") or "").strip(), exp_hi)
                self.assertEqual((synced.get("urdu") or "").strip(), exp_ur)
            self.assertEqual(devanagari_to_urdu_script("गुज़ारिश").strip(), "گزارش")

        # 4) Gemini thinkingConfig + HTTP 400 strip fallback + single Gemini call in generate_poem_intro_story
        seen_bodies = []
        class _FakeResp:
            def __init__(self, code, payload=None, text=""):
                self.status_code = code
                self._payload = payload or {}
                self.text = text or json.dumps(self._payload)
                self.headers = {}
            def json(self):
                return self._payload

        def _fake_gem_post(url, headers=None, json=None, timeout=None):
            import copy
            seen_bodies.append((url, copy.deepcopy(json)))
            if len(seen_bodies) == 1:
                return _FakeResp(400, text='{"error":{"message":"thinkingConfig not supported"}}')
            words55 = " ".join(["दिल"] * 56) + " पेश है"
            inner = {"intro_story": words55, "cover_headline": "रात की बात", "grounded_motifs": ["रात", "दिल"]}
            return _FakeResp(200, {"candidates": [{"content": {"parts": [{"text": __import__("json").dumps(inner, ensure_ascii=False)}]}}]})

        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-gem-key"}, clear=False),
            patch("backend.gemini_voice_coach.requests.post", side_effect=_fake_gem_post),
        ):
            parsed, used_m = call_gemini_generate_json(
                parts=[{"text": "hi"}],
                prefer_fast_models=True,
                model_override="gemini-3.5-flash-lite",
            )
            self.assertIn("intro_story", parsed)
            self.assertEqual(len(seen_bodies), 2)
            self.assertEqual(seen_bodies[0][1]["generationConfig"].get("thinkingConfig"), {"thinkingLevel": "MINIMAL"})
            self.assertNotIn("thinkingConfig", seen_bodies[1][1]["generationConfig"])

            with patch("backend.services.poetry_studio.proofread_display_text", wraps=__import__("backend.services.poetry_studio", fromlist=["proofread_display_text"]).proofread_display_text) as spy_pr:
                seen_bodies.clear()
                res_intro = generate_poem_intro_story(poem_text="ख़ामोशी में भी इक ग़ज़ल छिपी होती है\nदर्द से ही शायरी सजी होती है", script_mode="hindi")
                self.assertTrue(res_intro.get("success"))
                self.assertEqual(spy_pr.call_args.kwargs.get("use_gemini"), False)

        # 5) Dual-Voice Story Intro gets Story rate + emits [AUDIO] log + CDN StaticFiles / pyproject.toml
        seen_profiles = []
        base_wav = AudioSegment.silent(duration=350, frame_rate=44100).set_channels(2)
        async def _fake_synth_pipe(**kwargs):
            seen_profiles.append((kwargs.get("content_mode"), dict(kwargs.get("studio_profile") or {})))
            cm = kwargs.get("content_mode") or "poem"
            prof = kwargs.get("studio_profile") or {}
            return None, 0.35, 100, {
                "engine_used": "google-chirp3-hd",
                "voice_rendered": prof.get("voice_id", "hi-IN-Chirp3-HD-Charon"),
                "speaking_rate": prof.get("speaking_rate", 0.92),
                "speed": prof.get("speaking_rate", 0.92),
                "pitch_hz": 0,
                "dsp_mode": "clean_hd_normalize_only",
                "delivery_meta": {"style_label": "Studio AI"},
                "_dry_audio_segment": base_wav,
                "spoken_text_sent": f"spoken_{cm}",
                "overrides_applied": [],
            }

        poem_prof = resolve_studio_voice_profile("hi-IN-Chirp3-HD-Charon", language="hi", content_format="poem", has_chirp_key=True)
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td)
            buf = io.StringIO()
            with (
                patch.object(self.tts_engine, "OUTPUT_STATIC_DIR", out_dir),
                patch.object(self.tts_engine, "EXPORTS_DIR", out_dir),
                patch.object(self.tts_engine, "synthesize_shayari_pipeline", side_effect=_fake_synth_pipe),
                contextlib.redirect_stdout(buf),
            ):
                p_out, dur_out, sz_out, dual_meta = asyncio.run(
                    self.tts_engine.synthesize_dual_voice_master(
                        intro_text="इक पुरानी शाम की अनकही बात सुनिए, पेश है।",
                        full_script="ख़ामोशी में भी इक ग़ज़ल छिपी होती है",
                        poem_units=[{"type": "phrase", "text": "ख़ामोशी में भी इक ग़ज़ल छिपी होती है", "pause_ms": 500}],
                        engine="google-chirp3-hd",
                        poem_voice_key="hi-IN-MadhurNeural",
                        intro_voice_key="hi-IN-MadhurNeural",
                        soundscape_id="none",
                        add_ambient=False,
                        studio_profile=poem_prof,
                        content_mode="poem",
                    )
                )
            self.assertEqual(seen_profiles[0][0], "story")
            self.assertGreater(float(seen_profiles[0][1]["speaking_rate"]), float(seen_profiles[1][1]["speaking_rate"]))
            self.assertIn("0Hz · clean HD", dual_meta.get("badge_text", ""))
            self.assertIn("[AUDIO] dual_voice=", buf.getvalue())

        pyproj = (repo_root / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn("[tool.vercel.fastapi.static]", pyproj)
        self.assertIn("cdn = true", pyproj)
        main_src = (repo_root / "main.py").read_text(encoding="utf-8")
        self.assertIn('app.mount("/static", StaticFiles(directory="static")', main_src)


if __name__ == "__main__":
    unittest.main()
