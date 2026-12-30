"""
Mehfil Voice Studio — Cloudflare R2 Audio Caching Verification Suite
====================================================================
Tests deterministic content-addressed key construction, automatic invalidation,
cross-user privacy partitioning, Kavya/owner auth enforcement BEFORE R2 cache
lookups, 3-tier /api/synthesize flow (Master HIT -> Dry-Stem HIT -> Full MISS),
preview & word-audition caching, Intro Story timeline preservation, and
non-blocking fallback on simulated R2 failures.
"""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from pydub import AudioSegment
from pydub.generators import Sine

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import main as app_main  # noqa: E402
from backend import pronunciation_store as ps  # noqa: E402
from backend import tts_engine as te  # noqa: E402
from backend import universal_phonetics as uph  # noqa: E402
from backend.services import r2_audio_cache as rac  # noqa: E402
from backend.services import r2_storage as r2s  # noqa: E402


def _make_sample_audio_bytes() -> Tuple[bytes, AudioSegment]:
    seg = Sine(440).to_audio_segment(duration=420).set_frame_rate(44100).set_channels(1).set_sample_width(2)
    buf = io.BytesIO()
    seg.export(buf, format="mp3", bitrate="192k")
    return buf.getvalue(), seg


def _make_mem_r2_helpers(store: Dict[str, Tuple[bytes, str]], counters: Optional[Dict[str, int]] = None):
    counts = counters if counters is not None else {"puts": 0, "gets": 0, "heads": 0}

    def _is_cfg() -> bool:
        return True

    def _put(data: bytes, *, key: str, content_type: str = "application/octet-stream", cache_control: Optional[str] = None, timeout: Any = None) -> Dict[str, Any]:
        counts["puts"] += 1
        store[key] = (bytes(data), str(content_type))
        pub = (os.environ.get("R2_PUBLIC_URL") or "").strip().rstrip("/")
        return {
            "success": True,
            "key": key,
            "url": f"{pub}/{key}" if pub else None,
            "public_https_ready": bool(pub),
            "cache_control": cache_control,
        }

    def _get(key: str, *, timeout: Any = None) -> bytes:
        counts["gets"] += 1
        if key not in store:
            raise FileNotFoundError(key)
        return store[key][0]

    def _head(key: str, *, timeout: Any = None) -> bool:
        counts["heads"] += 1
        return key in store

    return _is_cfg, _put, _get, _head


