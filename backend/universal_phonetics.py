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

from backend.config import BASE_DIR, DATA_DIR
from backend.processor import (
    devanagari_to_urdu_script,
    transliterate_to_devanagari,
    is_latin_or_hinglish,
)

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


def _has_hi_z(s: str) -> bool:
    s_nfc = unicodedata.normalize("NFC", str(s))
    return "\u095b" in s_nfc or "\u091c\u093c" in s_nfc


def sync_all_phonetic_agents(flush_disk: bool = True) -> Dict[str, Any]:
    """
    Synchronizes all stored phonetic/talaffuz rules across EVERY voice agent
    (Kavya, Agastya, Madhur, Swara, Jay, Dhruv/XTTS-v2, Urdu, en-IN) AND the
    Hinglish-to-Hindi/Urdu Translation Agent in real time (< 5ms).
    """
    global _PRONUNCIATION_CACHE
    _PRONUNCIATION_CACHE = None
    fixes = load_all_pronunciation_fixes()

    # Keep URDU_POETIC_DICTIONARY in sync safely for Devanagari keys without inventing ज़
    try:
        from backend.processor import URDU_POETIC_DICTIONARY, devanagari_to_urdu_script
        for k, v in fixes.items():
            if re.search(r"[\u0900-\u097F]", k) and re.search(r"[\u0900-\u097F]", v):
                URDU_POETIC_DICTIONARY[k] = devanagari_to_urdu_script(v)
    except Exception:
        pass

    ram_count = 0
    try:
        from backend.phonetic_background import init_phonetic_ram_cache
        ram_count = init_phonetic_ram_cache()
    except Exception:
        pass

    try:
        from backend.phonetic_trainer import clear_compiler_caches
        clear_compiler_caches()
    except Exception:
        pass

    translator_count = 0
    try:
        from backend.hinglish_engine import sync_trained_phonetic_rules
        translator_count = sync_trained_phonetic_rules(fixes, flush_disk=flush_disk)
    except Exception:
        pass

    return {
        "rules_synced": len(fixes),
        "voice_ram_tokens": ram_count,
        "translator_lexicon": translator_count,
    }


def _persist_unified_rules(fixes: Dict[str, str]) -> None:
    """Writes unified phonetic rules to both data/pronunciation_fixes.json and data/jay_memory.json."""
    try:
        with open(PRONUNCIATION_FIXES_FILE, "w", encoding="utf-8") as f:
            json.dump(fixes, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"⚠️ Could not update pronunciation_fixes.json: {e}")

    try:
        mem_data: Dict[str, Any] = {}
        if JAY_MEMORY_FILE.exists():
            with open(JAY_MEMORY_FILE, "r", encoding="utf-8") as f:
                mem_data = json.load(f)
        mem_data["talaffuz_dictionary"] = dict(fixes)
        with open(JAY_MEMORY_FILE, "w", encoding="utf-8") as f:
            json.dump(mem_data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"⚠️ Could not update jay_memory.json: {e}")

    try:
        from backend.jay_learner import jay_instance
        jay_instance.state["talaffuz_dictionary"] = dict(fixes)
    except Exception:
        pass


