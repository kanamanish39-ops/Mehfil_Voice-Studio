import re
import io
import unicodedata
from typing import Optional, Dict, Any
import requests
from pydub import AudioSegment
from indic_transliteration import sanscript
from indic_transliteration.sanscript import transliterate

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
    (r'\b(?:jazbaat|jazbat|jajbaat)\b', 'जज़्बात'),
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
    (r'\b(?:raaz|raaj)\b', 'राज़'),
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
    ('राज', 'राज़'),
    ('राजे', 'राज़'),
    ('जज्बात', 'जज़्बात'),
    ('जज्‍बात', 'जज़्बात'),
    ('जिद', 'ज़िद'),
    ('जिद्दी', 'ज़िद्दी'),
    ('जरूर', 'ज़रूर'),
    ('जरूरत', 'ज़रूरत'),
    ('जरूरी', 'ज़रूरी'),
    ('जिंदगी', 'ज़िंदगी'),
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
    ('गजल', 'ग़ज़ल'),
    ('गजलें', 'ग़ज़लें'),
    ('गलत', 'ग़लत'),
    ('गुरूर', 'ग़ुरूर'),
    ('गैर', 'ग़ैर'),
    ('गरीब', 'ग़रीब'),
    ('गालिब', 'ग़ालिब'),
    ('जुल्म', 'ज़ुल्म'),
    ('जुल्फ', 'ज़ुल्फ़'),
    ('जुल्फें', 'ज़ुल्फ़ें'),
    ('जहर', 'ज़हर'),
    ('जमाना', 'ज़माना'),
    ('जमाने', 'ज़माने'),
    ('जख्म', 'ज़ख़्म'),
    ('जाहिर', 'ज़ाहिर'),
    ('जमीन', 'ज़मीन'),
    ('इल्जाम', 'इल्ज़ाम'),
    ('अंदाज', 'अंदाज़'),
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
    ('लफ्ज', 'लफ़्ज़'),
    ('अल्फाज', 'अल्फ़ाज़'),
    ('नजर', 'नज़र'),
    ('नजरें', 'नज़रें'),
    ('इंतजार', 'इंतज़ार'),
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
    ('तहजीब', 'तहज़ीब'),
    ('सिर्फ', 'सिर्फ़'),
    ('मंजिल', 'मंज़िल'),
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

def transliterate_segment(segment: str) -> str:
    """
    Transliterates a single text segment (without punctuation) using Google Input Tools API,
    assembling all candidate chunks and falling back to indic-transliteration if offline.
    Never leaves broken halants/viramas like 'कुच्'.
    """
    leading_ws = re.match(r'^\s*', segment).group(0)
    trailing_ws = re.search(r'\s*$', segment).group(0)
    stripped = segment.strip()
    if not stripped:
        return segment

    # If segment is already Devanagari, return as is
    if not LATIN_REGEX.search(stripped):
        return segment

    # 1. Apply Hinglish poetic substitutions first
    poetic_pre = pre_process_hinglish_poetics(stripped)
    if not LATIN_REGEX.search(poetic_pre):
        return leading_ws + poetic_pre + trailing_ws

    converted = None
    # 2. Attempt Google Input Tools API
    try:
        url = "https://inputtools.google.com/request"
        params = {
            "text": poetic_pre,
            "itc": "hi-t-i0-und",
            "num": 3
        }
        res = requests.get(url, params=params, timeout=3.5)
        if res.status_code == 200:
            data = res.json()
            if data and len(data) > 1 and data[1]:
                assembled = []
                for item in data[1]:
                    if item and len(item) > 1 and item[1]:
                        assembled.append(item[1][0])
                    elif item and len(item) > 0 and isinstance(item[0], str):
                        assembled.append(item[0])
                if assembled:
                    converted = "".join(assembled)
    except Exception:
        converted = None

    # 3. Fallback to indic-transliteration with strict virama / halant cleaning
    if not converted:
        try:
            converted = transliterate(poetic_pre, sanscript.ITRANS, sanscript.DEVANAGARI)
            # Remove broken halants at end of words or before spaces/punctuation
            converted = re.sub(r'्(?=\s|$|[.,?!।…])', '', converted)
            # Fix common broken ITRANS artifacts
            converted = re.sub(r'कुच्[ह्]?', 'कुछ', converted)
            converted = re.sub(r'हुम्', 'हम', converted)
            converted = re.sub(r'तुम्', 'तुम', converted)
        except Exception:
            converted = poetic_pre

    res_text = converted if converted else poetic_pre
    return leading_ws + res_text + trailing_ws

