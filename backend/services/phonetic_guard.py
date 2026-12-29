"""
Mehfil Voice Studio — Single Source of Truth for Indic Unicode, Homograph Protection,
Minimal-Intervention Engine IPA, Poetic Izafat Smoothing & Single-Pass SSML Serialization.

Pure stdlib module (zero heavy imports, zero network/disk I/O on import) so COLD_START_HEAVY
remains strictly []. Never mutates displayed UI poem text — used solely on pre-TTS strings.
"""

from __future__ import annotations

import html
import re
import unicodedata
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple
from xml.sax.saxutils import escape as xml_escape

# ---------------------------------------------------------------------------
# 1. Unicode & Devanagari Normalization + Safe Devanagari Word Boundaries
# ---------------------------------------------------------------------------

# Strip zero-width spaces, BOM, and stray soft hyphens copied from rich editors,
# strictly PRESERVING legitimate ZWNJ (\u200C) and ZWJ (\u200D) inside conjuncts.
_INVISIBLE_GARBAGE_TRANS = str.maketrans({
    "\u200b": "",
    "\ufeff": "",
    "\u00ad": "",
})

# Precomposed Devanagari nuqta blocks (U+0958..U+095F) decomposed cleanly to base + U+093C.
# Keeping canonical decomposed base + U+093C matches Python NFC behavior AND satisfies
# strict zero-U+0958..U+095F output hygiene across Edge-TTS / Chirp / Azure pipelines.
_PRECOMPOSED_NUQTA_TRANS = str.maketrans({
    "\u0958": "\u0915\u093c",  # क़ -> क + ़
    "\u0959": "\u0916\u093c",  # ख़ -> ख + ़
    "\u095a": "\u0917\u093c",  # ग़ -> ग + ़
    "\u095b": "\u091c\u093c",  # ज़ -> ज + ़
    "\u095c": "\u0921\u093c",  # ड़ -> ड + ़
    "\u095d": "\u0922\u093c",  # ढ़ -> ढ + ़
    "\u095e": "\u092b\u093c",  # फ़ -> फ + ़
    "\u095f": "\u092f\u093c",  # य़ -> य + ़
})

# Repair reversed combining mark order copied from broken fonts/IMEs:
# e.g., जा + ़ (ज + \u093E + \u093C) -> ज़ा (ज + \u093C + \u093E)
_REVERSED_NUQTA_RE = re.compile(
    r"([\u0915-\u0939])([\u093e-\u094d\u0962\u0963\u0901-\u0903]+)(\u093c+)"
)
_DUP_NUQTA_RE = re.compile(r"\u093c+")

DEV_BOUNDARY_LEFT = r"(?<![\u0900-\u097F])"
DEV_BOUNDARY_RIGHT = r"(?![\u0900-\u097F])"

INDIC_WORD_CHAR_CLASS = (
    r"A-Za-z0-9\u0900-\u097F\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF"
    r"\uFB50-\uFDFF\uFE70-\uFEFF\u200C\u200D'"
)
INDIC_BOUNDARY_LEFT = rf"(?<![{INDIC_WORD_CHAR_CLASS}])"
INDIC_BOUNDARY_RIGHT = rf"(?![{INDIC_WORD_CHAR_CLASS}])"

_DASH_VARIANT_RE = re.compile(r"[\u2010\u2011\u2012\u2013\u2014\u2015\u2212]")


def normalize_devanagari_for_tts(text: Any) -> str:
    """
    Canonicalizes text for all TTS engines and pronunciation dictionaries:
      1. Strips invisible copy-paste garbage (\\u200B, \\uFEFF, \\u00AD) while keeping ZWNJ/ZWJ.
      2. Repairs reversed combining order (consonant + matra/bindu + ़ -> consonant + ़ + matra/bindu).
      3. Applies Unicode NFC + canonicalizes all U+0958..U+095F nuqta codepoints cleanly.
      4. Collapses duplicate consecutive nuqta marks (़़ -> ़).
    Never mutates displayed UI strings; called only on synthesis/lookup copies.
    """
    raw = str(text or "")
    if not raw:
        return ""
    s = raw.translate(_INVISIBLE_GARBAGE_TRANS)
    s = s.translate(_PRECOMPOSED_NUQTA_TRANS)
    s = _REVERSED_NUQTA_RE.sub("\\1\u093c\\2", s)
    s = unicodedata.normalize("NFC", s).translate(_PRECOMPOSED_NUQTA_TRANS)
    return _DUP_NUQTA_RE.sub("\u093c", s)


