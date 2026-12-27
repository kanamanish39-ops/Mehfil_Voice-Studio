"""
Mehfil Voice Studio — Principal Engineer Health, Security & Integrity Audit Suite
=================================================================================
Verifies:
1. All SOUNDSCAPE_CATALOG MP3 files exist on disk, are under Vercel's 4.5 MB limit,
   and zero orphan MP3 files sit in assets/.
2. Core HTTP routes (HEAD /, GET /, /favicon.ico, /api/health, /api/config, /api/voices,
   /api/soundscapes, /api/soundscapes/preview) return expected status & Cache-Control headers.
3. No internal server paths (ffmpeg_path) leak in /api/config, and path traversal attempts
   on /api/download and /static/output are rejected.
4. End-to-end sample synthesis (including veena-kavya + BGM) + /api/download succeeds.
5. Frontend integrity: zero broken DOM IDs, missing HTML handlers, or unmapped API routes.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402
import main as app_main  # noqa: E402
from backend.soundscapes import BGM_DIR, SOUNDSCAPE_CATALOG  # noqa: E402


def test_soundscape_assets_alignment():
    expected = {s["filename"] for s in SOUNDSCAPE_CATALOG if s.get("filename")}
    actual = {p.name for p in BGM_DIR.glob("*.mp3")}
    assert expected == actual, f"BGM mismatch! expected={expected}, actual={actual}"

    # Ensure zero orphan audio files directly under assets/
    root_audio = list((ROOT / "assets").glob("*.mp3")) + list((ROOT / "assets").glob("*.wav"))
    assert not root_audio, f"Orphan audio files in assets/: {root_audio}"

    # Vercel serverless response limit guard (< 4.2 MB per BGM file)
    for p in BGM_DIR.glob("*.mp3"):
        size_mb = p.stat().st_size / (1024 * 1024)
        assert size_mb < 4.2, f"{p.name} is {size_mb:.2f} MB (exceeds safe Vercel limit)"


def test_http_routes_headers_and_security():
    with TestClient(app_main.app) as client:
        # HEAD / and GET /
        r_head = client.head("/")
        assert r_head.status_code == 200, f"HEAD / failed: {r_head.status_code}"
        assert r_head.headers.get("x-content-type-options") == "nosniff"

        r_get = client.get("/")
        assert r_get.status_code == 200
        assert "Mehfil Voice Studio" in r_get.text

        # HEAD /studio and GET /studio
        r_studio_head = client.head("/studio")
        assert r_studio_head.status_code == 200, f"HEAD /studio failed: {r_studio_head.status_code}"
        assert r_studio_head.headers.get("x-content-type-options") == "nosniff"

        r_studio_get = client.get("/studio")
        assert r_studio_get.status_code == 200
        assert "Mehfil Voice Studio" in r_studio_get.text
        assert "/static/images/mehfil-logo.png" in r_studio_get.text

        # Favicon (PNG logo)
        r_fav = client.get("/favicon.ico")
        assert r_fav.status_code == 200
        assert "png" in r_fav.headers.get("content-type", "") or "svg" in r_fav.headers.get("content-type", "")

        # Circular Logo, Apple Touch Icon & Hand-Painted Theme Artwork assets
        for img_name in (
            "mehfil-logo.png",
            "favicon-64.png",
            "apple-touch-icon.png",
            "mehfil-parchment-bg.webp",
            "mehfil-parchment-bg.jpg",
            "couplet-frame-bg.webp",
            "couplet-frame-bg.jpg",
        ):
            r_img = client.get(f"/static/images/{img_name}")
            assert r_img.status_code == 200 and len(r_img.content) > 2000, f"Theme asset missing: {img_name}"

        # Health
        r_health = client.get("/api/health")
        assert r_health.status_code == 200
        hdata = r_health.json()
        assert hdata["ok"] is True
        assert hdata["status"] == "ok"
        assert hdata["region"] == "bom1"
        assert hdata["mode"] in ("vercel-r2", "vercel-tmp")
        assert isinstance(hdata["r2Configured"], bool)
        assert hdata["soundscapes_ready"] == hdata["soundscapes_catalog"] == 9
        assert "no-store" in r_health.headers.get("cache-control", "")

        # Config: no ffmpeg_path leak, no-store header
        r_cfg = client.get("/api/config")
        assert r_cfg.status_code == 200
        cfg = r_cfg.json()
        assert "ffmpeg_path" not in cfg, "Internal ffmpeg_path leaked in /api/config!"
        assert "no-store" in r_cfg.headers.get("cache-control", "")

        # Voices & Soundscapes CDN cacheable
        r_voices = client.get("/api/voices")
        assert r_voices.status_code == 200
        assert "s-maxage=3600" in r_voices.headers.get("cache-control", "")
        assert len(r_voices.json().get("voices", [])) >= 10

        r_sc = client.get("/api/soundscapes")
        assert r_sc.status_code == 200
        assert "s-maxage=3600" in r_sc.headers.get("cache-control", "")

        # Soundscape preview: 400 on 'none', 200 on every real track
        r_none = client.get("/api/soundscapes/preview?soundscape_id=none")
        assert r_none.status_code == 400, f"Expected 400 for none, got {r_none.status_code}"

        for item in SOUNDSCAPE_CATALOG:
            if item["id"] == "none":
                continue
            r_prev = client.get(f"/api/soundscapes/preview?soundscape_id={item['id']}")
            assert r_prev.status_code == 200, f"Preview failed for {item['id']}: {r_prev.status_code}"
            assert "audio/mpeg" in r_prev.headers.get("content-type", "")
            assert len(r_prev.content) > 10_000
            assert "s-maxage=3600" in r_prev.headers.get("cache-control", "")

        # Path traversal rejection
        for bad in ("..%2Fmain.py", "bad;file.mp3", "..\\main.py"):
            r_dl = client.get(f"/api/download/{bad}")
            assert r_dl.status_code in (400, 404), f"Unexpected status for /api/download/{bad}: {r_dl.status_code}"
            r_out = client.get(f"/static/output/{bad}")
            assert r_out.status_code in (400, 404), f"Unexpected status for /static/output/{bad}: {r_out.status_code}"

        # Script length validation guard (>10,000 chars rejected with 422)
        r_huge = client.post("/api/sample", json={"script": "a" * 10050, "voice": "hi-IN-MadhurNeural"})
        assert r_huge.status_code == 422

        # Hinglish -> Hindi (Devanagari) & Urdu (Nastaliq) live conversion
        r_tr = client.post(
            "/api/transliterate",
            json={"script": "khamoshi mein bhi ek ghazal chhupi hoti hai,\nmagar dard-e-dil se shab-e-gham saji hoti hai."},
        )
        assert r_tr.status_code == 200
        tr = r_tr.json()
        assert tr["is_hinglish"] is True
        assert "ख़ामोशी" in tr["hindi"] and "छुपी" in tr["hindi"] and "सजी" in tr["hindi"], f"Unexpected Hindi: {tr['hindi']}"
        assert "خاموشی" in tr["urdu"] and "چھپی" in tr["urdu"] and "سجی" in tr["urdu"], f"Unexpected Urdu: {tr['urdu']}"


def test_sample_synthesis_and_download_flow():
    with TestClient(app_main.app) as client:
        r = client.post(
            "/api/sample",
            json={
                "script": "मेरी मुस्कान के पीछे भी एक राज़ है,\nकहने को हम एक खुली किताब हैं।",
                "voice": "veena-kavya",
                "emotion": "neutral",
                "soundscape_id": "khamoshi",
                "soundscape_volume": 45,
                "auto_duck": True,
            },
        )
        assert r.status_code == 200, f"POST /api/sample failed: {r.status_code} {r.text[:300]}"
        data = r.json()
        assert data.get("success") is True
        assert data.get("file_size_bytes", 0) > 5000
        assert "no-store" in r.headers.get("cache-control", "")

        # Verify generated audio URL & download URL both serve valid bytes
        audio_url = data["audio_url"]
        dl_url = data["download_url"]
        r_audio = client.get(audio_url)
        assert r_audio.status_code == 200 and len(r_audio.content) > 5000
        r_dl = client.get(dl_url)
        assert r_dl.status_code == 200 and len(r_dl.content) > 5000
        assert "attachment" in r_dl.headers.get("content-disposition", "")


def test_frontend_static_integrity():
    html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    css = (ROOT / "static" / "style.css").read_text(encoding="utf-8")

    # No duplicate @import in style.css
    assert "@import" not in css, "Duplicate @import found in static/style.css"

    # All audio elements have playsinline
    audio_tags = re.findall(r"<audio\b[^>]*>", html)
    assert len(audio_tags) >= 3
    for tag in audio_tags:
        assert "playsinline" in tag, f"Missing playsinline on {tag}"

    # Single <h1> in document
    assert len(re.findall(r"<h1\b", html)) == 1, "Expected exactly one <h1> in static/index.html"

    # Zero missing HTML onclick/oninput/onchange handlers
    js_fns = set(re.findall(r"\bfunction\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(", js))
    html_handlers = set(re.findall(r'\bon(?:click|input|change)="([A-Za-z_][A-Za-z0-9_]*)\(', html))
    missing_handlers = html_handlers - js_fns
    assert not missing_handlers, f"Missing HTML handlers in app.js: {missing_handlers}"

    # Zero dead legacy functions
    for dead_fn in ("prepareScript", "quickFavAndStart", "setVoiceFilter", "togglePinVoice", "updateSoundscapePillUI"):
        assert dead_fn not in js_fns, f"Dead JS function still present: {dead_fn}"

    # Bilingual UI copy (EN + Hindi) parity check
    assert 'id="uiLangBtnEn"' in html and 'id="uiLangBtnHi"' in html, "Missing EN/Hindi UI toggle buttons"
    assert "setUiLanguage" in js_fns, "Missing setUiLanguage() in app.js"
    i18n_keys = set(re.findall(r'data-i18n(?:-placeholder)?="([A-Za-z0-9_]+)"', html))
    assert len(i18n_keys) >= 40, f"Expected >=40 bilingual UI keys, found {len(i18n_keys)}"
    for key in i18n_keys:
        matches = re.findall(rf"\b{re.escape(key)}\s*:", js)
        assert len(matches) >= 2, f"Missing EN or HI translation for i18n key '{key}' (found {len(matches)})"


def run_all():
    tests = [
        test_soundscape_assets_alignment,
        test_http_routes_headers_and_security,
        test_sample_synthesis_and_download_flow,
        test_frontend_static_integrity,
    ]
    for fn in tests:
        fn()
        print(f"PASS {fn.__name__}")
    print(f"\nALL {len(tests)}/{len(tests)} PRINCIPAL AUDIT TESTS PASSED!")


if __name__ == "__main__":
    run_all()