def transliterate_to_devanagari(text: str) -> str:
    """
    Stage 1: Casual Hinglish-to-Devanagari Engine.
    Converts Roman/Hinglish poetry into authentic Devanagari using the poetic lookup
    dictionary and phonetic transliteration. Preserves all line breaks and punctuation.
    """
    if not is_latin_or_hinglish(text):
        return normalize_nuqtas(apply_urdu_talaffuz_dictionary(text))

    lines = text.splitlines()
    transliterated_lines = []

    for line in lines:
        if not line.strip():
            transliterated_lines.append("")
            continue

        # Split preserving punctuation delimiters
        parts = re.split(r'([,\.।?!…:;]+)', line)
        out_parts = []
        for p in parts:
            if not p:
                continue
            if re.match(r'^[,\.।?!…:;]+$', p):
                out_parts.append(p)
            else:
                out_parts.append(transliterate_segment(p))

        line_result = "".join(out_parts)
        transliterated_lines.append(normalize_nuqtas(line_result))

    full_trans = "\n".join(transliterated_lines)
    return apply_urdu_talaffuz_dictionary(full_trans)

# Poet Reciter Styles (अंदाज़-ए-बयाँ) with authentic human poetic cadences
POET_RECITER_STYLES: dict[str, dict[str, Any]] = {
    "late_night_mehfil": {
        "id": "late_night_mehfil",
        "name": "🌙 Mehfil-e-Shab (महफ़िल-ए-शब)",
        "badge": "🌙 महफ़िल-ए-शब",
        "base_speed": 0.90,
        "base_rate": -10,
        "base_pitch": -1,
        "odd_rate": -10,
        "odd_pitch": 0,    # -1Hz base + 1Hz lift
        "even_rate": -10,
        "even_pitch": -3,  # -1Hz base - 2Hz settling
        "misra_pause_ms": 600,
        "sher_pause_ms": 1400,
        "acoustic_profile": "classic_mehfil"
    },
    "dard_tanhai": {
        "id": "dard_tanhai",
        "name": "🥀 Taranum & Dard (तरन्नुम व दर्द)",
        "badge": "🥀 तरन्नुम व दर्द",
        "base_speed": 0.83,
        "base_rate": -17,
        "base_pitch": -3,
        "odd_rate": -17,
        "odd_pitch": -3,
        "even_rate": -17,
        "even_pitch": -4,
        "misra_pause_ms": 850,
        "sher_pause_ms": 1850,
        "acoustic_profile": "dark_melancholy"
    },
    "mushaira_stage": {
        "id": "mushaira_stage",
        "name": "🎭 Mushaira Andaaz (मुशायरा अंदाज़)",
        "badge": "🎭 मुशायरा अंदाज़",
        "base_speed": 0.96,
        "base_rate": -4,
        "base_pitch": 2,
        "odd_rate": -4,
        "odd_pitch": 2,
        "even_rate": -13,
        "even_pitch": -2,
        "misra_pause_ms": 650,
        "sher_pause_ms": 1500,
        "acoustic_profile": "mushaira_resonant"
    },
    "sargoshi": {
        "id": "sargoshi",
        "name": "🤫 Sargoshi (सरगोशी)",
        "badge": "🤫 सरगोशी",
        "base_speed": 0.85,
        "base_rate": -15,
        "base_pitch": -2,
        "odd_rate": -15,
        "odd_pitch": -2,
        "even_rate": -15,
        "even_pitch": -3,
        "misra_pause_ms": 700,
        "sher_pause_ms": 1550,
        "acoustic_profile": "close_mic_intimate"
    }
}

