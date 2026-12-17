"""
Mehfil Voice Studio - 3-Tier Poetic Hindustani IME & Word Predictor
==================================================================
Provides sub-30ms word predictions and izafat/next-word completions for both
Hindi (Devanagari, NFC nuqta-exact \u0958-\u095F) and Urdu (Nastaliq) editors:

Tier 1 (Highest Priority): User's saved Pronunciation Memory (`pronunciation_memory.json`)
Tier 2 (Poetry Lexicon):   936+ entry `talaffuz_lexicon.json` + classical Hindustani poetic lexicon
Tier 3 (Phonetic Fallback): Hinglish -> dotted Devanagari / Nastaliq phonetic engine + variants

Also detects poetic izafat triggers (`दर्द-ए-`, `शाम-ए-`, `دردِ `, `شامِ `, etc.)
and exposes a compact Trie bundle endpoint for zero-latency client-side suggestions.
"""

from __future__ import annotations

import re
import threading
import time
import unicodedata
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

from backend.phonetic_memory import list_memory_rules
from backend.talaffuz_tutor import _load_lexicon_index

_LOCK = threading.RLock()
_INDEX_STATE: Optional[Dict[str, Any]] = None
_PREDICT_LRU: Dict[Tuple[str, str, str, int], Tuple[float, Dict[str, Any]]] = {}

_DEV_RE = re.compile(r"[\u0900-\u097F]")
_UR_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]")
_LAT_RE = re.compile(r"[A-Za-z]")
_UR_AERAAB_STRIP_RE = re.compile(r"[\u064B-\u065F\u0670]")
_DEV_NUQTA_STRIP_MAP = str.maketrans({
    "\u0958": "\u0915",
    "\u0959": "\u0916",
    "\u095A": "\u0917",
    "\u095B": "\u091C",
    "\u095C": "\u0921",
    "\u095D": "\u0922",
    "\u095E": "\u092B",
    "\u095F": "\u092F",
})


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", str(text or ""))


def _strip_hi_nuqta(text: str) -> str:
    return _nfc(text).replace("\u093c", "").translate(_DEV_NUQTA_STRIP_MAP)


def _strip_ur_aerab(text: str) -> str:
    return _UR_AERAAB_STRIP_RE.sub("", _nfc(text))


def _roman_skeleton(text: str) -> str:
    """Builds a loose consonant skeleton for tolerant Roman phonetic lookups."""
    s = re.sub(r"[^a-z]", "", (text or "").lower())
    s = re.sub(r"([a-z])\1+", r"\1", s)
    s = s.replace("ph", "f").replace("kh", "k").replace("gh", "g").replace("sh", "s").replace("zh", "z")
    s = s.replace("aa", "a").replace("ee", "i").replace("oo", "u")
    if len(s) <= 2:
        return s
    # Keep first char + consonants for skeleton matching
    return s[0] + re.sub(r"[aeiou]", "", s[1:])


