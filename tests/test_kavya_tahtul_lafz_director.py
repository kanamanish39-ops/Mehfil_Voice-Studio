"""
Verification suite for Kavya (Signature Studio) Taht-ul-Lafz Recitation Director,
Hindi/Urdu Talaffuz Normalizer, Multi-Provider SSML/Segment Adapters,
UI Recitation Style Presets, and Security/No-Secret-Leak Guards.
"""

from __future__ import annotations

import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import xml.etree.ElementTree as ET

from fastapi.testclient import TestClient
from pydub import AudioSegment

import backend.config
import main
from backend import (
    kavya_director_prompt,
    kavya_recitation_director,
    kavya_talaffuz,
    tts_engine,
)
from backend.services import supabase_service

ROOT_DIR = Path(__file__).resolve().parent.parent


def _tone_segment(ms: int = 420, freq: float = 260.0, sr: int = 44100) -> AudioSegment:
    import math
    n_samples = int(sr * (ms / 1000.0))
    samples = [int(11000 * math.sin(2.0 * math.pi * freq * (i / sr))) for i in range(n_samples)]
    return AudioSegment(struct.pack(f"<{n_samples}h", *samples), frame_rate=sr, sample_width=2, channels=1)


class TestKavyaTahtulLafzDirector(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(main.app)

    def test_01_director_prompt_archetype_rules_and_3_presets(self) -> None:
        prompt_on = kavya_director_prompt.build_kavya_director_system_prompt(
            style_key="kavi_sammelan",
            mehfil_emphasis=True,
            poem_form="ghazal",
            emotion_key="ishq",
        )
        self.assertIn("classic Taht-ul-Lafz (elevated spoken-word) tradition", prompt_on)
        self.assertIn("high and clear Soprano timbre", prompt_on)
        self.assertIn("Misra-e-Ula", prompt_on)
        self.assertIn("Misra-e-Sani", prompt_on)
        self.assertIn("Emotional Restraint", prompt_on)
        self.assertIn("Natural Micro-Pauses", prompt_on)
        self.assertIn("Behr & Flow", prompt_on)
        self.assertIn("ACTIVE (ON)", prompt_on)

        p_taht = kavya_director_prompt.get_kavya_recitation_style_preset("taht_ul_lafz")
        p_shab = kavya_director_prompt.get_kavya_recitation_style_preset("shab_e_mehfil")
        p_kavi = kavya_director_prompt.get_kavya_recitation_style_preset("kavi_sammelan")
        self.assertEqual((p_taht["base_speed"], p_taht["ssml_pitch_str"], p_taht["misra_pause_ms"], p_taht["sher_pause_ms"]), (0.91, "+4Hz", 600, 2400))
        self.assertEqual((p_shab["base_speed"], p_shab["ssml_pitch_str"], p_shab["misra_pause_ms"], p_shab["sher_pause_ms"]), (0.87, "+3Hz", 700, 2600))
        self.assertEqual((p_kavi["base_speed"], p_kavi["ssml_pitch_str"], p_kavi["misra_pause_ms"], p_kavi["sher_pause_ms"]), (0.93, "+4.5Hz", 580, 2350))

    def test_02_talaffuz_nuqta_izafat_and_punctuation_preservation(self) -> None:
        raw_hi = (
            "वक्त की खामोशी में दर्द-ए-दिल का जिक्र, गुजारिश और इंतजार?\n"
            "फकत ख्वाब में जिंदगी, गम, नज्म, करीब, खुदा, लफ्ज, गजल, आशिक और महफिल... शब-ए-गम — दिल-ए-नादाँ।"
        )
        res = kavya_talaffuz.normalize_kavya_talaffuz(raw_hi, apply_memory=False)
        out = res["normalized_text"]
        self.assertTrue(res["voice_locked_hi_in"])
        self.assertEqual(res["engine_voice"], "hi-IN-SwaraNeural")
        # UI input text remains untouched
        self.assertEqual(res["original_text"], raw_hi)
        # All mandatory nuqtas restored
        for expected in ("वक़्त", "ख़ामोशी", "ज़िक्र", "गुज़ारिश", "इंतज़ार?", "फ़क़त", "ख़्वाब", "ज़िंदगी", "ग़म", "नज़्म", "क़रीब", "ख़ुदा", "लफ़्ज़", "ग़ज़ल", "आशिक़", "महफ़िल"):
            self.assertIn(expected, out, msg=f"Missing {expected!r} in {out!r}")
        # Smooth izafat linking
        for iz in ("दर्दे-दिल", "शबे-ग़म", "दिले-नादाँ"):
            self.assertIn(iz, out, msg=f"Missing izafat link {iz!r} in {out!r}")
        # Poetic punctuation preserved (?, ..., —, ।, ,)
        self.assertIn("?", out)
        self.assertIn("...", out)
        self.assertIn("—", out)
        self.assertIn(",", out)
        self.assertTrue(out.endswith("।"))

        # Hinglish + Urdu Nastaliq both normalize to dotted Devanagari cleanly
        hg_res = kavya_talaffuz.normalize_kavya_talaffuz("khamoshi mein dard-e-dil aur ishq-e-haqeeqi yaad-e-maazi safar-e-zindagi", apply_memory=False)
        self.assertIn("ख़ामोशी", hg_res["normalized_text"])
        self.assertIn("दर्दे-दिल", hg_res["normalized_text"])
        self.assertIn("इश्क़े-हक़ीक़ी", hg_res["normalized_text"])
        self.assertIn("यादे-माज़ी", hg_res["normalized_text"])
        self.assertIn("सफ़रे-ज़िंदगी", hg_res["normalized_text"])

    def test_03_two_couplet_ghazal_qataa_nazm_and_ssml_adapters(self) -> None:
        ghazal_2couplet = (
            "खामोशी में भी इक गजल छिपी होती है,\n"
            "दर्द-ए-दिल से हर शब सजी होती है।\n\n"
            "वक़्त के साथ यादें धुँधली होती हैं,\n"
            "सब्र से ज़िंदगी मगर संभली होती है।"
        )
        plan = kavya_recitation_director.plan_kavya_recitation(
            ghazal_2couplet,
            style_key="taht_ul_lafz",
            emotion_key="neutral",
            mehfil_emphasis=False,
        )
        self.assertEqual(plan["poem_form"], "ghazal")
        self.assertTrue(plan["has_shared_radif"])
        self.assertIn("होती है", plan["radif"])
        self.assertEqual(plan["lines"][0]["role"], "misra_e_ula")
        self.assertEqual(plan["lines"][0]["pause_after_ms"], 600)
        self.assertEqual(plan["lines"][1]["role"], "misra_e_sani")
        self.assertEqual(plan["lines"][1]["pause_after_ms"], 2400)
        self.assertEqual(plan["lines"][1]["rate_str"], "-10%")
        self.assertEqual(plan["lines"][1]["tail_rate_str"], "-14%")
        self.assertEqual(plan["lines"][1]["tail_ssml_pitch_str"], "+2.5Hz")
        self.assertIn("मगर", [s["word"] for s in plan["lines"][3]["turning_word_splits"]])

        # Valid XML SSML document with <break>, nested <prosody>, and tender intimacy
        root = ET.fromstring(plan["ssml"])
        self.assertTrue(root.tag.endswith("speak"))
        self.assertIn("<break time='600ms'/>", plan["ssml"])
        self.assertIn("<break time='2400ms'/>", plan["ssml"])
        self.assertIn("<break time='220ms'/>", plan["ssml"])
        self.assertIn("pitch='+2.5Hz'", plan["ssml"])

        # Mehfil Emphasis adds soft 450ms repeat unit
        rep_plan = kavya_recitation_director.plan_kavya_recitation(
            ghazal_2couplet,
            style_key="kavi_sammelan",
            mehfil_emphasis=True,
        )
        self.assertTrue(any(u.get("is_repeat_misra") for u in rep_plan["units"] if u.get("type") == "phrase"))
        self.assertIn("<break time='450ms'/>", rep_plan["ssml"])

        # Qataa 650ms anticipatory pause before Line 4 + Nazm 2000ms stanza break
        qataa = "चाँद चुप है रात में,\nतारा सुनता बात,\nदिल कहता धीरे से,\nतेरा ही है साथ।"
        q_plan = kavya_recitation_director.plan_kavya_recitation(qataa, style_key="taht_ul_lafz")
        self.assertEqual(q_plan["poem_form"], "qataa")
        self.assertTrue(any(u.get("pause_type") == "qataa_anticipation" and u.get("duration_ms") == 650 for u in q_plan["units"]))

        nazm = "लम्हा लम्हा\nरात ढलती है\nख़ामोशी चलती है\n\nसुबह की किरण\nमुस्कुराती है।"
        n_plan = kavya_recitation_director.plan_kavya_recitation(nazm, style_key="taht_ul_lafz")
        self.assertEqual(n_plan["poem_form"], "nazm")
        self.assertTrue(any(u.get("pause_type") == "stanza" and u.get("duration_ms") == 2000 for u in n_plan["units"]))

        # Provider adapters
        gem = kavya_recitation_director.adapt_kavya_plan_for_provider(plan, provider="gemini_tts")
        az = kavya_recitation_director.adapt_kavya_plan_for_provider(plan, provider="azure")
        elv = kavya_recitation_director.adapt_kavya_plan_for_provider(plan, provider="elevenlabs")
        self.assertEqual(gem["mode"], "style_prompt_segments")
        self.assertIn("Taht-ul-Lafz", gem["style_prompt"])
        self.assertEqual(az["mode"], "ssml")
        self.assertEqual(elv["mode"], "timed_units")

    def test_04_sample_and_synthesize_cache_style_and_no_secret_leaks(self) -> None:
        # Cache keys must change cleanly across reciter_style and mehfil_emphasis
        k1 = tts_engine.compute_tts_cache_key("दिल", "veena-kavya", "neutral", reciter_style="taht_ul_lafz", mehfil_emphasis=False)
        k2 = tts_engine.compute_tts_cache_key("दिल", "veena-kavya", "neutral", reciter_style="shab_e_mehfil", mehfil_emphasis=False)
        k3 = tts_engine.compute_tts_cache_key("दिल", "veena-kavya", "neutral", reciter_style="taht_ul_lafz", mehfil_emphasis=True)
        self.assertEqual(len({k1, k2, k3}), 3)

        # Sample & Synthesize endpoints honor style presets + mehfil emphasis identically
        captured = []

        async def _fake_edge(text, voice, rate_str, pitch_str, volume_str="+0%", **kwargs):
            captured.append({"text": text, "voice": voice, "rate_str": rate_str, "pitch_str": pitch_str, "vol": volume_str})
            return _tone_segment(ms=380)

        with tempfile.TemporaryDirectory() as tmpdir:
            orig_store = supabase_service._LOCAL_STORE_PATH
            supabase_service._LOCAL_STORE_PATH = Path(tmpdir) / "dir_quota.json"
            try:
                tts_engine.invalidate_tts_audio_cache("director_test")
                with (
                    patch("backend.local_indic_tts.is_local_indic_tts_available", return_value=False),
                    patch("backend.tts_engine.synthesize_phrase_edge_tts", side_effect=_fake_edge),
                ):
                    poem = "खामोशी में एक गजल छिपी है,\nदर्द-ए-दिल से शब-ए-गम सजी है।"
                    r_samp = self.client.post("/api/sample", json={
                        "script": poem,
                        "voice": "veena-kavya",
                        "reciter_style": "shab_e_mehfil",
                        "mehfil_emphasis": True,
                        "add_ambient": False,
                        "bypass_cache": True,
                    })
                    r_syn = self.client.post("/api/tts/synthesize", json={
                        "script": poem,
                        "voice": "veena-kavya",
                        "reciter_style": "shab_e_mehfil",
                        "mehfil_emphasis": True,
                        "add_ambient": False,
                        "bypass_cache": True,
                    })
                    self.assertEqual(r_samp.status_code, 200, r_samp.text)
                    self.assertEqual(r_syn.status_code, 200, r_syn.text)
                    kd = r_syn.json()["playback_meta"]["kavya_director"]
                    self.assertEqual(kd["recitation_style"], "shab_e_mehfil")
                    self.assertTrue(kd["mehfil_emphasis"])
                    self.assertEqual(kd["pauses_ms"]["misra"], 700)
                    self.assertEqual(kd["pauses_ms"]["sher"], 2600)
                    # Repeat trigger increased phrase count from 2 -> 3 per request (>=6 calls total)
                    self.assertGreaterEqual(len(captured), 6)
                    for fn in (r_samp.json().get("filename"), r_syn.json().get("filename")):
                        if fn:
                            (backend.config.OUTPUT_STATIC_DIR / fn).unlink(missing_ok=True)
            finally:
                supabase_service._LOCAL_STORE_PATH = orig_store

        # UI controls & zero client secret leaks + production owner guard intact
        html_txt = (ROOT_DIR / "static" / "index.html").read_text(encoding="utf-8")
        app_txt = (ROOT_DIR / "static" / "app.js").read_text(encoding="utf-8")
        for ui_tok in ("style-pill-taht_ul_lafz", "style-pill-shab_e_mehfil", "style-pill-kavi_sammelan", "mehfilEmphasisToggleBtn", "Repeat Key Misra"):
            self.assertIn(ui_tok, html_txt)
        for js_tok in ("setKavyaRecitationStyle", "toggleMehfilEmphasis", "KAVYA_RECITATION_STYLE_PRESETS"):
            self.assertIn(js_tok, app_txt)
        for cf in list((ROOT_DIR / "static").glob("*.js")) + [ROOT_DIR / "static" / "index.html"]:
            c = cf.read_text(encoding="utf-8")
            for forbidden in ("AZURE_SPEECH_KEY", "TOKEN_ENCRYPTION_KEY", "SUPABASE_SERVICE_ROLE_KEY", "WHATSAPP_GATEWAY_TOKEN"):
                self.assertNotIn(forbidden, c)

        # Verify Kavya lock under hosted proxy conditions still fails closed (403)
        with patch.dict(os.environ, {"VERCEL": "1", "OWNER_ALLOWED_IG_USERNAMES": "mehfilvoicestudio"}, clear=False):
            locked_resp = self.client.post("/api/tts/synthesize", json={"script": "दिल", "voice": "veena-kavya"})
            self.assertIn(locked_resp.status_code, (401, 403))
            self.assertEqual(locked_resp.headers.get("cache-control"), "no-store, no-cache, must-revalidate, private")

    def test_05_kavya_dry_vocal_edge_calibration_and_anchor_consistency(self) -> None:
        from backend import emotion_engine

        # Nominal Taht-ul-Lafz (-9%, +4Hz) maps to Swara de-nasalized dry-vocal calibration (+3%, -10Hz)
        self.assertEqual(emotion_engine.calibrate_kavya_edge_tts_prosody("-9%", "+4Hz"), ("+3%", "-10Hz"))
        # Sani landing deceleration (-14%, +3Hz) preserves relative -5% slowing and -1Hz drop
        self.assertEqual(emotion_engine.calibrate_kavya_edge_tts_prosody("-14%", "+3Hz"), ("-2%", "-11Hz"))
        # Safe clamping
        self.assertEqual(emotion_engine.calibrate_kavya_edge_tts_prosody("-45%", "-10Hz"), ("-30%", "-22Hz"))

        # Dry-vocal Edge-TTS EQ differs measurably from local Veena EQ and produces valid PCM
        dry_eq = emotion_engine.KAVYA_EDGE_DRY_VOCAL_EQ_FILTERS["studio_warm"]
        self.assertIn("equalizer=f=1120:t=q:w=1.8:g=-10.5", dry_eq)
        self.assertIn("equalizer=f=2150:t=q:w=1.1:g=-4.5", dry_eq)
        self.assertIn("equalizer=f=5500:t=q:w=1.2:g=-5.0", dry_eq)
        tone = _tone_segment(ms=650, freq=260.0)
        edge_master = emotion_engine.apply_kavya_signature_mastering(tone, "neutral", engine_backend="edge_tts")
        veena_master = emotion_engine.apply_kavya_signature_mastering(tone, "neutral", engine_backend="local_veena")
        self.assertGreater(len(edge_master), 600)
        self.assertNotEqual(edge_master.raw_data[:4096], veena_master.raw_data[:4096])

    def test_06_classic_urdu_mushaira_and_shuddh_hindi_lehja_mastery(self) -> None:
        from backend import kavya_talaffuz

        # 1. Classical Urdu mushaira Devanagari: nuqtas, izafat (vowel/matra stems), atf (-ओ-), zero fake nuqtas on ग़/ग
        ur_dev = (
            "महफिल-ए-शब में दर्द-ओ-गम का एहसास बाकी है, चेहरा मोहताज-ए-नजर नहीं।\n"
            "अहल-ए-दिल जानते हैं रस्म-ए-वफा, चश्म-ए-नम में छुपी है शब-ओ-रोज की दास्तान।\n"
            "तहजीब के शहर में जहर सा फैला है, खुदगर्ज जमाने में बदगुमानी और गफलत न कर।\n"
            "काफिला गुजर गया, फजा में गजल का आगाज, परवाज, तखल्लुस, काफिया, रदीफ और मकता बाकी है।"
        )
        out_ur = kavya_talaffuz.normalize_kavya_talaffuz(ur_dev, apply_memory=False)["normalized_text"]
        for expected in (
            "महफ़िले-शब", "दर्दो-ग़म", "बाक़ी", "मोहताजे-नज़र",
            "अहले-दिल", "रस्मे-वफ़ा", "चश्मे-नम", "शबो-रोज़",
            "तहज़ीब", "ज़हर", "ख़ुदग़र्ज़", "ज़माने", "बदगुमानी", "ग़फ़लत",
            "क़ाफ़िला", "गुज़र", "फ़ज़ा", "आग़ाज़", "परवाज़",
            "तख़ल्लुस", "क़ाफ़िया", "रदीफ़", "मक़ता",
        ):
            self.assertIn(expected, out_ur, msg=f"Missing Urdu lehja token {expected!r} in: {out_ur}")
        # Verify authentic gāf (گ) words never get false غ nuqtas
        self.assertNotIn("बदग़ुमानी", out_ur)
        self.assertNotIn("ग़ुज़र", out_ur)

        # 2. Shuddh Hindi Kavi Sammelan: Chandrabindu & Sanskritic orthography
        hi_shuddh = "श्रृंगार नहीं, उज्वल चांदनी में आंखों के आंसू, सांसों की गूंज और तन्हाइयां हैं।"
        out_hi = kavya_talaffuz.normalize_kavya_talaffuz(hi_shuddh, apply_memory=False)["normalized_text"]
        for expected in ("शृंगार", "उज्ज्वल", "चाँदनी", "आँखों", "आँसू", "साँसों", "गूँज", "तन्हाइयाँ"):
            self.assertIn(expected, out_hi, msg=f"Missing Shuddh Hindi lehja token {expected!r} in: {out_hi}")

        # 3. Nastaliq Urdu: initial Ain+Alif (عام -> आम, never अआम), izafat zer, spaced بے prefix
        ur_nast = "وقتِ رخصت چشمِ نم میں دردِ دل، تمہارے حسن کے چرچے عام ہیں، یہ زمانہ بے حیا بہت ہے۔"
        out_nast = kavya_talaffuz.normalize_kavya_talaffuz(ur_nast, apply_memory=False)["normalized_text"]
        for expected in ("वक़्ते-रुख़सत", "चश्मे-नम", "दर्दे-दिल", "चर्चे", "आम", "ज़माना", "बेहया"):
            self.assertIn(expected, out_nast, msg=f"Missing Nastaliq token {expected!r} in: {out_nast}")
        self.assertNotIn("अआम", out_nast)
        self.assertNotIn("चशमे", out_nast)

        # 4. Hinglish inflections & mushaira compounds (gayin -> गईं, never गायीं)
        hg = "dard-e-dil aur shab-o-roz ki tanhaaiyan, faqat khamoshiyan rah gayin, ahl-e-dil aur rasm-e-wafa."
        out_hg = kavya_talaffuz.normalize_kavya_talaffuz(hg, apply_memory=False)["normalized_text"]
        for expected in ("दर्दे-दिल", "शबो-रोज़", "तन्हाइयाँ", "फ़क़त", "ख़ामोशियाँ", "गईं", "अहले-दिल", "रस्मे-वफ़ा"):
            self.assertIn(expected, out_hg, msg=f"Missing Hinglish lehja token {expected!r} in: {out_hg}")
        self.assertNotIn("गायीं", out_hg)