def compute_line_prosody(
    style_key: str,
    is_misra_e_sani: bool,
    manual_speed: Optional[float] = None,
    manual_pitch: Optional[int] = None
) -> tuple[int, int, str, str]:
    """
    Combines reciter style preset with user manual speed/pitch offsets additively,
    then strictly clamps within the neural safe-zone (rate: [-18%, +15%], pitch: [-6Hz, +6Hz]).
    Formats edge-tts parameters with explicit leading signs: f"{rate:+d}%" and f"{pitch:+d}Hz".
    """
    style = POET_RECITER_STYLES.get(style_key, POET_RECITER_STYLES["late_night_mehfil"])

    if is_misra_e_sani:
        line_rate = style["even_rate"]
        line_pitch = style["even_pitch"]
    else:
        line_rate = style["odd_rate"]
        line_pitch = style["odd_pitch"]

    style_base_speed = style["base_speed"]
    if manual_speed is not None:
        delta_rate = int(round((manual_speed - style_base_speed) * 100))
    else:
        delta_rate = 0

    style_base_pitch = style["base_pitch"]
    if manual_pitch is not None:
        delta_pitch = int(manual_pitch - style_base_pitch)
    else:
        delta_pitch = 0

    combined_rate = line_rate + delta_rate
    combined_pitch = line_pitch + delta_pitch

    # Safe-Zone Prosody Clamping
    final_rate = max(-18, min(15, combined_rate))
    final_pitch = max(-6, min(6, combined_pitch))

    rate_str = f"{final_rate:+d}%"
    pitch_str = f"{final_pitch:+d}Hz"

    return final_rate, final_pitch, rate_str, pitch_str

def insert_line_midpoint_comma(line: str) -> str:
    """
    Stage 2 Helper: Inserts at most one soft breath comma (,) at a natural poetic caesura
    on long lines (6+ words), keeping bound phrases intact.
    Never splits:
      - compound postpositions: के पीछे, में दफ़न, से ही, की ज़िद, के पास, के साथ, के लिए
      - izafat / ataf connectors: [शब्द]-[ए|ओ]-[शब्द]
      - short lines under 6 words
    """
    cleaned = line.strip()
    if not cleaned or ',' in cleaned or '?' in cleaned or '…' in cleaned:
        return cleaned

    words = cleaned.split()
    # Never place commas on short lines (under 6 words)
    if len(words) < 6:
        return cleaned

    # Bound phrases that must NEVER be split by a comma
    BOUND_PATTERNS = [
        re.compile(r'\b(?:के|की|का|को|से|में|पर)\s+(?:पीछे|आगे|पास|साथ|बाद|लिए|सामने|अंदर|बाहर|दफ़न|गुम|दूर|पार|ही|भी|तो)\b'),
        re.compile(r'\b(?:की|के|का)\s+ज़िद\b'),
        re.compile(r'\b(?:में|से)\s+दफ़न\b'),
        re.compile(r'\S+-(?:ए|ओ)-\S+'),
    ]

    def violates_bound_phrase(split_idx: int) -> bool:
        # Check boundary between words[split_idx] and words[split_idx + 1]
        start_char = len(" ".join(words[:split_idx])) + (1 if split_idx > 0 else 0)
        end_char = start_char + len(words[split_idx]) + 1 + len(words[split_idx + 1])
        sub = cleaned[max(0, start_char - 15):min(len(cleaned), end_char + 15)]
        for pat in BOUND_PATTERNS:
            for match in pat.finditer(cleaned):
                # If split point falls strictly inside the match
                if match.start() <= start_char + len(words[split_idx]) < match.end():
                    return True
        return False

    # Find candidate caesura positions with at least 2 words on either side
    # Best candidate score based on emphatic particles and natural clauses
    best_idx = -1
    best_score = -1

    mid = len(words) // 2
    for i in range(1, len(words) - 2):
        if violates_bound_phrase(i):
            continue

        w = words[i]
        next_w = words[i + 1] if i + 1 < len(words) else ""

        # Postpositions alone should not be comma-terminated (e.g. "के,", "में,")
        if w in {'के', 'की', 'को', 'से', 'में', 'पर', 'ने', 'का'}:
            continue

        score = 0
        dist_from_mid = abs(i - mid)

        # 1. After emphatic particles: भी, तो, ही, पर, अब, जब, यहाँ, वहाँ
        if w in {'भी', 'तो', 'ही', 'पर', 'अब', 'जब', 'यहाँ', 'वहाँ'}:
            score = 100 - (dist_from_mid * 5)
        # 2. Before strong conjunctions: लेकिन, मगर, बल्कि, वरना
        elif next_w in {'लेकिन', 'मगर', 'बल्कि', 'वरना', 'फिर'}:
            score = 90 - (dist_from_mid * 5)
        # 3. After verbal endings
        elif re.search(r'(?:ना|ता|ती|ते|कर|रहा|रही|रहे|गया|गई|गए|था|थी|थे)$', w):
            score = 75 - (dist_from_mid * 5)
        # 4. Fallback midpoint
        else:
            score = 50 - (dist_from_mid * 8)

        if score > best_score:
            best_score = score
            best_idx = i

    if best_idx > 0:
        words[best_idx] = words[best_idx] + ','
        return " ".join(words)

    return cleaned

