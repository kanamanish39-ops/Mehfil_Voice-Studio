import re
import unicodedata
from typing import Optional, Dict, Any
from pydub import AudioSegment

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
    (r'\b(?:qayamat|kayamat)\b', 'क़यामत'),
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

def pre_process_hinglish_poetics(text: str) -> str:
    """
    Substitutes high-frequency poetic Hinglish words with authentic Devanagari
    before calling general transliteration so meter and nuqtas are preserved.
    """
    processed = text
    for pattern, replacement in COMPILED_HINGLISH_PATTERNS:
        processed = pattern.sub(replacement, processed)
    return processed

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
    Stage 1: 4-Tier Context-Aware Hinglish-to-Devanagari Engine.
    Converts Roman/Hinglish poetry into nuqta-exact Devanagari line-by-line while keeping
    true English clauses safe and preserving all line breaks and punctuation.
    """
    if not is_latin_or_hinglish(text):
        return normalize_nuqtas(apply_urdu_talaffuz_dictionary(text))

    from backend.hinglish_engine import transliterate_hinglish_line
    converted_lines = [
        transliterate_hinglish_line(line, target_script="hindi") if line.strip() else ""
        for line in text.splitlines()
    ]
    converted = "\n".join(converted_lines)
    return normalize_nuqtas(apply_urdu_talaffuz_dictionary(converted))

# Crikk-Style 12-Emotion Profiles & Poet Reciter Styles (अंदाज़-ए-बयाँ)
from backend.emotion_engine import EMOTION_PROFILES as POET_RECITER_STYLES, compute_emotion_prosody

def compute_line_prosody(
    style_key: str,
    is_misra_e_sani: bool,
    manual_speed: Optional[float] = None,
    manual_pitch: Optional[int] = None,
    intensity_key: str = "balanced"
) -> tuple[int, int, str, str]:
    """
    Combines reciter style/emotion preset with intensity scaling and manual speed/pitch offsets,
    strictly clamped within the neural safe-zone (rate: [-18%, +15%], pitch: [-6Hz, +6Hz]).
    Formats edge-tts parameters with explicit leading signs: f"{rate:+d}%" and f"{pitch:+d}Hz".
    """
    final_rate, final_pitch, rate_str, pitch_str, _, _ = compute_emotion_prosody(
        emotion_key=style_key,
        intensity_key=intensity_key,
        is_misra_e_sani=is_misra_e_sani,
        manual_speed=manual_speed,
        manual_pitch=manual_pitch
    )
    return final_rate, final_pitch, rate_str, pitch_str

def apply_dsp_time_stretch(segment: AudioSegment, stretch_ratio: float) -> AudioSegment:
    """Clean transparent pass-through: avoids artificial time-stretch artifacts."""
    return segment

def apply_studio_vocal_mastering(segment: AudioSegment) -> AudioSegment:
    """Clean transparent pass-through: removes aggressive EQ and dynamic compression."""
    return segment

def parse_into_recitation_units(formatted_text: str, is_auto_format: bool = True) -> list[dict]:
    """
    Whole-Misra Poetic FlowEngine Parser:
    Parses poetry into full-line recitation units (whole misras), preserving internal
    commas (,) and ellipses (...) so that the neural TTS engine breathes naturally
    across the entire line without choppy fragmentation.

    When is_auto_format is False, lines are kept verbatim from user text without altering words.
    """
    formatted_text = re.sub(r"[\u200b\ufeff\u200e\u200f]", "", formatted_text or "")
    units = []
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
                "is_last_line_in_stanza": is_last_line_in_stanza
            })
            misra_counter += 1

            # Pauses:
            if not is_last_line_in_stanza:
                # Inter-misra pause
                units.append({
                    "type": "pause",
                    "pause_type": "misra",
                    "description": "मिसरा ठहराव (Inter-Misra Suspense Waqfa)"
                })

        # Inter-sher pause (between couplets)
        if s_idx < total_stanzas - 1:
            units.append({
                "type": "pause",
                "pause_type": "sher",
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
    'माजरा': 'ماجرا', 'माज़रा': 'ماجرا',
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
    'ज़िगर': 'زگر', 'जिगर': 'جگر', 'तल्ख़': 'تلخ', 'मुंतज़िर': 'منتظر', 'शफ़क़': 'شفق',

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
    'बेवफ़ाई': 'بے وفائی', 'इश्क़': 'عشق', 'शौक़': 'شوق', 'क़यामत': 'قیامت', 'क़रीब': 'قریب', 'क़दम': 'قدم',
    'क़सम': 'قسم', 'क़िस्मत': 'قسمت', 'क़ाबिल': 'قابل', 'हक़': 'حق', 'वक़्त': 'وقت', 'हक़ीक़त': 'حقیقت', 'मौक़ा': 'موقع',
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
    'गुज़ारिशों': 'گزارشوں', 'गुजारिशों': 'گجارسوں', 'गुजारिश': 'گجارس',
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
    'बेरहम': 'بے رحم', 'बे-रहम': 'بے رحم', 'बेरह्म': 'بے رحم', 'बे-रह्म': 'بے رحم',
    'बेरेह्म': 'بے رحم', 'बेरेहम': 'بے رحم', 'बेरैह्म': 'بے رحم', 'बेरैहेम': 'بے رحم',
    'राहों': 'راہوں', 'साँसों': 'سانسوں', 'बाहों': 'باہوں', 'सहर': 'سحر', 'ज़हर': 'زہر',
    'क़ब्र': 'قبر', 'कब्र': 'قبر', 'कफ़न': 'کفن', 'कफन': 'کفن', 'शुक्र': 'شکر', 'सब्र': 'صبر', 'सब्रों': 'صبروں', 'उम्र': 'عمر',
    # Poetic nouns, conjunctive participles & common ambiguous Hindi-Urdu words
    'लम्हा': 'لمحہ', 'लम्हों': 'لمحوں', 'लम्हे': 'لمحے',
    'भुलाने': 'بھلانے', 'जलाने': 'جلانے', 'कोशिश': 'کوشش',
    'मसरूफ़': 'مصروف', 'मसरूफ': 'مصروف', 'आईने': 'آئینے', 'आईना': 'آئینہ',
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
    'जन्नत': 'جنت', 'शिद्दत': 'شدت', 'मुद्दत': 'مدت', 'हिम्मत': 'ہمت', 'इज़्ज़त': 'عزت', 'तसल्ली': 'تسلی', 'खुलूस': 'خلوص',
    'आशिक़': 'عاشق', 'आशिक': 'عاشق', 'अश्क': 'اشک', 'अश्कों': 'اشکوں',
    'कोह': 'کوہ', 'हिमालय': 'ہمالیہ', 'कोहे हिमालय': 'کوہے ہمالیہ',
    'डूब': 'ڈوب', 'डूबा': 'ڈوبا', 'डूबी': 'ڈوبی', 'डूबे': 'ڈوبے',
    'घूँट': 'گھونٹ', 'सूख': 'سوکھ', 'सूखा': 'سوکھا', 'सूखी': 'سوکھی', 'सूखे': 'سوکھے',
    'भूल': 'بھول', 'भूलना': 'بھولنا', 'मारे': 'مارے', 'गिर': 'گر', 'गिरा': 'گرا',
    'सर्द': 'سرد', 'आह': 'آہ', 'तरफ़': 'طرف', 'तरफ': 'طرف',
    'क़यामत': 'قیامت', 'कयामत': 'قیامت', 'टूट': 'ٹوٹ', 'टूटा': 'ٹوٹا', 'टूटी': 'ٹوٹی', 'टूटे': 'ٹوٹے',
    'होंठ': 'ہونٹ', 'होंठों': 'ہونٹوں', 'हूंत': 'ہونٹ', 'हूंतों': 'ہونٹوں', 'होठ': 'ہونٹ', 'होठों': 'ہونٹوں',
    'जैसे': 'جیسے', 'जयसे': 'جیسے', 'मंज़िल': 'منزل', 'मगर': 'مگر', 'लगता': '\u0644\u06af\u062a\u0627',
    'ख़ामोश': 'خاموش', 'खामोश': 'خاموش',
    'जितना': 'جتنا', 'जितनी': 'جتنی', 'जितने': 'جتنے',
    'उतना': 'اتنا', 'उतनी': 'اتنی', 'उतने': 'اتنے',
    'कितना': 'کتنا', 'कितनी': 'کتنی', 'कितने': 'کتنے',
    'जीतना': 'جیتنا', 'जीता': 'جیتا', 'जीती': 'جیتی', 'जीते': 'جیتے',
    'दीन': 'دین', 'ईमान': 'ایمان', 'बढ़': 'بڑھ', 'शहर': 'شہر',
    'सूना': 'سونا', 'सूनी': 'سونی', 'सूने': 'سونے',
    'अँधेरे': 'اندھیرے', 'अंधेरे': 'اندھیرے',
    'दीया': 'دیا', 'दिया': 'دیا', 'जलाया': 'جلایا', 'चाहा': 'چاہا',
    'वजह': 'وجہ', 'पता': 'پتہ', 'पत्ता': 'پتا', 'शोक': 'شوک',
    'बूरा': 'بورا', 'बुरा': 'برا', 'मील': 'میل', 'मिलना': 'ملنا', 'ओर': 'اور',
    'मालूम': 'معلوم', 'क़िस्सा': 'قصہ', 'ख़त': 'خط', 'ग़लत': 'غلط', 'ख़ाली': 'خالی',
    'बाक़ी': 'باقی', 'ख़त्म': 'ختم', 'हाल': 'حال', 'हल': 'حل', 'जाएगी': 'جائے گی', 'जाएगा': 'جائے گا',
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
    'क़': 'ق', 'ख़': 'خ', 'ग़': 'غ', 'ज़': 'ز', 'ड़': 'ڑ', 'ढ़': 'ڑھ', 'फ़': 'ف',
    'ा': 'ا', 'ि': '', 'ी': 'ی', 'ु': '', 'ू': 'و', 'ै': 'ی', 'ो': 'و', 'ौ': 'و', 'ॉ': 'ا',
    'अ': 'ا', 'आ': 'آ', 'इ': 'ا', 'ई': 'ای', 'उ': 'ا', 'ऊ': 'او', 'ए': 'اے', 'ऐ': 'اے', 'ओ': 'او', 'औ': 'او', 'ऑ': 'آ',
    'ं': 'ں', 'ँ': 'ں', '्': '', '।': '۔', '…': '…', '?': '؟', '!': '!'
}

def _devanagari_token_to_urdu(clean: str) -> str:
    """Converts a single normalized Devanagari token (including izafat compounds) to Urdu Nastaliq."""
    if not clean:
        return clean
    if clean in URDU_POETIC_DICTIONARY:
        return URDU_POETIC_DICTIONARY[clean]

    # Normalize Devanagari '-ई-' izafat slip cleanly before splitting
    clean = re.sub(r"([\u0900-\u097F])[-–—][इई][-–—]([\u0900-\u097F])", r"\1-ए-\2", clean)

    # Dynamic izafat compounds such as 'जुनून-ए-जवानी' -> 'جنونِ جوانی'
    if '-ए-' in clean:
        parts = [p for p in clean.split('-ए-') if p]
        if len(parts) >= 2:
            urdu_parts = []
            for idx, part in enumerate(parts):
                up = _devanagari_token_to_urdu(part)
                if idx < len(parts) - 1:
                    if part.endswith('ा') and up.endswith('ہ'):
                        urdu_parts.append(f"{up[:-1]}\u06C2 ")
                    elif part.endswith(('ा', 'ी', 'ो', 'ू', 'े', 'ै', 'ौ', 'आ', 'ई', 'ऊ')):
                        urdu_parts.append(f"{up}ئے ")
                    else:
                        urdu_parts.append(f"{up}\u0650 ")
                else:
                    urdu_parts.append(up)
            return "".join(urdu_parts)

    if '-' in clean and clean not in URDU_POETIC_DICTIONARY:
        sub_parts = clean.split('-')
        if all(sub_parts):
            return '-'.join(_devanagari_token_to_urdu(p) for p in sub_parts)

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
        elif ch == 'ि' and i == n_chars - 1:
            word_urdu.append('ی')
        elif ch == 'ु' and next_ch in ('ओ', 'उ', 'ऊ', 'ए'):
            word_urdu.append('و')
        elif ch in ('ओ', 'ऊ') and i > 0 and prev_ch in 'ािीुूेैोौ':
            word_urdu.append('ؤ')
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
    'मुझे': 'mujhe', 'तुझे': 'tujhe', 'हमें': 'humein', 'उसे': 'usay', 'उन्हें': 'unhein',
    'उसने': 'usnay', 'दिये': 'diyay', 'दिए': 'diyay', 'निकले': 'niklay', 'क़ाबिल': 'kaabil', 'काबिल': 'kaabil',
    'आशियाने': 'aashiyaanay', 'भुलाने': 'bhulaanay', 'जलाने': 'jalaanay', 'सताने': 'sataanay', 'निभाने': 'nibhaanay', 'रहे': 'rahay',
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
    'ज़िगर': 'zigar', 'तल्ख़': 'talkh', 'मुंतज़िर': 'muntazir', 'शफ़क़': 'shafaq',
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
    'आसमान': 'aasmaan', 'ज़मीन': 'zameen', 'ज़माना': 'zamaana', 'जमाना': 'jamaana', 'बेहया': 'be-hayaa', 'एहसास': 'ehsaas', 'एह्सास': 'ehsaas',
    'मोहताज': 'mohtaaj', 'मोहताज़': 'mohtaaj', 'मोह्ताज': 'mohtaaj', 'मोहताजी': 'mohtaajee',
    'नब्ज़': 'nabz', 'नब्ज': 'nabj', 'नब्ज़्': 'nabz',
    'राख': 'raakh', 'छोड़': 'chhod', 'फिसल': 'fisal', 'फ़िसल': 'fisal',
    'रहम-ओ-करम': 'reham-o-karam', 'रहमो करम': 'reham-o-karam', 'रहम': 'reham', 'करम': 'karam',
    'मेहमान': 'mehmaan', 'मेह्मान': 'mehmaan', 'रहमत': 'rehmat', 'रेह्मत': 'rehmat',
    'बेरहम': 'bayrehem', 'बे-रहम': 'bayrehem', 'बेरह्म': 'bayrehem', 'बे-रह्म': 'bayrehem',
    'बेरेह्म': 'bayrehem', 'बेरेहम': 'bayrehem', 'बेरैह्म': 'bayrehem', 'बेरैहेम': 'bayrehem',
    'सोहबत': 'sohbat', 'सोह्बत': 'sohbat', 'शहज़ादा': 'shehzaada', 'शेह्ज़ादा': 'shehzaada',
    'क़तरा': 'qatraa', 'अश्क': 'ashk', 'कोह': 'koh', 'हिमालय': 'himaalaya', 'कोहे': 'kohe',
    'डूब': 'doob', 'घूँट': 'ghoont', 'सूख': 'sookh', 'आशिक़': 'aashiq',
    'गिर': 'gir', 'जाए': 'jaaye', 'भूल': 'bhool', 'मारे': 'maare', 'करना': 'karnaa',
    'पी': 'pee', 'ताकि': 'taaki', 'हमेशा': 'hamesha',
    'सर्द': 'sard', 'आह': 'aah', 'ले': 'lay', 'तरफ़': 'taraf', 'तरफ': 'taraf',
    'क़यामत': 'qayaamat', 'कयामत': 'kayaamat', 'टूट': 'toot',
    'होंठ': 'honth', 'होंठों': 'honthon', 'हूंत': 'honth', 'हूंतों': 'honthon', 'होठ': 'honth', 'होठों': 'honthon',
    'जैसे': 'jaisay', 'जयसे': 'jaisay', 'मंज़िल': 'manzil', 'मगर': 'magar', 'लगता': 'lagtaa'
}

D2R_CONSONANTS: dict[str, str] = {
    'क': 'k', 'ख': 'kh', 'ग': 'g', 'घ': 'gh', 'ङ': 'n',
    'च': 'ch', 'छ': 'chh', 'ज': 'j', 'झ': 'jh', 'ञ': 'n',
    'ट': 't', 'ठ': 'th', 'ड': 'd', 'ढ': 'dh', 'ण': 'n',
    'त': 't', 'थ': 'th', 'द': 'd', 'ध': 'dh', 'न': 'n',
    'प': 'p', 'फ': 'ph', 'ब': 'b', 'भ': 'bh', 'म': 'm',
    'य': 'y', 'र': 'r', 'ल': 'l', 'व': 'v',
    'श': 'sh', 'ष': 'sh', 'स': 's', 'ह': 'h',
    'क़': 'q', 'ख़': 'kh', 'ग़': 'gh', 'ज़': 'z', 'ड़': 'r', 'ढ़': 'rh', 'फ़': 'f'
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

    text = normalize_nuqtas(text)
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

        if '-' in clean:
            parts = [devanagari_to_roman_hinglish(p) for p in clean.split('-') if p]
            if parts:
                result.append('-'.join(parts))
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

        # Transliterate character by character preserving nuqta graphemes as single consonants
        _pre_nuqta = {'\u0958': 'क़', '\u0959': 'ख़', '\u095a': 'ग़', '\u095b': 'ज़', '\u095c': 'ड़', '\u095d': 'ढ़', '\u095e': 'फ़'}
        chars = []
        for raw_ch in clean:
            if raw_ch == '\u093c' and chars and (chars[-1] + '\u093c') in D2R_CONSONANTS:
                chars[-1] = chars[-1] + '\u093c'
            elif raw_ch in _pre_nuqta:
                chars.append(_pre_nuqta[raw_ch])
            else:
                chars.append(raw_ch)
        n = len(chars)
        word = []
        i = 0
        while i < n:
            ch = chars[i]
            if ch in D2R_VOWELS:
                word.append(D2R_VOWELS[ch])
                i += 1
            elif ch in D2R_CONSONANTS:
                c_str = D2R_CONSONANTS[ch]
                if i + 1 < n:
                    nxt = chars[i+1]
                    if nxt in D2R_MATRAS:
                        word.append(c_str + D2R_MATRAS[nxt])
                        i += 2
                    elif nxt == '्':
                        word.append(c_str)
                        i += 2
                    elif nxt in ['ं', 'ँ']:
                        word.append(c_str + 'an')
                        i += 2
                    elif nxt in D2R_CONSONANTS or nxt in D2R_VOWELS:
                        # Hindi/Urdu medial schwa deletion:
                        # Only delete after inherent-a consonants or short vowels (never right after long matras like बे/आ)
                        prev_ch = chars[i - 1] if i > 0 else ''
                        prev_allows_coda = (prev_ch in D2R_CONSONANTS) or (prev_ch in {'ि', 'ु', 'ृ'})
                        drop_schwa = False
                        if i > 0 and nxt in D2R_CONSONANTS and prev_allows_coda:
                            if i + 2 < n and chars[i + 2] in D2R_MATRAS:
                                drop_schwa = True
                            elif i + 2 < n and chars[i + 2] in D2R_CONSONANTS:
                                # CVCVC / CVCCVC penultimate closing syllable: नफ़रत->nafrat, मुसलसल->musalsal, शबनम->shabnam
                                after_nxt = chars[i + 3] if i + 3 < n else ''
                                if i + 3 == n or after_nxt in ('-', ' ', 'ं', 'ँ'):
                                    drop_schwa = True
                                elif n >= 5 and i == n - 3 and chars[i + 1] in D2R_CONSONANTS and chars[i + 2] in D2R_CONSONANTS:
                                    drop_schwa = True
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
            elif ch in ['ं', 'ँ']:
                word.append('n')
                i += 1
            else:
                word.append(ch)
                i += 1

        result.append(''.join(word))

    return ''.join(result)


# ==============================================================================
# Kavya (काव्या) Mehfil Poetess Integration (POST /api/sample & /api/synthesize)
# ==============================================================================

def standardize_pcm_44100_mono(segment: AudioSegment) -> AudioSegment:
    """Standardizes speech audio to 44100 Hz mono 16-bit PCM before mastering."""
    from backend.kavya_profile import standardize_kavya_pcm
    return standardize_kavya_pcm(segment)


def prepare_kavya_mehfil_recitation(
    text: str,
    *,
    speed_override: Optional[float] = None,
    pitch_override: Optional[int] = None,
    available_voices: Optional[list[str]] = None,
) -> Dict[str, Any]:
    """
    Prepares the Clear Indian Soprano recitation plan for `kavya-mehfil-poetess`
    using `build_kavya_recitation_plan()` (voice tone & pauses only; commas intact,
    single-timbre native Hindi actor locking).
    """
    from backend.kavya_profile import build_kavya_recitation_plan

    return build_kavya_recitation_plan(
        text,
        speed_override=speed_override,
        pitch_override=pitch_override,
        available_voices=available_voices,
    )


def master_and_mix_kavya_mehfil(
    voice_segment: AudioSegment,
    *,
    soundscape_id: Optional[str] = None,
    bgm_volume_pct: Optional[float] = None,
    duck_db: Optional[float] = None,
    add_ambient: bool = True,
    auto_duck: bool = True,
    is_sample: bool = False,
) -> tuple[AudioSegment, Dict[str, Any]]:
    """
    Acoustic finishing pipeline for `kavya-mehfil-poetess` (Clear Indian Soprano voice tone):
      1. Standardizes to 44100 Hz mono PCM
      2. Normalizes to -16.0 LUFS BEFORE applying silky top-end soprano EQ (3.2kHz/6.2kHz) + +0.2 dB gain + alimiter
      3. Uses standard Soundscape/ducking behavior when ambient soundscape is explicitly supplied
    """
    from backend.kavya_profile import KAVYA_PROFILE, apply_kavya_mehfil_mastering
    from backend.soundscapes import mix_voice_with_soundscape

    mastered_voice = apply_kavya_mehfil_mastering(voice_segment, profile=KAVYA_PROFILE)
    effective_sc = "none" if not add_ambient else (soundscape_id or "none")
    effective_vol = 0.0 if bgm_volume_pct is None else float(bgm_volume_pct)
    effective_duck = -17.0 if duck_db is None else float(duck_db)
    return mix_voice_with_soundscape(
        voice_audio=mastered_voice,
        soundscape_id=effective_sc,
        bgm_volume_pct=effective_vol,
        is_sample=is_sample,
        auto_duck=auto_duck,
        duck_db=effective_duck,
    )



