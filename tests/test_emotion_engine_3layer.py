import io
import json
import math
import os
import struct
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from pydub import AudioSegment

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import main
from backend import tts_engine
from backend.emotion_engine import (
    EMOTION_EQ_FILTERS,
    analyze_phrase_human_affect,
    apply_emotion_dsp,
    apply_human_phrase_expression,
    compute_emotion_prosody,
    create_emotional_pause_segment,
    get_emotion_ffmpeg_profile,
    get_emotion_pause_timings,
    get_emotion_profile,
    resolve_emotion_key,
    shape_line_for_recitation_method,
    synthesize_human_breath,
)
from backend.poetry_voice_trainer import parse_poetic_meter_units
from backend.processor import parse_into_recitation_units
from backend.voice_profiles import DISTINCT_VOICE_ACOUSTIC_PROFILES
from backend.voice_registry import CURATED_POETIC_METADATA


def _make_harmonic_pcm_segment(duration_ms: int = 900, f0: float = 220.0) -> AudioSegment:
    """Builds a deterministic mono 44.1kHz multi-harmonic waveform for real FFmpeg DSP testing."""
    sr = 44100
    n_samples = int(sr * (duration_ms / 1000.0))
    buf = io.BytesIO()
    for i in range(n_samples):
        t = i / sr
        env = min(1.0, i / 400.0) * min(1.0, (n_samples - i) / 400.0)
        val = (
            0.48 * math.sin(2.0 * math.pi * f0 * t)
            + 0.28 * math.sin(2.0 * math.pi * (f0 * 2.5) * t)
            + 0.16 * math.sin(2.0 * math.pi * (f0 * 14.0) * t)
        ) * env
        sample = max(-32767, min(32767, int(val * 20000)))
        buf.write(struct.pack("<h", sample))
    return AudioSegment(
        data=buf.getvalue(),
        sample_width=2,
        frame_rate=sr,
        channels=1,
    )