def format_shayari_for_poetry(text: str) -> str:
    """
    Upgraded Poetic Punctuation Formatter (Taht-ul-Lafz Phrasing):
    1. Transliterates Hinglish if present using poetic lookup & phonetic rules.
    2. Enforces Urdu nuqta precision (राज़, जज़्बात, ज़िद, ज़रूर, ज़िंदगी, नज़र, इंतज़ार, ग़ज़ल, ख़ुद, ख़ामोशी, ख़्वाब, ख़याल, ख़ुदा, ग़ुरूर, ग़म, दफ़न, फ़िक्र, अफ़सोस, वफ़ा, हैं, मैं, यहाँ, नहीं).
    3. Strict line (\n) and couplet preservation.
    4. Gentle breath comma (,) on 6+ word lines at natural poetic caesura without breaking bound phrases (के पीछे, में दफ़न, से ही, की ज़िद).
    5. Couplet ending punctuation: soft ellipses (...) on odd lines (suspense), poorna viram (।) or question mark (?) on even lines (resolution).
    """
    devanagari_text = transliterate_to_devanagari(text)
    talaffuz_text = apply_urdu_talaffuz_dictionary(devanagari_text)

    raw_lines = [l.strip() for l in talaffuz_text.splitlines()]
    non_empty_lines = [l for l in raw_lines if l]

    if not non_empty_lines:
        return ""

    user_has_stanzas = "\n\n" in text or any(not l for l in raw_lines)

    stanzas = []
    if user_has_stanzas:
        current_stanza = []
        for l in raw_lines:
            if l:
                current_stanza.append(l)
            else:
                if current_stanza:
                    stanzas.append(current_stanza)
                    current_stanza = []
        if current_stanza:
            stanzas.append(current_stanza)
    else:
        for i in range(0, len(non_empty_lines), 2):
            stanzas.append(non_empty_lines[i:i+2])

    formatted_stanzas = []

    for stanza in stanzas:
        formatted_lines = []
        n_lines = len(stanza)
        for i, line in enumerate(stanza):
            clean_line = re.sub(r'[\s.,।?!…]+$', '', line).strip()
            clean_line = re.sub(r'\s*\.{2,}\s*', ', ', clean_line)
            clean_line = re.sub(r',\s*,', ',', clean_line)

            # Insert soft mid-line breath comma on long lines (6+ words)
            clean_line = insert_line_midpoint_comma(clean_line)

            is_question = bool(re.search(r'(?<![\u0900-\u097F])(क्या|क्यों|किसका|किसकी|किसे|कहाँ|कैसे|कब|किधर|किससे)(?![\u0900-\u097F])', clean_line))

            # Odd lines (misra-e-oola: i % 2 == 0) get suspense ellipses (...)
            if i % 2 == 0 and (i + 1 < n_lines):
                formatted_lines.append(f"{clean_line}...")
            else:
                # Even lines (misra-e-sani) get question mark or full stop
                if is_question or clean_line.endswith('?'):
                    formatted_lines.append(f"{clean_line}?")
                else:
                    formatted_lines.append(f"{clean_line}।")

        formatted_stanzas.append("\n".join(formatted_lines))

    return "\n\n".join(formatted_stanzas)

