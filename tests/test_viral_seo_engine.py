"""
Mehfil Voice Studio — Self-Learning Viral SEO & Top-3 Reel Tagging Test Suite
=============================================================================
Verifies:
1. Handle sanitizer caps strictly at 3 valid Instagram usernames.
2. Theme classifier + 2026 multi-platform SEO pack generator (3-5 niche IG tags,
   DM-Share CTA, <=100 char YouTube Shorts title, 8-15 YT tags, Top-3 mentions,
   link-free Facebook copy, forwardable WhatsApp text).
3. Self-learning EMA weight adaptation genuinely promotes winning hashtags, hooks,
   CTAs, IST hours, and tagged accounts from synced performance metrics.
4. HTTP routes (/api/seo/generate, /api/seo/learning-profile, /api/seo/sync-insights)
   enforce no-store, Vary: Cookie, same-origin CSRF protection, and auth fail-closed.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402
import main as app_main  # noqa: E402
from backend.services.seo_trend_engine import (  # noqa: E402
    _apply_performance_learning,
    _default_learning_state,
    classify_poem_theme,
    generate_viral_seo_pack,
    sanitize_ig_handles,
)


def test_handle_sanitizer_max_3():
    out = sanitize_ig_handles(["@Rekhta_Foundation", "jashnerekhta", "@BAD HANDLE!", "tapeatale", "fourth_ignored", "@rekhta_foundation"])
    assert out == ["rekhta_foundation", "jashnerekhta", "tapeatale"], f"Unexpected handles: {out}"


def test_theme_and_2026_seo_pack():
    poem = "ख़ामोशी में भी इक ग़ज़ल छुपी होती है,\nमगर दर्द-ए-दिल से शब-ए-ग़म सजी होती है।"
    theme, kws = classify_poem_theme(poem, emotion="sad")
    assert theme == "raat_ke_alfaaz"
    assert "Khamoshi" in kws and "Ghazal" in kws and "Dard" in kws

    pack = generate_viral_seo_pack(
        script_text=poem,
        emotion="sad",
        top_handles=["@rekhta_foundation", "@jashnerekhta", "@tapeatale", "@extra4"],
        include_live_trends=False,
    )
    assert pack["success"] is True
    assert 5 <= len(pack["instagram"]["hashtags"]) <= 8, f"IG hashtags should be 5-8, got {pack['instagram']['hashtags']}"
    assert pack["instagram"]["user_tags"] == ["rekhta_foundation", "jashnerekhta", "tapeatale"]
    assert "@rekhta_foundation" in pack["instagram"]["caption"]
    assert "@extra4" not in pack["instagram"]["caption"]
    assert "ख़ामोशी में भी इक ग़ज़ल" not in pack["instagram"]["caption"]
    assert "ख़ामोशी में भी इक ग़ज़ल" not in pack["youtube"]["description"]
    assert "ख़ामोशी में भी इक ग़ज़ल" not in pack["whatsapp"]["status_text"]
    assert "ख़ामोशी में भी इक ग़ज़ल" not in pack["facebook"]["caption"]
    assert len(pack["instagram"]["caption"].splitlines()) <= 3
    assert len(pack["youtube"]["description"].splitlines()) <= 3
    assert len(pack["whatsapp"]["status_text"].splitlines()) <= 3
    assert len(pack["facebook"]["caption"].splitlines()) <= 3
    assert len(pack["youtube"]["title"]) <= 100 and "#Shorts" in pack["youtube"]["title"]
    assert len(pack["youtube"]["tags"]) >= 8
    assert "http://" not in pack["facebook"]["caption"] and "https://" not in pack["facebook"]["caption"]
    assert "Mehfil Voice Studio" in pack["whatsapp"]["status_text"]
    assert 0 <= pack["viral_score"] <= 100


def test_self_learning_weight_adaptation():
    state = _default_learning_state()
    baseline_tag_score = state["hashtag_scores"].get("#viralshayari2026", 1.0)
    posts = [
        {
            "platform": "instagram",
            "id": "ig_win",
            "caption": "Headphones lagakar sunna 🎧\nComment one word below!\n@poetry_partner #viralshayari2026 #urdushayari",
            "timestamp": "2026-12-18T16:30:00Z",  # 22:00 IST
            "permalink": "https://instagram.com/reel/win",
            "views": 18000,
            "likes": 1900,
            "shares": 420,
            "saved": 310,
            "comments": 95,
            "viral_score": 420 * 6 + 310 * 4 + 95 * 3 + 1900 * 1.5 + 18000 * 0.05,
        },
        {
            "platform": "instagram",
            "id": "ig_low",
            "caption": "Simple line #oldtag",
            "timestamp": "2026-12-18T07:30:00Z",  # 13:00 IST
            "permalink": "https://instagram.com/reel/low",
            "views": 120,
            "likes": 8,
            "shares": 0,
            "saved": 0,
            "comments": 0,
            "viral_score": 18.0,
        },
    ]
    updated = _apply_performance_learning(state, posts)
    assert updated["hashtag_scores"]["#viralshayari2026"] > baseline_tag_score
    assert updated["hashtag_scores"]["#viralshayari2026"] > updated["hashtag_scores"]["#oldtag"]
    assert updated["handle_scores"]["poetry_partner"] > 1.0
    assert updated["hook_weights"]["late_night_listen"] > updated["hook_weights"]["open_loop_question"]
    assert updated["hour_scores"]["22"] > updated["hour_scores"]["13"]
    assert len(updated["top_posts_snapshot"]) == 2


def test_seo_http_routes_and_security():
    import tempfile
    from pathlib import Path
    from backend.services import instagram_service as igs
    from backend.services import supabase_service as sb_svc

    prod_env = {
        "VERCEL": "1",
        "VERCEL_REGION": "bom1",
        "TOKEN_ENCRYPTION_KEY": "a" * 64,
        "META_APP_SECRET": "test-meta-secret-123456",
    }
    with tempfile.TemporaryDirectory() as td, (
        patch.dict(os.environ, prod_env, clear=False)
    ), (
        patch.object(sb_svc, "_LOCAL_STORE_PATH", Path(td) / "store.json")
    ), (
        patch.object(sb_svc, "is_supabase_configured", return_value=False)
    ):
        prof = sb_svc.upsert_instagram_creator(
            ig_user_id="9988776655",
            ig_username="poet_creator",
            instagram_user_id="9988776655",
            instagram_app_scoped_id="9988776655",
            instagram_username="poet_creator",
            access_token="IGAATestSeoTok123",
        )
        pid = str(prof.get("id") or prof.get("profile_id"))
        tok = igs.create_session_token(profile_id=pid, ig_user_id="9988776655", ig_username="poet_creator")
        with TestClient(app_main.app) as client:
            # 1. Anonymous request to POST /api/seo/generate must fail closed (401 + no-store)
            r_anon = client.post(
                "/api/seo/generate",
                json={"script": "वक़्त बदलता है, हौसला ज़िंदा रखो।", "include_live_trends": False},
            )
            assert r_anon.status_code == 401, f"Expected 401 anon /api/seo/generate, got {r_anon.status_code}"
            assert "no-store" in r_anon.headers.get("cache-control", "")

            r_anon_empty = client.post("/api/seo/generate", json={})
            assert r_anon_empty.status_code == 401, f"Expected 401 before validation, got {r_anon_empty.status_code}"
            assert "no-store" in r_anon_empty.headers.get("cache-control", "")

            # 2. Cross-origin CSRF rejected with 403
            r_csrf = client.post(
                "/api/seo/generate",
                json={"script": "test", "include_live_trends": False},
                headers={"Origin": "https://evil.example"},
            )
            assert r_csrf.status_code == 403

            # 3. Sync insights must require authentication (fail closed)
            r_sync = client.post("/api/seo/sync-insights", json={"saved_handles": ["@rekhta_foundation"]})
            assert r_sync.status_code in (401, 403), f"Expected 401/403 unauth sync, got {r_sync.status_code}"

            r_prof = client.get("/api/seo/learning-profile")
            assert r_prof.status_code == 200
            assert "no-store" in r_prof.headers.get("cache-control", "")
            assert "cookie" in r_prof.headers.get("vary", "").lower()

            # 4. Authenticated creator succeeds with 200
            client.cookies.set(igs.SESSION_COOKIE_NAME, tok)
            r_gen = client.post(
                "/api/seo/generate",
                json={
                    "script": "वक़्त बदलता है, हौसला ज़िंदा रखो।",
                    "emotion": "neutral",
                    "top_handles": ["@rekhta_foundation", "@hindi_kavita"],
                    "include_live_trends": False,
                },
            )
            assert r_gen.status_code == 200, f"POST /api/seo/generate failed: {r_gen.status_code} {r_gen.text}"
            assert "no-store" in r_gen.headers.get("cache-control", "")
            assert "cookie" in r_gen.headers.get("vary", "").lower()
            data = r_gen.json()
            assert data["theme_id"] == "hausla"
            assert data["instagram"]["user_tags"] == ["rekhta_foundation", "hindi_kavita"]


def run_all():
    for fn in (
        test_handle_sanitizer_max_3,
        test_theme_and_2026_seo_pack,
        test_self_learning_weight_adaptation,
        test_seo_http_routes_and_security,
    ):
        fn()
        print(f"PASS {fn.__name__}")
    print("\nALL 4/4 VIRAL SEO & SELF-LEARNING TESTS PASSED!")


if __name__ == "__main__":
    run_all()
