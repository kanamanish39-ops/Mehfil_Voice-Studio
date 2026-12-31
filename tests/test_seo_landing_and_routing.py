"""
Mehfil Voice Studio - Editorial About Homepage (/), Studio Split (/studio), Guides & Discovery Proof (S1-S10)
"""

from __future__ import annotations

import json
import os
import re
import struct
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent


class _HtmlInspector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.seen_ids: list[str] = []
        self.dup_ids: list[str] = []
        self.media_missing_playsinline: list[str] = []
        self.metas: list[dict[str, str]] = []
        self.links: list[dict[str, str]] = []
        self.hrefs: list[str] = []
        self.json_ld_blocks: list[str] = []
        self._in_json_ld = False
        self._cur_json_ld: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        d = {k: (v or "") for k, v in attrs}
        if tag == "meta":
            self.metas.append(d)
        elif tag == "link":
            self.links.append(d)
        elif tag == "a" and d.get("href"):
            self.hrefs.append(d["href"])
        elif tag == "script" and (d.get("type") or "").lower() == "application/ld+json":
            self._in_json_ld = True
            self._cur_json_ld = []

        el_id = d.get("id", "")
        if el_id:
            if el_id in self.seen_ids:
                self.dup_ids.append(el_id)
            self.seen_ids.append(el_id)

        if tag in ("audio", "video") and "playsinline" not in d:
            self.media_missing_playsinline.append(el_id or tag)

    def handle_data(self, data: str) -> None:
        if self._in_json_ld:
            self._cur_json_ld.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._in_json_ld:
            self.json_ld_blocks.append("".join(self._cur_json_ld))
            self._in_json_ld = False
            self._cur_json_ld = []


def _parse_html(html_text: str) -> _HtmlInspector:
    parser = _HtmlInspector()
    parser.feed(html_text)
    return parser


