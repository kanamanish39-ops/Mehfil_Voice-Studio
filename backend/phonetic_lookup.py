"""
Phonetic Lookup & IPA-to-Jay Compiler
Provides keyless multi-script phonetic lookup (Wiktionary API, Free Dictionary API, offline rules)
with local disk caching in data/phonetics_cache.json, and compiles IPA into TTS-ready Devanagari respellings.
"""

import json
import os
import re
import threading
from typing import Dict, Any, Tuple

from backend.config import DATA_DIR
from backend.hinglish_master_vocab import convert_hinglish_to_devanagari

CACHE_FILE = DATA_DIR / "phonetics_cache.json"

DATA_DIR.mkdir(parents=True, exist_ok=True)

# In-memory and disk cache
_PHONETICS_CACHE: Dict[str, Dict[str, Any]] = {}
_CACHE_LOCK = threading.RLock()

def load_phonetics_cache() -> Dict[str, Dict[str, Any]]:
    global _PHONETICS_CACHE
    with _CACHE_LOCK:
        if _PHONETICS_CACHE:
            return _PHONETICS_CACHE
        if CACHE_FILE.exists():
            try:
                with open(CACHE_FILE, "r", encoding="utf-8") as f:
                    _PHONETICS_CACHE = json.load(f)
                    return _PHONETICS_CACHE
            except Exception as e:
                print(f"⚠️ Phonetics cache load error: {e}")
                _PHONETICS_CACHE = {}
        return _PHONETICS_CACHE

