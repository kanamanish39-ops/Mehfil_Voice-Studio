"""Regression tests for security auth gates, 48 kHz pitch DSP, 21-voice reconciliation,
intro voice routing, rhythm critique skipping, and clean test cache isolation.
"""

from __future__ import annotations

import asyncio
import math
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydub import AudioSegment

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import main as app_main  # noqa: E402
import backend.tts_engine as te  # noqa: E402
import backend.voice_registry as vr  # noqa: E402
from backend.pitch_delivery import (  # noqa: E402
    BALANCED_VOICE_IDS,
    BRIGHT_VOICE_IDS,
    DEEP_VOICE_IDS,
    VOICE_PITCH_GUARDRAILS,
    classify_voice_pitch_family,
    get_pitch_delivery_profile,
    resolve_voice_pitch_guardrail,
)
from backend.services import instagram_service as igs  # noqa: E402
from backend.services import supabase_service as sb_svc  # noqa: E402


def _voiced_sine_pcm_segment(duration_ms: int = 1500, sample_rate: int = 44100, freq_hz: float = 165.0) -> AudioSegment:
    total_frames = int(round(sample_rate * duration_ms / 1000.0))
    samples = []
    for n in range(total_frames):
        t = n / float(sample_rate)
        v = (
            0.45 * math.sin(2.0 * math.pi * freq_hz * t)
            + 0.25 * math.sin(2.0 * math.pi * (freq_hz * 2.0) * t)
            + 0.12 * math.sin(2.0 * math.pi * (freq_hz * 3.0) * t)
        )
        samples.append(max(-32767, min(32767, int(v * 24000))))
    pcm = struct.pack(f"<{len(samples)}h", *samples)
    return AudioSegment(data=pcm, sample_width=2, frame_rate=sample_rate, channels=1)


