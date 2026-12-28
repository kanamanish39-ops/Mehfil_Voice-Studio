import re
import unicodedata
from typing import Optional, Dict, Any, List

# Regex for script identification
LATIN_REGEX = re.compile(r'[a-zA-Z]')
DEVANAGARI_REGEX = re.compile(r'[\u0900-\u097F]')

def format_edge_prosody(rate_pct: int, pitch_hz: int) -> tuple[str, str]:
    r"""
    Formats rate and pitch strictly with mandatory leading '+' or '-' sign
    as required by edge-tts regex r'^[+-]\d+%$' and r'^[+-]\d+Hz$'.
    Edge-TTS will fail or ignore values passed without explicit +/- sign.
    """
    rate_str = f"{int(rate_pct):+d}%"
    pitch_str = f"{int(pitch_hz):+d}Hz"
    return rate_str, pitch_str

def normalize_nuqtas(text: str) -> str:
    """
    Normalizes Devanagari text to canonical Unicode (NFC),
    converting precomposed nuqta glyphs (0x958-0x95E) into standard base + nukta (\u093C),
    and collapsing any duplicate consecutive nuktas.
    """
    if not text:
        return text
    text = unicodedata.normalize('NFC', text)
    text = re.sub(r'\u093c+', '\u093c', text)
    return text

# Comprehensive Casual Hinglish Poetic & Everyday Vocabulary
# Guarantees everyday words and poetic terms convert cleanly without broken halants
HINGLISH_POETIC_DICTIONARY = [
    # Multi-word poetic compounds (Must run before single words)
    (r'\b(?:na|naa)\s+raha\b', 'ना रहा'),
    (r'\b(?:na|naa)\s+rahe\b', 'ना रहे'),
    (r'\b(?:na|naa)\s+rahi\b', 'ना रही'),
    (r'\b(?:na|naa)\s+mila\b', 'ना मिला'),
    (r'\b(?:na|naa)\s+tha\b', 'ना था'),
    (r'\b(?:na|naa)\s+thi\b', 'ना थी'),
    (r'\bsaath\s+(?:chhootna|chootna|chhutna|chhoote)\b', 'साथ छूटना'),
    (r'\bakele\s+rehna\b', 'अकेले रहना'),
    (r'\bakela\s+rehna\b', 'अकेला रहना'),
    (r'\bke\s+peeche\b', 'के पीछे'),
    (r'\bke\s+piche\b', 'के पीछे'),
    (r'\bke\s+paas\b', 'के पास'),
    (r'\bke\s+pas\b', 'के पास'),
    (r'\bkhuli\s+kitaab\b', 'खुली किताब'),
    (r'\bkhuli\s+kitab\b', 'खुली किताब'),
    (r'\bchupke\s+chupke\b', 'चुपके चुपके'),
    (r'\bdheere\s+dheere\b', 'धीरे धीरे'),
    (r'\bapna\s+(?:zaroor|zarur)\b', 'अपना ज़रूर'),
    (r'\baaj\s+bhi\b', 'आज भी'),
    (r'\bab\s+bhi\b', 'अब भी'),
    (r'\bphir\s+bhi\b', 'फिर भी'),
    (r'\bkab\s+tak\b', 'कब तक'),
    (r'\bjab\s+tak\b', 'जब तक'),
    (r'\btab\s+tak\b', 'तब तक'),

    # High-Priority Everyday & Poetic Words (Required by spec)
    (r'\b(?:peeche|piche)\b', 'पीछे'),
    (r'\b(?:aage|age)\b', 'आगे'),
    (r'\bkhuli\b', 'खुली'),
    (r'\bkhula\b', 'खुला'),
    (r'\bkhule\b', 'खुले'),
    (r'\bkhulna\b', 'खुलना'),
    (r'\bsirf\b', 'सिर्फ़'),
    (r'\b(?:kitaab|kitab)\b', 'किताब'),
    (r'\b(?:kitaabon|kitabon)\b', 'किताबों'),
    (r'\brooh\b', 'रूह'),
    (r'\b(?:dafan|dafann)\b', 'दफ़न'),
    (r'\b(?:jazbaat|jazbat)\b', 'जज़्बात'),
    (r'\bjajbaat\b', 'जज्बात'),
    (r'\b(?:takraar|takrar)\b', 'तकरार'),
    (r'\b(?:chhootna|chootna|chhutna)\b', 'छूटना'),
    (r'\b(?:dastoor|dastur)\b', 'दस्तूर'),
    (r'\b(?:ghuroor|guroor)\b', 'ग़ुरूर'),
    (r'\b(?:zid|zidd)\b', 'ज़िद'),
    (r'\bziddi\b', 'ज़िद्दी'),
    (r'\bjigar\b', 'जिगर'),
    (r'\b(?:zaroor|zarur)\b', 'ज़रूर'),
    (r'\b(?:zaroorat|zarurat)\b', 'ज़रूरत'),
    (r'\b(?:zaroori|zaruri)\b', 'ज़रूरी'),
    (r'\bkhud\b', 'ख़ुद'),
    (r'\bkhudi\b', 'ख़ुदी'),
    (r'\bkhuda\b', 'ख़ुदा'),
    (r'\braaz\b', 'राज़'),
    (r'\braaj\b', 'राज'),
    (r'\bhain\b', 'हैं'),
    (r'\bhai\b', 'है'),
    (r'\b(?:nahin|nahi|nhi)\b', 'नहीं'),
    (r'\b(?:yahan|yahaan)\b', 'यहाँ'),
    (r'\b(?:wahan|wahaan)\b', 'वहाँ'),
    (r'\b(?:kahan|kahaan)\b', 'कहाँ'),
    (r'\b(?:jahan|jahaan)\b', 'जहाँ'),
    (r'\b(?:kuch|kuchh)\b', 'कुछ'),
    (r'\bhum\b', 'हम'),
    (r'\bhamein\b', 'हमें'),
    (r'\bhamara\b', 'हमारा'),
    (r'\bhamari\b', 'हमारी'),
    (r'\bhamare\b', 'हमारे'),
    (r'\btum\b', 'तुम'),
    (r'\btumhein\b', 'तुम्हें'),
    (r'\btumhara\b', 'तुम्हारा'),
    (r'\btumhari\b', 'तुम्हारी'),
    (r'\btumhare\b', 'तुम्हारे'),
    (r'\bmera\b', 'मेरा'),
    (r'\bmeri\b', 'मेरी'),
    (r'\bmere\b', 'मेरे'),
    (r'\btera\b', 'तेरा'),
    (r'\bteri\b', 'तेरी'),
    (r'\btere\b', 'तेरे'),
    (r'\baaj\b', 'आज'),
    (r'\bkal\b', 'कल'),
    (r'\bpal\b', 'पल'),
    (r'\bab\b', 'अब'),
    (r'\btab\b', 'तब'),
    (r'\bjab\b', 'जब'),
    (r'\bkab\b', 'कब'),
    (r'\bsab\b', 'सब'),
    (r'\bek\b', 'एक'),
    (r'\bdo\b', 'दो'),
    (r'\bkoi\b', 'कोई'),
    (r'\bkisi\b', 'किसी'),
    (r'\bapna\b', 'अपना'),
    (r'\bapni\b', 'अपनी'),
    (r'\bapne\b', 'अपने'),
    (r'\bnaam\b', 'नाम'),
    (r'\bkaam\b', 'काम'),
    (r'\bbaat\b', 'बात'),
    (r'\bbaatein\b', 'बातें'),
    (r'\b(?:muskan|muskaan)\b', 'मुस्कान'),
    (r'\b(?:khwaab|khwab)\b', 'ख़्वाब'),
    (r'\b(?:khwaabon|khwabon)\b', 'ख़्वाबों'),
    (r'\bkhamoshi\b', 'ख़ामोशी'),
    (r'\bkhamosh\b', 'ख़ामोश'),
    (r'\b(?:khayal|khayaal)\b', 'ख़याल'),
    (r'\b(?:khayalon|khayaalon)\b', 'ख़यालों'),
    (r'\b(?:gham|gamo|gamon)\b', 'ग़मों'),
    (r'\bgham\b', 'ग़म'),
    (r'\b(?:ghazal|gazal)\b', 'ग़ज़ल'),
    (r'\b(?:ghazlein|ghazlen|gazlein)\b', 'ग़ज़लें'),
    (r'\b(?:galat|ghalat)\b', 'ग़लत'),
    (r'\bfursat\b', 'फ़ुर्सत'),
    (r'\b(?:fana|fanaa)\b', 'फ़ना'),
    (r'\b(?:faasle|fasle)\b', 'फ़ासले'),
    (r'\b(?:faasla|fasla)\b', 'फ़ासला'),
    (r'\bfareb\b', 'फ़रेब'),
    (r'\bfalak\b', 'फ़लक'),
    (r'\b(?:faisla|faisle)\b', 'फ़ैसला'),
    (r'\b(?:bewafa|bewafaa)\b', 'बेवफ़ा'),
    (r'\b(?:bewafai|bewafaai)\b', 'बेवफ़ाई'),
    (r'\bwafa\b', 'वफ़ा'),
    (r'\bfikr\b', 'फ़िक्र'),
    (r'\b(?:afsos|afsoos)\b', 'अफ़सोस'),
    (r'\b(?:shikwa|shikwe)\b', 'शिकवा'),
    (r'\bsukoon\b', 'सुकून'),
    (r'\bdard\b', 'दर्द'),
    (r'\b(?:muhabbat|mohabbat)\b', 'मोहब्बत'),
    (r'\b(?:pyar|pyaar)\b', 'प्यार'),
    (r'\b(?:ehsaas|ahsaas)\b', 'एहसास'),
    (r'\blafz\b', 'लफ़्ज़'),
    (r'\b(?:alfaaz|alfaz)\b', 'अल्फ़ाज़'),
    (r'\b(?:nazar|nazzar)\b', 'नज़र'),
    (r'\b(?:nazrein|nazren|nazre)\b', 'नज़रें'),
    (r'\b(?:intezaar|intizar|intezar)\b', 'इंतज़ार'),
    (r'\b(?:taqdeer|takdeer)\b', 'तक़दीर'),
    (r'\b(?:qismat|kismat)\b', 'क़िस्मत'),
    (r'\b(?:qareeb|kareeb)\b', 'क़रीब'),
    (r'\b(?:qadam|kadam)\b', 'क़दम'),
    (r'\b(?:qasam|kasam)\b', 'क़सम'),
    (r'\b(?:qayamat|qayaamat|kayamat|kayaamat)\b', 'क़यामत'),
    (r'\b(?:saza|sazaa)\b', 'सज़ा'),
    (r'\b(?:sazaayein|sazayein)\b', 'सज़ाएँ'),
    (r'\b(?:saja|sajaa)\b', 'सजा'),
    (r'\b(?:sajaayein|sajayein)\b', 'सजाएँ'),
    (r'\b(?:haq|hak)\b', 'हक़'),
    (r'\b(?:haqeeqat|haqiqat|hakeeqat)\b', 'हक़ीक़त'),
    (r'\b(?:waqt|vakt)\b', 'वक़्त'),
    (r'\b(?:mauqa|moka)\b', 'मौक़ा'),
    (r'\b(?:khas|khaas)\b', 'ख़ास'),
    (r'\bkhat\b', 'ख़त'),
    (r'\bkhata\b', 'ख़ता'),
    (r'\b(?:khaak|khak)\b', 'ख़ाक'),
    (r'\bkhabar\b', 'ख़बर'),
    (r'\bkhushi\b', 'ख़ुशी'),
    (r'\b(?:khoobsurat|khubsurat)\b', 'ख़ूबसूरत'),
    (r'\b(?:khoob|khub)\b', 'ख़ूब'),
    (r'\b(?:ghair|gair)\b', 'ग़ैर'),
    (r'\b(?:gareeb|ghareeb)\b', 'ग़रीब'),
    (r'\b(?:ghalib|galib)\b', 'ग़ालिब'),
    (r'\bzulm\b', 'ज़ुल्म'),
    (r'\bzulf\b', 'ज़ुल्फ़'),
    (r'\b(?:zulfein|zulfen|zulfe)\b', 'ज़ुल्फ़ें'),
    (r'\b(?:zahar|zehar)\b', 'ज़हर'),
    (r'\bzamana\b', 'ज़माना'),
    (r'\bzamane\b', 'ज़माने'),
    (r'\b(?:zakhm|zakhmi)\b', 'ज़ख़्म'),
    (r'\b(?:ilzaam|ilzam)\b', 'इल्ज़ाम'),
    (r'\b(?:andaaz|andaz)\b', 'अंदाज़'),
    (r'\b(?:kaafir|kafir)\b', 'काफ़िर'),
    (r'\b(?:musafir|musaafir)\b', 'मुसाफ़िर'),
    (r'\bsafar\b', 'सफ़र'),
    (r'\b(?:aafat|afat)\b', 'आफ़त'),
    (r'\b(?:tareef|taareef)\b', 'तारीफ़'),
    (r'\btaraf\b', 'तरफ़'),
    (r'\bsaaf\b', 'साफ़'),
    (r'\bmaaf\b', 'माफ़'),
    (r'\b(?:zaahir|zahir)\b', 'ज़ाहिर'),
    (r'\b(?:zameen|zamin)\b', 'ज़मीन'),
    (r'\b(?:aasmaan|aasman)\b', 'आसमान'),
    (r'\b(?:aansu|aansoo)\b', 'आँसू'),
    (r'\b(?:aankhein|aankhen)\b', 'आँखें'),
    (r'\baankh\b', 'आँख'),
    (r'\bshayar\b', 'शायर'),
    (r'\b(?:shayari|shayri)\b', 'शायरी'),
    (r'\bishq\b', 'इश्क़'),
    (r'\bmehfil\b', 'महफ़िल'),
    (r'\btanhai\b', 'तन्हाई'),
    (r'\btanha\b', 'तन्हा'),
    (r'\bmanzil\b', 'मंज़िल'),
    (r'\b(?:woh|wo)\b', 'वो'),
    (r'\b(?:yeh|ye)\b', 'ये'),
    (r'\bkiska\b', 'किसका'),
    (r'\bkiski\b', 'किसकी'),
    (r'\bkiske\b', 'किसके'),
    (r'\bpar\b', 'पर'),
    (r'\bse\b', 'से'),
    (r'\bko\b', 'को'),
    (r'\bmein\b', 'में'),
    (r'\bme\b', 'में'),
    (r'\bke\b', 'के'),
    (r'\bki\b', 'की'),
    (r'\bka\b', 'का'),
    (r'\bbhi\b', 'भी'),
    (r'\bhi\b', 'ही'),
    (r'\bto\b', 'तो'),
    (r'\btak\b', 'तक'),
    (r'\baur\b', 'और'),
    (r'\bpe\b', 'पे'),
    (r'\bbas\b', 'बस'),
    (r'\bitni\b', 'इतनी'),
    (r'\bitna\b', 'इतना'),
    (r'\bitne\b', 'इतने'),
    (r'\bsi\b', 'सी'),
    (r'\bsa\b', 'सा'),
    (r'\bse\b', 'से'),
    (r'\bjo\b', 'जो'),
    (r'\blekin\b', 'लेकिन'),
    (r'\bmagar\b', 'मगर'),
    (r'\bkehne\b', 'कहने'),
    (r'\bkeh\b', 'कह'),
    (r'\bsun\b', 'सुन'),
    (r'\brehna\b', 'रहना'),
    (r'\braha\b', 'रहा'),
    (r'\brahi\b', 'रही'),
    (r'\brahe\b', 'रहे'),
    (r'\bhona\b', 'होना'),
    (r'\bhua\b', 'हुआ'),
    (r'\bhui\b', 'हुई'),
    (r'\bhue\b', 'हुए'),
    (r'\bhota\b', 'होता'),
    (r'\bhoti\b', 'होती'),
    (r'\bhote\b', 'होते'),
    (r'\bchhod\b', 'छोड़'),
    (r'\bchhodna\b', 'छोड़ना'),
    (r'\bjaana\b', 'जाना'),
    (r'\baana\b', 'आना'),
    (r'\bgaye\b', 'गए'),
    (r'\bgayi\b', 'गई'),
    (r'\bgaya\b', 'गया'),
    (r'\btha\b', 'था'),
    (r'\bthi\b', 'थी'),
    (r'\bthe\b', 'थे'),
    (r'\bdil\b', 'दिल'),
    (r'\bjism\b', 'जिस्म'),
    (r'\bjaam\b', 'जाम'),
    (r'\bsharab\b', 'शराब'),
    (r'\braat\b', 'रात'),
    (r'\bdin\b', 'दिन'),
    (r'\bshaam\b', 'शाम'),
    (r'\bsubah\b', 'सुबह'),
    (r'\bchand\b', 'चाँद'),
]

