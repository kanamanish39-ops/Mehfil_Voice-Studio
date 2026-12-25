"""
Mehfil Voice Studio - Deterministic $0 4-Language Auto-Skill Harvester
======================================================================
Extracts strictly validated Hindi (`hi`), Urdu (`ur`), Hinglish (`hinglish`),
and literary English (`en`) pronunciation improvements during Studio recitations:
  - 100% pure Python (< 5 ms, $0, zero LLM/cloud calls, zero network I/O)
  - Strict guardrails against no-ops, mid-word Indic/Urdu hyphens, `ड़`/`ढ़`
    alteration, Sanskrit/normal-Hindi allowlist mutations, and English stopwords.
"""

from __future__ import annotations

import re
import unicodedata
from typing import AbstractSet, Any, Dict, Iterable, List, Optional, Set

from backend.edge_tts_diction import (
    _CORE_HINGLISH_SET,
    _ENGLISH_PROTECTED_WORDS,
    _ENGLISH_SUFFIX_RE,
    _EVERYDAY_EN_DIGRAPHS,
    _HINDI_SANSKRIT_ALLOWLIST,
    _prepare_urdu_edge_tts,
    apply_hindi_ghazal_diction_layer,
    clean_word_for_tweak_suggestions,
    normalize_devanagari_nfc,
    sanitize_edge_tts_text,
)
from backend.pronunciation_engine import PROTECTED_NUQTA_HOMOGRAPHS, normalize_indic_nfc

_DEV_RE = re.compile(r"[\u0900-\u097F]")
_URDU_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
_IPA_OR_XML_RE = re.compile(r"[<>ːˈˌ̪̯̩̃͡ʔʕʃʒɣŋʈɖɾɲɛɔæɪʊəɑɡ]")
_PRECOMPOSED_NUQTA_RE = re.compile(r"[\u0958-\u095F]")
_ARABIC_NON_URDU_GLYPH_RE = re.compile(r"[كيىةأإ]")

# Safe everyday Hindi / Sanskrit stems & verbs that must NEVER be glided/harvested
_DEV_HARVEST_ALLOWLIST: frozenset[str] = frozenset({
    *_HINDI_SANSKRIT_ALLOWLIST,
    "महा", "महत्", "महत्वपूर्ण", "महासागर", "महाराज", "महर्षि", "कविता", "साहित्य",
    "प्रकाश", "आकाश", "धरती", "भारत", "पहला", "पहली", "पहले", "पहचान", "पहरा",
    "चाहना", "चाहता", "चाहती", "चाहते", "कहना", "कहता", "कहती", "कहते", "कहा", "कही",
    "रहना", "रहता", "रहती", "रहते", "रहा", "रही", "रहे", "सहना", "सहता", "सहती",
    "बहना", "बहता", "बहती", "बहते", "चहकना", "ठहरना", "ठहरा", "लहर", "लहराना",
    "नहर", "शहद", "बहन", "गहन", "सहरा", "सहकार", "जवाब", "सवाल", "दिल", "प्यार",
    "रात", "शाम", "सुबह", "याद", "बात", "ख़ुद", "नहीं", "कहाँ", "जहाँ", "यहाँ", "वहाँ",
})

# Common English stopwords & everyday short tokens that must NEVER enter Hinglish
_COMMON_EN_STOPWORDS: frozenset[str] = frozenset({
    "a", "an", "and", "are", "as", "at", "bar", "be", "been", "by", "call", "can", "car",
    "dam", "day", "did", "do", "does", "done", "end", "far", "for", "from", "get", "got",
    "gum", "had", "has", "have", "he", "her", "here", "him", "his", "how", "hum", "i",
    "if", "in", "into", "is", "it", "its", "jam", "log", "long", "man", "may", "me",
    "men", "more", "most", "my", "no", "not", "now", "of", "off", "on", "one", "only",
    "or", "our", "out", "over", "own", "pal", "put", "ram", "run", "say", "see", "she",
    "side", "so", "some", "such", "sun", "than", "that", "the", "their", "them", "then",
    "there", "these", "they", "this", "those", "to", "too", "two", "under", "up", "us",
    "use", "very", "was", "way", "we", "well", "were", "what", "when", "where", "which",
    "who", "whom", "whose", "why", "will", "with", "would", "you", "your",
    *_EVERYDAY_EN_DIGRAPHS,
})