class TestThreeLayerEmotionEngine(unittest.TestCase):
    def setUp(self) -> None:
        self._created_files: list[Path] = []
        tts_engine.invalidate_tts_audio_cache("test_setup")

    def tearDown(self) -> None:
        tts_engine.invalidate_tts_audio_cache("test_teardown")
        for p in self._created_files:
            try:
                p.unlink(missing_ok=True)
            except Exception:
                pass

    def test_01_no_ignored_mstts_express_as_tags_in_edge_tts_pipeline(self) -> None:
        """Edge-TTS hi-IN / ur-IN / ur-PK must never receive ignored <mstts:express-as> SSML tags (Azure Speech SSML only)."""
        import inspect
        edge_stream_src = inspect.getsource(tts_engine._collect_edge_tts_stream)
        edge_phrase_src = inspect.getsource(tts_engine.synthesize_phrase_edge_tts)
        self.assertNotIn("mstts:express-as", edge_stream_src)
        self.assertNotIn("mstts:express-as", edge_phrase_src)
        self.assertIn("volume_str", edge_phrase_src)

    def test_02_layer1_relative_prosody_presets_and_safe_clamps(self) -> None:
        """Layer 1 computes exact emotion deltas + clamps rate [-35,+20], pitch [-14,+10], vol [-15,+15]."""
        expected = {
            "neutral": ("+0%", "+0Hz", "+0%"),
            "dard": ("-14%", "-5Hz", "-6%"),
            "ishq": ("-10%", "-2Hz", "-4%"),
            "junoon": ("+8%", "+4Hz", "+8%"),
            "tanhai": ("-16%", "-3Hz", "-10%"),
            "ruhani": ("-12%", "-4Hz", "+0%"),
        }
        for em, (exp_r, exp_p, exp_v) in expected.items():
            res = compute_emotion_prosody(em, "balanced", is_misra_e_sani=False, base_rate=0, base_pitch=0, manual_speed=1.0, manual_pitch=0)
            self.assertEqual((res.rate_str, res.pitch_str, res.vol_str), (exp_r, exp_p, exp_v), f"Mismatch for {em}")

        # Legacy alias resolution
        self.assertEqual(resolve_emotion_key("sad"), "dard")
        self.assertEqual(resolve_emotion_key("romantic"), "ishq")
        self.assertEqual(resolve_emotion_key("angry"), "junoon")
        self.assertEqual(resolve_emotion_key("whispering"), "tanhai")
        self.assertEqual(resolve_emotion_key("calm"), "ruhani")

        # Misra-e-sani deceleration (-4%) on dard/tanhai vs closing volume boost (+4%) on junoon
        dard_l1 = compute_emotion_prosody("dard", "balanced", is_misra_e_sani=False, manual_speed=1.0, manual_pitch=0)
        dard_l2 = compute_emotion_prosody("dard", "balanced", is_misra_e_sani=True, manual_speed=1.0, manual_pitch=0)
        self.assertEqual(dard_l2.final_rate, dard_l1.final_rate - 4)

        junoon_l1 = compute_emotion_prosody("junoon", "balanced", is_misra_e_sani=False, manual_speed=1.0, manual_pitch=0)
        junoon_l2 = compute_emotion_prosody("junoon", "balanced", is_misra_e_sani=True, manual_speed=1.0, manual_pitch=0)
        self.assertGreater(junoon_l2.vol_pct, junoon_l1.vol_pct)

        # Safe upper/lower clamping bounds
        extreme_low = compute_emotion_prosody("tanhai", "expressive", is_misra_e_sani=True, base_rate=-18, base_pitch=-7, manual_speed=0.80, manual_pitch=-5, base_vol=-10)
        self.assertEqual(extreme_low.final_rate, -35)
        self.assertEqual(extreme_low.final_pitch, -14)
        self.assertEqual(extreme_low.vol_pct, -15)

        extreme_high = compute_emotion_prosody("junoon", "expressive", is_misra_e_sani=True, base_rate=10, base_pitch=5, manual_speed=1.25, manual_pitch=5, base_vol=10)
        self.assertEqual(extreme_high.final_rate, 20)
        self.assertEqual(extreme_high.final_pitch, 10)
        self.assertEqual(extreme_high.vol_pct, 15)

    def test_03_layer2_dynamic_pause_and_meter_sculpting(self) -> None:
        """Layer 2 assigns distinct caesura / misra / sher pauses and preserves couplet line splitting."""
        self.assertEqual(get_emotion_pause_timings("dard", "balanced"), (400, 1050, 1850))
        self.assertEqual(get_emotion_pause_timings("tanhai", "balanced"), (400, 1050, 1850))
        self.assertEqual(get_emotion_pause_timings("ishq", "balanced"), (300, 850, 1500))
        self.assertEqual(get_emotion_pause_timings("junoon", "balanced"), (200, 450, 900))
        self.assertEqual(get_emotion_pause_timings("ruhani", "balanced"), (350, 950, 1700))
        self.assertEqual(get_emotion_pause_timings("neutral", "balanced"), (300, 750, 1400))

        sher = "ख़ामोशी में भी, एक ग़ज़ल छुपी है,\nवक़्त की नब्ज़ पर, फ़रियाद लिखी है।\n\nतन्हाई में हम आज़माते रहे।"
        dard_units = parse_poetic_meter_units(sher, "ustad_salman", emotion_key="dard")
        junoon_units = parse_poetic_meter_units(sher, "ustad_salman", emotion_key="junoon")

        dard_pauses = {(u["pause_type"], u["duration_ms"]) for u in dard_units if u["type"] == "pause"}
        junoon_pauses = {(u["pause_type"], u["duration_ms"]) for u in junoon_units if u["type"] == "pause"}
        self.assertIn(("caesura", 400), dard_pauses)
        self.assertIn(("misra", 1050), dard_pauses)
        self.assertIn(("sher", 1850), dard_pauses)
        self.assertIn(("caesura", 200), junoon_pauses)
        self.assertIn(("misra", 450), junoon_pauses)
        self.assertIn(("sher", 900), junoon_pauses)

    def test_04_layer3_ffmpeg_emotion_chains_and_neutral_bypass(self) -> None:
        """Layer 3 applies exact FFmpeg DSP + loudnorm on non-neutral emotions and 100% bypasses neutral."""
        self.assertEqual(get_emotion_ffmpeg_profile("neutral"), "")
        self.assertIn("highshelf=f=5500:g=-3", get_emotion_ffmpeg_profile("dard"))
        self.assertIn("aecho=0.8:0.88:45:0.18", get_emotion_ffmpeg_profile("dard"))
        self.assertIn("highshelf=f=7000:g=1.5", get_emotion_ffmpeg_profile("ishq"))
        self.assertIn("equalizer=f=2600:t=q:w=1.4:g=3.5", get_emotion_ffmpeg_profile("junoon"))
        self.assertIn("highshelf=f=4500:g=-2.5", get_emotion_ffmpeg_profile("tanhai"))
        self.assertIn("aecho=0.8:0.85:70|110:0.22|0.14", get_emotion_ffmpeg_profile("ruhani"))

        base_seg = _make_harmonic_pcm_segment(duration_ms=900, f0=220.0)
        neutral_out = apply_emotion_dsp(base_seg, "neutral", "balanced", apply_loudnorm=True)
        self.assertEqual(base_seg.raw_data, neutral_out.raw_data, "neutral must bypass FFmpeg emotion DSP identically")

        dard_out = apply_emotion_dsp(base_seg, "dard", "balanced", apply_loudnorm=True)
        junoon_out = apply_emotion_dsp(base_seg, "junoon", "balanced", apply_loudnorm=True)
        self.assertGreater(len(dard_out), 850)
        self.assertGreater(len(junoon_out), 850)
        # Junoon's compression + stage punch vs Dard's -3dB highshelf roll-off & echo must yield distinct waveforms
        self.assertNotEqual(dard_out.raw_data[:4096], junoon_out.raw_data[:4096])

    def test_05_kavya_neutral_baseline_locked_and_emotions_work(self) -> None:
        """Kavya Lyric Soprano baseline (-9%, +4Hz) stays consistent & emotions stay inside +2Hz..+6Hz."""
        from backend.emotion_engine import compute_kavya_signature_prosody
        kavya_meta = CURATED_POETIC_METADATA["veena-kavya"]
        kavya_ac = DISTINCT_VOICE_ACOUSTIC_PROFILES["veena-kavya"]
        self.assertEqual(kavya_meta.get("rate_offset", 0), -9)
        self.assertEqual(kavya_meta.get("pitch_offset", 0), 4)
        self.assertIn("highpass=f=100", kavya_ac.get("eq_filter", ""))

        sher = "ज़ख़्म तो दिए तुमने, और हमने कोशिश भी की उसे भुलाने में,\nतुम भी क़ाबिल निकले मेरा आशियाना जलाने में।"
        kavya_neutral_units = parse_poetic_meter_units(sher, "veena-kavya", emotion_key="neutral")
        expected_neutral_units = parse_into_recitation_units(sher, is_auto_format=False)
        self.assertEqual(kavya_neutral_units, expected_neutral_units)

        # Stored metadata unchanged even after computing dard / junoon prosody & pause units
        kavya_dard_units = parse_poetic_meter_units(sher, "veena-kavya", emotion_key="dard")
        self.assertTrue(any(u.get("duration_ms") == 1050 for u in kavya_dard_units if u["type"] == "pause"))
        self.assertEqual(CURATED_POETIC_METADATA["veena-kavya"].get("rate_offset", 0), -9)
        self.assertEqual(CURATED_POETIC_METADATA["veena-kavya"].get("pitch_offset", 0), 4)
        for emo in ("neutral", "dard", "ishq", "junoon", "tanhai", "ruhani", "serious"):
            kp = compute_kavya_signature_prosody(emo, "balanced")
            self.assertGreaterEqual(kp.final_pitch, 2)
            self.assertLessEqual(kp.final_pitch, 6)

    def test_06_cache_key_invalidation_endpoint_telemetry_and_dard_vs_junoon_comparison(self) -> None:
        """
        Verifies:
        1. TTS audio cache key includes emotion_id (+ rate/pitch/voice/script).
        2. POST /api/tts/synthesize logs [EMOTION-ENGINE] telemetry & serves distinct audio per emotion.
        3. Side-by-side comparison of 2-line Hindi/Urdu sher in `dard` vs `junoon` confirms distinct
           rate/pitch/volume, duration, pause spacing, and acoustic texture.
        """
        k_neutral = tts_engine.compute_tts_cache_key("ग़ज़ल", "ustad_salman", "neutral", "balanced", 0.90, -2)
        k_dard = tts_engine.compute_tts_cache_key("ग़ज़ल", "ustad_salman", "dard", "balanced", 0.90, -2)
        k_junoon = tts_engine.compute_tts_cache_key("ग़ज़ल", "ustad_salman", "junoon", "balanced", 0.90, -2)
        k_expressive = tts_engine.compute_tts_cache_key("ग़ज़ल", "ustad_salman", "dard", "expressive", 0.90, -2)
        self.assertEqual(len({k_neutral, k_dard, k_junoon, k_expressive}), 4)

        sher = "ख़ामोशी में भी एक ग़ज़ल छुपी है,\nवक़्त की नब्ज़ पर फ़रियाद लिखी है।"
        captured_calls = []

        async def _mock_edge_tts(text, voice, rate_str="+0%", pitch_str="+0Hz", volume_str="+0%", **kwargs):
            # Vary synthetic duration cleanly with rate_str (slower rate -> longer phoneme duration)
            # and pitch_str (higher pitch -> higher fundamental frequency) to reflect realistic neural prosody.
            rate_val = int(rate_str.replace("%", ""))
            pitch_val = int(pitch_str.replace("Hz", ""))
            word_count = max(2, len(text.split()))
            dur_ms = int(round(word_count * 240 * (1.0 - (rate_val * 0.012))))
            f0 = max(120.0, 210.0 + pitch_val * 8.0)
            captured_calls.append({
                "text": text,
                "voice": voice,
                "rate_str": rate_str,
                "pitch_str": pitch_str,
                "volume_str": volume_str,
                "dur_ms": dur_ms,
            })
            return _make_harmonic_pcm_segment(duration_ms=dur_ms, f0=f0)

        client = TestClient(main.app)

        with patch("backend.tts_engine.synthesize_phrase_edge_tts", new=AsyncMock(side_effect=_mock_edge_tts)):
            stdout_buf = io.StringIO()
            with redirect_stdout(stdout_buf):
                res_dard = client.post("/api/tts/synthesize", json={
                    "script": sher,
                    "voice": "ustad_salman",
                    "emotion": "dard",
                    "emotion_intensity": "balanced",
                    "speed": 1.0,
                    "pitch": 0,
                    "soundscape_id": "none",
                    "add_ambient": False,
                })
                res_junoon = client.post("/api/tts/synthesize", json={
                    "script": sher,
                    "voice": "ustad_salman",
                    "emotion": "junoon",
                    "emotion_intensity": "balanced",
                    "speed": 1.0,
                    "pitch": 0,
                    "soundscape_id": "none",
                    "add_ambient": False,
                })

            logs = stdout_buf.getvalue()

        self.assertEqual(res_dard.status_code, 200, res_dard.text)
        self.assertEqual(res_junoon.status_code, 200, res_junoon.text)
        data_dard = res_dard.json()
        data_junoon = res_junoon.json()

        dard_file = tts_engine.OUTPUT_STATIC_DIR / data_dard["filename"]
        junoon_file = tts_engine.OUTPUT_STATIC_DIR / data_junoon["filename"]
        self._created_files.extend([dard_file, junoon_file])

        # Telemetry log verification
        self.assertIn("[EMOTION-ENGINE]", logs)
        self.assertIn('"emotion": "dard"', logs)
        self.assertIn('"emotion": "junoon"', logs)

        meta_dard = data_dard["playback_meta"]["emotion_profile"]
        meta_junoon = data_junoon["playback_meta"]["emotion_profile"]
        self.assertNotEqual(meta_dard["cache_key"], meta_junoon["cache_key"])
        self.assertEqual(meta_dard["final_rate"], "-28%")  # Salman base -14% + dard -14%
        self.assertEqual(meta_dard["final_pitch"], "-9Hz")  # Salman base -4Hz + dard -5Hz
        self.assertEqual(meta_dard["final_volume"], "-6%")
        self.assertEqual(meta_junoon["final_rate"], "-6%")  # Salman base -14% + junoon +8%
        self.assertEqual(meta_junoon["final_pitch"], "+0Hz") # Salman base -4Hz + junoon +4Hz
        self.assertEqual(meta_junoon["final_volume"], "+8%")

        # Dard duration must be noticeably longer than Junoon (both slower speech rate and 1050ms vs 450ms pauses)
        self.assertGreater(data_dard["duration_sec"], data_junoon["duration_sec"] + 0.8)

        # Acoustic difference verification on rendered MP3 files
        seg_dard = AudioSegment.from_file(dard_file, format="mp3")
        seg_junoon = AudioSegment.from_file(junoon_file, format="mp3")
        self.assertGreater(len(seg_dard), len(seg_junoon) + 800)
        self.assertNotEqual(seg_dard.dBFS, seg_junoon.dBFS)

        # Verify cache hit occurs when re-requesting identical params (and stops cleanly on invalidate)
        with patch("backend.tts_engine.synthesize_phrase_edge_tts", new=AsyncMock(side_effect=AssertionError("Should hit cache"))):
            res_dard_cached = client.post("/api/tts/synthesize", json={
                "script": sher,
                "voice": "ustad_salman",
                "emotion": "dard",
                "emotion_intensity": "balanced",
                "speed": 1.0,
                "pitch": 0,
                "soundscape_id": "none",
                "add_ambient": False,
            })
            self.assertEqual(res_dard_cached.status_code, 200)
            self.assertTrue(res_dard_cached.json()["playback_meta"].get("cache_hit"))

    def test_07_real_human_affect_breath_and_phrase_expression(self) -> None:
        """
        Verifies the human-emotion layer in emotion_engine.py:
        1. Semantic poetic affect & stanza crescendo/deepening shapes prosody dynamically.
        2. Rhetorical questions lift pitch vs declarative grief lines.
        3. Organic formant-shaped human breaths fill `misra`/`sher` pauses on non-neutral emotions
           with exact duration matching and stay cleanly quiet under rhythm VAD thresholds, while
           `neutral` and short `caesura` pauses remain 100% pure silence.
        4. Per-phrase micro-expression (`apply_human_phrase_expression`) is byte-identical no-op on `neutral`,
           creates softer dying-breath tail decay on `dard`/`tanhai` than sustained `junoon`, and preserves clarity.
        """
        import numpy as np

        # 1. Semantic cues & question lift
        aff_pain = analyze_phrase_human_affect("ज़ख़्म और आँसू में डूबी यह रात है।", "dard", is_misra_e_sani=True)
        self.assertIn("pain", aff_pain["detected_cues"])
        self.assertEqual(aff_pain["breath_style"], "heavy_sigh")
        self.assertLess(aff_pain["tail_decay_db"], -2.0)
        self.assertGreater(aff_pain["breathiness"], 0.015)

        q_pros = compute_emotion_prosody("dard", "balanced", is_misra_e_sani=True, text_hint="तुमने क्यों ज़ख़्म दिए मुझे?")
        d_pros = compute_emotion_prosody("dard", "balanced", is_misra_e_sani=True, text_hint="तुमने ज़ख़्म दिए मुझे।")
        self.assertGreater(q_pros.final_pitch, d_pros.final_pitch)

        # Stanza arc crescendo in junoon (opening stanza vs closing maqta climax)
        j_open = compute_emotion_prosody("junoon", "balanced", stanza_index=0, total_stanzas=3, text_hint="हम भी चलते रहे।")
        j_climax = compute_emotion_prosody("junoon", "balanced", stanza_index=2, total_stanzas=3, text_hint="अब क़यामत की आग जलेगी!")
        self.assertGreater(j_climax.vol_pct, j_open.vol_pct)
        self.assertGreater(j_climax.final_pitch, j_open.final_pitch)

        # 2. Internal breath punctuation shaping on unpunctuated long emotional lines (without dropping nuqta)
        long_dard = "तेरी यादें सताती हैं मगर हम ख़ामोश रहते हैं"
        shaped_long = shape_line_for_recitation_method(long_dard, "dard", is_misra_e_sani=False)
        self.assertIn("… मगर", shaped_long)
        self.assertIn("ख़ामोश", shaped_long)

        # 3. Organic breath synthesis & pause preservation
        neu_pause = create_emotional_pause_segment(1400, "neutral", "balanced", pause_type="sher")
        caesura_dard = create_emotional_pause_segment(400, "dard", "balanced", pause_type="caesura")
        self.assertEqual(neu_pause.max, 0)
        self.assertEqual(caesura_dard.max, 0)

        dard_sher_pause = create_emotional_pause_segment(1850, "dard", "balanced", pause_type="sher", phrase_hint="test_sher")
        junoon_misra_pause = create_emotional_pause_segment(450, "junoon", "balanced", pause_type="misra", phrase_hint="test_misra")
        self.assertEqual(len(dard_sher_pause), 1850)
        self.assertEqual(len(junoon_misra_pause), 450)
        self.assertGreater(dard_sher_pause.max, 50)
        self.assertGreater(junoon_misra_pause.max, 50)
        # Studio-calibrated breath stays soft enough not to corrupt speech VAD ratio (peak << 0.025 * 32767? Check RMS << speech)
        self.assertLess(dard_sher_pause.dBFS, -32.0)

        breath_sigh = synthesize_human_breath("heavy_sigh", duration_ms=280, seed_text="det")
        breath_sigh2 = synthesize_human_breath("heavy_sigh", duration_ms=280, seed_text="det")
        self.assertEqual(breath_sigh.raw_data, breath_sigh2.raw_data)

        # 4. Per-phrase micro-expression envelope (`neutral` bypassed cleanly vs `dard` tail fade vs `junoon` drive)
        phrase = _make_harmonic_pcm_segment(duration_ms=1400, f0=210.0)
        pad = AudioSegment.silent(duration=120, frame_rate=44100).set_channels(1)
        padded_phrase = pad + phrase + pad

        neu_expr = apply_human_phrase_expression(padded_phrase, "neutral", "balanced", is_misra_e_sani=True)
        self.assertEqual(neu_expr.raw_data, padded_phrase.raw_data)

        dard_expr = apply_human_phrase_expression(padded_phrase, "dard", "balanced", is_misra_e_sani=True, seed_text="ग़म")
        junoon_expr = apply_human_phrase_expression(padded_phrase, "junoon", "balanced", is_misra_e_sani=True, seed_text="आग")

        d_arr = np.array(dard_expr.get_array_of_samples(), dtype=np.float64)
        j_arr = np.array(junoon_expr.get_array_of_samples(), dtype=np.float64)
        # Closing vocal tail [1100ms:1420ms] inside active region must decay softer in dard than steady driven junoon
        tail_a, tail_b = int(44100 * 1.15), int(44100 * 1.45)
        dard_tail_rms = float(np.sqrt(np.mean(d_arr[tail_a:tail_b] ** 2)))
        junoon_tail_rms = float(np.sqrt(np.mean(j_arr[tail_a:tail_b] ** 2)))
        self.assertLess(dard_tail_rms, junoon_tail_rms * 0.90)


if __name__ == "__main__":
    unittest.main()
