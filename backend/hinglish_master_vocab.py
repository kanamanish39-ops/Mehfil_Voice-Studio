"""
Master Hinglish Poetic Pronunciation Lexicon for Mehfil Voice Studio & Jay
Provides an exhaustive, high-fidelity mapping of Roman/Hinglish poetry vocabulary
to authentic Devanagari with classical Urdu nuqtas, eliminating omitted words
and guaranteeing flawless acoustic delivery.
"""

import re
from typing import Dict

# Multi-word poetic compounds (Evaluated first to preserve idioms)
HINGLISH_COMPOUNDS: list[tuple[str, str]] = [
    (r'\b(?:na|naa)\s+raha\b', 'ना रहा'),
    (r'\b(?:na|naa)\s+rahe\b', 'ना रहे'),
    (r'\b(?:na|naa)\s+rahi\b', 'ना रही'),
    (r'\b(?:na|naa)\s+mila\b', 'ना मिला'),
    (r'\b(?:na|naa)\s+tha\b', 'ना था'),
    (r'\b(?:na|naa)\s+thi\b', 'ना थी'),
    (r'\bkhuli\s+kitaab\b', 'खुली किताब'),
    (r'\bkhuli\s+kitab\b', 'खुली किताब'),
    (r'\bkhula\s+aasmaan\b', 'खुला आसमान'),
    (r'\bkhule\s+aasmaan\b', 'खुले आसमान'),
    (r'\bsaath\s+(?:chhootna|chootna|chhutna|chhoote)\b', 'साथ छूटना'),
    (r'\bakele\s+rehna\b', 'अकेले रहना'),
    (r'\bakela\s+rehna\b', 'अकेला रहना'),
    (r'\bke\s+peeche\b', 'के पीछे'),
    (r'\bke\s+piche\b', 'के पीछे'),
    (r'\bke\s+paas\b', 'के पास'),
    (r'\bke\s+pas\b', 'के पास'),
    (r'\bchupke\s+chupke\b', 'चुपके चुपके'),
    (r'\bdheere\s+dheere\b', 'धीरे धीरे'),
    (r'\bapna\s+(?:zaroor|zarur)\b', 'अपना ज़रूर'),
    (r'\baaj\s+bhi\b', 'आज भी'),
    (r'\bab\s+bhi\b', 'अब भी'),
    (r'\bphir\s+bhi\b', 'फिर भी'),
    (r'\bkab\s+tak\b', 'कब तक'),
    (r'\bjab\s+tak\b', 'जब तक'),
    (r'\btab\s+tak\b', 'तब तक'),
    (r'\bdard-e-dil\b', 'दर्द-ए-दिल'),
    (r'\bdarde-dil\b', 'दर्द-ए-दिल'),
    (r'\bdil-e-(?:nadaan|nadan|naadan)\b', 'दिल-ए-नादाँ'),
    (r'\bdile-(?:nadaan|nadan|naadan)\b', 'दिल-ए-नादाँ'),
    (r'\bdard-e-jigar\b', 'दर्द-ए-जिगर'),
    (r'\bdarde-jigar\b', 'दर्द-ए-जिगर'),
    (r'\bgham-e-hayat\b', 'ग़म-ए-हयात'),
    (r'\bghame-hayat\b', 'ग़म-ए-हयात'),
    (r'\bhaal-e-dil\b', 'हाल-ए-दिल'),
    (r'\bhaale-dil\b', 'हाल-ए-दिल'),
    (r'\bhusn-e-bayan\b', 'हुस्न-ए-बयाँ'),
    (r'\bhusne-bayan\b', 'हुस्न-ए-बयाँ'),
    (r'\bya\s+ilahi\b', 'या इलाही'),
    (r'\bkya\s+hai\b', 'क्या है'),
    (r'\bkya\s+hain\b', 'क्या हैं'),
    (r'\bmehfil-e-shab\b', 'महफ़िल-ए-शब'),
    (r'\bmehfile-shab\b', 'महफ़िल-ए-शब'),
    (r'\bshab-e-gham\b', 'शब-ए-ग़म'),
    (r'\bshabe-gham\b', 'शब-ए-ग़म'),
    (r'\braaz-e-dil\b', 'राज़-ए-दिल'),
]