def save_phonetics_cache():
    with _CACHE_LOCK:
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp_file = CACHE_FILE.with_name(f".{CACHE_FILE.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            with open(tmp_file, "w", encoding="utf-8") as f:
                json.dump(_PHONETICS_CACHE, f, ensure_ascii=False, indent=2)
            os.replace(tmp_file, CACHE_FILE)
        except Exception as e:
            print(f"⚠️ Phonetics cache save error: {e}")
            try:
                tmp_file.unlink(missing_ok=True)
            except Exception:
                pass

# Pre-seeded common poetic words IPA dictionary
BUILTIN_POETIC_IPA: Dict[str, Tuple[str, str]] = {
    "raaz": ("/raːz/", "राज़"),
    "राज़": ("/raːz/", "राज़"),
    "راز": ("/raːz/", "राज़"),
    "waqt": ("/ʋəqt̪/", "वक़्त"),
    "वक़्त": ("/ʋəqt̪/", "वक़्त"),
    "وقت": ("/ʋəqt̪/", "वक़्त"),
    "ishq": ("/ɪʃq/", "इश्क़"),
    "इश्क़": ("/ɪʃq/", "इश्क़"),
    "عشق": ("/ɪʃq/", "इश्क़"),
    "khamoshi": ("/xaːmoːʃiː/", "ख़ामोशी"),
    "ख़ामोशी": ("/xaːmoːʃiː/", "ख़ामोशी"),
    "خاموشی": ("/xaːmoːʃiː/", "ख़ामोशी"),
    "khuli": ("/kʰʊliː/", "खुली"),
    "खुली": ("/kʰʊliː/", "खुली"),
    "mehfil": ("/mɛɦfɪl/", "महफ़िल"),
    "महफ़िल": ("/mɛɦfɪl/", "महफ़िल"),
    "محفل": ("/mɛɦfɪl/", "महफ़िल"),
    "zindagi": ("/zɪnd̪əɡiː/", "ज़िंदगी"),
    "ज़िंदगी": ("/zɪnd̪əɡiː/", "ज़िंदगी"),
    "زندگی": ("/zɪnd̪əɡiː/", "ज़िंदगी"),
    "ghazal": ("/ɣəzəl/", "ग़ज़ल"),
    "ग़ज़ल": ("/ɣəzəl/", "ग़ज़ल"),
    "غزل": ("/ɣəzəl/", "ग़ज़ल"),
    "gham": ("/ɣəm/", "ग़म"),
    "ग़म": ("/ɣəm/", "ग़म"),
    "غم": ("/ɣəm/", "ग़म"),
    "sukoon": ("/sʊkuːn/", "सुकून"),
    "सुकून": ("/sʊkuːn/", "सुकून"),
    "mohabbat": ("/mʊɦəbbət̪/", "मोहब्बत"),
    "मोहब्बत": ("/mʊɦəbbət̪/", "मोहब्बत"),
    "lafz": ("/ləfz/", "लफ़्ज़"),
    "लफ़्ज़": ("/ləfz/", "लफ़्ज़"),
    "zakhm": ("/zəxm/", "ज़ख़्म"),
    "ज़ख़्म": ("/zəxm/", "ज़ख़्म"),
    "khatm": ("/xət̪m/", "ख़त्म"),
    "ख़त्म": ("/xət̪m/", "ख़त्म"),
    "qismat": ("/qɪsmət̪/", "क़िस्मत"),
    "क़िस्मत": ("/qɪsmət̪/", "क़िस्मत"),
    "tareef": ("/t̪aːriːf/", "तारीफ़"),
    "तारीफ़": ("/t̪aːriːf/", "तारीफ़"),
    "muskaan": ("/mʊskaːn/", "मुस्कान"),
    "मुस्कान": ("/mʊskaːn/", "मुस्कान"),
    "coffee": ("/ˈkɔːfi/", "कॉफ़ी"),
    "midnight": ("/ˈmɪdnaɪt/", "मिडनाइट"),
    "silence": ("/ˈsaɪləns/", "साइलेंस")
}


def offline_rule_phoneticizer(word: str) -> Tuple[str, str]:
    """
    Deterministic offline phoneticizer for Hindi, Urdu, and Hinglish.
    Returns (derived_ipa, compiled_devanagari).
    """
    w = word.strip().lower()
    if w in BUILTIN_POETIC_IPA:
        return BUILTIN_POETIC_IPA[w]

    # Convert to Devanagari first if Latin
    if re.search(r'[a-zA-Z]', w):
        dev = convert_hinglish_to_devanagari(w)
    else:
        dev = word.strip()

    # Create accurate phonetic IPA estimate from Devanagari (atomic base + optional nuqta)
    from backend.services.phonetic_guard import normalize_devanagari_for_tts
    dev = normalize_devanagari_for_tts(dev)
    ipa_map = {
        'क़': 'q', 'ख़': 'x', 'ग़': 'ɣ', 'ज़': 'z', 'फ़': 'f', 'झ़': 'ʒ',
        'ड़': 'ɽ', 'ढ़': 'ɽʱ',
        'क': 'k', 'ख': 'kʰ', 'ग': 'ɡ', 'घ': 'ɡʱ', 'ङ': 'ŋ',
        'च': 'tʃ', 'छ': 'tʃʰ', 'ज': 'dʒ', 'झ': 'dʒʱ', 'ञ': 'ɲ',
        'ट': 'ʈ', 'ठ': 'ʈʰ', 'ड': 'ɖ', 'ढ': 'ɖʱ', 'ण': 'ɳ',
        'त': 't̪', 'थ': 't̪ʰ', 'द': 'd̪', 'ध': 'd̪ʱ', 'न': 'n̪',
        'प': 'p', 'फ': 'pʰ', 'ब': 'b', 'भ': 'bʱ', 'म': 'm',
        'य': 'j', 'र': 'r', 'ल': 'l', 'व': 'ʋ',
        'श': 'ʃ', 'ष': 'ʂ', 'स': 's', 'ह': 'ɦ',
        'ऋ': 'rɪ', 'ृ': 'rɪ',
        'ा': 'ɑː', 'ि': 'ɪ', 'ी': 'iː', 'ु': 'ʊ', 'ू': 'uː',
        'े': 'eː', 'ै': 'ɛː', 'ो': 'oː', 'ौ': 'ɔː',
        'आ': 'ɑː', 'इ': 'ɪ', 'ई': 'iː', 'उ': 'ʊ', 'ऊ': 'uː',
        'ए': 'eː', 'ऐ': 'ɛː', 'ओ': 'oː', 'औ': 'ɔː', 'अ': 'ə',
        'ँ': '̃', 'ं': '̃', 'ः': 'h'
    }

    ipa_chars = []
    idx = 0
    n_dev = len(dev)
    while idx < n_dev:
        if idx + 1 < n_dev and dev[idx + 1] == '\u093c':
            cluster = dev[idx:idx + 2]
            idx += 2
        else:
            cluster = dev[idx]
            idx += 1
        if cluster in ipa_map:
            ipa_chars.append(ipa_map[cluster])
        elif cluster == '्':
            pass
        elif cluster == '\u093c':
            pass
        else:
            ipa_chars.append(cluster)

    derived_ipa = f"/{''.join(ipa_chars)}/"
    return derived_ipa, dev

def lookup_word_phonetics(word: str) -> Dict[str, Any]:
    """
    Main lookup orchestrator:
    1. Checks in-memory and disk cache.
    2. Checks pre-seeded poetic dictionary.
    3. Queries Wiktionary API (and transliterated variant if Hinglish).
    4. Queries Free Dictionary API (for English words).
    5. Falls back to offline phonological rule generator.
    6. Compiles IPA into TTS-enforceable Devanagari respelling.
    7. Caches and returns results.
    """
    w = word.strip()
    if not w:
        return {"word": "", "ipa": "", "respelling": "", "source": "empty", "success": False}

    cache = load_phonetics_cache()
    w_key = w.lower()

    if w_key in cache:
        cached = cache[w_key].copy()
        cached["source"] = "cache"
        return cached

    # 1. Check pre-seeded poetic lexicon
    if w_key in BUILTIN_POETIC_IPA:
        ipa, respelling = BUILTIN_POETIC_IPA[w_key]
        res = {
            "word": w,
            "ipa": ipa,
            "respelling": respelling,
            "source": "curated_lexicon",
            "success": True
        }
        cache[w_key] = res
        save_phonetics_cache()
        return res

    # 2. Deterministic offline phoneticizer (external web scraping disabled to prevent IPA/URL poisoning)
    found_ipa, respelling = offline_rule_phoneticizer(w)
    source = "offline_phoneticizer"

    res = {
        "word": w,
        "ipa": found_ipa,
        "respelling": respelling,
        "source": source,
        "success": True
    }
    return res
