"""
Verification suite for:
1. Elimination of all silent fallbacks to hi-IN-MadhurNeural
2. Five distinct, poetry-trained male personas (Ustad Salman, Mirza Asad, Madhur, Kabir, Dhruv Cloned)
3. Shared Shayarana Prosody & Talaffuz Training Layer (poetry_voice_trainer.py)
4. Beher breath-pause injection (300ms caesura, 750ms misra, 1400ms sher)
5. Per-voice FFmpeg vocal mastering chain + dry canonical sher audition + Dhruv Online/Offline health check
"""

from __future__ import annotations

import asyncio
import io
import math
import os
import re
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from pydub import AudioSegment

import backend.config  # Ensure config initializes first
import main
from backend import crikk_voices, phonetic_memory, poetry_voice_trainer, voice_cloner, voice_profiles, voice_registry


def _tone_segment(ms: int = 450, freq: float = 220.0, sr: int = 44100) -> AudioSegment:
    n_samples = int(sr * (ms / 1000.0))
    samples = [
        int(14000 * math.sin(2.0 * math.pi * freq * (i / sr)))
        for i in range(n_samples)
    ]
    pcm = struct.pack(f"<{n_samples}h", *samples)
    return AudioSegment(pcm, frame_rate=sr, sample_width=2, channels=1)


def _tone_mp3_bytes(ms: int = 400) -> bytes:
    buf = io.BytesIO()
    _tone_segment(ms=ms).export(buf, format="mp3", bitrate="128k")
    return buf.getvalue()


