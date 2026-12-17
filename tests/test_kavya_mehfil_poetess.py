"""
Verification suite for `backend/kavya_profile.py`, `kavya-mehfil-poetess` registry/cache,
`backend/processor.py` integration, and end-to-end POST /api/sample & POST /api/synthesize
rendering for Clear Indian Soprano voice tone only (no bansuri_flute/-4.5dB override,
no KAVYA_TALAFFUZ_MAP word overrides), while keeping locked `veena-kavya` untouched.
"""

from __future__ import annotations

import asyncio
import json
import math
import struct
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydub import AudioSegment

import backend.config  # Ensure config initializes first
import main
from backend import kavya_profile, processor, soundscapes, tts_engine, voice_registry

VIDEO_1_SIX_COUPLET_SHAYARI = (
    "गुज़ारिशों से कहाँ वक़्त हाथ आता है,\n"
    "फिसल जाए, तो बस राख ही छोड़ जाता है।\n\n"
    "यादों की परछाइयाँ बस रह जाती हैं,\n"
    "जो बीत गया, वो पल फिर कहाँ आता है?\n\n"
    "जुनून-ए-जवानी में जो खोए रहते हैं,\n"
    "उनका ज़िक्र भी महफ़िलों में नहीं आता है।\n\n"
    "आज के वक़्त की नब्ज़ जो समझता है,\n"
    "कल वो ही तारीख़ बनाता है।\n\n"
    "सजदा करो रब को या मोहताज की ख़िदमत,\n"
    "सुकून दोनों में एक ही पाया जाता है।\n\n"
    "बदल कर देखा ख़ुद को जब मैंने,\n"
    "एहसास अंदर का वही नज़र आता है।"
)


def _tone_segment(ms: int = 550, freq: float = 218.0, sr: int = 44100) -> AudioSegment:
    n_samples = int(sr * (ms / 1000.0))
    samples = [
        int(12000 * math.sin(2.0 * math.pi * freq * (i / sr)))
        for i in range(n_samples)
    ]
    pcm = struct.pack(f"<{n_samples}h", *samples)
    return AudioSegment(pcm, frame_rate=sr, sample_width=2, channels=1)


class TestKavyaMehfilPoetessIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(main.app)

    def test_kavya_profile_constants_talaffuz_and_actor_lock(self) -> None:
        p = kavya_profile.KAVYA_PROFILE
        self.assertEqual(p.base_rate, -5)
        self.assertEqual(p.base_pitch, 3)
        self.assertEqual(p.base_volume, 2)
        self.assertEqual(p.base_volume_str, "+2%")
        self.assertEqual(p.misra_ula_pitch_lift, 2)
        self.assertEqual(p.misra_sani_pitch_drop, -1)
        self.assertEqual(p.inter_line_pause_ms, 650)
        self.assertEqual(p.inter_couplet_pause_ms, 1400)
        self.assertEqual(p.room_tail_preserve_ms, 95)
        self.assertEqual(p.target_lufs, -16.0)
        self.assertEqual(p.post_eq_gain_db, 0.2)
        self.assertFalse(hasattr(p, "default_soundscape_id"))
        self.assertFalse(hasattr(p, "default_bgm_volume_pct"))
        self.assertFalse(hasattr(p, "bgm_duck_db"))
        self.assertEqual(
            p.soprano_eq_filter,
            "highpass=f=115,equalizer=f=220:t=q:w=1.2:g=-1.5,"
            "equalizer=f=3200:t=q:w=1.3:g=2.2,treble=g=3.0:f=6200,alimiter=limit=0.92",
        )

        # Single-timbre priority chain (hi-IN-KavyaNeural -> hi-IN-AartiNeural -> hi-IN-SwaraNeural)
        self.assertEqual(
            p.actor_priority,
            ("hi-IN-KavyaNeural", "hi-IN-AartiNeural", "hi-IN-SwaraNeural"),
        )
        self.assertEqual(
            kavya_profile.resolve_kavya_single_actor(["hi-IN-KavyaNeural", "hi-IN-AartiNeural", "hi-IN-SwaraNeural"]),
            "hi-IN-KavyaNeural",
        )
        self.assertEqual(
            kavya_profile.resolve_kavya_single_actor([
                "en-IN-VeenaNeural",
                "hi-IN-KavyaMultilingualNeural",
                "hi-IN-SwaraNeural",
                "hi-IN-AartiNeural",
            ]),
            "hi-IN-AartiNeural",
        )
        self.assertEqual(
            kavya_profile.resolve_kavya_single_actor(["en-IN-VeenaNeural", "hi-IN-SwaraNeural"]),
            "hi-IN-SwaraNeural",
        )
        fb_only = kavya_profile.resolve_kavya_single_actor(["en-IN-VeenaNeural", "hi-IN-AartiMultilingualNeural"])
        self.assertNotIn("en-IN", fb_only)
        self.assertNotIn("Multilingual", fb_only)

        # All 7 custom word rewrites removed — input poetry words stay unmodified
        self.assertEqual(kavya_profile.KAVYA_TALAFFUZ_MAP, {})
        for raw_w in ("मोहताज", "एहसास", "वक़्त", "नब्ज़", "तारीख़", "ख़िदमत", "महफ़िलों"):
            self.assertEqual(kavya_profile.apply_kavya_talaffuz(raw_w), raw_w)

    def test_voice_registry_and_voices_cache_no_en_in_veena(self) -> None:
        meta = voice_registry.resolve_voice_info("kavya-mehfil-poetess")
        self.assertEqual(meta["id"], "kavya-mehfil-poetess")
        self.assertEqual(meta["rate_offset"], -5)
        self.assertEqual(meta["pitch_offset"], 3)
        self.assertEqual(meta["volume"], "+2%")
        self.assertEqual(meta["base_volume"], 2)
        self.assertEqual(meta["misra_pause_ms"], 650)
        self.assertEqual(meta["sher_pause_ms"], 1400)
        self.assertEqual(meta["room_tail_preserve_ms"], 95)
        self.assertEqual(meta["post_eq_gain_db"], 0.2)
        self.assertNotIn("default_soundscape_id", meta)
        self.assertNotIn("default_bgm_volume_pct", meta)
        self.assertNotIn("bgm_duck_db", meta)
        self.assertEqual(meta["preferred_actors"], ["hi-IN-KavyaNeural", "hi-IN-AartiNeural", "hi-IN-SwaraNeural"])
        self.assertNotIn("en-IN-VeenaNeural", meta["synthesis_voice_id"])
        self.assertNotIn("Multilingual", meta["synthesis_voice_id"])
        self.assertTrue(str(meta["synthesis_voice_id"]).startswith("hi-IN-"))

        # Owner-locked veena-kavya preserves Soprano preset & lock
        locked_kavya = voice_registry.resolve_voice_info("kavya")
        self.assertEqual(locked_kavya["id"], "veena-kavya")
        self.assertEqual(locked_kavya["rate_offset"], -9)
        self.assertEqual(locked_kavya["pitch_offset"], 4)

        cache_path = backend.config.DATA_DIR / "voices_cache.json"
        cache_json = json.loads(cache_path.read_text(encoding="utf-8"))
        raw_cache_dump = json.dumps(cache_json, ensure_ascii=False)
        self.assertNotIn("en-IN-VeenaNeural", raw_cache_dump)
        by_id = {v["id"]: v for v in cache_json.get("voices", [])}
        self.assertIn("kavya-mehfil-poetess", by_id)
        self.assertIn("veena-kavya", by_id)
        self.assertEqual(by_id["kavya-mehfil-poetess"]["synthesis_voice_id"], "hi-IN-SwaraNeural")
        self.assertNotIn("Multilingual", by_id["kavya-mehfil-poetess"]["synthesis_voice_id"])
        self.assertNotIn("default_soundscape_id", by_id["kavya-mehfil-poetess"])
        self.assertNotIn("bgm_duck_db", by_id["kavya-mehfil-poetess"])

        # fetch_and_merge_voices picks hi-IN-KavyaNeural first and rejects Multilingual/en-IN
        fake_upstream = [
            {"ShortName": "hi-IN-KavyaMultilingualNeural", "Gender": "Female", "Locale": "hi-IN"},
            {"ShortName": "hi-IN-KavyaNeural", "Gender": "Female", "Locale": "hi-IN"},
            {"ShortName": "hi-IN-AartiNeural", "Gender": "Female", "Locale": "hi-IN"},
            {"ShortName": "hi-IN-SwaraNeural", "Gender": "Female", "Locale": "hi-IN"},
            {"ShortName": "en-IN-VeenaNeural", "Gender": "Female", "Locale": "en-IN"},
        ]
        with patch("backend.voice_registry.edge_tts.list_voices", return_value=fake_upstream):
            merged = asyncio.run(voice_registry.fetch_and_merge_voices())
        merged_by_id = {v["id"]: v for v in merged["voices"]}
        self.assertNotIn("en-IN-VeenaNeural", merged_by_id)
        self.assertEqual(merged_by_id["kavya-mehfil-poetess"]["synthesis_voice_id"], "hi-IN-KavyaNeural")

    def test_processor_sample_and_synthesize_6_couplet_kavya_mehfil(self) -> None:
        captured_calls = []

        async def _fake_edge_tts(text, voice, rate_str="+0%", pitch_str="+0Hz", volume_str="+0%", **kwargs):
            captured_calls.append({
                "text": text,
                "voice": voice,
                "rate_str": rate_str,
                "pitch_str": pitch_str,
                "volume_str": volume_str,
            })
            return _tone_segment(ms=480, freq=218.0)

        # Ensure clean processor plan + bansuri soundscape asset present
        sc_ids = {s["id"] for s in soundscapes.get_available_soundscapes()}
        self.assertIn("bansuri_flute", sc_ids)
        self.assertTrue((backend.config.BASE_DIR / "assets" / "bgm" / "bansuri_flute.mp3").is_file())

        tts_engine.invalidate_tts_audio_cache("kavya_mehfil_unit_test")
        created_files = []
        try:
            with patch("backend.tts_engine.synthesize_phrase_edge_tts", side_effect=_fake_edge_tts):
                for endpoint in ("/api/sample", "/api/synthesize"):
                    before = len(captured_calls)
                    res = self.client.post(
                        endpoint,
                        json={
                            "script": VIDEO_1_SIX_COUPLET_SHAYARI,
                            "voice": "kavya-mehfil-poetess",
                            "bypass_cache": True,
                        },
                    )
                    self.assertEqual(res.status_code, 200, msg=f"{endpoint}: {res.text}")
                    data = res.json()
                    if data.get("filename"):
                        created_files.append(backend.config.OUTPUT_STATIC_DIR / data["filename"])

                    run_calls = captured_calls[before:]
                    # 6 couplets = 12 misras intact (comma inside misra NEVER splits TTS call!)
                    self.assertEqual(len(run_calls), 12, msg=f"Expected 12 intact misras on {endpoint}, got {len(run_calls)}")
                    self.assertEqual({c["voice"] for c in run_calls}, {"hi-IN-SwaraNeural"})
                    self.assertEqual({c["rate_str"] for c in run_calls}, {"-5%"})
                    self.assertEqual({c["volume_str"] for c in run_calls}, {"+2%"})

                    # Alternating Clear Soprano couplet pitch contour: misra-e-ula = +5Hz, misra-e-sani = +2Hz
                    for idx, c in enumerate(run_calls):
                        expected_pitch = "+2Hz" if (idx % 2 == 1) else "+5Hz"
                        self.assertEqual(c["pitch_str"], expected_pitch, msg=f"Line {idx+1} pitch mismatch: {c}")

                    joined_spoken = "\n".join(c["text"] for c in run_calls)
                    for orig_w in ("मोहताज", "एहसास", "वक़्त", "नब्ज़", "तारीख़", "ख़िदमत", "महफ़िलों"):
                        self.assertIn(orig_w, joined_spoken)
                    for mutated_w in ("मोह्ताज", "एह्सास", "वक़्त्", "नब्ज़्", "तारीख़्", "ख़िद्मत", "मेह्फ़िलों"):
                        self.assertNotIn(mutated_w, joined_spoken)
                    # Short opening commas softened cleanly for TTS while misra stays intact and display retains punctuation
                    self.assertIn("फिसल जाए तो बस राख ही छोड़ जाता है।", run_calls[1]["text"])
                    self.assertIn("जो बीत गया वो पल फिर कहाँ आता है?", run_calls[3]["text"])

                    pm = data["playback_meta"]
                    self.assertEqual(pm["voice_id"], "kavya-mehfil-poetess")
                    self.assertEqual(pm["emotion_profile"]["ffmpeg_profile"], "kavya_soprano_lufs16_eq")
                    self.assertEqual(pm["emotion_profile"]["final_rate"], "-5%")
                    self.assertEqual(pm["emotion_profile"]["final_pitch"], "+3Hz")
                    self.assertEqual(pm["emotion_profile"]["final_volume"], "+2%")
                    self.assertEqual(pm["emotion_profile"]["pauses_ms"], {"caesura": 350, "misra": 650, "sher": 1400})
                    self.assertEqual(pm["flow_plan"]["talaffuz_fixes"], [])
                    self.assertIn("फिसल जाए, तो बस राख ही छोड़ जाता है।", pm["talaffuz_tutor"]["final_text"])
                    # Normal studio soundscape default & ducking (-17.0 dB), NOT forced bansuri_flute @ -4.5 dB
                    self.assertEqual(pm["bgm_mixing"]["soundscape_id"], "khamoshi")
                    self.assertEqual(pm["bgm_mixing"]["bgm_volume_pct"], 45.0)
                    self.assertEqual(pm["bgm_mixing"]["ducking_attenuation_db"], -17.0)

                # Explicit soundscape="none" yields pure dry Clear Soprano voice tone with zero music
                dry_res = self.client.post(
                    "/api/synthesize",
                    json={
                        "script": VIDEO_1_SIX_COUPLET_SHAYARI,
                        "voice": "kavya-mehfil-poetess",
                        "soundscape_id": "none",
                        "bypass_cache": True,
                    },
                )
                self.assertEqual(dry_res.status_code, 200, msg=dry_res.text)
                dry_data = dry_res.json()
                if dry_data.get("filename"):
                    created_files.append(backend.config.OUTPUT_STATIC_DIR / dry_data["filename"])
                self.assertEqual(dry_data["playback_meta"]["bgm_mixing"]["soundscape_id"], "none")
        finally:
            for fp in created_files:
                fp.unlink(missing_ok=True)

    def test_cadence_smoothing_and_gap_compression(self) -> None:
        from pydub.silence import detect_nonsilent

        slow_line = "गुज़ारिशों से कहाँ वक़्त हाथ आता है,"  # 14 syl -> ~5.6 syl/s @ 2500ms speech + 480ms hole
        fast_line = "सजदा करो रब को या मोहताज की ख़िदमत,"  # 18 syl -> ~8.0 syl/s @ 2250ms speech
        slow_seg = _tone_segment(ms=1100, freq=260.0) + AudioSegment.silent(duration=480, frame_rate=44100).set_channels(1) + _tone_segment(ms=1400, freq=260.0)
        fast_seg = _tone_segment(ms=2250, freq=260.0)

        out = kavya_profile.equalize_kavya_segments_cadence([(slow_seg, slow_line), (fast_seg, fast_line)])
        self.assertEqual(len(out), 2)

        ns0 = detect_nonsilent(out[0], min_silence_len=70, silence_thresh=-45)
        gaps0 = [ns0[j][0] - ns0[j - 1][1] for j in range(1, len(ns0))] if len(ns0) > 1 else []
        self.assertTrue(all(g <= 215 for g in gaps0), msg=f"Oversized internal gap remained: {gaps0}")

        sp0 = sum(e - s for s, e in ns0) / 1000.0
        ns1 = detect_nonsilent(out[1], min_silence_len=70, silence_thresh=-45)
        sp1 = sum(e - s for s, e in ns1) / 1000.0
        sps0 = kavya_profile.count_hindi_spoken_syllables(slow_line) / sp0
        sps1 = kavya_profile.count_hindi_spoken_syllables(fast_line) / sp1
        self.assertLess(abs(sps0 - sps1), 0.75, msg=f"Expected smoothed cadence convergence, got {sps0:.2f} vs {sps1:.2f}")


if __name__ == "__main__":
    unittest.main()
