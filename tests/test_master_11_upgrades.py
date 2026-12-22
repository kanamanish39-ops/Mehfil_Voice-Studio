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
        self.assertGreaterEqual(len(pack["instagram"]["hashtags"]), 3)
        self.assertLessEqual(len(pack["instagram"]["hashtags"]), 5)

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
                    "favorites": [],
                },
            )
            self.assertEqual(r_reset.status_code, 200)

    def test_t7_user_favorites_2slot_cap_reset_and_frontend_contract(self):
        repo_root = Path(__file__).resolve().parent.parent
        html_text = (repo_root / "static" / "index.html").read_text(encoding="utf-8")
        js_text = (repo_root / "static" / "app.js").read_text(encoding="utf-8")

        for req_id in (
            "favoritesDialog",
            "favoritesDialogCountBadge",
            "favoritesSaveCurrentBtn",
            "favoritesResetStudioBtn",
            "favoritesReplaceBar",
            "favoritesReplaceSlot0Btn",
            "favoritesReplaceSlot1Btn",
            "favoritesClearAllBtn",
        ):
            self.assertIn(f'id="{req_id}"', html_text)

        for req_fn in (
            "function getCurrentStudioPreset(",
            "function applyStudioPreset(",
            "function openSaveCurrentFavoriteFlow(",
            "function saveCurrentAsFavorite(",
            "function applyFavoriteSlot(",
            "function updateFavoriteSlot(",
            "function removeFavoriteSlot(",
            "function resetControlsFromFavorites(",
            "function clearAllFavorites(",
        ):
            self.assertIn(req_fn, js_text)

        with TestClient(app_main.app) as client:
            # Attempt saving 3 favorites -> strictly capped to 2 with range clamping
            r_put3 = client.put(
                "/api/user/preferences",
                json={
                    "voice_id": "hi-IN-MadhurNeural",
                    "pitch_hz": -3,
                    "tempo": 0.92,
                    "soundscape_id": "sad_piano",
                    "soundscape_volume": 40,
                    "aspect_ratio": "9:16",
                    "favorites": [
                        {
                            "id": "slot-1",
                            "name": "Madhur · -3 Hz · 0.92x",
                            "voice_id": "hi-IN-MadhurNeural",
                            "voice_label": "Madhur",
                            "pitch_hz": -3,
                            "tempo": 0.92,
                            "soundscape_id": "sad_piano",
                            "soundscape_volume": 40,
                            "aspect_ratio": "9:16",
                        },
                        {
                            "id": "slot-2",
                            "name": "Swara · +6 Hz · 0.80x",
                            "voice_id": "hi-IN-SwaraNeural",
                            "voice_label": "Swara",
                            "pitch_hz": 18,      # clamp to +6
                            "tempo": 0.50,       # clamp to 0.80
                            "soundscape_id": "rain-and-tears",
                            "soundscape_volume": 120,  # clamp to 100
                            "aspect_ratio": "16:9",
                        },
                        {
                            "id": "slot-3-overflow",
                            "name": "Overflow Slot",
                            "voice_id": "ur-IN-GulNeural",
                            "pitch_hz": 0,
                            "tempo": 1.0,
                            "soundscape_id": "khamoshi",
                            "soundscape_volume": 35,
                        },
                    ],
                },
            )
            self.assertEqual(r_put3.status_code, 200, r_put3.text)
            body3 = r_put3.json()
            favs3 = body3.get("favorites", [])
            self.assertEqual(len(favs3), 2)
            self.assertEqual(favs3[0]["voice_id"], "hi-IN-MadhurNeural")
            self.assertEqual(favs3[0]["soundscape_id"], "sad_piano")
            self.assertEqual(favs3[1]["voice_id"], "hi-IN-SwaraNeural")
            self.assertEqual(favs3[1]["pitch_hz"], 6)
            self.assertEqual(favs3[1]["tempo"], 0.80)
            self.assertEqual(favs3[1]["soundscape_volume"], 100)
            self.assertEqual(favs3[1]["aspect_ratio"], "16:9")

            # Delete Slot 2 -> 1 kept, then reset active defaults while preserving Slot 1
            r_reset_active = client.put(
                "/api/user/preferences",
                json={
                    "voice_id": "hi-IN-SwaraNeural",
                    "pitch_hz": 0,
                    "tempo": 0.96,
                    "soundscape_id": "khamoshi",
                    "soundscape_volume": 45,
                    "aspect_ratio": "9:16",
                    "favorites": [favs3[0]],
                },
            )
            self.assertEqual(r_reset_active.status_code, 200)
            r_get = client.get("/api/user/preferences")
            self.assertEqual(r_get.status_code, 200)
            data_get = r_get.json()
            self.assertEqual(len(data_get.get("favorites", [])), 1)
            self.assertEqual(data_get["preferences"]["pitch_hz"], 0)
            self.assertEqual(data_get["preferences"]["tempo"], 0.96)
            self.assertEqual(data_get["preferences"]["soundscape_id"], "khamoshi")

            # Clear all saved favorites cleanly
            r_clear = client.put(
                "/api/user/preferences",
                json={
                    "voice_id": "hi-IN-SwaraNeural",
                    "pitch_hz": 0,
                    "tempo": 0.96,
                    "soundscape_id": "khamoshi",
                    "soundscape_volume": 45,
                    "aspect_ratio": "9:16",
                    "favorites": [],
                },
            )
            self.assertEqual(r_clear.status_code, 200)
            r_get_empty = client.get("/api/user/preferences")
            self.assertEqual(r_get_empty.json().get("favorites", ["not-empty"]), [])

    def test_v2v_t1_t3_t4_workspace_cleanup_player_close_and_branding(self):
        import re as _re
        repo_root = Path(__file__).resolve().parent.parent
        html_text = (repo_root / "static" / "index.html").read_text(encoding="utf-8")
        app_js = (repo_root / "static" / "app.js").read_text(encoding="utf-8")

        # 0 duplicate HTML id attributes
        ids = _re.findall(r'\bid=["\']([^"\']+)["\']', html_text)
        self.assertEqual(len(ids), len(set(ids)), f"Duplicate HTML IDs: {[x for x in ids if ids.count(x) > 1]}")

        # T1 & T4 HTML assertions
        for banned in ("recentDraftsAside", "composerTabText", "composerTabHistory", "navTabDrafts", "mobileNavDrafts", "Voice to Pen"):
            self.assertNotIn(banned, html_text)
        self.assertIn("Voice to Verse (V2V)", html_text)
        self.assertIn('id="composerClearBtn"', html_text)
        self.assertIn('id="composerMiniCloseBtn"', html_text)
        self.assertIn('id="pubAddWebsiteBtn"', html_text)
        self.assertIn('id="addVoiceAbCompareBox"', html_text)

        # Every <audio> and <video> tag includes playsinline
        media_tags = _re.findall(r'<(?:audio|video)\b[^>]*>', html_text, flags=_re.IGNORECASE)
        self.assertGreaterEqual(len(media_tags), 5)
        for tag in media_tags:
            self.assertIn("playsinline", tag.lower())

        # T1 + T3 JS contracts
        self.assertIn("function hideInlineVoicePlayer(", app_js)
        self.assertIn("function showInlineVoicePlayer(", app_js)
        self.assertIn("window.confirm(", app_js)

    def test_v2v_t2_dictionary_lookup_and_tri_engine_sync_isolation(self):
        from backend.pronunciation_engine import apply_pronunciation_rules
        from backend.services.dictionary_service import build_tri_engine_sync_entry, lookup_dictionary_word
        from backend.services.r2_audio_cache import compute_lexicon_fingerprint
        import backend.services.supabase_service as sb_svc

        repo_root = Path(__file__).resolve().parent.parent
        locked_before = (repo_root / "data" / "pronunciation_fixes.json").read_bytes()

        res = lookup_dictionary_word("खामोशी", script="hindi")
        self.assertTrue(res["success"])
        self.assertEqual(res["canonical"], "ख़ामोशी")
        self.assertEqual(res["tier"], "tier1_local")

        entry = build_tri_engine_sync_entry(
            word="खामोशी",
            canonical="ख़ामोशी",
            script="hindi",
            meaning="silence / stillness",
        )
        per_eng = entry.get("perEngineOverrides") or {}
        self.assertIn("hi-IN", per_eng)
        self.assertIn("ur-PK", per_eng)
        self.assertIn("en-IN", per_eng)
        # Strict script isolation (Urdu must not contain Devanagari/Latin; en-IN Latin only)
        self.assertFalse(any("\u0900" <= ch <= "\u097F" for ch in per_eng["ur-PK"]))
        self.assertTrue(all(ord(ch) < 128 for ch in per_eng["en-IN"].replace("-", "")))
        for ov in per_eng.values():
            self.assertLessEqual(ov.count("-"), 1)

        hi_out = apply_pronunciation_rules("खामोशी अच्छी है", voice_id="hi-IN-SwaraNeural", lexicon_entries=[entry], provider="plain")
        ur_out = apply_pronunciation_rules("خاموشی", voice_id="ur-PK-UzmaNeural", lexicon_entries=[entry], provider="plain")
        en_out = apply_pronunciation_rules("खामोशी", voice_id="en-IN-NeerjaNeural", lexicon_entries=[entry], provider="plain")
        self.assertIn("ख़ा-मोशी", hi_out["plain_text"])
        self.assertTrue(len(ur_out["plain_text"]) > 0)
        self.assertNotIn("ख़ामोशी", en_out["plain_text"])
        self.assertNotEqual(compute_lexicon_fingerprint([]), compute_lexicon_fingerprint([entry]))

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_store = Path(tmpdir) / "store.json"
            with patch.object(sb_svc, "_LOCAL_STORE_PATH", tmp_store), patch.object(sb_svc, "is_supabase_configured", return_value=False):
                with TestClient(app_main.app) as client:
                    r_lk = client.get("/api/dictionary/lookup", params={"word": "खामोशी", "script": "hindi"})
                    self.assertEqual(r_lk.status_code, 200)
                    self.assertEqual(r_lk.json()["canonical"], "ख़ामोशी")

                    r_sync = client.post(
                        "/api/dictionary/sync-word",
                        json={"word": "खामोशी", "canonical": "ख़ामोशी", "script": "hindi"},
                    )
                    self.assertEqual(r_sync.status_code, 200)
                    self.assertTrue(r_sync.json()["success"])

        self.assertEqual(locked_before, (repo_root / "data" / "pronunciation_fixes.json").read_bytes())

    def test_v2v_t5_pen_name_safe_zones_and_multi_website_captions(self):
        from backend.reel_exporter import get_poet_safe_zone_position, _stamp_poet_name_on_frame
        import backend.services.supabase_service as sb_svc

        for ratio, (w, h) in RATIO_DIMENSIONS.items():
            x, y, fs = get_poet_safe_zone_position(w, h, ratio)
            self.assertGreater(fs, 0)
            self.assertGreater(x, 0)
            if ratio == "9:16":
                self.assertLessEqual(y, h - 480)
                self.assertLessEqual(x, w - 120)

        with tempfile.TemporaryDirectory() as img_tmp:
            frame_p = Path(img_tmp) / "cover.png"
            sample_img = Image.new("RGB", (1080, 1920), (244, 230, 204))
            before_bytes = io.BytesIO()
            sample_img.save(before_bytes, format="PNG")
            sample_img.save(str(frame_p), format="PNG")
            _stamp_poet_name_on_frame(frame_p, poet_name="M4N15H", aspect_ratio="9:16")
            after_bytes = frame_p.read_bytes()
            self.assertNotEqual(after_bytes, before_bytes.getvalue())
            with Image.open(frame_p) as out_im:
                self.assertEqual(out_im.size, (1080, 1920))

        poem = "तेरी यादों का दिया अब भी जलता है,\nदिल हर शाम तेरी गली से गुज़रता है।"
        pack = generate_viral_seo_pack(
            script_text=poem,
            emotion="longing",
            poet_name="M4N15H",
            websites=[
                {"url": "https://mehfil.in/m4n15h", "description": "Full Shayari Archive"},
                {"url": "https://youtube.com/@m4n15h", "description": ""},
            ],
            include_live_trends=False,
        )
        ig_cap = pack["instagram"]["caption"]
        wa_cap = pack["whatsapp"]["status_text"]
        tg_cap = pack["telegram"]["status_text"]
        fb_cap = pack["facebook"]["caption"]
        yt_desc = pack["youtube"]["description"]

        self.assertIn("✍️ — M4N15H", ig_cap)
        self.assertIn("mehfil.in/m4n15h — Full Shayari Archive", ig_cap)
        self.assertNotIn("https://mehfil.in", ig_cap)
        self.assertIn("🌐 youtube.com/@m4n15h", ig_cap)
        self.assertNotIn("youtube.com/@m4n15h —", ig_cap)
        self.assertIn("https://mehfil.in/m4n15h", wa_cap)
        self.assertIn("https://mehfil.in/m4n15h", tg_cap)
        self.assertIn("https://mehfil.in/m4n15h", fb_cap)
        self.assertIn("https://mehfil.in/m4n15h", yt_desc)
        self.assertGreaterEqual(len(pack["instagram"]["hashtags"]), 3)
        self.assertLessEqual(len(pack["instagram"]["hashtags"]), 5)

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_store = Path(tmpdir) / "store.json"
            with patch.object(sb_svc, "_LOCAL_STORE_PATH", tmp_store), patch.object(sb_svc, "is_supabase_configured", return_value=False):
                with TestClient(app_main.app) as client:
                    r_put = client.put(
                        "/api/user/preferences",
                        json={
                            "poet_name": "M4N15H",
                            "websites": [{"url": f"https://site{i}.com", "description": f"Site {i}"} for i in range(7)],
                        },
                    )
                    self.assertEqual(r_put.status_code, 200)
                    prefs = r_put.json()["preferences"]
                    self.assertEqual(prefs["poet_name"], "M4N15H")
                    self.assertEqual(len(prefs["websites"]), 5)

    def test_v2v_t6_dry_vocal_cleaner_and_24x7_custom_fallback(self):
        import math
        import random
        import struct
        import wave
        from backend.services.voice_sample_cleaner import clean_voice_sample_dry
        from backend.voice_registry import resolve_voice_info

        sr = 16000
        dur = 4.0
        n_samples = int(sr * dur)
        rng = random.Random(42)
        pcm = bytearray()
        for i in range(n_samples):
            t = i / sr
            speech = 0.0 if t < 0.6 else 0.42 * math.sin(2 * math.pi * 175.0 * t)
            hum = 0.06 * math.sin(2 * math.pi * 50.0 * t)
            noise = rng.uniform(-0.025, 0.025)
            val = max(-1.0, min(1.0, speech + hum + noise))
            pcm.extend(struct.pack("<h", int(val * 32767)))

        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(bytes(pcm))

        cleaned = clean_voice_sample_dry(buf.getvalue(), ext=".wav", filename="sample.wav")
        self.assertGreater(len(cleaned["dry_mp3_bytes"]), 1500)
        self.assertIn("afftdn", cleaned["denoiser_used"].lower())
        self.assertGreater(cleaned["duration_sec"], 1.0)
        self.assertGreaterEqual(cleaned["estimated_pitch_offset"], -6)
        self.assertLessEqual(cleaned["estimated_pitch_offset"], 6)

        custom_meta = {
            "id": "custom_test_manish",
            "name": "Manish (My Voice)",
            "gender": "Male",
            "language": "Hindi",
            "locale": "hi-IN",
            "engine": "edge_tts",
            "synthesis_voice_id": "hi-IN-MadhurNeural",
            "fallback_voice_id": "hi-IN-MadhurNeural",
            "is_cloned": True,
            "is_custom_voice": True,
            "owner_scoped": True,
            "owner_hash": "hash123",
        }
        resolved = resolve_voice_info("custom_test_manish", extra_voices=[custom_meta])
        self.assertEqual(resolved["id"], "custom_test_manish")
        self.assertEqual(resolved["fallback_voice_id"], "hi-IN-MadhurNeural")


if __name__ == "__main__":
    unittest.main()
