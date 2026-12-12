"""
Verification suite for Cloud Neural Edge-TTS fallback on Local Indic GGUF voices
(Veena & Svara-TTS v1) when running in serverless / CPU environments without llama_cpp + snac.
"""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from pydub import AudioSegment

import backend.config  # Ensure config initializes first
import main
from backend import tts_engine, voice_registry


def _silent_segment(ms: int = 450) -> AudioSegment:
    return AudioSegment.silent(duration=ms, frame_rate=44100).set_channels(1)


class TestLocalIndicCloudFallback(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(main.app)

    def test_curated_metadata_fallback_ids_are_valid_neural_voices(self) -> None:
        local_ids = [
            "veena-agastya",
            "veena-kavya",
            "veena-maitri",
            "veena-vinaya",
            "svara-hi-male",
            "svara-hi-female",
        ]
        for retired_en_in in ("svara-en-in-male", "svara-en-in-female", "en-IN-AnanyaNeural"):
            self.assertNotIn(retired_en_in, voice_registry.CURATED_POETIC_METADATA)
        for vid in local_ids:
            meta = voice_registry.CURATED_POETIC_METADATA[vid]
            self.assertFalse(str(meta.get("fallback_voice_id", "")).startswith("en-IN"))
            self.assertTrue(
                str(meta.get("fallback_voice_id", "")).endswith("Neural"),
                msg=f"{vid} fallback_voice_id must be a Cloud Neural voice, got {meta.get('fallback_voice_id')!r}",
            )
            fb = voice_registry.resolve_local_indic_cloud_fallback({"id": vid, **meta})
            self.assertEqual(fb["engine"], "edge_tts")
            self.assertTrue(fb["synthesis_voice_id"].endswith("Neural"))
            self.assertTrue(fb["is_cloud_fallback"])

    def test_synthesize_and_sample_veena_kavya_fallback_when_gguf_missing(self) -> None:
        mock_edge = AsyncMock(return_value=_silent_segment(500))
        with (
            patch("backend.local_indic_tts.is_local_indic_tts_available", return_value=False),
            patch("backend.tts_engine.synthesize_phrase_edge_tts", mock_edge),
        ):
            for endpoint, payload in [
                ("/api/synthesize", {"script": "ग़ज़ल, वक़्त और ख़्वाब।", "voice": "veena-kavya", "engine": "local_veena", "add_ambient": False}),
                ("/api/sample", {"script": "ज़िंदगी एक ख़्वाब है।", "voice": "svara-hi-male", "engine": "local_svara", "add_ambient": False}),
            ]:
                resp = self.client.post(endpoint, json=payload)
                self.assertEqual(resp.status_code, 200, msg=f"{endpoint} failed: {resp.text}")
                data = resp.json()
                self.assertTrue(data["success"])
                self.assertIn("cloud_fallback:", data["playback_meta"]["engine_used"])
                # Remove temporary synthesized file from static output directory
                out_name = data.get("filename")
                if out_name:
                    (backend.config.OUTPUT_STATIC_DIR / out_name).unlink(missing_ok=True)
        self.assertGreaterEqual(mock_edge.await_count, 2)

    def test_word_audition_and_voice_preview_fallback_when_gguf_missing(self) -> None:
        mock_edge = AsyncMock(return_value=_silent_segment(350))
        with (
            patch("backend.local_indic_tts.is_local_indic_tts_available", return_value=False),
            patch("backend.tts_engine.synthesize_phrase_edge_tts", mock_edge),
        ):
            resp = self.client.post(
                "/api/tts/preview-word",
                json={"phonetic_text": "ग़ज़ल", "voice_id": "veena-kavya", "faithful_candidate": True},
            )
            self.assertEqual(resp.status_code, 200, msg=resp.text)
            data = resp.json()
            self.assertTrue(data["success"])
            self.assertEqual(data["voice_engine"], "edge_tts")
            audio_url = data.get("audio_url", "")
            if "/exports/" in audio_url:
                fname = audio_url.split("/exports/", 1)[1].split("?", 1)[0]
                (backend.config.EXPORTS_DIR / fname).unlink(missing_ok=True)

        # Voice card preview generator fallback test (using isolated PREVIEWS_DIR)
        with tempfile.TemporaryDirectory() as tmpdir:
            orig_previews = voice_registry.PREVIEWS_DIR
            voice_registry.PREVIEWS_DIR = Path(tmpdir)
            try:
                fake_stream_chunk = {"type": "audio", "data": b""}
                buf = _silent_segment(350)
                import io
                mp3_io = io.BytesIO()
                buf.export(mp3_io, format="mp3", bitrate="128k")
                fake_bytes = mp3_io.getvalue()

                class _FakeComm:
                    def __init__(self, *args, **kwargs):
                        pass

                    async def stream(self):
                        yield {"type": "audio", "data": fake_bytes}

                with (
                    patch("backend.local_indic_tts.is_local_indic_tts_available", return_value=False),
                    patch("backend.voice_registry.edge_tts.Communicate", _FakeComm),
                ):
                    p = asyncio.run(voice_registry.generate_voice_preview("veena-kavya", emotion="neutral", emotion_intensity="balanced"))
                    self.assertTrue(p.exists())
            finally:
                voice_registry.PREVIEWS_DIR = orig_previews


if __name__ == "__main__":
    unittest.main()