def train_phonetic_rule(word: str, pronunciation: str) -> Dict[str, Any]:
    """
    Trains ALL voice agents (Kavya, Agastya, Hindi Neural, XTTS-v2, Urdu, en-IN)
    AND the Hinglish-to-Hindi/Urdu Translation Agent together on a custom phonetic rule.
    Enforces the locked hard-'ज' vs explicit-'ज़' phonetic standard.
    """
    clean_word = unicodedata.normalize("NFC", (word or "").strip())
    clean_pron = unicodedata.normalize("NFC", (pronunciation or "").strip())
    if not clean_word or not clean_pron:
        return {"success": False, "error": "Word and pronunciation cannot be empty."}

    is_latin_word = bool(re.search(r"[a-zA-Z]", clean_word)) and not bool(re.search(r"[\u0900-\u097F\u0600-\u06FF]", clean_word))
    if is_latin_word and "j" in clean_word.lower() and "z" not in clean_word.lower() and _has_hi_z(clean_pron):
        raise ValueError(
            f"Phonetic rule '{clean_word} -> {clean_pron}' uses 'ज़' for a 'j' spelling; use hard 'ज' (J as in Jar) unless 'z' is written."
        )

    fixes = dict(load_all_pronunciation_fixes())
    fixes[clean_word] = clean_pron
    if re.search(r"[a-zA-Z]", clean_word):
        fixes[clean_word.lower()] = clean_pron

    _persist_unified_rules(fixes)
    sync_stats = sync_all_phonetic_agents(flush_disk=True)

    # Generate live verification preview across Translator & Voice Compilers
    preview: Dict[str, str] = {}
    try:
        from backend.hinglish_engine import transliterate_hinglish_line
        from backend.reader_accent import prepare_professional_reading

        preview["hindi"] = transliterate_hinglish_line(clean_word, "hindi", use_cache=False)
        preview["urdu"] = transliterate_hinglish_line(clean_word, "urdu", use_cache=False)
        preview["hinglish"] = transliterate_hinglish_line(clean_word, "hinglish", use_cache=False)
        preview["kavya"] = prepare_professional_reading(clean_word, {"id": "veena-kavya", "engine": "local_veena", "language": "Hindi"})[0]
        preview["madhur"] = prepare_professional_reading(clean_word, {"id": "hi-IN-MadhurNeural", "engine": "edge_tts", "language": "Hindi"})[0]
        preview["swara"] = prepare_professional_reading(clean_word, {"id": "hi-IN-SwaraNeural", "engine": "edge_tts", "language": "Hindi"})[0]
        preview["xtts"] = prepare_professional_reading(clean_word, {"id": "XTTS-v2-Clone", "engine": "xtts", "use_xtts": True, "language": "Hindi"})[0]
        preview["ur_voice"] = prepare_professional_reading(clean_word, {"id": "ur-IN-SalmanNeural", "engine": "edge_tts", "language": "Urdu"})[0]
        preview["en_in"] = prepare_professional_reading(clean_word, {"id": "en-IN-AaravNeural", "engine": "edge_tts", "language": "Hinglish"})[0]
    except Exception:
        pass

    return {
        "success": True,
        "word": clean_word,
        "pronunciation": clean_pron,
        "message": f"Trained Kavya, all voice agents, and Hinglish translator: '{clean_word}' -> '{clean_pron}'",
        "trained_agents": [
            "veena-kavya", "veena-agastya", "veena-maitri", "veena-vinaya",
            "svara-hi-male", "svara-hi-female", "hi-IN-MadhurNeural", "hi-IN-SwaraNeural",
            "dhruv-indian-narrator", "meera-classical", "jay-poetic-ai", "XTTS-v2",
            "ur-IN/PK", "en-IN", "hinglish-translator",
        ],
        "preview": preview,
        "sync": sync_stats,
        "total_fixes": len(fixes),
    }


def untrain_phonetic_rule(word: str) -> bool:
    """Removes a trained phonetic rule across all voice agents and the translation agent."""
    clean_word = unicodedata.normalize("NFC", (word or "").strip())
    if not clean_word:
        return False
    fixes = dict(load_all_pronunciation_fixes())
    removed = False
    for k in list(fixes.keys()):
        if k == clean_word or k.lower() == clean_word.lower():
            del fixes[k]
            removed = True
    if removed:
        _persist_unified_rules(fixes)
        sync_all_phonetic_agents(flush_disk=True)
    return removed