# Master word-level dictionary (400+ poetic & everyday terms)
MASTER_HINGLISH_VOCAB: Dict[str, str] = {
    # Crucial words explicitly reported
    'khuli': 'खुली', 'khula': 'खुला', 'khule': 'खुले', 'khulna': 'खुलना',
    'khulli': 'खुली', 'khilli': 'खिल्ली', 'khili': 'खिली', 'khilna': 'खिलना',
    'khola': 'खोला', 'khole': 'खोले', 'kholo': 'खोल', 'khol': 'खोल',

    # Core poetic nouns & adjectives
    'raaz': 'राज़', 'raaj': 'राज', 'kitaab': 'किताब', 'kitab': 'किताब',
    'kitaben': 'किताबें', 'kitabon': 'किताबों', 'muskan': 'मुस्कान', 'muskaan': 'मुस्कान',
    'muskurahat': 'मुस्कुराहट', 'muskurana': 'मुस्कुराना', 'muskura': 'मुस्कुरा',
    'dil': 'दिल', 'dilon': 'दिलों', 'dhadkan': 'धड़कन', 'jigar': 'जिगर',
    'rooh': 'रूह', 'dafan': 'दफ़न', 'dafn': 'दफ़न', 'jazbaat': 'जज़्बात',
    'jazba': 'जज़्बा', 'jazbaath': 'जज़्बात', 'shayar': 'शायर', 'shayari': 'शायरी',
    'shairi': 'शायरी', 'mehfil': 'महफ़िल', 'mushaira': 'मुशायरा', 'ishq': 'इश्क़',
    'mohabbat': 'मोहब्बत', 'muhabbat': 'मोहब्बत', 'pyaar': 'प्यार', 'pyar': 'प्यार',
    'chaahat': 'चाहत', 'chahat': 'चाहत', 'sukoon': 'सुकून', 'sukun': 'सुकून',
    'chain': 'चैन', 'aaraam': 'आराम', 'aram': 'आराम', 'khushi': 'ख़ुशी',
    'khush': 'ख़ुश', 'gham': 'ग़म', 'gam': 'ग़म', 'dard': 'दर्द',
    'aansu': 'आँसू', 'aansoo': 'आँसू', 'rona': 'रोना', 'rulaana': 'रुलाना',
    'tanha': 'तन्हा', 'tanhai': 'तन्हाई', 'tanhayi': 'तन्हाई', 'akele': 'अकेले',
    'akela': 'अकेला', 'akeli': 'अकेली', 'zindagi': 'ज़िंदगी', 'zindgi': 'ज़िंदगी',
    'jeena': 'जीना', 'maut': 'मौत', 'fana': 'फ़ना', 'marte': 'मरते',
    'khwab': 'ख़्वाब', 'khwaab': 'ख़्वाब', 'khwabon': 'ख़्वाबों', 'khayal': 'ख़याल',
    'khayaal': 'ख़याल', 'khayalon': 'ख़यालों', 'khamoshi': 'ख़ामोशी', 'khamosh': 'ख़ामोश',
    'sargoshi': 'सरगोशी', 'awaaz': 'आवाज़', 'aawaz': 'आवाज़', 'nazar': 'नज़र',
    'nazrein': 'नज़रें', 'nazron': 'नज़रों', 'nigah': 'निगाह', 'nigahein': 'निगाहें',
    'intezaar': 'इंतज़ार', 'intezar': 'इंतज़ार', 'muntazir': 'मुंतज़िर', 'sabar': 'सब्र',
    'sabr': 'सब्र', 'waqt': 'वक़्त', 'vakt': 'वक़्त', 'lamha': 'लम्हा',
    'lamhe': 'लम्हे', 'pal': 'पल', 'zamaana': 'ज़माना', 'zamana': 'ज़माना',
    'daur': 'दौर', 'saath': 'साथ', 'sath': 'साथ', 'chhootna': 'छूटना',
    'chootna': 'छूटना', 'chhod': 'छोड़', 'dastoor': 'दस्तूर', 'guroor': 'ग़ुरूर',
    'gurur': 'ग़ुरूर', 'zid': 'ज़िद', 'zidd': 'ज़िद', 'paas': 'पास',
    'pas': 'पास', 'door': 'दूर', 'faasle': 'फ़ासले', 'faasla': 'फ़ासला',
    'faisla': 'फ़ैसला', 'zaroor': 'ज़रूर', 'zarur': 'ज़रूर', 'zaroorat': 'ज़रूरत',
    'shart': 'शर्त', 'wada': 'वादा', 'vaada': 'वादा', 'qasam': 'क़सम',
    'kasam': 'क़सम', 'haq': 'हक़', 'haqeeqat': 'हक़ीक़त', 'haqiqat': 'हक़ीक़त',
    'sach': 'सच', 'jhooth': 'झूठ', 'jhoot': 'झूठ', 'fareb': 'फ़रेब',
    'dhokha': 'धोखा', 'aankhon': 'आँखों', 'aankhen': 'आँखें', 'aankh': 'आँख',
    'chehra': 'चेहरा', 'zulfein': 'ज़ुल्फ़ें', 'zulf': 'ज़ुल्फ़', 'aasmaan': 'आसमान',
    'asman': 'आसमान', 'zameen': 'ज़मीन', 'zamin': 'ज़मीन', 'chaand': 'चाँद',
    'chand': 'चाँद', 'sitare': 'सितारे', 'taare': 'तारे', 'raat': 'रात',
    'raatein': 'रातें', 'shaam': 'शाम', 'subah': 'सुबह', 'ehsaas': 'एहसास',
    'arman': 'अरमान', 'ummeed': 'उम्मीद', 'umeed': 'उम्मीद', 'bewafa': 'बेवफ़ा',
    'wafa': 'वफ़ा', 'sanam': 'सनम', 'dildaar': 'दिलदार', 'yaar': 'यार',
    'dost': 'दोस्त', 'dosti': 'दोस्ती', 'deewana': 'दीवाना', 'parwana': 'परवाना',
    'saqi': 'साक़ी', 'jaam': 'जाम', 'paimana': 'पैमाना', 'dastak': 'दस्तक',

    # Pronouns & determiners
    'main': 'मैं', 'mai': 'मैं', 'mera': 'मेरा', 'meri': 'मेरी', 'mere': 'मेरे',
    'mujhe': 'मुझे', 'mujhko': 'मुझको', 'hum': 'हम', 'hamara': 'हमारा',
    'hamari': 'हमारी', 'hamare': 'हमारे', 'humein': 'हमें', 'humko': 'हमको',
    'tum': 'तुम', 'tera': 'तेरा', 'teri': 'तेरी', 'tere': 'तेरे', 'tujhe': 'तुझे',
    'tujhko': 'तुझको', 'tumhara': 'तुम्हारा', 'tumhari': 'तुम्हारी', 'tumhare': 'तुम्हारे',
    'aap': 'आप', 'aapka': 'आपका', 'aapki': 'आपकी', 'aapke': 'आपके',
    'apna': 'अपना', 'apni': 'अपनी', 'apne': 'अपने', 'woh': 'वो', 'wo': 'वो',
    'yeh': 'ये', 'ye': 'ये', 'unka': 'उनका', 'unki': 'उनकी', 'unke': 'उनके',
    'unhein': 'उन्हें', 'unhe': 'उन्हें', 'inka': 'इनका', 'inki': 'इनकी',
    'inke': 'इनके', 'inhein': 'इन्हें', 'inhe': 'इन्हें', 'kisi': 'किसी',
    'kiska': 'किसका', 'kiski': 'किसकी', 'kiske': 'किसके', 'kisko': 'किसको',
    'kisne': 'किसने', 'koi': 'कोई', 'kuch': 'कुछ', 'kuchh': 'कुछ',

    # Common verbs & inflections
    'kehne': 'कहने', 'kahna': 'कहना', 'kaha': 'कहा', 'kahe': 'कहे', 'kaho': 'कहो',
    'sunne': 'सुनने', 'sunna': 'सुनना', 'suna': 'सुना', 'sune': 'सुने', 'suno': 'सुनो',
    'sunta': 'सुनता', 'sunti': 'सुनती', 'sunte': 'सुनते',
    'dekhne': 'देखने', 'dekhna': 'देखना', 'dekha': 'देखा', 'dekhe': 'देखे', 'dekho': 'देखो',
    'dekhta': 'देखता', 'dekhti': 'देखती', 'dekhte': 'देखते',
    'jaane': 'जाने', 'jaana': 'जाना', 'gaye': 'गए', 'gayi': 'गई', 'gaya': 'गया',
    'jaata': 'जाता', 'jaati': 'जाती', 'jaate': 'जाते', 'jao': 'जाओ',
    'jata': 'जाता', 'jati': 'जाती', 'jate': 'जाते',
    'aane': 'आने', 'aana': 'आना', 'aaye': 'आए', 'aayi': 'आई', 'aaya': 'आया',
    'aata': 'आता', 'aati': 'आती', 'aate': 'आते', 'aao': 'आओ',
    'hona': 'होना', 'hote': 'होते', 'hoti': 'होती', 'hota': 'होता',
    'hue': 'हुए', 'hui': 'हुई', 'hua': 'हुआ', 'ho': 'हो', 'hoon': 'हूँ',
    'aakhir': 'आख़िर', 'akhir': 'आख़िर', 'aakhiri': 'आख़िरी', 'akhiri': 'आख़िरी',
    'dawa': 'दवा', 'dawaa': 'दवा', 'dawayein': 'दवाएँ', 'dawaen': 'दवाएँ',
    'nadaan': 'नादाँ', 'nadan': 'नादाँ', 'naadan': 'नादाँ',
    'mushtaq': 'मुश्ताक़', 'mushtaaq': 'मुश्ताक़',
    'bezaar': 'बेज़ार', 'bezar': 'बेज़ार',
    'maajra': 'माजरा', 'majra': 'माजरा',
    'ilahi': 'इलाही', 'ilaahi': 'इलाही',
    'aashiq': 'आशिक़', 'aashik': 'आशिक़',
    'mashooq': 'माशूक़', 'mashuk': 'माशूक़',
    'shauq': 'शौक़', 'shauk': 'शौक़', 'zauq': 'ज़ौक़', 'zauk': 'ज़ौक़',
    'rukh': 'रुख़', 'rukhsaar': 'रुख़्सार', 'rukhsat': 'रुख़्सत',
    'husn': 'हुस्न', 'junoon': 'जुनून', 'junun': 'जुनून',
    'qurbat': 'क़ुर्बत', 'furqat': 'फ़ुर्क़त',
    'parwaaz': 'परवाज़', 'saaz': 'साज़', 'andaaz': 'अंदाज़', 'andaz': 'अंदाज़',
    'nawaazish': 'नवाज़िश', 'guzaarish': 'गुज़ारिश', 'guzarish': 'गुज़ारिश',
    'sitam': 'सितम', 'sitamgar': 'सितमगर',
    'kaash': 'काश', 'kash': 'काश',
    'aalam': 'आलम', 'haal': 'हाल',
    'karna': 'करना', 'karte': 'करते', 'karti': 'करती', 'karta': 'करता',
    'kiya': 'किया', 'kiye': 'किये', 'kar': 'कर', 'karo': 'करो',
    'rehna': 'रहना', 'rehte': 'रहते', 'rehti': 'रहती', 'rehta': 'रहता',
    'raha': 'रहा', 'rahe': 'रहे', 'rahi': 'रही', 'rahen': 'रहें',
    'chahie': 'चाहिए', 'chahiye': 'चाहिए', 'sakta': 'सकता', 'sakti': 'सकती',
    'sakte': 'सकते', 'saka': 'सका', 'saki': 'सकी', 'sake': 'सके',

    # Adverbs, prepositions & connectives
    'ke': 'के', 'ki': 'की', 'ka': 'का', 'ko': 'को', 'se': 'से', 'mein': 'में',
    'me': 'में', 'par': 'पर', 'pe': 'पे', 'tak': 'तक', 'ne': 'ने', 'bhi': 'भी',
    'hi': 'ही', 'to': 'तो', 'na': 'ना', 'naa': 'ना', 'nahin': 'नहीं', 'nahi': 'नहीं',
    'nhi': 'नहीं', 'mat': 'मत', 'hai': 'है', 'hain': 'हैं', 'tha': 'था',
    'thi': 'थी', 'the': 'थे', 'aur': 'और', 'ya': 'या', 'lekin': 'लेकिन',
    'magar': 'मगर', 'kyun': 'क्यों', 'kyu': 'क्यों', 'kya': 'क्या',
    'kaise': 'कैसे', 'kaisa': 'कैसा', 'kaisi': 'कैसी', 'kahan': 'कहाँ',
    'jahan': 'जहाँ', 'wahan': 'वहाँ', 'yahan': 'यहाँ', 'kab': 'कब',
    'jab': 'जब', 'tab': 'तब', 'ab': 'अब', 'sab': 'सब', 'sirf': 'सिर्फ़',
    'bas': 'बस', 'itna': 'इतना', 'itni': 'इतनी', 'itne': 'इतने', 'si': 'सी',
    'sa': 'सा', 'se': 'से', 'aaj': 'आज', 'kal': 'कल', 'phir': 'फिर', 'fir': 'फिर',
    'hamesha': 'हमेशा', 'kabhi': 'कभी', 'har': 'हर',

    # Expanded Poetic, Everyday & SMS/Hinglish Phonetic Vocabulary
    'guzarishon': 'गुज़ारिशों', 'guzaarishon': 'गुज़ारिशों', 'guzarish': 'गुज़ारिश',
    'wakt': 'वक़्त', 'haath': 'हाथ', 'hath': 'हाथ', 'kahaan': 'कहाँ',
    'yahaan': 'यहाँ', 'wahaan': 'वहाँ', 'jahaan': 'जहाँ',
    'phisal': 'फिसल', 'fisal': 'फिसल', 'toh': 'तो', 'raakh': 'राख', 'rakh': 'रख',
    'chhor': 'छोड़', 'chhodna': 'छोड़ना', 'chhoda': 'छोड़ा', 'chhode': 'छोड़े', 'chhodi': 'छोड़ी',
    'yaad': 'याद', 'yaadon': 'यादों', 'yadon': 'यादों', 'yaadein': 'यादें', 'yadein': 'यादें',
    'parchhaiyan': 'परछाइयाँ', 'parchhaaiyaan': 'परछाइयाँ', 'parchhaiyaan': 'परछाइयाँ',
    'parchhai': 'परछाई', 'parchhaai': 'परछाई',
    'jawaani': 'जवानी', 'jawani': 'जवानी', 'jawan': 'जवान', 'jawaan': 'जवान',
    'khoye': 'खोए', 'khoya': 'खोया', 'khoyi': 'खोई', 'kho': 'खो',
    'beet': 'बीत', 'beeta': 'बीता', 'beete': 'बीते', 'beeti': 'बीती',
    'jaaye': 'जाए', 'jaye': 'जाए', 'jaayein': 'जाएँ', 'jayein': 'जाएँ',
    'paaya': 'पाया', 'paya': 'पाया', 'paaye': 'पाए', 'paye': 'पाए', 'paayi': 'पाई', 'payi': 'पाई',
    'laaya': 'लाया', 'laya': 'लाया', 'laaye': 'लाए', 'laye': 'लाए',
    'zikr': 'ज़िक्र', 'zikra': 'ज़िक्र', 'zikar': 'ज़िक्र',
    'mehfilon': 'महफ़िलों', 'mahfil': 'महफ़िल', 'mahfilon': 'महफ़िलों',
    'nabz': 'नब्ज़', 'nabj': 'नब्ज',
    'samajh': 'समझ', 'samajhta': 'समझता', 'samajhti': 'समझती', 'samajhte': 'समझते',
    'samjhta': 'समझता', 'samjhti': 'समझती', 'samjhte': 'समझते',
    'samjha': 'समझा', 'samjhe': 'समझे', 'samjhi': 'समझी', 'samajhna': 'समझना',
    'wahi': 'वही', 'wohi': 'वही', 'wahin': 'वहीं', 'yahi': 'यही', 'yehi': 'यही', 'yahin': 'यहीं',
    'kahi': 'कही', 'kahin': 'कहीं',
    'taareekh': 'तारीख़', 'tareekh': 'तारीख़', 'tarikh': 'तारीख़', 'taarikh': 'तारीख़',
    'banata': 'बनाता', 'banaata': 'बनाता', 'banati': 'बनाती', 'banaati': 'बनाती',
    'banate': 'बनाते', 'banaate': 'बनाते', 'banta': 'बनता', 'banti': 'बनती', 'bante': 'बनते',
    'banana': 'बनाना', 'banaya': 'बनाया', 'banaaya': 'बनाया', 'bani': 'बनी', 'bane': 'बने',
    'sajda': 'सजदा', 'sajdaa': 'सजदा', 'sajde': 'सजदे', 'sajdon': 'सजदों',
    'karu': 'करूँ', 'karun': 'करूँ', 'karoon': 'करूँ', 'karne': 'करने', 'karen': 'करें', 'karein': 'करें',
    'rahu': 'रहूँ', 'rahun': 'रहूँ', 'rahoon': 'रहूँ', 'kahu': 'कहूँ', 'kahun': 'कहूँ', 'kahoon': 'कहूँ',
    'jau': 'जाऊँ', 'jaun': 'जाऊँ', 'jaoon': 'जाऊँ', 'aau': 'आऊँ', 'aaun': 'आऊँ', 'aaoon': 'आऊँ',
    'rabb': 'रब', 'rab': 'रब', 'khuda': 'ख़ुदा', 'khudi': 'ख़ुदी', 'khud': 'ख़ुद', 'khood': 'ख़ुद',
    'khidmat': 'ख़िदमत', 'mohtaj': 'मोहताज', 'mohtaaj': 'मोहताज', 'muhtaj': 'मोहताज',
    'dono': 'दोनों', 'donon': 'दोनों', 'teeno': 'तीनों', 'teenon': 'तीनों',
    'badal': 'बदल', 'badla': 'बदला', 'badle': 'बदले', 'badli': 'बदली', 'badalta': 'बदलता', 'badalna': 'बदलना',
    'maine': 'मैंने', 'mainey': 'मैंने', 'tumne': 'तुमने', 'humne': 'हमने',
    'usne': 'उसने', 'isne': 'इसने', 'jisne': 'जिसने', 'unhone': 'उन्होंने', 'inhone': 'इन्होंने',
    'uska': 'उसका', 'uski': 'उसकी', 'uske': 'उसके', 'usko': 'उसको', 'usse': 'उससे',
    'iska': 'इसका', 'iski': 'इसकी', 'iske': 'इसके', 'isko': 'इसको', 'isse': 'इससे',
    'jiska': 'जिसका', 'jiski': 'जिसकी', 'jiske': 'जिसके', 'jisko': 'जिसको', 'jisse': 'जिससे',
    'ehsaas': 'एहसास', 'ehsas': 'एहसास', 'ahsaas': 'एहसास',
    'andar': 'अंदर', 'baahar': 'बाहर', 'bahar': 'बाहर',
    'reh': 'रह', 'rah': 'रह', 'keh': 'कह', 'kehta': 'कहता', 'kehti': 'कहती', 'kehte': 'कहते',
    'pehla': 'पहला', 'pehli': 'पहली', 'pehle': 'पहले', 'shehar': 'शहर', 'shahar': 'शहर',
    'zehar': 'ज़हर', 'zahar': 'ज़हर', 'lehar': 'लहर', 'pehar': 'पहर', 'sehar': 'सहर',
    'reham': 'रहम', 'raham': 'रहम', 'rehmat': 'रहमत', 'behtar': 'बेहतर',
    'meharban': 'मेहरबान', 'meherbaan': 'मेहरबान',
    'khwahish': 'ख़्वाहिश', 'khwahishein': 'ख़्वाहिशें', 'khamoshiyan': 'ख़ामोशियाँ', 'tanhaiyan': 'तन्हाइयाँ',
    'raahon': 'राहों', 'saanson': 'साँसों', 'baahon': 'बाहों',
    'alfaaz': 'अल्फ़ाज़', 'alfaz': 'अल्फ़ाज़', 'lafz': 'लफ़्ज़', 'lafzon': 'लफ़्ज़ों',
    'raaton': 'रातों', 'baat': 'बात', 'baatein': 'बातें', 'baaton': 'बातों',
    'piche': 'पीछे', 'peeche': 'पीछे', 'aage': 'आगे', 'saamne': 'सामने', 'samne': 'सामने',
    'bharosa': 'भरोसा', 'tadap': 'तड़प', 'manzil': 'मंज़िल', 'safar': 'सफ़र', 'musafir': 'मुसाफ़िर',
    'roshni': 'रोशनी', 'roshani': 'रोशनी', 'andhera': 'अँधेरा', 'ujala': 'उजाला',
    'dua': 'दुआ', 'duaa': 'दुआ', 'duayein': 'दुआएँ', 'duaon': 'दुआओं',
    'qayamat': 'क़यामत', 'qayaamat': 'क़यामत', 'kayamat': 'क़यामत', 'kayaamat': 'क़यामत',
    'khata': 'ख़ता', 'saza': 'सज़ा', 'sazaa': 'सज़ा', 'sazaayein': 'सज़ाएँ', 'sazayein': 'सज़ाएँ',
    'saja': 'सजा', 'sajaa': 'सजा', 'sajaayein': 'सजाएँ', 'sajayein': 'सजाएँ',
    'raj': 'राज', 'wajah': 'वजह', 'subha': 'सुबह',
    'hm': 'हम', 'tm': 'तुम', 'nhi': 'नहीं', 'bhee': 'भी', 'ek': 'एक',
    # Pure Hindi & additional Urdu/Hinglish poetic vocabulary
    'chaandni': 'चाँदनी', 'chandni': 'चाँदनी', 'chupchaap': 'चुपचाप', 'chupchap': 'चुपचाप',
    'behti': 'बहती', 'behta': 'बहता', 'behte': 'बहते', 'behna': 'बहना',
    'nadi': 'नदी', 'mann': 'मन', 'man': 'मन', 'aangan': 'आँगन', 'angan': 'आँगन',
    'deep': 'दीप', 'diya': 'दिया', 'diye': 'दिये', 'jalaati': 'जलाती', 'jalati': 'जलाती',
    'jalaata': 'जलाता', 'jalata': 'जलाता', 'jagaati': 'जगाती', 'jagati': 'जगाती',
    'prem': 'प्रेम', 'karuna': 'करुणा', 'hriday': 'हृदय', 'surya': 'सूर्य',
    'kirnon': 'किरणों', 'kirnein': 'किरणें', 'kiran': 'किरण', 'vasudha': 'वसुधा',
    'baadal': 'बादल', 'paani': 'पानी', 'pyaas': 'प्यास', 'dharti': 'धरती', 'gagan': 'गगन',
    'sapna': 'सपना', 'sapne': 'सपने', 'sapnon': 'सपनों', 'nayan': 'नयन', 'naina': 'नैना',
    'shanti': 'शांति', 'prakash': 'प्रकाश', 'vishwas': 'विश्वास', 'geet': 'गीत', 'sangeet': 'संगीत',
    'boond': 'बूँद', 'boondein': 'बूँदें', 'boondon': 'बूँदों', 'saawan': 'सावन', 'dhoop': 'धूप',
    'chhaon': 'छाँव', 'chhaya': 'छाया', 'khushboo': 'ख़ुशबू', 'khushbu': 'ख़ुशबू',
    'lahar': 'लहर', 'lahrein': 'लहरें', 'palkein': 'पलकें', 'palkon': 'पलकों',
    'honth': 'होंठ', 'hoth': 'होठ', 'honthon': 'होंठों', 'seena': 'सीना', 'seene': 'सीने',
    'aaina': 'आईना', 'aina': 'आईना', 'aaine': 'आईने', 'aaino': 'आईनों', 'aainon': 'आईनों',
    'aks': 'अक्स', 'thehre': 'ठहरे', 'thehra': 'ठहरा', 'thehri': 'ठहरी', 'theherna': 'ठहरना',
    'rehamo': 'रहमो', 'rehmo': 'रहमो', 'karam': 'करम', 'ibaadat': 'इबादत', 'ibadat': 'इबादत',
    'inaayat': 'इनायत', 'inayat': 'इनायत', 'aarzoo': 'आरज़ू', 'arzu': 'आरज़ू',
    'guftagu': 'गुफ़्तगू', 'rubaru': 'रूबरू', 'simat': 'सिमट', 'khulte': 'खुलते',
    'khulta': 'खुलता', 'khulti': 'खुलती', 'yun': 'यूँ', 'yoon': 'यूँ', 'jaye': 'जाए',
    'puchho': 'पूछो', 'poochho': 'पूछो', 'poochha': 'पूछा', 'sunaai': 'सुनाई', 'sunai': 'सुनाई',
    'shor': 'शोर', 'ik': 'इक', 'pe': 'पे', 'jahan': 'जहाँ', 'roshan': 'रोशन',
    'muqaddar': 'मुक़द्दर', 'mukaddar': 'मुक़द्दर', 'tishnagi': 'तिश्नगी', 'kirdaar': 'किरदार',
    'kirdar': 'किरदार', 'shiddat': 'शिद्दत', 'kaaynaat': 'कायनात', 'kaynaat': 'कायनात',
    'khwaish': 'ख़्वाहिश', 'khwahishon': 'ख़्वाहिशों', 'beinteha': 'बेइंतहा',
    'duniya': 'दुनिया', 'dunia': 'दुनिया', 'judai': 'जुदाई', 'judaai': 'जुदाई',
    'bewafai': 'बेवफ़ाई', 'ruswai': 'रुसवाई', 'ruswa': 'रुसवा', 'rubaroo': 'रूबरू',
    'behad': 'बेहद', 'mukammal': 'मुकम्मल', 'adhoora': 'अधूरा', 'adhoori': 'अधूरी',
    'adhoore': 'अधूरे', 'shayad': 'शायद', 'mumkin': 'मुमकिन', 'namumkin': 'नामुमकिन',
    'bechain': 'बेचैन', 'bechaini': 'बेचैनी', 'armaano': 'अरमानों', 'armaanon': 'अरमानों',
    'alfaazon': 'अल्फ़ाज़ों', 'alfazon': 'अल्फ़ाज़ों', 'khwaabon': 'ख़्वाबों',
    # High-frequency Hinglish ghazal & story vocabulary (schwa-safe Devanagari mapping)
    'ghazal': 'ग़ज़ल', 'gazal': 'ग़ज़ल', 'dastaan': 'दास्ताँ', 'daastaan': 'दास्ताँ',
    'kahani': 'कहानी', 'qissa': 'क़िस्सा', 'kissa': 'क़िस्सा', 'afsana': 'अफ़साना', 'afsaana': 'अफ़साना',
    'haveli': 'हवेली', 'aahista': 'आहिस्ता', 'mulaqat': 'मुलाक़ात', 'mulaqaat': 'मुलाक़ात',
    'yaqeen': 'यक़ीन', 'yaqeenan': 'यक़ीनन', 'hakikat': 'हक़ीक़त', 'fursat': 'फ़ुर्सत',
    'khushiyaan': 'ख़ुशियाँ', 'asman': 'आसमान', 'kaarwaan': 'कारवाँ', 'zubaan': 'ज़ुबान',
    'zakhm': 'ज़ख़्म', 'zakhmon': 'ज़ख़्मों', 'nazm': 'नज़्म', 'bazm': 'बज़्म', 'sadaa': 'सदा',
    'sukhan': 'सुख़न', 'rehbar': 'रेहबर', 'rahbar': 'रहबर', 'rahmat': 'रहमत',
    'mahboob': 'महबूब', 'mehmaan': 'मेहमान', 'mehman': 'मेहमान', 'mahtab': 'महताब',
    'mahsoos': 'मेहसूस', 'tahzeeb': 'तहज़ीब', 'tahrir': 'तहरीर', 'ulfat': 'उल्फ़त',
    'qismat': 'क़िस्मत', 'kismet': 'क़िस्मत', 'qadam': 'क़दम', 'kadam': 'क़दम',
    'qarz': 'क़र्ज़', 'marz': 'मर्ज़', 'nigaah': 'निगाह', 'maikhana': 'मैख़ाना',
    'beqarar': 'बेक़रार', 'bekarar': 'बेक़रार', 'wajood': 'वजूद', 'arzi': 'अर्ज़ी',
    'tamanna': 'तमन्ना', 'armaan': 'अरमान', 'aashiqui': 'आशिक़ी', 'deewangi': 'दीवानगी',
    'shama': 'शमा', 'chiraag': 'चिराग़', 'sannata': 'सन्नाटा', 'aahat': 'आहट',
    'khauf': 'ख़ौफ़', 'khaufnak': 'ख़ौफ़नाक', 'tafteesh': 'तफ़्तीश', 'raazdaar': 'राज़दार',
    'humraaz': 'हमराज़', 'humdard': 'हमदर्द', 'humsafar': 'हमसफ़र', 'hamrahi': 'हमराही',
    'manzilein': 'मंज़िलें', 'kashish': 'कशिश', 'kashmakash': 'कशमकश', 'izhaar': 'इज़हार',
    'iqraar': 'इक़रार', 'inkaar': 'इंकार', 'alvida': 'अलविदा', 'masoom': 'मासूम',
    'majboor': 'मजबूर', 'maghroor': 'मग़रूर', 'mashhoor': 'मशहूर', 'mehroom': 'मेहरूम',
    'ghafil': 'ग़ाफ़िल', 'ghazab': 'ग़ज़ब', 'dilbar': 'दिलबर', 'dilruba': 'दिलरुबा',
    'dilkash': 'दिलकश', 'dilnawaz': 'दिलनवाज़', 'bekhudi': 'बेख़ुदी', 'betabi': 'बेताबी',
    'barsaat': 'बरसात', 'sawan': 'सावन', 'darya': 'दरिया', 'sahil': 'साहिल',
    'mauj': 'मौज', 'toofan': 'तूफ़ान', 'khizaan': 'ख़िज़ाँ', 'gulshan': 'गुलशन',
    'chaman': 'चमन', 'shabnam': 'शबनम', 'sehra': 'सहरा', 'parbat': 'परबत',
    'dehleez': 'देहलीज़', 'jharokha': 'झरोखा', 'sandook': 'संदूक', 'kagaz': 'काग़ज़',
    'kalam': 'क़लम', 'syahi': 'स्याही', 'panna': 'पन्ना', 'riwayat': 'रिवायत',
    'shikayat': 'शिकायत', 'qadar': 'क़द्र', 'taqdeer': 'तक़दीर', 'tasveer': 'तस्वीर',
    'taabeer': 'ताबीर', 'taseer': 'तासीर', 'shukriya': 'शुक्रिया', 'beparwah': 'बेपरवाह',
    'khubsurat': 'ख़ूबसूरत', 'naazuk': 'नाज़ुक', 'shokhi': 'शोख़ी', 'nazakat': 'नज़ाकत',
    'shararat': 'शरारत', 'shahadat': 'शहादत', 'hava': 'हवा', 'hawayein': 'हवाएँ',
    'fizaa': 'फ़िज़ा', 'nagma': 'नग़मा', 'ghatayein': 'घटाएँ',
    'ankahi': 'अनकही', 'ankahee': 'अनकही', 'ankaha': 'अनकहा', 'ansuni': 'अनसुनी', 'ansunee': 'अनसुनी',
    'andekhi': 'अनदेखी', 'anmol': 'अनमोल', 'anjaan': 'अनजान',
    'duaaein': 'दुआएँ', 'duaein': 'दुआएँ', 'duayein': 'दुआएँ',
    'hawaaein': 'हवाएँ', 'hawaein': 'हवाएँ',
    'fizaayein': 'फ़िज़ाएँ', 'fizaein': 'फ़िज़ाएँ', 'fizayein': 'फ़िज़ाएँ',
    'wafaayein': 'वफ़ाएँ', 'wafaein': 'वफ़ाएँ', 'wafayein': 'वफ़ाएँ',
    'adaayein': 'अदाएँ', 'adaein': 'अदाएँ', 'adayein': 'अदाएँ',
    'sadaayein': 'सदाएँ', 'sadaein': 'सदाएँ', 'sadayein': 'सदाएँ',
    'jafaayein': 'जफ़ाएँ', 'jafaein': 'जफ़ाएँ', 'jafayein': 'जफ़ाएँ',
    'khwaahishein': 'ख़्वाहिशें', 'khwahishein': 'ख़्वाहिशें',
    'khazana': 'ख़ज़ाना', 'khazaana': 'ख़ज़ाना',
    'taqat': 'ताक़त', 'taaqat': 'ताक़त',
    'ibaadat': 'इबादत', 'ibadat': 'इबादत',
    'hasrat': 'हसरत', 'galti': 'ग़लती', 'galati': 'ग़लती', 'ghalti': 'ग़लती',
    'qayamat': 'क़यामत', 'qayaamat': 'क़यामत', 'kayamat': 'क़यामत', 'kayaamat': 'क़यामत',
    'saza': 'सज़ा', 'sazaa': 'सज़ा', 'sazaayein': 'सज़ाएँ', 'sazayein': 'सज़ाएँ',
    'saja': 'सजा', 'sajaa': 'सजा', 'sajaayein': 'सजाएँ', 'sajayein': 'सजाएँ',
}

