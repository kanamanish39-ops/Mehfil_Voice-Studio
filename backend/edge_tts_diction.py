"""
Edge-TTS Only — Hindi Ghazal Diction, 4-Language Locale Routing & Contract Sanitizer
==================================================================================
Applies strictly on the `edge-tts` (`>=7.4.2`) synthesis path across:
  1. Hindi (`hi-IN-*`): ghazal-grade auto-nuqta restoration, Hindustani अह->एह glide,
     full Izafat (-ए-) & Wao-e-Atf (-ओ-) gliding, soft Noon-e-Ghunna (ँ), neutral-safe
     Urdu sakin clusters (NO artificial halants on native Hindi words like रचना/धड़कन),
     and Unicode NFC + precomposed nuqta normalization.
  2. Urdu (`ur-PK-*` / `ur-IN-*`): preserves verified aerab & zer-e-izafat, converts
     stray Devanagari/Hinglish to Urdu script, enforces Urdu punctuation (،, ۔, ؟), 0 Devanagari.
  3. English / Hinglish (`en-IN-*` / `en-*`): protects exact `dict/en/` English words
     (e.g. pronunciation, rhythm, chaos, solitude) from Hinglish hijacking, maps Hinglish
     words to clean phonetic Latin, and guarantees 0 Devanagari / 0 Perso-Arabic.
  4. Final contract sanitizer right before `edge_tts.Communicate(...)`:
     - ZERO XML/SSML tags
     - ZERO IPA symbols
     - <= 1 hyphen per token
     - ZERO cross-script bleed for target `edge-tts` voice locale

Never imported at heavy ML cold-start cost (`COLD_START_HEAVY` remains `False`).
Never touches Google Chirp 3: HD, Microsoft Azure AI Speech F0, Cartesia, or locked JSON.
"""

from __future__ import annotations

import html
import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from backend.hindustani_vocab_normalizer import normalize_numbers_and_symbols
from backend.pronunciation_engine import (
    INDIC_WORD_CHAR_CLASS,
    PROTECTED_NUQTA_HOMOGRAPHS,
    apply_explicit_overrides_locked,
    encode_pua_placeholder,
    is_chirp_safe_orthography,
    load_mehfil_edge_lexicon,
    normalize_dashes_for_matching,
    normalize_indic_nfc,
    normalize_poem_overrides,
    unwrap_pua_placeholders,
)
from backend.services.phonetic_guard import (
    HOMOGRAPH_MINIMAL_PAIR_IPA,
    PROTECTED_PLAIN_HOMOGRAPHS,
    normalize_devanagari_for_tts,
    sanitize_engine_ipa,
    smooth_izafat_for_tts,
)

EDGE_TTS_DICTION_VERSION = "edge_ghazal_v5"

_DEV_BLOCK_RE = re.compile(r"[\u0900-\u097F]")
_URDU_BLOCK_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
_LATIN_WORD_RE = re.compile(r"[A-Za-z]+")

_PRECOMPOSED_NUQTA_TRANS = str.maketrans({
    "\u0958": "\u0915\u093c",  # क़
    "\u0959": "\u0916\u093c",  # ख़
    "\u095a": "\u0917\u093c",  # ग़
    "\u095b": "\u091c\u093c",  # ज़
    "\u095c": "\u0921\u093c",  # ड़
    "\u095d": "\u0922\u093c",  # ढ़
    "\u095e": "\u092b\u093c",  # फ़
    "\u095f": "\u092f\u093c",  # य़
})

_XML_TAG_RE = re.compile(r"<[^>]{1,300}>")
_IPA_GLYPH_CLASS = (
    r"\u0250-\u02AF\u02B0-\u02FF"
    r"ːˈˌ̪̯̩̃͡ʔʕʃʒɣŋʈɖɾɲɛɔæɪʊəɑɡ"
)
_IPA_GLYPH_RE = re.compile(f"[{_IPA_GLYPH_CLASS}]")
_IPA_WRAPPED_RE = re.compile(
    rf"(?:/[^/\s]{{1,48}}/|\[[^\]\s]{{1,48}}\])"
)

_DEV_PRE = rf"(?<![{INDIC_WORD_CHAR_CLASS}])"
_DEV_SUF = rf"(?![{INDIC_WORD_CHAR_CLASS}])"


def _hi_word(pat: str, repl: str) -> Tuple[re.Pattern, str]:
    return re.compile(f"{_DEV_PRE}(?:{pat}){_DEV_SUF}"), repl


def normalize_devanagari_nfc(text: str) -> str:
    """
    Canonicalizes Devanagari to Unicode NFC, removes invisible format junk (keeping ZWJ/ZWNJ),
    repairs reversed vowel-nuqta order, and decomposes legacy precomposed U+0958..U+095F nuqtas.
    """
    return normalize_devanagari_for_tts(text or "")


# ---------------------------------------------------------------------------
# English vs. Hinglish Protection Sets
# ---------------------------------------------------------------------------
# Hinglish & Urdu poetic words that must NEVER be treated as protected English
_CORE_HINGLISH_SET = {
    "khamoshi", "khamosh", "khamoshiyan", "khamoshiyaan", "waqt", "vakt", "ishq",
    "mehfil", "mehfile", "mehfilon", "ghuroor", "guroor", "gham", "gam", "ghazal",
    "gazal", "nazar", "nazrein", "nazron", "zindagi", "zindgi", "jindagi", "zamana",
    "zamaana", "zamane", "zamaane", "intezaar", "intezar", "dastoor", "dastur",
    "jazbaat", "jazbat", "dafan", "dafn", "khuda", "khud", "khudi", "khushi",
    "khush", "qarz", "karz", "marz", "arz", "arzi", "shakhs", "furqat", "fursat",
    "farq", "fark", "wafa", "bewafa", "shab", "roz", "roze", "bayan", "bayaan",
    "aasmaan", "aasman", "kaarwaan", "karwan", "daastaan", "dastaan", "zubaan",
    "zuban", "jubaan", "tanhai", "tanhaiyan", "tanhaiyaan", "tanha", "zakhm",
    "zakhmo", "zakhm", "lafz", "lafzon", "alfaaz", "alfaz", "nazm", "bazm",
    "dard", "dil", "dilon", "sada", "sadaa", "yaar", "sukhan", "sukoon", "sukun",
    "shayar", "shayari", "shairi", "jahan", "jahaan", "kahan", "kahaan", "yahan",
    "yahaan", "wahan", "wahaan", "sahar", "sehar", "zahar", "zeher", "qahar",
    "kahar", "rehbar", "rahbar", "rehmat", "rahmat", "mehboob", "mahboob",
    "mehmaan", "mehman", "mehtab", "mahtab", "mehsoos", "mahsoos", "mehak",
    "mahak", "behtar", "bahtar", "tehreer", "tahrir", "tehzeeb", "tahzeeb",
    "meherban", "meharban", "ulfat", "ulfaat", "shafqat", "qismat", "kismet",
    "qadam", "qasam", "qayamat", "qayaamat", "kayamat", "kayaamat",
    "haq", "haqeeqat", "fareb", "faasle", "faisla",
    "saza", "sazaa", "sazaayein", "sazayein", "saja", "sajaa", "sajaayein", "sajayein",
    "zamane", "kahani", "afsana", "afsaana", "mulaqat", "mulaqaat",
    "shikayat", "riwayat", "nazakat", "shahadat", "dastaan", "qissa", "kissa",
    "yaqeen", "haveli", "aahista", "sawan", "sahil", "masoom", "toofan", "kagaz", "kalam",
    "mohabbat", "muhabbat", "raaz", "khwab", "khwaab", "khayal", "khayaal",
    "nigah", "nigahein", "muskaan", "muskan", "sargoshi", "dhadkan", "rooh",
    "aankhon", "aankhen", "aankh", "saansein", "chand", "chaand", "shaam",
    "subah", "raat", "din", "pal", "lamha", "lamhe", "waada", "wada", "chehra",
    "zulf", "zulfein", "hum", "tum", "main", "mai", "meri", "mere", "mera",
    "teri", "tere", "tera", "hai", "hain", "hoon", "nahi", "nahin", "naheen",
    "aur", "magar", "lekin", "par", "phir", "abhi", "kya", "kyu", "kyun", "kab",
    "jab", "tab", "sab", "ab", "bas", "har", "kar", "ke", "ki", "ka", "ko",
    "se", "me", "mein", "pe", "ne", "bhi", "to", "tak", "woh", "yeh", "jo",
    "si", "sa", "ek", "koi", "jaise", "kaise", "waise", "kuch", "kuchh", "aaj",
    "kal", "duaa", "dua", "khuli", "khula", "khule", "khul", "khila", "khili",
    "khulega", "jigar", "zaroor", "zaroorat", "zaroori", "darde", "darde-dil",
    "shabe-gham", "mehfile-shab", "maikhana", "maqam", "tareef", "beqarar",
    "wazood", "wajood",
}

# Built-in exact English vocabulary (guaranteed 0-ms offline + online protection)
_ENGLISH_PROTECTED_WORDS = {
    "pronunciation", "rhythm", "chaos", "solitude", "production", "poetry",
    "poetic", "poem", "poems", "verse", "verses", "story", "stories", "silence",
    "melancholy", "serenade", "nostalgia", "sorrow", "memory", "memories",
    "shadow", "shadows", "echo", "echoes", "whisper", "whispers", "emotion",
    "emotions", "emotional", "destiny", "eternity", "forever", "alone",
    "loneliness", "midnight", "moonlight", "twilight", "starlight", "darkness",
    "stillness", "tranquility", "calmness", "heartbreak", "heartbeat", "passion",
    "devotion", "affection", "symphony", "melody", "harmony", "cadence", "tempo",
    "pitch", "voice", "voices", "sound", "music", "words", "language", "english",
    "hindi", "urdu", "hinglish", "syllable", "syllables", "phonetic", "accent",
    "beautiful", "gentle", "quiet", "peaceful", "deep", "soul", "heart", "love",
    "life", "time", "night", "moon", "dream", "dreams", "tears", "pain", "light",
    "dark", "world", "mind", "peace", "breathe", "breath", "moment", "moments",
    "winter", "autumn", "summer", "spring", "rain", "wind", "ocean", "sky",
    "stars", "river", "flower", "garden", "mirror", "window", "distance",
    "truth", "magic", "spirit", "memory", "wonder", "grace", "sorrow", "joy",
    "hope", "faith", "remember", "forget", "sleep", "awake", "wait", "waiting",
    "lost", "found", "free", "broken", "spoken", "unspoken", "written",
    "never", "always", "sometimes", "perhaps", "maybe", "because", "although",
    "though", "while", "until", "since", "between", "through", "without",
    "within", "around", "about", "after", "before", "above", "below", "against",
    "during", "among", "beside", "beyond", "every", "everything", "nothing",
    "anything", "something", "someone", "everyone", "nobody", "somebody",
    "the", "and", "for", "with", "from", "this", "that", "these", "those",
    "your", "you", "they", "their", "them", "were", "was", "are", "have",
    "has", "had", "been", "being", "will", "would", "could", "should", "can",
    "must", "might", "only", "very", "much", "more", "most", "such", "into",
    "over", "under", "what", "when", "where", "which", "who", "whom", "whose",
    "why", "how", "studio", "mehfil",
} - _CORE_HINGLISH_SET

_ENGLISH_SUFFIX_RE = re.compile(
    r"^(?:[a-z]*(?:tion|sion|ment|ness|ious|eous|tude|logy|graphy|thm|ph[aeiou]|qu[aeiou]|ough|ould)[a-z]*)$"
)


def is_protected_english_word(token: str) -> bool:
    """
    Returns True ONLY for verified English words (built-in English lexicon,
    English morphological shapes, or exact cached/R2 `dict/en/` hit) that must
    NEVER be hijacked by Hinglish transliteration. Known Hinglish words always return False.
    """
    tok = re.sub(r"^[^A-Za-z]+|[^A-Za-z]+$", "", str(token or "").strip())
    if not tok or not tok.isascii() or not tok.isalpha():
        return False
    low = tok.lower()
    if low in _CORE_HINGLISH_SET:
        return False
    if low in _ENGLISH_PROTECTED_WORDS:
        return True
    if len(low) >= 5 and _ENGLISH_SUFFIX_RE.match(low):
        return True

    # Zero-network check against warm R2 `dict/en/` shards ONLY if R2 is configured
    if len(low) >= 4:
        try:
            from backend.services.r2_storage import is_r2_configured
            if is_r2_configured():
                from backend.services.rewrite_dictionary import _lookup_tier1_r2
                from backend.services.dict_sharding import normalize_lookup_key

                cands, _ = _lookup_tier1_r2(low, "en", requested_script="en")
                for c in cands:
                    if str(c.get("lang") or "") == "en" and normalize_lookup_key(c.get("display_word") or "", "en") == low:
                        return True
        except Exception:
            pass
    return False


# ---------------------------------------------------------------------------
# Hindi Ghazal Diction Rules (`edge-tts` `hi-IN-*` ONLY)
# ---------------------------------------------------------------------------
# Remove artificial halants injected elsewhere so neural hi-IN flows smoothly
_CLEAN_UPSTREAM_HALANTS: Tuple[Tuple[re.Pattern, str], ...] = (
    _hi_word("वक़्त्", "वक़्त"),
    _hi_word("नब्ज़्", "नब्ज़"),
    _hi_word("नब्ज्", "नब्ज"),
    _hi_word("अक्सर्", "अक्सर"),
    _hi_word("हुस्न्", "हुस्न"),
    _hi_word("अम्न्", "अम्न"),
    _hi_word("क़द्र्", "क़द्र"),
    _hi_word("दफ़्न्", "दफ़्न"),
    _hi_word("रेह्मत", "रेहमत"),
    _hi_word("रह्मत्|रेह्मत्", "रेहमत"),
    _hi_word("बेह्तर", "बेहतर"),
    _hi_word("मेह्मान", "मेहमान"),
    _hi_word("तेह्ज़ीब", "तेहज़ीब"),
    _hi_word("सोह्बत", "सोहबत"),
    _hi_word("शेह्ज़ादा", "शेहज़ादा"),
    _hi_word("मेह्फिल|मेह्फ़िल", "मेहफ़िल"),
    _hi_word("मेह्फिलें|मेह्फ़िलें", "मेहफ़िलें"),
    _hi_word("मेह्फिलों|मेह्फ़िलों", "मेहफ़िलों"),
    _hi_word("मेह्रबान", "मेहरबान"),
    _hi_word("मोह्ताज", "मोहताज"),
    _hi_word("मोह्ताजी", "मोहताजी"),
)