# Alias for backwards compatibility
format_shayar_breathing_script = format_shayari_for_poetry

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
    'मुझे': 'مُجھے', 'तुझे': 'تُجھے', 'हमें': 'ہمیں', 'उसे': 'اسے', 'उन्हें': 'انہیں', 'मुझको': 'مُجھ کو',
    'तुझको': 'تُجھ کو', 'हमको': 'ہم کو', 'किसको': 'کس کو', 'किसका': 'کس کا', 'किसकी': 'کس کی', 'किसके': 'کس کے',
    'के': 'کے', 'की': 'کی', 'का': 'کا', 'को': 'کو', 'से': 'سے', 'में': 'میں', 'पर': 'پر', 'तक': 'تک',
    'ने': 'نے', 'भी': 'بھی', 'ही': 'ہی', 'तो': 'تو', 'ना': 'نہ', 'नहीं': 'نہیں', 'है': 'ہے', 'हैं': 'ہیں',
    'था': 'تھا', 'थी': 'تھی', 'थे': 'تھے', 'हो': 'ہو', 'हूँ': 'ہوں', 'रहे': 'رہے', 'रहा': 'رہا', 'रही': 'رہی',
    'रहें': 'رہیں', 'कर': 'کر', 'किया': 'کیا', 'किये': 'کیے', 'गए': 'گئے', 'गया': 'گیا', 'गई': 'گئی',
    'जाए': 'جائے', 'सके': 'سکے', 'सका': 'سکا', 'सकी': 'سکی', 'हम': 'ہم', 'तुम': 'تم', 'आप': 'آپ',

    # Classic Poetic Vocabulary
    'मुस्कान': 'مُسکان', 'मुस्कुराहट': 'مُسکُراہٹ', 'मुस्कुरा': 'مُسکُرا', 'मुस्कुराना': 'مُسکُرانا',
    'मुस्कुराते': 'مُسکُراتے', 'मुस्कुराती': 'مُسکُراتی', 'मुस्कुराया': 'مُسکُرایا',
    'राज़': 'راز', 'किताब': 'کِتاب', 'किताबें': 'کِتابیں', 'किताबों': 'کِتابوں',
    'खुली': 'کھُلی', 'खुला': 'کھُلا', 'खुले': 'کھُلے', 'खुल': 'کھُل', 'खुलना': 'کھُلنا',
    'खुलती': 'کھُلتی', 'खुलता': 'کھُلता', 'खुलते': 'کھُلتے', 'खुलने': 'کھُلने', 'खुलीं': 'کھُلیں',
    'ख़ुली': 'کھُلی', 'ख़ुला': 'کھُلا', 'ख़ुले': 'کھُلے', 'ख़ुल': 'کھُل',
    'चुप': 'چُپ', 'चुपके': 'چُپکے', 'चुपचाप': 'چُپ چاپ',
    'सुन': 'سُن', 'सुना': 'سُنا', 'सुनो': 'سُنو', 'सुनने': 'سُننے', 'सुनती': 'سُنتی', 'सुनता': 'سُنتا', 'सुनते': 'سُنتے',
    'रुक': 'رُک', 'रुकना': 'رُکنا', 'रुकने': 'رُکنے', 'रुका': 'رُکا',
    'बुला': 'بُلا', 'बुलाना': 'بُلانا', 'बुलाया': 'بُلایا', 'बुलाई': 'بُلائی', 'बुलाए': 'بُلائے',
    'दुआ': 'دُعا', 'दुआएं': 'دُعائیں', 'दुआएँ': 'دُعائیں', 'दुआओं': 'دُعاؤں',
    'छुपा': 'چھُپا', 'छुपी': 'چھُپی', 'छुपे': 'چھُپے', 'छुपाना': 'چھُپانا',
    'गुज़र': 'گُزر', 'गुज़रा': 'گُزرا', 'गुज़रे': 'گُزرے', 'गुज़री': 'گُزری', 'गुज़रना': 'گُزرنا',
    'गुल': 'گُل', 'गुलों': 'گُلوں', 'बुलबुल': 'بُلبُل',
    'दुनिया': 'دُنیا', 'दुनियां': 'دُنیا',
    'पीछे': 'پیچھے', 'आगे': 'آگے',
    'पढ़': 'پڑھ', 'पढ़ता': 'پڑھتا', 'पढ़ती': 'پڑھتی', 'पढ़ते': 'پڑھتے',
    'पाता': 'پاتا', 'पाती': 'پاتی', 'पाते': 'پاتے',
    'हर': 'ہر', 'सब': 'سب', 'सबको': 'سب کو', 'सबका': 'سب کا',
    'सिर्फ़': 'صِرف', 'सिर्फ': 'صِرف', 'तन्हाई': 'تنہائی', 'तन्हा': 'تنہا', 'मंज़िल': 'منزل', 'सुकून': 'سکون',
    'रूह': 'روح', 'दफ़न': 'دفن',
    'जज़्बात': 'جذبات', 'कोई': 'کوئی', 'सुनने': 'سننے', 'वाला': 'والا', 'वाली': 'والی',
    'वाले': 'والے', 'यहाँ': 'یہاں', 'वहाँ': 'وہاں', 'कहाँ': 'کہاں', 'जहाँ': 'جہاں', 'धुआँ': 'دھواں',
    'अब': 'اب', 'जब': 'جب', 'कब': 'کب', 'तब': 'تب', 'ख़ुद': 'خُود', 'तकरार': 'تکرار', 'साथ': 'ساتھ',
    'छूटना': 'چھوٹنا', 'दस्तूर': 'دستور', 'अकेले': 'اکیلے', 'अकेला': 'اکیلا', 'रहना': 'رہنا', 'ग़ुरूर': 'غرور',
    'दिल': 'دِل', 'ज़िद': 'ضد', 'बस': 'بس', 'इतनी': 'اتنی', 'इतना': 'اتنا', 'इतने': 'اتنے', 'सी': 'سی',
    'सा': 'سا', 'जो': 'جو', 'वो': 'وہ', 'जिगर': 'جگر', 'पास': 'پاس', 'ज़रूर': 'ضرور', 'ज़िंदगी': 'زندگی',
    'नज़र': 'نظر', 'नज़रें': 'نظریں', 'इंतज़ार': 'انتظار', 'ग़ज़ल': 'غزل', 'ख़ामोशी': 'خاموشی', 'ख़ामोश': 'خاموش',
    'ख़्वाब': 'خواب', 'ख़्वाबों': 'خوابوں', 'ख़याल': 'خیال', 'ख़यालों': 'خیالوں', 'ख़ुदा': 'خُدا', 'ग़म': 'غم',
    'ग़मों': 'غموں', 'ग़लत': 'غلط', 'फ़िक्र': 'فکر', 'अफ़सोस': 'افسوس', 'वफ़ा': 'وفا', 'बेवफ़ा': 'بیوفا',
    'बेवफ़ाई': 'بیوفائی', 'इश्क़': 'عشق', 'शौक़': 'شوق', 'क़यामत': 'قیامت', 'क़रीब': 'قریب', 'क़दम': 'قدم',
    'क़सम': 'قسم', 'क़िस्मत': 'قسمت', 'हक़': 'حق', 'वक़्त': 'وقت', 'हक़ीक़त': 'حقیقت', 'मौक़ा': 'موقع',
    'कहने': 'کہنے', 'कहा': 'کہا', 'खो': 'کھو', 'फ़ना': 'فنا', 'शिकायत': 'شکایت', 'मलाल': 'ملال',
    'कोने': 'کونے', 'एक': 'ایک', 'दो': 'دو', 'तीन': 'تین', 'चार': 'چار', 'बयाँ': 'بیاں', 'शायरी': 'شاعری',
    'शायर': 'شاعر', 'महफ़िल': 'محفل', 'ख़ामोशियाँ': 'خاموشیاں', 'आँखों': 'آنکھوں',
    'फ़ासले': 'فاصلے', 'फ़ासला': 'فاصلہ', 'फ़रेब': 'فریب', 'फ़लक': 'فلک', 'फ़ैसला': 'فیصلہ', 'ख़ास': 'خاص',
    'ख़त': 'خط', 'ख़ता': 'خطا', 'ख़ाक': 'خاک', 'ख़बर': 'خبر', 'ख़ंजर': 'خنجر', 'ख़ुशी': 'خُوشی', 'ख़ूबसूरत': 'خُوبصورت',
    'ख़ूब': 'خُوب', 'ग़ैर': 'غیر', 'ग़रीब': 'غریب', 'ग़ालिब': 'غالب', 'ज़ुल्फ़': 'زُلف', 'ज़ुल्फ़ें': 'زُلفیں',
    'ज़ुल्म': 'ظُلم', 'ज़हर': 'زہر', 'ज़माना': 'زمانہ', 'ज़माने': 'زمانے', 'ज़ख़्म': 'زخم', 'इल्ज़ाम': 'الزام',
    'अंदाज़': 'انداز', 'काफ़िर': 'کافر', 'मुसाफ़िर': 'مُسافِر', 'मुसाफिर': 'مُسافِر', 'सफ़र': 'سفر', 'आफ़त': 'آفت', 'तारीफ़': 'تعریف',
    'तरफ़': 'طرف', 'साफ़': 'صاف', 'माफ़': 'معاف', 'ज़ाहिर': 'ظاہر', 'ज़मीन': 'زمین', 'आसमान': 'آسمان',
    'एहसास': 'احساس', 'बात': 'بات', 'बातें': 'باتیں', 'रात': 'رات', 'रातें': 'راتیں', 'आँखें': 'آنکھیں',
    'आँसू': 'آنسو', 'प्यार': 'پیار', 'मोहब्बत': 'محبت', 'दर्द': 'درد', 'याद': 'یاد', 'यादें': 'یادیں'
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
    'ा': 'ا', 'ि': '\u0650', 'ी': 'ی', 'ु': '\u064F', 'ू': 'و', 'ै': 'ی', 'ो': 'و', 'ौ': 'و',
    'अ': 'ا', 'आ': 'آ', 'इ': 'اِ', 'ई': 'ای', 'उ': 'اُ', 'ऊ': 'او', 'ए': 'اے', 'ऐ': 'اے', 'ओ': 'او', 'औ': 'او',
    'ं': 'ں', 'ँ': 'ں', '्': '', '।': '۔', '…': '...', '?': '؟', '!': '!'
}