# Pre-compile Hinglish regex patterns
COMPILED_HINGLISH_PATTERNS = [
    (re.compile(pattern, re.IGNORECASE), replacement)
    for pattern, replacement in HINGLISH_POETIC_DICTIONARY
]

# Post-transliteration Urdu Talaffuz & Nuqta corrections
URDU_VOCABULARY = [
    ('तक्रार', 'तकरार'),
    ('न रहा', 'ना रहा'),
    ('न रहे', 'ना रहे'),
    ('न रही', 'ना रही'),
    ('साथ छूटने', 'साथ छूटना'),
    ('जिस्म', 'जिस्म'),
    ('ख्वाब', 'ख़्वाब'),
    ('ख्वाबों', 'ख़्वाबों'),
    ('ख्वाहिश', 'ख़्वाहिश'),
    ('ख्वाहिशें', 'ख़्वाहिशें'),
    ('खामोशी', 'ख़ामोशी'),
    ('खामोश', 'ख़ामोश'),
    ('ख्याल', 'ख़याल'),
    ('ख्यालों', 'ख़यालों'),
    ('खुदी', 'ख़ुदी'),
    ('खुद', 'ख़ुद'),
    ('खुदा', 'ख़ुदा'),
    ('खुशी', 'ख़ुशी'),
    ('खूबसूरत', 'ख़ूबसूरत'),
    ('खूब', 'ख़ूब'),
    ('खबर', 'ख़बर'),
    ('खास', 'ख़ास'),
    ('खत', 'ख़त'),
    ('खता', 'ख़ता'),
    ('खाक', 'ख़ाक'),
    ('गम', 'ग़म'),
    ('गमों', 'ग़मों'),
    ('गजल', 'ग़जल'),
    ('गजलें', 'ग़जलें'),
    ('गलत', 'ग़लत'),
    ('गुरूर', 'ग़ुरूर'),
    ('गैर', 'ग़ैर'),
    ('गरीब', 'ग़रीब'),
    ('गालिब', 'ग़ालिब'),
    ('जुल्फ', 'जुल्फ़'),
    ('जुल्फें', 'जुल्फ़ें'),
    ('जख्म', 'जख़्म'),
    ('फुरसत', 'फ़ुर्सत'),
    ('फना', 'फ़ना'),
    ('फासले', 'फ़ासले'),
    ('फासला', 'फ़ासला'),
    ('फरेब', 'फ़रेब'),
    ('फलक', 'फ़लक'),
    ('फैसला', 'फ़ैसला'),
    ('बेवफा', 'बेवफ़ा'),
    ('बेवफाई', 'बेवफ़ाई'),
    ('वफा', 'वफ़ा'),
    ('फिक्र', 'फ़िक्र'),
    ('अफसोस', 'अफ़सोस'),
    ('दफन', 'दफ़न'),
    ('काफिर', 'काफ़िर'),
    ('मुसाफिर', 'मुसाफ़िर'),
    ('सफर', 'सफ़र'),
    ('आफत', 'आफ़त'),
    ('तारीफ', 'तारीफ़'),
    ('तरफ', 'तरफ़'),
    ('साफ', 'साफ़'),
    ('माफ', 'माफ़'),
    ('लफ्ज', 'लफ़्ज'),
    ('अल्फाज', 'अल्फ़ाज'),
    ('तकदीर', 'तक़दीर'),
    ('किस्मत', 'क़िस्मत'),
    ('करीब', 'क़रीब'),
    ('कदम', 'क़दम'),
    ('कसम', 'क़सम'),
    ('कयामत', 'क़यामत'),
    ('हक', 'हक़'),
    ('हकीकत', 'हक़ीक़त'),
    ('वक्त', 'वक़्त'),
    ('मौका', 'मौक़ा'),
    ('शौक', 'शौक़'),
    ('इश्क', 'इश्क़'),
    ('सिर्फ', 'सिर्फ़'),
    ('सुकून', 'सुकून'),
]

COMPILED_URDU_PATTERNS = [
    (re.compile(rf'(?<![\u0900-\u097F]){re.escape(k)}(?![\u0900-\u097F])'), v)
    for k, v in URDU_VOCABULARY
]

def is_latin_or_hinglish(text: str) -> bool:
    """Returns True if the text contains Latin/Roman alphabet characters."""
    return bool(LATIN_REGEX.search(text))

def apply_urdu_talaffuz_dictionary(text: str) -> str:
    """
    Applies authentic Urdu/Hindi talaffuz and nuqta corrections.
    """
    if not text:
        return text
    text = normalize_nuqtas(text)
    for pattern, replacement in COMPILED_URDU_PATTERNS:
        text = pattern.sub(replacement, text)
    return normalize_nuqtas(text)

def transliterate_to_devanagari(text: str) -> str:
    """
    Stage 1: Casual Hinglish-to-Devanagari Engine.
    Converts Roman/Hinglish poetry into authentic Devanagari using the master poetic
    lexicon and deterministic phonetic transliteration. Preserves all line breaks and punctuation.
    Guarantees ZERO English characters remain, preventing neural TTS from omitting words.
    """
    if not is_latin_or_hinglish(text):
        return normalize_nuqtas(apply_urdu_talaffuz_dictionary(text))

    from backend.hinglish_master_vocab import convert_hinglish_to_devanagari
    converted = convert_hinglish_to_devanagari(text)
    return normalize_nuqtas(apply_urdu_talaffuz_dictionary(converted))

