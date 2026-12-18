"""
Jay Tri-Script Reading Engine: Hindi (Devanagari) + Urdu (Perso-Arabic) + Hinglish (Latin)
Enables Jay to fluently read all three scripts and code-mixed lines seamlessly
in Jay's single consistent North Indian poetic accent without mid-poem speaker switching.
"""

import re
import unicodedata
from typing import List, Tuple, Dict, Set
from backend.hinglish_master_vocab import convert_hinglish_to_devanagari, MASTER_HINGLISH_VOCAB
from backend.jay_accent import apply_jay_accent_phonetics

# Script Unicode Ranges
DEVANAGARI_REGEX = re.compile(r'[\u0900-\u097F]')
URDU_PERSO_ARABIC_REGEX = re.compile(r'[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]')
LATIN_REGEX = re.compile(r'[a-zA-Z]')

def detect_scripts(text: str) -> List[str]:
    """
    Detects which scripts are present in the text: 'Hindi', 'Urdu', and/or 'Hinglish'.
    Returns a sorted list of detected script names for telemetry.
    """
    scripts = []
    if not text:
        return ["Hindi"]

    if DEVANAGARI_REGEX.search(text):
        scripts.append("Hindi")
    if URDU_PERSO_ARABIC_REGEX.search(text):
        scripts.append("Urdu")
    if LATIN_REGEX.search(text):
        scripts.append("Hinglish")

    return scripts if scripts else ["Hindi"]

