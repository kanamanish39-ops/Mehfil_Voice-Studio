"""
Built-in Poetic Nuqta, Syllable-Break, SSML IPA & Vowel-Trap Seed Lexicon.

User overrides saved in the Pronunciation Bank always take higher priority than
these seed defaults. Visible poem text, subtitles, and Reel/Card canvas text are
never mutated — these rules apply strictly to pre-TTS speech text/SSML.
"""

from __future__ import annotations

import unicodedata
from typing import Any, Dict, List, Optional

MASTER_CALIBRATION_PARAGRAPH = (
    "इस ख़ामोश ज़माने में, तेरी नज़र का इंतज़ार ही मेरा सुकून है। "
    "हर लफ़्ज़ में तेरी वफ़ा का ज़िक्र है, और हर ख़्वाब में बस तेरा ही ख़याल। "
    "वक़्त ने चाहे जितने फ़ासले दिए हों, पर इस दिल के ज़ख़्म आज भी तेरे इश्क़ से आज़ाद नहीं हुए।"
)

CALIBRATION_PHONEME_PILLS: List[Dict[str, str]] = [
    {"id": "z", "label": "ज़", "hint": "ज़माने, नज़र, इंतज़ार, लफ़्ज़, ज़िक्र, ज़ख़्म, आज़ाद"},
    {"id": "f", "label": "फ़", "hint": "लफ़्ज़, वफ़ा, फ़ासले"},
    {"id": "q", "label": "क़", "hint": "वक़्त, इश्क़"},
    {"id": "kh", "label": "ख़", "hint": "ख़ामोश, ख़्वाब, ख़याल, ज़ख़्म"},
    {"id": "gh", "label": "ग़", "hint": "ग़ज़ल, ग़म, ग़लती"},
    {"id": "nasal", "label": "आँ/ें", "hint": "आँखें, यादें, बातें, में, हों"},
    {"id": "long_u", "label": "ू", "hint": "सुकून, जुनून, ज़रूरत"},
    {"id": "h_breath", "label": "ह-breath", "hint": "बेपनाह, निगाह, तबाह"},
]

