import json
import sys
import tempfile
import unittest
import unicodedata
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import main as app_main  # noqa: E402
from backend import contextual_transliterator as ct  # noqa: E402
from backend.services.script_converter import convert_script  # noqa: E402
from backend.universal_phonetics import convert_hinglish_to_hindi_and_urdu  # noqa: E402
from scripts import daily_web_trainer as dwt  # noqa: E402


class TestContextualHinglishAndTrainer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app_main.app)

    def setUp(self):
        # Snapshot production learned_context_ngrams.json & snapshots dir for clean restoration
        self._orig_ngrams_bytes = (
            ct.LEARNED_NGRAMS_FILE.read_bytes() if ct.LEARNED_NGRAMS_FILE.exists() else None
        )
        ct.clear_contextual_caches()

    def tearDown(self):
        if self._orig_ngrams_bytes is not None:
            ct.LEARNED_NGRAMS_FILE.write_bytes(self._orig_ngrams_bytes)
        ct.load_learned_context_ngrams(force_reload=True)
        ct.clear_contextual_caches()

    def test_01_mandatory_benchmark_6_sentences_hindi_and_urdu(self):
        cases = [
            (
                "tumhe jitnaa chaha utnaa kisi ko nahi",
                "तुम्हें जितना चाहा उतना किसी को नहीं",
                "تمہیں جتنا چاہا اتنا کسی کو نہیں",
                ["जीतना"],
            ),
            (
                "mujhe tumhara dil jeetna hai",
                "मुझे तुम्हारा दिल जीतना है",
                "مجھے تمہارا دل جیتنا ہے",
                ["जितना"],
            ),
            (
                "har din mera deen aur imaan badh raha hai",
                "हर दिन मेरा दीन और ईमान बढ़ रहा है",
                "ہر دن میرا دین اور ایمان بڑھ رہا ہے",
                ["इमाँ", "इमान"],
            ),
            (
                "maine suna hai wo shehar aaj bhi soona hai",
                "मैंने सुना है वो शहर आज भी सूना है",
                "میں نے سنا ہے وہ شہر آج بھی سونا ہے",
                [],
            ),
            (
                "andhere mein ek diya jalaya aur haath mein de diya",
                "अँधेरे में एक दीया जलाया और हाथ में दे दिया",
                "اندھیرے میں ایک دیا جلایا اور ہاتھ میں دے دیا",
                ["दे दीया", "एक दिया जलाया"],
            ),
            (
                "maine kaha ki uski khamoshi ki wajah kya hai",
                "मैंने कहा कि उसकी ख़ामोशी की वजह क्या है",
                "میں نے کہا کہ اس کی خاموشی کی وجہ کیا ہے",
                ["कहा की", "ख़ामोशी कि"],
            ),
        ]

        for src, exp_hi, exp_ur, forbidden in cases:
            res_hi = convert_script(src, target_mode="hindi")
            res_ur = convert_script(src, target_mode="urdu")
            self.assertEqual(res_hi["converted_text"], exp_hi, f"Hindi mismatch for {src!r}")
            self.assertEqual(res_ur["converted_text"], exp_ur, f"Urdu mismatch for {src!r}")
            self.assertEqual(res_hi["converted_text"], unicodedata.normalize("NFC", res_hi["converted_text"]))
            for bad in forbidden:
                self.assertNotIn(bad, res_hi["converted_text"])

            # Verify HTTP /api/script/convert + /api/transliterate preserve disambiguation
            api_hi = self.client.post("/api/script/convert", json={"text": src, "target_mode": "hindi"}).json()
            self.assertEqual(api_hi["converted_text"], exp_hi)

            tr_res = convert_hinglish_to_hindi_and_urdu(src)
            for bad in forbidden:
                self.assertNotIn(bad, tr_res["hindi"])
            if "jitnaa" in src:
                self.assertIn("जितना", tr_res["hindi"])
                self.assertNotIn("जीतना", tr_res["hindi"])
                self.assertNotIn("جیتنا", tr_res["urdu"])
            if "kaha ki" in src:
                self.assertIn("कहा कि", tr_res["hindi"])
                self.assertIn("ख़ामोशी की", tr_res["hindi"])

    def test_02_elongation_normalizer_and_confusable_matrix_counts(self):
        self.assertEqual(
            ct.normalizeHinglishTokens("tumhe jitnaa chaha utnaa kitnaaa bahuttt pyaaaar yaaaara"),
            "tumhe jitna chaha utna kitna bahut pyaar yaara",
        )
        preserved = "baat raat saath jeetna deen soona kaam patta mohabbat meel boora"
        self.assertEqual(ct.normalizeHinglishTokens(preserved), preserved)

        conf = json.loads(ct.CONFUSABLE_PAIRS_FILE.read_text(encoding="utf-8"))
        self.assertEqual(conf.get("normalization"), "NFC")
        self.assertEqual(len(conf.get("pairs") or []), 50)
        for pair in conf["pairs"]:
            self.assertIn("triggers", pair)
            self.assertGreaterEqual(len(pair.get("options") or []), 2)

        # Verify pairs from the 50-pair matrix resolve accurately via context
        khuda_res = convert_script("khuda se dua maanga hai", target_mode="hindi")["converted_text"]
        self.assertIn("ख़ुदा", khuda_res)
        zara_res = convert_script("zara suno dil ki baat", target_mode="hindi")["converted_text"]
        self.assertIn("ज़रा", zara_res)

    def test_03_pass2_audit_matra_and_context_healer_and_alternates(self):
        audited = ct.auditMatraAndContext(
            "tumhe jitnaa chaha utnaa",
            "तुम्हें जीतना चाहा उतना",
            "تمہیں جیتنا چاہا اتنا",
        )
        self.assertEqual(audited["hindi"], "तुम्हें जितना चाहा उतना")
        self.assertEqual(audited["urdu"], "تمہیں جتنا چاہا اتنا")
        self.assertTrue(len(audited["audits"]) >= 1)

        audited_lamp = ct.transliterate_couplet_contextual(
            "andhere mein ek diya jalaya aur haath mein de diya",
            poetic_pauses=False,
        )
        self.assertTrue(any(a["current_hindi"] == "दीया" and a["alternate_hindi"] == "दिया" for a in audited_lamp["alternates"]))

    def test_04_golden_regression_suite_100_percent(self):
        report = dwt.evaluate_regression_suite()
        self.assertGreaterEqual(report["total"], 50)
        self.assertEqual(report["failed"], 0, f"Regression failures: {report['failures']}")
        self.assertEqual(report["accuracy"], 1.0)

    def test_05_real_time_capture_correction_outranks_defaults(self):
        # Teach a custom contextual override via /api/training/capture-correction
        payload = {
            "hinglish_source": "diya",
            "left_context": ["chhat", "par"],
            "right_context": ["rakh"],
            "rejected_output": "दिया",
            "accepted_hindi": "दीया",
            "accepted_urdu": "دیا",
            "source": "user_verified",
        }
        resp = self.client.post("/api/training/capture-correction", json=payload)
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["record"]["accepted_hindi"], "दीया")
        self.assertEqual(data["record"]["normalized_hinglish"], "diya")

        # Subsequent conversion on that exact phrase MUST prioritize the user-verified rule
        conv = self.client.post(
            "/api/script/convert",
            json={"text": "chhat par diya rakh aa", "target_mode": "hindi"},
        ).json()
        self.assertIn("छत पर दीया", conv["converted_text"])

        status = self.client.get("/api/training/status").json()
        self.assertGreaterEqual(status["stats"]["user_taught_count"], 1)

    def test_06_daily_web_trainer_quarantine_consensus_and_rollback_gate(self):
        # Whitelist checks
        self.assertTrue(dwt.is_allowed_source_url("https://hi.wikisource.org/w/api.php"))
        self.assertTrue(dwt.is_allowed_source_url("https://datasets-server.huggingface.co/rows?dataset=ai4bharat%2FAksharantar"))
        self.assertFalse(dwt.is_allowed_source_url("https://random-untrusted-spam.example.com/feed"))

        # Nuqta sanity filter checks
        ok_clean, _ = dwt.passes_nuqta_sanity_filter("ये ग़ज़ल और ख़ामोशी वक़्त की बात है")
        ok_bad_nuqta, reason_n = dwt.passes_nuqta_sanity_filter("यह गजल और खामोशी की बात है")
        ok_spam, reason_s = dwt.passes_nuqta_sanity_filter("<script>alert(1)</script> ग़ज़ल")
        self.assertTrue(ok_clean)
        self.assertFalse(ok_bad_nuqta)
        self.assertIn("stripped_nuqta", reason_n)
        self.assertFalse(ok_spam)
        self.assertEqual(reason_s, "html_or_spam")

        # Consensus threshold: 3 occurrences promote, 1 occurrence goes to pending_review
        docs = [
            {"source": "hi_wikisource:1", "hindi": "ग़ज़ल की महफ़िल सजी"},
            {"source": "hi_wikisource:2", "hindi": "ग़ज़ल की बात अलग है"},
            {"source": "rss_hi", "hindi": "ग़ज़ल की शाम सुहानी"},
            {"source": "hi_wikisource:3", "hindi": "बाग़ का फूल खिला"},  # single occurrence -> pending
        ]
        mined = dwt.process_corpus_batch(docs, min_count=3)
        promoted_phrases = {x["phrase_hinglish"] for x in mined["promoted"]}
        pending_phrases = {x["phrase_hinglish"] for x in mined["pending"]}
        self.assertTrue(any("ghazal" in p for p in promoted_phrases), promoted_phrases)
        self.assertTrue(any("baagh" in p or "baag" in p or "kaa" in p for p in pending_phrases), pending_phrases)

        # Zero-regression rollback gate test with isolated temp snapshots dir
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(dwt, "SNAPSHOTS_DIR", Path(tmpdir)):
                calls = {"n": 0}

                def fake_regressing_eval():
                    calls["n"] += 1
                    # First call = pre (1.0), Second call = post regression (0.70)
                    return {"total": 55, "passed": 55 if calls["n"] == 1 else 38, "failed": 0 if calls["n"] == 1 else 17, "accuracy": 1.0 if calls["n"] == 1 else 0.70, "failures": []}

                rb_report = dwt.run_daily_training(
                    offline=True,
                    extra_documents=docs,
                    benchmark_fn=fake_regressing_eval,
                )
                self.assertTrue(rb_report["rolled_back"])
                self.assertEqual(rb_report["status"], "rolled_back")
                snap_files = list(Path(tmpdir).glob("*.json"))
                self.assertTrue(len(snap_files) >= 1)

        # Clean offline pending promotion + approve flow
        with tempfile.TemporaryDirectory() as tmpdir2:
            with patch.object(dwt, "SNAPSHOTS_DIR", Path(tmpdir2)):
                ok_report = dwt.run_daily_training(
                    offline=True,
                    extra_documents=[{"source": "test_single", "hindi": "हज़ारों मील आगे जाना है"}],
                )
                self.assertTrue(ok_report["success"])
                self.assertEqual(ok_report["status"], "promoted")
                self.assertEqual(ok_report["accuracy"] if "accuracy" in ok_report else ok_report["benchmark_accuracy"], 1.0)
                st = self.client.get("/api/training/status").json()
                pend_items = st.get("pending_review") or []
                if pend_items:
                    pid = pend_items[0]["id"]
                    res_app = self.client.post("/api/training/pending/resolve", json={"pending_id": pid, "action": "approve"})
                    self.assertEqual(res_app.status_code, 200)
                    self.assertTrue(res_app.json()["success"])

    def test_07_schema_workflow_ui_and_kavya_guardrail(self):
        schema_sql = (BASE_DIR / "supabase" / "schema.sql").read_text(encoding="utf-8")
        self.assertIn("public.transliteration_training_memory", schema_sql)
        self.assertIn("public.daily_training_logs", schema_sql)

        wf_path = BASE_DIR / ".github" / "workflows" / "daily-talaffuz-train.yml"
        self.assertTrue(wf_path.exists())
        wf_text = wf_path.read_text(encoding="utf-8")
        self.assertIn('cron: "0 21 * * *"', wf_text)
        self.assertIn("scripts/daily_web_trainer.py", wf_text)

        html_text = (BASE_DIR / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("hinglishAlternatesBar", html_text)
        # Stage Pronunciation Trainer & Self-Training drawer removed from Recite & Generate Master
        self.assertNotIn('id="stageTalaffuzFixer"', html_text)

        app_text = (BASE_DIR / "static" / "app.js").read_text(encoding="utf-8")
        for fn_hook in ("loadSelfTrainingStatus", "runDailyTrainingNow"):
            self.assertIn(fn_hook, app_text)

        # Verify Kavya locked baseline untouched + Hindi/Urdu-only TTS hard gate preserves contextual disambiguation
        from backend.talaffuz_tutor import PoetryTalaffuzTutor, assert_native_recitation_script
        from backend.emotion_engine import compute_emotion_prosody

        emo_profile = compute_emotion_prosody("neutral")
        self.assertEqual(emo_profile.final_rate, 0)
        self.assertEqual(emo_profile.final_pitch, 0)

        prep_kavya = PoetryTalaffuzTutor.prepare(
            "tumhe jitnaa chaha utnaa kisi ko nahi",
            agent_id="veena-kavya",
        )
        self.assertTrue(prep_kavya.get("kavya_locked"))
        self.assertEqual(prep_kavya.get("target_script"), "devanagari")
        spoken_kavya, gate_info = assert_native_recitation_script(
            prep_kavya.get("wire_tts_text") or prep_kavya.get("final_text") or "",
            agent_id="veena-kavya",
        )
        self.assertIn("जितना", spoken_kavya)
        self.assertNotIn("जीतना", spoken_kavya)
        self.assertLessEqual(gate_info.get("latin_ratio", 0.0), 0.05)


if __name__ == "__main__":
    unittest.main()
