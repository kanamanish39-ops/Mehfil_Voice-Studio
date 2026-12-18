"""
Hindi & Urdu Talaffuz & Classical Lehja Normalizer dedicated to Kavya (Signature Studio).

Covers legendary Urdu mushaira & Shuddh Hindi Kavi Sammelan diction rules:
- Runs strictly BEFORE TTS synthesis while leaving on-screen UI text untouched.
- Keeps Kavya locked onto hi-IN NFC Dotted Devanagari (never swapping to ur-PK / ur-IN
  or raw Hinglish even when the user pastes Urdu Nastaliq or Roman Hinglish).
- Restores authentic Urdu nuqta diacritics (`क़, ख़, ग़, ज़, फ़`) across 350+ classical
  poetic words & inflections while strictly avoiding false nuqtas on `گ` (gāf) or
  ambiguous Hindi homographs (`राज`, `सजा`, `फन`).
- Restores airy Shuddh Hindi *chandrabindu* (`ँ`) nasalization (`आँखें, आँसू, चाँदनी,
  साँसें, तन्हाइयाँ, ख़ामोशियाँ`) and Sanskritic orthography (`शृंगार, उज्ज्वल, आशीर्वाद`).
- Links Persian/Urdu *izafat* (`-ए-` -> `े-`) and *atf* (`-ओ-` -> `ो-`) compounds smoothly
  without hyphen stutters (`दर्दे-दिल, शबे-ग़म, अहले-दिल, फ़रेबे-दुनिया, दर्दो-ग़म, शबो-रोज़`).
- Preserves all poetic cadence punctuation (, । ? ... —) and honors User Memory first.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

_UNICODE_WORD_BOUNDARY = r"[\w\u0900-\u0963\u0966-\u097F\u0620-\u065F\u066E-\u06D3\u06D5-\u06FF]"
_HAS_URDU_RE = re.compile(r"[\u0600-\u06FF]")
_HAS_LATIN_RE = re.compile(r"[A-Za-z]")
_HAS_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")

# Classical Urdu/Persian Nuqta Restoration Dictionary (bare/misspelled Devanagari -> authentic NFC dotted Devanagari)
# Strictly curated against real Perso-Arabic orthography (ق→क़, خ→ख़, غ→ग़, ز/ذ/ض/ظ→ज़, ف→फ़).
# Deliberately excludes `گ` (gāf) words (गुज़ारिश, गुज़र, गुमान, बदगुमानी, गुनाह, गुलाब, गुफ़्तगू)
# and ambiguous standalone Hindi homographs (राज, सजा, फन) so Shuddh Hindi lines stay 100% pure.
KAVYA_NUQTA_RESTORATION_MAP: Dict[str, str] = {
    # --- क़ (Qaaf) ---
    "वक्त": "वक़्त",
    "वक्तों": "वक़्तों",
    "इश्क": "इश्क़",
    "फकत": "फ़क़त",
    "फ़कत": "फ़क़त",
    "फक़त": "फ़क़त",
    "करीब": "क़रीब",
    "क़रीब": "क़रीब",
    "आशिक": "आशिक़",
    "आशिकों": "आशिक़ों",
    "आशिकी": "आशिक़ी",
    "माशूक": "माशूक़",
    "कयामत": "क़यामत",
    "किस्मत": "क़िस्मत",
    "कदम": "क़दम",
    "कदमों": "क़दमों",
    "कातिल": "क़ातिल",
    "कातिलों": "क़ातिलों",
    "कबूल": "क़ुबूल",
    "कुबूल": "क़ुबूल",
    "फर्क": "फ़र्क़",
    "फ़र्क": "फ़र्क़",
    "हक": "हक़",
    "हकीकत": "हक़ीक़त",
    "हक़ीकत": "हक़ीक़त",
    "हकीक़त": "हक़ीक़त",
    "मुकद्दर": "मुक़द्दर",
    "बाकी": "बाक़ी",
    "काफिला": "क़ाफ़िला",
    "काफ़िला": "क़ाफ़िला",
    "काफिले": "क़ाफ़िले",
    "काफ़िले": "क़ाफ़िले",
    "काफिया": "क़ाफ़िया",
    "काफ़िया": "क़ाफ़िया",
    "मकता": "मक़ता",
    "कलम": "क़लम",
    "कसम": "क़सम",
    "कसमें": "क़समें",
    "कसमों": "क़समों",
    "कैद": "क़ैद",
    "कैदी": "क़ैदी",
    "कत्ल": "क़त्ल",
    "कतरा": "क़तरा",
    "कतरे": "क़तरे",
    "कद्र": "क़द्र",
    "कदर": "क़दर",
    "कब्र": "क़ब्र",
    "कब्रों": "क़ब्रों",
    "कानून": "क़ानून",
    "काबिल": "क़ाबिल",
    "कायनात": "क़ायनात",
    "कायम": "क़ायम",
    "किस्सा": "क़िस्सा",
    "किस्से": "क़िस्से",
    "किस्सों": "क़िस्सों",
    "कीमत": "क़ीमत",
    "कीमती": "क़ीमती",
    "कुर्बान": "क़ुर्बान",
    "कुर्बानी": "क़ुर्बानी",
    "कुसूर": "क़ुसूर",
    "कुदरत": "क़ुदरत",
    "कुदरती": "क़ुदरती",
    "अक्ल": "अक़्ल",
    "अकीदत": "अक़ीदत",
    "इत्तफाक": "इत्तफ़ाक़",
    "इत्तेफाक": "इत्तेफ़ाक़",
    "इंतिकाम": "इंतिक़ाम",
    "तअल्लुक": "तअल्लुक़",
    "तअल्लुकात": "तअल्लुक़ात",
    "तौफीक": "तौफ़ीक़",
    "तौफ़ीक": "तौफ़ीक़",
    "तसदीक": "तसदीक़",
    "तहकीक": "तहक़ीक़",
    "ताकत": "ताक़त",
    "मशरिक": "मशरिक़",
    "मगरिब": "मग़रिब",
    "मुकाम": "मुक़ाम",
    "मुकाबला": "मुक़ाबला",
    "मुलाकात": "मुलाक़ात",
    "मुलाकातें": "मुलाक़ातें",
    "नक्श": "नक़्श",
    "नक्शा": "नक़्शा",
    "नकाब": "नक़ाब",
    "नुकसान": "नुक़सान",
    "फिराक": "फ़िराक़",
    "फ़िराक": "फ़िराक़",
    "बेकरार": "बेक़रार",
    "बेकरारी": "बेक़रारी",
    "बेकसूर": "बेक़सूर",
    "मौका": "मौक़ा",
    "मौके": "मौक़े",
    "यकीन": "यक़ीन",
    "यकीनन": "यक़ीनन",
    "रफीक": "रफ़ीक़",
    "रकीब": "रक़ीब",
    "रक्स": "रक़्स",
    "रिज्क": "रिज़्क़",
    "लियाकत": "लियाक़त",
    "वाकया": "वाक़या",
    "वाकिफ": "वाक़िफ़",
    "वाक़िफ": "वाक़िफ़",
    "वाकई": "वाक़ई",
    "शफक": "शफ़क़",
    "शफ़क": "शफ़क़",
    "शौक": "शौक़",
    "सदका": "सदक़ा",
    "सलीका": "सलीक़ा",
    "सलीके": "सलीक़े",
    "अखलाक": "अख़लाक़",
    "तलाक": "तलाक़",
    "लकब": "लक़ब",
    "उफुक": "उफ़ुक़",
    "मजाक": "मज़ाक़",
    "मज़ाक": "मज़ाक़",
    "जायका": "ज़ायक़ा",
    "ज़ायका": "ज़ायक़ा",
    "कर्ज": "क़र्ज़",
    "क़र्ज": "क़र्ज़",
    "कर्जदार": "क़र्ज़दार",
    "फुर्कत": "फ़ुर्क़त",
    "फ़ुर्कत": "फ़ुर्क़त",
    "फकीर": "फ़क़ीर",
    "फ़कीर": "फ़क़ीर",
    "फकीरी": "फ़क़ीरी",
    "फाका": "फ़ाक़ा",

    # --- ख़ (Khaa) ---
    "खामोशी": "ख़ामोशी",
    "खामोश": "ख़ामोश",
    "खामोशियाँ": "ख़ामोशियाँ",
    "खामोशियां": "ख़ामोशियाँ",
    "ख़ामोशियां": "ख़ामोशियाँ",
    "खामोशियों": "ख़ामोशियों",
    "ख्वाब": "ख़्वाब",
    "ख्वाबों": "ख़्वाबों",
    "ख्वाहिश": "ख़्वाहिश",
    "ख्वाहिशें": "ख़्वाहिशें",
    "ख्वाहिशों": "ख़्वाहिशों",
    "खुदा": "ख़ुदा",
    "ख़ुदा": "ख़ुदा",
    "खुदाया": "ख़ुदाया",
    "खुद": "ख़ुद",
    "खुदी": "ख़ुदी",
    "खुदगर्ज": "ख़ुदग़र्ज़",
    "खुदग़र्ज़": "ख़ुदग़र्ज़",
    "ख़ुदगर्ज": "ख़ुदग़र्ज़",
    "खुदगर्जी": "ख़ुदग़र्ज़ी",
    "खुदमुख्तार": "ख़ुदमुख़्तार",
    "खुश": "ख़ुश",
    "खुशी": "ख़ुशी",
    "खुशियाँ": "ख़ुशियाँ",
    "खुशियां": "ख़ुशियाँ",
    "खुशियों": "ख़ुशियों",
    "खुशबू": "ख़ुशबू",
    "खुशनसीब": "ख़ुशनसीब",
    "खूब": "ख़ूब",
    "खूबसूरत": "ख़ूबसूरत",
    "खूबसूरती": "ख़ूबसूरती",
    "खूबियाँ": "ख़ूबियाँ",
    "खूबियां": "ख़ूबियाँ",
    "ख़ूबियां": "ख़ूबियाँ",
    "खामियाँ": "ख़ामियाँ",
    "खामियां": "ख़ामियाँ",
    "ख़ामियां": "ख़ामियाँ",
    "खून": "ख़ून",
    "खूनी": "ख़ूनी",
    "खयाल": "ख़याल",
    "ख्याल": "ख़याल",
    "खयालों": "ख़यालों",
    "ख्यालों": "ख़यालों",
    "खयालात": "ख़यालात",
    "खबर": "ख़बर",
    "खबरें": "ख़बरें",
    "खबरों": "ख़बरों",
    "खत्म": "ख़त्म",
    "खत": "ख़त",
    "खतों": "ख़तों",
    "खता": "ख़ता",
    "खताएँ": "ख़ताएँ",
    "खताएं": "ख़ताएँ",
    "खतरनाक": "ख़तरनाक",
    "खतरा": "ख़तरा",
    "खतरे": "ख़तरे",
    "खंजर": "ख़ंजर",
    "खाक": "ख़ाक",
    "खाकी": "ख़ाकी",
    "खास": "ख़ास",
    "खासकर": "ख़ासकर",
    "खाली": "ख़ाली",
    "खिदमत": "ख़िदमत",
    "खिजाँ": "ख़िज़ाँ",
    "खिजां": "ख़िज़ाँ",
    "खिलाफ": "ख़िलाफ़",
    "ख़िलाफ": "ख़िलाफ़",
    "खैरात": "ख़ैरात",
    "खैरियत": "ख़ैरियत",
    "खौफ": "ख़ौफ़",
    "ख़ौफ": "ख़ौफ़",
    "खौफनाक": "ख़ौफ़नाक",
    "खजाना": "ख़ज़ाना",
    "खज़ाना": "ख़ज़ाना",
    "तखल्लुस": "तख़ल्लुस",
    "तख्त": "तख़्त",
    "तल्ख": "तल्ख़",
    "तल्खी": "तल्ख़ी",
    "तल्खियाँ": "तल्ख़ियाँ",
    "तल्खियां": "तल्ख़ियाँ",
    "तारीख": "तारीख़",
    "तारीखें": "तारीख़ें",
    "दखल": "दख़ल",
    "दस्तखत": "दस्तख़त",
    "नाखुदा": "नाख़ुदा",
    "नाखुश": "नाख़ुश",
    "नुस्खा": "नुस्ख़ा",
    "पुख्ता": "पुख़्ता",
    "बख्श": "बख़्श",
    "बख्शिश": "बख़्शिश",
    "बख्त": "बख़्त",
    "बदबख्त": "बदबख़्त",
    "बेखबर": "बेख़बर",
    "बेखुद": "बेख़ुद",
    "बेखुदी": "बेख़ुदी",
    "बेखौफ": "बेख़ौफ़",
    "बुखार": "बुख़ार",
    "मुख्तसर": "मुख़्तसर",
    "मुखातिब": "मुख़ातिब",
    "मुखालिफ": "मुख़ालिफ़",
    "मुख्तार": "मुख़्तार",
    "मयखाना": "मयख़ाना",
    "राख": "राख़",
    "रुख": "रुख़",
    "रुखसत": "रुख़सत",
    "रुखसती": "रुख़सती",
    "रुखसार": "रुख़सार",
    "शख्स": "शख़्स",
    "शख्सियत": "शख़्सियत",
    "शाख": "शाख़",
    "शाखें": "शाख़ें",
    "शाखों": "शाख़ों",
    "सुखन": "सुख़न",
    "सुखनवर": "सुख़नवर",
    "सुर्ख": "सुर्ख़",
    "सुर्खी": "सुर्ख़ी",
    "सख्त": "सख़्त",
    "सख्ती": "सख़्ती",
    "जख्म": "ज़ख़्म",
    "ज़ख्म": "ज़ख़्म",
    "जख्मों": "ज़ख़्मों",
    "ज़ख्मों": "ज़ख़्मों",
    "जख्मी": "ज़ख़्मी",
    "ज़ख्मी": "ज़ख़्मी",
    "इख्तिलाफ": "इख़्तिलाफ़",

    # --- ग़ (Ghain) ---
    "गम": "ग़म",
    "गमों": "ग़मों",
    "गमगीन": "ग़मगीन",
    "गमगुसार": "ग़मगुसार",
    "गमख्वार": "ग़मख़्वार",
    "गजल": "ग़ज़ल",
    "ग़जल": "ग़ज़ल",
    "गज़ल": "ग़ज़ल",
    "गजलें": "ग़ज़लें",
    "गज़लें": "ग़ज़लें",
    "गजलों": "ग़ज़लों",
    "गज़लों": "ग़ज़लों",
    "गालिब": "ग़ालिब",
    "गुबार": "ग़ुबार",
    "गुलाम": "ग़ुलाम",
    "गुलामी": "ग़ुलामी",
    "गरूर": "ग़ुरूर",
    "गुरूर": "ग़ुरूर",
    "गैर": "ग़ैर",
    "गैरों": "ग़ैरों",
    "गैरत": "ग़ैरत",
    "गलत": "ग़लत",
    "गलती": "ग़लती",
    "गलतियाँ": "ग़लतियाँ",
    "गलतियां": "ग़लतियाँ",
    "गलतियों": "ग़लतियों",
    "गफलत": "ग़फ़लत",
    "ग़फलत": "ग़फ़लत",
    "गाफिल": "ग़ाफ़िल",
    "ग़ाफिल": "ग़ाफ़िल",
    "गायब": "ग़ायब",
    "गरीब": "ग़रीब",
    "गरीबी": "ग़रीबी",
    "गरज": "ग़रज़",
    "गनीमत": "ग़नीमत",
    "गजब": "ग़ज़ब",
    "गुस्सा": "ग़ुस्सा",
    "गुस्से": "ग़ुस्से",
    "गौर": "ग़ौर",
    "आगाज": "आग़ाज़",
    "आग़ाज": "आग़ाज़",
    "आगाज़": "आग़ाज़",
    "आगोश": "आग़ोश",
    "कागज": "काग़ज़",
    "काग़ज": "काग़ज़",
    "कागज़": "काग़ज़",
    "कागजात": "काग़ज़ात",
    "कागजी": "काग़ज़ी",
    "चिराग": "चिराग़",
    "चिरागों": "चिराग़ों",
    "दाग": "दाग़",
    "दागदार": "दाग़दार",
    "दिमाग": "दिमाग़",
    "दिमागी": "दिमाग़ी",
    "नग्मा": "नग़्मा",
    "नगमा": "नग़्मा",
    "नग्मे": "नग़्मे",
    "नगमे": "नग़्मे",
    "नग्मों": "नग़्मों",
    "पैगाम": "पैग़ाम",
    "पैगामों": "पैग़ामों",
    "बाग": "बाग़",
    "बागों": "बाग़ों",
    "बागबाँ": "बाग़बाँ",
    "बागी": "बाग़ी",
    "बगावत": "बग़ावत",
    "बगैर": "बग़ैर",
    "मगरूर": "मग़रूर",
    "मशगूल": "मशग़ूल",
    "सुराग": "सुराग़",
    "फारिग": "फ़ारिग़",

    # --- ज़ (Ze / Zaal / Zuaad / Zoe) ---
    "जिंदगी": "ज़िंदगी",
    "जिन्दगी": "ज़िंदगी",
    "ज़िन्दगी": "ज़िंदगी",
    "जिंदगियाँ": "ज़िंदगियाँ",
    "ज़िन्दगियाँ": "ज़िंदगियाँ",
    "जिंदा": "ज़िंदा",
    "जिन्दा": "ज़िंदा",
    "जमाना": "ज़माना",
    "जमाने": "ज़माने",
    "जमानों": "ज़मानों",
    "जमान": "ज़मान",
    "जमीन": "ज़मीन",
    "जमीं": "ज़मीं",
    "जहर": "ज़हर",
    "जहरीला": "ज़हरीला",
    "जिक्र": "ज़िक्र",
    "जिकर": "ज़िक्र",
    "जुल्फ": "ज़ुल्फ़",
    "जुल्फ़": "ज़ुल्फ़",
    "ज़ुल्फ": "ज़ुल्फ़",
    "जुल्फें": "ज़ुल्फ़ें",
    "ज़ुल्फें": "ज़ुल्फ़ें",
    "जुल्फों": "ज़ुल्फ़ों",
    "ज़ुल्फों": "ज़ुल्फ़ों",
    "जुल्म": "ज़ुल्म",
    "जुल्मों": "ज़ुल्मों",
    "जालिम": "ज़ालिम",
    "जुबान": "ज़ुबान",
    "जबान": "ज़बान",
    "जबानी": "ज़बानी",
    "जियादा": "ज़ियादा",
    "ज्यादा": "ज़्यादा",
    "जोर": "ज़ोर",
    "जिद": "ज़िद",
    "जिद्दी": "ज़िद्दी",
    "जिम्मेदार": "ज़िम्मेदार",
    "जिम्मेदारी": "ज़िम्मेदारी",
    "जंजीर": "ज़ंजीर",
    "जंजीरें": "ज़ंजीरें",
    "जंजीरों": "ज़ंजीरों",
    "जहमत": "ज़हमत",
    "जर्रा": "ज़र्रा",
    "जर्रे": "ज़र्रे",
    "जर्रों": "ज़र्रों",
    "जरूर": "ज़रूर",
    "जरूरी": "ज़रूरी",
    "जरूरत": "ज़रूरत",
    "जरूरतें": "ज़रूरतें",
    "जरिया": "ज़रिया",
    "जर्फ": "ज़र्फ़",
    "ज़र्फ": "ज़र्फ़",
    "जवाल": "ज़वाल",
    "जीस्त": "ज़ीस्त",
    "जेवर": "ज़ेवर",
    "जेहन": "ज़ेहन",
    "जहन": "ज़हन",
    "जाया": "ज़ाया",
    "नजर": "नज़र",
    "नजरें": "नज़रें",
    "नजरों": "नज़रों",
    "नजरिया": "नज़रिया",
    "नजारा": "नज़ारा",
    "नजारे": "नज़ारे",
    "नजदीक": "नज़दीक",
    "नजदीकियाँ": "नज़दीकियाँ",
    "नजदीकियां": "नज़दीकियाँ",
    "नज़दीकियां": "नज़दीकियाँ",
    "नज्म": "नज़्म",
    "नज़म": "नज़्म",
    "नज्में": "नज़्में",
    "नज्मों": "नज़्मों",
    "नब्ज": "नब्ज़",
    "नब्जें": "नब्ज़ें",
    "नमाज": "नमाज़",
    "नाजुक": "नाज़ुक",
    "नाजनीं": "नाज़नीं",
    "इंतजार": "इंतज़ार",
    "इन्तजार": "इंतज़ार",
    "इन्तज़ार": "इंतज़ार",
    "इंतजाम": "इंतज़ाम",
    "इजाजत": "इजाज़त",
    "इजहार": "इज़हार",
    "इज्जत": "इज़्ज़त",
    "अजीज": "अज़ीज़",
    "अजाब": "अज़ाब",
    "अजल": "अज़ल",
    "अजमत": "अज़मत",
    "अंदाज": "अंदाज़",
    "अंदाजा": "अंदाज़ा",
    "अंदाजे": "अंदाज़े",
    "आवाज": "आवाज़",
    "आवाजें": "आवाज़ें",
    "आजाद": "आज़ाद",
    "आजादी": "आज़ादी",
    "आजमाइश": "आज़माइश",
    "आजमाना": "आज़माना",
    "आरजू": "आरज़ू",
    "कमजोर": "कमज़ोर",
    "कमजोरी": "कमज़ोरी",
    "गुजारिश": "गुज़ारिश",
    "गुजारिशों": "गुज़ारिशों",
    "गुजारिशें": "गुज़ारिशें",
    "गुजर": "गुज़र",
    "गुजरा": "गुज़रा",
    "गुजरी": "गुज़री",
    "गुजरे": "गुज़रे",
    "गुजरता": "गुज़रता",
    "गुजरती": "गुज़रती",
    "गुजारना": "गुज़ारना",
    "गुजारा": "गुज़ारा",
    "जज्बा": "जज़्बा",
    "जज्बात": "जज़्बात",
    "जज्बाती": "जज़्बाती",
    "तहजीब": "तहज़ीब",
    "तजकिरा": "तज़किरा",
    "तर्ज": "तर्ज़",
    "ताजा": "ताज़ा",
    "ताजगी": "ताज़गी",
    "तेज": "तेज़",
    "तेजी": "तेज़ी",
    "दरवाजा": "दरवाज़ा",
    "दरवाजे": "दरवाज़े",
    "दिलनवाज": "दिलनवाज़",
    "दिलसोज": "दिलसोज़",
    "नवाजिश": "नवाज़िश",
    "नाराज": "नाराज़",
    "नाराजगी": "नाराज़गी",
    "परवाज": "परवाज़",
    "परहेज": "परहेज़",
    "पाकीजा": "पाकीज़ा",
    "फजा": "फ़ज़ा",
    "फ़जा": "फ़ज़ा",
    "फिजा": "फ़िज़ा",
    "फ़िजा": "फ़िज़ा",
    "फिजाएँ": "फ़िज़ाएँ",
    "फिजाएं": "फ़िज़ाएँ",
    "फ़िजाएं": "फ़िज़ाएँ",
    "फ़िज़ाएं": "फ़िज़ाएँ",
    "फर्ज": "फ़र्ज़",
    "फ़र्ज": "फ़र्ज़",
    "फर्जी": "फ़र्ज़ी",
    "फजूल": "फ़ज़ूल",
    "फुजूल": "फ़ुज़ूल",
    "फैज": "फ़ैज़",
    "बज्म": "बज़्म",
    "बाजार": "बाज़ार",
    "बाजारों": "बाज़ारों",
    "बाजी": "बाज़ी",
    "बेजार": "बेज़ार",
    "बेजुबान": "बेज़ुबान",
    "बेजबान": "बेज़बान",
    "मंजिल": "मंज़िल",
    "मंजिलें": "मंज़िलें",
    "मंजिलों": "मंज़िलों",
    "मंजर": "मंज़र",
    "मंजूर": "मंज़ूर",
    "मजा": "मज़ा",
    "मजे": "मज़े",
    "मजहब": "मज़हब",
    "मजहबी": "मज़हबी",
    "मजबूत": "मज़बूत",
    "मजलूम": "मज़लूम",
    "मरीज": "मरीज़",
    "मर्ज": "मर्ज़",
    "मर्जी": "मर्ज़ी",
    "माजी": "माज़ी",
    "मुंतजिर": "मुंतज़िर",
    "मेजबान": "मेज़बान",
    "रजा": "रज़ा",
    "राजदार": "राज़दार",
    "राजदाँ": "राज़दाँ",
    "राजी": "राज़ी",
    "रोज": "रोज़",
    "रोजाना": "रोज़ाना",
    "रोजगार": "रोज़गार",
    "लफ्ज": "लफ़्ज़",
    "लफ़्ज": "लफ़्ज़",
    "लफ्ज़": "लफ़्ज़",
    "लफ्जों": "लफ़्ज़ों",
    "लफ़्जों": "लफ़्ज़ों",
    "लफ्ज़ों": "लफ़्ज़ों",
    "लजीज": "लज़ीज़",
    "लर्जिश": "लर्ज़िश",
    "लाजिम": "लाज़िम",
    "लाजिमी": "लाज़िमी",
    "लिहाज": "लिहाज़",
    "लिहाजा": "लिहाज़ा",
    "वजन": "वज़न",
    "वजीर": "वज़ीर",
    "शहजादा": "शहज़ादा",
    "शहजादी": "शहज़ादी",
    "साजिश": "साज़िश",
    "साजिशें": "साज़िशें",
    "सोज": "सोज़",
    "सब्ज": "सब्ज़",
    "सब्जा": "सब्ज़ा",
    "सजाएँ": "सज़ाएँ",
    "सजाएं": "सज़ाएँ",
    "हजार": "हज़ार",
    "हजारों": "हज़ारों",
    "हजरत": "हज़रत",
    "हजरात": "हज़रात",
    "हिफाजत": "हिफ़ाज़त",
    "हिफ़ाजत": "हिफ़ाज़त",
    "हुजूर": "हुज़ूर",
    "हाजिर": "हाज़िर",
    "हाजिरी": "हाज़िरी",

    # --- फ़ (Fe) ---
    "फ़िकर": "फ़िक्र",
    "फिक्र": "फ़िक्र",
    "फिकर": "फ़िक्र",
    "फैसला": "फ़ैसला",
    "फैसले": "फ़ैसले",
    "फरियाद": "फ़रियाद",
    "फरेब": "फ़रेब",
    "फरेबी": "फ़रेबी",
    "फलक": "फ़लक",
    "फासला": "फ़ासला",
    "फासले": "फ़ासले",
    "फासलों": "फ़ासलों",
    "फिरदौस": "फ़िरदौस",
    "फितरत": "फ़ितरत",
    "फितना": "फ़ितना",
    "फुरसत": "फ़ुरसत",
    "फसाना": "फ़साना",
    "फसाने": "फ़साने",
    "फसानों": "फ़सानों",
    "फरिश्ता": "फ़रिश्ता",
    "फरिश्ते": "फ़रिश्ते",
    "फरमान": "फ़रमान",
    "फरमाइश": "फ़रमाइश",
    "फतह": "फ़तह",
    "फायदा": "फ़ायदा",
    "फायदे": "फ़ायदे",
    "फानी": "फ़ानी",
    "फना": "फ़ना",
    "फौज": "फ़ौज",
    "फौरन": "फ़ौरन",
    "अफसोस": "अफ़सोस",
    "अफसाना": "अफ़साना",
    "अफसाने": "अफ़साने",
    "अल्फाज": "अल्फ़ाज़",
    "अल्फ़ाज": "अल्फ़ाज़",
    "अल्फाज़": "अल्फ़ाज़",
    "आफताब": "आफ़ताब",
    "आफत": "आफ़त",
    "आफरीन": "आफ़रीन",
    "इंसाफ": "इंसाफ़",
    "इजाफा": "इज़ाफ़ा",
    "इज़ाफा": "इज़ाफ़ा",
    "उल्फत": "उल्फ़त",
    "काफिर": "काफ़िर",
    "काफी": "काफ़ी",
    "कैफियत": "कैफ़ियत",
    "गिरफ्तार": "गिरफ़्तार",
    "गिरफ्त": "गिरफ़्त",
    "गुफ्तगू": "गुफ़्तगू",
    "जफा": "जफ़ा",
    "जफाएँ": "जफ़ाएँ",
    "जफाएं": "जफ़ाएँ",
    "जफ़ाएं": "जफ़ाएँ",
    "तारीफ": "तारीफ़",
    "तारीफें": "तारीफ़ें",
    "तफसील": "तफ़सील",
    "तकलीफ": "तकलीफ़",
    "तकलीफें": "तकलीफ़ें",
    "तरफ": "तरफ़",
    "तशरीफ": "तशरीफ़",
    "तूफान": "तूफ़ान",
    "तूफानी": "तूफ़ानी",
    "तूफानों": "तूफ़ानों",
    "तोहफा": "तोहफ़ा",
    "तोहफे": "तोहफ़े",
    "दफन": "दफ़न",
    "दफा": "दफ़ा",
    "नफरत": "नफ़रत",
    "नफरतें": "नफ़रतें",
    "नफासत": "नफ़ासत",
    "नफीस": "नफ़ीस",
    "बर्फ": "बर्फ़",
    "बर्फीली": "बर्फ़ीली",
    "बेवफा": "बेवफ़ा",
    "बेवफाई": "बेवफ़ाई",
    "बेइंसाफी": "बेइंसाफ़ी",
    "महफिल": "महफ़िल",
    "महफिलें": "महफ़िलें",
    "महफिलों": "महफ़िलों",
    "महफूज": "महफ़ूज़",
    "महफ़ूज": "महफ़ूज़",
    "माफ": "माफ़",
    "माफी": "माफ़ी",
    "मुआफ": "मुआफ़",
    "मुआफी": "मुआफ़ी",
    "मुंसिफ": "मुंसिफ़",
    "मुसाफिर": "मुसाफ़िर",
    "मुसाफिरों": "मुसाफ़िरों",
    "मुफलिस": "मुफ़्लिस",
    "मुफलिसी": "मुफ़्लिसी",
    "मुफ्त": "मुफ़्त",
    "मसरूफ": "मसरूफ़",
    "रफ्ता": "रफ़्ता",
    "रफ्तार": "रफ़्तार",
    "रदीफ": "रदीफ़",
    "लतीफा": "लतीफ़ा",
    "लुत्फ": "लुत्फ़",
    "लिफाफा": "लिफ़ाफ़ा",
    "वफा": "वफ़ा",
    "वफादार": "वफ़ादार",
    "वफादारी": "वफ़ादारी",
    "वफाएँ": "वफ़ाएँ",
    "वफाएं": "वफ़ाएँ",
    "वफ़ाएं": "वफ़ाएँ",
    "शरीफ": "शरीफ़",
    "शराफत": "शराफ़त",
    "शिफा": "शिफ़ा",
    "सफर": "सफ़र",
    "सफेदी": "सफ़ेदी",
    "सफेद": "सफ़ेद",
    "सफाई": "सफ़ाई",
    "साफ": "साफ़",
    "सिर्फ": "सिर्फ़",
    "सिफारिश": "सिफ़ारिश",
    "सूफी": "सूफ़ी",
    "सूफियाना": "सूफ़ियाना",
    "हर्फ": "हर्फ़",
    "हर्फों": "हर्फ़ों",
    "हफ्ता": "हफ़्ता",
    "हफ्ते": "हफ़्ते",
}

# Shuddh Hindi & Hindustani Lehja Map:
# 1. Restores airy Chandrabindu (`ँ`) where users type flat Anusvara (`ं`) on poetic nasal words.
# 2. Fixes Sanskritic/Devanagari orthography (`श्रृंगार -> शृंगार`, `उज्वल -> उज्ज्वल`) and
#    medial schwa-deletion traps (`चशमे -> चश्मे`, `रसमे -> रस्मे`, `चरचे -> चर्चे`) that cause
#    robotic extra syllables in neural TTS.
KAVYA_HINDI_LEHJA_MAP: Dict[str, str] = {
    # Airy Chandrabindu (अनुनासिक) restoration
    "आंख": "आँख",
    "आंखें": "आँखें",
    "आंखों": "आँखों",
    "आंसू": "आँसू",
    "आंसुओं": "आँसुओं",
    "चांद": "चाँद",
    "चांदनी": "चाँदनी",
    "सांस": "साँस",
    "सांसें": "साँसें",
    "सांसों": "साँसों",
    "छांव": "छाँव",
    "गांव": "गाँव",
    "पांव": "पाँव",
    "बांह": "बाँह",
    "बांहें": "बाँहें",
    "बांहों": "बाँहों",
    "कांच": "काँच",
    "आंच": "आँच",
    "आंचल": "आँचल",
    "धुआं": "धुआँ",
    "कुआं": "कुआँ",
    "जहां": "जहाँ",
    "कहां": "कहाँ",
    "यहां": "यहाँ",
    "वहां": "वहाँ",
    "हूं": "हूँ",
    "बूंद": "बूँद",
    "बूंदें": "बूँदें",
    "बूंदों": "बूँदों",
    "गूंज": "गूँज",
    "गूंजता": "गूँजता",
    "गूंजती": "गूँजती",
    "हंसी": "हँसी",
    "हंसना": "हँसना",
    "हंसते": "हँसते",
    "हंसती": "हँसती",
    "कांपना": "काँपना",
    "कांपते": "काँपते",
    "तन्हाइयां": "तन्हाइयाँ",
    "कहानियां": "कहानियाँ",
    "परछाइयां": "परछाइयाँ",
    "सिसकियां": "सिसकियाँ",
    "हिचकियां": "हिचकियाँ",
    "गहराइयां": "गहराइयाँ",
    "रंगीनियां": "रंगीनियाँ",
    "मजबूरियां": "मजबूरियाँ",
    "बेताबियां": "बेताबियाँ",
    "दुआएं": "दुआएँ",
    "बददुआएं": "बददुआएँ",
    "सदाएं": "सदाएँ",
    "हवाएं": "हवाएँ",
    "अदाएं": "अदाएँ",
    "नदियां": "नदियाँ",
    "गलियां": "गलियाँ",
    "कलियां": "कलियाँ",
    "तितलियां": "तितलियाँ",
    "बिजलियां": "बिजलियाँ",
    "सर्दियां": "सर्दियाँ",
    # Shuddh Hindi Sanskritic orthography fixes
    "श्रृंगार": "शृंगार",
    "श्रृंखला": "शृंखला",
    "उज्वल": "उज्ज्वल",
    "आर्शीवाद": "आशीर्वाद",
    "आशिर्वाद": "आशीर्वाद",
    "कवियत्री": "कवयित्री",
    "संसारिक": "सांसारिक",
    "अंतर्द्वंद": "अंतर्द्वंद्व",
    # Medial schwa-deletion & Urdu-origin conjunct precision
    "चशमे": "चश्मे",
    "चशम": "चश्म",
    "रसमे": "रस्मे",
    "रसम": "रस्म",
    "बजमे": "बज़्मे",
    "चरचे": "चर्चे",
    "तनहाई": "तन्हाई",
    "तनहा": "तन्हा",
    "तनहाइयाँ": "तन्हाइयाँ",
    "तनहाइयां": "तन्हाइयाँ",
    "अआम": "आम",
}

# Spaced Urdu `बे <word>` compounds that should flow as one natural word without pause
KAVYA_BE_PREFIX_MAP: Dict[str, str] = {
    "बे हया": "बेहया",
    "बे वफ़ा": "बेवफ़ा",
    "बे वफा": "बेवफ़ा",
    "बे ख़बर": "बेख़बर",
    "बे खबर": "बेख़बर",
    "बे क़रार": "बेक़रार",
    "बे करार": "बेक़रार",
    "बे चैन": "बेचैन",
    "बे ताब": "बेताब",
    "बे ख़ुद": "बेख़ुद",
    "बे खुद": "बेख़ुद",
    "बे बस": "बेबस",
    "बे शुमार": "बेशुमार",
    "बे इंतिहा": "बेइंतिहा",
    "बे गुनाह": "बेगुनाह",
    "बे दर्द": "बेदर्द",
    "बे रहम": "बेरहम",
    "बे ज़ुबान": "बेज़ुबान",
    "बे जुबान": "बेज़ुबान",
    "बे सहारा": "बेसहारा",
    "बे पनाह": "बेपनाह",
    "बे मिसाल": "बेमिसाल",
}

# Exact Izafat (-ए-) & Atf (-ओ-) poetic compounds that link smoothly in classical mushaira lehja
KAVYA_IZAFAT_EXACT_MAP: Dict[str, str] = {
    # Izafat (-ए-)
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
    "ग़म-ए-हिज्र": "ग़मे-हिज्र",
    "गम-ए-हिज्र": "ग़मे-हिज्र",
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
    "महफ़िल-ए-शब": "महफ़िले-शब",
    "महफिल-ए-शब": "महफ़िले-शब",
    "अहल-ए-दिल": "अहले-दिल",
    "अहल ए दिल": "अहले-दिल",
    "अहल-ए-वफ़ा": "अहले-वफ़ा",
    "अहल-ए-नज़र": "अहले-नज़र",
    "रस्म-ए-वफ़ा": "रस्मे-वफ़ा",
    "रस्म-ए-वफा": "रस्मे-वफ़ा",
    "रस्म-ए-उल्फ़त": "रस्मे-उल्फ़त",
    "चश्म-ए-नम": "चश्मे-नम",
    "चश्म ए नम": "चश्मे-नम",
    "वक़्त-ए-रुख़सत": "वक़्ते-रुख़सत",
    "वक्त-ए-रुखसत": "वक़्ते-रुख़सत",
    "तर्क-ए-तअल्लुक़": "तर्के-तअल्लुक़",
    "तर्क-ए-तअल्लुक": "तर्के-तअल्लुक़",
    "फ़रेब-ए-दुनिया": "फ़रेबे-दुनिया",
    "फरेब-ए-दुनिया": "फ़रेबे-दुनिया",
    "मोहताज-ए-नज़र": "मोहताजे-नज़र",
    "मोहताज-ए-नजर": "मोहताजे-नज़र",
    "हुस्न-ए-यार": "हुस्ने-यार",
    "क़त्ल-ए-आम": "क़त्ले-आम",
    "कत्ल-ए-आम": "क़त्ले-आम",
    "अंदाज़-ए-बयाँ": "अंदाज़े-बयाँ",
    "अंदाज-ए-बयाँ": "अंदाज़े-बयाँ",
    "अंदाज-ए-बयां": "अंदाज़े-बयाँ",
    "ज़ब्त-ए-ग़म": "ज़ब्ते-ग़म",
    "जान-ए-मन": "जाने-मन",
    "जान-ए-ग़ज़ल": "जाने-ग़ज़ल",
    "जुनून-ए-जवानी": "जुनूने-जवानी",
    "तह्त-उल-लफ़्ज़": "तहतुल-लफ़्ज़",
    "तहत-उल-लफ़्ज़": "तहतुल-लफ़्ज़",
    # Atf (-ओ-)
    "दर्द-ओ-ग़म": "दर्दो-ग़म",
    "दर्द-ओ-गम": "दर्दो-ग़म",
    "शब-ओ-रोज़": "शबो-रोज़",
    "शब-ओ-रोज": "शबो-रोज़",
    "दिल-ओ-जाँ": "दिलो-जाँ",
    "दिल-ओ-जान": "दिलो-जान",
    "रंग-ओ-बू": "रंगो-बू",
    "होश-ओ-हवास": "होशो-हवास",
    "ख़ौफ़-ओ-ख़तर": "ख़ौफ़ो-ख़तर",
    "खौफ-ओ-खतर": "ख़ौफ़ो-ख़तर",
    "तर्ज़-ओ-अदा": "तर्ज़ो-अदा",
    "ताज-ओ-तख़्त": "ताजो-तख़्त",
    "आब-ओ-हवा": "आबो-हवा",
    "सोज़-ओ-साज़": "सोज़ो-साज़",
    "रूह-ओ-बदन": "रूहो-बदन",
    "ख़ाक-ओ-ख़ून": "ख़ाको-ख़ून",
    "नाज़-ओ-अदा": "नाज़ो-अदा",
}

_NUQTA_KEYS_SORTED = sorted(KAVYA_NUQTA_RESTORATION_MAP.keys(), key=len, reverse=True)
_KAVYA_NUQTA_RE = re.compile(
    rf"(?<!{_UNICODE_WORD_BOUNDARY})(?:" + "|".join(re.escape(k) for k in _NUQTA_KEYS_SORTED) + rf")(?!{_UNICODE_WORD_BOUNDARY})"
)

_HINDI_LEHJA_KEYS_SORTED = sorted(KAVYA_HINDI_LEHJA_MAP.keys(), key=len, reverse=True)
_KAVYA_HINDI_LEHJA_RE = re.compile(
    rf"(?<!{_UNICODE_WORD_BOUNDARY})(?:" + "|".join(re.escape(k) for k in _HINDI_LEHJA_KEYS_SORTED) + rf")(?!{_UNICODE_WORD_BOUNDARY})"
)

_BE_PREFIX_KEYS_SORTED = sorted(KAVYA_BE_PREFIX_MAP.keys(), key=len, reverse=True)
_KAVYA_BE_PREFIX_RE = re.compile(
    rf"(?<!{_UNICODE_WORD_BOUNDARY})(?:" + "|".join(re.escape(k) for k in _BE_PREFIX_KEYS_SORTED) + rf")(?!{_UNICODE_WORD_BOUNDARY})"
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
    work = re.sub(r"۔+", "।", work)
    work = work.replace("،", ",")
    work = work.replace("؟", "?")
    work = re.sub(r"\s*…\s*", "… ", work)
    work = re.sub(r"\s*\.{3,}\s*", "... ", work)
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
    Deterministic pre-synthesis Hindi & Urdu Talaffuz & Classical Lehja Normalizer for Kavya (`veena-kavya`).
    - Input may be Hindi (Devanagari), Urdu (Nastaliq), Hinglish (Roman), or mixed.
    - Always produces NFC Dotted Devanagari for Kavya's locked hi-IN Soprano/RVC voice.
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
            "lehja_fixes": [],
            "memory_applied": [],
            "corrections": [],
            "voice_id": "veena-kavya",
            "target_script": "devanagari",
            "engine_voice": "hi-IN-SwaraNeural",
            "voice_locked_hi_in": True,
        }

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
    lehja_fixes: List[Dict[str, str]] = []
    seen_nuqta: set[tuple[str, str]] = set()
    seen_iz: set[tuple[str, str]] = set()
    seen_lehja: set[tuple[str, str]] = set()

    def _sub_iz(m: re.Match) -> str:
        orig = m.group(0)
        rep = KAVYA_IZAFAT_EXACT_MAP.get(orig, orig)
        if rep != orig and (orig, rep) not in seen_iz:
            seen_iz.add((orig, rep))
            izafat_links.append({
                "word": orig,
                "replacement": rep,
                "original": orig,
                "corrected": rep,
                "category": "izafat",
                "rule_note": "Kavya Izafat / Atf Smooth Linking",
            })
        return rep

    def _sub_nq(m: re.Match) -> str:
        orig = m.group(0)
        rep = KAVYA_NUQTA_RESTORATION_MAP.get(orig, orig)
        if rep != orig and (orig, rep) not in seen_nuqta:
            seen_nuqta.add((orig, rep))
            nuqta_fixes.append({
                "word": orig,
                "replacement": rep,
                "original": orig,
                "corrected": rep,
                "category": "nuqta",
                "rule_note": "Kavya Classic Hindi/Urdu Nuqta Restoration",
            })
        return rep

    def _sub_lehja(m: re.Match) -> str:
        orig = m.group(0)
        rep = KAVYA_HINDI_LEHJA_MAP.get(orig, orig)
        if rep != orig and (orig, rep) not in seen_lehja:
            seen_lehja.add((orig, rep))
            lehja_fixes.append({
                "word": orig,
                "replacement": rep,
                "original": orig,
                "corrected": rep,
                "category": "lehja",
                "rule_note": "Kavya Shuddh Hindi & Mushaira Lehja Fluency",
            })
        return rep

    def _sub_be(m: re.Match) -> str:
        orig = m.group(0)
        rep = KAVYA_BE_PREFIX_MAP.get(orig, orig)
        if rep != orig and (orig, rep) not in seen_lehja:
            seen_lehja.add((orig, rep))
            lehja_fixes.append({
                "word": orig,
                "replacement": rep,
                "original": orig,
                "corrected": rep,
                "category": "lehja",
                "rule_note": "Kavya Urdu Prefix Smooth Flow",
            })
        return rep

    for ln in lines_in:
        raw_ln = ln.strip()
        if not raw_ln:
            norm_lines.append("")
            continue

        # Run Stage 1-4 PoetryTalaffuzTutor first (handles Hinglish/Urdu->Devanagari, memory, 900+ lexicon)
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

        # Re-shield user memory outputs so Kavya's deterministic rules never override explicit user memory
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

        # 1. Join spaced Urdu `बे <word>` compounds (`बे हया` -> `बेहया`)
        work = _KAVYA_BE_PREFIX_RE.sub(_sub_be, work)

        # 2. Apply exact Kavya izafat & atf linking (`दर्द-ए-दिल`, `अहल-ए-दिल`, `दर्द-ओ-ग़म`, `शब-ओ-रोज़`)
        work = _KAVYA_IZAFAT_RE.sub(_sub_iz, work)

        # 3. Restore authentic Urdu/Persian nuqtas (350+ words & inflections)
        work = _KAVYA_NUQTA_RE.sub(_sub_nq, work)

        # 4. Restore Shuddh Hindi Chandrabindu, Sanskritic orthography & schwa-clean conjuncts
        work = _KAVYA_HINDI_LEHJA_RE.sub(_sub_lehja, work)

        # 5. Dynamic Persian/Urdu izafat (-ए-) & atf (-ओ-) linking after nuqta/script normalization
        if _HAS_DEVANAGARI_RE.search(work):
            work, dyn_iz = _shield_izafat_devanagari(work)
            for item in dyn_iz:
                pair = (item["original"], item["corrected"])
                if pair not in seen_iz:
                    seen_iz.add(pair)
                    izafat_links.append(item)

        # 6. Second pass of exact izafat & nuqta restoration on newly linked stems (e.g., `चशमे-नम` -> `चश्मे-नम`)
        work = _KAVYA_HINDI_LEHJA_RE.sub(_sub_lehja, work)
        work = _KAVYA_NUQTA_RE.sub(_sub_nq, work)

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
    all_corrections = nuqta_fixes + izafat_links + lehja_fixes

    return {
        "original_text": raw_text,
        "normalized_text": final_normalized,
        "spoken_text": final_normalized,
        "nuqta_fixes": nuqta_fixes,
        "izafat_links": izafat_links,
        "lehja_fixes": lehja_fixes,
        "memory_applied": memory_hits,
        "corrections": all_corrections,
        "voice_id": "veena-kavya",
        "target_script": "devanagari",
        "engine_voice": "hi-IN-SwaraNeural",
        "voice_locked_hi_in": True,
    }


# CamelCase alias mirroring spec naming cleanly
normalizeKavyaTalaffuz = normalize_kavya_talaffuz


def apply_shared_hindustani_lehja(
    text: str,
    *,
    apply_nuqta: bool = True,
    apply_hindi_lehja: bool = True,
    apply_izafat: bool = True,
) -> Tuple[str, List[Dict[str, str]]]:
    """
    Shared classical Urdu + Shuddh Hindi lehja normalizer for EVERY voice agent
    (Hindi, Urdu pre-conversion, and cloned voices):
      - Joins spaced Urdu `बे <word>` compounds (`बे हया` -> `बेहया`)
      - Restores 350+ authentic Urdu/Persian nuqtas (preventing false nuqtas on `گ` words)
      - Restores airy Shuddh Hindi Chandrabindu (`आँखें, आँसू, चाँदनी, तन्हाइयाँ`) & Sanskritic spelling
      - Links smooth Persian/Urdu izafat (`-ए-`) & atf (`-ओ-`) compounds (`अहले-दिल`, `दर्दो-ग़म`)
    """
    from backend.talaffuz_tutor import _shield_izafat_devanagari

    work = _nfc(text or "")
    if not work.strip() or not _HAS_DEVANAGARI_RE.search(work):
        return work, []

    fixes: List[Dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    def _rec(orig: str, rep: str, cat: str, note: str) -> str:
        if rep != orig and (orig, rep) not in seen:
            seen.add((orig, rep))
            fixes.append({
                "word": orig,
                "replacement": rep,
                "original": orig,
                "corrected": rep,
                "category": cat,
                "rule_note": note,
            })
        return rep

    work = _KAVYA_BE_PREFIX_RE.sub(
        lambda m: _rec(m.group(0), KAVYA_BE_PREFIX_MAP.get(m.group(0), m.group(0)), "lehja", "Urdu Prefix Flow"),
        work,
    )
    if apply_izafat:
        work = _KAVYA_IZAFAT_RE.sub(
            lambda m: _rec(m.group(0), KAVYA_IZAFAT_EXACT_MAP.get(m.group(0), m.group(0)), "izafat", "Izafat / Atf Flow"),
            work,
        )
    if apply_nuqta:
        work = _KAVYA_NUQTA_RE.sub(
            lambda m: _rec(m.group(0), KAVYA_NUQTA_RESTORATION_MAP.get(m.group(0), m.group(0)), "nuqta", "Urdu Nuqta Lehja"),
            work,
        )
    if apply_hindi_lehja:
        work = _KAVYA_HINDI_LEHJA_RE.sub(
            lambda m: _rec(m.group(0), KAVYA_HINDI_LEHJA_MAP.get(m.group(0), m.group(0)), "lehja", "Shuddh Hindi Lehja"),
            work,
        )
    if apply_izafat:
        work, dyn_iz = _shield_izafat_devanagari(work)
        for item in dyn_iz:
            pair = (item["original"], item["corrected"])
            if pair not in seen:
                seen.add(pair)
                fixes.append({
                    "word": item["original"],
                    "replacement": item["corrected"],
                    **item,
                })
    return _nfc(work), fixes