# Curated Perso-Arabic / Hindustani AH->EH roots (only harvested if unseen)
_SAFE_HI_GLIDE_STEM_RULES: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"^मह([फफ़][ूु]ज़|[कक़][ूु]म|ब[ूु]बा|ज[ूु]र|ल[ूु]क|स[ूु]लात|त[ा]?ब[ा]?[ंँ]?)$"), r"मेह\1"),
    (re.compile(r"^शह([जज़][ा]?द[ाेी]|[र][ग][ा]?ह|[र][य][ा]?र|[र][ी]?य[त]?|ज़[ा]?द[ाेी])$"), r"शेह\1"),
    (re.compile(r"^रह([म][त][ेों]*|[म][द][ि]ल|[ब][र][िीो]*|[न][ु][म][ा])$"), r"रेह\1"),
    (re.compile(r"^तह([ख़ख][ा]?न[ाे]|[र][ी]?र[ेों]*|[ज़ज][ी]?ब[ेों]*|[म][त])$"), r"तेह\1"),
    (re.compile(r"^बेह([त][र][ी]?[न]?|[ल][ा]?न[ा])$"), r"बेह\1"),
    (re.compile(r"^बह([त][र][ी]?[न]?)$"), r"बेह\1"),
)

# Perso-Arabic nuqta restoration inflection patterns for common Urdu loans missed in base lists
_SAFE_HI_NUQTA_PATTERNS: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"^जखम(.*)$"), r"ज़ख़्म\1"),
    (re.compile(r"^खामोश(.*)$"), r"ख़ामोश\1"),
    (re.compile(r"^गुजर(.*)$"), r"गुज़र\1"),
    (re.compile(r"^नजर(.*)$"), r"नज़र\1"),
    (re.compile(r"^इंतजार(.*)$"), r"इंतज़ार\1"),
    (re.compile(r"^फरेब(.*)$"), r"फ़रेब\1"),
    (re.compile(r"^मुसाफिर(.*)$"), r"मुसाफ़िर\1"),
    (re.compile(r"^गजल(.*)$"), r"ग़ज़ल\1"),
    (re.compile(r"^फुरसत(.*)$"), r"फ़ुर्सत\1"),
    (re.compile(r"^हकीकत(.*)$"), r"हक़ीक़त\1"),
)

_DEV_CLASS = r"\u0900-\u0963\u0966-\u096F\u0971-\u097F"
_UR_CLASS = r"\u0610-\u061A\u0620-\u065F\u066E-\u06D3\u06D5-\u06FC"
_DEV_COMPOUND_RE = re.compile(rf"(?<![{_DEV_CLASS}A-Za-z])([{_DEV_CLASS}]{{2,}}(?:\s*-\s*[{_DEV_CLASS}]+){{1,2}})(?![{_DEV_CLASS}A-Za-z])")
_DEV_TOKEN_RE = re.compile(rf"(?<![{_DEV_CLASS}A-Za-z-])([{_DEV_CLASS}]{{2,}})(?![{_DEV_CLASS}A-Za-z-])")
_UR_COMPOUND_RE = re.compile(rf"(?<![{_UR_CLASS}A-Za-z])([{_UR_CLASS}]{{2,}}(?:\s*-\s*[{_UR_CLASS}]+){{1,2}})(?![{_UR_CLASS}A-Za-z])")
_UR_TOKEN_RE = re.compile(rf"(?<![{_UR_CLASS}A-Za-z-])([{_UR_CLASS}]{{2,}})(?![{_UR_CLASS}A-Za-z-])")
_HINGLISH_COMPOUND_RE = re.compile(r"\b([A-Za-z]{2,})-(e|eh|o|oh)-([A-Za-z]{2,})\b", re.IGNORECASE)
_HINGLISH_UNAMBIGUOUS_TOKEN_RE = re.compile(
    r"\b([A-Za-z]*(?:kh|gh|zh|qa|qi|qu)[A-Za-z]{2,}|[A-Za-z]{3,}(?:shab|gham|dastoor|ghuroor|mohabbat|tanhai|zindagi|khamosh|intezaar))\b",
    re.IGNORECASE,
)

