"""
Phonetic Lookup & IPA-to-Jay Compiler
Provides keyless multi-script phonetic lookup (Wiktionary API, Free Dictionary API, offline rules)
with local disk caching in data/phonetics_cache.json, and compiles IPA into TTS-ready Devanagari respellings.
"""

import json
import re
import urllib.parse
import unicodedata
from pathlib import Path
from typing import Dict, Any, Optional, Tuple, List
import requests

from backend.config import BASE_DIR
from backend.hinglish_master_vocab import convert_hinglish_to_devanagari

DATA_DIR = BASE_DIR / "data"
CACHE_FILE = DATA_DIR / "phonetics_cache.json"

DATA_DIR.mkdir(parents=True, exist_ok=True)

# In-memory and disk cache
_PHONETICS_CACHE: Dict[str, Dict[str, Any]] = {}

def load_phonetics_cache() -> Dict[str, Dict[str, Any]]:
    global _PHONETICS_CACHE
    if _PHONETICS_CACHE:
        return _PHONETICS_CACHE
    if CACHE_FILE.exists():
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                _PHONETICS_CACHE = json.load(f)
                return _PHONETICS_CACHE
        except Exception:
            _PHONETICS_CACHE = {}
    return _PHONETICS_CACHE

def save_phonetics_cache():
    try:
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(_PHONETICS_CACHE, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"⚠️ Phonetics cache save error: {e}")