# Curated High-Frequency Urdu Poetic Lexicon (Perso-Arabic -> Nuqta-Exact Devanagari)
URDU_PERSO_ARABIC_LEXICON: Dict[str, str] = {
    # Pronouns & Auxiliaries
    "میری": "मेरी",
    "میرا": "मेरा",
    "میرے": "मेरे",
    "تیری": "तेरी",
    "تیرا": "तेरा",
    "تیرے": "तेरे",
    "اس": "उस",
    "اسکی": "उसकी",
    "اسکے": "उसके",
    "اسکا": "उसका",
    "ان": "उन",
    "انکی": "उनकी",
    "انکے": "उनके",
    "انکا": "उनका",
    "یہ": "ये",
    "وہ": "वो",
    "ہم": "हम",
    "ہمیں": "हमें",
    "ہمارا": "हमारा",
    "ہماری": "हमारी",
    "ہمارے": "हमारे",
    "تم": "तुम",
    "تمہیں": "तुम्हें",
    "تمہارا": "तुम्हारा",
    "تمہاری": "तुम्हारी",
    "تمہارے": "तुम्हारे",
    "آپ": "आप",
    "آپکو": "आपको",
    "آپکا": "आपका",
    "آپکی": "आपकी",
    "آپکے": "आपके",
    "ہے": "है",
    "ہیں": "हैं",
    "تھا": "था",
    "تھی": "थी",
    "تھے": "थे",
    "ہو": "हो",
    "ہوں": "हूँ",
    "ہوتا": "होता",
    "ہوتی": "होती",
    "ہوتے": "होते",
    "ہوا": "हुआ",
    "ہوئی": "हुई",
    "ہوئے": "हुए",
    "رہا": "रहा",
    "رہی": "रही",
    "رہے": "रहे",
    "گیا": "गया",
    "گئی": "गई",
    "گئے": "गए",
    "نہ": "ना",
    "نہیں": "नहीं",
    "بھی": "भी",
    "تو": "तो",
    "کہ": "कि",
    "کی": "की",
    "کے": "के",
    "کا": "का",
    "کو": "को",
    "سے": "से",
    "میں": "में",
    "پر": "पर",
    "تک": "तक",
    "نے": "ने",
    "اور": "और",
    "ایک": "एक",
    "دو": "दो",
    "جو": "जो",
    "جب": "जब",
    "تب": "तब",
    "کب": "कब",
    "اب": "अब",
    "سب": "सब",
    "کیا": "क्या",
    "کیوں": "क्यों",
    "کیسے": "कैसे",
    "کہاں": "कहाँ",
    "جہاں": "जहाँ",
    "یہاں": "यहाँ",
    "وہاں": "वहाँ",
    "ساتھ": "साथ",
    "پاس": "पास",
    "پیچھے": "पीछे",
    "آگے": "आगे",
    "سامنے": "सामने",

    # Poetic & Literary Vocabulary (with authentic nuqtas)
    "مسکان": "मुस्कान",
    "راز": "राज़",
    "محفل": "महफ़िल",
    "عشق": "इश्क़",
    "عاشق": "आशिक़",
    "معشوق": "माशूक़",
    "خاموشی": "ख़ामोशी",
    "خاموش": "ख़ामोश",
    "وقت": "वक़्त",
    "دفن": "दफ़न",
    "ضد": "ज़िद",
    "اتنی": "इतनी",
    "اتنا": "इतना",
    "اتنے": "इतने",
    "سی": "सी",
    "سا": "सा",
    "اپنا": "अपना",
    "اپنی": "अपनी",
    "اپنے": "अपने",
    "بس": "बस",
    "ضرور": "ज़रूर",
    "آج": "आज",
    "کچھ": "कुछ",
    "غرور": "ग़ुरूर",
    "مگر": "मगर",
    "لیکن": "लेकिन",
    "تلخ": "तल्ख़",
    "منتظر": "मुंतज़िर",
    "شفق": "शफ़क़",
    "خود": "ख़ुद",
    "فکر": "फ़िक्र",
    "افسوس": "अफ़सोस",
    "لفظ": "लफ़्ज़",
    "الفاظ": "अल्फ़ाज़",
    "انتظار": "इंतज़ार",
    "زگر": "ज़िगर",
    "زیگر": "ज़िगर",
    "غزل": "ग़ज़ल",
    "وفا": "वफ़ा",
    "بےوفا": "बेवफ़ा",
    "بےوفائی": "बेवफ़ाई",
    "زندگی": "ज़िंदगी",
    "زندگانی": "ज़िंदगानी",
    "دل": "दिल",
    "دلہن": "दुल्हन",
    "شاعری": "शायरी",
    "شعر": "शेर",
    "شاعر": "शायर",
    "غم": "ग़म",
    "محبت": "मोहब्बत",
    "نفرت": "नफ़रत",
    "نظر": "नज़र",
    "نظریں": "नज़रें",
    "نظارہ": "नज़ारा",
    "خواب": "ख़्वाब",
    # Classical Urdu Mushaira & Ain/Conjunct Precision
    "عام": "आम",
    "عالم": "आलम",
    "عادت": "आदत",
    "عمر": "उम्र",
    "عزت": "इज़्ज़त",
    "علم": "इल्म",
    "عجب": "अजब",
    "عرش": "अर्श",
    "عکس": "अक्स",
    "عرض": "अर्ज़",
    "عقل": "अक़्ल",
    "عہد": "अहद",
    "عنایت": "इनायत",
    "عبادت": "इबादत",
    "عقیدت": "अक़ीदत",
    "اعتبار": "एतबार",
    "اعتماد": "एतमाद",
    "احسان": "एहसान",
    "احساس": "एहसास",
    "امید": "उम्मीद",
    "چرچے": "चर्चे",
    "چشم": "चश्म",
    "رسم": "रस्म",
    "بزم": "बज़्म",
    "حیا": "हया",
    "بےحیا": "बेहया",
    "آئینہ": "आईना",
    "آئینے": "आईने",
    "تہذیب": "तहज़ीब",
    "تخلص": "तख़ल्लुस",
    "قافیہ": "क़ाफ़िया",
    "ردیف": "रदीफ़",
    "مقطع": "मक़ता",
    "مطلع": "मतला",
    "قافلہ": "क़ाफ़िला",
    "فضا": "फ़ज़ा",
    "آغاز": "आग़ाज़",
    "پرواز": "परवाज़",
    "خودغرض": "ख़ुदग़र्ज़",
    "غفلت": "ग़फ़लत",
    "التجا": "इल्तिजा",
    "تصور": "तसव्वुर",
    "مقدر": "मुक़द्दर",
    "زہر": "ज़हर",
    "شہر": "शहर",
    "باقی": "बाक़ी",
    "نغمہ": "नग़्मा",
    "گزر": "गुज़र",
    "گزرا": "गुज़रा",
    "گزری": "गुज़री",
    "گزرتا": "गुज़रता",
    "فریب": "फ़रेब",
    "فقط": "फ़क़त",
    "رخصت": "रुख़सत",
    "تعلق": "तअल्लुक़",
    "ترک": "तर्क",
    "اہل": "अहल",
    "چہرہ": "चेहरा",
    "محتاج": "मोहताज",
    "داستان": "दास्तान",
    "تنہائیاں": "तन्हाइयाँ",
    "خاموشیاں": "ख़ामोशियाँ",
    "کہانیاں": "कहानियाँ",
    "آنکھیں": "आँखें",
    "آنکھوں": "आँखों",
    "آنسو": "आँसू",
    "سانسیں": "साँसें",
    "چاندنی": "चाँदनी",
    "چاند": "चाँद",
    "خوشبو": "ख़ुशबू",
    "خیال": "ख़याल",
    "شب": "शब",
    "ساقی": "साक़ी",
    "جام": "जाम",
    "مئے": "मय",
    "میکدہ": "मैकदा",
    "درد": "दर्द",
    "آنسو": "आँसू",
    "آنکھیں": "आँखें",
    "آنکھ": "आँख",
    "یادیں": "यादें",
    "یاد": "याद",
    "بات": "बात",
    "باتیں": "बातें",
    "آواز": "आवाज़",
    "ساز": "साज़",
    "انداز": "अंदाज़",
    "پرواز": "परवाज़",
    "نواز": "नवाज़",
    "جذبات": "जज़्बात",
    "احساس": "एहसास",
    "فاصلے": "फ़ासले",
    "فاصلہ": "फ़ासला",
    "فیصلہ": "फ़ैसला",
    "قسمت": "क़िस्मत",
    "قدم": "क़दम",
    "قسم": "क़सम",
    "قیامت": "क़यामत",
    "حق": "हक़",
    "حقیقت": "हक़ीक़त",
    "تعریف": "तारीफ़",
    "تکلیف": "तकलीफ़",
    "تلاش": "तलाश",
    "کوشش": "कोशिश",
    "خواہش": "ख़्वाहिश",
    "سکون": "सुकून",
    "جنون": "जुनून",
    "بہار": "बहार",
    "خزاں": "ख़िज़ाँ",
    "گلشن": "गुलशन",
    "گل": "गुल",
    "پھول": "फूल",
    "کانٹے": "काँटे",
    "چاند": "चाँद",
    "ستارے": "सितारे",
    "آسمان": "आसमान",
    "زمین": "ज़मीन",
    "دھڑکن": "धड़कन",
    "روح": "रूह",
    "جسم": "जिस्म",
    "جان": "जान",
    "جگر": "जिगर",
    "زخم": "ज़ख़्म",
    "مرہم": "मरहम",
    "صبر": "सब्र",
    "شوق": "शौक़",
    "ذوق": "ज़ौक़",
    "حسن": "हुस्न",
    "عقل": "अक़्ल",
    "نظم": "नज़्म",
    "خط": "ख़त",
    "خطوط": "ख़ुतूत",
    "چہرہ": "चेहरा",
    "دیدار": "दीदार",
    "حسرت": "हसरत",
    "فنا": "फ़ना",
    "بقائے": "बक़ा",
    "خدا": "ख़ुदा",
    "خدمت": "ख़िदमत",
    "صنم": "सनम",
    "سجدہ": "सजदा",
    "محتاج": "मोहताज",
    "نبض": "नब्ज़",
    "دعا": "दुआ",
    "التجا": "इल्तिजा",
    "لب": "लब",
    "لبوں": "लबों",
    "زلف": "ज़ुल्फ़",
    "زلفیں": "ज़ुल्फ़ें",
    "رخ": "रुख़",
    "تپش": "तपिश",
    "روشنی": "रोशनी",
    "اندھیرا": "अंधेरा",
    "اجالا": "उजाला",
    "سحر": "सहर",
    "صبح": "सुबह",
    "شام": "शाम",
    "رات": "रात",
    "پل": "पल",
    "صدی": "सदी",
    "موسم": "मौसम",
    "بارش": "बारिश",
    "ہوا": "हवा",
    "طوفان": "तूफ़ान",
    "ساحل": "साहिल",
    "کشتی": "कश्ती",
    "سمندر": "समंदर",
    "دریا": "दरिया",
    "موج": "मौज",
    "خمار": "ख़ुमार",
    "نشہ": "नशा",
    "بےخودی": "बेख़ुदी",
    "دیوانہ": "दीवाना",
    "پاگل": "पागल",
    "مجنوں": "मजनूँ",
    "فرہاد": "फ़रहाद",
    "شیریں": "शीरीं",
    "لیلیٰ": "लैला",
    "غالب": "ग़ालिब",
    "میر": "मीर",
    "اقبال": "इक़बाल",
    "فیض": "फ़ैज़",
    "فراز": "फ़राज़",
    "جالب": "जालिब",
    "داغ": "दाग़",
    "مومن": "मोमिन",
    "ذوق": "ज़ौक़",
    "فراق": "फ़िराक़",
    "ذکر": "ज़िक्र",
    "آتا": "आता",
    "آتی": "आती",
    "آتے": "आते",
    "آنا": "आना",
    "آیا": "आया",
    "آئی": "आई",
    "آئے": "आए",
    "جاتا": "जाता",
    "جاتی": "जाती",
    "جاتے": "जाते",
    "جانا": "जाना",
    "جائے": "जाए",
    "پاتا": "पाता",
    "پایا": "पाया",
    "پائی": "पाई",
    "پائے": "पाए",
    "دیتا": "देता",
    "دیتی": "देती",
    "دیتے": "देते",
    "دیا": "दिया",
    "لیتا": "लेता",
    "رہتا": "रहता",
    "رہتی": "रहती",
    "رہتے": "रहते",
    "رہوں": "रहूँ",
    "رہ": "रह",
    "رہنا": "रहना",
    "کرو": "करो",
    "کر": "कर",
    "کروں": "करूँ",
    "کرتا": "करता",
    "کرتی": "करती",
    "کرتے": "करते",
    "کرنا": "करना",
    "کیا": "क्या",
    "دیکھا": "देखा",
    "دیکھی": "देखी",
    "دیکھے": "देखे",
    "دیکھو": "देखो",
    "بدل": "बदल",
    "بدلا": "बदला",
    "بدلے": "बदले",
    "بدلی": "बदली",
    "بدلتا": "बदलता",
    "کھلتے": "खुलते",
    "کھلتا": "खुलता",
    "کھلتی": "खुलती",
    "کھلنا": "खुलना",
    "سمٹ": "सिमट",
    "پھسل": "फिसल",
    "چھوڑ": "छोड़",
    "راکھ": "राख",
    "پرچھائی": "परछाई",
    "پرچھائیاں": "परछाइयाँ",
    "گزارش": "गुज़ारिश",
    "گزارشوں": "गुज़ारिशों",
    "گزارشیں": "गुज़ारिशें",
    "گزر": "गुज़र",
    "گذر": "गुज़र",
    "شام": "शाम",
    "شور": "शोर",
    "سنائی": "सुनाई",
    "آئینہ": "आईना",
    "آئینے": "आईने",
    "آئینوں": "आईनों",
    "عکس": "अक्स",
    "ٹھہرے": "ठहरे",
    "ٹھہرا": "ठहरा",
    "ٹھہری": "ठहरी",
    "چہرے": "चेहरे",
    "رحم": "रहम",
    "بے رحم": "बेरेह्म",
    "بےرحم": "बेरेह्म",
    "کرم": "करम",
    "اندر": "अंदर",
    "باہر": "बाहर",
    "وہی": "वही",
    "یہی": "यही",
    "اسی": "इसी",
    "کسی": "किसी",
    "کوئی": "कोई",
    "کئی": "कई",
    "یا": "या",
    "یوں": "यूँ",
    "پہ": "पे",
    "پھر": "फिर",
    "بنا": "बिना",
    "لمحہ": "लम्हा",
    "لمحے": "लम्हे",
    "لمحوں": "लम्हों",
    "ہاتھ": "हाथ",
    "کھو": "खो",
    "کھویا": "खोया",
    "کھوئے": "खोए",
    "خوش": "ख़ुश",
    "خوشی": "ख़ुशी",
    "خوشیاں": "ख़ुशियाँ",
    "خاموشیاں": "ख़ामोशियाँ",
    "آرزو": "आरज़ू",
    "تمنا": "तमन्ना",
    "سفر": "सफ़र",
    "منزل": "मंज़िल",
    "مقدر": "मुक़द्दर",
    "محفلوں": "महफ़िलों",
    "عبادت": "इबादत",
    "عنایت": "इनायत",
    "سزا": "सज़ा",
    "خطا": "ख़ता",
    "شکوہ": "शिकवा",
    "پردہ": "पर्दा",
    "وعدہ": "वादा",
    "خدا": "ख़ुदा",
    "رہا": "रहा",
    "اگر": "अगर",
    "گر": "गर",
    "ورنہ": "वरना",
    "کیونکہ": "क्योंकि",
    "جیسے": "जैसे",
    "ویسے": "वैसे",
    "مل": "मिल",
    "ملا": "मिला",
    "ملی": "मिली",
    "ملے": "मिले",
    "پوچھو": "पूछो",
    "پوچھا": "पूछा",
    "کسکا": "किसका",
    "کسکی": "किसकी",
    "کسکے": "किसके",
    "سمجھتا": "समझता",
    "سمجھتی": "समझती",
    "سمجھا": "समझा",
    "شاید": "शायद",
    "بے": "बे",
}

