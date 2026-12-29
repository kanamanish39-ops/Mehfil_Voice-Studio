from __future__ import annotations

import asyncio
import base64
import io
import json
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydub import AudioSegment
from pydub.generators import Sine

import backend.pronunciation_store as pstore
import backend.soundscapes as soundscapes
import backend.tts_engine as te
from backend.edge_tts_diction import (
    build_chirp_poetic_text,
    prepare_edge_tts_spoken_text,
    sanitize_edge_tts_text,
)
from backend.phonetic_lookup import offline_rule_phoneticizer
from backend.poetic_pronunciation_seed import find_seed_entry
from backend.processor import devanagari_to_roman_hinglish, devanagari_to_urdu_script
from backend.pronunciation_engine import apply_explicit_overrides_locked, apply_pronunciation_rules
from backend.services.dictionary_service import lookup_dictionary_word
from backend.services.phonetic_guard import (
    HOMOGRAPH_MINIMAL_PAIR_IPA,
    PROTECTED_PLAIN_HOMOGRAPHS,
    is_cross_homograph_pair,
    is_protected_plain_homograph,
    normalize_devanagari_for_tts,
    render_single_pass_ssml,
    sanitize_engine_ipa,
    smooth_izafat_for_tts,
    strip_devanagari_nuqta,
)
from backend.services.rewrite_dictionary import invalidate_rewrite_caches, lookup_rewrite_free
from backend.services import r2_storage as r2s, supabase_service as sb_svc
import main as app_main

ROOT_DIR = Path(__file__).resolve().parent.parent


def _pcm_wav_bytes(duration_ms: int = 240, sr: int = 24000) -> bytes:
    tone = Sine(330).to_audio_segment(duration=duration_ms).set_frame_rate(sr).set_channels(1).set_sample_width(2)
    buf = io.BytesIO()
    tone.export(buf, format="wav")
    return buf.getvalue()


class _FakeAsyncResponse:
    def __init__(self, status_code: int, *, json_body=None, content: bytes = b"", text: str = ""):
        self.status_code = status_code
        self._json = json_body
        self.content = content
        self.text = text

    def json(self):
        return self._json if self._json is not None else {}