# Pre-seeded common poetic words IPA dictionary
BUILTIN_POETIC_IPA: Dict[str, Tuple[str, str]] = {
    "raaz": ("/raːz/", "राज़"),
    "राज़": ("/raːz/", "राज़"),
    "راز": ("/raːz/", "राज़"),
    "waqt": ("/ʋəqt̪/", "वक़्त्"),
    "वक़्त": ("/ʋəqt̪/", "वक़्त्"),
    "وقت": ("/ʋəqt̪/", "वक़्त्"),
    "ishq": ("/ɪʃq/", "इश्क़्"),
    "इश्क़": ("/ɪʃq/", "इश्क़्"),
    "عشق": ("/ɪʃq/", "इश्क़्"),
    "khamoshi": ("/xaːmoːʃiː/", "ख़ामोशी"),
    "ख़ामोशी": ("/xaːmoːʃiː/", "ख़ामोशी"),
    "خاموشی": ("/xaːmoːʃiː/", "ख़ामोशी"),
    "khuli": ("/kʰʊliː/", "खुली"),
    "खुली": ("/kʰʊliː/", "खुली"),
    "mehfil": ("/mɛɦfɪl/", "मेह्फ़िल"),
    "महफ़िल": ("/mɛɦfɪl/", "मेह्फ़िल"),
    "محفل": ("/mɛɦfɪl/", "मेह्फ़िल"),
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
    "बेरहम": ("/beːrɛɦɛm/", "बेरेह्म"),
    "बे-रहम": ("/beːrɛɦɛm/", "बेरेह्म"),
    "बेरह्म": ("/beːrɛɦɛm/", "बेरेह्म"),
    "बेरेह्म": ("/beːrɛɦɛm/", "बेरेह्म"),
    "berahem": ("/beːrɛɦɛm/", "बेरेह्म"),
    "beraham": ("/beːrɛɦɛm/", "बेरेह्म"),
    "bayrehem": ("/beːrɛɦɛm/", "बेरेह्म"),
    "بے رحم": ("/beːrɛɦɛm/", "बेरेह्म"),
    "بےرحم": ("/beːrɛɦɛm/", "बेरेह्म"),
    "mohabbat": ("/mʊɦəbbət̪/", "मोहब्बत"),
    "मोहब्बत": ("/mʊɦəbbət̪/", "मोहब्बत"),
    "lafz": ("/ləfz/", "लफ़्ज़्"),
    "लफ़्ज़": ("/ləfz/", "लफ़्ज़्"),
    "zakhm": ("/zəxm/", "ज़ख़्म्"),
    "ज़ख़्म": ("/zəxm/", "ज़ख़्म्"),
    "khatm": ("/xət̪m/", "ख़त्म्"),
    "ख़त्म": ("/xət̪m/", "ख़त्म्"),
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

def clean_ipa_string(raw: str) -> str:
    """Strips outer slashes or brackets and extra wikitext artifacts."""
    clean = re.sub(r'[{}\[\]/|;]', '', raw).strip()
    clean = re.sub(r'^(?:hi|ur|en|hnd|urd):', '', clean).strip()
    if clean.lower() in {"n", "nom", "adj", "adv", "v", "m", "f", ""}:
        return ""
    return f"/{clean}/" if clean else ""

def compile_ipa_to_jay_script(ipa: str, original_word: str = "") -> str:
    """
    Compiles IPA phonemes directly into TTS-enforceable Devanagari respelling.
    Preserves authentic nuqtas (क़, ख़, ग़, ज़, फ़, झ़) and enforces North Indian schwa deletion.
    """
    if not ipa:
        # Fallback to devanagari conversion of original word
        if re.search(r'[a-zA-Z]', original_word):
            return convert_hinglish_to_devanagari(original_word)
        return original_word

    core = ipa.strip("/[] \t\n")

    # If already in builtin map, return compiled form
    w_low = original_word.strip().lower()
    if w_low in BUILTIN_POETIC_IPA:
        return BUILTIN_POETIC_IPA[w_low][1]

    # Pre-clean stress marks, syllable dots, and Wikitext artifacts
    core = re.sub(r"[ˈˌ\.\(\)\|;]", "", core)

    # Step-by-step IPA phoneme mapping
    # Fricatives and uvular consonants with nuqtas
    core = core.replace("q", "क़्")
    core = core.replace("x", "ख़्")
    core = core.replace("ɣ", "ग़्")
    core = core.replace("z", "ज़्")
    core = core.replace("f", "फ़्")
    core = core.replace("ʒ", "झ़्")
    core = core.replace("ʃ", "श्")
    core = core.replace("ɦ", "ह्")
    core = core.replace("h", "ह्")

    # Affricates and stops
    core = core.replace("tʃʰ", "छ्")
    core = core.replace("tʃ", "च्")
    core = core.replace("dʒʱ", "झ्")
    core = core.replace("dʒ", "ज्")
    core = core.replace("kʰ", "ख्")
    core = core.replace("k", "क्")
    core = core.replace("ɡʱ", "घ्")
    core = core.replace("ɡ", "ग्")
    core = core.replace("g", "ग्")
    core = core.replace("ʈʰ", "ठ्")
    core = core.replace("ʈ", "ट्")
    core = core.replace("ɖʱ", "ढ्")
    core = core.replace("ɖ", "ड्")
    core = core.replace("t̪ʰ", "थ्")
    core = core.replace("t̪", "त्")
    core = core.replace("tʰ", "थ्")
    core = core.replace("t", "त्")
    core = core.replace("d̪ʱ", "ध्")
    core = core.replace("d̪", "द्")
    core = core.replace("dʱ", "ध्")
    core = core.replace("d", "द्")
    core = core.replace("pʰ", "फ्")
    core = core.replace("p", "प्")
    core = core.replace("bʱ", "भ्")
    core = core.replace("b", "ब्")

    # Liquids & nasals
    core = core.replace("m", "म्")
    core = core.replace("n̪", "न्")
    core = core.replace("n", "न्")
    core = core.replace("ŋ", "ङ्")
    core = core.replace("ɲ", "ञ्")
    core = core.replace("r", "र्")
    core = core.replace("ɾ", "र्")
    core = core.replace("ɽʱ", "ढ़्")
    core = core.replace("ɽ", "ड़्")
    core = core.replace("l", "ल्")
    core = core.replace("ʋ", "व्")
    core = core.replace("v", "व्")
    core = core.replace("w", "व्")
    core = core.replace("j", "य्")
    core = core.replace("s", "स्")

    # Vowels (Long & Short)
    core = core.replace("ɑː", "ा")
    core = core.replace("ɑ", "ा")
    core = core.replace("aː", "ा")
    core = core.replace("a", "ा")
    core = core.replace("iː", "ी")
    core = core.replace("ɪ", "ि")
    core = core.replace("i", "ि")
    core = core.replace("uː", "ू")
    core = core.replace("ʊ", "ु")
    core = core.replace("u", "ु")
    core = core.replace("eː", "े")
    core = core.replace("e", "े")
    core = core.replace("ɛː", "ै")
    core = core.replace("ɛ", "ै")
    core = core.replace("æ", "ै")
    core = core.replace("oː", "ो")
    core = core.replace("o", "ो")
    core = core.replace("ɔː", "ॉ")
    core = core.replace("ɔ", "ॉ")
    core = core.replace("ɒ", "ॉ")
    core = core.replace("aɪ", "ाइ")
    core = core.replace("aʊ", "ाउ")
    core = core.replace("ə", "")  # inherent schwa
    core = core.replace("ʌ", "")

    # Nasalization diacritic
    core = core.replace("̃", "ँ")
    core = core.replace("~", "ँ")

    # Convert consecutive halants + matras to normal letters
    # E.g. 'क्' + 'ा' -> 'का'
    compiled = re.sub(r'्([ािीुूेैोौॉ])', r'\1', core)

    # Initial standalone matra to full vowel
    initial_vowels = {
        'ा': 'आ',
        'ि': 'इ',
        'ी': 'ई',
        'ु': 'उ',
        'ू': 'ऊ',
        'े': 'ए',
        'ै': 'ऐ',
        'ो': 'ओ',
        'ौ': 'औ',
        'ॉ': 'ऑ'
    }
    for matra, full_vowel in initial_vowels.items():
        if compiled.startswith(matra):
            compiled = full_vowel + compiled[len(matra):]
            break

    # Strip word-final halants that cause TTS clipping
    compiled = re.sub(r'्$', '', compiled)

    # If compiled string contains invalid characters (Latin remnants, digits, wikitext symbols), discard
    clean_compiled = compiled.strip(" \t\n")
    if not clean_compiled or clean_compiled == "्" or re.search(r'[a-zA-Z0-9|;<>/{}\[\]_~^]', clean_compiled) or not re.search(r'[\u0900-\u097F]', clean_compiled):
        if re.search(r'[a-zA-Z]', original_word):
            return convert_hinglish_to_devanagari(original_word)
        return original_word

    return unicodedata.normalize("NFC", clean_compiled)

def query_wiktionary_api(word: str) -> Optional[str]:
    """
    Queries en.wiktionary.org API for IPA.
    Returns cleaned IPA string if found.
    """
    headers = {"User-Agent": "MehfilVoiceStudio/1.0 (TTS Assistant; mailto:mehfil@studio.local)"}
    # Clean word
    target = word.strip()
    url = f"https://en.wiktionary.org/w/api.php?action=parse&format=json&prop=wikitext&page={urllib.parse.quote(target)}"

    try:
        resp = requests.get(url, headers=headers, timeout=4.0)
        if resp.status_code == 200:
            data = resp.json()
            wikitext = data.get("parse", {}).get("wikitext", {}).get("*", "")
            if wikitext:
                # Search for IPA templates: {{IPA|hi|/.../}}, {{IPA|ur|/.../}}, {{IPA|en|/.../}}, or {{IPA-hi|/.../}}
                matches = re.findall(r'\{\{IPA\|(?:hi|ur|en|hnd|urd)\|([^}]+)\}\}', wikitext, flags=re.IGNORECASE)
                if matches:
                    parts = [p.strip() for p in matches[0].split("|")]
                    for part in parts:
                        cleaned = clean_ipa_string(part)
                        if cleaned and len(cleaned) > 2 and not any(c in cleaned for c in "|;"):
                            return cleaned
                # Broader IPA match
                matches_broad = re.findall(r'/([^/]{2,20})/', wikitext)
                if matches_broad:
                    for mb in matches_broad:
                        if not any(c in mb for c in "|;{}[]<>"):
                            cleaned = clean_ipa_string(mb)
                            if cleaned:
                                return cleaned
    except Exception:
        pass
    return None

def query_free_dictionary_api(word: str) -> Optional[str]:
    """Queries api.dictionaryapi.dev for English words."""
    headers = {"User-Agent": "MehfilVoiceStudio/1.0"}
    url = f"https://api.dictionaryapi.dev/api/v2/entries/en/{urllib.parse.quote(word.strip())}"
    try:
        resp = requests.get(url, headers=headers, timeout=3.5)
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, list) and len(data) > 0:
                entry = data[0]
                # Try phonetic top-level
                if entry.get("phonetic"):
                    return clean_ipa_string(entry["phonetic"])
                # Try phonetics array
                for ph in entry.get("phonetics", []):
                    if ph.get("text"):
                        return clean_ipa_string(ph["text"])
    except Exception:
        pass
    return None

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

    dev = unicodedata.normalize("NFC", dev).translate(str.maketrans({
        "क़": "क़", "ख़": "ख़", "ग़": "ग़", "ज़": "ज़", "ड़": "ड़", "ढ़": "ढ़", "फ़": "फ़", "य़": "य़"
    }))

    # Create rough IPA estimate from Devanagari
    ipa_map = {
        'क़': 'q', 'ख़': 'x', 'ग़': 'ɣ', 'ज़': 'z', 'फ़': 'f', 'झ़': 'ʒ', 'ड़': 'ɽ', 'ढ़': 'ɽʱ', 'य़': 'j',
        'क\u093c': 'q', 'ख\u093c': 'x', 'ग\u093c': 'ɣ', 'ज\u093c': 'z', 'फ\u093c': 'f', 'झ\u093c': 'ʒ',
        'क': 'k', 'ख': 'kʰ', 'ग': 'ɡ', 'घ': 'ɡʱ', 'ङ': 'ŋ',
        'च': 'tʃ', 'छ': 'tʃʰ', 'ज': 'dʒ', 'झ': 'dʒʱ', 'ञ': 'ɲ',
        'ट': 'ʈ', 'ठ': 'ʈʰ', 'ड': 'ɖ', 'ढ': 'ɖʱ', 'ण': 'ɳ',
        'त': 't̪', 'थ': 't̪ʰ', 'द': 'd̪', 'ध': 'd̪ʱ', 'न': 'n̪',
        'प': 'p', 'फ': 'pʰ', 'ब': 'b', 'भ': 'bʱ', 'म': 'm',
        'य': 'j', 'र': 'r', 'ल': 'l', 'व': 'ʋ',
        'श': 'ʃ', 'ष': 'ʂ', 'स': 's', 'ह': 'ɦ',
        'ा': 'aː', 'ि': 'ɪ', 'ी': 'iː', 'ु': 'ʊ', 'ू': 'uː',
        'े': 'eː', 'ै': 'ɛː', 'ो': 'oː', 'ौ': 'ɔː',
        'आ': 'aː', 'इ': 'ɪ', 'ई': 'iː', 'उ': 'ʊ', 'ऊ': 'uː',
        'ए': 'eː', 'ऐ': 'ɛː', 'ओ': 'oː', 'औ': 'ɔː', 'अ': 'ə',
        'ँ': '̃', 'ं': '̃', 'ः': 'h'
    }

    cons_chars = set("कखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसहक़ख़ग़ज़ड़ढ़फ़य़\u0958\u0959\u095a\u095b\u095c\u095d\u095e\u095f")
    ipa_chars = []
    n_dev = len(dev)
    idx_ch = 0
    while idx_ch < n_dev:
        ch = dev[idx_ch]
        pair = dev[idx_ch:idx_ch + 2]
        if len(pair) == 2 and pair in ipa_map:
            ipa_chars.append(ipa_map[pair])
            step = 2
            is_cons = True
        elif ch in ipa_map:
            ipa_chars.append(ipa_map[ch])
            step = 1
            is_cons = ch in cons_chars
        elif ch in ('्', '\u093c'):
            step = 1
            is_cons = False
        else:
            ipa_chars.append(ch)
            step = 1
            is_cons = False

        if is_cons and idx_ch + step < n_dev:
            nxt_ch = dev[idx_ch + step]
            if nxt_ch != '्' and nxt_ch in cons_chars:
                ipa_chars.append("ə")
        idx_ch += step

    derived_ipa = f"/{''.join(ipa_chars)}/"
    return derived_ipa, dev

def lookup_word_phonetics(word: str, allow_online: bool = False) -> Dict[str, Any]:
    """
    Main lookup orchestrator:
    1. Checks in-memory and disk cache.
    2. Checks pre-seeded poetic dictionary & Classical Urdu Tutor lexicon.
    3. Optionally queries Online Urdu Tutor (Wiktionary section-scoped batch) when allow_online=True.
    4. Falls back cleanly to offline phonological rule generator without IPA/URL poisoning.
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

    # 2. Check Urdu Tutor (local curated/auto-learned, plus safe online lookup if explicitly enabled)
    try:
        from backend.urdu_tutor import lookup_urdu_tutor_word
        t_res = lookup_urdu_tutor_word(w, fetch_online=bool(allow_online), auto_learn=bool(allow_online))
        entry = t_res.get("entry")
        if t_res.get("found") and entry:
            return {
                "word": w,
                "ipa": entry.get("ipa", ""),
                "respelling": entry.get("word_hi", w),
                "urdu": entry.get("word_ur", ""),
                "tutor_rule": entry.get("tutor_rule", ""),
                "source": entry.get("source", "urdu_tutor"),
                "success": True,
            }
    except Exception:
        pass

    # 3. Deterministic offline phoneticizer fallback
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
