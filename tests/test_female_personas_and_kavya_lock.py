"""
Verification suite for:
1. Strict preservation of Kavya (veena-kavya) — zero modifications to ID, rate, pitch, EQ, compiler, or output text/audio
2. Four distinct, poetry-trained female personas alongside Kavya (Begum Gul, Uzma, Swara, Meera)
3. Elimination of all silent fallbacks to hi-IN-SwaraNeural for non-Kavya female voices
4. Shared Shayarana Prosody & Talaffuz Training Layer + Beher breath pauses (300/750/1400ms)
5. Distinct FFmpeg mastering EQ chains + dry canonical sher audition + Female Voice Character Cards UI hooks
"""

from __future__ import annotations

import asyncio
import hashlib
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
from backend import phonetic_memory, phonetic_trainer, poetry_voice_trainer, reader_accent, voice_cloner, voice_profiles, voice_registry

KAVYA_SAMPLE_LINE = "क़यामत की ख़ामोशी में एक ग़ज़ल सुनाऊँ, इश्क़ की मंज़िल पर फ़रियाद लिख जाऊँ।"
KAVYA_BASELINE_HASH = "a622ac456b21b1e9"


def _tone_segment(ms: int = 450, freq: float = 240.0, sr: int = 44100) -> AudioSegment:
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


