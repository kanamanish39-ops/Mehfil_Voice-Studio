"""Permanent regression tests locking Veena (Kavya & Agastya) timbre anchors, multi-script handling, and hard-J vs explicit-Z rules."""

import json
import os
import re
import sys
import unittest
import unicodedata

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from backend import (  # noqa: E402
    hinglish_master_vocab as hm,
    local_indic_tts as lit,
    phonetic_background as pb,
    phonetic_lookup as pl,
    phonetic_trainer as pt,
    processor as pr,
    reader_accent as ra,
    tts_engine as te,
)


def _has_hi_z(s: str) -> bool:
    s = unicodedata.normalize("NFC", str(s))
    return "\u095b" in s or "\u091c\u093c" in s


class TestLockedVoiceAndPhonetics(unittest.TestCase):
    def test_locked_veena_anchors_intact(self):
        self.assertEqual(lit.get_locked_veena_speakers(), ("agastya", "kavya"))
        anchors_path = os.path.join(ROOT_DIR, "backend", "veena_anchors.json")
        with open(anchors_path, "r", encoding="utf-8") as fh:
            anchors = json.load(fh)
        self.assertEqual(len(anchors["kavya"]["snac"]), 189)
        self.assertAlmostEqual(float(anchors["kavya"]["f0"]), 230.8, places=1)
        self.assertEqual(len(anchors["agastya"]["snac"]), 217)
        self.assertAlmostEqual(float(anchors["agastya"]["f0"]), 111.6, places=1)

    def test_zero_j_to_z_violations_across_lexicons(self):
        lexicons = {
            "XTTS_DEVANAGARI_MAP": pt.XTTS_DEVANAGARI_MAP,
            "JAY_DILLI_AWADHI_MAP": pt.JAY_DILLI_AWADHI_MAP,
            "URDU_COMPILER_EXTRA": pt.URDU_COMPILER_EXTRA,
            "EN_IN_INDIAN_ROMAN_MAP": pt.EN_IN_INDIAN_ROMAN_MAP,
            "VEENA_URDU_DEVANAGARI_MAP": pt.VEENA_URDU_DEVANAGARI_MAP,
            "MASTER_HINGLISH_VOCAB": hm.MASTER_HINGLISH_VOCAB,
            "D2R_WORD_DICT": pr.D2R_WORD_DICT,
            "URDU_POETIC_DICTIONARY": pr.URDU_POETIC_DICTIONARY,
            "URDU_VOCABULARY": dict(pr.URDU_VOCABULARY),
            "HINGLISH_INDIAN_PHONETIC_MAP": dict(ra.HINGLISH_INDIAN_PHONETIC_MAP),
            "BUILTIN_POETIC_IPA": {k: v[1] for k, v in pl.BUILTIN_POETIC_IPA.items()},
            "CORE_POETIC_LEXICON_DEV": {k: v.get("dev", "") for k, v in pb.CORE_POETIC_LEXICON.items()},
            "CORE_POETIC_LEXICON_EN": {k: v.get("en", "") for k, v in pb.CORE_POETIC_LEXICON.items()},
        }
        for name, d in lexicons.items():
            for k, v in d.items():
                ks = unicodedata.normalize("NFC", str(k))
                vs = unicodedata.normalize("NFC", str(v))
                k_is_latin = bool(re.search(r"[a-zA-Z]", ks)) and not bool(re.search(r"[\u0900-\u097F\u0600-\u06FF]", ks))
                k_is_dev = bool(re.search(r"[\u0900-\u097F]", ks)) and not k_is_latin
                if k_is_latin and "z" not in ks.lower():
                    self.assertFalse("z" in vs.lower() or _has_hi_z(vs), f"{name}: {k!r} -> {v!r}")
                elif k_is_dev and not _has_hi_z(ks):
                    self.assertFalse(
                        _has_hi_z(vs) or "z" in vs.lower() or any(c in vs for c in ("ز", "ذ", "ض", "ظ")),
                        f"{name}: {k!r} -> {v!r}",
                    )

    def test_j_vs_z_across_all_voice_pipelines(self):
        voices = [
            {"id": "veena-kavya", "engine": "local_veena", "synthesis_voice_id": "kavya", "compiler": "indic_veena", "locale": "hi-IN"},
            {"id": "veena-agastya", "engine": "local_veena", "synthesis_voice_id": "agastya", "compiler": "indic_veena", "locale": "hi-IN"},
            {"id": "jay-poetic-ai", "engine": "edge_tts", "synthesis_voice_id": "hi-IN-MadhurNeural", "compiler": "hi_in_jay", "locale": "hi-IN"},
            {"id": "hi-IN-SwaraNeural", "engine": "edge_tts", "synthesis_voice_id": "hi-IN-SwaraNeural", "locale": "hi-IN"},
            {"id": "dhruv-indian-narrator", "engine": "XTTS-v2-Clone", "use_xtts": True, "compiler": "xtts_v2", "locale": "hi-IN"},
            {"id": "ur-IN-SalmanNeural", "engine": "edge_tts", "synthesis_voice_id": "ur-IN-SalmanNeural", "compiler": "ur_script", "locale": "ur-IN"},
            {"id": "en-IN-AaravNeural", "engine": "edge_tts", "synthesis_voice_id": "en-IN-AaravNeural", "compiler": "en_in_roman", "locale": "en-IN"},
        ]
        hard_j = [
            "राज और मोहताज का अंदाज अलग है, नजर में जिंदगी जरूर चमकती है।",
            "raaj aur mohtaaj ka andaaj alag hai, najar mein jindagi jaroor chamakti hai.",
            "jar ke andar shahjada ka taj rakha hai.",
        ]
        for v in voices:
            for line in hard_j:
                out, _ = ra.prepare_professional_reading(line, v)
                self.assertFalse(_has_hi_z(out), f"{v['id']}: invented ज़ in {out!r}")
                self.assertNotIn("z", out.lower(), f"{v['id']}: invented 'z' in {out!r}")
                self.assertFalse(any(c in out for c in ("ز", "ذ", "ض", "ظ")), f"{v['id']}: invented Urdu Z in {out!r}")

    def test_locked_kavya_forms_and_multiscript_equivalence(self):
        dev = pt.compile_local_indic_script("सजदा करो रब को या मोहताज की खिदमत, ज़िक्र से तेरे ही नब्ज़ में जान आता है।")
        ur = pt.compile_local_indic_script("سجدہ کرو رب کو یا محتاج کی خدمت، ذکر سے تیرے ہی نبض میں جان آتا ہے۔")
        hing = pt.compile_local_indic_script("sajda karo rab ko ya mohtaj ki khidmat, zikr se tere hi nabz mein jaan aata hai.")
        expected = "सज्-दा करो रब को या मोह्-taaj की खिदमत, zikr से तेरे ही nabz में जान आता है"
        self.assertEqual(dev[:-1], expected)
        self.assertEqual(ur[:-1], expected)
        self.assertEqual(hing[:-1], expected)

        couplet = pt.compile_local_indic_script("\u200bबदल कर देखा ख़ुद को जब मैंने, एहसास अंदर का वही नज़र आता है।")
        self.assertEqual(couplet, "बद्दल् कर देखा खुद को जब मैंने, एहसास अंदर का वही nazar आता है।")

        onset_z = pt.compile_local_indic_script("ज़िक्र से तेरे ही नब्ज़ में जान आता है।")
        self.assertTrue(onset_z.startswith("ज़िक्र "))

    def test_couplet_coalescing_all_scripts(self):
        for poem in (
            "बदल कर देखा ख़ुद को जब मैंने\nएहसास अंदर का वही नज़र आता है।",
            "بدل کر دیکھا خود کو جب میں نے\nاحساس اندر کا وہی نظر آتا ہے۔",
            "badal kar dekha khud ko jab maine\nehsaas andar ka wahi nazar aata hai.",
        ):
            units = pr.parse_into_recitation_units(poem, is_auto_format=False)
            coalesced = te._coalesce_local_enjambed_couplets(units, source_script=poem)
            phrases = [u["text"] for u in coalesced if u.get("type") == "phrase"]
            self.assertEqual(len(phrases), 1)


if __name__ == "__main__":
    unittest.main()