class TestPhoneticsAndReciterClarity(unittest.TestCase):
    def test_01_live_dictionaries_have_zero_poisoned_homographs_or_corrupt_rules(self):
        fixes_path = ROOT_DIR / "data" / "pronunciation_fixes.json"
        fixes = json.loads(fixes_path.read_text(encoding="utf-8"))
        entries = fixes.get("entries") or fixes
        if isinstance(entries, dict):
            iter_fixes = list(entries.items())
        else:
            iter_fixes = [(str(e.get("word") or e.get("displayHindi") or ""), e) for e in entries if isinstance(e, dict)]

        for w_key, val in iter_fixes:
            if w_key in PROTECTED_PLAIN_HOMOGRAPHS and isinstance(val, dict):
                sp = str(val.get("spokenHindi") or val.get("spoken_hi") or val.get("spoken") or "")
                self.assertFalse(is_cross_homograph_pair(w_key, sp), f"Poisoned rule in pronunciation_fixes.json: {w_key} -> {sp}")
                for wh in val.get("wrongHindi") or ():
                    self.assertFalse(is_protected_plain_homograph(str(wh)), f"Poisoned wrongHindi={wh} on {w_key}")

        scoped_hi = ((fixes.get("__engine_scoped__") or {}).get("hi-IN") or {})
        self.assertEqual(scoped_hi.get("मृगतृष्णा", {}).get("spoken"), "मृगतृष्णा")
        self.assertEqual(scoped_hi.get("अक्सर", {}).get("spoken"), "अक्सर")

        pack_path = ROOT_DIR / "data" / "mehfil_edge_lexicon.json"
        pack_doc = json.loads(pack_path.read_text(encoding="utf-8"))
        pack_rows = pack_doc.get("entries") if isinstance(pack_doc, dict) else pack_doc
        for row in pack_rows:
            if not isinstance(row, dict) or row.get("lang") != "hi":
                continue
            w = str(row.get("word") or "")
            sp_hi = str(row.get("spoken_hi") or "")
            if is_protected_plain_homograph(w):
                self.assertFalse(
                    is_cross_homograph_pair(w, sp_hi),
                    f"Poisoned cross-homograph entry in mehfil_edge_lexicon.json: {w} -> {sp_hi}",
                )

    def test_02_homograph_shield_across_seed_dict_rewrite_and_translators(self):
        for bare in ("सजा", "सजी", "सजे", "सजावट", "राज", "जरा", "जमाना"):
            self.assertTrue(is_protected_plain_homograph(bare), f"Missing protected homograph: {bare}")
            seed_hit = find_seed_entry(bare)
            if seed_hit:
                self.assertFalse(is_cross_homograph_pair(bare, seed_hit.get("displayHindi", "")), f"Seed cross-hit on {bare}: {seed_hit}")
            dict_hit = lookup_dictionary_word(bare, script="hindi")
            self.assertFalse(is_cross_homograph_pair(bare, dict_hit.get("display_word", "")), f"Dict cross-hit on {bare}: {dict_hit}")

            with (
                patch.object(sb_svc, "is_supabase_configured", return_value=False),
                patch.object(r2s, "is_r2_configured", return_value=False),
            ):
                invalidate_rewrite_caches()
                rw_hit = lookup_rewrite_free(bare, script="hindi")
                self.assertFalse(
                    is_cross_homograph_pair(bare, rw_hit.get("display_word", "")),
                    f"Rewrite cross-hit on {bare}: {rw_hit}",
                )

        self.assertEqual(devanagari_to_roman_hinglish("सजा").strip(), "sajaa")
        self.assertEqual(devanagari_to_roman_hinglish("सज़ा").strip(), "sazaa")
        self.assertEqual(devanagari_to_roman_hinglish("फिसल").strip(), "phisal")
        self.assertEqual(devanagari_to_roman_hinglish("फ़िसल").strip(), "fisal")
        self.assertEqual(devanagari_to_roman_hinglish("लड़का").strip(), "larkaa")
        self.assertEqual(devanagari_to_roman_hinglish("इज़्ज़त").strip(), "izzat")
        self.assertEqual(devanagari_to_roman_hinglish("ज्ञान").strip(), "gyaan")
        self.assertEqual(devanagari_to_roman_hinglish("अतः").strip(), "atah")
        self.assertEqual(devanagari_to_roman_hinglish("झ़ाला").strip(), "zhaalaa")

        self.assertEqual(devanagari_to_urdu_script("सजा").strip(), "سجا")
        self.assertEqual(devanagari_to_urdu_script("सज़ा").strip(), "سزا")

        ipa_saja, _ = offline_rule_phoneticizer("सजा")
        ipa_saza, _ = offline_rule_phoneticizer("सज़ा")
        self.assertIn("dʒ", ipa_saja)
        self.assertNotIn("z", ipa_saja)
        self.assertIn("z", ipa_saza)
        self.assertNotIn("dʒ", ipa_saza)
        ipa_kham, _ = offline_rule_phoneticizer("ख़ामोशी")
        self.assertIn("x", ipa_kham)
        ipa_ladka, _ = offline_rule_phoneticizer("लड़का")
        self.assertIn("ɽ", ipa_ladka)
        ipa_qay, _ = offline_rule_phoneticizer("क़यामत")
        self.assertIn("q", ipa_qay)
        ipa_gzl, _ = offline_rule_phoneticizer("ग़ज़ल")
        self.assertIn("ɣ", ipa_gzl)

    def test_03_unicode_nfd_nfc_reversed_nuqta_zwnj_and_izafat_smoothing(self):
        # Legacy precomposed U+095B (ज़), reversed nuqta order (ज़ा = ज+ा+\u093c), double nuqta, ZWSP stripped, ZWNJ preserved
        self.assertEqual(normalize_devanagari_for_tts("स\u095bा"), "सज\u093cा")
        self.assertEqual(normalize_devanagari_for_tts("सजा\u093c"), "सज\u093cा")
        self.assertEqual(normalize_devanagari_for_tts("सज\u093c\u093cा"), "सज\u093cा")
        self.assertEqual(normalize_devanagari_for_tts("सजा\u200b\ufeff\u00ad"), "सजा")
        self.assertEqual(normalize_devanagari_for_tts("सजा\u200c"), "सजा\u200c")
        self.assertEqual(strip_devanagari_nuqta("सज़ा और क़यामत"), "सजा और कयामत")

        smoothed = smooth_izafat_for_tts("धीरे-धीरे, पल-पल, शब-ए-ग़म और ग़म-ओ-ख़ुशी")
        self.assertIn("धीरे धीरे", smoothed)
        self.assertIn("पल पल", smoothed)
        self.assertIn("शबे ग़म", smoothed)
        self.assertIn("ग़मो ख़ुशी", smoothed)

        couplet = "सजा दो घर और सज़ा भी सुनाओ, धीरे-धीरे"
        for vid in ("hi-IN-MadhurNeural", "hi-IN-SwaraNeural"):
            spoken_edge, _ = prepare_edge_tts_spoken_text(couplet, voice=vid, content_mode="poem")
            self.assertIn("सजा दो घर", spoken_edge)
            self.assertIn("सज़ा भी", spoken_edge)
            self.assertIn("धीरे धीरे", spoken_edge)
            self.assertEqual(sanitize_edge_tts_text(spoken_edge, vid), spoken_edge)
            self.assertFalse(re.search(r"<[^>]+>", spoken_edge))

        chirp_txt, chirp_ipa, _ = build_chirp_poetic_text(couplet, locale="hi-IN", voice_id="hi-IN-Chirp3-HD-Charon")
        self.assertIn("सजा दो घर", chirp_txt)
        self.assertIn("सज़ा भी", chirp_txt)
        self.assertEqual(chirp_ipa.get("सजा"), "sə.dʒɑː")
        self.assertEqual(chirp_ipa.get("सज़ा"), "sə.zɑː")

        locked_out, slots, _ = apply_explicit_overrides_locked(couplet, voice_id="hi-IN-MadhurNeural")
        self.assertNotIn("सजा", "".join(v for _, v in slots))
        self.assertIn("सजा", locked_out)
        rule_res = apply_pronunciation_rules(couplet, voice_id="hi-IN-MadhurNeural")
        self.assertIn("सजा दो घर", rule_res["plain_text"])

    def test_04_google_chirp3_ssml_custom_prons_exclusion_and_400_fallback(self):
        raw_wav_b64 = base64.b64encode(_pcm_wav_bytes()).decode("ascii")
        recorded_bodies = []

        class _MockGoogleClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def post(self, url, headers=None, json=None):
                recorded_bodies.append(json)
                if len(recorded_bodies) == 1:
                    return _FakeAsyncResponse(400, text='{"error":{"message":"invalid SSML phoneme"}}')
                return _FakeAsyncResponse(200, json_body={"audioContent": raw_wav_b64})

        with (
            tempfile.TemporaryDirectory() as td,
            patch.object(pstore, "_STORE_LOCAL_PATH", Path(td) / "store.json"),
            patch.object(sb_svc, "is_supabase_configured", return_value=False),
            patch.object(r2s, "is_r2_configured", return_value=False),
            patch("backend.tts_engine.httpx.AsyncClient", _MockGoogleClient),
            patch("backend.quota_guard.can_spend", return_value=True),
            patch("backend.quota_guard.record_usage"),
        ):
            pstore.invalidate_store_memory_cache()
            seg, rules, g_voice = asyncio.run(
                te.synthesize_google_chirp3_hd(
                    text="सजा दो घर, सज़ा मिली, क़यामत आई",
                    voice_id="hi-IN-Chirp3-HD-Charon",
                    content_mode="poem",
                    api_key="fake-owner-google-key",
                    allow_quota_debit=False,
                )
            )
            self.assertEqual(len(recorded_bodies), 2)
            first_req, second_req = recorded_bodies[0], recorded_bodies[1]
            self.assertEqual(first_req["audioConfig"]["sampleRateHertz"], 24000)
            self.assertEqual(first_req["audioConfig"]["audioEncoding"], "LINEAR16")
            self.assertIn("ssml", first_req["input"])
            self.assertNotIn("customPronunciations", first_req["input"])
            # Valid XML SSML with distinct IPA for सजा (/dʒ/) vs सज़ा (/z/)
            root = ET.fromstring(first_req["input"]["ssml"])
            ph_map = {el.text: el.attrib.get("ph") for el in root.iter("phoneme")}
            self.assertEqual(ph_map.get("सजा"), HOMOGRAPH_MINIMAL_PAIR_IPA["सजा"])
            self.assertEqual(ph_map.get("सज़ा"), "sə.zɑː")
            # Markup fallback keeps customPronunciations on hi-IN
            self.assertIn("markup", second_req["input"])
            self.assertIn("customPronunciations", second_req["input"])
            self.assertGreater(len(seg), 50)

            # ur-IN MUST never send customPronunciations even in markup fallback
            recorded_bodies.clear()
            asyncio.run(
                te.synthesize_google_chirp3_hd(
                    text="خاموشی میں غزل",
                    voice_id="ur-IN-Chirp3-HD-Aoede",
                    content_mode="poem",
                    api_key="fake-owner-google-key",
                    allow_quota_debit=False,
                )
            )
            for req_body in recorded_bodies:
                self.assertNotIn("customPronunciations", req_body["input"])

    def test_05_azure_f0_valid_xml_single_pass_and_400_retry_vs_401_fail_fast(self):
        wav_bytes = _pcm_wav_bytes()
        posted_ssmls = []

        class _MockAzureRetryClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def post(self, url, headers=None, content=b""):
                ssml_str = content.decode("utf-8") if isinstance(content, (bytes, bytearray)) else str(content)
                posted_ssmls.append(ssml_str)
                ET.fromstring(ssml_str)
                if "<phoneme" in ssml_str or "<mstts:express-as" in ssml_str:
                    return _FakeAsyncResponse(400, text="bad phoneme or express-as")
                return _FakeAsyncResponse(200, content=wav_bytes)

        with (
            tempfile.TemporaryDirectory() as td,
            patch.object(pstore, "_STORE_LOCAL_PATH", Path(td) / "store.json"),
            patch.object(sb_svc, "is_supabase_configured", return_value=False),
            patch.object(r2s, "is_r2_configured", return_value=False),
            patch("backend.tts_engine.httpx.AsyncClient", _MockAzureRetryClient),
            patch("backend.quota_guard.can_spend", return_value=True),
            patch("backend.quota_guard.record_usage"),
        ):
            pstore.invalidate_store_memory_cache()
            seg, _, _ = asyncio.run(
                te.synthesize_azure_f0(
                    text="सजा दो घर & सज़ा भी",
                    voice_id="hi-IN-SwaraNeural",
                    content_mode="poem",
                    ssml_style="empathetic",
                    api_key="fake-owner-azure-key",
                    azure_region="centralindia",
                    allow_quota_debit=False,
                )
            )
            self.assertEqual(len(posted_ssmls), 3)
            self.assertIn("<mstts:express-as", posted_ssmls[0])
            self.assertIn("<phoneme", posted_ssmls[0])
            self.assertNotIn("<mstts:express-as", posted_ssmls[1])
            self.assertIn("<phoneme", posted_ssmls[1])
            self.assertNotIn("<phoneme", posted_ssmls[2])
            self.assertNotIn("&amp;lt;", posted_ssmls[0])
            self.assertGreater(len(seg), 50)

        # HTTP 401 MUST fail fast without retrying
        auth_calls = []

        class _MockAzure401Client:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def post(self, url, headers=None, content=b""):
                auth_calls.append(1)
                return _FakeAsyncResponse(401, text="Unauthorized")

        with (
            tempfile.TemporaryDirectory() as td,
            patch.object(pstore, "_STORE_LOCAL_PATH", Path(td) / "store.json"),
            patch.object(sb_svc, "is_supabase_configured", return_value=False),
            patch.object(r2s, "is_r2_configured", return_value=False),
            patch("backend.tts_engine.httpx.AsyncClient", _MockAzure401Client),
        ):
            pstore.invalidate_store_memory_cache()
            with self.assertRaises(te.CloudProviderFailover):
                asyncio.run(
                    te.synthesize_azure_f0(
                        text="सजा दो घर",
                        voice_id="hi-IN-SwaraNeural",
                        content_mode="poem",
                        ssml_style="empathetic",
                        api_key="bad-key",
                        azure_region="centralindia",
                        allow_quota_debit=False,
                    )
                )
            self.assertEqual(len(auth_calls), 1)

    def test_06_single_pass_ssml_and_ipa_sanitizer_contracts(self):
        # Stripping combining dental (U+032A) and tie bar (U+0361), allowing user tilde only when allowed
        cleaned_google = sanitize_engine_ipa("d͡ʒə.mɑː.n̪ɑː", engine="google-chirp3-hd", allow_user_tilde=False)
        self.assertNotIn("\u032a", cleaned_google)
        self.assertNotIn("\u0361", cleaned_google)
        xml_body = render_single_pass_ssml("A & B सजा <script>", ipa_map={"सजा": "sə.dʒɑː"})
        ET.fromstring(f"<speak>{xml_body}</speak>")
        self.assertNotIn("<script>", xml_body)
        self.assertIn("sə.dʒɑː", xml_body)

    def test_07_bgm_ducking_headroom_and_lead_silence_margin(self):
        import numpy as np

        self.assertEqual(soundscapes.calculate_bgm_gain_db(45), -11.0)
        # At 45% default base (-11 dB) + -6.0 dB duck = -17.0 dB (~14.1% of voice RMS, <= 18%)
        active_bed_ratio = 10.0 ** ((soundscapes.calculate_bgm_gain_db(45) - 6.0) / 20.0)
        self.assertLessEqual(active_bed_ratio, 0.18)

        hot = np.array([-1.5, -0.95, 0.5, 0.95, 1.8], dtype=np.float32)
        limited = soundscapes._soft_limit_float_array(hot)
        self.assertLessEqual(float(np.max(np.abs(limited))), 0.95)

        # Lead silence margin >= 65ms keeps initial consonant burst unclipped
        silence_200 = AudioSegment.silent(duration=200, frame_rate=48000)
        burst = Sine(440).to_audio_segment(duration=180).set_frame_rate(48000)
        silence_250 = AudioSegment.silent(duration=250, frame_rate=48000)
        padded = silence_200 + burst + silence_250
        trimmed = te.strip_dead_air_silence(padded)
        self.assertGreaterEqual(len(trimmed), len(burst) + 150)

    def test_08_word_fixer_keeps_saja_and_saza_separate_and_listen_voice(self):
        uploaded = {}

        def _up(data: bytes, *, key: str, **kwargs):
            uploaded[key] = bytes(data)
            return {"storage_provider": "cloudflare_r2", "key": key}

        def _dl(key: str, **kwargs) -> bytes:
            if key in uploaded:
                return uploaded[key]
            raise FileNotFoundError(key)

        with (
            tempfile.TemporaryDirectory() as td,
            patch.object(pstore, "_STORE_LOCAL_PATH", Path(td) / "store.json"),
            patch.object(sb_svc, "is_supabase_configured", return_value=False),
            patch.object(r2s, "is_r2_configured", return_value=True),
            patch.object(r2s, "upload_media_bytes", side_effect=_up),
            patch.object(r2s, "download_media_bytes_by_key", side_effect=_dl),
            patch.object(r2s, "head_media_etag_by_key", return_value="etag-1"),
        ):
            pstore.invalidate_store_memory_cache()
            pstore.save_store_entry(word="सजा", locale="hi-IN", respelling="सजा", ipa="sə.dʒɑː", lock_exact=True)
            pstore.save_store_entry(word="सज़ा", locale="hi-IN", respelling="स ज़ा", ipa="sə.zɑː")

            ov = json.loads(uploaded["dict/custom/owner_overlay.json"].decode("utf-8"))
            self.assertIn("hi:सजा", ov["entries"])
            self.assertIn("hi:सज\u093cा", ov["entries"])
            store_doc = pstore.load_store_entries(force_refresh=True)["hi-IN"]
            self.assertEqual(store_doc["सजा"]["ipa"], "sə.dʒɑː")
            self.assertEqual(store_doc["सज़ा"]["respelling"], "स ज़ा")

        # Listen route uses MadhurNeural (true /dʒ/) when voice_id omitted on protected plain homograph "सजा"
        seen_voices = []

        class _MockEdgeComm:
            def __init__(self, text, voice, rate="+0%", pitch="+0Hz"):
                seen_voices.append((text, voice))
                seg = Sine(330).to_audio_segment(duration=180).set_frame_rate(48000)
                buf = io.BytesIO()
                seg.export(buf, format="mp3", bitrate="192k")
                self._mp3_bytes = buf.getvalue()

            async def stream(self):
                yield {"type": "audio", "data": self._mp3_bytes}

            async def save(self, out_file: str):
                Path(out_file).write_bytes(self._mp3_bytes)

        with (
            tempfile.TemporaryDirectory() as td,
            patch.object(pstore, "_STORE_LOCAL_PATH", Path(td) / "store.json"),
            patch.object(app_main, "OUTPUT_STATIC_DIR", Path(td)),
            patch.object(sb_svc, "is_supabase_configured", return_value=False),
            patch.object(r2s, "is_r2_configured", return_value=False),
            patch("backend.tts_engine.edge_tts.Communicate", _MockEdgeComm),
            TestClient(app_main.app) as client,
        ):
            pstore.invalidate_store_memory_cache()
            resp = client.post("/api/dictionary/listen", json={"word": "सजा", "script": "hi"})
            self.assertEqual(resp.status_code, 200, resp.text)
            body = resp.json()
            self.assertEqual(body.get("voice_used"), "hi-IN-MadhurNeural")
            self.assertTrue(any("सजा" in txt and v == "hi-IN-MadhurNeural" for txt, v in seen_voices))

    def test_09_phase3_ipa_charset_and_saaj_baaj_homograph_shield(self):
        from backend.services.phonetic_guard import (
            AZURE_HI_IN_IPA_SYMBOLS,
            GOOGLE_HI_IN_IPA_SYMBOLS,
            HOMOGRAPH_MINIMAL_PAIR_IPA,
        )

        for charset in (GOOGLE_HI_IN_IPA_SYMBOLS, AZURE_HI_IN_IPA_SYMBOLS):
            self.assertIn("ɽ", charset)
            self.assertIn("ʂ", charset)
            self.assertNotIn("\u0303", charset)

        self.assertEqual(sanitize_engine_ipa("ləɽ.kɑː", engine="google-chirp3-hd"), "ləɽ.kɑː")
        self.assertEqual(sanitize_engine_ipa("bʰɑː.ʂɑː", engine="azure-f0"), "bʰɑː.ʂɑː")
        self.assertEqual(sanitize_engine_ipa("kəɦɑ̃ː", engine="azure-f0", allow_user_tilde=True), "kəɦɑ̃ː")
        self.assertEqual(sanitize_engine_ipa("kəɦɑ̃ː", engine="google-chirp3-hd", allow_user_tilde=False), "kəɦɑː")

        for plain_w, nuqta_w, plain_ipa, nuqta_ipa in (
            ("साज", "साज़", "sɑːdʒ", "sɑːz"),
            ("बाज", "बाज़", "bɑːdʒ", "bɑːz"),
        ):
            self.assertTrue(is_protected_plain_homograph(plain_w))
            self.assertTrue(is_cross_homograph_pair(plain_w, nuqta_w))
            self.assertEqual(HOMOGRAPH_MINIMAL_PAIR_IPA.get(plain_w), plain_ipa)
            self.assertEqual(HOMOGRAPH_MINIMAL_PAIR_IPA.get(nuqta_w), nuqta_ipa)

        pack_rows = json.loads((ROOT_DIR / "data" / "mehfil_edge_lexicon.json").read_text(encoding="utf-8"))["entries"]
        hi_words = {row.get("word"): row for row in pack_rows if row.get("lang") == "hi"}
        self.assertNotIn("साज", hi_words)
        self.assertNotIn("बाज", hi_words)
        self.assertIn("साज़", hi_words)
        self.assertIn("साज़-ए-दिल", hi_words)

        txt, ipa_map, _ = build_chirp_poetic_text("साज और साज़ तथा बाज और बाज़", locale="hi-IN", voice_id="hi-IN-Chirp3-HD-Charon")
        self.assertIn("साज", txt)
        self.assertIn("साज़", txt)
        self.assertIn("बाज", txt)
        self.assertIn("बाज़", txt)
        self.assertEqual(ipa_map.get("साज"), "sɑːdʒ")
        self.assertEqual(ipa_map.get("साज़"), "sɑːz")
        self.assertEqual(ipa_map.get("बाज"), "bɑːdʒ")
        self.assertEqual(ipa_map.get("बाज़"), "bɑːz")


if __name__ == "__main__":
    unittest.main()
