"""
Mehfil Voice Studio — Google Gemini 3.8 TTS Integration & Fallback Test Suite
=============================================================================
Covers:
1. All 8 curated Gemini 3.8 Studio voices appear in catalog & resolve cleanly.
2. Style direction builder produces valid Taht-ul-Lafz prompts for emotions/misras.
3. Interaction response audio extractor handles `steps[].content[]` & error cases.
4. Mocked REST calls verify request shape, 44.1kHz mono WAV decoding, 429 fallback
   from `gemini-3.8-flash-tts` -> `gemini-3.8-flash-lite-tts`, and secret non-leakage.
5. Missing `GEMINI_API_KEY` graceful fallback end-to-end on `/api/health`, `/api/config`,
   `/api/voices`, `POST /api/sample`, and `POST /api/voice/preview-word`.
"""

from __future__ import annotations

import asyncio
import base64
import io
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

from pydub import AudioSegment

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402
import main as app_main  # noqa: E402
from backend.gemini_tts import (  # noqa: E402
    DEFAULT_GEMINI_TTS_MODEL,
    FALLBACK_GEMINI_TTS_MODEL,
    GEMINI_TTS_VOICES,
    GeminiTTSUnavailableError,
    build_gemini_style_direction,
    extract_audio_bytes_from_interaction,
    is_gemini_tts_configured,
    synthesize_phrase_gemini_tts,
)
from backend.voice_registry import get_all_voices, resolve_voice_info  # noqa: E402


def _make_dummy_wav_b64(duration_ms: int = 250) -> str:
    seg = AudioSegment.silent(duration=duration_ms, frame_rate=24000).set_channels(1).set_sample_width(2)
    buf = io.BytesIO()
    seg.export(buf, format="wav")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def test_catalog_and_resolution():
    expected_ids = {v["id"] for v in GEMINI_TTS_VOICES}
    assert len(expected_ids) == 8, f"Expected 8 Gemini voices, got {len(expected_ids)}"

    catalog = asyncio.run(get_all_voices(force_refresh=False))
    catalog_ids = {v["id"] for v in catalog.get("voices", [])}
    missing = expected_ids - catalog_ids
    assert not missing, f"Missing Gemini voices from get_all_voices(): {missing}"

    for vid in expected_ids:
        resolved = resolve_voice_info(vid)
        assert resolved.get("engine") == "gemini_tts", f"{vid} resolved with wrong engine: {resolved.get('engine')}"
        assert resolved.get("fallback_voice_id") in ("hi-IN-SwaraNeural", "hi-IN-MadhurNeural")
        assert resolved.get("gemini_voice"), f"{vid} missing gemini_voice"


def test_style_direction_builder():
    ula = build_gemini_style_direction("sad", "expressive", is_misra_e_sani=False)
    sani = build_gemini_style_direction("romantic", "subtle", is_misra_e_sani=True)
    assert "melancholic" in ula and "lifted" in ula and "expressive" in ula
    assert "velvety" in sani and "downward" in sani and "subtle" in sani
    default_dir = build_gemini_style_direction("unknown_mood", "unknown_int", False)
    assert "Taht-ul-Lafz" in default_dir and "balanced" in default_dir


def test_extract_audio_bytes():
    b64 = _make_dummy_wav_b64(300)
    payload = {
        "steps": [
            {"type": "model_output", "content": [{"type": "audio", "data": b64}]}
        ]
    }
    raw = extract_audio_bytes_from_interaction(payload)
    assert raw[:4] == b"RIFF" and len(raw) > 1000

    for bad_payload in ({}, {"steps": []}, {"steps": [{"type": "model_output", "content": [{"type": "text", "text": "hi"}]}]}):
        try:
            extract_audio_bytes_from_interaction(bad_payload)
            raise AssertionError(f"Expected GeminiTTSUnavailableError for {bad_payload}")
        except GeminiTTSUnavailableError:
            pass