class TestFemalePersonasAndKavyaLock(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(main.app)

    def test_four_distinct_female_personas_no_collisions(self) -> None:
        personas = poetry_voice_trainer.get_female_personas()
        by_id = {p["id"]: p for p in personas}
        expected_ids = ("begum_gul", "uzma_dehlavi", "devi_swara", "meera_raat")
        for pid in expected_ids:
            self.assertIn(pid, by_id, msg=f"Missing female persona: {pid}")

        # Verify distinct neural voices and script pipelines
        self.assertEqual(by_id["begum_gul"]["engine_voice"], "ur-IN-GulNeural")
        self.assertEqual(by_id["uzma_dehlavi"]["engine_voice"], "ur-PK-UzmaNeural")
        self.assertEqual(by_id["devi_swara"]["engine_voice"], "hi-IN-SwaraNeural")
        self.assertEqual(by_id["meera_raat"]["engine_voice"], "en-IN-NeerjaNeural")

        self.assertEqual(by_id["begum_gul"]["target_script"], "urdu")
        self.assertEqual(by_id["uzma_dehlavi"]["target_script"], "urdu")
        self.assertEqual(by_id["devi_swara"]["target_script"], "devanagari")
        self.assertEqual(by_id["meera_raat"]["target_script"], "hinglish")

        # Verify exact prosody specs
        self.assertEqual(by_id["begum_gul"]["rate"], "-14%")
        self.assertEqual(by_id["begum_gul"]["pitch"], "-3Hz")
        self.assertEqual(by_id["uzma_dehlavi"]["rate"], "-17%")
        self.assertEqual(by_id["uzma_dehlavi"]["pitch"], "-5Hz")
        self.assertEqual(by_id["devi_swara"]["rate"], "-11%")
        self.assertEqual(by_id["devi_swara"]["pitch"], "-1Hz")
        self.assertEqual(by_id["meera_raat"]["rate"], "-9%")
        self.assertEqual(by_id["meera_raat"]["pitch"], "+2Hz")

        # Unique EQ filter per persona (non-empty) and distinct from Kavya's empty filter
        eqs = [by_id[pid]["eq_filter"] for pid in expected_ids]
        self.assertEqual(len(set(eqs)), 4, msg="Every non-Kavya female persona must have a unique FFmpeg EQ signature")
        for pid in expected_ids:
            self.assertTrue(by_id[pid]["eq_filter"])
            self.assertTrue(by_id[pid]["timbre_label"])
            self.assertTrue(by_id[pid]["native_script_label"])

    def test_kavya_strictly_untouched_regression(self) -> None:
        kavya_curated = voice_registry.CURATED_POETIC_METADATA["veena-kavya"]
        self.assertEqual(kavya_curated["engine"], "local_veena")
        self.assertEqual(kavya_curated["synthesis_voice_id"], "kavya")
        self.assertEqual(kavya_curated["fallback_voice_id"], "hi-IN-SwaraNeural")
        self.assertEqual(kavya_curated["compiler"], "indic_veena")
        self.assertEqual(kavya_curated["rate_offset"], 0)
        self.assertEqual(kavya_curated["pitch_offset"], 0)
        self.assertEqual(kavya_curated["waqfa_scale"], 1.00)

        # Alias "kavya" resolves directly to locked "veena-kavya"
        resolved_kavya = voice_registry.resolve_voice_info("kavya")
        resolved_veena = voice_registry.resolve_voice_info("veena-kavya")
        self.assertEqual(resolved_kavya["id"], "veena-kavya")
        self.assertEqual(resolved_veena["id"], "veena-kavya")
        self.assertEqual(resolved_veena["rate_offset"], 0)
        self.assertEqual(resolved_veena["pitch_offset"], 0)

        # Acoustic profile for Kavya stays zeroed/empty (never polluted by devi_swara)
        kavya_prof = voice_profiles.get_voice_acoustic_profile("veena-kavya")
        self.assertEqual(kavya_prof["rate_offset"], 0)
        self.assertEqual(kavya_prof["pitch_offset"], 0)
        self.assertEqual(kavya_prof["waqfa_scale"], 1.00)
        self.assertEqual(kavya_prof["eq_filter"], "")

        # Guard predicate is True ONLY for Kavya
        self.assertTrue(poetry_voice_trainer.is_kavya_persona("veena-kavya"))
        self.assertTrue(poetry_voice_trainer.is_kavya_persona("kavya"))
        self.assertTrue(poetry_voice_trainer.is_kavya_persona({"id": "veena-kavya", "engine": "local_veena", "synthesis_voice_id": "kavya"}))
        self.assertFalse(poetry_voice_trainer.is_kavya_persona("devi_swara"))
        self.assertFalse(poetry_voice_trainer.is_kavya_persona("begum_gul"))
        self.assertFalse(poetry_voice_trainer.is_kavya_persona("uzma_dehlavi"))
        self.assertFalse(poetry_voice_trainer.is_kavya_persona("meera_raat"))

        # Prepared text & hash for Kavya match pre-change baseline bit-for-bit
        txt_trainer, meta_trainer = poetry_voice_trainer.prepare_text_for_voice(
            KAVYA_SAMPLE_LINE,
            "veena-kavya",
            apply_memory=False,
        )
        txt_legacy, _ = reader_accent.prepare_professional_reading(
            KAVYA_SAMPLE_LINE,
            resolved_veena,
        )
        self.assertEqual(txt_trainer, txt_legacy)
        self.assertTrue(meta_trainer.get("kavya_locked"))
        actual_hash = hashlib.sha256(txt_trainer.encode("utf-8")).hexdigest()[:16]
        self.assertEqual(actual_hash, KAVYA_BASELINE_HASH, msg=f"Kavya baseline changed: {txt_trainer!r} ({actual_hash})")

        # Kavya Cloud fallback audio/DSP chain passes untouched AudioSegment through without EQ mutation
        tone = _tone_segment(ms=400, freq=260.0)
        sig_out = voice_profiles.apply_voice_profile_acoustic_signature(tone, resolved_veena)
        master_out = poetry_voice_trainer.apply_persona_mastering(tone, "veena-kavya")
        self.assertEqual(sig_out.raw_data, tone.raw_data)
        self.assertEqual(master_out.raw_data, tone.raw_data)

        # Verify /api/synthesize with Kavya vs Swara use different prosody & never conflate
        captured_calls = []

        async def _fake_synth_edge(text, voice, rate_str, pitch_str, volume_str="+0%", **kwargs):
            captured_calls.append({"text": text, "voice": voice, "rate_str": rate_str, "pitch_str": pitch_str})
            return _tone_segment(ms=380, freq=240.0 if rate_str == "+0%" or rate_str == "-8%" else 290.0)

        with (
            patch("backend.local_indic_tts.is_local_indic_tts_available", return_value=False),
            patch("backend.tts_engine.synthesize_phrase_edge_tts", side_effect=_fake_synth_edge),
        ):
            r_k = self.client.post(
                "/api/synthesize",
                json={"script": "ग़ज़ल सुनाओ।", "voice": "veena-kavya", "add_ambient": False},
            )
            r_s = self.client.post(
                "/api/synthesize",
                json={"script": "ग़ज़ल सुनाओ।", "voice": "devi_swara", "add_ambient": False},
            )
            self.assertEqual(r_k.status_code, 200, msg=r_k.text)
            self.assertEqual(r_s.status_code, 200, msg=r_s.text)
            k_call = captured_calls[0]
            s_call = captured_calls[1]
            self.assertEqual(k_call["voice"], "hi-IN-SwaraNeural")
            self.assertEqual(s_call["voice"], "hi-IN-SwaraNeural")
            # Swara carries -11% / -1Hz offset while Kavya stays at 0% / 0Hz base offset
            self.assertNotEqual((k_call["rate_str"], k_call["pitch_str"]), (s_call["rate_str"], s_call["pitch_str"]))
            for resp in (r_k, r_s):
                fn = resp.json().get("filename")
                if fn:
                    (backend.config.OUTPUT_STATIC_DIR / fn).unlink(missing_ok=True)

    def test_no_silent_fallback_to_swara(self) -> None:
        with self.assertRaises(ValueError):
            voice_registry.resolve_voice_info("nonexistent_female_actor_xyz")

        # Other local Indic female fallbacks must NOT silently collapse into hi-IN-SwaraNeural
        self.assertEqual(
            voice_registry._LOCAL_INDIC_CLOUD_FALLBACKS["veena-kavya"]["synthesis_voice_id"],
            "hi-IN-SwaraNeural",
        )
        self.assertEqual(
            voice_registry._LOCAL_INDIC_CLOUD_FALLBACKS["veena-maitri"]["synthesis_voice_id"],
            "en-IN-NeerjaNeural",
        )
        self.assertEqual(
            voice_registry._LOCAL_INDIC_CLOUD_FALLBACKS["veena-vinaya"]["synthesis_voice_id"],
            "ur-PK-UzmaNeural",
        )
        self.assertEqual(
            voice_registry._LOCAL_INDIC_CLOUD_FALLBACKS["svara-hi-female"]["synthesis_voice_id"],
            "ur-IN-GulNeural",
        )

        # Unmapped female local Indic voice resolves to Urdu female actor instead of silent Swara collapse
        unmapped_fb = voice_registry.resolve_local_indic_cloud_fallback(
            {"id": "custom_local_female", "gender": "female", "locale": "hi-IN", "engine": "local_veena"},
            script_text="ग़ज़ल सुनाओ",
        )
        self.assertNotEqual(unmapped_fb["synthesis_voice_id"], "hi-IN-SwaraNeural")
        self.assertIn(unmapped_fb["synthesis_voice_id"], ("ur-PK-UzmaNeural", "ur-IN-GulNeural"))

        # Custom female clone helper & upload route must never assign silent Swara fallback
        vc_src = Path(voice_cloner.__file__).read_text(encoding="utf-8")
        main_src = Path(main.__file__).read_text(encoding="utf-8")
        self.assertNotIn('fallback_voice = "hi-IN-SwaraNeural"', vc_src)
        self.assertNotIn('manifest[resolved_id]["fallback_voice_id"] = "hi-IN-SwaraNeural"', main_src)

    def test_prepare_text_for_voice_script_and_nuqta_alignment_female(self) -> None:
        line = "क़यामत की ख़ामोशी में एक ग़ज़ल सुनाऊँ, इश्क़ और वक़्त की फ़रियाद"

        gul_txt, gul_meta = poetry_voice_trainer.prepare_text_for_voice(line, "begum_gul", apply_memory=False)
        uzma_txt, uzma_meta = poetry_voice_trainer.prepare_text_for_voice(line, "uzma_dehlavi", apply_memory=False)
        self.assertEqual(gul_meta["target_script"], "urdu")
        self.assertEqual(uzma_meta["target_script"], "urdu")
        self.assertFalse(re.search(r"[\u0900-\u097FA-Za-z]", gul_txt), msg=f"Begum Gul leaked non-Urdu: {gul_txt!r}")
        self.assertFalse(re.search(r"[\u0900-\u097FA-Za-z]", uzma_txt), msg=f"Uzma leaked non-Urdu: {uzma_txt!r}")
        for ur_word in ("غزل", "فریاد", "خاموشی", "وقت"):
            self.assertIn(ur_word, gul_txt, msg=f"Missing Urdu word {ur_word!r} in {gul_txt!r}")

        swara_txt, swara_meta = poetry_voice_trainer.prepare_text_for_voice(
            "waqt aur khamoshi mein ek ghazal, fariyaad aur ishq",
            "devi_swara",
            apply_memory=False,
        )
        self.assertEqual(swara_meta["target_script"], "devanagari")
        self.assertTrue(re.search(r"([\u0958-\u095F]|\u093C)", swara_txt), msg=f"Nuqtas missing in Swara text: {swara_txt!r}")
        for expected_w in ("ख़ामोशी", "ग़ज़ल", "फ़रियाद", "इश्क़"):
            self.assertIn(expected_w, swara_txt)

        meera_txt, meera_meta = poetry_voice_trainer.prepare_text_for_voice(line, "meera_raat", apply_memory=False)
        self.assertEqual(meera_meta["target_script"], "hinglish")
        self.assertTrue(re.search(r"[a-zA-Z]", meera_txt))
        self.assertFalse(re.search(r"[\u0900-\u097F\u0600-\u06FF]", meera_txt), msg=f"Meera leaked non-Latin: {meera_txt!r}")

        # Verify Pronunciation Memory works for both Devanagari (Swara) and Urdu (Begum Gul)
        with tempfile.TemporaryDirectory() as tmpdir:
            mem_file = Path(tmpdir) / "pronunciation_memory.json"
            orig_file = phonetic_memory.MEMORY_FILE
            phonetic_memory.MEMORY_FILE = mem_file
            phonetic_memory._MEMORY_CACHE = None
            try:
                phonetic_memory.save_memory_rule("कदम", "क़दम्", rule_note="test female nuqta", voice_locale="hi-IN")
                out_swara, meta_swara = poetry_voice_trainer.prepare_text_for_voice("तेरे कदम की आहट", "devi_swara", apply_memory=True)
                self.assertIn("क़दम", out_swara)
                self.assertGreaterEqual(len(meta_swara["memory_applied"]), 1)

                out_gul, _ = poetry_voice_trainer.prepare_text_for_voice("तेरे कदम की आहट", "begum_gul", apply_memory=True)
                self.assertIn("قدم", out_gul)
            finally:
                phonetic_memory.MEMORY_FILE = orig_file
                phonetic_memory._MEMORY_CACHE = None

    def test_poetic_meter_pauses_and_ffmpeg_mastering_female(self) -> None:
        poem = (
            "क़यामत की ख़ामोशी में, एक ग़ज़ल सुनाऊँ\n"
            "दर्द का आईना — हर लफ़्ज़ में उतार लाऊँ।\n\n"
            "इश्क़ की मंज़िल पर फ़रियाद लिख जाऊँ।"
        )
        units = poetry_voice_trainer.parse_poetic_meter_units(poem, "uzma_dehlavi")
        pauses = [(p["pause_type"], p["duration_ms"]) for p in units if p.get("type") == "pause"]
        self.assertIn(("caesura", 300), pauses)
        self.assertIn(("misra", 750), pauses)
        self.assertIn(("sher", 1400), pauses)

        tone = _tone_segment(ms=500, freq=250.0)
        outputs = {}
        for pid in ("veena-kavya", "begum_gul", "uzma_dehlavi", "devi_swara", "meera_raat"):
            out_seg = poetry_voice_trainer.apply_persona_mastering(tone, pid)
            outputs[pid] = out_seg
            self.assertGreater(len(out_seg), 300)

        # Uzma includes clean atempo=0.9651 + chest EQ
        self.assertGreater(len(outputs["uzma_dehlavi"]), len(outputs["devi_swara"]))
        # Acoustic signatures must produce 5 distinct byte buffers across Kavya + 4 new personas
        byte_hashes = {pid: hash(seg.raw_data[:4000]) for pid, seg in outputs.items()}
        self.assertEqual(len(set(byte_hashes.values())), 5)

    def test_catalog_health_audition_and_frontend_female_cards(self) -> None:
        h_resp = self.client.get("/api/voices/health")
        self.assertEqual(h_resp.status_code, 200, msg=h_resp.text)
        h_data = h_resp.json()
        self.assertTrue(h_data["kavya_locked"])
        self.assertEqual(len(h_data["personas"]), 5)  # Backward compatible male list
        self.assertEqual(len(h_data["female_personas"]), 5)
        self.assertEqual(len(h_data["all_personas"]), 10)
        kavya_health = next(p for p in h_data["female_personas"] if p["id"] == "veena-kavya")
        self.assertTrue(kavya_health["locked"])

        cat = asyncio.run(voice_registry.fetch_and_merge_voices())
        raw_ids = [v["id"] for v in cat["voices"]]
        self.assertEqual(len(raw_ids), len(set(raw_ids)), msg=f"Duplicate voice IDs in catalog: {raw_ids}")
        visible_ids = set(raw_ids)
        for pid in ("veena-kavya", "begum_gul", "uzma_dehlavi", "devi_swara", "meera_raat"):
            self.assertIn(pid, visible_ids, msg=f"Missing flagship female voice {pid} from catalog")

        # Raw twin IDs must not show duplicate female cards
        for twin_id in ("hi-IN-SwaraNeural", "ur-IN-GulNeural", "ur-PK-UzmaNeural", "en-IN-NeerjaNeural", "meera-classical"):
            self.assertNotIn(twin_id, visible_ids, msg=f"Twin {twin_id} leaked into visible cards")

        v_resp = self.client.get("/api/voices")
        self.assertEqual(v_resp.status_code, 200)
        api_ids = [v["id"] for v in v_resp.json().get("voices", [])]
        self.assertEqual(len(api_ids), len(set(api_ids)))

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
                with (
                    patch("backend.local_indic_tts.is_local_indic_tts_available", return_value=False),
                    patch("backend.voice_registry.edge_tts.Communicate", _FakeComm),
                ):
                    expected_actors = {
                        "veena-kavya": "hi-IN-SwaraNeural",
                        "begum_gul": "ur-IN-GulNeural",
                        "uzma_dehlavi": "ur-PK-UzmaNeural",
                        "devi_swara": "hi-IN-SwaraNeural",
                        "meera_raat": "en-IN-NeerjaNeural",
                    }
                    for pid, actor in expected_actors.items():
                        before_len = len(called_voices)
                        res = self.client.get(f"/api/voices/sample-audition?voice_id={pid}")
                        self.assertEqual(res.status_code, 200, msg=f"{pid}: {res.text}")
                        self.assertIn("audio/mpeg", res.headers.get("content-type", ""))
                        seg_calls = called_voices[before_len:]
                        self.assertTrue(len(seg_calls) > 0, msg=f"{pid} made no TTS calls")
                        self.assertTrue(all(v == actor for v in seg_calls), msg=f"{pid} called unexpected actors: {seg_calls}")
            finally:
                voice_registry.PREVIEWS_DIR = orig_prev

        js_txt = (backend.config.STATIC_DIR / "app.js").read_text(encoding="utf-8")
        for token in ('"veena-kavya": 0', '"Signature Studio"', "begum_gul", "uzma_dehlavi", "devi_swara", "meera_raat", '"kavya": "veena-kavya"'):
            self.assertIn(token, js_txt)


if __name__ == "__main__":
    unittest.main()
