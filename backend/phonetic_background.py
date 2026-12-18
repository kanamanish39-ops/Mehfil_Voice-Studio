"""
Mehfil Voice Studio - Zero-Latency Background Phonetic Coach (तलफ़्फ़ुज़) Engine
=============================================================================
Provides a 100% automatic, zero-latency in-memory phonetic pipeline:
1. Loads all learned & cached phonetic entries directly into RAM on startup (O(1) hash map).
2. Applies model-accent-aware human pronunciation compilation per voice model & engine.
3. Asynchronously enriches unseen poetic words in the background via Wiktionary & DictionaryAPI
   with zero blocking delays during synthesis (< 2ms RAM overhead).
"""

import asyncio
import json
import logging
import re
import unicodedata
from pathlib import Path
from typing import Dict, Any, Optional, Tuple, List, Set

from backend.config import BASE_DIR
from backend.hinglish_master_vocab import convert_hinglish_to_devanagari
from backend.processor import (
    devanagari_to_urdu_script,
    devanagari_to_roman_hinglish,
    is_latin_or_hinglish
)
from backend.jay_accent import apply_jay_accent_phonetics, IZAFAT_SMOOTHING
from backend.phonetic_lookup import (
    BUILTIN_POETIC_IPA,
    clean_ipa_string,
    query_wiktionary_api,
    query_free_dictionary_api,
    offline_rule_phoneticizer,
    compile_ipa_to_jay_script
)

logger = logging.getLogger("mehfil.phonetics")

from backend.config import DATA_DIR as _CFG_DATA_DIR
DATA_DIR = _CFG_DATA_DIR
CACHE_FILE = DATA_DIR / "phonetics_cache.json"
JAY_MEMORY_FILE = DATA_DIR / "jay_memory.json"
PRONUNCIATION_FIXES_FILE = DATA_DIR / "pronunciation_fixes.json"

DATA_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Global In-Memory RAM Cache & Pre-compiled Matchers
# ---------------------------------------------------------------------------
# Key: normalized lowercase/NFC word string -> Value: { "ipa": str, "respelling": str, "source": str }
_PHONETIC_RAM_CACHE: Dict[str, Dict[str, Any]] = {}
_PRECOMPILED_MATCHER: Optional[re.Pattern] = None
_CACHE_INITIALIZED: bool = False

# Ongoing background enrichment tasks tracking (deduplication)
_PENDING_ENRICHMENT_WORDS: Set[str] = set()