VALID_CONTENT_MODES = ("auto", "word", "sentence", "paragraph", "poem", "story")


def resolve_content_mode(text: str, content_mode: Optional[str] = "auto") -> str:
    """
    Resolves explicit or 'auto' content_mode cleanly without altering text content.
    Guarantees multi-line couplets/shayari resolve to 'poem'.
    """
    requested = str(content_mode or "auto").strip().lower()
    if requested in ("word", "sentence", "paragraph", "poem", "story"):
        return requested

    raw = str(text or "").strip()
    if not raw:
        return "poem"

    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n+", raw) if p.strip()]
    words = raw.split()

    # Isolated word or short 1-4 word phrase without sentence terminators
    if len(lines) <= 1 and len(words) <= 4:
        has_internal_stop = bool(re.search(r'[।\.?!\u06D4]', raw[:-1] if len(raw) > 1 else ""))
        if not has_internal_stop:
            return "word"

    has_dialogue_quotes = bool(re.search(r'["“”]', raw)) or bool(re.search(r"(?:^|\s)'[^']{6,}'", raw))
    has_narrative_cue = bool(re.search(r'(?:कहा|बोला|बोली|कहने|सुनो|कहानी|दास्तान|کہا|بولا|بولی)', raw))
    if has_dialogue_quotes and (len(paragraphs) >= 2 or len(words) >= 32 or has_narrative_cue):
        return "story"

    if len(paragraphs) >= 2 and any(len(p.split()) > 24 for p in paragraphs):
        return "story" if ("..." in raw or "…" in raw or len(paragraphs) >= 3 or has_narrative_cue) else "paragraph"

    if len(lines) == 1:
        sentence_terminators = re.findall(r'[।\.?!\u06D4]+(?:\s|$)', raw)
        if len(sentence_terminators) >= 2 or len(words) > 22:
            return "paragraph"
        return "sentence"

    avg_words = sum(len(ln.split()) for ln in lines) / max(1, len(lines))
    if avg_words > 18:
        return "story" if (has_dialogue_quotes or len(paragraphs) >= 2) else "paragraph"

    return "poem"


def _split_sentences_preserve_punct(block: str) -> list[str]:
    """Splits prose block along Hindi/Urdu/English sentence enders while preserving punctuation."""
    clean = re.sub(r"\s+", " ", str(block or "")).strip()
    if not clean:
        return []
    parts = re.split(r'(?<=[।\.?!\u06D4…])\s+', clean)
    out = [p.strip() for p in parts if p.strip()]
    return out or [clean]


def _chunk_long_sentence(sentence: str, max_chars: int = 175) -> list[str]:
    """Breaks extra-long prose sentences gently on commas/semicolons so neural TTS never drifts."""
    s = sentence.strip()
    if len(s) <= max_chars:
        return [s]
    clauses = re.split(r'(?<=[,،;:])\s+', s)
    if len(clauses) <= 1:
        return [s]
    chunks: list[str] = []
    cur = ""
    for cl in clauses:
        cand = f"{cur} {cl}".strip() if cur else cl
        if len(cand) <= max_chars or not cur:
            cur = cand
        else:
            chunks.append(cur)
            cur = cl
    if cur:
        chunks.append(cur)
    return chunks


def _tokenize_story_paragraph(paragraph: str) -> list[tuple[str, bool]]:
    """Splits a story paragraph into ordered (text_segment, is_dialogue) tuples."""
    clean = re.sub(r"\s+", " ", str(paragraph or "")).strip()
    if not clean:
        return []
    tokens: list[tuple[str, bool]] = []
    quote_re = re.compile(r'(["“][^"”]{6,}["”])')
    cursor = 0
    for m in quote_re.finditer(clean):
        before = clean[cursor:m.start()].strip()
        if before:
            for sent in _split_sentences_preserve_punct(before):
                for ch in _chunk_long_sentence(sent):
                    tokens.append((ch, False))
        q_text = m.group(1).strip()
        for ch in _chunk_long_sentence(q_text):
            tokens.append((ch, True))
        cursor = m.end()
    tail = clean[cursor:].strip()
    if tail:
        for sent in _split_sentences_preserve_punct(tail):
            for ch in _chunk_long_sentence(sent):
                tokens.append((ch, False))
    return tokens or [(clean, False)]


def parse_into_recitation_units(
    formatted_text: str,
    is_auto_format: bool = True,
    content_mode: str = "auto",
) -> list[dict]:
    """
    Multi-Format Poetic & Narrative FlowEngine Parser:
      - word: isolated word/short phrase (zero trailing fade/ellipsis bloat)
      - sentence: clean conversational grammar pauses
      - paragraph: structured prose narration (380-480ms inter-sentence breaths)
      - poem: whole-misra shayari/ghazal cadence + sher waqfa pauses
      - story: expressive Dastaan cadence (quote dialogue beats, suspense beats, 750-900ms scene breaks)
    """
    resolved_mode = resolve_content_mode(formatted_text, content_mode)
    units: list[dict] = []

    if resolved_mode == "word":
        clean_word = re.sub(r"\s+", " ", str(formatted_text or "")).strip()
        if clean_word:
            units.append({
                "type": "phrase",
                "text": clean_word,
                "misra_num": 1,
                "line_index": 0,
                "stanza_index": 0,
                "is_odd_misra": False,
                "is_misra_e_sani": False,
                "is_last_line_in_stanza": True,
                "content_mode": "word",
            })
        return units

    if resolved_mode in ("sentence", "paragraph"):
        raw_paras = [p.strip() for p in re.split(r"\n\s*\n+", formatted_text) if p.strip()]
        if not raw_paras:
            lines = [ln.strip() for ln in formatted_text.splitlines() if ln.strip()]
            raw_paras = [" ".join(lines)] if lines else []
        phrase_num = 1
        for p_idx, para in enumerate(raw_paras):
            joined = " ".join(ln.strip() for ln in para.splitlines() if ln.strip())
            sents = _split_sentences_preserve_punct(joined)
            para_chunks: list[tuple[str, bool]] = []
            for sent in sents:
                cl_parts = _chunk_long_sentence(sent)
                for c_idx, ch in enumerate(cl_parts):
                    is_clause_split = c_idx < len(cl_parts) - 1
                    para_chunks.append((ch, is_clause_split))
            for k_idx, (chunk_txt, is_clause_split) in enumerate(para_chunks):
                is_last_in_para = k_idx == len(para_chunks) - 1
                units.append({
                    "type": "phrase",
                    "text": chunk_txt,
                    "misra_num": phrase_num,
                    "line_index": k_idx,
                    "stanza_index": p_idx,
                    "is_odd_misra": False,
                    "is_misra_e_sani": False,
                    "is_last_line_in_stanza": is_last_in_para,
                    "content_mode": resolved_mode,
                })
                phrase_num += 1
                if not is_last_in_para:
                    units.append({
                        "type": "pause",
                        "pause_type": "comma" if is_clause_split else "sentence",
                        "content_mode": resolved_mode,
                        "description": "अल्प विराम (Clause Breath)" if is_clause_split else "वाक्य विराम (Inter-Sentence Breath)",
                    })
            if p_idx < len(raw_paras) - 1:
                units.append({
                    "type": "pause",
                    "pause_type": "scene_break",
                    "content_mode": resolved_mode,
                    "description": "अनुच्छेद विराम (Paragraph Break)",
                })
        return units

    if resolved_mode == "story":
        raw_paras = [p.strip() for p in re.split(r"\n\s*\n+", formatted_text) if p.strip()]
        if not raw_paras:
            lines = [ln.strip() for ln in formatted_text.splitlines() if ln.strip()]
            raw_paras = [" ".join(lines)] if lines else []
        phrase_num = 1
        for p_idx, para in enumerate(raw_paras):
            joined = " ".join(ln.strip() for ln in para.splitlines() if ln.strip())
            seg_tuples = _tokenize_story_paragraph(joined)
            for k_idx, (seg_txt, is_dlg) in enumerate(seg_tuples):
                if is_dlg and (not units or units[-1].get("type") != "pause"):
                    units.append({
                        "type": "pause",
                        "pause_type": "quote_beat",
                        "content_mode": "story",
                        "description": "संवाद संकेत विराम (Dialogue Lead-In Beat)",
                    })
                is_last_in_para = k_idx == len(seg_tuples) - 1
                units.append({
                    "type": "phrase",
                    "text": seg_txt,
                    "misra_num": phrase_num,
                    "line_index": k_idx,
                    "stanza_index": p_idx,
                    "is_odd_misra": False,
                    "is_misra_e_sani": False,
                    "is_last_line_in_stanza": is_last_in_para,
                    "is_dialogue": is_dlg,
                    "content_mode": "story",
                })
                phrase_num += 1
                if not is_last_in_para:
                    if seg_txt.endswith("...") or seg_txt.endswith("…"):
                        units.append({
                            "type": "pause",
                            "pause_type": "suspense",
                            "content_mode": "story",
                            "description": "सस्पेंस विराम (Narrative Suspense Beat)",
                        })
                    elif is_dlg:
                        units.append({
                            "type": "pause",
                            "pause_type": "quote_beat",
                            "content_mode": "story",
                            "description": "संवाद विराम (Dialogue Release Beat)",
                        })
                    else:
                        units.append({
                            "type": "pause",
                            "pause_type": "sentence",
                            "content_mode": "story",
                            "description": "कथा वाक्य विराम (Narrative Sentence Pause)",
                        })
            if p_idx < len(raw_paras) - 1:
                units.append({
                    "type": "pause",
                    "pause_type": "scene_break",
                    "content_mode": "story",
                    "description": "कथा दृश्य विराम (Story Scene Break)",
                })
        return units

    # Default 'poem' mode (100% preserved whole-misra poetic flow)
    stanzas = [s.strip() for s in formatted_text.split("\n\n") if s.strip()]
    if not stanzas:
        lines = [l.strip() for l in formatted_text.splitlines() if l.strip()]
        stanzas = [lines[i:i+2] for i in range(0, len(lines), 2)]
    else:
        stanzas = [[l.strip() for l in s.splitlines() if l.strip()] for s in stanzas]

    total_stanzas = len(stanzas)
    misra_counter = 1

    for s_idx, stanza_lines in enumerate(stanzas):
        n_lines = len(stanza_lines)
        for l_idx, line in enumerate(stanza_lines):
            line_clean = line.strip()
            if not line_clean:
                continue

            # In poetry couplets:
            # l_idx == 0: misra-e-oola (setup)
            # l_idx == 1: misra-e-sani (punchline/landing)
            if n_lines == 1:
                is_misra_e_sani = (misra_counter % 2 == 0)
            else:
                is_misra_e_sani = (l_idx % 2 == 1)
            is_odd_misra = not is_misra_e_sani
            is_last_line_in_stanza = (l_idx == n_lines - 1)

            # Ensure odd misra has ellipses if missing for suspense prosody (only in auto-format mode)
            tts_line = line_clean
            if is_auto_format:
                if is_odd_misra and not (tts_line.endswith('...') or tts_line.endswith('…')):
                    tts_line = re.sub(r'[।\.,?!]+$', '', tts_line) + '...'

            units.append({
                "type": "phrase",
                "text": tts_line,
                "misra_num": misra_counter,
                "line_index": l_idx,
                "stanza_index": s_idx,
                "is_odd_misra": is_odd_misra,
                "is_misra_e_sani": is_misra_e_sani,
                "is_last_line_in_stanza": is_last_line_in_stanza,
                "content_mode": "poem",
            })
            misra_counter += 1

            # Pauses:
            if not is_last_line_in_stanza:
                # Inter-misra pause
                units.append({
                    "type": "pause",
                    "pause_type": "misra",
                    "content_mode": "poem",
                    "description": "मिसरा ठहराव (Inter-Misra Suspense Waqfa)"
                })

        # Inter-sher pause (between couplets)
        if s_idx < total_stanzas - 1:
            units.append({
                "type": "pause",
                "pause_type": "sher",
                "content_mode": "poem",
                "description": "शेर वक़्फ़ा (Sher Deep Contemplation Waqfa)"
            })

    return units