# Strictly unambiguous silent/irregular literary English words only (<= 1 hyphen/token, 0 stopwords)
_LITERARY_EN_REWRITES: Dict[str, str] = {
    "chiaroscuro": "kee-aar uh skyoo-roh",
    "soliloquy": "suh-lil uh kwee",
    "ephemeral": "ih-fem er ul",
    "eloquence": "el-uh kwuns",
    "serendipity": "ser-un dip uh-tee",
    "labyrinth": "lab-uh rinth",
    "reverie": "rev-uh ree",
    "cacophony": "kuh-kof uh nee",
    "euphony": "yoo-fuh nee",
    "rendezvous": "ron-day voo",
    "vignette": "vin-yet",
    "bouquet": "boo-kay",
    "silhouette": "sil-oo et",
    "synchronicity": "sing-kruh nis uh-tee",
    "cacophonous": "kuh-kof uh nus",
}
_EN_TOKEN_RE = re.compile(r"\b([A-Za-z]{5,}(?:-[A-Za-z]{3,})?)\b")

_HINGLISH_VOWEL_SWAPS: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"\bsham\b", re.I), "shaam"),
    (re.compile(r"\bgam\b", re.I), "ghaam"),
    (re.compile(r"\braj\b", re.I), "raaz"),
    (re.compile(r"\byad\b", re.I), "yaad"),
    (re.compile(r"\bsahil\b", re.I), "saahil"),
    (re.compile(r"\bsehar\b", re.I), "seh-har"),
    (re.compile(r"\bkhabar\b", re.I), "kha-bar"),
    (re.compile(r"\bnazar\b", re.I), "na-zar"),
)


def _norm_existing_sets(existing_keys: Optional[AbstractSet[str]]) -> tuple[Set[str], Set[str]]:
    exact: Set[str] = set()
    lower: Set[str] = set()
    for raw_k in existing_keys or ():
        k = normalize_indic_nfc(str(raw_k or "")).strip()
        if not k:
            continue
        k = re.sub(r"[\u2010-\u2015\u2212]", "-", k)
        exact.add(k)
        lower.add(k.lower())
    return exact, lower


def _has_same_retroflex_counts(word: str, spoken: str) -> bool:
    w_nfc = normalize_indic_nfc(word)
    s_nfc = normalize_indic_nfc(spoken)
    return (
        w_nfc.count("ड\u093c") == s_nfc.count("ड\u093c")
        and w_nfc.count("ढ\u093c") == s_nfc.count("ढ\u093c")
        and w_nfc.count("ड़") == s_nfc.count("ड़")
        and w_nfc.count("ढ़") == s_nfc.count("ढ़")
    )


def _is_in_memory_protected_english(token: str) -> bool:
    """Zero-network pure-Python check for protected English words & stopwords."""
    tok = re.sub(r"^[^A-Za-z]+|[^A-Za-z]+$", "", str(token or "").strip())
    if not tok or not tok.isascii() or not tok.isalpha():
        return False
    low = tok.lower()
    if low in _CORE_HINGLISH_SET:
        return False
    if low in _COMMON_EN_STOPWORDS or low in _ENGLISH_PROTECTED_WORDS or low in _EVERYDAY_EN_DIGRAPHS:
        return True
    return len(low) >= 5 and bool(_ENGLISH_SUFFIX_RE.match(low))


