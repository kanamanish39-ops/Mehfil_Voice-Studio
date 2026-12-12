"""
Mehfil Voice Studio - Mandatory Inference Preprocessor & Hinglish Nuqta Mapper
==============================================================================
Unified pre-inference hook invoked at the start of Master Recitation synthesis
(`/api/synthesize`, `/api/sample`) and Dry-Vocal Word Audition (`/api/tts/preview-word`).

Pipeline order (priority-safe):
1. `HindustaniTextCleaner`: Canonical NFC normalization preserving all nuqta
   (\\u093C, \\u0958-\\u095F), halant (\\u094D), chandrabindu/anusvara/visarga, and Urdu (\\u0600-\\u06FF).
2. Persistent Pronunciation Memory Lookup (`pronunciation_memory.json` + SQLite):
   Matches longest phrases first via Unicode letter boundaries and shields user overrides.
3. Hinglish-to-Dotted-Devanagari Smart Mapper:
   Translates Roman Hinglish poetry lines into properly nuqta-dotted Devanagari
   (z->ज़, f->फ़, uvular kh->ख़, uvular gh->ग़, q->क़) while shielding user memory
   rules so trained pronunciations always override automatic translation.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from backend.hinglish_engine import (
    FULL_HINGLISH_LEXICON,
    TRUE_ENGLISH_LOANWORDS,
    _syllabic_word_to_devanagari,
    score_clause_hinglish,
    transliterate_hinglish_line,
)
from backend.phonetic_memory import apply_pronunciation_memory
from backend.talaffuz_cleaner import DEFAULT_CLEANER

_HAS_LATIN_RE = re.compile(r"[A-Za-z]")

# High-value Urdu-origin Hinglish -> dotted Devanagari nuqta reinforcements
HINGLISH_DOTTED_ROOTS: Dict[str, str] = {
    "zindagi": "ज़िंदगी",
    "zindgi": "ज़िंदगी",
    "zinda": "ज़िंदा",
    "raaz": "राज़",
    "nazar": "नज़र",
    "nazrein": "नज़रें",
    "nazron": "नज़रों",
    "nazaara": "नज़ारा",
    "nazara": "नज़ारा",
    "manzil": "मंज़िल",
    "manzilen": "मंज़िलें",
    "manzilon": "मंज़िलों",
    "guzarish": "गुज़ारिश",
    "guzaarish": "गुज़ारिश",
    "intezaar": "इंतज़ार",
    "intezar": "इंतज़ार",
    "muntazir": "मुंतज़िर",
    "zameen": "ज़मीन",
    "zamin": "ज़मीन",
    "zamaana": "ज़माना",
    "zamana": "ज़माना",
    "zulf": "ज़ुल्फ़",
    "zulfein": "ज़ुल्फ़ें",
    "zulfon": "ज़ुल्फ़ों",
    "zakhm": "ज़ख़्म",
    "zakhmon": "ज़ख़्मों",
    "zaroor": "ज़रूर",
    "zarur": "ज़रूर",
    "zaroorat": "ज़रूरत",
    "zulm": "ज़ुल्म",
    "aazaad": "आज़ाद",
    "azad": "आज़ाद",
    "saza": "सज़ा",
    "sazaa": "सज़ा",
    "maza": "मज़ा",
    "mazaa": "मज़ा",
    "aawaaz": "आवाज़",
    "awaz": "आवाज़",
    "andaaz": "अंदाज़",
    "andaz": "अंदाज़",
    "fariyaad": "फ़रियाद",
    "fariyad": "फ़रियाद",
    "afsana": "अफ़साना",
    "afsaana": "अफ़साना",
    "fasana": "फ़साना",
    "lafz": "लफ़्ज़",
    "alfaz": "अल्फ़ाज़",
    "alfaaz": "अल्फ़ाज़",
    "falak": "फ़लक",
    "farz": "फ़र्ज़",
    "faisla": "फ़ैसला",
    "faasla": "फ़ासला",
    "faasle": "फ़ासले",
    "mehfil": "महफ़िल",
    "mahfil": "महफ़िल",
    "musafir": "मुसाफ़िर",
    "safar": "सफ़र",
    "khamoshi": "ख़ामोशी",
    "khaamoshi": "ख़ामोशी",
    "khamosh": "ख़ामोश",
    "khwab": "ख़्वाब",
    "khwaab": "ख़्वाब",
    "khwahish": "ख़्वाहिश",
    "khuda": "ख़ुदा",
    "khudi": "ख़ुदी",
    "khayal": "ख़याल",
    "khayaal": "ख़याल",
    "khabar": "ख़बर",
    "khata": "ख़ता",
    "khazaana": "ख़ज़ाना",
    "ghazal": "ग़ज़ल",
    "gham": "ग़म",
    "ghalib": "ग़ालिब",
    "ghuroor": "ग़ुरूर",
    "guroor": "ग़ुरूर",
    "ghamgusaar": "ग़मगुसार",
    "ghamgusar": "ग़मगुसार",
    "kaaghaz": "काग़ज़",
    "kaghaz": "काग़ज़",
    "qayamat": "क़यामत",
    "qayaamat": "क़यामत",
    "kayamat": "क़यामत",
    "waqt": "वक़्त",
    "wakt": "वक़्त",
    "ishq": "इश्क़",
    "qadam": "क़दम",
    "kadam": "क़दम",
    "qismat": "क़िस्मत",
    "qasam": "क़सम",
    "haq": "हक़",
    "haqeeqat": "हक़ीक़त",
    "taqdeer": "तक़दीर",
    "qaynaat": "क़ायनात",
    "qayenat": "क़ायनात",
    "kainaat": "क़ायनात",
    "kainat": "क़ायनात",
    "kaaynaat": "क़ायनात",
    "beqarar": "बेक़रार",
    "beqaraar": "बेक़रार",
    "qafas": "क़फ़स",
    "qatra": "क़तरा",
    "aashiq": "आशिक़",
    "kaabil": "क़ाबिल",
    "qaabil": "क़ाबिल",
    "qabil": "क़ाबिल",
}


def map_hinglish_to_dotted_devanagari(text: str, *, allow_single_word: bool = False) -> str:
    """
    Converts Hinglish poetry clauses (or single non-English Hinglish tokens when
    `allow_single_word=True`) into properly nuqta-dotted Devanagari (`ज़, फ़, ख़, ग़, क़`),
    preserving pure English prose and un-dotted hard-J words (`najar`, `andaj`, `raaj`).
    """
    cleaned = DEFAULT_CLEANER.clean(text)
    if not cleaned or not _HAS_LATIN_RE.search(cleaned):
        return cleaned

    lines_out: List[str] = []
    for raw_ln in cleaned.splitlines():
        ln = raw_ln.strip()
        if not ln:
            lines_out.append("")
            continue
        if not _HAS_LATIN_RE.search(ln):
            lines_out.append(ln)
            continue

        tokens = re.findall(r"[A-Za-z]+", ln)
        is_single = len(tokens) == 1
        should_convert = score_clause_hinglish(ln)["is_hinglish"]

        if not should_convert and allow_single_word and is_single:
            tok_low = tokens[0].lower()
            if tok_low in HINGLISH_DOTTED_ROOTS:
                should_convert = True
            elif tok_low not in TRUE_ENGLISH_LOANWORDS and tok_low in FULL_HINGLISH_LEXICON:
                should_convert = True
            elif tok_low not in TRUE_ENGLISH_LOANWORDS and any(ch in tok_low for ch in ("q", "z")) or "kh" in tok_low or "gh" in tok_low:
                should_convert = True

        if not should_convert:
            lines_out.append(ln)
            continue

        # Apply explicit dotted roots first on matching standalone Hinglish tokens, then 4-tier transliterator
        def _dotted_tok(m: re.Match) -> str:
            tok = m.group(0)
            low = tok.lower()
            if low in HINGLISH_DOTTED_ROOTS:
                return HINGLISH_DOTTED_ROOTS[low]
            return tok

        seeded = re.sub(r"(?<![A-Za-z0-9_\u0900-\u097F])[A-Za-z]+(?![A-Za-z0-9_\u0900-\u097F])", _dotted_tok, ln)
        conv = transliterate_hinglish_line(seeded, target_script="hindi", poetic_pauses=False)
        if _HAS_LATIN_RE.search(conv):
            # Syllabic fallback ONLY for remaining Hinglish tokens (not genuine English loanwords)
            def _fallback_lat(m: re.Match) -> str:
                w = m.group(0)
                if w.lower() in TRUE_ENGLISH_LOANWORDS:
                    return w
                if w.lower() in HINGLISH_DOTTED_ROOTS:
                    return HINGLISH_DOTTED_ROOTS[w.lower()]
                if w.lower() in FULL_HINGLISH_LEXICON:
                    return FULL_HINGLISH_LEXICON[w.lower()]
                return _syllabic_word_to_devanagari(w)
            conv = re.sub(r"\b[A-Za-z]+\b", _fallback_lat, conv)

        lines_out.append(DEFAULT_CLEANER.clean(conv))

    return unicodedata.normalize("NFC", "\n".join(lines_out))


def preprocess_for_inference(
    script_text: str,
    *,
    voice_id: str = "",
    engine: str = "",
    increment_memory_usage: bool = True,
    enable_hinglish_nuqta_map: bool = True,
    allow_single_word_hinglish: bool = False,
) -> Tuple[str, Dict[str, Any]]:
    """
    Mandatory pre-inference pipeline executed before TTS synthesis or single-word audition:
    1. Canonical NFC & Nuqta cleanup via `HindustaniTextCleaner`.
    2. Persistent Pronunciation Memory lookup & shielding (priority over automatic rules).
    3. Hinglish-to-Dotted-Devanagari smart nuqta mapping.
    """
    cleaned = DEFAULT_CLEANER.clean(script_text)
    if not cleaned:
        return "", {
            "cleaned_text": "",
            "memory_applied": [],
            "hinglish_mapped": False,
            "voice_id": voice_id,
            "engine": engine,
        }

    # Apply user-saved Pronunciation Memory rules first and shield them inside \uE000-\uE00F PUA sentinel markers
    mem_text, mem_applied = apply_pronunciation_memory(cleaned, increment_usage=increment_memory_usage)
    shield_map: Dict[str, str] = {}
    work = mem_text
    if mem_applied:
        _pua_d = ("\uE00A", "\uE00B", "\uE00C", "\uE00D")
        for idx, rec in enumerate(mem_applied):
            phon = rec.get("phonetic_tts") or rec.get("pronunciation") or ""
            n = idx
            code = "".join(reversed([_pua_d[(n >> (2 * k)) & 3] for k in range(5)]))
            tag = f"\uE004{code}\uE005"
            if phon and phon in work:
                shield_map[tag] = phon
                work = work.replace(phon, tag)

    # Apply Stage 3 Master 500+ Word Hindustani Lexicon (Nuqta, Izafat, Schwa) cleanly before generic routing
    tutor_corrections: List[Dict[str, str]] = []
    try:
        from backend.talaffuz_tutor import _load_lexicon_index, _shield_izafat_devanagari
        lex = _load_lexicon_index()
        dev_pat = lex.get("dev_pattern")
        dev_map = lex.get("dev_replace_map") or {}
        if dev_pat and re.search(r"[\u0900-\u097F]", work):
            seen_c = set()
            def _lex_dev(m: re.Match) -> str:
                orig = m.group(0)
                pair = dev_map.get(orig)
                if not pair:
                    return orig
                repl, ent = pair
                if repl != orig and (orig, repl) not in seen_c:
                    seen_c.add((orig, repl))
                    tutor_corrections.append({
                        "original": orig,
                        "corrected": repl,
                        "category": str(ent.get("category") or "nuqta"),
                        "rule_note": str(ent.get("rule_note") or "Hindustani Talaffuz"),
                    })
                return repl
            work = dev_pat.sub(_lex_dev, work)
            work, dyn_notes = _shield_izafat_devanagari(work)
            tutor_corrections.extend(dyn_notes)
    except Exception:
        pass

    hinglish_mapped = False
    if enable_hinglish_nuqta_map and _HAS_LATIN_RE.search(work):
        mapped = map_hinglish_to_dotted_devanagari(work, allow_single_word=allow_single_word_hinglish)
        if mapped != work:
            work = mapped
            hinglish_mapped = True

    for tag, phon in shield_map.items():
        work = work.replace(tag, phon)

    final_text = DEFAULT_CLEANER.clean(work)
    return final_text, {
        "cleaned_text": cleaned,
        "memory_applied": mem_applied,
        "tutor_corrections": tutor_corrections,
        "hinglish_mapped": hinglish_mapped,
        "nuqta_inventory": DEFAULT_CLEANER.nuqta_inventory(final_text),
        "voice_id": voice_id,
        "engine": engine,
    }