# High-frequency ghazal auto-nuqta restoration (excludes hard-J Hindi words like राज, सजा, जमाना)
_EDGE_HI_NUQTA_RULES: Tuple[Tuple[re.Pattern, str], ...] = (
    _hi_word("जिंदगी|जिन्दगी|ज़िन्दगी", "ज़िंदगी"),
    _hi_word("खामोशी", "ख़ामोशी"),
    _hi_word("खामोश", "ख़ामोश"),
    _hi_word("खामोशियां|ख़ामोशियां", "ख़ामोशियाँ"),
    _hi_word("खामोशियों", "ख़ामोशियों"),
    _hi_word("गुरूर", "ग़ुरूर"),
    _hi_word("गम", "ग़म"),
    _hi_word("गमो", "ग़मो"),
    _hi_word("गमों", "ग़मों"),
    _hi_word("नजर", "नज़र"),
    _hi_word("नजरें", "नज़रें"),
    _hi_word("नजरों", "नज़रों"),
    _hi_word("वक्त", "वक़्त"),
    _hi_word("इश्क", "इश्क़"),
    _hi_word("फर्क|फ़र्क|फर्क़", "फ़र्क़"),
    _hi_word("खुदा", "ख़ुदा"),
    _hi_word("खुद", "ख़ुद"),
    _hi_word("खुदी", "ख़ुदी"),
    _hi_word("खुशी", "ख़ुशी"),
    _hi_word("खुशियां", "ख़ुशियाँ"),
    _hi_word("खुश", "ख़ुश"),
    _hi_word("कर्ज|क़र्ज|कर्ज़", "क़र्ज़"),
    _hi_word("कर्जें|कर्ज़ें|क़र्जें", "क़र्ज़ें"),
    _hi_word("कर्जों|कर्ज़ों|क़र्जों", "क़र्ज़ों"),
    _hi_word("मर्ज|मर्ज़", "मर्ज़"),
    _hi_word("मर्जें|मर्ज़ें", "मर्ज़ें"),
    _hi_word("अर्ज|अर्ज़", "अर्ज़"),
    _hi_word("शख्स", "शख़्स"),
    _hi_word("शख्सियत", "शख़्सियत"),
    _hi_word("फुर्कत|फ़ुर्कत|फुर्क़त", "फ़ुर्क़त"),
    _hi_word("महफिल", "महफ़िल"),
    _hi_word("महफिलें", "महफ़िलें"),
    _hi_word("महफिलों", "महफ़िलों"),
    _hi_word("महफिले", "महफ़िले"),
    _hi_word("फुरसत", "फ़ुर्सत"),
    _hi_word("फना", "फ़ना"),
    _hi_word("फासले", "फ़ासले"),
    _hi_word("फासला", "फ़ासला"),
    _hi_word("फैसला", "फ़ैसला"),
    _hi_word("फरेब", "फ़रेब"),
    _hi_word("वफा", "वफ़ा"),
    _hi_word("बेवफा", "बेवफ़ा"),
    _hi_word("बेवफाई", "बेवफ़ाई"),
    _hi_word("उल्फत", "उल्फ़त"),
    _hi_word("जुबां|जुबाँ", "ज़ुबाँ"),
    _hi_word("जुबान", "ज़ुबान"),
    _hi_word("जुल्फ", "ज़ुल्फ़"),
    _hi_word("जुल्फें", "ज़ुल्फ़ें"),
    _hi_word("जुल्फ़", "ज़ुल्फ़"),
    _hi_word("जुल्फ़ें", "ज़ुल्फ़ें"),
    _hi_word("ख्वाब", "ख़्वाब"),
    _hi_word("ख्वाबों", "ख़्वाबों"),
    _hi_word("ख्वाहिश", "ख़्वाहिश"),
    _hi_word("ख्वाहिशें", "ख़्वाहिशें"),
    _hi_word("खयाल|ख्याल", "ख़याल"),
    _hi_word("खयालों|ख्यालों", "ख़यालों"),
    _hi_word("खत", "ख़त"),
    _hi_word("खता", "ख़ता"),
    _hi_word("खाक", "ख़ाक"),
    _hi_word("खास", "ख़ास"),
    _hi_word("खबर", "ख़बर"),
    _hi_word("खूब", "ख़ूब"),
    _hi_word("खूबसूरत", "ख़ूबसूरत"),
    _hi_word("तल्ख", "तल्ख़"),
    _hi_word("रुख", "रुख़"),
    _hi_word("सुखन", "सुख़न"),
    _hi_word("गजल|ग़जल", "ग़ज़ल"),
    _hi_word("गजलें|ग़जलें", "ग़ज़लें"),
    _hi_word("गैर", "ग़ैर"),
    _hi_word("गलत", "ग़लत"),
    _hi_word("गरीब", "ग़रीब"),
    _hi_word("गालिब", "ग़ालिब"),
    _hi_word("इंतजार|इन्तजार", "इंतज़ार"),
    _hi_word("मुन्तजिर|मुन्तज़िर|मुंतजिर", "मुंतज़िर"),
    _hi_word("जरूर", "ज़रूर"),
    _hi_word("जरूरत|जरुरत", "ज़रूरत"),
    _hi_word("जरूरी|जरुरी", "ज़रूरी"),
    _hi_word("फिक्र", "फ़िक्र"),
    _hi_word("फर्ज", "फ़र्ज़"),
    _hi_word("अफसोस", "अफ़सोस"),
    _hi_word("अफसाना", "अफ़साना"),
    _hi_word("काफिर", "काफ़िर"),
    _hi_word("मुसाफिर", "मुसाफ़िर"),
    _hi_word("सफर", "सफ़र"),
    _hi_word("आफत", "आफ़त"),
    _hi_word("तारीफ", "तारीफ़"),
    _hi_word("तरफ", "तरफ़"),
    _hi_word("साफ", "साफ़"),
    _hi_word("माफ", "माफ़"),
    _hi_word("शफक|शफ़क|शफक़", "शफ़क़"),
    _hi_word("तकदीर", "तक़दीर"),
    _hi_word("किस्मत", "क़िस्मत"),
    _hi_word("करीब", "क़रीब"),
    _hi_word("कदम", "क़दम"),
    _hi_word("कसम", "क़सम"),
    _hi_word("कयामत", "क़यामत"),
    _hi_word("हक", "हक़"),
    _hi_word("हकीकत|हक़ीकत|हकीक़त", "हक़ीक़त"),
    _hi_word("मौका", "मौक़ा"),
    _hi_word("शौक", "शौक़"),
    _hi_word("आशिक", "आशिक़"),
    _hi_word("सिर्फ", "सिर्फ़"),
    _hi_word("कदर", "क़द्र"),
    _hi_word("जिक्र", "ज़िक्र"),
    _hi_word("नब्ज", "नब्ज़"),
    _hi_word("अल्फाज|अल्फाज़", "अल्फ़ाज़"),
    _hi_word("आवाज", "आवाज़"),
    _hi_word("अंदाज", "अंदाज़"),
    _hi_word("आजाद", "आज़ाद"),
    _hi_word("आजादी", "आज़ादी"),
    _hi_word("तहजीब", "तहज़ीब"),
    _hi_word("हजार", "हज़ार"),
    _hi_word("हजारों", "हज़ारों"),
    _hi_word("रोज", "रोज़"),
)

# Mis-typed epenthetic-vowel Urdu sakin clusters ONLY (native Hindi untouched)
_EDGE_HI_SAKIN_RULES: Tuple[Tuple[re.Pattern, str], ...] = (
    _hi_word("जखम|ज़खम|जख्म|जख़्म", "ज़ख़्म"),
    _hi_word("जखमों|ज़खमों|जख्मों", "ज़ख़्मों"),
    _hi_word("लफज|लफ़ज|लफ्ज|लफ़्ज|लफ्ज़", "लफ़्ज़"),
    _hi_word("लफजों|लफ़जों|लफ्जों|लफ़्जों|लफ्ज़ों", "लफ़्ज़ों"),
    _hi_word("नजम|नज़म|नज्म", "नज़्म"),
    _hi_word("नजमों|नज़मों|नज्मों", "नज़्मों"),
    _hi_word("बजम|बज़म|बज्म", "बज़्म"),
    _hi_word("बजमों|बज़मों|बज्मों", "बज़्मों"),
)

# Soft Hindustani अह -> एह glide (Natural ghazal diction, no stiff Sanskritic 'a-ha')
_EDGE_HI_AH_TO_EH_RULES: Tuple[Tuple[re.Pattern, str], ...] = (
    _hi_word("महफ़िल|महफिल", "मेहफ़िल"),
    _hi_word("महफ़िलें|महफिलें", "मेहफ़िलें"),
    _hi_word("महफ़िलों|महफिलों", "मेहफ़िलों"),
    _hi_word("महफ़िले|महफिले", "मेहफ़िले"),
    _hi_word("महसूस", "मेहसूस"),
    _hi_word("महबूब", "मेहबूब"),
    _hi_word("महबूबा", "मेहबूबा"),
    _hi_word("महबूबों", "मेहबूबों"),
    _hi_word("महताब", "मेहताब"),
    _hi_word("महक", "मेहक"),
    _hi_word("महकी", "मेहकी"),
    _hi_word("महके", "मेहके"),
    _hi_word("महका", "मेहका"),
    _hi_word("महकना", "मेहकना"),
    _hi_word("महकती", "मेहकती"),
    _hi_word("महकते", "मेहकते"),
    _hi_word("महकता", "मेहकता"),
    _hi_word("रहमत", "रेहमत"),
    _hi_word("रहमतें", "रेहमतें"),
    _hi_word("रहमतों", "रेहमतों"),
    _hi_word("रहबर", "रेहबर"),
    _hi_word("रहबरी", "रेहबरी"),
    _hi_word("बहतर", "बेहतर"),
    _hi_word("बहतरीन", "बेहतरीन"),
    _hi_word("शहर", "शेहर"),
    _hi_word("शहरों", "शेहरों"),
    _hi_word("ज़हर|जहर", "ज़ेहर"),
    _hi_word("ज़हरीला|जहरीला", "ज़ेहरीला"),
    _hi_word("क़हर|कहर", "क़ेहर"),
    _hi_word("सहर", "सेहर"),
    _hi_word("तहरीर", "तेहरीर"),
    _hi_word("तहरीरें", "तेहरीरें"),
    _hi_word("तहरीरों", "तेहरीरों"),
    _hi_word("महमान|मेहमान", "मेहमान"),
    _hi_word("महमानों|मेहमानों", "मेहमानों"),
    _hi_word("महरबान", "मेहरबान"),
    _hi_word("महरबाँ|महरबां|मेहरबां", "मेहरबाँ"),
    _hi_word("अहसास", "एहसास"),
    _hi_word("अहसासों", "एहसासों"),
    _hi_word("शहज़ादा", "शेहज़ादा"),
    _hi_word("शहजादा", "शेहजादा"),
)

# Soft Noon-e-Ghunna (ँ) restoration on ghazal words & feminine plurals (-ियाँ)
_EDGE_HI_NOON_GHUNNA_RULES: Tuple[Tuple[re.Pattern, str], ...] = (
    _hi_word("जहां", "जहाँ"),
    _hi_word("कहां", "कहाँ"),
    _hi_word("यहां", "यहाँ"),
    _hi_word("वहां", "वहाँ"),
    _hi_word("बयां", "बयाँ"),
    _hi_word("आसमां", "आसमाँ"),
    _hi_word("कारवां", "कारवाँ"),
    _hi_word("दास्तां", "दास्ताँ"),
    _hi_word("ज़ुबां|जुबां", "ज़ुबाँ"),
    _hi_word("ख़ामोशियां|खामोशियां", "ख़ामोशियाँ"),
    _hi_word("तन्हाइयां", "तन्हाइयाँ"),
    _hi_word("निहां", "निहाँ"),
    _hi_word("धुआं", "धुआँ"),
    _hi_word("रोवां", "रोवाँ"),
    _hi_word("जवां", "जवाँ"),
    _hi_word("रवां", "रवाँ"),
    _hi_word("समां", "समाँ"),
    _hi_word("निशां", "निशाँ"),
    _hi_word("दरमियां", "दरमियाँ"),
    _hi_word("गुलसितां", "गुलसिताँ"),
    _hi_word("कहकशां", "कहकशाँ"),
    _hi_word("दुनियां", "दुनियाँ"),
    _hi_word("आंखे|आंखें", "आँखें"),
    _hi_word("आंखो|आंखों", "आँखों"),
    _hi_word("आंख", "आँख"),
    _hi_word("सांसे|सांसें", "साँसें"),
    _hi_word("सांसो|सांसों", "साँसों"),
    _hi_word("चांद", "चाँद"),
    _hi_word("यादे", "यादें"),
    _hi_word("बाते", "बातें"),
    _hi_word("राते", "रातें"),
    _hi_word("हूँ|हुँ", "हूँ"),
)
_HI_FEM_PLURAL_GHUNNA_RE = re.compile(rf"([\u0905-\u0939\u093c][\u093f\u0907]?य\u093e)\u0902{_DEV_SUF}")
_HI_FEM_VOWEL_GHUNNA_RE = re.compile(rf"([\u0907][\u092f][\u093e])\u0902{_DEV_SUF}")

# Izafat (-ए-) & Wao-e-Atf (-ओ-) compound gliding
_RE_IZAFAT_RAAZ_EDGE = re.compile(rf"{_DEV_PRE}राज(?=\s*[-–—]+\s*ए\s*[-–—]+)")
_RE_WAO_CONSONANT = re.compile(
    r"([\u0915-\u0939](?:\u093c)?)\u094d?\s*[-–—]+\s*ओ\s*[-–—]+\s*([^\s,।॥?!…۔،؛؟]+)"
)
_RE_WAO_VOWEL = re.compile(
    r"([\u093e-\u094c\u0905-\u0914][\u0901\u0902]?)\s*[-–—]+\s*ओ\s*[-–—]+\s*([^\s,।॥?!…۔،؛؟]+)"
)
_RE_IZAFAT_VOWEL = re.compile(
    r"([\u093e\u093f\u0940\u0941\u0942\u0947\u0948\u094b\u094c\u0905-\u0914][\u0901\u0902]?)\s*[-–—]+\s*ए\s*[-–—]+\s*([^\s,।॥?!…۔،؛؟]+)"
)
_RE_IZAFAT_CONSONANT = re.compile(
    r"([\u0915-\u0939](?:\u093c)?)\u094d?\s*[-–—]+\s*ए\s*[-–—]+\s*([^\s,।॥?!…۔،؛؟]+)"
)


def _shield_terms(text: str, terms: List[str], tag: str = "\uE0D0") -> Tuple[str, List[Tuple[str, str]]]:
    shields: List[Tuple[str, str]] = []
    if not text or not terms:
        return text, shields
    uniq = sorted({normalize_indic_nfc(str(t).strip()) for t in terms if str(t or "").strip()}, key=len, reverse=True)
    out = text
    for term in uniq:
        pat = re.compile(f"{_DEV_PRE}{re.escape(term)}{_DEV_SUF}")
        if pat.search(out):
            ph = encode_pua_placeholder(len(shields), start_tag=tag, end_tag="\uE0D1")
            shields.append((ph, term))
            out = pat.sub(lambda _m, s=ph: s, out)
    return out, shields


def _unshield_terms(text: str, shields: List[Tuple[str, str]]) -> str:
    out = text
    for ph, orig in shields:
        out = out.replace(ph, orig)
    return out


_HINDI_SANSKRIT_ALLOWLIST: Tuple[str, ...] = (
    "महान", "महिला", "महिलाएँ", "महिलाओं", "कहानी", "कहानियाँ", "कहानियों",
    "बहाना", "बहाने", "महादेव", "ग्रहण", "दहन", "वहन", "सहज", "सहन",
    "बहुत", "नहीं", "कहाँ", "जहाँ", "यहाँ", "वहाँ", "सहयोग", "महत्व", "सहमत",
    "रचना", "धड़कन", "प्रेम", "सत्य", "कृष्ण", "स्वप्न", "शब्द", "मित्र", "उत्सव",
)