def strip_devanagari_nuqta(text: Any) -> str:
    """Returns canonical NFC Devanagari with combining nuqta (U+093C) removed."""
    norm = normalize_devanagari_for_tts(text)
    if not norm:
        return ""
    return unicodedata.normalize("NFC", norm.replace("\u093c", ""))


def normalize_dashes_for_tts(text: Any) -> str:
    return _DASH_VARIANT_RE.sub("-", str(text or ""))


def has_devanagari_z_nuqta(text: Any) -> bool:
    s = normalize_devanagari_for_tts(text)
    return "\u091c\u093c" in s or "\u095b" in s


def has_any_nuqta(text: Any) -> bool:
    s = normalize_devanagari_for_tts(text)
    return "\u093c" in s or any("\u0958" <= ch <= "\u095f" for ch in str(text or ""))


def compile_devanagari_word_pattern(words: Iterable[str]) -> Optional[re.Pattern]:
    """Builds a Devanagari-boundary-safe compiled pattern (NEVER Python \\b)."""
    uniq = sorted(
        {normalize_devanagari_for_tts(w).strip() for w in words if str(w or "").strip()},
        key=len,
        reverse=True,
    )
    if not uniq:
        return None
    return re.compile(rf"{DEV_BOUNDARY_LEFT}(?:{'|'.join(re.escape(u) for u in uniq)}){DEV_BOUNDARY_RIGHT}")


# ---------------------------------------------------------------------------
# 2. Protected Plain Homographs & Inflections (NEVER auto-converted to nuqta)
# ---------------------------------------------------------------------------

_RAW_PROTECTED_PLAIN_HOMOGRAPHS: Tuple[str, ...] = (
    # Plain ज (/dʒ/ as in Jar) — decorate, kingdom, war, old age, freeze/curdle, elephant, pride, sharp
    "सज", "सजा", "सजी", "सजे", "सजना", "सजनी", "सजता", "सजती", "सजते", "सजतीं",
    "सजाया", "सजाई", "सजाए", "सजाएँ", "सजाएं", "सजाना", "सजाकर", "सजावट", "सजाओ",
    "राज", "राजा", "रानी", "राज्य",
    "जरा",
    "जमाना", "जमाने", "जमानों", "जमा", "जमी", "जमे",
    "गज",
    "नाज",
    "तेज",
    "शहजादा", "जिगर", "माजरा", "मोहताज", "मोहताजी",
    "साज", "साजों", "बाज",
    # Plain फ (/pʰ/ aspirated Ph) — snake hood, flower, again, fruit, slip
    "फन", "फूल", "फूलों", "फूली", "फूले", "फिर", "फल", "फलों",
    "फिसल", "फिसला", "फिसली", "फिसले", "फिसलना",
    # Plain क (/k/) — gaze/stare
    "ताक", "ताकना", "ताकता", "ताकती", "ताकते",
    # Other standard protected Hindi homographs
    "खाना", "खाने", "जंग",
)

PROTECTED_PLAIN_HOMOGRAPHS: frozenset[str] = frozenset(
    normalize_devanagari_for_tts(w) for w in _RAW_PROTECTED_PLAIN_HOMOGRAPHS
)
# Backward-compatible export alias used by existing modules/tests
PROTECTED_NUQTA_HOMOGRAPHS: frozenset[str] = PROTECTED_PLAIN_HOMOGRAPHS

_EXPLICIT_NUQTA_HOMOGRAPH_COUNTERPARTS: frozenset[str] = frozenset(
    normalize_devanagari_for_tts(w)
    for w in (
        "सज़ा", "सज़ाएँ", "सज़ाएं",
        "राज़",
        "ज़रा",
        "ज़माना", "ज़माने", "ज़मानों", "ज़मा",
        "गज़",
        "नाज़",
        "तेज़",
        "साज़", "साज़ों", "बाज़",
        "ज़ंग",
        "फ़न", "ताक़",
        "ख़ाना", "ख़ाने",
        "ज़िगर", "माज़रा", "मोहताज़", "शहज़ादा",
    )
)

# Plain stems whose nuqta-stripped minimal pairs must never be crossed in lookup/seed
_PROTECTED_STEMS_FOR_NUQTA_COLLISION: frozenset[str] = frozenset(
    strip_devanagari_nuqta(w) for w in PROTECTED_PLAIN_HOMOGRAPHS
)