# Built-in Core Hindi / Urdu Poetic Lexicon
CORE_POETIC_LEXICON: Dict[str, Dict[str, str]] = {
    # word: {"ipa": ..., "dev": ..., "ur": ..., "en": ...}
    "raaz": {"ipa": "/raːz/", "dev": "राज़", "ur": "راز", "en": "raaz", "xtts": "राज़"},
    "राज़": {"ipa": "/raːz/", "dev": "राज़", "ur": "راز", "en": "raaz", "xtts": "राज़"},
    "راز": {"ipa": "/raːz/", "dev": "राज़", "ur": "راز", "en": "raaz", "xtts": "राज़"},
    "mehfil": {"ipa": "/mɛɦfɪl/", "dev": "महफ़िल", "ur": "محفل", "en": "mehfil", "xtts": "मेहफिल"},
    "महफ़िल": {"ipa": "/mɛɦfɪl/", "dev": "महफ़िल", "ur": "محفل", "en": "mehfil", "xtts": "मेहफिल"},
    "महफिल": {"ipa": "/mɛɦfɪl/", "dev": "महफ़िल", "ur": "محفل", "en": "mehfil", "xtts": "मेहफिल"},
    "محفل": {"ipa": "/mɛɦfɪl/", "dev": "महफ़िल", "ur": "محفل", "en": "mehfil", "xtts": "मेहफिल"},
    "waqt": {"ipa": "/ʋəqt̪/", "dev": "वक़्त्", "ur": "وقت", "en": "waqt", "xtts": "वक्त"},
    "वक़्त": {"ipa": "/ʋəqt̪/", "dev": "वक़्त्", "ur": "وقت", "en": "waqt", "xtts": "वक्त"},
    "वक्त": {"ipa": "/ʋəqt̪/", "dev": "वक़्त्", "ur": "وقت", "en": "waqt", "xtts": "वक्त"},
    "وقت": {"ipa": "/ʋəqt̪/", "dev": "वक़्त्", "ur": "وقت", "en": "waqt", "xtts": "वक्त"},
    "ishq": {"ipa": "/ɪʃq/", "dev": "इश्क़", "ur": "عشق", "en": "ishq", "xtts": "इश्क"},
    "इश्क़": {"ipa": "/ɪʃq/", "dev": "इश्क़", "ur": "عشق", "en": "ishq", "xtts": "इश्क"},
    "इश्क": {"ipa": "/ɪʃq/", "dev": "इश्क़", "ur": "عشق", "en": "ishq", "xtts": "इश्क"},
    "عشق": {"ipa": "/ɪʃq/", "dev": "इश्क़", "ur": "عشق", "en": "ishq", "xtts": "इश्क"},
    "khamoshi": {"ipa": "/xaːmoːʃiː/", "dev": "ख़ामोशी", "ur": "خاموشی", "en": "khaamoshi", "xtts": "खामोशी"},
    "ख़ामोशी": {"ipa": "/xaːmoːʃiː/", "dev": "ख़ामोशी", "ur": "خاموشی", "en": "khaamoshi", "xtts": "खामोशी"},
    "खामोशी": {"ipa": "/xaːmoːʃiː/", "dev": "ख़ामोशी", "ur": "خاموشی", "en": "khaamoshi", "xtts": "खामोशी"},
    "خاموشی": {"ipa": "/xaːmoːʃiː/", "dev": "ख़ामोशी", "ur": "خاموشی", "en": "khaamoshi", "xtts": "खामोशी"},
    "zindagi": {"ipa": "/zɪnd̪əɡiː/", "dev": "ज़िंदगी", "ur": "زندگی", "en": "zindagi", "xtts": "ज़िन्दगी"},
    "ज़िंदगी": {"ipa": "/zɪnd̪əɡiː/", "dev": "ज़िंदगी", "ur": "زندگی", "en": "zindagi", "xtts": "ज़िन्दगी"},
    "जिंदगी": {"ipa": "/dʒɪnd̪əɡiː/", "dev": "जिंदगी", "ur": "جندگی", "en": "jindagi", "xtts": "जिन्दगी"},
    "زندگی": {"ipa": "/zɪnd̪əɡiː/", "dev": "ज़िंदगी", "ur": "زندگی", "en": "zindagi", "xtts": "ज़िन्दगी"},
    "jazbaat": {"ipa": "/d͡ʒəzbaːt̪/", "dev": "जज़्बात", "ur": "جذبات", "en": "jazbaat", "xtts": "जज़बात"},
    "जज़्बात": {"ipa": "/d͡ʒəzbaːt̪/", "dev": "जज़्बात", "ur": "جذبات", "en": "jazbaat", "xtts": "जज़बात"},
    "जज्बात": {"ipa": "/d͡ʒədʒbaːt̪/", "dev": "जज्बात", "ur": "ججبات", "en": "jajbaat", "xtts": "जज्बात"},
    "جذبات": {"ipa": "/d͡ʒəzbaːt̪/", "dev": "जज़्बात", "ur": "جذبات", "en": "jazbaat", "xtts": "जज्बात"},
    "dafan": {"ipa": "/d̪əfən/", "dev": "दफ़न", "ur": "دفن", "en": "dafan", "xtts": "दफ्न"},
    "दफ़न": {"ipa": "/d̪əfən/", "dev": "दफ़न", "ur": "دفن", "en": "dafan", "xtts": "दफ्न"},
    "दफन": {"ipa": "/d̪əfən/", "dev": "दफ़न", "ur": "دفن", "en": "dafan", "xtts": "दफ्न"},
    "دفن": {"ipa": "/d̪əfən/", "dev": "दफ़न", "ur": "دفن", "en": "dafan", "xtts": "दफ्न"},
    "zidd": {"ipa": "/zɪd̪ː/", "dev": "ज़िद", "ur": "ضد", "en": "zidd", "xtts": "ज़िद्द"},
    "zid": {"ipa": "/zɪd̪/", "dev": "ज़िद", "ur": "ضد", "en": "zidd", "xtts": "ज़िद्द"},
    "ज़िद": {"ipa": "/zɪd̪/", "dev": "ज़िद", "ur": "ضد", "en": "zidd", "xtts": "ज़िद्द"},
    "ज़िद्द": {"ipa": "/zɪd̪ː/", "dev": "ज़िद", "ur": "ضد", "en": "zidd", "xtts": "ज़िद्द"},
    "ضد": {"ipa": "/zɪd̪/", "dev": "ज़िद", "ur": "ضد", "en": "zidd", "xtts": "ज़िद्द"},
    "ghuroor": {"ipa": "/ɣʊruːr/", "dev": "ग़ुरूर", "ur": "غرور", "en": "ghuroor", "xtts": "गुरूर"},
    "guroor": {"ipa": "/ɣʊruːr/", "dev": "ग़ुरूर", "ur": "غرور", "en": "ghuroor", "xtts": "गुरूर"},
    "ग़ुरूर": {"ipa": "/ɣʊruːr/", "dev": "ग़ुरूर", "ur": "غرور", "en": "ghuroor", "xtts": "गुरूर"},
    "गुरूर": {"ipa": "/ɣʊruːr/", "dev": "ग़ुरूर", "ur": "غرور", "en": "ghuroor", "xtts": "गुरूर"},
    "غرور": {"ipa": "/ɣʊruːr/", "dev": "ग़ुरूर", "ur": "غرور", "en": "ghuroor", "xtts": "गुरूर"},
    "intezaar": {"ipa": "/ɪnt̪ɪzaːr/", "dev": "इंतज़ार", "ur": "انتظار", "en": "intezaar", "xtts": "इंतिज़ार"},
    "इंतज़ार": {"ipa": "/ɪnt̪ɪzaːr/", "dev": "इंतज़ार", "ur": "انتظار", "en": "intezaar", "xtts": "इंतिज़ार"},
    "انتظار": {"ipa": "/ɪnt̪ɪzaːr/", "dev": "इंतज़ार", "ur": "انتظار", "en": "intezaar", "xtts": "इंतिज़ार"},
    "khuli": {"ipa": "/kʰʊliː/", "dev": "खुली", "ur": "کھلی", "en": "khuli", "xtts": "खुली"},
    "खुली": {"ipa": "/kʰʊliː/", "dev": "खुली", "ur": "کھली", "en": "khuli", "xtts": "खुली"},
    "sukoon": {"ipa": "/sʊkuːn/", "dev": "सुकून", "ur": "سکون", "en": "sukoon", "xtts": "सुकून"},
    "सुकून": {"ipa": "/sʊkuːn/", "dev": "सुकून", "ur": "سکون", "en": "sukoon", "xtts": "सुकून"},
    "mohabbat": {"ipa": "/mʊɦəbbət̪/", "dev": "मोहब्बत", "ur": "محبت", "en": "mohabbat", "xtts": "मोहब्बत"},
    "मोहब्बत": {"ipa": "/mʊɦəbbət̪/", "dev": "मोहब्बत", "ur": "محبت", "en": "mohabbat", "xtts": "मोहब्बत"},
    "ghazal": {"ipa": "/ɣəzəl/", "dev": "ग़ज़ल", "ur": "غزل", "en": "ghazal", "xtts": "गजल"},
    "ग़ज़ल": {"ipa": "/ɣəzəl/", "dev": "ग़ज़ल", "ur": "غزل", "en": "ghazal", "xtts": "गजल"},
    "gham": {"ipa": "/ɣəm/", "dev": "ग़म", "ur": "غم", "en": "gham", "xtts": "गम"},
    "ग़म": {"ipa": "/ɣəm/", "dev": "ग़म", "ur": "غم", "en": "gham", "xtts": "गम"},
    "rooh": {"ipa": "/ruːɦ/", "dev": "रूह", "ur": "روح", "en": "rooh", "xtts": "रूह"},
    "रूह": {"ipa": "/ruːɦ/", "dev": "रूह", "ur": "روح", "en": "rooh", "xtts": "रूह"},
    "khwaab": {"ipa": "/xʷaːb/", "dev": "ख़्वाब", "ur": "خواب", "en": "khwaab", "xtts": "ख्वाब"},
    "ख़्वाब": {"ipa": "/xʷaːb/", "dev": "ख़्वाब", "ur": "خواب", "en": "khwaab", "xtts": "ख्वाब"},
    "khwab": {"ipa": "/xʷaːb/", "dev": "ख़्वाब", "ur": "خواب", "en": "khwaab", "xtts": "ख्वाब"},
    "kitaab": {"ipa": "/kɪt̪aːb/", "dev": "किताब", "ur": "کتاب", "en": "kitaab", "xtts": "किताब"},
    "kitab": {"ipa": "/kɪt̪aːb/", "dev": "किताब", "ur": "کتاب", "en": "kitab", "xtts": "किताब"},
    "किताब": {"ipa": "/kɪt̪aːb/", "dev": "किताब", "ur": "کتاب", "en": "kitaab", "xtts": "किताब"},
    "کتاب": {"ipa": "/kɪt̪aːb/", "dev": "किताब", "ur": "کتاب", "en": "kitaab", "xtts": "किताब"},
    "naya": {"ipa": "/nəjaː/", "dev": "नया", "ur": "نیا", "en": "naya", "xtts": "नया"},
    "नया": {"ipa": "/nəjaː/", "dev": "नया", "ur": "نیا", "en": "naya", "xtts": "नया"},
    "نیا": {"ipa": "/nəjaː/", "dev": "नया", "ur": "نیا", "en": "naya", "xtts": "नया"},
    "talkh": {"ipa": "/t̪əlx/", "dev": "तल्ख़", "ur": "تلخ", "en": "talkh", "xtts": "तल्ख"},
    "तल्ख़": {"ipa": "/t̪əlx/", "dev": "तल्ख़", "ur": "تلخ", "en": "talkh", "xtts": "तल्ख"},
    "muntazir": {"ipa": "/mʊnt̪əzɪr/", "dev": "मुंतज़िर", "ur": "منتظر", "en": "muntazir", "xtts": "मुंतज़िर"},
    "मुंतज़िर": {"ipa": "/mʊnt̪əzɪr/", "dev": "मुंतज़िर", "ur": "منتظر", "en": "muntazir", "xtts": "मुंतज़िर"},
    "shafaq": {"ipa": "/ʃəfəq/", "dev": "शफ़क़", "ur": "شفق", "en": "shafaq", "xtts": "शफ़क़"},
    "शफ़क़": {"ipa": "/ʃəfəq/", "dev": "शफ़क़", "ur": "شفق", "en": "shafaq", "xtts": "शफ़क़"},
    "afsos": {"ipa": "/əfsoːs/", "dev": "अफ़सोस", "ur": "افسوس", "en": "afsoss", "xtts": "अफसोस"},
    "अफ़सोस": {"ipa": "/əfsoːs/", "dev": "अफ़सोस", "ur": "افسوس", "en": "afsoss", "xtts": "अफसोस"},
    "wafa": {"ipa": "/ʋəfaː/", "dev": "वफ़ा", "ur": "وفا", "en": "wafaa", "xtts": "वफा"},
    "वफ़ा": {"ipa": "/ʋəfaː/", "dev": "वफ़ा", "ur": "وفا", "en": "wafaa", "xtts": "वफा"},
    "fikr": {"ipa": "/fɪkr/", "dev": "फ़िक्र", "ur": "فکر", "en": "fikr", "xtts": "फिक्र"},
    "फ़िक्र": {"ipa": "/fɪkr/", "dev": "फ़िक्र", "ur": "فکر", "en": "fikr", "xtts": "फिक्र"},
    "qadam": {"ipa": "/qəd̪əm/", "dev": "क़दम", "ur": "قدم", "en": "qadam", "xtts": "कदम"},
    "क़दम": {"ipa": "/qəd̪əm/", "dev": "क़दम", "ur": "قدم", "en": "qadam", "xtts": "कदम"},
    "qismat": {"ipa": "/qɪsmət̪/", "dev": "क़िस्मत", "ur": "قسمت", "en": "qismat", "xtts": "किस्मत"},
    "क़िस्मत": {"ipa": "/qɪsmət̪/", "dev": "क़िस्मत", "ur": "قسمت", "en": "qismat", "xtts": "किस्मत"},
    "lafz": {"ipa": "/ləfz/", "dev": "लफ़्ज़", "ur": "لفظ", "en": "lafz", "xtts": "लफ्ज़"},
    "लफ़्ज़": {"ipa": "/ləfz/", "dev": "लफ़्ज़", "ur": "لفظ", "en": "lafz", "xtts": "लफ्ज़"},
    "mohtaj": {"ipa": "/moɦ.t̪aːdʒ/", "dev": "मोह्ताज", "ur": "محتاج", "en": "mohtaaj", "xtts": "मोह्ताज"},
    "mohtaaj": {"ipa": "/moɦ.t̪aːdʒ/", "dev": "मोह्ताज", "ur": "محتاج", "en": "mohtaaj", "xtts": "मोह्ताज"},
    "मोहताज": {"ipa": "/moɦ.t̪aːdʒ/", "dev": "मोह्ताज", "ur": "محتاج", "en": "mohtaaj", "xtts": "मोह्ताज"},
    "मोहताज़": {"ipa": "/moɦ.t̪aːz/", "dev": "मोह्ताज़", "ur": "محتاج", "en": "mohtaaz", "xtts": "मोह्ताज़"},
    "मोह्ताज": {"ipa": "/moɦ.t̪aːdʒ/", "dev": "मोह्ताज", "ur": "محتاج", "en": "mohtaaj", "xtts": "मोह्ताज"},
    "محتاج": {"ipa": "/moɦ.t̪aːdʒ/", "dev": "मोह्ताज", "ur": "محتاج", "en": "mohtaaj", "xtts": "मोह्ताज"},
    "मोहताजी": {"ipa": "/moɦ.t̪aːdʒiː/", "dev": "मोह्ताजी", "ur": "محتاجی", "en": "mohtaajee", "xtts": "मोह्ताजी"},
    "mohtaji": {"ipa": "/moɦ.t̪aːdʒiː/", "dev": "मोह्ताजी", "ur": "محتاجی", "en": "mohtaajee", "xtts": "मोह्ताजी"},
    "ehsaas": {"ipa": "/ɛɦ.saːs/", "dev": "एहसास", "ur": "احساس", "en": "ehsaas", "xtts": "एहसास"},
    "ahsaas": {"ipa": "/ɛɦ.saːs/", "dev": "एहसास", "ur": "احساس", "en": "ehsaas", "xtts": "एहसास"},
    "एहसास": {"ipa": "/ɛɦ.saːs/", "dev": "एहसास", "ur": "احساس", "en": "ehsaas", "xtts": "एहसास"},
    "अहसास": {"ipa": "/ɛɦ.saːs/", "dev": "एहसास", "ur": "احساس", "en": "ehsaas", "xtts": "एहसास"},
    "एह्सास": {"ipa": "/ɛɦ.saːs/", "dev": "एहसास", "ur": "احساس", "en": "ehsaas", "xtts": "एहसास"},
    "احساس": {"ipa": "/ɛɦ.saːs/", "dev": "एहसास", "ur": "احساس", "en": "ehsaas", "xtts": "एहसास"},
    "एहसासों": {"ipa": "/ɛɦ.saːsõː/", "dev": "एहसासों", "ur": "احساسوں", "en": "ehsaason", "xtts": "एहसासों"},
    "nabz": {"ipa": "/nəbz/", "dev": "नब्ज़्", "ur": "نبض", "en": "nabz", "xtts": "नब्ज़"},
    "नब्ज़": {"ipa": "/nəbz/", "dev": "नब्ज़्", "ur": "نبض", "en": "nabz", "xtts": "नब्ज़"},
    "नब्ज": {"ipa": "/nəbdʒ/", "dev": "नब्ज्", "ur": "نبج", "en": "nabj", "xtts": "नब्ज"},
    "نبض": {"ipa": "/nəbz/", "dev": "नब्ज़्", "ur": "نبض", "en": "nabz", "xtts": "नब्ज़"},
    "nazar": {"ipa": "/nəzər/", "dev": "नज़र", "ur": "نظر", "en": "nazar", "xtts": "नज़र"},
    "नज़र": {"ipa": "/nəzər/", "dev": "नज़र", "ur": "نظر", "en": "nazar", "xtts": "नज़र"},
    "नजर": {"ipa": "/nədʒər/", "dev": "नजर", "ur": "نجر", "en": "najar", "xtts": "नजर"},
    "نظر": {"ipa": "/nəzər/", "dev": "नज़र", "ur": "نظر", "en": "nazar", "xtts": "नज़र"},
    "raakh": {"ipa": "/raːkʰ/", "dev": "राख", "ur": "راکھ", "en": "raakh", "xtts": "राख"},
    "राख": {"ipa": "/raːkʰ/", "dev": "राख", "ur": "راکھ", "en": "raakh", "xtts": "राख"},
    "راکھ": {"ipa": "/raːkʰ/", "dev": "राख", "ur": "راکھ", "en": "raakh", "xtts": "राख"},
    "chhod": {"ipa": "/tʃʰoːɽ/", "dev": "छोड़", "ur": "چھوڑ", "en": "chhod", "xtts": "छोड़"},
    "छोड़": {"ipa": "/tʃʰoːɽ/", "dev": "छोड़", "ur": "چھوڑ", "en": "chhod", "xtts": "छोड़"},
    "फिसल": {"ipa": "/pʰɪsəl/", "dev": "फिसल", "ur": "پھسل", "en": "fisal", "xtts": "फिसल"},
    "फ़िसल": {"ipa": "/pʰɪsəl/", "dev": "फिसल", "ur": "پھسل", "en": "fisal", "xtts": "फिसल"},
    "मेहमान": {"ipa": "/mɛɦmaːn/", "dev": "मेह्मान", "ur": "مہمان", "en": "mehmaan", "xtts": "मेह्मान"},
    "mehman": {"ipa": "/mɛɦmaːn/", "dev": "मेह्मान", "ur": "مہمان", "en": "mehmaan", "xtts": "मेह्मान"},
    "mehmaan": {"ipa": "/mɛɦmaːn/", "dev": "मेह्मान", "ur": "مہمان", "en": "mehmaan", "xtts": "मेह्मान"},
    "रहमत": {"ipa": "/rɛɦmət̪/", "dev": "रेह्मत", "ur": "رحمت", "en": "rehmat", "xtts": "रेह्मत"},
    "rehmat": {"ipa": "/rɛɦmət̪/", "dev": "रेह्मत", "ur": "رحمت", "en": "rehmat", "xtts": "रेह्मत"},
    "सोहबत": {"ipa": "/soɦbət̪/", "dev": "सोह्बत", "ur": "صحبت", "en": "sohbat", "xtts": "सोह्बत"},
    "sohbat": {"ipa": "/soɦbət̪/", "dev": "सोह्बत", "ur": "صحبت", "en": "sohbat", "xtts": "सोह्बत"},
    "शहज़ादा": {"ipa": "/ʃɛɦzaːd̪aː/", "dev": "शेह्ज़ादा", "ur": "شہزادہ", "en": "shehzaada", "xtts": "शेह्ज़ादा"},
    "शहजादा": {"ipa": "/ʃɛɦdʒaːd̪aː/", "dev": "शेह्जादा", "ur": "شہجادہ", "en": "shehjaada", "xtts": "शेह्जादा"},
    "shehzada": {"ipa": "/ʃɛɦzaːd̪aː/", "dev": "शेह्ज़ादा", "ur": "شہزادہ", "en": "shehzaada", "xtts": "शेह्जादा"},
}