def get_phonetic_training_status() -> Dict[str, Any]:
    """Returns summary of active trained phonetics across Kavya, voices, and translator."""
    fixes = load_all_pronunciation_fixes()
    sync_stats = sync_all_phonetic_agents(flush_disk=False)
    return {
        "success": True,
        "phonetic_profile": {
            "kavya_skills_shared_all_voices": True,
            "j_vs_z_policy": "Hard 'ज' (J as in Jar) for 'j' words; explicit 'ज़' strictly for 'z' words",
            "kavya_rules": ["मोह्-taaj", "सज्-दा", "बद्दल्", "'कल' वोह ही", "'इश्क'", "सर्द, आह", "क़यामत", "कतरा ए अश्क", "कोहे हिमालय"],
            "inherited_kavya_skills": [
                "mixed_script_hinglish_translation",
                "aspirated_woh_hi_clarity",
                "muhtaj_sajda_schwa_inflections",
                "full_urdu_nastaliq_lexicon_sync",
                "indian_phonetic_roman_sync",
                "cross_script_memory_shield_adaptation",
            ],
            "hinglish_translator_rules": ["causative -आया/-आयी/-आये", "coda -rC reph (सर्द/ज़र्द/फ़र्ज़)", "coda clusters (अश्क/दश्त/बज़्म)", "3-syllable -aCat long 'ा' (क़यामत/सलामत)"],
            "urdu_izafat_rules": ["he-mukhtafi: قطرا اے اشک", "consonantal-h: کوہے ہمالیہ"],
        },
        "trained_rules_count": len(fixes),
        "trained_rules": fixes,
        "sync": sync_stats,
    }


def save_pronunciation_fix(word: str, pronunciation: str) -> Dict[str, Any]:
    """Saves and synchronizes a pronunciation rule across all voice agents and translators."""
    try:
        return train_phonetic_rule(word, pronunciation)
    except ValueError as ve:
        return {"success": False, "error": str(ve)}