# Comprehensive Classical Urdu Poetic Word Dictionary
# Maps Devanagari words to exact Perso-Arabic Urdu orthography
URDU_POETIC_DICTIONARY: dict[str, str] = {
    # Pronouns & Connectives
    'मेरी': 'میری', 'तेरी': 'تیری', 'हमारी': 'ہماری', 'अपनी': 'اپنی', 'मेरा': 'میرا', 'तेरा': 'تیرا',
    'हमारा': 'ہمارا', 'अपना': 'اپنا', 'मेरे': 'میرے', 'तेरे': 'تیرے', 'हमारे': 'ہمارے', 'अपने': 'اپنے',
    'मुझे': 'مجھے', 'तुझे': 'تجھے', 'हमें': 'ہمیں', 'उसे': 'اسے', 'उन्हें': 'انہیں', 'मुझको': 'مجھ کو',
    'तुझको': 'تجھ کو', 'हमको': 'ہم کو', 'किसको': 'کس کو', 'किसका': 'کس کا', 'किसकी': 'کس کی', 'किसके': 'کس کے',
    'के': 'کے', 'की': 'کی', 'का': 'کا', 'को': 'کو', 'से': 'سے', 'में': 'میں', 'पर': 'پر', 'तक': 'تک',
    'ने': 'نے', 'भी': 'بھی', 'ही': 'ہی', 'तो': 'تو', 'ना': 'نہ', 'नहीं': 'نہیں', 'है': 'ہے', 'हैं': 'ہیں',
    'था': 'تھا', 'थी': 'تھی', 'थे': 'تھے', 'हो': 'ہو', 'हूँ': 'ہوں', 'रहे': 'رہے', 'रहा': 'رہا', 'रही': 'رہی',
    'रहें': 'رہیں', 'कर': 'کر', 'किया': 'کیا', 'किये': 'کیے', 'गए': 'گئے', 'गया': 'گیا', 'गई': 'گئی',
    'जाए': 'جائے', 'सके': 'سکے', 'सका': 'سکا', 'सकी': 'سکی', 'हम': 'ہم', 'तुम': 'تم', 'आप': 'آپ',
    'हुआ': 'ہوا', 'हुए': 'ہوئے', 'हुई': 'ہوئی',
    'दवा': 'دوا', 'दवाएं': 'دوائیں', 'दवाएँ': 'دوائیں',
    'आख़िर': 'آخر', 'आखिर': 'آخر', 'आख़िरी': 'آخری', 'आखिरी': 'آخری',
    'नादाँ': 'ناداں', 'नादान': 'نادان',
    'मुश्ताक़': 'مشتاق', 'मुश्ताक': 'مشتاق',
    'बेज़ार': 'بیزار', 'बेजार': 'بیجار',
    'माजरा': 'ماجرا',
    'इलाही': 'الٰہی',
    'हुस्न': 'حسن',
    'जुनून': 'جنون',
    'क़ुर्बत': 'قربت',
    'फ़ुर्क़त': 'فرقت',
    'परवाज़': 'پرواز',
    'साज़': 'ساز',
    'अंदाज़': 'انداز',
    'नवाज़िश': 'نوازش',
    'गुज़ारिश': 'گزارش',
    'सितम': 'ستم', 'सितमगर': 'ستمگر',
    'काश': 'کاش',
    'حال': 'حال',
    'आलम': 'عالم',
    'दिल-ए-नादाँ': 'دلِ ناداں', 'दिल-ए-नादान': 'دلِ ناداں',
    'दर्द-ए-दिल': 'دردِ دل', 'शब-ए-ग़म': 'شبِ غم', 'महफ़िल-ए-शब': 'محفلِ شب',
    'मेहफ़िल-ए-शब': 'محفلِ شب', 'राज़-ए-दिल': 'رازِ دل', 'हाल-ए-दिल': 'حالِ دل',
    'ग़म-ए-हयात': 'غمِ حیات', 'हुस्न-ए-बयाँ': 'حسنِ بیاں', 'हुस्न-ए-बयान': 'حسنِ بیاں',
    'दर्द-ए-जिगर': 'دردِ جگر', 'चश्म-ए-तर': 'چشمِ تر',
    'ज़िगर': 'جگر', 'जिगर': 'جگر', 'तल्ख़': 'تلخ', 'मुंतज़िर': 'منتظر', 'शफ़क़': 'شفق',

    # Classic Poetic Vocabulary (Harakaat-free so Microsoft Edge Urdu TTS never corrupts pesh/zer)
    'मुस्कान': 'مسکان', 'मुस्कुराहट': 'مسکراہٹ', 'मुस्कुरा': 'مسکرا', 'मुस्कुराना': 'مسکرانا',
    'मुस्कुराते': 'مسکراتے', 'मुस्कुराती': 'مسکراتی', 'मुस्कुराया': 'مسکرایا',
    'राज़': 'راز', 'किताब': 'کتاب', 'किताबें': 'کتابیں', 'किताबों': 'کتابوں',
    'खुली': 'کھلی', 'खुला': 'کھلا', 'खुले': 'کھلے', 'खुल': 'کھل', 'खुलना': 'کھلنا',
    # Common Missing Poetic Connectives & Vocabulary
    'कि': 'کہ', 'ऐसी': 'ایسی', 'ऐसा': 'ایسا', 'ऐसे': 'ایسے', 'पे': 'پہ', 'दम': 'دم',
    'निकले': 'نکلے', 'निकला': 'نکلا', 'निकली': 'نکلی', 'मिरे': 'مرے', 'मेरे': 'میرے',
    'लेकिन': 'لیکن', 'फिर': 'پھر', 'बहुत': 'بہت', 'कम': 'کم',
    'हज़ारों': 'ہزاروں', 'हज़ार': 'ہزار', 'ख़्वाहिशें': 'خواہشیں', 'ख़्वाहिश': 'خواہش',
    'अरमाँ': 'ارماں', 'अरमान': 'ارمان', 'लिए': 'لیے', 'दिए': 'دیے', 'किए': 'کیے',
    'खुलती': 'کھلتی', 'खुलता': 'کھلتا', 'खुलते': 'کھلتے', 'खुलने': 'کھلنے', 'खुलीं': 'کھلیں',
    'ख़ुली': 'کھلی', 'ख़ुला': 'کھلا', 'ख़ुले': 'کھلے', 'ख़ुल': 'کھل',
    'चुप': 'چپ', 'चुपके': 'چپکے', 'चुपचाप': 'چپ چاپ',
    'सुन': 'سن', 'सुना': 'سنا', 'सुनो': 'سنو', 'सुनने': 'سننے', 'सुनती': 'سنتی', 'सुनता': 'سنتا', 'सुनते': 'سنتے',
    'रुक': 'رک', 'रुकना': 'رکنا', 'रुकने': 'رکنے', 'रुका': 'رکا',
    'बुला': 'بلا', 'बुलाना': 'بلانا', 'बुलाया': 'بلایا', 'बुलाई': 'بلائی', 'बुलाए': 'بلائے',
    'दुआ': 'دعا', 'दुआएं': 'دعائیں', 'दुआएँ': 'دعائیں', 'दुआओं': 'دعاؤں',
    'छुपा': 'چھپا', 'छुपी': 'چھپی', 'छुपे': 'چھپے', 'छुपाना': 'چھپانا',
    'गुज़र': 'گزر', 'गुज़रा': 'گزرا', 'गुज़रे': 'گزرے', 'गुज़री': 'گزری', 'गुज़रना': 'گزرنا',
    'गुल': 'گل', 'गुलों': 'گلوں', 'बुलबुल': 'بلبل',
    'दुनिया': 'دنیا', 'दुनियां': 'دنیا',
    'पीछे': 'پیچھے', 'आगे': 'آگے',
    'पढ़': 'پڑھ', 'पढ़ता': 'پڑھتا', 'पढ़ती': 'پڑھتی', 'पढ़ते': 'پڑھتے',
    'पाता': 'پاتا', 'पाती': 'پاتی', 'पाते': 'پاتے',
    'हर': 'ہر', 'सब': 'سب', 'सबको': 'سب کو', 'सबका': 'سب کا',
    'सिर्फ़': 'صرف', 'सिर्फ': 'صرف', 'तन्हाई': 'تنہائی', 'तन्हा': 'تنہا', 'मंज़िल': 'منزل', 'सुकून': 'سکون',
    'रूह': 'روح', 'दफ़न': 'دفن',
    'जज़्बात': 'جذبات', 'कोई': 'کوئی', 'सुनने': 'سننے', 'वाला': 'والا', 'वाली': 'والی',
    'वाले': 'والے', 'यहाँ': 'یہاں', 'वहाँ': 'وہاں', 'कहाँ': 'کہاں', 'जहाँ': 'جہاں', 'धुआँ': 'دھواں',
    'अब': 'اب', 'जब': 'جب', 'कब': 'کب', 'तब': 'تب', 'ख़ुद': 'خود', 'तकरार': 'تکرار', 'साथ': 'ساتھ',
    'छूटना': 'چھوٹنا', 'दस्तूर': 'دستور', 'अकेले': 'اکیلے', 'अकेला': 'اکیلا', 'रहना': 'رہنا', 'ग़ुरूर': 'غرور',
    'दिल': 'دل', 'ज़िद': 'ضد', 'बस': 'بس', 'इतनी': 'اتنی', 'इतना': 'اتنا', 'इतने': 'اتنے', 'सी': 'سی',
    'सा': 'سا', 'जो': 'جو', 'वो': 'وہ', 'जिगर': 'جگر', 'पास': 'پاس', 'ज़रूर': 'ضرور', 'ज़िंदगी': 'زندگی',
    'नज़र': 'نظر', 'नज़रें': 'نظریں', 'इंतज़ार': 'انتظار', 'ग़ज़ल': 'غزل', 'ख़ामोशी': 'خاموشی', 'ख़ामोश': 'خاموش',
    'ख़्वाब': 'خواب', 'ख़्वाबों': 'خوابوں', 'ख़याल': 'خیال', 'ख़यालों': 'خیالوں', 'ख़ुदा': 'خدا', 'ग़म': 'غم',
    'ग़मों': 'غموں', 'ग़लत': 'غلط', 'फ़िक्र': 'فکر', 'अफ़सोस': 'افسوس', 'वफ़ा': 'وفا', 'बेवफ़ा': 'بے وفا',
    'बेवफ़ाई': 'بے وفائی', 'इश्क़': 'عشق', 'शौक़': 'شوق', 'क़यामत': 'قیامت', 'कयामत': 'قیامت',
    'सज़ा': 'سزا', 'सज़ाएँ': 'سزائیں', 'सज़ाएं': 'سزائیں',
    'सजा': 'سجا', 'सजाएँ': 'سجائیں', 'सजाएं': 'سجائیں',
    'इबादत': 'عبادت', 'फ़ुर्सत': 'فرصت', 'फुर्सत': 'فرصت',
    'ग़लती': 'غلطی', 'गलती': 'غلطی', 'ताक़त': 'طاقت', 'ताकत': 'طاقت',
    'हसरत': 'حسرت', 'ख़ज़ाना': 'خزانہ',
    'अनकही': 'ان کہی', 'अनकहा': 'ان کہا', 'तहज़ीब': 'تہذیب',
    'मुहब्बत': 'محبت', 'मजबूर': 'مجبور',
    'क़रीब': 'قریب', 'क़दम': 'قدم',
    'क़सम': 'قسم', 'क़िस्मत': 'قسمت', 'हक़': 'حق', 'वक़्त': 'وقت', 'हक़ीक़त': 'حقیقت', 'मौक़ा': 'موقع',
    'कहने': 'کہنے', 'कहा': 'کہا', 'खो': 'کھو', 'फ़ना': 'فنا', 'शिकायत': 'شکایت', 'मलाल': 'ملال',
    'कोने': 'کونے', 'एक': 'ایک', 'दो': 'دو', 'तीन': 'تین', 'चार': 'چار', 'बयाँ': 'بیاں', 'शायरी': 'شاعری',
    'शायर': 'شاعر', 'महफ़िल': 'محفل', 'ख़ामोशियाँ': 'خاموشیاں', 'आँखों': 'آنکھوں',
    'फ़ासले': 'فاصلے', 'फ़ासला': 'فاصلہ', 'फ़रेब': 'فریب', 'फ़लक': 'فلک', 'फ़ैसला': 'فیصلہ', 'ख़ास': 'خاص',
    'ख़त': 'خط', 'ख़ता': 'خطا', 'ख़ाक': 'خاک', 'ख़बर': 'خبر', 'ख़ंजर': 'خنجر', 'ख़ुशी': 'خوشی', 'ख़ूबसूरत': 'خوبصورت',
    'ख़ूब': 'خوب', 'ग़ैर': 'غیر', 'ग़रीब': 'غریب', 'ग़ालिब': 'غالب', 'ज़ुल्फ़': 'زلف', 'ज़ुल्फ़ें': 'زلفیں',
    'ज़ुल्म': 'ظلم', 'ज़हर': 'زہر', 'ज़माना': 'زمانہ', 'ज़माने': 'زمانے', 'ज़ख़्म': 'زخم', 'इल्ज़ाम': 'الزام',
    'अंदाज़': 'انداز', 'काफ़िर': 'کافر', 'मुसाफ़िर': 'مسافر', 'मुसाफिर': 'مسافر', 'सफ़र': 'سفر', 'आफ़त': 'آفت', 'तारीफ़': 'تعریف',
    'तरफ़': 'طرف', 'साफ़': 'صاف', 'माफ़': 'معاف', 'ज़ाहिर': 'ظاہر', 'ज़मीन': 'زمین', 'आसमान': 'آسمان',
    'एहसास': 'احساس', 'बात': 'بات', 'बातें': 'باتیں', 'रात': 'رات', 'रातें': 'راتیں', 'आँखें': 'آنکھیں',
    'आँसू': 'آنسو', 'प्यार': 'پیار', 'मोहब्बत': 'محبت', 'दर्द': 'درد', 'याद': 'یاد', 'यादें': 'یادیں',

    # Extended Pure Urdu Vocabulary for Hinglish/Hindi Dual-Script Recitation
    'गुज़ारिशों': 'گزارشوں', 'गुज़ारिश': 'گزارش',
    'वक्त': 'وقت', 'हाथ': 'ہاتھ', 'आता': 'آتا', 'आती': 'آتی', 'आते': 'آتے',
    'फिसल': 'پھسل', 'फ़िसल': 'پھسل', 'जाए': 'جائے', 'जाएँ': 'جائیں', 'जाएं': 'جائیں',
    'राख': 'راکھ', 'रख': 'رکھ', 'रखा': 'رکھا', 'रखी': 'رکھی', 'रखे': 'رکھے',
    'छोड़': 'چھوڑ', 'छोड़ा': 'چھوڑا', 'छोड़े': 'چھوڑے', 'छोड़ी': 'چھوڑی', 'छोड़कर': 'چھوڑ کر',
    'जाता': 'جاتا', 'जाती': 'جاتی', 'जाते': 'جاتے', 'आए': 'آئے', 'आएँ': 'آئیں', 'आएं': 'آئیں',
    'यादों': 'یادوں', 'परछाइयाँ': 'پرچھائیاں', 'परछाइयां': 'پرچھائیاں', 'परछाई': 'پرچھائی',
    'रह': 'رہ', 'रहते': 'رہتے', 'रहती': 'رہتی', 'रहता': 'رہتا', 'रहें': 'رہیں',
    'करूँ': 'کروں', 'करूं': 'کروں', 'करें': 'کریں', 'करने': 'کرنے', 'करते': 'کرتے', 'करती': 'کرتی', 'करता': 'کرتا',
    'बीत': 'بیت', 'बीता': 'بیتا', 'बीती': 'بیتی', 'बीते': 'بیتے', 'पल': 'پل', 'पलों': 'پلوں',
    'जवानी': 'جوانی', 'जवान': 'جوان', 'खोए': 'کھوئے', 'खोया': 'کھویا', 'खोई': 'کھوئی',
    'उनका': 'ان کا', 'उनकी': 'ان کی', 'उनके': 'ان کے', 'उनको': 'ان کو', 'उनसे': 'ان سے',
    'उसका': 'اس کا', 'उसकी': 'اس کی', 'उसके': 'اس کے', 'उसको': 'اس کو', 'उसने': 'اس نے',
    'इसका': 'اس کا', 'इसकी': 'اس کی', 'इसके': 'اس کے', 'इसको': 'اس کو', 'इसने': 'اس نے',
    'ज़िक्र': 'ذکر', 'महफ़िलों': 'محفلوں', 'महफिलों': 'محفلوں', 'महफिल': 'محفل',
    'आज': 'آج', 'कल': 'کل', 'नब्ज़': 'نبض',
    'समझ': 'سمجھ', 'समझता': 'سمجھتا', 'समझती': 'سمجھتی', 'समझते': 'سمجھتے',
    'समझा': 'سمجھا', 'समझे': 'سمجھے', 'समझी': 'سمجھی', 'समझना': 'سمجھنا',
    'वही': 'وہی', 'वहीं': 'وہیں', 'यही': 'یہی', 'यहीं': 'یہیں',
    'तारीख़': 'تاریخ', 'तारीख': 'تاریخ', 'बनाता': 'بناتا', 'बनाती': 'بناتی', 'बनाते': 'بناتے',
    'बनता': 'بنتا', 'बनती': 'بنتی', 'बनते': 'بنتے', 'बनाया': 'بنایا', 'बना': 'بنا', 'बने': 'بنے', 'बनी': 'بنی',
    'सजदा': 'سجدہ', 'सजदे': 'سجدے', 'सजदों': 'سجدوں', 'रब': 'رب', 'या': 'یا',
    'मोहताज': 'محتاج', 'मोहताज़': 'محتاج', 'मोह्ताज': 'محتاج', 'मोहताजी': 'محتاجی',
    'ख़िदमत': 'خدمت', 'खिदमत': 'خدمت',
    'एहसास': 'احساس', 'एह्सास': 'احساس', 'एहसासों': 'احساسوں',
    'रहम-ओ-करम': 'رحم و کرم', 'रहमो करम': 'رحم و کرم', 'करम': 'کرم',
    'मेहमान': 'مہمان', 'मेह्मान': 'مہمان', 'सोहबत': 'صحبت', 'सोह्बत': 'صحبت',
    'शहज़ादा': 'شہزادہ', 'शेह्ज़ादा': 'شہزادہ', 'नब्ज़्': 'نبض', 'वक़्त्': 'وقت',
    'दोनों': 'دونوں', 'तीनों': 'تینوں', 'पाया': 'پایا', 'पाए': 'پائے', 'पाई': 'پائی', 'पाना': 'پانا',
    'बदल': 'بدل', 'बदला': 'بدلا', 'बदले': 'بدلے', 'बदली': 'بدلی', 'बदलता': 'بدلتا',
    'देखा': 'دیکھا', 'देख': 'دیکھ', 'देखता': 'دیکھتا', 'देखती': 'دیکھتی', 'देखे': 'دیکھے',
    'खुद': 'خود', 'ख़ुद': 'خود', 'मैंने': 'میں نے', 'तुमने': 'تم نے', 'हमने': 'ہم نے', 'जिसने': 'جس نے',
    'अंदर': 'اندر', 'बाहर': 'باہر', 'और': 'اور', 'ये': 'یہ', 'यह': 'یہ', 'वह': 'وہ',
    'लफ़्ज़': 'لفظ', 'लफ़्ज़ों': 'لفظوں', 'अल्फ़ाज़': 'الفاظ', 'अल्फाज़': 'الفاظ',
    'तन्हाइयाँ': 'تنہائیاں', 'ख़ामोशियां': 'خاموشیاں', 'दिलचस्प': 'دلچسپ', 'ज़िंदा': 'زندہ',
    'वजह': 'وجہ', 'सुबह': 'صبح', 'शाम': 'شام', 'ख़त्म': 'ختم', 'खत्म': 'ختم',
    'मुस्कुरा': 'مسکرا', 'भरोसा': 'بھروسہ', 'अँधेरा': 'اندھیرا', 'रोशनी': 'روشنی',
    'रहम': 'رحم', 'रहमत': 'رحمت', 'बेहतर': 'بہتر', 'मेहरबान': 'مہربان',
    'राहों': 'راہوں', 'साँसों': 'سانسوں', 'बाहों': 'باہوں', 'सहर': 'سحر', 'ज़हर': 'زہر',
    'क़ब्र': 'قبر', 'कब्र': 'قبر', 'कफ़न': 'کفن', 'कफन': 'کفن', 'शुक्र': 'شکر', 'सब्र': 'صبر', 'सब्रों': 'صبروں', 'उम्र': 'عمر',
    # Poetic nouns, conjunctive participles & common ambiguous Hindi-Urdu words
    'लम्हा': 'لمحہ', 'लम्हों': 'لمحوں', 'लम्हे': 'لمحے',
    'हसीं': 'حَسین', 'हसीन': 'حَسین', 'जबीं': 'جبیں', 'यक़ीं': 'یقین', 'यक़ीन': 'یقین', 'यकीं': 'یقین', 'यकीन': 'یقین',
    'उम्मीद': 'امید', 'उम्मीदें': 'امیدیں', 'उम्मीदों': 'امیدوں', 'उमीद': 'امید',
    'सन्नाटा': 'سناٹا', 'सन्नाटे': 'سناٹے', 'सन्नाटों': 'سناٹوں',
    'नई': 'نئی', 'नए': 'نئے', 'नये': 'نئے', 'कई': 'کئی',
    'उल्फ़त': 'الفت', 'उल्फत': 'الفت', 'अक्सर': 'اکثر',
    'चेहरा': 'چہرہ', 'चेहरे': 'چہرے', 'चेहरों': 'چہروں',
    'नग़्मा': 'نغمہ', 'नग़्मे': 'نغمے', 'जल्वा': 'جلوہ', 'जज़्बा': 'جذبہ', 'हौसला': 'حوصلہ', 'हौसले': 'حوصلے',
    'रिश्ता': 'رشتہ', 'रिश्ते': 'رشتے', 'वादा': 'وعدہ', 'वादे': 'وعدے', 'इरादा': 'ارادہ', 'इरादे': 'ارادے',
    'फ़साना': 'فسانہ', 'अफ़साना': 'افسانہ', 'तमाशा': 'تماشہ', 'साया': 'سایہ', 'साये': 'سائے', 'सायें': 'سائے',
    'दीवाना': 'دیوانہ', 'दीवाने': 'دیوانے', 'मस्ताना': 'مستانہ', 'पैमाना': 'پیمانہ', 'मैख़ाना': 'میخانہ',
    'वीराना': 'ویرانہ', 'आशियाना': 'آشیانہ', 'बहाना': 'بہانہ', 'निशाना': 'نشانہ', 'शीशा': 'شیشہ', 'सदमा': 'صدمہ',
    'क़िस्सा': 'قصہ', 'किस्सा': 'قصہ', 'हिस्सा': 'حصہ', 'पर्दा': 'پردہ', 'क़तरा': 'قطرہ', 'ग़ुस्सा': 'غصہ', 'शमा': 'شمع',
    'धड़कन': 'دھڑکن', 'धड़कनें': 'دھڑکنیں', 'आहट': 'آہٹ', 'आहटें': 'آہٹیں',
    'पलकें': 'پلکیں', 'पलकों': 'پلکوں', 'झुकी': 'جھکی', 'झुका': 'جھکا', 'लब': 'لب', 'लबों': 'لبوں',
    'सुकूँ': 'سکون', 'जुनूँ': 'جنون', 'ख़ुशबू': 'خوشبو', 'खुशबू': 'خوشبو', 'आँचल': 'آنچل',
    'चमकते': 'چمکتے', 'चाँद': 'چاند', 'टूटा': 'ٹوٹا', 'टूटे': 'ٹوٹے', 'तारा': 'تارا', 'तारे': 'تارے',
    'ढलते': 'ڈھلتے', 'ढलती': 'ڈھلتی', 'छा': 'چھا', 'पिघल': 'پگھل', 'बना': 'بنا', 'डाला': 'ڈالا',
    'बेरुख़ी': 'بے رخی', 'बेरुखी': 'بے رخی', 'बेवफा': 'بے وفا', 'बेवफ़ाई': 'بے وفائی', 'बेक़रार': 'بے قرار',
    'बेचैन': 'بے چین', 'बेख़बर': 'بے خبر', 'बेदर्द': 'بے درد', 'बेनाम': 'بے نام', 'बेबस': 'بے بس',
    'बेख़ुदी': 'بے خودی', 'बेख़ुद': 'بے خود', 'बेहिसाब': 'بے حساب', 'बेशुमार': 'بے شمار',
    'डूबकर': 'ڈوب کر', 'बैठकर': 'بیٹھ کر', 'मुस्कुराकर': 'مسکرا کر', 'बहाकर': 'بہا کر',
    'सुनकर': 'سن کر', 'देखकर': 'دیکھ کر', 'सोचकर': 'سوچ کر', 'उठकर': 'اٹھ کر', 'चलकर': 'چل کر',
    'रुक': 'رک', 'जाती': 'جاتی', 'मिलता': 'ملتا', 'मिलती': 'ملتی',
    'तुम्हारे': 'تمہارے', 'तुम्हारा': 'تمہارا', 'तुम्हारी': 'تمہاری', 'तुम्हें': 'تمہیں',
    'महबूब': 'محبوب', 'रक़ीब': 'رقیب', 'वस्ल': 'وصل', 'हिज्र': 'ہجر', 'साक़ी': 'ساقی', 'जुदा': 'جدا',
    'सहरा': 'صحرا', 'दरिया': 'دریا', 'लहर': 'لہر', 'कश्ती': 'کشتی', 'साहिल': 'ساحل',
    'जन्नत': 'جنت', 'शिद्दत': 'شدت', 'मुद्दत': 'مدت', 'हिम्मत': 'ہمت', 'इज़्ज़त': 'عزت', 'तसल्ली': 'تسلی', 'खुलूस': 'خلوص'
}

