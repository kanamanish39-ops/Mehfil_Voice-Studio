"""
Comprehensive verification suite for Bidirectional Shayari Script & Language Converter
(Hindi <-> Urdu <-> Hinglish + Keep Original, NFC nuqta fidelity, RTL/LTR typography,
retry fallback guardrails, Pronunciation Memory sync, and UI integration hooks).
"""

from __future__ import annotations

import unicodedata
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import backend.config  # Ensure config initializes before processor imports
import main
from backend.services import script_converter

REPO_ROOT = Path(__file__).resolve().parent.parent


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


class TestScriptConverter(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(main.app)

    def test_detect_script_profile_all_modes(self) -> None:
        self.assertEqual(script_converter.detect_script_profile("")["source_script"], "empty")
        self.assertEqual(script_converter.detect_script_profile("ग़ज़ल और वक़्त")["source_script"], "hindi")
        self.assertTrue(script_converter.detect_script_profile("ग़ज़ल")["is_pure"])
        self.assertEqual(script_converter.detect_script_profile("غزل اور وقت")["source_script"], "urdu")
        self.assertEqual(script_converter.detect_script_profile("Ghazal aur waqt")["source_script"], "hinglish")

        mixed = script_converter.detect_script_profile("Ghazal ग़ज़ल غزل")
        self.assertEqual(mixed["source_script"], "mixed")
        self.assertFalse(mixed["is_pure"])
        self.assertEqual(set(mixed["present_scripts"]), {"hindi", "urdu", "hinglish"})

    def test_keep_original_short_circuit_all_scripts(self) -> None:
        samples = [
            ("hindi", "ग़ज़ल, वक़्त और ख़्वाब...\n\nजुनून-ए-जवानी — सुकून।", "ltr", "hi-IN-MadhurNeural"),
            ("urdu", "غزل، وقت اور خواب...\n\nجنونِ جوانی", "rtl", "ur-IN-SalmanNeural"),
            ("hinglish", "Waqt, ishq aur khwab...\n\nJunoon-e-jawani?", "ltr", "hi-IN-MadhurNeural"),
        ]
        for expected_src, text, expected_dir, expected_voice in samples:
            res = script_converter.convert_script(text, target_mode="keep_original")
            self.assertTrue(res["success"])
            self.assertTrue(res["short_circuited"])
            self.assertEqual(res["source_script"], expected_src)
            self.assertEqual(res["target_script"], "keep_original")
            self.assertEqual(res["converted_text"], _nfc(text))
            self.assertEqual(res["direction"], expected_dir)
            self.assertEqual(res["recommended_voice_id"], expected_voice)

            # Pure same-script conversion must also short-circuit untouched
            same = script_converter.convert_script(text, target_mode=expected_src)
            self.assertTrue(same["short_circuited"])
            self.assertEqual(same["converted_text"], _nfc(text))

    def test_hindi_to_urdu_and_urdu_to_hindi(self) -> None:
        hi_text = "ग़ज़ल, वक़्त और ख़्वाब...\n\nजुनून-ए-जवानी।"
        to_ur = script_converter.convert_script(hi_text, target_mode="urdu")
        self.assertTrue(to_ur["success"])
        self.assertFalse(to_ur["short_circuited"])
        self.assertEqual(to_ur["source_script"], "hindi")
        self.assertEqual(to_ur["target_script"], "urdu")
        self.assertEqual(to_ur["direction"], "rtl")
        self.assertEqual(to_ur["font_family"], "Noto Nastaliq Urdu")
        self.assertEqual(to_ur["recommended_voice_id"], "ur-IN-SalmanNeural")

        ur_out = to_ur["converted_text"]
        self.assertEqual(len(ur_out.splitlines()), 3)
        self.assertEqual(ur_out.splitlines()[1], "")
        self.assertIn("غزل", ur_out)
        self.assertIn("وقت", ur_out)
        self.assertIn("خواب", ur_out)
        self.assertIn("جنونِ جوانی", ur_out)

        ur_text = "غزل، وقت اور خواب...\n\nجنونِ جوانی"
        to_hi = script_converter.convert_script(ur_text, target_mode="hindi")
        self.assertTrue(to_hi["success"])
        self.assertEqual(to_hi["source_script"], "urdu")
        self.assertEqual(to_hi["target_script"], "hindi")
        self.assertEqual(to_hi["direction"], "ltr")
        self.assertEqual(to_hi["font_family"], "Tiro Devanagari Hindi")
        self.assertEqual(to_hi["recommended_voice_id"], "hi-IN-MadhurNeural")

        hi_out = _nfc(to_hi["converted_text"])
        self.assertEqual(len(hi_out.splitlines()), 3)
        self.assertEqual(hi_out.splitlines()[1], "")
        self.assertIn(_nfc("ग़ज़ल"), hi_out)
        self.assertIn(_nfc("वक़्त"), hi_out)
        self.assertIn(_nfc("ख़्वाब"), hi_out)
        self.assertIn(_nfc("जुनून-ए-जवानी"), hi_out)

    def test_hinglish_to_hindi_and_hindi_to_hinglish(self) -> None:
        hg_text = "Zindagi fariyaad khwab ghazal...\n\nJunoon-e-jawani!"
        to_hi = script_converter.convert_script(hg_text, target_mode="hindi")
        self.assertTrue(to_hi["success"])
        self.assertEqual(to_hi["source_script"], "hinglish")
        self.assertEqual(to_hi["target_script"], "hindi")
        hi_out = _nfc(to_hi["converted_text"])
        self.assertEqual(len(hi_out.splitlines()), 3)
        self.assertIn(_nfc("ज़िंदगी"), hi_out)
        self.assertIn(_nfc("फ़रियाद"), hi_out)
        self.assertIn(_nfc("ख़्वाब"), hi_out)
        self.assertIn(_nfc("ग़ज़ल"), hi_out)
        self.assertIn(_nfc("जुनून-ए-जवानी"), hi_out)
        self.assertTrue(hi_out.endswith("!"))

        hi_source = "ग़ज़ल, वक़्त, गुज़ारिश, ख़ामोशी\n\nफ़रियाद!"
        to_hg = script_converter.convert_script(hi_source, target_mode="hinglish")
        self.assertTrue(to_hg["success"])
        self.assertEqual(to_hg["direction"], "ltr")
        self.assertEqual(to_hg["font_family"], "Cormorant Garamond")
        self.assertEqual(to_hg["recommended_voice_id"], "hi-IN-MadhurNeural")
        hg_out = to_hg["converted_text"]
        self.assertEqual(len(hg_out.splitlines()), 3)
        self.assertIn("Ghazal", hg_out)
        self.assertIn("waqt", hg_out.lower())
        self.assertIn("guzaarish", hg_out.lower())
        self.assertIn("khaamoshi", hg_out.lower())
        self.assertIn("Fariyaad!", hg_out)

    def test_hinglish_to_urdu_and_urdu_to_hinglish(self) -> None:
        hg_text = "Waqt ishq ghazal zindagi...\n\nJunoon-e-jawani"
        to_ur = script_converter.convert_script(hg_text, target_mode="urdu")
        self.assertTrue(to_ur["success"])
        self.assertEqual(to_ur["direction"], "rtl")
        self.assertEqual(to_ur["font_family"], "Noto Nastaliq Urdu")
        self.assertEqual(to_ur["recommended_voice_id"], "ur-IN-SalmanNeural")
        ur_out = to_ur["converted_text"]
        self.assertEqual(len(ur_out.splitlines()), 3)
        self.assertIn("وقت", ur_out)
        self.assertIn("عشق", ur_out)
        self.assertIn("غزل", ur_out)
        self.assertIn("زندگی", ur_out)
        self.assertIn("جنونِ جوانی", ur_out)

        ur_source = "غزل، وقت، گزارش، خاموشی\n\nفریاد"
        to_hg = script_converter.convert_script(ur_source, target_mode="hinglish")
        self.assertTrue(to_hg["success"])
        self.assertEqual(to_hg["direction"], "ltr")
        self.assertEqual(to_hg["font_family"], "Cormorant Garamond")
        hg_out = to_hg["converted_text"]
        self.assertEqual(len(hg_out.splitlines()), 3)
        self.assertEqual(hg_out.splitlines()[1], "")
        self.assertIn("Ghazal", hg_out)
        self.assertIn("waqt", hg_out.lower())
        self.assertIn("guzaarish", hg_out.lower())
        self.assertIn("khaamoshi", hg_out.lower())
        self.assertIn("Fariyaad", hg_out)

    def test_unicode_nfc_and_retry_fallback_guardrail(self) -> None:
        # Decomposed nuqta j + \u093c must normalize identically under NFC
        decomposed_hi = "ग\u093cज\u093cल\nवक\u093c्त"
        res_nfc = script_converter.convert_script(decomposed_hi, target_mode="urdu")
        self.assertEqual(res_nfc["converted_text"], _nfc(res_nfc["converted_text"]))
        self.assertIn("غزل", res_nfc["converted_text"])

        # Simulate attempt 0 throwing an exception: attempt 1 fallback must recover seamlessly
        with patch.object(script_converter, "_convert_line_to_hindi", side_effect=RuntimeError("transient error")):
            recovered = script_converter.convert_script("غزل اور وقت", target_mode="hindi")
        self.assertTrue(recovered["success"])
        self.assertEqual(recovered["warnings"], [])
        self.assertTrue(recovered["converted_text"].strip())

        # Simulate both attempts failing: warning captured and original text safely retained
        with (
            patch.object(script_converter, "_convert_line_to_hindi", side_effect=RuntimeError("boom 1")),
            patch.object(script_converter, "urdu_to_jay_devanagari", side_effect=RuntimeError("boom 2")),
        ):
            safe_fail = script_converter.convert_script("غزل", target_mode="hindi")
        self.assertTrue(safe_fail["success"])
        self.assertEqual(safe_fail["converted_text"], "غزل")
        self.assertEqual(len(safe_fail["warnings"]), 1)
        self.assertIn("Line 1", safe_fail["warnings"][0])

    def test_pronunciation_memory_sync_reported(self) -> None:
        fake_rule = [{"original": "ज़ख़्म", "phonetic_tts": "ज़ख़्-म", "rule_note": "Nuqta split"}]
        with patch.object(
            script_converter,
            "apply_pronunciation_memory",
            return_value=(_nfc("ज़ख़्-म और ग़ज़ल"), fake_rule),
        ) as mem_mock:
            res = script_converter.convert_script("zakhm aur ghazal", target_mode="hindi")
        mem_mock.assert_called_once()
        self.assertEqual(res["memory_rules_applied"], fake_rule)
        self.assertIn("ज़ख़्-म", res["memory_tts_preview"])

    def test_api_script_convert_all_7_paths_and_schema(self) -> None:
        required_keys = {
            "success",
            "converted_text",
            "source_script",
            "source_label",
            "target_script",
            "short_circuited",
            "direction",
            "font_family",
            "recommended_voice_id",
            "recommended_voice_label",
            "recommended_locale",
            "memory_rules_applied",
            "memory_tts_preview",
            "warnings",
        }
        cases = [
            ("ग़ज़ल, वक़्त और ख़्वाब", "keep_original", True, "ltr"),
            ("ग़ज़ल, वक़्त और ख़्वाब", "urdu", False, "rtl"),
            ("غزل، وقت اور خواب", "hindi", False, "ltr"),
            ("zindagi fariyaad ghazal", "hindi", False, "ltr"),
            ("ग़ज़ल और ख़ामोशी", "hinglish", False, "ltr"),
            ("waqt ishq ghazal", "urdu", False, "rtl"),
            ("غزل اور خاموشی", "hinglish", False, "ltr"),
        ]
        for text, target, expected_sc, expected_dir in cases:
            resp = self.client.post("/api/script/convert", json={"text": text, "target_mode": target})
            self.assertEqual(resp.status_code, 200, msg=f"Failed path target={target}: {resp.text}")
            data = resp.json()
            self.assertTrue(required_keys.issubset(data.keys()))
            self.assertTrue(data["success"])
            self.assertEqual(data["short_circuited"], expected_sc)
            self.assertEqual(data["direction"], expected_dir)

    def test_ui_script_studio_hooks_present(self) -> None:
        html = (REPO_ROOT / "static" / "index.html").read_text(encoding="utf-8")
        app_js = (REPO_ROOT / "static" / "app.js").read_text(encoding="utf-8")
        studio_js = (REPO_ROOT / "static" / "script_studio.js").read_text(encoding="utf-8")

        for hook in [
            "scriptLanguageToolbar",
            "detectedScriptBadge",
            "scriptModeBtn-keep_original",
            "scriptModeBtn-hindi",
            "scriptModeBtn-urdu",
            "scriptModeBtn-hinglish",
            "scriptWorkflowToggleBtn",
            "restoreOriginalScriptBtn",
            "stageScriptToolbar",
            "stageDualOriginalWrap",
            "stageDetectedScriptBadge",
            "stageScriptBtn-keep_original",
            "stageScriptBtn-hindi",
            "stageScriptBtn-urdu",
            "reciteScriptHindi",
            "reciteScriptUrdu",
            "hinglishAutoConvertPill",
            "stageHinglishAutoConvertPill",
            "Noto+Nastaliq+Urdu",
            "Cormorant+Garamond",
            "script_studio.js",
        ]:
            self.assertIn(hook, html, msg=f"Missing UI hook in index.html: {hook}")
        self.assertNotIn("stageScriptBtn-hinglish", html)
        self.assertNotIn("reciteScriptHinglish", html)

        self.assertIn("syncStageScriptToolbarOnOpen", app_js)
        self.assertIn("Noto Nastaliq Urdu", app_js)
        self.assertIn("Cormorant Garamond", app_js)
        self.assertIn("/api/script/convert", studio_js)
        self.assertIn("dir\", \"rtl\"", studio_js)


if __name__ == "__main__":
    unittest.main()
