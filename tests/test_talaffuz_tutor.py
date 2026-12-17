"""
Comprehensive Verification Suite for Universal Hindi & Urdu Poetry & Talaffuz Tutor
(`PoetryTalaffuzTutor`, `talaffuz_lexicon.json`, Dual-Script Memory Sync, and Ustad-e-Talaffuz UI/API).
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import re
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydub import AudioSegment

import backend.config
import main
from backend import phonetic_memory, poetry_voice_trainer, talaffuz_tutor, voice_profiles, voice_registry

KAVYA_SAMPLE_LINE = "क़यामत की ख़ामोशी में एक ग़ज़ल सुनाऊँ, इश्क़ की मंज़िल पर फ़रियाद लिख जाऊँ।"
KAVYA_BASELINE_HASH = "a622ac456b21b1e9"


def _tone_segment(ms: int = 380, freq: float = 230.0, sr: int = 44100) -> AudioSegment:
    n_samples = int(sr * (ms / 1000.0))
    samples = [int(12000 * math.sin(2.0 * math.pi * freq * (i / sr))) for i in range(n_samples)]
    pcm = struct.pack(f"<{n_samples}h", *samples)
    return AudioSegment(pcm, frame_rate=sr, sample_width=2, channels=1)


class TestTalaffuzTutor(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(main.app)

    def test_lexicon_500_plus_and_stage1_nuqta_shield(self) -> None:
        summary = talaffuz_tutor.get_lexicon_summary()
        self.assertGreaterEqual(summary["count"], 500)
        shield = talaffuz_tutor.PoetryTalaffuzTutor.run_nuqta_shield_assertions()
        self.assertTrue(shield["ok"])

        # Hard-J safety: pure Sanskrit/Hindi J words must NOT be converted to ज़ automatically
        hard_j_res = talaffuz_tutor.PoetryTalaffuzTutor.prepare(
            "राज और मोहताज का अंदाज अलग है, नजर में जिंदगी जरूर चमकती है।",
            "pandit_madhur",
            apply_memory=False,
        )
        self.assertNotIn("ज़", hard_j_res["final_text"])

    def test_five_stages_nuqta_izafat_schwa_and_urdu_vocalization(self) -> None:
        poem = (
            "गजल और वक्त में खुद को कयामत से बचाया, फर्क बस इतना था कि गम को दर्द-ए-दिल बनाया,\n"
            "शाम-ए-ग़म में जुनून-ए-जवानी की मुहब्बत और तह्त-उल-लफ़्ज़ मुसलसल सुनाया।\n\n"
            "खामोशी में नज़्म, अक्स, रक़्स और सब्र का क़ब्र तक सफर निभाया।"
        )

        # Devanagari voices restore nuqtas + smooth izafat
        for dev_voice in ("pandit_madhur", "devi_swara"):
            res = talaffuz_tutor.PoetryTalaffuzTutor.prepare(poem, dev_voice, apply_memory=False)
            self.assertEqual(res["target_script"], "devanagari")
            self.assertFalse(res["kavya_locked"])
            for tok in ("ग़ज़ल", "वक़्त", "क़यामत", "फ़र्क़", "ग़म", "दर्दे-दिल", "शामे-ग़म", "जुनूने-जवानी", "तहतुल-लफ़्ज़", "ख़ामोशी", "सफ़र", "क़ब्र"):
                self.assertIn(tok, res["final_text"], msg=f"Missing {tok!r} for {dev_voice}: {res['final_text']}")
            self.assertGreaterEqual(res["pause_summary"]["misra_count"], 1)
            self.assertGreaterEqual(res["pause_summary"]["sher_count"], 1)
            self.assertIn("[breath", res["pause_sculpted_text"])
            self.assertIn("[sher pause", res["pause_sculpted_text"])

        # Urdu voices emit vocalized Urdu Nastaliq (zabar/zer/pesh/tashdeed) + authentic izafat zer
        for ur_voice in ("ustad_salman", "mirza_asad", "begum_gul", "uzma_dehlavi"):
            res = talaffuz_tutor.PoetryTalaffuzTutor.prepare(poem, ur_voice, apply_memory=False)
            self.assertEqual(res["target_script"], "urdu")
            self.assertFalse(re.search(r"[\u0900-\u097FA-Za-z]", res["final_text"]))
            for ur_voc in ("غَزَل", "وَقْت", "قَیامَت", "مُحَبَّت", "مُسَلْسَل", "دَرْدِ دِل", "شامِ غَم", "جُنُونِ جَوانِی", "تَحْتُ اللَّفْظ"):
                self.assertIn(ur_voc, res["final_text"], msg=f"Missing vocalized Urdu {ur_voc!r} for {ur_voice}: {res['final_text']}")

        # Retired Hinglish aliases route cleanly to Urdu Nastaliq without script/Roman leakage
        for hg_voice in ("kabir_mehfil", "meera_raat"):
            res = talaffuz_tutor.PoetryTalaffuzTutor.prepare(poem, hg_voice, apply_memory=False)
            self.assertEqual(res["target_script"], "urdu")
            self.assertFalse(re.search(r"[\u0900-\u097FA-Za-z]", res["final_text"]))
            for ur_voc in ("غَزَل", "وَقْت", "قَیامَت"):
                self.assertIn(ur_voc, res["final_text"])

    def test_kavya_profile_preserved_and_prerepaired(self) -> None:
        # Kavya receives strictly NFC Dotted Devanagari (0% Hinglish) while keeping model/pitch/rate/EQ untouched
        k_base = talaffuz_tutor.PoetryTalaffuzTutor.prepare(KAVYA_SAMPLE_LINE, "veena-kavya", apply_memory=False)
        self.assertTrue(k_base["kavya_locked"])
        self.assertFalse(re.search(r"[A-Za-z]", k_base["final_text"]))
        self.assertEqual(k_base["final_text"], KAVYA_SAMPLE_LINE)
        self.assertEqual(hashlib.sha256(k_base["final_text"].encode("utf-8")).hexdigest()[:16], "1e3e8dd02643f770")

        # Undotted + hyphenated izafat input is cleaned by Stage 3 & passed natively as NFC Dotted Devanagari
        k_raw = talaffuz_tutor.PoetryTalaffuzTutor.prepare("गजल, वक्त, दर्द-ए-दिल, तह्त-उल-लफ़्ज़", "veena-kavya", apply_memory=False)
        self.assertIn("ग़ज़ल", k_raw["stage3_text"])
        self.assertIn("वक़्त", k_raw["stage3_text"])
        self.assertIn("दर्दे-दिल", k_raw["stage3_text"])
        self.assertIn("तहतुल-लफ़्ज़", k_raw["stage3_text"])
        self.assertIn("ग़ज़ल", k_raw["final_text"])
        self.assertNotIn("ghazal", k_raw["final_text"].lower())

        # Underlying Lyric Soprano calibration params remain intact
        k_meta = voice_registry.resolve_voice_info("veena-kavya")
        k_prof = voice_profiles.get_voice_acoustic_profile("veena-kavya")
        self.assertEqual(k_meta["synthesis_voice_id"], "kavya")
        self.assertEqual(k_meta["fallback_voice_id"], "hi-IN-SwaraNeural")
        self.assertEqual(k_prof["rate_offset"], -9)
        self.assertEqual(k_prof["pitch_offset"], 4)
        self.assertIn("highpass=f=100", k_prof["eq_filter"])

    def test_one_click_teach_all_agents_dual_script_memory(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            orig_json = phonetic_memory.MEMORY_FILE
            orig_db = phonetic_memory.MEMORY_DB_FILE
            phonetic_memory.MEMORY_FILE = Path(tmpdir) / "pronunciation_memory.json"
            phonetic_memory.MEMORY_DB_FILE = Path(tmpdir) / "pronunciation_memory.db"
            phonetic_memory._MEMORY_CACHE = None
            try:
                res = phonetic_memory.save_memory_rule(
                    "कदम",
                    "क़दम्",
                    rule_note="Teach all Hindi + Urdu agents",
                    voice_locale="hi-IN",
                )
                self.assertTrue(res["dual_script_synced"])
                item = res["item"]
                self.assertTrue(item["paired_devanagari"])
                self.assertTrue(item["paired_urdu"])
                self.assertTrue(item["paired_urdu_vocalized"])

                # Both Hindi and Urdu agents receive the trained correction simultaneously
                hi_out = talaffuz_tutor.PoetryTalaffuzTutor.prepare("तेरे कदम की आहट", "pandit_madhur", apply_memory=True)
                ur_out = talaffuz_tutor.PoetryTalaffuzTutor.prepare("तेरे कदम की आहट", "begum_gul", apply_memory=True)
                self.assertIn("क़दम्", hi_out["final_text"])
                self.assertTrue(item["paired_urdu"] in ur_out["unvocalized_urdu_text"] or item["paired_urdu_vocalized"] in ur_out["final_text"])
            finally:
                phonetic_memory.MEMORY_FILE = orig_json
                phonetic_memory.MEMORY_DB_FILE = orig_db
                with phonetic_memory._MEMORY_LOCK:
                    phonetic_memory._MEMORY_CACHE = None

    def test_api_endpoints_pipeline_wiring_and_ui_hooks(self) -> None:
        # 1. /api/tutor/xray
        xray = self.client.post(
            "/api/tutor/xray",
            json={"script": "गजल और वक्त का दर्द-ए-दिल\nतह्त-उल-लफ़्ज़ लिखूँ।", "voice_id": "begum_gul"},
        )
        self.assertEqual(xray.status_code, 200, msg=xray.text)
        xdata = xray.json()
        self.assertTrue(xdata["success"])
        self.assertEqual(xdata["target_script"], "urdu")
        self.assertIn("غَزَل", xdata["final_text"])
        self.assertIn("وَقْت", xdata["final_text"])
        self.assertIn("دَرْدِ دِل", xdata["final_text"])
        self.assertGreaterEqual(len(xdata["corrections"]), 3)

        # 2. /api/tutor/lexicon
        lex_res = self.client.get("/api/tutor/lexicon?q=ग़ज़ल")
        self.assertEqual(lex_res.status_code, 200)
        self.assertGreaterEqual(lex_res.json()["count"], 500)
        self.assertGreaterEqual(lex_res.json()["matched_count"], 1)

        # 3. /api/tutor/calibrate-all
        cal_res = self.client.post("/api/tutor/calibrate-all", json={})
        self.assertEqual(cal_res.status_code, 200)
        cdata = cal_res.json()
        self.assertTrue(cdata["kavya_locked"])
        self.assertGreaterEqual(cdata["total_voices"], 8)
        self.assertEqual(cdata["failed_count"], 0, msg=f"Failed voices: {[r for r in cdata['results'] if not r['passed']]}")

        # 4. /api/synthesize & /api/tts/preview-word pass through tutor cleanly
        from backend.services import supabase_service
        async def _fake_edge(*args, **kwargs):
            return _tone_segment(ms=350)

        with tempfile.TemporaryDirectory() as tmpquota:
            orig_store = supabase_service._LOCAL_STORE_PATH
            supabase_service._LOCAL_STORE_PATH = Path(tmpquota) / "tutor_quota.json"
            try:
                with (
                    patch("backend.local_indic_tts.is_local_indic_tts_available", return_value=False),
                    patch("backend.tts_engine.synthesize_phrase_edge_tts", side_effect=_fake_edge),
                ):
                    syn = self.client.post(
                        "/api/synthesize",
                        json={"script": "गजल और दर्द-ए-दिल।", "voice": "devi_swara", "add_ambient": False},
                    )
            finally:
                supabase_service._LOCAL_STORE_PATH = orig_store
        self.assertEqual(syn.status_code, 200, msg=syn.text)
        s_json = syn.json()
        tutor_meta = s_json["playback_meta"].get("talaffuz_tutor") or {}
        self.assertEqual(tutor_meta.get("target_script"), "devanagari")
        self.assertIn("ग़ज़ल", tutor_meta.get("final_text", ""))
        self.assertIn("दर्दे-दिल", tutor_meta.get("final_text", ""))
        if s_json.get("filename"):
            (backend.config.OUTPUT_STATIC_DIR / s_json["filename"]).unlink(missing_ok=True)

        # 5. Frontend Ustad-e-Talaffuz X-Ray UI & JS hooks check (Stage Trainer removed from Recite Master)
        html_txt = (backend.config.STATIC_DIR / "index.html").read_text(encoding="utf-8")
        js_txt = (backend.config.STATIC_DIR / "app.js").read_text(encoding="utf-8")
        for hook in ("toggleTutorXrayBtn", "tutorXrayPanel"):
            self.assertIn(hook, html_txt)
        self.assertNotIn('id="stageTalaffuzFixer"', html_txt)
        for js_hook in ("function toggleTutorXrayPanel(", "function refreshTutorXray(", "function runAllVoicesCalibration(", "/api/tutor/xray", "/api/tutor/calibrate-all"):
            self.assertIn(js_hook, js_txt)


if __name__ == "__main__":
    unittest.main()