def is_protected_plain_homograph(word: Any) -> bool:
    """Returns True if `word` is an exact protected plain Hindi homograph (without nuqta)."""
    clean = normalize_devanagari_for_tts(word).strip()
    return clean in PROTECTED_PLAIN_HOMOGRAPHS


def is_cross_homograph_pair(query: Any, candidate: Any) -> bool:
    """
    Returns True if `query` and `candidate` differ ONLY by nuqta on a protected
    minimal-pair homograph (in EITHER direction: `सजा <-> सज़ा`, `राज <-> राज़`,
    `जरा <-> ज़रा`, `जमाना <-> ज़माना`, `फन <-> फ़न`, `तेज <-> तेज़`, etc.)
    so dictionary lookup / seed fallback NEVER silently flips plain <-> nuqta.
    Also blocks explicit-nuqta Urdu queries (`फ़र्ज़`, `ज़ंग`, `हज़ार`, `ख़ज़ाना`, `रोज़`,
    `नब्ज़`, `मर्ज़`, `अर्ज़`, `ख़ाना`) from matching bare non-nuqta forms (`फर्ज`, `जंग`, ...).
    """
    q = normalize_devanagari_for_tts(query).strip()
    c = normalize_devanagari_for_tts(candidate).strip()
    if not q or not c or q == c:
        return False
    q_s = strip_devanagari_nuqta(q)
    c_s = strip_devanagari_nuqta(c)
    if q_s != c_s:
        return False
    if q in PROTECTED_PLAIN_HOMOGRAPHS or c in PROTECTED_PLAIN_HOMOGRAPHS:
        return True
    if q in _EXPLICIT_NUQTA_HOMOGRAPH_COUNTERPARTS or c in _EXPLICIT_NUQTA_HOMOGRAPH_COUNTERPARTS:
        return True
    if q_s in _PROTECTED_STEMS_FOR_NUQTA_COLLISION:
        return True
    # Preserve explicit user-typed nuqta when candidate omits nuqta on the exact same stem
    if has_any_nuqta(q) and not has_any_nuqta(c):
        return True
    return False


# ---------------------------------------------------------------------------
# 3. Engine-Validated Minimal-Intervention hi-IN IPA Map
# ---------------------------------------------------------------------------
# Kept strictly minimal so clean NFC Devanagari preserves natural neural prosody.
# Symbols adhere strictly to validated Google Cloud TTS & Azure AI Speech hi-IN sets
# (ZERO combining dental U+032A or tie-bar U+0361 glyphs).

GOOGLE_HI_IN_IPA_SYMBOLS: frozenset[str] = frozenset(
    "aəɪiʊuɛeɔoɑdʒtʃzpʰfbpmʋvrɾɽlsʃʂkqxyɡɣɳɲŋʈɖtdnhɦjˈ.ː"
)
AZURE_HI_IN_IPA_SYMBOLS: frozenset[str] = frozenset(
    "aəɪiʊuɛeɔoɑdʒtʃzpʰfbpmʋvrɾɽlsʃʂkqxyɡɣɳɲŋʈɖtdnhɦjˈ.ː"
)

_UNSUPPORTED_DIACRITIC_RE = re.compile(r"[\u032a\u0361\u032f\u0329]")
_XML_DANGEROUS_IPA_RE = re.compile(r"[<>\r\n\"']")


def sanitize_engine_ipa(ipa: Any, *, engine: str = "google", allow_user_tilde: bool = True) -> str:
    """Sanitizes IPA strings cleanly for Google customPronunciations / Azure <phoneme>."""
    s = _XML_DANGEROUS_IPA_RE.sub("", str(ipa or "")).strip().strip("/[] ")
    if not s:
        return ""
    s = _UNSUPPORTED_DIACRITIC_RE.sub("", s)
    # Strip combining diacritics except optional nasal tilde U+0303 when explicitly provided
    out_chars: List[str] = []
    allowed_set = GOOGLE_HI_IN_IPA_SYMBOLS if str(engine).startswith("google") else AZURE_HI_IN_IPA_SYMBOLS
    for ch in s:
        if unicodedata.category(ch) == "Mn":
            if allow_user_tilde and ch == "\u0303":
                out_chars.append(ch)
            continue
        out_chars.append(ch)
    cleaned = "".join(out_chars).strip()
    if not cleaned:
        return ""
    # Validate all characters are known IPA glyphs (allow ASCII fallback phonemes from user input if needed)
    for ch in cleaned:
        if ch == "\u0303" and allow_user_tilde:
            continue
        if ch not in allowed_set and not ("a" <= ch <= "z"):
            return ""
    return cleaned


