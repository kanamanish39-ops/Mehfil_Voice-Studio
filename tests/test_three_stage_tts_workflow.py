"""Regression suite for Mehfil Voice Studio's 3-Stage Recitation & Pronunciation Workflow."""

from __future__ import annotations

import asyncio
from contextlib import ExitStack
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

        cls.app_main = app_main
        cls.tts_engine = tts_engine
        cls.pron_store = pron_store
        cls.pron_engine = pron_engine
        cls.edge_diction = edge_diction
        cls.pacing_presets = pacing_presets
        cls.r2_cache = r2_cache

    def _isolated_store_ctx(self, td: str):
        local_store = Path(td) / "studio_pronunciation_store.json"
        local_presets = Path(td) / "pacing_presets.json"
        self.pron_store.invalidate_store_memory_cache()
        self.pacing_presets.invalidate_pacing_preset_cache()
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
                )
            )
            self.assertEqual(len(post_bodies), 1)
            cpr = post_bodies[0]["input"].get("customPronunciations", {}).get("pronunciations", [])
            phrases = [x["phrase"] for x in cpr]
            self.assertEqual(phrases, ["ख़ामोशी"])
            self.assertEqual(rec_usage.call_count, 1)

            post_bodies.clear()
            asyncio.run(
                self.tts_engine.synthesize_google_chirp3_hd(
                    text="خاموشی کی بات",
                    voice_id="ur-PK-AsadNeural",
                )
            )
            self.assertNotIn("customPronunciations", post_bodies[0]["input"])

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
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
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
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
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
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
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
                "बडा शहर है",
                voice="hi-IN-MadhurNeural",
                return_meta=True,
            )
            self.assertNotIn("बड़ाखास", res_retro["spoken_text_sent"])
            self.assertEqual(res_retro["overrides_applied"], [])

    def test_12_lexicon_hash_mutation_on_existing_value_edit(self):
        """Updating an existing word's respelling (same key count) mutates lexicon_hash & R2 cache key."""
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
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
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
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

            # Verify no-cache header on static/index.html
            idx_resp = client.get("/")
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
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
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
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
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
            for ctx in self._isolated_store_ctx(td):
                stack.enter_context(ctx)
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

        # ड़ / ढ़ retroflex consonants MUST NEVER have nuqta stripped
        bada_spokens = [t["spoken"] for t in generate_edge_tts_spelling_tweaks("बड़ा", locale="hi-IN")]
        self.assertTrue(bada_spokens)
        for sp in bada_spokens:
            self.assertIn("ड़ा", sp)
            self.assertNotIn("बडा", sp.replace("-", "").replace(" ", ""))
        padhna_spokens = [t["spoken"] for t in generate_edge_tts_spelling_tweaks("पढ़ना", locale="hi-IN")]
        self.assertTrue(padhna_spokens)
        for sp in padhna_spokens:
            self.assertIn("पढ़", sp)
            self.assertNotIn("पढना", sp.replace("-", "").replace(" ", ""))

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


if __name__ == "__main__":
    unittest.main()
