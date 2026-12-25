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


if __name__ == "__main__":
    unittest.main()