# Urdu Aspiration Digraphs
URDU_ASPIRATIONS = [
    ("بھ", "भ"),
    ("پھ", "फ"),
    ("تھ", "थ"),
    ("ٹھ", "ठ"),
    ("جھ", "झ"),
    ("چھ", "छ"),
    ("دھ", "ध"),
    ("ڈھ", "ढ"),
    ("کھ", "ख"),
    ("گھ", "घ"),
    ("ڑھ", "ढ़"),
]

# Urdu Character Transliteration Map
URDU_CHAR_MAP = {
    "آ": "आ",
    "ا": "अ",
    "ب": "ब",
    "پ": "प",
    "ت": "त",
    "ٹ": "ट",
    "ث": "स",
    "ج": "ज",
    "چ": "च",
    "ح": "ह",
    "خ": "ख़",
    "د": "द",
    "ڈ": "ड",
    "ذ": "ज़",
    "ر": "र",
    "ڑ": "ड़",
    "ز": "ज़",
    "ژ": "झ़",
    "س": "स",
    "ش": "श",
    "ص": "स",
    "ض": "ज़",
    "ط": "त",
    "ظ": "ज़",
    "ع": "अ",
    "غ": "ग़",
    "ف": "फ़",
    "ق": "क़",
    "ک": "क",
    "گ": "ग",
    "ل": "ल",
    "م": "म",
    "ن": "न",
    "ں": "ँ",
    "و": "ओ",
    "ہ": "ह",
    "ھ": "ह",
    "ء": "",
    "ی": "ी",
    "ے": "े",
    "ئ": "ई",
    "ؤ": "ओ",
    "ة": "त",
}

