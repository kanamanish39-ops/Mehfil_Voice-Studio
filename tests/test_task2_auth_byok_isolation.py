import asyncio
import base64
import hashlib
import hmac
import json
import os
import re
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from fastapi.testclient import TestClient


def _b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _generate_rsa_pair_and_jwk(kid: str = "test-kid-1"):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub_nums = private_key.public_key().public_numbers()
    n_bytes = pub_nums.n.to_bytes((pub_nums.n.bit_length() + 7) // 8, "big")
    e_bytes = pub_nums.e.to_bytes((pub_nums.e.bit_length() + 7) // 8, "big")
    jwk = {
        "kty": "RSA",
        "alg": "RS256",
        "use": "sig",
        "kid": kid,
        "n": _b64u(n_bytes),
        "e": _b64u(e_bytes),
    }

    def _sign(claims: dict, *, header_overrides: dict | None = None) -> str:
        hdr = {"alg": "RS256", "kid": kid, "typ": "JWT"}
        if header_overrides:
            hdr.update(header_overrides)
        h_b64 = _b64u(json.dumps(hdr, separators=(",", ":")).encode("utf-8"))
        p_b64 = _b64u(json.dumps(claims, separators=(",", ":")).encode("utf-8"))
        signing_input = f"{h_b64}.{p_b64}".encode("ascii")
        sig = private_key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
        return f"{h_b64}.{p_b64}.{_b64u(sig)}"

    return {"jwks": {"keys": [jwk]}, "jwk": jwk, "sign": _sign}


def _tiny_wav_bytes(dur_ms: int = 240, sr: int = 24000) -> bytes:
    import io
    from pydub.generators import Sine

    seg = Sine(330).to_sine_waveform() if False else None  # pragma: no cover
    from pydub import AudioSegment

    silent = AudioSegment.silent(duration=dur_ms, frame_rate=sr).set_channels(1).set_sample_width(2)
    buf = io.BytesIO()
    silent.export(buf, format="wav")
    return buf.getvalue()


def _tone(dur_ms: int = 280, sr: int = 44100):
    from pydub import AudioSegment

    return AudioSegment.silent(duration=dur_ms, frame_rate=sr).set_channels(1).set_sample_width(2)


class Task2AuthByokIsolationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import main as app_main
        import backend.tts_engine as tts_engine
        import backend.services.user_auth as user_auth
        import backend.services.byok_vault as byok_vault
        import backend.services.credential_resolver as credential_resolver
        import backend.services.studio_favorites as studio_favorites
        import backend.quota_guard as quota_guard

        cls.app_main = app_main
        cls.tts_engine = tts_engine
        cls.user_auth = user_auth
        cls.byok_vault = byok_vault
        cls.cred_res = credential_resolver
        cls.studio_favs = studio_favorites
        cls.quota_guard = quota_guard
        cls.client_id = "1234567890-test.apps.googleusercontent.com"
        cls.session_secret = "super-strong-test-session-secret-0123456789abcdef"
        cls.byok_key_b64 = base64.b64encode(b"B" * 32).decode("ascii")

    def _clear_rate_buckets(self):
        from backend.services.rate_limit import _SLIDING_BUCKETS, _SLIDING_LOCK

        with _SLIDING_LOCK:
            _SLIDING_BUCKETS.clear()

    def _make_jwks_mock(self, jwks_doc: dict):
        class _FakeJwksClient:
            def __init__(self, *a, **kw):
                self.kwargs = kw

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def get(self, url, **kw):
                assert kw.get("follow_redirects") is False or self.kwargs.get("follow_redirects") is False
                return type(
                    "_Resp",
                    (),
                    {
                        "status_code": 200,
                        "headers": {"cache-control": "public, max-age=3600"},
                        "json": lambda s=None: jwks_doc,
                    },
                )()

        return _FakeJwksClient

    def _google_signin(self, client: TestClient, rsa_ctx: dict, *, email: str, sub: str, name: str = "Mehfil User"):
        now = int(time.time())
        claims = {
            "iss": "https://accounts.google.com",
            "aud": self.client_id,
            "sub": sub,
            "email": email,
            "email_verified": True,
            "name": name,
            "picture": "https://example.com/p.png",
            "iat": now - 10,
            "exp": now + 3600,
        }
        tok = rsa_ctx["sign"](claims)
        self.user_auth.invalidate_jwks_cache()
        with patch.object(self.user_auth.httpx, "Client", self._make_jwks_mock(rsa_ctx["jwks"])):
            resp = client.post(
                "/api/auth/google",
                json={"credential": tok},
                headers={"X-Requested-With": "XMLHttpRequest", "Origin": "https://localhost"},
            )
        return resp

    # ------------------------------------------------------------------
    # K1: RS256 Google Sign-In, Strict Claim Checks, Fail-Closed Secret, Dynamic Owner
    # ------------------------------------------------------------------
    def test_01_k1_google_rs256_claims_cookie_hardening_and_fail_closed_secret(self):
        self._clear_rate_buckets()
        rsa_ctx = _generate_rsa_pair_and_jwk("kid-k1")
        now = int(time.time())
        base_env = {
            "GOOGLE_OAUTH_CLIENT_ID": self.client_id,
            "AUTH_SESSION_SECRET": self.session_secret,
            "OWNER_EMAILS": "owner@mehfil.example",
            "VERCEL": "1",
        }
        with patch.dict(os.environ, base_env, clear=False), patch.object(
            self.user_auth.httpx, "Client", self._make_jwks_mock(rsa_ctx["jwks"])
        ):
            client = TestClient(self.app_main.app, base_url="https://localhost")

            # 1) Algorithm swap HS256 must return 401
            self.user_auth.invalidate_jwks_cache()
            h_hs = _b64u(json.dumps({"alg": "HS256", "kid": "kid-k1"}).encode())
            p_hs = _b64u(
                json.dumps(
                    {
                        "iss": "https://accounts.google.com",
                        "aud": self.client_id,
                        "sub": "u1",
                        "email": "attacker@example.com",
                        "email_verified": True,
                        "iat": now - 5,
                        "exp": now + 300,
                    }
                ).encode()
            )
            sig_hs = _b64u(hmac.new(b"x", f"{h_hs}.{p_hs}".encode(), hashlib.sha256).digest())
            r_alg = client.post(
                "/api/auth/google",
                json={"credential": f"{h_hs}.{p_hs}.{sig_hs}"},
                headers={"Origin": "https://localhost"},
            )
            self.assertEqual(r_alg.status_code, 401, r_alg.text)

            # 2) Bad claims (wrong aud, bad iss, expired, future iat, unverified email, string "true") -> 401
            bad_cases = [
                {"aud": "other-client.apps.googleusercontent.com"},
                {"iss": "https://evil.example.com"},
                {"exp": now - 10},
                {"iat": now + 600},
                {"email_verified": False},
                {"email_verified": "true"},
                {"sub": ""},
            ]
            for ov in bad_cases:
                claims = {
                    "iss": "https://accounts.google.com",
                    "aud": self.client_id,
                    "sub": "u_good",
                    "email": "fan@example.com",
                    "email_verified": True,
                    "iat": now - 5,
                    "exp": now + 600,
                    **ov,
                }
                r_bad = client.post(
                    "/api/auth/google",
                    json={"credential": rsa_ctx["sign"](claims)},
                    headers={"Origin": "https://localhost"},
                )
                self.assertEqual(r_bad.status_code, 401, f"Claim {ov} should fail 401: {r_bad.text}")

            # 3) Missing / short AUTH_SESSION_SECRET on VERCEL=1 -> 503 fail closed
            with patch.dict(os.environ, {"AUTH_SESSION_SECRET": "short-secret"}, clear=False):
                claims_ok = {
                    "iss": "https://accounts.google.com",
                    "aud": self.client_id,
                    "sub": "u_good",
                    "email": "fan@example.com",
                    "email_verified": True,
                    "iat": now - 5,
                    "exp": now + 600,
                }
                r_503 = client.post(
                    "/api/auth/google",
                    json={"credential": rsa_ctx["sign"](claims_ok)},
                    headers={"Origin": "https://localhost"},
                )
                self.assertEqual(r_503.status_code, 503, r_503.text)

            # 4) Valid sign-in issues HttpOnly/SameSite=Lax/Secure cookie & recomputes is_owner dynamically
            r_ok = self._google_signin(client, rsa_ctx, email="fan@example.com", sub="sub_fan_1", name="Fan Account")
            self.assertEqual(r_ok.status_code, 200, r_ok.text)
            set_cookie = r_ok.headers.get("set-cookie") or ""
            self.assertIn("mehfil_user_session=", set_cookie)
            self.assertIn("HttpOnly", set_cookie)
            self.assertIn("SameSite=lax", set_cookie)
            self.assertIn("Secure", set_cookie)
            self.assertFalse(r_ok.json()["is_owner"])
            self.assertEqual(r_ok.headers.get("cross-origin-opener-policy"), "same-origin-allow-popups")
            self.assertIn("no-store", (r_ok.headers.get("cache-control") or "").lower())

            me_1 = client.get("/api/auth/me")
            self.assertEqual(me_1.status_code, 200)
            self.assertTrue(me_1.json()["authenticated"])
            self.assertFalse(me_1.json()["is_owner"])
            self.assertIn("Cookie", me_1.headers.get("vary") or "")

            # Dynamic OWNER_EMAILS & OWNER_ALLOWED_INSTAGRAM_IDS recomputation
            with patch.dict(os.environ, {"OWNER_EMAILS": "fan@example.com"}, clear=False):
                me_2 = client.get("/api/auth/me")
                self.assertTrue(me_2.json()["is_owner"])
            me_3 = client.get("/api/auth/me")
            self.assertFalse(me_3.json()["is_owner"])

            with patch.dict(os.environ, {"OWNER_ALLOWED_INSTAGRAM_IDS": "178414009999"}, clear=False):
                ig_owner_sess = {
                    "verified": True,
                    "is_local_fallback": False,
                    "auth_type": "instagram",
                    "profile_id": "owner_prof",
                    "ig_user_id": "178414009999",
                    "ig_username": "owner_ig_handle",
                }
                with patch("backend.routers.publish_oauth._resolve_creator_session", return_value=ig_owner_sess):
                    me_ig = client.get("/api/auth/me")
                    self.assertTrue(me_ig.json()["is_owner"])

            # Forged cookie with is_owner:true rejected cleanly
            forged_payload = _b64u(json.dumps({"uid": "g_sub_fan_1", "email": "owner@mehfil.example", "is_owner": True, "exp": now + 3600}).encode())
            client.cookies.clear()
            client.cookies.set("mehfil_user_session", f"{forged_payload}.{_b64u(b'badmac000000000000000000000000')}")
            me_forged = client.get("/api/auth/me")
            self.assertFalse(me_forged.json()["authenticated"])
            self.assertFalse(me_forged.json()["is_owner"])

    # ------------------------------------------------------------------
    # K3 + K4: AES-256-GCM Vault, AAD Isolation, Key/Region Validation & CSRF/RateLimit
    # ------------------------------------------------------------------
    def test_02_k3_k4_aes_gcm_aad_validation_ssrf_crlf_csrf_and_rate_limits(self):
        self._clear_rate_buckets()
        rsa_ctx = _generate_rsa_pair_and_jwk("kid-k3")
        r2_store: dict[str, bytes] = {}

        def _put_b(data: bytes, *, key: str, content_type: str = "", cache_control: str = "", timeout=None):
            r2_store[key] = bytes(data)
            return {"success": True, "key": key, "storage_provider": "r2"}

        def _get_b(key: str, timeout=None):
            if key not in r2_store:
                raise FileNotFoundError(key)
            return r2_store[key]

        env = {
            "GOOGLE_OAUTH_CLIENT_ID": self.client_id,
            "AUTH_SESSION_SECRET": self.session_secret,
            "BYOK_ENCRYPTION_KEY": self.byok_key_b64,
            "OWNER_EMAILS": "owner@mehfil.example",
            "VERCEL": "1",
        }
        with patch.dict(os.environ, env, clear=False), ExitStack() as stack:
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=True))
            stack.enter_context(patch("backend.services.r2_storage.upload_media_bytes", side_effect=_put_b))
            stack.enter_context(patch("backend.services.r2_storage.download_media_bytes_by_key", side_effect=_get_b))

            # Direct AES-256-GCM ciphertext swap across users & providers must fail closed
            res = self.byok_vault.save_user_byok_key("g_alice", provider="chirp3_hd", api_key="AIzaSyAliceSecretKey12345")
            self.assertTrue(res["r2_persisted"])
            alice_r2_key = self.byok_vault.byok_vault_r2_key("g_alice")
            self.assertIn(alice_r2_key, r2_store)
            raw_vault = r2_store[alice_r2_key].decode("utf-8")
            self.assertNotIn("AIzaSyAliceSecretKey12345", raw_vault)
            parsed = json.loads(raw_vault)
            rec = parsed["providers"]["chirp3_hd"]
            self.assertEqual(rec["v"], 1)
            self.assertTrue(rec.get("ct_b64") and rec.get("nonce_b64"))
            # Cross-user AAD check
            with self.assertRaises(Exception):
                self.byok_vault._decrypt_provider_secret("g_bob", "chirp3_hd", rec)
            # Cross-provider AAD check
            with self.assertRaises(Exception):
                self.byok_vault._decrypt_provider_secret("g_alice", "azure_f0", rec)

            # Missing/short BYOK_ENCRYPTION_KEY fails closed (HTTP 503 via API)
            client = TestClient(self.app_main.app, base_url="https://localhost")
            r_login = self._google_signin(client, rsa_ctx, email="alice@example.com", sub="sub_alice", name="Alice")
            self.assertEqual(r_login.status_code, 200)
            csrf_hdrs = {"X-Requested-With": "XMLHttpRequest", "Origin": "https://localhost"}

            with patch.dict(os.environ, {"BYOK_ENCRYPTION_KEY": "too-short"}, clear=False):
                r_503 = client.post(
                    "/api/byok/keys",
                    json={"provider": "chirp3_hd", "api_key": "AIzaSyAliceSecretKey12345"},
                    headers=csrf_hdrs,
                )
                self.assertEqual(r_503.status_code, 503, r_503.text)

            # CSRF enforcement: missing Origin on non-testclient VERCEL=1, missing X-Requested-With, foreign Origin, or Sec-Fetch-Site: cross-site -> 403
            r_noorigin = client.post(
                "/api/byok/keys",
                json={"provider": "chirp3_hd", "api_key": "AIzaSyAliceSecretKey12345"},
                headers={"X-Requested-With": "XMLHttpRequest", "User-Agent": "Mozilla/5.0", "Host": "mehfilvoicestudio.com"},
            )
            self.assertEqual(r_noorigin.status_code, 403)
            r_nocsrf = client.post(
                "/api/byok/keys",
                json={"provider": "chirp3_hd", "api_key": "AIzaSyAliceSecretKey12345"},
                headers={"Origin": "https://localhost"},
            )
            self.assertEqual(r_nocsrf.status_code, 403)
            r_badorigin = client.post(
                "/api/byok/keys",
                json={"provider": "chirp3_hd", "api_key": "AIzaSyAliceSecretKey12345"},
                headers={"X-Requested-With": "XMLHttpRequest", "Origin": "https://evil.attacker"},
            )
            self.assertEqual(r_badorigin.status_code, 403)
            r_secfetch = client.post(
                "/api/auth/logout",
                headers={"X-Requested-With": "XMLHttpRequest", "Sec-Fetch-Site": "cross-site"},
            )
            self.assertEqual(r_secfetch.status_code, 403)
            r_logout_nocsrf = client.post("/api/auth/logout", headers={"Origin": "https://localhost"})
            self.assertEqual(r_logout_nocsrf.status_code, 403)
            r_fav_nocsrf = client.post(
                "/api/studio/favorites/toggle",
                json={"voice_id": "hi-IN-Chirp3-HD-Charon"},
                headers={"Origin": "https://localhost"},
            )
            self.assertEqual(r_fav_nocsrf.status_code, 403)

            # CRLF, internal spaces, non-ASCII, short key, bad SSRF Azure regions -> 400
            for bad_k in ("AIzaKey\r\nInject: 1", "AIzaKey with spaces 123", "AIzaKeyÜnicode123456", "short"):
                r_badk = client.post(
                    "/api/byok/keys",
                    json={"provider": "chirp3_hd", "api_key": bad_k},
                    headers=csrf_hdrs,
                )
                self.assertEqual(r_badk.status_code, 400, f"Key {bad_k!r} should give 400: {r_badk.text}")

            for bad_reg in ("evil.com#", "centralindia.attacker.com", "invalidregion", ""):
                r_ssrf = client.post(
                    "/api/byok/keys",
                    json={"provider": "azure_f0", "api_key": "AzSecretValidKey1234567", "region": bad_reg},
                    headers=csrf_hdrs,
                )
                self.assertEqual(r_ssrf.status_code, 400, f"Region {bad_reg!r} should give 400: {r_ssrf.text}")

            # Valid save never returns plaintext key
            r_save = client.post(
                "/api/byok/keys",
                json={"provider": "chirp3_hd", "api_key": "AIzaSyAliceSecretKey99999"},
                headers=csrf_hdrs,
            )
            self.assertEqual(r_save.status_code, 200, r_save.text)
            self.assertNotIn("AIzaSyAliceSecretKey99999", r_save.text)
            self.assertTrue(r_save.json()["byok"]["chirp3_hd"]["configured"])
            self.assertEqual(r_save.json()["byok"]["chirp3_hd"]["masked"], "••••9999")

            # $0 Verification call uses X-Goog-Api-Key (zero ?key=), follow_redirects=False, & enforces <=10/min
            captured_calls = []

            class _FakeVerifyHttp:
                def __init__(self, *a, **kw):
                    self.follow = kw.get("follow_redirects")

                async def __aenter__(self):
                    return self

                async def __aexit__(self, *a):
                    return False

                async def get(self, url, params=None, headers=None):
                    captured_calls.append({"url": url, "params": params, "headers": headers, "follow": self.follow})
                    return type("_R", (), {"status_code": 200, "text": "{}"})()

            with patch.object(self.byok_vault.httpx, "AsyncClient", _FakeVerifyHttp):
                for _ in range(10):
                    r_tst = client.post(
                        "/api/byok/test",
                        json={"provider": "chirp3_hd"},
                        headers=csrf_hdrs,
                    )
                    self.assertEqual(r_tst.status_code, 200, r_tst.text)
                    self.assertTrue(r_tst.json()["valid"])
                    self.assertNotIn("AIzaSyAliceSecretKey99999", r_tst.text)
                r_429 = client.post(
                    "/api/byok/test",
                    json={"provider": "chirp3_hd"},
                    headers=csrf_hdrs,
                )
                self.assertEqual(r_429.status_code, 429)

            self.assertEqual(len(captured_calls), 10)
            self.assertFalse(captured_calls[0]["follow"])
            self.assertEqual(captured_calls[0]["headers"].get("X-Goog-Api-Key"), "AIzaSyAliceSecretKey99999")
            self.assertNotIn("key", (captured_calls[0]["params"] or {}))
            self.assertNotIn("?key=", captured_calls[0]["url"])

            # Delete key cleans status
            r_del = client.delete(
                "/api/byok/keys/chirp3_hd",
                headers=csrf_hdrs,
            )
            self.assertEqual(r_del.status_code, 200, r_del.text)
            self.assertFalse(r_del.json()["byok"]["chirp3_hd"]["configured"])

    # ------------------------------------------------------------------
    # K2 + K5 + K6 + K9 + K10: 6 Adversarial Owner-Key Firewall & Isolation Tests
    # ------------------------------------------------------------------
    def test_03_k2_k5_k6_k9_adversarial_firewall_and_cache_isolation(self):
        self._clear_rate_buckets()
        rsa_ctx = _generate_rsa_pair_and_jwk("kid-k2")
        r2_store: dict[str, bytes] = {}
        r2_cache_puts: list[str] = []

        def _put_b(data: bytes, *, key: str, content_type: str = "", cache_control: str = "", timeout=None):
            r2_store[key] = bytes(data)
            r2_cache_puts.append(key)
            return {"success": True, "key": key, "storage_provider": "r2", "public_https_ready": False}

        def _get_b(key: str, timeout=None):
            if key not in r2_store:
                raise FileNotFoundError(key)
            return r2_store[key]

        def _cache_put_b(key: str, data: bytes, content_type: str = "audio/mpeg"):
            r2_store[key] = bytes(data)
            r2_cache_puts.append(key)
            return {"key": key, "storage_provider": "r2", "public_https_ready": False}

        def _cache_put_j(key: str, payload: dict):
            r2_store[key] = json.dumps(payload).encode("utf-8")
            r2_cache_puts.append(key)
            return {"key": key}

        def _cache_get_j(key: str):
            raw = r2_store.get(key)
            return json.loads(raw.decode("utf-8")) if raw else None

        # Adversarial Case 1: Low-level synthesizers fail closed when api_key is omitted even with Owner env keys set!
        with patch.dict(
            os.environ,
            {
                "GOOGLE_CLOUD_TTS_API_KEY": "OWNER_SECRET_G",
                "GOOGLE_TTS_API_KEY": "OWNER_SECRET_G",
                "AZURE_SPEECH_KEY": "OWNER_SECRET_AZ",
                "CARTESIA_API_KEY": "OWNER_SECRET_CART",
            },
            clear=False,
        ), patch("backend.services.owner_settings_vault.get_runtime_tts_config", return_value={
            "google_api_key": "OWNER_SECRET_G",
            "azure_speech_key": "OWNER_SECRET_AZ",
            "azure_speech_region": "centralindia",
            "cartesia_api_key": "OWNER_SECRET_CART",
        }):
            with self.assertRaises((ValueError, self.tts_engine.CloudProviderFailover)):
                asyncio.run(self.tts_engine.synthesize_google_chirp3_hd(text="दिल की बात", voice_id="hi-IN-Chirp3-HD-Charon", api_key=None))
            with self.assertRaises((ValueError, self.tts_engine.CloudProviderFailover)):
                asyncio.run(self.tts_engine.synthesize_azure_f0(text="दिल की बात", voice_id="hi-IN-ArjunNeural", rate_str="0%", pitch_str="0%", api_key=None))
            with self.assertRaises((ValueError, self.tts_engine.CloudProviderFailover)):
                asyncio.run(self.tts_engine.synthesize_phrase_azure_tts(text="दिल की बात", voice="hi-IN-ArjunNeural", api_key=None))
            import backend.cartesia_trainer as ct
            with self.assertRaises((ValueError, self.tts_engine.CloudProviderFailover)):
                asyncio.run(ct.synthesize_cartesia_trainer_word("ख़ामोशी", locale="hi-IN", api_key=None))

            # Verify scrub_secrets strips raw and URL-encoded keys cleanly
            raw_err = "Upstream failed with key OWNER_SECRET_G and enc=OWNER%2FSECRET%2BA"
            scrubbed = self.cred_res.scrub_secrets(raw_err, ["OWNER_SECRET_G", "OWNER/SECRET+A"])
            self.assertNotIn("OWNER_SECRET_G", scrubbed)
            self.assertNotIn("OWNER/SECRET+A", scrubbed)
            self.assertNotIn("OWNER%2FSECRET%2BA", scrubbed)

        google_headers_seen: list[str] = []
        azure_headers_seen: list[str] = []
        wav_bytes = _tiny_wav_bytes(320, 24000)

        class _CloudCaptureHttp:
            def __init__(self, *a, **kw):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def post(self, url, headers=None, json=None, content=None, **kw):
                if "texttospeech.googleapis.com" in url:
                    google_headers_seen.append(str((headers or {}).get("X-Goog-Api-Key") or ""))
                    return type(
                        "_GR",
                        (),
                        {
                            "status_code": 200,
                            "json": lambda s=None: {"audioContent": base64.b64encode(wav_bytes).decode("ascii")},
                            "text": "OK",
                        },
                    )()
                if "tts.speech.microsoft.com" in url:
                    azure_headers_seen.append(str((headers or {}).get("Ocp-Apim-Subscription-Key") or ""))
                    return type("_AR", (), {"status_code": 200, "content": wav_bytes, "text": "OK"})()
                if "api.cartesia.ai" in url:
                    return type("_CR", (), {"status_code": 200, "content": wav_bytes, "text": "OK"})()
                raise AssertionError(f"Unexpected outbound URL: {url}")

        env = {
            "GOOGLE_OAUTH_CLIENT_ID": self.client_id,
            "AUTH_SESSION_SECRET": self.session_secret,
            "BYOK_ENCRYPTION_KEY": self.byok_key_b64,
            "OWNER_EMAILS": "owner@mehfil.example",
            "GOOGLE_TTS_API_KEY": "OWNER_SECRET_G",
            "AZURE_SPEECH_KEY": "OWNER_SECRET_AZ",
            "CARTESIA_API_KEY": "OWNER_SECRET_CART",
            "VERCEL": "1",
        }
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, env, clear=False), ExitStack() as stack:
            out_dir = Path(td) / "out"
            exp_dir = Path(td) / "exp"
            out_dir.mkdir()
            exp_dir.mkdir()
            self.quota_guard.reset_memory_quota_cache()
            stack.enter_context(patch.object(self.quota_guard, "DATA_DIR", Path(td)))
            stack.enter_context(patch.object(self.app_main, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.tts_engine, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.app_main, "EXPORTS_DIR", exp_dir))
            stack.enter_context(patch.object(self.studio_favs, "DATA_DIR", Path(td)))
            stack.enter_context(patch.object(self.studio_favs, "_FAV_LOCAL_PATH", Path(td) / "owner_fav.json"))
            stack.enter_context(patch("backend.services.owner_settings_vault.get_runtime_tts_config", return_value={
                "google_api_key": "OWNER_SECRET_G",
                "azure_speech_key": "OWNER_SECRET_AZ",
                "azure_speech_region": "centralindia",
                "cartesia_api_key": "OWNER_SECRET_CART",
            }))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=True))
            stack.enter_context(patch("backend.services.r2_storage.upload_media_bytes", side_effect=_put_b))
            stack.enter_context(patch("backend.services.r2_storage.download_media_bytes_by_key", side_effect=_get_b))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_get_bytes", side_effect=lambda k: r2_store.get(k)))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_put_bytes", side_effect=_cache_put_b))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_get_json", side_effect=_cache_get_j))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_put_json", side_effect=_cache_put_j))
            stack.enter_context(patch.object(self.app_main, "_get_caller_merged_lexicon_sync", return_value=[]))
            stack.enter_context(patch.object(self.app_main, "_get_caller_custom_voices_sync", return_value=[]))
            stack.enter_context(patch("httpx.AsyncClient", _CloudCaptureHttp))
            stack.enter_context(patch.object(self.tts_engine.httpx, "AsyncClient", _CloudCaptureHttp))
            quota_spy = stack.enter_context(patch("backend.quota_guard.record_usage", return_value=10))
            pacing_spy = stack.enter_context(patch("backend.pacing_presets.record_auto_studio_cadence", return_value=None))

            c_owner = TestClient(self.app_main.app, base_url="https://localhost")
            c_user_a = TestClient(self.app_main.app, base_url="https://localhost")
            c_user_b = TestClient(self.app_main.app, base_url="https://localhost")
            c_nokey = TestClient(self.app_main.app, base_url="https://localhost")
            csrf_hdrs = {"X-Requested-With": "XMLHttpRequest", "Origin": "https://localhost"}

            self.assertEqual(self._google_signin(c_owner, rsa_ctx, email="owner@mehfil.example", sub="sub_owner", name="Owner").status_code, 200)
            self.assertEqual(self._google_signin(c_user_a, rsa_ctx, email="alice@example.com", sub="sub_alice", name="Alice").status_code, 200)
            self.assertEqual(self._google_signin(c_user_b, rsa_ctx, email="bob@example.com", sub="sub_bob", name="Bob").status_code, 200)
            self.assertEqual(self._google_signin(c_nokey, rsa_ctx, email="nokey@example.com", sub="sub_nokey", name="NoKey").status_code, 200)

            # Adversarial Case 2: Signed-in keyless non-owner blocked (403) on Auto / Chirp / Azure & 0 Owner key use
            for bad_payload in (
                {"script": "ख़ामोशी की शाम", "engine_mode": "auto"},
                {"script": "ख़ामोशी की शाम", "engine_override": "chirp3_hd"},
                {"script": "ख़ामोशी की शाम", "engine": "azure-f0"},
                {"script": "ख़ामोशी की शाम", "studio_voice_id": "hi-IN-Chirp3-HD-Charon"},
            ):
                r403 = c_nokey.post("/api/recite", json=bad_payload, headers=csrf_hdrs)
                self.assertEqual(r403.status_code, 403, f"Keyless user must get 403 for {bad_payload}: {r403.text}")
            self.assertEqual(google_headers_seen, [])
            self.assertEqual(azure_headers_seen, [])

            # Adversarial Case 3: Partial BYOK (Azure ONLY) blocked from forcing Chirp 3: HD
            r_az_save = c_user_a.post(
                "/api/byok/keys",
                json={"provider": "azure_f0", "api_key": "UserA_Azure_Secret_1234", "region": "centralindia"},
                headers=csrf_hdrs,
            )
            self.assertEqual(r_az_save.status_code, 200, r_az_save.text)
            sv_a = c_user_a.get("/api/studio/voices").json()
            self.assertFalse(sv_a["chirp_available"])
            self.assertTrue(sv_a["azure_available"])
            self.assertTrue(sv_a["can_use_auto_mode"])
            self.assertEqual(sv_a["key_source"], "user_byok")

            r_elev = c_user_a.post(
                "/api/recite",
                json={"script": "ख़ामोशी की शाम", "engine_mode": "auto", "engine_override": "chirp3_hd"},
                headers=csrf_hdrs,
            )
            self.assertEqual(r_elev.status_code, 403, r_elev.text)
            self.assertEqual(google_headers_seen, [])

            # Auto with Smart Auto when Alice has ONLY Azure uses UserA_Azure_Secret_1234 cleanly
            r_a_az = c_user_a.post(
                "/api/recite",
                json={"script": "ख़ामोशी की शाम", "engine_mode": "auto", "studio_voice_id": "smart_auto", "soundscape_id": "none", "add_ambient": False},
                headers=csrf_hdrs,
            )
            self.assertEqual(r_a_az.status_code, 200, r_a_az.text)
            self.assertEqual(azure_headers_seen[-1], "UserA_Azure_Secret_1234")
            self.assertEqual(r_a_az.json()["key_source"], "user_byok")
            # K6: Zero Inspector fields & 0 Owner quota / learning writes!
            self.assertNotIn("spoken_text_sent", r_a_az.json())
            self.assertNotIn("overrides_applied", r_a_az.json())
            self.assertNotIn("skill_bank_stats", r_a_az.json())
            self.assertNotIn("quota_snapshot", r_a_az.json())
            self.assertEqual(quota_spy.call_count, 0)
            self.assertEqual(pacing_spy.call_count, 0)

            # Adversarial Case 4: Non-owner BYOK STILL gets 403 on Owner-only endpoints + localhost non-elevation + zero global overlay promotion
            with patch.dict(os.environ, {"VERCEL": ""}, clear=False):
                for ep, body in (
                    ("/api/trainer/cartesia-word", {"text": "ख़ामोशी"}),
                    ("/api/trainer/test-live", {"word": "ख़ामोशी", "respelling": "ख़ा मोशी", "provider": "edge-tts"}),
                    ("/api/dictionary/save", {"word": "ख़ामोशी", "spoken_hi": "ख़ा मोशी"}),
                    ("/api/dictionary/suggest-tweaks", {"word": "ख़ामोशी", "locale": "hi-IN"}),
                    ("/api/dictionary/listen", {"word": "ख़ामोशी", "draft_spoken": "ख़ा मोशी", "bypass_cache": True}),
                ):
                    r_blk = c_user_a.post(ep, json=body, headers=csrf_hdrs)
                    self.assertEqual(r_blk.status_code, 403, f"Expected 403 on {ep} for non-owner: {r_blk.text}")
                self.assertEqual(c_user_a.get("/api/owner/settings").status_code, 403)
                r_rw = c_user_a.post(
                    "/api/rewrite/apply",
                    json={"word": "ख़ामोशी", "display_word": "ख़ामोशी", "script": "hi", "spoken_hi": "ख़ा मोशी", "promote_global": True},
                    headers=csrf_hdrs,
                )
                self.assertIn(r_rw.status_code, (200, 403), r_rw.text)
                self.assertNotIn("dict/custom/owner_overlay.json", r2_store)

            # Owner via Google Sign-In ALLOWED on Cartesia + Inspector present
            r_cart_owner = c_owner.post("/api/trainer/cartesia-word", json={"text": "ख़ामोशी"}, headers=csrf_hdrs)
            self.assertNotEqual(r_cart_owner.status_code, 403)

            # Per-user Favorites isolated in users/<uid_hash>/favorite_voices.json
            r_fav_a = c_user_a.post(
                "/api/studio/favorites/toggle",
                json={"voice_id": "hi-IN-ArjunNeural"},
                headers=csrf_hdrs,
            )
            self.assertEqual(r_fav_a.status_code, 200, r_fav_a.text)
            self.assertNotIn("studio/owner_favorite_voices.json", r2_store)
            self.assertEqual(c_user_b.get("/api/studio/voices").json()["favorite_voices"], [])

            # Adversarial Case 5: Owner vs Alice vs Bob R2 Audio Cache Isolation!
            r2_cache_puts.clear()
            google_headers_seen.clear()
            self.assertEqual(
                c_user_a.post(
                    "/api/byok/keys",
                    json={"provider": "chirp3_hd", "api_key": "UserA_Google_Secret_AAA1"},
                    headers=csrf_hdrs,
                ).status_code,
                200,
            )
            self.assertEqual(
                c_user_b.post(
                    "/api/byok/keys",
                    json={"provider": "chirp3_hd", "api_key": "UserB_Google_Secret_BBB2"},
                    headers=csrf_hdrs,
                ).status_code,
                200,
            )

            poem_req = {
                "script": "चुप रहने में ही सुकून मिला",
                "engine_mode": "auto",
                "studio_voice_id": "hi-IN-Chirp3-HD-Charon",
                "soundscape_id": "none",
                "add_ambient": False,
            }
            # Owner caches first -> uses OWNER_SECRET_G and writes Owner namespace
            r_own = c_owner.post("/api/recite", json=poem_req, headers=csrf_hdrs)
            self.assertEqual(r_own.status_code, 200, r_own.text)
            self.assertEqual(google_headers_seen[-1], "OWNER_SECRET_G")
            self.assertIn("spoken_text_sent", r_own.json())
            quota_after_owner = quota_spy.call_count

            # Alice must MISS Owner cache and call Google with UserA_Google_Secret_AAA1
            r_a1 = c_user_a.post("/api/recite", json=poem_req, headers=csrf_hdrs)
            self.assertEqual(r_a1.status_code, 200, r_a1.text)
            self.assertFalse(r_a1.json()["cache_hit"])
            self.assertEqual(google_headers_seen[-1], "UserA_Google_Secret_AAA1")
            self.assertEqual(quota_spy.call_count, quota_after_owner)  # 0 Owner debit!

            # Alice replay hits Alice's own R2 namespace (0 cloud calls!)
            calls_before_replay = len(google_headers_seen)
            r_a2 = c_user_a.post("/api/recite", json=poem_req, headers=csrf_hdrs)
            self.assertEqual(r_a2.status_code, 200)
            self.assertTrue(r_a2.json()["cache_hit"])
            self.assertEqual(len(google_headers_seen), calls_before_replay)

            # Bob must MISS BOTH Owner & Alice caches and call Google with UserB_Google_Secret_BBB2
            r_b1 = c_user_b.post("/api/recite", json=poem_req, headers=csrf_hdrs)
            self.assertEqual(r_b1.status_code, 200, r_b1.text)
            self.assertFalse(r_b1.json()["cache_hit"])
            self.assertEqual(google_headers_seen[-1], "UserB_Google_Secret_BBB2")
            self.assertEqual(quota_spy.call_count, quota_after_owner)

            alice_uid_hash = hashlib.sha256(b"google:sub_alice").hexdigest()
            bob_uid_hash = hashlib.sha256(b"google:sub_bob").hexdigest()
            self.assertTrue(any(f"user_{alice_uid_hash}" in k for k in r2_cache_puts))
            self.assertTrue(any(f"user_{bob_uid_hash}" in k for k in r2_cache_puts))

            # Logout clears cookie + auth status cleanly
            r_out = c_user_a.post("/api/auth/logout", headers=csrf_hdrs)
            self.assertEqual(r_out.status_code, 200)
            self.assertFalse(c_user_a.get("/api/auth/me").json()["authenticated"])

    # ------------------------------------------------------------------
    # K7 + K8 + K9: Static HTML/JS Integrity, 0 Duplicate IDs, 0 `?key=`, Safe DOM
    # ------------------------------------------------------------------
    def test_04_k7_k8_k9_frontend_contracts_and_no_key_urls(self):
        html_text = (ROOT_DIR / "static" / "index.html").read_text(encoding="utf-8")
        publish_js = (ROOT_DIR / "static" / "publish_ui.js").read_text(encoding="utf-8")
        app_js = (ROOT_DIR / "static" / "app.js").read_text(encoding="utf-8")

        seen_ids: set[str] = set()
        attrs_by_id: dict[str, dict[str, str]] = {}
        dups: list[str] = []
        audio_video_missing_playsinline: list[str] = []

        class _HtmlAudit(HTMLParser):
            def handle_starttag(self, tag, attrs):
                d = dict(attrs)
                el_id = d.get("id")
                if el_id:
                    if el_id in seen_ids:
                        dups.append(el_id)
                    seen_ids.add(el_id)
                    attrs_by_id[el_id] = d
                if tag in ("audio", "video") and "playsinline" not in d:
                    audio_video_missing_playsinline.append(el_id or tag)

        _HtmlAudit().feed(html_text)
        self.assertEqual(dups, [], f"Duplicate HTML IDs: {dups}")
        self.assertEqual(audio_video_missing_playsinline, [])

        for req_id in (
            "userAccountBar",
            "googleSignInBtn",
            "userBadge",
            "openByokVaultBtn",
            "userSignOutBtn",
            "autoModeUnlockBanner",
            "byokVaultDialog",
            "byokGoogleKeyInput",
            "byokAzureKeyInput",
            "byokAzureRegionSelect",
            "byokVaultStatusMsg",
        ):
            self.assertIn(req_id, seen_ids, f"Missing UI element #{req_id}")

        # Verify password inputs and autocomplete="off"
        self.assertEqual(attrs_by_id["byokGoogleKeyInput"].get("type"), "password")
        self.assertEqual(attrs_by_id["byokGoogleKeyInput"].get("autocomplete"), "off")
        self.assertEqual(attrs_by_id["byokAzureKeyInput"].get("type"), "password")
        self.assertEqual(attrs_by_id["byokAzureKeyInput"].get("autocomplete"), "off")
        self.assertIn("https://accounts.google.com/gsi/client", publish_js)
        self.assertIn('"_clearByokDialogInputs"'.strip('"'), publish_js)
        self.assertIn("X-Requested-With", publish_js)
        self.assertIn("X-Requested-With", app_js)

        # Ensure zero `?key=` URL query strings anywhere in Python or JS source
        for p in list((ROOT_DIR / "backend").rglob("*.py")) + [ROOT_DIR / "main.py"] + list((ROOT_DIR / "static").glob("*.js")):
            txt = p.read_text(encoding="utf-8", errors="ignore")
            for lineno, line_txt in enumerate(txt.splitlines(), 1):
                if "?key=" in line_txt and "never" not in line_txt.lower():
                    self.fail(f"Found forbidden ?key= URL in {p}:{lineno}: {line_txt.strip()}")

    def test_05_google_owner_auto_mode_unlock_no_store_and_4state_banner(self):
        """Phase 1-3: Google-signed-in Owner with GOOGLE_TTS_API_KEY unlocks Auto mode without BYOK; zero-key Owner gets State 2; banner CSS [hidden] enforced."""
        import backend.services.owner_settings_vault as osv

        self._clear_rate_buckets()
        rsa_ctx = _generate_rsa_pair_and_jwk("kid-owner-unlock")
        wav_bytes = _tiny_wav_bytes(320, 24000)
        google_keys_used: list[str] = []

        class _OwnerAutoHttp:
            def __init__(self, *a, **kw):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def post(self, url, headers=None, json=None, content=None, **kw):
                if "texttospeech.googleapis.com" in url:
                    google_keys_used.append(str((headers or {}).get("X-Goog-Api-Key") or ""))
                    return type(
                        "_GR",
                        (),
                        {
                            "status_code": 200,
                            "json": lambda s=None: {"audioContent": base64.b64encode(wav_bytes).decode("ascii")},
                            "text": "OK",
                        },
                    )()
                raise AssertionError(f"Unexpected URL: {url}")

        base_env = {
            "GOOGLE_OAUTH_CLIENT_ID": self.client_id,
            "AUTH_SESSION_SECRET": self.session_secret,
            "BYOK_ENCRYPTION_KEY": self.byok_key_b64,
            "OWNER_EMAILS": "owner@mehfil.example",
            "GOOGLE_TTS_API_KEY": "OWNER_GOOGLE_KEY_9911",
            "GOOGLE_CLOUD_TTS_API_KEY": "",
            "AZURE_SPEECH_KEY": "",
            "CARTESIA_API_KEY": "",
            "VERCEL": "1",
        }
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, base_env, clear=False), ExitStack() as stack:
            out_dir = Path(td) / "out"
            out_dir.mkdir()
            self.quota_guard.reset_memory_quota_cache()
            osv.invalidate_runtime_settings_cache()
            stack.enter_context(patch.object(osv, "_LOCAL_VAULT_PATH", Path(td) / "owner_vault_empty.json"))
            stack.enter_context(patch.object(self.quota_guard, "DATA_DIR", Path(td)))
            stack.enter_context(patch.object(self.app_main, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.tts_engine, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(self.studio_favs, "_FAV_LOCAL_PATH", Path(td) / "owner_fav.json"))
            stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_storage.is_r2_configured", return_value=False))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_get_bytes", return_value=None))
            stack.enter_context(patch("backend.services.r2_audio_cache.r2_cache_put_bytes", return_value={"key": "k"}))
            stack.enter_context(patch.object(self.app_main, "_get_caller_merged_lexicon_sync", return_value=[]))
            stack.enter_context(patch.object(self.app_main, "_get_caller_custom_voices_sync", return_value=[]))
            stack.enter_context(patch("httpx.AsyncClient", _OwnerAutoHttp))
            stack.enter_context(patch.object(self.tts_engine.httpx, "AsyncClient", _OwnerAutoHttp))
            stack.enter_context(patch("backend.quota_guard.record_usage", return_value=10))
            stack.enter_context(patch("backend.pacing_presets.record_auto_studio_cadence", return_value=None))

            c_owner = TestClient(self.app_main.app, base_url="https://localhost")
            c_member = TestClient(self.app_main.app, base_url="https://localhost")
            csrf_hdrs = {"X-Requested-With": "XMLHttpRequest", "Origin": "https://localhost"}

            self.assertEqual(self._google_signin(c_owner, rsa_ctx, email="owner@mehfil.example", sub="sub_owner_u1", name="Owner").status_code, 200)
            self.assertEqual(self._google_signin(c_member, rsa_ctx, email="member@example.com", sub="sub_mem_u1", name="Member").status_code, 200)

            r_me = c_owner.get("/api/auth/me").json()
            self.assertTrue(r_me["authenticated"])
            self.assertTrue(r_me["is_owner"])
            self.assertEqual(r_me["auth_source"], "google")
            self.assertFalse(r_me["byok_configured"])

            # Owner with GOOGLE_TTS_API_KEY unlocks Auto without any BYOK keys & sends no-store + Vary: Cookie
            r_sv = c_owner.get("/api/studio/voices")
            self.assertEqual(r_sv.status_code, 200, r_sv.text)
            self.assertIn("no-store", r_sv.headers.get("cache-control", "").lower())
            self.assertIn("cookie", r_sv.headers.get("vary", "").lower())
            sv_body = r_sv.json()
            self.assertTrue(sv_body["can_use_auto_mode"])
            self.assertTrue(sv_body["chirp_available"])
            self.assertTrue(sv_body["is_owner"])
            self.assertTrue(sv_body["authenticated"])
            self.assertEqual(sv_body["key_source"], "owner")

            # Auto recitation works cleanly using GOOGLE_TTS_API_KEY without BYOK
            r_rec = c_owner.post(
                "/api/recite",
                json={"script": "ख़ामोशी की बात", "engine_mode": "auto", "soundscape_id": "none", "add_ambient": False},
                headers=csrf_hdrs,
            )
            self.assertEqual(r_rec.status_code, 200, r_rec.text)
            self.assertEqual(google_keys_used[-1], "OWNER_GOOGLE_KEY_9911")

            # Non-owner member still blocked from Auto/Owner env keys
            sv_mem = c_member.get("/api/studio/voices").json()
            self.assertFalse(sv_mem["can_use_auto_mode"])
            self.assertFalse(sv_mem["is_owner"])
            self.assertEqual(sv_mem["key_source"], "none")
            self.assertEqual(
                c_member.post("/api/recite", json={"script": "दिल की बात", "engine_mode": "auto"}, headers=csrf_hdrs).status_code,
                403,
            )

            # Owner with 0 cloud keys configured gets can_use_auto_mode=False, is_owner=True (State 2)
            with patch.dict(os.environ, {"GOOGLE_TTS_API_KEY": "", "GOOGLE_CLOUD_TTS_API_KEY": "", "AZURE_SPEECH_KEY": ""}, clear=False):
                osv.invalidate_runtime_settings_cache()
                sv_zero = c_owner.get("/api/studio/voices").json()
                self.assertTrue(sv_zero["is_owner"])
                self.assertTrue(sv_zero["authenticated"])
                self.assertFalse(sv_zero["can_use_auto_mode"])
                self.assertFalse(sv_zero["chirp_available"])
                self.assertEqual(sv_zero["key_source"], "none")

        # Static CSS/HTML/JS assertions for [hidden] & 4-state unlock banner
        css_text = (ROOT_DIR / "static" / "style.css").read_text(encoding="utf-8")
        html_text = (ROOT_DIR / "static" / "index.html").read_text(encoding="utf-8")
        app_js = (ROOT_DIR / "static" / "app.js").read_text(encoding="utf-8")

        self.assertIn("#autoModeUnlockBanner[hidden]", css_text)
        self.assertIn(".byok-unlock-banner[hidden]", css_text)
        self.assertIn(".auto-unlock-banner[hidden]", css_text)
        self.assertIn("Owner signed in — add GOOGLE_TTS_API_KEY or AZURE_SPEECH_KEY", app_js)
        self.assertIn("Signed in — add your free Google Chirp 3: HD or Azure F0 key", app_js)
        self.assertIn("_setUnlockVisible(unlockSignInBtn, false)", app_js)
        self.assertIn('cache: "no-store"', app_js)
        self.assertRegex(html_text, r'<div[^>]+id="autoModeUnlockBanner"[^>]+hidden')
        self.assertRegex(html_text, r'<button[^>]+id="autoUnlockSignInBtn"[^>]+hidden')

    def test_12_google_owner_unified_routes_and_phase1_frontend_contracts(self):
        """
        Phase 1 (BUG-01..BUG-04):
        1. Google-signed-in Owner (zero IG cookie) is authorized on all Owner routes
           and receives clean 409 JSON (never 500/KeyError) on unlinked Facebook publish.
        2. Non-Owner Google -> 403; Anonymous -> 401 (including DELETE /api/jay/teach-word).
        3. Frontend storage guards, CSS var(--*) utilities, and .hidden cascade exist without global override.
        """
        import base64
        import io
        from PIL import Image

        self._clear_rate_buckets()
        rsa_ctx = _generate_rsa_pair_and_jwk("kid-p1-owner")
        img_buf = io.BytesIO()
        Image.new("RGB", (64, 64), (120, 60, 40)).save(img_buf, format="PNG")
        tiny_png_b64 = "data:image/png;base64," + base64.b64encode(img_buf.getvalue()).decode("ascii")

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            fake_store = td_path / "saas_store.json"
            fake_jay = MagicMock()
            fake_jay.remove_taught_word.return_value = True
            fake_jay.get_profile.return_value = {"taught_words": {}}
            fake_jay.reset.return_value = {"taught_words": {}}

            env = {
                "GOOGLE_OAUTH_CLIENT_ID": self.client_id,
                "AUTH_SESSION_SECRET": self.session_secret,
                "OWNER_EMAILS": "owner@mehfil.example",
                "OWNER_ALLOWED_INSTAGRAM_IDS": "mehfilvoicestudio",
                "TOKEN_ENCRYPTION_KEY": "a" * 64,
                "R2_PUBLIC_URL": "https://media.mehfilvoicestudio.com",
                "VERCEL": "1",
                "VERCEL_REGION": "bom1",
                "BYOK_VAULT_LOCAL_DIR": td,
            }
            with ExitStack() as stack:
                stack.enter_context(patch.dict(os.environ, env, clear=False))
                stack.enter_context(patch.object(self.user_auth.httpx, "Client", self._make_jwks_mock(rsa_ctx["jwks"])))
                stack.enter_context(patch("backend.services.supabase_service._LOCAL_STORE_PATH", fake_store))
                stack.enter_context(patch("backend.services.supabase_service.is_supabase_configured", return_value=False))
                stack.enter_context(patch.object(self.app_main, "jay_instance", fake_jay))
                stack.enter_context(
                    patch.object(
                        self.app_main,
                        "refresh_voices_cache",
                        new=AsyncMock(return_value={"total_count": 21, "last_updated": "2026-12-29", "voices": []}),
                    )
                )
                stack.enter_context(
                    patch("backend.quota_guard.get_quota_status", return_value={"configured": True, "engines": {}})
                )
                stack.enter_context(
                    patch(
                        "backend.services.rewrite_dictionary.get_owner_dictionary_status",
                        return_value={"ok": True, "owner_count": 0},
                    )
                )
                stack.enter_context(
                    patch(
                        "backend.services.rewrite_dictionary.ingest_owner_custom_dictionary",
                        return_value={"ok": True, "imported": 1},
                    )
                )
                from backend.services.r2_storage import opaque_user_hash

                owner_r2_dir = opaque_user_hash("google:sub_owner_all")
                staged_card_url = f"https://media.mehfilvoicestudio.com/users/{owner_r2_dir}/card.jpg"
                stack.enter_context(
                    patch(
                        "backend.services.r2_storage.upload_media_bytes",
                        return_value={"url": staged_card_url, "key": f"users/{owner_r2_dir}/card.jpg", "provider": "r2"},
                    )
                )

                c_anon = TestClient(self.app_main.app, base_url="https://localhost")
                c_member = TestClient(self.app_main.app, base_url="https://localhost")
                c_owner = TestClient(self.app_main.app, base_url="https://localhost")
                csrf_hdrs = {"Origin": "https://localhost"}

                self.assertEqual(
                    self._google_signin(c_owner, rsa_ctx, email="owner@mehfil.example", sub="sub_owner_all", name="Owner").status_code,
                    200,
                )
                self.assertEqual(
                    self._google_signin(c_member, rsa_ctx, email="member@example.com", sub="sub_member_all", name="Member").status_code,
                    200,
                )

                # Verify /api/auth/me exposes whatsapp.authorized=True for Google Owner
                me_owner = c_owner.get("/api/auth/me").json()
                self.assertTrue(me_owner["is_owner"])
                self.assertTrue(me_owner["saas"]["whatsapp"]["authorized"])
                me_member = c_member.get("/api/auth/me").json()
                self.assertFalse(me_member["is_owner"])
                self.assertFalse(me_member["saas"]["whatsapp"]["authorized"])

                owner_route_calls = [
                    ("POST", "/api/voices/refresh", {}),
                    ("GET", "/api/tts/quota-status", None),
                    ("GET", "/api/owner/dictionary/status", None),
                    ("POST", "/api/owner/dictionary/upload", {"entries": []}),
                    ("DELETE", "/api/jay/teach-word?word=test", None),
                    ("POST", "/api/jay/reset", {}),
                    ("POST", "/api/r2/upload", {"frame_data_url": tiny_png_b64, "aspect_ratio": "1:1"}),
                    ("POST", "/api/r2/stage", {"frame_data_url": tiny_png_b64, "aspect_ratio": "9:16"}),
                    ("GET", "/api/whatsapp/status", None),
                    (
                        "POST",
                        "/api/whatsapp/publish",
                        {"broadcastFormat": "status_image_text", "imageUrl": staged_card_url, "statusText": "Test"},
                    ),
                    ("GET", "/api/facebook/status", None),
                    ("POST", "/api/facebook/publish", {"media_type": "PHOTO", "mediaUrl": staged_card_url}),
                ]

                # Anonymous rejected with 401 (including DELETE /api/jay/teach-word without query)
                self.assertEqual(c_anon.delete("/api/jay/teach-word", headers=csrf_hdrs).status_code, 401)
                for method, path, payload in owner_route_calls:
                    r_a = c_anon.request(method, path, json=payload, headers=csrf_hdrs)
                    self.assertEqual(r_a.status_code, 401, f"Anon {method} {path} -> {r_a.status_code}")

                # Non-owner Google rejected with 403
                for method, path, payload in owner_route_calls:
                    r_m = c_member.request(method, path, json=payload, headers=csrf_hdrs)
                    self.assertEqual(r_m.status_code, 403, f"Member {method} {path} -> {r_m.status_code}")

                # Webhook content rejects non-owner Google with 401/503 when secret missing & accepts Google Owner
                self.assertIn(c_member.get("/api/webhook/content").status_code, (401, 503))

                # Google Owner authorized across all 12+ routes + clean 409 on unlinked Facebook publish
                for method, path, payload in owner_route_calls[:-1]:
                    r_o = c_owner.request(method, path, json=payload, headers=csrf_hdrs)
                    self.assertEqual(r_o.status_code, 200, f"Owner {method} {path} -> {r_o.status_code}: {r_o.text}")

                r_fb_pub = c_owner.post(
                    "/api/facebook/publish",
                    json={"media_type": "PHOTO", "mediaUrl": staged_card_url},
                    headers=csrf_hdrs,
                )
                self.assertEqual(r_fb_pub.status_code, 409, r_fb_pub.text)
                self.assertEqual(r_fb_pub.json().get("code"), "FACEBOOK_NOT_CONNECTED")

                r_wh = c_owner.get("/api/webhook/content")
                self.assertEqual(r_wh.status_code, 200, r_wh.text)
                self.assertGreaterEqual(r_wh.json().get("count", 0), 1)

        # Static Phase 1 checks (CSS var utilities, targeted .hidden rules, blocked storage helpers)
        css_text = (ROOT_DIR / "static" / "style.css").read_text(encoding="utf-8")
        self.assertIn(r".bg-\[var\(--accent-solid\)\]", css_text)
        self.assertIn(r".hover\:bg-\[var\(--accent-solid-hover\)\]:hover", css_text)
        self.assertIn(".main-poem-overrides-strip.hidden", css_text)
        self.assertIn(".insta-filmstrip-row.hidden", css_text)
        self.assertNotRegex(css_text, r"(?m)^\s*\.hidden\s*\{\s*display\s*:\s*none\s*!important")
        for js_name in ("app.js", "pwa.js", "editor_keyboard_ime.js", "pronunciation_trainer.js", "publish_ui.js"):
            js_src = (ROOT_DIR / "static" / js_name).read_text(encoding="utf-8")
            self.assertIn("function safeStorageGet(", js_src, f"Missing safeStorageGet in {js_name}")

    def test_13_phase2_webhook_query_rejection_caption_limit_local_media_auth_and_ipv4(self):
        """
        Phase 2 (BUG-08, BUG-09, BUG-10):
        - Reject ?token= / ?secret= on /api/webhook/content while accepting header Bearer secret.
        - Enforce IP rate limit on /api/content/generate-caption (429).
        - Enforce capability token (`rt`) or matching owner session on local OUTPUT_STATIC_DIR media.
        - Scope socket.getaddrinfo IPv4 monkeypatch out of Vercel serverless non-Windows runtimes unless forced.
        """
        import ast
        import importlib
        import socket
        import urllib.parse

        self._clear_rate_buckets()
        rsa_ctx = _generate_rsa_pair_and_jwk("kid-p2-sec")
        env = {
            "GOOGLE_OAUTH_CLIENT_ID": self.client_id,
            "AUTH_SESSION_SECRET": self.session_secret,
            "TOKEN_ENCRYPTION_KEY": "b" * 64,
            "WEBSITE_WEBHOOK_SECRET": "header-only-webhook-secret-99",
            "VERCEL": "1",
        }
        with patch.dict(os.environ, env, clear=False), patch.object(
            self.user_auth.httpx, "Client", self._make_jwks_mock(rsa_ctx["jwks"])
        ), patch("backend.services.whatsapp_service.list_webhook_feed_posts", return_value=[]):
            c_anon = TestClient(self.app_main.app, base_url="https://localhost")
            c_user_a = TestClient(self.app_main.app, base_url="https://localhost")
            c_user_b = TestClient(self.app_main.app, base_url="https://localhost")
            self.assertEqual(
                self._google_signin(c_user_a, rsa_ctx, email="usera@example.com", sub="sub_media_a", name="UserA").status_code,
                200,
            )
            self.assertEqual(
                self._google_signin(c_user_b, rsa_ctx, email="userb@example.com", sub="sub_media_b", name="UserB").status_code,
                200,
            )

            # 1) Query string webhook secrets must be rejected even if valid
            self.assertEqual(c_anon.get("/api/webhook/content?token=header-only-webhook-secret-99").status_code, 400)
            self.assertEqual(c_anon.get("/api/webhook/content?secret=header-only-webhook-secret-99").status_code, 400)
            r_hdr = c_anon.get("/api/webhook/content", headers={"Authorization": "Bearer header-only-webhook-secret-99"})
            self.assertEqual(r_hdr.status_code, 200)

            # 2) Rate limit on /api/content/generate-caption
            cap_hdrs = {"Origin": "https://localhost"}
            cap_body = {"script": "ख़ामोशी में भी इक ग़ज़ल छिपी होती है।"}
            last_code = 200
            for _ in range(28):
                r_cap = c_anon.post("/api/content/generate-caption", json=cap_body, headers=cap_hdrs)
                last_code = r_cap.status_code
                if last_code == 429:
                    self.assertIn("retry-after", {k.lower() for k in r_cap.headers.keys()})
                    break
            self.assertEqual(last_code, 429, "Expected /api/content/generate-caption to trigger 429 rate limit")

            # 3) Local OUTPUT_STATIC_DIR media ownership guard
            from backend.config import OUTPUT_STATIC_DIR
            from backend.services.crypto_service import seal_json_gcm

            warm_name = f"p2_media_guard_{os.getpid()}.mp3"
            warm_path = OUTPUT_STATIC_DIR / warm_name
            warm_path.write_bytes(b"ID3" + b"\x00" * 64)
            try:
                self.app_main.register_local_media_owner(warm_name, "google:sub_media_b")

                # Anon without rt -> 401; signed-in other user without rt -> 403
                self.assertEqual(c_anon.get(f"/static/output/{warm_name}").status_code, 401)
                self.assertEqual(c_anon.get(f"/api/download/{warm_name}").status_code, 401)
                self.assertEqual(c_user_a.get(f"/static/output/{warm_name}").status_code, 403)
                self.assertEqual(c_user_a.get(f"/api/download/{warm_name}").status_code, 403)

                # Token bound to a different filename fails closed
                wrong_rt = seal_json_gcm({"f": "other.mp3", "u": "google:sub_media_a"}, purpose="media_stream", ttl_seconds=300)
                self.assertEqual(
                    c_user_a.get(f"/static/output/{warm_name}?rt={urllib.parse.quote(wrong_rt, safe='')}").status_code,
                    403,
                )

                # Owner session without rt -> 200; any caller with valid capability rt -> 200
                self.assertEqual(c_user_b.get(f"/static/output/{warm_name}").status_code, 200)
                self.assertEqual(c_user_b.get(f"/api/download/{warm_name}").status_code, 200)
                good_rt = seal_json_gcm({"f": warm_name, "u": "google:sub_media_b"}, purpose="media_stream", ttl_seconds=300)
                self.assertEqual(
                    c_anon.get(f"/static/output/{warm_name}?rt={urllib.parse.quote(good_rt, safe='')}").status_code,
                    200,
                )
            finally:
                warm_path.unlink(missing_ok=True)

        # 4) Dead api_pronunciation_reference removed & zero bare sync read_bytes/write_bytes in async def
        self.assertFalse(hasattr(self.app_main, "api_pronunciation_reference"))
        for rel in ("main.py", "backend/routers/publish_oauth.py"):
            tree = ast.parse((ROOT_DIR / rel).read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.AsyncFunctionDef):
                    for sub in ast.walk(node):
                        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
                            self.assertNotIn(
                                sub.func.attr,
                                ("read_bytes", "write_bytes"),
                                f"Bare .{sub.func.attr}() inside async def {node.name} ({rel}:{sub.lineno})",
                            )

        # 5) backend.config IPv4 monkeypatch disabled on Vercel / non-Windows unless MEHFIL_FORCE_IPV4=1
        import backend.config as cfg

        orig_getaddrinfo = socket.getaddrinfo
        try:
            with patch("pathlib.Path.mkdir", return_value=None), patch("shutil.copy2", return_value=None):
                with patch.dict(os.environ, {"VERCEL": "", "VERCEL_ENV": "", "MEHFIL_FORCE_IPV4": ""}, clear=False):
                    self.assertFalse(cfg.should_force_ipv4(os_name="posix"))
                    self.assertTrue(cfg.should_force_ipv4(os_name="nt"))
                with patch.dict(os.environ, {"VERCEL": "1", "MEHFIL_FORCE_IPV4": ""}, clear=False):
                    self.assertFalse(cfg.should_force_ipv4(os_name="posix"))
                    self.assertFalse(cfg.should_force_ipv4(os_name="nt"))
                    base_fn = lambda *a, **kw: []  # noqa: E731
                    socket.getaddrinfo = base_fn
                    importlib.reload(cfg)
                    self.assertIs(socket.getaddrinfo, base_fn)

                with patch.dict(os.environ, {"VERCEL": "1", "MEHFIL_FORCE_IPV4": "1"}, clear=False):
                    base_fn2 = lambda *a, **kw: []  # noqa: E731
                    socket.getaddrinfo = base_fn2
                    importlib.reload(cfg)
                    self.assertIs(socket.getaddrinfo, cfg._getaddrinfo_ipv4)
        finally:
            socket.getaddrinfo = orig_getaddrinfo
            importlib.reload(cfg)


if __name__ == "__main__":
    unittest.main()