# High-risk minimal pairs & core shayari nuqta words ONLY (never over-tags ordinary text)
HOMOGRAPH_MINIMAL_PAIR_IPA: Dict[str, str] = {
    # Plain ज (/dʒ/ as in Jar) — prevents Swara/Neural G2P z-drift on सजा/सजी/सजे/राज/जरा
    "सज": "sədʒ",
    "सजा": "sə.dʒɑː",
    "सजी": "sə.dʒiː",
    "सजे": "sə.dʒeː",
    "सजना": "sədʒ.nɑː",
    "सजनी": "sədʒ.niː",
    "सजता": "sədʒ.tɑː",
    "सजती": "sədʒ.tiː",
    "सजते": "sədʒ.teː",
    "सजाया": "sə.dʒɑː.jɑː",
    "सजाई": "sə.dʒɑː.iː",
    "सजाए": "sə.dʒɑː.eː",
    "सजाएँ": "sə.dʒɑː.eːn",
    "सजाएं": "sə.dʒɑː.eːn",
    "सजाना": "sə.dʒɑː.nɑː",
    "सजाकर": "sə.dʒɑː.kər",
    "सजावट": "sə.dʒɑː.ʋəʈ",
    "सजाओ": "sə.dʒɑː.oː",
    "राज": "rɑːdʒ",
    "राजा": "rɑː.dʒɑː",
    "जरा": "dʒə.rɑː",
    "जमाना": "dʒə.mɑː.nɑː",
    "जमाने": "dʒə.mɑː.neː",
    "जमा": "dʒə.mɑː",
    "जमी": "dʒə.miː",
    "जमे": "dʒə.meː",
    "गज": "ɡədʒ",
    "नाज": "nɑːdʒ",
    "तेज": "teːdʒ",
    "जंग": "dʒəŋɡ",
    "साज": "sɑːdʒ",
    "साजों": "sɑː.dʒoːn",
    "बाज": "bɑːdʒ",
    # Explicit nuqta ज़ (/z/ as in Zara)
    "सज़ा": "sə.zɑː",
    "सज़ाएँ": "sə.zɑː.eːn",
    "सज़ाएं": "sə.zɑː.eːn",
    "राज़": "rɑːz",
    "ज़रा": "zə.rɑː",
    "ज़माना": "zə.mɑː.nɑː",
    "ज़माने": "zə.mɑː.neː",
    "ज़मा": "zə.mɑː",
    "गज़": "ɡəz",
    "नाज़": "nɑːz",
    "तेज़": "teːz",
    "ज़ंग": "zəŋɡ",
    "साज़": "sɑːz",
    "साज़ों": "sɑː.zoːn",
    "बाज़": "bɑːz",
    # Plain फ (/pʰ/) vs Nuqta फ़ (/f/)
    "फन": "pʰən",
    "फूल": "pʰuːl",
    "फूलों": "pʰuː.loːn",
    "फूली": "pʰuː.liː",
    "फूले": "pʰuː.leː",
    "फिर": "pʰɪr",
    "फल": "pʰəl",
    "फलों": "pʰə.loːn",
    "फिसल": "pʰɪ.səl",
    "फ़न": "fən",
    "फ़र्ज़": "fərz",
    "फ़ैसला": "fɛːs.lɑː",
    "फ़िज़ा": "fɪ.zɑː",
    # Plain क (/k/) vs Nuqta क़ (/q/)
    "ताक": "tɑːk",
    "ताकना": "tɑːk.nɑː",
    "ताक़": "tɑːq",
    "क़यामत": "qə.jɑː.mət",
    "क़लम": "qə.ləm",
    "क़दम": "qə.dəm",
    "क़िस्मत": "qɪs.mət",
    "इश्क़": "ɪʃq",
    "वक़्त": "ʋəqt",
    # Core high-impact shayari nuqta words
    "ख़ामोशी": "xɑː.moː.ʃiː",
    "ग़ज़ल": "ɣə.zəl",
    "ग़म": "ɣəm",
    "ज़िंदगी": "zɪn.də.ɡiː",
    "नज़र": "nə.zər",
    "आवाज़": "ɑː.ʋɑːz",
    "अंदाज़": "ən.dɑːz",
    "ख़्वाब": "xʋɑːb",
    "तारीफ़": "tɑː.riːf",
    "ख़ुदा": "xʊ.dɑː",
    "ग़ुरूर": "ɣʊ.ruːr",
    "बाग़": "bɑːɣ",
    "मंज़िल": "mən.zɪl",
    "गुज़ारिश": "ɡʊ.zɑː.rɪʃ",
}


