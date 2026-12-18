import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from fastapi.testclient import TestClient
from pydub import AudioSegment


def _synth_voice_tone(speech_ms: int = 2400, pause_ms: int = 650, freq_hz: float = 195.0) -> AudioSegment:
    """Builds deterministic dry speech-like tone + silence segments for acoustic critic tests."""
    sr = 44100
    t = np.linspace(0.0, speech_ms / 1000.0, int(sr * speech_ms / 1000.0), endpoint=False)
    sig = 0.45 * np.sin(2.0 * np.pi * freq_hz * t) + 0.15 * np.sin(2.0 * np.pi * (freq_hz * 2.0) * t)
    env = 0.6 + 0.4 * np.sin(2.0 * np.pi * 3.5 * t)
    pcm = np.clip(np.round(sig * env * 22000.0), -32768, 32767).astype(np.int16)
    speech = AudioSegment(data=pcm.tobytes(), sample_width=2, frame_rate=sr, channels=1)
    if pause_ms > 0:
        return speech + AudioSegment.silent(duration=pause_ms, frame_rate=sr).set_channels(1)
    return speech


class TestUniversalAgentStyleSelfLearning(unittest.TestCase):
    def setUp(self) -> None:
        from backend import agent_style_learner

        self._tmp_dir = tempfile.TemporaryDirectory()
        self._tmp_store = Path(self._tmp_dir.name) / "agent_style_memory.json"
        self._patch_store = mock.patch.object(agent_style_learner, "_LOCAL_STORE_PATH", self._tmp_store)
        self._patch_store.start()
        agent_style_learner.reset_agent_style_memory_cache()

    def tearDown(self) -> None:
        from backend import agent_style_learner

        agent_style_learner.reset_agent_style_memory_cache()
        self._patch_store.stop()
        self._tmp_dir.cleanup()

    def test_01_auto_genre_and_register_detection(self) -> None:
        from backend.agent_style_learner import detect_performance_genre

        urdu_ghazal = (
            "महफ़िल-ए-शब में दर्द-ओ-ग़म का एहसास बाक़ी है,\n"
            "अहल-ए-दिल जानते हैं रस्म-ए-वफ़ा की क़ीमत।"
        )
        g_ur = detect_performance_genre(urdu_ghazal, requested_mode="auto")
        self.assertEqual(g_ur["mode"], "poetry")
        self.assertEqual(g_ur["genre"], "urdu_ghazal")
        self.assertEqual(g_ur["register"], "urdu")

        hindi_kavita = (
            "शृंगार नहीं, हृदय की स्मृति में उज्ज्वल चाँदनी है,\n"
            "प्रतीक्षा के आँगन में संध्या की मौन करुणा है।"
        )
        g_hi = detect_performance_genre(hindi_kavita, requested_mode="auto")
        self.assertEqual(g_hi["mode"], "poetry")
        self.assertEqual(g_hi["genre"], "hindi_kavita")
        self.assertEqual(g_hi["register"], "hindi")

        hindi_story = (
            'एक रात गाँव के किनारे बहुत सन्नाटा था। अचानक पुराना दरवाज़ा खुला। '
            'उसने धीरे से पूछा, "क्या कोई वहाँ है?" तभी चाँदनी में एक पुरानी कहानी जाग उठी।'
        )
        g_st = detect_performance_genre(hindi_story, requested_mode="auto")
        self.assertEqual(g_st["mode"], "storytelling")
        self.assertEqual(g_st["genre"], "hindi_kahani")

        urdu_story = (
            "कहते हैं उस रात महफ़िल में अजीब सी ख़ामोशी थी। अचानक एक मुसाफ़िर आया और उसने कहा, "
            '"वक़्त की दास्तान अभी बाक़ी है।" सब अहल-ए-दिल सन्न रह गए।'
        )
        g_du = detect_performance_genre(urdu_story, requested_mode="auto")
        self.assertEqual(g_du["mode"], "storytelling")
        self.assertEqual(g_du["genre"], "dastangoi_story")

        # Explicit mode override always honored
        forced = detect_performance_genre(urdu_ghazal, requested_mode="storytelling")
        self.assertEqual(forced["mode"], "storytelling")

    def test_02_storytelling_flow_director_dramatic_roles_and_pauses(self) -> None:
        from backend.agent_style_learner import get_agent_style_profile
        from backend.poetic_flow_director import build_flow_recitation_units, plan_poetic_flow

        story = (
            'एक रात शहर में गहरा सन्नाटा था। अचानक दरवाज़े पर आहट हुई। '
            'उसने धीरे से पूछा, "कौन है बाहर?"\n\n'
            'बाहर सिर्फ़ बारिश की बूँदें थीं और एक पुरानी चिट्ठी रखी थी।'
        )
        prof = get_agent_style_profile("uzma_dehlavi", mode="storytelling")
        plan = plan_poetic_flow(
            story,
            emotion_key="neutral",
            performance_mode="auto",
            agent_style_profile=prof,
        )
        self.assertEqual(plan["performance_mode"], "storytelling")
        roles = [ln["role"] for ln in plan["lines"]]
        self.assertIn("story_opening", roles)
        self.assertIn("story_suspense", roles)
        self.assertIn("story_dialogue", roles)
        self.assertIn("story_closing", roles)

        dlg_line = next(ln for ln in plan["lines"] if ln["role"] == "story_dialogue")
        susp_line = next(ln for ln in plan["lines"] if ln["role"] == "story_suspense")
        self.assertGreater(dlg_line["pitch_offset_hz"], susp_line["pitch_offset_hz"])
        self.assertGreater(dlg_line["rate_offset_pct"], susp_line["rate_offset_pct"])

        units = build_flow_recitation_units(plan)
        phrases = [u for u in units if u["type"] == "phrase"]
        self.assertGreaterEqual(len(phrases), 4)

    def test_03_shared_urdu_and_hindi_lehja_across_all_agents(self) -> None:
        from backend.poetry_voice_trainer import prepare_text_for_voice

        # Hindi agent (Madhur): receives Shuddh Hindi Chandrabindu + Sanskritic + Izafat/Atf
        hi_text, hi_meta = prepare_text_for_voice(
            "श्रृंगार नहीं, उज्वल चांदनी में आंखों के आंसू और अहल-ए-दिल का दर्द-ओ-गम है।",
            "pandit_madhur",
            apply_memory=False,
        )
        for token in ("शृंगार", "उज्ज्वल", "चाँदनी", "आँखों", "आँसू", "अहले-दिल", "दर्दो-ग़म"):
            self.assertIn(token, hi_text, msg=f"Missing {token!r} in Madhur output: {hi_text}")
        self.assertTrue(len(hi_meta.get("phonetic_fixes") or []) >= 1)

        # Urdu agent (Ustad Salman): bare Devanagari nuqtas restored BEFORE Urdu conversion -> authentic ق/غ/ز/ف
        ur_text, _ = prepare_text_for_voice(
            "तहजीब के शहर में काफिला गुजर गया, गजल का आगाज बाकी है।",
            "ustad_salman",
            apply_memory=False,
        )
        for glyph in ("ق", "غ", "ز"):
            self.assertIn(glyph, ur_text, msg=f"Missing authentic Urdu glyph {glyph!r} in Salman output: {ur_text}")

    def test_04_closed_loop_self_learning_feedback_kavya_lock_and_readonly_safety(self) -> None:
        from backend import agent_style_learner

        # Verify all studio agents pre-seeded
        all_agents = {a["agent_id"]: a for a in agent_style_learner.get_all_agents_mastery()}
        for required_id in ("veena-kavya", "ustad_salman", "mirza_asad", "pandit_madhur", "begum_gul", "uzma_dehlavi", "devi_swara"):
            self.assertIn(required_id, all_agents)

        # Fast speech (4.5 syl/s) should nudge rate_bias_pct slower for ustad_salman
        before_rate = agent_style_learner.get_agent_style_profile("ustad_salman", "poetry")["params"]["rate_bias_pct"]
        fast_seg = _synth_voice_tone(speech_ms=1600, pause_ms=150, freq_hz=135.0)
        long_sher = "महफ़िले-शब में दर्दो-ग़म का एहसास बाक़ी है, अहले-दिल जानते हैं रस्मे-वफ़ा की क़ीमत।"
        ev = agent_style_learner.evaluate_agent_performance(fast_seg, long_sher, mode="poetry")
        res = agent_style_learner.record_and_learn_agent_performance("ustad_salman", ev)
        self.assertEqual(res["poetry_takes"], 1)
        self.assertLess(res["params"]["rate_bias_pct"], before_rate)

        # User feedback reinforcement: too_fast + more_pauses + perfect
        fb1 = agent_style_learner.apply_user_style_feedback("begum_gul", "too_fast", mode="storytelling")
        fb2 = agent_style_learner.apply_user_style_feedback("begum_gul", "more_pauses", mode="storytelling")
        fb3 = agent_style_learner.apply_user_style_feedback("begum_gul", "perfect", mode="storytelling")
        self.assertLess(fb1["params"]["rate_bias_pct"], 2.0)
        self.assertGreater(fb2["params"]["waqfa_scale"], 0.98)
        self.assertGreaterEqual(fb3["story_takes"], 1)
        self.assertEqual(fb3["feedback_count"], 3)

        # Kavya locked neutral poetry baseline must record takes without mutating rate/pitch bias
        k_before = agent_style_learner.get_agent_style_profile("veena-kavya", "poetry")["params"]["rate_bias_pct"]
        k_res = agent_style_learner.record_and_learn_agent_performance(
            "veena-kavya", ev, lock_prosody_mutation=True
        )
        self.assertEqual(k_res["params"]["rate_bias_pct"], k_before)
        self.assertEqual(k_res["poetry_takes"], 1)

        # Read-only filesystem safety (Vercel simulation)
        with mock.patch.object(agent_style_learner, "IS_READONLY_FS", True):
            agent_style_learner.reset_agent_style_memory_cache()
            ro_res = agent_style_learner.apply_user_style_feedback("devi_swara", "perfect", mode="poetry")
            self.assertEqual(ro_res["agent_id"], "devi_swara")

    def test_05_api_mastery_feedback_and_storytelling_analyze_endpoints(self) -> None:
        import main

        client = TestClient(main.app)
        m_resp = client.get("/api/agents/mastery")
        self.assertEqual(m_resp.status_code, 200)
        self.assertEqual(m_resp.headers.get("cache-control"), "no-store, no-cache, must-revalidate, private")
        m_data = m_resp.json()
        self.assertTrue(m_data["success"])
        self.assertGreaterEqual(len(m_data["agents"]), 7)

        f_resp = client.post(
            "/api/agents/feedback",
            json={"voice_id": "pandit_madhur", "feedback": "more_expressive", "performance_mode": "storytelling"},
        )
        self.assertEqual(f_resp.status_code, 200)
        self.assertTrue(f_resp.json()["success"])

        a_resp = client.post(
            "/api/poetry/analyze-flow",
            json={
                "script": 'एक शाम शहर में सन्नाटा था। अचानक उसने कहा, "कहानी शुरू करो।"',
                "voice": "uzma_dehlavi",
                "performance_mode": "auto",
            },
        )
        self.assertEqual(a_resp.status_code, 200)
        a_data = a_resp.json()
        self.assertEqual(a_data["performance_mode"], "storytelling")
        self.assertEqual(a_data["agent_mastery"]["agent_id"], "uzma_dehlavi")


if __name__ == "__main__":
    unittest.main()
