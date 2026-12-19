"""
Universal Pronunciation Retuning Pipeline
Provides universal pronunciation corrections across ALL voice models (Edge-TTS Hindi,
Urdu, Hinglish, Jay, Dhruv, and all local cloned voices) with engine-aware acoustic retuning.
"""

import json
import os
import re
import threading
import unicodedata
from pathlib import Path
from typing import Dict, List, Tuple, Any, Optional

from backend.config import BASE_DIR, DATA_DIR
from backend.processor import (
    devanagari_to_urdu_script,
    transliterate_to_devanagari,
    is_latin_or_hinglish,
)

JAY_MEMORY_FILE = DATA_DIR / "jay_memory.json"
PRONUNCIATION_FIXES_FILE = DATA_DIR / "pronunciation_fixes.json"

DATA_DIR.mkdir(parents=True, exist_ok=True)

# Cache in-memory + per-path file IO locks
_PRONUNCIATION_CACHE: Optional[Dict[str, str]] = None
_PHONETICS_IO_LOCK = threading.RLock()
_PATH_LOCKS_GUARD = threading.Lock()
_PATH_LOCKS: Dict[str, threading.RLock] = {}


def get_path_lock(path: Path) -> threading.RLock:
    """Returns a process-wide re-entrant lock shared across modules writing the same JSON file."""
    key = str(path.resolve())
    with _PATH_LOCKS_GUARD:
        lock = _PATH_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _PATH_LOCKS[key] = lock
        return lock


def _atomic_write_json(path: Path, payload: Any) -> None:
    import time as _time

    lock = get_path_lock(path)
    with lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
            for attempt in range(4):
                try:
                    os.replace(tmp_path, path)
                    return
                except PermissionError:
                    if attempt == 3:
                        raise
                    _time.sleep(0.015 * (attempt + 1))
        except Exception:
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass
            raise


def invalidate_phonetic_caches() -> None:
    """Synchronizes in-memory pronunciation caches and cached previews after rules change."""
    global _PRONUNCIATION_CACHE
    with _PHONETICS_IO_LOCK:
        _PRONUNCIATION_CACHE = None
    try:
        from backend.phonetic_background import refresh_phonetic_ram_cache

        refresh_phonetic_ram_cache()
    except Exception as exc:
        print(f"⚠️ Phonetic RAM cache refresh note: {exc}")