def apply_hindi_ghazal_diction_layer(
    text: str,
    *,
    protected_terms: Optional[List[str]] = None,
) -> str:
    """
    Upgrades Devanagari ghazal text strictly for `edge-tts` `hi-IN-*` synthesis.
    Protects native Hindi/Sanskrit allowlist & Sanskrit conjuncts automatically.
    Never mutates visible text, Chirp 3, Azure F0, or shared `reader_accent` lexicons.
    """
    if not text or not text.strip():
        return text

    # Disambiguate राज-ए-... -> राज़-ए-... BEFORE shielding standalone homographs
    norm = normalize_devanagari_nfc(unicodedata.normalize("NFC", text))
    norm = _RE_IZAFAT_RAAZ_EDGE.sub("राज़", norm)

    allow_terms = list(protected_terms or []) + list(_HINDI_SANSKRIT_ALLOWLIST) + list(PROTECTED_PLAIN_HOMOGRAPHS)
    norm, shields = _shield_terms(norm, allow_terms, tag="\uE0D0")
    norm = normalize_devanagari_nfc(norm)

    # 1. Remove stiff artificial halants from earlier steps on neutral Hindi words
    for pat, repl in _CLEAN_UPSTREAM_HALANTS:
        norm = pat.sub(repl, norm)

    # 2. Auto-nuqta ghazal lexicon (standalone protected homographs already shielded)
    for pat, repl in _EDGE_HI_NUQTA_RULES:
        norm = pat.sub(repl, norm)

    # 3. Neutral-safe Urdu sakin clusters (only mistyped epenthetic clusters)
    for pat, repl in _EDGE_HI_SAKIN_RULES:
        norm = pat.sub(repl, norm)

    # 4. Izafat (-ए-) & Wao-e-Atf (-ओ-) gliding (chained compounds supported)
    for _ in range(3):
        prev = norm
        norm = _RE_WAO_CONSONANT.sub(r"\1ो \2", norm)
        norm = _RE_WAO_VOWEL.sub(r"\1ओ \2", norm)
        norm = _RE_IZAFAT_VOWEL.sub(r"\1ये \2", norm)
        norm = _RE_IZAFAT_CONSONANT.sub(r"\1े \2", norm)
        if norm == prev:
            break

    # 5. Soft Hindustani अह -> एह glide
    for pat, repl in _EDGE_HI_AH_TO_EH_RULES:
        norm = pat.sub(repl, norm)

    # 6. Soft Noon-e-Ghunna (ँ) restoration
    for pat, repl in _EDGE_HI_NOON_GHUNNA_RULES:
        norm = pat.sub(repl, norm)
    norm = _HI_FEM_PLURAL_GHUNNA_RE.sub(r"\1ँ", norm)
    norm = _HI_FEM_VOWEL_GHUNNA_RE.sub(r"\1ँ", norm)

    norm = _unshield_terms(norm, shields)
    norm = smooth_izafat_for_tts(norm)
    return normalize_devanagari_nfc(norm)


# ---------------------------------------------------------------------------
# Locale-Specific Hinglish / Urdu / Devanagari Helpers (`edge-tts` Only)
# ---------------------------------------------------------------------------
_HINGLISH_GHAZAL_HI_MAP: Dict[str, str] = {
    "khamoshi": "ख़ामोशी",
    "khamosh": "ख़ामोश",
    "khamoshiyan": "ख़ामोशियाँ",
    "khamoshiyaan": "ख़ामोशियाँ",
    "waqt": "वक़्त",
    "vakt": "वक़्त",
    "ishq": "इश्क़",
    "mehfil": "मेहफ़िल",
    "mehfile": "मेहफ़िले",
    "mehfilon": "मेहफ़िलों",
    "ghuroor": "ग़ुरूर",
    "guroor": "ग़ुरूर",
    "gham": "ग़म",
    "gam": "ग़म",
    "ghazal": "ग़ज़ल",
    "gazal": "ग़ज़ल",
    "zindagi": "ज़िंदगी",
    "zindgi": "ज़िंदगी",
    "zamana": "ज़माना",
    "zamaana": "ज़माना",
    "nazar": "नज़र",
    "farq": "फ़र्क़",
    "fark": "फ़र्क़",
    "khuda": "ख़ुदा",
    "qarz": "क़र्ज़",
    "karz": "क़र्ज़",
    "marz": "मर्ज़",
    "arz": "अर्ज़",
    "shakhs": "शख़्स",
    "furqat": "फ़ुर्क़त",
    "fursat": "फ़ुर्सत",
    "mehsoos": "मेहसूस",
    "mehboob": "मेहबूब",
    "mehtab": "मेहताब",
    "mehak": "मेहक",
    "rehmat": "रेहमत",
    "rehbar": "रेहबर",
    "behtar": "बेहतर",
    "sehar": "सेहर",
    "sahar": "सेहर",
    "tehreer": "तेहरीर",
    "zahar": "ज़ेहर",
    "zeher": "ज़ेहर",
    "qahar": "क़ेहर",
    "zakhm": "ज़ख़्म",
    "lafz": "लफ़्ज़",
    "nazm": "नज़्म",
    "bazm": "बज़्म",
    "bayaan": "बयाँ",
    "bayan": "बयाँ",
    "aasmaan": "आसमाँ",
    "aasman": "आसमाँ",
    "kaarwaan": "कारवाँ",
    "karwan": "कारवाँ",
    "daastaan": "दास्ताँ",
    "dastaan": "दास्ताँ",
    "zubaan": "ज़ुबाँ",
    "zuban": "ज़ुबाँ",
    "tanhaiyan": "तन्हाइयाँ",
    "tanhaiyaan": "तन्हाइयाँ",
    "qayamat": "क़यामत",
    "qayaamat": "क़यामत",
    "kayamat": "क़यामत",
    "kayaamat": "क़यामत",
    "saza": "सज़ा",
    "sazaa": "सज़ा",
    "sazaayein": "सज़ाएँ",
    "sazayein": "सज़ाएँ",
    "saja": "सजा",
    "sajaa": "सजा",
    "sajaayein": "सजाएँ",
    "sajayein": "सजाएँ",
    "raj": "राज",
    "raaj": "राज",
    "zamane": "ज़माने",
    "kahani": "कहानी",
    "afsana": "अफ़साना",
    "afsaana": "अफ़साना",
    "mulaqat": "मुलाक़ात",
    "mulaqaat": "मुलाक़ात",
    "shikayat": "शिकायत",
    "riwayat": "रिवायत",
    "nazakat": "नज़ाकत",
    "shararat": "शरारत",
    "shahadat": "शहादत",
    "qissa": "क़िस्सा",
    "kissa": "क़िस्सा",
    "yaqeen": "यक़ीन",
    "yaqeenan": "यक़ीनन",
    "haveli": "हवेली",
    "aahista": "आहिस्ता",
    "sahil": "साहिल",
    "masoom": "मासूम",
    "toofan": "तूफ़ान",
    "khizaan": "ख़िज़ाँ",
    "kagaz": "काग़ज़",
    "kalam": "क़लम",
    "chiraag": "चिराग़",
    "sannata": "सन्नाटा",
    "tamanna": "तमन्ना",
    "armaan": "अरमान",
    "muqaddar": "मुक़द्दर",
    "guzarish": "गुज़ारिश",
    "humsafar": "हमसफ़र",
    "manzilein": "मंज़िलें",
    "izhaar": "इज़हार",
    "iqraar": "इक़रार",
    "beparwah": "बेपरवाह",
    "khubsurat": "ख़ूबसूरत",
    "naazuk": "नाज़ुक",
    "tasveer": "तस्वीर",
    "taqdeer": "तक़दीर",
    "sawan": "सावन",
    "barsaat": "बरसात",
    "gulshan": "गुलशन",
    "chaman": "चमन",
    "shabnam": "शबनम",
    "ankahi": "अनकही",
    "ankaha": "अनकहा",
    "ankahee": "अनकही",
    "duaaein": "दुआएँ",
    "duaein": "दुआएँ",
    "duayein": "दुआएँ",
    "hawaaein": "हवाएँ",
    "hawaein": "हवाएँ",
    "hawayein": "हवाएँ",
    "khwaahishein": "ख़्वाहिशें",
    "khwahishein": "ख़्वाहिशें",
    "khazana": "ख़ज़ाना",
    "khazaana": "ख़ज़ाना",
    "taqat": "ताक़त",
    "taaqat": "ताक़त",
    "ibaadat": "इबादत",
    "ibadat": "इबादत",
    "hasrat": "हसरत",
    "galti": "ग़लती",
    "ghalti": "ग़लती",
    "majboor": "मजबूर",
    "fursat": "फ़ुर्सत",
}

_HINGLISH_GHAZAL_UR_MAP: Dict[str, str] = {
    "khamoshi": "خاموشی",
    "khamosh": "خاموش",
    "waqt": "وقت",
    "vakt": "وقت",
    "ishq": "عشق",
    "mehfil": "محفل",
    "ghuroor": "غرور",
    "guroor": "غرور",
    "gham": "غم",
    "gam": "غم",
    "ghazal": "غزل",
    "zindagi": "زندگی",
    "zamana": "زمانہ",
    "zamaana": "زمانہ",
    "nazar": "نظر",
    "khuda": "خدا",
    "furqat": "فرقت",
    "fursat": "فرصت",
    "mehboob": "محبوب",
    "mehtab": "مہتاب",
    "rehmat": "رحمت",
    "rehbar": "رہبر",
    "shab": "شب",
    "roz": "روز",
    "dard": "درد",
    "dil": "دل",
    "wafa": "وفا",
    "sada": "صدا",
    "yaar": "یار",
    "zakhm": "زخم",
    "lafz": "لفظ",
    "nazm": "نظم",
    "bazm": "بزم",
    "sukoon": "سکون",
    "mohabbat": "محبت",
    "ankahi": "ان کہی",
    "ankaha": "ان کہا",
    "duaaein": "دعائیں",
    "duaein": "دعائیں",
    "duayein": "دعائیں",
    "hawaaein": "ہوائیں",
    "hawaein": "ہوائیں",
    "hawayein": "ہوائیں",
    "khwaahishein": "خواہشیں",
    "khwahishein": "خواہشیں",
    "khazana": "خزانہ",
    "khazaana": "خزانہ",
    "taqat": "طاقت",
    "taaqat": "طاقت",
    "ibaadat": "عبادت",
    "ibadat": "عبادت",
    "hasrat": "حسرت",
    "galti": "غلطی",
    "ghalti": "غلطی",
    "majboor": "مجبور",
    "qayamat": "قیامت",
    "qayaamat": "قیامت",
    "kayamat": "قیامت",
    "saza": "سزا",
    "sazaa": "سزا",
    "sazaayein": "سزائیں",
    "sazayein": "سزائیں",
    "saja": "سجا",
    "sajaa": "سجا",
    "sajaayein": "سجائیں",
    "sajayein": "سجائیں",
    "qayamat": "قِیامَت",
    "qayaamat": "قِیامَت",
    "kayamat": "قِیامَت",
    "kayaamat": "قِیامَت",
    "saza": "سَزا",
    "sazaa": "سَزا",
    "sazaayein": "سَزائیں",
    "sazayein": "سَزائیں",
    "saja": "سجا",
    "sajaa": "سجا",
    "sajaayein": "سجائیں",
    "sajayein": "سجائیں",
    "raaz": "راز",
    "raaj": "راج",
    "raj": "راج",
    "zamane": "زمانے",
    "kahani": "کہانی",
    "afsana": "افسانہ",
    "afsaana": "افسانہ",
    "mulaqat": "ملاقات",
    "mulaqaat": "ملاقات",
    "shikayat": "شکایت",
    "nazakat": "نزاکت",
    "qissa": "قصہ",
    "yaqeen": "یقین",
    "haveli": "حویلی",
    "aahista": "آہستہ",
    "sahil": "ساحل",
    "toofan": "طوفان",
    "chiraag": "چراغ",
}

_DEV_GLIDED_TO_URDU: Dict[str, str] = {
    "सज़ा": "سَزا",
    "सज़ाएँ": "سَزائیں",
    "सज़ाएं": "سَزائیں",
    "सजा": "سجا",
    "सजाएँ": "سجائیں",
    "सजाएं": "سجائیں",
    "क़यामत": "قِیامَت",
    "कयामत": "قِیامَت",
    "मेहफ़िल": "محفل",
    "मेहफ़िलें": "محفلیں",
    "मेहफ़िलों": "محفلوں",
    "मेहफ़िले": "محفلِ",
    "महफ़िल": "محفل",
    "महफिल": "محفل",
    "मेहसूस": "محسوس",
    "मेहबूब": "محبوب",
    "मेहताब": "مہتاب",
    "मेहक": "مہک",
    "रेहमत": "رحمت",
    "रेहबर": "رہبر",
    "बेहतर": "بہتر",
    "शेहर": "شہر",
    "शहर": "شہر",
    "ज़ेहर": "زہر",
    "क़ेहर": "قہر",
    "सेहर": "سحر",
    "तेहरीर": "تحریر",
    "ख़ामोशी": "خاموشی",
    "ख़ामोश": "خاموش",
    "ख़ामोशियाँ": "خاموشیاں",
    "वक़्त": "وقت",
    "इश्क़": "عشق",
    "ग़ुरूर": "غرور",
    "ग़ज़ल": "غزل",
    "ग़म": "غم",
    "फ़ुर्क़त": "فرقت",
    "फ़र्क़": "فرق",
    "ख़ुदा": "خدا",
    "क़र्ज़": "قرض",
    "मर्ज़": "مرض",
    "अर्ज़": "عرض",
    "शख़्स": "شخص",
    "ज़माना": "زمانہ",
    "ज़िंदगी": "زندگی",
    "नज़र": "نظر",
    "ज़ख़्म": "زخم",
    "लफ़्ज़": "لفظ",
    "नज़्म": "نظم",
    "बज़्म": "بزم",
    "बयाँ": "بیاں",
    "आसमाँ": "آسماں",
    "कारवाँ": "کارواں",
    "दास्ताँ": "داستاں",
    "ज़ुबाँ": "زباں",
    "तन्हाइयाँ": "تنہائیاں",
    "दर्दे": "دردِ",
    "शामे": "شامِ",
    "राज़े": "رازِ",
    "सदाये": "صدائے",
    "वफ़ाये": "وفائے",
    "ख़ुदाये": "خدائے",
    "शबो": "شب و",
    "दिलो": "دل و",
    "हुस्नो": "حسن و",
    "ग़मो": "غم و",
}

