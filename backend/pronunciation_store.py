"""
Mehfil Voice Studio - Persistent Pronunciation Dictionary Store (Cloud TTS)
===========================================================================
Maintains owner-curated per-locale pronunciation overrides (`hi-IN`, `ur-IN`,
`en-IN`) across Supabase + Cloudflare R2 + local non-locked JSON without ever
modifying the locked `data/pronunciation_fixes.json` file.

Provides single-pass Unicode NFC + word-boundary replacement for:
  - Google Chirp 3: HD (`plain_text` + optional `customPronunciations` IPA for hi-IN/en-IN)
  - Microsoft Azure AI Speech F0 (`ssml_text` with inline `<phoneme alphabet="ipa">` + breaks)
  - edge-tts fallback (`plain_text` respellings only — zero IPA/SSML tags)
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
import uuid
from html import escape as xml_escape
from typing import Any, Dict, List, Optional, Sequence

from backend.config import DATA_DIR, IS_READONLY_FS
from backend.pronunciation_engine import (
    INDIC_WORD_CHAR_CLASS,
    normalize_indic_nfc,
    normalize_poem_overrides,
)
from backend.services.security_logger import redact_sensitive_text

_log = logging.getLogger("mehfil.pronunciation_store")

_STORE_LOCAL_PATH = DATA_DIR / "studio_pronunciation_store.json"
_STORE_R2_KEY = "studio/pronunciation_store.json"
_OVERLAY_R2_KEY = "dict/custom/owner_overlay.json"
_STORE_SUPABASE_BUCKET = "__studio_pronunciation_store__"
_STORE_SUPABASE_ID = str(uuid.uuid5(uuid.NAMESPACE_URL, "mehfil:studio_pronunciation_store_v1"))

_WORD_CHAR_CLASS = INDIC_WORD_CHAR_CLASS
_BOUNDARY_LEFT = rf"(?<![{_WORD_CHAR_CLASS}])"
_BOUNDARY_RIGHT = rf"(?![{_WORD_CHAR_CLASS}])"

SUPPORTED_STORE_LOCALES = ("hi-IN", "ur-IN", "en-IN")
_STORE_LOCK = threading.RLock()
_MEMORY_STORE: Optional[Dict[str, Dict[str, Dict[str, Any]]]] = None
_MEMORY_STORE_TS: float = 0.0
_MEMORY_STORE_REV: Optional[str] = None
_MEMORY_STORE_REV_OWNER: Optional[Dict[str, Dict[str, Dict[str, Any]]]] = None


def _download_r2_bytes_safe(fn: Any, key: str, *, timeout: Any = (1.5, 3.0)) -> bytes:
    try:
        return fn(key, timeout=timeout)
    except TypeError as exc:
        if "timeout" in str(exc):
            return fn(key)
        raise


def _head_r2_etag_safe(fn: Any, key: str) -> Optional[str]:
    try:
        return fn(key)
    except TypeError:
        return None
_CACHE_TTL_SEC = 25.0
_OWNER_CACHE_TTL_SEC = 4.0
_LAST_R2_STATUS: str = "unconfigured"
_LAST_R2_ERROR: Optional[str] = None
_LAST_R2_ETAGS: Dict[str, Optional[str]] = {"store": None, "overlay": None}


class R2PersistenceError(RuntimeError):
    """Raised on Vercel when durable R2 persistence for owner pronunciation writes fails."""


def _is_vercel_runtime() -> bool:
    return bool(
        str(os.environ.get("VERCEL") or "").strip().lower() in ("1", "true", "yes")
        or str(os.environ.get("VERCEL_ENV") or "").strip()
    )


def _nfc(val: Any) -> str:
    return normalize_indic_nfc(val).strip()


def normalize_store_locale(locale: str) -> str:
    low = str(locale or "").strip().lower()
    if low.startswith("ur-") or low == "urdu" or low == "ur":
        return "ur-IN"
    if low.startswith("en-") or "hinglish" in low or "english" in low:
        return "en-IN"
    return "hi-IN"


def normalize_nuqtas(text: str) -> str:
    return normalize_indic_nfc(text or "")


def _has_devanagari(text: str) -> bool:
    return bool(re.search(r"[\u0900-\u097F]", text or ""))


def _has_urdu(text: str) -> bool:
    return bool(re.search(r"[\u0600-\u06FF]", text or ""))


def _is_latin_only(text: str) -> bool:
    return bool(re.search(r"[A-Za-z]", text or "")) and not _has_devanagari(text) and not _has_urdu(text)


def _sanitize_ipa(ipa: str) -> str:
    clean = _nfc(ipa).strip("/[] ")
    if not clean or "<" in clean or ">" in clean:
        return ""
    return clean[:160]


def _normalize_store_doc(raw: Any) -> Dict[str, Dict[str, Dict[str, Any]]]:
    doc: Dict[str, Dict[str, Dict[str, Any]]] = {loc: {} for loc in SUPPORTED_STORE_LOCALES}
    if not isinstance(raw, dict):
        return doc
    for raw_loc, bucket in raw.items():
        if str(raw_loc).startswith("_") or not isinstance(bucket, dict):
            continue
        loc = normalize_store_locale(raw_loc)
        target = doc[loc]
        for k, entry in bucket.items():
            if not isinstance(entry, dict):
                continue
            word = normalize_nuqtas(_nfc(entry.get("word") or k))
            if not word:
                continue
            respelling = _nfc(entry.get("respelling") or entry.get("spoken") or "")
            if loc == "hi-IN":
                respelling = normalize_nuqtas(respelling)
                if _has_urdu(respelling):
                    respelling = ""
            elif loc == "ur-IN":
                if _has_devanagari(respelling):
                    respelling = ""
            elif loc == "en-IN":
                if _has_devanagari(respelling) or _has_urdu(respelling):
                    respelling = ""
            ipa = _sanitize_ipa(str(entry.get("ipa") or ""))
            notes = _nfc(entry.get("notes") or "")[:200]
            ts = int(entry.get("updated_at") or 0)
            key = word.lower() if _is_latin_only(word) else word
            prev = target.get(key)
            if prev is None or ts >= int(prev.get("updated_at") or 0):
                target[key] = {
                    "word": word,
                    "locale": loc,
                    "respelling": respelling,
                    "ipa": ipa,
                    "notes": notes,
                    "lock_exact": bool(entry.get("lock_exact", False)),
                    "updated_at": ts,
                }
    return doc


def _merge_store_docs(*docs: Dict[str, Dict[str, Dict[str, Any]]]) -> Dict[str, Dict[str, Dict[str, Any]]]:
    merged: Dict[str, Dict[str, Dict[str, Any]]] = {loc: {} for loc in SUPPORTED_STORE_LOCALES}
    for doc in docs:
        if not isinstance(doc, dict):
            continue
        norm = _normalize_store_doc(doc)
        for loc in SUPPORTED_STORE_LOCALES:
            for k, entry in norm[loc].items():
                prev = merged[loc].get(k)
                if prev is None or int(entry.get("updated_at") or 0) >= int(prev.get("updated_at") or 0):
                    merged[loc][k] = dict(entry)
    return merged


def _read_local_store_file() -> Dict[str, Dict[str, Dict[str, Any]]]:
    if not _STORE_LOCAL_PATH.is_file():
        return {loc: {} for loc in SUPPORTED_STORE_LOCALES}
    try:
        parsed = json.loads(_STORE_LOCAL_PATH.read_text(encoding="utf-8"))
        return _normalize_store_doc(parsed)
    except Exception:
        return {loc: {} for loc in SUPPORTED_STORE_LOCALES}


def _write_local_store_file(doc: Dict[str, Dict[str, Dict[str, Any]]]) -> None:
    if IS_READONLY_FS:
        return
    try:
        from backend.universal_phonetics import _atomic_write_json
        _atomic_write_json(_STORE_LOCAL_PATH, doc)
    except Exception as exc:
        _log.debug("Local pronunciation store write note: %s", redact_sensitive_text(exc))


def load_store_entries(*, force_refresh: bool = False, is_owner: bool = False) -> Dict[str, Dict[str, Dict[str, Any]]]:
    """Loads persisted owner dictionary entries merged across local file, Supabase, and R2."""
    global _MEMORY_STORE, _MEMORY_STORE_TS, _MEMORY_STORE_REV, _MEMORY_STORE_REV_OWNER, _LAST_R2_STATUS, _LAST_R2_ERROR
    now = time.time()
    ttl_limit = _OWNER_CACHE_TTL_SEC if is_owner else _CACHE_TTL_SEC
    with _STORE_LOCK:
        if not force_refresh and _MEMORY_STORE is not None and (now - _MEMORY_STORE_TS) < ttl_limit:
            return _MEMORY_STORE

        local_doc = _read_local_store_file()
        sb_doc: Dict[str, Dict[str, Dict[str, Any]]] = {}
        r2_doc: Dict[str, Dict[str, Dict[str, Any]]] = {}
        overlay_doc_norm: Dict[str, Dict[str, Dict[str, Any]]] = {loc: {} for loc in SUPPORTED_STORE_LOCALES}

        try:
            from backend.services.supabase_service import is_supabase_configured, list_saved_scripts
            if is_supabase_configured():
                rows = list_saved_scripts("studio_owner", bucket=_STORE_SUPABASE_BUCKET, limit=3)
                for row in rows:
                    if str(row.get("id") or "") in (_STORE_SUPABASE_ID, "studio_pronunciation_store_v1") and row.get("script_text"):
                        sb_doc = _normalize_store_doc(json.loads(str(row["script_text"])))
                        break
        except Exception as exc:
            _log.debug("Supabase pronunciation store read skipped: %s", redact_sensitive_text(exc))

        r2_configured = False
        try:
            from backend.services.r2_storage import download_media_bytes_by_key, head_media_etag_by_key, is_r2_configured
            r2_configured = bool(is_r2_configured())
        except Exception:
            r2_configured = False

        if not r2_configured:
            _LAST_R2_STATUS = "unconfigured"
            _LAST_R2_ERROR = None
        else:
            r2_errors: List[str] = []
            # 1) Independently read studio/pronunciation_store.json
            try:
                raw_r2 = _download_r2_bytes_safe(download_media_bytes_by_key, _STORE_R2_KEY, timeout=(1.5, 3.0))
                if raw_r2:
                    r2_doc = _normalize_store_doc(json.loads(raw_r2.decode("utf-8")))
            except FileNotFoundError:
                pass
            except Exception as exc:
                msg = redact_sensitive_text(exc) or type(exc).__name__
                r2_errors.append(f"store: {msg}")
                _log.warning("R2 pronunciation_store read error: %s", msg)

            # 2) Independently read dict/custom/owner_overlay.json (NEVER aborted by missing store.json!)
            try:
                raw_ov = _download_r2_bytes_safe(download_media_bytes_by_key, _OVERLAY_R2_KEY, timeout=(1.5, 3.0))
                if raw_ov:
                    ov_parsed = json.loads(raw_ov.decode("utf-8"))
                    ov_entries = ov_parsed.get("entries") if isinstance(ov_parsed, dict) else {}
                    if isinstance(ov_entries, dict):
                        for ov_rec in ov_entries.values():
                            if not isinstance(ov_rec, dict):
                                continue
                            w_ov = normalize_nuqtas(_nfc(ov_rec.get("display_word") or ov_rec.get("word") or ""))
                            if not w_ov:
                                continue
                            ts_ov = int(ov_rec.get("updated_at") or ov_parsed.get("updated_at") or 0) if isinstance(ov_parsed.get("updated_at"), (int, float)) else int(ov_rec.get("updated_at") or 0)
                            ipa_ov = _sanitize_ipa(str(ov_rec.get("ipa") or ""))
                            notes_ov = _nfc(ov_rec.get("meaning") or ov_rec.get("notes") or "")
                            lock_ov = bool(ov_rec.get("lock_exact", False))
                            ov_lang_low = str(ov_rec.get("lang") or "").strip().lower()
                            for loc_c, field_k in (("hi-IN", "spoken_hi"), ("ur-IN", "spoken_ur"), ("en-IN", "spoken_en")):
                                resp_v = _nfc(ov_rec.get(field_k) or "")
                                if not resp_v and loc_c == "hi-IN":
                                    resp_v = _nfc(ov_rec.get("spoken") or "")
                                wants_ipa_only = bool(
                                    ipa_ov
                                    and loc_c != "ur-IN"
                                    and (
                                        (loc_c == "en-IN" and ov_lang_low in ("en", "hinglish"))
                                        or (loc_c == "hi-IN" and ov_lang_low not in ("en", "hinglish", "ur"))
                                    )
                                )
                                if resp_v or wants_ipa_only:
                                    k_ov = w_ov.lower() if _is_latin_only(w_ov) else w_ov
                                    overlay_doc_norm[loc_c][k_ov] = {
                                        "word": w_ov,
                                        "locale": loc_c,
                                        "respelling": (normalize_nuqtas(resp_v) if loc_c == "hi-IN" else resp_v) if resp_v else "",
                                        "ipa": "" if loc_c == "ur-IN" else ipa_ov,
                                        "notes": notes_ov,
                                        "lock_exact": lock_ov,
                                        "updated_at": ts_ov,
                                    }
            except FileNotFoundError:
                pass
            except Exception as exc:
                msg = redact_sensitive_text(exc) or type(exc).__name__
                r2_errors.append(f"overlay: {msg}")
                _log.warning("R2 owner_overlay read error: %s", msg)

            if r2_errors:
                _LAST_R2_STATUS = "error"
                _LAST_R2_ERROR = "; ".join(r2_errors)[:220]
            else:
                _LAST_R2_STATUS = "connected"
                _LAST_R2_ERROR = None
                try:
                    _LAST_R2_ETAGS["store"] = head_media_etag_by_key(_STORE_R2_KEY)
                    _LAST_R2_ETAGS["overlay"] = head_media_etag_by_key(_OVERLAY_R2_KEY)
                except Exception:
                    pass

        merged = _merge_store_docs(local_doc, sb_doc, r2_doc, overlay_doc_norm)
        _MEMORY_STORE = merged
        _MEMORY_STORE_TS = now
        try:
            raw_rev = json.dumps(merged, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
            _MEMORY_STORE_REV = hashlib.sha256(raw_rev.encode("utf-8")).hexdigest()[:20]
            _MEMORY_STORE_REV_OWNER = merged
        except Exception:
            _MEMORY_STORE_REV = None
            _MEMORY_STORE_REV_OWNER = None
        return merged


def save_store_entry(
    *,
    word: str,
    locale: str = "hi-IN",
    respelling: str = "",
    ipa: str = "",
    notes: str = "",
    spoken_hi: str = "",
    spoken_ur: str = "",
    spoken_en: str = "",
    display_word: str = "",
    meaning: str = "",
    sync_overlay: bool = True,
    lock_exact: bool = False,
) -> Dict[str, Any]:
    """
    Saves an owner-approved pronunciation rule globally without modifying
    locked `data/pronunciation_fixes.json`. Writes R2 `owner_overlay.json`,
    refreshes the in-memory store, invalidates caches, and returns `lexicon_hash`.
    """
    global _MEMORY_STORE, _MEMORY_STORE_TS, _MEMORY_STORE_REV, _MEMORY_STORE_REV_OWNER, _LAST_R2_STATUS, _LAST_R2_ERROR
    loc = normalize_store_locale(locale)
    clean_word = normalize_nuqtas(_nfc(display_word or word))
    if not clean_word or len(clean_word) > 80:
        raise ValueError("Word must be between 1 and 80 characters.")

    loc_explicit = {"hi-IN": spoken_hi, "ur-IN": spoken_ur, "en-IN": spoken_en}.get(loc, "")
    eff_resp_raw = _nfc(respelling or loc_explicit)
    clean_resp = normalize_nuqtas(eff_resp_raw) if loc == "hi-IN" else eff_resp_raw
    clean_ipa = _sanitize_ipa(ipa)
    if loc == "hi-IN" and _has_urdu(clean_resp):
        raise ValueError("Hindi (hi-IN) respelling cannot contain Urdu Perso-Arabic characters.")
    if loc == "ur-IN" and _has_devanagari(clean_resp):
        raise ValueError("Urdu (ur-IN) respelling cannot contain Devanagari characters.")
    if loc == "en-IN" and (_has_devanagari(clean_resp) or _has_urdu(clean_resp)):
        raise ValueError("Hinglish (en-IN) respelling must use Latin characters.")
    if not clean_resp and not clean_ipa:
        raise ValueError("Provide a text respelling or IPA pronunciation to save.")

    key = clean_word.lower() if _is_latin_only(clean_word) else clean_word
    now_ts = int(time.time())
    clean_notes = _nfc(notes or meaning)[:200]
    entry: Dict[str, Any] = {
        "word": clean_word,
        "locale": loc,
        "respelling": clean_resp,
        "ipa": clean_ipa,
        "notes": clean_notes,
        "lock_exact": bool(lock_exact),
        "updated_at": now_ts,
    }
    with _STORE_LOCK:
        doc = load_store_entries(force_refresh=True)
        for loc_c, resp_v in (
            ("hi-IN", normalize_nuqtas(_nfc(spoken_hi)) if _nfc(spoken_hi) else (clean_resp if loc == "hi-IN" else "")),
            ("ur-IN", _nfc(spoken_ur) if (_nfc(spoken_ur) and not _has_devanagari(_nfc(spoken_ur))) else (clean_resp if loc == "ur-IN" else "")),
            ("en-IN", _nfc(spoken_en) if (_nfc(spoken_en) and not _has_devanagari(_nfc(spoken_en)) and not _has_urdu(_nfc(spoken_en))) else (clean_resp if loc == "en-IN" else "")),
        ):
            if loc_c == loc:
                doc[loc_c][key] = entry
            elif resp_v:
                doc[loc_c][key] = {
                    "word": clean_word,
                    "locale": loc_c,
                    "respelling": resp_v,
                    "ipa": "" if loc_c == "ur-IN" else clean_ipa,
                    "notes": clean_notes,
                    "lock_exact": bool(lock_exact),
                    "updated_at": now_ts,
                }
        serialized = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
        _write_local_store_file(doc)
        _MEMORY_STORE = doc
        _MEMORY_STORE_TS = time.time()
        _MEMORY_STORE_REV = None
        _MEMORY_STORE_REV_OWNER = None

    try:
        from backend.services.supabase_service import is_supabase_configured, save_script_record
        if is_supabase_configured():
            save_script_record(
                user_id="studio_owner",
                title="__studio_pronunciation_store__",
                script_text=serialized,
                bucket=_STORE_SUPABASE_BUCKET,
                script_id=_STORE_SUPABASE_ID,
            )
    except Exception as exc:
        _log.warning("Supabase pronunciation store save fallback: %s", redact_sensitive_text(exc))

    r2_persisted = False
    vercel_runtime = _is_vercel_runtime()
    r2_ok_cfg = False
    try:
        from backend.services.r2_storage import (
            download_media_bytes_by_key,
            head_media_etag_by_key,
            is_r2_configured,
            upload_media_bytes,
        )
        r2_ok_cfg = bool(is_r2_configured())
    except Exception as imp_exc:
        if vercel_runtime:
            raise R2PersistenceError(f"R2 persistence failed: {redact_sensitive_text(imp_exc)}") from imp_exc

    if not r2_ok_cfg:
        with _STORE_LOCK:
            _LAST_R2_STATUS = "unconfigured"
            _LAST_R2_ERROR = None
        if vercel_runtime:
            invalidate_store_memory_cache()
            raise R2PersistenceError("R2 persistence failed: Cloudflare R2 environment variables are not configured.")
    else:
        try:
            put_store_res = upload_media_bytes(
                serialized.encode("utf-8"),
                key=_STORE_R2_KEY,
                content_type="application/json",
                timeout=(2.0, 5.0),
            )
            if isinstance(put_store_res, dict) and put_store_res.get("storage_provider") == "local_exports":
                raise RuntimeError("R2 upload returned local_exports instead of cloudflare_r2.")
            if sync_overlay:
                from backend.services.dict_sharding import normalize_lookup_key
                ov_doc: Dict[str, Any] = {"version": 1, "entries": {}}
                try:
                    raw_ov = _download_r2_bytes_safe(download_media_bytes_by_key, _OVERLAY_R2_KEY, timeout=(1.5, 3.5))
                    if raw_ov:
                        parsed_ov = json.loads(raw_ov.decode("utf-8"))
                        if isinstance(parsed_ov, dict):
                            ov_doc = parsed_ov
                except FileNotFoundError:
                    pass
                ov_entries = ov_doc.setdefault("entries", {})
                if not isinstance(ov_entries, dict):
                    ov_entries = {}
                    ov_doc["entries"] = ov_entries
                lang_short = "ur" if loc == "ur-IN" else ("en" if loc == "en-IN" else "hi")
                norm_ov_k = normalize_lookup_key(clean_word, lang_short) or key
                ov_key = f"{lang_short}:{norm_ov_k}"
                legacy_key = f"{lang_short}|{norm_ov_k}"
                prev_ov = ov_entries.get(ov_key) if isinstance(ov_entries.get(ov_key), dict) else (
                    ov_entries.pop(legacy_key, {}) if isinstance(ov_entries.get(legacy_key), dict) else {}
                )
                merged_ov = dict(prev_ov)
                eff_hi = normalize_nuqtas(_nfc(spoken_hi)) if _nfc(spoken_hi) else (clean_resp if loc == "hi-IN" else str(prev_ov.get("spoken_hi") or ""))
                eff_ur = _nfc(spoken_ur) if (_nfc(spoken_ur) and not _has_devanagari(_nfc(spoken_ur))) else (clean_resp if loc == "ur-IN" else str(prev_ov.get("spoken_ur") or ""))
                eff_en = _nfc(spoken_en) if (_nfc(spoken_en) and not _has_devanagari(_nfc(spoken_en)) and not _has_urdu(_nfc(spoken_en))) else (clean_resp if loc == "en-IN" else str(prev_ov.get("spoken_en") or ""))
                merged_ov.update({
                    "word": clean_word,
                    "display_word": clean_word,
                    "lang": lang_short,
                    "ipa": "" if loc == "ur-IN" else clean_ipa,
                    "meaning": clean_notes,
                    "spoken": eff_hi if eff_hi else ("" if clean_ipa else clean_word),
                    "spoken_hi": eff_hi,
                    "spoken_ur": eff_ur,
                    "spoken_en": eff_en,
                    "lock_exact": bool(lock_exact),
                    "updated_at": now_ts,
                })
                ov_entries[ov_key] = merged_ov
                ov_doc["version"] = 1
                ov_doc["updated_at"] = now_ts
                put_ov_res = upload_media_bytes(
                    json.dumps(ov_doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
                    key=_OVERLAY_R2_KEY,
                    content_type="application/json",
                    timeout=(2.0, 5.0),
                )
                if isinstance(put_ov_res, dict) and put_ov_res.get("storage_provider") == "local_exports":
                    raise RuntimeError("R2 owner_overlay upload returned local_exports.")
            r2_persisted = True
            with _STORE_LOCK:
                _LAST_R2_STATUS = "connected"
                _LAST_R2_ERROR = None
                try:
                    _LAST_R2_ETAGS["store"] = head_media_etag_by_key(_STORE_R2_KEY)
                    _LAST_R2_ETAGS["overlay"] = head_media_etag_by_key(_OVERLAY_R2_KEY)
                except Exception:
                    pass
        except Exception as exc:
            err_msg = redact_sensitive_text(exc) or type(exc).__name__
            with _STORE_LOCK:
                _LAST_R2_STATUS = "error"
                _LAST_R2_ERROR = err_msg[:220]
            _log.warning("R2 pronunciation store save failed: %s", err_msg)
            if vercel_runtime:
                invalidate_store_memory_cache()
                raise R2PersistenceError(f"R2 persistence failed: {err_msg}") from exc

    try:
        from backend.universal_phonetics import invalidate_phonetic_caches
        invalidate_phonetic_caches()
    except Exception:
        pass
    try:
        from backend.services.rewrite_dictionary import invalidate_rewrite_caches
        invalidate_rewrite_caches()
    except Exception:
        pass

    lex_hash = get_store_revision()
    try:
        from backend.services.r2_audio_cache import compute_lexicon_fingerprint
        lex_hash = compute_lexicon_fingerprint()
    except Exception:
        pass

    ov_count = len((doc.get(loc) or {}))
    return {
        "success": True,
        "entry": entry,
        "saved_entry": entry,
        "store_revision": get_store_revision(),
        "lexicon_hash": lex_hash,
        "owner_overlay_count": ov_count,
        "r2_persisted": r2_persisted,
        "r2_status": _LAST_R2_STATUS,
        "total_in_locale": ov_count,
    }


def list_store_entries_flat(locale: Optional[str] = None) -> List[Dict[str, Any]]:
    doc = load_store_entries()
    items: List[Dict[str, Any]] = []
    locs = [normalize_store_locale(locale)] if locale else list(SUPPORTED_STORE_LOCALES)
    for loc in locs:
        for entry in (doc.get(loc) or {}).values():
            items.append(dict(entry))
    items.sort(key=lambda x: (-int(x.get("updated_at") or 0), x.get("word") or ""))
    return items


def get_store_revision() -> str:
    """Fast SHA-256 fingerprint across all saved store rules for R2 cache busting."""
    global _MEMORY_STORE_REV, _MEMORY_STORE_REV_OWNER
    try:
        doc = load_store_entries()
        with _STORE_LOCK:
            if _MEMORY_STORE_REV and _MEMORY_STORE_REV_OWNER is doc:
                return _MEMORY_STORE_REV
        raw = json.dumps(doc, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        rev = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]
        with _STORE_LOCK:
            if _MEMORY_STORE is doc:
                _MEMORY_STORE_REV = rev
                _MEMORY_STORE_REV_OWNER = doc
        return rev
    except Exception:
        return "none"


def invalidate_store_memory_cache() -> None:
    global _MEMORY_STORE, _MEMORY_STORE_TS, _MEMORY_STORE_REV, _MEMORY_STORE_REV_OWNER
    with _STORE_LOCK:
        _MEMORY_STORE = None
        _MEMORY_STORE_TS = 0.0
        _MEMORY_STORE_REV = None
        _MEMORY_STORE_REV_OWNER = None


def get_store_diagnostics(locale: str = "hi-IN", preview_limit: int = 15) -> Dict[str, Any]:
    """Returns compact Owner-only live vault & R2 health diagnostics for the active locale."""
    loc = normalize_store_locale(locale)
    active_field = "spoken_ur" if loc == "ur-IN" else ("spoken_en" if loc == "en-IN" else "spoken_hi")
    doc = load_store_entries(is_owner=True)
    bucket = doc.get(loc) or {}
    sorted_entries = sorted(
        (v for v in bucket.values() if isinstance(v, dict)),
        key=lambda e: (-int(e.get("updated_at") or 0), str(e.get("word") or "")),
    )
    preview: List[str] = []
    for e in sorted_entries[: max(1, int(preview_limit))]:
        w = str(e.get("word") or "").strip()
        sp = str(e.get("respelling") or "").strip()
        ip = str(e.get("ipa") or "").strip()
        if w:
            if sp:
                preview.append(f"{w} → {sp}")
            elif ip:
                preview.append(f"{w} → /{ip}/ [IPA]")
    with _STORE_LOCK:
        r2_st = _LAST_R2_STATUS
        r2_err = _LAST_R2_ERROR
    pack_count = 0
    try:
        from backend.pronunciation_engine import get_mehfil_pack_count
        pack_count = get_mehfil_pack_count()
    except Exception:
        pass
    return {
        "owner_overlay_count": len(bucket),
        "owner_overlay_preview": preview,
        "r2_status": r2_st,
        "r2_error": r2_err,
        "active_locale_field": active_field,
        "mehfil_pack_count": pack_count,
    }


def sync_store_if_stale(
    expected_lexicon_hash: Optional[str],
    lexicon_entries: Optional[Sequence[Dict[str, Any]]] = None,
    *,
    is_owner: bool = False,
) -> str:
    """
    Guarantees read-your-own-writes across stateless Vercel containers:
      - If client passes `expected_lexicon_hash` and this container's hash differs, forces immediate R2 reload.
      - For Owner calls (or TTL expiry / R2 ETag drift across page reloads), ensures fresh R2 sync.
    """
    from backend.services.r2_audio_cache import compute_lexicon_fingerprint

    lex_list = list(lexicon_entries) if lexicon_entries is not None else None
    cur_hash = compute_lexicon_fingerprint(lex_list)
    exp = str(expected_lexicon_hash or "").strip()

    needs_refresh = False
    if exp and exp != cur_hash:
        needs_refresh = True
    elif is_owner and not exp:
        try:
            from backend.services.r2_storage import head_media_etag_by_key, is_r2_configured
            if is_r2_configured():
                ov_etag = _head_r2_etag_safe(head_media_etag_by_key, _OVERLAY_R2_KEY)
                st_etag = _head_r2_etag_safe(head_media_etag_by_key, _STORE_R2_KEY)
                with _STORE_LOCK:
                    if (ov_etag is not None and ov_etag != _LAST_R2_ETAGS.get("overlay")) or (
                        st_etag is not None and st_etag != _LAST_R2_ETAGS.get("store")
                    ):
                        needs_refresh = True
                    elif (time.time() - _MEMORY_STORE_TS) >= _OWNER_CACHE_TTL_SEC:
                        needs_refresh = True
        except Exception:
            pass

    if not needs_refresh:
        return cur_hash

    invalidate_store_memory_cache()
    try:
        from backend.services.rewrite_dictionary import invalidate_rewrite_caches
        invalidate_rewrite_caches()
    except Exception:
        pass
    try:
        from backend.universal_phonetics import invalidate_phonetic_caches
        invalidate_phonetic_caches()
    except Exception:
        pass
    load_store_entries(force_refresh=True, is_owner=is_owner)
    return compute_lexicon_fingerprint(lex_list)


def _build_azure_ipa_ssml(plain_text: str, ipa_map: Dict[str, str]) -> str:
    """Wraps matched tokens in `<phoneme alphabet="ipa">` without double-escaping XML tags."""
    if not ipa_map:
        return xml_escape(plain_text)
    ordered_phrases = sorted(ipa_map.keys(), key=len, reverse=True)
    ssml_pat = re.compile(
        rf"{_BOUNDARY_LEFT}({'|'.join(re.escape(p) for p in ordered_phrases)}){_BOUNDARY_RIGHT}"
    )
    chunks: List[str] = []
    cursor = 0
    for m in ssml_pat.finditer(plain_text):
        st, en = m.span()
        phrase = m.group(1)
        chunks.append(xml_escape(plain_text[cursor:st]))
        ph_ipa = ipa_map.get(phrase, "")
        if ph_ipa:
            chunks.append(
                f'<phoneme alphabet="ipa" ph="{xml_escape(ph_ipa, quote=True)}">{xml_escape(phrase)}</phoneme>'
            )
        else:
            chunks.append(xml_escape(phrase))
        cursor = en
    chunks.append(xml_escape(plain_text[cursor:]))
    return "".join(chunks)


def apply_store_for_provider(
    text: str,
    *,
    locale: str = "hi-IN",
    provider: str = "edge-tts",
    voice_id: str = "",
    lexicon_entries: Optional[Sequence[Dict[str, Any]]] = None,
    voice_meta: Optional[Dict[str, Any]] = None,
    include_curated_defaults: bool = True,
    poem_overrides: Optional[Any] = None,
    preserve_clean_text: bool = False,
) -> Dict[str, Any]:
    """
    Applies pronunciation store + optional per-poem overrides + curated phonetics for a provider.
    Returns plain text, Google `customPronunciations` (`hi-IN`/`en-IN` only, <= 50),
    and Azure inline `<phoneme>` SSML body.
    When `preserve_clean_text=True` (used by Chirp 3: HD & Azure Studio F0), keeps clean
    original text untouched without substituting Edge-TTS respellings, emitting only IPA matches.
    """
    from backend.pronunciation_engine import apply_pronunciation_rules

    raw = normalize_indic_nfc(str(text or ""))
    loc = normalize_store_locale(locale)
    prov = str(provider or "edge-tts").strip().lower()
    if not raw.strip():
        return {
            "plain_text": raw,
            "ssml_inner": xml_escape(raw),
            "google_custom_pronunciations": [],
            "applied_rules": [],
        }

    # For Google Chirp 3: HD & Azure Studio F0 when preserve_clean_text=True, NEVER substitute Edge-TTS hacks.
    # Preserve clean original script and emit ONLY IPA matches (Google: hi-IN/en-IN; Azure: all Studio locales).
    is_google_prov = prov in ("google", "google-chirp3-hd", "chirp3_hd", "chirp3")
    is_azure_prov = prov in ("azure", "azure-f0", "azure_speech")
    if preserve_clean_text and (is_google_prov or is_azure_prov):
        clean_plain = raw
        ipa_rules: List[Dict[str, str]] = []
        ipa_by_phrase: Dict[str, str] = {}
        store_doc_g = load_store_entries()
        loc_bucket_g = store_doc_g.get(loc) or {}
        ipa_allowed = (loc in ("hi-IN", "en-IN")) if is_google_prov else True
        if ipa_allowed:
            for po in normalize_poem_overrides(poem_overrides):
                po_w = _nfc(po.get("word") or po.get("display_word") or "")
                po_ipa = _sanitize_ipa(str(po.get("ipa") or ""))
                if po_w and po_ipa and po_w not in ipa_by_phrase:
                    if re.search(rf"{_BOUNDARY_LEFT}{re.escape(po_w)}{_BOUNDARY_RIGHT}", clean_plain):
                        ipa_by_phrase[po_w] = po_ipa
                        ipa_rules.append({"display": po_w, "spoken": po_w, "ipa": po_ipa, "mode": "ipa", "source": "poem_override"})
            for s_entry in loc_bucket_g.values():
                if not isinstance(s_entry, dict):
                    continue
                sw = _nfc(s_entry.get("word") or "")
                s_ipa = _sanitize_ipa(str(s_entry.get("ipa") or ""))
                if sw and s_ipa and sw not in ipa_by_phrase:
                    if re.search(rf"{_BOUNDARY_LEFT}{re.escape(sw)}{_BOUNDARY_RIGHT}", clean_plain):
                        ipa_by_phrase[sw] = s_ipa
                        ipa_rules.append({"display": sw, "spoken": sw, "ipa": s_ipa, "mode": "ipa", "source": f"owner_store_{loc}"})
            for lex_e in (lexicon_entries or ()):
                if not isinstance(lex_e, dict):
                    continue
                lw = _nfc(lex_e.get("word") or lex_e.get("display_word") or lex_e.get("display") or lex_e.get("hindi") or lex_e.get("hinglish") or "")
                l_ipa = _sanitize_ipa(str(lex_e.get("ipa") or ""))
                if lw and l_ipa and lw not in ipa_by_phrase:
                    if re.search(rf"{_BOUNDARY_LEFT}{re.escape(lw)}{_BOUNDARY_RIGHT}", clean_plain):
                        ipa_by_phrase[lw] = l_ipa
                        ipa_rules.append({"display": lw, "spoken": lw, "ipa": l_ipa, "mode": "ipa", "source": "learned_global"})

        google_custom_only: List[Dict[str, str]] = (
            [
                {
                    "phrase": phrase,
                    "phoneticEncoding": "PHONETIC_ENCODING_IPA",
                    "pronunciation": ph_ipa,
                }
                for phrase, ph_ipa in list(ipa_by_phrase.items())[:50]
            ]
            if is_google_prov
            else []
        )
        return {
            "plain_text": clean_plain,
            "ssml_inner": _build_azure_ipa_ssml(clean_plain, ipa_by_phrase) if is_azure_prov else xml_escape(clean_plain),
            "google_custom_pronunciations": google_custom_only,
            "applied_rules": ipa_rules,
        }

    # Layer 0: Per-poem ("This Poem Only") overrides (highest priority)
    applied_store: List[Dict[str, str]] = []
    store_ipa_phrases: Dict[str, str] = {}
    working = raw

    poem_entries = normalize_poem_overrides(poem_overrides)
    if poem_entries:
        poem_rules: List[Dict[str, str]] = []
        loc_field = "spoken_ur" if loc == "ur-IN" else ("spoken_en" if loc == "en-IN" else "spoken_hi")
        for po in poem_entries:
            po_w = _nfc(po.get("word") or "")
            po_sp = _nfc(po.get(loc_field) or po.get("respelling") or po.get("spoken") or po.get("spokenHindi") or "")
            po_ipa = "" if loc == "ur-IN" else _sanitize_ipa(str(po.get("ipa") or ""))
            if loc == "ur-IN" and _has_devanagari(po_sp):
                continue
            if loc == "en-IN" and (_has_devanagari(po_sp) or _has_urdu(po_sp)):
                continue
            if po_w and (po_sp or po_ipa):
                poem_rules.append({"word": po_w, "respelling": po_sp or po_w, "ipa": po_ipa})
        if poem_rules:
            poem_rules.sort(key=lambda e: -len(e["word"]))
            p_parts = [
                f"(?i:{re.escape(e['word'])})" if _is_latin_only(e["word"]) else re.escape(e["word"])
                for e in poem_rules
            ]
            p_ex = {e["word"]: e for e in poem_rules if not _is_latin_only(e["word"])}
            p_low = {e["word"].lower(): e for e in poem_rules if _is_latin_only(e["word"])}
            p_re = re.compile(rf"{_BOUNDARY_LEFT}(?:{'|'.join(p_parts)}){_BOUNDARY_RIGHT}")
            p_chunks: List[str] = []
            p_last = 0
            for m in p_re.finditer(working):
                s, e_idx = m.span()
                tok = m.group(0)
                p_chunks.append(working[p_last:s])
                rule = p_ex.get(tok) or p_low.get(tok.lower())
                if rule:
                    rep = rule["respelling"] or tok
                    p_chunks.append(rep)
                    if rule.get("ipa"):
                        store_ipa_phrases[rep] = rule["ipa"]
                    applied_store.append({
                        "display": tok,
                        "spoken": rep,
                        "ipa": rule.get("ipa") or "",
                        "mode": "ipa" if rule.get("ipa") else "respelling",
                        "source": "poem_override",
                    })
                else:
                    p_chunks.append(tok)
                p_last = e_idx
            p_chunks.append(working[p_last:])
            working = "".join(p_chunks)

    # Layer 1: Owner persistent global store (highest persistent per-locale word-boundary match)
    store_doc = load_store_entries()
    loc_bucket = store_doc.get(loc) or {}
    if loc_bucket:
        ordered = sorted(loc_bucket.values(), key=lambda e: -len(e["word"]))
        parts = [
            f"(?i:{re.escape(e['word'])})" if _is_latin_only(e["word"]) else re.escape(e["word"])
            for e in ordered
        ]
        exact_lu = {e["word"]: e for e in ordered if not _is_latin_only(e["word"])}
        low_lu = {e["word"].lower(): e for e in ordered if _is_latin_only(e["word"])}
        store_re = re.compile(rf"{_BOUNDARY_LEFT}(?:{'|'.join(parts)}){_BOUNDARY_RIGHT}")

        out_parts: List[str] = []
        last = 0
        for m in store_re.finditer(working):
            s, e_idx = m.span()
            tok = m.group(0)
            out_parts.append(working[last:s])
            rule = exact_lu.get(tok) or low_lu.get(tok.lower())
            if rule:
                rep = rule["respelling"] or tok
                out_parts.append(rep)
                if rule.get("ipa"):
                    store_ipa_phrases[rep] = rule["ipa"]
                applied_store.append({
                    "display": tok,
                    "spoken": rep,
                    "ipa": rule.get("ipa") or "",
                    "mode": "ipa" if rule.get("ipa") else "respelling",
                    "source": f"owner_store_{loc}",
                })
            else:
                out_parts.append(tok)
            last = e_idx
        out_parts.append(working[last:])
        working = "".join(out_parts)

    # Layer 2: User lexicon + locked curated/Gemini rules (never overrides already-substituted store tokens)
    eng_res = apply_pronunciation_rules(
        display_text=working,
        voice_id=voice_id or loc,
        lexicon_entries=lexicon_entries,
        provider="ssml" if prov in ("azure", "azure-f0", "azure_speech") else "plain",
        include_curated_defaults=include_curated_defaults,
        voice_meta=voice_meta or {"locale": loc},
        poem_overrides=poem_overrides,
    )
    plain_text = eng_res["plain_text"] or working

    # Collect IPA overrides for Azure SSML & Google customPronunciations (hi-IN / en-IN only)
    ipa_map: Dict[str, str] = {}
    for r in (eng_res.get("applied_rules") or []):
        sp = _nfc(r.get("spoken") or r.get("display") or "")
        ip = _sanitize_ipa(str(r.get("ipa") or ""))
        if sp and ip and sp not in ipa_map:
            ipa_map[sp] = ip
    ipa_map.update(store_ipa_phrases)

    # Build Azure inner SSML cleanly with <phoneme alphabet="ipa" ph="..."> around matched IPA phrases
    ssml_inner = _build_azure_ipa_ssml(plain_text, ipa_map) if prov in ("azure", "azure-f0", "azure_speech") else xml_escape(plain_text)

    google_custom: List[Dict[str, str]] = []
    if loc in ("hi-IN", "en-IN") and ipa_map:
        seen_g = set()
        for phrase, ph_ipa in ipa_map.items():
            if not phrase or not ph_ipa or phrase in seen_g:
                continue
            if re.search(rf"{_BOUNDARY_LEFT}{re.escape(phrase)}{_BOUNDARY_RIGHT}", plain_text):
                seen_g.add(phrase)
                google_custom.append({
                    "phrase": phrase,
                    "phoneticEncoding": "PHONETIC_ENCODING_IPA",
                    "pronunciation": ph_ipa,
                })
                if len(google_custom) >= 50:
                    break

    return {
        "plain_text": plain_text,
        "ssml_inner": ssml_inner,
        "google_custom_pronunciations": google_custom,
        "applied_rules": applied_store + list(eng_res.get("applied_rules") or []),
    }
