"""
Regression & Integration Tests for the 4-Tier R2 Rewrite Dictionary,
Shared Sharding Contract, Zero-Waste Waterfall, Scoped Write-Back,
Owner CSV/JSON Uploader, and Resumable Builder Dry-Run.
"""
from __future__ import annotations

import gzip
import io
import json
import os
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import main as app_main
from backend import pronunciation_store as pstore
from backend.pronunciation_store import apply_store_for_provider
from backend.services import instagram_service as igs
from backend.services import r2_storage as r2_mod
from backend.services import rewrite_dictionary as rw
from backend.services import supabase_service as sb_svc
from backend.services.dict_sharding import (
    DICT_MANIFEST_KEY,
    OWNER_OVERLAY_KEY,
    compute_shard_key,
    decode_r2_json_bytes,
    encode_gzip_json_bytes,
    normalize_lookup_key,
    phonetic_hinglish_shard_candidates,
)
from scripts.build_and_upload_r2_dict import build_and_upload_r2_dictionary


class _MockResp:
    def __init__(self, status_code: int, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


def _setup_mock_r2(initial_objects: dict[str, bytes] | None = None):
    bucket: dict[str, bytes] = dict(initial_objects or {})

    def _upload(data: bytes, *, key: str, content_type: str = "", **kwargs):
        bucket[key.lstrip("/")] = bytes(data)
        return {"success": True, "key": key, "url": f"https://r2.test/{key}"}

    def _download(key: str, **kwargs):
        k = key.lstrip("/")
        if k not in bucket:
            raise FileNotFoundError(k)
        return bucket[k]

    def _head(key: str, **kwargs):
        return key.lstrip("/") in bucket

    return bucket, _upload, _download, _head


class TestDictShardingContract(unittest.TestCase):
    def test_nuqta_aerab_sharing_hinglish_swaps_and_decode_bytes(self):
        # जमाना and ज़माना MUST resolve to the identical pure-ASCII shard
        self.assertEqual(compute_shard_key("hi", "जमाना"), "dict/hi/091c.json.gz")
        self.assertEqual(compute_shard_key("hi", "ज़माना"), "dict/hi/091c.json.gz")
        self.assertEqual(normalize_lookup_key("ज़माना", "hi"), normalize_lookup_key("जमाना", "hi"))

        # Urdu aerab stripping shares shard too
        self.assertEqual(compute_shard_key("ur", "خَاموشِی"), compute_shard_key("ur", "خاموشی"))
        self.assertEqual(compute_shard_key("ur", "خاموشی"), "dict/ur/062e.json.gz")

        # Hinglish phonetic swap candidates
        cands = phonetic_hinglish_shard_candidates("phir")
        self.assertIn("dict/hinglish/ph.json.gz", cands)
        self.assertIn("dict/hinglish/fi.json.gz", cands)
        self.assertLessEqual(len(cands), 3)

        # decode_r2_json_bytes handles BOTH compressed gzip & raw uncompressed JSON safely
        sample = {"hello": [{"w": "hello", "ipa": "həˈləʊ"}]}
        gz = encode_gzip_json_bytes(sample)
        raw = json.dumps(sample).encode("utf-8")
        self.assertEqual(gz[:2], b"\x1f\x8b")
        self.assertEqual(decode_r2_json_bytes(gz), sample)
        self.assertEqual(decode_r2_json_bytes(raw), sample)
        self.assertEqual(decode_r2_json_bytes(b""), {})


class TestFourTierRewriteWaterfall(unittest.TestCase):
    def setUp(self):
        rw.invalidate_rewrite_caches()
        pstore.invalidate_store_memory_cache()

    def test_waterfall_tier0_tier1_fuzzy_swaps_tier2a_and_explicit_tier2b(self):
        # Use fresh synthetic words outside curated bank so Tier 0 / Tier 1 / Tier 2A isolation is provable
        hi_shard_key = compute_shard_key("hi", "ज़लज़ला")
        ur_shard_key = compute_shard_key("ur", "تَبَسُّم")
        en_shard_key = compute_shard_key("en", "beautiful")
        hl_fi_key = compute_shard_key("hinglish", "fir")  # dict/hinglish/fi.json.gz

        manifest = {
            "version": 1,
            "counts": {"hi": 1, "ur": 1, "en": 1, "hinglish": 1},
            "shard_counts": {"hi": 1, "ur": 1, "en": 1, "hinglish": 1},
            "total_words": 4,
            "total_shards": 4,
            "shards": {k: {"sha256": "x"} for k in (hi_shard_key, ur_shard_key, en_shard_key, hl_fi_key)},
        }
        initial_r2 = {
            DICT_MANIFEST_KEY: json.dumps(manifest).encode("utf-8"),
            OWNER_OVERLAY_KEY: json.dumps({"version": 1, "entries": {}}).encode("utf-8"),
            hi_shard_key: encode_gzip_json_bytes({
                normalize_lookup_key("ज़लज़ला", "hi"): [{"w": "ज़लज़ला", "ipa": "zəl.zə.lɑː", "m": "earthquake / upheaval"}]
            }),
            ur_shard_key: encode_gzip_json_bytes({
                normalize_lookup_key("تَبَسُّم", "ur"): [{"w": "تَبَسُّم", "ipa": "t̪ə.bəs.sʊm", "m": "gentle smile"}]
            }),
            en_shard_key: encode_gzip_json_bytes({
                "beautiful": [{"w": "beautiful", "ipa": "ˈbjuːtɪfəl", "m": "pleasing to the mind"}]
            }),
            hl_fi_key: encode_gzip_json_bytes({
                "fir": [{"w": "फिर", "alt": "پھر", "rom": "phir / fir"}]
            }),
        }
        r2_bucket, up_fn, dl_fn, hd_fn = _setup_mock_r2(initial_r2)

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            with (
                patch.object(sb_svc, "_LOCAL_STORE_PATH", tmp_path / "saas.json"),
                patch.object(sb_svc, "is_supabase_configured", return_value=False),
                patch.object(pstore, "_STORE_LOCAL_PATH", tmp_path / "pstore.json"),
                patch.object(rw, "_LOCAL_QUOTA_PATH", tmp_path / "quota.json"),
                patch.object(r2_mod, "is_r2_configured", return_value=True),
                patch.object(r2_mod, "upload_media_bytes", side_effect=up_fn),
                patch.object(r2_mod, "download_media_bytes_by_key", side_effect=dl_fn),
                patch.object(r2_mod, "head_media_exists_by_key", side_effect=hd_fn),
                patch("requests.get") as mock_get,
                patch("requests.post") as mock_post,
            ):
                # 1. Tier 0 short-circuits R2/online/Gemini completely
                r0 = rw.lookup_rewrite_free("खामोशी", script="hindi")
                self.assertEqual(r0["source"], "trained_tts")
                self.assertEqual(r0["display_word"], "ख़ामोशी")
                self.assertEqual(mock_get.call_count, 0)
                self.assertEqual(mock_post.call_count, 0)

                # 2. Tier 1 exact & fuzzy Hindi/Urdu/English/Hinglish (0 external HTTP calls)
                r_hi = rw.lookup_rewrite_free("जलजला", script="hi")
                self.assertEqual(r_hi["source"], "r2_dict")
                self.assertEqual(r_hi["display_word"], "ज़लज़ला")

                r_ur = rw.lookup_rewrite_free("تبسم", script="ur")
                self.assertEqual(r_ur["source"], "r2_dict")
                self.assertEqual(r_ur["display_word"], "تَبَسُّم")

                r_en = rw.lookup_rewrite_free("beutiful", script="en")
                self.assertEqual(r_en["source"], "r2_dict")
                self.assertEqual(r_en["display_word"], "beautiful")

                # First-letter phonetic swap: query "phir" resolves shard dict/hinglish/fi.json.gz -> फिर!
                r_hl = rw.lookup_rewrite_free("phir", script="hinglish")
                self.assertEqual(r_hl["source"], "r2_dict")
                self.assertEqual(r_hl["display_word"], "फिर")
                self.assertEqual(mock_get.call_count, 0)
                self.assertEqual(mock_post.call_count, 0)

                # 3. Tier 2A fires ONLY on Tier 0 + Tier 1 miss (and Gemini NEVER auto-fires!)
                mock_get.side_effect = [
                    _MockResp(200, []),  # FreeDictionaryAPI miss
                    _MockResp(200, [{"word": "serendipity", "score": 999}]),  # Datamuse hit
                ]
                r_2a = rw.lookup_rewrite_free("serendpity", script="en")
                self.assertEqual(r_2a["source"], "online_free")
                self.assertEqual(r_2a["display_word"], "serendipity")
                self.assertEqual(mock_get.call_count, 2)
                self.assertEqual(mock_post.call_count, 0)

                # 4. Tier 2B explicit-click ONLY: checks R2 AI cache first, enforces X-Goog-Api-Key & 15/day cap
                def _fake_gemini(url, headers=None, json=None, timeout=None):
                    self.assertNotIn("?key=", url)
                    self.assertEqual((headers or {}).get("X-Goog-Api-Key"), "gem-test-key")
                    ans = {
                        "display_word": "आफ़ताब",
                        "ipa": "ɑːf.t̪ɑːb",
                        "meaning": "the radiant sun",
                        "spoken_hi": "आफ़्-ताब",
                        "spoken_ur": "آفتَاب",
                        "spoken_en": "aaf-taab",
                    }
                    import json as _j
                    return _MockResp(200, {"candidates": [{"content": {"parts": [{"text": _j.dumps(ans, ensure_ascii=False)}]}}]})

                mock_post.side_effect = _fake_gemini
                with patch.dict(os.environ, {"GEMINI_API_KEY": "gem-test-key"}):
                    res_ai = rw.resolve_rewrite_capped("आफताब", script="hi", user_id="guest-user-1", is_owner=False)
                    self.assertEqual(res_ai["source"], "gemini")
                    self.assertTrue(res_ai["quota_charged"])
                    self.assertEqual(mock_post.call_count, 1)

                    # Second call hits shared R2 dict/ai_cache/ with ZERO Gemini calls & ZERO quota spent
                    res_cache = rw.resolve_rewrite_capped("आफताब", script="hi", user_id="guest-user-2", is_owner=False)
                    self.assertEqual(res_cache["source"], "ai_cache")
                    self.assertFalse(res_cache["quota_charged"])
                    self.assertEqual(mock_post.call_count, 1)

                    # Daily limit (15/day for non-owners): exhaust on distinct uncached words
                    with patch.object(rw, "_get_daily_ai_resolve_count", return_value=rw.MAX_USER_GEMINI_RESOLVES_PER_DAY):
                        with self.assertRaises(rw.RewriteQuotaError):
                            rw.resolve_rewrite_capped("अन्जान", script="hi", user_id="guest-user-1", is_owner=False)
                        # Owner is exempt from the 15/day cap
                        res_owner = rw.resolve_rewrite_capped("अन्जान", script="hi", user_id="owner-1", is_owner=True)
                        self.assertEqual(res_owner["source"], "gemini")


class TestScopedWriteBackTTSAndUploader(unittest.TestCase):
    def setUp(self):
        rw.invalidate_rewrite_caches()
        pstore.invalidate_store_memory_cache()

    def test_scoped_writeback_tts_engines_and_owner_uploader(self):
        repo_root = Path(__file__).resolve().parent.parent
        locked_fixes_before = (repo_root / "data" / "pronunciation_fixes.json").read_bytes()
        locked_anchors_before = (repo_root / "backend" / "veena_anchors.json").read_bytes()

        r2_bucket, up_fn, dl_fn, hd_fn = _setup_mock_r2({
            OWNER_OVERLAY_KEY: json.dumps({"version": 1, "entries": {}}).encode("utf-8"),
        })

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            with (
                patch.dict(
                    os.environ,
                    {
                        "VERCEL": "1",
                        "SESSION_SECRET": "test-session-secret-rewrite-unit-1234",
                        "OWNER_ALLOWED_INSTAGRAM_IDS": "poetowner,17841400998877",
                    },
                    clear=False,
                ),
                patch.object(sb_svc, "_LOCAL_STORE_PATH", tmp_path / "saas.json"),
                patch.object(sb_svc, "is_supabase_configured", return_value=False),
                patch.object(pstore, "_STORE_LOCAL_PATH", tmp_path / "pstore.json"),
                patch.object(rw, "_LOCAL_QUOTA_PATH", tmp_path / "quota.json"),
                patch.object(r2_mod, "is_r2_configured", return_value=True),
                patch.object(r2_mod, "upload_media_bytes", side_effect=up_fn),
                patch.object(r2_mod, "download_media_bytes_by_key", side_effect=dl_fn),
                patch.object(r2_mod, "head_media_exists_by_key", side_effect=hd_fn),
            ):
                owner_prof = sb_svc.upsert_instagram_creator(
                    ig_user_id="17841400998877",
                    ig_username="PoetOwner",
                    instagram_user_id="17841400998877",
                    instagram_app_scoped_id="17841400998877",
                    instagram_username="PoetOwner",
                    access_token="IGAAOwnerTok123",
                )
                owner_tok = igs.create_session_token(
                    profile_id=str(owner_prof.get("id") or owner_prof.get("profile_id")),
                    ig_user_id="17841400998877",
                    ig_username="PoetOwner",
                )
                guest_prof = sb_svc.upsert_instagram_creator(
                    ig_user_id="888000111",
                    ig_username="regular_user",
                    instagram_user_id="888000111",
                    instagram_app_scoped_id="888000111",
                    instagram_username="regular_user",
                    access_token="IGAAGuestTok123",
                )
                guest_tok = igs.create_session_token(
                    profile_id=str(guest_prof.get("id") or guest_prof.get("profile_id")),
                    ig_user_id="888000111",
                    ig_username="regular_user",
                )

                with TestClient(app_main.app) as client:
                    # 1. Anonymous blocked from owner upload/status & write endpoints in hosted Vercel
                    self.assertEqual(client.get("/api/owner/dictionary/status").status_code, 401)
                    self.assertEqual(client.post("/api/owner/dictionary/upload", json={"entries": []}).status_code, 401)
                    self.assertEqual(client.post("/api/rewrite/apply", json={"word": "ज़लज़ला"}).status_code, 401)

                    # 2. Regular user can apply Rewrite (even with spoofed promote_global=True), stays strictly user-scoped
                    client.cookies.set(igs.SESSION_COOKIE_NAME, guest_tok)
                    self.assertEqual(client.get("/api/owner/dictionary/status").status_code, 403)
                    self.assertEqual(client.post("/api/owner/dictionary/upload", json={"entries": []}).status_code, 403)

                    r_user_apply = client.post(
                        "/api/rewrite/apply",
                        json={
                            "word": "शबनम",
                            "display_word": "शबनम",
                            "script": "hi",
                            "ipa": "ʃəb.nəm",
                            "spoken_hi": "शब्-नम",
                            "spoken_ur": "شَبنَم",
                            "spoken_en": "shab-nam",
                            "meaning": "morning dew",
                            "promote_global": True,
                        },
                    )
                    self.assertEqual(r_user_apply.status_code, 200, r_user_apply.text)
                    self.assertEqual(r_user_apply.json()["scope"], "user")
                    self.assertFalse(r_user_apply.json()["promoted_global"])
                    # Owner overlay MUST NOT be polluted by non-owner!
                    overlay_after_guest = json.loads(r2_bucket[OWNER_OVERLAY_KEY].decode("utf-8"))
                    self.assertEqual(overlay_after_guest.get("entries"), {})

                    # Regular user's own lookup hits Tier 0 immediately; owner lookup does NOT see guest's private word
                    r_guest_lookup = client.get("/api/rewrite/lookup", params={"word": "शबनम", "script": "hi"})
                    self.assertEqual(r_guest_lookup.json()["source"], "trained_tts")

                    # Verify downstream TTS mapping from user-scoped lexicon entry across all 3 engines
                    user_lex = r_user_apply.json()["lexicon_entries"]
                    g_res = apply_store_for_provider("शबनम गिरी", locale="hi-IN", provider="google", lexicon_entries=user_lex)
                    self.assertIn("शब्-नम", g_res["plain_text"])
                    self.assertTrue(any(cp["pronunciation"] == "ʃəb.nəm" for cp in g_res["google_custom_pronunciations"]))

                    az_res = apply_store_for_provider("शबनम गिरी", locale="hi-IN", provider="azure", lexicon_entries=user_lex)
                    self.assertIn('<phoneme alphabet="ipa" ph="ʃəb.nəm">', az_res["ssml_inner"])

                    edge_res = apply_store_for_provider("शबनम गिरी", locale="hi-IN", provider="edge-tts", lexicon_entries=user_lex)
                    self.assertIn("शब्-नम", edge_res["plain_text"])
                    self.assertNotIn("<phoneme", edge_res["plain_text"])

                    # 3. Owner session: promotes globally + CSV with BOM + JSON upload works cleanly
                    client.cookies.set(igs.SESSION_COOKIE_NAME, owner_tok)
                    r_owner_miss_guest = client.get("/api/rewrite/lookup", params={"word": "शबनम", "script": "hi"})
                    self.assertNotEqual(r_owner_miss_guest.json()["source"], "trained_tts")

                    csv_bom = (
                        "\ufeffword,lang,display_word,ipa,spoken_hi,spoken_ur,spoken_en,meaning\n"
                        '"महफिल",hi,"महफ़िल","mɛɦ.fɪl","मेह-फ़िल","مَہفِل","meh-fil","poetic gathering"\n'
                        '"",hi,"","","bad","","","",""\n'
                    ).encode("utf-8")
                    r_up_csv = client.post(
                        "/api/owner/dictionary/upload",
                        files={"file": ("custom.csv", csv_bom, "text/csv")},
                    )
                    self.assertEqual(r_up_csv.status_code, 200, r_up_csv.text)
                    up_data = r_up_csv.json()
                    self.assertEqual(up_data["added"], 1)
                    self.assertEqual(up_data["skipped"], 1)
                    self.assertEqual(up_data["total_custom_entries"], 1)

                    r_owner_apply = client.post(
                        "/api/rewrite/apply",
                        json={
                            "word": "सहर",
                            "display_word": "सहर",
                            "script": "hi",
                            "ipa": "sə.ɦər",
                            "spoken_hi": "स-हर",
                            "spoken_ur": "سَحَر",
                            "spoken_en": "sa-har",
                            "meaning": "dawn",
                        },
                    )
                    self.assertEqual(r_owner_apply.status_code, 200)
                    self.assertEqual(r_owner_apply.json()["scope"], "global")
                    self.assertTrue(r_owner_apply.json()["promoted_global"])
                    self.assertEqual(rw.lookup_rewrite_free("सहर", script="hi")["source"], "trained_tts")

                    r_st = client.get("/api/owner/dictionary/status")
                    self.assertEqual(r_st.status_code, 200)
                    self.assertEqual(r_st.json()["custom_entries_count"], 2)

                    # Also verify JSON custom dictionary upload updates overlay & invalidates caches
                    json_payload = {
                        "entries": [
                            {
                                "word": "कलम",
                                "lang": "hi",
                                "display_word": "क़लम",
                                "ipa": "qə.ləm",
                                "spoken_hi": "क़-लम",
                                "spoken_ur": "قَلَم",
                                "spoken_en": "ka-lam",
                                "meaning": "reed pen",
                            }
                        ]
                    }
                    r_up_json = client.post(
                        "/api/owner/dictionary/upload",
                        files={"file": ("custom.json", json.dumps(json_payload, ensure_ascii=False).encode("utf-8"), "application/json")},
                    )
                    self.assertEqual(r_up_json.status_code, 200, r_up_json.text)
                    self.assertEqual(r_up_json.json()["added"], 1)
                    self.assertEqual(r_up_json.json()["total_custom_entries"], 3)

                    # GET /api/rewrite/lookup on miss NEVER auto-fires resolve_rewrite_capped
                    with (
                        patch.object(rw, "resolve_rewrite_capped", side_effect=AssertionError("Tier 2B auto-fired!")) as _,
                        patch.object(rw, "_lookup_tier2a_online_free", return_value=[]),
                    ):
                        r_miss = client.get("/api/rewrite/lookup", params={"word": "नयाशब्दअनजान", "script": "hi"})
                        self.assertEqual(r_miss.status_code, 200)
                        self.assertFalse(r_miss.json()["found"])
                        self.assertEqual(r_miss.json()["source"], "miss")

        self.assertEqual(locked_fixes_before, (repo_root / "data" / "pronunciation_fixes.json").read_bytes())
        self.assertEqual(locked_anchors_before, (repo_root / "backend" / "veena_anchors.json").read_bytes())

    def test_en_vs_hinglish_precedence_and_urdu_script_preservation(self):
        """
        Regression tests for the two Rewrite ranking fixes:
        1. Exact dict/en/ match (e.g. `pronunciation`) outranks fuzzy dict/hinglish/ (`production` -> प्रॉडक्शन).
        2. Fuzzy cross-language guesses like `pronunciation` -> `production` are rejected.
        3. Urdu script inputs (`خاموشی`) ALWAYS preserve Urdu script as primary display_word.
        4. Unambiguous Hindi nuqta (`खामोशी`) resolves to `ख़ामोशी` while protected `जमाना` stays `जमाना`, and Hinglish `khamoshi` offers `ख़ामोशी` + `خاموشی`.
        """
        en_pr_key = compute_shard_key("en", "pronunciation")
        hl_pr_key = compute_shard_key("hinglish", "pronunciation")
        ur_kh_key = compute_shard_key("ur", "خاموشی")
        hi_kh_key = compute_shard_key("hi", "खामोशी")

        manifest = {
            "version": 1,
            "counts": {"hi": 1, "ur": 1, "en": 1, "hinglish": 1},
            "shard_counts": {"hi": 1, "ur": 1, "en": 1, "hinglish": 1},
            "total_words": 4,
            "total_shards": 4,
            "shards": {k: {"sha256": "x"} for k in (en_pr_key, hl_pr_key, ur_kh_key, hi_kh_key)},
        }
        initial_r2 = {
            DICT_MANIFEST_KEY: json.dumps(manifest).encode("utf-8"),
            OWNER_OVERLAY_KEY: json.dumps({"version": 1, "entries": {}}).encode("utf-8"),
            en_pr_key: encode_gzip_json_bytes({
                "pronunciation": [{"w": "pronunciation", "ipa": "pɹənˌʌnsɪˈeɪʃən"}]
            }),
            hl_pr_key: encode_gzip_json_bytes({
                "production": [{"w": "प्रॉडक्शन", "alt": "پروڈکشن", "rom": "production"}]
            }),
            ur_kh_key: encode_gzip_json_bytes({
                normalize_lookup_key("خاموشی", "ur"): [{"w": "خاموشی", "ipa": "xɑː.moː.ʃiː", "m": "silence"}]
            }),
            hi_kh_key: encode_gzip_json_bytes({
                normalize_lookup_key("खामोशी", "hi"): [{"w": "ख़ामोशी", "ipa": "xɑː.moː.ʃiː", "m": "silence"}]
            }),
        }
        _, up_fn, dl_fn, hd_fn = _setup_mock_r2(initial_r2)

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            with (
                patch.object(sb_svc, "_LOCAL_STORE_PATH", tmp_path / "saas.json"),
                patch.object(sb_svc, "is_supabase_configured", return_value=False),
                patch.object(pstore, "_STORE_LOCAL_PATH", tmp_path / "pstore.json"),
                patch.object(rw, "_LOCAL_QUOTA_PATH", tmp_path / "quota.json"),
                patch.object(r2_mod, "is_r2_configured", return_value=True),
                patch.object(r2_mod, "upload_media_bytes", side_effect=up_fn),
                patch.object(r2_mod, "download_media_bytes_by_key", side_effect=dl_fn),
                patch.object(r2_mod, "head_media_exists_by_key", side_effect=hd_fn),
                patch("requests.get") as mock_get,
                patch("requests.post") as mock_post,
            ):
                # 1. Exact English `pronunciation` under hinglish / auto / en NEVER returns `प्रॉडक्शन`
                for sc in ("hinglish", "auto", "en"):
                    rw.invalidate_rewrite_caches()
                    res_en = rw.lookup_rewrite_free("pronunciation", script=sc)
                    self.assertTrue(res_en["found"])
                    self.assertEqual(res_en["display_word"], "pronunciation", f"Failed for script={sc}: {res_en}")
                    self.assertEqual(res_en["ipa"], "pɹənˌʌnsɪˈeɪʃən")
                    self.assertNotIn("प्रॉडक्शन", [s["display_word"] for s in res_en["suggestions"]])

                # 2. Urdu `خاموشی` preserves Urdu primary script (Devanagari only in alt_script/spoken_hi)
                res_ur = rw.lookup_rewrite_free("خاموشی", script="urdu")
                self.assertTrue(res_ur["found"])
                self.assertEqual(res_ur["display_word"], "خاموشی")
                self.assertTrue(res_ur["spoken_ur"])
                self.assertNotRegex(res_ur["display_word"], r"[\u0900-\u097F]")
                self.assertEqual(res_ur["alt_script"], "ख़ामोशी")
                self.assertEqual(res_ur["ipa"], "xɑː.moː.ʃiː")

                # 3. Unambiguous Hindi nuqta `खामोशी` resolves cleanly to `ख़ामोशी`
                res_hi = rw.lookup_rewrite_free("खामोशी", script="hindi")
                self.assertTrue(res_hi["found"])
                self.assertEqual(res_hi["display_word"], "ख़ामोशी")

                # 4. Hinglish `khamoshi` returns both `ख़ामोशी` and `خاموشی` candidates cleanly
                res_hl = rw.lookup_rewrite_free("khamoshi", script="hinglish")
                self.assertTrue(res_hl["found"])
                sugs = [s["display_word"] for s in res_hl["suggestions"]]
                self.assertIn("ख़ामोशी", sugs)
                self.assertIn("خاموشی", sugs)

                self.assertEqual(mock_get.call_count, 0)
                self.assertEqual(mock_post.call_count, 0)


class TestR2BuilderDryRun(unittest.TestCase):
    def test_streaming_dry_run_builder_fixtures(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            hi_jsonl = root / "hi.jsonl"
            hi_jsonl.write_text(
                "\n".join([
                    json.dumps({"word": "ज़माना", "sounds": [{"ipa": "/zə.mɑː.nɑː/", "roman": "zamānā"}], "senses": [{"glosses": ["era, age"]}], "translations": [{"word": "زمانہ"}]}, ensure_ascii=False),
                    json.dumps({"word": "जमाना", "sounds": [{"ipa": "/dʒə.mɑː.nɑː/"}], "senses": [{"glosses": ["to freeze or curdle"]}]}, ensure_ascii=False),
                ]),
                encoding="utf-8",
            )
            ur_gz = root / "ur.jsonl.gz"
            with gzip.open(ur_gz, "wt", encoding="utf-8") as fh:
                fh.write(json.dumps({"word": "خاموشی", "sounds": [{"ipa": "/xɑː.moː.ʃiː/"}], "senses": [{"glosses": ["silence"]}]}, ensure_ascii=False) + "\n")

            en_uk = root / "en_UK.txt"
            en_uk.write_text("beautiful\t/ˈbjuːtɪfəl/\npoet\t/ˈpəʊɪt/\n", encoding="utf-8")

            dak_tar = root / "dakshina.tar"
            with tarfile.open(dak_tar, "w") as tf:
                hi_tsv = "ख़ामोशी\tkhamoshi\t12\nखामोशी\tkhamoshi\t5\n".encode("utf-8")
                ti1 = tarfile.TarInfo("dakshina_dataset_v1.0/hi/lexicons/hi.translit.sampled.train.tsv")
                ti1.size = len(hi_tsv)
                tf.addfile(ti1, io.BytesIO(hi_tsv))

                ur_tsv = "خاموشی\tkhamoshi\t9\n".encode("utf-8")
                ti2 = tarfile.TarInfo("dakshina_dataset_v1.0/ur/lexicons/ur.translit.sampled.train.tsv")
                ti2.size = len(ur_tsv)
                tf.addfile(ti2, io.BytesIO(ur_tsv))

            out_dir = root / "build_out"
            summary = build_and_upload_r2_dictionary(
                local_dir=out_dir,
                dry_run=True,
                hindi_jsonl=hi_jsonl,
                urdu_jsonl=ur_gz,
                ipa_en_uk=en_uk,
                dakshina_tar=dak_tar,
            )
            self.assertEqual(summary["counts"]["hi"], 2)
            self.assertEqual(summary["counts"]["ur"], 1)
            self.assertEqual(summary["counts"]["en"], 2)
            self.assertGreaterEqual(summary["counts"]["hinglish"], 2)

            # Both ज़माना & जमाना live in single ASCII shard dict/hi/091c.json.gz
            hi_shard = out_dir / "shards" / "dict" / "hi" / "091c.json.gz"
            self.assertTrue(hi_shard.is_file())
            decoded = decode_r2_json_bytes(hi_shard.read_bytes())
            self.assertIn("जमाना", decoded)
            self.assertEqual(len(decoded["जमाना"]), 2)
            self.assertTrue((out_dir / "manifest.json").is_file())

    def test_auto_env_loader_and_check_env_flag(self):
        from scripts.build_and_upload_r2_dict import check_r2_env_status, load_local_env_files
        import contextlib

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / ".env").write_text(
                "\ufeff# comment line\n"
                'export R2_ACCOUNT_ID="file-acct-123"\n'
                "R2_ACCESS_KEY_ID='file-ak-456'\n"
                "R2_SECRET_ACCESS_KEY=file-sk-789\n",
                encoding="utf-8",
            )
            (root / ".env.local").write_text(
                'R2_BUCKET_NAME="local-bucket"\n'
                'R2_ACCOUNT_ID="local-acct-override"\n',
                encoding="utf-8",
            )

            clean_env = {k: "" for k in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET_NAME", "R2_PUBLIC_URL", "R2_ENDPOINT_URL")}
            # Explicit shell value must take highest priority over .env.local / .env
            clean_env["R2_ACCESS_KEY_ID"] = "shell-explicit-ak"
            with patch.dict(os.environ, clean_env, clear=False):
                load_local_env_files(root_dir=root)
                self.assertEqual(os.environ["R2_ACCESS_KEY_ID"], "shell-explicit-ak")
                self.assertEqual(os.environ["R2_ACCOUNT_ID"], "local-acct-override")
                self.assertEqual(os.environ["R2_BUCKET_NAME"], "local-bucket")
                self.assertEqual(os.environ["R2_SECRET_ACCESS_KEY"], "file-sk-789")

                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc_ok = check_r2_env_status(root_dir=root)
                self.assertEqual(rc_ok, 0)
                printed = buf.getvalue()
                self.assertIn("R2_ACCOUNT_ID: SET", printed)
                self.assertIn("R2_ENDPOINT_URL: AUTO (derived from R2_ACCOUNT_ID)", printed)
                self.assertNotIn("local-acct-override", printed)
                self.assertNotIn("file-sk-789", printed)
                self.assertNotIn("shell-explicit-ak", printed)

            # Missing required key -> exit 2
            with patch.dict(os.environ, {k: "" for k in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET_NAME")}, clear=False):
                empty_root = root / "empty"
                empty_root.mkdir()
                buf2 = io.StringIO()
                with contextlib.redirect_stdout(buf2):
                    rc_miss = check_r2_env_status(root_dir=empty_root)
                self.assertEqual(rc_miss, 2)
                self.assertIn("R2_ACCOUNT_ID: MISSING", buf2.getvalue())


if __name__ == "__main__":
    unittest.main()