POETIC_PRONUNCIATION_SEED: List[Dict[str, Any]] = [
    # 1. Soft "Z" Sound (ज़ vs ज)
    {
        "hinglish": "zamana",
        "hinglishVariants": ["zamana", "zamaana", "zamaanaa"],
        "wrongHindi": [],
        "displayHindi": "ज़माना",
        "spokenHindi": "ज़माना",
        "syllableBreakFallback": "ज़-माना",
        "ipa": "zə.mɑː.nɑː",
        "softBreathAfter": False,
        "category": "z_nuqta",
    },
    {
        "hinglish": "zamaane",
        "hinglishVariants": ["zamane", "zamaane"],
        "wrongHindi": [],
        "displayHindi": "ज़माने",
        "spokenHindi": "ज़माने",
        "syllableBreakFallback": "ज़-माने",
        "ipa": "zə.mɑː.neː",
        "softBreathAfter": False,
        "category": "z_nuqta",
    },
    {
        "hinglish": "zindagi",
        "hinglishVariants": ["zindagi", "zindgi", "jindagi"],
        "wrongHindi": ["जिन्दगी", "जिंदगी"],
        "displayHindi": "ज़िंदगी",
        "spokenHindi": "ज़िंदगी",
        "syllableBreakFallback": "ज़िन्-दगी",
        "ipa": "zɪn.də.ɡiː",
        "softBreathAfter": False,
        "category": "z_nuqta",
    },
    {
        "hinglish": "zaroorat",
        "hinglishVariants": ["zaroorat", "zarurat", "jaroorat"],
        "wrongHindi": ["जरुरत", "जरूरत"],
        "displayHindi": "ज़रूरत",
        "spokenHindi": "ज़रूरत",
        "syllableBreakFallback": "ज़-रूरत",
        "ipa": "zə.ruː.rət",
        "softBreathAfter": False,
        "category": "z_nuqta",
    },
    {
        "hinglish": "intezaar",
        "hinglishVariants": ["intezaar", "intezar", "intizaar", "intazaar"],
        "wrongHindi": ["इन्तजार", "इंतजार"],
        "displayHindi": "इंतज़ार",
        "spokenHindi": "इंतज़ार",
        "syllableBreakFallback": "इंत-ज़ार",
        "ipa": "ɪn.tə.zɑːr",
        "softBreathAfter": False,
        "category": "z_nuqta",
    },
    {
        "hinglish": "nazar",
        "hinglishVariants": ["nazar", "najar"],
        "wrongHindi": ["नजर"],
        "displayHindi": "नज़र",
        "spokenHindi": "नज़र",
        "syllableBreakFallback": "न-ज़र",
        "ipa": "nə.zər",
        "softBreathAfter": False,
        "category": "z_nuqta",
    },
    {
        "hinglish": "zikr",
        "hinglishVariants": ["zikr", "jikr"],
        "wrongHindi": ["जिक्र"],
        "displayHindi": "ज़िक्र",
        "spokenHindi": "ज़िक्र",
        "syllableBreakFallback": "ज़िक्-र",
        "ipa": "zɪkr",
        "softBreathAfter": False,
        "category": "z_nuqta",
    },
    {
        "hinglish": "zakhm",
        "hinglishVariants": ["zakhm", "jakhm"],
        "wrongHindi": ["जख्म"],
        "displayHindi": "ज़ख़्म",
        "spokenHindi": "ज़ख़्म",
        "syllableBreakFallback": "ज़-ख़्म",
        "ipa": "zəxm",
        "softBreathAfter": False,
        "category": "z_nuqta",
    },
    {
        "hinglish": "azaad",
        "hinglishVariants": ["azaad", "azad", "aazaad"],
        "wrongHindi": ["आजाद"],
        "displayHindi": "आज़ाद",
        "spokenHindi": "आज़ाद",
        "syllableBreakFallback": "आ-ज़ाद",
        "ipa": "ɑː.zɑːd",
        "softBreathAfter": False,
        "category": "z_nuqta",
    },
    {
        "hinglish": "izhaar",
        "hinglishVariants": ["izhaar", "izhar", "ijhaar"],
        "wrongHindi": ["इजहार"],
        "displayHindi": "इज़हार",
        "spokenHindi": "इज़हार",
        "syllableBreakFallback": "इज़-हार",
        "ipa": "ɪz.hɑːr",
        "softBreathAfter": False,
        "category": "z_nuqta",
    },
    {
        "hinglish": "ghazal",
        "hinglishVariants": ["ghazal", "gazal", "gajal"],
        "wrongHindi": ["गजल"],
        "displayHindi": "ग़ज़ल",
        "spokenHindi": "ग़ज़ल",
        "syllableBreakFallback": "ग़-ज़ल",
        "ipa": "ɣə.zəl",
        "softBreathAfter": False,
        "category": "z_nuqta",
    },

    # 2. Soft "F" Sound (फ़ vs फ)
    {
        "hinglish": "safar",
        "hinglishVariants": ["safar", "saphar"],
        "wrongHindi": ["सफर"],
        "displayHindi": "सफ़र",
        "spokenHindi": "सफ़र",
        "syllableBreakFallback": "स-फ़र",
        "ipa": "sə.fər",
        "softBreathAfter": False,
        "category": "f_nuqta",
    },
    {
        "hinglish": "lafz",
        "hinglishVariants": ["lafz", "lafj", "laphz"],
        "wrongHindi": ["लफ्ज", "लफ्ज़"],
        "displayHindi": "लफ़्ज़",
        "spokenHindi": "लफ़्ज़",
        "syllableBreakFallback": "लफ़्-ज़",
        "ipa": "ləfz",
        "softBreathAfter": False,
        "category": "f_nuqta",
    },
    {
        "hinglish": "wafa",
        "hinglishVariants": ["wafa", "wafaa", "vafa"],
        "wrongHindi": ["वफा"],
        "displayHindi": "वफ़ा",
        "spokenHindi": "वफ़ा",
        "syllableBreakFallback": "व-फ़ा",
        "ipa": "ʋə.fɑː",
        "softBreathAfter": False,
        "category": "f_nuqta",
    },
    {
        "hinglish": "khafa",
        "hinglishVariants": ["khafa", "khafaa"],
        "wrongHindi": ["खफा"],
        "displayHindi": "ख़फ़ा",
        "spokenHindi": "ख़फ़ा",
        "syllableBreakFallback": "ख़-फ़ा",
        "ipa": "xə.fɑː",
        "softBreathAfter": False,
        "category": "f_nuqta",
    },
    {
        "hinglish": "afsos",
        "hinglishVariants": ["afsos", "aphsos"],
        "wrongHindi": ["अफसोस"],
        "displayHindi": "अफ़सोस",
        "spokenHindi": "अफ़सोस",
        "syllableBreakFallback": "अफ़-सोस",
        "ipa": "əf.soːs",
        "softBreathAfter": False,
        "category": "f_nuqta",
    },
    {
        "hinglish": "fark",
        "hinglishVariants": ["fark", "farq", "phark"],
        "wrongHindi": ["फर्क"],
        "displayHindi": "फ़र्क़",
        "spokenHindi": "फ़र्क़",
        "syllableBreakFallback": "फ़र्-क़",
        "ipa": "fərq",
        "softBreathAfter": False,
        "category": "f_nuqta",
    },
    {
        "hinglish": "faasla",
        "hinglishVariants": ["faasla", "fasla"],
        "wrongHindi": ["फासला"],
        "displayHindi": "फ़ासला",
        "spokenHindi": "फ़ासला",
        "syllableBreakFallback": "फ़ास-ला",
        "ipa": "fɑːs.lɑː",
        "softBreathAfter": False,
        "category": "f_nuqta",
    },
    {
        "hinglish": "faasle",
        "hinglishVariants": ["faasle", "fasle"],
        "wrongHindi": ["फासले"],
        "displayHindi": "फ़ासले",
        "spokenHindi": "फ़ासले",
        "syllableBreakFallback": "फ़ास-ले",
        "ipa": "fɑːs.leː",
        "softBreathAfter": False,
        "category": "f_nuqta",
    },

    # 3. Deep Throat Sounds (क़, ख़, ग़)
    {
        "hinglish": "khwaab",
        "hinglishVariants": ["khwaab", "khwab", "khaab"],
        "wrongHindi": ["ख्वाब"],
        "displayHindi": "ख़्वाब",
        "spokenHindi": "ख़्वाब",
        "syllableBreakFallback": "ख़्-वाब",
        "ipa": "xʋɑːb",
        "softBreathAfter": False,
        "category": "guttural_nuqta",
    },
    {
        "hinglish": "khamoshi",
        "hinglishVariants": ["khamoshi", "khaamoshi"],
        "wrongHindi": ["खामोशी"],
        "displayHindi": "ख़ामोशी",
        "spokenHindi": "ख़ामोशी",
        "syllableBreakFallback": "ख़ा-मोशी",
        "ipa": "xɑː.moː.ʃiː",
        "softBreathAfter": False,
        "category": "guttural_nuqta",
    },
    {
        "hinglish": "khamosh",
        "hinglishVariants": ["khamosh", "khaamosh"],
        "wrongHindi": ["खामोश"],
        "displayHindi": "ख़ामोश",
        "spokenHindi": "ख़ामोश",
        "syllableBreakFallback": "ख़ा-मोश",
        "ipa": "xɑː.moːʃ",
        "softBreathAfter": False,
        "category": "guttural_nuqta",
    },
    {
        "hinglish": "khayal",
        "hinglishVariants": ["khayal", "khayaal", "khyal"],
        "wrongHindi": ["ख्याल", "खयाल"],
        "displayHindi": "ख़याल",
        "spokenHindi": "ख़याल",
        "syllableBreakFallback": "ख़-याल",
        "ipa": "xə.jɑːl",
        "softBreathAfter": False,
        "category": "guttural_nuqta",
    },
    {
        "hinglish": "waqt",
        "hinglishVariants": ["waqt", "vakt", "waqat"],
        "wrongHindi": ["वक्त"],
        "displayHindi": "वक़्त",
        "spokenHindi": "वक़्त",
        "syllableBreakFallback": "व-क़्त",
        "ipa": "ʋəqt",
        "softBreathAfter": False,
        "category": "guttural_nuqta",
    },
    {
        "hinglish": "ishq",
        "hinglishVariants": ["ishq", "ishk"],
        "wrongHindi": ["इश्क"],
        "displayHindi": "इश्क़",
        "spokenHindi": "इश्क़",
        "syllableBreakFallback": "इश्-क़",
        "ipa": "ɪʃq",
        "softBreathAfter": False,
        "category": "guttural_nuqta",
    },
    {
        "hinglish": "gham",
        "hinglishVariants": ["gham", "gam"],
        "wrongHindi": ["गम"],
        "displayHindi": "ग़म",
        "spokenHindi": "ग़म",
        "syllableBreakFallback": "ग़म",
        "ipa": "ɣəm",
        "softBreathAfter": False,
        "category": "guttural_nuqta",
    },
    {
        "hinglish": "ghalti",
        "hinglishVariants": ["ghalti", "galti"],
        "wrongHindi": ["गलती"],
        "displayHindi": "ग़लती",
        "spokenHindi": "ग़लती",
        "syllableBreakFallback": "ग़ल-ती",
        "ipa": "ɣəl.tiː",
        "softBreathAfter": False,
        "category": "guttural_nuqta",
    },

    # 4. Vowel, Compound & Ending Traps
    {
        "hinglish": "humsafar",
        "hinglishVariants": ["humsafar", "hamsafar"],
        "wrongHindi": ["हमसफर"],
        "displayHindi": "हमसफ़र",
        "spokenHindi": "हमसफ़र",
        "syllableBreakFallback": "हम-सफ़र",
        "ipa": "həm.sə.fər",
        "softBreathAfter": False,
        "category": "vowel_ending_trap",
    },
    {
        "hinglish": "mehfil",
        "hinglishVariants": ["mehfil", "mahfil"],
        "wrongHindi": ["महफिल"],
        "displayHindi": "महफ़िल",
        "spokenHindi": "महफ़िल",
        "syllableBreakFallback": "मह-फ़िल",
        "ipa": "mɛh.fɪl",
        "softBreathAfter": False,
        "category": "vowel_ending_trap",
    },
    {
        "hinglish": "bepanah",
        "hinglishVariants": ["bepanah", "bepanaah"],
        "wrongHindi": ["बेपनाह"],
        "displayHindi": "बेपनाह",
        "spokenHindi": "बेपनाह",
        "syllableBreakFallback": "बे-पनाह",
        "ipa": "beː.pə.nɑːɦ",
        "softBreathAfter": True,
        "category": "vowel_ending_trap",
    },
    {
        "hinglish": "nigah",
        "hinglishVariants": ["nigah", "nigaah"],
        "wrongHindi": ["निगाह"],
        "displayHindi": "निगाह",
        "spokenHindi": "निगाह",
        "syllableBreakFallback": "नि-गाह",
        "ipa": "nɪ.ɡɑːɦ",
        "softBreathAfter": True,
        "category": "vowel_ending_trap",
    },
    {
        "hinglish": "tabah",
        "hinglishVariants": ["tabah", "tabaah"],
        "wrongHindi": ["तबाह"],
        "displayHindi": "तबाह",
        "spokenHindi": "तबाह",
        "syllableBreakFallback": "त-बाह",
        "ipa": "tə.bɑːɦ",
        "softBreathAfter": True,
        "category": "vowel_ending_trap",
    },
    {
        "hinglish": "aankhein",
        "hinglishVariants": ["aankhein", "aankhen", "ankhein"],
        "wrongHindi": ["आंखे", "आँखे", "आंखें"],
        "displayHindi": "आँखें",
        "spokenHindi": "आँखें",
        "syllableBreakFallback": "आँ-खें",
        "ipa": "ɑːn.kʰeːn",
        "softBreathAfter": False,
        "category": "vowel_ending_trap",
    },
    {
        "hinglish": "yaadein",
        "hinglishVariants": ["yaadein", "yaaden", "yadein"],
        "wrongHindi": ["यादे"],
        "displayHindi": "यादें",
        "spokenHindi": "यादें",
        "syllableBreakFallback": "या-दें",
        "ipa": "jɑː.deːn",
        "softBreathAfter": False,
        "category": "vowel_ending_trap",
    },
    {
        "hinglish": "baatein",
        "hinglishVariants": ["baatein", "baaten", "batein"],
        "wrongHindi": ["बाते"],
        "displayHindi": "बातें",
        "spokenHindi": "बातें",
        "syllableBreakFallback": "बा-तें",
        "ipa": "bɑː.teːn",
        "softBreathAfter": False,
        "category": "vowel_ending_trap",
    },
    {
        "hinglish": "sukoon",
        "hinglishVariants": ["sukoon", "sukun"],
        "wrongHindi": ["सुकुन"],
        "displayHindi": "सुकून",
        "spokenHindi": "सुकून",
        "syllableBreakFallback": "सु-कून",
        "ipa": "sʊ.kuːn",
        "softBreathAfter": False,
        "category": "vowel_ending_trap",
    },
    {
        "hinglish": "junoon",
        "hinglishVariants": ["junoon", "junun"],
        "wrongHindi": ["जुनुन"],
        "displayHindi": "जुनून",
        "spokenHindi": "जुनून",
        "syllableBreakFallback": "जु-नून",
        "ipa": "dʒʊ.nuːn",
        "softBreathAfter": False,
        "category": "vowel_ending_trap",
    },
]

