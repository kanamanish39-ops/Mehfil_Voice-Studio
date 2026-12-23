"""
Verification suite for:
  1. Server-verified Instagram ID owner authorization (`OWNER_ALLOWED_INSTAGRAM_IDS`)
     replacing `OWNER_ALLOWED_EMAILS` everywhere, including numeric IDs, app-scoped IDs,
     case-insensitive `@username`, persisted IG profiles, expired OAuth tokens, and
     strict fail-closed rejection of non-owners / spoofed client headers & bodies.
  2. Encrypted owner runtime settings vault (`backend/services/owner_settings_vault.py`)
     with Fernet + MultiFernet rotation, InvalidToken tamper rejection, weak/missing key 503,
     whitespace trim + bullet rejection, key preservation vs explicit clear across
     Supabase + private R2 mirror, masked-only `GET /api/owner/settings`, instant
     `force_refresh=True` activation, and 0-quota live provider probing.
"""

from __future__ import annotations

import base64
import io
import json
import os
import pathlib
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch

from cryptography.fernet import Fernet, InvalidToken
from fastapi.testclient import TestClient
from pydub import AudioSegment
from pydub.generators import Sine

import main as app_main
from backend import cartesia_trainer as ct
from backend import quota_guard as qg
from backend.services import auth_guard as ag
from backend.services import instagram_service as igs
from backend.services import owner_settings_vault as osv
from backend.services import r2_storage as r2s
from backend.services import rate_limit as rl
from backend.services import supabase_service as sb_svc


def _sample_mp3_bytes() -> bytes:
    seg = Sine(310).to_audio_segment(duration=220).set_frame_rate(24000).set_channels(1).set_sample_width(2)
    buf = io.BytesIO()
    seg.export(buf, format="mp3", bitrate="96k")
    return buf.getvalue()


class _FakeHttpxResp:
    def __init__(self, status_code: int, *, content: bytes = b"", json_data: Any = None, text: str = ""):
        self.status_code = status_code
        self._json = json_data
        if json_data is not None and not content:
            self.content = json.dumps(json_data).encode("utf-8")
        else:
            self.content = content
        self.text = text or (self.content.decode("utf-8", errors="ignore")[:200] if self.content else "")

    def json(self):
        if self._json is not None:
            return self._json
        return json.loads(self.content.decode("utf-8"))