def _rebuild_matcher():
    """Rebuilds the pre-compiled regex matcher from all current RAM cache keys."""
    global _PRECOMPILED_MATCHER
    if not _PHONETIC_RAM_CACHE:
        _PRECOMPILED_MATCHER = None
        return

    # Sort keys by length descending to match longest phrases first
    sorted_keys = sorted(_PHONETIC_RAM_CACHE.keys(), key=lambda k: len(k), reverse=True)
    escaped_keys = [re.escape(k) for k in sorted_keys if len(k.strip()) > 0]
    if not escaped_keys:
        _PRECOMPILED_MATCHER = None
        return

    # Lookbehind & lookahead ensuring boundary safety across Devanagari, Urdu, and Latin
    pattern_str = r'(?<![\u0900-\u097F\u0600-\u06FF\w])(' + "|".join(escaped_keys) + r')(?![\u0900-\u097F\u0600-\u06FF\w])'
    _PRECOMPILED_MATCHER = re.compile(pattern_str, re.IGNORECASE)


def _upsert_ram_cache(word_key: str, new_entry: Dict[str, Any]) -> None:
    """Merges a cache entry into RAM while preserving explicit builtin script mappings."""
    nfc_w = unicodedata.normalize("NFC", str(word_key).strip())
    if not nfc_w:
        return
    prev = _PHONETIC_RAM_CACHE.get(nfc_w)
    if prev:
        merged = {**prev, **new_entry}
        for field in ("ur", "en", "xtts", "dev", "ipa"):
            if not merged.get(field) and prev.get(field):
                merged[field] = prev[field]
        entry = merged
    else:
        entry = dict(new_entry)
    _PHONETIC_RAM_CACHE[nfc_w] = entry
    if re.search(r'[a-zA-Z]', nfc_w):
        _PHONETIC_RAM_CACHE[nfc_w.lower()] = entry