# Phonetic digraph transliteration table for unlisted Latin tokens
DIGRAPHS: list[tuple[str, str]] = [
    ('chhh', 'छ'), ('chh', 'छ'), ('kh', 'ख'), ('gh', 'ग़'),
    ('bh', 'भ'), ('dh', 'ध'), ('th', 'थ'), ('jh', 'झ'),
    ('sh', 'श'), ('ph', 'फ'), ('zh', 'ज़'), ('ch', 'च'),
    ('ee', 'ी'), ('oo', 'ू'), ('uu', 'ू'), ('aa', 'ा'),
    ('ai', 'ै'), ('au', 'ौ'), ('ou', 'ौ'), ('ei', 'े'), ('ie', 'ी'),
]

CONSONANTS: Dict[str, str] = {
    'k': 'क', 'g': 'ग', 'c': 'क', 'j': 'ज', 't': 'त',
    'd': 'द', 'n': 'न', 'p': 'प', 'f': 'फ़', 'b': 'ब',
    'm': 'म', 'y': 'य', 'r': 'र', 'l': 'ल', 'v': 'व',
    'w': 'व', 's': 'स', 'h': 'ह', 'z': 'ज़', 'q': 'क़',
    'x': 'क्स'
}

VOWELS_INITIAL: Dict[str, str] = {
    'a': 'अ', 'i': 'इ', 'u': 'उ', 'e': 'ए', 'o': 'ओ'
}