def urdu_word_to_devanagari(word: str) -> str:
    """
    Converts a single Perso-Arabic Urdu word to nuqta-exact Devanagari.
    Uses lexicon lookup first, falling back to rule-based phonetic transliteration.
    """
    clean_w = word.strip()
    if not clean_w:
        return ""

    # Preserve izafat zer ('ِ') before stripping diacritics for dictionary lookup
    if clean_w.endswith("ِ") and len(clean_w) > 1:
        base = urdu_word_to_devanagari(clean_w[:-1])
        return base + "-ए"

    # Strip common Perso-Arabic diacritics for clean lookup
    stripped = re.sub(r'[\u064B-\u065F\u0670]', '', clean_w)

    if stripped in URDU_PERSO_ARABIC_LEXICON:
        return URDU_PERSO_ARABIC_LEXICON[stripped]

    # Rule-based fallback
    temp = stripped
    for aspir, devan in URDU_ASPIRATIONS:
        temp = temp.replace(aspir, devan)

    out = []
    i = 0
    n_t = len(temp)
    while i < n_t:
        ch = temp[i]
        if i == 0:
            if ch == "ا":
                if i + 1 < n_t and temp[i + 1] == "و":
                    out.append("ओ")
                    i += 2
                    continue
                elif i + 1 < n_t and temp[i + 1] in ("ی", "ے"):
                    out.append("ए")
                    i += 2
                    continue
                else:
                    out.append("अ")
                    i += 1
                    continue
            elif ch == "آ":
                out.append("आ")
                i += 1
                continue
            elif ch == "ع":
                # Word-initial Ain: ع+ا -> आ (عام -> आम, عالم -> आलम), ع+ی -> ई, ع+ے -> ऐ
                if i + 1 < n_t and temp[i + 1] == "ا":
                    out.append("आ")
                    i += 2
                    continue
                elif i + 1 < n_t and temp[i + 1] == "ی":
                    out.append("ई")
                    i += 2
                    continue
                elif i + 1 < n_t and temp[i + 1] == "ے":
                    out.append("ऐ")
                    i += 2
                    continue
                else:
                    out.append("अ")
                    i += 1
                    continue
            elif ch == "و":
                out.append("व")
                i += 1
                continue
            elif ch == "ی":
                out.append("य" if (i + 1 < n_t and temp[i + 1] in ("ا", "و", "ے", "ی", "ں")) else "इ")
                i += 1
                continue

        # Medial/final clusters (ئے -> ए, ئی -> ई, یے -> ये)
        if ch == "ئ" and i + 1 < n_t:
            nxt = temp[i + 1]
            if nxt in ("ے", "ا"):
                out.append("ए")
                i += 2
                continue
            if nxt == "ی":
                out.append("ई")
                i += 2
                continue

        prev_char = out[-1] if out else ""
        prev_is_matra_or_vowel = prev_char in ("ा", "ि", "ी", "ु", "ू", "े", "ै", "ो", "ौ", "आ", "इ", "ई", "उ", "ऊ", "ए", "ऐ", "ओ", "औ", "अ")

        if ch == "ا":
            out.append("आ" if prev_is_matra_or_vowel else "ा")
        elif ch == "آ":
            out.append("आ")
        elif ch == "و":
            out.append("व" if (i + 1 < n_t and temp[i + 1] in ("ا", "ی", "ے")) else ("ओ" if prev_is_matra_or_vowel else "ो"))
        elif ch == "ی":
            out.append("य" if (i + 1 < n_t and temp[i + 1] == "ا") else ("ई" if prev_is_matra_or_vowel else "ी"))
        elif ch == "ے":
            out.append("ए" if prev_is_matra_or_vowel else "े")
        elif ch == "ہ" and i == n_t - 1 and n_t >= 3 and temp[i - 1] not in ("ا", "آ", "و", "ی", "ے", "ع"):
            out.append("ा")
        elif ch in URDU_CHAR_MAP:
            out.append(URDU_CHAR_MAP[ch])
        else:
            out.append(ch)
        i += 1

    result = "".join(out)
    # Fix initial matras if any
    if result.startswith("ी"):
        result = "इ" + result[1:]
    elif result.startswith("े"):
        result = "ए" + result[1:]
    elif result.startswith("ो"):
        result = "ओ" + result[1:]
    elif result.startswith("ा"):
        result = "आ" + result[1:]

    return result