_NON_CONJUNCTIVE_KAR_WORDS = {
    'शंकर', 'दिवाकर', 'भास्कर', 'प्रभाकर', 'निशाकर', 'रत्नाकर', 'पद्माकर', 'सुधाकर',
    'हिमकर', 'कर', 'अक्सर', 'चक्कर', 'लश्कर', 'ठोकर', 'नौकर', 'दफ़्तर', 'मंज़र'
}
_NON_PREFIX_BE_WORDS = {
    'बेहतर', 'बेहतरीन', 'बेचन', 'बेचना', 'बेटी', 'बेटा', 'बेलन', 'बेल'
}

D2U_BASE: dict[str, str] = {
    'क': 'ک', 'ख': 'کھ', 'ग': 'گ', 'घ': 'گھ', 'ङ': 'ن',
    'च': 'چ', 'छ': 'چھ', 'ज': 'ج', 'झ': 'جھ', 'ञ': 'ن',
    'ट': 'ٹ', 'ठ': 'ٹھ', 'ड': 'ڈ', 'ढ': 'ڈھ', 'ण': 'ن',
    'त': 'ت', 'थ': 'تھ', 'द': 'د', 'ध': 'دھ', 'न': 'ن',
    'प': 'پ', 'फ': 'پھ', 'ब': 'ب', 'भ': 'بھ', 'म': 'م',
    'य': 'ی', 'र': 'ر', 'ल': 'ل', 'व': 'و',
    'श': 'ش', 'ष': 'ش', 'स': 'س', 'ह': 'ہ',
    'क़': 'ق', 'ख़': 'خ', 'ग़': 'غ', 'ज़': 'ز', 'ड़': 'ڑ', 'ढ़': 'ڑھ', 'फ़': 'ف', 'झ़': 'ژ',
    'ऋ': 'ر', 'ृ': 'ر',
    'ा': 'ا', 'ि': '', 'ी': 'ی', 'ु': '', 'ू': 'و', 'ै': 'ی', 'ो': 'و', 'ौ': 'و',
    'अ': 'ا', 'आ': 'آ', 'इ': 'ا', 'ई': 'ای', 'उ': 'ا', 'ऊ': 'او', 'ए': 'اے', 'ऐ': 'اے', 'ओ': 'او', 'औ': 'او',
    'ं': 'ں', 'ँ': 'ں', '्': '', '।': '۔', '…': '...', '?': '؟', '!': '!'
}