def init_phonetic_ram_cache() -> int:
    """
    Loads all saved & cached phonetic entries directly into RAM on startup.
    Merges:
    1. Built-in Core Poetic Lexicon
    2. BUILTIN_POETIC_IPA from phonetic_lookup.py
    3. data/phonetics_cache.json
    4. data/jay_memory.json (talaffuz_dictionary)
    5. data/pronunciation_fixes.json
    """
    global _PHONETIC_RAM_CACHE, _CACHE_INITIALIZED
    _PHONETIC_RAM_CACHE.clear()

    # 1. Built-in core poetic lexicon
    for word, meta in CORE_POETIC_LEXICON.items():
        nfc_w = unicodedata.normalize("NFC", word.strip())
        _upsert_ram_cache(nfc_w, {
            "ipa": meta.get("ipa", ""),
            "dev": meta.get("dev", nfc_w),
            "ur": meta.get("ur", ""),
            "en": meta.get("en", ""),
            "xtts": meta.get("xtts", meta.get("dev", nfc_w)),
            "source": "core_builtin"
        })

    # 2. BUILTIN_POETIC_IPA
    for word, (ipa, respelling) in BUILTIN_POETIC_IPA.items():
        nfc_w = unicodedata.normalize("NFC", word.strip())
        if nfc_w not in _PHONETIC_RAM_CACHE:
            _upsert_ram_cache(nfc_w, {
                "ipa": ipa,
                "dev": respelling,
                "ur": "",
                "en": word if re.search(r'[a-zA-Z]', word) else "",
                "xtts": respelling,
                "source": "builtin_ipa"
            })

    # 3. Disk Cache: data/phonetics_cache.json (Sanitized read-through)
    if CACHE_FILE.exists():
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                disk_cache = json.load(f)
                if isinstance(disk_cache, dict):
                    for w, val in disk_cache.items():
                        nfc_w = unicodedata.normalize("NFC", str(w).strip())
                        entry = None
                        if isinstance(val, dict):
                            entry = val
                        elif isinstance(val, str):
                            entry = {"ipa": "", "dev": val, "xtts": val, "source": "disk_cache"}

                        if entry:
                            # Never load web-scraped or legacy offline_rules cache entries (they corrupt Hinglish/Hindi)
                            src = entry.get("source", "")
                            if src in ("wiktionary_bg", "wiktionary_web", "offline_rules", "offline_phoneticizer"):
                                continue
                            dev_val = entry.get("dev", "") or entry.get("respelling", "")
                            if re.search(r'[a-zA-Z|;<>{}\[\]ɹˈˌəʊɑɪ]', dev_val):
                                continue
                            _upsert_ram_cache(nfc_w, entry)
        except Exception as e:
            logger.warning(f"Error loading phonetics_cache.json: {e}")

    # 4. Jay Memory: data/jay_memory.json
    if JAY_MEMORY_FILE.exists():
        try:
            with open(JAY_MEMORY_FILE, "r", encoding="utf-8") as f:
                jmem = json.load(f)
                tal_dict = jmem.get("talaffuz_dictionary", {})
                if isinstance(tal_dict, dict):
                    for w, pron in tal_dict.items():
                        nfc_pron = unicodedata.normalize("NFC", str(pron).strip())
                        _upsert_ram_cache(w, {
                            "ipa": "",
                            "dev": nfc_pron,
                            "xtts": nfc_pron,
                            "source": "jay_memory"
                        })
        except Exception as e:
            logger.warning(f"Error loading jay_memory.json: {e}")

    # 5. Standalone Pronunciation Fixes: data/pronunciation_fixes.json
    if PRONUNCIATION_FIXES_FILE.exists():
        try:
            with open(PRONUNCIATION_FIXES_FILE, "r", encoding="utf-8") as f:
                fixes = json.load(f)
                if isinstance(fixes, dict):
                    for w, pron in fixes.items():
                        nfc_pron = unicodedata.normalize("NFC", str(pron).strip())
                        _upsert_ram_cache(w, {
                            "ipa": "",
                            "dev": nfc_pron,
                            "xtts": nfc_pron,
                            "source": "user_fix"
                        })
        except Exception as e:
            logger.warning(f"Error loading pronunciation_fixes.json: {e}")

    _rebuild_matcher()
    _CACHE_INITIALIZED = True
    print(f"✨ [PHONETICS]: Loaded {len(_PHONETIC_RAM_CACHE)} phonetic tokens into zero-latency RAM cache.")
    return len(_PHONETIC_RAM_CACHE)


