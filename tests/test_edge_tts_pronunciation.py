"""
Verification Suite for `edge-tts`-Only Hindi Ghazal Diction, 4-Language Locale Safety,
Per-Misra Pacing (Thehraav), 48 kHz Mastering & Isolated R2 Cache Versioning.
"""
from __future__ import annotations

import asyncio
import io
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydub.generators import Sine

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import main as app_main  # noqa: E402
from backend import tts_engine as te  # noqa: E402
from backend.edge_tts_diction import (  # noqa: E402
    EDGE_TTS_DICTION_VERSION,
    prepare_edge_tts_spoken_text,
    sanitize_edge_tts_text,
)
from backend.processor import parse_into_recitation_units  # noqa: E402
from backend.services import r2_audio_cache as rac  # noqa: E402
from backend.services import r2_storage as r2s  # noqa: E402
from backend.services import supabase_service as sb_svc  # noqa: E402

_DEV_RE = re.compile(r"[\u0900-\u097F]")
_URDU_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]")
_IPA_RE = re.compile(r"[\u0250-\u02AF\u02B0-\u02FFːˈˌ̪̯̩̃͡ʔʕʃʒɣŋʈɖɾɲɛɔæɪʊəɑɡ]")
_PRECOMPOSED_NUQTA_RE = re.compile(r"[\u0958-\u095F]")


def _make_valid_mp3_bytes(duration_ms: int = 240) -> bytes:
    seg = Sine(320).to_audio_segment(duration=duration_ms).set_frame_rate(24000).set_channels(1).set_sample_width(2)
    buf = io.BytesIO()
    seg.export(buf, format="mp3", bitrate="96k")
    return buf.getvalue()


SAMPLE_EDGE_MP3 = _make_valid_mp3_bytes(240)


class _RecordingEdgeCommunicate:
    recorded_calls: List[Dict[str, Any]] = []

    def __init__(self, **kwargs):
        self.kwargs = dict(kwargs)
        self.__class__.recorded_calls.append(dict(kwargs))

    async def stream(self):
        yield {"type": "audio", "data": SAMPLE_EDGE_MP3}


def _assert_edge_contract(testcase: unittest.TestCase, txt: str, voice: str) -> None:
    testcase.assertNotIn("<", txt)
    testcase.assertNotIn(">", txt)
    testcase.assertIsNone(_IPA_RE.search(txt), f"IPA symbol leaked in {txt!r}")
    for tok in txt.split():
        testcase.assertLessEqual(tok.count("-"), 1, f"Multi-hyphen token {tok!r} in {txt!r}")
    if voice.startswith("hi-"):
        testcase.assertIsNone(_URDU_RE.search(txt), f"Urdu leaked into hi-IN string: {txt!r}")
        testcase.assertIsNone(_PRECOMPOSED_NUQTA_RE.search(txt), f"Legacy precomposed nuqta leaked: {txt!r}")
    elif voice.startswith("ur-"):
        testcase.assertIsNone(_DEV_RE.search(txt), f"Devanagari leaked into ur-* string: {txt!r}")
    elif voice.startswith("en-"):
        testcase.assertIsNone(_DEV_RE.search(txt), f"Devanagari leaked into en-* string: {txt!r}")
        testcase.assertIsNone(_URDU_RE.search(txt), f"Urdu leaked into en-* string: {txt!r}")