class TestHardeningRegression(unittest.TestCase):
    def test_auth_401_403_before_body_and_query_validation_in_prod(self):
        prod_env = {
            "VERCEL": "1",
            "VERCEL_REGION": "bom1",
            "TOKEN_ENCRYPTION_KEY": "a" * 64,
            "META_APP_SECRET": "test-meta-secret-123456",
        }
        with tempfile.TemporaryDirectory() as td, (
            patch.dict(os.environ, prod_env, clear=False)
        ), (
            patch.object(sb_svc, "_LOCAL_STORE_PATH", Path(td) / "store.json")
        ), (
            patch.object(sb_svc, "is_supabase_configured", return_value=False)
        ):
            prof = sb_svc.upsert_instagram_creator(
                ig_user_id="9911002233",
                ig_username="poet1",
                instagram_user_id="9911002233",
                instagram_app_scoped_id="9911002233",
                instagram_username="poet1",
                access_token="IGAATestTok123",
            )
            pid = str(prof.get("id") or prof.get("profile_id"))
            tok = igs.create_session_token(profile_id=pid, ig_user_id="9911002233", ig_username="poet1")
            with TestClient(app_main.app) as client:
                # 1. Empty `{}` and malformed JSON on /api/export/reel, /api/seo/generate, /api/dictionary/listen, /api/synthesize -> 401
                for ep in (
                    "/api/export/reel",
                    "/api/seo/generate",
                    "/api/content/generate-intro-story",
                    "/api/dictionary/listen",
                    "/api/synthesize",
                    "/api/sample",
                ):
                    r_empty = client.post(ep, json={})
                    self.assertEqual(r_empty.status_code, 401, f"{ep} {{}} expected 401, got {r_empty.status_code}")
                    self.assertIn("no-store", r_empty.headers.get("cache-control", "").lower())

                    r_bad = client.post(ep, content="{bad-json", headers={"content-type": "application/json"})
                    self.assertEqual(r_bad.status_code, 401, f"{ep} malformed JSON expected 401, got {r_bad.status_code}")
                    self.assertIn("no-store", r_bad.headers.get("cache-control", "").lower())

                    r_csrf = client.post(ep, json={}, headers={"Origin": "https://evil.example"})
                    self.assertEqual(r_csrf.status_code, 403, f"{ep} evil Origin expected 403, got {r_csrf.status_code}")

                # 2. Lookup GET routes fail closed with 401 anonymously even when query is missing or >64 chars
                for get_ep in ("/api/rewrite/lookup", "/api/dictionary/lookup"):
                    self.assertEqual(client.get(get_ep).status_code, 401)
                    self.assertEqual(client.get(get_ep, params={"word": "अ" * 80}).status_code, 401)
                    r_anon = client.get(get_ep, params={"word": "ख़ामोशी"})
                    self.assertEqual(r_anon.status_code, 401)
                    self.assertIn("no-store", r_anon.headers.get("cache-control", "").lower())

                # 3. Authenticated caller sees strict 64-char validation and rate-limit enforcement
                client.cookies.set(igs.SESSION_COOKIE_NAME, tok)
                self.assertEqual(
                    client.get("/api/rewrite/lookup", params={"word": "अ" * 65}).status_code,
                    422,
                )
                self.assertEqual(
                    client.post("/api/dictionary/listen", json={"word": "अ" * 65}).status_code,
                    422,
                )
                with patch("backend.services.rate_limit.check_ip_user_rate_limit", return_value=(False, 17)):
                    r_rl_lookup = client.get("/api/rewrite/lookup", params={"word": "ख़ामोशी"})
                    self.assertEqual(r_rl_lookup.status_code, 429)
                    self.assertEqual(r_rl_lookup.headers.get("retry-after"), "17")

                    r_rl_listen = client.post("/api/dictionary/listen", json={"word": "ख़ामोशी"})
                    self.assertEqual(r_rl_listen.status_code, 429)
                    self.assertEqual(r_rl_listen.headers.get("retry-after"), "17")

                # 4. Separate intro_story.voice_id targeting Kavya still enforces Kavya lock for non-owners
                r_kavya_intro = client.post(
                    "/api/synthesize",
                    json={
                        "script": "ख़ामोशी बोलती है।",
                        "voice": "hi-IN-MadhurNeural",
                        "intro_story": {"enabled": True, "text": "यह कहानी सुनिए।", "voice_id": "veena-kavya"},
                    },
                )
                self.assertEqual(r_kavya_intro.status_code, 403)

    def test_chirp3_micro_pitch_48khz_resampling_preserves_duration(self):
        _, neg_chain = te.build_crisp_warmth_dsp_chain(
            {"locale": "hi-IN", "gender": "male"},
            pitch_hz=-4,
            tts_engine="google-chirp3-hd",
            sample_rate=44100,
        )
        self.assertTrue(neg_chain.startswith("aresample=48000,asetrate=48000*"))
        self.assertIn(",aresample=48000,atempo=", neg_chain)

        if not te.FFMPEG_PATH:
            self.skipTest("FFmpeg not found in environment")

        src_44k = _voiced_sine_pcm_segment(duration_ms=1500, sample_rate=44100)
        for p_hz in (-4, 4):
            out_seg, _, applied_chain = te.apply_universal_crisp_warmth_dsp(
                src_44k,
                voice_meta={"locale": "hi-IN", "gender": "male"},
                pitch_hz=p_hz,
                tts_engine="google-chirp3-hd",
                sample_rate=44100,
            )
            self.assertEqual(out_seg.frame_rate, 48000)
            self.assertEqual(out_seg.channels, 1)
            self.assertTrue(applied_chain.startswith("aresample=48000,asetrate=48000*"))
            drift = abs(len(out_seg) - len(src_44k)) / float(len(src_44k))
            self.assertLessEqual(drift, 0.05, f"Duration drifted {drift:.3f} at pitch_hz={p_hz}")

    def test_all_21_voices_reconciled_with_explicit_guardrails_and_isolated_cache(self):
        self.assertEqual(len(vr.CURATED_POETIC_METADATA), 21)
        self.assertIn("dhruv-indian-narrator", vr.CURATED_POETIC_METADATA)
        self.assertIn("kabir-dramatic-narrator", vr.CURATED_POETIC_METADATA)

        cache_file = ROOT_DIR / "data" / "voices_cache.json"
        before_cache = cache_file.read_bytes() if cache_file.exists() else None
        vr.save_voices_to_cache({"last_updated": 999999999, "total_count": 21, "voices": []})
        if before_cache is not None:
            self.assertEqual(cache_file.read_bytes(), before_cache)

        explicit_universe = DEEP_VOICE_IDS | BRIGHT_VOICE_IDS | BALANCED_VOICE_IDS
        self.assertEqual(classify_voice_pitch_family("hi-IN-MadhurNeural"), "balanced")

        for vid, meta in vr.CURATED_POETIC_METADATA.items():
            vid_low = vid.lower()
            self.assertIn(vid_low, explicit_universe, f"{vid} missing explicit pitch-family set")
            self.assertIn(vid_low, VOICE_PITCH_GUARDRAILS, f"{vid} missing VOICE_PITCH_GUARDRAILS")
            guard = resolve_voice_pitch_guardrail(vid, meta)
            self.assertIn(guard, ("deep", "warm", "bright"))

            norm = vr.normalize_voice_metadata({"id": vid, **meta})
            self.assertEqual(norm["pitch_guardrail"], guard)
            self.assertTrue(norm["google_voice_name"])
            self.assertTrue(norm["azure_voice_name"])
            self.assertTrue(norm["edge_fallback_voice_id"])

            prof = get_pitch_delivery_profile(pitch_hz=-4, voice_id=vid, voice_meta=norm)
            self.assertEqual(prof["pitch_guardrail"], guard)

        catalog = asyncio.run(vr.get_all_voices(force_refresh=False))
        cat_ids = [v["id"] for v in catalog["voices"]]
        self.assertEqual(len(cat_ids), len(set(cat_ids)), "Duplicate voice IDs returned by get_all_voices()")
        self.assertGreaterEqual(len(cat_ids), 21)
        self.assertIn("dhruv-indian-narrator", cat_ids)
        self.assertIn("kabir-dramatic-narrator", cat_ids)

    def test_rhythm_critique_skipped_by_default_and_intro_voice_honored(self):
        fake_48k = _voiced_sine_pcm_segment(duration_ms=420, sample_rate=48000)

        async def _fake_chirp(*args, **kwargs):
            return (
                fake_48k,
                [{"word": "ख़ामोशी", "spoken": "ख़ामोशी"}],
                str(kwargs.get("voice_name") or "hi-IN-Chirp3-HD-Achird"),
            )

        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "out"
            exp_dir = Path(td) / "exp"
            out_dir.mkdir()
            exp_dir.mkdir()
            units = [{"type": "phrase", "text": "ख़ामोशी बोलती है।", "pause_ms": 0}]

            with (
                patch.object(te, "OUTPUT_STATIC_DIR", out_dir),
                patch.object(te, "EXPORTS_DIR", exp_dir),
                patch.object(te, "synthesize_google_chirp3_hd", side_effect=_fake_chirp),
                patch.object(te, "analyze_poetic_rhythm", side_effect=AssertionError("Should skip rhythm critique!")) as _,
                patch("backend.quota_guard.is_provider_configured", side_effect=lambda p, **kw: p == "google"),
                patch("backend.quota_guard.can_spend", return_value=True),
                patch("backend.quota_guard.record_usage", return_value=100),
            ):
                _, _, _, meta_default = asyncio.run(
                    te.synthesize_shayari_pipeline(
                        units=units,
                        voice_key="hi-IN-MadhurNeural",
                        soundscape_id="none",
                        add_ambient=False,
                        full_script="ख़ामोशी बोलती है।",
                        bypass_cache=True,
                        skip_self_learning=True,
                    )
                )
                self.assertNotIn("rhythm_critique", meta_default)

                # Explicit intro_voice_key honored cleanly (different from poem_voice_key)
                _, _, _, meta_dual = asyncio.run(
                    te.synthesize_dual_voice_master(
                        intro_text="यह कहानी दिल की बात कहती है।",
                        intro_voice_key="hi-IN-SwaraNeural",
                        poem_units=units,
                        poem_voice_key="hi-IN-MadhurNeural",
                        soundscape_id="none",
                        add_ambient=False,
                        full_script="ख़ामोशी बोलती है।",
                        bypass_cache=True,
                    )
                )
                self.assertEqual(meta_dual["intro_voice_id"], "hi-IN-SwaraNeural")
                self.assertEqual(meta_dual["voice2_resolved"], "hi-IN-MadhurNeural")
                self.assertFalse(meta_dual["same_voice_dual"])

            # When include_rhythm_critique=True, analyze_poetic_rhythm runs cleanly
            mocked_critique = {"score": 91.5, "smoothness_score": 94.0, "diagnostics": {"tempo_sps": 2.4}}
            with (
                patch.object(te, "OUTPUT_STATIC_DIR", out_dir),
                patch.object(te, "EXPORTS_DIR", exp_dir),
                patch.object(te, "synthesize_google_chirp3_hd", side_effect=_fake_chirp),
                patch.object(te, "analyze_poetic_rhythm", return_value=dict(mocked_critique)) as mock_ana,
                patch("backend.quota_guard.is_provider_configured", side_effect=lambda p, **kw: p == "google"),
                patch("backend.quota_guard.can_spend", return_value=True),
                patch("backend.quota_guard.record_usage", return_value=100),
            ):
                _, _, _, meta_opt = asyncio.run(
                    te.synthesize_shayari_pipeline(
                        units=units,
                        voice_key="hi-IN-MadhurNeural",
                        soundscape_id="none",
                        add_ambient=False,
                        full_script="ख़ामोशी बोलती है।",
                        bypass_cache=True,
                        skip_self_learning=True,
                        include_rhythm_critique=True,
                    )
                )
                mock_ana.assert_called_once()
                self.assertIn("rhythm_critique", meta_opt)
                self.assertEqual(meta_opt["rhythm_critique"]["pass_count"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