VOWELS_MATRA: Dict[str, str] = {
    'i': 'ि', 'u': 'ु', 'e': 'े', 'o': 'ो'
}

_INITIAL_VOWEL_DIGRAPHS: tuple[tuple[str, str], ...] = (
    ('aa', 'आ'), ('ee', 'ई'), ('ie', 'ई'), ('oo', 'ऊ'), ('uu', 'ऊ'),
    ('ai', 'ऐ'), ('au', 'औ'), ('ou', 'औ'), ('ei', 'ए'),
)

# Common Hindi inflection suffixes for stem lookup and clean ending transliteration
_HINGLISH_SUFFIX_RULES: tuple[tuple[tuple[str, ...], str, int], ...] = (
    (('aiyaan', 'aaiyan', 'aiyan'), 'ाइयाँ', 5),
    (('iyaan', 'iyan'), 'ियाँ', 5),
    (('ein',), 'ें', 4),
)


def _lookup_vocab_stem(stem: str) -> str:
    """Finds stem or <stem>+a in MASTER_HINGLISH_VOCAB and strips final 'ा' if inflected."""
    if not stem:
        return ""
    if stem in MASTER_HINGLISH_VOCAB:
        base = MASTER_HINGLISH_VOCAB[stem]
        return base[:-1] if base.endswith('ा') else base
    if (stem + 'a') in MASTER_HINGLISH_VOCAB:
        base = MASTER_HINGLISH_VOCAB[stem + 'a']
        return base[:-1] if base.endswith('ा') else base
    return ""