class TestMalePersonasAndTrainer(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(main.app)

    def test_five_distinct_male_personas_no_collisions(self) -> None:
        personas = poetry_voice_trainer.get_male_personas()
        by_id = {p["id"]: p for p in personas}
        expected_ids = ("ustad_salman", "mirza_asad", "pandit_madhur", "kabir_mehfil", "dhruv_cloned")
        for pid in expected_ids:
            self.assertIn(pid, by_id, msg=f"Missing male persona: {pid}")

        # Verify distinct neural voices and non-empty FFmpeg mastering EQ
        self.assertEqual(by_id["ustad_salman"]["engine_voice"], "ur-IN-SalmanNeural")
        self.assertEqual(by_id["mirza_asad"]["engine_voice"], "ur-PK-AsadNeural")
        self.assertEqual(by_id["pandit_madhur"]["engine_voice"], "hi-IN-MadhurNeural")
        self.assertEqual(by_id["kabir_mehfil"]["engine_voice"], "en-IN-PrabhatNeural")
        self.assertEqual(by_id["dhruv_cloned"]["engine_voice"], "XTTS-v2-Clone")

        self.assertEqual(by_id["ustad_salman"]["target_script"], "urdu")
        self.assertEqual(by_id["mirza_asad"]["target_script"], "urdu")
        self.assertEqual(by_id["pandit_madhur"]["target_script"], "devanagari")
        self.assertEqual(by_id["kabir_mehfil"]["target_script"], "hinglish")
        self.assertEqual(by_id["dhruv_cloned"]["target_script"], "devanagari")

        self.assertEqual(by_id["ustad_salman"]["rate"], "-14%")
        self.assertEqual(by_id["ustad_salman"]["pitch"], "-4Hz")
        self.assertEqual(by_id["mirza_asad"]["rate"], "-18%")
        self.assertEqual(by_id["mirza_asad"]["pitch"], "-7Hz")
        self.assertEqual(by_id["pandit_madhur"]["rate"], "-10%")
        self.assertEqual(by_id["pandit_madhur"]["pitch"], "-1Hz")
        self.assertEqual(by_id["kabir_mehfil"]["rate"], "-8%")
        self.assertEqual(by_id["kabir_mehfil"]["pitch"], "+3Hz")

        eqs = [by_id[pid]["eq_filter"] for pid in expected_ids]
        self.assertEqual(len(set(eqs)), 5, msg="Every male persona must have a unique FFmpeg EQ signature")
        for pid in expected_ids:
            self.assertTrue(by_id[pid]["timbre_label"])
            self.assertTrue(by_id[pid]["native_script_label"])

    def test_no_silent_fallback_to_madhur(self) -> None:
        # Unknown voice raises ValueError instead of falling back silently to Madhur
        with self.assertRaises(ValueError):
            voice_registry.resolve_voice_info("nonexistent_male_actor_xyz")

        # Dhruv reference clip is visible and Dhruv never maps to Madhur
        ref = crikk_voices.find_local_clone_reference("dhruv")
        self.assertIsNotNone(ref, msg="backend/voices/dhruv.mp3 must be resolved cleanly")
        dhruv_info = voice_registry.resolve_voice_info("dhruv_cloned")
        dhruv_legacy = voice_registry.resolve_voice_info("dhruv-indian-narrator")
        self.assertEqual(dhruv_info["synthesis_voice_id"], "XTTS-v2-Clone")
        self.assertEqual(dhruv_legacy["synthesis_voice_id"], "XTTS-v2-Clone")
        self.assertIsNone(dhruv_info.get("fallback_voice_id"))

        # Local Indic fallbacks no longer collapse Agastya / Svara male into Madhur
        self.assertEqual(
            voice_registry._LOCAL_INDIC_CLOUD_FALLBACKS["veena-agastya"]["synthesis_voice_id"],
            "ur-IN-SalmanNeural",
        )
        self.assertEqual(
            voice_registry._LOCAL_INDIC_CLOUD_FALLBACKS["svara-hi-male"]["synthesis_voice_id"],
            "ur-PK-AsadNeural",
        )

        # When Dhruv GPU/remote clone worker is offline, synthesis/audition runs cleanly in non-Madhur Cloud mode (NO 503 block & NEVER hi-IN-MadhurNeural!)
        fake_mp3 = _tone_mp3_bytes(350)
        mock_edge = AsyncMock(return_value=_tone_segment(400))

        class _FakeDhruvComm:
            def __init__(self, *args, **kwargs):
                self.voice = kwargs.get("voice") or (args[1] if len(args) > 1 else "")

            async def stream(self):
                assert self.voice == "ur-IN-SalmanNeural", f"Unexpected cloud fallback voice: {self.voice}"
                yield {"type": "audio", "data": fake_mp3}

        with (
            patch("backend.voice_cloner.is_coqui_xtts_available", return_value=False),
            patch.dict(os.environ, {"CLONE_WORKER_URL": "", "COLAB_TTS_URL": "", "XTTS_WORKER_URL": "", "RVC_WORKER_URL": ""}),
            patch("backend.tts_engine.synthesize_phrase_edge_tts", mock_edge),
            patch("backend.voice_registry.edge_tts.Communicate", _FakeDhruvComm),
        ):
            r_health = self.client.get("/api/voices/health?force=true")
            self.assertEqual(r_health.status_code, 200)
            self.assertEqual(r_health.json()["dhruv_cloned"]["status"], "Offline")

            r_syn = self.client.post(
                "/api/synthesize",
                json={"script": "ग़ज़ल सुनाओ।", "voice": "dhruv_cloned", "add_ambient": False},
            )
            self.assertEqual(r_syn.status_code, 200, msg=r_syn.text)
            syn_data = r_syn.json()
            self.assertTrue(syn_data["success"])
            self.assertEqual(syn_data["playback_meta"]["actual_voice"], "ur-IN-SalmanNeural")
            self.assertNotEqual(syn_data["playback_meta"]["actual_voice"], "hi-IN-MadhurNeural")
            self.assertIn("cloud_fallback:dhruv_cloned", syn_data["playback_meta"]["engine_used"])
            if syn_data.get("filename"):
                (backend.config.OUTPUT_STATIC_DIR / syn_data["filename"]).unlink(missing_ok=True)

            with tempfile.TemporaryDirectory() as tmpdir:
                orig_prev = voice_registry.PREVIEWS_DIR
                voice_registry.PREVIEWS_DIR = Path(tmpdir)
                try:
                    r_aud = self.client.get("/api/voices/sample-audition?voice_id=dhruv_cloned")
                    self.assertEqual(r_aud.status_code, 200, msg=r_aud.text)
                    self.assertIn("audio/mpeg", r_aud.headers.get("content-type", ""))
                finally:
                    voice_registry.PREVIEWS_DIR = orig_prev

    def test_prepare_text_for_voice_script_and_nuqta_alignment(self) -> None:
        line = "क़यामत की ख़ामोशी में एक ग़ज़ल सुनाऊँ, इश्क़ और वक़्त की फ़रियाद"

        salman_txt, salman_meta = poetry_voice_trainer.prepare_text_for_voice(line, "ustad_salman", apply_memory=False)
        asad_txt, _ = poetry_voice_trainer.prepare_text_for_voice(line, "mirza_asad", apply_memory=False)
        self.assertEqual(salman_meta["target_script"], "urdu")
        self.assertFalse(re.search(r"[\u0900-\u097FA-Za-z]", salman_txt), msg=f"Salman leaked non-Urdu: {salman_txt!r}")
        self.assertFalse(re.search(r"[\u0900-\u097FA-Za-z]", asad_txt), msg=f"Asad leaked non-Urdu: {asad_txt!r}")
        for ur_word in ("غزل", "وقت", "عشق", "خاموشی"):
            self.assertIn(ur_word, salman_txt, msg=f"Missing Urdu word {ur_word!r} in {salman_txt!r}")

        madhur_txt, madhur_meta = poetry_voice_trainer.prepare_text_for_voice(
            "waqt aur khamoshi mein ek ghazal, fariyaad aur ishq",
            "pandit_madhur",
            apply_memory=False,
        )
        self.assertEqual(madhur_meta["target_script"], "devanagari")
        self.assertTrue(re.search(r"([\u0958-\u095F]|\u093C)", madhur_txt), msg=f"Nuqtas missing in Madhur text: {madhur_txt!r}")
        for expected_w in ("ख़ामोशी", "ग़ज़ल", "फ़रियाद", "इश्क़"):
            self.assertIn(expected_w, madhur_txt)

        kabir_txt, kabir_meta = poetry_voice_trainer.prepare_text_for_voice(line, "kabir_mehfil", apply_memory=False)
        self.assertEqual(kabir_meta["target_script"], "hinglish")
        self.assertTrue(re.search(r"[a-zA-Z]", kabir_txt))
        self.assertFalse(re.search(r"[\u0900-\u097F\u0600-\u06FF]", kabir_txt), msg=f"Kabir leaked non-Latin: {kabir_txt!r}")

        # Verify Pronunciation Memory works in pre/post alignment (Devanagari + Urdu)
        with tempfile.TemporaryDirectory() as tmpdir:
            mem_file = Path(tmpdir) / "pronunciation_memory.json"
            orig_file = phonetic_memory.MEMORY_FILE
            phonetic_memory.MEMORY_FILE = mem_file
            phonetic_memory._MEMORY_CACHE = None
            try:
                phonetic_memory.save_memory_rule("कदम", "क़दम्", rule_note="test nuqta", voice_locale="hi-IN")
                out_hi, meta_hi = poetry_voice_trainer.prepare_text_for_voice("तेरे कदम की आहट", "pandit_madhur", apply_memory=True)
                self.assertIn("क़दम", out_hi)
                self.assertGreaterEqual(len(meta_hi["memory_applied"]), 1)

                out_ur, _ = poetry_voice_trainer.prepare_text_for_voice("तेरे कदम की आहट", "ustad_salman", apply_memory=True)
                self.assertIn("قدم", out_ur)
            finally:
                phonetic_memory.MEMORY_FILE = orig_file
                phonetic_memory._MEMORY_CACHE = None

    def test_poetic_meter_beher_breath_pause_injection(self) -> None:
        poem = (
            "क़यामत की ख़ामोशी में, एक ग़ज़ल सुनाऊँ\n"
            "दर्द का आईना — हर लफ़्ज़ में उतार लाऊँ।\n\n"
            "इश्क़ की मंज़िल पर फ़रियाद लिख जाऊँ।"
        )
        units = poetry_voice_trainer.parse_poetic_meter_units(poem, "mirza_asad")
        pauses = [u for u in units if u.get("type") == "pause"]
        pause_map = [(p["pause_type"], p["duration_ms"]) for p in pauses]
        self.assertIn(("caesura", 300), pause_map)
        self.assertIn(("misra", 750), pause_map)
        self.assertIn(("sher", 1400), pause_map)

    def test_ffmpeg_mastering_differs_across_all_5_male_personas(self) -> None:
        tone = _tone_segment(ms=500, freq=210.0)
        outputs = {}
        for pid in ("ustad_salman", "mirza_asad", "pandit_madhur", "kabir_mehfil", "dhruv_cloned"):
            out_seg = poetry_voice_trainer.apply_persona_mastering(tone, pid)
            outputs[pid] = out_seg
            self.assertGreater(len(out_seg), 300)

        # Mirza Asad includes slight clean atempo=0.9535 + chest EQ
        self.assertGreater(len(outputs["mirza_asad"]), len(outputs["pandit_madhur"]))
        # Acoustic signatures must produce distinct sample byte buffers across personas
        byte_hashes = {pid: hash(seg.raw_data[:4000]) for pid, seg in outputs.items()}
        self.assertEqual(len(set(byte_hashes.values())), 5)

    def test_canonical_sher_audition_and_health_endpoints(self) -> None:
        h_resp = self.client.get("/api/voices/health")
        self.assertEqual(h_resp.status_code, 200, msg=h_resp.text)
        h_data = h_resp.json()
        self.assertIn(h_data["dhruv_cloned"]["status"], ("Online", "Offline"))
        self.assertEqual(len(h_data["personas"]), 5)

        cat = asyncio.run(voice_registry.fetch_and_merge_voices())
        raw_ids = [v["id"] for v in cat["voices"]]
        self.assertEqual(len(raw_ids), len(set(raw_ids)), msg=f"Duplicate voice IDs in catalog: {raw_ids}")
        visible_ids = set(raw_ids)
        for pid in ("ustad_salman", "mirza_asad", "pandit_madhur", "kabir_mehfil", "dhruv_cloned"):
            self.assertIn(pid, visible_ids)
        # Raw twin IDs must not show duplicate cards next to the 5 flagship personas
        for twin_id in ("hi-IN-MadhurNeural", "ur-IN-SalmanNeural", "dhruv-indian-narrator"):
            self.assertNotIn(twin_id, visible_ids)

        v_resp = self.client.get("/api/voices")
        self.assertEqual(v_resp.status_code, 200)
        api_ids = [v["id"] for v in v_resp.json().get("voices", [])]
        self.assertEqual(len(api_ids), len(set(api_ids)), msg=f"Duplicate voice IDs in /api/voices: {api_ids}")

        fake_mp3 = _tone_mp3_bytes(350)
        called_voices = []

        class _FakeComm:
            def __init__(self, *args, **kwargs):
                called_voices.append(kwargs.get("voice") or (args[1] if len(args) > 1 else ""))

            async def stream(self):
                yield {"type": "audio", "data": fake_mp3}

        with tempfile.TemporaryDirectory() as tmpdir:
            orig_prev = voice_registry.PREVIEWS_DIR
            voice_registry.PREVIEWS_DIR = Path(tmpdir)
            try:
                with patch("backend.voice_registry.edge_tts.Communicate", _FakeComm):
                    expected_actors = {
                        "ustad_salman": "ur-IN-SalmanNeural",
                        "mirza_asad": "ur-PK-AsadNeural",
                        "pandit_madhur": "hi-IN-MadhurNeural",
                        "kabir_mehfil": "en-IN-PrabhatNeural",
                    }
                    for pid, actor in expected_actors.items():
                        before_len = len(called_voices)
                        res = self.client.get(f"/api/voices/sample-audition?voice_id={pid}")
                        self.assertEqual(res.status_code, 200, msg=f"{pid}: {res.text}")
                        self.assertIn("audio/mpeg", res.headers.get("content-type", ""))
                        seg_calls = called_voices[before_len:]
                        self.assertTrue(all(v == actor for v in seg_calls), msg=f"{pid} called unexpected voices: {seg_calls}")
            finally:
                voice_registry.PREVIEWS_DIR = orig_prev

    def test_frontend_voice_character_card_hooks_present(self) -> None:
        html_txt = (backend.config.STATIC_DIR / "index.html").read_text(encoding="utf-8")
        js_txt = (backend.config.STATIC_DIR / "app.js").read_text(encoding="utf-8")
        self.assertIn("voiceCardsList", html_txt)
        self.assertIn("auditionVoiceCharacterSample", js_txt)
        self.assertIn("timbreLabel", js_txt)
        self.assertIn("scriptEngineLabel", js_txt)
        self.assertIn("data-worker-status", js_txt)


if __name__ == "__main__":
    unittest.main()
