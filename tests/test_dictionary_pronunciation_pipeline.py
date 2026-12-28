"""
End-to-end regression tests for Predictive Words display spelling vs.
script-specific TTS phonetic overrides (hi-IN, ur-PK, en-IN),
IPA artifact rejection + Gemini retry, R2 v2 cache key busting,
and durable Vercel (Supabase/R2) pronunciation persistence.
"""
from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydub import AudioSegment

import main as app_main
from backend.pronunciation_engine import apply_pronunciation_rules
from backend.services.dictionary_service import (
    _DICT_CACHE_SCHEMA,
    _is_valid_gemini_phonetic_payload,
    build_tri_engine_sync_entry,
    lookup_dictionary_word,
)
from backend.services.r2_audio_cache import AUDIO_CACHE_VERSION, build_audio_cache_key


_IPA_CHAR_RE = re.compile(r"[/\[\]əɑːʃŋɪʊɡɾɦʰˈˌɛɔʔʕ]")
_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_URDU_RE = re.compile(r"[\u0600-\u06FF]")


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


class TestDictionaryPronunciationPipeline(unittest.TestCase):
    FIVE_PROOF_WORDS = [
        ("ज़माना", "ज़माना", "ज़-माना"),
        ("ख़ामोशी", "खामोशी", "ख़ा-मोशी"),
        ("इश्क़", "इश्क", "इश्क़्"),
        ("रचना", "रचना", "रच्ना"),
        ("दर्द-ए-दिल", "दर्द-ए-दिल", "दर्दे दिल"),
    ]

    def test_five_poetic_words_display_vs_spoken_separation(self):
        for canonical_disp, unnuqta_variant, expected_hi in self.FIVE_PROOF_WORDS:
            for query in {canonical_disp, unnuqta_variant}:
                res = lookup_dictionary_word(query, script="hindi")
                self.assertTrue(res["success"], f"lookup failed for {query}")
                self.assertEqual(res["display_word"], canonical_disp)
                self.assertTrue(str(res.get("meaning_cue") or "").strip())
                self.assertEqual(res["spoken_hi"], expected_hi)
                self.assertNotEqual(res["spoken_hi"], res["display_word"])

                spoken_hi = res["spoken_hi"]
                spoken_ur = res["spoken_ur"]
                spoken_en = res["spoken_en"]

                # Strict script isolation + no IPA + <= 1 hyphen
                self.assertTrue(_DEVANAGARI_RE.search(spoken_hi))
                self.assertFalse(_URDU_RE.search(spoken_hi))
                self.assertLessEqual(spoken_hi.count("-"), 1)
                self.assertIsNone(_IPA_CHAR_RE.search(spoken_hi))

                self.assertTrue(_URDU_RE.search(spoken_ur))
                self.assertFalse(_DEVANAGARI_RE.search(spoken_ur))
                self.assertFalse(any("a" <= c.lower() <= "z" for c in spoken_ur))
                self.assertIsNone(_IPA_CHAR_RE.search(spoken_ur))

                self.assertTrue(spoken_en)
                self.assertFalse(_DEVANAGARI_RE.search(spoken_en))
                self.assertFalse(_URDU_RE.search(spoken_en))
                self.assertLessEqual(spoken_en.count("-"), 1)
                self.assertIsNone(_IPA_CHAR_RE.search(spoken_en))

                suggestions = res.get("suggestions") or []
                self.assertGreaterEqual(len(suggestions), 1)
                top = suggestions[0]
                for field in ("display_word", "meaning_cue", "spoken_hi", "spoken_ur", "spoken_en"):
                    self.assertTrue(str(top.get(field) or "").strip(), f"Missing {field} on top suggestion")

    def test_ipa_rejection_and_gemini_retry_schema_v2(self):
        # 1. IPA validator rejects IPA symbols, multi-hyphen, and cross-script leakage
        self.assertFalse(
            _is_valid_gemini_phonetic_payload(
                {
                    "display_word": "ज़माना",
                    "meaning_cue": "era / age",
                    "spoken_hi": "/zəˈmɑːnɑː/",
                    "spoken_ur": "زَمَانَہ",
                    "spoken_en": "za-maanaa",
                },
                "ज़माना",
            )
        )
        self.assertFalse(
            _is_valid_gemini_phonetic_payload(
                {
                    "display_word": "तसव्वुर",
                    "meaning_cue": "imagination",
                    "spoken_hi": "त-सव-वुर",
                    "spoken_ur": "تَصَوُّر",
                    "spoken_en": "ta-sav-vur",
                },
                "तसव्वुर",
            )
        )
        self.assertFalse(
            _is_valid_gemini_phonetic_payload(
                {
                    "display_word": "मुहाफ़िज़",
                    "meaning_cue": "protector",
                    "spoken_hi": "मु-हाफ़िज़",
                    "spoken_ur": "मुहाफ़िज़",  # Devanagari leak into spoken_ur
                    "spoken_en": "mu-haafiz",
                },
                "मुहाफ़िज़",
            )
        )
        self.assertTrue(
            _is_valid_gemini_phonetic_payload(
                {
                    "display_word": "मुहाफ़िज़",
                    "meaning_cue": "guardian / protector",
                    "spoken_hi": "मु-हाफ़िज़",
                    "spoken_ur": "مُحَافِظ",
                    "spoken_en": "mu-haafiz",
                },
                "मुहाफ़िज़",
            )
        )

        # 2. Tier-2 Gemini lookup retries once when Gemini first emits IPA
        import backend.services.dictionary_service as dict_svc

        calls = {"n": 0}

        def _fake_post(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                bad_json = json.dumps(
                    {
                        "display_word": "मुहाफ़िज़",
                        "meaning_cue": "guardian",
                        "spoken_hi": "mʊˈhɑːfɪz",
                        "spoken_ur": "مُحَافِظ",
                        "spoken_en": "mu-haafiz",
                    },
                    ensure_ascii=False,
                )
                return _FakeResponse(200, {"candidates": [{"content": {"parts": [{"text": bad_json}]}}]})
            good_json = json.dumps(
                {
                    "display_word": "मुहाफ़िज़",
                    "meaning_cue": "guardian / keeper",
                    "spoken_hi": "मु-हाफ़िज़",
                    "spoken_ur": "مُحَافِظ",
                    "spoken_en": "mu-haafiz",
                },
                ensure_ascii=False,
            )
            return _FakeResponse(200, {"candidates": [{"content": {"parts": [{"text": good_json}]}}]})

        with tempfile.TemporaryDirectory() as tmpdir:
            cache_file = Path(tmpdir) / "dict_cache.json"
            with (
                patch.dict("os.environ", {"GEMINI_API_KEY": "dummy-key"}),
                patch.object(dict_svc, "_DICT_CACHE_FILE", cache_file),
                patch("backend.services.r2_storage.is_r2_configured", return_value=False),
                patch.object(dict_svc, "get_gemini_model_chain", return_value=["gemini-2.5-flash"]),
                patch("requests.post", side_effect=_fake_post),
            ):
                res = dict_svc.lookup_dictionary_word("मुहाफ़िज़", script="hindi")
                self.assertTrue(res["success"])
                self.assertEqual(res["tier"], "tier2_gemini")
                self.assertEqual(res["display_word"], "मुहाफ़िज़")
                self.assertEqual(res["spoken_hi"], "मु-हाफ़िज़")
                self.assertEqual(res["spoken_ur"], "مُحَافِظ")
                self.assertEqual(res["spoken_en"], "mu-haafiz")
                self.assertEqual(calls["n"], 2)
                self.assertTrue(cache_file.exists())
                saved = json.loads(cache_file.read_text(encoding="utf-8"))
                self.assertEqual(_DICT_CACHE_SCHEMA, "dict_v2")
                self.assertEqual(len(saved), 1)
                cached_doc = next(iter(saved.values()))
                self.assertEqual(cached_doc["spoken_hi"], "मु-हाफ़िज़")

    def test_dictionary_listen_routes_spoken_phonetics_and_busts_v2_cache(self):
        self.assertEqual(AUDIO_CACHE_VERSION, "v3")
        _, _, raw_sha = build_audio_cache_key(
            "word", voice_id="hi-IN-SwaraNeural", word="रचना", spoken_override="रचना", script="hi-IN"
        )
        _, _, tuned_sha = build_audio_cache_key(
            "word", voice_id="hi-IN-SwaraNeural", word="रचना", spoken_override="रच्ना", script="hi-IN"
        )
        self.assertNotEqual(raw_sha, tuned_sha)

        captured_calls = []

        async def _fake_synth(*, text: str, voice: str, **kwargs):
            captured_calls.append({"text": text, "voice": voice})
            return AudioSegment.silent(duration=180, frame_rate=24000)

        with (
            patch("backend.tts_engine.synthesize_phrase_edge_tts", side_effect=_fake_synth),
            patch("backend.services.r2_storage.is_r2_configured", return_value=False),
            TestClient(app_main.app) as client,
        ):
            # Hindi voice -> speaks spoken_hi ("रच्ना"), NEVER raw "रचना"
            r_hi = client.post(
                "/api/dictionary/listen",
                json={"word": "रचना", "voice_id": "hi-IN-SwaraNeural"},
            )
            self.assertEqual(r_hi.status_code, 200, r_hi.text)
            j_hi = r_hi.json()
            self.assertEqual(j_hi["display_word"], "रचना")
            self.assertEqual(j_hi["spoken_used"], "रच्ना")
            self.assertEqual(captured_calls[-1]["text"], "रच्ना")
            self.assertEqual(captured_calls[-1]["voice"], "hi-IN-SwaraNeural")

            # Urdu voice -> speaks spoken_ur (aerab Nastaliq)
            r_ur = client.post(
                "/api/dictionary/listen",
                json={"word": "ख़ामोशी", "voice_id": "ur-PK-UzmaNeural"},
            )
            self.assertEqual(r_ur.status_code, 200, r_ur.text)
            j_ur = r_ur.json()
            self.assertEqual(j_ur["spoken_used"], "خَاموشِی")
            self.assertEqual(captured_calls[-1]["text"], "خَاموشِی")
            self.assertEqual(captured_calls[-1]["voice"], "ur-PK-UzmaNeural")

            # Hinglish / English-India voice -> speaks spoken_en syllables
            r_en = client.post(
                "/api/dictionary/listen",
                json={"word": "ज़माना", "voice_id": "en-IN-NeerjaNeural"},
            )
            self.assertEqual(r_en.status_code, 200, r_en.text)
            j_en = r_en.json()
            self.assertEqual(j_en["spoken_used"], "za-maanaa")
            self.assertEqual(captured_calls[-1]["text"], "za-maanaa")
            self.assertEqual(captured_calls[-1]["voice"], "en-IN-NeerjaNeural")

            # Explicit override changes spoken output & R2 cache key SHA
            r_ov = client.post(
                "/api/dictionary/listen",
                json={"word": "रचना", "voice_id": "hi-IN-SwaraNeural", "spoken_override": "रच्-ना"},
            )
            self.assertEqual(r_ov.status_code, 200, r_ov.text)
            j_ov = r_ov.json()
            self.assertEqual(j_ov["spoken_used"], "रच्-ना")
            self.assertNotEqual(j_ov["cache_key_sha"], j_hi["cache_key_sha"])

    def test_vercel_r2_sync_persistence_and_synthesize_lexicon_protection(self):
        import backend.services.r2_storage as r2_mod
        import backend.services.supabase_service as sb_svc

        repo_root = Path(__file__).resolve().parent.parent
        locked_fixes = (repo_root / "data" / "pronunciation_fixes.json").read_bytes()
        locked_anchors = (repo_root / "backend" / "veena_anchors.json").read_bytes()

        r2_bucket: dict[str, bytes] = {}

        def _fake_upload(data: bytes, *, key: str, content_type: str = "", **kwargs):
            r2_bucket[key] = bytes(data)
            return {"success": True, "key": key, "url": f"https://r2.test/{key}"}

        def _fake_download(key: str, **kwargs):
            return r2_bucket.get(key)

        uid = "vercel-user-proof-42"
        entry = build_tri_engine_sync_entry(
            word="रचना",
            display_word="रचना",
            script="hindi",
            spoken_hi="रच्ना",
            spoken_ur="رَچنَا",
            spoken_en="rach-naa",
            meaning="creation / composition",
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_store = Path(tmpdir) / "store.json"
            with (
                patch.object(sb_svc, "_LOCAL_STORE_PATH", tmp_store),
                patch.object(sb_svc, "is_supabase_configured", return_value=True),
                patch.object(sb_svc, "save_script_record", side_effect=RuntimeError("HTTP 409 Conflict")),
                patch.object(sb_svc, "list_saved_scripts", side_effect=RuntimeError("Supabase transient read error")),
                patch.object(r2_mod, "is_r2_configured", return_value=True),
                patch.object(r2_mod, "upload_media_bytes", side_effect=_fake_upload),
                patch.object(r2_mod, "download_media_bytes_by_key", side_effect=_fake_download),
            ):
                ok = sb_svc.save_user_dictionary_sync(uid, "रचना", entry)
                self.assertTrue(ok)
                self.assertEqual(len(r2_bucket), 1)
                expected_key = sb_svc._dict_sync_r2_key(uid)
                self.assertIn(expected_key, r2_bucket)

                # Simulate fresh Vercel cold start with empty local store -> R2 restores overrides
                tmp_store.unlink(missing_ok=True)
                loaded = sb_svc.get_user_dictionary_syncs(uid)
                self.assertIn("रचना", loaded)
                restored_entry = loaded["रचना"]
                self.assertEqual(restored_entry["spoken_hi"], "रच्ना")
                self.assertEqual(restored_entry["spoken_ur"], "رَچنَا")
                self.assertEqual(restored_entry["spoken_en"], "rach-naa")

        # Verify pronunciation engine applies restored entry cleanly per voice group without bleed
        hi_applied = apply_pronunciation_rules(
            "रचना सुंदर है", voice_id="hi-IN-SwaraNeural", lexicon_entries=[restored_entry], provider="plain"
        )
        ur_applied = apply_pronunciation_rules(
            "رچنا", voice_id="ur-IN-SalmanNeural", lexicon_entries=[restored_entry], provider="plain"
        )
        en_applied = apply_pronunciation_rules(
            "रचना", voice_id="en-IN-PrabhatNeural", lexicon_entries=[restored_entry], provider="plain"
        )
        self.assertIn("रच्ना", hi_applied["plain_text"])
        self.assertIn("رَچنَا", ur_applied["plain_text"])
        self.assertFalse(_DEVANAGARI_RE.search(ur_applied["plain_text"]))
        self.assertIn("rach-naa", en_applied["plain_text"])

        self.assertEqual(locked_fixes, (repo_root / "data" / "pronunciation_fixes.json").read_bytes())
        self.assertEqual(locked_anchors, (repo_root / "backend" / "veena_anchors.json").read_bytes())


if __name__ == "__main__":
    unittest.main()