def devanagari_to_urdu_script(text: str) -> str:
    """
    Converts Devanagari Hindi poetry into authentic Urdu Nastaliq/Perso-Arabic script.
    Required for Edge-TTS Urdu models (ur-IN-SalmanNeural, ur-PK-AsadNeural, ur-IN-GulNeural, ur-PK-UzmaNeural)
    which skip or misread Devanagari text.
    Uses whole-word dictionary lookup for high-frequency poetic vocabulary,
    and applies Urdu grammatical orthography rules (e.g. bari ye only at word ends)
    for unlisted words.
    """
    if not text:
        return text

    # Canonicalize any precomposed Nuqtas
    text = normalize_nuqtas(text)

    tokens = re.split(r'(\s+|[,\.।?!…۔،])', text)
    result = []

    for token in tokens:
        clean = token.strip()
        if not clean:
            result.append(token)
            continue

        # 1. Direct whole-word dictionary match
        if clean in URDU_POETIC_DICTIONARY:
            result.append(URDU_POETIC_DICTIONARY[clean])
            continue

        # 2. Punctuation
        if clean in {',', '،'}:
            result.append('،')
            continue
        if clean in {'?', '؟'}:
            result.append('؟')
            continue
        if clean in {'।', '۔', '.', '...'}:
            result.append('۔')
            continue

        # 3. Orthographic character mapping
        t = clean
        for k in ['क़', 'ख़', 'ग़', 'ज़', 'ड़', 'ढ़', 'फ़']:
            t = t.replace(k, D2U_BASE[k])

        chars = list(t)
        n_chars = len(chars)
        word_urdu = []

        for i, ch in enumerate(chars):
            if ch == 'े':
                # In Urdu: 'े' in the middle of a word is 'ی' (chhoti ye); at the end it is 'ے' (bari ye)
                if i == n_chars - 1:
                    word_urdu.append('ے')
                else:
                    word_urdu.append('ی')
            else:
                word_urdu.append(D2U_BASE.get(ch, ch))

        result.append(''.join(word_urdu))

    return ''.join(result)