def load_all_pronunciation_fixes() -> Dict[str, str]:
    """
    Loads all saved pronunciation word fixes.
    Merges talaffuz_dictionary from data/jay_memory.json and data/pronunciation_fixes.json.
    """
    global _PRONUNCIATION_CACHE
    with _PHONETICS_IO_LOCK:
        if _PRONUNCIATION_CACHE is not None:
            return _PRONUNCIATION_CACHE

        fixes: Dict[str, str] = {}

        # 1. Load from jay_memory.json
        if JAY_MEMORY_FILE.exists():
            try:
                with open(JAY_MEMORY_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    dict_in_mem = data.get("talaffuz_dictionary", {})
                    if isinstance(dict_in_mem, dict):
                        for k, v in dict_in_mem.items():
                            fixes[unicodedata.normalize("NFC", str(k).strip())] = unicodedata.normalize("NFC", str(v).strip())
            except Exception as e:
                print(f"⚠️ Warning loading jay_memory.json: {e}")

        # 2. Load from standalone pronunciation_fixes.json if exists
        if PRONUNCIATION_FIXES_FILE.exists():
            try:
                with open(PRONUNCIATION_FIXES_FILE, "r", encoding="utf-8") as f:
                    standalone = json.load(f)
                    if isinstance(standalone, dict):
                        for k, v in standalone.items():
                            fixes[unicodedata.normalize("NFC", str(k).strip())] = unicodedata.normalize("NFC", str(v).strip())
            except Exception as e:
                print(f"⚠️ Warning loading pronunciation_fixes.json: {e}")

        _PRONUNCIATION_CACHE = fixes
        return _PRONUNCIATION_CACHE


def save_pronunciation_fix(word: str, pronunciation: str) -> Dict[str, Any]:
    """
    Saves a word pronunciation rule to both jay_memory.json and pronunciation_fixes.json.
    Normalizes with NFC Unicode.
    """
    global _PRONUNCIATION_CACHE
    clean_word = unicodedata.normalize("NFC", word.strip())
    clean_pron = unicodedata.normalize("NFC", pronunciation.strip())

    if not clean_word or not clean_pron:
        return {"success": False, "error": "Word and pronunciation cannot be empty"}

    with _PHONETICS_IO_LOCK, get_path_lock(JAY_MEMORY_FILE):
        fixes = load_all_pronunciation_fixes()
        fixes[clean_word] = clean_pron
        # Also save lowercase alias for Latin/Hinglish keys
        if re.search(r'[a-zA-Z]', clean_word):
            fixes[clean_word.lower()] = clean_pron

        _PRONUNCIATION_CACHE = fixes

        # 1. Update jay_memory.json atomically
        try:
            mem_data = {}
            if JAY_MEMORY_FILE.exists():
                with open(JAY_MEMORY_FILE, "r", encoding="utf-8") as f:
                    mem_data = json.load(f)
            if "talaffuz_dictionary" not in mem_data:
                mem_data["talaffuz_dictionary"] = {}
            mem_data["talaffuz_dictionary"][clean_word] = clean_pron
            if re.search(r'[a-zA-Z]', clean_word):
                mem_data["talaffuz_dictionary"][clean_word.lower()] = clean_pron

            _atomic_write_json(JAY_MEMORY_FILE, mem_data)
        except Exception as e:
            print(f"⚠️ Could not update jay_memory.json: {e}")

        # 2. Update standalone pronunciation_fixes.json atomically
        try:
            _atomic_write_json(PRONUNCIATION_FIXES_FILE, fixes)
        except Exception as e:
            print(f"⚠️ Could not update pronunciation_fixes.json: {e}")

    try:
        from backend.phonetic_background import refresh_phonetic_ram_cache

        refresh_phonetic_ram_cache()
    except Exception as exc:
        print(f"⚠️ Phonetic RAM cache refresh note: {exc}")

    return {
        "success": True,
        "word": clean_word,
        "pronunciation": clean_pron,
        "total_fixes": len(fixes)
    }


def delete_pronunciation_fix(word: str) -> bool:
    """Removes a pronunciation rule from all storage."""
    global _PRONUNCIATION_CACHE
    clean_word = unicodedata.normalize("NFC", word.strip())
    with _PHONETICS_IO_LOCK, get_path_lock(JAY_MEMORY_FILE):
        fixes = load_all_pronunciation_fixes()

        removed = False
        for k in [clean_word, clean_word.lower()]:
            if k in fixes:
                del fixes[k]
                removed = True

        _PRONUNCIATION_CACHE = fixes

        # Update jay_memory.json atomically
        if JAY_MEMORY_FILE.exists():
            try:
                with open(JAY_MEMORY_FILE, "r", encoding="utf-8") as f:
                    mem_data = json.load(f)
                t_dict = mem_data.get("talaffuz_dictionary", {})
                for k in [clean_word, clean_word.lower()]:
                    if k in t_dict:
                        del t_dict[k]
                _atomic_write_json(JAY_MEMORY_FILE, mem_data)
            except Exception as e:
                print(f"⚠️ Could not remove pronunciation from jay_memory.json: {e}")

        # Update pronunciation_fixes.json atomically
        try:
            _atomic_write_json(PRONUNCIATION_FIXES_FILE, fixes)
        except Exception as e:
            print(f"⚠️ Could not remove pronunciation from pronunciation_fixes.json: {e}")

    try:
        from backend.phonetic_background import refresh_phonetic_ram_cache

        refresh_phonetic_ram_cache()
    except Exception as exc:
        print(f"⚠️ Phonetic RAM cache refresh note: {exc}")

    return removed


# =====================================================================
# Stage A: Universal Word Fixes (Applied Longest-First)
# =====================================================================

def apply_universal_word_fixes(text: str) -> Tuple[str, List[Dict[str, str]]]:
    """
    Applies user-defined and learned pronunciation corrections across all voice engines.
    Uses Unicode NFC normalization and boundary-safe replacement longest-first.
    """
    if not text:
        return text, []

    normalized = unicodedata.normalize("NFC", text)
    fixes = load_all_pronunciation_fixes()
    if not fixes:
        return normalized, []

    applied_phonetics: List[Dict[str, str]] = []

    # Sort keys by length descending to match longest phrases first (e.g., 'dard-e-dil' before 'dil')
    sorted_words = sorted(fixes.keys(), key=lambda k: len(k), reverse=True)

    for word in sorted_words:
        pron = fixes[word]
        # Match with Unicode safe boundaries
        # Lookbehind and lookahead ensure word isn't part of a larger Devanagari/Arabic/Latin word
        pattern_str = r'(?<![\u0900-\u097F\u0600-\u06FF\w])' + re.escape(word) + r'(?![\u0900-\u097F\u0600-\u06FF\w])'
        regex = re.compile(pattern_str, re.IGNORECASE)

        if regex.search(normalized):
            normalized = regex.sub(pron, normalized)
            applied_phonetics.append({
                "word": word,
                "pronunciation": pron,
                "category": "user_talaffuz"
            })

    return normalized, applied_phonetics
