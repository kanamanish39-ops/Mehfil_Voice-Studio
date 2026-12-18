"""Permanent v5.0 regression lock verifying all studio voices, Kavya baseline & owner lock, Hindi/Urdu lehja, and self-learning craft bounds."""

import json
import os
import sys
import tempfile
import unittest
import unicodedata
from pathlib import Path
from unittest import mock

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend import agent_style_learner, kavya_profile, kavya_talaffuz, local_indic_tts, rvc_converter
from backend.emotion_engine import compute_emotion_prosody
from backend.poetic_flow_director import plan_poetic_flow
from backend.poetry_voice_trainer import prepare_text_for_voice
from backend.voice_registry import CURATED_POETIC_METADATA


class TestLockedVoicesV5(unittest.TestCase):
    def test_01_curated_voice_roster_locked_and_zero_en_in(self) -> None:
        expected = {
            "veena-kavya": ("kavya", "hi-IN", "local_veena"),
            "ustad_salman": ("ur-IN-SalmanNeural", "ur-IN", "edge_tts"),
            "mirza_asad": ("ur-PK-AsadNeural", "ur-PK", "edge_tts"),
            "pandit_madhur": ("hi-IN-MadhurNeural", "hi-IN", "edge_tts"),
            "begum_gul": ("ur-IN-GulNeural", "ur-IN", "edge_tts"),
            "uzma_dehlavi": ("ur-PK-UzmaNeural", "ur-PK", "edge_tts"),
            "devi_swara": ("hi-IN-SwaraNeural", "hi-IN", "edge_tts"),
            "kavya-mehfil-poetess": ("hi-IN-SwaraNeural", "hi-IN", "edge_tts"),
            "veena-agastya": ("agastya", "hi-IN", "local_veena"),
        }
        for vid, (synth, locale, engine) in expected.items():
            self.assertIn(vid, CURATED_POETIC_METADATA, f"Missing locked voice '{vid}'")
            meta = CURATED_POETIC_METADATA[vid]
            self.assertEqual(meta.get("synthesis_voice_id"), synth)
            self.assertEqual(meta.get("locale"), locale)
            self.assertEqual(meta.get("engine"), engine)

        for vid, meta in CURATED_POETIC_METADATA.items():
            self.assertFalse(
                str(meta.get("locale", "")).lower().startswith("en-"),
                f"Forbidden English locale in curated voice {vid}: {meta}",
            )
            self.assertFalse(
                str(meta.get("synthesis_voice_id", "")).lower().startswith("en-"),
                f"Forbidden English actor in curated voice {vid}: {meta}",
            )

    def test_02_kavya_golden_anchor_baseline_and_owner_lock(self) -> None:
        # 1. Golden Veena timbre anchors intact
        self.assertEqual(local_indic_tts.get_locked_veena_speakers(), ("agastya", "kavya"))
        anchors_path = ROOT_DIR / "backend" / "veena_anchors.json"
        anchors = json.loads(anchors_path.read_text(encoding="utf-8"))
        self.assertEqual(len(anchors["kavya"]["snac"]), 378)
        self.assertAlmostEqual(float(anchors["kavya"]["f0"]), 208.7, places=1)
        self.assertEqual(len(anchors["agastya"]["snac"]), 217)
        self.assertAlmostEqual(float(anchors["agastya"]["f0"]), 111.6, places=1)

        # 2. Kavya Lyric Soprano neutral baseline locked (-9%, +4Hz)
        prosody = compute_emotion_prosody(
            emotion_key="neutral",
            intensity_key="balanced",
            is_misra_e_sani=False,
            base_rate=0,
            base_pitch=0,
            manual_speed=0.91,
            manual_pitch=4,
        )
        self.assertEqual(prosody.rate_str, "-9%")
        self.assertEqual(prosody.pitch_str, "+4Hz")

        # 3. Kavya owner-only Instagram lock intact in backend + frontend (including kavya_clone_clean)
        self.assertTrue(kavya_profile.is_owner_locked_kavya_voice("veena-kavya"))
        self.assertTrue(kavya_profile.is_owner_locked_kavya_voice("kavya_clone_clean"))
        self.assertTrue(kavya_profile.is_owner_locked_kavya_voice("kavya-mehfil-poetess"))
        self.assertFalse(kavya_profile.is_owner_locked_kavya_voice("pandit_madhur"))
        self.assertFalse(kavya_profile.is_owner_locked_kavya_voice("ustad_salman"))
        app_js = (ROOT_DIR / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("KAVYA_OWNER_LOCKED_IDS", app_js)
        self.assertIn("kavya_clone_clean", app_js)
        self.assertIn("isVoiceLockedForCurrentUser", app_js)

        # 4. If local RVC weights exist on this workstation, verify kavya_v2 config intact
        rvc_cfg = ROOT_DIR / "data" / "rvc_models" / "kavya" / "config.json"
        if rvc_cfg.is_file():
            cfg = json.loads(rvc_cfg.read_text(encoding="utf-8"))
            self.assertEqual(cfg.get("f0_method"), "rmvpe")
            self.assertEqual(cfg.get("preferred_source"), "local_veena")
            self.assertTrue(rvc_converter.is_kavya_rvc_available())

    def test_03_shared_urdu_and_hindi_lehja_locked_all_voices(self) -> None:
        # Kavya / Hindi lehja: nuqta restoration + izafat/atf + Shuddh Hindi chandrabindu
        urdu_line = "महफिल-ए-शब में वक्त और खामोशी का एहसास बाकी है"
        norm_hi, _ = kavya_talaffuz.apply_shared_hindustani_lehja(urdu_line)
        norm_hi_nfc = unicodedata.normalize("NFC", norm_hi)
        self.assertIn("वक़्त", norm_hi_nfc)
        self.assertIn("ख़ामोशी", norm_hi_nfc)

        hindi_line = "आंखें में चांदनी और श्रृंगार की प्रतीक्षा है"
        norm_shuddh, _ = kavya_talaffuz.apply_shared_hindustani_lehja(hindi_line)
        norm_shuddh_nfc = unicodedata.normalize("NFC", norm_shuddh)
        self.assertIn("आँखें", norm_shuddh_nfc)
        self.assertIn("चाँदनी", norm_shuddh_nfc)
        self.assertIn("शृंगार", norm_shuddh_nfc)

        # Urdu Nastaliq voices must receive authentic ق/خ/غ/ز/ف glyphs via Devanagari nuqta bridge
        salman_meta = dict(CURATED_POETIC_METADATA["ustad_salman"], id="ustad_salman")
        ur_out, _ = prepare_text_for_voice("वक्त, खामोशी और गजल की फिक्र", salman_meta)
        self.assertIn("ق", ur_out)
        self.assertIn("خ", ur_out)
        self.assertIn("غ", ur_out)
        self.assertIn("ز", ur_out)
        self.assertIn("ف", ur_out)

    def test_04_self_learning_priors_kavya_lock_and_storytelling_arc(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_store = Path(tmp) / "agent_style_memory.json"
            with mock.patch.object(agent_style_learner, "_LOCAL_STORE_PATH", tmp_store):
                agent_style_learner.reset_agent_style_memory_cache()

                # All 7 primary studio voices pre-seeded with poetry + storytelling priors
                all_agents = {a["agent_id"]: a for a in agent_style_learner.get_all_agents_mastery()}
                for vid in (
                    "veena-kavya",
                    "ustad_salman",
                    "mirza_asad",
                    "pandit_madhur",
                    "begum_gul",
                    "uzma_dehlavi",
                    "devi_swara",
                ):
                    self.assertIn(vid, all_agents)

                # Kavya locked neutral poetry baseline stays at 0.0 / 0.0 bias
                k_prof = agent_style_learner.get_agent_style_profile("veena-kavya", "poetry")
                self.assertEqual(k_prof["params"]["rate_bias_pct"], 0.0)
                self.assertEqual(k_prof["params"]["pitch_bias_hz"], 0.0)

                # Storytelling dramatic arc produces distinct roles cleanly
                story = (
                    "एक रात शहर में गहरा सन्नाटा था। "
                    "अचानक दरवाज़े पर आहट हुई। "
                    'उसने धीरे से पूछा, "कौन है बाहर?" '
                    "फिर कहानी यहीं थम गई।"
                )
                plan = plan_poetic_flow(
                    story,
                    emotion_key="neutral",
                    emotion_intensity="balanced",
                    is_kavya=False,
                    performance_mode="auto",
                    agent_style_profile=agent_style_learner.get_agent_style_profile("pandit_madhur", "storytelling"),
                )
                roles = [ln["role"] for ln in plan["lines"]]
                self.assertEqual(roles, ["story_opening", "story_suspense", "story_dialogue", "story_closing"])

    def test_05_kavya_clone_serverless_fallback_and_non_kavya_guardrail(self) -> None:
        import asyncio
        from pydub import AudioSegment
        from backend import tts_engine, voice_cloner
        from backend.poetry_voice_trainer import VoiceWorkerOfflineError

        # 1. Female/Kavya clone cloud fallback never falls back to male ur-IN-SalmanNeural or Madhur
        k_fb = voice_cloner.resolve_clone_cloud_fallback_profile({"id": "kavya_clone_clean", "gender": "Female"})
        self.assertEqual(k_fb["synthesis_voice_id"], "hi-IN-SwaraNeural")
        self.assertEqual(k_fb["id"], "veena-kavya")
        f_fb = voice_cloner.resolve_clone_cloud_fallback_profile({"id": "custom_female_voice", "gender": "Female"})
        self.assertEqual(f_fb["synthesis_voice_id"], "ur-IN-GulNeural")

        # 2. Simulate Vercel serverless (no XTTS, no local Veena GGUF, no local RVC)
        fake_wav = AudioSegment.silent(duration=850, frame_rate=44100).set_channels(1)

        async def _fake_edge(*args, **kwargs):
            return fake_wav

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            tmp_store = out_dir / "agent_style_memory.json"
            kavya_clone_meta = {
                "id": "kavya_clone_clean",
                "voice_id": "kavya_clone_clean",
                "slug": "kavya_clone_clean",
                "engine": "XTTS-v2-Clone",
                "is_cloned": True,
                "use_xtts": True,
                "gender": "Female",
                "locale": "hi-IN",
            }
            non_kavya_clone_meta = {
                "id": "custom_baritone_clone",
                "voice_id": "custom_baritone_clone",
                "slug": "custom_baritone_clone",
                "engine": "XTTS-v2-Clone",
                "is_cloned": True,
                "use_xtts": True,
                "gender": "Male",
                "locale": "hi-IN",
            }
            units = [{"type": "phrase", "text": "गुज़ारिशों से कहाँ वक़्त हाथ आता है", "is_misra_e_sani": False}]
            with (
                mock.patch.object(tts_engine, "OUTPUT_STATIC_DIR", out_dir),
                mock.patch.object(agent_style_learner, "_LOCAL_STORE_PATH", tmp_store),
                mock.patch.object(voice_cloner, "is_coqui_xtts_available", return_value=False),
                mock.patch.object(local_indic_tts, "is_local_indic_tts_available", return_value=False),
                mock.patch.object(rvc_converter, "is_kavya_rvc_available", return_value=False),
                mock.patch.object(tts_engine, "synthesize_phrase_edge_tts", side_effect=_fake_edge),
                mock.patch.object(
                    tts_engine,
                    "resolve_voice_info",
                    side_effect=lambda vid: kavya_clone_meta if "kavya" in str(vid).lower() else non_kavya_clone_meta,
                ),
            ):
                agent_style_learner.reset_agent_style_memory_cache()
                out_path, _, _, meta = asyncio.run(
                    tts_engine.synthesize_shayari_pipeline(
                        units=units,
                        voice_key="kavya_clone_clean",
                        emotion_key="neutral",
                        speed=0.91,
                        pitch=4,
                        add_ambient=False,
                        soundscape_id="none",
                        full_script="गुज़ारिशों से कहाँ वक़्त हाथ आता है",
                        bypass_cache=True,
                        is_sample=True,
                    )
                )
                self.assertTrue(Path(out_path).exists())
                self.assertIn("hi-IN-SwaraNeural", str(meta.get("engine_used", "")))
                self.assertNotIn("Madhur", str(meta.get("engine_used", "")))

                # Non-Kavya clone MUST still raise VoiceWorkerOfflineError when XTTS-v2 is absent
                with self.assertRaises(VoiceWorkerOfflineError):
                    asyncio.run(
                        tts_engine.synthesize_shayari_pipeline(
                            units=units,
                            voice_key="custom_baritone_clone",
                            emotion_key="neutral",
                            add_ambient=False,
                            soundscape_id="none",
                            full_script="गुज़ारिशों से कहाँ वक़्त हाथ आता है",
                            bypass_cache=True,
                            is_sample=True,
                        )
                    )


if __name__ == "__main__":
    unittest.main()