# Comprehensive Devanagari to Roman Hinglish Dictionary
D2R_WORD_DICT: dict[str, str] = {
    'मेरी': 'meri', 'तेरी': 'teri', 'हमारी': 'hamaari', 'अपनी': 'apni',
    'मेरा': 'mera', 'तेरा': 'tera', 'हमारा': 'hamaara', 'अपना': 'apna',
    'मेरे': 'mere', 'तेरे': 'tere', 'हमारे': 'hamaare', 'अपने': 'apne',
    'मुझे': 'mujhe', 'तुझे': 'tujhe', 'हमें': 'humein', 'उसे': 'use', 'उन्हें': 'unhein',
    'मुझको': 'mujhko', 'तुझको': 'tujhko', 'हमको': 'humko',
    'के': 'ke', 'की': 'ki', 'का': 'ka', 'को': 'ko', 'से': 'se', 'में': 'mein',
    'पर': 'par', 'तक': 'tak', 'ने': 'ne', 'भी': 'bhi', 'ही': 'hi', 'तो': 'to',
    'ना': 'na', 'नहीं': 'nahin', 'है': 'hai', 'हैं': 'hain', 'था': 'tha',
    'थी': 'thi', 'थे': 'the', 'हो': 'ho', 'हूँ': 'hoon', 'रहे': 'rahe',
    'रहा': 'raha', 'रही': 'rahi', 'कर': 'kar', 'किया': 'kiya', 'गए': 'gaye',
    'गया': 'gaya', 'गई': 'gayi', 'हम': 'hum', 'तुम': 'tum', 'आप': 'aap',
    'वो': 'woh', 'ये': 'yeh', 'जो': 'jo', 'अब': 'ab', 'जब': 'jab', 'तब': 'tab',
    'कब': 'kab', 'सब': 'sab', 'क्या': 'kya', 'क्यों': 'kyun', 'कहाँ': 'kahan',
    'यहाँ': 'yahan', 'वहाँ': 'wahan', 'जहाँ': 'jahan', 'धुआँ': 'dhuan',
    'मुस्कान': 'muskaan', 'राज़': 'raaz', 'किताब': 'kitaab', 'खुली': 'khuli', 'खुला': 'khula', 'खुले': 'khule', 'खुलना': 'khulna', 'सिर्फ़': 'sirf', 'सिर्फ': 'sirf',
    'रूह': 'rooh', 'दफ़न': 'dafan', 'जज़्बात': 'jazbaat', 'कोई': 'koi',
    'सुनने': 'sunne', 'वाला': 'waala', 'वाली': 'waali', 'वाले': 'waale',
    'ख़ुद': 'khud', 'तकरार': 'takraar', 'साथ': 'saath', 'छूटना': 'chhootna',
    'दस्तूर': 'dastoor', 'अकेले': 'akele', 'अकेला': 'akela', 'रहना': 'rahna',
    'ग़ुरूर': 'guroor', 'दिल': 'dil', 'ज़िद': 'zid', 'बस': 'bas', 'इतनी': 'itni',
    'इतना': 'itna', 'इतने': 'itne', 'सी': 'si', 'सा': 'sa', 'जिगर': 'jigar',
    'पास': 'paas', 'ज़रूर': 'zaroor', 'ज़िंदगी': 'zindagi', 'नज़र': 'nazar',
    'नज़रें': 'nazrein', 'इंतज़ार': 'intezaar', 'ग़ज़ल': 'ghazal', 'ख़ामोशी': 'khamoshi',
    'ख़ामोश': 'khamosh', 'ख़्वाब': 'khwaab', 'ख़याल': 'khayaal', 'ख़ुदा': 'khuda',
    'ग़म': 'gham', 'इश्क़': 'ishq', 'शौक़': 'shauq', 'क़सम': 'qasam', 'वक़्त': 'waqt',
    'हक़ीक़त': 'haqeeqat', 'शायरी': 'shayari', 'शायर': 'shayar', 'महफ़िल': 'mehfil',
    'आँखों': 'aankhon', 'आँखें': 'aankhen', 'आँसू': 'aansoo', 'प्यार': 'pyaar',
    'मोहब्बत': 'mohabbat', 'दर्द': 'dard', 'याद': 'yaad', 'यादें': 'yaadein',
    'बात': 'baat', 'बातें': 'baatein', 'रात': 'raat', 'रातें': 'raatein',
    'ज़ुल्फ़ें': 'zulfein', 'ज़ुल्फ़': 'zulf', 'साफ़': 'saaf', 'माफ़': 'maaf',
    'आसमान': 'aasmaan', 'ज़मीन': 'zameen', 'एहसास': 'ehsaas'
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

        # Transliterate character by character
        t = clean
        for k in ['क़', 'ख़', 'ग़', 'ज़', 'ड़', 'ढ़', 'फ़']:
            t = t.replace(k, D2R_CONSONANTS[k])

        chars = list(t)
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
                        word.append(c_str + 'a')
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