# Curated everyday + classical poetry words ensuring high-frequency words never fall through
_CORE_POETRY_EXTRAS: List[Tuple[str, str, str, str]] = [
    ("ख़ामोशी", "خاموشی", "khamoshi", "ख़ (/x/) uvular fricative"),
    ("ख़ामोश", "خاموش", "khamosh", "ख़ (/x/)"),
    ("ख़ामोशियाँ", "خاموشیاں", "khamoshiyaan", "ख़ + chandrabindu"),
    ("ख़ाक", "خاک", "khaak", "ख़ (/x/)"),
    ("ख़ास", "خاص", "khaas", "ख़ (/x/)"),
    ("ख़ातिर", "خاطر", "khaatir", "ख़ (/x/)"),
    ("ख़्वाब", "خواب", "khwaab", "ख़ (/x/)"),
    ("ख़्वाहिश", "خواہش", "khwaahish", "ख़ (/x/)"),
    ("ख़याल", "خیال", "khayaal", "ख़ (/x/)"),
    ("ख़ुदा", "خدا", "khuda", "ख़ (/x/)"),
    ("ग़ज़ल", "غزل", "ghazal", "ग़ + ज़ (/ɣ/ + /z/)"),
    ("ग़ज़लें", "غزلیں", "ghazlein", "ग़ + ज़ plural"),
    ("ग़म", "غم", "gham", "ग़ (/ɣ/)"),
    ("ग़ुरूर", "غرور", "ghuroor", "ग़ (/ɣ/)"),
    ("गुज़ारिश", "گزارش", "guzaarish", "ज़ (/z/)"),
    ("ज़िंदगी", "زندگی", "zindagi", "ज़ (/z/)"),
    ("ज़माना", "زمانہ", "zamaana", "ज़ (/z/)"),
    ("ज़माने", "زمانے", "zamaane", "ज़ (/z/)"),
    ("ज़ख़्म", "زخم", "zakhm", "ज़ + ख़"),
    ("ज़ुल्फ़", "زلف", "zulf", "ज़ + फ़"),
    ("राज़", "راز", "raaz", "ज़ (/z/)"),
    ("नज़र", "نظر", "nazar", "ज़ (/z/)"),
    ("आवाज़", "آواز", "aawaaz", "ज़ (/z/)"),
    ("इंतज़ार", "انتظار", "intezaar", "ज़ (/z/)"),
    ("लफ़्ज़", "لفظ", "lafz", "फ़ + ज़"),
    ("अल्फ़ाज़", "الفاظ", "alfaaz", "फ़ + ज़"),
    ("फ़रियाद", "فریاد", "fariyaad", "फ़ (/f/)"),
    ("फ़लक", "فلک", "falak", "फ़ (/f/)"),
    ("फ़ासला", "فاصلہ", "faasla", "फ़ (/f/)"),
    ("अफ़साना", "افسانہ", "afsaana", "फ़ (/f/)"),
    ("वफ़ा", "وفا", "wafa", "फ़ (/f/)"),
    ("बेवफ़ा", "بےوفا", "bewafa", "फ़ (/f/)"),
    ("महफ़िल", "محفل", "mehfil", "फ़ (/f/)"),
    ("सफ़र", "سفر", "safar", "फ़ (/f/)"),
    ("वक़्त", "وقت", "waqt", "क़ (/q/)"),
    ("इश्क़", "عشق", "ishq", "क़ (/q/)"),
    ("क़यामत", "قیامت", "qayaamat", "क़ (/q/)"),
    ("क़रीब", "قریب", "qareeb", "क़ (/q/)"),
    ("क़िस्मत", "قسمت", "qismat", "क़ (/q/)"),
    ("क़दम", "قدم", "qadam", "क़ (/q/)"),
    ("क़लम", "قلم", "qalam", "क़ (/q/)"),
    ("हक़ीक़त", "حقیقت", "haqeeqat", "क़ (/q/)"),
    ("मोहब्बत", "محبت", "mohabbat", "Classical ghazal word"),
    ("दिल", "دل", "dil", "Poetic core"),
    ("दर्द", "درد", "dard", "Poetic core"),
    ("तन्हाई", "تنہائی", "tanhaai", "Poetic core"),
    ("मुस्कान", "مسکان", "muskaan", "Poetic core"),
    ("किताब", "کتاب", "kitaab", "Poetic core"),
    ("जज़्बात", "جذبات", "jazbaat", "ज़ (/z/)"),
    ("रूह", "روح", "rooh", "Poetic core"),
    ("सुकून", "سکون", "sukoon", "Poetic core"),
    ("चिराग़", "چراغ", "chiraagh", "ग़ (/ɣ/)"),
    ("आशियाना", "آشیانہ", "aashiyaana", "Poetic core"),
    ("बेरहम", "بےرحم", "beraham", "Poetic diction"),
    ("मुसलसल", "مسلسل", "musalsal", "Poetic diction"),
    ("मंज़िल", "منزل", "manzil", "ज़ (/z/)"),
    ("तुम्हारे", "تمہارے", "tumhare", "Pronoun"),
    ("हमारे", "ہمارے", "hamare", "Pronoun"),
    ("मेरी", "میری", "meri", "Pronoun"),
    ("तेरी", "تیری", "teri", "Pronoun"),
    ("तुम", "تم", "tum", "Pronoun"),
    ("हम", "ہم", "hum", "Pronoun"),
    ("नहीं", "نہیں", "nahin", "Negation"),
    ("रात", "رات", "raat", "Nocturne"),
    ("चाँद", "چاند", "chaand", "Chandrabindu"),
    ("आँसू", "آنسو", "aansoo", "Chandrabindu"),
    ("ख़ुशबू", "خوشبو", "khushboo", "ख़ (/x/)"),
    ("तह्त-उल-लफ़्ज़", "تحت اللفظ", "taht-ul-lafz", "Classical recitation"),
]

_IZAFAT_MAP_HI: Dict[str, List[str]] = {
    "दर्द-ए": ["दिल", "ग़म", "तन्हाई", "जुदाई", "मोहब्बत", "यार", "इश्क़"],
    "दर्दे": ["दिल", "ग़म", "तन्हाई", "जुदाई", "मोहब्बत"],
    "शाम-ए": ["ग़म", "तन्हाई", "फ़िराक़", "वस्ल", "महफ़िल", "ज़िंदगी"],
    "शामे": ["ग़म", "तन्हाई", "फ़िराक़", "महफ़िल"],
    "जुनून-ए": ["इश्क़", "जवानी", "मोहब्बत", "शौक़", "वफ़ा", "मंज़िल"],
    "जुनूने": ["इश्क़", "जवानी", "मोहब्बत", "शौक़"],
    "दिल-ए": ["नादान", "बेक़रार", "तन्हा", "ज़ख़्मी", "बरबाद", "बेताब"],
    "दिले": ["नादान", "बेक़रार", "तन्हा", "ज़ख़्मी"],
    "ग़म-ए": ["दौरान", "हयात", "जानाँ", "दिल", "ज़िंदगी", "इश्क़"],
    "ग़मे": ["दौरान", "हयात", "जानाँ", "दिल"],
    "राज़-ए": ["दिल", "मोहब्बत", "उल्फ़त", "हस्ती", "ख़ामोशी"],
    "राज़े": ["दिल", "मोहब्बत", "उल्फ़त", "हस्ती"],
    "हुस्न-ए": ["यार", "ख़याल", "अंदाज़", "मंज़र", "जमाल"],
    "सफ़र-ए": ["ज़िंदगी", "शौक़", "तन्हाई", "इश्क़", "मंज़िल"],
    "ख़्वाब-ए": ["सहर", "जवानी", "वफ़ा", "मोहब्बत", "नज़र"],
    "याद-ए": ["यार", "माज़ी", "वफ़ा", "जानी"],
    "महफ़िल-ए": ["शायरी", "सुख़न", "ग़ज़ल", "यार", "तन्हाई"],
    "तह्त-उल": ["लफ़्ज़", "शऊर"],
    "_default": ["दिल", "ग़म", "तन्हाई", "यार", "ज़िंदगी", "मोहब्बत", "वफ़ा"],
}