_GHAZAL_DEV_TO_EN_LATIN: Dict[str, str] = {
    "मेहफ़िल": "mehfil",
    "महफ़िल": "mehfil",
    "महफिल": "mehfil",
    "मेहफ़िलें": "mehfilein",
    "मेहफ़िलों": "mehfilon",
    "ख़ामोशी": "khaamoshi",
    "खामोशी": "khaamoshi",
    "ख़ामोश": "khaamosh",
    "वक़्त": "waqt",
    "वक्त": "waqt",
    "इश्क़": "ishq",
    "इश्क": "ishq",
    "ग़ुरूर": "ghuroor",
    "गुरूर": "ghuroor",
    "ग़ज़ल": "ghazal",
    "ग़म": "gham",
    "फ़ुर्क़त": "furqat",
    "फ़र्क़": "farq",
    "ख़ुदा": "khudaa",
    "क़र्ज़": "qarz",
    "मर्ज़": "marz",
    "अर्ज़": "arz",
    "शख़्स": "shakhs",
    "ज़माना": "zamaanaa",
    "ज़माने": "zamaane",
    "ज़िंदगी": "zindagi",
    "नज़र": "nazar",
    "मेहसूस": "mehsoos",
    "मेहबूब": "mehboob",
    "मेहताब": "mehtaab",
    "मेहक": "mehak",
    "रेहमत": "rehmat",
    "रेहबर": "rehbar",
    "बेहतर": "behtar",
    "शेहर": "shehar",
    "ज़ेहर": "zeher",
    "क़ेहर": "qehar",
    "सेहर": "sehar",
    "तेहरीर": "tehreer",
    "ज़ख़्म": "zakhm",
    "लफ़्ज़": "lafz",
    "नज़्म": "nazm",
    "बज़्म": "bazm",
    "बयाँ": "bayaan",
    "आसमाँ": "aasmaan",
    "कारवाँ": "kaarwaan",
    "दास्ताँ": "daastaan",
    "ज़ुबाँ": "zubaan",
    "ख़ामोशियाँ": "khaamoshiyaan",
    "तन्हाइयाँ": "tanhaiyaan",
    "सुकून": "sukoon",
    "मोहब्बत": "mohabbat",
}

_GHAZAL_LATIN_POLISH: Dict[str, str] = {
    "khamoshi": "khaamoshi",
    "khamosh": "khaamosh",
    "waqt": "waqt",
    "ishq": "ishq",
    "mehfil": "mehfil",
    "ghuroor": "ghuroor",
    "guroor": "ghuroor",
    "gham": "gham",
    "ghazal": "ghazal",
    "zindagi": "zindagi",
    "zamana": "zamaanaa",
    "zamaana": "zamaanaa",
    "intezaar": "intezaar",
    "intezar": "intezaar",
    "nazar": "nazar",
    "furqat": "furqat",
    "fursat": "fursat",
    "khuda": "khudaa",
    "qarz": "qarz",
    "marz": "marz",
    "arz": "arz",
    "shakhs": "shakhs",
    "bayaan": "bayaan",
    "bayan": "bayaan",
    "aasmaan": "aasmaan",
    "kaarwaan": "kaarwaan",
    "daastaan": "daastaan",
    "zubaan": "zubaan",
}


def _shield_english_words(text: str) -> Tuple[str, List[Tuple[str, str]]]:
    shields: List[Tuple[str, str]] = []
    if not text:
        return text, shields

    def _repl(m: re.Match) -> str:
        w = m.group(0)
        if not is_protected_english_word(w):
            return w
        ph = f"\uE0D4{chr(0xE140 + len(shields))}\uE0D5"
        shields.append((ph, w))
        return ph

    out = re.sub(r"(?<![A-Za-z'’])\b[A-Za-z]+\b(?![A-Za-z'’])", _repl, text)
    return out, shields


def _convert_hinglish_tokens_hi(text: str) -> str:
    """Converts Latin Hinglish words to ghazal Devanagari while shielding exact English words."""
    if not _LATIN_WORD_RE.search(text):
        return text

    from backend.hinglish_master_vocab import HINGLISH_COMPOUNDS, MASTER_HINGLISH_VOCAB, phonetic_transliterate_word

    protected_txt, en_shields = _shield_english_words(text)

    # First apply curated ghazal compounds
    out = protected_txt
    for pattern, replacement in HINGLISH_COMPOUNDS:
        out = re.sub(pattern, replacement, out, flags=re.IGNORECASE)

    def _tok_to_hi(m: re.Match) -> str:
        tok = m.group(0)
        low = tok.lower()
        if low in _HINGLISH_GHAZAL_HI_MAP:
            return _HINGLISH_GHAZAL_HI_MAP[low]
        if low in MASTER_HINGLISH_VOCAB:
            return MASTER_HINGLISH_VOCAB[low]
        return phonetic_transliterate_word(low)

    out = re.sub(r"\b[A-Za-z]+\b", _tok_to_hi, out)
    out = _unshield_terms(out, en_shields)
    return out


def _prepare_urdu_edge_tts(text: str, *, content_mode: str = "poem") -> str:
    """
    Urdu (`ur-PK-*` / `ur-IN-*`) spoken preparation for `edge-tts`:
      - Preserves verified aerab (َ ِ ُ ّ ْ) and zer-e-izafat (دَرْدِ دِل)
      - Converts any Hinglish/Devanagari tokens cleanly to Urdu script
      - Enforces Urdu punctuation (،, ۔, ؟) & 0 Devanagari
    """
    s = unicodedata.normalize("NFC", str(text or ""))
    # Normalize Arabic glyphs to standard Urdu while preserving ALL aerab diacritics
    for src_ch, dst_ch in (
        ("ك", "ک"),
        ("ي", "ی"),
        ("ى", "ی"),
        ("ة", "ہ"),
        ("ه", "ہ"),
        ("أ", "ا"),
        ("إ", "ا"),
        ("\u0640", ""),
    ):
        s = s.replace(src_ch, dst_ch)

    # Map Hinglish Latin tokens -> Urdu script (protecting genuine English if any, though sanitizer guards cross-script)
    if _LATIN_WORD_RE.search(s):
        def _lat_to_ur(m: re.Match) -> str:
            tok = m.group(0)
            low = tok.lower()
            if low in _HINGLISH_GHAZAL_UR_MAP:
                return _HINGLISH_GHAZAL_UR_MAP[low]
            try:
                from backend.hinglish_master_vocab import MASTER_HINGLISH_VOCAB, phonetic_transliterate_word
                from backend.processor import devanagari_to_urdu_script
                dev = MASTER_HINGLISH_VOCAB.get(low) or phonetic_transliterate_word(low)
                if dev in _DEV_GLIDED_TO_URDU:
                    return _DEV_GLIDED_TO_URDU[dev]
                return devanagari_to_urdu_script(dev)
            except Exception:
                return tok

        s = re.sub(r"\b[A-Za-z]+\b", _lat_to_ur, s)

    # Convert any Devanagari tokens -> Urdu script (glided ghazal map -> URDU_POETIC_DICTIONARY -> morphological)
    if _DEV_BLOCK_RE.search(s):
        from backend.processor import URDU_POETIC_DICTIONARY, devanagari_to_urdu_script
        from backend.phonetic_trainer import URDU_COMPILER_EXTRA

        combined = {**URDU_POETIC_DICTIONARY, **URDU_COMPILER_EXTRA, **_DEV_GLIDED_TO_URDU}
        for k in sorted(combined.keys(), key=len, reverse=True):
            pat = re.compile(rf"{_DEV_PRE}{re.escape(k)}{_DEV_SUF}")
            s = pat.sub(combined[k], s)
        if _DEV_BLOCK_RE.search(s):
            s = devanagari_to_urdu_script(s)

    # Smooth hyphenated Urdu wao-e-atf (درد-و-غم -> درد و غم) and izafat (درد-دل -> دردِ دل); zero ASCII hyphens inside Urdu
    s = re.sub(r"([\u0600-\u06FF]+)\s*[-–—]+\s*و\s*[-–—]+\s*([\u0600-\u06FF]+)", r"\1 و \2", s)

    def _ur_izafat_join(m: re.Match) -> str:
        left_w, right_w = m.group(1), m.group(2)
        if re.search(r"[\u064b-\u065f\u0670]$", left_w) or left_w.endswith(("ا", "آ", "و", "ی", "ے")):
            return f"{left_w} {right_w}"
        return f"{left_w}\u0650 {right_w}"

    s = re.sub(r"([\u0600-\u06FF]+)\s*[-–—]+\s*([\u0600-\u06FF]+)", _ur_izafat_join, s)
    s = re.sub(r"(?<=[\u0600-\u06FF])[-–—]+(?=[\u0600-\u06FF])", " ", s)

    # Urdu punctuation polish
    s = s.replace("।", "۔").replace("॥", "۔").replace(",", "،").replace("?", "؟").replace(";", "؛")
    s = re.sub(r"\s*…\s*", "... ", s)
    s = re.sub(r"(?<!\.)\.(?!\.)", "۔", s)
    s = re.sub(r"۔{2,}", "۔", s)
    if str(content_mode or "").strip().lower() == "story":
        paras = [re.sub(r"[ \t\r]+", " ", p).strip() for p in re.split(r"\n{2,}", s) if p.strip()]
        s = "\n\n".join(paras)
        if s and not re.search(r"[۔؟!\.\…\"”]$", s):
            s = re.sub(r"[،؛:\-–—]+$", "", s).strip()
            if s:
                s = f"{s}۔"
        return unicodedata.normalize("NFC", s)
    s = re.sub(r"\s+", " ", s).strip()
    if content_mode != "word" and s and not re.search(r"[۔؟!\.\…]$", s):
        s = re.sub(r"[،؛:\-–—]+$", "", s).strip()
        if s:
            s = f"{s}۔"
    return unicodedata.normalize("NFC", s)


def _prepare_english_hinglish_edge_tts(text: str, *, content_mode: str = "poem") -> str:
    """
    English / Hinglish (`en-IN-*` / `en-*`) spoken preparation for `edge-tts`:
      - Shields exact English words FIRST (`pronunciation`, `rhythm`, `chaos`, `solitude`, ...)
      - Converts any Devanagari / Urdu tokens -> clean phonetic Latin
      - Polishes recognized Hinglish tokens without hijacking English words
      - Guarantees 0 Devanagari & 0 Perso-Arabic
    """
    s, en_shields = _shield_english_words(unicodedata.normalize("NFC", str(text or "")))

    if _URDU_BLOCK_RE.search(s):
        try:
            from backend.jay_scripts import urdu_to_jay_devanagari
            s = urdu_to_jay_devanagari(s)
        except Exception:
            s = _URDU_BLOCK_RE.sub("", s)

    if _DEV_BLOCK_RE.search(s):
        s = normalize_devanagari_nfc(s)
        for k in sorted(_GHAZAL_DEV_TO_EN_LATIN.keys(), key=len, reverse=True):
            pat = re.compile(rf"{_DEV_PRE}{re.escape(k)}{_DEV_SUF}")
            s = pat.sub(_GHAZAL_DEV_TO_EN_LATIN[k], s)
        if _DEV_BLOCK_RE.search(s):
            from backend.phonetic_trainer import compile_en_in_indian_romanizer
            s = compile_en_in_indian_romanizer(s)

    def _polish_hinglish_tok(m: re.Match) -> str:
        tok = m.group(0)
        low = tok.lower()
        if low in _GHAZAL_LATIN_POLISH:
            return _GHAZAL_LATIN_POLISH[low]
        return tok

    s = re.sub(r"(?<![A-Za-z'’])\b[A-Za-z]+\b(?![A-Za-z'’])", _polish_hinglish_tok, s)
    s = _unshield_terms(s, en_shields)
    s = s.replace("।", ".").replace("॥", ".").replace("۔", ".").replace("،", ",").replace("؟", "?").replace("؛", ";")
    s = re.sub(r"\s*[—–]+\s*", ", ", s)
    s = re.sub(r"\s*(?:…|\.{3,})\s*", "... ", s)
    if str(content_mode or "").strip().lower() == "story":
        paras = [re.sub(r"[ \t\r]+", " ", p).strip() for p in re.split(r"\n{2,}", s) if p.strip()]
        s = "\n\n".join(paras)
        if s and not re.search(r"[\.\?!…\"”]$", s):
            s = re.sub(r"[,;:\-–—]+$", "", s).strip()
            if s:
                s = f"{s}."
        return s
    s = re.sub(r"\s+", " ", s).strip()
    if content_mode != "word" and s and not re.search(r"[\.\?!…]$", s):
        s = re.sub(r"[,;:\-–—]+$", "", s).strip()
        if s:
            s = f"{s}."
    return s


def _shape_hindi_misra_cadence(text: str, *, content_mode: str = "poem", is_misra_e_sani: bool = False) -> str:
    """
    Applies clean cadence punctuation on spoken Hindi:
      - In `story` prose mode: preserves paragraphs/dialogues/ellipses cleanly without couplet-chopping
      - In `poem` mode: normalizes periods to `।`, adds internal caesura on long unbroken lines
    """
    cm = str(content_mode or "poem").strip().lower()
    if cm == "word":
        return re.sub(r"\s+", " ", str(text or "")).strip()

    if cm == "story":
        raw_paras = [p.strip() for p in re.split(r"\n{2,}", str(text or "")) if p.strip()]
        if not raw_paras:
            return ""
        shaped_paras: List[str] = []
        for para in raw_paras:
            p = re.sub(r"[ \t\r]+", " ", para).strip()
            p = re.sub(r"॥+", "।", p)
            p = re.sub(r"।{2,}", "।", p)
            p = re.sub(r"\s*(?:…|\.{3,})\s*", "... ", p)
            p = re.sub(r'([^,।?!…:\s])\s+(["“])', r"\1, \2", p)
            p = re.sub(r"(?<!\.)\.(?!\.)\s*$", "।", p)
            p = re.sub(r"(?<!\.)\.(?!\.)\s+(?=[\u0900-\u097F])", "। ", p)
            if p and not re.search(r"[।\.\?!…\"”]$", p):
                p = re.sub(r"[,;:\-–—]+$", "", p).strip()
                if p:
                    p = f"{p}।"
            if p:
                shaped_paras.append(p)
        return "\n\n".join(shaped_paras)

    s = re.sub(r"\s+", " ", str(text or "")).strip()
    if not s:
        return s

    s = re.sub(r"॥+", "।", s)
    s = re.sub(r"।{2,}", "।", s)
    s = re.sub(r"(?<!\.)\.(?!\.)\s*$", "।", s)
    s = re.sub(r"(?<!\.)\.(?!\.)\s+(?=[\u0900-\u097F])", "। ", s)

    # Gentle internal caesura comma on long unbroken lines without punctuation
    if not re.search(r"[,;—–…:]|\.{2,}", s):
        from backend.reader_accent import _BOUND_AFTER, _BOUND_BEFORE, _PIVOT_AFTER

        _COMMA_BEFORE_CONJ = {"और", "पर", "लेकिन", "मगर", "क्योंकि", "जबकि", "परंतु"}
        words = s.split(" ")
        if len(words) >= 8:
            split_idx = None
            for idx in range(2, len(words) - 1):
                cur_c = words[idx].strip("।.,!?…").lower()
                nxt_c = words[idx + 1].strip("।.,!?…").lower()
                if cur_c in _COMMA_BEFORE_CONJ and idx >= 2:
                    prev_c = words[idx - 1].strip("।.,!?…").lower()
                    if prev_c not in _BOUND_AFTER:
                        split_idx = idx - 1
                        break
                elif cur_c in _PIVOT_AFTER and nxt_c not in _BOUND_BEFORE:
                    split_idx = idx
                    break
            if split_idx is None and len(words) >= 11:
                mid = len(words) // 2
                for off in (0, -1, 1, -2, 2):
                    pos = mid + off
                    if 2 <= pos < len(words) - 1:
                        cur_c = words[pos].strip("।.,!?…").lower()
                        nxt_c = words[pos + 1].strip("।.,!?…").lower()
                        if cur_c not in _BOUND_AFTER and nxt_c not in _BOUND_BEFORE:
                            split_idx = pos
                            break
            if split_idx is not None and not words[split_idx].endswith(","):
                words[split_idx] = words[split_idx] + ","
                s = " ".join(words)

    if not re.search(r"[।\.\?!…]$", s):
        s = re.sub(r"[,;:\-–—]+$", "", s).strip()
        if s:
            s = f"{s}।"
    return s