class TestSeoLandingAndRouting(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if str(ROOT_DIR) not in sys.path:
            sys.path.insert(0, str(ROOT_DIR))
        import main as app_main

        cls.app_main = app_main
        cls.client = TestClient(app_main.app, base_url="https://localhost")

    def test_01_public_routes_get_head_canonicals_jsonld_and_dom_hygiene(self) -> None:
        """S1-S4, S7, S9: GET/HEAD return 200 with nosniff, canonical, valid JSON-LD, 0 dup IDs, and 100% playsinline."""
        from backend.seo_content import AUTHOR_PEN_NAME, HOMEPAGE_FAQS, get_seo_guides

        expected_canonicals = {
            "/": "https://mehfilvoicestudio.com/",
            "/studio": "https://mehfilvoicestudio.com/studio",
            "/guides": "https://mehfilvoicestudio.com/guides",
            "/privacy-policy": "https://mehfilvoicestudio.com/privacy-policy",
            "/privacy": "https://mehfilvoicestudio.com/privacy-policy",
            "/terms": "https://mehfilvoicestudio.com/terms",
            "/terms-of-service": "https://mehfilvoicestudio.com/terms",
            "/contact": "https://mehfilvoicestudio.com/contact",
        }
        for guide in get_seo_guides():
            slug = guide["slug"]
            expected_canonicals[f"/guides/{slug}"] = f"https://mehfilvoicestudio.com/guides/{slug}"

        for route, expected_canonical in expected_canonicals.items():
            for method in ("get", "head"):
                resp = getattr(self.client, method)(route, follow_redirects=False)
                self.assertEqual(resp.status_code, 200, f"{method.upper()} {route} -> {resp.status_code}")
                self.assertEqual((resp.headers.get("x-content-type-options") or "").lower(), "nosniff")

            body = self.client.get(route).text
            parsed = _parse_html(body)
            self.assertEqual(parsed.dup_ids, [], f"Duplicate IDs on {route}: {parsed.dup_ids}")
            self.assertEqual(parsed.media_missing_playsinline, [], f"Missing playsinline on {route}")

            canon_hrefs = [ln.get("href") for ln in parsed.links if ln.get("rel") == "canonical"]
            self.assertEqual(canon_hrefs, [expected_canonical], f"Canonical mismatch on {route}: {canon_hrefs}")

            self.assertGreaterEqual(len(parsed.json_ld_blocks), 1, f"Missing JSON-LD on {route}")
            for raw_ld in parsed.json_ld_blocks:
                self.assertNotIn("</", raw_ld, f"Unescaped '</' inside JSON-LD on {route}")
                decoded = json.loads(raw_ld.replace("<\\/", "</"))
                self.assertIsInstance(decoded, dict)

            if route == "/":
                self.assertIn(AUTHOR_PEN_NAME, body)
                all_faq_questions = []
                for raw_ld in parsed.json_ld_blocks:
                    doc = json.loads(raw_ld.replace("<\\/", "</"))
                    nodes = doc.get("@graph", []) if isinstance(doc.get("@graph"), list) else [doc]
                    for node in nodes:
                        if isinstance(node, dict) and node.get("@type") == "FAQPage":
                            all_faq_questions.extend(node.get("mainEntity") or [])
                self.assertEqual(len(all_faq_questions), len(HOMEPAGE_FAQS))

    def test_02_zero_broken_internal_links_across_editorial_pages(self) -> None:
        """S9: Crawl every internal link across /, /guides, guides detail, and legal pages to confirm zero broken targets."""
        from backend.seo_content import get_seo_guides

        pages_to_crawl = ["/", "/guides", "/privacy-policy", "/terms", "/contact"] + [
            f"/guides/{g['slug']}" for g in get_seo_guides()
        ]
        checked_targets: set[str] = set()
        for page_route in pages_to_crawl:
            parsed = _parse_html(self.client.get(page_route).text)
            for href in parsed.hrefs:
                if not href.startswith("/") or href.startswith("//"):
                    continue
                clean_target = href.split("#", 1)[0]
                if not clean_target or clean_target in checked_targets:
                    continue
                checked_targets.add(clean_target)
                r = self.client.get(clean_target, follow_redirects=False)
                self.assertIn(
                    r.status_code,
                    (200, 301, 302),
                    f"Broken internal link {clean_target} discovered on {page_route} (HTTP {r.status_code})",
                )
        self.assertIn("/studio", checked_targets)
        self.assertIn("/guides", checked_targets)

    def test_03_pwa_redirect_trailing_slash_404_and_studio_header_contract(self) -> None:
        """S1, S3: Verify PWA ?source=pwa redirect, 301 trailing slashes, real 404 on unknown guides, and /studio headers/links."""
        for method in ("get", "head"):
            r_pwa = getattr(self.client, method)("/?source=pwa", follow_redirects=False)
            self.assertEqual(r_pwa.status_code, 302)
            self.assertEqual(r_pwa.headers.get("location"), "/studio?source=pwa")
            self.assertIn("no-store", (r_pwa.headers.get("cache-control") or "").lower())

            r_studio_slash = getattr(self.client, method)("/studio/", follow_redirects=False)
            self.assertEqual(r_studio_slash.status_code, 301)
            self.assertEqual(r_studio_slash.headers.get("location"), "/studio")

            r_guides_slash = getattr(self.client, method)("/guides/", follow_redirects=False)
            self.assertEqual(r_guides_slash.status_code, 301)
            self.assertEqual(r_guides_slash.headers.get("location"), "/guides")

            r_missing = getattr(self.client, method)("/guides/does-not-exist-999", follow_redirects=False)
            self.assertEqual(r_missing.status_code, 404)

        missing_html = self.client.get("/guides/does-not-exist-999").text
        missing_parsed = _parse_html(missing_html)
        robots_meta = next((m.get("content", "") for m in missing_parsed.metas if m.get("name") == "robots"), "")
        self.assertIn("noindex", robots_meta.lower())

        r_studio = self.client.get("/studio")
        self.assertEqual(r_studio.status_code, 200)
        cc = (r_studio.headers.get("cache-control") or "").lower()
        self.assertIn("no-cache", cc)
        self.assertIn("must-revalidate", cc)
        studio_html = r_studio.text
        studio_parsed = _parse_html(studio_html)
        self.assertIn("/", studio_parsed.hrefs)
        self.assertIn("/guides", studio_parsed.hrefs)
        self.assertIn("navTabStudio", studio_parsed.seen_ids)
        self.assertIn("quickFavMenuBtn", studio_parsed.seen_ids)
        self.assertIn("navTabGuides", studio_parsed.seen_ids)
        self.assertIn("userAccountBar", studio_parsed.seen_ids)
        self.assertIn("byokVaultDialog", studio_parsed.seen_ids)
        self.assertIn('href="/api/auth/instagram/login?next=/studio"', studio_html)
        self.assertIn('href="/api/auth/youtube/login?next=/studio"', studio_html)

    def test_04_manifest_og_card_founder_note_discovery_docs_and_oauth_defaults(self) -> None:
        """S1, S2, S5, S9: Verify manifest start_url, OG PNG bytes, verbatim Founder's Note (M4N15H), discovery files & OAuth /studio defaults."""
        manifest = self.client.get("/manifest.webmanifest").json()
        self.assertEqual(manifest.get("start_url"), "/studio?source=pwa")
        self.assertEqual(manifest.get("id"), "/")
        self.assertEqual(manifest.get("scope"), "/")

        og_path = ROOT_DIR / "static" / "icons" / "og-card.png"
        self.assertTrue(og_path.is_file())
        og_bytes = og_path.read_bytes()
        self.assertTrue(og_bytes.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(og_bytes[12:16], b"IHDR")
        self.assertEqual(struct.unpack(">II", og_bytes[16:24]), (1200, 630))
        self.assertLess(len(og_bytes), 150 * 1024)

        home_html = self.client.get("/").text
        self.assertIn("I didn't set out to build a software tool", home_html)
        self.assertIn("&mdash; M4N15H", home_html)
        self.assertIn("@mehfilvoicestudio", home_html)
        self.assertIn("/static/seo.css", home_html)
        self.assertIn("/studio?sample=nuqta-ghazal", home_html)
        self.assertIn("/studio?sample=hinglish-couplet", home_html)
        self.assertIn("/studio?sample=hindi-story", home_html)

        seo_css = (ROOT_DIR / "static" / "seo.css").read_text(encoding="utf-8")
        self.assertIn("/static/images/mehfil-parchment-bg.webp", seo_css)
        self.assertIn("/static/images/mehfil-parchment-bg.jpg", seo_css)
        self.assertIn("rgba(252, 247, 236, 0.90)", seo_css)
        self.assertRegex(seo_css, r"@media\s*\(pointer:\s*coarse\)[\s\S]*?background-attachment:\s*scroll")

        app_js = (ROOT_DIR / "static" / "app.js").read_text(encoding="utf-8")
        pub_js = (ROOT_DIR / "static" / "publish_ui.js").read_text(encoding="utf-8")
        self.assertIn("MEHFIL_SAMPLE_PRESETS", app_js)
        self.assertIn('replaceState(null, "", "/studio")', app_js)
        self.assertIn('replaceState(null, "", "/studio")', pub_js)

        from backend.seo_content import get_seo_guides
        from backend.services.auth_guard import sanitize_redirect_path

        self.assertEqual(sanitize_redirect_path(None), "/studio")
        self.assertEqual(sanitize_redirect_path("//evil.example"), "/studio")
        self.assertEqual(sanitize_redirect_path("https://evil.example"), "/studio")

        for method in ("get", "head"):
            for endpoint in ("/sitemap.xml", "/robots.txt", "/llms.txt", "/ads.txt"):
                resp = getattr(self.client, method)(endpoint)
                self.assertEqual(resp.status_code, 200, f"{method.upper()} {endpoint} failed")

        sitemap_xml = self.client.get("/sitemap.xml").text
        robots_txt = self.client.get("/robots.txt").text
        llms_txt = self.client.get("/llms.txt").text
        self.assertIn("<loc>https://mehfilvoicestudio.com/</loc>", sitemap_xml)
        self.assertIn("<loc>https://mehfilvoicestudio.com/studio</loc>", sitemap_xml)
        self.assertIn("<loc>https://mehfilvoicestudio.com/guides</loc>", sitemap_xml)
        self.assertNotIn("/privacy?", sitemap_xml)
        self.assertIn("Sitemap: https://mehfilvoicestudio.com/sitemap.xml", robots_txt)
        self.assertIn("Disallow: /api/", robots_txt)
        for guide in get_seo_guides():
            self.assertIn(guide["slug"], sitemap_xml)
            self.assertIn(guide["slug"], llms_txt)
            self.assertIn(guide["title"], llms_txt)

        from backend.services.instagram_service import create_ig_state_token, verify_ig_state_token
        from backend.services.youtube_service import create_youtube_state_token, verify_youtube_state_token

        with patch.dict(
            os.environ,
            {
                "PUBLISH_OAUTH_STATE_SECRET": "test-state-secret-key-at-least-32-chars",
                "AUTH_SESSION_SECRET": "test-auth-secret-key-at-least-32-chars",
                "OAUTH_TOKEN_ENCRYPTION_KEY": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
            },
            clear=False,
        ):
            ig_tok = create_ig_state_token("csrf-state-123")
            yt_tok = create_youtube_state_token("csrf-state-456")
            self.assertEqual(verify_ig_state_token(ig_tok)["next"], "/studio")
            self.assertEqual(verify_youtube_state_token(yt_tok)["next"], "/studio")

    def test_05_guide_word_counts_file_driven_auto_upgrade_and_lazy_badge_counter(self) -> None:
        """S3, S9: Every JSON guide has >= 900 words, dropping a new JSON file auto-wires everywhere, and badge degrades safely."""
        import shutil
        import tempfile
        import backend.seo_content as seo_content

        seo_content.clear_seo_guides_cache()
        guides = seo_content.get_seo_guides()
        self.assertEqual(len(guides), 5)
        for guide in guides:
            wc = seo_content.get_guide_word_count(guide)
            self.assertGreaterEqual(wc, 900, f"Guide {guide['slug']} has only {wc} words (< 900)")

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            for src_json in (ROOT_DIR / "data" / "seo_guides").glob("*.json"):
                shutil.copy2(src_json, tmp_path / src_json.name)
            dropped_slug = "test-izafat-auto-discovered-guide"
            (tmp_path / "99-test-auto-guide.json").write_text(
                json.dumps({
                    "slug": dropped_slug,
                    "title": "Auto Discovered Izafat & Poetry Cadence Test Guide",
                    "short_title": "Auto Discovered Test Guide",
                    "description": "Verifies dropping a standalone JSON guide automatically populates all endpoints.",
                    "category": "Test Automation",
                    "published_date": "2026-12-27",
                    "updated_date": "2026-12-27",
                    "sections": [{"id": "intro", "heading": "Auto Section", "html": "<p>Test body content.</p>"}],
                }),
                encoding="utf-8",
            )
            with patch.object(seo_content, "SEO_GUIDES_DIR", tmp_path):
                seo_content.clear_seo_guides_cache()
                try:
                    self.assertEqual(len(seo_content.get_seo_guides()), 6)
                    self.assertIn(dropped_slug, self.client.get("/").text)
                    self.assertIn(dropped_slug, self.client.get("/guides").text)
                    self.assertEqual(self.client.get(f"/guides/{dropped_slug}").status_code, 200)
                    self.assertIn(dropped_slug, self.client.get("/sitemap.xml").text)
                    self.assertIn(dropped_slug, self.client.get("/llms.txt").text)
                finally:
                    seo_content.clear_seo_guides_cache()

        seo_content.get_verified_pronunciation_rule_count.cache_clear()
        try:
            badge = seo_content.get_floored_rule_badge_text()
            self.assertRegex(badge, r"^\d+\+ Verified Fixes$")
            with patch.object(Path, "read_text", side_effect=OSError("simulated read error")):
                seo_content.get_verified_pronunciation_rule_count.cache_clear()
                fallback_badge = seo_content.get_floored_rule_badge_text()
                self.assertEqual(fallback_badge, "50+ Verified Fixes")
        finally:
            seo_content.get_verified_pronunciation_rule_count.cache_clear()

    def test_06_adsense_editorial_only_and_indexnow_security(self) -> None:
        """S4, S8, S9: AdSense stays strictly editorial-only; invalid IDs fail closed; IndexNow requires Owner + CSRF."""
        from backend.services.user_auth import USER_SESSION_COOKIE_NAME, issue_user_session_token

        pub_raw = "ca-pub-1234567890123456"
        with patch.dict(os.environ, {"ADSENSE_PUBLISHER_ID": pub_raw}, clear=False):
            for allowed in ("/", "/guides", "/guides/nuqta-pronunciation-guide-hindi-urdu-shayari"):
                html = self.client.get(allowed).text
                self.assertIn('name="google-adsense-account" content="ca-pub-1234567890123456"', html)
                self.assertIn("pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-pub-1234567890123456", html)

            ads_txt = self.client.get("/ads.txt").text.strip()
            self.assertEqual(ads_txt, "google.com, pub-1234567890123456, DIRECT, f08c47fec0942fa0")

            for forbidden in ("/studio", "/privacy-policy", "/privacy", "/terms", "/contact", "/guides/missing-page"):
                html = self.client.get(forbidden).text
                self.assertNotIn("google-adsense-account", html, f"AdSense meta leaked onto {forbidden}")
                self.assertNotIn("googlesyndication.com", html, f"AdSense script leaked onto {forbidden}")

        with patch.dict(os.environ, {"ADSENSE_PUBLISHER_ID": 'pub-123"><script>alert(1)</script>'}, clear=False):
            bad_home = self.client.get("/").text
            self.assertNotIn("googlesyndication.com", bad_home)
            self.assertNotIn("<script>alert(1)</script>", bad_home)

        with patch.dict(os.environ, {"INDEXNOW_KEY": "mehfil-indexnow-key-12345678"}, clear=False):
            r_key = self.client.get("/mehfil-indexnow-key-12345678.txt")
            self.assertEqual(r_key.status_code, 200)
            self.assertEqual(r_key.text.strip(), "mehfil-indexnow-key-12345678")

        with patch.dict(os.environ, {"INDEXNOW_KEY": "robots"}, clear=False):
            r_rob = self.client.get("/robots.txt")
            self.assertEqual(r_rob.status_code, 200)
            self.assertIn("User-agent:", r_rob.text)

        # POST /api/seo/ping-indexnow security + mocked push
        r_anon = self.client.post(
            "/api/seo/ping-indexnow",
            headers={"Origin": "https://localhost", "X-Requested-With": "XMLHttpRequest"},
        )
        self.assertIn(r_anon.status_code, (401, 403))

        env_auth = {
            "AUTH_SESSION_SECRET": "test-session-secret-0123456789abcdef0123456789abcdef",
            "OWNER_EMAILS": "owner@mehfil.example",
            "INDEXNOW_KEY": "mehfil-indexnow-key-12345678",
        }
        with patch.dict(os.environ, env_auth, clear=False):
            non_owner_tok = issue_user_session_token({"uid": "google:non-owner", "email": "guest@mehfil.example", "name": "Guest"})
            owner_tok = issue_user_session_token({"uid": "google:owner", "email": "owner@mehfil.example", "name": "M4N15H"})

            c_guest = TestClient(self.app_main.app, base_url="https://localhost")
            c_guest.cookies.set(USER_SESSION_COOKIE_NAME, non_owner_tok)
            r_guest = c_guest.post(
                "/api/seo/ping-indexnow",
                headers={"Origin": "https://localhost", "X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(r_guest.status_code, 403)

            c_owner = TestClient(self.app_main.app, base_url="https://localhost")
            c_owner.cookies.set(USER_SESSION_COOKIE_NAME, owner_tok)
            r_no_csrf = c_owner.post("/api/seo/ping-indexnow")
            self.assertEqual(r_no_csrf.status_code, 403)

            captured_payload: dict = {}

            class _FakeAsyncClient:
                def __init__(self, *a, **kw) -> None:
                    pass

                async def __aenter__(self):
                    return self

                async def __aexit__(self, *a):
                    return False

                async def post(self, url, json=None, **kw):
                    captured_payload["url"] = url
                    captured_payload["json"] = json
                    return SimpleNamespace(status_code=200)

            import httpx

            with patch.object(httpx, "AsyncClient", _FakeAsyncClient):
                r_ok = c_owner.post(
                    "/api/seo/ping-indexnow",
                    headers={"Origin": "https://localhost", "X-Requested-With": "XMLHttpRequest"},
                )
            self.assertEqual(r_ok.status_code, 200)
            res_json = r_ok.json()
            self.assertTrue(res_json.get("success"))
            self.assertEqual(captured_payload.get("url"), "https://api.indexnow.org/indexnow")
            self.assertEqual(captured_payload["json"]["key"], "mehfil-indexnow-key-12345678")
            self.assertEqual(res_json["submitted_urls"], len(captured_payload["json"]["urlList"]))

    def test_07_cold_start_clean_and_locked_files_intact(self) -> None:
        """S10: Cold-start import main & new SEO modules stay light (zero ML libs, zero PIL/scripts in SEO/main), and locked assets stay intact."""
        for src_rel in ("main.py", "backend/seo_content.py", "backend/services/seo_pages.py"):
            src_text = (ROOT_DIR / src_rel).read_text(encoding="utf-8")
            self.assertNotIn("import PIL", src_text, f"PIL imported in {src_rel}")
            self.assertNotIn("from PIL", src_text, f"PIL imported in {src_rel}")
            self.assertNotIn("import numpy", src_text, f"numpy imported in {src_rel}")
            self.assertNotIn("from numpy", src_text, f"numpy imported in {src_rel}")
            self.assertNotIn("scripts.build_promo_video", src_text, f"build_promo_video imported in {src_rel}")

        proc_seo = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                (
                    "import json, sys, backend.seo_content, backend.services.seo_pages; "
                    "heavy = ('PIL', 'numpy', 'torch', 'torchaudio', 'TTS', 'transformers', 'tensorflow', 'cv2', 'librosa', 'scipy', 'spacy'); "
                    "loaded = [m for m in heavy if any(k == m or k.startswith(m + '.') for k in sys.modules)]; "
                    "print(json.dumps({'heavy_loaded': loaded}))"
                ),
            ],
            cwd=str(ROOT_DIR),
            env={**os.environ, "PYTHONUTF8": "1"},
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(proc_seo.returncode, 0, proc_seo.stderr)
        seo_data = json.loads([ln for ln in proc_seo.stdout.splitlines() if ln.strip().startswith("{")][-1])
        self.assertEqual(seo_data["heavy_loaded"], [], f"SEO modules loaded heavy/PIL libs: {seo_data['heavy_loaded']}")

        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                (
                    "import json, sys, main; "
                    "heavy = ('torch', 'torchaudio', 'TTS', 'transformers', 'tensorflow', 'cv2', 'librosa', 'scipy', 'spacy'); "
                    "loaded = [m for m in heavy if any(k == m or k.startswith(m + '.') for k in sys.modules)]; "
                    "print(json.dumps({'heavy_loaded': loaded}))"
                ),
            ],
            cwd=str(ROOT_DIR),
            env={**os.environ, "PYTHONUTF8": "1"},
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        last_line = [ln for ln in proc.stdout.splitlines() if ln.strip().startswith("{")][-1]
        data = json.loads(last_line)
        self.assertEqual(data["heavy_loaded"], [], f"Heavy libs loaded on cold start: {data['heavy_loaded']}")
        for locked in ("vercel.json", "data/pronunciation_fixes.json", "data/voices_cache.json"):
            self.assertTrue((ROOT_DIR / locked).is_file(), f"Missing locked asset: {locked}")

    def test_08_promo_video_1x1_embed_range_206_and_binary_contracts(self) -> None:
        """Phase 2 & 3: Verify 1080x1080 promo video binaries, Range 206 streaming, VideoObject JSON-LD, preload='none' & SW exclusion."""
        media_dir = ROOT_DIR / "static" / "media"
        mp4_path = media_dir / "mehfil-promo-1x1.mp4"
        poster_path = media_dir / "mehfil-promo-1x1-poster.jpg"
        vtt_path = media_dir / "mehfil-promo-1x1.vtt"
        meta_path = media_dir / "mehfil-promo-1x1-meta.json"

        for req_file in (mp4_path, poster_path, vtt_path, meta_path):
            self.assertTrue(req_file.is_file(), f"Missing promo media asset: {req_file}")

        mp4_raw = mp4_path.read_bytes()
        self.assertEqual(mp4_raw[4:8], b"ftyp", "MP4 missing ISO ftyp box")
        self.assertNotIn(b"version https://git-lfs", mp4_raw[:128])
        self.assertLess(len(mp4_raw), int(3.2 * 1024 * 1024), f"MP4 exceeds 3.2 MB ({len(mp4_raw)} bytes)")
        moov_idx = mp4_raw.find(b"moov")
        mdat_idx = mp4_raw.find(b"mdat")
        self.assertGreater(moov_idx, 0)
        self.assertLess(moov_idx, mdat_idx, "MP4 is not faststart (moov must precede mdat)")

        poster_raw = poster_path.read_bytes()
        self.assertTrue(poster_raw.startswith(b"\xff\xd8\xff"), "Poster is not a valid JPEG")
        self.assertLess(len(poster_raw), 75 * 1024, f"Poster exceeds 75 KB ({len(poster_raw)} bytes)")

        vtt_text = vtt_path.read_text(encoding="utf-8")
        self.assertTrue(vtt_text.startswith("WEBVTT"))

        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        self.assertEqual(meta["width"], 1080)
        self.assertEqual(meta["height"], 1080)
        self.assertGreaterEqual(int(meta["duration_seconds"]), 10)
        self.assertRegex(str(meta["duration_iso"]), r"^PT\d+S$")

        home_html = self.client.get("/").text
        self.assertIn('id="mehfilPromoVideo"', home_html)
        self.assertIn('preload="none"', home_html)
        self.assertIn('playsinline', home_html)
        self.assertIn('webkit-playsinline', home_html)
        self.assertIn('width="1080"', home_html)
        self.assertIn('height="1080"', home_html)
        self.assertIn('/static/media/mehfil-promo-1x1.mp4', home_html)
        self.assertIn('/static/media/mehfil-promo-1x1.vtt', home_html)
        self.assertIn('class="promo-play-overlay"', home_html)
        self.assertIn('href="/studio?sample=nuqta-ghazal"', home_html)
        self.assertIn('/static/seo-promo.js', home_html)

        parsed = _parse_html(home_html)
        video_objs = []
        for raw_ld in parsed.json_ld_blocks:
            doc = json.loads(raw_ld.replace("<\\/", "</"))
            if isinstance(doc, dict) and doc.get("@type") == "VideoObject":
                video_objs.append(doc)
        self.assertEqual(len(video_objs), 1)
        vo = video_objs[0]
        self.assertEqual(vo.get("duration"), meta["duration_iso"])
        self.assertEqual((vo.get("author") or {}).get("name"), "M4N15H")

        with patch.dict(os.environ, {"PROMO_VIDEO_URL": "https://cdn.example.com/custom-1x1.mp4"}, clear=False):
            overridden_html = self.client.get("/").text
            self.assertIn('src="https://cdn.example.com/custom-1x1.mp4"', overridden_html)

        with patch.dict(os.environ, {"PROMO_VIDEO_URL": "javascript:alert(1)"}, clear=False):
            safe_html = self.client.get("/").text
            self.assertNotIn("javascript:alert(1)", safe_html)
            self.assertIn('/static/media/mehfil-promo-1x1.mp4', safe_html)

        r_full = self.client.get("/static/media/mehfil-promo-1x1.mp4")
        self.assertEqual(r_full.status_code, 200)
        r_range = self.client.get("/static/media/mehfil-promo-1x1.mp4", headers={"Range": "bytes=0-1023"})
        self.assertEqual(r_range.status_code, 206)
        self.assertIn("bytes 0-1023/", r_range.headers.get("content-range", ""))
        self.assertEqual(len(r_range.content), 1024)

        sw_text = (ROOT_DIR / "static" / "sw.js").read_text(encoding="utf-8")
        self.assertIn('"/static/media/"', sw_text)
        self.assertIn('".mp4"', sw_text)
        self.assertNotIn("mehfil-promo-1x1.mp4", sw_text.split("_isNeverCachedPath", 1)[0])

    def test_09_audit_remediation_h1_to_h8_security_privacy_cache_and_cold_start(self) -> None:
        """H1-H8: Verify prod OpenAPI lock, route rate limits, DPDPA privacy, WCAG/footer, immutable ?v=, HSTS & zero cold PIL."""
        from backend.services import rate_limit

        # H1: /docs, /redoc, /openapi.json return 404 when production auth is enforced
        prod_env = {
            "VERCEL": "1",
            "INSTAGRAM_APP_ID": "12345",
            "INSTAGRAM_APP_SECRET": "a" * 32,
            "OWNER_ALLOWED_INSTAGRAM_IDS": "mehfilvoicestudio",
        }
        with patch.dict(os.environ, prod_env, clear=False):
            for doc_path in ("/docs", "/redoc", "/openapi.json"):
                r_doc = self.client.get(doc_path)
                self.assertEqual(r_doc.status_code, 404, f"{doc_path} leaked HTTP {r_doc.status_code} in production")
            # Also verify cold-start FastAPI construction disables OpenAPI in production
            prod_cold = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-c",
                    (
                        "import json, sys, main; "
                        "loaded = [m for m in ('PIL', 'torch', 'numpy') if any(k == m or k.startswith(m + '.') for k in sys.modules)]; "
                        "print(json.dumps({'docs_url': main.app.docs_url, 'openapi_url': main.app.openapi_url, 'heavy': loaded}))"
                    ),
                ],
                cwd=str(ROOT_DIR),
                env={**os.environ, **prod_env, "PYTHONUTF8": "1"},
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(prod_cold.returncode, 0, prod_cold.stderr)
            cold_info = json.loads([ln for ln in prod_cold.stdout.splitlines() if ln.strip().startswith("{")][-1])
            self.assertIsNone(cold_info["docs_url"])
            self.assertIsNone(cold_info["openapi_url"])
            # H5: PIL not imported at module cold start
            self.assertNotIn("PIL", cold_info["heavy"])

        # H2: Abuse rate limiting returns 429 + Retry-After on /api/transliterate & /api/synthesize
        with rate_limit._SLIDING_LOCK:
            saved_buckets = dict(rate_limit._SLIDING_BUCKETS)
            rate_limit._SLIDING_BUCKETS.clear()
        try:
            with patch("backend.services.rate_limit.check_ip_user_rate_limit", return_value=(False, 17)):
                r_tl = self.client.post("/api/transliterate", json={"script": "dil"})
                self.assertEqual(r_tl.status_code, 429)
                self.assertEqual(r_tl.headers.get("retry-after"), "17")
                r_sy = self.client.post("/api/synthesize", json={"script": "dil", "voice": "hi-IN-MadhurNeural"})
                self.assertEqual(r_sy.status_code, 429)
                self.assertEqual(r_sy.headers.get("retry-after"), "17")
                r_vp = self.client.post("/api/voice/preview-word", json={"word": "dil"})
                self.assertEqual(r_vp.status_code, 429)
                self.assertEqual(r_vp.headers.get("retry-after"), "17")
        finally:
            with rate_limit._SLIDING_LOCK:
                rate_limit._SLIDING_BUCKETS.clear()
                rate_limit._SLIDING_BUCKETS.update(saved_buckets)

        # H3: Full India DPDPA + Vercel/R2/Google/Azure + CMP privacy policy, M4N15H pen name only
        priv_html = self.client.get("/privacy-policy").text
        for needle in (
            "Right to Access",
            "Right to Correction &amp; Erasure",
            "Right to Withdraw Consent",
            "Right to Grievance Redressal",
            "Right to Nominate",
            "Vercel",
            "Cloudflare R2",
            "Google",
            "Microsoft Azure",
            "M4N15H",
            "Consent Management Platform",
            "7 business days",
            "Last Updated:",
            "2026-12-27",
            "never sold or used for third-party AI model training",
        ):
            self.assertIn(needle, priv_html, f"Missing DPDPA/processor disclosure '{needle}' in /privacy-policy")
        self.assertNotIn("googlesyndication.com", priv_html)

        # H4 & H7: Studio legal footer + focus-visible + seo.css scroll-padding-top + dynamic promo duration 0:36
        studio_html = self.client.get("/studio").text
        studio_parsed = _parse_html(studio_html)
        self.assertEqual(studio_parsed.dup_ids, [])
        self.assertEqual(studio_parsed.media_missing_playsinline, [])
        for legal_href in ("/", "/guides", "/privacy-policy", "/terms", "/contact"):
            self.assertIn(legal_href, studio_parsed.hrefs)
        style_css = (ROOT_DIR / "static" / "style.css").read_text(encoding="utf-8")
        self.assertIn(".pub-website-input:focus-visible", style_css)
        seo_css = (ROOT_DIR / "static" / "seo.css").read_text(encoding="utf-8")
        self.assertIn("scroll-padding-top:", seo_css)
        home_html = self.client.get("/").text
        self.assertNotIn("0:28", home_html)
        self.assertNotIn("28 Seconds", home_html)
        self.assertIn("Play with Sound &middot; 0:36", home_html)
        self.assertIn("Hear the difference in 36s", home_html)

        # H6 & H8: Immutable ?v= static cache, media 24h cache, no-store on /sw.js & /api/*, A+ security headers
        for req_path in ("/static/style.css?v=28.9", "/static/seo.css?v=3.6", "/static/seo-promo.js?v=1.3"):
            r_imm = self.client.get(req_path)
            self.assertEqual(r_imm.status_code, 200)
            self.assertEqual(r_imm.headers.get("cache-control"), "public, max-age=31536000, immutable")

        r_med = self.client.get("/static/media/mehfil-promo-1x1-poster.jpg")
        self.assertEqual(r_med.status_code, 200)
        self.assertEqual(r_med.headers.get("cache-control"), "public, max-age=86400, stale-while-revalidate=604800")

        r_mp4 = self.client.get("/static/media/mehfil-promo-1x1.mp4")
        self.assertEqual(r_mp4.status_code, 200)
        self.assertEqual(r_mp4.headers.get("cache-control"), "public, max-age=86400, stale-while-revalidate=604800")
        r_mp4_part = self.client.get("/static/media/mehfil-promo-1x1.mp4", headers={"Range": "bytes=0-1023"})
        self.assertEqual(r_mp4_part.status_code, 206)
        self.assertEqual(r_mp4_part.headers.get("cache-control"), "public, max-age=86400, stale-while-revalidate=604800")

        r_sw = self.client.get("/sw.js")
        self.assertIn("no-store", (r_sw.headers.get("cache-control") or "").lower())
        r_health = self.client.get("/api/health")
        self.assertIn("no-store", (r_health.headers.get("cache-control") or "").lower())

        r_home = self.client.get("/")
        self.assertEqual(r_home.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(r_home.headers.get("referrer-policy"), "strict-origin-when-cross-origin")
        self.assertEqual(r_home.headers.get("cross-origin-opener-policy"), "same-origin-allow-popups")
        self.assertEqual(r_home.headers.get("permissions-policy"), "microphone=(self), camera=(), geolocation=()")
        self.assertEqual(r_home.headers.get("strict-transport-security"), "max-age=31536000; includeSubDomains")

    def test_10_calligraphic_folio_hero_preload_subset_font_and_responsive_rules(self) -> None:
        """Phase 1-3: Assert full Great Vibes + Charm calligraphy hero copy, LCP preload, zero cursive fallback & sleeve CSS."""
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        home_html = resp.text
        parsed = _parse_html(home_html)

        # Exact verbatim H1 & subheadline without split-word span inside 'Give'
        self.assertIn('class="seo-hero-folio"', home_html)
        self.assertIn('class="hero-folio-eyebrow"', home_html)
        self.assertIn(
            '<h1 class="hero-folio-title">Give Your Hindi, Urdu &amp; Hinglish Shayari <span class="hero-calligraphy-accent">the Voice It Deserves</span></h1>',
            home_html,
        )
        self.assertIn(
            '<p class="hero-folio-lead">Generic text-to-speech tools rush through couplets, flatten emotion, and mispronounce <em class="literary-term">nuqta</em> and <em class="literary-term">izafat</em>.',
            home_html,
        )
        self.assertIn("Nuqta Rules &middot; Free Forever &middot; Encrypted BYOK &middot; Hindi, Urdu &amp; Hinglish", home_html)
        self.assertIn('id="hero-try-couplet-cta"', home_html)
        self.assertIn('class="seo-narrative-heading">Why Mehfil Exists</h2>', home_html)
        self.assertIn('id="founderNoteHeading" class="seo-narrative-heading">A Note from the Founder</h2>', home_html)

        # Combined Great Vibes + Charm font link with display=swap + high-priority poster preload
        calligraphy_links = [
            ln.get("href", "")
            for ln in parsed.links
            if "fonts.googleapis.com" in (ln.get("href") or "")
            and "Great+Vibes" in (ln.get("href") or "")
            and "Charm" in (ln.get("href") or "")
        ]
        self.assertEqual(len(calligraphy_links), 1, f"Expected 1 combined Great Vibes + Charm link, got {calligraphy_links}")
        self.assertIn("display=swap", calligraphy_links[0])

        preload_posters = [
            ln for ln in parsed.links if ln.get("rel") == "preload" and ln.get("as") == "image"
        ]
        self.assertTrue(
            any(
                ln.get("href") == "/static/media/mehfil-promo-1x1-poster.jpg" and ln.get("fetchpriority") == "high"
                for ln in preload_posters
            ),
            f"Missing high-priority poster preload: {preload_posters}",
        )

        # Strictly ONE <video> placed cleanly inside Hero BEFORE Why Mehfil Exists
        self.assertEqual(home_html.count("<video "), 1)
        self.assertLess(home_html.index('id="mehfilPromoVideo"'), home_html.index("Why Mehfil Exists"))
        self.assertNotIn('id="promo-demo"', home_html)

        # Responsive layout, two-hand calligraphy typography (no bare cursive!), vinyl-sleeve bounds, reduced motion & scroll-padding-top
        seo_css = (ROOT_DIR / "static" / "seo.css").read_text(encoding="utf-8")
        self.assertNotRegex(seo_css, r",\s*cursive\b")
        self.assertIn("'Great Vibes', Georgia, 'Times New Roman', serif", seo_css)
        self.assertIn("'Charm', Georgia, 'Times New Roman', serif", seo_css)
        self.assertRegex(seo_css, r"\.hero-calligraphy-accent\s*\{[^}]*display:\s*inline;")
        self.assertIn("@media (min-width: 960px)", seo_css)
        self.assertIn("order: -1", seo_css)
        self.assertIn("max-width: min(295px, 82vw)", seo_css)
        self.assertIn("@media (prefers-reduced-motion: reduce)", seo_css)
        self.assertIn("scroll-padding-top:", seo_css)
        for obsolete in (".seo-hero-panel", ".seo-hero-inner", ".seo-hero-badge", ".seo-proof-strip", ".seo-ornate-divider"):
            self.assertNotIn(obsolete, seo_css, f"Obsolete CSS rule still present: {obsolete}")

        with patch.dict(os.environ, {"PROMO_VIDEO_POSTER_URL": "https://cdn.example.com/custom-poster.jpg"}, clear=False):
            cust_html = self.client.get("/").text
            self.assertIn('href="https://cdn.example.com/custom-poster.jpg"', cust_html)
            self.assertIn('poster="https://cdn.example.com/custom-poster.jpg"', cust_html)

    def test_11_five_guide_cluster_word_counts_metadata_sitemap_llms_and_adsense(self) -> None:
        """Run 2 Phase 1-3: Validate 5-guide literary library, unique meta, JSON-LD, sitemap XML, llms.txt & AdSense boundaries."""
        from backend.seo_content import get_seo_guides

        expected_slugs = [
            "nuqta-pronunciation-guide-hindi-urdu-shayari",
            "ghazal-thehraav-poetic-pacing-voice-recitation",
            "izafat-pronunciation-guide-urdu-hindi-poetry",
            "hinglish-to-hindi-urdu-shayari-voice-guide",
            "shayari-reels-youtube-shorts-voiceover-guide",
        ]
        guides = get_seo_guides()
        self.assertEqual([g["slug"] for g in guides], expected_slugs)

        # /guides index + CollectionPage ItemList JSON-LD
        r_idx = self.client.get("/guides")
        self.assertEqual(r_idx.status_code, 200)
        idx_html = r_idx.text
        for slug in expected_slugs:
            self.assertIn(f"/guides/{slug}", idx_html)
        idx_parsed = _parse_html(idx_html)
        item_list_urls = []
        for raw_ld in idx_parsed.json_ld_blocks:
            doc = json.loads(raw_ld.replace("<\\/", "</"))
            if isinstance(doc, dict) and doc.get("@type") == "CollectionPage":
                me = doc.get("mainEntity") or {}
                if me.get("@type") == "ItemList":
                    item_list_urls.extend([it.get("url") for it in (me.get("itemListElement") or [])])
        self.assertEqual(len(item_list_urls), 5)

        seen_titles: set[str] = set()
        seen_descs: set[str] = set()
        for static_route in ("/", "/studio", "/guides", "/privacy-policy", "/terms", "/contact"):
            body = self.client.get(static_route).text
            p = _parse_html(body)
            t_m = re.search(r"<title>(.*?)</title>", body, flags=re.S)
            d_m = next((m.get("content", "") for m in p.metas if m.get("name") == "description"), "")
            if t_m:
                seen_titles.add(t_m.group(1).strip())
            if d_m:
                seen_descs.add(d_m.strip())

        allowed_samples = {"nuqta-ghazal", "hinglish-couplet", "hindi-story"}
        for g in guides:
            slug = g["slug"]
            route = f"/guides/{slug}"
            for method in ("get", "head"):
                res = getattr(self.client, method)(route, follow_redirects=False)
                self.assertEqual(res.status_code, 200)
                self.assertIn("text/html; charset=utf-8", (res.headers.get("content-type") or "").lower())
                self.assertIn("max-age=", (res.headers.get("cache-control") or "").lower())

            html = self.client.get(route).text
            self.assertNotIn("\ufffd", html, f"Replacement char detected on {route}")
            self.assertIn("2026-12-27", html)
            self.assertIn("M4N15H", html)
            parsed = _parse_html(html)
            self.assertEqual(parsed.dup_ids, [])

            # Word count >= 900 visible words in article body
            art_match = re.search(r'<div class="seo-article-body">(.*?)</div>\s*<aside class="seo-article-cta">', html, flags=re.S)
            self.assertIsNotNone(art_match, f"Missing article body on {route}")
            plain_words = re.sub(r"<[^>]+>", " ", art_match.group(1)).split()
            self.assertGreaterEqual(len(plain_words), 900, f"{route} body only has {len(plain_words)} words")
            if slug in expected_slugs[2:]:
                self.assertGreaterEqual(int(g["word_count"]), 950, f"New guide {slug} word_count {g['word_count']} < 950")
                self.assertLessEqual(int(g["word_count"]), 1250, f"New guide {slug} word_count {g['word_count']} too long")

            # Unique <title> & <meta name="description"> + canonical + OG/Twitter
            title_m = re.search(r"<title>(.*?)</title>", html, flags=re.S)
            self.assertIsNotNone(title_m)
            page_title = title_m.group(1).strip()
            self.assertNotIn(page_title, seen_titles, f"Duplicate title: {page_title}")
            seen_titles.add(page_title)
            self.assertTrue(50 <= len(page_title) <= 62, f"Title length {len(page_title)} outside 50-62 range on {route}")

            desc = next((m.get("content", "").strip() for m in parsed.metas if m.get("name") == "description"), "")
            self.assertNotIn(desc, seen_descs, f"Duplicate description on {route}")
            seen_descs.add(desc)
            if slug in expected_slugs[2:]:
                self.assertTrue(135 <= len(desc) <= 160, f"Desc length {len(desc)} outside 135-160 on {route}")

            canon = [ln.get("href") for ln in parsed.links if ln.get("rel") == "canonical"]
            self.assertEqual(canon, [f"https://mehfilvoicestudio.com{route}"])
            meta_props = {m.get("property") or m.get("name") for m in parsed.metas}
            for tag in ("og:title", "og:description", "og:url", "og:image", "twitter:card", "twitter:title"):
                self.assertIn(tag, meta_props, f"Missing {tag} on {route}")

            # JSON-LD Article + BreadcrumbList (+ FAQPage on Guides 03-05)
            ld_types = set()
            for raw_ld in parsed.json_ld_blocks:
                self.assertNotIn("</", raw_ld)
                doc = json.loads(raw_ld.replace("<\\/", "</"))
                ld_types.add(doc.get("@type"))
            self.assertIn("Article", ld_types)
            self.assertIn("BreadcrumbList", ld_types)
            if slug in expected_slugs[2:]:
                self.assertIn("FAQPage", ld_types)

            # Verify every /studio?sample=... deep-link uses an allowlisted key & sibling links stay valid
            for href in parsed.hrefs:
                if href.startswith("/studio?sample="):
                    skey = href.split("sample=", 1)[1].split("&", 1)[0]
                    self.assertIn(skey, allowed_samples, f"Unlisted sample key {skey} on {route}")

        # Sitemap XML parses cleanly & lists all 5 guides + ISO 2026-12-27; llms.txt lists all 5 guides
        sitemap_xml = self.client.get("/sitemap.xml").text
        root_xml = ET.fromstring(sitemap_xml)
        locs = [el.text for el in root_xml.iter() if el.tag.endswith("loc") and el.text]
        llms_txt = self.client.get("/llms.txt").text
        for slug in expected_slugs:
            self.assertIn(f"https://mehfilvoicestudio.com/guides/{slug}", locs)
            self.assertIn(f"/guides/{slug}", llms_txt)

        # AdSense enabled across all 5 guides when configured; still excluded on /studio & legal pages
        with patch.dict(os.environ, {"ADSENSE_PUBLISHER_ID": "ca-pub-1234567890123456"}, clear=False):
            for slug in expected_slugs:
                g_html = self.client.get(f"/guides/{slug}").text
                self.assertIn("googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-pub-1234567890123456", g_html)
            for non_ad in ("/studio", "/privacy-policy", "/terms", "/contact"):
                self.assertNotIn("googlesyndication.com", self.client.get(non_ad).text)

    def test_12_launch_verification_and_cloudflare_analytics_env_hooks(self) -> None:
        """Launch prep Phase 1-2: Validate GSC/Bing meta verification, Cloudflare Web Analytics beacon & XSS fail-closed."""
        valid_env = {
            "GOOGLE_SITE_VERIFICATION": "gsc-Valid_Token-0123456789",
            "BING_SITE_VERIFICATION": "BINGVALID0123456789ABCDEF",
            "CLOUDFLARE_WEB_ANALYTICS_TOKEN": "0123456789abcdef0123456789ABCDEF",
            "ADSENSE_PUBLISHER_ID": "ca-pub-1234567890123456",
        }
        with patch.dict(os.environ, valid_env, clear=False):
            home_html = self.client.get("/").text
            self.assertIn('<meta name="google-site-verification" content="gsc-Valid_Token-0123456789">', home_html)
            self.assertIn('<meta name="msvalidate.01" content="BINGVALID0123456789ABCDEF">', home_html)
            self.assertIn(
                '<script defer src="https://static.cloudflareinsights.com/beacon.min.js" data-cf-beacon=\'{"token":"0123456789abcdef0123456789abcdef"}\'></script>',
                home_html,
            )
            guides_html = self.client.get("/guides").text
            self.assertIn("google-site-verification", guides_html)
            self.assertIn("static.cloudflareinsights.com/beacon.min.js", guides_html)
            studio_html_with_cf = self.client.get("/studio").text
            self.assertIn("static.cloudflareinsights.com/beacon.min.js", studio_html_with_cf)
            self.assertIn("0123456789abcdef0123456789abcdef", studio_html_with_cf)
            self.assertNotIn("googlesyndication.com", studio_html_with_cf)
            self.assertEqual(
                self.client.get("/ads.txt").text.strip(),
                "google.com, pub-1234567890123456, DIRECT, f08c47fec0942fa0",
            )
            # Noindex 404 keeps verification/beacon off; /studio & legal routes keep AdSense off
            missing_html = self.client.get("/guides/nonexistent-launch-check").text
            self.assertNotIn("static.cloudflareinsights.com", missing_html)
            self.assertNotIn("google-site-verification", missing_html)
            for non_ad in ("/studio", "/privacy-policy", "/terms", "/contact"):
                self.assertNotIn("googlesyndication.com", self.client.get(non_ad).text)

        bad_env = {
            "GOOGLE_SITE_VERIFICATION": 'bad"><script>alert(1)</script>',
            "BING_SITE_VERIFICATION": "short",
            "CLOUDFLARE_WEB_ANALYTICS_TOKEN": "not-32-hex-chars-alert()",
        }
        with patch.dict(os.environ, bad_env, clear=False):
            bad_home = self.client.get("/").text
            self.assertNotIn("google-site-verification", bad_home)
            self.assertNotIn("msvalidate.01", bad_home)
            self.assertNotIn("cloudflareinsights.com", bad_home)
            self.assertNotIn("<script>alert(1)</script>", bad_home)

    def test_13_phase2_route_aware_csp_and_promo_controls(self) -> None:
        """Phase 2 (BUG-05, BUG-06): Route-aware CSP (AdSense excluded on /studio & legal) and clean initial <video> poster."""
        adsense_markers = (
            "pagead2.googlesyndication.com",
            "fundingchoicesmessages.google.com",
            "googleads.g.doubleclick.net",
            "tpc.googlesyndication.com",
            "ep1.adtrafficquality.google",
            "ep2.adtrafficquality.google",
        )
        for route in ("/", "/guides"):
            res = self.client.get(route)
            self.assertEqual(res.status_code, 200)
            csp = res.headers.get("content-security-policy", "")
            self.assertIn("default-src 'self'", csp)
            self.assertIn("base-uri 'self'", csp)
            self.assertIn("object-src 'none'", csp)
            self.assertIn("frame-ancestors 'none'", csp)
            for domain in adsense_markers:
                self.assertIn(domain, csp, f"Missing {domain} on editorial route {route}")

        for route in ("/studio", "/privacy-policy", "/terms", "/contact"):
            res = self.client.get(route)
            self.assertEqual(res.status_code, 200)
            csp = res.headers.get("content-security-policy", "")
            self.assertIn("default-src 'self'", csp)
            self.assertIn("object-src 'none'", csp)
            self.assertIn("frame-ancestors 'none'", csp)
            self.assertIn("https://accounts.google.com", csp)
            self.assertIn("blob:", csp)
            self.assertIn("data:", csp)
            self.assertIn("worker-src 'self' blob:", csp)
            for domain in adsense_markers:
                self.assertNotIn(domain, csp, f"AdSense domain {domain} leaked into {route} CSP")

        home_html = self.client.get("/").text
        v_m = re.search(r'<video[^>]+id="mehfilPromoVideo"[^>]*>', home_html)
        self.assertIsNotNone(v_m)
        self.assertNotRegex(v_m.group(0), r'\bcontrols\b')
        promo_js = (ROOT_DIR / "static" / "seo-promo.js").read_text(encoding="utf-8")
        self.assertIn("video.controls = true", promo_js)

    def test_14_phase3_recitation_dialog_requirements_and_cold_start(self) -> None:
        """Phase 3 (BUG-12): Native <dialog closedby='any'> recitation stage, bounded requirements.txt & clean cold start."""
        studio_html = self.client.get("/studio").text
        self.assertIn('<dialog id="recitationModal" closedby="any" aria-labelledby="recitationModalTitle"', studio_html)
        self.assertNotIn("onModalBackdropClick", studio_html)
        app_js = (ROOT_DIR / "static" / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("onModalBackdropClick", app_js)
        self.assertIn("initRecitationModal", app_js)

        style_css = (ROOT_DIR / "static" / "style.css").read_text(encoding="utf-8")
        self.assertIn(".recitation-stage-dialog", style_css)
        self.assertIn(".recitation-stage-dialog:not([open])", style_css)

        reqs = [
            line.strip()
            for line in (ROOT_DIR / "requirements.txt").read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        self.assertGreaterEqual(len(reqs), 10)
        for line in reqs:
            self.assertIn("<", line, f"Missing conservative upper version bound in requirements.txt: {line}")

    def test_15_render_runtime_https_origin_and_persistence(self) -> None:
        """Verify Render runtime (`RENDER=true` / `*.onrender.com`) HTTPS, CSRF origin, R2 persistence & health parity."""
        from starlette.requests import Request
        import backend.config as cfg
        import backend.pronunciation_store as pstore
        from backend.routers.publish_oauth import _is_https_request
        from backend.services.auth_guard import assert_same_origin, is_https_request, is_production_auth_enforced
        import backend.services.rewrite_dictionary as rdict
        import backend.services.studio_favorites as sfavs
        import backend.services.r2_storage as r2s

        def _fake_req(method: str = "GET", host: str = "mehfil-staging.onrender.com", headers: dict[str, str] | None = None) -> Request:
            hdrs = [(b"host", host.encode("ascii"))]
            for k, v in (headers or {}).items():
                hdrs.append((k.lower().encode("ascii"), v.encode("ascii")))
            return Request({"type": "http", "method": method, "scheme": "http", "path": "/api/health", "headers": hdrs, "query_string": b""})

        with patch.dict(os.environ, {"RENDER": "true", "RENDER_EXTERNAL_URL": "https://mehfil-staging.onrender.com", "VERCEL": "", "VERCEL_ENV": ""}, clear=False):
            self.assertTrue(cfg.is_render_runtime())
            self.assertFalse(cfg.should_force_ipv4(os_name="nt"))
            self.assertTrue(is_production_auth_enforced())

            req_render = _fake_req(host="mehfil-staging.onrender.com")
            self.assertTrue(is_https_request(req_render))
            self.assertTrue(_is_https_request(req_render))
            self.assertTrue(_is_https_request(_fake_req(host="10.0.0.5:10000", headers={"x-forwarded-proto": "https"})))

            assert_same_origin(_fake_req(method="POST", host="mehfil-staging.onrender.com", headers={"origin": "https://mehfil-staging.onrender.com"}))
            assert_same_origin(_fake_req(method="POST", host="mehfilvoicestudio.com", headers={"origin": "https://mehfilvoicestudio.com"}))

            self.assertFalse(pstore._is_vercel_runtime())
            self.assertTrue(pstore._requires_durable_r2_persistence())
            with patch.object(r2s, "is_r2_configured", return_value=False):
                with self.assertRaises(pstore.R2PersistenceError):
                    sfavs.toggle_owner_favorite_voice("hi-IN-Chirp3-HD-Charon")
                with self.assertRaises(pstore.R2PersistenceError):
                    rdict._upsert_owner_overlay_entries([{"word": "ग़ज़ल", "lang": "hi", "spoken": {"hi-IN": "ग़ज़ल"}}])

            rh = self.client.get("/api/health")
            self.assertEqual(rh.status_code, 200)
            hb = rh.json()
            self.assertEqual(hb.get("platform"), "render")
            self.assertIn(hb.get("mode"), ("render-r2", "render-tmp"))


if __name__ == "__main__":
    unittest.main()