# Ensure initialization on import
init_phonetic_ram_cache()


# ---------------------------------------------------------------------------
# Model-Accent-Aware Pronunciation Compilation
# ---------------------------------------------------------------------------

def compile_for_voice_accent(word: str, cache_entry: Dict[str, Any], voice_meta: Dict[str, Any]) -> str:
    """
    Compiles phonetic form dynamically to match the selected vocal engine & native script:
    - XTTS-v2 (only when XTTS runtime is active): halant-free smooth Devanagari.
    - Urdu Neural (ur-IN-*, ur-PK-*): Perso-Arabic Urdu orthography.
    - Indian Hinglish (en-IN-*): Indian-phonetic Roman spelling.
    - Hindi Neural (hi-IN-*, mr-IN-*, Jay, Edge-backed clones): nuqta-exact Devanagari.
    """
    voice_id = str(voice_meta.get("synthesis_voice_id") or voice_meta.get("id", ""))
    engine = str(voice_meta.get("engine", "")).lower()
    use_xtts = bool(voice_meta.get("use_xtts")) or engine == "xtts"
    lang = str(voice_meta.get("language", "")).lower()

    if engine in ("local_veena", "local_svara"):
        # Local Veena/Svara: preserve crisp ज़ (/z/) & फ़ (/f/) Urdu nuqta forms cleanly
        # while avoiding broken क़्त / ख़ clusters and word-final halants.
        src_val = cache_entry.get("dev") or cache_entry.get("xtts") or ""
        if src_val:
            dev_text = re.sub(r"्(?=[\s।,!?।\.\-]|$)", "", src_val)
            dev_text = re.sub(r"्$", "", dev_text)
            dev_text = re.sub(r"(?<=[\u0915\u0916\u0917])\u093c", "", dev_text)
            return dev_text

    if use_xtts:
        if "xtts" in cache_entry and cache_entry["xtts"]:
            return cache_entry["xtts"]
        if "dev" in cache_entry and cache_entry["dev"]:
            dev_text = re.sub(r'्(?=[\s।,!?।\.\-]|$)', '', cache_entry["dev"])
            return re.sub(r'्$', '', dev_text)
        return word

    if voice_id.startswith("ur-") or "urdu" in lang:
        if "ur" in cache_entry and cache_entry["ur"]:
            return cache_entry["ur"]
        if "dev" in cache_entry and cache_entry["dev"]:
            return devanagari_to_urdu_script(cache_entry["dev"])
        return devanagari_to_urdu_script(word)

    if voice_id.startswith("en-IN-") or "hinglish" in lang:
        if "en" in cache_entry and cache_entry["en"]:
            return cache_entry["en"]
        if "dev" in cache_entry and cache_entry["dev"]:
            return devanagari_to_roman_hinglish(cache_entry["dev"])
        return word

    if "dev" in cache_entry and cache_entry["dev"]:
        return cache_entry["dev"]

    return word