def validate_harvested_entry(entry: Any) -> bool:
    """
    Strictly validates a candidate `auto_learned_lexicon.json` entry before persistence:
      - Valid `lang` (`hi | ur | hinglish | en`)
      - Non-empty, non-identity `spoken_*` matching `lang`
      - ZERO mid-word Devanagari/Urdu hyphens (`-`)
      - ZERO `ड़`/`ढ़` nuqta alteration
      - ZERO XML/SSML/IPA glyphs or precomposed `U+0958..U+095F`
      - ZERO allowlist or English stopword collisions
    """
    if not isinstance(entry, dict):
        return False
    lang = str(entry.get("lang") or "").strip().lower()
    if lang not in ("hi", "ur", "hinglish", "en"):
        return False

    word = clean_word_for_tweak_suggestions(entry.get("word") or "")
    if not word or len(word) < 2 or len(word) > 80 or word.isdigit():
        return False

    if lang == "hi":
        spoken = normalize_devanagari_nfc(str(entry.get("spoken_hi") or "").strip())
        if not spoken or not _DEV_RE.search(spoken) or _URDU_RE.search(spoken):
            return False
        if re.search(r"[A-Za-z]", spoken):
            return False
        if "-" in spoken or "–" in spoken or "—" in spoken:
            return False
        if _PRECOMPOSED_NUQTA_RE.search(word + spoken):
            return False
        if not _has_same_retroflex_counts(word, spoken):
            return False
        if word in _DEV_HARVEST_ALLOWLIST or word in PROTECTED_NUQTA_HOMOGRAPHS:
            return False
        if spoken.strip().casefold() == word.strip().casefold():
            return False
    elif lang == "ur":
        spoken = unicodedata.normalize("NFC", str(entry.get("spoken_ur") or "").strip())
        if not spoken or not _URDU_RE.search(spoken) or _DEV_RE.search(spoken):
            return False
        if re.search(r"[A-Za-z]", spoken):
            return False
        if "-" in spoken or "–" in spoken or "—" in spoken:
            return False
        if _ARABIC_NON_URDU_GLYPH_RE.search(spoken):
            return False
        if spoken.strip().casefold() == word.strip().casefold():
            return False
    else:
        spoken = unicodedata.normalize("NFC", str(entry.get("spoken_en") or "").strip())
        if not spoken or _DEV_RE.search(spoken) or _URDU_RE.search(spoken):
            return False
        if not re.search(r"[A-Za-z]", spoken):
            return False
        if any(tok.count("-") > 1 for tok in spoken.split()):
            return False
        w_low = word.lower()
        if lang == "hinglish":
            parts = [p for p in re.split(r"[-\s]+", w_low) if p]
            if w_low in _COMMON_EN_STOPWORDS or _is_in_memory_protected_english(w_low):
                return False
            # Reject hyphenated English phrases whose parts are all standard English stopwords/vocab
            if parts and all(p in _COMMON_EN_STOPWORDS or _is_in_memory_protected_english(p) for p in parts):
                return False
        else:
            if w_low in _COMMON_EN_STOPWORDS:
                return False
        if spoken.strip().casefold() == word.strip().casefold():
            return False

    if _IPA_OR_XML_RE.search(spoken):
        return False
    return True


def _polish_devanagari_compound(compound_nfc: str) -> str:
    glided = apply_hindi_ghazal_diction_layer(compound_nfc)
    glided = normalize_devanagari_nfc(re.sub(r"[\u2010-\u2015\u2212]", "-", glided))
    if "-" in glided:
        # Join leftover Indic compound hyphen cleanly without breaking words
        parts = [p.strip() for p in re.split(r"\s*-\s*", glided) if p.strip()]
        if len(parts) >= 2:
            glided = " ".join(parts)
    return sanitize_edge_tts_text(glided, "hi-IN-MadhurNeural").strip()


def _polish_hinglish_compound(left: str, link: str, right: str) -> str:
    l_clean = left.lower()
    r_clean = right.lower()
    for pat, rep in _HINGLISH_VOWEL_SWAPS:
        l_clean = pat.sub(rep, l_clean)
        r_clean = pat.sub(rep, r_clean)
    lk = "eh" if link.lower() in ("e", "eh") else "oh"
    # Keep <= 1 hyphen per whitespace-delimited token to preserve Edge-TTS cadence safety
    cand = f"{l_clean} {lk} {r_clean}"
    return re.sub(r"\s+", " ", cand).strip()


def _polish_hinglish_token(tok: str) -> str:
    low = tok.lower()
    if low in _COMMON_EN_STOPWORDS or _is_in_memory_protected_english(low):
        return ""
    out = low
    if out.endswith("q"):
        out = out[:-1] + "k"
    out = re.sub(r"\bkh(?=[aeiou])", "kh-", out)
    out = re.sub(r"\bgh(?=[aeiou])", "gh-", out)
    if out == low:
        return ""
    if any(p.count("-") > 1 for p in out.split()):
        return ""
    return out