def test_mocked_rest_and_429_fallback():
    fake_secret = "AIza-TEST-SECRET-DO-NOT-LEAK-12345"
    b64 = _make_dummy_wav_b64(400)

    resp_429 = MagicMock(status_code=429, text="Rate limit exceeded")
    resp_200 = MagicMock(status_code=200)
    resp_200.json.return_value = {
        "steps": [{"type": "model_output", "content": [{"type": "audio", "data": b64}]}]
    }

    with patch.dict(os.environ, {"GEMINI_API_KEY": fake_secret, "GEMINI_TTS_MODEL": DEFAULT_GEMINI_TTS_MODEL}, clear=False):
        assert is_gemini_tts_configured() is True
        with patch("backend.gemini_tts.requests.post", side_effect=[resp_429, resp_200]) as mock_post:
            seg, model_used = synthesize_phrase_gemini_tts(
                text="ख़ामोशी में भी इक ग़ज़ल छुपी होती है",
                voice="Sulafat",
                emotion_key="romantic",
                intensity_key="balanced",
                is_misra_e_sani=False,
                speed=1.0,
            )
            assert model_used == FALLBACK_GEMINI_TTS_MODEL, f"Expected fallback model, got {model_used}"
            assert seg.frame_rate == 44100 and seg.channels == 1 and len(seg) >= 350
            assert mock_post.call_count == 2

            # Verify REST request contract
            first_call = mock_post.call_args_list[0]
            assert first_call.kwargs["headers"]["x-goog-api-key"] == fake_secret
            body = first_call.kwargs["json"]
            assert body["model"] == DEFAULT_GEMINI_TTS_MODEL
            assert body["generation_config"]["speech_config"] == [{"voice": "Sulafat"}]
            assert body["response_format"]["mime_type"] == "audio/wav"

        # Ensure error messages never leak API key when all models fail
        resp_500 = MagicMock(status_code=500, text="Internal error")
        with patch("backend.gemini_tts.requests.post", return_value=resp_500):
            try:
                synthesize_phrase_gemini_tts(text="test", voice="Sulafat")
                raise AssertionError("Expected GeminiTTSUnavailableError")
            except GeminiTTSUnavailableError as exc:
                assert fake_secret not in str(exc), "API key leaked in error message!"


def test_missing_key_fallback_and_routes():
    env_override = {"GEMINI_API_KEY": ""}
    with patch.dict(os.environ, env_override, clear=False):
        assert is_gemini_tts_configured() is False
        with TestClient(app_main.app) as client:
            h = client.get("/api/health")
            assert h.status_code == 200
            assert h.json().get("gemini_tts_configured") is False

            cfg = client.get("/api/config")
            assert cfg.status_code == 200
            assert cfg.json().get("gemini_tts_configured") is False
            assert "GEMINI_API_KEY" not in cfg.text

            vr = client.get("/api/voices")
            assert vr.status_code == 200
            ids = {v["id"] for v in vr.json().get("voices", [])}
            assert "gemini-sulafat" in ids and "gemini-algieba" in ids

            # Sample recitation gracefully falls back to Edge-TTS when GEMINI_API_KEY is unset
            s = client.post(
                "/api/sample",
                json={
                    "script": "ख़ामोशी में भी इक ग़ज़ल छुपी होती है,\nमगर दर्द-ए-दिल से शब-ए-ग़म सजी होती है।",
                    "voice": "gemini-sulafat",
                    "emotion": "neutral",
                    "soundscape_id": "none",
                },
            )
            assert s.status_code == 200, f"Sample fallback failed: {s.status_code} {s.text[:300]}"
            sdata = s.json()
            assert sdata.get("success") is True and sdata.get("file_size_bytes", 0) > 5000

            # Single-word preview fallback
            pw = client.post(
                "/api/voice/preview-word",
                json={"word": "ख़ामोशी", "voice": "gemini-algieba", "emotion": "neutral"},
            )
            assert pw.status_code == 200, f"Word preview fallback failed: {pw.status_code} {pw.text[:300]}"
            assert len(pw.content) > 1000 or pw.json().get("audio_url") or pw.json().get("audio_base64")


def run_all():
    tests = [
        test_catalog_and_resolution,
        test_style_direction_builder,
        test_extract_audio_bytes,
        test_mocked_rest_and_429_fallback,
        test_missing_key_fallback_and_routes,
    ]
    for fn in tests:
        fn()
        print(f"PASS {fn.__name__}")
    print(f"\nALL {len(tests)}/{len(tests)} GEMINI 3.8 TTS TESTS PASSED!")


if __name__ == "__main__":
    run_all()