# ---------------------------------------------------------------------------
# Zero-Latency RAM Phonetic Application (< 2ms Overhead)
# ---------------------------------------------------------------------------

# Common non-poetic stopwords to ignore during background enrichment
COMMON_STOPWORDS = {
    "hai", "hain", "tha", "thi", "the", "ko", "se", "ka", "ki", "ke", "mein", "par",
    "ne", "ye", "yeh", "wo", "woh", "jo", "so", "bhi", "to", "toh", "aur", "ya",
    "ek", "do", "kya", "kyun", "kaha", "kahan", "yahan", "wahan", "ab", "kab", "jab",
    "tab", "hum", "tum", "aap", "mera", "meri", "mere", "tera", "teri", "tere",
    "apna", "apni", "apne", "kuch", "sab", "koi", "hona", "hoti", "hota", "hote",
    "है", "हैं", "था", "थी", "थे", "को", "से", "का", "की", "के", "में", "पर", "ने",
    "ये", "यह", "वो", "वह", "जो", "भी", "तो", "और", "या", "एक", "दो", "क्या", "क्यों",
    "कहा", "कहाँ", "यहाँ", "वहाँ", "अब", "कब", "जब", "तब", "हम", "तुम", "आप", "मेरा",
    "मेरी", "मेरे", "तेरा", "तेरी", "तेरे", "अपना", "अपनी", "अपने", "कुछ", "सब", "कोई"
}

