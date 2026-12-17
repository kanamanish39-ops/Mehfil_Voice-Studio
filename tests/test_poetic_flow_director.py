import io
import math
import struct
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from pydub import AudioSegment

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import main
from backend import tts_engine
from backend.phonetic_memory import delete_memory_rule, list_memory_rules, save_memory_rule
from backend.poetic_flow_director import (
    build_flow_recitation_units,
    healPoeticSpelling,
    heal_poetic_spelling,
    planPoeticFlow,
    plan_poetic_flow,
)
from backend.services.script_converter import convert_script
from backend.voice_profiles import DISTINCT_VOICE_ACOUSTIC_PROFILES
from backend.voice_registry import CURATED_POETIC_METADATA


def _make_speech_pcm(duration_ms: int = 800, f0: float = 210.0) -> AudioSegment:
    sr = 44100
    n = int(sr * (duration_ms / 1000.0))
    buf = io.BytesIO()
    for i in range(n):
        t = i / sr
        env = min(1.0, i / 350.0) * min(1.0, (n - i) / 350.0)
        val = (0.55 * math.sin(2.0 * math.pi * f0 * t) + 0.25 * math.sin(2.0 * math.pi * (2.0 * f0) * t)) * env
        buf.write(struct.pack("<h", max(-32767, min(32767, int(val * 18000)))))
    return AudioSegment(data=buf.getvalue(), sample_width=2, frame_rate=sr, channels=1)