def prepare_edge_tts_spoken_text(
    text: str,
    *,
    voice: str,
    voice_meta: Optional[Dict[str, Any]] = None,
    lexicon_entries: Optional[List[Dict[str, Any]]] = None,
    protected_terms: Optional[List[str]] = None,
    content_mode: str = "poem",
    is_misra_e_sani: bool = False,
    source_text: Optional[str] = None,
    poem_overrides: Optional[Any] = None,
    skip_auto_diction: bool = False,
    return_meta: bool = False,
) -> Any:
    """
    Two-Phase Placeholder-Locked `edge-tts` pronunciation pipeline:
      1. Normalizes input text & dictionary keys to Unicode NFC (+ decomposed U+0958..U+095F nuqtas).
      2. Matches explicit overrides in strict precedence (`poem_overrides` > `pronunciation_store` /
         caller lexicon > `data/pronunciation_fixes.json`), longest-key-first with Indic-punct-safe
         boundaries, and locks matches into pure-PUA placeholders (`\uE000...\uE001`).
         (Blank / IPA-only / no-op identity overrides without `lock_exact=True` stay unlocked.)
      3. Runs automatic locale ghazal diction ONLY on remaining unlocked text (skipped entirely when
         `skip_auto_diction=True` for Owner draft auditioning).
      4. Unwraps locked placeholders back to exact saved locale-matched respellings and runs ONLY
         `sanitize_edge_tts_text` (strip SSML/IPA, clamp hyphens <= 1, verify locale script).
    """
    del source_text  # retained for backwards signature compatibility
    raw = normalize_indic_nfc(re.sub(r"[\u200b\ufeff]", "", str(text or ""))).strip()
    if not raw:
        if return_meta:
            return {
                "spoken_text_sent": raw,
                "overrides_applied": [],
                "diction_changed": False,
                "applied_rules": [],
            }
        return raw, []

    v_str = str(voice or "").strip()
    loc_str = str((voice_meta or {}).get("locale") or "").strip()
    if v_str.startswith("ur-") or (not v_str and loc_str.startswith("ur-")):
        target_loc = "ur-PK"
    elif v_str.startswith("en-") or (not v_str and loc_str.startswith("en-")):
        target_loc = "en-IN"
    else:
        target_loc = "hi-IN"

    vid_for_store = str((voice_meta or {}).get("id") or v_str or "hi-IN-MadhurNeural")

    if skip_auto_diction:
        sanitized = sanitize_edge_tts_text(raw, v_str or target_loc)
        if return_meta:
            return {
                "spoken_text_sent": sanitized,
                "overrides_applied": [],
                "diction_changed": False,
                "applied_rules": [],
            }
        return sanitized, []

    # Phase 0 (hi-* only): convert Urdu & Hinglish -> Devanagari BEFORE explicit override matching
    # while protecting true English words & explicit Owner/Poem Latin keys.
    pre_translit_txt = raw
    if target_loc == "hi-IN" and (_URDU_BLOCK_RE.search(raw) or _LATIN_WORD_RE.search(raw)):
        explicit_latin: List[str] = []
        try:
            from backend.pronunciation_engine import normalize_poem_overrides
            for po in normalize_poem_overrides(poem_overrides):
                pk = str(po.get("word") or "").strip()
                if pk and re.fullmatch(r"[A-Za-z][A-Za-z0-9'\-]*", pk):
                    explicit_latin.append(pk)
            for le in lexicon_entries or []:
                if isinstance(le, dict):
                    lk = str(le.get("word") or le.get("display_word") or le.get("display") or "").strip()
                    if lk and re.fullmatch(r"[A-Za-z][A-Za-z0-9'\-]*", lk):
                        explicit_latin.append(lk)
            from backend.pronunciation_store import load_store_entries
            hi_bucket = (load_store_entries() or {}).get("hi-IN") or {}
            for sk, sv in hi_bucket.items():
                w_cand = str((sv.get("word") if isinstance(sv, dict) else "") or sk).strip()
                if w_cand and re.fullmatch(r"[A-Za-z][A-Za-z0-9'\-]*", w_cand):
                    explicit_latin.append(w_cand)
        except Exception:
            pass
        hi_pre, lat_ov_shields = _shield_terms(raw, explicit_latin, tag="\uE0D6")
        hi_pre, en_pre_shields = _shield_english_words(hi_pre)
        if _URDU_BLOCK_RE.search(hi_pre):
            try:
                from backend.jay_scripts import urdu_to_jay_devanagari
                hi_pre = urdu_to_jay_devanagari(hi_pre)
            except Exception:
                hi_pre = _URDU_BLOCK_RE.sub("", hi_pre)
        if _LATIN_WORD_RE.search(hi_pre):
            hi_pre = _convert_hinglish_tokens_hi(hi_pre)
        hi_pre = _unshield_terms(hi_pre, en_pre_shields)
        pre_translit_txt = _unshield_terms(hi_pre, lat_ov_shields)

    # Step 1 & 2: Two-Phase Placeholder Locking for explicit overrides
    locked_txt, override_slots, applied_rules = apply_explicit_overrides_locked(
        pre_translit_txt,
        voice_id=vid_for_store,
        lexicon_entries=lexicon_entries,
        voice_meta=voice_meta,
        poem_overrides=poem_overrides,
    )
    for slot_info in applied_rules:
        slot_info["display"] = slot_info.get("word", "")

    pre_diction_cmp = sanitize_edge_tts_text(
        raw if pre_translit_txt != raw and not applied_rules else unwrap_pua_placeholders(locked_txt, override_slots),
        v_str or target_loc,
    )

    # Refresh store entries count/diagnostics if empty and normalize unlocked numbers cleanly
    work_txt = normalize_numbers_and_symbols(locked_txt, urdu_style=target_loc.startswith("ur-"))

    cm = str(content_mode or "poem").strip().lower()
    user_shield_terms: List[str] = list(protected_terms or [])
    work_txt, user_shields = _shield_terms(work_txt, user_shield_terms, tag="\uE0D8")

    # Step 3: Automatic locale-matched ghazal diction on remaining UNLOCKED text only
    if target_loc.startswith("ur-"):
        out = _prepare_urdu_edge_tts(work_txt, content_mode=cm)
        out = _unshield_terms(out, user_shields)
    elif target_loc.startswith("en-"):
        out = _prepare_english_hinglish_edge_tts(work_txt, content_mode=cm)
        out = _unshield_terms(out, user_shields)
    else:
        hi_buf, en_shields = _shield_english_words(work_txt)
        if _URDU_BLOCK_RE.search(hi_buf):
            try:
                from backend.jay_scripts import urdu_to_jay_devanagari
                hi_buf = urdu_to_jay_devanagari(hi_buf)
            except Exception:
                hi_buf = _URDU_BLOCK_RE.sub("", hi_buf)
        if _LATIN_WORD_RE.search(hi_buf):
            hi_buf = _convert_hinglish_tokens_hi(hi_buf)
        out = apply_hindi_ghazal_diction_layer(hi_buf, protected_terms=user_shield_terms)
        out = _shape_hindi_misra_cadence(out, content_mode=cm, is_misra_e_sani=is_misra_e_sani)
        out = _unshield_terms(out, en_shields)
        out = _unshield_terms(out, user_shields)

    # Step 4: Unwrap locked overrides back to exact saved respellings -> final safety sanitizer
    out = unwrap_pua_placeholders(out, override_slots)
    out = sanitize_edge_tts_text(out, v_str or target_loc, preserve_paragraphs=(cm == "story"))
    if return_meta:
        diction_changed = normalize_indic_nfc(out) != normalize_indic_nfc(pre_diction_cmp)
        overrides_applied = [
            {
                "from": str(r.get("from") or r.get("word") or r.get("display") or ""),
                "to": str(r.get("to") or r.get("spoken") or ""),
                "source": str(r.get("source") or "base"),
            }
            for r in applied_rules
        ]
        return {
            "spoken_text_sent": out,
            "overrides_applied": overrides_applied,
            "diction_changed": diction_changed,
            "applied_rules": applied_rules,
        }
    return out, applied_rules


_TERMINAL_STOP_END_RE = re.compile(r"[।\u06d4.!?…॥]\s*$")


def append_native_terminal_stop(text: str, voice: str = "", locale: str = "") -> str:
    """
    Appends script-native terminal punctuation to isolated single-word / short-phrase
    `edge-tts` strings so neural voices close cleanly without upward tail clipping:
      - Hindi (`hi-IN`): `।`
      - Urdu (`ur-PK` / `ur-IN`): `۔`
      - English / Latin (`en-IN`): `.`
    Never double-appends if the string already ends in sentence punctuation.
    """
    s = unicodedata.normalize("NFC", re.sub(r"[\u200b\ufeff]", "", str(text or ""))).strip()
    if not s:
        return ""
    if _TERMINAL_STOP_END_RE.search(s):
        return s

    v_low = str(voice or "").strip().lower()
    loc_low = str(locale or "").strip().lower()
    has_dev = bool(_DEV_BLOCK_RE.search(s))
    has_ur = bool(_URDU_BLOCK_RE.search(s))

    if v_low.startswith("ur-") or loc_low.startswith("ur-") or (has_ur and not has_dev):
        return f"{s}۔"
    if v_low.startswith("hi-") or loc_low.startswith("hi-") or has_dev:
        return f"{s}।"
    return f"{s}."


def _limit_token_hyphens(token: str, max_hyphens: int = 1) -> str:
    if "-" not in token and "–" not in token and "—" not in token:
        return token
    norm_tok = token.replace("–", "-").replace("—", "-")
    if norm_tok.count("-") <= max_hyphens:
        # Trim dangling edges like -foo or foo-
        return norm_tok.strip("-") or norm_tok
    parts = [p for p in norm_tok.split("-") if p]
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0]
    return f"{parts[0]}-{''.join(parts[1:])}"


def sanitize_edge_tts_text(text: str, voice: str = "", *, preserve_paragraphs: bool = False) -> str:
    """
    Final unbreakable pre-`edge_tts.Communicate(...)` sanitizer:
      - ZERO XML/SSML tags (`<speak>`, `<phoneme>`, `<break>`, `<prosody>`, etc.)
      - ZERO IPA symbols
      - <= 1 hyphen per token
      - ZERO cross-script bleed mismatched to `voice` locale
      - Unicode NFC (+ base + U+093C nuqtas on Devanagari)
    """
    if text is None:
        return ""
    s = unicodedata.normalize("NFC", str(text))
    s = re.sub(r"[\u200b\ufeff]", "", s)

    # 1. Strip any XML/SSML tags while preserving inner spoken words
    s = _XML_TAG_RE.sub(" ", s)
    s = html.unescape(s)
    s = s.replace("<", " ").replace(">", " ")

    # 2. Strip any IPA brackets/slashes containing IPA symbols, plus stray IPA codepoints
    def _strip_ipa_bracket(m: re.Match) -> str:
        chunk = m.group(0)
        if _IPA_GLYPH_RE.search(chunk):
            return ""
        return chunk

    s = _IPA_WRAPPED_RE.sub(_strip_ipa_bracket, s)
    s = _IPA_GLYPH_RE.sub("", s)

    # 3. Locale script guard (ZERO cross-script bleed)
    v_low = str(voice or "").strip().lower()
    if v_low.startswith("ur-"):
        s = _DEV_BLOCK_RE.sub("", s)
        s = s.replace("।", "۔").replace("॥", "۔").replace(",", "،").replace("?", "؟").replace(";", "؛")
    elif v_low.startswith("en-"):
        s = _DEV_BLOCK_RE.sub("", s)
        s = _URDU_BLOCK_RE.sub("", s)
        s = s.replace("।", ".").replace("॥", ".").replace("۔", ".").replace("،", ",").replace("؟", "?").replace("؛", ";")
    elif v_low.startswith("hi-") or not v_low:
        s = _URDU_BLOCK_RE.sub("", s)
        s = s.replace("\u200c", "")
        s = s.replace("،", ",").replace("۔", "।").replace("؟", "?").replace("؛", ";")
        s = normalize_devanagari_nfc(s)

    # 4 & 5. Enforce <= 1 hyphen per token and final whitespace/punctuation cleanup
    def _clean_block(block: str) -> str:
        tokens = block.split()
        cleaned_tokens = []
        for tok in tokens:
            norm_tok = tok.replace("–", "-").replace("—", "-")
            if v_low.startswith("en-") and norm_tok.count("-") > 1:
                m_lat = re.fullmatch(r"([A-Za-z][A-Za-z\-]+)([,.;:!?\"'’”)]*)", norm_tok)
                if m_lat:
                    parts = [p for p in m_lat.group(1).split("-") if p]
                    if len(parts) >= 3:
                        cleaned_tokens.append(" ".join(parts[:-1]) + "-" + parts[-1] + m_lat.group(2))
                        continue
            t_clean = _limit_token_hyphens(tok, max_hyphens=1)
            if t_clean:
                cleaned_tokens.append(t_clean)
        blk = " ".join(cleaned_tokens)
        blk = re.sub(r"\s+([,।?!\.،۔؟;:])", r"\1", blk)
        return re.sub(r"\s+", " ", blk).strip()

    if preserve_paragraphs and re.search(r"\n{2,}", s):
        paras = [_clean_block(p) for p in re.split(r"\n{2,}", s)]
        s = "\n\n".join(p for p in paras if p)
    else:
        s = _clean_block(s)
    return unicodedata.normalize("NFC", s)


# ---------------------------------------------------------------------------
# Deterministic $0 Edge-TTS Spelling Tweak Generator (Word Fixer Phase 2)
# ---------------------------------------------------------------------------
_TWEAK_EDGE_PUNCT_RE = re.compile(
    r"^[ \t\r\n।॥،؛؟۔,.;:!?\"'“”‘’()\[\]{}\-–—…]+|[ \t\r\n।॥،؛؟۔,.;:!?\"'“”‘’()\[\]{}\-–—…]+$"
)
_PERSO_ARABIC_NUQTA_STRIP_RE = re.compile(r"([\u0915\u0916\u0917\u091c\u092b])\u093c")
_DEV_HALANT_CLUSTER_RE = re.compile(r"([\u0915-\u0939]\u093c?)\u094d(?=[\u0915-\u0939])")
_DEV_AKSHARA_RE = re.compile(
    r"[\u0904-\u0939]\u093c?(?:\u094d[\u0915-\u0939]\u093c?)*[\u093a-\u094c\u094e-\u094f\u0955-\u0957\u0962-\u0963\u0901-\u0903]*"
)
_UR_CLUSTER_RE = re.compile(
    r"[\u0620-\u064a\u066e-\u06d3\u06d5\u06ee-\u06fc][\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06dc\u06df-\u06e8\u06ea-\u06ed]*"
)
_UR_AERAB_RE = re.compile(r"[\u064b-\u065f\u0670]")
_UR_NON_JOINERS = frozenset("اآأإؤدذرزژڑڈوہے\u0627\u0622\u0648\u062f\u0630\u0631\u0632\u0698\u0691\u0688\u06d2")