class TestR2AudioCacheKeys(unittest.TestCase):
    def test_deterministic_key_stability_across_all_kinds(self):
        k1 = rac.build_audio_cache_key("preview", voice_id="hi-IN-MadhurNeural", preview_text="Namaste", script="hi-IN", mood="romantic")
        k2 = rac.build_audio_cache_key("preview", voice_id="hi-IN-MadhurNeural", preview_text="Namaste", script="hi-IN", mood="romantic")
        self.assertEqual(k1, k2)
        self.assertTrue(k1[0].startswith("cache/shared/previews/hi-IN-MadhurNeural/"))
        self.assertTrue(k1[0].endswith(".mp3"))
        self.assertIsNone(k1[1])

        w1 = rac.build_audio_cache_key("word", voice_id="hi-IN-SwaraNeural", word="ख़ामोशी", spoken_override="ख़ामोशी")
        w2 = rac.build_audio_cache_key("word", voice_id="hi-IN-SwaraNeural", word="ख़ामोशी", spoken_override="ख़ामोशी")
        self.assertEqual(w1, w2)
        self.assertTrue(w1[0].startswith("cache/shared/words/hi-IN-SwaraNeural/"))

        m1 = rac.build_audio_cache_key("master", voice_id="hi-IN-MadhurNeural", user_id="user_a", text="चाँद तन्हा है", soundscape_id="khamoshi", soundscape_volume=45.0)
        m2 = rac.build_audio_cache_key("master", voice_id="hi-IN-MadhurNeural", user_id="user_a", text="चाँद तन्हा है", soundscape_id="khamoshi", soundscape_volume=45.0)
        self.assertEqual(m1, m2)
        self.assertIn("/masters/", m1[0])
        self.assertTrue(m1[0].endswith(".mp3"))
        self.assertTrue(str(m1[1]).endswith(".json"))

        d1 = rac.build_audio_cache_key("dry_stem", voice_id="hi-IN-MadhurNeural", user_id="user_a", text="चाँद तन्हा है", soundscape_id="khamoshi", soundscape_volume=45.0)
        d2 = rac.build_audio_cache_key("dry_stem", voice_id="hi-IN-MadhurNeural", user_id="user_a", text="चाँद तन्हा है", soundscape_id="barish", soundscape_volume=80.0)
        # Dry stem key MUST remain invariant when only soundscape changes
        self.assertEqual(d1, d2)
        self.assertIn("/dry_stems/", d1[0])
        self.assertTrue(d1[0].endswith(".flac"))
        self.assertTrue(str(d1[1]).endswith(".json"))

    def test_owner_scoped_private_clones_stay_under_user_prefix(self):
        pk, _, _ = rac.build_audio_cache_key(
            "preview",
            voice_id="custom-clone-1",
            owner_scoped=True,
            user_hash="u_hash_abc",
            preview_text="Salam",
        )
        wk, _, _ = rac.build_audio_cache_key(
            "word",
            voice_id="custom-clone-1",
            owner_scoped=True,
            user_hash="u_hash_abc",
            word="इश्क़",
            spoken_override="इश्क़",
        )
        self.assertTrue(pk.startswith("cache/users/u_hash_abc/previews/custom-clone-1/"))
        self.assertTrue(wk.startswith("cache/users/u_hash_abc/words/custom-clone-1/"))

    def test_invalidation_on_lexicon_mood_tempo_voice_version_and_user(self):
        base_master = rac.build_audio_cache_key(
            "master",
            voice_id="hi-IN-MadhurNeural",
            user_id="user_alpha",
            text="दिल की बात",
            mood="neutral",
            tempo=1.0,
            soundscape_id="khamoshi",
        )
        # Changing custom taught word / lexicon invalidates cache key
        taught = rac.build_audio_cache_key(
            "master",
            voice_id="hi-IN-MadhurNeural",
            user_id="user_alpha",
            text="दिल की बात",
            mood="neutral",
            tempo=1.0,
            soundscape_id="khamoshi",
            lexicon_entries=[{"word": "दिल", "spoken": "दिल्", "mode": "explicit"}],
        )
        self.assertNotEqual(base_master[2], taught[2])

        # Mutating pronunciation_fixes.json changes global lexicon fingerprint (tested on temp copy)
        with tempfile.TemporaryDirectory() as td:
            tmp_fixes = Path(td) / "pronunciation_fixes.json"
            tmp_fixes.write_text('{"global":{"दिल":"दिल"}}', encoding="utf-8")
            with patch.object(uph, "PRONUNCIATION_FIXES_FILE", tmp_fixes):
                fp_before = rac.compute_lexicon_fingerprint()
                tmp_fixes.write_text('{"global":{"दिल":"दिल्"}}', encoding="utf-8")
                fp_after = rac.compute_lexicon_fingerprint()
                self.assertNotEqual(fp_before, fp_after)

        # Changing mood, tempo, or voice invalidates
        diff_mood = rac.build_audio_cache_key("master", voice_id="hi-IN-MadhurNeural", user_id="user_alpha", text="दिल की बात", mood="sad", tempo=1.0, soundscape_id="khamoshi")
        diff_tempo = rac.build_audio_cache_key("master", voice_id="hi-IN-MadhurNeural", user_id="user_alpha", text="दिल की बात", mood="neutral", tempo=0.90, soundscape_id="khamoshi")
        diff_voice = rac.build_audio_cache_key("master", voice_id="hi-IN-SwaraNeural", user_id="user_alpha", text="दिल की बात", mood="neutral", tempo=1.0, soundscape_id="khamoshi")
        self.assertNotEqual(base_master[2], diff_mood[2])
        self.assertNotEqual(base_master[2], diff_tempo[2])
        self.assertNotEqual(base_master[2], diff_voice[2])

        # Different users get completely separate user hashes & keys (zero cross-user leakage)
        diff_user = rac.build_audio_cache_key("master", voice_id="hi-IN-MadhurNeural", user_id="user_beta", text="दिल की बात", mood="neutral", tempo=1.0, soundscape_id="khamoshi")
        self.assertNotEqual(base_master[0], diff_user[0])

        # Bumping AUDIO_CACHE_VERSION invalidates everything cleanly
        orig_ver = rac.AUDIO_CACHE_VERSION
        try:
            with patch.object(rac, "AUDIO_CACHE_VERSION", "v99_bump"):
                bumped_preview = rac.build_audio_cache_key("preview", voice_id="hi-IN-MadhurNeural", preview_text="Namaste")
                bumped_master = rac.build_audio_cache_key("master", voice_id="hi-IN-MadhurNeural", user_id="user_alpha", text="दिल की बात", mood="neutral", tempo=1.0, soundscape_id="khamoshi")
                self.assertNotEqual(base_master[2], bumped_master[2])
                orig_preview = rac.build_audio_cache_key("preview", voice_id="hi-IN-MadhurNeural", preview_text="Namaste") if False else None
                del orig_preview
            normal_preview = rac.build_audio_cache_key("preview", voice_id="hi-IN-MadhurNeural", preview_text="Namaste")
            self.assertNotEqual(normal_preview[2], bumped_preview[2])
        finally:
            self.assertEqual(rac.AUDIO_CACHE_VERSION, orig_ver)

        # Raw word preview stays isolated from taught lexicon changes
        raw_w1 = rac.build_audio_cache_key("word", voice_id="hi-IN-MadhurNeural", word="ख़ामोशी", spoken_override="ख़ामोशी", is_raw=True, lexicon_entries=[])
        raw_w2 = rac.build_audio_cache_key("word", voice_id="hi-IN-MadhurNeural", word="ख़ामोशी", spoken_override="ख़ामोशी", is_raw=True, lexicon_entries=[{"word": "ख़ामोशी", "spoken": "खामो-शी"}])
        self.assertEqual(raw_w1[2], raw_w2[2])

    def test_flac_dry_stem_roundtrip(self):
        _, seg = _make_sample_audio_bytes()
        encoded, ext, ct = rac.encode_dry_stem_bytes(seg)
        self.assertEqual(ext, "flac")
        self.assertEqual(ct, "audio/flac")
        self.assertGreater(len(encoded), 128)
        decoded = rac.decode_dry_stem_bytes(encoded, ext)
        self.assertEqual(decoded.frame_rate, 44100)
        self.assertEqual(decoded.sample_width, 2)
        self.assertAlmostEqual(len(decoded), len(seg), delta=40)

    def test_validate_user_owned_r2_url_accepts_owner_cache_and_rejects_shared_or_foreign(self):
        with patch.dict(os.environ, {"R2_PUBLIC_URL": "https://cdn.test-mehfil.example"}, clear=False):
            owner_hash = r2s.opaque_user_hash("creator_owner_1")
            other_hash = r2s.opaque_user_hash("creator_other_2")

            ok_own, code_own, _ = r2s.validate_user_owned_r2_url(
                f"https://cdn.test-mehfil.example/cache/users/{owner_hash}/masters/abc123.mp3",
                user_id="creator_owner_1",
            )
            self.assertTrue(ok_own)
            self.assertEqual(code_own, 200)

            ok_foreign, code_foreign, _ = r2s.validate_user_owned_r2_url(
                f"https://cdn.test-mehfil.example/cache/users/{other_hash}/masters/abc123.mp3",
                user_id="creator_owner_1",
            )
            self.assertFalse(ok_foreign)
            self.assertEqual(code_foreign, 403)

            ok_shared, code_shared, _ = r2s.validate_user_owned_r2_url(
                "https://cdn.test-mehfil.example/cache/shared/previews/hi-IN-MadhurNeural/abc123.mp3",
                user_id="creator_owner_1",
            )
            self.assertFalse(ok_shared)
            self.assertEqual(code_shared, 403)

            # Non-owner authenticated user audio cache path (user_<sha256(uid)>) is caller-owned & IDOR-isolated
            import hashlib as _hl
            g_uid = "google:sub_member_1"
            g_other = "google:sub_member_2"
            sha_own = _hl.sha256(g_uid.encode("utf-8")).hexdigest()
            sha_other = _hl.sha256(g_other.encode("utf-8")).hexdigest()
            ok_non_owner, code_non_owner, _ = r2s.validate_user_owned_r2_url(
                f"https://cdn.test-mehfil.example/cache/users/user_{sha_own}/masters/aud123.mp3",
                user_id=g_uid,
            )
            self.assertTrue(ok_non_owner)
            self.assertEqual(code_non_owner, 200)
            ok_foreign_non_owner, code_foreign_non_owner, _ = r2s.validate_user_owned_r2_url(
                f"https://cdn.test-mehfil.example/cache/users/user_{sha_other}/masters/aud123.mp3",
                user_id=g_uid,
            )
            self.assertFalse(ok_foreign_non_owner)
            self.assertEqual(code_foreign_non_owner, 403)