def urdu_to_jay_devanagari(text: str) -> str:
    """
    Converts pasted Perso-Arabic Urdu text into nuqta-exact Devanagari for Jay/Veena.
    Preserves existing Devanagari, punctuation, numbers, and Latin words untouched.
    """
    if not text:
        return text

    # Normalize Urdu punctuation first so \u060c ('،') / \u06d4 ('۔') don't block letter boundaries
    normalized_text = (
        unicodedata.normalize("NFC", text)
        .replace("،", ",")
        .replace("۔", "।")
        .replace("؟", "?")
        .replace("؛", ";")
    )
    # Contextual Urdu pronoun 'میں' ('मैं' before 'نے/ہوں/بھی/تو/خود' or after finite verb, vs postposition 'में')
    _ur_b_pre = r"(?<![\u0620-\u065F\u066E-\u06D3\u06D5-\u06FF])"
    _ur_b_post = r"(?![\u0620-\u065F\u066E-\u06D3\u06D5-\u06FF])"
    normalized_text = re.sub(rf"{_ur_b_pre}میں\s+نے{_ur_b_post}", "मैंने", normalized_text)
    normalized_text = re.sub(rf"{_ur_b_pre}میں(?=\s+(?:ہوں|خود|بھی|تو|اب|اور){_ur_b_post})", "मैं", normalized_text)
    normalized_text = re.sub(r"(?<=\b(?:ہوں|تھا|تھی|رہا|رہی|گیا|گئی))\s+میں(?=$|[,\u0964.!?\s])", " मैं", normalized_text)
    normalized_text = re.sub(rf"{_ur_b_pre}تم\s+نے{_ur_b_post}", "तुमने", normalized_text)
    normalized_text = re.sub(rf"{_ur_b_pre}ہم\s+نے{_ur_b_post}", "हमने", normalized_text)
    normalized_text = re.sub(rf"{_ur_b_pre}اس\s+نے{_ur_b_post}", "उसने", normalized_text)
    normalized_text = re.sub(rf"{_ur_b_pre}انہوں\s+نے{_ur_b_post}", "उन्होंने", normalized_text)
    # Join spaced Urdu `بے <word>` prefix compounds & classic `و` atf phrases cleanly
    _be_compounds = {
        "حیا": "बेहया", "وفا": "बेवफ़ा", "خبر": "बेख़बर", "قرار": "बेक़रार",
        "چین": "बेचैन", "تاب": "बेताब", "خود": "बेख़ुद", "بس": "बेबस",
        "شمار": "बेशुमार", "انتہا": "बेइंतिहा", "گناہ": "बेगुनाह", "درد": "बेदर्द",
    }
    for _ur_stem, _dev_comp in _be_compounds.items():
        normalized_text = re.sub(rf"{_ur_b_pre}بے\s+{_ur_stem}{_ur_b_post}", _dev_comp, normalized_text)
    normalized_text = re.sub(rf"{_ur_b_pre}درد\s+و\s+غم{_ur_b_post}", "दर्दो-ग़म", normalized_text)
    normalized_text = re.sub(rf"{_ur_b_pre}شب\s+و\s+روز{_ur_b_post}", "शबो-रोज़", normalized_text)
    normalized_text = re.sub(rf"{_ur_b_pre}دل\s+و\s+جاں{_ur_b_post}", "दिलो-जाँ", normalized_text)
    normalized_text = re.sub(rf"{_ur_b_pre}رنگ\s+و\s+بو{_ur_b_post}", "रंगो-बू", normalized_text)

    def replace_urdu_token(match: re.Match) -> str:
        token = match.group(0)
        return urdu_word_to_devanagari(token)

    # Match consecutive Perso-Arabic word letters (exclude Urdu punctuation ، ؛ ؟ ۔ etc.)
    pattern = re.compile(r'[\u0610-\u061A\u0620-\u065F\u066E-\u06D3\u06D5-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]+')
    converted = pattern.sub(replace_urdu_token, normalized_text)
    # Connect separated Urdu izafats ('महफ़िल-ए शब' -> 'महफ़िल-ए-शब')
    converted = re.sub(r'(\S+)-ए\s+(\S+)', r'\1-ए-\2', converted)
    return unicodedata.normalize("NFC", converted)