_ALL_CAPS_PLACEHOLDER_RE = re.compile(r"\b[A-Z][A-Z0-9_]{2,}\b")


def _shield_caps_placeholders(text: str) -> Tuple[str, List[Tuple[str, str]]]:
    shields: List[Tuple[str, str]] = []
    if not text:
        return text, shields

    def _repl(m: re.Match) -> str:
        w = m.group(0)
        ph = f"\uE0E0{chr(0xE180 + len(shields))}\uE0E1"
        shields.append((ph, w))
        return ph

    out = _ALL_CAPS_PLACEHOLDER_RE.sub(_repl, text)
    return out, shields


def _prepare_urdu_chirp_input(text: str) -> str:
    """Line/paragraph-preserving Devanagari/Hinglish -> Urdu Nastaliq pre-pass for Studio ur-* voices."""
    if not text or (not _DEV_BLOCK_RE.search(text) and not _LATIN_WORD_RE.search(text)):
        return text

    from backend.hinglish_master_vocab import MASTER_HINGLISH_VOCAB, phonetic_transliterate_word
    from backend.phonetic_trainer import URDU_COMPILER_EXTRA
    from backend.processor import URDU_POETIC_DICTIONARY, devanagari_to_urdu_script

    # Keep URDU_POETIC_DICTIONARY + bare _DEV_GLIDED_TO_URDU clean so Step 2 aerab rules match naturally
    ur_map = {**URDU_POETIC_DICTIONARY, **URDU_COMPILER_EXTRA}
    for dk, dv in _DEV_GLIDED_TO_URDU.items():
        ur_map.setdefault(dk, dv)
    ur_re = re.compile(rf"{_DEV_PRE}(?:{'|'.join(re.escape(k) for k in sorted(ur_map.keys(), key=len, reverse=True))}){_DEV_SUF}")

    def _lat_to_ur_clean(m: re.Match) -> str:
        tok = m.group(0)
        low = tok.lower()
        if low in _HINGLISH_GHAZAL_UR_MAP:
            return _UR_AERAB_RE.sub("", _HINGLISH_GHAZAL_UR_MAP[low])
        dev = MASTER_HINGLISH_VOCAB.get(low) or phonetic_transliterate_word(low)
        if dev in ur_map:
            return ur_map[dev]
        return devanagari_to_urdu_script(dev)

    out_lines: List[str] = []
    for ln in text.split("\n"):
        if not ln.strip() or (not _DEV_BLOCK_RE.search(ln) and not _LATIN_WORD_RE.search(ln)):
            out_lines.append(ln)
            continue
        buf, cap_shields = _shield_caps_placeholders(ln)
        if _LATIN_WORD_RE.search(buf):
            buf = re.sub(r"\b[A-Za-z]+\b", _lat_to_ur_clean, buf)
        if _DEV_BLOCK_RE.search(buf):
            buf = ur_re.sub(lambda m: ur_map.get(m.group(0), m.group(0)), buf)
            if _DEV_BLOCK_RE.search(buf):
                buf = devanagari_to_urdu_script(buf)
        buf = _unshield_terms(buf, cap_shields)
        out_lines.append(unicodedata.normalize("NFC", buf))
    return "\n".join(out_lines)


def _prepare_urdu_chirp_orthography(text: str) -> str:
    """Line/paragraph-preserving Urdu glyph & Nastaliq izafat/wao-e-atf cleanup for Chirp 3: HD."""
    s = unicodedata.normalize("NFC", str(text or ""))
    for src_ch, dst_ch in (
        ("ك", "ک"),
        ("ي", "ی"),
        ("ى", "ی"),
        ("ة", "ہ"),
        ("ه", "ہ"),
        ("أ", "ا"),
        ("إ", "ا"),
        ("\u0640", ""),
    ):
        s = s.replace(src_ch, dst_ch)
    s = re.sub(r"([\u0600-\u06FF]+)\s*[-–—]+\s*و\s*[-–—]+\s*([\u0600-\u06FF]+)", r"\1 و \2", s)

    def _ur_izafat_join(m: re.Match) -> str:
        left_w, right_w = m.group(1), m.group(2)
        if re.search(r"[\u064b-\u065f\u0670]$", left_w) or left_w.endswith(("ا", "آ", "و", "ی", "ے")):
            return f"{left_w} {right_w}"
        return f"{left_w}\u0650 {right_w}"

    s = re.sub(r"([\u0600-\u06FF]+)\s*[-–—]+\s*([\u0600-\u06FF]+)", _ur_izafat_join, s)
    s = re.sub(r"(?<=[\u0600-\u06FF])[-–—]+(?=[\u0600-\u06FF])", " ", s)
    return unicodedata.normalize("NFC", s)


# Curated classic ghazal words where neural Studio AI (Chirp 3: HD / Azure F0) benefits from अह->एह glide;
# everyday Hindi verbs (रहता/कहता/कहना/अनकही/तहज़ीब/तहरीर/महरूम/etc.) stay in authentic native spelling.
_CHIRP_SAFE_AH_EH_WORDS: frozenset[str] = frozenset({
    "महफ़िल", "महफ़िलें", "महफ़िलों", "महफ़िले",
    "महफिल", "महफिलें", "महफिलों", "महफिले",
    "शहर", "शहरों", "शहरी", "शहरियार",
    "अहसास", "अहसासों", "अहसासात",
    "चहरा", "चहरे", "चहरों",
    "बहतर", "बहतरीन",
    "महरबान", "महरबाँ", "महरबानी", "महरबानों",
})

_CHIRP_HI_AH_TO_EH_RULES: Tuple[Tuple[re.Pattern, str], ...] = (
    _hi_word("महफ़िल|महफिल", "मेहफ़िल"),
    _hi_word("महफ़िलें|महफिलें", "मेहफ़िलें"),
    _hi_word("महफ़िलों|महफिलों", "मेहफ़िलों"),
    _hi_word("महफ़िले|महफिले", "मेहफ़िले"),
    _hi_word("बहतर", "बेहतर"),
    _hi_word("बहतरीन", "बेहतरीन"),
    _hi_word("शहर", "शेहर"),
    _hi_word("शहरों", "शेहरों"),
    _hi_word("महरबान", "मेहरबान"),
    _hi_word("महरबाँ|महरबां|मेहरबां", "मेहरबाँ"),
    _hi_word("अहसास", "एहसास"),
    _hi_word("अहसासों", "एहसासों"),
)


def _apply_chirp_safe_hindi_line_orthography(text: str, *, protected_terms: Optional[List[str]] = None) -> str:
    """
    Applies ONLY Chirp-safe orthography enhancements (nuqta fixes, izafat/wao-e-atf spacing,
    curated classic अह->एह glides, and soft Noon-e-Ghunna) per line while keeping `\n` and `\n\n` intact.
    Excludes halant drops (`_EDGE_HI_SAKIN_RULES`) and artificial halant insertions.
    """
    if not text or not text.strip():
        return text
    norm = normalize_devanagari_nfc(unicodedata.normalize("NFC", text))
    norm = _RE_IZAFAT_RAAZ_EDGE.sub("राज़", norm)
    allow_terms = list(protected_terms or []) + list(_HINDI_SANSKRIT_ALLOWLIST) + list(PROTECTED_PLAIN_HOMOGRAPHS)
    norm, shields = _shield_terms(norm, allow_terms, tag="\uE0D0")
    norm = normalize_devanagari_nfc(norm)
    for pat, repl in _EDGE_HI_NUQTA_RULES:
        norm = pat.sub(repl, norm)
    for _ in range(3):
        prev = norm
        norm = _RE_WAO_CONSONANT.sub(r"\1ो \2", norm)
        norm = _RE_WAO_VOWEL.sub(r"\1ओ \2", norm)
        norm = _RE_IZAFAT_VOWEL.sub(r"\1ये \2", norm)
        norm = _RE_IZAFAT_CONSONANT.sub(r"\1े \2", norm)
        if norm == prev:
            break
    for pat, repl in _CHIRP_HI_AH_TO_EH_RULES:
        norm = pat.sub(repl, norm)
    for pat, repl in _EDGE_HI_NOON_GHUNNA_RULES:
        norm = pat.sub(repl, norm)
    norm = _HI_FEM_PLURAL_GHUNNA_RE.sub(r"\1ँ", norm)
    norm = _HI_FEM_VOWEL_GHUNNA_RE.sub(r"\1ँ", norm)
    norm = _unshield_terms(norm, shields)
    norm = smooth_izafat_for_tts(norm)
    return normalize_devanagari_nfc(norm)