def get_engine_validated_ipa_map(engine: str = "google-chirp3-hd", locale: str = "hi-IN") -> Dict[str, str]:
    """Returns validated minimal-intervention IPA overrides strictly for supported hi-IN locale."""
    loc_low = str(locale or "hi-IN").strip().lower()
    if not loc_low.startswith("hi-"):
        return {}
    eng_key = "google" if "chirp" in str(engine).lower() or "google" in str(engine).lower() else "azure"
    out: Dict[str, str] = {}
    for w, ph in HOMOGRAPH_MINIMAL_PAIR_IPA.items():
        nw = normalize_devanagari_for_tts(w)
        nph = sanitize_engine_ipa(ph, engine=eng_key, allow_user_tilde=False)
        if nw and nph:
            out[nw] = nph
    return out


# ---------------------------------------------------------------------------
# 4. Synthesis-Only Poetic Izafat & Reduplicative Hyphen Smoothing
# ---------------------------------------------------------------------------

_RE_WAO_CONSONANT = re.compile(
    r"([\u0915-\u0939](?:\u093c)?)\u094d?\s*[-\u2010-\u2015\u2212]+\s*ओ\s*[-\u2010-\u2015\u2212]+\s*([^\s,।॥?!…۔،؛؟]+)"
)
_RE_WAO_VOWEL = re.compile(
    r"([\u093e-\u094c\u0905-\u0914][\u0901\u0902]?)\s*[-\u2010-\u2015\u2212]+\s*ओ\s*[-\u2010-\u2015\u2212]+\s*([^\s,।॥?!…۔،؛؟]+)"
)
_RE_IZAFAT_VOWEL = re.compile(
    r"([\u093e\u093f\u0940\u0941\u0942\u0947\u0948\u094b\u094c\u0905-\u0914][\u0901\u0902]?)\s*[-\u2010-\u2015\u2212]+\s*ए\s*[-\u2010-\u2015\u2212]+\s*([^\s,।॥?!…۔،؛؟]+)"
)
_RE_IZAFAT_CONSONANT = re.compile(
    r"([\u0915-\u0939](?:\u093c)?)\u094d?\s*[-\u2010-\u2015\u2212]+\s*ए\s*[-\u2010-\u2015\u2212]+\s*([^\s,।॥?!…۔،؛؟]+)"
)
# Smooth remaining non-izafat Devanagari hyphens (e.g., धीरे-धीरे, पल-पल, सज-धज, आस-पास)
# into clean single spaces so TTS speaks two flowing words rather than robotic stops or merged words.
_RE_DEV_COMPOUND_HYPHEN = re.compile(
    r"(?<=[\u0900-\u097F])\s*[-\u2010-\u2015\u2212]+\s*(?=[\u0900-\u097F])"
)


def smooth_izafat_for_tts(text: Any) -> str:
    """
    Synthesis-only poetic -ए- / -ओ- izafat smoothing and reduplicative hyphen cleanup:
      - दर्द-ए-दिल -> दर्दे दिल, शब-ए-ग़म -> शबे ग़म, महफ़िल-ए-सुख़न -> महफ़िले सुख़न
      - सदा-ए-दिल -> सदाये दिल, दिल-ओ-जाँ -> दिलो जाँ, राज़-ए-दिल -> राज़े दिल
      - धीरे-धीरे -> धीरे धीरे, पल-पल -> पल पल, सज-धज -> सज धज (NEVER धीरेधीरे)
    Leaves visible displayed text completely untouched.
    """
    raw = normalize_devanagari_for_tts(text)
    if not raw or not raw.strip():
        return raw
    norm = raw
    for _ in range(3):
        prev = norm
        norm = _RE_WAO_CONSONANT.sub(r"\1ो \2", norm)
        norm = _RE_WAO_VOWEL.sub(r"\1ओ \2", norm)
        norm = _RE_IZAFAT_VOWEL.sub(r"\1ये \2", norm)
        norm = _RE_IZAFAT_CONSONANT.sub(r"\1े \2", norm)
        if norm == prev:
            break
    norm = _RE_DEV_COMPOUND_HYPHEN.sub(" ", norm)
    return re.sub(r"[ \t]{2,}", " ", norm)


# ---------------------------------------------------------------------------
# 5. Single-Pass Engine Serialization (Zero Double-Escaping)
# ---------------------------------------------------------------------------