# True English Loanwords commonly found in contemporary poetry/Hinglish
# (distinguished from Romanized Hindi/Urdu)
ENGLISH_LOANWORDS_MAP: Dict[str, str] = {
    "midnight": "मिडनाइट",
    "coffee": "कॉफ़ी",
    "story": "स्टोरी",
    "stories": "स्टोरीज़",
    "rain": "रेन",
    "heart": "हार्ट",
    "hearts": "हार्ट्स",
    "silence": "साइलेंस",
    "shadow": "शैडो",
    "shadows": "शैडोज़",
    "broken": "ब्रोकन",
    "room": "रूम",
    "city": "सिटी",
    "lights": "लाइट्स",
    "forever": "फ़ॉरेवर",
    "window": "विंडो",
    "tears": "टियर्स",
    "memories": "मेमोरीज़",
    "memory": "मेमोरी",
    "love": "लव",
    "forever": "फ़ॉरेवर",
    "darkness": "डार्कनेस",
    "lonely": "लोनली",
    "alone": "अलोन",
    "night": "नाइट",
    "dream": "ड्रीम",
    "dreams": "ड्रीम्स",
    "smile": "स्माइल",
    "voice": "वॉइस",
    "echo": "एको",
    "time": "टाइम",
    "page": "पेज",
    "pages": "पेजेज़",
    "words": "वर्ड्स",
    "world": "वर्ल्ड",
    "life": "लाइफ़"
}

