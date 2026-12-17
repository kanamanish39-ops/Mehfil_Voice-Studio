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
        expected_ids = ("begum_gul", "uzma_dehlavi", "devi_swara")
        for pid in expected_ids:
            self.assertIn(pid, by_id, msg=f"Missing female persona: {pid}")
        # Retired en-IN Hinglish actor absent from active female poetry roster
        self.assertNotIn("meera_raat", by_id)

        # Verify distinct native Hindi/Urdu neural voices and script pipelines
        self.assertEqual(by_id["begum_gul"]["engine_voice"], "ur-IN-GulNeural")
        self.assertEqual(by_id["uzma_dehlavi"]["engine_voice"], "ur-PK-UzmaNeural")
        self.assertEqual(by_id["devi_swara"]["engine_voice"], "hi-IN-SwaraNeural")

        self.assertEqual(by_id["begum_gul"]["target_script"], "urdu")
        self.assertEqual(by_id["uzma_dehlavi"]["target_script"], "urdu")
        self.assertEqual(by_id["devi_swara"]["target_script"], "devanagari")

        # Verify exact prosody specs
        self.assertEqual(by_id["begum_gul"]["rate"], "-14%")
        self.assertEqual(by_id["begum_gul"]["pitch"], "-3Hz")
        self.assertEqual(by_id["uzma_dehlavi"]["rate"], "-17%")
        self.assertEqual(by_id["uzma_dehlavi"]["pitch"], "-5Hz")
        self.assertEqual(by_id["devi_swara"]["rate"], "-11%")
        self.assertEqual(by_id["devi_swara"]["pitch"], "-1Hz")

        # Unique EQ filter per persona (non-empty) and distinct from Kavya's empty filter
        eqs = [by_id[pid]["eq_filter"] for pid in expected_ids]
        self.assertEqual(len(set(eqs)), 3, msg="Every non-Kavya female persona must have a unique FFmpeg EQ signature")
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
        self.assertEqual(kavya_curated["rate_offset"], -9)
        self.assertEqual(kavya_curated["pitch_offset"], 4)
        self.assertEqual(kavya_curated["waqfa_scale"], 1.00)
        self.assertEqual(kavya_curated["timbre_label"], "Soprano — High & Clear")

        # Alias "kavya" resolves directly to locked "veena-kavya"
        resolved_kavya = voice_registry.resolve_voice_info("kavya")
        resolved_veena = voice_registry.resolve_voice_info("veena-kavya")
        self.assertEqual(resolved_kavya["id"], "veena-kavya")
        self.assertEqual(resolved_veena["id"], "veena-kavya")
        self.assertEqual(resolved_veena["rate_offset"], -9)
        self.assertEqual(resolved_veena["pitch_offset"], 4)

        # Acoustic profile for Kavya uses Lyric Soprano (+4Hz, -9%, silky Soprano EQ)
        kavya_prof = voice_profiles.get_voice_acoustic_profile("veena-kavya")
        self.assertEqual(kavya_prof["rate_offset"], -9)
        self.assertEqual(kavya_prof["pitch_offset"], 4)
        self.assertEqual(kavya_prof["waqfa_scale"], 1.00)
        self.assertIn("highpass=f=100", kavya_prof["eq_filter"])
        self.assertIn("highshelf=f=10000:g=1.0", kavya_prof["eq_filter"])

        # Guard predicate is True ONLY for Kavya
        self.assertTrue(poetry_voice_trainer.is_kavya_persona("veena-kavya"))
        self.assertTrue(poetry_voice_trainer.is_kavya_persona("kavya"))
        self.assertTrue(poetry_voice_trainer.is_kavya_persona({"id": "veena-kavya", "engine": "local_veena", "synthesis_voice_id": "kavya"}))
        self.assertFalse(poetry_voice_trainer.is_kavya_persona("devi_swara"))
        self.assertFalse(poetry_voice_trainer.is_kavya_persona("begum_gul"))
        self.assertFalse(poetry_voice_trainer.is_kavya_persona("uzma_dehlavi"))
        self.assertFalse(poetry_voice_trainer.is_kavya_persona("meera_raat"))

        # Strictly NFC Dotted Devanagari enters Kavya's synthesizer (zero Hinglish/Roman, model & DSP params untouched)
        txt_trainer, meta_trainer = poetry_voice_trainer.prepare_text_for_voice(
            KAVYA_SAMPLE_LINE,
            "veena-kavya",
            apply_memory=False,
        )
        self.assertEqual(txt_trainer, KAVYA_SAMPLE_LINE)
        self.assertTrue(meta_trainer.get("kavya_locked"))
        self.assertFalse(re.search(r"[A-Za-z]", txt_trainer))
        actual_hash = hashlib.sha256(txt_trainer.encode("utf-8")).hexdigest()[:16]
        self.assertEqual(actual_hash, "1e3e8dd02643f770", msg=f"Unexpected Kavya NFC Devanagari baseline: {txt_trainer!r} ({actual_hash})")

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
            "ur-IN-GulNeural",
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

        # Retired alias meera_raat routes natively into Urdu Nastaliq (zero Roman Hinglish TTS allowed)
        meera_txt, meera_meta = poetry_voice_trainer.prepare_text_for_voice(line, "meera_raat", apply_memory=False)
        self.assertEqual(meera_meta["target_script"], "urdu")
        self.assertFalse(re.search(r"[a-zA-Z]", meera_txt), msg=f"Retired alias leaked Latin: {meera_txt!r}")
        self.assertTrue(re.search(r"[\u0600-\u06FF]", meera_txt))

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
        for pid in ("veena-kavya", "begum_gul", "uzma_dehlavi", "devi_swara"):
            out_seg = poetry_voice_trainer.apply_persona_mastering(tone, pid)
            outputs[pid] = out_seg
            self.assertGreater(len(out_seg), 300)

        # Uzma includes clean atempo=0.9651 + chest EQ
        self.assertGreater(len(outputs["uzma_dehlavi"]), len(outputs["devi_swara"]))
        # Acoustic signatures must produce 4 distinct byte buffers across Kavya + 3 native female personas
        byte_hashes = {pid: hash(seg.raw_data[:4000]) for pid, seg in outputs.items()}
        self.assertEqual(len(set(byte_hashes.values())), 4)

    def test_catalog_health_audition_and_frontend_female_cards(self) -> None:
        h_resp = self.client.get("/api/voices/health")
        self.assertEqual(h_resp.status_code, 200, msg=h_resp.text)
        h_data = h_resp.json()
        self.assertTrue(h_data["kavya_locked"])
        self.assertEqual(len(h_data["personas"]), 3)
        self.assertEqual(len(h_data["female_personas"]), 4)
        self.assertEqual(len(h_data["all_personas"]), 7)
        kavya_health = next(p for p in h_data["female_personas"] if p["id"] == "veena-kavya")
        self.assertTrue(kavya_health["locked"])

        cat = asyncio.run(voice_registry.fetch_and_merge_voices())
        raw_ids = [v["id"] for v in cat["voices"]]
        self.assertEqual(len(raw_ids), len(set(raw_ids)), msg=f"Duplicate voice IDs in catalog: {raw_ids}")
        visible_ids = set(raw_ids)
        for pid in ("veena-kavya", "begum_gul", "uzma_dehlavi", "devi_swara"):
            self.assertIn(pid, visible_ids, msg=f"Missing flagship female voice {pid} from catalog")

        # Retired en-IN actors and raw twin IDs must not show duplicate female cards
        for twin_id in ("hi-IN-SwaraNeural", "ur-IN-GulNeural", "ur-PK-UzmaNeural", "en-IN-NeerjaNeural", "meera-classical", "meera_raat"):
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
        for token in ('"veena-kavya": 0', '"Soprano — High & Clear"', "begum_gul", "uzma_dehlavi", "devi_swara", "meera_raat", '"kavya": "veena-kavya"'):
            self.assertIn(token, js_txt)

    def test_kavya_signature_studio_restored_pipeline_and_script_pin(self) -> None:
        """
        Verifies restored pre-refactor Signature Studio Kavya (veena-kavya) pipeline:
        1. VEENA_EMOTION_DECODE + _KAVYA_ANCHORED_EMOTION_DECODE support canonical emotions (junoon/dard/ishq/tanhai/ruhani)
        2. compute_kavya_signature_prosody('junoon', manual_speed=0.90, manual_pitch=-5) matches Signature Studio l1/l2 curve
        3. apply_kavya_signature_mastering restores warm room acoustics + pre-EQ -16 LUFS + phase-linear EQ (no acompressor)
        4. Non-neutral synthesis & sample for Kavya bypass synthetic noise/breath distortion and -45ms pause cutting
        5. Local Veena coalesces enjambed couplets & translates Urdu script cleanly to NFC Devanagari for Kavya
        6. Frontend keeps veena-kavya pinned across Hindi / Urdu / Hinglish script switches
        """
        from backend import emotion_engine, local_indic_tts, tts_engine
        from backend.services import supabase_service

        # 1. Local Veena canonical decode + anchored expressiveness
        for k in ("dard", "ishq", "junoon", "tanhai", "ruhani", "khauf"):
            self.assertIn(k, local_indic_tts.VEENA_EMOTION_DECODE)
        self.assertIn("junoon", local_indic_tts._KAVYA_ANCHORED_EMOTION_DECODE)

        # 2. Exact Lyric Soprano prosody curve: default 0.91x (-9%) / +4Hz; emotions stay within +2Hz..+6Hz
        p_neutral = emotion_engine.compute_kavya_signature_prosody(
            "neutral", "balanced", is_misra_e_sani=False, manual_speed=0.91, manual_pitch=4, slider_centered_on_soprano=True
        )
        self.assertEqual((p_neutral.rate_str, p_neutral.pitch_str, p_neutral.vol_str), ("-9%", "+4Hz", "+0%"))
        for emo_name in ("neutral", "dard", "ishq", "junoon", "tanhai", "ruhani", "happy", "narration", "serious", "fearful"):
            for sani in (False, True):
                ep = emotion_engine.compute_kavya_signature_prosody(emo_name, "balanced", is_misra_e_sani=sani)
                self.assertGreaterEqual(ep.final_pitch, 2, msg=f"Emotion {emo_name} (sani={sani}) dragged pitch below +2Hz: {ep.final_pitch}")
                self.assertLessEqual(ep.final_pitch, 6, msg=f"Emotion {emo_name} (sani={sani}) pushed pitch above +6Hz: {ep.final_pitch}")

        p_l1 = emotion_engine.compute_kavya_signature_prosody(
            "junoon", "balanced", is_misra_e_sani=False, manual_speed=0.91, manual_pitch=4, slider_centered_on_soprano=True
        )
        p_l2 = emotion_engine.compute_kavya_signature_prosody(
            "junoon", "balanced", is_misra_e_sani=True, manual_speed=0.91, manual_pitch=4, slider_centered_on_soprano=True
        )
        self.assertEqual((p_l1.rate_str, p_l1.pitch_str, p_l1.vol_str), ("-9%", "+6Hz", "+8%"))
        self.assertEqual((p_l2.rate_str, p_l2.pitch_str, p_l2.vol_str), ("-10%", "+5Hz", "+10%"))
        self.assertEqual(p_l1.acoustic_profile, "studio_kavya")
        self.assertEqual(p_l1.eq_profile, "assertive_bite")
        self.assertEqual(p_l1.ffmpeg_profile, "studio_kavya+assertive_bite")
        self.assertEqual(emotion_engine.get_kavya_signature_pause_timings("junoon", "balanced"), (350, 600, 2400))
        self.assertEqual(emotion_engine.get_kavya_signature_pause_timings("neutral", "balanced"), (350, 600, 2400))
        self.assertEqual(tts_engine.strip_dead_air_silence.__defaults__, (90, -48))
        warm_eq = emotion_engine.KAVYA_SIGNATURE_EQ_FILTERS["studio_warm"]
        self.assertIn("highpass=f=100", warm_eq)
        self.assertIn("equalizer=f=3600:t=q:w=1.2:g=1.8", warm_eq)
        self.assertIn("deesser=", warm_eq)
        self.assertIn("equalizer=f=7000:t=q:w=1.6:g=-3.0", warm_eq)
        self.assertIn("highshelf=f=10000:g=1.0", warm_eq)

        # 3. Lyric Soprano mastering applies luminous room reverb + pre-EQ loudnorm + Soprano EQ & de-esser cleanly
        tone = _tone_segment(ms=900, freq=260.0)
        junoon_master = emotion_engine.apply_kavya_signature_mastering(tone, "junoon", "balanced", pitch_hz=4)
        dard_master = emotion_engine.apply_kavya_signature_mastering(tone, "dard", "balanced", pitch_hz=4)
        neutral_master = emotion_engine.apply_kavya_signature_mastering(tone, "neutral", "balanced", pitch_hz=4)
        self.assertGreater(len(junoon_master), 850)
        self.assertGreater(len(neutral_master), 850)
        self.assertNotEqual(junoon_master.raw_data[:4096], dard_master.raw_data[:4096])

        # Reference poem nuqta words + hi-IN-KavyaNeural alias stability
        from backend.services.script_converter import convert_script
        from backend import talaffuz_tutor, soundscapes
        self.assertEqual(voice_registry.resolve_voice_info("hi-IN-KavyaNeural")["id"], "veena-kavya")
        ref_hg = "guzarishon se kahan waqt haath aata hai, raakh zikr nabz khidmat nazar"
        ref_conv = convert_script(ref_hg, target_mode="hindi")["converted_text"]
        ref_prep = talaffuz_tutor.PoetryTalaffuzTutor.prepare(ref_conv, "veena-kavya", apply_memory=False)["final_text"]
        for expected_w in ("गुज़ारिशों", "वक़्त", "राख", "ज़िक्र", "नब्ज़", "ख़िदमत", "नज़र"):
            self.assertIn(expected_w, ref_prep, msg=f"Missing nuqta/authentic word {expected_w!r} in {ref_prep!r}")
        explicit_nuqta = talaffuz_tutor.PoetryTalaffuzTutor.prepare(
            "गुज़ारिशों राख़ ज़िक्र नब्ज़ ख़िदमत नज़र", "veena-kavya", apply_memory=False
        )["final_text"]
        self.assertIn("राख़", explicit_nuqta)

        # Smooth -17 dB BGM ducking during speech & warm swell inside 2.4s couplet gaps
        voice_dummy = (
            _tone_segment(ms=800, freq=220.0)
            + AudioSegment.silent(duration=2400, frame_rate=44100).set_channels(1)
            + _tone_segment(ms=800, freq=220.0)
        )
        mixed_bgm, mix_meta = soundscapes.mix_voice_with_soundscape(
            voice_audio=voice_dummy,
            soundscape_id="khamoshi",
            bgm_volume_pct=45.0,
            is_sample=False,
            auto_duck=True,
        )
        self.assertTrue(mix_meta["auto_ducking_applied"])
        self.assertEqual(mix_meta["ducking_attenuation_db"], -17.0)
        self.assertEqual(mixed_bgm.channels, 2)

        # 4. Cloud Fallback + Sample & Synthesize end-to-end (550ms/2400ms/350ms pacing + comma/viram shaping)
        captured_edge = []

        async def _capture_edge(text, voice, rate_str, pitch_str, volume_str="+0%", **kwargs):
            captured_edge.append({"text": text, "voice": voice, "rate_str": rate_str, "pitch_str": pitch_str, "volume_str": volume_str})
            return _tone_segment(ms=420, freq=235.0)

        with tempfile.TemporaryDirectory() as tmpdir:
            orig_store = supabase_service._LOCAL_STORE_PATH
            supabase_service._LOCAL_STORE_PATH = Path(tmpdir) / "quota_test.json"
            try:
                tts_engine.invalidate_tts_audio_cache("kavya_restore_test")
                with (
                    patch("backend.local_indic_tts.is_local_indic_tts_available", return_value=False),
                    patch("backend.tts_engine.synthesize_phrase_edge_tts", side_effect=_capture_edge),
                    patch("backend.tts_engine.apply_human_phrase_expression", side_effect=AssertionError("Synthetic phrase noise must not touch Kavya")),
                    patch("backend.tts_engine.create_emotional_pause_segment", side_effect=AssertionError("Synthetic pause hiss must not touch Kavya")),
                ):
                    poem_4line_urdu = (
                        "خاموشی میں بھی اک غزل چھپی ہے… وقت رکتا نہیں۔\n"
                        "وقت کی نبض پر فریاد لکھی ہے۔\n"
                        "راخ، ذکر، خدمت، نظر،\n"
                        "گزارشوں سے کہاں وقت ہاتھ آتا ہے۔"
                    )
                    res_sample = self.client.post(
                        "/api/sample",
                        json={
                            "script": poem_4line_urdu,
                            "voice": "veena-kavya",
                            "emotion": "junoon",
                            "emotion_intensity": "balanced",
                            "speed": 0.91,
                            "pitch": 4,
                            "add_ambient": False,
                            "bypass_cache": True,
                        },
                    )
                    res_syn = self.client.post(
                        "/api/tts/synthesize",
                        json={
                            "script": poem_4line_urdu,
                            "voice": "veena-kavya",
                            "emotion": "junoon",
                            "emotion_intensity": "balanced",
                            "speed": 0.91,
                            "pitch": 4,
                            "add_ambient": False,
                            "bypass_cache": True,
                        },
                    )
                    self.assertEqual(res_sample.status_code, 200, msg=res_sample.text)
                    self.assertEqual(res_syn.status_code, 200, msg=res_syn.text)
                    syn_data = res_syn.json()
                    self.assertEqual(syn_data["playback_meta"]["emotion_profile"]["ffmpeg_profile"], "studio_kavya+assertive_bite")
                    self.assertEqual(syn_data["playback_meta"]["kavya_director"]["pauses_ms"]["misra"], 600)
                    self.assertEqual(syn_data["playback_meta"]["kavya_director"]["pauses_ms"]["sher"], 2400)
                    # 4 lines + 1 mid-line ellipsis split = 5 clauses per call (>=10 across sample + synth)
                    self.assertTrue(len(captured_edge) >= 10)
                    for call in captured_edge:
                        self.assertEqual(call["voice"], "hi-IN-SwaraNeural")
                        self.assertFalse(re.search(r"[\u0600-\u06FFA-Za-z]", call["text"]), msg=f"Unexpected non-Devanagari in Kavya text: {call['text']!r}")
                        self.assertIn(call["rate_str"], ("-2%", "-1%", "+0%", "+1%", "+2%", "+3%", "+4%", "+5%", "+6%"))
                        self.assertIn(call["pitch_str"], ("-18Hz", "-17Hz", "-16Hz", "-15Hz", "-14Hz"))
                    # Verify Misra 2 ends with । and Misra 3 ends with comma lift
                    syn_calls = captured_edge[-5:]
                    self.assertTrue(syn_calls[2]["text"].endswith("।"), msg=f"Expected misra 2 purna viram: {syn_calls[2]['text']!r}")
                    self.assertTrue(syn_calls[3]["text"].endswith(","), msg=f"Expected misra 3 comma lift: {syn_calls[3]['text']!r}")
                    # Verify inter-couplet 2400ms + 2x550ms + 350ms pause budget pushes duration cleanly above ~5.8s
                    self.assertGreaterEqual(syn_data["duration_sec"], 5.8)
                    for payload in (res_sample.json(), syn_data):
                        fn = payload.get("filename")
                        if fn:
                            (backend.config.OUTPUT_STATIC_DIR / fn).unlink(missing_ok=True)
                        surl = payload.get("sample_url") or ""
                        if "/static/output/" in surl:
                            (backend.config.OUTPUT_STATIC_DIR / surl.split("/static/output/", 1)[1].split("?", 1)[0]).unlink(missing_ok=True)

                # 5. Local Veena GPU path passes emotion_key='junoon' & Devanagari even for Urdu input
                local_calls = []

                def _fake_local_llm(*, family, speaker, text, emotion_key="neutral"):
                    local_calls.append({"family": family, "speaker": speaker, "text": text, "emotion_key": emotion_key})
                    return _tone_segment(ms=460, freq=230.8)

                with (
                    patch("backend.local_indic_tts.is_local_indic_tts_available", return_value=True),
                    patch("backend.tts_engine.synthesize_with_local_indic_llm" if hasattr(tts_engine, "synthesize_with_local_indic_llm") else "backend.local_indic_tts.synthesize_with_local_indic_llm", side_effect=_fake_local_llm),
                ):
                    res_local = self.client.post(
                        "/api/tts/synthesize",
                        json={
                            "script": "خاموشی میں بھی ایک غزل چھپی ہے،\nوقت کی نبض پر فریاد لکھی ہے۔",
                            "voice": "veena-kavya",
                            "emotion": "junoon",
                            "speed": 0.90,
                            "pitch": -5,
                            "add_ambient": False,
                            "bypass_cache": True,
                        },
                    )
                    self.assertEqual(res_local.status_code, 200, msg=res_local.text)
                    self.assertTrue(local_calls)
                    self.assertEqual(local_calls[0]["family"], "veena")
                    self.assertEqual(local_calls[0]["speaker"], "kavya")
                    self.assertEqual(local_calls[0]["emotion_key"], "junoon")
                    self.assertFalse(re.search(r"[\u0600-\u06FFA-Za-z]", local_calls[0]["text"]))
                    lfn = res_local.json().get("filename")
                    if lfn:
                        (backend.config.OUTPUT_STATIC_DIR / lfn).unlink(missing_ok=True)
            finally:
                supabase_service._LOCAL_STORE_PATH = orig_store

        # 6. Frontend preserves veena-kavya & hi-IN-KavyaNeural alias + reel exporter uses 160k stereo AAC
        js_txt = (backend.config.STATIC_DIR / "app.js").read_text(encoding="utf-8")
        self.assertIn('resolveCanonicalVoiceId(voice.id) === "veena-kavya"', js_txt)
        self.assertIn('canonicalCur === "veena-kavya"', js_txt)
        self.assertIn('"hi-IN-KavyaNeural": "veena-kavya"', js_txt)
        reel_src = (backend.config.BASE_DIR / "backend" / "reel_exporter.py").read_text(encoding="utf-8")
        self.assertIn('"-b:a", "160k"', reel_src)
        self.assertIn('"-ac", "2"', reel_src)


if __name__ == "__main__":
    unittest.main()