def _devanagari_token_to_urdu(clean: str) -> str:
    """Converts a single normalized Devanagari token (including izafat compounds) to Urdu Nastaliq."""
    if not clean:
        return clean
    if clean in URDU_POETIC_DICTIONARY:
        return URDU_POETIC_DICTIONARY[clean]

    # Dynamic izafat compounds such as 'जुनून-ए-जवानी' -> 'جنونِ جوانی'
    if '-ए-' in clean:
        parts = [p for p in clean.split('-ए-') if p]
        if len(parts) >= 2:
            urdu_parts = []
            for idx, part in enumerate(parts):
                up = _devanagari_token_to_urdu(part)
                if idx < len(parts) - 1:
                    if part.endswith(('ा', 'ी', 'ो', 'ू', 'े', 'ै', 'ौ', 'आ', 'ई', 'ऊ')):
                        urdu_parts.append(f"{up}ئے ")
                    else:
                        urdu_parts.append(f"{up}\u0650 ")
                else:
                    urdu_parts.append(up)
            return "".join(urdu_parts)

    # Split Hindi conjunctive participle '-कर' (e.g. डूबकर -> ڈوب کر, मुस्कुराकर -> مسکرا کر)
    if (
        clean.endswith('कर')
        and len(clean) >= 5
        and clean not in _NON_CONJUNCTIVE_KAR_WORDS
        and not clean.endswith(('ोकर', 'ौकर'))
    ):
        stem = clean[:-2]
        if len(stem) >= 2 and not stem.endswith('्'):
            return f"{_devanagari_token_to_urdu(stem)} کر"

    # Separate Urdu negative prefix 'बे-' cleanly so Neural Urdu voices don't merge vowels
    if clean.startswith('बे') and len(clean) >= 5 and clean not in _NON_PREFIX_BE_WORDS:
        return f"بے {_devanagari_token_to_urdu(clean[2:])}"

    # Orthographic character & nuqta fallback for unlisted Devanagari words
    t = clean
    for k, v in (
        ('क़', 'ق'), ('क\u093c', 'ق'),
        ('ख़', 'خ'), ('ख\u093c', 'خ'),
        ('ग़', 'غ'), ('ग\u093c', 'غ'),
        ('ज़', 'ز'), ('ज\u093c', 'ز'),
        ('ड़', 'ڑ'), ('ड\u093c', 'ڑ'),
        ('ढ़', 'ڑھ'), ('ढ\u093c', 'ڑھ'),
        ('फ़', 'ف'), ('फ\u093c', 'ف'),
        ('झ़', 'ژ'), ('झ\u093c', 'ژ'),
        ('ऋ', 'ر'), ('ृ', 'ر'),
    ):
        t = t.replace(k, v)

    # Common conjunct clusters before char-by-char fallback
    t = t.replace('क्ष', 'کش').replace('त्र', 'تر').replace('ज्ञ', 'گی').replace('श्र', 'شر')

    chars = list(t)
    n_chars = len(chars)
    word_urdu = []

    for i, ch in enumerate(chars):
        prev_ch = chars[i - 1] if i > 0 else ''
        next_ch = chars[i + 1] if i + 1 < n_chars else ''
        # Collapse Hindi geminated halant consonants (e.g. म्म -> م, न्न -> ن) since Urdu never doubles glyph letters
        if prev_ch == '्' and i >= 2 and ch == chars[i - 2]:
            continue
        if i == 0 and ch in ('ए', 'ऐ') and n_chars > 1:
            word_urdu.append('ای')
        elif ch in ('े', 'ै'):
            # Final 'े'/'ै' -> bari ye 'ے'; medial -> chhoti ye 'ی'
            word_urdu.append('ے' if i == n_chars - 1 else 'ی')
        elif ch in ('ं', 'ँ'):
            # Word-final nasal -> nun ghunna 'ں'; medial nasal -> noon 'ن'
            word_urdu.append('ں' if i == n_chars - 1 else 'ن')
        elif ch in ('इ', 'ई') and i > 0 and prev_ch in 'ाोूऔ':
            word_urdu.append('ئی' if (ch == 'ई' or i == n_chars - 1) else 'ئ')
        elif ch == 'ई' and i > 0:
            word_urdu.append('ئی' if i == n_chars - 1 else 'ئ')
        elif ch == 'इ' and i == n_chars - 1:
            word_urdu.append('ئی')
        elif ch == 'य' and i > 0 and prev_ch in ('ा', 'आ', 'ु', 'ू', 'ो', 'ौ') and next_ch == 'े' and (
            i + 1 == n_chars - 1 or (i + 2 == n_chars - 1 and chars[i + 2] in ('ँ', 'ं'))
        ):
            word_urdu.append('ئ')
        elif ch == 'ए' and i > 0 and next_ch in ('ँ', 'ं') and i + 1 == n_chars - 1:
            word_urdu.append('ئی')
        elif ch == 'ए' and i == n_chars - 1:
            word_urdu.append('ئے')
        elif ch == 'ः':
            word_urdu.append('ہ')
        elif ch == 'ा' and next_ch in ('ँ', 'ं') and i + 1 == n_chars - 1:
            word_urdu.append('ا')
        else:
            word_urdu.append(D2U_BASE.get(ch, ch))

    return ''.join(word_urdu)