class TestR2AudioCacheEndpoints(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sample_mp3, cls.sample_seg = _make_sample_audio_bytes()

    def setUp(self):
        ps.invalidate_store_memory_cache()

    def tearDown(self):
        ps.invalidate_store_memory_cache()

    def test_synthesize_3_tier_flow_master_hit_dry_stem_remix_and_quota(self):
        mem_store: Dict[str, Tuple[bytes, str]] = {}
        r2_counts = {"puts": 0, "gets": 0, "heads": 0}
        is_cfg, put_fn, get_fn, head_fn = _make_mem_r2_helpers(mem_store, r2_counts)

        synth_calls = {"single": 0, "dual": 0}
        quota_state = {"tts_used": 0, "tts_limit": 20}

        def _fake_get_daily_usage(pid: str) -> Dict[str, Any]:
            rem = quota_state["tts_limit"] - quota_state["tts_used"]
            return {"tts_used": quota_state["tts_used"], "tts_limit": quota_state["tts_limit"], "tts_remaining": rem}

        def _fake_consume(pid: str, kind: str) -> Tuple[bool, Dict[str, Any]]:
            if kind == "tts":
                quota_state["tts_used"] += 1
            return True, {"allowed": True, "quota": _fake_get_daily_usage(pid)}

        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "out"
            exp_dir = Path(td) / "exp"
            out_dir.mkdir()
            exp_dir.mkdir()

            async def _fake_single_synth(**kwargs):
                synth_calls["single"] += 1
                out_p = out_dir / f"synth_{synth_calls['single']}.mp3"
                out_p.write_bytes(self.sample_mp3)
                meta: Dict[str, Any] = {
                    "voice_id": kwargs.get("voice_key"),
                    "soundscape_id": kwargs.get("soundscape_id"),
                    "soundscape_volume": kwargs.get("soundscape_volume"),
                    "_dry_stem_content_mode": kwargs.get("content_mode") or "poem",
                }
                if kwargs.get("capture_dry_stem"):
                    meta["_dry_stem_segment"] = self.sample_seg
                return out_p, 0.42, len(self.sample_mp3), meta

            async def _fake_dual_synth(**kwargs):
                synth_calls["dual"] += 1
                out_p = out_dir / f"dual_{synth_calls['dual']}.mp3"
                out_p.write_bytes(self.sample_mp3)
                tl = {
                    "has_intro_story": True,
                    "intro_duration_sec": 2.4,
                    "handover_pause_sec": 1.2,
                    "poem_start_sec": 3.6,
                    "total_duration_sec": 4.8,
                }
                meta: Dict[str, Any] = {
                    "voice_id": kwargs.get("poem_voice_key"),
                    "is_dual_voice": True,
                    "timeline": tl,
                    "_dry_stem_content_mode": kwargs.get("content_mode") or "poem",
                }
                if kwargs.get("capture_dry_stem"):
                    meta["_dry_stem_segment"] = self.sample_seg
                return out_p, 4.8, len(self.sample_mp3), meta

            prod_env = {
                "VERCEL": "1",
                "VERCEL_REGION": "bom1",
                "OWNER_ALLOWED_IG_USERNAMES": "mehfilvoicestudio",
                "TOKEN_ENCRYPTION_KEY": "a" * 64,
                "R2_PUBLIC_URL": "https://cdn.test-mehfil.example",
            }
            fake_creator = {"verified": True, "profile_id": "ig_user_cache_1", "username": "creator1"}

            with (
                patch.dict(os.environ, prod_env, clear=False),
                patch.object(app_main, "OUTPUT_STATIC_DIR", out_dir),
                patch.object(app_main, "EXPORTS_DIR", exp_dir),
                patch.object(te, "OUTPUT_STATIC_DIR", out_dir),
                patch.object(te, "EXPORTS_DIR", exp_dir),
                patch.object(app_main, "require_auth", return_value=fake_creator),
                patch.object(app_main, "resolve_studio_creator_session", return_value=fake_creator),
                patch("backend.services.rate_limit.get_daily_usage", side_effect=_fake_get_daily_usage),
                patch.object(app_main, "check_and_consume_daily_quota", side_effect=_fake_consume),
                patch.object(app_main, "synthesize_shayari_pipeline", side_effect=_fake_single_synth),
                patch.object(te, "synthesize_dual_voice_master", side_effect=_fake_dual_synth),
                patch.object(r2s, "is_r2_configured", side_effect=is_cfg),
                patch.object(r2s, "upload_media_bytes", side_effect=put_fn),
                patch.object(r2s, "download_media_bytes_by_key", side_effect=get_fn),
                patch.object(r2s, "head_media_exists_by_key", side_effect=head_fn),
                patch.object(rac, "is_r2_configured", side_effect=is_cfg),
                patch.object(rac, "upload_media_bytes", side_effect=put_fn),
                patch.object(rac, "download_media_bytes_by_key", side_effect=get_fn),
                patch.object(rac, "head_media_exists_by_key", side_effect=head_fn),
                TestClient(app_main.app) as client,
            ):
                payload = {
                    "script": "हमने जो की थी मुहब्बत वो आज भी है",
                    "voice": "hi-IN-MadhurNeural",
                    "emotion": "romantic",
                    "soundscape_id": "khamoshi",
                    "soundscape_volume": 45.0,
                    "content_mode": "poem",
                }
                # 1. Full MISS -> synthesizes once, populates Master + Dry Stem
                r1 = client.post("/api/synthesize", json=payload)
                self.assertEqual(r1.status_code, 200)
                self.assertEqual(r1.headers.get("X-Mehfil-Cache"), "MISS")
                self.assertEqual(r1.headers.get("X-Mehfil-Cache-Layer"), "miss")
                d1 = r1.json()
                self.assertFalse(d1["cache_hit"])
                self.assertEqual(d1["cache_layer"], "miss")
                self.assertEqual(synth_calls["single"], 1)
                self.assertEqual(quota_state["tts_used"], 1)
                self.assertTrue(any("/masters/" in k and k.endswith(".mp3") for k in mem_store))
                self.assertTrue(any("/dry_stems/" in k and k.endswith(".flac") for k in mem_store))

                # 2. Exact repeat -> Tier 1 Master HIT (0 TTS calls, NO extra quota consumption!)
                r2 = client.post("/api/synthesize", json=payload)
                self.assertEqual(r2.status_code, 200)
                self.assertEqual(r2.headers.get("X-Mehfil-Cache"), "HIT")
                self.assertEqual(r2.headers.get("X-Mehfil-Cache-Layer"), "r2_master")
                d2 = r2.json()
                self.assertTrue(d2["cache_hit"])
                self.assertEqual(d2["cache_layer"], "r2_master")
                self.assertEqual(synth_calls["single"], 1)
                self.assertEqual(quota_state["tts_used"], 1)
                self.assertTrue(str(d2.get("r2_audio_url", "")).startswith("https://cdn.test-mehfil.example/cache/users/"))

                # 3. Switch soundscape ONLY -> Tier 2 Dry-Stem HIT (0 TTS calls, remixes BGM only!)
                bgm_payload = {**payload, "soundscape_id": "barish", "soundscape_volume": 65.0}
                r3 = client.post("/api/synthesize", json=bgm_payload)
                self.assertEqual(r3.status_code, 200)
                self.assertEqual(r3.headers.get("X-Mehfil-Cache"), "HIT")
                self.assertEqual(r3.headers.get("X-Mehfil-Cache-Layer"), "r2_dry_stem")
                d3 = r3.json()
                self.assertTrue(d3["cache_hit"])
                self.assertEqual(d3["cache_layer"], "r2_dry_stem")
                self.assertEqual(synth_calls["single"], 1)

                # 4. Repeat new soundscape -> hits newly cached Master
                r4 = client.post("/api/synthesize", json=bgm_payload)
                self.assertEqual(r4.status_code, 200)
                self.assertEqual(r4.headers.get("X-Mehfil-Cache-Layer"), "r2_master")
                self.assertEqual(synth_calls["single"], 1)

                # 5. Unified Intro Story + Poem -> preserves timeline across Master HIT & Dry-Stem HIT
                dual_payload = {
                    **payload,
                    "intro_story": {
                        "enabled": True,
                        "text": "एक शाम जो अधूरी रह गई, यह कलाम सुनिए।",
                        "handover_pause_ms": 1200,
                    },
                }
                rd1 = client.post("/api/synthesize", json=dual_payload)
                self.assertEqual(rd1.status_code, 200)
                self.assertEqual(synth_calls["dual"], 1)
                self.assertEqual(rd1.json()["timeline"]["has_intro_story"], True)

                rd2 = client.post("/api/synthesize", json=dual_payload)
                self.assertEqual(rd2.status_code, 200)
                self.assertEqual(rd2.headers.get("X-Mehfil-Cache-Layer"), "r2_master")
                self.assertEqual(synth_calls["dual"], 1)
                self.assertEqual(rd2.json()["timeline"]["intro_duration_sec"], 2.4)

                rd3 = client.post("/api/synthesize", json={**dual_payload, "soundscape_id": "barish"})
                self.assertEqual(rd3.status_code, 200)
                self.assertEqual(rd3.headers.get("X-Mehfil-Cache-Layer"), "r2_dry_stem")
                self.assertEqual(synth_calls["dual"], 1)
                self.assertEqual(rd3.json()["timeline"]["has_intro_story"], True)

    def test_preview_kavya_auth_enforced_before_r2_lookup_and_cache_hit(self):
        mem_store: Dict[str, Tuple[bytes, str]] = {}
        r2_counts = {"puts": 0, "gets": 0, "heads": 0}
        is_cfg, put_fn, get_fn, head_fn = _make_mem_r2_helpers(mem_store, r2_counts)
        preview_calls = {"count": 0}

        with tempfile.TemporaryDirectory() as td:
            prev_dir = Path(td) / "previews"
            prev_dir.mkdir()
            prev_file = prev_dir / "sample.mp3"
            prev_file.write_bytes(self.sample_mp3)

            async def _fake_gen_preview(voice_id: str, emotion: str = "neutral", emotion_intensity: str = "balanced"):
                preview_calls["count"] += 1
                return prev_file

            prod_env = {
                "VERCEL": "1",
                "VERCEL_REGION": "bom1",
                "OWNER_ALLOWED_IG_USERNAMES": "mehfilvoicestudio",
                "TOKEN_ENCRYPTION_KEY": "a" * 64,
            }

            with (
                patch.dict(os.environ, prod_env, clear=False),
                patch.object(app_main, "generate_voice_preview", side_effect=_fake_gen_preview),
                patch.object(r2s, "is_r2_configured", side_effect=is_cfg),
                patch.object(r2s, "upload_media_bytes", side_effect=put_fn),
                patch.object(r2s, "download_media_bytes_by_key", side_effect=get_fn),
                patch.object(r2s, "head_media_exists_by_key", side_effect=head_fn),
                patch.object(rac, "is_r2_configured", side_effect=is_cfg),
                patch.object(rac, "upload_media_bytes", side_effect=put_fn),
                patch.object(rac, "download_media_bytes_by_key", side_effect=get_fn),
                patch.object(rac, "head_media_exists_by_key", side_effect=head_fn),
                TestClient(app_main.app) as client,
            ):
                # 1. Public voice MISS -> HIT via GET & POST
                r1 = client.get("/api/voices/preview", params={"voice_id": "hi-IN-MadhurNeural", "emotion": "neutral"})
                self.assertEqual(r1.status_code, 200)
                self.assertEqual(r1.headers.get("X-Mehfil-Cache"), "MISS")
                self.assertEqual(preview_calls["count"], 1)
                self.assertTrue(any(k.startswith("cache/shared/previews/hi-IN-MadhurNeural/") for k in mem_store))

                r2 = client.post("/api/voices/preview", json={"voice_id": "hi-IN-MadhurNeural", "emotion": "neutral"})
                self.assertEqual(r2.status_code, 200)
                self.assertEqual(r2.headers.get("X-Mehfil-Cache"), "HIT")
                self.assertEqual(r2.headers.get("X-Mehfil-Cache-Layer"), "r2_preview")
                self.assertEqual(preview_calls["count"], 1)

                # 2. Owner signs in to warm veena-kavya cache
                owner_sess = {
                    "verified": True,
                    "auth_type": "instagram",
                    "profile_id": "ig_owner",
                    "ig_username": "mehfilvoicestudio",
                }
                with patch("backend.services.auth_guard.get_session", return_value=owner_sess):
                    rk_warm = client.get("/api/voices/preview", params={"voice_id": "veena-kavya", "emotion": "romantic"})
                    self.assertEqual(rk_warm.status_code, 200)
                    self.assertEqual(rk_warm.headers.get("X-Mehfil-Cache"), "MISS")
                    rk_hit = client.get("/api/voices/preview", params={"voice_id": "veena-kavya", "emotion": "romantic"})
                    self.assertEqual(rk_hit.status_code, 200)
                    self.assertEqual(rk_hit.headers.get("X-Mehfil-Cache"), "HIT")
                    self.assertIn("no-store", rk_hit.headers.get("cache-control", ""))

                # 3. Unauthorized user MUST be rejected 403 BEFORE R2 lookup even though cache is warm!
                gets_before = r2_counts["gets"]
                with patch("backend.services.auth_guard.get_session", return_value=None):
                    r_unauth = client.get("/api/voices/preview", params={"voice_id": "veena-kavya", "emotion": "romantic"})
                    self.assertEqual(r_unauth.status_code, 403)
                self.assertEqual(r2_counts["gets"], gets_before)

    def test_word_audition_cache_and_graceful_r2_failure_fallback(self):
        mem_store: Dict[str, Tuple[bytes, str]] = {}
        is_cfg, put_fn, get_fn, head_fn = _make_mem_r2_helpers(mem_store)
        word_tts_calls = {"count": 0}

        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "out"
            exp_dir = Path(td) / "exp"
            out_dir.mkdir()
            exp_dir.mkdir()

            async def _fake_word_tts(**kwargs):
                word_tts_calls["count"] += 1
                return self.sample_seg

            with (
                patch.object(app_main, "OUTPUT_STATIC_DIR", out_dir),
                patch.object(app_main, "EXPORTS_DIR", exp_dir),
                patch.object(te, "OUTPUT_STATIC_DIR", out_dir),
                patch.object(te, "EXPORTS_DIR", exp_dir),
                patch.object(te, "synthesize_phrase_edge_tts", side_effect=_fake_word_tts),
                patch.object(r2s, "is_r2_configured", side_effect=is_cfg),
                patch.object(r2s, "upload_media_bytes", side_effect=put_fn),
                patch.object(r2s, "download_media_bytes_by_key", side_effect=get_fn),
                patch.object(r2s, "head_media_exists_by_key", side_effect=head_fn),
                patch.object(rac, "is_r2_configured", side_effect=is_cfg),
                patch.object(rac, "upload_media_bytes", side_effect=put_fn),
                patch.object(rac, "download_media_bytes_by_key", side_effect=get_fn),
                patch.object(rac, "head_media_exists_by_key", side_effect=head_fn),
                TestClient(app_main.app) as client,
            ):
                wp = {
                    "word": "ख़ामोशी",
                    "voice": "hi-IN-MadhurNeural",
                    "emotion": "neutral",
                    "speed": 1.0,
                }
                rw1 = client.post("/api/voice/preview-word", json=wp)
                self.assertEqual(rw1.status_code, 200)
                self.assertEqual(rw1.headers.get("X-Mehfil-Cache"), "MISS")
                self.assertFalse(rw1.json()["cache_hit"])
                self.assertEqual(word_tts_calls["count"], 1)
                self.assertTrue(any(k.startswith("cache/shared/words/hi-IN-MadhurNeural/") for k in mem_store))

                rw2 = client.post("/api/voice/preview-word", json=wp)
                self.assertEqual(rw2.status_code, 200)
                self.assertEqual(rw2.headers.get("X-Mehfil-Cache"), "HIT")
                self.assertEqual(rw2.headers.get("X-Mehfil-Cache-Layer"), "r2_word")
                self.assertTrue(rw2.json()["cache_hit"])
                self.assertEqual(word_tts_calls["count"], 1)

                # Simulated R2 outage/timeout MUST fall back cleanly to live synthesis without errors
                with (
                    patch.object(rac, "download_media_bytes_by_key", side_effect=TimeoutError("simulated R2 read timeout")),
                    patch.object(rac, "upload_media_bytes", side_effect=RuntimeError("simulated R2 503")),
                    patch.object(r2s, "download_media_bytes_by_key", side_effect=TimeoutError("simulated R2 read timeout")),
                    patch.object(r2s, "upload_media_bytes", side_effect=RuntimeError("simulated R2 503")),
                ):
                    rw_fail = client.post("/api/voice/preview-word", json=wp)
                    self.assertEqual(rw_fail.status_code, 200)
                    self.assertFalse(rw_fail.json()["cache_hit"])
                    self.assertEqual(word_tts_calls["count"], 2)

                    with patch.object(app_main, "synthesize_shayari_pipeline", AsyncMock(return_value=(out_dir / "fb.mp3", 0.42, len(self.sample_mp3), {}))):
                        (out_dir / "fb.mp3").write_bytes(self.sample_mp3)
                        rs_fail = client.post(
                            "/api/synthesize",
                            json={"script": "सुकून", "voice": "hi-IN-MadhurNeural", "soundscape_id": "none", "soundscape_volume": 0},
                        )
                        self.assertEqual(rs_fail.status_code, 200)
                        self.assertFalse(rs_fail.json()["cache_hit"])


if __name__ == "__main__":
    unittest.main()
