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
    @classmethod
    def setUpClass(cls):
        import backend.urdu_tutor as ut
        cls._orig_sched_async = ut.schedule_async_urdu_self_learning
        ut.schedule_async_urdu_self_learning = lambda *a, **kw: 0

    @classmethod
    def tearDownClass(cls):
        import backend.urdu_tutor as ut
        ut.schedule_async_urdu_self_learning = cls._orig_sched_async

    def test_locked_veena_anchors_intact(self):
        self.assertEqual(lit.get_locked_veena_speakers(), ("agastya", "kavya"))
        anchors_path = os.path.join(ROOT_DIR, "backend", "veena_anchors.json")
        with open(anchors_path, "r", encoding="utf-8") as fh:
            anchors = json.load(fh)
        self.assertEqual(len(anchors["kavya"]["snac"]), 175)
        self.assertAlmostEqual(float(anchors["kavya"]["f0"]), 208.7, places=1)
        self.assertIn("गुज़ारिशों", anchors["kavya"]["text"])
        self.assertIn("वक़्त", anchors["kavya"]["text"])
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
            {"id": "custom-xtts-clone", "engine": "XTTS-v2-Clone", "use_xtts": True, "compiler": "xtts_v2", "locale": "hi-IN"},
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

        # Multi-script 'कल वो ही' preserves crisp 'वोह ही' cue while keeping 'वही' intact
        for script_txt in ("कल वो ही", "kal wo hi", "kal woh hi", "کل وہ ہی"):
            self.assertEqual(pt.compile_local_indic_script(script_txt), "'कल' वोह ही।")
        self.assertEqual(pt.compile_local_indic_script("आज जो दूर है, कल वो ही पास होगा।"), "आज जो दूर है, कल वोह ही पास होगा।")
        self.assertEqual(pt.compile_local_indic_script("कल वही"), "'कल' वही।")
        self.assertEqual(lit._normalize_attempt_clause("'कल' वोह ही."), "'कल' वोह ही।")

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

    def test_default_speed_091_and_soprano_pitch(self):
        import main

        req = main.SynthesizeRequest(script="test")
        self.assertAlmostEqual(float(req.speed), 0.91, places=2)
        self.assertEqual(int(req.pitch), 4)

        with open(os.path.join(ROOT_DIR, "static", "index.html"), "r", encoding="utf-8") as fh:
            html = fh.read()
        self.assertIn('id="speedSlider" min="0.80" max="1.25" value="0.91" step="0.01"', html)
        self.assertIn('id="pitchSlider" min="-5" max="6" value="4"', html)
        self.assertIn("Soprano · 0.91x · +4Hz", html)

        with open(os.path.join(ROOT_DIR, "static", "app.js"), "r", encoding="utf-8") as fh:
            js = fh.read()
        self.assertIn('speed: "0.91"', js)
        self.assertIn('pitch: "4"', js)
        self.assertIn('"Soprano — High & Clear"', js)

    def test_seamless_soundscape_loop_and_slow_fadeout(self):
        import math
        import numpy as np
        from pydub import AudioSegment
        from backend import soundscapes as sc

        # 1. Synthetic test with intentional leading/trailing silence and edge step discontinuity
        sr = 44100
        t = np.linspace(0.0, 12.0, 12 * sr, endpoint=False, dtype=np.float32)
        tone = 0.25 * np.sin(2.0 * np.pi * 220.0 * t).astype(np.float32)
        # Add 150ms dead leading silence and abrupt non-zero tail end
        raw_l = np.concatenate([np.zeros(int(0.15 * sr), dtype=np.float32), tone])
        raw_r = raw_l.copy()
        bed_l, bed_r, meta = sc.build_seamless_bgm_bed(raw_l, raw_r, total_samples=30 * sr, sr=sr)
        self.assertEqual(len(bed_l), 30 * sr)
        self.assertEqual(len(bed_r), 30 * sr)
        self.assertGreaterEqual(meta["loop_seams_crossed"], 2)
        # Ensure zero clicks / large discontinuities anywhere across looped bed
        self.assertLess(float(np.max(np.abs(np.diff(bed_l)))), 0.025)
        # Ensure no dead-air dropouts inside the bed (100ms sliding RMS stays well above -35 dBFS)
        win = int(0.10 * sr)
        min_rms = min(
            float(np.sqrt(np.mean(bed_l[i:i + win] ** 2) + 1e-12))
            for i in range(0, len(bed_l) - win, win)
        )
        self.assertGreater(20.0 * math.log10(min_rms), -30.0)

        # 2. Live multi-loop mix test with real_shayari over a long (~75s) poem
        if (sc.BGM_DIR / "Real Shayari.mp3").exists():
            # Silent 75s placeholder voice track -> pure continuous flow + slow tail fade test
            long_voice = AudioSegment.silent(duration=75000, frame_rate=sr).set_channels(2)
            mixed, mix_meta = sc.mix_voice_with_soundscape(
                voice_audio=long_voice,
                soundscape_id="real_shayari",
                bgm_volume_pct=45.0,
                is_sample=False,
                auto_duck=False,
            )
            self.assertGreaterEqual(mix_meta["loop_seams_crossed"], 2)
            self.assertGreaterEqual(mix_meta["outro_fade_ms"], 3500)
            self.assertGreaterEqual(mix_meta["post_speech_tail_ms"], 4600)

            arr = np.array(mixed.split_to_mono()[0].get_array_of_samples(), dtype=np.float32) / 32768.0
            # Middle body around 30..65s (crossing 1st & 2nd seams!) must stay flowing with zero dropouts
            step_win = int(0.25 * sr)
            mid_db = [
                20.0 * math.log10(float(np.sqrt(np.mean(arr[i:i + step_win] ** 2) + 1e-12)))
                for i in range(2 * sr, 72 * sr, step_win)
            ]
            self.assertGreater(min(mid_db), -42.0, f"Unexpected dropout in continuous loop: {min(mid_db):.1f} dB")

            # Verify slow monotonic fade across the last 3.5 seconds down to silence
            tail_slices = [arr[-int((4.0 - k * 0.8) * sr):][:int(0.4 * sr)] for k in range(5)]
            tail_rms = [float(np.sqrt(np.mean(s ** 2) + 1e-12)) for s in tail_slices]
            self.assertGreater(tail_rms[0], tail_rms[2])
            self.assertGreater(tail_rms[2], tail_rms[4])
            # Final 100ms settles cleanly to near-silence
            end_rms_db = 20.0 * math.log10(float(np.sqrt(np.mean(arr[-int(0.1 * sr):] ** 2) + 1e-12)))
            self.assertLess(end_rms_db, -55.0)

    def test_instagram_seo_hashtag_extraction_multiscript(self):
        from backend.seo_hashtags import generate_instagram_seo_pack

        hindi_pack = generate_instagram_seo_pack(
            script="सजदा करो रब को या मोहताज की खिदमत,\nबदल कर देखा ख़ुद को जब मैंने\nएहसास अंदर का वही नज़र आता है।",
            emotion="serious",
            voice_name="Kavya (काव्या)",
            poet_handle="@manishkana",
        )
        urdu_pack = generate_instagram_seo_pack(
            script="سجدہ کرو رب کو یا محتاج کی خدمت،\nبدل کر دیکھا خود کو جب میں نے\nاحساس اندر کا وہی نظر آتا ہے۔",
            emotion="serious",
            voice_name="Kavya (काव्या)",
            poet_handle="manishkana",
            script_mode="urdu",
        )
        hinglish_pack = generate_instagram_seo_pack(
            script="sajda karo rab ko ya mohtaj ki khidmat,\nbadal kar dekha khud ko jab maine\nehsaas andar ka wahi nazar aata hai.",
            emotion="serious",
        )
        for pack in (hindi_pack, urdu_pack, hinglish_pack):
            joined = " ".join(pack["hashtags"]).lower()
            self.assertIn("#sajda", joined)
            self.assertIn("#mohtaj", joined)
            self.assertIn("#ehsaas", joined)
            self.assertIn("#nazar", joined)
            self.assertEqual(len(pack["hashtags"]), 15)
            self.assertEqual(len({t.lower() for t in pack["hashtags"]}), 15)
        self.assertIn("@manishkana", hindi_pack["full_caption"])
        self.assertIn("@manishkana", urdu_pack["full_caption"])
        self.assertIn("#UrduAdab", urdu_pack["niche_tags"])

        kal_pack = generate_instagram_seo_pack(script="कल वो ही महफ़िल में नज़र आया।", emotion="sad")
        self.assertIn("#KalWoHi", kal_pack["poem_tags"])
        self.assertIn("#Mehfil", kal_pack["poem_tags"])

        lean_pack = generate_instagram_seo_pack(script="बदल कर देखा ख़ुद को जब मैंने।", seo_mode="minimal")
        post_pack = generate_instagram_seo_pack(script="बदल कर देखा ख़ुद को जब मैंने।", seo_mode="post")
        self.assertEqual(len(lean_pack["hashtags"]), 8)
        self.assertEqual(len(post_pack["hashtags"]), 22)
        self.assertEqual(hindi_pack["seo_score"], 100)
        self.assertTrue(hindi_pack["alt_text"])
        self.assertTrue(hindi_pack["pinned_comment"])

    def test_hinglish_4_tier_engine_verses_and_lexicon(self):
        import re
        import time
        from backend.hinglish_engine import (
            FULL_HINGLISH_LEXICON,
            score_clause_hinglish,
            transliterate_hinglish_line,
        )

        # Tier 2 lexicon depth & strict J-vs-Z invariant
        self.assertGreaterEqual(len(FULL_HINGLISH_LEXICON), 2500)
        violations = [
            (k, v) for k, v in FULL_HINGLISH_LEXICON.items()
            if "j" in k and "z" not in k and ("\u095b" in v or "\u091c\u093c" in v)
        ]
        self.assertEqual(violations, [])

        verses = [
            (
                "Main aaj bhi teri khamoshiyon mein apna naam dhoondhta hoon",
                ["मैं", "ख़ामोशियों", "में", "ढूँढता", "हूँ"],
            ),
            (
                "Waqt ki nabz par haath rakh kar dekho, har dard bolta hai",
                ["वक़्त", "नब्ज़", "पर", "हाथ", "दर्द", "बोलता"],
            ),
            (
                "Hum toh bas ek khwab the, teri aankhon se phisal gaye",
                ["हम", "तो", "ख़्वाब", "थे", "आँखों", "फिसल"],
            ),
            (
                "Jo raaz dil mein dafan hain, unhein aaj alfaz mil gaye",
                ["राज़", "दिल", "दफ़न", "अल्फ़ाज़"],
            ),
            (
                "Main to bas tera hoon, par he to mera sab kuch",
                ["मैं", "तो", "पर", "ही", "तो"],
            ),
            (
                "Andaj badal gaya par jindagi aur najar wahi hai",
                ["अंदाज", "बदल", "पर", "जिंदगी", "नजर"],
            ),
            (
                "Aansuon ki baarish mein raasta kho gaya",
                ["आँसुओं", "बारिश", "में", "रास्ता"],
            ),
        ]
        for raw_line, expected_tokens in verses:
            hi = transliterate_hinglish_line(raw_line, target_script="hindi")
            self.assertFalse(re.search(r"[a-zA-Z]", hi), f"Leaked Roman in {hi}")
            for tok in expected_tokens:
                self.assertIn(tok, hi, f"Missing '{tok}' in '{hi}' from '{raw_line}'")

        # Pure English sentence must stay untouched
        en_line = "I went to the midnight coffee shop for a quiet story"
        self.assertFalse(score_clause_hinglish(en_line)["is_hinglish"])
        self.assertEqual(transliterate_hinglish_line(en_line, target_script="hindi"), en_line)
        self.assertEqual(transliterate_hinglish_line(en_line, target_script="urdu"), en_line)

        # Warm RAM cache speed must remain < 3ms/line
        transliterate_hinglish_line(verses[0][0], target_script="hindi")
        t0 = time.perf_counter()
        for _ in range(50):
            transliterate_hinglish_line(verses[0][0], target_script="hindi")
        avg_ms = ((time.perf_counter() - t0) * 1000.0) / 50.0
        self.assertLess(avg_ms, 3.0)

    def test_hinglish_per_voice_script_routing_zero_leaks(self):
        import re
        from backend.reader_accent import prepare_professional_reading
        from backend.voice_cloner import _prepare_xtts_terminal_text

        sample_lines = [
            "Main aaj bhi teri khamoshiyon mein apna naam dhoondhta hoon",
            "Waqt ki nabz par haath rakh kar dekho, har dard bolta hai",
            "Hum toh bas ek khwab the, teri aankhon se phisal gaye",
            "Jo raaz dil mein dafan hain, unhein aaj alfaz mil gaye",
            "Main to bas tera hoon, par he to mera sab kuch",
            "Andaj badal gaya par jindagi aur najar wahi hai",
        ]

        hi_meta = {"id": "hi-IN-MadhurNeural", "engine": "edge_tts", "language": "Hindi"}
        xtts_meta = {"id": "XTTS-v2-Clone", "engine": "xtts", "use_xtts": True, "language": "Hindi"}
        ur_meta = {"id": "ur-IN-SalmanNeural", "engine": "edge_tts", "language": "Urdu"}
        en_meta = {"id": "en-IN-AaravNeural", "engine": "edge_tts", "language": "Hinglish"}
        veena_meta = {"id": "veena-kavya", "engine": "local_veena", "language": "Hindi"}

        for raw in sample_lines:
            hi_out, _ = prepare_professional_reading(raw, hi_meta)
            self.assertFalse(re.search(r"[a-zA-Z]", hi_out), f"hi-IN leaked Roman: {hi_out}")

            xtts_raw, _ = prepare_professional_reading(raw, xtts_meta)
            xtts_out = _prepare_xtts_terminal_text(xtts_raw)
            self.assertFalse(re.search(r"[a-zA-Z]", xtts_out), f"XTTS leaked Roman: {xtts_out}")
            self.assertFalse(re.search(r"\u094d(?=[\s।,!?]|$)", xtts_out), f"XTTS word-final halant: {xtts_out}")

            ur_out, _ = prepare_professional_reading(raw, ur_meta)
            self.assertFalse(re.search(r"[\u0900-\u097F]", ur_out), f"Urdu leaked Devanagari: {ur_out}")
            self.assertFalse(re.search(r"[a-zA-Z]", ur_out), f"Urdu leaked Roman: {ur_out}")

            en_out, _ = prepare_professional_reading(raw, en_meta)
            self.assertFalse(re.search(r"[\u0900-\u097F\u0600-\u06FF]", en_out), f"en-IN leaked Indic/Urdu: {en_out}")

        # Verify pure English preserved by prepare_professional_reading
        pure_en, _ = prepare_professional_reading("I went to the midnight coffee shop for a quiet story", hi_meta)
        self.assertNotIn("मिडनाइट", pure_en)
        self.assertNotIn("कॉफ़ी", pure_en)

        # Verify Kavya locked golden anchors still hold even from Hinglish input
        kavya_out, _ = prepare_professional_reading("Kal woh hi mohtaj aur sajda badal gaya", veena_meta)
        self.assertIn("'कल'", kavya_out)
        self.assertIn("मोह्-taaj", kavya_out)
        self.assertIn("सज्-दा", kavya_out)
        self.assertIn("बद्दल्", kavya_out)

    def test_causative_and_medial_vowel_hinglish_spellings(self):
        from backend.hinglish_engine import transliterate_hinglish_line

        cases = [
            ("Usne mujhe haraya par main haara nahi", ["हराया", "हारा", "नहीं"]),
            ("Usne harayi, haraye, harayein aur harakar chal diya", ["हरायी", "हराये", "हरायें", "हराकर"]),
            ("Churaya, bhulaya, udaya, mitaya, sajaya, lagaya sab tera tha", ["चुराया", "भुलाया", "उड़ाया", "मिटाया", "सजाया", "लगाया"]),
            ("Diwana bechara kinara aur sahara dhoondhta raha", ["दीवाना", "बेचारा", "किनारा", "सहारा", "ढूँढता"]),
            ("Pyar mein pyara shyam aur dhyan sab chamkaya dhamkaya", ["प्यार", "प्यारा", "श्याम", "ध्यान", "चमकाया", "धमकाया"]),
            ("Ladai aur padhai ke bina purana thikana suhana nahi", ["लड़ाई", "पढ़ाई", "पुराना", "ठिकाना", "सुहाना"]),
            ("Nirale andaj mein begaana anjana shayarana nazara", ["निराले", "अंदाज", "बेगाना", "अंजाना", "शायराना", "नज़ारा"]),
        ]
        for raw, expected in cases:
            out = transliterate_hinglish_line(raw, target_script="hindi", use_cache=False)
            for tok in expected:
                self.assertIn(tok, out, f"Expected '{tok}' in '{out}' from '{raw}'")

    def test_qatra_e_ashk_and_izafat_all_voices(self):
        from backend.reader_accent import prepare_professional_reading

        broken_dev = [
            "क़तरा-ई-अशक जो गिर जाए, कोह-ए-हिमालाया भी दूब जाए,",
            "हम आशिक़ हैं, दर्द का एक घूंत पी जाए,",
            "तो समंदर एक पल में सूख जाए।",
            "इश्क़ के मारे हैं, ये भूल ना करना के वक़्त ने हमें हराया है,",
        ]
        hing_eq = [
            "qatra-e-ashk jo gir jaye, koh-e-himalaya bhi doob jaye,",
            "hum aashiq hain, dard ka ek ghoont pi jaye,",
            "to samandar ek pal mein sookh jaye.",
            "ishq ke maare hain, ye bhool na karna ke waqt ne hamein haraya hai,",
        ]

        voices = {
            "hi": {"id": "hi-IN-MadhurNeural", "engine": "edge_tts", "language": "Hindi"},
            "xtts": {"id": "XTTS-v2-Clone", "engine": "xtts", "use_xtts": True, "language": "Hindi"},
            "ur": {"id": "ur-IN-SalmanNeural", "engine": "edge_tts", "language": "Urdu"},
            "en": {"id": "en-IN-AaravNeural", "engine": "edge_tts", "language": "Hinglish"},
            "veena": {"id": "veena-kavya", "engine": "local_veena", "language": "Hindi"},
        }

        for lines in (broken_dev, hing_eq):
            hi_txt = "\n".join(prepare_professional_reading(l, voices["hi"])[0] for l in lines)
            for req in ("क़तरा ए अश्क", "कोहे हिमालय", "डूब जाए", "आशिक़", "घूँट", "सूख जाए", "इश्क़", "वक़्त्", "हराया है"):
                self.assertIn(req, hi_txt, f"Missing '{req}' in Hindi output: {hi_txt}")

            xtts_txt = "\n".join(prepare_professional_reading(l, voices["xtts"])[0] for l in lines)
            for req in ("क़तरा ए अश्क", "कोहे हिमालय", "डूब जाए", "घूँट", "वक्त", "हराया है"):
                self.assertIn(req, xtts_txt, f"Missing '{req}' in XTTS output: {xtts_txt}")

            ur_txt = "\n".join(prepare_professional_reading(l, voices["ur"])[0] for l in lines)
            for req in ("قطرا اے اشک", "کوہے ہمالیہ", "ڈوب جائے", "عاشق", "گھونٹ", "سوکھ جائے", "عشق", "ہرایا ہے"):
                self.assertIn(req, ur_txt, f"Missing '{req}' in Urdu output: {ur_txt}")

            en_txt = "\n".join(prepare_professional_reading(l, voices["en"])[0] for l in lines)
            self.assertNotIn("qtraa", en_txt)
            self.assertIn("qatraa", en_txt)
            self.assertIn("ashk", en_txt)
            self.assertIn("doob", en_txt)
            self.assertIn("ghoont", en_txt)
            self.assertIn("pee", en_txt)

            veena_txt = "\n".join(prepare_professional_reading(l, voices["veena"])[0] for l in lines)
            for req in ("कतरा ए अश्क", "कोहे हिमालय", "डूब जाए", "घूँट", "'इश्क' के मारे", "हराया है"):
                self.assertIn(req, veena_txt, f"Missing '{req}' in Veena output: {veena_txt}")

    def test_sard_aah_qayamat_hinglish_and_all_voices(self):
        from backend.hinglish_engine import transliterate_hinglish_line
        from backend.reader_accent import prepare_professional_reading

        hg1 = "ek sard aah jo le, to har taraf qayamat toot jaye."
        hg2 = "ek sarad aah jo le, toh har taraf kayamat tut jaye."
        dev_typo = "एक सरद आह जो ले, तो हर तरफ़ क़यमत टूट जाए।"

        for hg in (hg1, hg2):
            hi = transliterate_hinglish_line(hg, "hindi", use_cache=False)
            for tok in ("एक", "सर्द", "आह", "तरफ़", "क़यामत", "टूट", "जाए"):
                self.assertIn(tok, hi, f"Missing '{tok}' in '{hi}'")
            ur = transliterate_hinglish_line(hg, "urdu", use_cache=False)
            for tok in ("ایک", "سرد", "آہ", "طرف", "قیامت", "ٹوٹ", "جائے"):
                self.assertIn(tok, ur, f"Missing '{tok}' in '{ur}'")

        # Generalization checks on unseen -rC and -aCat words
        gen = transliterate_hinglish_line("zard mard aur barf ki shart par salamat rahi shikayat", "hindi", use_cache=False)
        for tok in ("ज़र्द", "मर्द", "बर्फ़", "शर्त", "सलामत", "शिकायत"):
            self.assertIn(tok, gen, f"Missing '{tok}' in '{gen}'")

        # Per-voice checks on broken Devanagari + Hinglish
        hi_meta = {"id": "hi-IN-MadhurNeural", "engine": "edge_tts", "language": "Hindi"}
        ur_meta = {"id": "ur-IN-SalmanNeural", "engine": "edge_tts", "language": "Urdu"}
        en_meta = {"id": "en-IN-AaravNeural", "engine": "edge_tts", "language": "Hinglish"}
        veena_meta = {"id": "veena-kavya", "engine": "local_veena", "language": "Hindi"}

        for src in (dev_typo, hg1):
            self.assertIn("सर्द आह", prepare_professional_reading(src, hi_meta)[0])
            self.assertIn("क़यामत", prepare_professional_reading(src, hi_meta)[0])
            self.assertIn("سرد آہ", prepare_professional_reading(src, ur_meta)[0])
            self.assertIn("قیامت", prepare_professional_reading(src, ur_meta)[0])
            en_out = prepare_professional_reading(src, en_meta)[0]
            self.assertIn("sard", en_out)
            self.assertIn("qayaamat", en_out)
            veena_out = prepare_professional_reading(src, veena_meta)[0]
            self.assertIn("सर्द, आह", veena_out)
            self.assertIn("क़यामत", veena_out)

    def test_unified_training_kavya_voices_and_translator(self):
        from backend.hinglish_engine import FULL_HINGLISH_LEXICON, transliterate_hinglish_line
        from backend.reader_accent import prepare_professional_reading
        from backend.universal_phonetics import (
            get_phonetic_training_status,
            train_phonetic_rule,
            untrain_phonetic_rule,
        )

        # Hydrated trained baseline across Kavya, voices, and Hinglish translator
        status = get_phonetic_training_status()
        self.assertGreaterEqual(status["trained_rules_count"], 55)
        for key in ("mohtaj", "najar", "sard", "qatra", "ashk", "haraya", "kayamat"):
            self.assertIn(key, FULL_HINGLISH_LEXICON)

        # Strict hard-J lock on live training
        with self.assertRaises(ValueError):
            train_phonetic_rule("najar", "नज़र")

        # Live train a brand-new Hinglish word -> must immediately update Translator + Kavya + all voices
        test_key = "shafaqzaar"
        try:
            res = train_phonetic_rule(test_key, "शफ़क़ज़ार")
            self.assertTrue(res["success"])
            self.assertIn("शफ़क़ज़ार", transliterate_hinglish_line(f"woh {test_key} mein tha", "hindi"))
            self.assertIn("شفقزار", transliterate_hinglish_line(f"woh {test_key} mein tha", "urdu"))

            kavya_out, _ = prepare_professional_reading(f"woh {test_key} mein tha", {"id": "veena-kavya", "engine": "local_veena", "language": "Hindi"})
            madhur_out, _ = prepare_professional_reading(f"woh {test_key} mein tha", {"id": "hi-IN-MadhurNeural", "engine": "edge_tts", "language": "Hindi"})
            urdu_out, _ = prepare_professional_reading(f"woh {test_key} mein tha", {"id": "ur-IN-SalmanNeural", "engine": "edge_tts", "language": "Urdu"})
            self.assertIn("शफ़कज़ार", kavya_out)
            self.assertIn("शफ़क़ज़ार", madhur_out)
            self.assertIn("شفقزار", urdu_out)
        finally:
            untrain_phonetic_rule(test_key)

    def test_jaise_honth_and_poetic_pauses_across_translator_and_voices(self):
        from backend.emotion_engine import shape_line_for_recitation_method
        from backend.hinglish_engine import transliterate_hinglish_line
        from backend.reader_accent import prepare_professional_reading
        from backend.universal_phonetics import convert_hinglish_to_hindi_and_urdu

        # 1. User-reported 'जयसे' / 'jayse' and 'हूंत' / 'honth' across Hinglish & Devanagari
        for src in (
            "magar lagta hai manzil jayse paas ho",
            "मगर लगता है मंज़िल जयसे पास हो।",
        ):
            conv = convert_hinglish_to_hindi_and_urdu(src)
            self.assertIn("जैसे", conv["hindi"])
            self.assertNotIn("जयसे", conv["hindi"])
            self.assertIn("मगर,", conv["hindi"])
            self.assertIn("مگر،", conv["urdu"])
            self.assertIn("جیسے", conv["urdu"])

        for honth_in in ("honth", "hont", "hoont", "हूंत"):
            c = convert_hinglish_to_hindi_and_urdu(honth_in)
            self.assertEqual(c["hindi"], "होंठ")
            self.assertEqual(c["urdu"], "ہونٹ")

        # 2. Real poetic style & emotional pauses on multi-line Hinglish poems
        poem = (
            "magar lagta hai manzil jayse paas ho\n"
            "hoont khamosh hain magar dil rota hai"
        )
        poem_conv = convert_hinglish_to_hindi_and_urdu(poem)
        hi_lines = poem_conv["hindi"].splitlines()
        ur_lines = poem_conv["urdu"].splitlines()
        self.assertEqual(len(hi_lines), 2)
        self.assertTrue(hi_lines[0].startswith("मगर,") and hi_lines[0].endswith("…"))
        self.assertIn("होंठ ख़ामोश हैं, मगर दिल रोता है।", hi_lines[1])
        self.assertTrue(ur_lines[0].startswith("مگر،") and ur_lines[0].endswith("…"))
        self.assertIn("ہونٹ خاموش ہیں، مگر دل روتا ہے۔", ur_lines[1])

        # 3. Poetic phonetics & emotional pause shaping across all voice agents (Madhur, Kavya, XTTS, Urdu, en-IN)
        voices = {
            "madhur": {"id": "hi-IN-MadhurNeural", "engine": "edge_tts", "language": "Hindi"},
            "kavya": {"id": "veena-kavya", "engine": "local_veena", "synthesis_voice_id": "kavya", "language": "Hindi"},
            "xtts": {"id": "XTTS-v2-Clone", "engine": "xtts", "use_xtts": True, "language": "Hindi"},
            "urdu": {"id": "ur-IN-SalmanNeural", "engine": "edge_tts", "language": "Urdu"},
            "en_in": {"id": "en-IN-AaravNeural", "engine": "edge_tts", "language": "Hinglish"},
        }
        line = "tere hoont khamosh hain magar lagta hai manzil jayse paas ho"
        hi_line = transliterate_hinglish_line(line, "hindi", use_cache=False)
        self.assertIn("होंठ ख़ामोश हैं, मगर", hi_line)
        self.assertIn("जैसे", hi_line)

        for k in ("madhur", "kavya", "xtts"):
            sp, _ = prepare_professional_reading(line, voices[k])
            self.assertIn("होंठ", sp)
            self.assertIn("जैसे", sp)
            self.assertNotIn("हूंत", sp)
            self.assertNotIn("जयसे", sp)
            self.assertTrue("," in sp or "…" in sp)

        ur_sp, _ = prepare_professional_reading(line, voices["urdu"])
        self.assertIn("ہونٹ", ur_sp)
        self.assertIn("جیسے", ur_sp)
        self.assertIn("،", ur_sp)

        en_sp, _ = prepare_professional_reading("हूंत खामोश हैं मगर लगता है मंज़िल जयसे पास हो।", voices["en_in"])
        self.assertIn("honth", en_sp)
        self.assertIn("jaisay", en_sp)
        self.assertNotIn("hoont", en_sp)

        # Emotional delivery deepens turn pause into lingering '…' on sad/romantic moods
        sad_shaped = shape_line_for_recitation_method(
            prepare_professional_reading("मगर लगता है मंज़िल जयसे पास हो।", voices["madhur"])[0],
            emotion_key="sad",
            intensity_key="balanced",
        )
        self.assertIn("मगर…", sad_shaped)

    def test_phonetic_candidate_suggestions_and_hard_j_safety(self):
        from backend.phonetic_memory import suggest_phonetic_candidates

        for word in ("गजल", "ग़ज़ल", "कयामत", "खुदा", "जुनून-ए-जवानी", "मुसलसल", "नज़्म", "वक्त", "अक्स", "khamoshi", "zindagi"):
            res = suggest_phonetic_candidates(word, voice_engine="edge_tts", voice_id="hi-IN-MadhurNeural")
            self.assertTrue(res["success"])
            cands = res["candidates"]
            self.assertGreaterEqual(len(cands), 4, f"Expected 4-5 candidates for {word}, got {cands}")
            self.assertLessEqual(len(cands), 5, f"Expected <=5 candidates for {word}")
            seen_phons = set()
            for cand in cands:
                tts_t = cand["tts_text"].strip()
                self.assertTrue(tts_t)
                self.assertFalse(tts_t.startswith("/") and tts_t.endswith("/"), f"IPA leaked for {word}: {cand}")
                self.assertNotIn(tts_t.lower(), seen_phons)
                seen_phons.add(tts_t.lower())
                self.assertTrue(cand.get("display_label"))
                self.assertTrue(cand.get("linguistic_rule"))

        # Check specific acoustic transformations required by Talaffuz Engine
        self.assertEqual(suggest_phonetic_candidates("गजल", voice_id="hi-IN-MadhurNeural")["candidates"][0]["tts_text"], "ग़ज़ल")
        self.assertEqual(suggest_phonetic_candidates("खुदा", voice_id="hi-IN-MadhurNeural")["candidates"][0]["tts_text"], "ख़ुदा")
        self.assertIn("मुसल-सल", [c["tts_text"] for c in suggest_phonetic_candidates("मुसलसल", voice_id="hi-IN-MadhurNeural")["candidates"]])
        self.assertIn("नज़्-म", [c["tts_text"] for c in suggest_phonetic_candidates("नज़्म", voice_id="hi-IN-MadhurNeural")["candidates"]])

        # Engine-aware ranking puts diacritized Urdu Nastaliq first for ur-IN
        ur_res = suggest_phonetic_candidates("ग़ज़ल", voice_engine="edge_tts", voice_id="ur-IN-SalmanNeural")
        self.assertEqual(ur_res["candidates"][0]["script"], "urdu")

        veena_res = suggest_phonetic_candidates("क़यामत", voice_engine="local_veena", voice_id="veena-kavya")
        self.assertEqual(veena_res["candidates"][0]["script"], "devanagari")

        # Hard-J protection: never invent Z/ज़ on pure J words
        for j_word in ("मोहताज", "taaj"):
            j_res = suggest_phonetic_candidates(j_word, voice_engine="edge_tts", voice_id="hi-IN-MadhurNeural")
            for cand in j_res["candidates"]:
                p = cand["tts_text"]
                self.assertFalse(_has_hi_z(p), f"Invented ज़ for {j_word}: {cand}")
                self.assertNotIn("z", p.lower(), f"Invented 'z' for {j_word}: {cand}")

    def test_pronunciation_memory_persistence_boundaries_and_tts_hook(self):
        import sqlite3
        from backend import phonetic_memory as pm
        from backend.reader_accent import prepare_professional_reading
        from backend.universal_phonetics import convert_hinglish_to_hindi_and_urdu

        backup_json = pm.MEMORY_FILE.read_bytes() if pm.MEMORY_FILE.exists() else None
        backup_db = pm.MEMORY_DB_FILE.read_bytes() if pm.MEMORY_DB_FILE.exists() else None

        try:
            # Save new verified rules with full canonical schema
            r1 = pm.save_memory_rule(
                "raaz",
                "राज़्",
                rule_note="Nuqta Schwa Coda",
                voice_locale="hi-IN",
                language="hindi",
                script="devanagari",
                voice_engine="edge_tts",
                voice_id="hi-IN-MadhurNeural",
            )
            r2 = pm.save_memory_rule(
                "बेक़रारी",
                "बे-क़-रा-री",
                rule_note="Syllable-Paced Talaffuz",
                voice_locale="hi-IN",
                language="hindi",
                script="devanagari",
                voice_engine="local_veena",
                voice_id="veena-kavya",
            )
            self.assertTrue(r1["success"])
            self.assertEqual(r1["item"]["phonetic_tts"], "राज़्")
            self.assertEqual(r1["item"]["usage_count"], 0)
            self.assertTrue(pm.MEMORY_DB_FILE.exists())

            # Verify SQLite table synced automatically
            with sqlite3.connect(str(pm.MEMORY_DB_FILE)) as conn:
                db_row = conn.execute(
                    "SELECT phonetic_tts, usage_count FROM pronunciation_memory WHERE id = ?",
                    (r1["item"]["id"],),
                ).fetchone()
            self.assertEqual(db_row, ("राज़्", 0))

            # Unicode boundary safety + longest-first + usage_count increment
            norm_text, applied = pm.apply_pronunciation_memory("woh raaz aur raazdaar, बेक़रारी!")
            self.assertIn("राज़्", norm_text)
            self.assertIn("raazdaar", norm_text)
            self.assertIn("बे-क़-रा-री!", norm_text)
            self.assertEqual(len(applied), 2)
            self.assertEqual(applied[0]["usage_count"], 1)

            # Edit in-place via update_memory_rule syncs JSON + SQLite cleanly
            upd = pm.update_memory_rule(r1["item"]["id"], phonetic_tts="राज़", rule_note="Updated Nuqta")
            self.assertTrue(upd["updated"])
            self.assertEqual(upd["item"]["phonetic_tts"], "राज़")
            with sqlite3.connect(str(pm.MEMORY_DB_FILE)) as conn:
                upd_row = conn.execute(
                    "SELECT phonetic_tts, rule_note, usage_count FROM pronunciation_memory WHERE id = ?",
                    (r1["item"]["id"],),
                ).fetchone()
            self.assertEqual(upd_row, ("राज़", "Updated Nuqta", 1))

            # Pre-synthesis hook across Madhur, Kavya, and XTTS shields user-verified phonetic override
            for voice in (
                {"id": "hi-IN-MadhurNeural", "engine": "edge_tts", "language": "Hindi"},
                {"id": "veena-kavya", "engine": "local_veena", "synthesis_voice_id": "kavya", "language": "Hindi"},
                {"id": "XTTS-v2-Clone", "engine": "xtts", "use_xtts": True, "language": "Hindi"},
            ):
                spoken, applied_notes = prepare_professional_reading("तेरी बेक़रारी और woh raaz", voice)
                self.assertIn("बे-क़-रा-री", spoken, f"{voice['id']} lost shielded memory override: {spoken}")
                self.assertIn("राज़", spoken, f"{voice['id']} lost shielded memory override: {spoken}")
                mem_cats = [a for a in applied_notes if a.get("category") == "pronunciation_memory"]
                self.assertGreaterEqual(len(mem_cats), 2)

            # Hinglish split-editor preview picks up Pronunciation Memory without inflating usage_count
            conv = convert_hinglish_to_hindi_and_urdu("woh raaz gehra hai")
            self.assertIn("राज़", conv["hindi"])

            # Delete removes cleanly from JSON & SQLite
            del_res = pm.delete_memory_rule(r1["item"]["id"])
            self.assertTrue(del_res["deleted"])
            pm.delete_memory_rule(r2["item"]["id"])
            after_del, after_applied = pm.apply_pronunciation_memory("woh raaz hai")
            self.assertNotIn("राज़", after_del)
            self.assertEqual(after_applied, [])
        finally:
            if backup_json is not None:
                pm.MEMORY_FILE.write_bytes(backup_json)
            elif pm.MEMORY_FILE.exists():
                pm.MEMORY_FILE.unlink()
            if backup_db is not None:
                pm.MEMORY_DB_FILE.write_bytes(backup_db)
            elif pm.MEMORY_DB_FILE.exists():
                pm.MEMORY_DB_FILE.unlink()
            with pm._MEMORY_LOCK:
                pm._MEMORY_CACHE = None
            pm._invalidate_runtime_caches(clear_audio_cache=False)

    def test_phonetic_api_routes_roundtrip(self):
        from fastapi.testclient import TestClient
        from backend import phonetic_memory as pm
        import main

        backup_json = pm.MEMORY_FILE.read_bytes() if pm.MEMORY_FILE.exists() else None
        backup_db = pm.MEMORY_DB_FILE.read_bytes() if pm.MEMORY_DB_FILE.exists() else None

        try:
            client = TestClient(main.app)
            s_resp = client.post(
                "/api/phonetics/suggest",
                json={"word": "गजल", "context_line": "ये गजल सुनाओ", "voice_engine": "edge_tts", "voice_id": "hi-IN-MadhurNeural"},
            )
            self.assertEqual(s_resp.status_code, 200)
            s_data = s_resp.json()
            self.assertGreaterEqual(len(s_data["candidates"]), 4)
            self.assertEqual(s_data["candidates"][0]["tts_text"], "ग़ज़ल")

            m_resp = client.post(
                "/api/phonetics/memory",
                json={
                    "original": "गजल_टेस्ट",
                    "phonetic_tts": "ग़ज़ल",
                    "rule_note": "Nuqta Ghazal",
                    "voice_locale": "hi-IN",
                },
            )
            self.assertEqual(m_resp.status_code, 200)
            saved_id = m_resp.json()["item"]["id"]

            u_resp = client.put(
                f"/api/phonetics/memory/{saved_id}",
                json={"phonetic_tts": "ग़-ज़ल", "rule_note": "Syllable-Paced Ghazal"},
            )
            self.assertEqual(u_resp.status_code, 200)
            self.assertEqual(u_resp.json()["item"]["phonetic_tts"], "ग़-ज़ल")

            g_resp = client.get("/api/phonetics/memory")
            self.assertEqual(g_resp.status_code, 200)
            self.assertTrue(any(it["id"] == saved_id and it["phonetic_tts"] == "ग़-ज़ल" for it in g_resp.json()["items"]))

            d_resp = client.delete(f"/api/phonetics/memory/{saved_id}")
            self.assertEqual(d_resp.status_code, 200)
            self.assertTrue(d_resp.json()["deleted"])
        finally:
            if backup_json is not None:
                pm.MEMORY_FILE.write_bytes(backup_json)
            elif pm.MEMORY_FILE.exists():
                pm.MEMORY_FILE.unlink()
            if backup_db is not None:
                pm.MEMORY_DB_FILE.write_bytes(backup_db)
            elif pm.MEMORY_DB_FILE.exists():
                pm.MEMORY_DB_FILE.unlink()
            with pm._MEMORY_LOCK:
                pm._MEMORY_CACHE = None
            pm._invalidate_runtime_caches(clear_audio_cache=False)

    def test_nuqta_z_smooth_buzz_vs_hard_j_across_all_voices(self):
        from backend.phonetic_memory import suggest_phonetic_candidates
        from backend.phonetic_trainer import compile_local_indic_script
        from backend.reader_accent import prepare_professional_reading

        z_sentence = "मंज़िल पर ग़ज़ल, नज़्म, गुज़ारिश, ज़ू, ज़ेबरा और ज़ीरो है।"
        j_sentence = "जग में जैम, ताज, राज और अंदाज अलग है।"

        voices = {
            "madhur": {"id": "hi-IN-MadhurNeural", "engine": "edge_tts", "language": "Hindi"},
            "swara": {"id": "hi-IN-SwaraNeural", "engine": "edge_tts", "language": "Hindi"},
            "jay": {"id": "jay-poetic-ai", "engine": "edge_tts", "synthesis_voice_id": "hi-IN-MadhurNeural", "language": "Hindi"},
            "kavya": {"id": "veena-kavya", "engine": "local_veena", "synthesis_voice_id": "kavya", "language": "Hindi"},
            "agastya": {"id": "veena-agastya", "engine": "local_veena", "synthesis_voice_id": "agastya", "language": "Hindi"},
            "svara": {"id": "svara-hindi-female", "engine": "local_svara", "synthesis_voice_id": "Hindi Female", "language": "Hindi"},
            "xtts": {"id": "XTTS-v2-Clone", "engine": "xtts", "use_xtts": True, "language": "Hindi"},
            "urdu": {"id": "ur-IN-SalmanNeural", "engine": "edge_tts", "language": "Urdu"},
            "en_in": {"id": "en-IN-AaravNeural", "engine": "edge_tts", "language": "Hinglish"},
        }

        # 1. Edge Hindi preserves ज़ (\u091c\u093c) everywhere; XTTS keeps ज़ (no ग़ज़ल->गजल regression!)
        for k in ("madhur", "swara", "jay", "xtts"):
            z_out, _ = prepare_professional_reading(z_sentence, voices[k])
            for tok in ("मंज़िल", "ज़ल", "नज़्म", "गुज़ारिश", "ज़ू", "ज़ेबरा", "ज़ीरो"):
                self.assertIn(tok, z_out, f"{k} lost ज़ buzz on '{tok}': {z_out}")
            self.assertNotIn("गजल", z_out, f"{k} downgraded ग़ज़ल -> गजल: {z_out}")
            j_out, _ = prepare_professional_reading(j_sentence, voices[k])
            self.assertFalse(_has_hi_z(j_out), f"{k} invented ज़ on hard-J words: {j_out}")

        # 2. Local Veena (Kavya/Agastya) & Svara avoid 'ंज'/'ुज' BPE hard-J fusion by using clean 'z' buzz cues
        for k in ("kavya", "agastya", "svara"):
            z_out, _ = prepare_professional_reading(z_sentence, voices[k])
            for tok in ("manzil", "ghazal", "nazm", "guzaarish", "zoo", "zebra", "zero"):
                self.assertIn(tok, z_out.lower(), f"{k} missing explicit 'z' buzz token '{tok}': {z_out}")
            j_out, _ = prepare_professional_reading(j_sentence, voices[k])
            self.assertNotIn("z", j_out.lower(), f"{k} invented 'z' on hard-J sentence: {j_out}")
            # Unseen ंज़ breaks ं->न् before ज़ so Veena/Svara BPE doesn't fuse 'ंज'
            self.assertIn("रन्ज़िश", compile_local_indic_script("यह रंज़िश है।"))

        # 3. Urdu keeps native zay/zoe vs jeem
        ur_z, _ = prepare_professional_reading(z_sentence, voices["urdu"])
        for tok in ("منزل", "غزل", "نظم", "گزارش", "زو", "زیبرا", "زیرو"):
            self.assertIn(tok, ur_z, f"Urdu missing '{tok}': {ur_z}")
        ur_j, _ = prepare_professional_reading(j_sentence, voices["urdu"])
        for tok in ("جگ", "جیم", "تاج", "راج"):
            self.assertIn(tok, ur_j, f"Urdu lost hard ج on '{tok}': {ur_j}")

        # 4. en-IN Indian Romanizer maps ज़->z (zoo/zebra/zero) and ज->j (jug/jam)
        en_z, _ = prepare_professional_reading(z_sentence, voices["en_in"])
        for tok in ("manzil", "ghazal", "nazm", "guzaarish", "zoo", "zebra", "zero"):
            self.assertIn(tok, en_z.lower(), f"en-IN missing '{tok}': {en_z}")
        en_j, _ = prepare_professional_reading(j_sentence, voices["en_in"])
        for tok in ("jug", "jam", "taaj", "raaj", "andaaj"):
            self.assertIn(tok, en_j.lower(), f"en-IN distorted hard 'j' token '{tok}': {en_j}")

        # 5. Pronunciation Trainer suggestions carry explicit 'zoo/zebra/zero' vs 'jug/jam' rule notes
        m_cands = suggest_phonetic_candidates("मंज़िल", voice_id="hi-IN-MadhurNeural")["candidates"]
        self.assertTrue(any("zoo" in (c["display_label"] + " " + c["linguistic_rule"]).lower() for c in m_cands))
        j_cands = suggest_phonetic_candidates("जग", voice_id="hi-IN-MadhurNeural")["candidates"]
        self.assertTrue(any("jug" in (c["display_label"] + " " + c["linguistic_rule"]).lower() for c in j_cands))

    def test_talaffuz_cleaner_and_tokenizer_audit(self):
        from backend.talaffuz_cleaner import (
            PRECOMPOSED_NUQTA_CHARS,
            HindustaniTextCleaner,
            audit_local_tokenizers,
        )

        cleaner = HindustaniTextCleaner()
        self.assertEqual("ग़ज़ल", cleaner.clean("ग़ज़ल"))
        self.assertEqual("फ़रियाद", cleaner.clean("फ़रियाद"))
        self.assertEqual(cleaner.clean("\u095A\u095B\u0932"), cleaner.clean("ग़ज़ल"))

        # Verify zero stripping of nuqta (\u093C / \u0958-\u095F), halant (\u094D), chandrabindu, anusvara, visarga, or Urdu
        sample = "क़ ख़ ग़ ज़ ड़ ढ़ फ़ य़ वक़्त् मंज़िल चाँद अँधेरा मज़लूम दुःख شَبِ غَم"
        cleaned = cleaner.clean(sample)
        for ch in PRECOMPOSED_NUQTA_CHARS:
            self.assertIn(unicodedata.normalize("NFC", ch), cleaned)
        for mark in ("\u093C", "\u094D", "\u0901", "\u0902", "\u0903", "شَبِ"):
            self.assertIn(mark, cleaned)

        audit = audit_local_tokenizers()
        self.assertTrue(audit["assertions_passed"])
        self.assertTrue(audit["combining_nuqta_preserved"])

    def test_talaffuz_g2p_dual_mode_and_ipa_overrides(self):
        from backend import phonetic_memory as pm
        from backend.talaffuz_g2p import TalaffuzG2PEngine

        g2p = TalaffuzG2PEngine()

        # Mode B (IPA) preserves /q/, /x/, /ɣ/, /z/, /f/ vs hard /dʒ/
        ipa_res = g2p.phonemize_to_ipa("ग़ज़ल, फ़रियाद, ख़ामोशी, क़यामत, मंज़िल और जग", use_espeak_if_available=False)
        ipa = ipa_res["ipa"]
        for sym in ("ɣ", "z", "f", "x", "q", "dʒ"):
            self.assertIn(sym, ipa, f"Missing expected IPA phoneme '{sym}' in {ipa}")

        # Mode A (Neural API) outputs dotted Devanagari for hi-IN and vocalized Nastaliq for ur-IN
        hi_mode = g2p.convert("ग़ज़ल और मंज़िल", voice_meta={"id": "hi-IN-MadhurNeural", "engine": "edge_tts", "language": "Hindi"})
        self.assertEqual(hi_mode["mode"], "neural_api")
        self.assertIn("ग़ज़ल", hi_mode["tts_text"])
        self.assertNotIn("<phoneme", hi_mode["tts_text"])

        ur_mode = g2p.convert("ग़ज़ल और मंज़िल", voice_meta={"id": "ur-IN-SalmanNeural", "engine": "edge_tts", "language": "Urdu"})
        self.assertIn("غَزَل", ur_mode["tts_text"])
        self.assertIn("مَنْزِل", ur_mode["tts_text"])

        # Custom override in pronunciation_memory.json intercepts before G2P conversion
        backup_json = pm.MEMORY_FILE.read_bytes() if pm.MEMORY_FILE.exists() else None
        backup_db = pm.MEMORY_DB_FILE.read_bytes() if pm.MEMORY_DB_FILE.exists() else None
        try:
            saved = pm.save_memory_rule("शब-ए-ग़म", "शबे-ग़म्", rule_note="Custom Izafat IPA")
            over = g2p.phonemize_to_ipa("शब-ए-ग़म", use_espeak_if_available=False)
            self.assertEqual(over["applied_overrides"][0]["source"], "pronunciation_memory")
            pm.delete_memory_rule(saved["item"]["id"])
        finally:
            if backup_json is not None:
                pm.MEMORY_FILE.write_bytes(backup_json)
            elif pm.MEMORY_FILE.exists():
                pm.MEMORY_FILE.unlink()
            if backup_db is not None:
                pm.MEMORY_DB_FILE.write_bytes(backup_db)
            elif pm.MEMORY_DB_FILE.exists():
                pm.MEMORY_DB_FILE.unlink()
            with pm._MEMORY_LOCK:
                pm._MEMORY_CACHE = None
            pm._invalidate_runtime_caches(clear_audio_cache=False)

    def test_inference_preprocessor_hinglish_dotted_devanagari(self):
        from backend import phonetic_memory as pm
        from backend.inference_preprocessor import map_hinglish_to_dotted_devanagari, preprocess_for_inference

        pairs = [
            ("zindagi ek raaz aur nazar hai", ("ज़िंदगी", "राज़", "नज़र")),
            ("fariyaad aur afsana ke lafz", ("फ़रियाद", "अफ़साना", "लफ़्ज़")),
            ("khwab mein khamoshi aur khuda", ("ख़्वाब", "ख़ामोशी", "ख़ुदा")),
            ("ghazal mein gham aur ghalib", ("ग़ज़ल", "ग़म", "ग़ालिब")),
            ("qayamat ka waqt aur ishq", ("क़यामत", "वक़्त", "इश्क़")),
        ]
        for hing, expected_tokens in pairs:
            mapped = map_hinglish_to_dotted_devanagari(hing)
            for tok in expected_tokens:
                self.assertIn(tok, mapped, f"Missing '{tok}' in '{mapped}' for '{hing}'")

        # User memory overrides automatic Hinglish mapper seamlessly
        backup_json = pm.MEMORY_FILE.read_bytes() if pm.MEMORY_FILE.exists() else None
        backup_db = pm.MEMORY_DB_FILE.read_bytes() if pm.MEMORY_DB_FILE.exists() else None
        try:
            saved = pm.save_memory_rule("khamoshi", "ख़ा-मो-शी", rule_note="User Override")
            out, meta = preprocess_for_inference("ye khamoshi aur ghazal hai", increment_memory_usage=False)
            self.assertIn("ख़ा-मो-शी", out)
            self.assertIn("ग़ज़ल", out)
            self.assertEqual(len(meta["memory_applied"]), 1)
            pm.delete_memory_rule(saved["item"]["id"])
        finally:
            if backup_json is not None:
                pm.MEMORY_FILE.write_bytes(backup_json)
            elif pm.MEMORY_FILE.exists():
                pm.MEMORY_FILE.unlink()
            if backup_db is not None:
                pm.MEMORY_DB_FILE.write_bytes(backup_db)
            elif pm.MEMORY_DB_FILE.exists():
                pm.MEMORY_DB_FILE.unlink()
            with pm._MEMORY_LOCK:
                pm._MEMORY_CACHE = None
            pm._invalidate_runtime_caches(clear_audio_cache=False)

    def test_dataset_builder_prompts_and_wav_audit(self):
        import tempfile
        from pathlib import Path
        import numpy as np
        import soundfile as sf
        from backend.dataset_builder import audit_and_prepare_dataset, generate_nuqta_prompts_file

        prompts_path = generate_nuqta_prompts_file()
        prompts = json.loads(prompts_path.read_text(encoding="utf-8"))
        self.assertEqual(len(prompts), 60)
        for p in prompts:
            self.assertEqual(p["missing_nuqta_flags"], [], f"Prompt {p['id']} missing nuqta: {p}")
            self.assertTrue(p["has_breath_markers"])

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            wav_dir = tdir / "wavs"
            wav_dir.mkdir(parents=True, exist_ok=True)
            out_dir = tdir / "cleaned"

            # Create 48kHz stereo clip with 400ms leading & trailing dead air around a 0.6s tone
            sr = 48000
            t = np.linspace(0.0, 0.6, int(0.6 * sr), endpoint=False, dtype=np.float32)
            tone = 0.2 * np.sin(2.0 * np.pi * 220.0 * t).astype(np.float32)
            sil = np.zeros(int(0.4 * sr), dtype=np.float32)
            mono = np.concatenate([sil, tone, sil])
            stereo = np.stack([mono, mono], axis=1)
            sf.write(str(wav_dir / "clip_01.wav"), stereo, sr)
            sf.write(str(wav_dir / "clip_02.wav"), stereo, sr)

            meta_csv = tdir / "metadata.csv"
            meta_csv.write_text(
                "wavs/clip_01.wav|ख़ामोशी में ग़ज़ल की फ़रियाद है।\n"
                "wavs/clip_02.wav|खामोशी में गजल की फरियाद है।\n",
                encoding="utf-8",
            )

            report = audit_and_prepare_dataset(tdir, target_sr=22050, output_dir=out_dir)
            self.assertEqual(report["total_rows"], 2)
            self.assertEqual(report["clean_rows"], 1)
            self.assertEqual(report["flagged_rows"], 1)
            self.assertFalse(report["ready_for_training"])
            missing_words = [m["found"] for m in report["missing_nuqta_warnings"][0]["missing"]]
            self.assertIn("गजल", missing_words)
            self.assertIn("फरियाद", missing_words)
            self.assertIn("खामोशी", missing_words)

            # Verify resampled & trimmed output WAV exists cleanly at 22050Hz mono
            res_wav, res_sr = sf.read(str(out_dir / "wavs" / "clip_01.wav"))
            self.assertEqual(res_sr, 22050)
            self.assertEqual(res_wav.ndim, 1)
            self.assertLess(len(res_wav) / res_sr, 1.1)  # Outer dead air trimmed cleanly

    def test_kavya_trained_skills_shared_across_all_voiceover_agents(self):
        from backend.phonetic_background import compile_for_voice_accent
        from backend.phonetic_trainer import apply_kavya_trained_phonetics
        from backend.reader_accent import prepare_professional_reading
        from backend.universal_phonetics import get_phonetic_training_status

        status = get_phonetic_training_status()
        self.assertTrue(status["phonetic_profile"].get("kavya_skills_shared_all_voices"))

        kavya_rich_line = (
            "कल वो ही सजदा और मुहताजों की बेहतर तहज़ीब पर मेहरबान था, "
            "गुज़ारिशों में ज़ुल्फ़ें, आज़ादी का परवाज़ और ख़ज़ाना भी नज़ारे में था।"
        )
        voices = {
            "madhur": {"id": "hi-IN-MadhurNeural", "engine": "edge_tts", "language": "Hindi"},
            "swara": {"id": "hi-IN-SwaraNeural", "engine": "edge_tts", "language": "Hindi"},
            "clone_edge": {"id": "custom-narrator", "engine": "edge_tts", "synthesis_voice_id": "hi-IN-MadhurNeural", "language": "Hindi"},
            "meera": {"id": "meera-classical", "engine": "edge_tts", "synthesis_voice_id": "hi-IN-SwaraNeural", "language": "Hindi"},
            "jay": {"id": "jay-poetic-ai", "engine": "edge_tts", "synthesis_voice_id": "hi-IN-MadhurNeural", "language": "Hindi"},
            "xtts": {"id": "XTTS-v2-Clone", "engine": "xtts", "use_xtts": True, "language": "Hindi"},
            "salman": {"id": "ur-IN-SalmanNeural", "engine": "edge_tts", "language": "Urdu"},
            "kabir": {"id": "kabir-dramatic-narrator", "engine": "edge_tts", "synthesis_voice_id": "ur-PK-AsadNeural", "language": "Urdu"},
            "aarav": {"id": "en-IN-AaravNeural", "engine": "edge_tts", "language": "Hinglish"},
        }

        for k in ("madhur", "swara", "clone_edge", "meera", "jay", "xtts"):
            spoken, _ = prepare_professional_reading(kavya_rich_line, voices[k])
            self.assertFalse(re.search(r"[a-zA-Z]", spoken), f"{k} leaked Roman: {spoken}")
            for req in ("वोह ही", "सज्दा", "मोह्ताजों", "बेह्तर", "तेह्ज़ीब", "मेह्रबान", "गुज़ारिशों", "ज़ुल्फ़ें", "आज़ादी", "परवाज़", "ख़ज़ाना", "नज़ारे"):
                self.assertIn(req, spoken, f"{k} missing inherited Kavya skill '{req}': {spoken}")
            # Strictly preserve hard-J on 'सज्दा' & 'मोह्ताजों'
            self.assertNotIn("सज़्दा", spoken)
            self.assertNotIn("मोह्ताज़ों", spoken)

        for k in ("salman", "kabir"):
            ur_out, _ = prepare_professional_reading(kavya_rich_line, voices[k])
            self.assertFalse(re.search(r"[\u0900-\u097FA-Za-z]", ur_out), f"{k} leaked non-Urdu: {ur_out}")
            for req in ("وہ ہی", "سجدہ", "محتاجوں", "بہتر", "تہذیب", "مہربان", "گزارشوں", "زلفیں", "آزادی", "پرواز", "خزانہ", "نظارے"):
                self.assertIn(req, ur_out, f"{k} missing inherited Kavya Urdu token '{req}': {ur_out}")

        en_out, _ = prepare_professional_reading(kavya_rich_line, voices["aarav"])
        self.assertFalse(re.search(r"[\u0900-\u097F\u0600-\u06FF]", en_out), f"en-IN leaked Indic/Urdu: {en_out}")
        for req in ("woh hee", "sajdaa", "mohtaajon", "behtar", "tahzeeb", "meherbaan", "guzaarisho", "zulfain", "aazaadee", "parwaaz", "khazaana", "nazaaray"):
            self.assertIn(req, en_out.lower(), f"en-IN missing inherited Kavya token '{req}': {en_out}")

        # Code-mixed Hindi + Hinglish line resolves cleanly for every Hindi/Urdu/XTTS voice
        mixed_line = "मेरी zindagi में वो ही ख़ामोशी और raaz दफ़न है।"
        for k in ("madhur", "swara", "jay", "xtts"):
            m_out, _ = prepare_professional_reading(mixed_line, voices[k])
            self.assertFalse(re.search(r"[a-zA-Z]", m_out), f"{k} leaked Hinglish in mixed line: {m_out}")
            self.assertIn("ज़िन्दगी" if k == "xtts" else "ज़िंदगी", m_out)
            self.assertIn("वोह ही", m_out)
            self.assertIn("राज़", m_out)

        m_ur, _ = prepare_professional_reading(mixed_line, voices["salman"])
        self.assertFalse(re.search(r"[\u0900-\u097FA-Za-z]", m_ur), f"salman leaked mixed line: {m_ur}")
        self.assertIn("زندگی", m_ur)
        self.assertIn("وہ ہی", m_ur)
        self.assertIn("راز", m_ur)

        # Adapting Kavya-specific mixed cues & cached rules cleanly to non-Veena voices
        adapted = apply_kavya_trained_phonetics("'कल' वो ही मोह्-taaj और सज्-दा बद्दल् गया", target_compiler="hi_in_sahityik")
        self.assertFalse(re.search(r"[a-zA-Z]", adapted))
        self.assertNotIn("'", adapted)
        self.assertIn("वोह ही", adapted)
        self.assertIn("मोह्ताज", adapted)
        self.assertIn("सज्दा", adapted)
        self.assertEqual(compile_for_voice_accent("मोहताज", {"dev": "मोह्-taaj"}, voices["madhur"]), "मोह्ताज")
        self.assertEqual(compile_for_voice_accent("गुज़ारिश", {"dev": "गुज़ारिश"}, voices["salman"]), "گزارش")
        self.assertEqual(compile_for_voice_accent("तहज़ीब", {"dev": "तेह्ज़ीब"}, voices["aarav"]), "tahzeeb")

    def test_retune_phonetics_and_perfect_rhythm_flow_check(self):
        import numpy as np
        from fastapi.testclient import TestClient
        from pydub import AudioSegment
        import main
        from backend import jay_learner as jl
        from backend import rhythmic_learner as rl
        from backend.reader_accent import prepare_professional_reading

        # 1. Deep phonetic retuning on Hindi, XTTS, Urdu, and en-IN (hard-J intact!)
        madhur_meta = {"id": "hi-IN-MadhurNeural", "engine": "edge_tts", "language": "Hindi"}
        xtts_meta = {"id": "XTTS-v2-Clone", "engine": "xtts", "use_xtts": True, "language": "Hindi"}
        urdu_meta = {"id": "ur-IN-SalmanNeural", "engine": "edge_tts", "language": "Urdu"}
        en_meta = {"id": "en-IN-AaravNeural", "engine": "edge_tts", "language": "Hinglish"}

        hi_retuned, hi_fixes = prepare_professional_reading(
            "उसकी नज़्म और इश्क़ में मुसलसल दर्द का अक्स था, मोहताज नहीं वो।",
            madhur_meta,
            retune_phonetics=True,
        )
        for tok in ("नज़्-म", "इश्-क़", "मुसल-सल", "अक्-स", "मोह्-ताज"):
            self.assertIn(tok, hi_retuned, f"Missing retuned cluster '{tok}': {hi_retuned}")
        self.assertNotIn("मोह्-ताज़", hi_retuned)
        self.assertTrue(any(f.get("category") == "retuned_talaffuz" for f in hi_fixes))

        xtts_retuned, _ = prepare_professional_reading(
            "वक़्त और इश्क़ की नज़्म में सजदा मुसलसल था।",
            xtts_meta,
            retune_phonetics=True,
        )
        self.assertIn("नज़्-म", xtts_retuned)
        self.assertIn("सज्-दा", xtts_retuned)
        self.assertFalse(re.search(r"\u094d(?=[\s।,!?]|$)", xtts_retuned))

        ur_retuned, _ = prepare_professional_reading(
            "غزل اور نظم میں وقت اور عشق کی بات۔",
            urdu_meta,
            retune_phonetics=True,
        )
        for tok in ("غَزَل", "نَظْم", "وَقْت", "عِشْق"):
            self.assertIn(tok, ur_retuned, f"Missing Urdu vocalized token '{tok}': {ur_retuned}")

        en_retuned, _ = prepare_professional_reading(
            "musalsal guzaarish aur qayaamat",
            en_meta,
            retune_phonetics=True,
        )
        self.assertIn("mu-sal-sal", en_retuned)
        self.assertIn("gu-zaa-rish", en_retuned)

        # 2. Acoustic rhythm flow verifier passes paced couplet audio (~2.45 syl/s, ~27% waqfa) and flags rushed/flat audio
        sr = 44100
        speech_t = np.linspace(0.0, 3.05, int(3.05 * sr), endpoint=False, dtype=np.float32)
        wave1 = (0.32 * np.sin(2.0 * np.pi * 165.0 * speech_t)).astype(np.float32)
        wave2 = (0.32 * np.sin(2.0 * np.pi * 155.0 * speech_t)).astype(np.float32)
        sil_gap = np.zeros(int(2.25 * sr), dtype=np.float32)  # ~26.9% waqfa across 8.35s, ~2.46 syl/s on 15 syllables
        paced_arr = np.concatenate([wave1, sil_gap, wave2])
        paced_pcm = np.clip(paced_arr * 32767.0, -32768, 32767).astype(np.int16)
        paced_seg = AudioSegment(paced_pcm.tobytes(), frame_rate=sr, sample_width=2, channels=1)

        sample_couplet = "मंज़िल पे आज़ादी का परवाज़\nराज़ मोह्ताज नहीं"
        good_flow = rl.verify_rhythm_flow(
            audio_segment=paced_seg,
            full_text=sample_couplet,
            voice_id="hi-IN-MadhurNeural",
            voice_meta=madhur_meta,
        )
        self.assertTrue(good_flow["flow_passed"], f"Expected paced couplet flow pass, got {good_flow}")
        self.assertTrue(good_flow["phonetic_check"]["phonetic_verified"])
        self.assertGreaterEqual(good_flow["score"], 82.0)

        # Flat rushed clip (no pauses & compressed fast tempo against longer text) must fail flow verification
        flat_t = np.linspace(0.0, 1.5, int(1.5 * sr), endpoint=False, dtype=np.float32)
        flat_pcm = np.clip((0.35 * np.sin(2.0 * np.pi * 170.0 * flat_t)) * 32767.0, -32768, 32767).astype(np.int16)
        flat_seg = AudioSegment(flat_pcm.tobytes(), frame_rate=sr, sample_width=2, channels=1)
        dense_text = "क़तरा ए अश्क जो गिर जाए कोहे हिमालय भी डूब जाए, हम आशिक़ हैं दर्द का घूँट पी जाए"
        rushed_flow = rl.verify_rhythm_flow(
            audio_segment=flat_seg,
            full_text=dense_text,
            voice_id="hi-IN-MadhurNeural",
            voice_meta=madhur_meta,
        )
        self.assertFalse(rushed_flow["flow_passed"], f"Expected rushed flat clip to fail flow check, got {rushed_flow}")
        self.assertTrue(len(rushed_flow["recommendations"]) > 0)

        # Silent audio check must also fail
        silent_seg = AudioSegment.silent(duration=1500, frame_rate=sr).set_channels(1)
        silent_flow = rl.verify_rhythm_flow(
            audio_segment=silent_seg,
            full_text=sample_couplet,
            voice_id="hi-IN-MadhurNeural",
            voice_meta=madhur_meta,
        )
        self.assertFalse(silent_flow["flow_passed"])

        # 3. API route verification (restoring profile files on exit)
        prof_bak = rl.PROFILES_FILE.read_bytes() if rl.PROFILES_FILE.exists() else None
        jay_bak = jl.JAY_MEMORY_FILE.read_bytes() if jl.JAY_MEMORY_FILE.exists() else None
        try:
            client = TestClient(main.app)
            retune_resp = client.post(
                "/api/rhythm/feedback",
                json={"voice_id": "hi-IN-MadhurNeural", "action": "retune", "script": "नज़्म और इश्क़ मुसलसल है"},
            )
            self.assertEqual(retune_resp.status_code, 200)
            r_data = retune_resp.json()
            self.assertTrue(r_data["retuned_phonetics"])
            self.assertTrue(r_data["profile"]["retuned_phonetics"])
            self.assertGreaterEqual(r_data["phonetic_check"]["fixes_count"], 1)

            jay_ret = client.post(
                "/api/jay/feedback",
                json={"action": "retune", "style": "sad", "script": "नज़्म और वक़्त"},
            )
            self.assertEqual(jay_ret.status_code, 200)
            self.assertTrue(jay_ret.json()["retuned_phonetics"])

            jay_perf = client.post(
                "/api/jay/feedback",
                json={"action": "reinforce", "style": "sad", "script": "नज़्म और वक़्त"},
            )
            self.assertEqual(jay_perf.status_code, 200)
            self.assertIn("flow_check", jay_perf.json())
            self.assertIn("rhythm_critique", jay_perf.json())
        finally:
            if prof_bak is not None:
                rl.PROFILES_FILE.write_bytes(prof_bak)
            elif rl.PROFILES_FILE.exists():
                rl.PROFILES_FILE.unlink()
            if jay_bak is not None:
                jl.JAY_MEMORY_FILE.write_bytes(jay_bak)
            elif jl.JAY_MEMORY_FILE.exists():
                jl.JAY_MEMORY_FILE.unlink()

    def test_stage_editable_lyrics_and_re_recite_hooks(self):
        from pathlib import Path
        html_src = Path("static/index.html").read_text(encoding="utf-8")
        js_src = Path("static/app.js").read_text(encoding="utf-8")

        self.assertIn('<textarea id="modalLyricsBox"', html_src)
        self.assertIn('id="stageReciteAgainBtn"', html_src)
        self.assertIn('onclick="reciteFromStageModal()"', html_src)
        self.assertIn('id="stageLyricsEditedBadge"', html_src)
        self.assertIn('oninput="onStageLyricsEdited(this.value)"', html_src)

        self.assertIn("function onStageLyricsEdited(", js_src)
        self.assertIn("async function reciteFromStageModal()", js_src)
        self.assertIn('player.removeAttribute("src")', js_src)
        self.assertIn("player.volume = 1.0;", js_src)
        self.assertIn("player.load();", js_src)

    def test_dry_audition_script_bridging_and_phrasing(self):
        import main
        from backend.voice_registry import resolve_voice_info

        hi_voice = resolve_voice_info("hi-IN-MadhurNeural")
        ur_voice = resolve_voice_info("ur-IN-SalmanNeural")
        kavya_voice = resolve_voice_info("veena-kavya")

        # 1. Roman phonetic/benchmark cues on Hindi voice bridge to unambiguous Devanagari
        for raw, expected_dev in [
            ("manzil", "मंज़िल।"),
            ("khaamoshee", "ख़ामोशी।"),
            ("zoo", "ज़ू।"),
            ("zero", "ज़ीरो।"),
            ("jug", "जग।"),
        ]:
            plan = main._prepare_dry_audition_render_plan(raw, hi_voice, "hi-IN-MadhurNeural", faithful_candidate=True)
            self.assertEqual(plan["tts_render_text"], expected_dev)

        # 2. Hyphenated Devanagari becomes space-paced for Edge-TTS while keeping UI spoken_label
        hyph_plan = main._prepare_dry_audition_render_plan("ख़ा-मो-शी", hi_voice, "hi-IN-MadhurNeural", faithful_candidate=True)
        self.assertEqual(hyph_plan["spoken_label"], "ख़ा-मो-शी")
        self.assertEqual(hyph_plan["tts_render_text"], "ख़ा मो शी।")

        nazm_plan = main._prepare_dry_audition_render_plan("नज़्-म", hi_voice, "hi-IN-MadhurNeural", faithful_candidate=True)
        self.assertEqual(nazm_plan["tts_render_text"], "नज़् म।")

        # 3. Avagraha strips OOV character and lowers speed slightly for lingering vowel sustain
        av_plan = main._prepare_dry_audition_render_plan("ख़ामोशीऽ", hi_voice, "hi-IN-MadhurNeural", faithful_candidate=True)
        self.assertTrue(av_plan["had_avagraha"])
        self.assertLess(av_plan["speed_scale"], 1.0)
        self.assertNotIn("\u093d", av_plan["tts_render_text"])
        self.assertEqual(av_plan["tts_render_text"], "ख़ामोशी।")

        # 4. Urdu voice strips Azure-corrupting pesh (U+064F) and jazm while keeping Nastaliq intact
        ur_plan = main._prepare_dry_audition_render_plan("خَامُوشِی", ur_voice, "ur-IN-SalmanNeural", faithful_candidate=True)
        self.assertNotIn("\u064f", ur_plan["tts_render_text"])
        self.assertTrue(ur_plan["tts_render_text"].endswith("۔"))

        # 5. Local Veena Kavya receives strictly NFC Dotted Devanagari in dry auditions (zero Roman anchors)
        kv_z = main._prepare_dry_audition_render_plan("मंज़िल", kavya_voice, "veena-kavya", faithful_candidate=True)
        kv_j = main._prepare_dry_audition_render_plan("मंजिल", kavya_voice, "veena-kavya", faithful_candidate=True)
        kv_g = main._prepare_dry_audition_render_plan("ग़ज़ल", kavya_voice, "veena-kavya", faithful_candidate=True)
        self.assertEqual(kv_z["tts_render_text"], "मंज़िल।")
        self.assertEqual(kv_j["tts_render_text"], "मंजिल।")
        self.assertEqual(kv_g["tts_render_text"], "ग़ज़ल।")

    def test_sample_full_poem_and_master_download_ready_pipeline(self):
        from pathlib import Path
        from unittest.mock import AsyncMock, patch
        from fastapi.testclient import TestClient
        import main

        html_src = Path("static/index.html").read_text(encoding="utf-8")
        js_src = Path("static/app.js").read_text(encoding="utf-8")

        self.assertIn("Sample Full Poem", html_src)
        self.assertIn("Recite &amp; Generate Master", html_src)
        self.assertIn('id="stageHeaderDownloadPill"', html_src)
        self.assertIn('id="masterDownloadReadyBadge"', html_src)
        self.assertIn("prewarmMasterDownloads(", js_src)
        self.assertIn("function scrollToStageDownloads()", js_src)

        captured_calls = []

        dummy_mp3 = main.STATIC_DIR / "output" / "test_full_poem_unit.mp3"
        dummy_mp3.parent.mkdir(parents=True, exist_ok=True)

        async def _fake_pipeline(**kwargs):
            captured_calls.append(kwargs)
            dummy_mp3.write_bytes(b"ID3" + b"\x00" * 64)
            return dummy_mp3, 12.5, dummy_mp3.stat().st_size, {"voice_rendered": kwargs.get("voice_key", "")}

        four_line_poem = (
            "ग़ज़ल की पहली सतर ये है\n"
            "ख़ामोशी में बसी ये सदा है\n"
            "मंज़िल की तीसरी राह यही है\n"
            "इश्क़ की चौथी सदा यहाँ है"
        )
        client = TestClient(main.app)
        try:
            with patch.object(main, "synthesize_shayari_pipeline", side_effect=_fake_pipeline):
                resp = client.post("/api/sample", json={"script": four_line_poem, "voice": "hi-IN-MadhurNeural"})
            self.assertEqual(resp.status_code, 200)
            s_data = resp.json()
            self.assertTrue(s_data["full_poem"])
            self.assertEqual(len(s_data["lines"]), 4)
            self.assertEqual(captured_calls[-1]["full_script"].count("\n"), 3)
            self.assertIn("चौथी", captured_calls[-1]["full_script"])
            self.assertTrue(captured_calls[-1]["is_sample"])
        finally:
            if dummy_mp3.exists():
                dummy_mp3.unlink()

    def test_cross_learning_hindi_to_hinglish_sync_and_en_in_reciter(self):
        from pathlib import Path
        from fastapi.testclient import TestClient
        import main
        from backend import cross_learning as cl
        from backend.phonetic_trainer import compile_en_in_indian_romanizer

        html_src = Path("static/index.html").read_text(encoding="utf-8")
        js_src = Path("static/app.js").read_text(encoding="utf-8")
        self.assertIn('id="crossLearnBadge"', html_src)
        self.assertIn('id="hinglishSourceLabel"', html_src)
        self.assertRegex(html_src, r"app\.js\?v=\d+\.\d+")
        self.assertIn("function syncReverseHindiNow(", js_src)
        self.assertIn("function syncCrossLearnFromHinglishEdit(", js_src)
        self.assertIn("function isHindiDevanagariText(", js_src)

        cl_bak = cl.CROSS_LEARNING_FILE.read_bytes() if cl.CROSS_LEARNING_FILE.exists() else None
        try:
            # 1. Fixed schwa-deletion + reciter-friendly Hinglish forms (no musalasal/shabanam/beqraaree)
            direct = cl.convert_hindi_to_hinglish_and_urdu(
                "मुसलसल शबनम नफ़रत बेक़रारी दिलनशीं परवरिश",
                learn=False,
            )
            hg = direct["hinglish"].lower()
            for expected_tok in ("musalsal", "shabnam", "nafrat", "be-qaraaree", "dil-nasheen", "parwarish"):
                self.assertIn(expected_tok, hg)

            # 2. Hard-J vs Explicit-Z safety check on cross-learning
            self.assertIsNone(cl.learn_hindi_hinglish_pair("जग", "zag", persist=False))
            self.assertIsNotNone(cl.learn_hindi_hinglish_pair("ज़ुल्फ़", "zulf", persist=False))

            # 3. API diff-based Hindi edit syncs back to Hinglish & cross-learns
            client = TestClient(main.app)
            rev_resp = client.post(
                "/api/transliterate/reverse",
                json={
                    "hindi": "मेरी ख़ामोशी की शबनम",
                    "previous_hindi": "मेरी मुस्कान की शबनम",
                    "hinglish": "meri muskaan kee shabnam",
                    "source_mode": "converted_hindi",
                    "learn": True,
                },
            )
            self.assertEqual(rev_resp.status_code, 200)
            rev_data = rev_resp.json()
            self.assertIn("meri khaamoshee kee shabnam", rev_data["hinglish"].lower())

            # 4. Editing Hinglish spelling on right side cross-learns both for en-IN reciters & translator
            learn_resp = client.post(
                "/api/cross-learn",
                json={
                    "hindi_text": "यह कशमकश मुसलसल है",
                    "prev_hinglish": "yeh kashmakash musalsal hai",
                    "new_hinglish": "yeh kash-ma-kash musalsal hai",
                },
            )
            self.assertEqual(learn_resp.status_code, 200)
            self.assertEqual(learn_resp.json()["learned_pairs"][0]["hindi"], "कशमकश")
            self.assertEqual(learn_resp.json()["learned_pairs"][0]["hinglish"], "kash-ma-kash")

            # Verify en-IN reciter compiler & /api/transliterate immediately use the cross-learned pair
            self.assertIn("kash-ma-kash", compile_en_in_indian_romanizer("ये कशमकश बाकी है").lower())
            fwd_resp = client.post("/api/transliterate", json={"script": "yeh kash-ma-kash hai"})
            self.assertEqual(fwd_resp.status_code, 200)
            self.assertIn("कशमकश", fwd_resp.json()["hindi"])
        finally:
            if cl_bak is not None:
                cl.CROSS_LEARNING_FILE.write_bytes(cl_bak)
            elif cl.CROSS_LEARNING_FILE.exists():
                cl.CROSS_LEARNING_FILE.unlink()
            cl._STATE_CACHE = None

    def test_berahem_recitation_across_all_voice_agents(self):
        from backend.reader_accent import prepare_professional_reading
        from backend.hinglish_engine import transliterate_hinglish_line
        from backend.phonetic_memory import suggest_phonetic_candidates
        from backend.phonetic_lookup import BUILTIN_POETIC_IPA
        from backend import cross_learning as cl

        variants = ["बेरहम", "बे-रहम", "berahem", "beraham", "be-reham", "be-rahm", "بے رحم"]
        madhur_meta = {"id": "hi-IN-MadhurNeural", "engine": "edge_tts", "language": "Hindi"}
        jay_meta = {"id": "jay-poetic-ai", "engine": "edge_tts", "language": "Hindi"}
        kavya_meta = {"id": "veena-kavya", "engine": "local_veena", "language": "Hindi"}
        xtts_meta = {"id": "XTTS-v2-Clone", "engine": "xtts", "use_xtts": True, "language": "Hindi"}
        urdu_meta = {"id": "ur-IN-SalmanNeural", "engine": "edge_tts", "language": "Urdu"}
        en_meta = {"id": "en-IN-AaravNeural", "engine": "edge_tts", "language": "Hinglish"}

        for v in variants:
            self.assertIn("बेरेह्म", prepare_professional_reading(v, madhur_meta)[0])
            self.assertIn("बेरेह्म", prepare_professional_reading(v, jay_meta)[0])
            self.assertIn("बेरेह्म", prepare_professional_reading(v, kavya_meta)[0])
            self.assertIn("बेरेह्म", prepare_professional_reading(v, xtts_meta)[0])
            self.assertIn("بے رحم", prepare_professional_reading(v, urdu_meta)[0])
            self.assertIn("bayrehem", prepare_professional_reading(v, en_meta)[0].lower())

        # Hinglish -> Hindi/Urdu/Hinglish split-translator outputs crisp non-choppy forms
        for hg_src in ("mera dil bhi berahem ho jaye", "mera dil bhi be-rahm ho jaye"):
            hi_out = transliterate_hinglish_line(hg_src, "hindi", use_cache=False, poetic_pauses=False)
            self.assertIn("बेरहम", hi_out)
            self.assertNotIn("ब-रहम", hi_out)
            self.assertIn("bayrehem", transliterate_hinglish_line(hg_src, "hinglish", use_cache=False, poetic_pauses=False).lower())

        # IPA & Trainer candidates cover non-mechanical Bay + ra(n) + hem(lock) flow
        self.assertEqual(BUILTIN_POETIC_IPA["बेरहम"][1], "बेरेह्म")
        self.assertEqual(BUILTIN_POETIC_IPA["berahem"][1], "बेरेह्म")
        cand_texts = [c["tts_text"] for c in suggest_phonetic_candidates("बेरहम")["candidates"]]
        self.assertIn("बेरेह्म", cand_texts)
        self.assertIn("بے رحم", cand_texts)
        self.assertFalse(any(re.search(r"[A-Za-z]", t) for t in cand_texts), msg=f"Hinglish Roman leaked into TTS candidates: {cand_texts}")

        # Cross-learning rejects bare single-consonant partial inputs ('ब' -> 'be')
        self.assertIsNone(cl.learn_hindi_hinglish_pair("ब", "be", persist=False))

    def test_single_line_and_selection_recite_scope_ui_hooks(self):
        from pathlib import Path

        html_src = Path("static/index.html").read_text(encoding="utf-8")
        js_src = Path("static/app.js").read_text(encoding="utf-8")

        # Exactly one line-scope strip present in Paste Shayari card
        self.assertEqual(html_src.count('id="poetryLineScopeBar"'), 1)
        self.assertIn('id="poetryLineScopeChips"', html_src)
        self.assertIn('id="useCursorLineBtn"', html_src)
        self.assertIn('id="quickHearScopeBtn"', html_src)
        self.assertIn('id="clearScopeBtn"', html_src)
        self.assertRegex(html_src, r"app\.js\?v=\d+\.\d+")

        for sym in (
            "function getNonEmptyPoemLines(",
            "function _handlePoetrySelectionChange(",
            "function lockCursorLineToRecite(",
            "function selectReciteLineScope(",
            "function renderPoetryLineScopeChips(",
            "function updateReciteScopeUI(",
            "function _applyEditedLineInPoem(",
            "async function _transliterateSnippetDirect(",
        ):
            self.assertIn(sym, js_src)

    def test_instagram_9x16_card_and_full_paper_reel_export(self):
        import base64
        import io
        import shutil
        import subprocess
        import uuid
        import wave
        from pathlib import Path
        from PIL import Image
        from backend.config import EXPORTS_DIR, FFMPEG_PATH, STATIC_DIR
        from backend.reel_exporter import export_reel_mp4

        html_src = Path("static/index.html").read_text(encoding="utf-8")
        css_src = Path("static/style.css").read_text(encoding="utf-8")
        js_src = Path("static/app.js").read_text(encoding="utf-8")

        self.assertIn('width="270" height="480"', html_src)
        self.assertIn("aspect-[9/16]", html_src)
        self.assertIn('id="bgPreset-custom"', html_src)
        self.assertIn('id="postBgUploadInput"', html_src)
        self.assertIn('id="clearCustomBgBtn"', html_src)
        self.assertIn("Download Card (9:16 .PNG)", html_src)
        self.assertIn("style.css?v=14.0", html_src)
        self.assertIn('data-studio-theme="dastangoi-ivory"', html_src)
        self.assertRegex(html_src, r"app\.js\?v=\d+\.\d+")

        # Removed theme switcher buttons and removed preset/veil/fit/fade Card BG controls stay absent
        for removed in (
            "studioThemeBtn-shab-e-mehfil",
            "Noor-e-Sahar",
            "Dastangoi Ivory",
            'id="studioThemeSwitcher"',
            'id="studioThemeBtn-dastangoi-ivory"',
            'id="bgPreset-parchment"',
            'id="bgPreset-midnight"',
            'id="bgPreset-mehfil"',
            'id="postCustomOverlayToggle"',
            'id="postCustomFitToggle"',
            'id="customBgIntensitySlider"',
            "bgFadeBtn-20",
        ):
            self.assertNotIn(removed, html_src)

        self.assertIn("background-size: contain;", css_src)

        for sym in (
            'let postCustomBgFit = "contain";',
            "function clearCustomPostBg()",
            "function _detectImageBrightness(",
            'async function renderSocialCardCanvas(canvas, W = 1080, H = 1920, mode = "reel")',
            "useFullPaperFit",
        ):
            self.assertIn(sym, js_src)

        buf = io.BytesIO()
        Image.new("RGB", (1080, 1920), (242, 232, 214)).save(buf, format="PNG")
        frame_data_url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

        uid = uuid.uuid4().hex[:8]
        tmp_wav = EXPORTS_DIR / f"_test_reel_audio_{uid}.wav"
        out_mp4 = None
        try:
            with wave.open(str(tmp_wav), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(22050)
                wf.writeframes(b"\x00\x00" * int(22050 * 0.35))

            res = export_reel_mp4(
                frame_data_url=frame_data_url,
                audio_url=f"/exports/{tmp_wav.name}",
                accent_color="#9A3412",
                include_waveform=True,
            )
            reel_url = res["reel_url"].split("?", 1)[0]
            self.assertTrue(reel_url.startswith("/static/output/reel_"))
            out_mp4 = STATIC_DIR / "output" / Path(reel_url).name
            self.assertTrue(out_mp4.exists())
            self.assertGreater(out_mp4.stat().st_size, 1000)

            cover_local = res.get("cover_local_url", "").split("?", 1)[0]
            out_cover = (STATIC_DIR / "output" / Path(cover_local).name) if cover_local else None
            self.assertIsNotNone(out_cover)
            self.assertTrue(out_cover.exists())

            ffprobe_bin = shutil.which("ffprobe") or str(Path(FFMPEG_PATH).with_name("ffprobe.exe"))
            probe = subprocess.run(
                [
                    ffprobe_bin,
                    "-v",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=width,height,color_space,display_aspect_ratio",
                    "-of",
                    "json",
                    str(out_mp4),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            streams = json.loads(probe.stdout)["streams"]
            self.assertEqual(len(streams), 1)
            self.assertEqual(streams[0]["width"], 1080)
            self.assertEqual(streams[0]["height"], 1920)
            self.assertEqual(streams[0].get("color_space"), "bt709")
        finally:
            if tmp_wav.exists():
                tmp_wav.unlink()
            if out_mp4 and out_mp4.exists():
                out_mp4.unlink()
            if 'out_cover' in locals() and out_cover and out_cover.exists():
                out_cover.unlink()

    def test_zakhm_may_kaabil_use_couplet_and_onset_safety(self):
        from backend.inference_preprocessor import preprocess_for_inference
        from backend.local_indic_tts import _normalize_attempt_clause
        from backend.phonetic_trainer import compile_en_in_indian_romanizer, compile_local_indic_script
        from backend.reader_accent import prepare_professional_reading
        from backend.universal_phonetics import convert_hinglish_to_hindi_and_urdu

        couplet_hg = (
            "\u200bzakhm toh diye tumne aur hamne koshish bhee kee use bhulaane may…\n"
            "tum bhee kaabil nikle meraa aashiyaanaa jalaane may."
        )
        tr = convert_hinglish_to_hindi_and_urdu(couplet_hg)
        hi_lines = tr["hindi"].splitlines()
        ur_lines = tr["urdu"].splitlines()

        self.assertTrue(hi_lines[0].startswith("ज़ख़्म "))
        self.assertNotIn("और,", tr["hindi"])
        self.assertNotIn("اور،", tr["urdu"])
        self.assertIn("भुलाने में…", hi_lines[0])
        tr_no_ellipsis = convert_hinglish_to_hindi_and_urdu("zakhm toh diye tumne aur hamne koshish bhee kee use bhulaane may")
        self.assertIn("तुमने, और हमने", tr_no_ellipsis["hindi"])
        self.assertNotIn("और,", tr_no_ellipsis["hindi"])
        self.assertNotIn("اور،", tr_no_ellipsis["urdu"])
        self.assertNotIn("मय", tr["hindi"])
        self.assertIn("क़ाबिल", hi_lines[1])
        self.assertIn("जलाने में।", hi_lines[1])

        self.assertIn("بھلانے میں…", ur_lines[0])
        self.assertIn("قابل", ur_lines[1])
        self.assertNotIn("کابل", tr["urdu"])
        self.assertNotIn("می…", tr["urdu"])
        self.assertNotIn("می۔", tr["urdu"])

        # Pure English sentences with 'may' and 'use' stay untouched
        en_tr = convert_hinglish_to_hindi_and_urdu("You may use this now")
        self.assertIn("You may use this now", en_tr["hindi"])

        # Veena/Svara map 'ज़ख़्म' -> 'zakham' (smooth Z buzz, never Devanagari hard-J & never broken 'zakhm' cluster)
        # and 'ज़माने' -> 'za-maa-nay' (never English silent-e 'zamaane' which clips to 'ज़मान')
        eff, _ = preprocess_for_inference(couplet_hg, voice_id="veena-kavya", engine="local_veena", increment_memory_usage=False)
        for vid_meta in (
            {"id": "veena-kavya", "engine": "local_veena", "synthesis_voice_id": "kavya", "language": "Hindi"},
            {"id": "svara-hi-female", "engine": "local_svara", "synthesis_voice_id": "Hindi (Female)", "language": "Hindi"},
        ):
            sp, _ = prepare_professional_reading(eff.splitlines()[0], vid_meta)
            self.assertTrue(sp.startswith("zakham "), f"Expected smooth-Z 'zakham' onset: {sp!r}")
            sp_zam, _ = prepare_professional_reading("प्यार अब रहा नहीं ज़माने में", vid_meta)
            self.assertIn("za-maa-nay", sp_zam, f"Expected untruncated 'za-maa-nay': {sp_zam!r}")
            self.assertNotIn("zamaane", sp_zam)
        self.assertEqual(compile_local_indic_script("\u200bज़ख़्म तो दिये"), "zakham तो दिये।")
        self.assertEqual(compile_local_indic_script("ज़खम तो दिये"), "zakham तो दिये।")
        # Hard-J 'जख़्म' still preserves hard J (never invented Z)
        self.assertNotIn("z", compile_local_indic_script("जख़्म तो दिये").lower())
        self.assertEqual(_normalize_attempt_clause("\u200b…ज़ख़्म तो दिये"), "ज़ख़्म तो दिये।")

        # Full 8-line Hinglish shayari converts cleanly without 'नहीन/कय/उसाने/कोी/आीने/चिराघ/थय/ज़मानय' slips
        full_poem = (
            "pyaar-mohabbat-ishq ab raha naheen zamaanay may…\n"
            "hum jee rahe hain, is dard kay aashiyaane may.\n"
            "aik yaad hee toh thee jo rahtee thee dil kay aaeene may…\n"
            "usane bhee koee kamee, na chhoree mujhe sataane may.\n"
            "zakhm toh diye tumne aur hamne koshish bhee kee use bhulaane may…\n"
            "tum bhee kaabil nikle meraa aashiyaanaa jalaane may.\n"
            "hum toh wafa kay chiraagh jalaate rahe andhero may…\n"
            "aur tum masroof thay bevafaayee nibhaane may..."
        )
        full_tr = convert_hinglish_to_hindi_and_urdu(full_poem)
        for bad_hi in ("नहीन", "ज़मानय", "कय", "आीने", "कोी", "उसाने", "चिराघ", "थय", "मय"):
            self.assertNotIn(bad_hi, full_tr["hindi"], f"Found slip {bad_hi!r} in {full_tr['hindi']!r}")
        for good_hi in ("नहीं", "ज़माने में…", "के", "आईने में…", "उसने", "कोई", "कमी", "छोड़ी", "चिराग़", "थे", "बेवफ़ाई"):
            self.assertIn(good_hi, full_tr["hindi"])
        for good_ur in ("پیار-محبت-عشق", "آئینے", "مصروف", "قابل", "زمانے میں…"):
            self.assertIn(good_ur, full_tr["urdu"])

        # en-IN voices map 'उसे' -> 'usay', 'दिये' -> 'diyay', 'निकले' -> 'niklay' & avoid silent-e truncation
        en_line1 = compile_en_in_indian_romanizer(hi_lines[0])
        en_line2 = compile_en_in_indian_romanizer(hi_lines[1])
        self.assertIn("usay bhulaanay may", en_line1.lower())
        self.assertIn("diyay", en_line1.lower())
        self.assertIn("niklay", en_line2.lower())
        self.assertIn("jalaanay", en_line2.lower())
        self.assertNotRegex(en_line1.lower(), r"\buse\b")
        en_line2_full = compile_en_in_indian_romanizer("हम जी रहे हैं इस दर्द के आशियाने में।")
        self.assertIn("aashiyaanay", en_line2_full.lower())

        # Audit lock: suggest_phonetic_candidates with voice_id only (omitted voice_engine)
        # must still detect local Veena/Svara Roman acoustic anchors and preserve explicit ज़
        from backend.phonetic_memory import suggest_phonetic_candidates

        z_cand_veena = suggest_phonetic_candidates("ज़ख़्म", voice_id="veena-kavya")
        z_texts_veena = [c["tts_text"] for c in z_cand_veena["candidates"]]
        self.assertIn("ज़ख़्म", z_texts_veena)
        self.assertNotIn("जख्म", z_texts_veena)
        self.assertNotIn("जख़्म", z_texts_veena)
        self.assertFalse(any(re.search(r"[A-Za-z]", t) for t in z_texts_veena))

        zam_cand_veena = suggest_phonetic_candidates("ज़माने", voice_id="veena-kavya")
        zam_texts_veena = [c["tts_text"] for c in zam_cand_veena["candidates"]]
        self.assertIn("ज़माने", zam_texts_veena)
        self.assertNotIn("जमाने", zam_texts_veena)
        self.assertFalse(any(re.search(r"[A-Za-z]", t) for t in zam_texts_veena))

        for neural_vid in ("hi-IN-MadhurNeural", "hi-IN-SwaraNeural"):
            z_neural = [c["tts_text"] for c in suggest_phonetic_candidates("ज़ख़्म", voice_id=neural_vid)["candidates"]]
            zam_neural = [c["tts_text"] for c in suggest_phonetic_candidates("ज़माने", voice_id=neural_vid)["candidates"]]
            self.assertNotIn("जख्म", z_neural)
            self.assertNotIn("जख़्म", z_neural)
            self.assertNotIn("जमाने", zam_neural)

    def test_online_urdu_tutor_and_self_learning_all_voices(self):
        from pathlib import Path
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        import main
        import backend.urdu_tutor as ut
        from backend.phonetic_memory import suggest_phonetic_candidates
        from backend.reader_accent import prepare_professional_reading

        # 1. Curated classical Urdu words mastered across all 21-voice compiler families
        voices = {
            "madhur": {"id": "hi-IN-MadhurNeural", "engine": "edge_tts", "language": "Hindi"},
            "kavya": {"id": "veena-kavya", "engine": "local_veena", "synthesis_voice_id": "kavya", "language": "Hindi"},
            "svara": {"id": "svara-hi-female", "engine": "local_svara", "synthesis_voice_id": "Hindi (Female)", "language": "Hindi"},
            "urdu": {"id": "ur-IN-SalmanNeural", "engine": "edge_tts", "language": "Urdu"},
            "en_in": {"id": "en-IN-AaravNeural", "engine": "edge_tts", "language": "Hinglish"},
            "xtts": {"id": "XTTS-v2-Clone", "engine": "xtts", "use_xtts": True, "language": "Hindi"},
        }
        urdu_poetic_line = "तग़ाफ़ुल और फ़िराक़ के ज़िंदान में भी, इज़्ज़त और हिज्र की तिश्नगी बाकी है"
        madhur_sp, _ = prepare_professional_reading(urdu_poetic_line, voices["madhur"])
        self.assertIn("तग़ाफ़ुल", madhur_sp)
        self.assertIn("फ़िराक़", madhur_sp)
        self.assertIn("तिश्नगी", madhur_sp)

        kavya_sp, _ = prepare_professional_reading(urdu_poetic_line, voices["kavya"])
        self.assertIn("zindaan", kavya_sp)
        self.assertIn("izzat", kavya_sp)
        self.assertNotIn("z", kavya_sp.replace("zindaan", "").replace("izzat", "").lower())  # हिज्र keeps hard J

        urdu_sp, _ = prepare_professional_reading(urdu_poetic_line, voices["urdu"])
        for ur_tok in ("تغافل", "فراق", "زندان", "عزت", "ہجر", "تشنگی"):
            self.assertIn(ur_tok, urdu_sp, f"Missing authentic Urdu Nastaliq '{ur_tok}' in {urdu_sp!r}")

        en_sp, _ = prepare_professional_reading(urdu_poetic_line, voices["en_in"])
        for en_tok in ("taghaaful", "firaaq", "zindaan", "izzat", "hijr", "tishnagee"):
            self.assertIn(en_tok, en_sp.lower(), f"Missing en-IN token '{en_tok}' in {en_sp!r}")

        # 2. Strict Wiktionary section parser + vocalized aeraab / scholarly roman converters
        wikitext_mixed = (
            "==English==\n{{IPA|en|/foo_should_never_leak/}}\n\n"
            "==Urdu==\n{{ur-noun|m|head=تَغافُل|hi=तग़ाफ़ुल}}\n{{ur-IPA|taġāful}}\n"
            "===Synonyms===\n* [[ignore]]\n\n==Spanish==\n{{IPA|es|/bar/}}"
        )
        parsed = ut._parse_wiktionary_urdu_hindi_section("تغافل", wikitext_mixed)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["word_hi"], "तग़ाफ़ुल")
        self.assertEqual(parsed["word_ur"], "تغافل")
        self.assertEqual(parsed["word_ur_vocalized"], "تَغافُل")
        self.assertEqual(parsed["en_in"], "taghaaful")
        self.assertEqual(ut._urdu_vocalized_to_devanagari("عِزَّت"), "इज़्ज़त")
        self.assertEqual(ut._scholarly_ur_roman_to_devanagari("guftugū"), "गुफ़्तुगू")

        # Non-Indic section must be cleanly rejected
        self.assertIsNone(ut._parse_wiktionary_urdu_hindi_section("xyz", "==English==\n{{IPA|en|/ɛks/}}"))

        # 3. Hard-J vs Explicit-Z safety gate blocks unsafe inventions
        self.assertFalse(ut.is_safe_hard_j_respecting_pair("najar", "नज़र"))
        self.assertFalse(ut.is_safe_hard_j_respecting_pair("जखम", "ज़ख़्म"))
        self.assertTrue(ut.is_safe_hard_j_respecting_pair("nazar", "नज़र"))
        self.assertTrue(ut.is_safe_hard_j_respecting_pair("تغافل", "तग़ाफ़ुल"))

        # 4. End-to-end Self-Learning + Cross-Agent Sync + Clean Deletion (mocked online batch)
        synthetic_word = "رقابت"
        synthetic_entry = ut._build_entry_record(
            word_hi="रक़ाबत",
            word_ur="رقابت",
            ur_vocalized="رَقابَت",
            ipa="/rəqaːbət̪/",
            roman_en_in="raqaabat",
            tutor_rule="क़ (/q/): Rivalry — deep uvular Qaf",
            source="wiktionary_online_tutor",
        )
        try:
            ut.delete_tutor_learned_word(synthetic_word)
            ut.delete_tutor_learned_word("रक़ाबत")
            with patch.object(ut, "fetch_online_urdu_batch", return_value={synthetic_word: synthetic_entry}):
                report = ut.self_learn_from_text("دل میں رقابت نہ رکھو", fetch_online=True, auto_save=True, source="test")
            self.assertTrue(report["success"])
            self.assertTrue(any(it.get("word_hi") == "रक़ाबत" for it in report["newly_learned"]))
            self.assertEqual(prepare_professional_reading("رقابت", voices["en_in"])[0].lower(), "raqaabat.")
            self.assertIn("रक़ाबत", prepare_professional_reading("رقابت", voices["madhur"])[0])

            sug = suggest_phonetic_candidates("तग़ाफ़ुल", voice_id="veena-kavya")
            self.assertIsNotNone(sug.get("tutor_info"))
            self.assertEqual(sug["tutor_info"]["word_ur_vocalized"], "تَغافُل")

            # Unvocalized Urdu script must still get vowel-accurate candidates (तग़ाफ़ुल, never तग़ाफ़ल)
            ur_sug = suggest_phonetic_candidates("تغافل", voice_id="veena-kavya")
            ur_cands = [c["tts_text"] for c in ur_sug["candidates"]]
            self.assertIn("तग़ाफ़ुल", ur_cands)
            self.assertNotIn("तग़ाफ़ल", ur_cands)

            # Native Hindi 'पَہْلی' must never force awkward 'पह्ली' cluster
            self.assertEqual(ut._urdu_vocalized_to_devanagari("پَہْلی"), "पहली")

            # FastAPI routes + HTML/JS UI hooks
            client = TestClient(main.app)
            st_res = client.get("/api/tutor/status")
            self.assertEqual(st_res.status_code, 200)
            self.assertGreaterEqual(st_res.json()["curated_urdu_words"], 80)

            lk_res = client.post("/api/tutor/lookup", json={"word": "تغافل", "fetch_online": False, "auto_learn": False})
            self.assertEqual(lk_res.status_code, 200)
            self.assertTrue(lk_res.json()["found"])
            self.assertEqual(lk_res.json()["voice_outputs"]["hi_in_edge"].rstrip("।."), "तग़ाफ़ुल")
            self.assertEqual(lk_res.json()["voice_outputs"]["veena_kavya"].rstrip("।."), "तगाफ़ुल")
            self.assertEqual(lk_res.json()["voice_outputs"]["ur_in_edge"].rstrip("۔."), "تغافل")
            self.assertEqual(lk_res.json()["voice_outputs"]["en_in_edge"].rstrip(".").lower(), "taghaaful")
        finally:
            ut.delete_tutor_learned_word(synthetic_word)
            ut.delete_tutor_learned_word("रक़ाबत")

        html_txt = (Path(ROOT_DIR) / "static" / "index.html").read_text(encoding="utf-8")
        app_txt = (Path(ROOT_DIR) / "static" / "app.js").read_text(encoding="utf-8")
        self.assertNotIn('id="stageTalaffuzFixer"', html_txt)
        self.assertIn("/api/tutor/self-learn", app_txt)
        self.assertIn("/api/tutor/status", app_txt)

    def test_mobile_declutter_pwa_ios_and_script_fixes(self):
        import io
        import json
        import re
        import subprocess
        from pathlib import Path
        from PIL import Image
        from fastapi.testclient import TestClient
        import main

        root = Path(ROOT_DIR)
        html = (root / "static" / "index.html").read_text(encoding="utf-8")
        css = (root / "static" / "style.css").read_text(encoding="utf-8")
        app_js = (root / "static" / "app.js").read_text(encoding="utf-8")
        saas_js = (root / "static" / "saas_studio.js").read_text(encoding="utf-8")
        sw_js = (root / "static" / "sw.js").read_text(encoding="utf-8")

        # 1. PWA Manifest, Icons, Service Worker & Asset Version Parity
        client = TestClient(main.app)
        mf_res = client.get("/manifest.webmanifest")
        self.assertEqual(mf_res.status_code, 200)
        mf = mf_res.json()
        self.assertEqual(mf["name"], "Mehfil Voice Studio")
        self.assertEqual(mf["short_name"], "Mehfil Studio")
        self.assertEqual(mf["display"], "standalone")
        self.assertEqual(mf["start_url"], "/")
        self.assertEqual(mf["background_color"], "#F6F1E7")
        self.assertEqual(mf["theme_color"], "#9E3B2B")

        for route, expected_size, require_rgb in (
            ("/icons/icon-192.png", (192, 192), False),
            ("/icons/icon-512.png", (512, 512), False),
            ("/icons/icon-maskable-512.png", (512, 512), False),
            ("/apple-touch-icon.png", (180, 180), True),
            ("/icons/apple-touch-icon.png", (180, 180), True),
        ):
            r = client.get(route)
            self.assertEqual(r.status_code, 200, route)
            img = Image.open(io.BytesIO(r.content))
            self.assertEqual(img.size, expected_size, route)
            if require_rgb:
                self.assertEqual(img.mode, "RGB", route)

        sw_res = client.get("/sw.js")
        self.assertEqual(sw_res.status_code, 200)
        self.assertEqual(sw_res.headers.get("cache-control"), "no-store, no-cache, must-revalidate, private")
        self.assertEqual(sw_res.headers.get("service-worker-allowed"), "/")
        for v_asset in re.findall(r"/static/(?:style\.css|app\.js|saas_studio\.js|script_studio\.js|ime_keyboard\.js)\?v=[0-9.]+", html):
            self.assertIn(v_asset, sw_js)

        # 2. Mobile Declutter, Responsive Header, Dock, Rail & iOS Audio / Share hooks
        self.assertIn('id="folioToolsDrawer" class="hidden', html)
        self.assertIn('id="folioToolsToggleBtn"', html)
        self.assertNotIn('id="hinglishActiveScriptBadge"', html)
        self.assertIn('id="mobileEditorTabs"', html)
        self.assertIn('id="mobileStudioNavBar"', html)
        self.assertIn('grid-cols-4', html)
        self.assertIn("edge-rail-label", html)
        self.assertIn("pb-[calc(0.75rem+env(safe-area-inset-bottom,0px))]", html)
        self.assertIn('placeholder="Poet name or @handle"', html)
        self.assertIn("text-base sm:text-xs", html)
        self.assertIn("playsinline webkit-playsinline", html)
        self.assertIn("shareSocialAsset('reel')", html)
        self.assertIn('id="iosInstallModal"', html)
        self.assertIn("background-color: var(--canvas-bg);", css)
        self.assertIn(".hinglish-mirror-pill.is-active", css)
        self.assertIn("touch-action: manipulation;", css)
        self.assertIn("unlockIosAudioSynchronously", app_js)
        self.assertIn("navigator.share", app_js)
        self.assertIn("📸 Sign in", saas_js)

        # 3. Node VM verification: Deduplicated Disambiguate chips + >=16px font clamp + non-white-on-white mirror pill
        node_script = r"""
const assert = require('assert');
const _grpMatch = (src) => {
  const m = src.match(/function _groupHinglishAlternates[\s\S]*?\nwindow\.renderHinglishAlternates = renderHinglishAlternates;/);
  assert(m, 'Missing _groupHinglishAlternates/renderHinglishAlternates');
  return m[0];
};
const fs = require('fs');
const vm = require('vm');
const appSrc = fs.readFileSync('static/app.js', 'utf8');

function mkEl(id) {
  const cls = new Set();
  return {
    id,
    value: '',
    innerHTML: '',
    innerText: '',
    textContent: '',
    checked: false,
    clientWidth: 360,
    style: {
      _p: {},
      setProperty(k, v) { this._p[k] = v; },
      removeProperty(k) { delete this._p[k]; },
    },
    dataset: {},
    attrs: {},
    setAttribute(k, v) { this.attrs[k] = v; },
    classList: {
      add(...xs) { xs.forEach(x => cls.add(x)); },
      remove(...xs) { xs.forEach(x => cls.delete(x)); },
      toggle(x, f) { if (f === undefined) { if (cls.has(x)) { cls.delete(x); return false; } cls.add(x); return true; } if (f) { cls.add(x); return true; } cls.delete(x); return false; },
      contains(x) { return cls.has(x); },
    },
  };
}
const els = {
  hinglishAlternatesBar: mkEl('hinglishAlternatesBar'),
  hinglishAlternatesPills: mkEl('hinglishAlternatesPills'),
  shayariColumnsGrid: mkEl('shayariColumnsGrid'),
  hinglishConvertedPane: mkEl('hinglishConvertedPane'),
  rawInput: mkEl('rawInput'),
  convertedHindiText: mkEl('convertedHindiText'),
  convertedUrduText: mkEl('convertedUrduText'),
  convertedHinglishText: mkEl('convertedHinglishText'),
  hinglishVisualMirrorBtn: mkEl('hinglishVisualMirrorBtn'),
  reciteScriptHindi: mkEl('reciteScriptHindi'),
  reciteScriptUrdu: mkEl('reciteScriptUrdu'),
  mobileTabAudioLangPill: mkEl('mobileTabAudioLangPill'),
};
const ctx = {
  document: { getElementById: (id) => els[id] || null },
  window: {},
  sourceMirrorMode: 'hinglish',
  hinglishTargetLang: 'hindi',
  visualHinglishMirrorOpen: false,
  lastHinglishAlternates: [],
  escapeHtml: (s) => String(s),
  escapeHtmlAttr: (s) => String(s),
  autoResizePoetryEditor: () => {},
  syncHinglishAutoConvertPills: () => {},
  syncHeaderAudioScriptButtons: () => {},
};
vm.createContext(ctx);
vm.runInContext(_grpMatch(appSrc), ctx);

ctx.renderHinglishAlternates([
  { line_index: 0, current_hindi: 'मैं', alternate_hindi: 'में' },
  { line_index: 1, current_hindi: 'मैं', alternate_hindi: 'में' },
  { line_index: 2, current_hindi: 'मैं', alternate_hindi: 'में' },
  { line_index: 3, current_hindi: 'मैं', alternate_hindi: 'में' },
  { line_index: 4, current_hindi: 'कि', alternate_hindi: 'की' },
]);
assert.strictEqual(ctx.lastHinglishAlternates.length, 2, 'Repeated alternate pairs must group into 1 chip');
assert(els.hinglishAlternatesPills.innerHTML.includes('मैं ⇄ में (4)'), 'Grouped chip must show count (4)');

const typoMatch = appSrc.match(/function syncSplitEditorTypography[\s\S]*?\n\}/);
assert(typoMatch, 'Missing syncSplitEditorTypography');
vm.runInContext(typoMatch[0], ctx);
els.rawInput.value = 'This is a very long poetic couplet line spanning way beyond sixty four characters in split view';
ctx.syncSplitEditorTypography(true);
const splitPx = parseFloat(els.shayariColumnsGrid.style._p['--editor-font-size']);
assert(splitPx >= 16, 'Split editor font must never drop below 16px, got ' + splitPx);

const uiMatch = appSrc.match(/function updateHinglishTargetUI[\s\S]*?\n\}/);
assert(uiMatch, 'Missing updateHinglishTargetUI');
vm.runInContext(uiMatch[0], ctx);
ctx.sourceMirrorMode = 'hindi';
ctx.hinglishTargetLang = 'hindi';
ctx.visualHinglishMirrorOpen = true;
ctx.updateHinglishTargetUI();
assert(els.hinglishVisualMirrorBtn.classList.contains('is-active'), 'Active Hinglish mirror button uses .is-active');
assert(!els.hinglishVisualMirrorBtn.classList.contains('bg-[#9A3412]'), 'No conflicting white-on-white Tailwind bg class');
assert(!els.convertedHinglishText.classList.contains('hidden'), 'Hinglish mirror textarea shown when selected');
assert(els.convertedUrduText.classList.contains('hidden'), 'Urdu textarea hidden when Hinglish mirror active');

ctx.hinglishTargetLang = 'urdu';
ctx.updateHinglishTargetUI();
assert(!els.convertedUrduText.classList.contains('hidden'), 'Urdu textarea shown when Urdu active');
assert(els.convertedHinglishText.classList.contains('hidden'), 'Hinglish textarea hidden when Urdu active');
assert.strictEqual(els.mobileTabAudioLangPill.textContent, 'اردو');
console.log('NODE_VM_PWA_MOBILE_CHECKS_OK');
"""
        node_chk = subprocess.run(["node", "-e", node_script], cwd=ROOT_DIR, capture_output=True, text=True)
        self.assertEqual(node_chk.returncode, 0, node_chk.stderr + "\n" + node_chk.stdout)
        self.assertIn("NODE_VM_PWA_MOBILE_CHECKS_OK", node_chk.stdout)



if __name__ == "__main__":
    unittest.main()