def render_single_pass_ssml(
    text: str,
    *,
    ipa_map: Optional[Mapping[str, str]] = None,
    line_break_ms: int = 450,
    stanza_break_ms: int = 850,
    ellipsis_break_ms: int = 380,
    content_format: str = "poem",
    engine: str = "azure-f0",
    preserve_newlines: bool = False,
) -> str:
    """
    Single-pass SSML body tokenizer:
      - Normalizes input text ONCE before serialization.
      - Tokenizes plain spans, ellipsis pauses, and matched IPA tokens in ONE pass.
      - XML-escapes ONLY plain text segments; wraps IPA tokens ONCE in
        `<phoneme alphabet="ipa" ph="...">word</phoneme>`.
      - Zero double-escaping (`&lt;phoneme&gt;` impossible).
    """
    clean = normalize_devanagari_for_tts(str(text or "").replace("\r\n", "\n").replace("\r", "\n")).strip()
    if not clean:
        return ""

    fmt = "story" if str(content_format or "").strip().lower() == "story" else "poem"
    valid_ipa: Dict[str, str] = {}
    for k, v in (ipa_map or {}).items():
        ck = normalize_dashes_for_tts(normalize_devanagari_for_tts(k)).strip()
        cv = sanitize_engine_ipa(v, engine=engine, allow_user_tilde=True)
        if ck and cv:
            valid_ipa[ck] = cv

    phoneme_re: Optional[re.Pattern] = None
    if valid_ipa:
        dash_alt = r"[-\u2010\u2011\u2012\u2013\u2014\u2015\u2212]"
        parts = [
            "".join(dash_alt if ch == "-" else re.escape(ch) for ch in pk)
            for pk in sorted(valid_ipa.keys(), key=len, reverse=True)
        ]
        phoneme_re = re.compile(rf"{INDIC_BOUNDARY_LEFT}(?:{'|'.join(parts)}){INDIC_BOUNDARY_RIGHT}")

    e_break = f'<break time="{max(120, int(ellipsis_break_ms))}ms"/>'

    def _emit_plain(span: str) -> str:
        if ellipsis_break_ms <= 0:
            return xml_escape(span)
        bits: List[str] = []
        last = 0
        for em in re.finditer(r"\s*(?:…|\.{3,})\s*", span):
            s_i, e_i = em.span()
            if s_i > last:
                bits.append(xml_escape(span[last:s_i]))
            bits.append(e_break)
            last = e_i
        if last < len(span):
            bits.append(xml_escape(span[last:]))
        return "".join(bits)

    def _emit_line(line_txt: str) -> str:
        if phoneme_re is None:
            return _emit_plain(line_txt)
        parts_out: List[str] = []
        pos = 0
        for m in phoneme_re.finditer(line_txt):
            st, en = m.span()
            if st > pos:
                parts_out.append(_emit_plain(line_txt[pos:st]))
            tok = m.group(0)
            ph = valid_ipa.get(normalize_dashes_for_tts(normalize_devanagari_for_tts(tok)))
            if ph:
                parts_out.append(f'<phoneme alphabet="ipa" ph="{html.escape(ph, quote=True)}">{xml_escape(tok)}</phoneme>')
            else:
                parts_out.append(xml_escape(tok))
            pos = en
        if pos < len(line_txt):
            parts_out.append(_emit_plain(line_txt[pos:]))
        return "".join(parts_out)

    if preserve_newlines:
        return "\n".join(_emit_line(ln) for ln in clean.split("\n"))

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n+", clean) if p.strip()]
    para_xml: List[str] = []
    l_join = f'<break time="{int(line_break_ms)}ms"/>' if line_break_ms > 0 else " "
    s_join = f'<break time="{int(stanza_break_ms)}ms"/>' if stanza_break_ms > 0 else " "

    for p in paragraphs:
        if fmt == "story":
            joined_p = re.sub(r"[ \t]*\n[ \t]*", " ", p).strip()
            para_xml.append(_emit_line(joined_p))
        else:
            lines = [ln.strip() for ln in p.split("\n") if ln.strip()]
            para_xml.append(l_join.join(_emit_line(ln) for ln in lines))

    return s_join.join(para_xml)


def strip_all_ssml_for_plain_engine(text: Any) -> str:
    """Guarantees ZERO <phoneme>, <break>, or XML tags leak into non-SSML engines."""
    s = html.unescape(str(text or ""))
    s = re.sub(r"<[^>]{1,300}>", " ", s)
    s = normalize_devanagari_for_tts(s)
    return re.sub(r"[ \t]{2,}", " ", s).strip()