class TestPoeticFlowDirector(unittest.TestCase):
    def setUp(self) -> None:
        self._created_files: list[Path] = []
        tts_engine.invalidate_tts_audio_cache("flow_test_setup")

    def tearDown(self) -> None:
        tts_engine.invalidate_tts_audio_cache("flow_test_teardown")
        for p in self._created_files:
            try:
                p.unlink(missing_ok=True)
            except Exception:
                pass

    def test_01_typo_healing_and_all_four_error_classes(self) -> None:
        """
        Scenario 1: Confirms typo healing on 'खमोशी मे भी एक गजल छुपी है, दिल की भात अधूरी रह गई',
        plus gemination, broken splits, accidental joins, grammar cadence, poetic whitelist, and takhallus protection.
        """
        poem = "खमोशी मे भी एक गजल छुपी है, दिल की भात अधूरी रह गई"
        res = heal_poetic_spelling(poem, honor_memory=False)
        healed = res["healed_script"]
        self.assertIn("ख़ामोशी में भी एक ग़ज़ल छुपी है", healed)
        self.assertIn("दिल की बात अधूरी रह गई", healed)

        pairs = {(c["original"], c["corrected"]) for c in res["corrections"]}
        self.assertIn(("खमोशी", "ख़ामोशी"), pairs)
        self.assertIn(("मे", "में"), pairs)
        self.assertIn(("गजल", "ग़ज़ल"), pairs)
        self.assertIn(("भात", "बात"), pairs)

        # Gemination, dropped matras, broken split, accidental join, and context-aware 'कहनी' -> 'कहानी'
        mixed_errors = (
            "मोहबत और इंतजार में अधूरी कहनी रह गई,\n"
            "ख़ा मोशी में दिलकीबात अनकही रह गई,\n"
            "नैन हमारे रोये हियरा मोहे सताए ग़ालिब।"
        )
        res2 = healPoeticSpelling(mixed_errors, honor_memory=False)
        h2 = res2["healed_script"]
        self.assertIn("मोहब्बत", h2)
        self.assertIn("इंतज़ार", h2)
        self.assertIn("अधूरी कहानी", h2)
        self.assertIn("ख़ामोशी", h2)
        self.assertIn("दिल की बात", h2)
        # Poetic license & takhallus must stay untouched
        self.assertIn("नैन", h2)
        self.assertIn("हियरा", h2)
        self.assertIn("मोहे", h2)
        self.assertIn("ग़ालिब", h2)

        # Narrative vs verb distinction for 'कहनी' ('एक बात कहनी थी' must NOT become 'कहानी')
        verb_res = heal_poetic_spelling("मुझे तुमसे एक बात कहनी थी।", honor_memory=False)
        self.assertIn("कहनी थी", verb_res["healed_script"])

    def test_02_contextual_homophones_and_urdu_slips(self) -> None:
        """
        Scenario 2: Confirms contextual disambiguation for:
        - 'आज एक शेर सुनाता हूँ' (couplet -> शे'र / Urdu شعر) vs 'जंगल में शेर दहाड़ा' (lion -> शेर / Urdu شیر)
        - Urdu 'وکت کی نبض' -> 'وقت کی نبض', 'گزل' -> 'غزل', 'اشک' vs 'عشق'
        """
        couplet_res = heal_poetic_spelling("आज एक शेर सुनाता हूँ", honor_memory=False)
        self.assertEqual(couplet_res["healed_script"], "आज एक शे'र सुनाता हूँ")
        self.assertEqual(couplet_res["corrections"][0]["category"], "homophone")

        # Urdu conversion preserves poet couplet meaning 'شعر' while lion stays 'شیر'
        conv_couplet = convert_script(couplet_res["healed_script"], target_mode="urdu", apply_memory_check=False)
        self.assertIn("شعر", conv_couplet["converted_text"])

        lion_res = heal_poetic_spelling("जंगल में शेर दहाड़ा", honor_memory=False)
        self.assertEqual(lion_res["healed_script"], "जंगल में शेर दहाड़ा")
        self.assertEqual(len(lion_res["corrections"]), 0)
        conv_lion = convert_script(lion_res["healed_script"], target_mode="urdu", apply_memory_check=False)
        self.assertIn("شیر", conv_lion["converted_text"])

        # Urdu typos ('وکت' -> 'وقت', 'گزل' -> 'غزل')
        ur_res = heal_poetic_spelling("وکت کی نبض پر ایک گزل لکھی ہے", honor_memory=False)
        self.assertIn("وقت کی نبض", ur_res["healed_script"])
        self.assertIn("غزل", ur_res["healed_script"])

        # Medium-confidence Urdu اشک vs عشق swap suggestions
        tears_swap = heal_poetic_spelling("آنکھوں سے عشق بہے جاتے ہیں", honor_memory=False)
        self.assertTrue(any(s["original"] == "عشق" and s["corrected"] == "اشک" and s["confidence"] == "medium" for s in tears_swap["suggestions"]))

    def test_03_user_memory_and_keep_original_win_always(self) -> None:
        """
        User Memory rules in pronunciation_memory.json and Keep Original rejections
        always take higher priority than auto-healing.
        """
        tok = "तसवुरटेस्ट"
        saved_tok = save_memory_rule(tok, "तसव्वुर", rule_note="Custom Test Memory", language="hindi")
        saved_g = None
        already_has_gajal = any(r.get("original") == "गजल" for r in list_memory_rules())
        try:
            res = heal_poetic_spelling("तेरे खमोशी में भी प्यार है", rejected_words=["खमोशी"], honor_memory=True)
            self.assertIn("खमोशी", res["healed_script"])
            self.assertEqual(len(res["corrections"]), 0)

            if not already_has_gajal:
                saved_g = save_memory_rule("गजल", "ग़ज़ल-कस्टम", rule_note="Test override", language="hindi")
            mem_res = heal_poetic_spelling("एक गजल सुनाओ", honor_memory=True)
            self.assertEqual(mem_res["healed_script"], "एक गजल सुनाओ")
            self.assertGreaterEqual(mem_res["stats"]["skipped_by_memory"], 1)
        finally:
            if saved_tok and saved_tok.get("item", {}).get("id"):
                delete_memory_rule(saved_tok["item"]["id"])
            if saved_g and saved_g.get("item", {}).get("id"):
                delete_memory_rule(saved_g["item"]["id"])

    def test_04_enjambment_waqfa_and_punchline_flow_plan(self) -> None:
        """
        Scenario 3: Confirms enjambment detection (~180ms between flowing lines 1 & 2, ~1400ms stanza end),
        long-line (>7 words) syntactic waqfa chunks (180-260ms), punchline rate deceleration (-4% to -6%),
        and emphasis anchor identification.
        """
        nazm = (
            "वो पुरानी तस्वीर जो दीवार पर\n"
            "चुपचाप टंगी रहती है आज भी।\n"
            "ख़ामोशी के इस लंबे सफ़र में हम तन्हा चलते रहे बिना किसी हमसफ़र के,\n"
            "वक़्त की अदालत में ग़ज़ल हमारी कहानी बनेगी।"
        )
        plan = planPoeticFlow(nazm, emotion_key="neutral", emotion_intensity="balanced", is_kavya=False)
        self.assertEqual(plan["poem_structure"], "nazm")
        lines = plan["lines"]
        self.assertEqual(len(lines), 4)

        # Line 0 flows grammatically ("दीवार पर" -> "चुपचाप टंगी रहती है")
        self.assertTrue(lines[0]["enjambment_to_next"])
        self.assertGreaterEqual(lines[0]["pause_after_ms"], 150)
        self.assertLessEqual(lines[0]["pause_after_ms"], 220)
        self.assertEqual(lines[0]["badge"], "↳ flow")

        # Line 2 has >7 words -> split cleanly into waqfa_chunks without breaking postpositions
        self.assertGreater(len(lines[2]["waqfa_chunks"]), 1)
        self.assertGreaterEqual(lines[2]["waqfa_pause_ms"], 180)
        self.assertLessEqual(lines[2]["waqfa_pause_ms"], 260)

        # Final closing/punchline line gets deceleration (-4 to -6%) & emphasis words & sher-length pause metadata
        closing = lines[-1]
        self.assertIn(closing["role"], ("closing_line", "climax", "misra_e_sani"))
        self.assertLessEqual(closing["rate_offset_pct"], -4)
        self.assertGreaterEqual(closing["rate_offset_pct"], -6)
        self.assertTrue(closing["emphasis_words"])
        self.assertGreaterEqual(closing["pause_after_ms"], 1300)
        self.assertLessEqual(closing["pause_after_ms"], 1600)

        units = build_flow_recitation_units(plan)
        enj_pauses = [u for u in units if u.get("type") == "pause" and u.get("pause_type") == "enjambment"]
        self.assertTrue(enj_pauses and 150 <= enj_pauses[0]["duration_ms"] <= 220)

    def test_05_pipeline_synthesis_api_cache_and_kavya_regression(self) -> None:
        """
        Scenario 1 + 3 + 4 End-to-End:
        - Synthesize heals typos before TTS enters voice engine
        - Cache key changes cleanly when flow_director_enabled or rejected_spelling_words changes
        - POST /api/poetry/analyze-flow returns spelling diff + holistic flow plan
        - Kavya keeps 0/0 base offsets & untouched EQ while receiving healed text + smooth enjambment/sher timing
        """
        client = TestClient(main.app)
        captured_texts: list[dict] = []

        async def _mock_edge_tts(text, voice, rate_str="+0%", pitch_str="+0Hz", volume_str="+0%", **kwargs):
            captured_texts.append({
                "text": text,
                "voice": voice,
                "rate_str": rate_str,
                "pitch_str": pitch_str,
            })
            return _make_speech_pcm(duration_ms=750, f0=210.0)

        poem = "खमोशी मे भी एक गजल छुपी है,\nदिल की भात अधूरी रह गई।"

        # 1. Inspect analyze-flow endpoint
        af = client.post("/api/poetry/analyze-flow", json={
            "script": poem,
            "voice": "pandit_madhur",
            "emotion": "neutral",
        })
        self.assertEqual(af.status_code, 200, af.text)
        af_json = af.json()
        self.assertTrue(af_json["success"])
        self.assertIn("ख़ामोशी", af_json["healing"]["healed_script"])
        self.assertIn("ग़ज़ल", af_json["healing"]["healed_script"])
        self.assertIn("बात", af_json["healing"]["healed_script"])
        self.assertGreaterEqual(len(af_json["flow_plan"]["lines"]), 2)

        import tempfile
        from backend.services import supabase_service

        # 2. Full synthesis receives healed Dotted Devanagari & reports spelling_healer + flow_plan
        with tempfile.TemporaryDirectory() as tmpdir:
            orig_store = supabase_service._LOCAL_STORE_PATH
            supabase_service._LOCAL_STORE_PATH = Path(tmpdir) / "flow_quota_test.json"
            try:
                with patch("backend.tts_engine.synthesize_phrase_edge_tts", new=AsyncMock(side_effect=_mock_edge_tts)):
                    r1 = client.post("/api/tts/synthesize", json={
                        "script": poem,
                        "voice": "pandit_madhur",
                        "emotion": "neutral",
                        "speed": 1.0,
                        "pitch": 0,
                        "soundscape_id": "none",
                        "add_ambient": False,
                        "flow_director_enabled": True,
                    })
                    r2_rejected = client.post("/api/tts/synthesize", json={
                        "script": poem,
                        "voice": "pandit_madhur",
                        "emotion": "neutral",
                        "speed": 1.0,
                        "pitch": 0,
                        "soundscape_id": "none",
                        "add_ambient": False,
                        "flow_director_enabled": True,
                        "rejected_spelling_words": ["खमोशी"],
                    })
                    r3_flow_off = client.post("/api/tts/synthesize", json={
                        "script": poem,
                        "voice": "pandit_madhur",
                        "emotion": "neutral",
                        "speed": 1.0,
                        "pitch": 0,
                        "soundscape_id": "none",
                        "add_ambient": False,
                        "flow_director_enabled": False,
                    })

                    # 3. Kavya regression check (healed text + Lyric Soprano baseline -9% / +4Hz)
                    kavya_res = client.post("/api/tts/synthesize", json={
                        "script": "खमोशी मे भी एक गजल छुपी है।\nदिल की भात अधूरी रह गई।",
                        "voice": "veena-kavya",
                        "emotion": "neutral",
                        "speed": 0.91,
                        "pitch": 4,
                        "soundscape_id": "none",
                        "add_ambient": False,
                        "flow_director_enabled": True,
                    })
            finally:
                supabase_service._LOCAL_STORE_PATH = orig_store

        self.assertEqual(r1.status_code, 200, r1.text)
        self.assertEqual(r2_rejected.status_code, 200, r2_rejected.text)
        self.assertEqual(r3_flow_off.status_code, 200, r3_flow_off.text)
        self.assertEqual(kavya_res.status_code, 200, kavya_res.text)

        for resp in (r1, r2_rejected, r3_flow_off, kavya_res):
            self._created_files.append(tts_engine.OUTPUT_STATIC_DIR / resp.json()["filename"])

        meta1 = r1.json()["playback_meta"]
        meta2 = r2_rejected.json()["playback_meta"]
        meta3 = r3_flow_off.json()["playback_meta"]
        self.assertEqual(len({meta1["cache_key"], meta2["cache_key"], meta3["cache_key"]}), 3)

        # Ensure TTS spoke healed Devanagari words (not unhealed 'भात' or 'गजल')
        madhur_first_call = captured_texts[0]["text"]
        self.assertIn("ख़ामोशी", madhur_first_call)
        self.assertIn("ग़ज़ल", madhur_first_call)

        # Kavya Lyric Soprano calibration check
        self.assertEqual(CURATED_POETIC_METADATA["veena-kavya"].get("rate_offset", 0), -9)
        self.assertEqual(CURATED_POETIC_METADATA["veena-kavya"].get("pitch_offset", 0), 4)
        self.assertIn("highpass=f=100", DISTINCT_VOICE_ACOUSTIC_PROFILES["veena-kavya"].get("eq_filter", ""))
        kavya_meta = kavya_res.json()["playback_meta"]
        self.assertIn("ख़ामोशी", kavya_meta["spelling_healer"]["healed_script"])
        self.assertIn("बात", kavya_meta["spelling_healer"]["healed_script"])
        self.assertEqual(kavya_meta["emotion_profile"]["ffmpeg_profile"], "studio_kavya+studio_warm")

    def test_06_ui_healer_strip_and_flow_map_hooks_present(self) -> None:
        """Verifies HTML and JS hooks for Auto-Healed Spelling strip & Poetic Flow Map toggle."""
        html_src = (ROOT_DIR / "static" / "index.html").read_text(encoding="utf-8")
        js_src = (ROOT_DIR / "static" / "app.js").read_text(encoding="utf-8")

        for hook in (
            "spellingHealerBar",
            "spellingHealerDrawer",
            "stageSpellingHealerBar",
            "flowDirectorToggleBtn",
            "toggleFlowMapBtn",
            "poeticFlowMapPanel",
            "stagePoeticFlowMapPanel",
        ):
            self.assertIn(hook, html_src)

        for js_sym in (
            "toggleFlowDirector",
            "togglePoeticFlowMap",
            "auditionHealedWord",
            "applySpellingFixToEditor",
            "keepOriginalSpellingWord",
            "/api/poetry/analyze-flow",
            "flow_director_enabled",
            "rejected_spelling_words",
        ):
            self.assertIn(js_sym, js_src)

    def test_07_no_unnecessary_midline_pauses_or_postposition_commas(self) -> None:
        """
        Guards against artificial millisecond stutters inside continuous lines:
        - `_apply_emphasis_micro_breath_pcm` never splices synthetic silence gaps mid-sentence
        - `build_flow_recitation_units` keeps each poetic line as one unified continuous phrase
        - `apply_poetic_pauses` / `prepare_professional_reading` never inserts commas before postposition
          'पर' / 'پر' or weak mid-line connectors ('और', 'फिर भी') during speech synthesis
        """
        from backend.emotion_engine import shape_line_for_recitation_method
        from backend.reader_accent import apply_poetic_pauses, prepare_professional_reading

        hi_p = apply_poetic_pauses("वक़्त की नब्ज़ पर फ़रियाद लिखी है", script_type="hindi", insert_pauses=True)
        ur_p = apply_poetic_pauses("وقت کی نبض پر فریاد لکھی ہے", script_type="urdu", insert_pauses=True)
        self.assertNotIn(", पर", hi_p)
        self.assertNotIn("، پر", ur_p)

        spoken_smooth, _ = prepare_professional_reading(
            "ज़ख़्म तो दिए तुमने और हमने कोशिश भी की उसे भुलाने में",
            {"id": "pandit_madhur", "engine": "edge_tts", "language": "Hindi"},
        )
        self.assertNotIn("तुमने, और", spoken_smooth)

        shaped_smooth = shape_line_for_recitation_method(
            "राह कठिन है फिर भी हम चलते रहे",
            emotion_key="dard",
            is_misra_e_sani=False,
        )
        self.assertNotIn("… फिर भी", shaped_smooth)

        long_line = "ख़ामोशी के इस लंबे सफ़र में हम तन्हा चलते रहे बिना किसी हमसफ़र के"
        plan = planPoeticFlow(long_line, emotion_key="neutral", is_kavya=False)
        units = build_flow_recitation_units(plan)
        phrase_units = [u for u in units if u.get("type") == "phrase"]
        caesura_pauses = [u for u in units if u.get("type") == "pause" and u.get("pause_type") == "caesura"]
        self.assertEqual(len(phrase_units), 1)
        self.assertEqual(len(caesura_pauses), 0)

        pcm_in = _make_speech_pcm(duration_ms=900, f0=195.0)
        wbs = [{"text": "आशियाना", "offset_ms": 420.0, "duration_ms": 220.0}]
        pcm_out = tts_engine._apply_emphasis_micro_breath_pcm(pcm_in, wbs, ["आशियाना"])
        # Zero artificial +118ms silence inserted mid-sentence
        self.assertLessEqual(len(pcm_out), len(pcm_in) + 5)


if __name__ == "__main__":
    unittest.main()