def build_chirp_poetic_text(
    text: str,
    *,
    locale: Optional[str] = None,
    voice_id: str = "",
    lexicon_entries: Optional[List[Dict[str, Any]]] = None,
    poem_overrides: Optional[Any] = None,
    voice_meta: Optional[Dict[str, Any]] = None,
    units: Optional[List[Dict[str, Any]]] = None,
    allow_urdu_ipa: bool = False,
) -> Tuple[str, Dict[str, str], List[Dict[str, str]]]:
    """
    Smart Chirp-Safe Poetic Pronunciation Layer:
      - Preserves Roman-Hinglish -> Devanagari conversion when target locale is `hi-*`,
        and cleanly converts Devanagari/Hinglish -> Urdu Nastaliq when target locale is `ur-*`
        (leaving `en-*` in natural Roman script and shielding genuine English words).
      - Applies clean TTS-safe IPA (`<= 50`) in strict precedence:
        `poem_overrides` > `owner_overlay` > `mehfil_edge_lexicon` > `poetic_pronunciation_seed`
        (omitted for `ur-*` unless `allow_urdu_ipa=True` on native Urdu-script overrides).
      - Strictly filters non-IPA orthography via `is_chirp_safe_orthography` (blocking Edge-TTS hacks).
      - Returns `(chirp_clean_text, ipa_map, chirp_overrides_applied)`.
    """
    raw = normalize_indic_nfc(str(text or "")).replace("\u200b", "").replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n")
    if not raw.strip() and units:
        u_lines: List[str] = []
        for u in units:
            if u.get("type") == "phrase":
                pt = str(u.get("text") or "").strip()
                if pt:
                    u_lines.append(pt)
            elif u.get("type") == "pause" and u.get("pause_type") in ("stanza", "scene_break", "sher"):
                if u_lines and u_lines[-1] != "":
                    u_lines.append("")
        raw = normalize_indic_nfc("\n".join(u_lines))

    cleaned_lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in raw.split("\n")]
    clean_base = re.sub(r"\n{3,}", "\n\n", "\n".join(cleaned_lines)).strip()
    if not clean_base:
        return "", {}, []

    vid_low = str(voice_id or "").strip().lower()
    raw_loc = str(locale or (voice_meta or {}).get("locale") or "").strip().lower()
    if vid_low.startswith("ur-") or raw_loc.startswith("ur-") or "urdu" in raw_loc:
        lang_family = "ur"
        store_loc = "ur-IN"
    elif (not raw_loc and vid_low.startswith("en-")) or raw_loc.startswith("en-"):
        lang_family = "en"
        store_loc = "en-IN"
    else:
        lang_family = "hi"
        store_loc = "hi-IN"

    # Step 1: Hinglish -> Devanagari on hi-IN; Devanagari/Hinglish -> Urdu Nastaliq on ur-*
    working = clean_base
    if lang_family == "hi" and _LATIN_WORD_RE.search(working):
        working, cap_shields = _shield_caps_placeholders(working)
        if _LATIN_WORD_RE.search(working):
            working = _convert_hinglish_tokens_hi(working)
        working = normalize_indic_nfc(_unshield_terms(working, cap_shields))
    elif lang_family == "ur" and (_DEV_BLOCK_RE.search(working) or _LATIN_WORD_RE.search(working)):
        working = _prepare_urdu_chirp_input(working)

    # Step 2: Collect Chirp-safe orthography & IPA rules in strict precedence
    # Priority: poem (0.0) > owner_store (1.5) > caller lexicon (1.8) > auto_learned (2.25) > mehfil_pack (2.5) > seed (3.0)
    rule_map: Dict[str, Dict[str, Any]] = {}
    is_lat_key = lambda k: bool(re.search(r"[A-Za-z]", k) and not _DEV_BLOCK_RE.search(k) and not _URDU_BLOCK_RE.search(k))
    pers_nuqta_re = re.compile(r"([\u0915\u0916\u0917\u091c\u092b])\u093c")
    bad_ipa_diacritics_re = re.compile(r"[\u032a\u0361]")

    def _add_rule(
        key: Any,
        spoken: Any,
        source: str,
        priority: float,
        *,
        ipa: str = "",
        category: str = "",
        enforce_chirp_safe: bool = True,
    ) -> None:
        k = normalize_dashes_for_matching(normalize_indic_nfc(key)).strip()
        sp = normalize_indic_nfc(spoken).strip()
        target_ipa_eng = "azure-f0" if allow_urdu_ipa else "google-chirp3-hd"
        raw_ipa = sanitize_engine_ipa(
            re.sub(r"[<>\r\n\"']", "", str(ipa or "")).strip().strip("/[] "),
            engine=target_ipa_eng,
            allow_user_tilde=(source in ("poem", "owner")),
        )
        if bad_ipa_diacritics_re.search(raw_ipa):
            raw_ipa = ""
        if lang_family == "ur":
            # Skip hi-IN IPA tags on ur-* voices; allow native Urdu-script IPA ONLY for Azure when allow_urdu_ipa=True
            clean_ipa = raw_ipa if (allow_urdu_ipa and source in ("poem", "owner") and not _DEV_BLOCK_RE.search(k)) else ""
        else:
            clean_ipa = raw_ipa
        if not k:
            return
        if source in ("mehfil_pack", "auto_learned") and category == "ah_eh_glide" and k not in _CHIRP_SAFE_AH_EH_WORDS:
            return
        has_ipa = bool(clean_ipa) and source in ("poem", "owner", "mehfil_pack", "seed", "homograph_ipa")
        if has_ipa:
            if source in ("poem", "owner"):
                only_nuqta_diff = bool(sp and _DEV_BLOCK_RE.search(k) and pers_nuqta_re.sub(r"\1", sp) == pers_nuqta_re.sub(r"\1", k))
                eff_sp = sp if only_nuqta_diff else k
            else:
                eff_sp = sp if (sp and is_chirp_safe_orthography(k, sp, category=category)) else k
        else:
            if not sp:
                return
            if enforce_chirp_safe and not is_chirp_safe_orthography(k, sp, category=category):
                return
            eff_sp = sp

        lk = k.lower() if is_lat_key(k) else k
        prev = rule_map.get(lk)
        if prev is None or priority < prev["priority"]:
            rule_map[lk] = {
                "key": k,
                "spoken": eff_sp,
                "ipa": clean_ipa if has_ipa else "",
                "source": source,
                "priority": priority,
            }
        # Nuqta-resilient alias for Owner/Poem Devanagari saves (strictly excluding homographs!)
        if source in ("poem", "owner") and _DEV_BLOCK_RE.search(k):
            alias = pers_nuqta_re.sub(r"\1", k)
            if alias and alias != k and alias not in PROTECTED_NUQTA_HOMOGRAPHS and alias not in rule_map:
                if has_ipa:
                    rule_map[alias] = {"key": alias, "spoken": eff_sp, "ipa": clean_ipa, "source": source, "priority": priority + 0.25}
                elif is_chirp_safe_orthography(alias, eff_sp, category=category):
                    rule_map[alias] = {"key": alias, "spoken": eff_sp, "ipa": "", "source": source, "priority": priority + 0.25}

    loc_field = "spoken_ur" if lang_family == "ur" else ("spoken_en" if lang_family == "en" else "spoken_hi")

    for po in normalize_poem_overrides(poem_overrides):
        pw = normalize_indic_nfc(po.get("word") or "").strip()
        psp = normalize_indic_nfc(po.get(loc_field) or po.get("respelling") or po.get("spoken") or po.get("spokenHindi") or "").strip()
        pipa = str(po.get("ipa") or "").strip()
        if pw and (psp or pipa):
            _add_rule(pw, psp or pw, "poem", 0.0, ipa=pipa, category="poem")

    try:
        from backend.pronunciation_store import load_auto_learned_entries, load_store_entries
        store_bucket = (load_store_entries() or {}).get(store_loc) or {}
        for sv in store_bucket.values():
            if not isinstance(sv, dict):
                continue
            sw = normalize_indic_nfc(sv.get("word") or "").strip()
            ssp = normalize_indic_nfc(sv.get(loc_field) or sv.get("respelling") or "").strip()
            sipa = str(sv.get("ipa") or "").strip()
            if sw and (ssp or sipa):
                _add_rule(sw, ssp or sw, "owner", 1.5, ipa=sipa, category="owner")
    except Exception:
        pass

    vid_str = str(voice_id or "").strip()
    eg_key = "ur-PK" if lang_family == "ur" else ("en-IN" if lang_family == "en" else "hi-IN")
    for le in lexicon_entries or ():
        if not isinstance(le, dict):
            continue
        lw = normalize_indic_nfc(
            le.get("word") or le.get("display_word") or le.get("hindi") or le.get("urdu") or le.get("hinglish") or ""
        ).strip()
        if not lw:
            continue
        pvo = le.get("perVoiceOverrides")
        peo = le.get("perEngineOverrides")
        lsp = ""
        if isinstance(pvo, dict) and vid_str:
            lsp = str(pvo.get(vid_str) or "").strip()
        if not lsp and isinstance(peo, dict):
            lsp = str(peo.get(eg_key) or "").strip()
        if not lsp:
            lsp = str(le.get(loc_field) or le.get("respelling") or le.get("spokenHindi") or le.get("pronunciation") or "").strip()
        lipa = str(le.get("ipa") or "").strip()
        if lsp or lipa:
            _add_rule(lw, lsp or lw, "owner", 1.8, ipa=lipa, category="owner")

    try:
        from backend.pronunciation_store import load_auto_learned_entries
        for ae in (load_auto_learned_entries() or {}).values():
            if not isinstance(ae, dict):
                continue
            al = str(ae.get("lang") or "").strip().lower()
            if al != lang_family:
                continue
            aw = ae.get("word") or ""
            asp = ae.get(loc_field) or ""
            _add_rule(aw, asp, "auto_learned", 2.25, category=str(ae.get("category") or ""))
    except Exception:
        pass

    try:
        pack_entries, _ = load_mehfil_edge_lexicon()
        for pe in pack_entries:
            pl = pe.get("lang")
            if pl != lang_family:
                continue
            _add_rule(
                pe.get("word"),
                pe.get(loc_field),
                "mehfil_pack",
                2.5,
                ipa=str(pe.get("ipa") or ""),
                category=str(pe.get("category") or ""),
            )
    except Exception:
        pass

    if lang_family == "hi":
        try:
            from backend.poetic_pronunciation_seed import POETIC_PRONUNCIATION_SEED
            for sd in POETIC_PRONUNCIATION_SEED:
                disp_hi = normalize_indic_nfc(sd.get("displayHindi") or "").strip()
                sd_ipa = str(sd.get("ipa") or "").strip()
                sd_cat = str(sd.get("category") or "literary_urdu_nuqta")
                if not disp_hi or not sd_ipa:
                    continue
                _add_rule(disp_hi, disp_hi, "seed", 3.0, ipa=sd_ipa, category=sd_cat)
                for wh in sd.get("wrongHindi") or ():
                    wh_n = normalize_indic_nfc(wh).strip()
                    if wh_n and wh_n not in PROTECTED_NUQTA_HOMOGRAPHS:
                        _add_rule(wh_n, disp_hi, "seed", 3.0, ipa=sd_ipa, category=sd_cat)
        except Exception:
            pass
        for hw, h_ipa in HOMOGRAPH_MINIMAL_PAIR_IPA.items():
            hw_n = normalize_indic_nfc(hw).strip()
            if hw_n and h_ipa:
                _add_rule(hw_n, hw_n, "homograph_ipa", 3.2, ipa=h_ipa, category="homograph_minimal_pair")

    ordered = sorted(rule_map.values(), key=lambda r: (-len(r["key"]), r["priority"]))
    placeholders: List[Tuple[str, str]] = []
    ipa_map: Dict[str, str] = {}
    applied_rules: List[Dict[str, str]] = []

    if ordered:
        dash_alt = r"[-\u2010\u2011\u2012\u2013\u2014\u2015\u2212]"
        parts: List[str] = []
        exact_lu: Dict[str, Dict[str, Any]] = {}
        lower_lu: Dict[str, Dict[str, Any]] = {}
        for r in ordered:
            mk = r["key"]
            pat_tok = "".join(dash_alt if ch == "-" else re.escape(ch) for ch in mk)
            if is_lat_key(mk):
                lower_lu[mk.lower()] = r
                parts.append(f"(?i:{pat_tok})")
            else:
                exact_lu[mk] = r
                parts.append(pat_tok)
        comb_re = re.compile(rf"(?<![{INDIC_WORD_CHAR_CLASS}])(?:{'|'.join(parts)})(?![{INDIC_WORD_CHAR_CLASS}])")
        out_chunks: List[str] = []
        cursor = 0
        for m in comb_re.finditer(working):
            st, en = m.span()
            tok = m.group(0)
            lk_tok = normalize_dashes_for_matching(tok)
            out_chunks.append(working[cursor:st])
            hit = exact_lu.get(lk_tok) or lower_lu.get(lk_tok.lower())
            if hit:
                rep_val = hit["spoken"] or tok
                ph = encode_pua_placeholder(len(placeholders))
                placeholders.append((ph, rep_val))
                out_chunks.append(ph)
                if hit.get("ipa") and rep_val not in ipa_map:
                    ipa_map[rep_val] = hit["ipa"]
                applied_rules.append({
                    "display": tok,
                    "word": tok,
                    "spoken": rep_val,
                    "from": tok,
                    "to": f"/{hit['ipa']}/" if hit.get("ipa") and rep_val == tok else rep_val,
                    "ipa": hit.get("ipa") or "",
                    "mode": "ipa" if hit.get("ipa") else "orthography",
                    "source": hit["source"],
                })
            else:
                out_chunks.append(tok)
            cursor = en
        out_chunks.append(working[cursor:])
        working = "".join(out_chunks)

    # Step 3: Unlocked Chirp-safe line-preserving auto-diction (hi / ur only; en keeps natural English)
    if lang_family == "hi":
        out_lines: List[str] = []
        for ln in working.split("\n"):
            if not ln.strip():
                out_lines.append("")
                continue
            pre_ln = ln
            hi_ln = _apply_chirp_safe_hindi_line_orthography(ln)
            out_lines.append(hi_ln)
            if hi_ln != pre_ln:
                import difflib
                pre_u = normalize_indic_nfc(unwrap_pua_placeholders(pre_ln, placeholders)).strip()
                hi_u = normalize_indic_nfc(unwrap_pua_placeholders(hi_ln, placeholders)).strip()
                pre_toks = pre_u.split()
                hi_toks = hi_u.split()
                sm = difflib.SequenceMatcher(None, pre_toks, hi_toks, autojunk=False)
                emitted_any = False
                for tag, i1, i2, j1, j2 in sm.get_opcodes():
                    if tag == "equal":
                        continue
                    src_span = " ".join(pre_toks[i1:i2]).strip(" ,.;:!?।॥")
                    dst_span = " ".join(hi_toks[j1:j2]).strip(" ,.;:!?।॥")
                    if src_span and dst_span and src_span != dst_span:
                        applied_rules.append({
                            "display": src_span,
                            "word": src_span,
                            "spoken": dst_span,
                            "from": src_span,
                            "to": dst_span,
                            "ipa": "",
                            "mode": "orthography",
                            "source": "base",
                        })
                        emitted_any = True
                if not emitted_any and pre_u != hi_u:
                    applied_rules.append({
                        "display": pre_u,
                        "word": pre_u,
                        "spoken": hi_u,
                        "from": pre_u,
                        "to": hi_u,
                        "ipa": "",
                        "mode": "orthography",
                        "source": "base",
                    })
        working = "\n".join(out_lines)
    elif lang_family == "ur":
        out_lines = []
        for ln in working.split("\n"):
            if not ln.strip():
                out_lines.append("")
                continue
            out_lines.append(_prepare_urdu_chirp_orthography(ln))
        working = "\n".join(out_lines)

    final_clean = normalize_indic_nfc(unwrap_pua_placeholders(working, placeholders)).strip()
    final_clean = re.sub(r"\n{3,}", "\n\n", final_clean)

    # Filter IPA phrases strictly to those present in final_clean (capped <= 50)
    filtered_ipa: Dict[str, str] = {}
    if (lang_family != "ur" or allow_urdu_ipa) and ipa_map:
        bnd_l = rf"(?<![{INDIC_WORD_CHAR_CLASS}])"
        bnd_r = rf"(?![{INDIC_WORD_CHAR_CLASS}])"
        for phr, ph_val in ipa_map.items():
            if phr and ph_val and re.search(rf"{bnd_l}{re.escape(phr)}{bnd_r}", final_clean):
                filtered_ipa[phr] = ph_val
                if len(filtered_ipa) >= 50:
                    break

    return final_clean, filtered_ipa, applied_rules


def clean_word_for_tweak_suggestions(raw_word: Any) -> str:
    """Normalizes input word to clean NFC and trims outer whitespace/punctuation."""
    s = unicodedata.normalize("NFC", re.sub(r"[\u200b\ufeff]", "", str(raw_word or "")))
    s = re.sub(r"[\u2010-\u2015\u2212]", "-", s)
    s = _TWEAK_EDGE_PUNCT_RE.sub("", s).strip()
    if not s:
        return ""
    if _DEV_BLOCK_RE.search(s):
        s = normalize_devanagari_nfc(s)
    return s