def harvest_edge_skills_from_text(
    text: str,
    locale: str = "hi-IN",
    existing_keys: Optional[AbstractSet[str]] = None,
    *,
    max_harvest: int = 24,
) -> List[Dict[str, Any]]:
    """
    Scans `text` across all 4 Mehfil languages (Hindi, Urdu, Hinglish, English)
    and deterministically returns strictly validated, unseen pronunciation entries.
    Execution is pure Python (< 5 ms), $0, zero external I/O.
    """
    del locale  # Harvester classifies each span by its actual script
    cleaned_in = re.sub(r"<[^>]{1,240}>", " ", str(text or ""))
    raw = normalize_indic_nfc(re.sub(r"[\u200b\ufeff]", "", cleaned_in)).strip()
    if not raw or max_harvest <= 0:
        return []
    raw_dash = re.sub(r"[\u2010-\u2015\u2212]", "-", raw)

    existing_exact, existing_lower = _norm_existing_sets(existing_keys)
    harvested: List[Dict[str, Any]] = []
    seen_now: Set[str] = set()

    def _try_add(word: str, lang: str, spoken_val: str, category: str) -> None:
        if len(harvested) >= max_harvest:
            return
        w_clean = clean_word_for_tweak_suggestions(word)
        if not w_clean:
            return
        cmp_k = w_clean.lower() if lang in ("hinglish", "en") else w_clean
        if w_clean in existing_exact or cmp_k in existing_lower:
            return
        dedup_k = f"{lang}:{cmp_k}"
        if dedup_k in seen_now:
            return
        entry = {
            "word": w_clean,
            "lang": lang,
            "spoken_hi": spoken_val if lang == "hi" else "",
            "spoken_ur": spoken_val if lang == "ur" else "",
            "spoken_en": spoken_val if lang in ("hinglish", "en") else "",
            "category": category,
        }
        if not validate_harvested_entry(entry):
            return
        seen_now.add(dedup_k)
        existing_exact.add(w_clean)
        existing_lower.add(cmp_k)
        harvested.append(entry)

    # 1. Hindi (Devanagari) hyphenated izafat / wao-e-atf compounds FIRST
    for m in _DEV_COMPOUND_RE.finditer(raw_dash):
        comp = re.sub(r"\s*-\s*", "-", clean_word_for_tweak_suggestions(m.group(1)))
        if "-" not in comp:
            continue
        spoken = _polish_devanagari_compound(comp)
        if spoken and spoken != comp:
            cat = "wao_atf" if "-ओ-" in comp else "izafat"
            _try_add(comp, "hi", spoken, cat)

    # 2. Standalone Hindi (Devanagari) ghazal/nuqta/glide inflections
    for m in _DEV_TOKEN_RE.finditer(raw_dash):
        tok = clean_word_for_tweak_suggestions(m.group(1))
        if not tok or tok in _DEV_HARVEST_ALLOWLIST or tok in PROTECTED_NUQTA_HOMOGRAPHS:
            continue
        if re.search(r"(?:ना|ने|नी)$", tok) and len(tok) <= 6 and any(tok.startswith(p) for p in ("कह", "रह", "सह", "बह", "चाह")):
            continue
        cand = apply_hindi_ghazal_diction_layer(tok)
        cand = sanitize_edge_tts_text(cand, "hi-IN-MadhurNeural").strip()
        if cand and cand != tok and "-" not in cand:
            _try_add(tok, "hi", cand, "hindi_auto_diction")
            continue
        # Extended stem inflection rules (ah->eh & Perso-Arabic nuqtas)
        matched_ext = ""
        cat_ext = ""
        for pat, repl in _SAFE_HI_NUQTA_PATTERNS:
            if pat.match(tok):
                matched_ext = pat.sub(repl, tok)
                cat_ext = "nuqta_inflection"
                break
        if not matched_ext:
            for pat, repl in _SAFE_HI_GLIDE_STEM_RULES:
                if pat.match(tok):
                    matched_ext = pat.sub(repl, tok)
                    cat_ext = "ah_eh_glide"
                    break
        if matched_ext and matched_ext != tok:
            _try_add(tok, "hi", matched_ext, cat_ext)

    # 3. Urdu (Nastaliq) hyphenated compounds & Arabic glyph normalizations
    for m in _UR_COMPOUND_RE.finditer(raw_dash):
        comp = re.sub(r"\s*-\s*", "-", clean_word_for_tweak_suggestions(m.group(1)))
        if "-" not in comp:
            continue
        spoken_ur = _prepare_urdu_edge_tts(comp, content_mode="word")
        spoken_ur = sanitize_edge_tts_text(spoken_ur, "ur-PK-AsadNeural").strip()
        if spoken_ur and spoken_ur != comp and "-" not in spoken_ur:
            cat = "ur_wao_atf" if "-و-" in comp else "ur_izafat"
            _try_add(comp, "ur", spoken_ur, cat)

    for m in _UR_TOKEN_RE.finditer(raw_dash):
        tok = clean_word_for_tweak_suggestions(m.group(1))
        if not tok or not _ARABIC_NON_URDU_GLYPH_RE.search(tok):
            continue
        spoken_ur = _prepare_urdu_edge_tts(tok, content_mode="word")
        spoken_ur = sanitize_edge_tts_text(spoken_ur, "ur-PK-AsadNeural").strip()
        if spoken_ur and spoken_ur != tok and "-" not in spoken_ur:
            _try_add(tok, "ur", spoken_ur, "ur_kaf_yeh_norm")

    # 4. Hinglish compounds (`*-e-*`, `*-o-*`) strictly rejecting English stopwords
    for m in _HINGLISH_COMPOUND_RE.finditer(raw_dash):
        left, link, right = m.group(1), m.group(2), m.group(3)
        raw_comp = f"{left}-{link}-{right}"
        if (left.lower() in _COMMON_EN_STOPWORDS and right.lower() in _COMMON_EN_STOPWORDS):
            continue
        if _is_in_memory_protected_english(left) and _is_in_memory_protected_english(right):
            continue
        spoken_en = _polish_hinglish_compound(left, link, right)
        _try_add(raw_comp, "hinglish", spoken_en, "hinglish_compound")

    for m in _HINGLISH_UNAMBIGUOUS_TOKEN_RE.finditer(raw_dash):
        tok = m.group(1)
        cand_hl = _polish_hinglish_token(tok)
        if cand_hl:
            _try_add(tok, "hinglish", cand_hl, "hinglish_literary")

    # 5. Strictly unambiguous literary English tokens
    for m in _EN_TOKEN_RE.finditer(raw_dash):
        tok = m.group(1)
        low = tok.lower()
        if low in _LITERARY_EN_REWRITES:
            _try_add(tok, "en", _LITERARY_EN_REWRITES[low], "literary_en")

    return harvested