def _transliterate_core(w: str) -> str:
    """Schwa-aware phonetic transliterator for unlisted Hinglish stems/words."""
    if not w:
        return ""
    if w in MASTER_HINGLISH_VOCAB:
        return MASTER_HINGLISH_VOCAB[w]

    i = 0
    res: list[str] = []
    n = len(w)

    while i < n:
        # Word-initial vowels (standalone forms, never matras)
        if i == 0:
            init_hit = False
            for vd, vrep in _INITIAL_VOWEL_DIGRAPHS:
                if w.startswith(vd):
                    res.append(vrep)
                    i += len(vd)
                    init_hit = True
                    break
            if init_hit:
                continue
            if w[0] in VOWELS_INITIAL:
                res.append(VOWELS_INITIAL[w[0]])
                i += 1
                continue

        # Consonant & vowel digraphs longest-first
        matched = False
        for dg, rep in DIGRAPHS:
            if w[i:i + len(dg)] == dg:
                res.append(rep)
                i += len(dg)
                matched = True
                break
        if matched:
            continue

        ch = w[i]

        # Word-final -Cr conjunct cluster (e.g. zikr -> ज़िक्र, sabr -> सब्र, qabr -> क़ब्र, umr -> उम्र)
        if i == n - 2 and w[i + 1] == 'r' and ch in 'kbdfgptms' and (i == 0 or w[i - 1] in 'aeiou'):
            res.append(CONSONANTS[ch] + '्र')
            i += 2
            continue

        # Collapse word-final geminate consonant (e.g. rabb -> रब, zidd -> ज़िद)
        if i == n - 2 and ch == w[i + 1] and ch in CONSONANTS:
            res.append(CONSONANTS[ch])
            i += 2
            continue

        # Nasal anusvara for vowel + n + consonant clusters (e.g. andar -> अंदर, band -> बंद, rang -> रंग)
        if ch == 'n' and 0 < i < n - 1 and w[i - 1] in 'aeiou' and w[i + 1] in 'dgkbpjzc':
            res.append('ं')
            i += 1
            continue

        if ch == 'a':
            # Final '-a' is long 'ा'; hiatus '-ua'/'-ia' is 'आ'; medial single 'a' is inherent schwa (empty)
            if i == n - 1:
                res.append('ा')
            elif w[i - 1] in 'aeiou':
                res.append('आ')
        elif ch == 'i':
            if i > 0 and w[i - 1] in 'aeiou':
                res.append('ई' if i == n - 1 else 'इ')
            else:
                res.append('ी' if i == n - 1 else VOWELS_MATRA['i'])
        elif ch == 'u':
            if i > 0 and w[i - 1] in 'aeiou':
                res.append('ऊ' if i == n - 1 else 'उ')
            else:
                res.append(VOWELS_MATRA['u'])
        elif ch == 'e':
            if i > 0 and w[i - 1] in 'aeiou':
                res.append('ए')
            else:
                res.append(VOWELS_MATRA['e'])
        elif ch == 'o':
            if i > 0 and w[i - 1] in 'aeiou':
                res.append('ओ')
            else:
                res.append(VOWELS_MATRA['o'])
        elif ch in CONSONANTS:
            res.append(CONSONANTS[ch])
        else:
            res.append(ch)
        i += 1

    out = "".join(res)
    out = re.sub(r'ा+', 'ा', out)
    out = re.sub(r'ी+', 'ी', out)
    out = re.sub(r'ू+', 'ू', out)
    return out


