"""
Comprehensive verification suite for 100% Cloud TTS Architecture:
  (a) Owner-only Cartesia Sonic 3.6 Word Trainer (<= 60 chars, 401/403 guard, locale-only payload)
  (b) Monthly Quota Guard (Supabase/R2 persistent, Charge-on-200-Only, 0 spent on 500/timeout)
  (c) Cloud Failover Chain (Google Chirp 3: HD -> Azure F0 -> edge-tts on cap / 429 / 7s timeout)
  (d) Persistent Pronunciation Store per locale without cross-script bleed or mutating locked JSON
  (e) Google Chirp 3: HD X-Goog-Api-Key header (never ?key=), >4000-byte stanza chunking, no audioConfig.pitch,
      48 kHz micro-pitch DSP filter, customPronunciations 400 retry, and R2 v3 cache replay spending 0 quota
  (f) Owner-only GET /api/tts/quota-status with configured/used/cap/remaining
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from pydub import AudioSegment
from pydub.generators import Sine

import main as app_main
from backend import processor as pr
from backend import pronunciation_store as ps
from backend import quota_guard as qg
from backend import tts_engine as te
from backend.services import r2_audio_cache as rac
from backend.services import r2_storage as r2s
from backend.services import supabase_service as sb_svc
from backend.voice_registry import CURATED_POETIC_METADATA, resolve_cloud_voice_mapping


def _make_valid_mp3_bytes(duration_ms: int = 260) -> bytes:
    seg = Sine(280).to_audio_segment(duration=duration_ms).set_frame_rate(24000).set_channels(1).set_sample_width(2)
    buf = io.BytesIO()
    seg.export(buf, format="mp3", bitrate="96k")
    return buf.getvalue()


class _MockHttpxResponse:
    def __init__(self, status_code: int, *, content: bytes = b"", json_data: Any = None, text: str = ""):
        self.status_code = status_code
        self._json = json_data
        if json_data is not None and not content:
            self.content = json.dumps(json_data).encode("utf-8")
        else:
            self.content = content
        self.text = text or (self.content.decode("utf-8", errors="ignore")[:300] if self.content else "")

    def json(self):
        if self._json is not None:
            return self._json
        return json.loads(self.content.decode("utf-8"))


class TestCloudTTSPipeline(unittest.TestCase):
    SAMPLE_MP3 = _make_valid_mp3_bytes(280)

    def _owner_sess(self, ig_username: str = "mehfil_owner", ig_user_id: str = "17841400999888") -> Dict[str, Any]:
        return {
            "verified": True,
            "is_local_fallback": False,
            "auth_type": "instagram",
            "profile_id": "ig_owner_1",
            "user_id": "ig_owner_1",
            "ig_user_id": ig_user_id,
            "instagram_user_id": ig_user_id,
            "instagram_app_scoped_id": "240011223344",
            "ig_username": ig_username,
            "instagram_username": ig_username,
            "isOwner": True,
        }

    def _member_sess(self) -> Dict[str, Any]:
        return {
            "verified": True,
            "is_local_fallback": False,
            "auth_type": "instagram",
            "profile_id": "ig_guest_9",
            "user_id": "ig_guest_9",
            "email": "guest@example.com",
            "ig_username": "someguest",
            "isOwner": False,
        }

    def test_a_and_f_owner_auth_quota_status_and_cartesia_limit(self):
        qg.reset_memory_quota_cache()
        env_patch = {
            "OWNER_ALLOWED_INSTAGRAM_IDS": "17841400999888, @mehfil_owner",
            "GOOGLE_CLOUD_TTS_API_KEY": "test-google-key",
            "AZURE_SPEECH_KEY": "test-azure-key",
            "CARTESIA_API_KEY": "test-cartesia-key",
            "CARTESIA_MONTHLY_CHAR_CAP": "15000",
        }
        captured: List[Dict[str, Any]] = []

        class _FakeClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def post(self, url, headers=None, json=None, content=None):
                captured.append({"url": url, "headers": dict(headers or {}), "json": json})
                return _MockHttpxResponse(200, content=TestCloudTTSPipeline.SAMPLE_MP3)

        with tempfile.TemporaryDirectory() as td:
            with (
                patch.dict(os.environ, env_patch, clear=False),
                patch.object(qg, "DATA_DIR", Path(td)),
                patch.object(sb_svc, "is_supabase_configured", return_value=False),
                patch.object(r2s, "is_r2_configured", return_value=False),
                patch("httpx.AsyncClient", _FakeClient),
                TestClient(app_main.app) as client,
            ):
                # 1. Anonymous rejected (401)
                self.assertEqual(client.get("/api/tts/quota-status").status_code, 401)
                self.assertEqual(client.post("/api/trainer/cartesia-word", json={"text": "ज़माना"}).status_code, 401)
                self.assertEqual(client.post("/api/dictionary/save", json={"word": "ज़माना", "respelling": "ज़-माना"}).status_code, 401)

                # 2. Signed-in non-owner rejected (403)
                with patch("backend.services.auth_guard.get_session", return_value=self._member_sess()):
                    self.assertEqual(client.get("/api/tts/quota-status").status_code, 403)
                    self.assertEqual(client.post("/api/trainer/cartesia-word", json={"text": "ज़माना"}).status_code, 403)
                    self.assertEqual(client.post("/api/dictionary/save", json={"word": "ज़माना", "respelling": "ज़-माना"}).status_code, 403)

                # 3. Verified OWNER via OWNER_ALLOWED_INSTAGRAM_IDS allowed (200)
                with patch("backend.services.auth_guard.get_session", return_value=self._owner_sess()):
                    r_q = client.get("/api/tts/quota-status")
                    self.assertEqual(r_q.status_code, 200)
                    q_body = r_q.json()
                    for p in ("google", "azure", "cartesia"):
                        self.assertTrue(q_body["providers"][p]["configured"])
                        self.assertIn("used", q_body["providers"][p])
                        self.assertIn("cap", q_body["providers"][p])
                        self.assertIn("remaining", q_body["providers"][p])

                    # > 60 chars rejected BEFORE calling Cartesia (spends 0 chars)
                    over_60 = "क" * 61
                    r_over = client.post("/api/trainer/cartesia-word", json={"text": over_60, "locale": "hi-IN"})
                    self.assertEqual(r_over.status_code, 400)
                    self.assertEqual(len(captured), 0)

                    # Valid <= 60 char reference call
                    phrase = "ख़ामोशी में बसा सच"
                    r_ok = client.post("/api/trainer/cartesia-word", json={"text": phrase, "locale": "hi-IN"})
                    self.assertEqual(r_ok.status_code, 200, r_ok.text)
                    self.assertEqual(len(captured), 1)
                    req_sent = captured[0]
                    self.assertEqual(req_sent["headers"]["Cartesia-Version"], "2026-08-14")
                    self.assertEqual(req_sent["json"]["model_id"], "sonic-3.6")
                    self.assertIn("locale", req_sent["json"])
                    self.assertNotIn("language", req_sent["json"])
                    self.assertEqual(r_ok.json()["chars_charged"], len(phrase))
                    self.assertEqual(r_ok.json()["monthly_used"], len(phrase))

    def test_b_and_c_failover_charge_on_200_only_and_edge_fallback(self):
        qg.reset_memory_quota_cache()
        fake_edge_seg = AudioSegment.silent(duration=320, frame_rate=44100)

        # Scenario 1: Google returns HTTP 500 -> 0 Google chars spent, fails over to Azure 200
        with tempfile.TemporaryDirectory() as td:
            class _Google500Azure200Client:
                def __init__(self, *args, **kwargs):
                    pass

                async def __aenter__(self):
                    return self

                async def __aexit__(self, *args):
                    return False

                async def post(self, url, headers=None, json=None, content=None):
                    if "texttospeech.googleapis.com" in url:
                        return _MockHttpxResponse(500, text="upstream error")
                    return _MockHttpxResponse(200, content=TestCloudTTSPipeline.SAMPLE_MP3)

            with (
                patch.dict(
                    os.environ,
                    {
                        "OWNER_ALLOWED_INSTAGRAM_IDS": "17841400999888, @mehfil_owner",
                        "GOOGLE_CLOUD_TTS_API_KEY": "g-key",
                        "AZURE_SPEECH_KEY": "az-key",
                        "GOOGLE_MONTHLY_CHAR_CAP": "900000",
                        "AZURE_MONTHLY_CHAR_CAP": "450000",
                    },
                    clear=False,
                ),
                patch.object(qg, "DATA_DIR", Path(td)),
                patch.object(sb_svc, "is_supabase_configured", return_value=False),
                patch.object(r2s, "is_r2_configured", return_value=False),
                patch.object(app_main, "get_session", return_value=self._owner_sess()),
                patch("backend.services.auth_guard.get_session", return_value=self._owner_sess()),
                patch("httpx.AsyncClient", _Google500Azure200Client),
                TestClient(app_main.app) as client,
            ):
                qg.reset_memory_quota_cache()
                r = client.post(
                    "/api/synthesize",
                    json={"script": "ख़ामोशी बोलती है।", "voice": "hi-IN-MadhurNeural", "engine_override": "chirp3_hd"},
                )
                self.assertEqual(r.status_code, 200, r.text)
                self.assertEqual(r.headers.get("X-TTS-Engine"), "azure-f0")
                self.assertEqual(r.json()["tts_engine"], "azure-f0")
                st = qg.get_quota_status(refresh_remote=False)["providers"]
                self.assertEqual(st["google"]["used"], 0)
                self.assertGreater(st["azure"]["used"], 0)

        # Scenario 2: Google hits monthly cap + Azure returns 429 or 7s timeout -> falls back to edge-tts cleanly with 0 paid spent
        for azure_mode in ("429", "timeout"):
            with tempfile.TemporaryDirectory() as td:
                class _CapAndAzureFailClient:
                    def __init__(self, *args, **kwargs):
                        pass

                    async def __aenter__(self):
                        return self

                    async def __aexit__(self, *args):
                        return False

                    async def post(self, url, headers=None, json=None, content=None):
                        if "texttospeech.googleapis.com" in url:
                            raise AssertionError("Google should not be called once GOOGLE_MONTHLY_CHAR_CAP is exceeded!")
                        if azure_mode == "429":
                            return _MockHttpxResponse(429, text="rate limited")
                        raise httpx.ReadTimeout("simulated 7s timeout")

                with (
                    patch.dict(
                        os.environ,
                        {
                            "OWNER_ALLOWED_INSTAGRAM_IDS": "17841400999888, @mehfil_owner",
                            "GOOGLE_CLOUD_TTS_API_KEY": "g-key",
                            "AZURE_SPEECH_KEY": "az-key",
                            "GOOGLE_MONTHLY_CHAR_CAP": "5",
                            "AZURE_MONTHLY_CHAR_CAP": "450000",
                        },
                        clear=False,
                    ),
                    patch.object(qg, "DATA_DIR", Path(td)),
                    patch.object(sb_svc, "is_supabase_configured", return_value=False),
                    patch.object(r2s, "is_r2_configured", return_value=False),
                    patch.object(app_main, "get_session", return_value=self._owner_sess()),
                    patch("backend.services.auth_guard.get_session", return_value=self._owner_sess()),
                    patch("httpx.AsyncClient", _CapAndAzureFailClient),
                    patch.object(te, "synthesize_phrase_edge_tts", return_value=fake_edge_seg),
                    TestClient(app_main.app) as client,
                ):
                    qg.reset_memory_quota_cache()
                    r = client.post(
                        "/api/synthesize",
                        json={"script": "ज़िंदगी एक ख़्वाब है।", "voice": "hi-IN-SwaraNeural", "engine_override": "chirp3_hd"},
                    )
                    self.assertEqual(r.status_code, 200, r.text)
                    self.assertEqual(r.headers.get("X-TTS-Engine"), "edge-tts")
                    self.assertEqual(r.json()["tts_engine"], "edge-tts")
                    st = qg.get_quota_status(refresh_remote=False)["providers"]
                    self.assertEqual(st["google"]["used"], 0)
                    self.assertEqual(st["azure"]["used"], 0)

    def test_d_persistent_pronunciation_store_and_zero_locked_mutation(self):
        repo_root = Path(__file__).resolve().parent.parent
        locked_path = repo_root / "data" / "pronunciation_fixes.json"
        locked_before = locked_path.read_bytes()

        ps.invalidate_store_memory_cache()
        r2_mem: Dict[str, bytes] = {}

        def _fake_up(data: bytes, *, key: str, content_type: str = "", **kwargs):
            r2_mem[key] = bytes(data)
            return {"success": True, "key": key}

        def _fake_dl(key: str, **kwargs):
            if key not in r2_mem:
                raise FileNotFoundError(key)
            return r2_mem[key]

        with tempfile.TemporaryDirectory() as td:
            local_store = Path(td) / "studio_pronunciation_store.json"
            with (
                patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "17841400999888, @mehfil_owner"}, clear=False),
                patch.object(ps, "_STORE_LOCAL_PATH", local_store),
                patch.object(sb_svc, "is_supabase_configured", return_value=False),
                patch.object(r2s, "is_r2_configured", return_value=True),
                patch.object(r2s, "upload_media_bytes", side_effect=_fake_up),
                patch.object(r2s, "download_media_bytes_by_key", side_effect=_fake_dl),
                patch("backend.services.auth_guard.get_session", return_value=self._owner_sess()),
                TestClient(app_main.app) as client,
            ):
                r_hi = client.post(
                    "/api/dictionary/save",
                    json={"word": "रचना", "locale": "hi-IN", "respelling": "रच्ना", "ipa": "rətʃnɑː"},
                )
                self.assertEqual(r_hi.status_code, 200, r_hi.text)
                r_ur = client.post(
                    "/api/dictionary/save",
                    json={"word": "خاموشی", "locale": "ur-IN", "respelling": "خَاموشِی"},
                )
                self.assertEqual(r_ur.status_code, 200, r_ur.text)

                hi_out = ps.apply_store_for_provider("रचना अच्छी है", locale="hi-IN", provider="google", voice_id="hi-IN-SwaraNeural")
                self.assertIn("रच्ना", hi_out["plain_text"])
                self.assertTrue(any(p["phrase"] == "रच्ना" and p["pronunciation"] == "rətʃnɑː" for p in hi_out["google_custom_pronunciations"]))

                az_out = ps.apply_store_for_provider("रचना अच्छी है", locale="hi-IN", provider="azure", voice_id="hi-IN-MadhurNeural")
                self.assertIn('<phoneme alphabet="ipa" ph="rətʃnɑː">रच्ना</phoneme>', az_out["ssml_inner"])

                ur_out = ps.apply_store_for_provider("خاموشی بہتر ہے", locale="ur-IN", provider="google", voice_id="ur-IN-GulNeural")
                self.assertIn("خَاموشِی", ur_out["plain_text"])
                self.assertEqual(ur_out["google_custom_pronunciations"], [])  # Skipped on ur-IN
                self.assertFalse(any("\u0900" <= ch <= "\u097F" for ch in ur_out["plain_text"]))

                # Verify cross-restart R2 load without local file
                local_store.unlink(missing_ok=True)
                ps.invalidate_store_memory_cache()
                loaded = ps.load_store_entries(force_refresh=True)
                self.assertIn("रचना", loaded["hi-IN"])
                self.assertIn("خاموشی", loaded["ur-IN"])

        ps.invalidate_store_memory_cache()
        self.assertEqual(locked_before, locked_path.read_bytes())

    def test_e_google_chunking_header_micro_pitch_400_retry_and_r2_v3_replay(self):
        # 1. Verify Chirp 3: HD micro-pitch DSP filtergraph only injects asetrate/aresample/atempo when pitch_hz != 0
        _, ch_flat = te.build_crisp_warmth_dsp_chain({"id": "hi-IN-MadhurNeural", "gender": "Male"}, pitch_hz=0, tts_engine="google-chirp3-hd", sample_rate=48000)
        self.assertNotIn("asetrate", ch_flat)
        _, ch_shifted = te.build_crisp_warmth_dsp_chain({"id": "hi-IN-MadhurNeural", "gender": "Male"}, pitch_hz=-4, tts_engine="google-chirp3-hd", sample_rate=48000)
        self.assertIn("asetrate=48000*", ch_shifted)
        self.assertIn("aresample=48000", ch_shifted)
        self.assertIn("atempo=", ch_shifted)

        # 2. Verify > 4,000-byte UTF-8 poem splitting, X-Goog-Api-Key (no ?key=), no audioConfig.pitch,
        #    and 400 retry without customPronunciations
        stanza = "ख़ामोशी के साये में दिल की बात छुपी है।\nहर धड़कन में तेरी यादें आज भी सजी हैं।\n"
        long_poem = "\n\n".join([stanza] * 25)  # ~6,000+ UTF-8 bytes
        self.assertGreater(len(long_poem.encode("utf-8")), 4500)
        chunks = pr.split_utf8_stanza_chunks(long_poem, max_bytes=4000)
        self.assertGreaterEqual(len(chunks), 2)
        for ch in chunks:
            self.assertLessEqual(len(ch.encode("utf-8")), 4000)

        qg.reset_memory_quota_cache()
        b64_mp3 = base64.b64encode(TestCloudTTSPipeline.SAMPLE_MP3).decode("ascii")
        recorded_reqs: List[Dict[str, Any]] = []
        first_chunk_400_sent = {"done": False}

        class _GoogleRetryAndChunkClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def post(self, url, headers=None, json=None, content=None):
                recorded_reqs.append({"url": url, "headers": dict(headers or {}), "json": json})
                inp = (json or {}).get("input") or {}
                # Exercise 3-tier 400 resilience: SSML -> markup + customPronunciations -> clean text
                if "ssml" in inp:
                    return _MockHttpxResponse(400, text="ssml fallback test")
                if "customPronunciations" in inp and not first_chunk_400_sent["done"]:
                    first_chunk_400_sent["done"] = True
                    return _MockHttpxResponse(400, text="unsupported customPronunciations")
                return _MockHttpxResponse(200, json_data={"audioContent": b64_mp3})

        with tempfile.TemporaryDirectory() as td:
            with (
                patch.dict(os.environ, {"GOOGLE_CLOUD_TTS_API_KEY": "secret-g-key", "GOOGLE_MONTHLY_CHAR_CAP": "900000"}, clear=False),
                patch.object(qg, "DATA_DIR", Path(td)),
                patch.object(sb_svc, "is_supabase_configured", return_value=False),
                patch.object(r2s, "is_r2_configured", return_value=False),
                patch("httpx.AsyncClient", _GoogleRetryAndChunkClient),
            ):
                seg_out, _, used_voice = asyncio.run(
                    te.synthesize_google_chirp3_hd(
                        text=long_poem,
                        voice_id="jay-poetic-ai",
                        speaking_rate=0.94,
                        api_key="secret-g-key",
                        lexicon_entries=[{"hindi": "ख़ामोशी", "spokenHindi": "ख़ा-मोशी", "ipa": "xɑːmoːʃiː", "pronunciationMode": "ipa"}],
                    )
                )
                self.assertEqual(used_voice, "hi-IN-Chirp3-HD-Charon")
                self.assertEqual(seg_out.frame_rate, 48000)
                self.assertGreaterEqual(len(recorded_reqs), 4)
                self.assertTrue(first_chunk_400_sent["done"])
                self.assertIn("ssml", recorded_reqs[0]["json"]["input"])
                self.assertNotIn("customPronunciations", recorded_reqs[0]["json"]["input"])
                self.assertIn("markup", recorded_reqs[1]["json"]["input"])
                self.assertIn("customPronunciations", recorded_reqs[1]["json"]["input"])
                for r in recorded_reqs:
                    self.assertNotIn("?key=", r["url"])
                    self.assertEqual(r["headers"].get("X-Goog-Api-Key"), "secret-g-key")
                    self.assertNotIn("pitch", r["json"]["audioConfig"])

        # 3. Verify R2 cache key includes tts_engine + v3 and cached replay spends 0 cloud quota
        r2_store: Dict[str, bytes] = {}

        def _put_b(data: bytes, *, key: str, content_type: str = "", cache_control: str = "", timeout=None):
            r2_store[key] = bytes(data)
            return {"success": True, "key": key, "url": f"https://cdn.example/{key}", "public_https_ready": True}

        def _get_b(key: str, *, timeout=None):
            if key not in r2_store:
                raise FileNotFoundError(key)
            return r2_store[key]

        _, _, sha_edge = rac.build_audio_cache_key("master", voice_id="hi-IN-MadhurNeural", tts_engine="edge-tts", text="ख़ामोशी")
        _, _, sha_g = rac.build_audio_cache_key("master", voice_id="hi-IN-MadhurNeural", tts_engine="google-chirp3-hd", text="ख़ामोशी")
        self.assertNotEqual(sha_edge, sha_g)
        self.assertEqual(rac.AUDIO_CACHE_VERSION, "v3")

        with tempfile.TemporaryDirectory() as td:
            google_call_cnt = {"n": 0}

            class _GoogleHitOnceClient:
                def __init__(self, *args, **kwargs):
                    pass

                async def __aenter__(self):
                    return self

                async def __aexit__(self, *args):
                    return False

                async def post(self, url, headers=None, json=None, content=None):
                    google_call_cnt["n"] += 1
                    return _MockHttpxResponse(200, json_data={"audioContent": b64_mp3})

            with (
                patch.dict(
                    os.environ,
                    {
                        "OWNER_ALLOWED_INSTAGRAM_IDS": "17841400999888, @mehfil_owner",
                        "GOOGLE_CLOUD_TTS_API_KEY": "g-key",
                        "R2_PUBLIC_URL": "https://cdn.example",
                    },
                    clear=False,
                ),
                patch.object(qg, "DATA_DIR", Path(td)),
                patch.object(sb_svc, "is_supabase_configured", return_value=False),
                patch.object(r2s, "is_r2_configured", return_value=True),
                patch.object(r2s, "upload_media_bytes", side_effect=_put_b),
                patch.object(r2s, "download_media_bytes_by_key", side_effect=_get_b),
                patch.object(rac, "is_r2_configured", return_value=True),
                patch.object(rac, "upload_media_bytes", side_effect=_put_b),
                patch.object(rac, "download_media_bytes_by_key", side_effect=_get_b),
                patch.object(app_main, "get_session", return_value=self._owner_sess()),
                patch("backend.services.auth_guard.get_session", return_value=self._owner_sess()),
                patch("httpx.AsyncClient", _GoogleHitOnceClient),
                TestClient(app_main.app) as client,
            ):
                qg.reset_memory_quota_cache()
                r1 = client.post(
                    "/api/synthesize",
                    json={"script": "सुकून मिलता है।", "voice": "hi-IN-MadhurNeural", "pitch_hz": -2, "engine_override": "chirp3_hd"},
                )
                self.assertEqual(r1.status_code, 200, r1.text)
                self.assertEqual(r1.headers.get("X-TTS-Engine"), "google-chirp3-hd")
                used_after_miss = qg.get_quota_status(refresh_remote=False)["providers"]["google"]["used"]
                self.assertGreater(used_after_miss, 0)
                self.assertEqual(google_call_cnt["n"], 1)

                r2 = client.post(
                    "/api/synthesize",
                    json={"script": "सुकून मिलता है।", "voice": "hi-IN-MadhurNeural", "pitch_hz": -2, "engine_override": "chirp3_hd"},
                )
                self.assertEqual(r2.status_code, 200, r2.text)
                self.assertEqual(r2.headers.get("X-Mehfil-Cache"), "HIT")
                self.assertEqual(r2.headers.get("X-TTS-Engine"), "r2-cache:google-chirp3-hd")
                self.assertEqual(google_call_cnt["n"], 1)
                self.assertEqual(qg.get_quota_status(refresh_remote=False)["providers"]["google"]["used"], used_after_miss)

    def test_all_curated_voices_map_to_verified_cloud_providers(self):
        for vid, meta in CURATED_POETIC_METADATA.items():
            cmap = resolve_cloud_voice_mapping(vid, meta)
            self.assertIn("-Chirp3-HD-", cmap["google_voice_name"], f"Missing Chirp3-HD mapping for {vid}")
            self.assertTrue(cmap["azure_voice_name"].endswith("Neural"), f"Invalid Azure voice for {vid}")
            self.assertTrue(cmap["edge_voice_name"].endswith("Neural"), f"Invalid Edge fallback for {vid}")


if __name__ == "__main__":
    unittest.main()