_IZAFAT_MAP_UR: Dict[str, List[str]] = {
    "دردِ": ["دل", "غم", "تنہائی", "جدائی", "محبت", "یار", "عشق"],
    "شامِ": ["غم", "تنہائی", "فراق", "وصل", "محفل", "زندگی"],
    "جنونِ": ["عشق", "جوانی", "محبت", "شوق", "وفا", "منزل"],
    "دلِ": ["نادان", "بےقرار", "تنہا", "زخمی", "برباد"],
    "غمِ": ["دوراں", "حیات", "جاناں", "دل", "زندگی"],
    "رازِ": ["دل", "محبت", "الفت", "ہستی", "خاموشی"],
    "حسنِ": ["یار", "خیال", "انداز", "منظر", "جمال"],
    "سفرِ": ["زندگی", "شوق", "تنہائی", "عشق", "منزل"],
    "خوابِ": ["سحر", "جوانی", "وفا", "محبت"],
    "یادِ": ["یار", "ماضی", "وفا"],
    "محفلِ": ["شاعری", "سخن", "غزل", "یار", "تنہائی"],
    "تحت": ["اللفظ"],
    "_default": ["دل", "غم", "تنہائی", "یار", "زندگی", "محبت", "وفا"],
}

_NEXT_WORD_HI: Dict[str, List[str]] = {
    "मेरी": ["ख़ामोशी", "तन्हाई", "मुस्कान", "ज़िंदगी", "नज़र", "फ़रियाद"],
    "तेरी": ["ख़ामोशी", "तन्हाई", "नज़र", "याद", "मोहब्बत", "ज़ुल्फ़"],
    "वक़्त": ["की", "ने", "का", "के", "भी"],
    "ख़ामोशी": ["में", "भी", "का", "से", "की"],
    "ग़ज़ल": ["छुपी", "सुनाऊँ", "लिखी", "में", "की"],
    "इश्क़": ["में", "की", "का", "ने", "पर"],
    "ज़िंदगी": ["के", "की", "में", "से", "का"],
    "दिल": ["में", "के", "की", "को", "से"],
    "नब्ज़": ["पर", "में", "की"],
    "फ़रियाद": ["लिखी", "की", "सुनो", "है"],
}

_NEXT_WORD_UR: Dict[str, List[str]] = {
    "میری": ["خاموشی", "تنہائی", "مسکان", "زندگی", "نظر", "فریاد"],
    "تیری": ["خاموشی", "تنہائی", "نظر", "یاد", "محبت", "زلف"],
    "وقت": ["کی", "نے", "کا", "کے", "بھی"],
    "خاموشی": ["میں", "بھی", "کا", "سے", "کی"],
    "غزل": ["چھپی", "سناؤں", "لکھی", "میں", "کی"],
    "عشق": ["میں", "کی", "کا", "نے", "پر"],
    "زندگی": ["کے", "کی", "میں", "سے", "کا"],
    "دل": ["میں", "کے", "کی", "کو", "سے"],
    "نبض": ["پر", "میں", "کی"],
}


def invalidate_ime_predictor_cache() -> None:
    """Clears cached IME Trie index and query memoization (called when Pronunciation Memory updates)."""
    global _INDEX_STATE
    with _LOCK:
        _INDEX_STATE = None
        _PREDICT_LRU.clear()


def _normalize_script_arg(script: Optional[str]) -> str:
    s = (script or "hi").strip().lower()
    if s in ("ur", "urdu", "nastaliq", "ur-in", "ur-pk"):
        return "ur"
    return "hi"