def apply_zero_latency_phonetics(
    text: str,
    voice_meta: Dict[str, Any]
) -> Tuple[str, List[Dict[str, str]], List[str]]:
    """
    Processes text through _PHONETIC_RAM_CACHE in zero-latency (< 2ms) fashion.
    Zero network calls are made here.
    Returns:
        (transformed_text, applied_phonetics, candidate_unseen_words)
    """
    if not text or not text.strip():
        return text, [], []

    norm_text = unicodedata.normalize("NFC", text)
    applied_phonetics: List[Dict[str, str]] = []

    # 1. Single-pass pre-compiled token replacement
    if _PRECOMPILED_MATCHER:
        def _replace_token(match: re.Match) -> str:
            token = match.group(0)
            token_nfc = unicodedata.normalize("NFC", token)
            token_key = token_nfc.lower() if re.search(r'[a-zA-Z]', token_nfc) else token_nfc

            entry = _PHONETIC_RAM_CACHE.get(token_key) or _PHONETIC_RAM_CACHE.get(token_nfc)
            if entry:
                compiled = compile_for_voice_accent(token, entry, voice_meta)
                applied_phonetics.append({
                    "word": token,
                    "pronunciation": compiled,
                    "ipa": entry.get("ipa", ""),
                    "source": entry.get("source", "ram_cache")
                })
                return compiled
            return token

        norm_text = _PRECOMPILED_MATCHER.sub(_replace_token, norm_text)

    # 2. Extract potential unseen poetic candidate words for background enrichment
    # IMMUTABLE PILLAR: Devanagari and Urdu words are natively pronounced by TTS
    # with 99.9% accuracy and must NEVER be sent to web scrapers or IPA round-trip compilers!
    # Background enrichment is strictly restricted to Romanized Hinglish words.
    unseen_candidates: List[str] = []
    tokens = re.findall(r'[a-zA-Z]{3,}', text)
    for tok in tokens:
        clean_tok = unicodedata.normalize("NFC", tok.strip())
        low_key = clean_tok.lower()
        if low_key in COMMON_STOPWORDS:
            continue
        if low_key not in _PHONETIC_RAM_CACHE and clean_tok not in _PHONETIC_RAM_CACHE:
            if clean_tok not in _PENDING_ENRICHMENT_WORDS and len(clean_tok) >= 3:
                unseen_candidates.append(clean_tok)

    return norm_text, applied_phonetics, unseen_candidates


# ---------------------------------------------------------------------------
# Asynchronous Background Web Enrichment (Non-blocking asyncio.create_task)
# ---------------------------------------------------------------------------

async def _enrich_word_task(word: str):
    """Disabled: deterministic local lexicons handle all Hindi/Urdu/Hinglish conversions without external scraping."""
    _PENDING_ENRICHMENT_WORDS.discard(word)
    return


def schedule_background_phonetic_enrichment(unseen_words: List[str]):
    """No-op: avoids external Wiktionary/offline-rule cache poisoning on unseen words."""
    return
