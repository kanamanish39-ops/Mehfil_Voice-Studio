"""
Deep Hindi & Urdu Literary Vocabulary + Spoken Number/Year/Symbol Normalizer.

Runs strictly inside the pre-TTS phonetic pipeline (when building `spoken_text`),
so visible UI text, drafts, subtitles, and Reel/Card canvas renders remain 100% untouched.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List

# Devanagari digits ०-९ -> ASCII 0-9
_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

_UNITS_0_TO_99: List[str] = [
    "शून्य", "एक", "दो", "तीन", "चार", "पाँच", "छह", "सात", "आठ", "नौ",
    "दस", "ग्यारह", "बारह", "तेरह", "चौदह", "पंद्रह", "सोलह", "सत्रह", "अठारह", "उन्नीस",
    "बीस", "इक्कीस", "बाईस", "तेईस", "चौबीस", "पच्चीस", "छब्बीस", "सत्ताईस", "अट्ठाईस", "उनतीस",
    "तीस", "इकतीस", "बत्तीस", "तैंतीस", "चौंतीस", "पैंतीस", "छत्तीस", "सैंतीस", "अड़तीस", "उनतालीस",
    "चालीस", "इकतालीस", "बयालीस", "तैंतालीस", "चवालीस", "पैंतालीस", "छियालीस", "सैंतालीस", "अड़तालीस", "उनचास",
    "पचास", "इक्यावन", "बावन", "तिरपन", "चौवन", "पचपन", "छप्पन", "सत्तावन", "अट्ठावन", "उनसठ",
    "साठ", "इकसठ", "बासठ", "तिरसठ", "चौंसठ", "पैंसठ", "छियासठ", "सड़सठ", "अड़सठ", "उनहत्तर",
    "सत्तर", "इकहत्तर", "बहत्तर", "तिहत्तर", "चौहत्तर", "पचहत्तर", "छिहत्तर", "सतहत्तर", "अठहत्तर", "उनासी",
    "अस्सी", "इक्यासी", "बयासी", "तिरासी", "चौरासी", "पचासी", "छियासी", "सतासी", "अठासी", "नवासी",
    "नब्बे", "इक्यानवे", "बानवे", "तिरानवे", "चौरानवे", "पचानवे", "छियानवे", "सत्तानवे", "अट्ठानवे", "निन्यानवे",
]


def _int_to_hindi_words(n: int, *, standalone_hundred: bool = True) -> str:
    """Converts a non-negative integer into natural spoken Hindi/Hindustani words."""
    if n < 0:
        return f"माइनस {_int_to_hindi_words(-n, standalone_hundred=True)}"
    if n < 100:
        return _UNITS_0_TO_99[n]
    if n == 100 and standalone_hundred:
        return "सौ"
    if n < 1000:
        h, rem = divmod(n, 100)
        head = "एक सौ" if h == 1 else f"{_UNITS_0_TO_99[h]} सौ"
        return head if rem == 0 else f"{head} {_UNITS_0_TO_99[rem]}"
    if n < 100_000:
        th, rem = divmod(n, 1000)
        head = f"{_int_to_hindi_words(th, standalone_hundred=False)} हज़ार"
        return head if rem == 0 else f"{head} {_int_to_hindi_words(rem, standalone_hundred=False)}"
    if n < 10_000_000:
        lk, rem = divmod(n, 100_000)
        head = f"{_int_to_hindi_words(lk, standalone_hundred=False)} लाख"
        return head if rem == 0 else f"{head} {_int_to_hindi_words(rem, standalone_hundred=False)}"
    if n < 1_000_000_000:
        cr, rem = divmod(n, 10_000_000)
        head = f"{_int_to_hindi_words(cr, standalone_hundred=False)} करोड़"
        return head if rem == 0 else f"{head} {_int_to_hindi_words(rem, standalone_hundred=False)}"
    # Fallback for huge multi-billion identifiers: read digit by digit
    return " ".join(_UNITS_0_TO_99[int(d)] for d in str(n))


def _number_token_to_hindi(raw_num: str, *, is_year_candidate: bool = False) -> str:
    ascii_num = raw_num.translate(_DEVANAGARI_DIGITS).replace(",", "").strip()
    if not ascii_num:
        return raw_num
    if "." in ascii_num:
        int_part, frac_part = ascii_num.split(".", 1)
        int_val = int(int_part) if int_part.isdigit() else 0
        int_words = _int_to_hindi_words(int_val, standalone_hundred=(int_val == 100))
        if not frac_part or not frac_part.isdigit():
            return int_words
        frac_words = " ".join(_UNITS_0_TO_99[int(d)] for d in frac_part)
        return f"{int_words} दशमलव {frac_words}"

    if not ascii_num.isdigit():
        return raw_num

    val = int(ascii_num)
    # Natural Indian year cadence: 1947 -> उन्नीस सौ सैंतालीस, 2026 -> दो हज़ार छब्बीस
    if is_year_candidate and len(ascii_num) == 4 and 1100 <= val <= 1999:
        century, rem = divmod(val, 100)
        head = f"{_UNITS_0_TO_99[century]} सौ"
        return head if rem == 0 else f"{head} {_UNITS_0_TO_99[rem]}"

    return _int_to_hindi_words(val, standalone_hundred=(val == 100))


_CURRENCY_RE = re.compile(
    r"(?<![A-Za-z0-9\u0900-\u097F\u0600-\u06FF])"
    r"(?:₹\s*|Rs\.?\s*|INR\s*)"
    r"([0-9०-९]+(?:,[0-9०-९]{2,3})*(?:\.[0-9०-९]+)?)"
    r"(?![A-Za-z0-9\u0900-\u097F\u0600-\u06FF])",
    re.IGNORECASE,
)

_PERCENT_RE = re.compile(
    r"(?<![A-Za-z0-9\u0900-\u097F\u0600-\u06FF])"
    r"([0-9०-९]+(?:,[0-9०-९]{2,3})*(?:\.[0-9०-९]+)?)\s*%"
)

_STANDALONE_NUM_RE = re.compile(
    r"(?<![A-Za-z0-9\u0900-\u097F\u0600-\u06FF/_:.])"
    r"([0-9०-९]+(?:,[0-9०-९]{2,3})*(?:\.[0-9०-९]+)?)"
    r"(?![A-Za-z0-9\u0900-\u097F\u0600-\u06FF/_:.%])"
)


def normalize_numbers_and_symbols(text: str, urdu_style: bool = False) -> str:
    """
    Converts standalone numbers, Devanagari digits (०-९), years, percentages (%),
    and Indian rupee amounts (₹ / Rs.) into fluent spoken Hindustani words.
    Leaves Urdu Nastaliq text alone when `urdu_style=True` except ASCII digits/symbols.
    """
    src = unicodedata.normalize("NFC", str(text or ""))
    if not src or not re.search(r"[0-9०-९]", src):
        return src

    def _replace_currency(m: re.Match) -> str:
        raw_token = m.group(1)
        if urdu_style:
            ascii_tok = raw_token.translate(_DEVANAGARI_DIGITS).replace(",", "").strip()
            return f"{ascii_tok} روپے"
        spoken = _number_token_to_hindi(raw_token, is_year_candidate=False)
        return f"{spoken} रुपये"

    def _replace_percent(m: re.Match) -> str:
        raw_token = m.group(1)
        if urdu_style:
            ascii_tok = raw_token.translate(_DEVANAGARI_DIGITS).replace(",", "").strip()
            return f"{ascii_tok} فیصد"
        spoken = _number_token_to_hindi(raw_token, is_year_candidate=False)
        return f"{spoken} प्रतिशत"

    def _replace_number(m: re.Match) -> str:
        token = m.group(1)
        if urdu_style:
            return token.translate(_DEVANAGARI_DIGITS)
        ascii_digits = token.translate(_DEVANAGARI_DIGITS).replace(",", "")
        is_year = len(ascii_digits) == 4 and ascii_digits.isdigit() and 1800 <= int(ascii_digits) <= 2099
        return _number_token_to_hindi(token, is_year_candidate=is_year)

    out = _CURRENCY_RE.sub(_replace_currency, src)
    out = _PERCENT_RE.sub(_replace_percent, out)
    out = _STANDALONE_NUM_RE.sub(_replace_number, out)
    return out


# ---------------------------------------------------------------------------
# 150+ Curated Literary Hindi & Urdu Vocabulary Pack
# Categories:
#   - literary_urdu_nuqta      (pure Urdu/Hindustani nuqta, izafat & silent-ह)
#   - literary_hindi_tatsam    (Tatsam conjuncts & storytelling schwa precision)
#   - idiom_honorific_prose    (storytelling honorifics, idioms & compounds)
#   - plural_nasalization      (chandrabindu / plural nasal cadence)
#
# Guardrail: ZERO hard-J (`ज`, Arabic `ج`) words are mapped to soft-Z (`ज़`).
# ---------------------------------------------------------------------------
def _entry(
    hinglish: str,
    display_hindi: str,
    spoken_hindi: str,
    category: str,
    *,
    wrong_hindi: List[str] | None = None,
    variants: List[str] | None = None,
    syllable_break: str = "",
    ipa: str = "",
    soft_breath: bool = False,
) -> Dict[str, Any]:
    return {
        "hinglish": hinglish,
        "hinglishVariants": variants or [hinglish],
        "wrongHindi": wrong_hindi or [],
        "displayHindi": display_hindi,
        "spokenHindi": spoken_hindi,
        "syllableBreakFallback": syllable_break,
        "ipa": ipa,
        "softBreathAfter": soft_breath,
        "category": category,
    }


LITERARY_HINDUSTANI_VOCAB: List[Dict[str, Any]] = [
    # --- 1. Pure Urdu & Hindustani Literary Nuqta / Izafat / Silent-H (60 entries) ---
    _entry("tareef", "तारीफ़", "तारीफ़", "literary_urdu_nuqta", wrong_hindi=["तारीफ"], variants=["tareef", "taarif"], ipa="tɑː.riːf"),
    _entry("faisla", "फ़ैसला", "फ़ैसला", "literary_urdu_nuqta", wrong_hindi=["फैसला"], variants=["faisla", "faislaa"], ipa="fɛːs.lɑː"),
    _entry("farmaish", "फ़रमाइश", "फ़रमाइश", "literary_urdu_nuqta", wrong_hindi=["फरमाइश"], variants=["farmaish", "farmaaish"]),
    _entry("farishta", "फ़रिश्ता", "फ़रिश्ता", "literary_urdu_nuqta", wrong_hindi=["फरिश्ता"], variants=["farishta", "firishta"]),
    _entry("nafrat", "नफ़रत", "नफ़रत", "literary_urdu_nuqta", wrong_hindi=["नफरत"], variants=["nafrat"]),
    _entry("daftar", "दफ़्तर", "दफ़्तर", "literary_urdu_nuqta", wrong_hindi=["दफ्तर"], variants=["daftar"]),
    _entry("sharaafat", "शराफ़त", "शराफ़त", "literary_urdu_nuqta", wrong_hindi=["शराफत"], variants=["sharaafat", "sharafat"]),
    _entry("kafan", "क़फ़न", "क़फ़न", "literary_urdu_nuqta", wrong_hindi=["कफन", "कफ़न"], variants=["kafan", "qafan"], ipa="qə.fən"),
    _entry("qadam", "क़दम", "क़दम", "literary_urdu_nuqta", wrong_hindi=["कदम"], variants=["qadam", "kadam"], ipa="qə.dəm"),
    _entry("qismat", "क़िस्मत", "क़िस्मत", "literary_urdu_nuqta", wrong_hindi=["किस्मत"], variants=["qismat", "kismat"], ipa="qɪs.mət"),
    _entry("qayamat", "क़यामत", "क़यामत", "literary_urdu_nuqta", wrong_hindi=["कयामत"], variants=["qayamat", "qayaamat", "kayamat"], ipa="qə.jɑː.mət"),
    _entry("qalam", "क़लम", "क़लम", "literary_urdu_nuqta", wrong_hindi=["कलम"], variants=["qalam", "kalam"], ipa="qə.ləm"),
    _entry("qaid", "क़ैद", "क़ैद", "literary_urdu_nuqta", wrong_hindi=["कैद"], variants=["qaid", "kaid"]),
    _entry("haq", "हक़", "हक़", "literary_urdu_nuqta", wrong_hindi=["हक"], variants=["haq", "haqq"]),
    _entry("taaqat", "ताक़त", "ताक़त", "literary_urdu_nuqta", wrong_hindi=["ताकत"], variants=["taaqat", "taqat"]),
    _entry("mulaqaat", "मुलाक़ात", "मुलाक़ात", "literary_urdu_nuqta", wrong_hindi=["मुलाकात"], variants=["mulaqaat", "mulaqat", "mulakat"], ipa="mʊ.lɑː.qɑːt"),
    _entry("haqeeqat", "हक़ीक़त", "हक़ीक़त", "literary_urdu_nuqta", wrong_hindi=["हकीकत", "हक़िकत"], variants=["haqeeqat", "haqiqat", "hakikat"], ipa="hə.qiː.qət"),
    _entry("waaqif", "वाक़िफ़", "वाक़िफ़", "literary_urdu_nuqta", wrong_hindi=["वाकिफ", "वाक़िफ"], variants=["waaqif", "waqif"]),
    _entry("qaafilaa", "क़ाफ़िला", "क़ाफ़िला", "literary_urdu_nuqta", wrong_hindi=["काफिला", "क़ाफिला"], variants=["qaafilaa", "qafila", "kafila"]),
    _entry("khushi", "ख़ुशी", "ख़ुशी", "literary_urdu_nuqta", wrong_hindi=["खुशी"], variants=["khushi", "khushee"]),
    _entry("khushboo", "ख़ुशबू", "ख़ुशबू", "literary_urdu_nuqta", wrong_hindi=["खुशबू", "खुशबु"], variants=["khushboo", "khushbu"]),
    _entry("khabar", "ख़बर", "ख़बर", "literary_urdu_nuqta", wrong_hindi=["खबर"], variants=["khabar"]),
    _entry("khwaahish", "ख़्वाहिश", "ख़्वाहिश", "literary_urdu_nuqta", wrong_hindi=["ख्वाहिश"], variants=["khwaahish", "khwahish", "khwaish"], ipa="xʋɑː.hɪʃ"),
    _entry("khidmat", "ख़िदमत", "ख़िदमत", "literary_urdu_nuqta", wrong_hindi=["खिदमत"], variants=["khidmat"]),
    _entry("khoobi", "ख़ूबी", "ख़ूबी", "literary_urdu_nuqta", wrong_hindi=["खूबी"], variants=["khoobi", "khubi"]),
    _entry("khoobsurat", "ख़ूबसूरत", "ख़ूबसूरत", "literary_urdu_nuqta", wrong_hindi=["खूबसूरत", "ख़ुबसूरत"], variants=["khoobsurat", "khubsurat"]),
    _entry("khudaaya", "ख़ुदाया", "ख़ुदाया", "literary_urdu_nuqta", wrong_hindi=["खुदाया"], variants=["khudaaya", "khudaya"]),
    _entry("khalish", "ख़लिश", "ख़लिश", "literary_urdu_nuqta", wrong_hindi=["खलिश"], variants=["khalish"], ipa="xə.lɪʃ"),
    _entry("ghussa", "ग़ुस्सा", "ग़ुस्सा", "literary_urdu_nuqta", wrong_hindi=["गुस्सा"], variants=["ghussa", "gussa"]),
    _entry("ghamgeen", "ग़मगीन", "ग़मगीन", "literary_urdu_nuqta", wrong_hindi=["गमगीन"], variants=["ghamgeen", "gamgeen"]),
    _entry("ghareeb", "ग़रीब", "ग़रीब", "literary_urdu_nuqta", wrong_hindi=["गरीब"], variants=["ghareeb", "garib"], ipa="ɣə.riːb"),
    _entry("ghair", "ग़ैर", "ग़ैर", "literary_urdu_nuqta", wrong_hindi=["गैर"], variants=["ghair", "gair"]),
    _entry("paighaam", "पैग़ाम", "पैग़ाम", "literary_urdu_nuqta", wrong_hindi=["पैगाम"], variants=["paighaam", "paigham", "paigam"]),
    _entry("chiraag", "चराग़", "चराग़", "literary_urdu_nuqta", wrong_hindi=["चराग", "चिराग़", "चिराग"], variants=["chiraag", "charaag"], ipa="tʃɪ.rɑːɣ"),
    _entry("daag", "दाग़", "दाग़", "literary_urdu_nuqta", wrong_hindi=["दाग"], variants=["daag", "daagh"], ipa="dɑːɣ"),
    _entry("baag", "बाग़", "बाग़", "literary_urdu_nuqta", wrong_hindi=["बाग"], variants=["baag", "baagh"], ipa="bɑːɣ"),
    _entry("zameen", "ज़मीन", "ज़मीन", "literary_urdu_nuqta", wrong_hindi=["जमीन"], variants=["zameen", "zamin"], ipa="zə.miːn"),
    _entry("zarra", "ज़र्रा", "ज़र्रा", "literary_urdu_nuqta", wrong_hindi=["जर्रा"], variants=["zarra", "zarraa"]),
    _entry("zulf", "ज़ुल्फ़", "ज़ुल्फ़", "literary_urdu_nuqta", wrong_hindi=["जुल्फ", "ज़ुल्फ", "जुल्फ़"], variants=["zulf", "zulfein"]),
    _entry("zubaan", "ज़ुबान", "ज़ुबान", "literary_urdu_nuqta", wrong_hindi=["जुबान", "ज़बान"], variants=["zubaan", "zuban", "zabaan"]),
    _entry("zahar", "ज़हर", "ज़हर", "literary_urdu_nuqta", wrong_hindi=["जहर"], variants=["zahar", "zeher"]),
    _entry("zyaada", "ज़्यादा", "ज़्यादा", "literary_urdu_nuqta", wrong_hindi=["ज्यादा"], variants=["zyaada", "zyada", "zada"]),
    _entry("zameer", "ज़मीर", "ज़मीर", "literary_urdu_nuqta", wrong_hindi=["जमीर"], variants=["zameer", "zamir"]),
    _entry("zaroor", "ज़रूर", "ज़रूर", "literary_urdu_nuqta", wrong_hindi=["जरूर", "जरुर"], variants=["zaroor", "zarur"]),
    _entry("aazmaish", "आज़माइश", "आज़माइश", "literary_urdu_nuqta", wrong_hindi=["आजमाइश"], variants=["aazmaish", "azmaish"]),
    _entry("manzil", "मंज़िल", "मंज़िल", "literary_urdu_nuqta", wrong_hindi=["मंजिल", "मन्ज़िल"], variants=["manzil"], ipa="mən.zɪl"),
    _entry("manzar", "मंज़र", "मंज़र", "literary_urdu_nuqta", wrong_hindi=["मंजर"], variants=["manzar"]),
    _entry("manzoor", "मंज़ूर", "मंज़ूर", "literary_urdu_nuqta", wrong_hindi=["मंजूर"], variants=["manzoor", "manzur"]),
    _entry("izzat", "इज़्ज़त", "इज़्ज़त", "literary_urdu_nuqta", wrong_hindi=["इज्जत"], variants=["izzat"], ipa="ɪz.zət"),
    _entry("ijaazat", "इजाज़त", "इजाज़त", "literary_urdu_nuqta", wrong_hindi=["इजाजत"], variants=["ijaazat", "ijazat"]),
    _entry("nazaakat", "नज़ाकत", "नज़ाकत", "literary_urdu_nuqta", wrong_hindi=["नजाकत"], variants=["nazaakat", "nazakat"]),
    _entry("sazaa", "सज़ा", "सज़ा", "literary_urdu_nuqta", wrong_hindi=[], variants=["sazaa", "saza"], ipa="sə.zɑː"),
    _entry("taaza", "ताज़ा", "ताज़ा", "literary_urdu_nuqta", wrong_hindi=["ताजा"], variants=["taaza", "taza"]),
    _entry("baazaar", "बाज़ार", "बाज़ार", "literary_urdu_nuqta", wrong_hindi=["बाजार", "बजार"], variants=["baazaar", "bazaar", "bazar"]),
    _entry("raaz", "राज़", "राज़", "literary_urdu_nuqta", wrong_hindi=[], variants=["raaz"], ipa="rɑːz"),
    _entry("aawaaz", "आवाज़", "आवाज़", "literary_urdu_nuqta", wrong_hindi=["आवाज", "अवाज़"], variants=["aawaaz", "awaaz", "awaz"], ipa="ɑː.ʋɑːz"),
    _entry("andaaz", "अंदाज़", "अंदाज़", "literary_urdu_nuqta", wrong_hindi=["अंदाज"], variants=["andaaz", "andaz"], ipa="ən.dɑːz"),
    _entry("parwaaz", "परवाज़", "परवाज़", "literary_urdu_nuqta", wrong_hindi=["परवाज"], variants=["parwaaz", "parwaz"]),
    _entry("tahzeeb", "तहज़ीब", "तहज़ीब", "literary_urdu_nuqta", wrong_hindi=["तहजीब"], variants=["tahzeeb", "tehzeeb"]),
    _entry("nazarandaaz", "नज़रअंदाज़", "नज़रअंदाज़", "literary_urdu_nuqta", wrong_hindi=["नजरअंदाज", "नजरअंदाज़"], variants=["nazarandaaz", "nazarandaz"]),
    _entry("panaah", "पनाह", "पनाह", "literary_urdu_nuqta", variants=["panaah", "panah"], soft_breath=True),
    _entry("gunaah", "गुनाह", "गुनाह", "literary_urdu_nuqta", variants=["gunaah", "gunah"], soft_breath=True),
    _entry("siyaah", "सियाह", "सियाह", "literary_urdu_nuqta", variants=["siyaah", "siyah"], soft_breath=True),

    # --- 2. Literary Hindi Tatsam & Storytelling Vocab (45 entries) ---
    _entry("kalpana", "कल्पना", "कल्प्ना", "literary_hindi_tatsam", wrong_hindi=["कल्पना"], variants=["kalpana", "kalpanaa"], syllable_break="कल्प्ना"),
    _entry("prarthana", "प्रार्थना", "प्रार्थ्ना", "literary_hindi_tatsam", wrong_hindi=["प्रार्थना", "प्रार्थना"], variants=["prarthana", "praarthana"], syllable_break="प्रार्थ्ना"),
    _entry("andhera", "अंधेरा", "अँधेरा", "literary_hindi_tatsam", wrong_hindi=["अंधेरा"], variants=["andhera", "andheraa"]),
    _entry("mohabbat", "मोहब्बत", "मोहब्बत", "literary_hindi_tatsam", wrong_hindi=["मुहब्बत"], variants=["mohabbat", "muhabbat"], ipa="moː.həb.bət"),
    _entry("tanhaai", "तन्हाई", "तन्हाई", "literary_hindi_tatsam", variants=["tanhaai", "tanhai", "tanhaayi"], ipa="tən.hɑː.iː"),
    _entry("afsaana", "अफ़साना", "अफ़्साना", "literary_hindi_tatsam", wrong_hindi=["अफसाना", "अफ़साना"], variants=["afsaana", "afsana"], syllable_break="अफ़्साना", ipa="əf.sɑː.nɑː"),
    _entry("daastaan", "दास्तान", "दास्तान", "literary_hindi_tatsam", wrong_hindi=["दास्ताँ", "दास्तान"], variants=["daastaan", "dastaan"]),
    _entry("ibaadat", "इबादत", "इबादत", "literary_hindi_tatsam", variants=["ibaadat", "ibadat"]),
    _entry("kashti", "कश्ती", "कश्ती", "literary_hindi_tatsam", variants=["kashti", "kashtee"]),
    _entry("saahil", "साहिल", "साहिल", "literary_hindi_tatsam", variants=["saahil", "sahil"]),
    _entry("aksar", "अक्सर", "अक्सर", "literary_hindi_tatsam", variants=["aksar"]),
    _entry("kshitij", "क्षितिज", "क्षितिज", "literary_hindi_tatsam", variants=["kshitij"]),
    _entry("prateeksha", "प्रतीक्षा", "प्रतीक्षा", "literary_hindi_tatsam", wrong_hindi=["प्रतिक्षा"], variants=["prateeksha", "pratiksha"]),
    _entry("jigyaasa", "जिज्ञासा", "जिज्ञासा", "literary_hindi_tatsam", variants=["jigyaasa", "jigyasa"]),
    _entry("shraddha", "श्रद्धा", "श्रद्धा", "literary_hindi_tatsam", variants=["shraddha", "shradha"]),
    _entry("samvedna", "संवेदना", "संवेदना", "literary_hindi_tatsam", variants=["samvedna", "sanvedna"]),
    _entry("abhilaasha", "अभिलाषा", "अभिलाषा", "literary_hindi_tatsam", variants=["abhilaasha", "abhilasha"]),
    _entry("anubhooti", "अनुभूति", "अनुभूति", "literary_hindi_tatsam", wrong_hindi=["अनुभुति"], variants=["anubhooti", "anubhuti"]),
    _entry("pratibimb", "प्रतिबिंब", "प्रतिबिंब", "literary_hindi_tatsam", variants=["pratibimb"]),
    _entry("mrigtrishna", "मृगतृष्णा", "मृगतृष्णा", "literary_hindi_tatsam", variants=["mrigtrishna"]),
    _entry("nakshatra", "नक्षत्र", "नक्षत्र", "literary_hindi_tatsam", variants=["nakshatra"]),
    _entry("karuna", "करुणा", "करुणा", "literary_hindi_tatsam", wrong_hindi=["करुना"], variants=["karuna", "karunaa"]),
    _entry("vismay", "विस्मय", "विस्मय", "literary_hindi_tatsam", variants=["vismay"]),
    _entry("nihshabd", "निःशब्द", "निःशब्द", "literary_hindi_tatsam", wrong_hindi=["निशब्द"], variants=["nihshabd", "nishabd"]),
    _entry("saundarya", "सौंदर्य", "सौंदर्य", "literary_hindi_tatsam", variants=["saundarya"]),
    _entry("aakaanksha", "आकांक्षा", "आकांक्षा", "literary_hindi_tatsam", variants=["aakaanksha", "akanksha"]),
    _entry("vyatha", "व्यथा", "व्यथा", "literary_hindi_tatsam", variants=["vyatha"]),
    _entry("antarman", "अंतर्मन", "अंतर्मन", "literary_hindi_tatsam", variants=["antarman"]),
    _entry("sankalp", "संकल्प", "संकल्प", "literary_hindi_tatsam", variants=["sankalp"]),
    _entry("samvaad", "संवाद", "संवाद", "literary_hindi_tatsam", variants=["samvaad", "sanvaad"]),
    _entry("pratidhwani", "प्रतिध्वनि", "प्रतिध्वनि", "literary_hindi_tatsam", variants=["pratidhwani"]),
    _entry("aashirvaad", "आशीर्वाद", "आशीर्वाद", "literary_hindi_tatsam", wrong_hindi=["आशिर्वाद"], variants=["aashirvaad", "ashirwad"]),
    _entry("prakriti", "प्रकृति", "प्रकृति", "literary_hindi_tatsam", variants=["prakriti"]),
    _entry("maatribhoomi", "मातृभूमि", "मातृभूमि", "literary_hindi_tatsam", variants=["maatribhoomi", "matribhumi"]),
    _entry("sannaata", "सन्नाटा", "सन्नाटा", "literary_hindi_tatsam", variants=["sannaata", "sannata"]),
    _entry("bechaini", "बेचैनी", "बेचैनी", "literary_hindi_tatsam", variants=["bechaini", "bechainee"]),
    _entry("beqaraari", "बेक़रारी", "बेक़रारी", "literary_hindi_tatsam", wrong_hindi=["बेकरारी"], variants=["beqaraari", "bekarari"]),
    _entry("muskuraahat", "मुस्कुराहट", "मुस्कुराहट", "literary_hindi_tatsam", wrong_hindi=["मुस्कराहट"], variants=["muskuraahat", "muskurahat"]),
    _entry("gungunaahat", "गुनगुनाहट", "गुनगुनाहट", "literary_hindi_tatsam", variants=["gungunaahat", "gungunahat"]),
    _entry("siharan", "सिहरन", "सिहरन", "literary_hindi_tatsam", variants=["siharan"]),
    _entry("rihaai", "रिहाई", "रिहाई", "literary_hindi_tatsam", variants=["rihaai", "rihai"]),
    _entry("parchaai", "परछाईं", "परछाईं", "literary_hindi_tatsam", wrong_hindi=["परछाई"], variants=["parchaai", "parchhai"]),
    _entry("silsila", "सिलसिला", "सिलसिला", "literary_hindi_tatsam", variants=["silsila", "silsilaa"]),
    _entry("tasawwur", "तसव्वुर", "तसव्वुर", "literary_urdu_nuqta", variants=["tasawwur", "tasavvur"]),
    _entry("muntazir", "मुंतज़िर", "मुंतज़िर", "literary_urdu_nuqta", wrong_hindi=["मुंतजिर", "मुन्तज़िर"], variants=["muntazir"]),

    # --- 3. Honorifics, Idiomatic Storytelling & Izafat Compounds (26 entries) ---
    _entry("huzoor", "हुज़ूर", "हुज़ूर", "idiom_honorific_prose", wrong_hindi=["हुजूर"], variants=["huzoor", "huzur"]),
    _entry("janaab", "जनाब", "जनाब", "idiom_honorific_prose", variants=["janaab", "janab"]),
    _entry("sahib", "साहिब", "साहिब", "idiom_honorific_prose", variants=["sahib", "saheb"]),
    _entry("mehboob", "महबूब", "महबूब", "idiom_honorific_prose", wrong_hindi=["महबुब"], variants=["mehboob", "mehbub"]),
    _entry("raftaar", "रफ़्तार", "रफ़्तार", "idiom_honorific_prose", wrong_hindi=["रफ्तार"], variants=["raftaar", "raftar"]),
    _entry("sukoot", "सुकूत", "सुकूत", "idiom_honorific_prose", wrong_hindi=["सुकुत"], variants=["sukoot", "sukut"]),
    _entry("ikhtiyaar", "इख़्तियार", "इख़्तियार", "idiom_honorific_prose", wrong_hindi=["इख्तियार"], variants=["ikhtiyaar", "ikhtiyar"]),
    _entry("ehtiraam", "एहतिराम", "एहतिराम", "idiom_honorific_prose", variants=["ehtiraam", "ehtiram"]),
    _entry("taaseer", "तासीर", "तासीर", "idiom_honorific_prose", wrong_hindi=["तासिर"], variants=["taaseer", "tasir"]),
    _entry("bebaak", "बेबाक", "बेबाक", "idiom_honorific_prose", variants=["bebaak", "bebak"]),
    _entry("muqaddar", "मुक़द्दर", "मुक़द्दर", "idiom_honorific_prose", wrong_hindi=["मुकद्दर"], variants=["muqaddar", "mukaddar"]),
    _entry("inayat", "इनायत", "इनायत", "idiom_honorific_prose", variants=["inayat", "inaayat"]),
    _entry("reham", "रहम", "रहम", "idiom_honorific_prose", variants=["reham", "raham"]),
    _entry("karam", "करम", "करम", "idiom_honorific_prose", variants=["karam"]),
    _entry("noor-e-sahar", "नूर-ए-सहर", "नूरे सहर", "idiom_honorific_prose", variants=["noor-e-sahar", "noore sahar"]),
    _entry("dard-e-tanhai", "दर्द-ए-तन्हाई", "दर्दे तन्हाई", "idiom_honorific_prose", variants=["dard-e-tanhai", "darde tanhai"]),
    _entry("yaad-e-maazi", "याद-ए-माज़ी", "यादे माज़ी", "idiom_honorific_prose", wrong_hindi=["याद-ए-माजी"], variants=["yaad-e-maazi"]),
    _entry("ishq-e-haqeeqi", "इश्क़-ए-हक़ीक़ी", "इश्क़े हक़ीक़ी", "idiom_honorific_prose", wrong_hindi=["इश्क-ए-हकीकी"], variants=["ishq-e-haqeeqi"]),
    _entry("rooh-e-safar", "रूह-ए-सफ़र", "रूहे सफ़र", "idiom_honorific_prose", wrong_hindi=["रूह-ए-सफर"], variants=["rooh-e-safar"]),
    _entry("sukoon-e-dil", "सुकून-ए-दिल", "सुकूने दिल", "idiom_honorific_prose", variants=["sukoon-e-dil"]),
    _entry("shab-e-tanhai", "शब-ए-तन्हाई", "शबे तन्हाई", "idiom_honorific_prose", variants=["shab-e-tanhai"]),
    _entry("rangeen-fiza", "रंगीन-फ़िज़ा", "रंगीन फ़िज़ा", "idiom_honorific_prose", wrong_hindi=["रंगीन फिजा"], variants=["rangeen-fiza"]),
    _entry("fizaa", "फ़िज़ा", "फ़िज़ा", "idiom_honorific_prose", wrong_hindi=["फिजा", "फिज़ा", "फ़िजा"], variants=["fizaa", "fiza"], ipa="fɪ.zɑː"),
    _entry("sadqaa", "सदक़ा", "सदक़ा", "idiom_honorific_prose", wrong_hindi=["सदका"], variants=["sadqaa", "sadqa"]),
    _entry("alfaz", "अल्फ़ाज़", "अल्फ़ाज़", "idiom_honorific_prose", wrong_hindi=["अल्फाज", "अल्फ़ाज", "अल्फाज़"], variants=["alfaaz", "alfaz"], ipa="əl.fɑːz"),
    _entry("jazbaat", "जज़्बात", "जज़्बात", "idiom_honorific_prose", wrong_hindi=["जज्बात"], variants=["jazbaat", "jazbat"]),

    # --- 4. Plural Nasalizations & Poetic Vowel Endings (25 entries) ---
    _entry("saansein", "साँसें", "साँसें", "plural_nasalization", wrong_hindi=["सांसे", "साँसे", "सांसें"], variants=["saansein", "sansein"]),
    _entry("kahaaniyan", "कहानियाँ", "कहानियाँ", "plural_nasalization", wrong_hindi=["कहानिया", "कहनियाँ"], variants=["kahaaniyan", "kahaniyan"]),
    _entry("khaamoshiyan", "ख़ामोशियाँ", "ख़ामोशियाँ", "plural_nasalization", wrong_hindi=["खामोशिया", "खामोशियाँ", "ख़ामोशियां"], variants=["khaamoshiyan", "khamoshiyan"]),
    _entry("manzilein", "मंज़िलें", "मंज़िलें", "plural_nasalization", wrong_hindi=["मंजिले", "मंजिलें", "मंज़िले"], variants=["manzilein", "manzilen"]),
    _entry("raahein", "राहें", "राहें", "plural_nasalization", wrong_hindi=["राहे"], variants=["raahein", "rahein"]),
    _entry("nigaahein", "निगाहें", "निगाहें", "plural_nasalization", wrong_hindi=["निगाहे"], variants=["nigaahein", "nigahein"]),
    _entry("tanhaaiyan", "तन्हाइयाँ", "तन्हाइयाँ", "plural_nasalization", wrong_hindi=["तन्हाइया", "तन्हाइयां"], variants=["tanhaaiyan", "tanhaiyan"]),
    _entry("duaayein", "दुआएँ", "दुआएँ", "plural_nasalization", wrong_hindi=["दुआए", "दुआएं"], variants=["duaayein", "duayein", "duaein"]),
    _entry("khwaahishein", "ख़्वाहिशें", "ख़्वाहिशें", "plural_nasalization", wrong_hindi=["ख्वाहिशे", "ख्वाहिशें", "ख़्वाहिशे"], variants=["khwaahishein", "khwahishein"]),
    _entry("meherbaaniyan", "मेहरबानियाँ", "मेहरबानियाँ", "plural_nasalization", wrong_hindi=["मेहरबानिया", "मेहरबानियां"], variants=["meherbaaniyan", "meharbaniyan"]),
    _entry("bandishein", "बंदिशें", "बंदिशें", "plural_nasalization", wrong_hindi=["बंदिशे", "बन्दिशें"], variants=["bandishein", "bandishen"]),
    _entry("ummeedein", "उम्मीदें", "उम्मीदें", "plural_nasalization", wrong_hindi=["उम्मीदे", "उमीदे"], variants=["ummeedein", "umeedein", "ummeeden"]),
    _entry("ranjishein", "रंजिशें", "रंजिशें", "plural_nasalization", wrong_hindi=["रंजिशे", "रन्जिशें"], variants=["ranjishein", "ranjishen"]),
    _entry("saazishein", "साज़िशें", "साज़िशें", "plural_nasalization", wrong_hindi=["साजिशे", "साजिशें", "साज़िशे"], variants=["saazishein", "sazishein"]),
    _entry("sadaayein", "सदाएँ", "सदाएँ", "plural_nasalization", wrong_hindi=["सदाए", "सदाएं"], variants=["sadaayein", "sadayein"]),
    _entry("wafaayein", "वफ़ाएँ", "वफ़ाएँ", "plural_nasalization", wrong_hindi=["वफाए", "वफाएँ", "वफ़ाएं"], variants=["wafaayein", "wafayein"]),
    _entry("adaayein", "अदाएँ", "अदाएँ", "plural_nasalization", wrong_hindi=["अदाए", "अदाएं"], variants=["adaayein", "adayein"]),
    _entry("ghatayein", "घटाएँ", "घटाएँ", "plural_nasalization", wrong_hindi=["घटाए", "घटाएं"], variants=["ghatayein", "ghataein"]),
    _entry("hawayein", "हवाएँ", "हवाएँ", "plural_nasalization", wrong_hindi=["हवाए", "हवाएं"], variants=["hawayein", "hawaein"]),
    _entry("fizaayein", "फ़िज़ाएँ", "फ़िज़ाएँ", "plural_nasalization", wrong_hindi=["फिजाए", "फिजाएं", "फ़िज़ाए"], variants=["fizaayein", "fizayein"]),
    _entry("khatayein", "ख़ताएँ", "ख़ताएँ", "plural_nasalization", wrong_hindi=["खताए", "खताएं"], variants=["khatayein", "khatayen"]),
    _entry("smritiyan", "स्मृतियाँ", "स्मृतियाँ", "plural_nasalization", wrong_hindi=["स्मृतिया"], variants=["smritiyan"]),
    _entry("parchaaiyan", "परछाइयाँ", "परछाइयाँ", "plural_nasalization", wrong_hindi=["परछाइया", "परछाइयां"], variants=["parchaaiyan", "parchaiyan"]),
    _entry("yaadein_dil", "दिल की यादें", "दिल की यादें", "plural_nasalization", variants=["dil ki yaadein"]),
    _entry("khushiyaan", "ख़ुशियाँ", "ख़ुशियाँ", "plural_nasalization", wrong_hindi=["खुशिया", "खुशियाँ", "ख़ुशियां"], variants=["khushiyaan", "khushiyan"]),
]
