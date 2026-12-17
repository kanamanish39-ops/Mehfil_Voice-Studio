"""
Hindi & Urdu Talaffuz Normalizer dedicated to Kavya (Signature Studio — hi-IN Soprano).

Mirrors `lib/poetry/talaffuz.ts` cleanly in the Python backend:
- Runs strictly BEFORE TTS synthesis while leaving on-screen UI text untouched.
- Keeps Kavya locked onto hi-IN NFC Dotted Devanagari (never swapping to ur-PK / ur-IN
  or raw Hinglish even when the user pastes Urdu Nastaliq or Roman Hinglish).
- Restores authentic Urdu nuqta diacritics, links hyphenated Persian/Urdu izafat phrases
  smoothly without robotic stops, and preserves all poetic cadence punctuation (, । ? ... —).
- Always honors user-saved rules in `pronunciation_memory` first.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

_UNICODE_WORD_BOUNDARY = r"[\w\u0900-\u0963\u0966-\u097F\u0620-\u065F\u066E-\u06D3\u06D5-\u06FF]"
_HAS_URDU_RE = re.compile(r"[\u0600-\u06FF]")
_HAS_LATIN_RE = re.compile(r"[A-Za-z]")
_HAS_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")

# Section 2 Mandatory Nuqta Restoration Dictionary (bare/misspelled Devanagari -> dotted Devanagari)
# Applied exclusively for Kavya's hi-IN Soprano pronunciation after User Memory shielding,
# preserving global lexicon tests (e.g., hard-J checks on Madhur) cleanly.
KAVYA_NUQTA_RESTORATION_MAP: Dict[str, str] = {
    "वक्त": "वक़्त",
    "खामोशी": "ख़ामोशी",
    "खामोश": "ख़ामोश",
    "खामोशियाँ": "ख़ामोशियाँ",
    "इंतजार": "इंतज़ार",
    "इन्तजार": "इंतज़ार",
    "इन्तज़ार": "इंतज़ार",
    "जिंदगी": "ज़िंदगी",
    "जिन्दगी": "ज़िंदगी",
    "ज़िन्दगी": "ज़िंदगी",
    "ज़िन्दगियाँ": "ज़िंदगियाँ",
    "गम": "ग़म",
    "गमों": "ग़मों",
    "जिक्र": "ज़िक्र",
    "जिकर": "ज़िक्र",
    "फ़िकर": "फ़िक्र",
    "फिक्र": "फ़िक्र",
    "फकत": "फ़क़त",
    "फ़कत": "फ़क़त",
    "फक़त": "फ़क़त",
    "ख्वाब": "ख़्वाब",
    "ख्वाबों": "ख़्वाबों",
    "नज्म": "नज़्म",
    "नज़म": "नज़्म",
    "नज्मों": "नज़्मों",
    "करीब": "क़रीब",
    "क़रीब": "क़रीब",
    "खुदा": "ख़ुदा",
    "ख़ुदा": "ख़ुदा",
    "खुदाया": "ख़ुदाया",
    "लफ्ज": "लफ़्ज़",
    "लफ़्ज": "लफ़्ज़",
    "लफ्ज़": "लफ़्ज़",
    "लफ्जों": "लफ़्ज़ों",
    "लफ़्जों": "लफ़्ज़ों",
    "गुजारिश": "गुज़ारिश",
    "गुजारिशों": "गुज़ारिशों",
    "गुजारिशें": "गुज़ारिशें",
    "गजल": "ग़ज़ल",
    "ग़जल": "ग़ज़ल",
    "गज़ल": "ग़ज़ल",
    "गजलें": "ग़ज़लें",
    "गजलों": "ग़ज़लों",
    "आशिक": "आशिक़",
    "आशिकों": "आशिक़ों",
    "महफिल": "महफ़िल",
    "महफिलों": "महफ़िलों",
    "इश्क": "इश्क़",
    "कयामत": "क़यामत",
    "किस्मत": "क़िस्मत",
    "कदम": "क़दम",
    "कातिल": "क़ातिल",
    "कबूल": "क़ुबूल",
    "फर्क": "फ़र्क़",
    "हक": "हक़",
    "खयाल": "ख़याल",
    "ख्याल": "ख़याल",
    "खबर": "ख़बर",
    "खूबसूरत": "ख़ूबसूरत",
    "अफसोस": "अफ़सोस",
    "शख्स": "शख़्स",
    "रुखसत": "रुख़सत",
    "गरूर": "ग़ुरूर",
    "गैर": "ग़ैर",
    "गलत": "ग़लत",
    "पैगाम": "पैग़ाम",
    "कागज": "काग़ज़",
    "बाग": "बाग़",
    "चिराग": "चिराग़",
    "नब्ज": "नब्ज़",
    "नजर": "नज़र",
    "नजरें": "नज़रें",
    "खिदमत": "ख़िदमत",
    "फरियाद": "फ़रियाद",
    "जुबान": "ज़ुबान",
    "जमान": "ज़मान",
    "जमाना": "ज़माना",
    "जमाने": "ज़माने",
    "जख्म": "ज़ख़्म",
    "जख्मों": "ज़ख़्मों",
    "सफर": "सफ़र",
    "मंजिल": "मंज़िल",
    "राख": "राख़",
    "तारीख": "तारीख़",
    "मुकद्दर": "मुक़द्दर",
}

# Exact Izafat poetic compounds that should link smoothly into Devanagari
# (e.g., "दर्द-ए-दिल" -> "दर्दे-दिल", "शब-ए-ग़म" -> "शबे-ग़म", "दिल-ए-नादाँ" -> "दिले-नादाँ")
KAVYA_IZAFAT_EXACT_MAP: Dict[str, str] = {
    "दर्द-ए-दिल": "दर्दे-दिल",
    "दर्द ए दिल": "दर्दे-दिल",
    "शब-ए-ग़म": "शबे-ग़म",
    "शब-ए-गम": "शबे-ग़म",
    "शब ए ग़म": "शबे-ग़म",
    "दिल-ए-नादाँ": "दिले-नादाँ",
    "दिल-ए-नादान": "दिले-नादान",
    "दिल ए नादाँ": "दिले-नादाँ",
    "ग़म-ए-दिल": "ग़मे-दिल",
    "गम-ए-दिल": "ग़मे-दिल",
    "ग़म ए दिल": "ग़मे-दिल",
    "इश्क़-ए-हक़ीक़ी": "इश्क़े-हक़ीक़ी",
    "इश्क-ए-हकीकी": "इश्क़े-हक़ीक़ी",
    "इश्क़ ए हक़ीक़ी": "इश्क़े-हक़ीक़ी",
    "याद-ए-माज़ी": "यादे-माज़ी",
    "याद ए माज़ी": "यादे-माज़ी",
    "सफ़र-ए-ज़िंदगी": "सफ़रे-ज़िंदगी",
    "सफर-ए-जिंदगी": "सफ़रे-ज़िंदगी",
    "सफ़र ए ज़िंदगी": "सफ़रे-ज़िंदगी",
    "शाम-ए-ग़म": "शामे-ग़म",
    "शाम-ए-गम": "शामे-ग़म",
    "जुनून-ए-जवानी": "जुनूने-जवानी",
    "तह्त-उल-लफ़्ज़": "तहतुल-लफ़्ज़",
    "तहत-उल-लफ़्ज़": "तहतुल-लफ़्ज़",
}

_NUQTA_KEYS_SORTED = sorted(KAVYA_NUQTA_RESTORATION_MAP.keys(), key=len, reverse=True)
_KAVYA_NUQTA_RE = re.compile(
    rf"(?<!{_UNICODE_WORD_BOUNDARY})(?:" + "|".join(re.escape(k) for k in _NUQTA_KEYS_SORTED) + rf")(?!{_UNICODE_WORD_BOUNDARY})"
)

_IZAFAT_KEYS_SORTED = sorted(KAVYA_IZAFAT_EXACT_MAP.keys(), key=len, reverse=True)
_KAVYA_IZAFAT_RE = re.compile(
    rf"(?<!{_UNICODE_WORD_BOUNDARY})(?:" + "|".join(re.escape(k) for k in _IZAFAT_KEYS_SORTED) + rf")(?!{_UNICODE_WORD_BOUNDARY})"
)


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text or "")


def _normalize_kavya_punctuation_for_hindi(text: str) -> str:
    """
    Preserves all poetic punctuation (, । ? ... —) while mapping Urdu/Roman sentence
    equivalents cleanly to Devanagari-native punctuation so Kavya's voice preserves rise, lift,
    breath, and settlement accurately without ever stripping poetic marks.
    """
    work = _nfc(text)
    # Collapse spurious ASCII period chains into typographic/standard ellipsis while keeping ... / …
    work = re.sub(r"۔+", "।", work)
    work = work.replace("،", ",")
    work = work.replace("؟", "?")
    # Normalize spaced ASCII ellipsis or unicode ellipsis spacing gently
    work = re.sub(r"\s*…\s*", "… ", work)
    work = re.sub(r"\s*\.{3,}\s*", "... ", work)
    # Protect trailing sentence period after Devanagari letters -> purna viram । (except ...)
    work = re.sub(r"(?<=[\u0900-\u097F])\.(?!\.)(?=\s|$)", "।", work)
    work = re.sub(r"[ \t]+([,।?!])", r"\1", work)
    work = re.sub(r"[ \t]+", " ", work)
    return _nfc(work).strip()


def normalize_kavya_talaffuz(
    text: str,
    *,
    apply_memory: bool = True,
    increment_memory_usage: bool = False,
    is_misra_e_sani: Optional[bool] = None,
    retune_phonetics: bool = False,
) -> Dict[str, Any]:
    """
    Deterministic pre-synthesis Hindi & Urdu Talaffuz Normalizer for Kavya (`veena-kavya`).
    - Input may be Hindi (Devanagari), Urdu (Nastaliq), Hinglish (Roman), or mixed.
    - Always produces NFC Dotted Devanagari for Kavya's locked hi-IN Soprano voice.
    - Always gives Stage-2 User Pronunciation Memory highest precedence.
    - Preserves original input string untouched for UI display.
    """
    from backend.talaffuz_tutor import (
        PoetryTalaffuzTutor,
        _pua_sentinel,
        _shield_izafat_devanagari,
        assert_native_recitation_script,
    )
    from backend.phonetic_memory import apply_pronunciation_memory
    from backend.services.script_converter import convert_script

    raw_text = str(text or "")
    cleaned_display = _nfc(raw_text.replace("\r\n", "\n"))
    if not cleaned_display.strip():
        return {
            "original_text": raw_text,
            "normalized_text": "",
            "spoken_text": "",
            "nuqta_fixes": [],
            "izafat_links": [],
            "memory_applied": [],
            "corrections": [],
            "voice_id": "veena-kavya",
            "target_script": "devanagari",
            "engine_voice": "hi-IN-SwaraNeural",
            "voice_locked_hi_in": True,
        }

    # Shield user-saved Pronunciation Memory phrases before deterministic Kavya nuqta/izafat rules
    shield_map: Dict[str, str] = {}
    memory_hits: List[Dict[str, Any]] = []
    if apply_memory:
        _, memory_hits = apply_pronunciation_memory(
            cleaned_display,
            increment_usage=False,
            target_script="devanagari",
            vocalize_urdu=False,
        )

    lines_in = cleaned_display.split("\n")
    norm_lines: List[str] = []
    nuqta_fixes: List[Dict[str, str]] = []
    izafat_links: List[Dict[str, str]] = []
    seen_nuqta: set[tuple[str, str]] = set()
    seen_iz: set[tuple[str, str]] = set()

    for ln in lines_in:
        raw_ln = ln.strip()
        if not raw_ln:
            norm_lines.append("")
            continue

        # Run Stage 1-4 PoetryTalaffuzTutor on this line first (handles Hinglish/Urdu->Devanagari, memory, 900+ lexicon)
        tutor_res = PoetryTalaffuzTutor.prepare(
            raw_ln,
            "veena-kavya",
            apply_memory=apply_memory,
            increment_memory_usage=increment_memory_usage,
            is_misra_e_sani=is_misra_e_sani,
            retune_phonetics=retune_phonetics,
        )
        work = tutor_res.get("final_text") or tutor_res.get("stage3_text") or raw_ln
        for corr in tutor_res.get("corrections") or []:
            cat = str(corr.get("category") or "")
            pair = (str(corr.get("original") or ""), str(corr.get("corrected") or ""))
            if cat == "izafat":
                if pair not in seen_iz:
                    seen_iz.add(pair)
                    izafat_links.append(dict(corr))
            elif pair[0] and pair[1] and pair not in seen_nuqta:
                seen_nuqta.add(pair)
                nuqta_fixes.append(dict(corr))

        # Re-shield user memory outputs so our Kavya-specific nuqta map never overrides explicit user memory
        line_shield: Dict[str, str] = {}
        for idx, rec in enumerate(tutor_res.get("memory_applied") or memory_hits or []):
            phon = str(rec.get("phonetic_tts") or rec.get("pronunciation") or "").strip()
            if phon and phon in work:
                tag = _pua_sentinel("\uE004", idx)
                line_shield[tag] = phon
                work = work.replace(phon, tag)

        # Ensure zero residual Urdu/Latin script
        if _HAS_URDU_RE.search(work) or _HAS_LATIN_RE.search(work):
            conv = convert_script(work, target_mode="hindi", apply_memory_check=False)
            work = _nfc(conv.get("converted_text") or work)

        # Apply exact Kavya izafat linking FIRST (e.g., शब-ए-गम -> शबे-ग़म, दिल-ए-नादाँ -> दिले-नादाँ)
        def _sub_iz(m: re.Match) -> str:
            orig = m.group(0)
            rep = KAVYA_IZAFAT_EXACT_MAP.get(orig, orig)
            if rep != orig and (orig, rep) not in seen_iz:
                seen_iz.add((orig, rep))
                izafat_links.append({
                    "original": orig,
                    "corrected": rep,
                    "category": "izafat",
                    "rule_note": "Kavya Izafat Smooth Linking",
                })
            return rep

        work = _KAVYA_IZAFAT_RE.sub(_sub_iz, work)

        # Apply Kavya nuqta restoration dictionary (वक्त->वक़्त, जिंदगी->ज़िंदगी, इंतजार->इंतज़ार, etc.)
        def _sub_nq(m: re.Match) -> str:
            orig = m.group(0)
            rep = KAVYA_NUQTA_RESTORATION_MAP.get(orig, orig)
            if rep != orig and (orig, rep) not in seen_nuqta:
                seen_nuqta.add((orig, rep))
                nuqta_fixes.append({
                    "original": orig,
                    "corrected": rep,
                    "category": "nuqta",
                    "rule_note": "Kavya Classic Hindi/Urdu Nuqta Restoration",
                })
            return rep

        work = _KAVYA_NUQTA_RE.sub(_sub_nq, work)

        # Dynamic Persian/Urdu izafat linking after nuqta restoration & post-conversion (e.g., याद-ए-माज़ी -> यादे-माज़ी)
        if _HAS_DEVANAGARI_RE.search(work):
            work, dyn_iz = _shield_izafat_devanagari(work)
            for item in dyn_iz:
                pair = (item["original"], item["corrected"])
                if pair not in seen_iz:
                    seen_iz.add(pair)
                    izafat_links.append(item)

        # Unshield user pronunciation memory tokens
        for tag, phon in line_shield.items():
            work = work.replace(tag, phon)

        # Preserve poetic punctuation cleanly & enforce native Devanagari gate
        work = _normalize_kavya_punctuation_for_hindi(work)
        work, _ = assert_native_recitation_script(
            work,
            target_script="hindi",
            agent_id="veena-kavya",
            source_context=raw_ln,
        )
        norm_lines.append(_nfc(work))

    final_normalized = _nfc("\n".join(norm_lines)).strip()
    all_corrections = nuqta_fixes + izafat_links

    return {
        "original_text": raw_text,
        "normalized_text": final_normalized,
        "spoken_text": final_normalized,
        "nuqta_fixes": nuqta_fixes,
        "izafat_links": izafat_links,
        "memory_applied": memory_hits,
        "corrections": all_corrections,
        "voice_id": "veena-kavya",
        "target_script": "devanagari",
        "engine_voice": "hi-IN-SwaraNeural",
        "voice_locked_hi_in": True,
    }


# CamelCase alias mirroring spec naming cleanly
normalizeKavyaTalaffuz = normalize_kavya_talaffuz