from backend.hindustani_vocab_normalizer import LITERARY_HINDUSTANI_VOCAB

_existing_seed_displays = {
    unicodedata.normalize("NFC", item["displayHindi"])
    for item in POETIC_PRONUNCIATION_SEED
    if item.get("displayHindi")
}
for _lit_entry in LITERARY_HINDUSTANI_VOCAB:
    _lit_display = unicodedata.normalize("NFC", str(_lit_entry.get("displayHindi", "")))
    if _lit_display and _lit_display not in _existing_seed_displays:
        POETIC_PRONUNCIATION_SEED.append(_lit_entry)
        _existing_seed_displays.add(_lit_display)


def _strip_nuqta(s: str) -> str:
    from backend.services.phonetic_guard import strip_devanagari_nuqta
    return strip_devanagari_nuqta(s)


def find_seed_entry(word: str) -> Optional[Dict[str, Any]]:
    from backend.services.phonetic_guard import (
        is_cross_homograph_pair,
        is_protected_plain_homograph,
        normalize_devanagari_for_tts,
    )

    raw = normalize_devanagari_for_tts(word).strip()
    if not raw:
        return None
    low = raw.lower()

    # Pass 1: Strict exact match (Hinglish or exact NFC Devanagari)
    for entry in POETIC_PRONUNCIATION_SEED:
        if entry["hinglish"] == low or low in entry.get("hinglishVariants", []):
            return entry
        disp_nfc = normalize_devanagari_for_tts(entry.get("displayHindi", ""))
        sp_nfc = normalize_devanagari_for_tts(entry.get("spokenHindi", ""))
        if disp_nfc == raw or sp_nfc == raw:
            return entry

    # Protected plain Hindi homographs (e.g. सजा, सजी, सजाया, राज, जरा, जमाना, फन, फूल, ताक)
    # must NEVER fall back into wrongHindi or nuqta-stripped seed entries.
    if is_protected_plain_homograph(raw):
        return None

    # Pass 2: Explicit wrongHindi typo restoration (still guarded against cross-homograph drift)
    for entry in POETIC_PRONUNCIATION_SEED:
        disp_nfc = normalize_devanagari_for_tts(entry.get("displayHindi", ""))
        wrong_list = [normalize_devanagari_for_tts(wh) for wh in entry.get("wrongHindi", [])]
        if raw in wrong_list and not is_cross_homograph_pair(raw, disp_nfc):
            return entry

    # Pass 3: Nuqta-stripped fallback ONLY on genuine unambiguous words (never minimal pairs!)
    stripped = _strip_nuqta(raw)
    if stripped:
        for entry in POETIC_PRONUNCIATION_SEED:
            disp_nfc = normalize_devanagari_for_tts(entry.get("displayHindi", ""))
            if _strip_nuqta(disp_nfc) == stripped and not is_cross_homograph_pair(raw, disp_nfc):
                return entry
    return None


def build_raw_baseline_text(text: str) -> str:
    """
    Produces a flat un-trained baseline version of Hindi text (nuqtas removed,
    short-vowel traps unfixed, no breath pauses added) for A/B calibration auditioning.
    """
    flat = _strip_nuqta(text)
    # Remove soft poetic commas around calibration phrases only when comparing raw vs trained?
    # Keep punctuation intact so only phoneme accuracy (nuqta/vowel/IPA/breath) is compared cleanly.
    return flat
