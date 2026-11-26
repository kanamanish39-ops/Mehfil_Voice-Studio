"""
Universal Pronunciation Retuning Pipeline
Provides universal pronunciation corrections across ALL voice models (Edge-TTS Hindi,
Urdu, Hinglish, Jay, Dhruv, and all local cloned voices) with engine-aware acoustic retuning.
"""

import json
import re
import unicodedata
from pathlib import Path
from typing import Dict, List, Tuple, Any, Optional

from backend.config import BASE_DIR
from backend.processor import (
    devanagari_to_urdu_script,
    transliterate_to_devanagari,
    is_latin_or_hinglish,
)

DATA_DIR = BASE_DIR / "data"
JAY_MEMORY_FILE = DATA_DIR / "jay_memory.json"
PRONUNCIATION_FIXES_FILE = DATA_DIR / "pronunciation_fixes.json"

DATA_DIR.mkdir(parents=True, exist_ok=True)

# Cache in-memory
_PRONUNCIATION_CACHE: Optional[Dict[str, str]] = None


def load_all_pronunciation_fixes() -> Dict[str, str]:
    """
    Loads all saved pronunciation word fixes.
    Merges talaffuz_dictionary from data/jay_memory.json and data/pronunciation_fixes.json.
    """
    global _PRONUNCIATION_CACHE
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

    fixes = load_all_pronunciation_fixes()
    fixes[clean_word] = clean_pron
    # Also save lowercase alias for Latin/Hinglish keys
    if re.search(r'[a-zA-Z]', clean_word):
        fixes[clean_word.lower()] = clean_pron

    _PRONUNCIATION_CACHE = fixes

    # 1. Update jay_memory.json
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

        with open(JAY_MEMORY_FILE, "w", encoding="utf-8") as f:
            json.dump(mem_data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"⚠️ Could not update jay_memory.json: {e}")

    # 2. Update standalone pronunciation_fixes.json
    try:
        with open(PRONUNCIATION_FIXES_FILE, "w", encoding="utf-8") as f:
            json.dump(fixes, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"⚠️ Could not update pronunciation_fixes.json: {e}")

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
    fixes = load_all_pronunciation_fixes()

    removed = False
    for k in [clean_word, clean_word.lower()]:
        if k in fixes:
            del fixes[k]
            removed = True

    _PRONUNCIATION_CACHE = fixes

    # Update jay_memory.json
    if JAY_MEMORY_FILE.exists():
        try:
            with open(JAY_MEMORY_FILE, "r", encoding="utf-8") as f:
                mem_data = json.load(f)
            t_dict = mem_data.get("talaffuz_dictionary", {})
            for k in [clean_word, clean_word.lower()]:
                if k in t_dict:
                    del t_dict[k]
            with open(JAY_MEMORY_FILE, "w", encoding="utf-8") as f:
                json.dump(mem_data, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    # Update pronunciation_fixes.json
    try:
        with open(PRONUNCIATION_FIXES_FILE, "w", encoding="utf-8") as f:
            json.dump(fixes, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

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


# =====================================================================
# Stage B: Unified Reader Engine Delegation
# =====================================================================

def retune_for_cloned_xtts(text: str) -> str:
    """Retunes text for local cloned XTTS-v2 runtimes (delegates to backend.reader_accent)."""
    if not text:
        return text
    from backend.hinglish_master_vocab import convert_hinglish_to_devanagari
    from backend.reader_accent import apply_hindi_broadcast_talaffuz
    if is_latin_or_hinglish(text):
        text = convert_hinglish_to_devanagari(text)
    if re.search(r"[\u0600-\u06FF]", text):
        from backend.jay_scripts import urdu_to_jay_devanagari
        text = urdu_to_jay_devanagari(text)
    return apply_hindi_broadcast_talaffuz(text, for_xtts=True)


def retune_for_hindi_neural(text: str, **kwargs) -> str:
    """Retunes text into nuqta-exact Devanagari for Hindi neural voices (delegates to backend.reader_accent)."""
    if not text:
        return text
    from backend.hinglish_master_vocab import convert_hinglish_to_devanagari
    from backend.reader_accent import apply_hindi_broadcast_talaffuz
    if is_latin_or_hinglish(text):
        text = convert_hinglish_to_devanagari(text)
    if re.search(r"[\u0600-\u06FF]", text):
        from backend.jay_scripts import urdu_to_jay_devanagari
        text = urdu_to_jay_devanagari(text)
    return apply_hindi_broadcast_talaffuz(text, for_xtts=False)


def retune_for_urdu_neural(text: str) -> str:
    """Retunes text into fluent Perso-Arabic Urdu for Urdu neural voices (delegates to backend.reader_accent)."""
    from backend.reader_accent import normalize_urdu_for_neural
    return normalize_urdu_for_neural(text)


def retune_for_hinglish_multilingual(text: str) -> str:
    """Retunes text into Indian-phonetic Roman for Hinglish en-IN voices (delegates to backend.reader_accent)."""
    from backend.reader_accent import calibrate_hinglish_for_indian_english
    return calibrate_hinglish_for_indian_english(text)


def prepare_spoken_line_for_voice(
    line: str,
    voice_meta: Dict[str, Any],
    is_misra_e_sani: bool = False,
    **kwargs
) -> Tuple[str, List[Dict[str, str]]]:
    """Master line preparation delegating to backend.reader_accent.prepare_professional_reading."""
    from backend.reader_accent import prepare_professional_reading
    return prepare_professional_reading(line, voice_meta, is_misra_e_sani=is_misra_e_sani)


def convert_hinglish_to_hindi_and_urdu(text: str) -> Dict[str, Any]:
    """
    Detects Hinglish (Latin script) in user input and converts it line-by-line into both:
    - 'hindi': pure nuqta-exact Devanagari (with single trailing '.' normalized to '।')
    - 'urdu': pure Nastaliq Urdu script
    Uses deterministic transliteration & curated dictionaries directly (never stale web cache).
    """
    if not text or not text.strip():
        return {"is_hinglish": False, "hindi": "", "urdu": ""}

    hinglish_detected = is_latin_or_hinglish(text)
    hindi_lines: List[str] = []
    urdu_lines: List[str] = []

    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            hindi_lines.append("")
            urdu_lines.append("")
            continue
        hi_clean = transliterate_to_devanagari(stripped) if is_latin_or_hinglish(stripped) else stripped
        hi_clean = unicodedata.normalize("NFC", apply_universal_word_fixes(hi_clean)[0])
        hi_display = re.sub(r"(?<!\.)\.(?!\.)", "।", hi_clean)
        ur_display = devanagari_to_urdu_script(hi_clean)
        hindi_lines.append(hi_display)
        urdu_lines.append(ur_display)

    return {
        "is_hinglish": hinglish_detected,
        "hindi": "\n".join(hindi_lines),
        "urdu": "\n".join(urdu_lines),
    }
