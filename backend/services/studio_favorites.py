"""
Persistent Owner Studio AI Favorite Voices Store (`studio/owner_favorite_voices.json` in R2)
==========================================================================================
Lazy-loads Owner's starred Google Chirp 3: HD & Microsoft Azure F0 voice IDs from Cloudflare R2
on first request (zero import-time network/boto3 calls). Falls back gracefully when R2 env vars
are unset in local dev/unit tests, and raises `R2PersistenceError` on `VERCEL=1` write failures.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

from backend.config import DATA_DIR, IS_READONLY_FS
from backend.pronunciation_store import R2PersistenceError, _requires_durable_r2_persistence
from backend.services.security_logger import redact_sensitive_text
from backend.voice_registry import is_valid_concrete_studio_voice_id

_log = logging.getLogger(__name__)

R2_STUDIO_FAVORITES_KEY = "studio/owner_favorite_voices.json"
MAX_STUDIO_FAVORITES = 30
_FAV_CACHE_TTL_SEC = 5.0

_FAV_LOCK = threading.RLock()
_FAV_LOCAL_PATH = DATA_DIR / "studio_favorite_voices.json"
_FAV_MEM_CACHE: Dict[str, Any] = {
    "voices": None,
    "loaded_at": 0.0,
    "r2_status": "unconfigured",
}


def invalidate_studio_favorites_cache() -> None:
    """Clears in-memory favorite voices cache (used to simulate fresh serverless cold starts)."""
    with _FAV_LOCK:
        _FAV_MEM_CACHE["voices"] = None
        _FAV_MEM_CACHE["loaded_at"] = 0.0


def _sanitize_favorite_list(raw_list: Any) -> List[str]:
    if not isinstance(raw_list, list):
        return []
    out: List[str] = []
    seen = set()
    for item in raw_list:
        vid = str(item or "").strip()
        if not vid or vid in seen:
            continue
        if not is_valid_concrete_studio_voice_id(vid):
            continue
        seen.add(vid)
        out.append(vid)
        if len(out) >= MAX_STUDIO_FAVORITES:
            break
    return out


def _effective_local_path() -> Path:
    if IS_READONLY_FS and _FAV_LOCAL_PATH == (DATA_DIR / "studio_favorite_voices.json"):
        return Path(os.getenv("TMPDIR") or "/tmp") / "mehfil_studio_favorite_voices.json"
    return _FAV_LOCAL_PATH


def load_owner_favorite_voices(*, force_refresh: bool = False) -> List[str]:
    """
    Lazy-loads verified concrete Studio AI favorite voice IDs (`<= 30`),
    preferring Cloudflare R2 `studio/owner_favorite_voices.json` on cold containers.
    """
    now = time.time()
    with _FAV_LOCK:
        cached = _FAV_MEM_CACHE.get("voices")
        if (
            not force_refresh
            and isinstance(cached, list)
            and (now - float(_FAV_MEM_CACHE.get("loaded_at") or 0.0)) <= _FAV_CACHE_TTL_SEC
        ):
            return list(cached)

        r2_loaded: List[str] = []
        loaded_from_r2 = False
        try:
            from backend.services.r2_storage import download_media_bytes_by_key, is_r2_configured

            if is_r2_configured():
                try:
                    raw_bytes = download_media_bytes_by_key(R2_STUDIO_FAVORITES_KEY, timeout=(1.5, 2.8))
                    doc = json.loads(raw_bytes.decode("utf-8")) if raw_bytes else {}
                    if isinstance(doc, dict):
                        r2_loaded = _sanitize_favorite_list(doc.get("favorite_voices"))
                        loaded_from_r2 = True
                        _FAV_MEM_CACHE["r2_status"] = "connected"
                except FileNotFoundError:
                    loaded_from_r2 = True
                    r2_loaded = []
                    _FAV_MEM_CACHE["r2_status"] = "connected"
                except Exception as exc:
                    _FAV_MEM_CACHE["r2_status"] = "error"
                    _log.warning("R2 studio favorites read skipped: %s", redact_sensitive_text(exc))
            else:
                _FAV_MEM_CACHE["r2_status"] = "unconfigured"
        except Exception as imp_exc:
            _FAV_MEM_CACHE["r2_status"] = "error"
            _log.warning("R2 studio favorites import/config check failed: %s", redact_sensitive_text(imp_exc))

        if loaded_from_r2:
            result = r2_loaded
        else:
            result = []
            local_p = _effective_local_path()
            try:
                if local_p.is_file():
                    loc_doc = json.loads(local_p.read_text(encoding="utf-8"))
                    if isinstance(loc_doc, dict):
                        result = _sanitize_favorite_list(loc_doc.get("favorite_voices"))
            except Exception:
                result = []

        _FAV_MEM_CACHE["voices"] = list(result)
        _FAV_MEM_CACHE["loaded_at"] = time.time()
        return list(result)


def toggle_owner_favorite_voice(voice_id: str) -> Dict[str, Any]:
    """
    Validates & toggles a concrete Studio AI voice in Owner's saved favorites list.
    Persists to Cloudflare R2 (`studio/owner_favorite_voices.json`) when configured,
    and raises `R2PersistenceError` on `VERCEL=1` if R2 is unconfigured or fails.
    """
    clean_id = str(voice_id or "").strip()
    if not is_valid_concrete_studio_voice_id(clean_id):
        raise ValueError(
            f"Invalid studio voice_id '{clean_id}'. Choose a verified Chirp 3: HD or Azure F0 voice (not Smart Auto)."
        )

    with _FAV_LOCK:
        cur = load_owner_favorite_voices(force_refresh=True)
        if clean_id in cur:
            next_list = [v for v in cur if v != clean_id]
            is_fav = False
        else:
            next_list = list(cur) + [clean_id]
            if len(next_list) > MAX_STUDIO_FAVORITES:
                next_list = next_list[-MAX_STUDIO_FAVORITES:]
            is_fav = True

        payload = {
            "version": 1,
            "updated_at": time.time(),
            "favorite_voices": next_list,
        }
        raw_bytes = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")

        vercel_runtime = _requires_durable_r2_persistence()
        r2_persisted = False
        r2_ok_cfg = False
        try:
            from backend.services.r2_storage import is_r2_configured, upload_media_bytes

            r2_ok_cfg = bool(is_r2_configured())
        except Exception as imp_exc:
            if vercel_runtime:
                invalidate_studio_favorites_cache()
                raise R2PersistenceError(f"R2 persistence failed: {redact_sensitive_text(imp_exc)}") from imp_exc

        if not r2_ok_cfg:
            _FAV_MEM_CACHE["r2_status"] = "unconfigured"
            if vercel_runtime:
                invalidate_studio_favorites_cache()
                raise R2PersistenceError("R2 persistence failed: Cloudflare R2 environment variables are not configured.")
        else:
            try:
                put_res = upload_media_bytes(
                    raw_bytes,
                    key=R2_STUDIO_FAVORITES_KEY,
                    content_type="application/json",
                )
                if isinstance(put_res, dict) and put_res.get("storage_provider") == "local_exports":
                    raise RuntimeError("R2 favorites upload fell back to local_exports.")
                r2_persisted = True
                _FAV_MEM_CACHE["r2_status"] = "connected"
            except Exception as exc:
                err_msg = redact_sensitive_text(exc)
                _FAV_MEM_CACHE["r2_status"] = "error"
                _log.warning("R2 studio favorites save failed: %s", err_msg)
                if vercel_runtime:
                    invalidate_studio_favorites_cache()
                    raise R2PersistenceError(f"R2 persistence failed: {err_msg}") from exc

        local_p = _effective_local_path()
        try:
            local_p.parent.mkdir(parents=True, exist_ok=True)
            local_p.write_text(raw_bytes.decode("utf-8"), encoding="utf-8")
        except Exception:
            pass

        _FAV_MEM_CACHE["voices"] = list(next_list)
        _FAV_MEM_CACHE["loaded_at"] = time.time()
        return {
            "voice_id": clean_id,
            "is_favorite": is_fav,
            "favorite_voices": list(next_list),
            "r2_persisted": r2_persisted,
        }


# ---------------------------------------------------------------------------
# Per-User Namespaced Studio Favorites (`users/<uid_hash>/favorite_voices.json`)
# Strictly isolated from `studio/owner_favorite_voices.json`.
# ---------------------------------------------------------------------------

_USER_FAV_LOCK = threading.RLock()


def user_favorites_r2_key(uid_hash: str) -> str:
    clean_hash = str(uid_hash or "").strip().lower()
    if not clean_hash:
        raise ValueError("uid_hash is required")
    return f"users/{clean_hash}/favorite_voices.json"


def _user_fav_local_path(uid_hash: str) -> Path:
    base_dir = Path(os.getenv("TMPDIR") or "/tmp") / "mehfil_user_favorites" if IS_READONLY_FS else (DATA_DIR / "user_favorites")
    return base_dir / f"{uid_hash}.json"


def load_user_favorite_voices(uid_hash: str) -> List[str]:
    clean_hash = str(uid_hash or "").strip().lower()
    if not clean_hash:
        return []
    r2_key = user_favorites_r2_key(clean_hash)
    with _USER_FAV_LOCK:
        try:
            from backend.services.r2_storage import download_media_bytes_by_key, is_r2_configured

            if is_r2_configured():
                try:
                    raw_bytes = download_media_bytes_by_key(r2_key, timeout=(1.5, 2.8))
                    doc = json.loads(raw_bytes.decode("utf-8")) if raw_bytes else {}
                    if isinstance(doc, dict):
                        return _sanitize_favorite_list(doc.get("favorite_voices"))
                except FileNotFoundError:
                    return []
        except Exception as exc:
            _log.warning("R2 user favorites read skipped: %s", redact_sensitive_text(exc))

        loc_p = _user_fav_local_path(clean_hash)
        try:
            if loc_p.is_file():
                doc = json.loads(loc_p.read_text(encoding="utf-8"))
                if isinstance(doc, dict):
                    return _sanitize_favorite_list(doc.get("favorite_voices"))
        except Exception:
            pass
    return []


def toggle_user_favorite_voice(uid_hash: str, voice_id: str) -> Dict[str, Any]:
    clean_hash = str(uid_hash or "").strip().lower()
    if not clean_hash:
        raise ValueError("uid_hash is required")
    clean_id = str(voice_id or "").strip()
    if not is_valid_concrete_studio_voice_id(clean_id):
        raise ValueError(
            f"Invalid studio voice_id '{clean_id}'. Choose a verified Chirp 3: HD or Azure F0 voice (not Smart Auto)."
        )

    r2_key = user_favorites_r2_key(clean_hash)
    vercel_runtime = _requires_durable_r2_persistence()
    with _USER_FAV_LOCK:
        cur = load_user_favorite_voices(clean_hash)
        if clean_id in cur:
            next_list = [v for v in cur if v != clean_id]
            is_fav = False
        else:
            next_list = list(cur) + [clean_id]
            if len(next_list) > MAX_STUDIO_FAVORITES:
                next_list = next_list[-MAX_STUDIO_FAVORITES:]
            is_fav = True

        payload = {
            "version": 1,
            "updated_at": time.time(),
            "favorite_voices": next_list,
        }
        raw_bytes = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")

        r2_persisted = False
        try:
            from backend.services.r2_storage import is_r2_configured, upload_media_bytes

            if is_r2_configured():
                put_res = upload_media_bytes(raw_bytes, key=r2_key, content_type="application/json")
                if isinstance(put_res, dict) and put_res.get("storage_provider") == "local_exports":
                    raise RuntimeError("R2 user favorites upload fell back to local_exports.")
                r2_persisted = True
            elif vercel_runtime:
                raise R2PersistenceError("R2 persistence failed: Cloudflare R2 environment variables are not configured.")
        except R2PersistenceError:
            raise
        except Exception as exc:
            err_msg = redact_sensitive_text(exc)
            if vercel_runtime:
                raise R2PersistenceError(f"R2 persistence failed: {err_msg}") from exc
            _log.warning("R2 user favorites save failed: %s", err_msg)

        loc_p = _user_fav_local_path(clean_hash)
        try:
            loc_p.parent.mkdir(parents=True, exist_ok=True)
            loc_p.write_text(raw_bytes.decode("utf-8"), encoding="utf-8")
        except Exception:
            pass

        return {
            "voice_id": clean_id,
            "is_favorite": is_fav,
            "favorite_voices": list(next_list),
            "r2_persisted": r2_persisted,
        }