def hinglish_to_jay_spoken(text: str, **kwargs) -> str:
    """
    Converts Romanized Hinglish/Hindi/Urdu & English loanwords into pure Devanagari
    so Hindi agents never drift into an English accent mid-line.
    """
    if not text or not LATIN_REGEX.search(text):
        return text

    processed = text
    for eng_word, dev_word in ENGLISH_LOANWORDS_MAP.items():
        pattern = rf'\b{re.escape(eng_word)}\b'
        processed = re.sub(pattern, dev_word, processed, flags=re.IGNORECASE)

    return convert_hinglish_to_devanagari(processed)

def prepare_jay_spoken_text(raw_text: str, **kwargs) -> Tuple[str, List[str]]:
    """
    Unified Tri-Script Normalizer for Jay:
    1. Detects all scripts present across tokens.
    2. Bridges Perso-Arabic Urdu -> Nuqta-exact Devanagari.
    3. Bridges Roman Hinglish -> Nuqta-exact Devanagari.
    4. Applies broadcast Hindi talaffuz (nuqtas, schwa deletion, izafat flow).
    """
    if not raw_text or not raw_text.strip():
        return raw_text, ["Hindi"]

    detected_scripts = detect_scripts(raw_text)
    step1 = urdu_to_jay_devanagari(raw_text) if "Urdu" in detected_scripts else raw_text
    step2 = hinglish_to_jay_spoken(step1) if "Hinglish" in detected_scripts else step1
    spoken_text = apply_jay_accent_phonetics(step2)

    return unicodedata.normalize("NFC", spoken_text), detected_scripts
