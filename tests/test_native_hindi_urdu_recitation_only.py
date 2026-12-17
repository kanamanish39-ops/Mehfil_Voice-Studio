"""
Comprehensive Verification Suite: Strict Hindi (Devanagari) & Urdu (Nastaliq) Only Recitation
===========================================================================================
Verifies:
1. Pure Hindi input recites natively with intact nuqtas (क़, ख़, ग़, ज़, फ़) and converts
   to Vocalized Urdu Nastaliq on Urdu agents.
2. Pure Urdu input recites natively with aerab vocalization on Urdu agents and Dotted
   Devanagari on Hindi agents.
3. Hinglish input (e.g. "Khamoshi mein bhi ek ghazal chhupi hai, waqt ki nabz par
   fariyaad likhi hai") NEVER reaches any TTS engine as Roman text — auto-converted to
   NFC Dotted Devanagari or Vocalized Urdu Nastaliq.
4. Mandatory pre-TTS hard gate `assertNativeRecitationScript` (`assert_native_recitation_script`)
   blocks >5% Latin alphabetic text right before Edge-TTS / Local TTS, auto-converts,
   re-verifies, and raises ValueError loudly if conversion fails.
5. `en-IN-PrabhatNeural`, `en-IN-NeerjaNeural`, and all `en-IN-*` voices are retired from
   the poetry recitation catalog & UI script selector.
6. Kavya (`veena-kavya`) keeps model ID, pitch, rate, and FFmpeg mastering chain
   100% untouched while receiving strictly NFC Dotted Devanagari text.
"""

from __future__ import annotations

import io
import math
import re
import struct
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from pydub import AudioSegment

import backend.config
import main
from backend import (
    poetry_voice_trainer,
    talaffuz_tutor,
    tts_engine,
    voice_profiles,
    voice_registry,
)

REPO_ROOT = backend.config.BASE_DIR
HINGLISH_BENCHMARK = "Khamoshi mein bhi ek ghazal chhupi hai, waqt ki nabz par fariyaad likhi hai"
HINDI_NUQTA_BENCHMARK = "क़यामत की ख़ामोशी में एक ग़ज़ल सुनाऊँ, इश्क़ की मंज़िल पर फ़रियाद लिख जाऊँ।"
URDU_BENCHMARK = "خاموشی میں بھی ایک غزل چھپی ہے، وقت کی نبض پر فریاد لکھی ہے۔"


def _tone_segment(ms: int = 380, freq: float = 220.0, sr: int = 44100) -> AudioSegment:
    n_samples = int(sr * (ms / 1000.0))
    samples = [int(10000 * math.sin(2.0 * math.pi * freq * (i / sr))) for i in range(n_samples)]
    pcm = struct.pack(f"<{n_samples}h", *samples)
    return AudioSegment(pcm, frame_rate=sr, sample_width=2, channels=1)


