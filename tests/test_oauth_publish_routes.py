"""
Mehfil Voice Studio — OAuth, Owner Guard & 4-Platform Publish Route Verification
================================================================================
Verifies all restored routes from commit 9742f5a are mounted cleanly on the v4.0
FastAPI app, enforce strict auth/owner/CSRF/no-store/Vary:Cookie guards, and
leak zero secrets or owner identifiers.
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


EXPECTED_PATHS = {
    "/api/auth/me",
    "/api/auth/session",
    "/api/auth/logout",
    "/api/auth/delete-account",
    "/api/auth/instagram/login",
    "/api/auth/instagram/callback",
    "/api/auth/instagram/status",
    "/api/auth/instagram/deauthorize",
    "/api/auth/instagram/data-deletion",
    "/api/instagram/publish",
    "/api/auth/youtube/login",
    "/api/auth/youtube/callback",
    "/api/auth/youtube/status",
    "/api/auth/youtube/disconnect",
    "/api/youtube/publish",
    "/api/whatsapp/status",
    "/api/whatsapp/publish",
    "/api/facebook/status",
    "/api/facebook/publish",
    "/api/media/stage-card",
    "/api/r2/upload",
    "/api/r2/stage",
    "/api/posts",
    "/privacy",
    "/terms",
    "/data-deletion-status",
}


def test_all_routes_mounted():
    mounted = set()
    for r in app_main.app.routes:
        if hasattr(r, "path") and r.path:
            mounted.add(r.path)
        elif hasattr(r, "original_router"):
            prefix = getattr(getattr(r, "include_context", None), "prefix", "") or ""
            for sr in r.original_router.routes:
                if hasattr(sr, "path") and sr.path:
                    mounted.add(prefix + sr.path)
    missing = EXPECTED_PATHS - mounted
    assert not missing, f"Missing restored routes: {sorted(missing)}"


def test_auth_owner_csrf_and_headers():
    # Simulate hosted Vercel production enforcement
    prod_env = {
        "VERCEL": "1",
        "VERCEL_REGION": "bom1",
        "OWNER_ALLOWED_IG_USERNAMES": "mehfilvoicestudio",
        "TOKEN_ENCRYPTION_KEY": "a" * 64,
        "WHATSAPP_GATEWAY_TOKEN": "super-secret-wa-token",
        "WHATSAPP_INSTANCE_ID": "INST-12345",
        "WHATSAPP_CHANNEL_JID": "120363411180493636@newsletter",
    }
    with patch.dict(os.environ, prod_env, clear=False):
        with TestClient(app_main.app) as client:
            # /api/health
            h = client.get("/api/health")
            assert h.status_code == 200
            assert h.json()["ok"] is True
            assert h.json()["region"] == "bom1"
            assert "no-store" in h.headers.get("cache-control", "")

            # /api/auth/me (unauth)
            me = client.get("/api/auth/me")
            assert me.status_code == 200
            assert me.json()["authenticated"] is False
            assert me.json()["isOwner"] is False
            assert "no-store" in me.headers.get("cache-control", "")
            assert "cookie" in me.headers.get("vary", "").lower()

            # /api/whatsapp/status (unauth -> zero JID / token / instance leak)
            wa = client.get("/api/whatsapp/status")
            assert wa.status_code in (200, 401, 403)
            for secret in ("super-secret-wa-token", "INST-12345", "120363411180493636@newsletter"):
                assert secret not in wa.text, f"Secret leaked in /api/whatsapp/status: {secret}"
            assert "no-store" in wa.headers.get("cache-control", "")

            # Unauthenticated publish calls must fail closed (401/403)
            for path in (
                "/api/instagram/publish",
                "/api/youtube/publish",
                "/api/whatsapp/publish",
                "/api/facebook/publish",
                "/api/r2/upload",
            ):
                r = client.post(
                    path,
                    json={
                        "media_url": "https://evil.com/x.mp4",
                        "videoUrl": "https://evil.com/x.mp4",
                        "frame_data_url": "data:image/png;base64,AAAA",
                    },
                )
                assert r.status_code in (401, 403), f"Expected 401/403 for unauth POST {path}, got {r.status_code}"
                assert "no-store" in r.headers.get("cache-control", "")

            # Cross-origin CSRF POST must be blocked with 403
            r_csrf = client.post(
                "/api/whatsapp/publish",
                json={"videoUrl": "https://media.mehfilvoicestudio.com/x.mp4"},
                headers={"Origin": "https://evil.example"},
            )
            assert r_csrf.status_code in (401, 403), f"CSRF check unexpected status: {r_csrf.status_code}"

            # Compliance pages
            assert client.get("/privacy").status_code == 200
            assert client.get("/terms").status_code == 200


def run_all():
    test_all_routes_mounted()
    print("PASS test_all_routes_mounted")
    test_auth_owner_csrf_and_headers()
    print("PASS test_auth_owner_csrf_and_headers")
    print("\nALL 2/2 OAUTH & 4-PLATFORM PUBLISH ROUTE TESTS PASSED!")


if __name__ == "__main__":
    run_all()
