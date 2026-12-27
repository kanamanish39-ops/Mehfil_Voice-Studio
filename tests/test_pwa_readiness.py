"""
Mehfil Voice Studio - Cross-OS PWA Readiness, Zero-Leak Service Worker & Icons Proof (P1-P9)
"""

from __future__ import annotations

import json
import os
import re
import struct
import subprocess
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent


class TestPwaReadiness(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if str(ROOT_DIR) not in sys.path:
            sys.path.insert(0, str(ROOT_DIR))
        import main as app_main

        cls.app_main = app_main
        cls.client = TestClient(app_main.app, base_url="https://localhost")

    def test_01_webmanifest_and_sw_routes_get_and_head_headers(self) -> None:
        """P1: /manifest.webmanifest and /sw.js serve exact MIME, scope, cache, and nosniff headers for GET & HEAD."""
        for method in ("get", "head"):
            r_man = getattr(self.client, method)("/manifest.webmanifest")
            self.assertEqual(r_man.status_code, 200, f"{method.upper()} /manifest.webmanifest failed")
            self.assertIn("application/manifest+json", (r_man.headers.get("content-type") or "").lower())
            self.assertEqual((r_man.headers.get("x-content-type-options") or "").lower(), "nosniff")
            self.assertIn("max-age=3600", (r_man.headers.get("cache-control") or "").lower())
            if method == "get":
                manifest = r_man.json()
                self.assertEqual(manifest.get("id"), "/")
                self.assertEqual(manifest.get("name"), "Mehfil Voice Studio")
                self.assertEqual(manifest.get("short_name"), "Mehfil Studio")
                self.assertEqual(manifest.get("start_url"), "/studio?source=pwa")
                self.assertEqual(manifest.get("scope"), "/")
                self.assertEqual(manifest.get("display"), "standalone")
                self.assertEqual(manifest.get("orientation"), "any")
                self.assertEqual(manifest.get("background_color"), "#f6eedc")
                self.assertEqual(manifest.get("theme_color"), "#8b3a1a")
                icons = manifest.get("icons") or []
                purposes_sizes = {(ic.get("purpose"), ic.get("sizes"), ic.get("src")) for ic in icons}
                self.assertIn(("any", "192x192", "/static/icons/icon-192.png"), purposes_sizes)
                self.assertIn(("any", "512x512", "/static/icons/icon-512.png"), purposes_sizes)
                self.assertIn(("maskable", "512x512", "/static/icons/icon-maskable-512.png"), purposes_sizes)

            r_sw = getattr(self.client, method)("/sw.js")
            self.assertEqual(r_sw.status_code, 200, f"{method.upper()} /sw.js failed")
            self.assertIn("javascript", (r_sw.headers.get("content-type") or "").lower())
            self.assertEqual(r_sw.headers.get("service-worker-allowed"), "/")
            cc_sw = (r_sw.headers.get("cache-control") or "").lower()
            self.assertIn("no-cache", cc_sw)
            self.assertIn("no-store", cc_sw)
            self.assertEqual((r_sw.headers.get("x-content-type-options") or "").lower(), "nosniff")

    def test_02_binary_png_icons_real_magic_bytes_dimensions_and_sizes(self) -> None:
        """P1: All 4 static/icons/*.png are real binary PNGs (not Git LFS pointers) under 80 KB with exact dimensions."""
        expected = {
            "icon-192.png": (192, 192),
            "icon-512.png": (512, 512),
            "icon-maskable-512.png": (512, 512),
            "apple-touch-icon.png": (180, 180),
        }
        icons_dir = ROOT_DIR / "static" / "icons"
        for fname, (exp_w, exp_h) in expected.items():
            p = icons_dir / fname
            self.assertTrue(p.is_file(), f"Missing PWA icon: {p}")
            raw = p.read_bytes()
            self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"), f"{fname} does not start with PNG magic bytes")
            self.assertNotIn(b"version https://git-lfs", raw[:128])
            self.assertLess(len(raw), 80 * 1024, f"{fname} exceeds 80 KB ({len(raw)} bytes)")
            self.assertLess(len(raw), 150 * 1024)
            # Parse PNG IHDR width/height directly (bytes 16..24)
            self.assertEqual(raw[12:16], b"IHDR")
            w, h = struct.unpack(">II", raw[16:24])
            self.assertEqual((w, h), (exp_w, exp_h), f"{fname} dimension mismatch: {(w, h)} != {(exp_w, exp_h)}")

    def test_03_service_worker_zero_leak_security_and_pruning_contracts(self) -> None:
        """P2: sw.js stays strictly network-only for mutating, cross-origin, /api/, /audio/, Range, and no-store/private responses."""
        sw_text = (ROOT_DIR / "static" / "sw.js").read_text(encoding="utf-8")
        for required_guard in (
            'req.method !== "GET"',
            'req.headers.get("range")',
            "reqUrl.origin !== self.location.origin",
            '"/api/"',
            '"/audio/"',
            '"/media/"',
            '"/exports/"',
            '"/static/output/"',
            '"no-store"',
            '"private"',
            'req.mode === "navigate"',
            "/static/offline.html",
            "_pruneOlderVersionedStaticEntries",
            "SKIP_WAITING",
            "CLEAR_RUNTIME_CACHE",
        ):
            self.assertIn(required_guard, sw_text, f"Missing SW guard or handler: {required_guard}")

    def test_04_html_offline_css_js_pwa_and_responsive_contracts(self) -> None:
        """P1, P3, P4, P5, P6, P8: Verify meta tags, 0 dup IDs, playsinline, self-contained offline page, safe areas & no-innerHTML pwa.js."""
        html = (ROOT_DIR / "static" / "index.html").read_text(encoding="utf-8")
        offline_html = (ROOT_DIR / "static" / "offline.html").read_text(encoding="utf-8")
        css = (ROOT_DIR / "static" / "style.css").read_text(encoding="utf-8")
        pwa_js = (ROOT_DIR / "static" / "pwa.js").read_text(encoding="utf-8")
        pub_js = (ROOT_DIR / "static" / "publish_ui.js").read_text(encoding="utf-8")
        app_js = (ROOT_DIR / "static" / "app.js").read_text(encoding="utf-8")

        # Self-contained offline fallback (zero external scripts, fonts, or stylesheets)
        self.assertNotRegex(offline_html, r'<script\b[^>]+src=', "offline.html must not depend on external scripts")
        self.assertNotRegex(offline_html, r'https?://', "offline.html must be 100% self-contained with zero external URLs")
        self.assertIn("/static/icons/icon-192.png", offline_html)

        # Viewport, PWA meta/link tags, 0 dup IDs, 100% playsinline, accessible modal dialog
        seen_ids: list[str] = []
        dups: list[str] = []
        media_missing_playsinline: list[str] = []
        attrs_by_id: dict[str, dict[str, str]] = {}
        metas: list[dict[str, str]] = []
        links: list[dict[str, str]] = []

        class _PwaHtmlAudit(HTMLParser):
            def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
                d = {k: (v or "") for k, v in attrs}
                if tag == "meta":
                    metas.append(d)
                elif tag == "link":
                    links.append(d)
                el_id = d.get("id", "")
                if el_id:
                    if el_id in seen_ids:
                        dups.append(el_id)
                    seen_ids.append(el_id)
                    attrs_by_id[el_id] = d
                if tag in ("audio", "video") and "playsinline" not in d:
                    media_missing_playsinline.append(el_id or tag)

        _PwaHtmlAudit().feed(html)
        self.assertEqual(dups, [], f"Duplicate HTML IDs found: {dups}")
        self.assertEqual(media_missing_playsinline, [])
        self.assertIn("hidden", (attrs_by_id["ownerSpokenInspector"].get("class") or "").split())

        vp = next((m.get("content", "") for m in metas if m.get("name") == "viewport"), "")
        self.assertIn("viewport-fit=cover", vp)
        self.assertNotIn("user-scalable=no", vp.lower())
        self.assertNotIn("maximum-scale=1", vp.lower())

        meta_names = {m.get("name"): m.get("content") for m in metas if m.get("name")}
        self.assertEqual(meta_names.get("apple-mobile-web-app-title"), "Mehfil Studio")
        self.assertEqual(meta_names.get("apple-mobile-web-app-capable"), "yes")
        self.assertEqual(meta_names.get("mobile-web-app-capable"), "yes")
        self.assertIn("pwaThemeColorMeta", attrs_by_id)

        link_pairs = {(l.get("rel"), l.get("href")) for l in links}
        self.assertIn(("manifest", "/manifest.webmanifest"), link_pairs)
        self.assertIn(("apple-touch-icon", "/static/icons/apple-touch-icon.png"), link_pairs)

        for req_id in ("pwaInstallBtn", "pwaUpdateToast", "pwaUpdateRefreshBtn", "pwaWebViewHint", "pwaIosInstallDialog"):
            self.assertIn(req_id, attrs_by_id, f"Missing #{req_id} in index.html")
        # Native modal <dialog> must NOT redundantly declare role="dialog" or aria-modal
        self.assertNotIn("role", attrs_by_id["pwaIosInstallDialog"])
        self.assertNotIn("aria-modal", attrs_by_id["pwaIosInstallDialog"])

        # CSS responsive & safe-area rules
        for css_token in (
            "100dvh",
            "overscroll-behavior-y: contain",
            "env(safe-area-inset-top",
            "env(safe-area-inset-bottom",
            "@media (pointer: coarse)",
            "max(16px, 1rem)",
            "@media (max-height: 500px)",
            "#pwaInstallBtn[hidden]",
            "#pwaUpdateToast[hidden]",
            "#pwaWebViewHint[hidden]",
        ):
            self.assertIn(css_token, css, f"Missing responsive CSS token: {css_token}")

        # JS contracts: XSS-safe DOM (no innerHTML in pwa.js), updateViaCache: "none", Media Session, Web Share, Logout cleanup
        self.assertNotIn("innerHTML", pwa_js)
        self.assertIn('updateViaCache: "none"', pwa_js)
        self.assertIn("isSwReloading", pwa_js)
        self.assertIn("mediaSession", pwa_js)
        self.assertIn("navigator.share", pwa_js)
        self.assertIn("AbortError", pwa_js)
        self.assertIn("CLEAR_RUNTIME_CACHE", pwa_js)
        self.assertIn("clearRuntimeCache", pub_js)
        self.assertIn("shareOrDownloadFile", app_js)
        self.assertIn("updateMediaSession", app_js)

    def test_05_cold_start_no_pillow_in_main_and_locked_files_intact(self) -> None:
        """P7: main.py does not import PIL/Pillow or heavy ML libs at cold start; locked assets stay intact."""
        main_src = (ROOT_DIR / "main.py").read_text(encoding="utf-8")
        self.assertNotIn("import PIL", main_src)
        self.assertNotIn("from PIL", main_src)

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
        self.assertEqual(data["heavy_loaded"], [], f"Heavy ML libs loaded on cold start: {data['heavy_loaded']}")
        self.assertTrue((ROOT_DIR / "vercel.json").is_file())
        self.assertTrue((ROOT_DIR / "data" / "pronunciation_fixes.json").is_file())
        self.assertTrue((ROOT_DIR / "data" / "voices_cache.json").is_file())


if __name__ == "__main__":
    unittest.main()
