"""
Security & UI lock verification: Kavya voices (`veena-kavya`, `kavya-mehfil-poetess`,
and aliases) stay strictly locked for every visitor, proxy, YouTube session, and
non-owner Instagram account, unlocking ONLY for the owner's Instagram login.
"""

from __future__ import annotations

import io
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from pydub import AudioSegment

import backend.config
import main
from backend.kavya_profile import is_owner_locked_kavya_voice
from backend.services import auth_guard, instagram_service, supabase_service, youtube_service
from backend import voice_registry

REPO_ROOT = Path(__file__).resolve().parent.parent


def _silent_segment(ms: int = 350) -> AudioSegment:
    return AudioSegment.silent(duration=ms, frame_rate=44100).set_channels(1)


def _tone_mp3_bytes(ms: int = 350) -> bytes:
    buf = io.BytesIO()
    _silent_segment(ms).export(buf, format="mp3", bitrate="128k")
    return buf.getvalue()


class TestKavyaOwnerInstagramLock(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self._tmp_path = Path(self._tmp_dir.name)
        self._orig_store_path = supabase_service._LOCAL_STORE_PATH
        supabase_service._LOCAL_STORE_PATH = self._tmp_path / "saas_local_store.json"
        self.client = TestClient(main.app)
        self._created_files: list[Path] = []

    def tearDown(self) -> None:
        for p in self._created_files:
            try:
                p.unlink(missing_ok=True)
            except Exception:
                pass
        supabase_service._LOCAL_STORE_PATH = self._orig_store_path
        self._tmp_dir.cleanup()

    def _create_ig_cookie(self, ig_user_id: str, ig_username: str) -> str:
        prof = supabase_service.upsert_instagram_creator(
            ig_user_id=ig_user_id,
            ig_username=ig_username,
            full_name=f"Creator {ig_username}",
            avatar_url="",
            account_type="CREATOR",
            access_token="EAA_TEST_TOKEN",
            token_expires_at=(datetime.now(timezone.utc) + timedelta(days=30)).isoformat(),
        )
        pid = str(prof.get("profile_id") or prof["id"])
        return instagram_service.create_session_token(
            profile_id=pid,
            ig_user_id=ig_user_id,
            ig_username=ig_username,
        )

    def test_01_kavya_matcher_and_catalog_owner_only_flags(self) -> None:
        for locked_id in (
            "veena-kavya",
            "kavya",
            "kavya-mehfil-poetess",
            "kavya-mehfil",
            "kavya_mehfil_poetess",
            "hi-IN-KavyaNeural",
            "en-IN-VeenaNeural",
            {"id": "custom", "engine": "local_veena", "synthesis_voice_id": "kavya"},
            {"id": "custom2", "compiler": "hi_in_kavya_mehfil"},
        ):
            self.assertTrue(is_owner_locked_kavya_voice(locked_id), msg=f"Expected locked for {locked_id!r}")

        for public_id in (
            "pandit_madhur",
            "devi_swara",
            "begum_gul",
            "uzma_dehlavi",
            "ustad_salman",
            "mirza_asad",
            "veena-agastya",
            "veena-maitri",
            "arjun-clipchamp",
        ):
            self.assertFalse(is_owner_locked_kavya_voice(public_id), msg=f"Should not match Kavya: {public_id!r}")

        v_res = self.client.get("/api/voices")
        self.assertEqual(v_res.status_code, 200)
        by_id = {v["id"]: v for v in v_res.json().get("voices", [])}
        self.assertTrue(by_id["veena-kavya"].get("owner_only"))
        self.assertTrue(by_id["kavya-mehfil-poetess"].get("owner_only"))
        self.assertFalse(bool(by_id.get("devi_swara", {}).get("owner_only")))
        self.assertFalse(bool(by_id.get("pandit_madhur", {}).get("owner_only")))

    def test_02_hosted_prod_locks_kavya_for_non_owners_and_unlocks_for_owner_ig(self) -> None:
        env = {
            "VERCEL": "1",
            "OWNER_ALLOWED_IG_USERNAMES": "mehfilvoicestudio",
            "OWNER_ALLOWED_EMAILS": "",
            "SESSION_SECRET": "kavya_lock_session_secret_0123456789abcdef",
            "TOKEN_ENCRYPTION_KEY": "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2",
            "META_APP_ID": "2568283110247556",
            "META_APP_SECRET": "meta_secret_abc",
        }
        fake_mp3 = _tone_mp3_bytes(350)

        class _FakeComm:
            def __init__(self, *args, **kwargs):
                pass

            async def stream(self):
                yield {"type": "audio", "data": fake_mp3}

        with tempfile.TemporaryDirectory() as prev_tmp:
            orig_prev = voice_registry.PREVIEWS_DIR
            voice_registry.PREVIEWS_DIR = Path(prev_tmp)
            mock_edge = AsyncMock(return_value=_silent_segment(450))
            try:
                with (
                    patch.dict(os.environ, env, clear=False),
                    patch("backend.local_indic_tts.is_local_indic_tts_available", return_value=False),
                    patch("backend.tts_engine.synthesize_phrase_edge_tts", mock_edge),
                    patch("backend.voice_registry.edge_tts.Communicate", _FakeComm),
                ):
                    # A. Anonymous visitor
                    self.client.cookies.clear()
                    me_anon = self.client.get("/api/auth/me").json()
                    self.assertFalse(me_anon["isOwner"])
                    self.assertFalse(me_anon["canUseKavya"])

                    for path in (
                        "/api/voices/preview?voice_id=veena-kavya",
                        "/api/voices/preview?voice_id=kavya-mehfil-poetess",
                        "/api/voices/sample-audition?voice_id=veena-kavya",
                        "/api/voices/sample-audition?voice_id=hi-IN-KavyaNeural",
                    ):
                        r = self.client.get(path)
                        self.assertEqual(r.status_code, 403, msg=f"Anon GET {path}: {r.status_code} {r.text}")
                        self.assertIn("no-store", r.headers.get("cache-control", "").lower())

                    self.assertEqual(
                        self.client.post("/api/voices/preview?voice_id=kavya-mehfil-poetess").status_code,
                        403,
                    )
                    self.assertEqual(
                        self.client.post("/api/tts/synthesize", json={"script": "दिल", "voice": "veena-kavya"}).status_code,
                        401,
                    )

                    # B. Signed-in non-owner Instagram user (@other_poet_ig)
                    other_tok = self._create_ig_cookie("ig_other_123", "other_poet_ig")
                    self.client.cookies.clear()
                    self.client.cookies.set(instagram_service.SESSION_COOKIE_NAME, other_tok)

                    me_other = self.client.get("/api/auth/me").json()
                    self.assertTrue(me_other["authenticated"])
                    self.assertFalse(me_other["isOwner"])
                    self.assertFalse(me_other["canUseKavya"])

                    for kavya_alias in ("veena-kavya", "kavya-mehfil-poetess", "kavya", "hi-IN-KavyaNeural", "en-IN-VeenaNeural"):
                        syn_r = self.client.post(
                            "/api/tts/synthesize",
                            json={"script": "ग़ज़ल सुनाओ।", "voice": kavya_alias, "add_ambient": False},
                        )
                        self.assertEqual(syn_r.status_code, 403, msg=f"Non-owner syn {kavya_alias}: {syn_r.text}")

                        smp_r = self.client.post(
                            "/api/sample",
                            json={"script": "ग़ज़ल सुनाओ।", "voice": kavya_alias, "add_ambient": False},
                        )
                        self.assertEqual(smp_r.status_code, 403, msg=f"Non-owner sample {kavya_alias}: {smp_r.text}")

                        wp_r = self.client.post(
                            "/api/tts/preview-word",
                            json={"phonetic_text": "ग़ज़ल", "voice_id": kavya_alias},
                        )
                        self.assertEqual(wp_r.status_code, 403, msg=f"Non-owner preview-word {kavya_alias}: {wp_r.text}")

                        aud_r = self.client.get(f"/api/voices/sample-audition?voice_id={kavya_alias}")
                        self.assertEqual(aud_r.status_code, 403, msg=f"Non-owner audition {kavya_alias}: {aud_r.text}")

                    # Zero TTS synthesis calls occurred for locked requests
                    self.assertEqual(mock_edge.await_count, 0)

                    # Non-owner CAN still use public voices like devi_swara
                    pub_r = self.client.post(
                        "/api/tts/synthesize",
                        json={"script": "ग़ज़ल सुनाओ।", "voice": "devi_swara", "add_ambient": False},
                    )
                    self.assertEqual(pub_r.status_code, 200, msg=pub_r.text)
                    if pub_r.json().get("filename"):
                        self._created_files.append(backend.config.OUTPUT_STATIC_DIR / pub_r.json()["filename"])

                    # C. Signed-in YouTube-only user cannot unlock Kavya
                    yt_cookie = youtube_service.seal_youtube_connection({
                        "channelId": "UC_OTHER_123",
                        "channelTitle": "Other Channel",
                        "access_token": "ya29.other",
                    })
                    self.client.cookies.clear()
                    self.client.cookies.set(youtube_service.YT_TOKEN_COOKIE_NAME, yt_cookie)
                    me_yt = self.client.get("/api/auth/me").json()
                    self.assertFalse(me_yt["canUseKavya"])
                    self.assertEqual(
                        self.client.post("/api/tts/synthesize", json={"script": "दिल", "voice": "veena-kavya"}).status_code,
                        403,
                    )

                    # D. Owner Instagram account (@mehfilvoicestudio) unlocks BOTH Kavya personas
                    owner_tok = self._create_ig_cookie("ig_owner_999", "mehfilvoicestudio")
                    self.client.cookies.clear()
                    self.client.cookies.set(instagram_service.SESSION_COOKIE_NAME, owner_tok)

                    me_owner = self.client.get("/api/auth/me").json()
                    self.assertTrue(me_owner["authenticated"])
                    self.assertTrue(me_owner["isOwner"])
                    self.assertTrue(me_owner["canUseKavya"])

                    for owner_kavya in ("veena-kavya", "kavya-mehfil-poetess"):
                        ok_aud = self.client.get(f"/api/voices/sample-audition?voice_id={owner_kavya}")
                        self.assertEqual(ok_aud.status_code, 200, msg=f"Owner audition {owner_kavya}: {ok_aud.text}")
                        ok_syn = self.client.post(
                            "/api/tts/synthesize",
                            json={"script": "ग़ज़ल सुनाओ।", "voice": owner_kavya, "add_ambient": False, "bypass_cache": True},
                        )
                        self.assertEqual(ok_syn.status_code, 200, msg=f"Owner synth {owner_kavya}: {ok_syn.text}")
                        if ok_syn.json().get("filename"):
                            self._created_files.append(backend.config.OUTPUT_STATIC_DIR / ok_syn.json()["filename"])
            finally:
                voice_registry.PREVIEWS_DIR = orig_prev

    def test_03_proxy_and_local_non_owner_cookie_stay_locked(self) -> None:
        env = {
            "VERCEL": "",
            "OWNER_ALLOWED_IG_USERNAMES": "mehfilvoicestudio",
            "SESSION_SECRET": "kavya_lock_local_proxy_secret_0123456789ab",
            "TOKEN_ENCRYPTION_KEY": "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2",
        }
        with patch.dict(os.environ, env, clear=False):
            # Proxied request without owner cookie fails closed even without VERCEL=1
            self.client.cookies.clear()
            proxy_r = self.client.get(
                "/api/voices/sample-audition?voice_id=veena-kavya",
                headers={"X-Forwarded-For": "203.0.113.5", "X-Forwarded-Host": "public-tunnel.example"},
            )
            self.assertEqual(proxy_r.status_code, 403)

            # Signed-in non-owner IG user locally is also blocked
            other_tok = self._create_ig_cookie("ig_other_456", "not_the_owner")
            self.client.cookies.set(instagram_service.SESSION_COOKIE_NAME, other_tok)
            other_r = self.client.get("/api/voices/preview?voice_id=kavya-mehfil-poetess")
            self.assertEqual(other_r.status_code, 403)

    def test_04_frontend_lock_hooks_and_cache_busting(self) -> None:
        html_txt = (REPO_ROOT / "static" / "index.html").read_text(encoding="utf-8")
        app_js = (REPO_ROOT / "static" / "app.js").read_text(encoding="utf-8")
        saas_js = (REPO_ROOT / "static" / "saas_studio.js").read_text(encoding="utf-8")

        self.assertIn("/static/app.js?v=16.6", html_txt)
        self.assertIn("/static/saas_studio.js?v=2.9", html_txt)
        self.assertIn("canUseKavyaVoice", saas_js)
        self.assertIn("onMehfilAccessUpdated", saas_js)
        self.assertIn("isVoiceLockedForCurrentUser", app_js)
        self.assertIn("🔒 Owner IG", app_js)


if __name__ == "__main__":
    unittest.main()
