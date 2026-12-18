"""Tests for the composable 3-Layer Hindi/Urdu Recitation Pipeline (L1 Dry Voice -> Optional L2 Pitch/Speed -> Optional L3 Ambient Mix)."""

import asyncio
import math
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient
from pydub import AudioSegment

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend import agent_style_learner, tts_engine


def _synth_tone(duration_ms: int = 1200, freq_hz: float = 210.0) -> AudioSegment:
    sr = 44100
    n = int(sr * duration_ms / 1000.0)
    buf = bytearray()
    for i in range(n):
        t = i / sr
        s = int(max(-32767, min(32767, 16000.0 * math.sin(2.0 * math.pi * freq_hz * t))))
        buf.extend(struct.pack("<h", s))
    return AudioSegment(data=bytes(buf), sample_width=2, frame_rate=sr, channels=1)


class TestThreeLayerRecitationPipeline(unittest.TestCase):
    def test_01_all_four_layer_combinations_and_instant_remix(self) -> None:
        import main

        fake_voice = _synth_tone(duration_ms=1400, freq_hz=210.0)

        async def _fake_edge(*args, **kwargs):
            return fake_voice

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            tmp_store = out_dir / "agent_style_memory.json"
            units = [{"type": "phrase", "text": "गुज़ारिशों से कहाँ वक़्त हाथ आता है", "is_misra_e_sani": False}]

            with (
                mock.patch.object(tts_engine, "OUTPUT_STATIC_DIR", out_dir),
                mock.patch.object(agent_style_learner, "_LOCAL_STORE_PATH", tmp_store),
                mock.patch.object(tts_engine, "synthesize_phrase_edge_tts", side_effect=_fake_edge),
            ):
                agent_style_learner.reset_agent_style_memory_cache()

                # 1. Layer 1 ONLY (Skip Layer 2 & Skip Layer 3 even when slider/bgm values passed)
                p1, dur1, _, m1 = asyncio.run(
                    tts_engine.synthesize_shayari_pipeline(
                        units=units,
                        voice_key="pandit_madhur",
                        emotion_key="neutral",
                        speed=1.22,
                        pitch=5,
                        soundscape_id="bansuri_flute",
                        soundscape_volume=60.0,
                        add_ambient=True,
                        full_script="गुज़ारिशों से कहाँ वक़्त हाथ आता है",
                        bypass_cache=True,
                        layer_pitch_speed_enabled=False,
                        layer_ambient_enabled=False,
                    )
                )
                self.assertTrue(Path(p1).exists())
                layers1 = m1["audio_layers"]
                self.assertEqual(layers1["mode"], "dry_only")
                self.assertTrue(layers1["layer2_pitch_speed"]["skipped"])
                self.assertTrue(layers1["layer3_ambient_mix"]["skipped"])
                self.assertEqual(m1["speed"], 1.00)
                self.assertEqual(m1["pitch"], 0)
                self.assertEqual(m1["soundscape_id"], "none")
                dry_fname = m1["dry_filename"]
                self.assertRegex(dry_fname, r"^dry_[a-f0-9]{12}\.mp3$")
                self.assertTrue((out_dir / dry_fname).is_file())

                # 2. Layer 1 + Layer 2 (Pitch & Speed ON, Ambient OFF)
                p2, dur2, _, m2 = asyncio.run(
                    tts_engine.synthesize_shayari_pipeline(
                        units=units,
                        voice_key="pandit_madhur",
                        emotion_key="neutral",
                        speed=1.20,
                        pitch=3,
                        soundscape_id="bansuri_flute",
                        soundscape_volume=50.0,
                        add_ambient=True,
                        full_script="गुज़ारिशों से कहाँ वक़्त हाथ आता है",
                        bypass_cache=True,
                        layer_pitch_speed_enabled=True,
                        layer_ambient_enabled=False,
                    )
                )
                self.assertTrue(Path(p2).exists())
                self.assertEqual(m2["audio_layers"]["mode"], "dry_plus_pitch_speed")
                self.assertTrue(m2["audio_layers"]["layer2_pitch_speed"]["applied"])
                self.assertTrue(m2["audio_layers"]["layer3_ambient_mix"]["skipped"])
                self.assertEqual(m2["soundscape_id"], "none")
                self.assertLess(dur2, dur1)  # 1.20x speed audibly shortened Layer 2 duration

                # 3. Layer 1 + Layer 3 (Pitch & Speed SKIPPED, Ambient ON)
                p3, _, _, m3 = asyncio.run(
                    tts_engine.synthesize_shayari_pipeline(
                        units=units,
                        voice_key="pandit_madhur",
                        emotion_key="neutral",
                        speed=1.20,
                        pitch=4,
                        soundscape_id="khamoshi",
                        soundscape_volume=45.0,
                        add_ambient=True,
                        full_script="गुज़ारिशों से कहाँ वक़्त हाथ आता है",
                        bypass_cache=True,
                        layer_pitch_speed_enabled=False,
                        layer_ambient_enabled=True,
                    )
                )
                self.assertTrue(Path(p3).exists())
                self.assertEqual(m3["audio_layers"]["mode"], "dry_plus_ambient")
                self.assertTrue(m3["audio_layers"]["layer2_pitch_speed"]["skipped"])
                self.assertTrue(m3["audio_layers"]["layer3_ambient_mix"]["enabled"])
                self.assertEqual(m3["speed"], 1.00)
                self.assertEqual(m3["pitch"], 0)
                self.assertEqual(m3["soundscape_id"], "khamoshi")

                # 4. ALL 3 LAYERS via Instant Non-Destructive Remix endpoint (POST /api/tts/apply-layers)
                client = TestClient(main.app)
                r_all = client.post(
                    "/api/tts/apply-layers",
                    json={
                        "dry_filename": dry_fname,
                        "voice": "pandit_madhur",
                        "emotion": "neutral",
                        "layer_pitch_speed_enabled": True,
                        "speed": 0.90,
                        "pitch": -2,
                        "layer_ambient_enabled": True,
                        "soundscape_id": "khamoshi",
                        "soundscape_volume": 40.0,
                        "auto_duck": True,
                    },
                )
                self.assertEqual(r_all.status_code, 200, r_all.text)
                self.assertEqual(
                    r_all.headers.get("cache-control"),
                    "no-store, no-cache, must-revalidate, private",
                )
                d_all = r_all.json()
                self.assertTrue(d_all["success"])
                self.assertEqual(d_all["audio_layers"]["mode"], "all_3_layers")
                self.assertTrue(d_all["audio_layers"]["layer2_pitch_speed"]["applied"])
                self.assertTrue(d_all["audio_layers"]["layer3_ambient_mix"]["enabled"])
                self.assertGreater(d_all["duration_sec"], dur2)  # 0.90x slower than 1.20x

                # Security: reject path traversal in dry_filename with 400
                r_bad = client.post(
                    "/api/tts/apply-layers",
                    json={"dry_filename": "../secret.mp3", "voice": "pandit_madhur"},
                )
                self.assertEqual(r_bad.status_code, 400)

    def test_02_ui_controls_present_for_3_layers(self) -> None:
        html = (ROOT_DIR / "static" / "index.html").read_text(encoding="utf-8")
        js = (ROOT_DIR / "static" / "app.js").read_text(encoding="utf-8")
        for tok in (
            "audioLayersStrip",
            "layer2PitchSpeedToggle",
            "layer3AmbientToggle",
            "layerDryOnlyBtn",
            "layerInstantRemixBtn",
            "stageLayerRemixBar",
        ):
            self.assertIn(tok, html, f"Missing UI element {tok} in index.html")
        for tok in (
            "layer_pitch_speed_enabled",
            "layer_ambient_enabled",
            "applyAudioLayersInstant",
            "setDryVoiceOnlyMode",
            "/api/tts/apply-layers",
        ):
            self.assertIn(tok, js, f"Missing JS wiring {tok} in app.js")


if __name__ == "__main__":
    unittest.main()