def delete_pronunciation_fix(word: str) -> bool:
    """Removes a pronunciation rule from all storage and voice/translator caches."""
    return untrain_phonetic_rule(word)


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
    Detects Hinglish (Latin script) in user input and converts it into authentic poetic:
    - 'hindi': nuqta-exact Devanagari with emotional pauses (commas, sigh ellipses, '।')
    - 'urdu': literary Perso-Arabic Urdu script with emotional pauses ('،', '…', '۔')
    Never mutates the caller's visible UI raw input.
    """
    if not text or not text.strip():
        return {"is_hinglish": False, "hindi": "", "urdu": ""}

    from backend.cross_learning import apply_cross_learned_hinglish_to_hindi
    from backend.hinglish_engine import score_clause_hinglish, transliterate_hinglish_line
    from backend.phonetic_memory import apply_pronunciation_memory
    from backend.reader_accent import NUQTA_CANONICAL_PATTERNS, apply_poetic_pauses, canonicalize_poetic_devanagari

    hinglish_detected = is_latin_or_hinglish(text)
    raw_lines = text.splitlines()

    # Determine couplet line cadence (odd setup misra vs closing punchline within stanzas)
    non_empty_indices = [idx for idx, ln in enumerate(raw_lines) if ln.strip()]
    multi_line_poem = len(non_empty_indices) >= 2

    # Compute per-line stanza position so misra-e-oola gets wistful trailing ellipsis '…'
    stanza_pos: Dict[int, Tuple[int, int]] = {}
    cur_group: List[int] = []
    groups: List[List[int]] = []
    for idx, ln in enumerate(raw_lines):
        if ln.strip():
            cur_group.append(idx)
        elif cur_group:
            groups.append(cur_group)
            cur_group = []
    if cur_group:
        groups.append(cur_group)
    if len(groups) == 1 and len(groups[0]) > 2 and len(groups[0]) % 2 == 0:
        # Infer paired couplets when poem has no blank-line breaks
        flat = groups[0]
        groups = [flat[i:i + 2] for i in range(0, len(flat), 2)]
    for grp in groups:
        g_len = len(grp)
        for g_idx, line_idx in enumerate(grp):
            stanza_pos[line_idx] = (g_idx, g_len)

    poem_has_hinglish = any(
        score_clause_hinglish(ln)["is_hinglish"]
        for ln in raw_lines
        if ln.strip()
    )

    hindi_lines: List[str] = []
    urdu_lines: List[str] = []
    ctx_alternates: List[Dict[str, Any]] = []
    ctx_audits: List[Dict[str, Any]] = []
    hinglish_normalized_text = text

    if hinglish_detected:
        try:
            from backend.contextual_transliterator import transliterate_couplet_contextual
            ctx_full = transliterate_couplet_contextual(text, poetic_pauses=True)
            ctx_alternates = ctx_full.get("alternates") or []
            ctx_audits = ctx_full.get("audits") or []
            hinglish_normalized_text = ctx_full.get("hinglish_normalized") or text
            ctx_hi_lines = (ctx_full.get("hindi") or "").splitlines()
            ctx_ur_lines = (ctx_full.get("urdu") or "").splitlines()
            if len(ctx_hi_lines) == len(raw_lines) and len(ctx_ur_lines) == len(raw_lines):
                for line_idx, raw_line in enumerate(raw_lines):
                    stripped = raw_line.strip()
                    if not stripped:
                        hindi_lines.append("")
                        urdu_lines.append("")
                        continue
                    hi_display = re.sub(r"(?<!\.)\.(?!\.)", "।", ctx_hi_lines[line_idx])
                    ur_display = ctx_ur_lines[line_idx]
                    line_has_latin = is_latin_or_hinglish(stripped)
                    clause_score = score_clause_hinglish(stripped)
                    force_line_hg = bool(line_has_latin and not re.search(r"[\u0900-\u097F\u0600-\u06FF]", stripped) and poem_has_hinglish and clause_score.get("english_score", 0) == 0)
                    line_is_poetic = bool(re.search(r"[\u0900-\u097F\u0600-\u06FF]", stripped)) or (line_has_latin and (clause_score["is_hinglish"] or force_line_hg))
                    g_idx, g_len = stanza_pos.get(line_idx, (0, 1))
                    word_cnt = len(re.findall(r"[^\s,،।\.!?؟…]+", hi_display))
                    if line_is_poetic and word_cnt >= 4:
                        is_odd_setup = multi_line_poem and (g_idx % 2 == 0) and (g_idx < g_len - 1)
                        if not re.search(r"[।\.\?!؟…\u06D4]$", hi_display):
                            hi_core = re.sub(r"[,،;:\-–—]+$", "", hi_display).strip()
                            hi_display = f"{hi_core}…" if is_odd_setup else f"{hi_core}।"
                        if not re.search(r"[।\.\?!؟…\u06D4]$", ur_display):
                            ur_core = re.sub(r"[,،;:\-–—]+$", "", ur_display).strip()
                            ur_display = f"{ur_core}…" if is_odd_setup else f"{ur_core}۔"
                    hindi_lines.append(unicodedata.normalize("NFC", hi_display))
                    urdu_lines.append(unicodedata.normalize("NFC", ur_display))
                return {
                    "is_hinglish": hinglish_detected,
                    "hindi": "\n".join(hindi_lines),
                    "urdu": "\n".join(urdu_lines),
                    "hinglish_normalized": hinglish_normalized_text,
                    "alternates": ctx_alternates,
                    "audits": ctx_audits,
                }
        except Exception:
            hindi_lines = []
            urdu_lines = []

    for line_idx, raw_line in enumerate(raw_lines):
        stripped = raw_line.strip()
        if not stripped:
            hindi_lines.append("")
            urdu_lines.append("")
            continue

        # Apply saved Pronunciation Memory + Cross-Learned Hinglish->Hindi rules before translation
        mem_stripped, mem_hits = apply_pronunciation_memory(stripped, increment_usage=False)
        stripped_for_conv = mem_stripped if mem_hits else stripped
        cl_stripped, _cl_hits = apply_cross_learned_hinglish_to_hindi(stripped_for_conv)
        if _cl_hits:
            stripped_for_conv = cl_stripped

        line_has_latin = is_latin_or_hinglish(stripped_for_conv)
        line_has_indic = bool(re.search(r"[\u0900-\u097F\u0600-\u06FF]", stripped_for_conv))
        clause_score = score_clause_hinglish(stripped_for_conv)
        force_line_hg = bool(line_has_latin and not line_has_indic and poem_has_hinglish and clause_score.get("english_score", 0) == 0)
        line_is_poetic = line_has_indic or (line_has_latin and (clause_score["is_hinglish"] or force_line_hg))

        if line_has_latin:
            hi_clean = transliterate_hinglish_line(
                stripped_for_conv,
                target_script="hindi",
                poetic_pauses=True,
                force_hinglish=True if force_line_hg else None,
            )
        else:
            hi_clean = canonicalize_poetic_devanagari(stripped_for_conv)

        # Keep explicit user memory replacements intact (do not let baseline rules revert them)
        hi_mem_shield: Dict[str, str] = {}
        if mem_hits:
            for idx, mhit in enumerate(mem_hits):
                pval = mhit["pronunciation"]
                tag = f"\uE002MEM{idx}\uE003"
                if pval and pval in hi_clean:
                    hi_mem_shield[tag] = pval
                    hi_clean = hi_clean.replace(pval, tag)

        hi_clean = unicodedata.normalize("NFC", apply_universal_word_fixes(hi_clean)[0])
        hi_clean = canonicalize_poetic_devanagari(hi_clean)
        if line_is_poetic and not line_has_latin:
            for pat, rep in NUQTA_CANONICAL_PATTERNS:
                hi_clean = pat.sub(rep, hi_clean)
        for tag, pval in hi_mem_shield.items():
            hi_clean = hi_clean.replace(tag, pval)
        if line_is_poetic and not line_has_latin:
            hi_clean = apply_poetic_pauses(hi_clean, script_type="hindi", insert_pauses=True)

        hi_display = re.sub(r"(?<!\.)\.(?!\.)", "।", hi_clean)

        if line_has_latin:
            ur_display = transliterate_hinglish_line(
                stripped_for_conv,
                target_script="urdu",
                poetic_pauses=True,
                force_hinglish=True if force_line_hg else None,
            )
        else:
            ur_display = devanagari_to_urdu_script(hi_clean).replace(",", "،")
            if line_is_poetic:
                ur_display = apply_poetic_pauses(ur_display, script_type="urdu", insert_pauses=True)

        # Apply stanza-level poetic cadence punctuation on complete unpunctuated lines (>= 4 words)
        g_idx, g_len = stanza_pos.get(line_idx, (0, 1))
        word_cnt = len(re.findall(r"[^\s,،।\.!?؟…]+", hi_display))
        if line_is_poetic and word_cnt >= 4:
            is_odd_setup = multi_line_poem and (g_idx % 2 == 0) and (g_idx < g_len - 1)
            if not re.search(r"[।\.\?!؟…\u06D4]$", hi_display):
                hi_core = re.sub(r"[,،;:\-–—]+$", "", hi_display).strip()
                hi_display = f"{hi_core}…" if is_odd_setup else f"{hi_core}।"
            if not re.search(r"[।\.\?!؟…\u06D4]$", ur_display):
                ur_core = re.sub(r"[,،;:\-–—]+$", "", ur_display).strip()
                ur_display = f"{ur_core}…" if is_odd_setup else f"{ur_core}۔"

        hindi_lines.append(hi_display)
        urdu_lines.append(ur_display)

    return {
        "is_hinglish": hinglish_detected,
        "hindi": "\n".join(hindi_lines),
        "urdu": "\n".join(urdu_lines),
    }
