"""
Regression tests for Paste Shayari Hindi <-> Hinglish cross-learning sync:
- Nuqta / matra / gemination fixes on Hindi side (पथर -> पत्थर, खुली -> खुला, गजल -> ग़ज़ल)
- Multi-line insertion/deletion line-level preservation
- Space-split Hinglish reciter cues (kashmakash -> kash ma kash)
- Bulk-paste protection against poisoning stop-words
- Mixed Devanagari + [pause]/Latin tolerance in app.js script detector
"""

from __future__ import annotations

import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import backend.config  # Ensure config initializes first
import main
from backend import cross_learning as cl

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestCrossLearningPasteShayari(unittest.TestCase):
    def setUp(self) -> None:
        self._cl_bak = cl.CROSS_LEARNING_FILE.read_bytes() if cl.CROSS_LEARNING_FILE.exists() else None
        self.client = TestClient(main.app)

    def tearDown(self) -> None:
        if self._cl_bak is not None:
            cl.CROSS_LEARNING_FILE.write_bytes(self._cl_bak)
        elif cl.CROSS_LEARNING_FILE.exists():
            cl.CROSS_LEARNING_FILE.unlink()
        cl._STATE_CACHE = None

    def test_hindi_matra_nuqta_and_gemination_updates_hinglish_side(self) -> None:
        s0 = "यह पत्थर खुली किताब और गजल है"
        r0 = cl.convert_hindi_to_hinglish_and_urdu(s0, learn=False)

        cases = [
            ("यह पथर खुली किताब और गजल है", "यह पत्थर खुली किताब और गजल है", "patthar"),
            ("यह पत्थर खुली किताब और गजल है", "यह पत्थर खुला किताब और गजल है", "khulaa"),
            ("यह पत्थर खुली किताब और गजल है", "यह पत्थर खुली किताब और ग़ज़ल है", "ghazal"),
        ]
        for prev_hi, cur_hi, expected_tok in cases:
            prev_hg = cl.convert_hindi_to_hinglish_and_urdu(prev_hi, learn=False)["hinglish"]
            res = cl.convert_hindi_to_hinglish_and_urdu(
                cur_hi,
                previous_hindi=prev_hi,
                hinglish_text=prev_hg,
                learn=True,
            )
            self.assertIn(expected_tok, res["hinglish"].lower(), msg=f"{prev_hi} -> {cur_hi} got {res}")
            self.assertGreaterEqual(len(res["learned_pairs"]), 1)

        self.assertTrue(r0["hinglish"].strip())

    def test_multiline_edit_preserves_unchanged_lines_and_blocks_bulk_poisoning(self) -> None:
        prev_hi = "मेरी मुस्कान के पीछे राज़ है\nकहने को हम खुली किताब हैं"
        prev_hg = "meri muskaan kay peechhay raaz hai\nkehne koh hum khulee kitaab hain"

        # Insert a third line without losing custom 'meri' / 'muskaan' on earlier lines
        cur_hi = f"{prev_hi}\nदिल की ज़िद बस इतनी है"
        res = cl.convert_hindi_to_hinglish_and_urdu(
            cur_hi,
            previous_hindi=prev_hi,
            hinglish_text=prev_hg,
            learn=True,
        )
        lines = res["hinglish"].splitlines()
        self.assertEqual(len(lines), 3)
        self.assertEqual(lines[0], "meri muskaan kay peechhay raaz hai")
        self.assertEqual(lines[1], "kehne koh hum khulee kitaab hain")
        self.assertIn("zid", lines[2].lower())

        # Completely unrelated multi-line poem paste must NOT learn words from poem A -> B diff
        unrelated = "चाँदनी रात में तन्हा बैठा हूँ\nसन्नाटे से कुछ बात कर रहा हूँ"
        bulk_res = cl.convert_hindi_to_hinglish_and_urdu(
            unrelated,
            previous_hindi=prev_hi,
            hinglish_text=prev_hg,
            learn=True,
        )
        self.assertEqual(bulk_res["learned_pairs"], [])

    def test_hinglish_space_split_reciter_cue_cross_learns_both_ways(self) -> None:
        resp = self.client.post(
            "/api/cross-learn",
            json={
                "hindi_text": "यह कशमकश मुसलसल है",
                "prev_hinglish": "yeh kashmakash musalsal hai",
                "new_hinglish": "yeh kash ma kash musalsal hai",
            },
        )
        self.assertEqual(resp.status_code, 200)
        pairs = resp.json()["learned_pairs"]
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]["hindi"], "कशमकश")
        self.assertEqual(pairs[0]["hinglish"], "kash ma kash")

        fwd = self.client.post("/api/transliterate", json={"script": "yeh kash ma kash hai"})
        self.assertEqual(fwd.status_code, 200)
        self.assertIn("कशमकश", fwd.json()["hindi"])

    def test_hinglish_word_replacement_updates_hindi_and_urdu_opposite_side(self) -> None:
        # 1. Word replacement on Hinglish side (raaz -> gham) updates Hindi + Urdu opposite side
        rep = self.client.post(
            "/api/cross-learn",
            json={
                "hindi_text": "मेरी मुस्कान के पीछे राज़ है",
                "prev_hinglish": "meri muskaan kay peechhay raaz hai",
                "new_hinglish": "meri muskaan kay peechhay gham hai",
            },
        )
        self.assertEqual(rep.status_code, 200)
        d1 = rep.json()
        self.assertTrue(d1["hindi_changed"])
        self.assertIn("ग़म", d1["updated_hindi"])
        self.assertIn("غم", d1["updated_urdu"])
        self.assertNotIn("राज़", d1["updated_hindi"])

        # 2. Inflection edit on Hinglish side (khulee -> khulaa) updates Hindi (खुली -> खुला)
        inf = self.client.post(
            "/api/cross-learn",
            json={
                "hindi_text": "हम एक खुली किताब हैं",
                "prev_hinglish": "hum aik khulee kitaab hain",
                "new_hinglish": "hum aik khulaa kitaab hain",
            },
        )
        self.assertEqual(inf.status_code, 200)
        d2 = inf.json()
        self.assertTrue(d2["hindi_changed"])
        self.assertIn("खुला", d2["updated_hindi"])

        # 3. Hyphen reciter refinement keeps Hindi word intact while cross-learning
        cue = self.client.post(
            "/api/cross-learn",
            json={
                "hindi_text": "यह सफ़र मुसलसल है",
                "prev_hinglish": "yeh safar musalsal hai",
                "new_hinglish": "yeh safar mu-sal-sal hai",
            },
        )
        self.assertEqual(cue.status_code, 200)
        d3 = cue.json()
        self.assertFalse(d3["hindi_changed"])
        self.assertEqual(d3["learned_pairs"][0]["hindi"], "मुसलसल")
        self.assertEqual(d3["learned_pairs"][0]["hinglish"], "mu-sal-sal")

    def test_unseen_or_short_hinglish_edits_translate_without_english_leak(self) -> None:
        # Editing Hinglish side to dharkan, barsaat, aawaaz, tanhaa, patthar must translate to Hindi
        for hg_word, expected_hi in [
            ("dharkan", "धड़कन"),
            ("barsaat", "बरसात"),
            ("aawaaz", "आवाज़"),
            ("tanhaa", "तन्हा"),
            ("patthar", "पत्थर"),
        ]:
            resp = self.client.post(
                "/api/cross-learn",
                json={
                    "hindi_text": "मेरी मुस्कान के पीछे राज़ है",
                    "prev_hinglish": "meree muskaan kay peechhay raaz hai",
                    "new_hinglish": f"meree muskaan kay peechhay {hg_word} hai",
                },
            )
            self.assertEqual(resp.status_code, 200)
            payload = resp.json()
            self.assertTrue(payload["hindi_changed"], msg=f"{hg_word}: {payload}")
            self.assertIn(expected_hi, payload["updated_hindi"])
            self.assertNotIn(hg_word, payload["updated_hindi"].lower())

        # Short Hinglish lines without verbs (no hai/mein) must still translate cleanly in /api/transliterate
        short_resp = self.client.post("/api/transliterate", json={"script": "dharkan barsaat\naawaaz tanhaa"})
        self.assertEqual(short_resp.status_code, 200)
        sd = short_resp.json()
        self.assertIn("धड़कन बरसात", sd["hindi"])
        self.assertIn("आवाज़ तन्हा", sd["hindi"])
        self.assertIn("دھڑکن برسات", sd["urdu"])

    def test_js_hindi_dominant_detector_and_snapshot_helper_present(self) -> None:
        js = (REPO_ROOT / "static" / "app.js").read_text(encoding="utf-8")
        studio = (REPO_ROOT / "static" / "script_studio.js").read_text(encoding="utf-8")
        html = (REPO_ROOT / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("devChars > latChars", js)
        self.assertIn("window.syncCrossLearnSnapshots", js)
        self.assertIn("async function syncReverseUrduNow(", js)
        self.assertIn("data.hindi_changed", js)
        self.assertIn("syncCrossLearnSnapshots", studio)
        self.assertRegex(html, r"app\.js\?v=\d+\.\d+")
        self.assertRegex(html, r"script_studio\.js\?v=\d+\.\d+")


if __name__ == "__main__":
    unittest.main()