def _build_ime_index() -> Dict[str, Any]:
    global _INDEX_STATE
    with _LOCK:
        if _INDEX_STATE is not None:
            return _INDEX_STATE

        t0 = time.perf_counter()
        lex = _load_lexicon_index()
        entries = list(lex.get("entries") or [])

        # Build base Tier 2 maps for Hindi & Urdu
        hi_map: Dict[str, Dict[str, Any]] = {}
        ur_map: Dict[str, Dict[str, Any]] = {}
        hi_to_ur_bridge: Dict[str, str] = {}
        ur_to_hi_bridge: Dict[str, str] = {}

        def _register_hi(word: str, roman: str, aliases_lat: List[str], note: str, tier: int, score: int, ur_pair: str = "") -> None:
            w = _nfc(word).strip()
            if not w or not _DEV_RE.search(w):
                return
            rec = hi_map.get(w)
            al = sorted({a.strip().lower() for a in ([roman] + list(aliases_lat or [])) if a and _LAT_RE.search(a)})
            skel = _roman_skeleton(roman or (al[0] if al else ""))
            if rec is None:
                hi_map[w] = {
                    "word": w,
                    "stripped": _strip_hi_nuqta(w),
                    "roman": (roman or "").strip().lower(),
                    "aliases_lat": al,
                    "skeleton": skel,
                    "note": note,
                    "tier": tier,
                    "score": score,
                }
            else:
                if tier < rec["tier"] or score > rec["score"]:
                    rec["tier"] = min(tier, rec["tier"])
                    rec["score"] = max(score, rec["score"])
                    if note:
                        rec["note"] = note
                rec["aliases_lat"] = sorted(set(rec["aliases_lat"]) | set(al))
            if ur_pair:
                hi_to_ur_bridge.setdefault(w, _nfc(ur_pair))

        def _register_ur(word: str, vocalized: str, roman: str, aliases_lat: List[str], note: str, tier: int, score: int, hi_pair: str = "") -> None:
            w = _strip_ur_aerab(_nfc(word).strip())
            if not w or not _UR_RE.search(w):
                return
            voc = _nfc(vocalized or w).strip()
            rec = ur_map.get(w)
            al = sorted({a.strip().lower() for a in ([roman] + list(aliases_lat or [])) if a and _LAT_RE.search(a)})
            skel = _roman_skeleton(roman or (al[0] if al else ""))
            if rec is None:
                ur_map[w] = {
                    "word": w,
                    "vocalized": voc,
                    "stripped": w,
                    "roman": (roman or "").strip().lower(),
                    "aliases_lat": al,
                    "skeleton": skel,
                    "note": note,
                    "tier": tier,
                    "score": score,
                }
            else:
                if tier < rec["tier"] or score > rec["score"]:
                    rec["tier"] = min(tier, rec["tier"])
                    rec["score"] = max(score, rec["score"])
                    if note:
                        rec["note"] = note
                rec["aliases_lat"] = sorted(set(rec["aliases_lat"]) | set(al))
            if hi_pair:
                ur_to_hi_bridge.setdefault(w, _nfc(hi_pair))

        # Load Tier 2 from talaffuz_lexicon.json
        for idx, e in enumerate(entries):
            hi_w = _nfc(e.get("canonical_hi") or e.get("tts_hi") or "")
            ur_w = _nfc(e.get("ur") or "")
            ur_v = _nfc(e.get("ur_vocalized") or ur_w)
            rom = str(e.get("roman") or "").strip().lower()
            al_lat = list(e.get("aliases_lat") or [])
            note = str(e.get("rule_note") or e.get("category") or "Poetic Lexicon")
            cat = str(e.get("category") or "")
            base_score = 900 - min(idx, 500) + (80 if cat == "nuqta" else 0)
            _register_hi(hi_w, rom, al_lat, note, tier=2, score=base_score, ur_pair=ur_w)
            _register_ur(ur_w, ur_v, rom, al_lat, note, tier=2, score=base_score, hi_pair=hi_w)

        # Load curated extras cleanly
        for rank, (hi_w, ur_w, rom, note) in enumerate(_CORE_POETRY_EXTRAS):
            sc = 1100 - rank
            _register_hi(hi_w, rom, [rom], note, tier=2, score=sc, ur_pair=ur_w)
            _register_ur(ur_w, ur_w, rom, [rom], note, tier=2, score=sc, hi_pair=hi_w)

        # Load Tier 1 (Highest Priority) from Pronunciation Memory (`pronunciation_memory.json`)
        mem_rules = list_memory_rules()
        mem_bundle: List[Dict[str, str]] = []
        for idx, rule in enumerate(mem_rules):
            orig = _nfc(rule.get("original") or rule.get("original_word") or "").strip()
            phon = _nfc(rule.get("phonetic_tts") or rule.get("verified_phonetic") or "").strip()
            note = str(rule.get("rule_note") or "Trained Memory").strip()
            if not phon:
                continue
            rom_hint = orig.lower() if _LAT_RE.search(orig) and not _DEV_RE.search(orig) and not _UR_RE.search(orig) else ""
            if _DEV_RE.search(phon):
                # Also look up paired Urdu if known
                ur_pair = hi_to_ur_bridge.get(phon, "") or _safe_hi_to_ur(phon)
                _register_hi(phon, rom_hint, [rom_hint] if rom_hint else [], f"Trained Memory: {note}", tier=1, score=5000 - idx, ur_pair=ur_pair)
                if ur_pair and _UR_RE.search(ur_pair):
                    _register_ur(ur_pair, ur_pair, rom_hint, [rom_hint] if rom_hint else [], f"Trained Memory: {note}", tier=1, score=5000 - idx, hi_pair=phon)
                mem_bundle.append({"orig": orig, "hi": phon, "ur": ur_pair, "roman": rom_hint, "note": note})
            elif _UR_RE.search(phon):
                hi_pair = ur_to_hi_bridge.get(_strip_ur_aerab(phon), "") or _safe_ur_to_hi(phon)
                _register_ur(phon, phon, rom_hint, [rom_hint] if rom_hint else [], f"Trained Memory: {note}", tier=1, score=5000 - idx, hi_pair=hi_pair)
                if hi_pair and _DEV_RE.search(hi_pair):
                    _register_hi(hi_pair, rom_hint, [rom_hint] if rom_hint else [], f"Trained Memory: {note}", tier=1, score=5000 - idx, ur_pair=phon)
                mem_bundle.append({"orig": orig, "hi": hi_pair, "ur": phon, "roman": rom_hint, "note": note})

        hi_list = sorted(hi_map.values(), key=lambda x: (x["tier"], -x["score"], len(x["word"]), x["word"]))
        ur_list = sorted(ur_map.values(), key=lambda x: (x["tier"], -x["score"], len(x["word"]), x["word"]))

        # Fast exact & prefix maps for Latin aliases
        lat_index_hi: Dict[str, List[Dict[str, Any]]] = {}
        lat_index_ur: Dict[str, List[Dict[str, Any]]] = {}
        for rec in hi_list:
            for al in rec["aliases_lat"]:
                lat_index_hi.setdefault(al, []).append(rec)
        for rec in ur_list:
            for al in rec["aliases_lat"]:
                lat_index_ur.setdefault(al, []).append(rec)

        # Pre-warm Tier 3 phonetic helpers during index build so first /api/ime/predict call stays <30ms
        try:
            _safe_hi_phonetic_fallback("ghazal")
        except Exception:
            pass

        _INDEX_STATE = {
            "hi_list": hi_list,
            "ur_list": ur_list,
            "lat_index_hi": lat_index_hi,
            "lat_index_ur": lat_index_ur,
            "memory_bundle": mem_bundle,
            "build_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }
        return _INDEX_STATE


def _safe_hi_to_ur(text: str) -> str:
    try:
        from backend.services.script_converter import convert_script
        res = convert_script(text, target_mode="urdu", apply_memory_check=False)
        return _nfc(res.get("converted_text") or "")
    except Exception:
        return ""


def _safe_ur_to_hi(text: str) -> str:
    try:
        from backend.services.script_converter import convert_script
        res = convert_script(text, target_mode="hindi", apply_memory_check=False)
        return _nfc(res.get("converted_text") or "")
    except Exception:
        return ""


def _safe_hi_phonetic_fallback(token: str) -> List[Tuple[str, str]]:
    """Tier 3: converts an arbitrary Latin or partial token into dotted Devanagari candidates."""
    tok = (token or "").strip()
    if not tok:
        return []
    out: List[Tuple[str, str]] = []
    seen = set()
    try:
        from backend.services.script_converter import _hinglish_token_to_hindi
        hi = _nfc(_hinglish_token_to_hindi(tok))
        if hi and _DEV_RE.search(hi) and hi not in seen:
            seen.add(hi)
            out.append((hi, "Phonetic Nuqta Transliteration"))
    except Exception:
        pass
    try:
        from backend.hinglish_engine import _syllabic_word_to_devanagari
        syl = _nfc(_syllabic_word_to_devanagari(tok))
        if syl and _DEV_RE.search(syl) and syl not in seen:
            seen.add(syl)
            out.append((syl, "Syllabic Phonetic Form"))
    except Exception:
        pass
    # Also surface plain non-nuqta form as alternate choice if primary has nuqta
    if out:
        primary_word = out[0][0]
        plain_hi = _strip_hi_nuqta(primary_word)
        if plain_hi and plain_hi != primary_word and plain_hi not in seen:
            seen.add(plain_hi)
            out.append((plain_hi, "Standard Devanagari Variant"))
    return out


def _safe_ur_phonetic_fallback(token: str) -> List[Tuple[str, str]]:
    """Tier 3: converts an arbitrary Latin token into Urdu Nastaliq candidate(s)."""
    tok = (token or "").strip()
    if not tok:
        return []
    out: List[Tuple[str, str]] = []
    try:
        from backend.services.script_converter import convert_script
        res = convert_script(tok, target_mode="urdu", apply_memory_check=False)
        ur = _nfc(res.get("converted_text") or "").strip()
        if ur and _UR_RE.search(ur):
            out.append((ur, "Urdu Phonetic Transliteration"))
    except Exception:
        pass
    return out


def _detect_izafat_or_next_word(context_before: str, script: str) -> Tuple[bool, List[str]]:
    """Detects classical izafat stems (`दर्द-ए-`, `دردِ `) or poetic next-word prompts."""
    ctx = _nfc(context_before or "")
    if not ctx:
        return False, []

    if script == "ur":
        trimmed = ctx.rstrip()
        # Check Urdu izafat stems like `دردِ` or `دردِ ` (with zer \u0650) or `تحت ال`
        last_m = re.search(r"([\u0600-\u06FF]+)\s*$", ctx)
        stem = last_m.group(1) if last_m else ""
        if stem in _IZAFAT_MAP_UR:
            return True, list(_IZAFAT_MAP_UR[stem])
        if trimmed.endswith("\u0650") or (stem.endswith("\u0650") and len(stem) >= 2):
            stripped = _strip_ur_aerab(stem)
            for k, vals in _IZAFAT_MAP_UR.items():
                if _strip_ur_aerab(k) == stripped:
                    return True, list(vals)
            return True, list(_IZAFAT_MAP_UR["_default"])
        if ctx.endswith((" ", "\n")) and stem in _NEXT_WORD_UR:
            return False, list(_NEXT_WORD_UR[stem])
        return False, []

    # Hindi Devanagari izafat detection (`दर्द-ए-`, `शाम-ए-`, `<word>-ए-`, `दर्दे-`)
    hi_iz_m = re.search(r"([\u0900-\u097F]+(?:-\u090f|-ए|े))-?\s*$", ctx)
    if re.search(r"-\u090f-?$|-\u0947-$|-ए-?$", ctx.strip()):
        full_m = re.search(r"([\u0900-\u097F]+(?:-[\u0900-\u097F]+)*)-?\s*$", ctx)
        raw_stem = _nfc(full_m.group(1) if full_m else "").rstrip("-")
        base_stem = re.sub(r"-ए$", "", raw_stem)
        for key in (raw_stem, f"{base_stem}-ए"):
            if key in _IZAFAT_MAP_HI:
                return True, list(_IZAFAT_MAP_HI[key])
        if _strip_hi_nuqta(raw_stem) in ("ग़म-ए", "गम-ए"):
            return True, list(_IZAFAT_MAP_HI["ग़म-ए"])
        return True, list(_IZAFAT_MAP_HI["_default"])
    if hi_iz_m:
        raw_stem = _nfc(hi_iz_m.group(1))
        if raw_stem in _IZAFAT_MAP_HI:
            return True, list(_IZAFAT_MAP_HI[raw_stem])
    # Poetic next-word prompt after space
    if ctx.endswith((" ", "\n")):
        last_w_m = re.search(r"([\u0900-\u097F]+)\s+$", ctx)
        if last_w_m:
            lw = _nfc(last_w_m.group(1))
            if lw in _NEXT_WORD_HI:
                return False, list(_NEXT_WORD_HI[lw])
    return False, []


def predict_words(
    token: str = "",
    context_before: str = "",
    script: str = "hi",
    limit: int = 5,
) -> Dict[str, Any]:
    """
    Returns up to `limit` (default 5) ranked, NFC-normalized poetic word suggestions.
    """
    t0 = time.perf_counter()
    norm_script = _normalize_script_arg(script)
    norm_token = _nfc(token or "").strip()
    safe_limit = max(1, min(8, int(limit or 5)))

    cache_key = (norm_script, norm_token.lower(), _nfc(context_before or "")[-60:], safe_limit)
    with _LOCK:
        cached = _PREDICT_LRU.get(cache_key)
        if cached is not None and (time.time() - cached[0]) < 120.0:
            res_copy = dict(cached[1])
            res_copy["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
            res_copy["cached"] = True
            return res_copy

    idx = _build_ime_index()
    entries = idx["ur_list"] if norm_script == "ur" else idx["hi_list"]
    lat_index = idx["lat_index_ur"] if norm_script == "ur" else idx["lat_index_hi"]

    is_izafat, ctx_completions = _detect_izafat_or_next_word(context_before, norm_script)
    suggestions: List[Dict[str, Any]] = []
    seen_words = set()

    def _add_candidate(word: str, tier: int, source: str, hint: str = "", roman: str = "") -> None:
        w = _nfc(word).strip()
        if not w:
            return
        dedupe_k = _strip_ur_aerab(w) if norm_script == "ur" else w
        if dedupe_k in seen_words:
            return
        seen_words.add(dedupe_k)
        suggestions.append({
            "word": w,
            "display": w,
            "tier": tier,
            "source": source,
            "hint": hint,
            "roman": roman,
        })

    # 1. Context-aware izafat or poetic next-word suggestions (especially when token is empty or partial prefix)
    if ctx_completions:
        tok_low = norm_token.lower()
        for cw in ctx_completions:
            if not norm_token:
                _add_candidate(cw, tier=2, source="izafat_poetic" if is_izafat else "poetic_next", hint="इज़ाफ़त / Poetic Compound" if is_izafat else "Poetic Flow")
            else:
                cw_nfc = _nfc(cw)
                if norm_script == "hi":
                    if cw_nfc.startswith(norm_token) or _strip_hi_nuqta(cw_nfc).startswith(_strip_hi_nuqta(norm_token)):
                        _add_candidate(cw_nfc, tier=2, source="izafat_poetic", hint="इज़ाफ़त Match")
                else:
                    if _strip_ur_aerab(cw_nfc).startswith(_strip_ur_aerab(norm_token)):
                        _add_candidate(cw_nfc, tier=2, source="izafat_poetic", hint="اضافت Match")
                # Also match roman prefix if user is typing Roman after izafat (`dard-e-d`)
                if _LAT_RE.search(tok_low):
                    for rec in lat_index.get(tok_low, []):
                        if _strip_ur_aerab(rec["word"]) == _strip_ur_aerab(cw_nfc) or rec["word"] == cw_nfc:
                            _add_candidate(cw_nfc, tier=2, source="izafat_poetic", hint="इज़ाफ़त Match", roman=rec["roman"])
                            break
                    for rec in entries:
                        if (rec["word"] == cw_nfc or _strip_ur_aerab(rec["word"]) == _strip_ur_aerab(cw_nfc)) and any(al.startswith(tok_low) for al in rec["aliases_lat"]):
                            _add_candidate(cw_nfc, tier=2, source="izafat_poetic", hint="इज़ाफ़त Match", roman=rec["roman"])
                            break

    if not norm_token:
        elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
        out = {
            "success": True,
            "script": norm_script,
            "token": norm_token,
            "is_izafat_context": is_izafat,
            "suggestions": suggestions[:safe_limit],
            "elapsed_ms": elapsed,
        }
        return out

    is_latin = bool(_LAT_RE.search(norm_token)) and not bool(_DEV_RE.search(norm_token)) and not bool(_UR_RE.search(norm_token))

    if is_latin:
        tok_l = norm_token.lower()
        # Exact Roman matches (Tier 1 first, then Tier 2)
        for rec in sorted(lat_index.get(tok_l, []), key=lambda r: (r["tier"], -r["score"])):
            _add_candidate(
                rec["word"],
                tier=rec["tier"],
                source="pronunciation_memory" if rec["tier"] == 1 else "talaffuz_lexicon",
                hint=rec["note"] or rec["roman"],
                roman=rec["roman"],
            )
            if len(suggestions) >= safe_limit:
                break

        # Offer standard non-nuqta variant right after exact nuqta match (`1. ख़ामोशी  2. खामोशी`)
        if norm_script == "hi" and len(suggestions) < safe_limit and suggestions and lat_index.get(tok_l):
            top_hi = suggestions[0]["word"]
            plain_top = _strip_hi_nuqta(top_hi)
            if plain_top != top_hi:
                _add_candidate(plain_top, tier=3, source="standard_variant", hint="Non-nuqta Devanagari", roman=tok_l)

        # Prefix matches on Roman / aliases (e.g. `kham` -> `ख़ामोशी`, `ख़ामोश`, `ख़ामोशियाँ`)
        if len(suggestions) < safe_limit and len(tok_l) >= 2:
            prefix_hits: List[Tuple[int, int, str, Dict[str, Any]]] = []
            for rec in entries:
                matched_al = ""
                for al in rec["aliases_lat"]:
                    if al.startswith(tok_l):
                        matched_al = al
                        break
                if matched_al:
                    prefix_hits.append((rec["tier"], -rec["score"], matched_al, rec))
            prefix_hits.sort(key=lambda t: (t[0], len(t[2]), t[1]))
            for _, _, mal, rec in prefix_hits:
                _add_candidate(
                    rec["word"],
                    tier=rec["tier"],
                    source="pronunciation_memory" if rec["tier"] == 1 else "talaffuz_lexicon",
                    hint=rec["note"] or mal,
                    roman=rec["roman"],
                )
                if len(suggestions) >= safe_limit:
                    break

        # Skeleton phonetic matches (`ghzl`, `faryd`, `qymt`)
        if len(suggestions) < safe_limit and len(tok_l) >= 3:
            tok_skel = _roman_skeleton(tok_l)
            skel_hits = [rec for rec in entries if rec["skeleton"] and rec["skeleton"].startswith(tok_skel)]
            for rec in skel_hits[:8]:
                _add_candidate(
                    rec["word"],
                    tier=rec["tier"],
                    source="pronunciation_memory" if rec["tier"] == 1 else "phonetic_trie",
                    hint=rec["note"] or rec["roman"],
                    roman=rec["roman"],
                )
                if len(suggestions) >= safe_limit:
                    break

        # Tier 3 General Phonetic Transliteration Fallback
        if len(suggestions) < safe_limit:
            fb_list = _safe_ur_phonetic_fallback(norm_token) if norm_script == "ur" else _safe_hi_phonetic_fallback(norm_token)
            for fb_word, fb_note in fb_list:
                _add_candidate(fb_word, tier=3, source="phonetic_fallback", hint=fb_note, roman=tok_l)
                if len(suggestions) >= safe_limit:
                    break

        # Plain undotted alternate if user typed Hindi nuqta word (e.g. khamoshi -> #1 ख़ामोशी, #2 खामोशी)
        if norm_script == "hi" and len(suggestions) < safe_limit and suggestions:
            top_hi = suggestions[0]["word"]
            plain_top = _strip_hi_nuqta(top_hi)
            if plain_top != top_hi:
                _add_candidate(plain_top, tier=3, source="standard_variant", hint="Non-nuqta Devanagari", roman=tok_l)

    elif norm_script == "hi":
        tok_stripped = _strip_hi_nuqta(norm_token)
        exact_dot: List[Dict[str, Any]] = []
        prefix_dot: List[Dict[str, Any]] = []
        prefix_loose: List[Dict[str, Any]] = []

        for rec in entries:
            w = rec["word"]
            sw = rec["stripped"]
            if w == norm_token:
                exact_dot.append(rec)
            elif w.startswith(norm_token):
                prefix_dot.append(rec)
            elif sw.startswith(tok_stripped):
                prefix_loose.append(rec)

        for bucket in (exact_dot, prefix_dot, prefix_loose):
            bucket.sort(key=lambda r: (r["tier"], len(r["word"]), -r["score"]))
            for rec in bucket:
                _add_candidate(
                    rec["word"],
                    tier=rec["tier"],
                    source="pronunciation_memory" if rec["tier"] == 1 else "talaffuz_lexicon",
                    hint=rec["note"] or rec["roman"],
                    roman=rec["roman"],
                )
                if len(suggestions) >= safe_limit:
                    break
            if len(suggestions) >= safe_limit:
                break

        # If exact token has nuqta misses (`गजल` -> `ग़ज़ल` still included via prefix_loose above, ensure NFC canonical)
        if not exact_dot and tok_stripped != norm_token:
            _add_candidate(norm_token, tier=3, source="direct_input", hint="Typed")

    else:
        # Urdu Nastaliq native prefix matching
        tok_u = _strip_ur_aerab(norm_token)
        exact_u: List[Dict[str, Any]] = []
        prefix_u: List[Dict[str, Any]] = []
        for rec in entries:
            w = rec["word"]
            if w == tok_u:
                exact_u.append(rec)
            elif w.startswith(tok_u):
                prefix_u.append(rec)

        for bucket in (exact_u, prefix_u):
            bucket.sort(key=lambda r: (r["tier"], len(r["word"]), -r["score"]))
            for rec in bucket:
                _add_candidate(
                    rec["word"],
                    tier=rec["tier"],
                    source="pronunciation_memory" if rec["tier"] == 1 else "talaffuz_lexicon",
                    hint=rec["note"] or rec["roman"],
                    roman=rec["roman"],
                )
                if len(suggestions) >= safe_limit:
                    break
            if len(suggestions) >= safe_limit:
                break

    elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
    out = {
        "success": True,
        "script": norm_script,
        "token": norm_token,
        "is_izafat_context": is_izafat,
        "suggestions": suggestions[:safe_limit],
        "elapsed_ms": elapsed,
    }
    with _LOCK:
        if len(_PREDICT_LRU) > 400:
            _PREDICT_LRU.clear()
        _PREDICT_LRU[cache_key] = (time.time(), out)
    return out


def _spellcheck_normalize(word: str, script: str) -> str:
    clean = _nfc(word).strip()
    if script == "ur":
        clean = _strip_ur_aerab(clean)
        return clean.translate(str.maketrans({"\u064a": "\u06cc", "\u0649": "\u06cc", "\u0643": "\u06a9"}))
    return _strip_hi_nuqta(clean)


def _spellcheck_units(word: str) -> List[str]:
    """Keep vowel marks and Indic conjuncts attached for useful edit distances."""
    units: List[str] = []
    for char in _nfc(word):
        if units and (unicodedata.category(char).startswith("M") or units[-1].endswith("\u094d")):
            units[-1] += char
        else:
            units.append(char)
    return units


def _bounded_edit_distance(left: List[str], right: List[str], max_distance: int) -> int:
    if abs(len(left) - len(right)) > max_distance:
        return max_distance + 1
    previous = list(range(len(right) + 1))
    for i, left_unit in enumerate(left, 1):
        current = [i]
        row_min = i
        for j, right_unit in enumerate(right, 1):
            cost = 0 if left_unit == right_unit else 1
            value = min(current[j - 1] + 1, previous[j] + 1, previous[j - 1] + cost)
            current.append(value)
            row_min = min(row_min, value)
        if row_min > max_distance:
            return max_distance + 1
        previous = current
    return previous[-1]


def suggest_spelling_corrections(word: str, script: str = "hi", limit: int = 5) -> Dict[str, Any]:
    """Suggests close Hindi/Urdu poetry-lexicon matches without auto-changing the text."""
    norm_script = _normalize_script_arg(script)
    token = _nfc(word or "").strip()
    safe_limit = max(1, min(5, int(limit or 5)))
    if not token:
        return {"success": True, "script": norm_script, "word": token, "known_word": False, "suggestions": []}

    idx = _build_ime_index()
    entries = idx["ur_list"] if norm_script == "ur" else idx["hi_list"]
    token_key = _spellcheck_normalize(token, norm_script)
    if not token_key:
        return {"success": True, "script": norm_script, "word": token, "known_word": False, "suggestions": []}

    exact = [
        rec for rec in entries
        if (
            _nfc(rec["word"]) == token
            if norm_script == "hi"
            else _spellcheck_normalize(rec["word"], norm_script) == token_key
        )
    ]
    if exact:
        return {"success": True, "script": norm_script, "word": token, "known_word": True, "suggestions": []}

    token_units = _spellcheck_units(token_key)
    max_distance = 1 if len(token_units) < 6 else 2
    candidates = []
    for rec in entries:
        candidate = rec["word"]
        if candidate == token:
            continue
        candidate_key = _spellcheck_normalize(candidate, norm_script)
        distance = _bounded_edit_distance(token_units, _spellcheck_units(candidate_key), max_distance)
        if distance <= max_distance:
            candidates.append((distance, int(rec.get("tier") or 9), -int(rec.get("score") or 0), candidate, rec))

    candidates.sort(key=lambda item: item[:4])
    suggestions = []
    seen = set()
    for distance, _tier, _score, candidate, rec in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        suggestions.append({
            "word": candidate,
            "distance": distance,
            "hint": str(rec.get("note") or "Hindi/Urdu poetry vocabulary"),
        })
        if len(suggestions) >= safe_limit:
            break

    return {
        "success": True,
        "script": norm_script,
        "word": token,
        "known_word": False,
        "suggestions": suggestions,
    }


def get_ime_lexicon_bundle() -> Dict[str, Any]:
    """
    Exports compact Tier 1 + Tier 2 lexicon + izafat/next-word tables so the browser
    builds a client-side Prefix & Phonetic Trie for instant 0ms predictions.
    """
    idx = _build_ime_index()
    hi_compact = [
        {
            "w": rec["word"],
            "r": rec["roman"],
            "a": rec["aliases_lat"][:4],
            "t": rec["tier"],
            "s": rec["score"],
            "n": rec["note"],
        }
        for rec in idx["hi_list"]
    ]
    ur_compact = [
        {
            "w": rec["word"],
            "v": rec["vocalized"],
            "r": rec["roman"],
            "a": rec["aliases_lat"][:4],
            "t": rec["tier"],
            "s": rec["score"],
            "n": rec["note"],
        }
        for rec in idx["ur_list"]
    ]
    return {
        "success": True,
        "memory_count": len(idx["memory_bundle"]),
        "memory_rules": idx["memory_bundle"],
        "hi": hi_compact,
        "ur": ur_compact,
        "izafat_hi": _IZAFAT_MAP_HI,
        "izafat_ur": _IZAFAT_MAP_UR,
        "next_hi": _NEXT_WORD_HI,
        "next_ur": _NEXT_WORD_UR,
        "build_ms": idx["build_ms"],
    }
