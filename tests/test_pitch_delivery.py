"""
Mehfil Voice Studio — Pitch-Driven Delivery Engine Verification Suite
======================================================================
Verifies safe bounds (-6..+6 Hz / 0.80x..1.20x), all 5 poetic pitch zones,
deep/bright voice-family guardrails, non-destructive pitch-adaptive crispness DSP,
R2 cache key sensitivity to pitch_hz/tempo, and FastAPI integration/backward-compat.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydub.generators import Sine

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import main as app_main  # noqa: E402
from backend.pitch_delivery import (  # noqa: E402
    PITCH_MAX_HZ,
    PITCH_MIN_HZ,
    TEMPO_DEFAULT,
    TEMPO_MAX,
    TEMPO_MIN,
    clamp_pitch_hz,
    clamp_tempo,
    classify_voice_pitch_family,
    get_pitch_delivery_profile,
    get_pitch_zones_catalog,
)
from backend.processor import VOCAL_CRISPNESS_PROFILE, build_pitch_adaptive_eq_params  # noqa: E402
from backend.services.r2_audio_cache import build_audio_cache_key  # noqa: E402
from backend.tts_engine import build_crisp_warmth_dsp_chain  # noqa: E402


class TestPitchDeliveryZonesAndGuardrails(unittest.TestCase):
    def test_bounds_clamping(self):
        self.assertEqual(clamp_pitch_hz(-20), PITCH_MIN_HZ)
        self.assertEqual(clamp_pitch_hz(19), PITCH_MAX_HZ)
        self.assertEqual(clamp_pitch_hz("not-a-number"), 0)

        self.assertEqual(clamp_tempo(0.45), TEMPO_MIN)
        self.assertEqual(clamp_tempo(1.75), TEMPO_MAX)
        self.assertEqual(clamp_tempo(None), TEMPO_DEFAULT)

    def test_all_five_poetic_zones(self):
        expected = [
            (-5, "deep_mushaira", "Deep Mushaira · Serious Ghazal", 0.88),
            (-3, "soulful_mehfil", "Soulful Mehfil · Dard & Sufi", 0.92),
            (0, "natural_shayari", "Natural Intimate Shayari", 0.96),
            (2, "warm_romantic", "Warm Romantic · Expressive Nazm", 1.00),
            (5, "bright_story", "Bright Youthful · Crisp Story", 1.04),
        ]
        for pitch, zone_id, label, rec_tempo in expected:
            prof = get_pitch_delivery_profile(pitch_hz=pitch, voice_id="hi-IN-MadhurNeural")
            self.assertEqual(prof["zone_id"], zone_id)
            self.assertEqual(prof["style_label"], label)
            self.assertAlmostEqual(prof["recommended_tempo"], rec_tempo, places=2)
            self.assertTrue(prof["tempo_matched"])

        out_of_sweet = get_pitch_delivery_profile(pitch_hz=0, voice_id="hi-IN-MadhurNeural", tempo=1.12)
        self.assertFalse(out_of_sweet["tempo_matched"])
        self.assertAlmostEqual(out_of_sweet["tempo"], 1.12, places=2)

    def test_deep_and_bright_voice_family_guardrails(self):
        self.assertEqual(classify_voice_pitch_family("jay-poetic-ai"), "deep")
        self.assertEqual(classify_voice_pitch_family("hi-in-swaraneural"), "bright")
        self.assertEqual(classify_voice_pitch_family("hi-IN-MadhurNeural"), "balanced")

        deep_prof = get_pitch_delivery_profile(pitch_hz=-5, voice_id="jay-poetic-ai")
        self.assertEqual(deep_prof["voice_family"], "deep")
        self.assertGreaterEqual(deep_prof["recommended_tempo"], 0.90)
        self.assertTrue(bool(deep_prof["voice_family_note"]))

        bright_prof = get_pitch_delivery_profile(pitch_hz=5, voice_id="hi-IN-SwaraNeural")
        bal_prof = get_pitch_delivery_profile(pitch_hz=5, voice_id="hi-IN-MadhurNeural")
        self.assertEqual(bright_prof["voice_family"], "bright")
        self.assertLess(bright_prof["dsp_trim"]["treble_trim_db"], bal_prof["dsp_trim"]["treble_trim_db"])
        self.assertGreater(bright_prof["dsp_trim"]["warmth_db"], bal_prof["dsp_trim"]["warmth_db"])
        self.assertTrue(bool(bright_prof["voice_family_note"]))

    def test_pitch_adaptive_dsp_non_destructive(self):
        orig_male = dict(VOCAL_CRISPNESS_PROFILE["male_baritone"])
        orig_female = dict(VOCAL_CRISPNESS_PROFILE["female_soprano"])

        deep_eq = build_pitch_adaptive_eq_params("male_baritone", pitch_hz=-5, voice_id="hi-IN-MadhurNeural")
        bright_eq = build_pitch_adaptive_eq_params("female_soprano", pitch_hz=5, voice_id="hi-IN-SwaraNeural")

        self.assertEqual(VOCAL_CRISPNESS_PROFILE["male_baritone"], orig_male)
        self.assertEqual(VOCAL_CRISPNESS_PROFILE["female_soprano"], orig_female)
        self.assertLess(deep_eq["mud_db"], orig_male["mud_db"])
        self.assertGreater(deep_eq["presence_db"], orig_male["presence_db"])
        self.assertGreater(bright_eq["body_db"], orig_female["body_db"])
        self.assertLess(bright_eq["air_db"], orig_female["air_db"])

        fam, chain = build_crisp_warmth_dsp_chain({"id": "hi-IN-SwaraNeural", "gender": "Female"}, pitch_hz=5)
        self.assertEqual(fam, "female_soprano")
        self.assertIn("highpass=f=100", chain)
        self.assertIn("alimiter=", chain)

    def test_r2_cache_keys_vary_with_pitch_and_tempo(self):
        p0 = build_audio_cache_key("preview", voice_id="hi-IN-MadhurNeural", preview_text="Namaste", pitch_hz=0, tempo=0.96)
        p4 = build_audio_cache_key("preview", voice_id="hi-IN-MadhurNeural", preview_text="Namaste", pitch_hz=-4, tempo=0.88)
        self.assertNotEqual(p0[2], p4[2])

        m0 = build_audio_cache_key("master", voice_id="hi-IN-MadhurNeural", user_id="u1", text="दिल", pitch_hz=0, tempo=0.96)
        m2 = build_audio_cache_key("master", voice_id="hi-IN-MadhurNeural", user_id="u1", text="दिल", pitch_hz=2, tempo=1.00)
        self.assertNotEqual(m0[2], m2[2])


class TestPitchDeliveryApiIntegration(unittest.TestCase):
    def test_config_and_synthesize_pitch_tempo_contract(self):
        seg = Sine(440).to_audio_segment(duration=350).set_frame_rate(44100).set_channels(1).set_sample_width(2)
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "out"
            out_dir.mkdir()
            captured: Dict[str, Any] = {}

            async def _fake_synth(**kwargs):
                captured.update(kwargs)
                p_hz = int(kwargs.get("pitch_hz") if kwargs.get("pitch_hz") is not None else kwargs.get("pitch", 0))
                t_val = float(kwargs.get("tempo") if kwargs.get("tempo") is not None else kwargs.get("speed", 0.96))
                d_prof = get_pitch_delivery_profile(pitch_hz=p_hz, voice_id=kwargs.get("voice_key"), tempo=t_val)
                out_p = out_dir / "sample_pitch.mp3"
                seg.export(out_p, format="mp3", bitrate="192k")
                return out_p, 0.35, out_p.stat().st_size, {
                    "voice_id": kwargs.get("voice_key"),
                    "speed": t_val,
                    "tempo": t_val,
                    "pitch": p_hz,
                    "pitch_hz": p_hz,
                    "auto_emotional_flow": bool(kwargs.get("auto_emotional_flow")),
                    "delivery_meta": d_prof,
                }

            with (
                patch.object(app_main, "OUTPUT_STATIC_DIR", out_dir),
                patch.object(app_main, "synthesize_shayari_pipeline", side_effect=_fake_synth),
                TestClient(app_main.app) as client,
            ):
                r_cfg = client.get("/api/config")
                self.assertEqual(r_cfg.status_code, 200)
                cfg = r_cfg.json()
                self.assertIn("pitch_delivery", cfg)
                self.assertEqual(cfg["pitch_delivery"], get_pitch_zones_catalog())

                # New Pitch + Tempo payload (defaults auto_emotional_flow=False)
                r_syn = client.post(
                    "/api/synthesize",
                    json={
                        "script": "हमने जो की थी मुहब्बत वो आज भी है",
                        "voice": "hi-IN-MadhurNeural",
                        "pitch_hz": -4,
                        "tempo": 0.88,
                        "bypass_cache": True,
                    },
                )
                self.assertEqual(r_syn.status_code, 200)
                data = r_syn.json()
                self.assertFalse(captured["auto_emotional_flow"])
                self.assertEqual(captured["pitch_hz"], -4)
                self.assertAlmostEqual(captured["tempo"], 0.88, places=2)
                self.assertEqual(data["pitch_hz"], -4)
                self.assertAlmostEqual(data["tempo"], 0.88, places=2)
                self.assertEqual(data["delivery_meta"]["style_label"], "Deep Mushaira · Serious Ghazal")

                # Backwards compatibility: legacy speed/pitch/emotion/auto_emotional_flow still accepted cleanly
                r_leg = client.post(
                    "/api/synthesize",
                    json={
                        "script": "हमने जो की थी मुहब्बत वो आज भी है",
                        "voice": "hi-IN-MadhurNeural",
                        "speed": 1.00,
                        "pitch": 2,
                        "emotion": "romantic",
                        "auto_emotional_flow": True,
                        "bypass_cache": True,
                    },
                )
                self.assertEqual(r_leg.status_code, 200)
                self.assertTrue(captured["auto_emotional_flow"])
                self.assertEqual(captured["pitch_hz"], 2)
                self.assertAlmostEqual(captured["tempo"], 1.00, places=2)


if __name__ == "__main__":
    unittest.main()