def devanagari_to_urdu_script(text: str) -> str:
    """
    Converts Devanagari Hindi or Roman Hinglish poetry into authentic Urdu Nastaliq/Perso-Arabic script.
    Required for Edge-TTS Urdu models (ur-IN-SalmanNeural, ur-PK-AsadNeural, ur-IN-GulNeural, ur-PK-UzmaNeural)
    which skip or misread Devanagari and Roman text.
    """
    if not text:
        return text

    if is_latin_or_hinglish(text):
        text = transliterate_to_devanagari(text)

    text = normalize_nuqtas(text)

    tokens = re.split(r'(\s+|[,\.।?!…۔،])', text)
    result = []

    for token in tokens:
        clean = token.strip()
        if not clean:
            result.append(token)
            continue

        lead_q = ''
        trail_q = ''
        m_q = re.match(r'^([\'\"“”‘’\(\[]+)(.+?)([\'\"“”‘’\)\]]+)$', clean)
        if m_q:
            lead_q, clean, trail_q = m_q.group(1), m_q.group(2), m_q.group(3)

        if clean in {',', '،'}:
            result.append('،')
            continue
        if clean in {'?', '؟'}:
            result.append('؟')
            continue
        if clean in {'।', '۔', '.', '...'}:
            result.append('۔')
            continue

        result.append(f"{lead_q}{_devanagari_token_to_urdu(clean)}{trail_q}")

    return ''.join(result)

# Comprehensive Devanagari to Roman Hinglish Dictionary (tuned for en-IN Indian-English G2P)
D2R_WORD_DICT: dict[str, str] = {
    'मेरी': 'meree', 'तेरी': 'teree', 'हमारी': 'hamaari', 'अपनी': 'apni',
    'मेरा': 'meraa', 'तेरा': 'teraa', 'हमारा': 'hamaara', 'अपना': 'apna',
    'मेरे': 'mere', 'तेरे': 'tere', 'हमारे': 'hamaare', 'अपने': 'apne',
    'मुझे': 'mujhe', 'तुझे': 'tujhe', 'हमें': 'humein', 'उसे': 'use', 'उन्हें': 'unhein',
    'मुझको': 'mujhko', 'तुझको': 'tujhko', 'हमको': 'humko',
    'के': 'kay', 'की': 'kee', 'का': 'kaa', 'को': 'koh', 'से': 'say', 'में': 'may',
    'पर': 'par', 'तक': 'tak', 'ने': 'nay', 'भी': 'bhee', 'ही': 'hee', 'तो': 'toh',
    'ना': 'na', 'नहीं': 'naheen', 'है': 'hai', 'हैं': 'hain', 'था': 'thaa',
    'थी': 'thee', 'थे': 'thay', 'हो': 'ho', 'हूँ': 'hoon', 'मैं': 'mai', 'एक': 'aik',
    'रहे': 'rahe', 'रहा': 'raha', 'रही': 'rahi', 'कर': 'kar', 'किया': 'kiya', 'गए': 'gaye',
    'गया': 'gaya', 'गई': 'gayi', 'हम': 'hum', 'तुम': 'tum', 'आप': 'aap',
    'वो': 'woh', 'ये': 'yeh', 'जो': 'jo', 'अब': 'ab', 'जब': 'jab', 'तब': 'tab',
    'कब': 'kab', 'सब': 'sab', 'क्या': 'kya', 'क्यों': 'kyun', 'कहाँ': 'kahaan',
    'यहाँ': 'yahaan', 'वहाँ': 'wahaan', 'जहाँ': 'jahaan', 'धुआँ': 'dhuan',
    'गुज़ारिशों': 'guzaarisho', 'गुजारिशों': 'gujaarisho',
    'हाथ': 'haath', 'आता': 'aataa', 'आती': 'aatee', 'आते': 'aatay',
    'हर': 'har', 'लम्हा': 'lamhaa', 'लम्हों': 'lamhon', 'हसीं': 'haseen', 'हसीन': 'haseen',
    'लगता': 'lagtaa', 'लगती': 'lagtee', 'लगते': 'lagtay',
    'डूबकर': 'doob kar', 'मुस्कुराकर': 'muskuraa kar', 'बैठकर': 'baith kar',
    'सुनकर': 'sun kar', 'देखकर': 'dekh kar', 'सोचकर': 'soch kar', 'बहाकर': 'bahaa kar',
    'आज': 'aaj', 'कुछ': 'kuchh', 'भरे': 'bharay', 'राहों': 'raahon',
    'मुस्कान': 'muskaan', 'राज़': 'raaz', 'किताब': 'kitaab', 'खुली': 'khulee', 'खुला': 'khulaa', 'खुले': 'khulay', 'खुलना': 'khulna', 'सिर्फ़': 'sirf', 'सिर्फ': 'sirf',
    'रूह': 'rooh', 'दफ़न': 'dafan', 'दफ़्न': 'dafan', 'जज़्बात': 'jazbaat', 'कोई': 'koee',
    'ज़िगर': 'jigar', 'तल्ख़': 'talkh', 'मुंतज़िर': 'muntazir', 'शफ़क़': 'shafaq',
    'सुनने': 'sunne', 'वाला': 'waala', 'वाली': 'waali', 'वाले': 'waale', 'पीछे': 'peechhay',
    'ख़ुद': 'khud', 'तकरार': 'takraar', 'साथ': 'saath', 'छूटना': 'chhootna',
    'दस्तूर': 'dastoor', 'अकेले': 'akele', 'अकेला': 'akela', 'रहना': 'rehna',
    'ग़ुरूर': 'guroor', 'दिल': 'dil', 'ज़िद': 'zidd', 'बस': 'bas', 'इतनी': 'itni',
    'इतना': 'itna', 'इतने': 'itne', 'सी': 'si', 'सा': 'sa', 'जिगर': 'jigar',
    'पास': 'paas', 'ज़रूर': 'zaroor', 'ज़िंदगी': 'zindagi', 'नज़र': 'nazar',
    'नज़रें': 'nazrein', 'इंतज़ार': 'intezaar', 'ग़ज़ल': 'ghazal', 'ख़ामोशी': 'khaamoshi',
    'ख़ामोश': 'khaamosh', 'ख़्वाब': 'khwaab', 'ख़याल': 'khayaal', 'ख़ुदा': 'khuda',
    'ग़म': 'gham', 'इश्क़': 'ishq', 'शौक़': 'shauq', 'क़सम': 'qasam', 'वक़्त': 'waqt',
    'हक़ीक़त': 'haqeeqat', 'शायरी': 'shayari', 'शायर': 'shayar', 'महफ़िल': 'mehfil',
    'आँखों': 'aankhon', 'आँखें': 'aankhen', 'आँसू': 'aansoo', 'प्यार': 'pyaar',
    'मोहब्बत': 'mohabbat', 'दर्द': 'dard', 'याद': 'yaad', 'यादें': 'yaadein',
    'बात': 'baat', 'बातें': 'baatein', 'रात': 'raat', 'रातें': 'raatein',
    'ज़ुल्फ़ें': 'zulfein', 'ज़ुल्फ़': 'zulf', 'साफ़': 'saaf', 'माफ़': 'maaf',
    'आसमान': 'aasmaan', 'ज़मीन': 'zameen', 'एहसास': 'ehsaas', 'एह्सास': 'ehsaas',
    'मोहताज': 'mohtaaj', 'मोहताज़': 'mohtaaj', 'मोह्ताज': 'mohtaaj', 'मोहताजी': 'mohtaajee',
    'नब्ज़': 'nabz', 'नब्ज': 'nabj', 'नब्ज़्': 'nabz',
    'राख': 'raakh', 'छोड़': 'chhod', 'फिसल': 'phisal', 'फ़िसल': 'fisal',
    'रहम-ओ-करम': 'reham-o-karam', 'रहमो करम': 'reham-o-karam', 'रहम': 'reham', 'करम': 'karam',
    'मेहमान': 'mehmaan', 'मेह्मान': 'mehmaan', 'रहमत': 'rehmat', 'रेह्मत': 'rehmat',
    'सोहबत': 'sohbat', 'सोह्बत': 'sohbat', 'शहज़ादा': 'shehzaada', 'शेह्ज़ादा': 'shehzaada'
}

D2R_CONSONANTS: dict[str, str] = {
    'क': 'k', 'ख': 'kh', 'ग': 'g', 'घ': 'gh', 'ङ': 'n',
    'च': 'ch', 'छ': 'chh', 'ज': 'j', 'झ': 'jh', 'ञ': 'n',
    'ट': 't', 'ठ': 'th', 'ड': 'd', 'ढ': 'dh', 'ण': 'n',
    'त': 't', 'थ': 'th', 'द': 'd', 'ध': 'dh', 'न': 'n',
    'प': 'p', 'फ': 'ph', 'ब': 'b', 'भ': 'bh', 'म': 'm',
    'य': 'y', 'र': 'r', 'ल': 'l', 'व': 'v',
    'श': 'sh', 'ष': 'sh', 'स': 's', 'ह': 'h',
    'क़': 'q', 'ख़': 'kh', 'ग़': 'gh', 'ज़': 'z', 'ड़': 'r', 'ढ़': 'rh', 'फ़': 'f', 'झ़': 'zh',
    'ज्ञ': 'gy', 'क्ष': 'ksh', 'त्र': 'tr', 'श्र': 'shr',
}