def _devanagari_syllable_splits(word: str) -> List[Tuple[str, str]]:
    """
    Splits Devanagari tokens with spaces/commas only (never mid-word hyphens):
      - >= 3 aksharas with weak C+schwa onset before long vowel (e.g. क़यामत -> क़ यामत)
      - 2-akshara words (e.g. सज़ा -> स ज़ा)
    """
    clusters = _DEV_AKSHARA_RE.findall(word)
    if "".join(clusters) != word or len(clusters) < 2:
        return []
    n = len(clusters)
    if n == 2:
        return [
            (f"{clusters[0]} {clusters[1]}", "Clear syllables"),
            (f"{clusters[0]}, {clusters[1]}", "Soft pause"),
        ]

    out: List[Tuple[str, str]] = []
    # Weak consonant+schwa initial syllable before voweled second syllable (e.g. क़यामत -> क़ यामत)
    # Exclude nuqta U+093C so क़/ख़/ग़/ज़/फ़ still count as bare consonant+schwa onset.
    if not re.search(r"[\u093e-\u094d\u0901-\u0903]", clusters[0]) and re.search(r"[\u093e-\u094c]", clusters[1]):
        out.append((f"{clusters[0]} {''.join(clusters[1:])}", "Clear onset"))

    split_idx = 1
    if re.search(r"[\u093e-\u094c]", clusters[0]):
        split_idx = 1
    elif not re.search(r"[\u093e-\u094c\u094d]", clusters[1]) and re.search(r"[\u093e-\u094c]", clusters[2]):
        split_idx = 2
    else:
        split_idx = max(1, n // 2)
    left = "".join(clusters[:split_idx])
    right = "".join(clusters[split_idx:])
    if left and right:
        out.append((f"{left} {right}", "Slow split"))
        out.append((f"{left}, {right}", "Soft pause"))
    if split_idx != n - 1:
        tail_l = "".join(clusters[: n - 1])
        tail_r = clusters[-1]
        if tail_l and tail_r and re.search(r"[\u093e-\u094c]", tail_r):
            out.append((f"{tail_l} {tail_r}", "End clarity"))
    return out


def _urdu_word_splits(word: str) -> List[Tuple[str, str]]:
    """Splits a multi-syllable Urdu token with spaces/Arabic commas only (never ASCII hyphens)."""
    clusters = _UR_CLUSTER_RE.findall(word)
    if "".join(clusters) != word or len(clusters) < 4:
        return []
    n = len(clusters)
    preferred: Optional[int] = None
    mid = max(2, n // 2)
    for off in range(n):
        for cand in (mid - off, mid + off):
            if 1 <= cand < n - 1:
                base_ch = clusters[cand - 1][0]
                if base_ch in _UR_NON_JOINERS:
                    preferred = cand
                    break
        if preferred is not None:
            break
    idx = preferred if preferred is not None else max(1, n // 2)
    left = "".join(clusters[:idx])
    right = "".join(clusters[idx:])
    out: List[Tuple[str, str]] = []
    if left and right:
        out.append((f"{left} {right}", "Soft pause"))
        out.append((f"{left}\u060c {right}", "Comma pause"))
    # Secondary split if there is another natural non-joiner further right
    for alt in range(idx + 1, n - 1):
        if clusters[alt - 1][0] in _UR_NON_JOINERS:
            l2 = "".join(clusters[:alt])
            r2 = "".join(clusters[alt:])
            if l2 and r2:
                out.append((f"{l2} {r2}", "Articulated"))
            break
    return out


def _english_word_tweaks(word: str) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    low = word.lower()
    if "-" in word or " " in word:
        parts = [p for p in re.split(r"[-\s]+", word) if p]
        if len(parts) >= 3 and parts[1].lower() == "e":
            out.append((f"{parts[0]}e {' '.join(parts[2:])}", "Smooth compound"))
            out.append((f"{parts[0]} {' '.join(parts[2:])}", "Spaced"))
        elif len(parts) >= 2:
            out.append((" ".join(parts), "Spaced"))
            if len(parts) == 2 and parts[0] and parts[0][-1].lower() not in "aeiou":
                out.append((f"{parts[0]}e {parts[1]}", "Izafat glide"))
        return out

    # Digraph & vowel clarity variants (max 1 change per candidate)
    swaps = (
        ("gh", "g", "Hard G"),
        ("kh", "k", "Soft K"),
        ("q", "k", "Clear K"),
        ("aa", "a", "Crisp vowel"),
    )
    for src, dst, lbl in swaps:
        if src in low:
            out.append((re.sub(src, dst, word, count=1, flags=re.I), lbl))
    m_short_a = re.search(r"([bcdfghjklmnpqrstvwxyz])a([bcdfghjklmnpqrstvwxyz])", low)
    if m_short_a and "aa" not in low:
        pos = m_short_a.start() + 1
        out.append((f"{word[:pos]}aa{word[pos + 1:]}", "Long vowel"))

    # Syllable pause split around first vowel+consonant onset
    m_syl = re.match(r"^([bcdfghjklmnpqrstvwxyz]*[aeiou]+)(.{2,})$", word, flags=re.I)
    if m_syl:
        l_part, r_part = m_syl.group(1), m_syl.group(2)
        out.append((f"{l_part}-{r_part}", "Syllable pause"))
        out.append((f"{l_part} {r_part}", "Slow split"))
    return out


def generate_edge_tts_spelling_tweaks(word: str, locale: str = "hi-IN") -> List[Dict[str, str]]:
    """
    Pure-Python ($0, < 5 ms) deterministic Edge-TTS phonetic respelling generator.
    Produces 3-5 deduplicated, locale-safe candidate tweaks distinct from `word`.
    Never strips nuqta from retroflex `ड़` (`ड+़`) or `ढ़` (`ढ+़`).
    """
    cleaned = clean_word_for_tweak_suggestions(word)
    if not cleaned:
        return []

    loc_low = str(locale or "hi-IN").strip().lower()
    if loc_low.startswith("ur"):
        lang = "ur"
        voice_hint = "ur-PK-AsadNeural"
    elif loc_low.startswith("en"):
        lang = "en"
        voice_hint = "en-IN-PrabhatNeural"
    else:
        lang = "hi"
        voice_hint = "hi-IN-MadhurNeural"

    base_cmp = normalize_devanagari_nfc(cleaned) if lang == "hi" else cleaned
    seen = {base_cmp.lower() if lang == "en" else base_cmp}
    results: List[Dict[str, str]] = []

    def _add(cand: str, label: str) -> None:
        if len(results) >= 5:
            return
        san = sanitize_edge_tts_text(cand, voice_hint).strip()
        if not san or not re.sub(r"[-\s]", "", san):
            return
        cmp_s = normalize_devanagari_nfc(san) if lang == "hi" else unicodedata.normalize("NFC", san)
        dedup_k = cmp_s.lower() if lang == "en" else cmp_s
        if dedup_k in seen:
            return
        seen.add(dedup_k)
        results.append({"spoken": cmp_s, "label": label})

    if lang == "hi":
        glided_word, _ = prepare_edge_tts_spoken_text(base_cmp, voice=voice_hint, content_mode="word")
        _add(glided_word, "Ghazal glide")

        if "-" in base_cmp or " " in base_cmp:
            parts = [p.strip() for p in re.split(r"[-\s]+", base_cmp) if p.strip()]
            if len(parts) >= 3 and parts[1] == "ए":
                _add(apply_hindi_ghazal_diction_layer(base_cmp), "Smooth compound")
                _add(" ".join(parts), "Izafat split")
                _add(f"{parts[0]} {' '.join(parts[2:])}", "Spaced")
            elif len(parts) >= 2:
                p0, rest = parts[0], " ".join(parts[1:])
                if p0.endswith("\u0947"):
                    _add(f"{p0} {rest}", "Smooth compound")
                    _add(f"{p0[:-1]} ए {rest}", "Izafat split")
                elif re.search(r"[\u0915-\u0939]\u093c?\u094d?$", p0):
                    stem0 = p0[:-1] if p0.endswith("\u094d") else p0
                    _add(f"{stem0}\u0947 {rest}", "Izafat glide")
                _add(" ".join(parts), "Spaced")
                _add(f"{p0} ए {rest}", "Izafat split")
        else:
            # Schwa / cluster easing (e.g. ज़ख़्म -> ज़ख़म, लफ़्ज़ -> लफ़ज़)
            eased_raw = _DEV_HALANT_CLUSTER_RE.sub(r"\1", base_cmp)
            if eased_raw != base_cmp:
                _add(eased_raw, "Clearer ending")

            # Nuqta contrast strictly limited to Perso-Arabic letters (NEVER ड़ / ढ़ and NEVER homographs!)
            nuqta_stripped = _PERSO_ARABIC_NUQTA_STRIP_RE.sub(r"\1", base_cmp)
            if nuqta_stripped != base_cmp and nuqta_stripped not in PROTECTED_NUQTA_HOMOGRAPHS:
                _add(nuqta_stripped, "Soft nuqta")
            elif glided_word and glided_word != base_cmp:
                glided_stripped = _PERSO_ARABIC_NUQTA_STRIP_RE.sub(r"\1", glided_word)
                if glided_stripped != base_cmp and glided_stripped not in PROTECTED_NUQTA_HOMOGRAPHS:
                    _add(glided_stripped, "Clear glide")

            # Syllable pause / slow articulation splits (base & glided)
            for cand_sp, lbl_sp in _devanagari_syllable_splits(base_cmp):
                _add(cand_sp, lbl_sp)
            if glided_word and glided_word != base_cmp and " " not in glided_word:
                for cand_sp, _ in _devanagari_syllable_splits(glided_word):
                    _add(cand_sp, "Glided split")

    elif lang == "ur":
        ur_norm = _prepare_urdu_edge_tts(base_cmp, content_mode="word")
        _add(ur_norm, "Urdu Nastaliq")
        plain_ur = _UR_AERAB_RE.sub("", base_cmp)
        if plain_ur != base_cmp:
            _add(plain_ur, "Plain Nastaliq")
        if "-" in base_cmp or " " in base_cmp:
            parts = [p.strip() for p in re.split(r"[-\s]+", plain_ur) if p.strip()]
            if len(parts) >= 2:
                _add(f"{parts[0]}\u0650 {' '.join(parts[1:])}", "Izafat zer")
                _add(f"{parts[0]} ے {' '.join(parts[1:])}", "Clear Izafat")
                _add(" ".join(parts), "Spaced")
        else:
            for cand_sp, lbl_sp in _urdu_word_splits(base_cmp):
                _add(cand_sp, lbl_sp)

    else:
        en_glided = _prepare_english_hinglish_edge_tts(base_cmp, content_mode="word")
        _add(en_glided, "Hinglish diction")
        for cand_en, lbl_en in _english_word_tweaks(base_cmp):
            _add(cand_en, lbl_en)

    return results[:5]


# ---------------------------------------------------------------------------
# Pure-Python $0 4-Language Rare-Word Auto-Detector (T9)
# ---------------------------------------------------------------------------
_UNSEEN_TOKEN_RE = re.compile(r"[^\s।॥،؛؟۔,.;:!?\"'“”‘’()\[\]{}…]+")
_COMMON_HI_UR_STOPWORDS = frozenset({
    "मैं", "तुम", "हम", "वह", "यह", "है", "हैं", "था", "थी", "थे", "हो", "हुआ", "हुई", "हुए",
    "की", "के", "का", "को", "से", "में", "पर", "ने", "भी", "ही", "तो", "और", "या", "कि",
    "अगर", "मगर", "लेकिन", "जो", "वो", "इस", "उस", "जब", "तब", "अब", "फिर", "सब", "कुछ",
    "एक", "दो", "तीन", "कोई", "नहीं", "ना", "हां", "हाँ", "जी", "दिल", "प्यार", "रात", "चाँद",
    "याद", "आँखें", "साँसें", "अपना", "अपने", "अपनी", "तुम्हें", "हमारा", "तुम्हारा", "मेरा", "मेरे", "मेरी",
    "तेरा", "तेरे", "तेरी", "उनका", "उनके", "उनकी", "करना", "होता", "होती", "होते", "सकता", "सकती",
    "میں", "تم", "ہم", "وہ", "یہ", "ہے", "ہیں", "تھا", "تھی", "تھے", "کی", "کے", "کا", "کو",
    "سے", "پر", "نے", "بھی", "ہی", "تو", "اور", "یا", "اگر", "مگر", "لیکن", "کہ", "جو", "اس",
    "جب", "تب", "اب", "پھر", "سب", "کچھ", "ایک", "دو", "کوئی", "نہیں", "ہاں", "دل", "رات", "یاد",
    "اپنا", "اپنے", "اپنی", "میرا", "میرے", "میری", "تیرا", "تیرے", "تیری",
})
_EVERYDAY_EN_DIGRAPHS = frozenset({
    "school", "book", "books", "good", "keep", "keeps", "food", "look", "looks", "looking",
    "cool", "room", "rooms", "soon", "moon", "green", "queen", "sweet", "three", "street",
    "speech", "free", "tree", "trees", "sleep", "deep", "high", "night", "light", "right",
    "sight", "might", "bright", "thought", "through", "though", "enough", "laughter", "daughter",
    "photo", "phone", "coffee", "door", "floor", "blood", "flood", "poor", "wood", "stood",
    "feel", "feels", "feet", "meet", "seen", "seem", "seems", "need", "needs", "seed", "speed",
    "quiet", "quite", "quick", "quickly", "question", "queen", "ghost", "white", "where", "which",
    "thank", "thanks", "think", "thing", "things", "something", "nothing", "everything",
})
_RARE_HI_CLUSTERS_RE = re.compile(r"[\u0915-\u0939]\u093c?\u094d[\u0915-\u0939]\u093c?\u094d[\u0915-\u0939]")
_RARE_HI_NUQTA_RE = re.compile(r"[\u0915\u0916\u0917\u091c\u092b]\u093c")
_RARE_UR_LETTERS_RE = re.compile(r"[طظصضثذغق]")
_RARE_EN_LETTERS_RE = re.compile(r"(?:^ps|^pn|^mn|^gn|eau|ois|que$|rrh|sc[eiy]|ph[aeiouy])")
_HINGLISH_AMBIG_RE = re.compile(r"(?:kh|gh|zh|ph|aa|ee|oo|q)")


def detect_unseen_candidates(
    text: str,
    locale: str = "hi-IN",
    applied_overrides: Optional[Sequence[Dict[str, Any]]] = None,
    *,
    max_items: int = 5,
) -> List[Dict[str, str]]:
    """
    Pure-Python $0 4-language rare-word detector (Hindi, Urdu, Hinglish, English).
    Returns up to `max_items` uncovered phonetically risky tokens (Owner UI only).
    """
    raw = unicodedata.normalize("NFC", re.sub(r"[\u200b\ufeff]", "", str(text or ""))).strip()
    if not raw or max_items <= 0:
        return []

    loc_low = str(locale or "hi-IN").strip().lower()
    store_loc = "ur-IN" if loc_low.startswith("ur") else ("en-IN" if loc_low.startswith("en") else "hi-IN")
    pack_lang_targets = {"ur"} if store_loc == "ur-IN" else ({"en", "hinglish"} if store_loc == "en-IN" else {"hi"})

    covered_exact: set[str] = set(_COMMON_HI_UR_STOPWORDS) | set(_HINDI_SANSKRIT_ALLOWLIST)
    covered_lower: set[str] = set(_ENGLISH_PROTECTED_WORDS) | set(_EVERYDAY_EN_DIGRAPHS)

    for ov in applied_overrides or ():
        if not isinstance(ov, dict):
            continue
        for fld in ("from", "word", "display", "to", "spoken"):
            val = normalize_indic_nfc(str(ov.get(fld) or "")).strip()
            if val:
                covered_exact.add(val)
                covered_lower.add(val.lower())

    try:
        from backend.pronunciation_store import load_auto_learned_entries, load_store_entries
        bucket = (load_store_entries() or {}).get(store_loc) or {}
        for k, entry in bucket.items():
            covered_exact.add(normalize_indic_nfc(k))
            covered_lower.add(str(k).lower())
            if isinstance(entry, dict):
                for fld in ("word", "display_word", "respelling"):
                    vv = normalize_indic_nfc(str(entry.get(fld) or "")).strip()
                    if vv:
                        covered_exact.add(vv)
                        covered_lower.add(vv.lower())
        for a_ent in (load_auto_learned_entries() or {}).values():
            if isinstance(a_ent, dict) and a_ent.get("lang") in pack_lang_targets:
                aw = normalize_indic_nfc(str(a_ent.get("word") or "")).strip()
                if aw:
                    covered_exact.add(aw)
                    covered_lower.add(aw.lower())
    except Exception:
        pass

    try:
        from backend.pronunciation_engine import load_mehfil_edge_lexicon
        pack_entries, _ = load_mehfil_edge_lexicon()
        for pe in pack_entries:
            if pe.get("lang") in pack_lang_targets:
                w = normalize_indic_nfc(pe.get("word") or "")
                if w:
                    covered_exact.add(w)
                    covered_lower.add(w.lower())
    except Exception:
        pass

    try:
        from backend.universal_phonetics import load_engine_scoped_fixes
        for wk in (load_engine_scoped_fixes(store_loc if store_loc != "ur-IN" else "ur-PK") or {}).keys():
            nw = normalize_indic_nfc(wk)
            if nw:
                covered_exact.add(nw)
                covered_lower.add(nw.lower())
    except Exception:
        pass

    seen_tokens: set[str] = set()
    results: List[Dict[str, str]] = []
    for m in _UNSEEN_TOKEN_RE.finditer(raw):
        tok = clean_word_for_tweak_suggestions(m.group(0))
        if not tok or len(tok) < 2 or tok.isdigit():
            continue
        tok_nfc = normalize_indic_nfc(tok)
        tok_low = tok_nfc.lower()
        if tok_nfc in covered_exact or tok_low in covered_lower:
            continue
        dedup_k = tok_low if _LATIN_WORD_RE.fullmatch(tok_nfc.replace("-", "")) else tok_nfc
        if dedup_k in seen_tokens:
            continue

        reason = ""
        if _DEV_BLOCK_RE.search(tok_nfc):
            if "-" in tok_nfc:
                reason = "Devanagari compound"
            elif _RARE_HI_CLUSTERS_RE.search(tok_nfc):
                reason = "Rare conjunct cluster"
            elif _RARE_HI_NUQTA_RE.search(tok_nfc):
                reason = "Perso-Arabic nuqta word"
            elif len(tok_nfc) >= 8 and "\u094d" in tok_nfc:
                reason = "Long clustered word"
        elif _URDU_BLOCK_RE.search(tok_nfc):
            if "-" in tok_nfc:
                reason = "Urdu compound"
            elif not _UR_AERAB_RE.search(tok_nfc) and len(tok_nfc) >= 6 and _RARE_UR_LETTERS_RE.search(tok_nfc):
                reason = "Unvoweled Urdu loan"
        elif re.fullmatch(r"[A-Za-z][A-Za-z0-9'\-]*", tok_nfc):
            if "-" in tok_nfc and len(tok_nfc) >= 5:
                reason = "Hyphenated compound"
            elif _RARE_EN_LETTERS_RE.search(tok_low) or (len(tok_low) >= 10 and not tok_low.endswith(("tion", "ment", "ness", "ing"))):
                reason = "Literary English word"
            elif _HINGLISH_AMBIG_RE.search(tok_low) and not is_protected_english_word(tok_low) and len(tok_low) >= 4:
                reason = "Hinglish phonetic word"

        if reason:
            seen_tokens.add(dedup_k)
            results.append({"word": tok_nfc, "reason": reason})
            if len(results) >= max_items:
                break

    return results