def build_existing_skill_keys(
    *,
    store_doc: Optional[Dict[str, Dict[str, Dict[str, Any]]]] = None,
    auto_learned_map: Optional[Dict[str, Dict[str, Any]]] = None,
    pack_entries: Optional[Iterable[Dict[str, Any]]] = None,
    fixes_dict: Optional[Dict[str, Any]] = None,
    extra_lexicon: Optional[Iterable[Dict[str, Any]]] = None,
) -> Set[str]:
    """Collects canonical NFC word keys already covered across all persisted dictionary layers."""
    keys: Set[str] = set()
    if isinstance(store_doc, dict):
        for bucket in store_doc.values():
            if not isinstance(bucket, dict):
                continue
            for k, v in bucket.items():
                if k:
                    keys.add(normalize_indic_nfc(k).strip())
                if isinstance(v, dict) and v.get("word"):
                    keys.add(normalize_indic_nfc(v["word"]).strip())
    if isinstance(auto_learned_map, dict):
        for rec in auto_learned_map.values():
            if isinstance(rec, dict) and rec.get("word"):
                keys.add(normalize_indic_nfc(rec["word"]).strip())
    if pack_entries:
        for pe in pack_entries:
            if isinstance(pe, dict) and pe.get("word"):
                keys.add(normalize_indic_nfc(pe["word"]).strip())
    if isinstance(fixes_dict, dict):
        for k in fixes_dict.keys():
            if k:
                keys.add(normalize_indic_nfc(k).strip())
    if extra_lexicon:
        for le in extra_lexicon:
            if isinstance(le, dict):
                for fld in ("word", "display_word", "display", "hindi", "urdu", "hinglish"):
                    val = le.get(fld)
                    if val:
                        keys.add(normalize_indic_nfc(val).strip())
    return {k for k in keys if k}