D2R_VOWELS: dict[str, str] = {
    'अ': 'a', 'आ': 'aa', 'इ': 'i', 'ई': 'ee', 'उ': 'u', 'ऊ': 'oo',
    'ए': 'e', 'ऐ': 'ai', 'ओ': 'o', 'औ': 'au', 'ऋ': 'ri'
}

D2R_MATRAS: dict[str, str] = {
    'ा': 'aa', 'ि': 'i', 'ी': 'ee', 'ु': 'u', 'ू': 'oo',
    'े': 'e', 'ै': 'ai', 'ो': 'o', 'ौ': 'au', 'ृ': 'ri'
}

def devanagari_to_roman_hinglish(text: str) -> str:
    """
    Converts Devanagari text into natural Romanized Hinglish phonetics.
    Used for Multilingual Indian voices (en-IN-PrabhatNeural, en-IN-NeerjaNeural)
    to produce clean, accent-accurate poetic recitations without skipping lines.
    """
    if not text:
        return text

    from backend.services.phonetic_guard import normalize_devanagari_for_tts
    text = normalize_devanagari_for_tts(normalize_nuqtas(text))
    tokens = re.split(r'(\s+|[,\.।?!…۔،])', text)
    result = []

    for token in tokens:
        clean = token.strip()
        if not clean:
            result.append(token)
            continue

        if clean in D2R_WORD_DICT:
            result.append(D2R_WORD_DICT[clean])
            continue

        if '-ए-' in clean:
            parts = [devanagari_to_roman_hinglish(p) for p in clean.split('-ए-') if p]
            result.append('-e-'.join(parts))
            continue

        if (
            clean.endswith('कर')
            and len(clean) >= 5
            and clean not in _NON_CONJUNCTIVE_KAR_WORDS
            and not clean.endswith(('ोकर', 'ौकर'))
        ):
            stem_rom = devanagari_to_roman_hinglish(clean[:-2])
            result.append(f"{stem_rom} kar")
            continue

        if clean in {',', '،'}:
            result.append(',')
            continue
        if clean in {'.', '।', '۔'}:
            result.append('.')
            continue
        if clean in {'...', '…'}:
            result.append('...')
            continue
        if clean in {'?', '؟'}:
            result.append('?')
            continue
        if clean == '!':
            result.append('!')
            continue

        # Transliterate using atomic Devanagari grapheme units ([base + optional U+093C] & core conjuncts)
        # so nuqtas (ज़/फ़/क़/ख़/ग़/ड़/ढ़/झ़), medial halants, and schwa deletion stay intact.
        t = normalize_devanagari_for_tts(clean)
        units: list[str] = []
        idx = 0
        nt = len(t)
        while idx < nt:
            if t[idx:idx + 3] in ('ज्ञ', 'क्ष', 'त्र', 'श्र'):
                units.append(t[idx:idx + 3])
                idx += 3
            elif idx + 1 < nt and t[idx + 1] == '\u093c':
                units.append(t[idx:idx + 2])
                idx += 2
            elif t[idx] == '\u093c':
                idx += 1
            else:
                units.append(t[idx])
                idx += 1

        n = len(units)
        word = []
        i = 0
        while i < n:
            ch = units[i]
            if ch in D2R_VOWELS:
                word.append(D2R_VOWELS[ch])
                i += 1
            elif ch in D2R_CONSONANTS:
                c_str = D2R_CONSONANTS[ch]
                if i + 1 < n:
                    nxt = units[i + 1]
                    if nxt in D2R_MATRAS:
                        word.append(c_str + D2R_MATRAS[nxt])
                        i += 2
                    elif nxt == '्':
                        word.append(c_str)
                        i += 2
                    elif nxt in ('ं', 'ँ'):
                        word.append(c_str + 'an')
                        i += 2
                    elif nxt == 'ः':
                        word.append(c_str + 'ah')
                        i += 2
                    elif nxt in D2R_CONSONANTS or nxt in D2R_VOWELS:
                        # Hindi medial schwa deletion before C+V syllables (e.g. लगता -> lagtaa, करता -> kartaa)
                        drop_schwa = (
                            i > 0
                            and nxt in D2R_CONSONANTS
                            and units[i - 1] != '्'
                            and i + 2 < n
                            and units[i + 2] in D2R_MATRAS
                        )
                        word.append(c_str if drop_schwa else (c_str + 'a'))
                        i += 1
                    else:
                        word.append(c_str)
                        i += 1
                else:
                    word.append(c_str)
                    i += 1
            elif ch in D2R_MATRAS:
                word.append(D2R_MATRAS[ch])
                i += 1
            elif ch in ('ं', 'ँ'):
                word.append('n')
                i += 1
            elif ch == 'ः':
                word.append('h')
                i += 1
            elif ch == '्':
                i += 1
            else:
                word.append(ch)
                i += 1

        result.append(''.join(word))

    return ''.join(result)


# Config-Driven Broadcast Crispness & Soundscape De-Mask Preset (Single Source of Truth)
VOCAL_CRISPNESS_PROFILE = {
    "female_soprano": {
        "highpass_hz": 100,
        "mud_hz": 320,
        "mud_q": 1.1,
        "mud_db": -2.8,
        "body_hz": 185,
        "body_q": 1.2,
        "body_db": 0.5,
        "presence_hz": 3200,
        "presence_q": 0.9,
        "presence_db": 3.2,
        "air_hz": 9000,
        "air_db": 2.2,
    },
    "male_baritone": {
        "highpass_hz": 85,
        "mud_hz": 300,
        "mud_q": 1.1,
        "mud_db": -2.6,
        "body_hz": 170,
        "body_q": 1.2,
        "body_db": 0.9,
        "presence_hz": 2850,
        "presence_q": 0.9,
        "presence_db": 3.0,
        "air_hz": 8800,
        "air_db": 2.0,
    },
    "sibilance": {
        "deesser_filter": "deesser=i=0.30:m=0.45:f=0.52:s=o",
        "fallback_notch_filter": "equalizer=f=6400:t=q:w=3.2:g=-2.0",
    },
    "dynamics": {
        "comp_threshold_db": -16,
        "comp_ratio": 1.8,
        "comp_attack_ms": 14,
        "comp_release_ms": 95,
        "comp_makeup_db": 0.5,
        "limiter_limit_linear": 0.841,  # -1.5 dBTP ceiling (universal FFmpeg syntax)
        "limiter_attack_ms": 5,
        "limiter_release_ms": 50,
    },
    "soundscape_pocket": {
        "highpass_hz": 75,
        "pocket_low_hz": 1500,
        "pocket_low_q": 0.9,
        "pocket_low_db": -2.4,
        "pocket_hz": 3000,
        "pocket_q": 0.9,
        "pocket_db": -3.4,
        "air_roll_hz": 6500,
        "air_roll_db": -2.0,
    },
}


def split_utf8_stanza_chunks(text: str, max_bytes: int = 4000) -> List[str]:
    """
    Splits long poems/prose on stanza (`\\n\\n`), line (`\\n`), sentence, or word
    boundaries so every chunk stays strictly <= `max_bytes` UTF-8 bytes
    (safely beneath Google Cloud Chirp 3: HD's 5,000-byte request limit).
    """
    raw = str(text or "").strip()
    if not raw:
        return []
    limit = max(256, int(max_bytes or 4000))
    if len(raw.encode("utf-8")) <= limit:
        return [raw]

    def _split_oversized_block(block: str) -> List[str]:
        if len(block.encode("utf-8")) <= limit:
            return [block]
        # Split on sentence punctuation first, then words, then hard byte boundaries
        sentences = [s.strip() for s in re.split(r"(?<=[।.!?\u06D4\u061F])\s+", block) if s.strip()]
        if len(sentences) <= 1:
            sentences = [w for w in block.split() if w]
        out: List[str] = []
        cur = ""
        for part in sentences:
            cand = f"{cur} {part}".strip() if cur else part
            if len(cand.encode("utf-8")) <= limit:
                cur = cand
                continue
            if cur:
                out.append(cur)
                cur = ""
            if len(part.encode("utf-8")) <= limit:
                cur = part
            else:
                # Character-level UTF-8 byte cap
                piece = ""
                for ch in part:
                    if len((piece + ch).encode("utf-8")) > limit and piece:
                        out.append(piece)
                        piece = ch
                    else:
                        piece += ch
                if piece:
                    cur = piece
        if cur:
            out.append(cur)
        return out

    stanzas = [st.strip() for st in re.split(r"\n\s*\n+", raw) if st.strip()]
    chunks: List[str] = []
    cur_chunk = ""
    for stanza in stanzas:
        sep = "\n\n" if cur_chunk else ""
        candidate = f"{cur_chunk}{sep}{stanza}".strip()
        if len(candidate.encode("utf-8")) <= limit:
            cur_chunk = candidate
            continue
        if cur_chunk:
            chunks.append(cur_chunk)
            cur_chunk = ""
        if len(stanza.encode("utf-8")) <= limit:
            cur_chunk = stanza
        else:
            # Split overflowing stanza by individual lines
            for line in [ln.strip() for ln in stanza.splitlines() if ln.strip()]:
                line_sep = "\n" if cur_chunk else ""
                line_cand = f"{cur_chunk}{line_sep}{line}".strip()
                if len(line_cand.encode("utf-8")) <= limit:
                    cur_chunk = line_cand
                else:
                    if cur_chunk:
                        chunks.append(cur_chunk)
                        cur_chunk = ""
                    for sub in _split_oversized_block(line):
                        chunks.append(sub)
    if cur_chunk:
        chunks.append(cur_chunk)
    return chunks


def build_pitch_adaptive_eq_params(
    voice_family: str,
    pitch_hz: Any = 0,
    voice_id: Optional[str] = None,
    voice_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Return a non-destructive copy of `VOCAL_CRISPNESS_PROFILE[voice_family]`
    with subtle pitch-adaptive EQ trims folded in for single-pass crispness.
    """
    base = dict(VOCAL_CRISPNESS_PROFILE.get(voice_family) or VOCAL_CRISPNESS_PROFILE["male_baritone"])
    try:
        from backend.pitch_delivery import get_pitch_delivery_profile

        profile = get_pitch_delivery_profile(
            pitch_hz=pitch_hz,
            voice_id=voice_id or (voice_meta or {}).get("id"),
            voice_meta=voice_meta,
        )
        trim = profile.get("dsp_trim") or {}
    except Exception:
        trim = {}

    base["mud_db"] = round(float(base["mud_db"]) + float(trim.get("mud_cut_db", 0.0) or 0.0), 2)
    base["presence_db"] = round(float(base["presence_db"]) + float(trim.get("presence_boost_db", 0.0) or 0.0), 2)
    base["body_db"] = round(float(base["body_db"]) + float(trim.get("warmth_db", 0.0) or 0.0), 2)
    base["air_db"] = round(float(base["air_db"]) + float(trim.get("treble_trim_db", 0.0) or 0.0), 2)
    base["pitch_dsp_trim"] = dict(trim)
    return base