class TestEdgeTTSPronunciationAndDiction(unittest.TestCase):
    def setUp(self):
        _RecordingEdgeCommunicate.recorded_calls = []

    def test_hindi_ghazal_diction_rules_and_user_override_priority(self):
        cases = [
            ("महफिल में शहर का ज़माना और कयामत याद है", ["मेहफ़िल", "शेहर", "ज़माना", "क़यामत"]),
            ("महफिल में बर्फ जमाना याद है", ["मेहफ़िल", "जमाना"]),
            ("दर्द-ए-दिल और सदा-ए-दिल ने शब-ओ-रोज़ का बयां किया", ["दर्दे दिल", "सदाये दिल", "शबो रोज़", "बयाँ"]),
            ("शाम-ए-ग़म में राज़-ए-उल्फ़त और वफ़ा-ए-यार, ख़ुदा-ए-सुख़न", ["शामे ग़म", "राज़े उल्फ़त", "वफ़ाये यार", "ख़ुदाये सुख़न"]),
            ("दिल-ओ-जाँ से हुस्न-ओ-इश्क़ और ग़म-ओ-ख़ुशी", ["दिलो जाँ", "हुस्नो इश्क़", "ग़मो ख़ुशी"]),
            ("महसूस महबूब महताब महक रहमत रहबर बहतर जहर कहर सहर तहरीर", [
                "मेहसूस", "मेहबूब", "मेहताब", "मेहक", "रेहमत", "रेहबर", "बेहतर", "ज़ेहर", "क़ेहर", "सेहर", "तेहरीर"
            ]),
            ("जिंदगी की खामोशी में वक्त का गुरूर और गम, नजर, इश्क, फर्क, खुदा", [
                "ज़िंदगी", "ख़ामोशी", "वक़्त", "ग़ुरूर", "ग़म", "नज़र", "इश्क़", "फ़र्क़", "ख़ुदा"
            ]),
            ("कर्ज मर्ज अर्ज शख्स फुर्कत जखम लफज नजम बजम", [
                "क़र्ज़", "मर्ज़", "अर्ज़", "शख़्स", "फ़ुर्क़त", "ज़ख़्म", "लफ़्ज़", "नज़्म", "बज़्म"
            ]),
            ("जहां कहां यहां आसमां कारवां दास्तां जुबां खामोशियां तन्हाइयां", [
                "जहाँ", "कहाँ", "यहाँ", "आसमाँ", "कारवाँ", "दास्ताँ", "ज़ुबाँ", "ख़ामोशियाँ", "तन्हाइयाँ"
            ]),
        ]
        import backend.pronunciation_store as pstore
        pstore.invalidate_store_memory_cache()
        with (
            tempfile.TemporaryDirectory() as td,
            patch.object(pstore, "_STORE_LOCAL_PATH", Path(td) / "empty_store.json"),
            patch.object(sb_svc, "is_supabase_configured", return_value=False),
            patch.object(r2s, "is_r2_configured", return_value=False),
        ):
            for inp, expected_tokens in cases:
                out, _ = prepare_edge_tts_spoken_text(inp, voice="hi-IN-MadhurNeural", content_mode="poem")
                for tok in expected_tokens:
                    self.assertIn(tok, out, f"Expected {tok!r} in {out!r}")
                _assert_edge_contract(self, out, "hi-IN-MadhurNeural")

            # Native Hindi words MUST NOT get artificial halant hacks when not user-overridden
            native_out, _ = prepare_edge_tts_spoken_text("उसकी रचना और दिल की धड़कन", voice="hi-IN-SwaraNeural", content_mode="poem")
            self.assertIn("रचना", native_out)
            self.assertIn("धड़कन", native_out)
            self.assertNotIn("रच्ना", native_out)

            # Priority 1: Explicit user override wins cleanly over default native preservation
            ov_out, _ = prepare_edge_tts_spoken_text(
                "उसकी रचना सुंदर है",
                voice="hi-IN-SwaraNeural",
                lexicon_entries=[{"display_word": "रचना", "spoken_hi": "रच्ना", "locale": "hi-IN", "mode": "explicit"}],
                content_mode="poem",
            )
            self.assertIn("रच्ना", ov_out)

    def test_mocked_edge_communicate_receives_ghazal_misra_pacing_and_48k_pcm(self):
        ghazal = (
            "महफिल में आज फिर ज़माना याद आया\n"
            "दर्द-ए-दिल और सदा-ए-दिल का असर आया\n\n"
            "शब-ओ-रोज़ तेरा बयां और ये जखम मेरा\n"
            "शेहर में रचना तेरी का हर सफ़र आया"
        )
        units = parse_into_recitation_units(ghazal, is_auto_format=False, content_mode="poem")

        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "out"
            exp_dir = Path(td) / "exp"
            out_dir.mkdir()
            exp_dir.mkdir()
            with (
                patch.object(te, "OUTPUT_STATIC_DIR", out_dir),
                patch.object(te, "EXPORTS_DIR", exp_dir),
                patch.object(sb_svc, "is_supabase_configured", return_value=False),
                patch.object(r2s, "is_r2_configured", return_value=False),
                patch("backend.tts_engine.edge_tts.Communicate", _RecordingEdgeCommunicate),
            ):
                out_path, dur_sec, file_size, meta = asyncio.run(
                    te.synthesize_shayari_pipeline(
                        units=units,
                        engine="edge-tts",
                        voice_key="hi-IN-MadhurNeural",
                        soundscape_id="none",
                        soundscape_volume=0.0,
                        add_ambient=False,
                        full_script=ghazal,
                        source_script=ghazal,
                        return_dry_master=True,
                        content_mode="poem",
                    )
                )

        self.assertGreater(dur_sec, 0.5)
        self.assertEqual(meta["tts_engine"], "edge-tts")
        self.assertEqual(meta["vocal_mastering"]["sample_rate"], 48000)
        dry_seg = meta.pop("_dry_audio_segment", None)
        self.assertIsNotNone(dry_seg)
        self.assertEqual(dry_seg.frame_rate, 48000)

        # Must synthesize per misra (4 separate calls for 4-line 2-couplet ghazal)
        self.assertEqual(len(_RecordingEdgeCommunicate.recorded_calls), 4)
        sent_texts = [c["text"] for c in _RecordingEdgeCommunicate.recorded_calls]
        sent_rates = [c.get("rate", "") for c in _RecordingEdgeCommunicate.recorded_calls]

        self.assertIn("मेहफ़िल", sent_texts[0])
        self.assertIn("ज़माना", sent_texts[0])
        self.assertIn("दर्दे दिल", sent_texts[1])
        self.assertIn("सदाये दिल", sent_texts[1])
        self.assertIn("शबो रोज़", sent_texts[2])
        self.assertIn("बयाँ", sent_texts[2])
        self.assertIn("ज़ख़्म", sent_texts[2])
        self.assertIn("रचना", sent_texts[3])
        self.assertNotIn("रच्ना", sent_texts[3])

        for st in sent_texts:
            self.assertTrue(st.endswith(("।", "?", "!", "…")), f"Expected cadence stop on misra: {st!r}")
            _assert_edge_contract(self, st, "hi-IN-MadhurNeural")

        # Misra-e-sani (idx 1 & 3) receive gentle native edge-tts rate deceleration vs misra-e-oola (idx 0 & 2)
        r0 = int(sent_rates[0].rstrip("%"))
        r1 = int(sent_rates[1].rstrip("%"))
        self.assertLess(r0, 0)
        self.assertLess(r1, r0)

        # Calibrated room-tone pauses (~400ms intra-sher, ~950ms inter-sher)
        pauses = meta["flow_pauses_telemetry"]["spliced_pauses"]
        misra_gaps = [p["ms"] for p in pauses if p["type"] == "misra"]
        sher_gaps = [p["ms"] for p in pauses if p["type"] == "sher"]
        self.assertEqual(len(misra_gaps), 2)
        self.assertEqual(len(sher_gaps), 1)
        for mg in misra_gaps:
            self.assertTrue(350 <= mg <= 450, f"Expected ~400ms misra pause, got {mg}")
        for sg in sher_gaps:
            self.assertTrue(850 <= sg <= 1050, f"Expected ~950ms sher pause, got {sg}")
        _ = (out_path, file_size)

    def test_urdu_hinglish_and_english_protection_via_mocked_edge_communicate(self):
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "out"
            exp_dir = Path(td) / "exp"
            out_dir.mkdir()
            exp_dir.mkdir()
            with (
                patch.object(te, "OUTPUT_STATIC_DIR", out_dir),
                patch.object(te, "EXPORTS_DIR", exp_dir),
                patch.object(sb_svc, "is_supabase_configured", return_value=False),
                patch.object(r2s, "is_r2_configured", return_value=False),
                patch("backend.tts_engine.edge_tts.Communicate", _RecordingEdgeCommunicate),
            ):
                # 1. Urdu (ur-PK-AsadNeural) preserves aerab & zer-e-izafat with 0 Devanagari
                ur_text = "فُرْقَت، عِشْق، مُحَبَّت اور دَرْدِ دِل کی خاموشی"
                asyncio.run(
                    te.synthesize_shayari_pipeline(
                        units=parse_into_recitation_units(ur_text, is_auto_format=False, content_mode="poem"),
                        engine="edge-tts",
                        voice_key="ur-PK-AsadNeural",
                        soundscape_id="none",
                        add_ambient=False,
                        full_script=ur_text,
                        source_script=ur_text,
                        content_mode="poem",
                    )
                )
                ur_sent = _RecordingEdgeCommunicate.recorded_calls[-1]["text"]
                for token in ("فُرْقَت", "عِشْق", "مُحَبَّت", "دَرْدِ دِل", "خاموشی"):
                    self.assertIn(token, ur_sent, f"Urdu aerab/izafat lost in {ur_sent!r}")
                self.assertIn("،", ur_sent)
                _assert_edge_contract(self, ur_sent, "ur-PK-AsadNeural")

                # 2. Hinglish resolves to locale-appropriate script on hi-IN, ur-PK, en-IN
                hing = "khamoshi waqt ishq mehfil ghuroor"
                for v_key, expected_words in [
                    ("hi-IN-MadhurNeural", ["ख़ामोशी", "वक़्त", "इश्क़", "मेहफ़िल", "ग़ुरूर"]),
                    ("ur-PK-UzmaNeural", ["خاموشی", "وقت", "عشق", "محفل", "غرور"]),
                    ("en-IN-AaravNeural", ["khaamoshi", "waqt", "ishq", "mehfil", "ghuroor"]),
                ]:
                    asyncio.run(
                        te.synthesize_shayari_pipeline(
                            units=parse_into_recitation_units(hing, is_auto_format=False, content_mode="poem"),
                            engine="edge-tts",
                            voice_key=v_key,
                            soundscape_id="none",
                            add_ambient=False,
                            full_script=hing,
                            source_script=hing,
                            content_mode="poem",
                        )
                    )
                    sent = _RecordingEdgeCommunicate.recorded_calls[-1]["text"]
                    for ew in expected_words:
                        self.assertIn(ew, sent, f"[{v_key}] missing {ew!r} in {sent!r}")
                    _assert_edge_contract(self, sent, v_key)

                # 3. English protection: exact English words stay untouched even beside Hinglish
                en_mix = "pronunciation rhythm chaos solitude in mehfil"
                asyncio.run(
                    te.synthesize_shayari_pipeline(
                        units=parse_into_recitation_units(en_mix, is_auto_format=False, content_mode="poem"),
                        engine="edge-tts",
                        voice_key="en-IN-AaravNeural",
                        soundscape_id="none",
                        add_ambient=False,
                        full_script=en_mix,
                        source_script=en_mix,
                        content_mode="poem",
                    )
                )
                en_sent = _RecordingEdgeCommunicate.recorded_calls[-1]["text"]
                for en_w in ("pronunciation", "rhythm", "chaos", "solitude"):
                    self.assertIn(en_w, en_sent)
                _assert_edge_contract(self, en_sent, "en-IN-AaravNeural")

    def test_listen_latency_comfort_noise_terminal_stops_and_mode_reporting(self):
        import base64
        from backend.edge_tts_diction import append_native_terminal_stop

        # 1. Native terminal stop appending & zero double punctuation
        self.assertEqual(append_native_terminal_stop("ग़ज़ल", voice="hi-IN-MadhurNeural"), "ग़ज़ल।")
        self.assertEqual(append_native_terminal_stop("ग़ज़ल।", voice="hi-IN-MadhurNeural"), "ग़ज़ल।")
        self.assertEqual(append_native_terminal_stop("خاموشی", voice="ur-PK-UzmaNeural"), "خاموشی۔")
        self.assertEqual(append_native_terminal_stop("خاموشی۔", voice="ur-PK-UzmaNeural"), "خاموشی۔")
        self.assertEqual(append_native_terminal_stop("rhythm", voice="en-IN-NeerjaNeural"), "rhythm.")
        self.assertEqual(append_native_terminal_stop("rhythm.", voice="en-IN-NeerjaNeural"), "rhythm.")
        self.assertEqual(append_native_terminal_stop("क्या?", voice="hi-IN-SwaraNeural"), "क्या?")

        # 2. Neutral pitch == 0 skips "full", tries "rate_only" (2.2s) -> "bare" (2.0s), reports true "0%" on bare
        mode_attempts: List[Dict[str, Any]] = []

        class _RateFailBareSucceedCommunicate:
            def __init__(self, **kwargs):
                self.kwargs = dict(kwargs)
                mode_attempts.append(dict(kwargs))

            async def stream(self):
                if "rate" in self.kwargs:
                    raise RuntimeError("transient rate rejection")
                yield {"type": "audio", "data": SAMPLE_EDGE_MP3}

        with (
            tempfile.TemporaryDirectory() as td_store,
            patch.object(sb_svc, "_LOCAL_STORE_PATH", Path(td_store) / "store.json"),
            patch.object(sb_svc, "is_supabase_configured", return_value=False),
            patch.object(r2s, "is_r2_configured", return_value=False),
            patch("backend.tts_engine.edge_tts.Communicate", _RateFailBareSucceedCommunicate),
            TestClient(app_main.app) as client,
        ):
            r_bare = client.post("/api/dictionary/listen", json={"word": "ग़ज़ल", "voice_id": "hi-IN-MadhurNeural", "spoken_override": "ग़ज़ल"})
            self.assertEqual(r_bare.status_code, 200, r_bare.text)
            j_bare = r_bare.json()
            self.assertEqual(j_bare["rate_applied"], "0%")
            self.assertEqual(j_bare["edge_mode"], "bare")
            self.assertTrue(all("pitch" not in c and "volume" not in c for c in mode_attempts), mode_attempts)
            self.assertEqual(mode_attempts[0]["text"], "ग़ज़ल।")
            self.assertIn("rate", mode_attempts[0])
            self.assertNotIn("rate", mode_attempts[1])

            # 3. Verify opening 220ms lead-in contains non-zero -60 dBFS comfort noise (0 < rms & dBFS <= -50)
            b64_data = j_bare["audio_data_url"].split(",", 1)[1]
            decoded_seg = te.AudioSegment.from_file(io.BytesIO(base64.b64decode(b64_data)), format="mp3")
            lead_win = decoded_seg[20:200]
            self.assertGreater(lead_win.rms, 0, f"Expected non-zero comfort noise in 220ms lead-in, got rms={lead_win.rms}")
            self.assertLessEqual(lead_win.dBFS, -50.0, f"Comfort noise too loud: {lead_win.dBFS:.2f} dBFS")

        # 4. Short-word DSP filtergraph bypasses loudnorm & uses alimiter=0.794 + anoisesrc
        mp3_bytes, _, fc = te.master_short_word_clip_mp3(
            Sine(330).to_audio_segment(duration=280).set_frame_rate(48000).set_channels(1).set_sample_width(2),
            voice_meta={"id": "hi-IN-SwaraNeural", "gender": "Female"},
            tts_engine="edge-tts",
        )
        self.assertGreater(len(mp3_bytes), 500)
        self.assertNotIn("loudnorm", fc)
        self.assertIn("alimiter=limit=0.794", fc)
        self.assertIn("anoisesrc=color=pink", fc)

        # 5. Slow mode (-22%) vs default (-10%) uses separate R2 cache keys & sends -22% to edge-tts
        _RecordingEdgeCommunicate.recorded_calls = []
        with (
            patch.object(sb_svc, "is_supabase_configured", return_value=False),
            patch.object(r2s, "is_r2_configured", return_value=False),
            patch("backend.tts_engine.edge_tts.Communicate", _RecordingEdgeCommunicate),
            TestClient(app_main.app) as client,
        ):
            r_norm = client.post("/api/dictionary/listen", json={"word": "खामوشی", "voice_id": "ur-PK-UzmaNeural", "slow": False})
            self.assertEqual(r_norm.status_code, 200, r_norm.text)
            j_norm = r_norm.json()
            self.assertEqual(j_norm["rate_applied"], "-10%")
            self.assertFalse(j_norm["slow"])
            self.assertTrue(_RecordingEdgeCommunicate.recorded_calls[-1]["text"].endswith("۔"))
            self.assertEqual(_RecordingEdgeCommunicate.recorded_calls[-1]["rate"], "-10%")

            r_slow = client.post("/api/dictionary/listen", json={"word": "खामوشی", "voice_id": "ur-PK-UzmaNeural", "slow": True})
            self.assertEqual(r_slow.status_code, 200, r_slow.text)
            j_slow = r_slow.json()
            self.assertEqual(j_slow["rate_applied"], "-22%")
            self.assertTrue(j_slow["slow"])
            self.assertEqual(_RecordingEdgeCommunicate.recorded_calls[-1]["rate"], "-22%")
            self.assertNotEqual(j_norm["cache_key_sha"], j_slow["cache_key_sha"])

            # Verify timeout math inside synthesize_short_preview_with_fallback passes 2.2s/2.0s inside 6.5s budget
            captured_edge_kw: Dict[str, Any] = {}

            async def _capture_edge(**kwargs):
                captured_edge_kw.update(kwargs)
                return te.AudioSegment.silent(duration=220, frame_rate=48000).set_channels(1).set_sample_width(2)

            with patch.object(te, "synthesize_phrase_edge_tts", side_effect=_capture_edge):
                asyncio.run(
                    te.synthesize_short_preview_with_fallback(
                        text="दिल",
                        voice_id="hi-IN-SwaraNeural",
                        edge_voice="hi-IN-SwaraNeural",
                        rate_str="-10%",
                        pitch_str="+0Hz",
                        edge_timeout_s=6.5,
                        append_terminal_stop=True,
                    )
                )
            self.assertEqual(captured_edge_kw["mode_timeouts"], {"rate_only": 2.2, "bare": 2.0})
            self.assertLessEqual(sum(captured_edge_kw["mode_timeouts"].values()), 4.5)
            self.assertTrue(captured_edge_kw["neutral_pitch"])
            self.assertTrue(captured_edge_kw["append_terminal_stop"])

    def test_final_sanitizer_gate_and_chirp_azure_cache_isolation(self):
        # 1. _collect_edge_tts_stream sanitizes XML/SSML, IPA, multi-hyphens & cross-script
        dirty = '<speak><phoneme alphabet="ipa" ph="zəˈmɑːnɑː">ज़-मा-ना</phoneme> /kʰɑːmoːʃiː/ خاموشی</speak>'
        san = sanitize_edge_tts_text(dirty, "hi-IN-MadhurNeural")
        self.assertEqual(san, "ज़-माना")
        _assert_edge_contract(self, san, "hi-IN-MadhurNeural")

        with patch("backend.tts_engine.edge_tts.Communicate", _RecordingEdgeCommunicate):
            asyncio.run(
                te._collect_edge_tts_stream(
                    dirty,
                    "hi-IN-MadhurNeural",
                    "+0%",
                    "+0Hz",
                    "+0%",
                    max_retries=1,
                )
            )
        self.assertEqual(_RecordingEdgeCommunicate.recorded_calls[-1]["text"], "ज़-माना")

        # 2. Precomposed Hindi nuqta blocks U+0958..U+095F normalize strictly to base + U+093C
        nfc_san = sanitize_edge_tts_text("\u0958\u0959\u095a\u095b\u095e", "hi-IN-SwaraNeural")
        self.assertIsNone(_PRECOMPOSED_NUQTA_RE.search(nfc_san))
        self.assertEqual(nfc_san, "क़ख़ग़ज़फ़")

        # 3. Google Chirp 3: HD & Azure F0 R2 cache keys MUST NOT be altered by edge_diction_version
        for kind in ("preview", "word", "master", "dry_stem"):
            common_kw = dict(voice_id="hi-IN-MadhurNeural", user_id="u_iso", text="ख़ामोशी", word="ख़ामोशी", preview_text="ख़ामोशी")
            g1 = rac.build_audio_cache_key(kind, tts_engine="google-chirp3-hd", runtime_mode="google-chirp3-hd", **common_kw)
            a1 = rac.build_audio_cache_key(kind, tts_engine="azure-f0", runtime_mode="azure-f0", **common_kw)
            with patch.object(rac, "EDGE_TTS_DICTION_VERSION", "edge_ghazal_mutated_test"):
                g2 = rac.build_audio_cache_key(kind, tts_engine="google-chirp3-hd", runtime_mode="google-chirp3-hd", **common_kw)
                a2 = rac.build_audio_cache_key(kind, tts_engine="azure-f0", runtime_mode="azure-f0", **common_kw)
                e2 = rac.build_audio_cache_key(kind, tts_engine="edge-tts", runtime_mode="edge-tts", **common_kw)
            e1 = rac.build_audio_cache_key(kind, tts_engine="edge-tts", runtime_mode="edge-tts", **common_kw)
            self.assertEqual(g1, g2, f"Google Chirp cache key shifted on edge-tts bust ({kind})")
            self.assertEqual(a1, a2, f"Azure F0 cache key shifted on edge-tts bust ({kind})")
            self.assertNotEqual(e1[2], e2[2], f"edge-tts cache key failed to bust ({kind})")
        self.assertEqual(EDGE_TTS_DICTION_VERSION, "edge_ghazal_v5")
        self.assertEqual(rac.AUDIO_CACHE_VERSION, "v3")

        # 3b. /api/dictionary/listen frames single words with comfort noise + -10% default rate (no loudnorm)
        listen_rate_captured: List[Dict[str, Any]] = []

        async def _fake_short_edge(**kwargs):
            listen_rate_captured.append(dict(kwargs))
            mode_out = kwargs.get("mode_out")
            if isinstance(mode_out, dict):
                mode_out["mode"] = "rate_only"
                mode_out["rate_applied"] = kwargs.get("rate_str", "-10%")
            return te.AudioSegment.silent(duration=240, frame_rate=48000).set_channels(1).set_sample_width(2)

        with (
            patch.object(te, "synthesize_phrase_edge_tts", side_effect=_fake_short_edge),
            patch.object(sb_svc, "is_supabase_configured", return_value=False),
            patch.object(r2s, "is_r2_configured", return_value=False),
            TestClient(app_main.app) as client,
        ):
            r_list = client.post("/api/dictionary/listen", json={"word": "दिल", "voice_id": "hi-IN-SwaraNeural"})
            self.assertEqual(r_list.status_code, 200, r_list.text)
            j_list = r_list.json()
            self.assertEqual(j_list["rate_applied"], "-10%")
            self.assertGreaterEqual(int(j_list["duration_ms"]), 660)
            self.assertEqual(listen_rate_captured[-1]["rate_str"], "-10%")
            self.assertEqual(listen_rate_captured[-1]["keep_tail_ms"], 180)
            self.assertTrue(j_list["tts_spoken"].endswith("।"))

        # 4. End-to-end /api/synthesize smoke test with edge-tts active (no Google/Azure keys)
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "out"
            exp_dir = Path(td) / "exp"
            out_dir.mkdir()
            exp_dir.mkdir()
            with (
                patch.dict(os.environ, {"GOOGLE_CLOUD_TTS_API_KEY": "", "AZURE_SPEECH_KEY": ""}, clear=False),
                patch.object(app_main, "OUTPUT_STATIC_DIR", out_dir),
                patch.object(app_main, "EXPORTS_DIR", exp_dir),
                patch.object(te, "OUTPUT_STATIC_DIR", out_dir),
                patch.object(te, "EXPORTS_DIR", exp_dir),
                patch.object(sb_svc, "is_supabase_configured", return_value=False),
                patch.object(r2s, "is_r2_configured", return_value=False),
                patch("backend.tts_engine.edge_tts.Communicate", _RecordingEdgeCommunicate),
                TestClient(app_main.app) as client,
            ):
                _RecordingEdgeCommunicate.recorded_calls = []
                resp = client.post(
                    "/api/synthesize",
                    json={"script": "महफिल में ज़माना याद है\nदर्द-ए-दिल का बयां बाकी है", "voice": "hi-IN-MadhurNeural"},
                )
                self.assertEqual(resp.status_code, 200, resp.text)
                self.assertEqual(resp.headers.get("X-TTS-Engine"), "edge-tts")
                texts = [c["text"] for c in _RecordingEdgeCommunicate.recorded_calls]
                self.assertTrue(any("मेहफ़िल" in t and "ज़माना" in t for t in texts), texts)
                self.assertTrue(any("दर्दे दिल" in t and "बयाँ" in t for t in texts), texts)


if __name__ == "__main__":
    unittest.main()