class TestNativeHindiUrduRecitationOnly(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(main.app)

    def test_pure_hindi_and_pure_urdu_native_recitation(self) -> None:
        # 1. Pure Hindi stays NFC Dotted Devanagari on Hindi voices & becomes vocalized Urdu on Urdu voices
        for hi_vid in ("pandit_madhur", "devi_swara", "veena-kavya"):
            res = talaffuz_tutor.PoetryTalaffuzTutor.prepare(HINDI_NUQTA_BENCHMARK, hi_vid, apply_memory=False)
            self.assertEqual(talaffuz_tutor.compute_latin_alpha_ratio(res["final_text"])["latin_ratio"], 0.0)
            for req in ("क़यामत", "ख़ामोशी", "ग़ज़ल", "मंज़िल", "फ़रियाद"):
                self.assertIn(req, res["final_text"])

        for ur_vid in ("ustad_salman", "mirza_asad", "begum_gul", "uzma_dehlavi"):
            res = talaffuz_tutor.PoetryTalaffuzTutor.prepare(HINDI_NUQTA_BENCHMARK, ur_vid, apply_memory=False)
            self.assertEqual(res["target_script"], "urdu")
            self.assertFalse(re.search(r"[\u0900-\u097FA-Za-z]", res["final_text"]))
            self.assertTrue(re.search(r"[\u064B-\u0652]", res["final_text"]), msg=f"Missing Urdu vocalization in {res['final_text']!r}")
            for req_ur in ("غَزَل", "قَیامَت"):
                self.assertIn(req_ur, res["final_text"])

        # 2. Pure Urdu recites natively with Nastaliq aerab on Urdu voices & dotted Devanagari on Hindi voices
        for ur_vid in ("ustad_salman", "begum_gul"):
            res_u = talaffuz_tutor.PoetryTalaffuzTutor.prepare(URDU_BENCHMARK, ur_vid, apply_memory=False)
            self.assertEqual(res_u["target_script"], "urdu")
            self.assertFalse(re.search(r"[\u0900-\u097FA-Za-z]", res_u["final_text"]))
            self.assertTrue(re.search(r"[\u064B-\u0652]", res_u["final_text"]))

        for hi_vid in ("pandit_madhur", "devi_swara", "veena-kavya"):
            res_h = talaffuz_tutor.PoetryTalaffuzTutor.prepare(URDU_BENCHMARK, hi_vid, apply_memory=False)
            self.assertFalse(re.search(r"[\u0600-\u06FFA-Za-z]", res_h["final_text"]))
            for req_hi in ("ख़ामोशी", "ग़ज़ल", "वक़्त", "नब्ज़", "फ़रियाद"):
                self.assertIn(req_hi, res_h["final_text"], msg=f"Missing dotted Devanagari '{req_hi}' in {res_h['final_text']!r}")

    def test_hinglish_never_hits_tts_as_roman_script(self) -> None:
        from backend.services import supabase_service
        import tempfile

        sent_to_edge = []

        async def _capture_edge_tts(*, text, voice, **kwargs):
            sent_to_edge.append({"text": text, "voice": voice})
            return _tone_segment(ms=350)

        with tempfile.TemporaryDirectory() as tmpquota:
            orig_store = supabase_service._LOCAL_STORE_PATH
            supabase_service._LOCAL_STORE_PATH = Path(tmpquota) / "native_quota.json"
            try:
                with (
                    patch("backend.local_indic_tts.is_local_indic_tts_available", return_value=False),
                    patch("backend.tts_engine.synthesize_phrase_edge_tts", side_effect=_capture_edge_tts),
                ):
                    # Hindi voices convert Hinglish -> NFC Dotted Devanagari before TTS
                    for hi_voice in ("pandit_madhur", "devi_swara", "veena-kavya"):
                        before = len(sent_to_edge)
                        resp = self.client.post(
                            "/api/synthesize",
                            json={"script": HINGLISH_BENCHMARK, "voice": hi_voice, "add_ambient": False},
                        )
                        self.assertEqual(resp.status_code, 200, msg=f"{hi_voice}: {resp.text}")
                        payload_fn = resp.json().get("filename")
                        if payload_fn:
                            (backend.config.OUTPUT_STATIC_DIR / payload_fn).unlink(missing_ok=True)
                        calls = sent_to_edge[before:]
                        self.assertTrue(calls, msg=f"No TTS calls captured for {hi_voice}")
                        joined = " ".join(c["text"] for c in calls)
                        self.assertFalse(re.search(r"[A-Za-z]", joined), msg=f"Roman text leaked to TTS for {hi_voice}: {joined!r}")
                        for tok in ("ख़ामोशी", "ग़ज़ल", "वक़्त", "नब्ज़", "फ़रियाद"):
                            self.assertIn(tok, joined, msg=f"Missing converted token '{tok}' for {hi_voice}: {joined!r}")

                    # Urdu voices convert Hinglish -> Urdu Nastaliq before TTS
                    for ur_voice in ("ustad_salman", "begum_gul"):
                        before = len(sent_to_edge)
                        resp = self.client.post(
                            "/api/sample",
                            json={"script": HINGLISH_BENCHMARK, "voice": ur_voice, "add_ambient": False},
                        )
                        self.assertEqual(resp.status_code, 200, msg=f"{ur_voice}: {resp.text}")
                        sample_url = resp.json().get("sample_url") or ""
                        if "/static/output/" in sample_url:
                            fname = sample_url.split("/static/output/", 1)[1].split("?", 1)[0]
                            (backend.config.OUTPUT_STATIC_DIR / fname).unlink(missing_ok=True)
                        calls = sent_to_edge[before:]
                        self.assertTrue(calls)
                        joined = " ".join(c["text"] for c in calls)
                        self.assertFalse(re.search(r"[A-Za-z\u0900-\u097F]", joined), msg=f"Non-Urdu leaked to TTS for {ur_voice}: {joined!r}")
                        for ur_tok in ("خاموشی", "غزل", "وقت", "فریاد"):
                            self.assertIn(ur_tok, joined, msg=f"Missing Urdu '{ur_tok}' in {joined!r}")

                    # Single-word Hinglish audition via /api/tts/preview-word also converts before TTS
                    before = len(sent_to_edge)
                    pw = self.client.post(
                        "/api/tts/preview-word",
                        json={"phonetic_text": "khamoshi", "voice_id": "pandit_madhur", "faithful_candidate": True},
                    )
                    self.assertEqual(pw.status_code, 200, msg=pw.text)
                    calls = sent_to_edge[before:]
                    self.assertEqual(len(calls), 1)
                    self.assertIn("ख़ामोशी", calls[0]["text"])
                    self.assertFalse(re.search(r"[A-Za-z]", calls[0]["text"]))
                    audio_url = pw.json().get("audio_url", "")
                    if "/exports/" in audio_url:
                        fname = audio_url.split("/exports/", 1)[1].split("?", 1)[0]
                        (backend.config.EXPORTS_DIR / fname).unlink(missing_ok=True)
            finally:
                supabase_service._LOCAL_STORE_PATH = orig_store

    def test_assert_native_recitation_script_hard_gate(self) -> None:
        # Both snake_case and CamelCase entry points exist on talaffuz_tutor and tts_engine
        self.assertIs(talaffuz_tutor.assertNativeRecitationScript, talaffuz_tutor.assert_native_recitation_script)
        self.assertIs(tts_engine.assertNativeRecitationScript, talaffuz_tutor.assert_native_recitation_script)

        # Pause/SSML markup is excluded when measuring Latin ratio
        hi_with_markup = "ख़ामोशी में [breath 750ms] ग़ज़ल <sad> सुनो [sher pause 1400ms]"
        ok_out, ok_info = tts_engine.assertNativeRecitationScript(hi_with_markup, target_script="hindi", agent_id="pandit_madhur")
        self.assertFalse(ok_info["blocked_hinglish"])
        self.assertEqual(ok_info["latin_ratio"], 0.0)
        self.assertEqual(ok_out, hi_with_markup)

        # >5% Latin payload is blocked and auto-converted for Hindi or Urdu agent
        hi_conv, hi_info = tts_engine.assertNativeRecitationScript(HINGLISH_BENCHMARK, target_script="hindi", agent_id="devi_swara")
        self.assertTrue(hi_info["blocked_hinglish"])
        self.assertLessEqual(hi_info["latin_ratio"], 0.05)
        self.assertIn("ख़ामोशी", hi_conv)
        self.assertIn("ग़ज़ल", hi_conv)

        ur_conv, ur_info = tts_engine.assertNativeRecitationScript(HINGLISH_BENCHMARK, target_script="urdu", agent_id="ustad_salman")
        self.assertTrue(ur_info["blocked_hinglish"])
        self.assertLessEqual(ur_info["latin_ratio"], 0.05)
        self.assertFalse(re.search(r"[A-Za-z]", ur_conv))

        # Direct call into synthesize_phrase_edge_tts also triggers hard gate before Edge-TTS stream
        streamed = []
        buf = io.BytesIO()
        _tone_segment(ms=300).export(buf, format="mp3", bitrate="128k")
        mp3_bytes = bytearray(buf.getvalue())

        async def _fake_stream(text, voice, rate_str, pitch_str, volume_str, **kwargs):
            streamed.append((text, voice))
            return mp3_bytes, []

        import asyncio
        with patch("backend.tts_engine._collect_edge_tts_stream", side_effect=_fake_stream):
            asyncio.run(tts_engine.synthesize_phrase_edge_tts(text=HINGLISH_BENCHMARK, voice="hi-IN-SwaraNeural"))
        self.assertEqual(len(streamed), 1)
        self.assertFalse(re.search(r"[A-Za-z]", streamed[0][0]), msg=f"Edge stream received Roman: {streamed[0][0]!r}")

        # Conversion failure raises ValueError cleanly instead of letting Roman text through
        with patch("backend.services.script_converter.convert_script", return_value={"converted_text": "raw roman stays"}), \
             patch("backend.inference_preprocessor.map_hinglish_to_dotted_devanagari", return_value="raw roman stays"), \
             patch("backend.hinglish_engine._syllabic_word_to_devanagari", side_effect=lambda w: w):
            with self.assertRaises(ValueError):
                tts_engine.assertNativeRecitationScript("raw roman stays", target_script="hindi", agent_id="pandit_madhur")

    def test_en_in_voices_retired_and_kavya_locked_pure_devanagari(self) -> None:
        self.assertNotIn("en-IN", voice_registry.INDIAN_ALLOWED_LOCALES)

        v_resp = self.client.get("/api/voices")
        self.assertEqual(v_resp.status_code, 200)
        voices = v_resp.json().get("voices", [])
        voice_ids = {v["id"] for v in voices}

        for retired in (
            "en-IN-PrabhatNeural",
            "en-IN-NeerjaNeural",
            "en-IN-NeerjaExpressiveNeural",
            "en-IN-AaravNeural",
            "en-IN-AnanyaNeural",
            "kabir_mehfil",
            "meera_raat",
            "svara-en-in-male",
            "svara-en-in-female",
        ):
            self.assertNotIn(retired, voice_ids, msg=f"Retired Hinglish voice leaked into /api/voices: {retired}")

        for v in voices:
            self.assertFalse(str(v.get("locale", "")).startswith("en-"), msg=f"en-* locale leaked in /api/voices: {v}")
            self.assertNotIn("hinglish", [str(l).lower() for l in (v.get("languages") or [])])

        # Kavya's hi-IN synthesis lock & Lyric Soprano prosody calibration stay intact
        kavya_meta = voice_registry.resolve_voice_info("veena-kavya")
        kavya_prof = voice_profiles.get_voice_acoustic_profile("veena-kavya")
        self.assertEqual(kavya_meta["synthesis_voice_id"], "kavya")
        self.assertEqual(kavya_meta["fallback_voice_id"], "hi-IN-SwaraNeural")
        self.assertEqual(kavya_prof["rate_offset"], -9)
        self.assertEqual(kavya_prof["pitch_offset"], 4)
        self.assertEqual(kavya_prof["waqfa_scale"], 1.0)
        self.assertIn("highpass=f=100", kavya_prof["eq_filter"])

        # And Kavya's prepared synthesis script is strictly NFC Dotted Devanagari even on Hinglish input
        k_prep = talaffuz_tutor.PoetryTalaffuzTutor.prepare(HINGLISH_BENCHMARK, "veena-kavya", apply_memory=False)
        self.assertEqual(talaffuz_tutor.compute_latin_alpha_ratio(k_prep["final_text"])["latin_ratio"], 0.0)
        self.assertIn("ग़ज़ल", k_prep["final_text"])

    def test_studio_ui_script_selector_and_hinglish_pill(self) -> None:
        html_txt = (REPO_ROOT / "static" / "index.html").read_text(encoding="utf-8")
        app_js = (REPO_ROOT / "static" / "app.js").read_text(encoding="utf-8")
        studio_js = (REPO_ROOT / "static" / "script_studio.js").read_text(encoding="utf-8")

        self.assertIn("हिंदी (Devanagari Audio)", html_txt)
        self.assertIn("اردو (Urdu Nastaliq Audio)", html_txt)
        self.assertIn("Hinglish detected — Auto-converting to हिंदी / اردو for authentic recitation", html_txt)
        self.assertIn("inspectAutoConvertedNuqtaScript()", html_txt)
        self.assertIn("inspectStageAutoConvertedNuqtaScript()", html_txt)

        # No UI option to recite in Hinglish or filter by en-IN Hinglish audio voices
        self.assertNotIn("reciteScriptHinglish", html_txt)
        self.assertNotIn("v-lang-hinglish", html_txt)
        self.assertNotIn("stageScriptBtn-hinglish", html_txt)
        self.assertNotIn('<option value="Hinglish">', html_txt)
        self.assertNotIn('"en-IN-PrabhatNeural"', studio_js)
        self.assertIn("function inspectAutoConvertedNuqtaScript(", app_js)
        self.assertIn("function syncHinglishAutoConvertPills(", app_js)


if __name__ == "__main__":
    unittest.main()
