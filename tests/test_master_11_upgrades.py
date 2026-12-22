"""
Targeted regression tests for Mehfil Voice Studio Upgrades T1, T2, T3, T7, T8/T11.
"""
from __future__ import annotations

import base64
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

import main as app_main
from backend.reel_exporter import (
    RATIO_DIMENSIONS,
    export_reel_mp4,
    render_bold_cover_overlay,
    resolve_platform_aspect_ratio,
)
from backend.services.seo_trend_engine import _strip_poem_text_leaks, generate_viral_seo_pack
from backend.services.skill_knowledge import load_seo_trends


def _make_solid_png_data_url(rgb: tuple[int, int, int], size: tuple[int, int] = (480, 640)) -> str:
    img = Image.new("RGB", size, rgb)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


class TestMaster11Upgrades(unittest.TestCase):
    def test_t1_platform_ratio_matching_and_dimensions(self):
        self.assertEqual(RATIO_DIMENSIONS["9:16"], (1080, 1920))
        self.assertEqual(RATIO_DIMENSIONS["3:4"], (1080, 1440))
        self.assertEqual(RATIO_DIMENSIONS["16:9"], (1920, 1080))
        self.assertEqual(RATIO_DIMENSIONS["1:1"], (1080, 1080))

        self.assertEqual(resolve_platform_aspect_ratio("instagram_reels", "16:9"), "9:16")
        self.assertEqual(resolve_platform_aspect_ratio("youtube_shorts", "1:1"), "9:16")
        self.assertEqual(resolve_platform_aspect_ratio("youtube_video", "9:16"), "16:9")
        self.assertEqual(resolve_platform_aspect_ratio("facebook", "1:1"), "1:1")
        self.assertEqual(resolve_platform_aspect_ratio("facebook", None), "3:4")
        self.assertEqual(resolve_platform_aspect_ratio("whatsapp_channel", "3:4"), "3:4")

    def test_t1_locked_bg_across_all_cards_and_multi_ratio_export(self):
        # Generate short WAV audio + teal uploaded card frames across 16:9 and 3:4
        import wave

        with tempfile.TemporaryDirectory() as td:
            wav_path = Path(td) / "tone.wav"
            with wave.open(str(wav_path), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                wf.writeframes(b"\x00\x00" * (16000 * 3))

            teal_cover = _make_solid_png_data_url((24, 96, 130), (640, 360))
            teal_intro = _make_solid_png_data_url((24, 96, 130), (640, 360))
            teal_poem = _make_solid_png_data_url((24, 96, 130), (640, 360))

            audio_local = app_main.OUTPUT_STATIC_DIR / f"_test_t1_{os.getpid()}.wav"
            audio_local.write_bytes(wav_path.read_bytes())
            res_16_9 = None
            res_3_4 = None
            try:
                res_16_9 = export_reel_mp4(
                    frame_data_url=teal_poem,
                    cover_image_b64=teal_cover,
                    intro_card_b64=teal_intro,
                    timeline={"cover_end_sec": 0.6, "intro_end_sec": 1.6, "poem_start_sec": 2.0},
                    audio_url=f"/static/output/{audio_local.name}",
                    aspect_ratio="16:9",
                    include_waveform=False,
                )
                self.assertEqual(res_16_9["aspect_ratio"], "16:9")
                self.assertEqual((res_16_9["width"], res_16_9["height"]), (1920, 1080))
                self.assertGreater(res_16_9["file_size_bytes"], 2000)

                res_3_4 = export_reel_mp4(
                    frame_data_url=teal_poem,
                    cover_image_b64=teal_cover,
                    audio_url=f"/static/output/{audio_local.name}",
                    aspect_ratio="3:4",
                    include_waveform=True,
                )
                self.assertEqual(res_3_4["aspect_ratio"], "3:4")
                self.assertEqual((res_3_4["width"], res_3_4["height"]), (1080, 1440))
                self.assertGreater(res_3_4["file_size_bytes"], 2000)
            finally:
                audio_local.unlink(missing_ok=True)
                for res in (res_16_9, res_3_4):
                    if isinstance(res, dict):
                        for key in ("reel_url", "local_cover_url"):
                            u = str(res.get(key) or "").split("?")[0]
                            if u:
                                (app_main.OUTPUT_STATIC_DIR / Path(u).name).unlink(missing_ok=True)

    def test_t2_seo_brief_trends_and_zero_poem_leak(self):
        trends = load_seo_trends()
        self.assertGreaterEqual(len(trends.get("themes") or {}), 4)

        poem = "तेरी मुस्कान के पीछे छुपा है गहरा राज़,\nरात की तन्हाई में गूँजती है मेरी आवाज़।"
        pack = generate_viral_seo_pack(
            script_text=poem,
            emotion="sad",
            include_live_trends=False,
        )
        for field in (
            pack["instagram"]["caption"],
            pack["youtube"]["description"],
            pack["whatsapp"]["status_text"],
            pack["facebook"]["caption"],
        ):
            self.assertNotIn("तेरी मुस्कान के पीछे", field)
            self.assertNotIn("रात की तन्हाई में", field)
            self.assertLessEqual(len([ln for ln in field.splitlines() if ln.strip()]), 3)
        self.assertGreaterEqual(len(pack["instagram"]["hashtags"]), 5)
        self.assertLessEqual(len(pack["instagram"]["hashtags"]), 8)

        # Overlap stripper must reject >40% overlapping lines cleanly
        leaked = "तेरी मुस्कान के पीछे छुपा है गहरा राज़\n#hindishayari #urdushayari"
        stripped = _strip_poem_text_leaks(
            leaked,
            poem,
            ["Listen softly with headphones.", "#hindishayari #urdushayari"],
            max_lines=3,
        )
        self.assertNotIn("तेरी मुस्कान के पीछे", stripped)

    def test_t3_bold_cover_overlay_all_4_ratios(self):
        base = Image.new("RGB", (600, 600), (190, 145, 95))
        buf = io.BytesIO()
        base.save(buf, format="JPEG")
        raw = buf.getvalue()
        for ratio, (exp_w, exp_h) in RATIO_DIMENSIONS.items():
            out = render_bold_cover_overlay(raw, "ख़ामोशी का सच", aspect_ratio=ratio)
            with Image.open(io.BytesIO(out)) as im:
                self.assertEqual(im.size, (exp_w, exp_h))

    def test_t7_user_preferences_api_persistence_and_clamping(self):
        with TestClient(app_main.app) as client:
            r_put = client.put(
                "/api/user/preferences",
                json={
                    "voice_id": "hi-IN-MadhurNeural",
                    "pitch_hz": 99,  # clamp to +6
                    "tempo": 2.50,   # clamp to 1.20
                    "soundscape_id": "sad-lofi",
                    "soundscape_volume": 150,  # clamp to 100
                    "aspect_ratio": "16:9",
                },
            )
            self.assertEqual(r_put.status_code, 200, r_put.text)
            self.assertIn("no-store", r_put.headers.get("cache-control", ""))
            self.assertIn("cookie", r_put.headers.get("vary", "").lower())
            saved = r_put.json()["preferences"]
            self.assertEqual(saved["voice_id"], "hi-IN-MadhurNeural")
            self.assertEqual(saved["pitch_hz"], 6)
            self.assertEqual(saved["tempo"], 1.20)
            self.assertEqual(saved["soundscape_volume"], 100)
            self.assertEqual(saved["aspect_ratio"], "16:9")

            r_get = client.get("/api/user/preferences")
            self.assertEqual(r_get.status_code, 200)
            self.assertIn("no-store", r_get.headers.get("cache-control", ""))
            got = r_get.json()["preferences"]
            self.assertEqual(got["voice_id"], "hi-IN-MadhurNeural")
            self.assertEqual(got["aspect_ratio"], "16:9")

            # Reset cleanly back to defaults
            r_reset = client.put(
                "/api/user/preferences",
                json={
                    "voice_id": "hi-IN-SwaraNeural",
                    "pitch_hz": 0,
                    "tempo": 0.96,
                    "soundscape_id": "khamoshi",
                    "soundscape_volume": 45,
                    "aspect_ratio": "9:16",
                },
            )
            self.assertEqual(r_reset.status_code, 200)


if __name__ == "__main__":
    unittest.main()