class TestOwnerInstagramAuthAndEncryptedVault(unittest.TestCase):
    SAMPLE_MP3 = _sample_mp3_bytes()

    def setUp(self):
        osv.invalidate_runtime_settings_cache()
        qg.reset_memory_quota_cache()
        rl._SLIDING_BUCKETS.clear()

    def tearDown(self):
        osv.invalidate_runtime_settings_cache()
        qg.reset_memory_quota_cache()
        rl._SLIDING_BUCKETS.clear()

    def test_zero_active_owner_allowed_emails_checks_in_code(self):
        repo_root = Path(__file__).resolve().parent.parent
        offenders: List[str] = []
        for target in [repo_root / "main.py", *(repo_root / "backend").rglob("*.py")]:
            txt = target.read_text(encoding="utf-8", errors="ignore")
            if "OWNER_ALLOWED_EMAILS" in txt:
                offenders.append(str(target.relative_to(repo_root)))
        self.assertEqual(offenders, [], f"Legacy OWNER_ALLOWED_EMAILS still present in: {offenders}")

    def test_instagram_id_matching_normalization_expired_token_and_spoof_rejection(self):
        with tempfile.TemporaryDirectory() as td:
            local_store = Path(td) / "saas_local_store.json"
            with (
                patch.object(sb_svc, "_LOCAL_STORE_PATH", local_store),
                patch.object(sb_svc, "is_supabase_configured", return_value=False),
                patch.object(r2s, "is_r2_configured", return_value=False),
                patch.dict(
                    os.environ,
                    {
                        "OWNER_ALLOWED_INSTAGRAM_IDS": " 17841400998877 , @PoetOwner , 24001122334455 ",
                        "OWNER_ALLOWED_IG_USERNAMES": "",
                        "TOKEN_ENCRYPTION_KEY": "b" * 64,
                        "SESSION_SECRET": "test-session-secret-xyz-1234567890",
                    },
                    clear=False,
                ),
            ):
                # Persist creator with expired Meta OAuth token
                expired_iso = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()
                saved = sb_svc.upsert_instagram_creator(
                    ig_user_id="17841400998877",
                    ig_username="PoetOwner",
                    instagram_user_id="17841400998877",
                    instagram_app_scoped_id="24001122334455",
                    instagram_username="PoetOwner",
                    access_token="IGAAExpiredTokenValue123456",
                    token_expires_at=expired_iso,
                )
                pid = str(saved.get("id") or saved.get("profile_id") or "")
                self.assertTrue(pid)

                # Direct `is_owner_user` checks across all 3 IG identifier forms
                self.assertTrue(ag.is_owner_user({"verified": True, "auth_type": "instagram", "instagram_user_id": "17841400998877"}))
                self.assertTrue(ag.is_owner_user({"verified": True, "auth_type": "instagram", "instagram_app_scoped_id": "24001122334455"}))
                self.assertTrue(ag.is_owner_user({"verified": True, "auth_type": "instagram", "instagram_username": "poetowner"}))
                # Matches persisted IG identity via profile_id even when record carries only profile_id + verified
                self.assertTrue(ag.is_owner_user({"verified": True, "auth_type": "instagram", "profile_id": pid}))
                # Unverified / YouTube / local_fallback rejected even with matching username
                self.assertFalse(ag.is_owner_user({"verified": False, "instagram_username": "PoetOwner"}))
                self.assertFalse(ag.is_owner_user({"verified": True, "is_local_fallback": True, "instagram_username": "PoetOwner"}))
                self.assertFalse(ag.is_owner_user({"verified": True, "auth_type": "youtube", "instagram_username": "PoetOwner"}))

                # Signed HttpOnly cookie remains owner even when Meta OAuth access_token is expired or revoked
                sb_svc.revoke_creator_token_by_ig_user_id("17841400998877")
                sess_tok = igs.create_session_token(
                    profile_id=pid,
                    ig_user_id="17841400998877",
                    ig_username="PoetOwner",
                )

                # Also create a non-owner member profile
                guest = sb_svc.upsert_instagram_creator(
                    ig_user_id="999000111222",
                    ig_username="some_other_poet",
                    instagram_user_id="999000111222",
                    instagram_app_scoped_id="999000111223",
                    instagram_username="some_other_poet",
                    access_token="IGAAGuestToken123456",
                )
                guest_tok = igs.create_session_token(
                    profile_id=str(guest.get("id") or guest.get("profile_id")),
                    ig_user_id="999000111222",
                    ig_username="some_other_poet",
                )

                with TestClient(app_main.app) as client:
                    # 1. Anonymous rejected + spoofed headers/body ignored
                    spoof_headers = {"X-Instagram-Username": "PoetOwner", "X-Owner": "true"}
                    self.assertEqual(client.get("/api/owner/settings", headers=spoof_headers).status_code, 401)
                    self.assertEqual(client.put("/api/owner/settings", headers=spoof_headers, json={"instagram_username": "PoetOwner", "isOwner": True}).status_code, 401)
                    self.assertEqual(client.post("/api/jay/reset", headers=spoof_headers).status_code, 401)
                    # Removed legacy Gemini Trainer Coach routes must return 404
                    self.assertEqual(client.get("/api/coach/status", headers=spoof_headers).status_code, 404)
                    self.assertEqual(client.post("/api/coach/pronunciation/approve", headers=spoof_headers, json={"fix_id": "x"}).status_code, 404)

                    # 2. Non-owner rejected (403) even when sending spoofed headers
                    client.cookies.set(igs.SESSION_COOKIE_NAME, guest_tok)
                    me_guest = client.get("/api/auth/me")
                    self.assertEqual(me_guest.status_code, 200)
                    self.assertIn("no-store", me_guest.headers.get("cache-control", ""))
                    self.assertFalse(me_guest.json()["is_owner"])
                    self.assertEqual(me_guest.json()["instagram_username"], "some_other_poet")
                    self.assertNotIn("17841400998877", me_guest.text)

                    for fn in (
                        lambda: client.get("/api/owner/settings", headers=spoof_headers),
                        lambda: client.put("/api/owner/settings", headers=spoof_headers, json={"azure_speech_region": "eastus"}),
                        lambda: client.post("/api/owner/settings/test-provider", json={"provider": "google"}),
                        lambda: client.get("/api/tts/quota-status"),
                        lambda: client.post("/api/trainer/cartesia-word", json={"text": "ख़ामोशी"}),
                        lambda: client.post("/api/trainer/test-live", json={"word": "ख़ामोशी"}),
                        lambda: client.post("/api/dictionary/save", json={"word": "रचना", "respelling": "रच्ना"}),
                    ):
                        resp = fn()
                        self.assertEqual(resp.status_code, 403, f"Expected 403 for non-owner, got {resp.status_code}: {resp.text}")

                    # 3. Owner with expired/revoked Meta OAuth token remains authorized via server IG identity
                    client.cookies.set(igs.SESSION_COOKIE_NAME, sess_tok)
                    me_owner = client.get("/api/auth/me")
                    self.assertEqual(me_owner.status_code, 200)
                    self.assertIn("no-store", me_owner.headers.get("cache-control", ""))
                    self.assertTrue(me_owner.json()["is_owner"])
                    self.assertTrue(me_owner.json()["isOwner"])
                    self.assertEqual(me_owner.json()["instagram_username"], "PoetOwner")
                    self.assertNotIn("17841400998877", json.dumps({k: v for k, v in me_owner.json().items() if k != "user"}))

                    r_owner_cfg = client.get("/api/owner/settings")
                    self.assertEqual(r_owner_cfg.status_code, 200)
                    self.assertIn("no-store", r_owner_cfg.headers.get("cache-control", ""))

    def test_fernet_multifernet_rotation_tamper_and_weak_key_503(self):
        key1 = Fernet.generate_key().decode("ascii")
        key2 = Fernet.generate_key().decode("ascii")

        # 1. Missing or weak (< 32 char) key -> encryption_ready=False
        for bad in ("", "too-short-key", "1234567890123456789012345678901"):
            with patch.dict(os.environ, {"SETTINGS_ENCRYPTION_KEY": bad}, clear=False):
                ready, _ = osv.is_encryption_ready()
                self.assertFalse(ready, f"Expected encryption_ready=False for key len={len(bad)}")

        # 2. Standard 44-char Fernet key round-trip + tamper rejection
        with patch.dict(os.environ, {"SETTINGS_ENCRYPTION_KEY": key1}, clear=False):
            ct_token = osv.encrypt_secrets_payload({"google_api_key": "AIzaRealTestSecret1234"})
            dec = osv.decrypt_secrets_payload(ct_token)
            self.assertEqual(dec["google_api_key"], "AIzaRealTestSecret1234")

            tampered = ct_token[:-6] + ("AAAAAA" if ct_token[-6:] != "AAAAAA" else "BBBBBB")
            with self.assertRaises(InvalidToken):
                osv.decrypt_secrets_payload(tampered)

        # 3. MultiFernet key rotation: key2,key1 decrypts key1 ciphertext, re-encrypts under key2
        with patch.dict(os.environ, {"SETTINGS_ENCRYPTION_KEY": f"{key2},{key1}"}, clear=False):
            dec_rot = osv.decrypt_secrets_payload(ct_token)
            self.assertEqual(dec_rot["google_api_key"], "AIzaRealTestSecret1234")
            re_sealed = osv.encrypt_secrets_payload(dec_rot)

        with patch.dict(os.environ, {"SETTINGS_ENCRYPTION_KEY": key2}, clear=False):
            self.assertEqual(osv.decrypt_secrets_payload(re_sealed)["google_api_key"], "AIzaRealTestSecret1234")

        # 4. Passphrase >= 32 chars supported cleanly
        with patch.dict(os.environ, {"SETTINGS_ENCRYPTION_KEY": "a-very-strong-passphrase-at-least-32-chars"}, clear=False):
            ct_p = osv.encrypt_secrets_payload({"cartesia_api_key": "sk_car_passphrase_ok"})
            self.assertEqual(osv.decrypt_secrets_payload(ct_p)["cartesia_api_key"], "sk_car_passphrase_ok")

    def test_vault_http_lifecycle_mirror_validation_clear_and_live_probe(self):
        key1 = Fernet.generate_key().decode("ascii")
        sb_rows: Dict[str, Dict[str, Any]] = {}
        r2_mem: Dict[str, bytes] = {}
        probe_reqs: List[Dict[str, Any]] = []

        class _FakeResp:
            def __init__(self, code: int, data: Any = None):
                self.status_code = code
                self._data = data
                self.content = json.dumps(data).encode("utf-8") if data is not None else b""
                self.text = self.content.decode("utf-8", errors="ignore")

            def json(self):
                return self._data

        def _fake_req_get(url, headers=None, params=None, timeout=None, **kwargs):
            if "owner_runtime_settings" in url:
                row = sb_rows.get("default")
                return _FakeResp(200, [row] if row else [])
            return _FakeResp(200, [])

        def _fake_req_post(url, headers=None, params=None, json=None, timeout=None, **kwargs):
            if "owner_runtime_settings" in url and isinstance(json, dict):
                sb_rows["default"] = dict(json)
                return _FakeResp(200, [sb_rows["default"]])
            return _FakeResp(200, [])

        def _fake_r2_put(data: bytes, *, key: str, content_type: str = "", cache_control: str = "", timeout=None):
            r2_mem[key] = bytes(data)
            return {"success": True, "key": key}

        def _fake_r2_get(key: str, *, timeout=None):
            if key not in r2_mem:
                raise FileNotFoundError(key)
            return r2_mem[key]

        class _FakeProbeClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def post(self, url, headers=None, json=None, content=None):
                probe_reqs.append({"url": url, "headers": dict(headers or {}), "json": json, "content": content})
                if "texttospeech.googleapis.com" in url:
                    b64 = base64.b64encode(TestOwnerInstagramAuthAndEncryptedVault.SAMPLE_MP3).decode("ascii")
                    return _FakeHttpxResp(200, json_data={"audioContent": b64})
                return _FakeHttpxResp(200, content=TestOwnerInstagramAuthAndEncryptedVault.SAMPLE_MP3)

        owner_sess = {
            "verified": True,
            "is_local_fallback": False,
            "auth_type": "instagram",
            "profile_id": "owner_p1",
            "ig_user_id": "17841400998877",
            "ig_username": "PoetOwner",
            "instagram_user_id": "17841400998877",
            "instagram_username": "PoetOwner",
            "isOwner": True,
        }

        with (
            patch.dict(
                os.environ,
                {
                    "OWNER_ALLOWED_INSTAGRAM_IDS": "17841400998877,@poetowner",
                    "SETTINGS_ENCRYPTION_KEY": "",
                    "GOOGLE_CLOUD_TTS_API_KEY": "env-google-fallback-31c0",
                    "AZURE_SPEECH_KEY": "",
                    "CARTESIA_API_KEY": "",
                },
                clear=False,
            ),
            patch("backend.services.auth_guard.get_session", return_value=owner_sess),
            patch.object(sb_svc, "is_supabase_configured", return_value=True),
            patch.object(r2s, "is_r2_configured", return_value=True),
            patch.object(osv.requests, "get", side_effect=_fake_req_get),
            patch.object(osv.requests, "post", side_effect=_fake_req_post),
            patch.object(r2s, "upload_media_bytes", side_effect=_fake_r2_put),
            patch.object(r2s, "download_media_bytes_by_key", side_effect=_fake_r2_get),
            patch("httpx.AsyncClient", _FakeProbeClient),
            TestClient(app_main.app) as client,
        ):
            # A. Missing SETTINGS_ENCRYPTION_KEY -> encryption_ready=False, env fallback shown masked, secret save returns 503
            r0 = client.get("/api/owner/settings")
            self.assertEqual(r0.status_code, 200)
            self.assertFalse(r0.json()["encryption_ready"])
            self.assertEqual(r0.json()["secrets"]["google"]["source"], "env")
            self.assertEqual(r0.json()["secrets"]["google"]["masked"], "••••31c0")
            self.assertNotIn("env-google-fallback-31c0", r0.text)

            r_503 = client.put("/api/owner/settings", json={"google_api_key": "new-secret-key"})
            self.assertEqual(r_503.status_code, 503)
            self.assertIn("SETTINGS_ENCRYPTION_KEY", r_503.json()["detail"])

        # B. Strong SETTINGS_ENCRYPTION_KEY enabled -> save, trim, bullet reject, preserve blank, clear, force_refresh, probe
        with (
            patch.dict(
                os.environ,
                {
                    "OWNER_ALLOWED_INSTAGRAM_IDS": "17841400998877,@poetowner",
                    "SETTINGS_ENCRYPTION_KEY": key1,
                    "GOOGLE_CLOUD_TTS_API_KEY": "env-google-fallback-31c0",
                    "AZURE_SPEECH_KEY": "",
                    "CARTESIA_API_KEY": "",
                },
                clear=False,
            ),
            patch("backend.services.auth_guard.get_session", return_value=owner_sess),
            patch.object(sb_svc, "is_supabase_configured", return_value=True),
            patch.object(r2s, "is_r2_configured", return_value=True),
            patch.object(osv.requests, "get", side_effect=_fake_req_get),
            patch.object(osv.requests, "post", side_effect=_fake_req_post),
            patch.object(r2s, "upload_media_bytes", side_effect=_fake_r2_put),
            patch.object(r2s, "download_media_bytes_by_key", side_effect=_fake_r2_get),
            patch("httpx.AsyncClient", _FakeProbeClient),
            TestClient(app_main.app) as client,
        ):
            # Rejects masked bullet paste & whitespace-inside keys with 400
            self.assertEqual(client.put("/api/owner/settings", json={"google_api_key": "••••a9f2"}).status_code, 400)
            self.assertEqual(client.put("/api/owner/settings", json={"azure_speech_key": "bad key\nwith space"}).status_code, 400)
            self.assertEqual(client.put("/api/owner/settings", json={"google_monthly_char_cap": 99_000_000}).status_code, 400)

            # Save keys with leading/trailing whitespace + custom region & caps
            r_save = client.put(
                "/api/owner/settings",
                json={
                    "google_api_key": "  AIzaVaultGoogleKey_a9f2  ",
                    "azure_speech_key": "  az-vault-key-77b1 ",
                    "azure_speech_region": "eastus",
                    "cartesia_api_key": "sk_car_vault_44c9",
                    "cartesia_default_voice_id": "voice-uuid-123",
                    "google_monthly_char_cap": 1200000,
                    "azure_monthly_char_cap": 500000,
                    "cartesia_monthly_char_cap": 20000,
                },
            )
            self.assertEqual(r_save.status_code, 200, r_save.text)
            body = r_save.json()
            self.assertEqual(body["storage_backend"], "supabase+r2")
            self.assertEqual(body["updated_by_ig"], "PoetOwner")
            self.assertEqual(body["secrets"]["google"]["source"], "vault")
            self.assertEqual(body["secrets"]["google"]["masked"], "••••a9f2")
            self.assertEqual(body["secrets"]["azure"]["masked"], "••••77b1")
            self.assertEqual(body["secrets"]["cartesia"]["masked"], "••••44c9")
            # Zero plaintext secrets in response
            for secret_val in ("AIzaVaultGoogleKey_a9f2", "az-vault-key-77b1", "sk_car_vault_44c9"):
                self.assertNotIn(secret_val, r_save.text)

            # Confirm Supabase + private R2 mirror hold identical encrypted ciphertext (zero plaintext)
            self.assertIn(osv.OWNER_SETTINGS_R2_KEY, r2_mem)
            self.assertTrue(osv.OWNER_SETTINGS_R2_KEY.startswith("private/owner/"))
            r2_raw_text = r2_mem[osv.OWNER_SETTINGS_R2_KEY].decode("utf-8")
            self.assertNotIn("AIzaVaultGoogleKey_a9f2", r2_raw_text)
            self.assertEqual(json.loads(r2_raw_text)["ciphertext"], sb_rows["default"]["ciphertext"])

            # Verify instant live activation in runtime config & quota_guard
            live_cfg = osv.get_runtime_tts_config(force_refresh=True)
            self.assertEqual(live_cfg["google_api_key"], "AIzaVaultGoogleKey_a9f2")
            self.assertEqual(live_cfg["azure_speech_key"], "az-vault-key-77b1")
            self.assertEqual(live_cfg["azure_speech_region"], "eastus")
            self.assertEqual(ct.get_cartesia_api_key(), "sk_car_vault_44c9")
            self.assertEqual(qg.get_provider_cap("google"), 1_200_000)

            # Blank secret inputs preserve vaulted secrets
            r_keep = client.put(
                "/api/owner/settings",
                json={"google_api_key": "", "azure_speech_region": "centralindia"},
            )
            self.assertEqual(r_keep.status_code, 200)
            self.assertEqual(r_keep.json()["secrets"]["google"]["masked"], "••••a9f2")
            self.assertEqual(osv.get_runtime_tts_config(force_refresh=True)["google_api_key"], "AIzaVaultGoogleKey_a9f2")

            # Live provider probe checks X-Goog-Api-Key header (no ?key=) & 0 quota spent
            for prov in ("google", "azure", "cartesia"):
                rp = client.post("/api/owner/settings/test-provider", json={"provider": prov})
                self.assertEqual(rp.status_code, 200, rp.text)
                self.assertTrue(rp.json()["ok"])
                self.assertEqual(rp.json()["chars_charged"], 0)
            self.assertEqual(qg.get_quota_status(refresh_remote=False)["providers"]["google"]["used"], 0)
            g_req = next(r for r in probe_reqs if "texttospeech.googleapis.com" in r["url"])
            self.assertNotIn("?key=", g_req["url"])
            self.assertEqual(g_req["headers"].get("X-Goog-Api-Key"), "AIzaVaultGoogleKey_a9f2")
            self.assertLessEqual(len(g_req["json"]["input"]["text"]), 4)

            # Explicit clear_google_key removes vaulted Google key cleanly across BOTH Supabase & R2 mirror
            r_clr = client.put("/api/owner/settings", json={"clear_google_key": True})
            self.assertEqual(r_clr.status_code, 200)
            self.assertEqual(r_clr.json()["secrets"]["google"]["source"], "env")
            self.assertEqual(osv.get_runtime_tts_config(force_refresh=True)["google_api_key"], "env-google-fallback-31c0")
            # Clear R2 from memory & confirm Supabase mirror also has no google_api_key
            r2_mem.pop(osv.OWNER_SETTINGS_R2_KEY, None)
            osv.invalidate_runtime_settings_cache()
            self.assertEqual(osv.get_runtime_tts_config(force_refresh=True)["google_api_key"], "env-google-fallback-31c0")

            # Unsaved candidate_key probe tests pasted key without persisting it & redacts cleanly on error
            probe_reqs.clear()
            unsaved_tok = "".join(("AI", "zaUnsavedProbeKey9911"))
            r_cand = client.post(
                "/api/owner/settings/test-provider",
                json={"provider": "google", "candidate_key": f"  {unsaved_tok}  "},
            )
            self.assertEqual(r_cand.status_code, 200, r_cand.text)
            self.assertTrue(r_cand.json()["ok"])
            self.assertTrue(r_cand.json()["unsaved_probe"])
            self.assertNotIn(unsaved_tok, r_cand.text)
            self.assertEqual(probe_reqs[-1]["headers"].get("X-Goog-Api-Key"), unsaved_tok)
            # Confirm unsaved key did NOT overwrite saved vault/env key
            self.assertEqual(osv.get_runtime_tts_config(force_refresh=True)["google_api_key"], "env-google-fallback-31c0")
            # Rejects masked bullet paste cleanly
            self.assertEqual(
                client.post("/api/owner/settings/test-provider", json={"provider": "google", "candidate_key": "••••9911"}).status_code,
                400,
            )

            # Confirm rate limit on test-provider (<= 10 / min)
            rl._SLIDING_BUCKETS.clear()
            for _ in range(10):
                self.assertEqual(client.post("/api/owner/settings/test-provider", json={"provider": "cartesia"}).status_code, 200)
            r_rl = client.post("/api/owner/settings/test-provider", json={"provider": "cartesia"})
            self.assertEqual(r_rl.status_code, 429)


if __name__ == "__main__":
    unittest.main()