def phonetic_transliterate_word(word: str) -> str:
    """
    Deterministically transliterates any unlisted Latin Hinglish word into clean Devanagari.
    Applies vocabulary stem+suffix matching and schwa-aware phonetics so zero Latin remains.
    """
    w = word.lower().strip()
    if not w:
        return ""

    if w in MASTER_HINGLISH_VOCAB:
        return MASTER_HINGLISH_VOCAB[w]

    # Suffix-aware stem lookup for feminine plurals (-aiyan/-iyan) and oblique (-ein / vowel+aein)
    for suffixes, dev_suffix, min_len in _HINGLISH_SUFFIX_RULES:
        for sfx in suffixes:
            if len(w) > min_len and w.endswith(sfx):
                stem = w[:-len(sfx)]
                vocab_stem = _lookup_vocab_stem(stem)
                base = vocab_stem if vocab_stem else _transliterate_core(stem)
                if dev_suffix == 'ें' and base.endswith(('आ', 'ा', 'इ', 'ई', 'उ', 'ऊ', 'ए', 'ओ')):
                    return base + 'एँ'
                if dev_suffix == 'ें' and len(stem) > 2 and stem.endswith(('ay', 'aa')):
                    alt_stem = stem[:-2] if stem.endswith('aa') else stem[:-1]
                    alt_base = MASTER_HINGLISH_VOCAB.get(alt_stem) or _transliterate_core(alt_stem)
                    if alt_base.endswith(('आ', 'ा', 'इ', 'ई', 'उ', 'ऊ', 'ए', 'ओ')):
                        return alt_base + 'एँ'
                return base + dev_suffix

    # Oblique plural '-on' (excluding '-oon' words like sukoon/junoon and English '-tion/-sion')
    if (
        len(w) > 3
        and w.endswith('on')
        and not w.endswith(('oon', 'tion', 'sion'))
        and w[-3] not in 'aeiou'
    ):
        stem = w[:-2]
        vocab_stem = _lookup_vocab_stem(stem)
        if vocab_stem:
            return vocab_stem + 'ों'
        return _transliterate_core(stem) + 'ों'

    return _transliterate_core(w)


def convert_hinglish_to_devanagari(text: str) -> str:
    """
    Converts full Hinglish text into authentic Devanagari poetry.
    1. Replaces compound poetic idioms.
    2. Replaces whole-word matches against MASTER_HINGLISH_VOCAB.
    3. Transliterates any remaining Latin words phonetically.
    Guarantees 100% Devanagari output with zero dropped words.
    """
    if not text:
        return text

    processed = text

    # Step 1: Compound idioms
    for pattern, replacement in HINGLISH_COMPOUNDS:
        processed = re.sub(pattern, replacement, processed, flags=re.IGNORECASE)

    # Step 2: Whole-word vocabulary substitutions
    def vocab_replacer(match: re.Match) -> str:
        token = match.group(0)
        low = token.lower()
        if low in MASTER_HINGLISH_VOCAB:
            return MASTER_HINGLISH_VOCAB[low]
        # Step 3: Phonetic fallback for unlisted words
        return phonetic_transliterate_word(low)

    processed = re.sub(r'\b[a-zA-Z]+\b', vocab_replacer, processed)

    return processed
