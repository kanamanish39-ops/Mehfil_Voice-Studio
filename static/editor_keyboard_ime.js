/* ==========================================================================
   Mehfil Voice Studio — Unified Script Switcher, Hindi/Urdu Virtual Keyboard,
   Cross-Sync Spelling Lexicon ({hinglish, hindi, urdu}) & Cursor Predictions
   ========================================================================== */
(function () {
  "use strict";

  const LEXICON_STORAGE_KEY = "mehfil_cross_sync_lexicon_v1";
  const LEXICON_MIGRATED_KEY = "mehfil_cross_sync_lexicon_v1_clean3";
  const REWRITE_TOGGLE_KEY = "mehfil_rewrite_bar_open_v1";
  const $ = (id) => document.getElementById(id);
  const memoryStorageFallback = new Map();

  function safeStorageGet(key) {
    try {
      const st = window.localStorage;
      if (st && typeof st.getItem === "function") {
        const val = st.getItem(key);
        if (val !== null) return val;
      }
    } catch {}
    return memoryStorageFallback.has(key) ? memoryStorageFallback.get(key) : null;
  }

  function safeStorageSet(key, val) {
    const strVal = String(val ?? "");
    memoryStorageFallback.set(key, strVal);
    try {
      const st = window.localStorage;
      if (st && typeof st.setItem === "function") {
        st.setItem(key, strVal);
        return true;
      }
    } catch {}
    return false;
  }

  // Curated 50-word Poetic Pronunciation & Cross-Sync Lexicon
  // Categories: nuqta (p01-p20), schwa (p21-p34), izafat (p35-p44), vowel_flow (p45-p50)
  const CURATED_POETIC_LEXICON = [
    { id: "p01", category: "nuqta", hinglish: "waqt", hindi: "वक्त", urdu: "وقت", spokenHindi: "वक़्त", aliases: ["vakt"] },
    { id: "p02", category: "nuqta", hinglish: "khamoshi", hindi: "खामोशी", urdu: "خاموشی", spokenHindi: "ख़ामोशी", aliases: ["khaamoshi"] },
    { id: "p03", category: "nuqta", hinglish: "intezaar", hindi: "इंतजार", urdu: "انتظار", spokenHindi: "इंतज़ार", aliases: ["intezar", "intizar", "intazaar"] },
    { id: "p04", category: "nuqta", hinglish: "zindagi", hindi: "जिंदगी", urdu: "زندگی", spokenHindi: "ज़िंदगी", aliases: ["jindagi", "zindgi"] },
    { id: "p05", category: "nuqta", hinglish: "gham", hindi: "गम", urdu: "غم", spokenHindi: "ग़म", aliases: ["gam"] },
    { id: "p06", category: "nuqta", hinglish: "zikr", hindi: "जिक्र", urdu: "ذکر", spokenHindi: "ज़िक्र", aliases: ["jikr"] },
    { id: "p07", category: "nuqta", hinglish: "khwaab", hindi: "ख्वाब", urdu: "خواب", spokenHindi: "ख़्वाब", aliases: ["khwab", "khaab"] },
    { id: "p08", category: "nuqta", hinglish: "nazm", hindi: "नज्म", urdu: "نظم", spokenHindi: "नज़्म", aliases: ["najm"] },
    { id: "p09", category: "nuqta", hinglish: "ghazal", hindi: "गजल", urdu: "غزل", spokenHindi: "ग़ज़ल", aliases: ["gajal", "gazal"] },
    { id: "p10", category: "nuqta", hinglish: "ishq", hindi: "इश्क", urdu: "عشق", spokenHindi: "इश्क़", aliases: ["ishk"] },
    { id: "p11", category: "nuqta", hinglish: "lafz", hindi: "लफ्ज", urdu: "لفظ", spokenHindi: "लफ़्ज़", aliases: ["lafj", "laphz"] },
    { id: "p12", category: "nuqta", hinglish: "mehfil", hindi: "महफिल", urdu: "محفل", spokenHindi: "महफ़िल", aliases: ["mahfil"] },
    { id: "p13", category: "nuqta", hinglish: "qareeb", hindi: "करीब", urdu: "قریب", spokenHindi: "क़रीब", aliases: ["kareeb", "qarib"] },
    { id: "p14", category: "nuqta", hinglish: "khuda", hindi: "खुदा", urdu: "خدا", spokenHindi: "ख़ुदा", aliases: ["khudaa"] },
    { id: "p15", category: "nuqta", hinglish: "guzaarish", hindi: "गुजारिश", urdu: "گزارش", spokenHindi: "गुज़ारिश", aliases: ["guzarish", "gujarish"] },
    { id: "p16", category: "nuqta", hinglish: "faqat", hindi: "फकत", urdu: "فقط", spokenHindi: "फ़क़त", aliases: ["fakat"] },
    { id: "p17", category: "nuqta", hinglish: "aashiq", hindi: "आशिक", urdu: "عاشق", spokenHindi: "आशिक़", aliases: ["ashik", "ashiq"] },
    { id: "p18", category: "nuqta", hinglish: "shakhs", hindi: "शख्स", urdu: "شخص", spokenHindi: "शख़्स", aliases: ["shaks"] },
    { id: "p19", category: "nuqta", hinglish: "zakhm", hindi: "जख्म", urdu: "زخم", spokenHindi: "ज़ख़्म", aliases: ["jakhm", "zakhma"] },
    { id: "p20", category: "nuqta", hinglish: "zaroorat", hindi: "जरूरत", urdu: "ضرورت", spokenHindi: "ज़रूरत", aliases: ["jaroorat", "zarurat"] },

    { id: "p21", category: "schwa", hinglish: "rachna", hindi: "रचना", urdu: "رچنا", spokenHindi: "रच्ना" },
    { id: "p22", category: "schwa", hinglish: "apna", hindi: "अपना", urdu: "اپنا", spokenHindi: "अप्ना" },
    { id: "p23", category: "schwa", hinglish: "sapna", hindi: "सपना", urdu: "سپنا", spokenHindi: "सप्ना" },
    { id: "p24", category: "schwa", hinglish: "dhadkan", hindi: "धड़कन", urdu: "دھڑکن", spokenHindi: "धड़्कन" },
    { id: "p25", category: "schwa", hinglish: "dhadkanein", hindi: "धड़कनें", urdu: "دھڑکنیں", spokenHindi: "धड़्कनें", aliases: ["dhadkanen", "dhadkane"] },
    { id: "p26", category: "schwa", hinglish: "samjha", hindi: "समझा", urdu: "سمجھا", spokenHindi: "सम्झा" },
    { id: "p27", category: "schwa", hinglish: "uljhan", hindi: "उलझन", urdu: "الجھن", spokenHindi: "उल्झन" },
    { id: "p28", category: "schwa", hinglish: "chamkila", hindi: "चमकीला", urdu: "چمکیلا", spokenHindi: "चम्कीला", aliases: ["chamkeela"] },
    { id: "p29", category: "schwa", hinglish: "laptein", hindi: "लपटें", urdu: "لپٹیں", spokenHindi: "लप्टें", aliases: ["lapten", "lapte"] },
    { id: "p30", category: "schwa", hinglish: "mazboot", hindi: "मजबूत", urdu: "مضبوط", spokenHindi: "मज़्बूत", aliases: ["majboot", "mazbut"] },
    { id: "p31", category: "schwa", hinglish: "samjhauta", hindi: "समझौता", urdu: "سمجھوتہ", spokenHindi: "सम्झौता" },
    { id: "p32", category: "schwa", hinglish: "tadapna", hindi: "तड़पना", urdu: "تڑپنا", spokenHindi: "तड़प्ना" },
    { id: "p33", category: "schwa", hinglish: "bhatakna", hindi: "भटकना", urdu: "بھٹکنا", spokenHindi: "भटक्ना" },
    { id: "p34", category: "schwa", hinglish: "nikalna", hindi: "निकलना", urdu: "نکلنا", spokenHindi: "निकल्ना" },

    { id: "p35", category: "izafat", hinglish: "dard-e-dil", hindi: "दर्द-ए-दिल", urdu: "دردِ دل", spokenHindi: "दर्दे दिल", aliases: ["darde-dil"] },
    { id: "p36", category: "izafat", hinglish: "shab-e-gham", hindi: "शब-ए-ग़म", urdu: "شبِ غم", spokenHindi: "शबे ग़म", aliases: ["shabe-gham", "shab-e-gam"] },
    { id: "p37", category: "izafat", hinglish: "dil-e-naadaan", hindi: "दिल-ए-नादाँ", urdu: "دلِ ناداں", spokenHindi: "दिले नादाँ", aliases: ["dil-e-nadaan", "dile-nadaan", "दिल-ए-नादान"] },
    { id: "p38", category: "izafat", hinglish: "haal-e-dil", hindi: "हाल-ए-दिल", urdu: "حالِ دل", spokenHindi: "हाले दिल", aliases: ["hal-e-dil", "haale-dil"] },
    { id: "p39", category: "izafat", hinglish: "gham-e-duniya", hindi: "ग़म-ए-दुनिया", urdu: "غمِ دنیا", spokenHindi: "ग़मे दुनिया", aliases: ["gam-e-duniya", "ghame-duniya"] },
    { id: "p40", category: "izafat", hinglish: "safar-e-zindagi", hindi: "सफ़र-ए-ज़िंदगी", urdu: "سفرِ زندگی", spokenHindi: "सफ़रे ज़िंदगी", aliases: ["safare-zindagi"] },
    { id: "p41", category: "izafat", hinglish: "ishq-e-haqeeqi", hindi: "इश्क़-ए-हक़ीक़ी", urdu: "عشقِ حقیقی", spokenHindi: "इश्क़े हक़ीक़ी", aliases: ["ishq-e-haqiqi"] },
    { id: "p42", category: "izafat", hinglish: "yaad-e-maazi", hindi: "याद-ए-माज़ी", urdu: "یادِ ماضی", spokenHindi: "यादे माज़ी", aliases: ["yaad-e-mazi", "yad-e-mazi"] },
    { id: "p43", category: "izafat", hinglish: "teh-e-dil", hindi: "तह-ए-दिल", urdu: "تہِ دل", spokenHindi: "तहे दिल", aliases: ["tahe-dil", "tah-e-dil"] },
    { id: "p44", category: "izafat", hinglish: "sukoon-e-qalb", hindi: "सुकून-ए-क़ल्ब", urdu: "سکونِ قلب", spokenHindi: "सुकूने क़ल्ब", aliases: ["sukun-e-qalb", "sukoon-e-kalb"] },

    { id: "p45", category: "vowel_flow", hinglish: "mohabbat", hindi: "मोहब्बत", urdu: "محبت", spokenHindi: "मुहब्बत", aliases: ["muhabbat"] },
    { id: "p46", category: "vowel_flow", hinglish: "bahut", hindi: "बहुत", urdu: "بہت", spokenHindi: "बहोत", aliases: ["bahot"] },
    { id: "p47", category: "vowel_flow", hinglish: "aaina", hindi: "आइना", urdu: "آئینہ", spokenHindi: "आईना", aliases: ["aina", "aayina", "आएना"] },
    { id: "p48", category: "vowel_flow", hinglish: "hansna", hindi: "हंसना", urdu: "ہنسنا", spokenHindi: "हँस्ना", aliases: ["hasna"] },
    { id: "p49", category: "vowel_flow", hinglish: "aankhein", hindi: "आंखें", urdu: "آنکھیں", spokenHindi: "आँखें", aliases: ["aankhen", "ankhein"] },
    { id: "p50", category: "vowel_flow", hinglish: "raushni", hindi: "रोशनी", urdu: "روشنی", spokenHindi: "रौश्नी", aliases: ["roshni", "roshani"] },
  ];

  // Additional baseline poetic triplets merged after CURATED_POETIC_LEXICON
  const EXTRA_SEED_TRIPLETS = [
    { hinglish: "wafa", hindi: "वफ़ा", urdu: "وفا" },
    { hinglish: "khud", hindi: "ख़ुद", urdu: "خود" },
    { hinglish: "khaas", hindi: "ख़ास", urdu: "خاص" },
    { hinglish: "aaine", hindi: "आइने", urdu: "آئینے" },
    { hinglish: "chhupna", hindi: "छुपना", urdu: "چھپنا" },
    { hinglish: "chhupi", hindi: "छुपी", urdu: "چھپی" },
    { hinglish: "dard", hindi: "दर्द", urdu: "درد" },
    { hinglish: "raaz", hindi: "राज़", urdu: "راز" },
    { hinglish: "nazar", hindi: "नज़र", urdu: "نظر" },
    { hinglish: "sukoon", hindi: "सुकून", urdu: "سکون" },
    { hinglish: "yaad", hindi: "याद", urdu: "یاد" },
    { hinglish: "dil", hindi: "दिल", urdu: "دل" },
    { hinglish: "raat", hindi: "रात", urdu: "رات" },
    { hinglish: "shab", hindi: "शब", urdu: "شب" },
    { hinglish: "husn", hindi: "हुस्न", urdu: "حسن" },
    { hinglish: "alfaaz", hindi: "अल्फ़ाज़", urdu: "الفاظ" },
    { hinglish: "fursat", hindi: "फ़ुर्सत", urdu: "فرصت" },
    { hinglish: "zaroor", hindi: "ज़रूर", urdu: "ضرور" },
    { hinglish: "dastoor", hindi: "दस्तूर", urdu: "دستور" },
    { hinglish: "ghuroor", hindi: "ग़ुरूर", urdu: "غرور" },
    { hinglish: "zidd", hindi: "ज़िद्द", urdu: "ضد" },
    { hinglish: "jigar", hindi: "जिगर", urdu: "جگر" },
    { hinglish: "tanhai", hindi: "तन्हाई", urdu: "تنہائی" },
    { hinglish: "taareekh", hindi: "तारीख़", urdu: "تاریخ" },
    { hinglish: "khidmat", hindi: "ख़िदमत", urdu: "خدمت" },
    { hinglish: "nabz", hindi: "नब्ज़", urdu: "نبض" },
    { hinglish: "mohtaaj", hindi: "मोहताज", urdu: "محتاج" },
    { hinglish: "ehsaas", hindi: "एहसास", urdu: "احساس" },
    { hinglish: "saji", hindi: "सजी", urdu: "سجی" },
    { hinglish: "hausla", hindi: "हौसला", urdu: "حوصلہ" },
    { hinglish: "meri", hindi: "मेरी", urdu: "میری" },
    { hinglish: "mera", hindi: "मेरा", urdu: "میرا" },
    { hinglish: "mere", hindi: "मेरे", urdu: "میرے" },
    { hinglish: "teri", hindi: "तेरी", urdu: "تیری" },
    { hinglish: "tera", hindi: "तेरा", urdu: "تیرا" },
    { hinglish: "tere", hindi: "तेरे", urdu: "تیرے" },
    { hinglish: "apni", hindi: "अपनी", urdu: "اپنی" },
    { hinglish: "apne", hindi: "अपने", urdu: "اپنے" },
    { hinglish: "mori", hindi: "मोरी", urdu: "موری" },
    { hinglish: "lamha", hindi: "लम्हा", urdu: "لمحہ" },
    { hinglish: "pal", hindi: "पल", urdu: "پل" },
    { hinglish: "daur", hindi: "दौर", urdu: "دور" },
    { hinglish: "samay", hindi: "समय", urdu: "سمے" },
    { hinglish: "zamaana", hindi: "ज़माना", urdu: "زمانہ" },
    { hinglish: "chaand", hindi: "चाँद", urdu: "چاند" },
    { hinglish: "baarish", hindi: "बारिश", urdu: "بارش" },
    { hinglish: "safar", hindi: "सफ़र", urdu: "سفر" },
    { hinglish: "kahaani", hindi: "कहानी", urdu: "کہانی" },
    { hinglish: "duniya", hindi: "दुनिया", urdu: "دنیا" },
    { hinglish: "aawaz", hindi: "आवाज़", urdu: "آواز" },
    { hinglish: "qalb", hindi: "क़ल्ब", urdu: "قلب" },
    { hinglish: "rooh", hindi: "रूह", urdu: "روح" },
    { hinglish: "ashk", hindi: "अश्क", urdu: "اشک" },
    { hinglish: "nigaah", hindi: "निगाह", urdu: "نگاہ" },
    { hinglish: "palkein", hindi: "पलकें", urdu: "پلکیں" },
    { hinglish: "armaan", hindi: "अरमान", urdu: "ارمان" },
    { hinglish: "aarzoo", hindi: "आरज़ू", urdu: "آرزو" },
    { hinglish: "sannata", hindi: "सन्नाटा", urdu: "سناٹا" },
    { hinglish: "sukoot", hindi: "सुकूत", urdu: "سکوت" },
    { hinglish: "chuppi", hindi: "चुप्पी", urdu: "چپی" },
    { hinglish: "ranj", hindi: "रंज", urdu: "رنج" },
    { hinglish: "malaal", hindi: "मलाल", urdu: "ملال" },
    { hinglish: "udaasi", hindi: "उदासी", urdu: "اداسی" },
    { hinglish: "khayaal", hindi: "ख़याल", urdu: "خیال" },
    { hinglish: "tasavvur", hindi: "तसव्वुर", urdu: "تصور" },
    { hinglish: "ulfat", hindi: "उल्फ़त", urdu: "الفت" },
    { hinglish: "chahat", hindi: "चाहत", urdu: "چاہت" },
    { hinglish: "pyaar", hindi: "प्यार", urdu: "پیار" },
    { hinglish: "junoon", hindi: "जुनून", urdu: "جنون" },
    { hinglish: "hayaat", hindi: "हयात", urdu: "حیات" },
    { hinglish: "umr", hindi: "उम्र", urdu: "عمر" },
    { hinglish: "tadap", hindi: "तड़प", urdu: "تڑپ" },
    { hinglish: "justaju", hindi: "जुस्तजू", urdu: "جستجو" },
    { hinglish: "shaam", hindi: "शाम", urdu: "شام" },
    { hinglish: "subah", hindi: "सुबह", urdu: "صبح" },
    { hinglish: "raina", hindi: "रैना", urdu: "رینا" },
    { hinglish: "andhera", hindi: "अंधेरा", urdu: "اندھیرا" },
  ];

  // Rich same-script poetic cadence, spelling, phonetic & synonym families (6-10+ options per word)
  const POETIC_CADENCE_FAMILIES = [
    {
      keys: ["meri", "meree", "मेरी", "میری"],
      hinglish: [
        { text: "mere", tag: "Inflection", spoken: "मेरे" },
        { text: "mera", tag: "Inflection", spoken: "मेरा" },
        { text: "apni", tag: "Poetic", spoken: "अपनी" },
        { text: "hamari", tag: "Mehfil", spoken: "हमारी" },
        { text: "mori", tag: "Classic", spoken: "मोरी" },
        { text: "teri", tag: "Contrast", spoken: "तेरी" },
      ],
      hindi: [
        { text: "मेरे", tag: "Inflection", spoken: "मेरे" },
        { text: "मेरा", tag: "Inflection", spoken: "मेरा" },
        { text: "अपनी", tag: "Poetic", spoken: "अपनी" },
        { text: "हमारी", tag: "Mehfil", spoken: "हमारी" },
        { text: "मोरी", tag: "Classic", spoken: "मोरी" },
        { text: "तेरी", tag: "Contrast", spoken: "तेरी" },
      ],
      urdu: [
        { text: "میرے", tag: "Inflection", spoken: "मेरे" },
        { text: "میرا", tag: "Inflection", spoken: "मेरा" },
        { text: "اپنی", tag: "Poetic", spoken: "अपनी" },
        { text: "ہماری", tag: "Mehfil", spoken: "हमारी" },
        { text: "موری", tag: "Classic", spoken: "मोरी" },
        { text: "تیری", tag: "Contrast", spoken: "तेरी" },
      ],
    },
    {
      keys: ["teri", "teree", "तेरी", "تیری"],
      hinglish: [
        { text: "tere", tag: "Inflection", spoken: "तेरे" },
        { text: "tera", tag: "Inflection", spoken: "तेरा" },
        { text: "tumhari", tag: "Mehfil", spoken: "तुम्हारी" },
        { text: "aapki", tag: "Adab", spoken: "आपकी" },
        { text: "meri", tag: "Contrast", spoken: "मेरी" },
      ],
      hindi: [
        { text: "तेरे", tag: "Inflection", spoken: "तेरे" },
        { text: "तेरा", tag: "Inflection", spoken: "तेरा" },
        { text: "तुम्हारी", tag: "Mehfil", spoken: "तुम्हारी" },
        { text: "आपकी", tag: "Adab", spoken: "आपकी" },
        { text: "मेरी", tag: "Contrast", spoken: "मेरी" },
      ],
      urdu: [
        { text: "تیرے", tag: "Inflection", spoken: "तेरे" },
        { text: "تیرا", tag: "Inflection", spoken: "तेरा" },
        { text: "تمہاری", tag: "Mehfil", spoken: "तुम्हारी" },
        { text: "آپ کی", tag: "Adab", spoken: "आपकी" },
        { text: "میری", tag: "Contrast", spoken: "मेरी" },
      ],
    },
    {
      keys: ["waqt", "vakt", "waqat", "वक्त", "वक़्त", "وقت"],
      hinglish: [
        { text: "waqt", tag: "Nuqta", spoken: "वक़्त" },
        { text: "vakt", tag: "Phonetic", spoken: "वक़्त" },
        { text: "waqat", tag: "Meter", spoken: "वक़त" },
        { text: "lamha", tag: "Poetic", spoken: "लम्हा" },
        { text: "pal", tag: "Short Behr", spoken: "पल" },
        { text: "daur", tag: "Literary", spoken: "दौर" },
        { text: "samay", tag: "Hindi", spoken: "समय" },
        { text: "zamaana", tag: "Ghazal", spoken: "ज़माना" },
      ],
      hindi: [
        { text: "वक़्त", tag: "Nuqta", spoken: "वक़्त" },
        { text: "वक्त", tag: "Plain", spoken: "वक्त" },
        { text: "वक़्तों", tag: "Plural", spoken: "वक़्तों" },
        { text: "लम्हा", tag: "Poetic", spoken: "लम्हा" },
        { text: "पल", tag: "Short Behr", spoken: "पल" },
        { text: "दौर", tag: "Literary", spoken: "दौर" },
        { text: "समय", tag: "Classic", spoken: "समय" },
        { text: "ज़माना", tag: "Ghazal", spoken: "ज़माना" },
      ],
      urdu: [
        { text: "وقت", tag: "Standard", spoken: "वक़्त" },
        { text: "وقتوں", tag: "Plural", spoken: "वक़्तों" },
        { text: "لمحہ", tag: "Poetic", spoken: "लम्हा" },
        { text: "پل", tag: "Short Behr", spoken: "पल" },
        { text: "دور", tag: "Literary", spoken: "दौर" },
        { text: "زمانہ", tag: "Ghazal", spoken: "ज़माना" },
        { text: "عمر", tag: "Cadence", spoken: "उम्र" },
      ],
    },
    {
      keys: ["khamoshi", "khaamoshi", "खामोशी", "ख़ामोशी", "خاموشی"],
      hinglish: [
        { text: "khamoshi", tag: "Nuqta", spoken: "ख़ामोशी" },
        { text: "khaamoshi", tag: "Long Flow", spoken: "ख़ामोशी" },
        { text: "khamoshiyan", tag: "Plural", spoken: "ख़ामोशियाँ" },
        { text: "khamosh", tag: "Short", spoken: "ख़ामोश" },
        { text: "chuppi", tag: "Soft", spoken: "चुप्पी" },
        { text: "sannata", tag: "Deep", spoken: "सन्नाटा" },
        { text: "sukoot", tag: "Literary", spoken: "सुकूत" },
      ],
      hindi: [
        { text: "ख़ामोशी", tag: "Nuqta", spoken: "ख़ामोशी" },
        { text: "खामोशी", tag: "Plain", spoken: "खामोशी" },
        { text: "ख़ामोशियाँ", tag: "Plural", spoken: "ख़ामोशियाँ" },
        { text: "ख़ामोश", tag: "Short", spoken: "ख़ामोश" },
        { text: "चुप्पी", tag: "Soft", spoken: "चुप्पी" },
        { text: "सन्नाटा", tag: "Deep", spoken: "सन्नाटा" },
        { text: "सुकूत", tag: "Literary", spoken: "सुकूत" },
      ],
      urdu: [
        { text: "خاموشی", tag: "Standard", spoken: "ख़ामोशी" },
        { text: "خاموشیاں", tag: "Plural", spoken: "ख़ामोशियाँ" },
        { text: "خاموش", tag: "Short", spoken: "ख़ामोश" },
        { text: "چپی", tag: "Soft", spoken: "चुप्पी" },
        { text: "سناٹا", tag: "Deep", spoken: "सन्नाटा" },
        { text: "سکوت", tag: "Literary", spoken: "सुकूत" },
      ],
    },
    {
      keys: ["dil", "दिल", "دل"],
      hinglish: [
        { text: "dil", tag: "Standard", spoken: "दिल" },
        { text: "qalb", tag: "Literary", spoken: "क़ल्ब" },
        { text: "jiya", tag: "Poetic", spoken: "जिया" },
        { text: "man", tag: "Hindi", spoken: "मन" },
        { text: "seena", tag: "Ghazal", spoken: "सीना" },
        { text: "rooh", tag: "Sufi", spoken: "रूह" },
        { text: "dhadkan", tag: "Cadence", spoken: "धड़्कन" },
      ],
      hindi: [
        { text: "दिल", tag: "Standard", spoken: "दिल" },
        { text: "क़ल्ब", tag: "Literary", spoken: "क़ल्ब" },
        { text: "जिया", tag: "Poetic", spoken: "जिया" },
        { text: "मन", tag: "Classic", spoken: "मन" },
        { text: "सीना", tag: "Ghazal", spoken: "सीना" },
        { text: "रूह", tag: "Sufi", spoken: "रूह" },
        { text: "धड़कन", tag: "Cadence", spoken: "धड़्कन" },
      ],
      urdu: [
        { text: "دل", tag: "Standard", spoken: "दिल" },
        { text: "قلب", tag: "Literary", spoken: "क़ल्ब" },
        { text: "جیا", tag: "Poetic", spoken: "जिया" },
        { text: "من", tag: "Classic", spoken: "मन" },
        { text: "سینہ", tag: "Ghazal", spoken: "सीना" },
        { text: "روح", tag: "Sufi", spoken: "रूह" },
        { text: "دھڑکن", tag: "Cadence", spoken: "धड़्कन" },
      ],
    },
    {
      keys: ["gham", "gam", "गम", "ग़म", "غم"],
      hinglish: [
        { text: "gham", tag: "Nuqta", spoken: "ग़म" },
        { text: "gam", tag: "Plain", spoken: "ग़म" },
        { text: "dard", tag: "Poetic", spoken: "दर्द" },
        { text: "ranj", tag: "Literary", spoken: "रंज" },
        { text: "udaasi", tag: "Soft", spoken: "उदासी" },
        { text: "malaal", tag: "Ghazal", spoken: "मलाल" },
        { text: "ashk", tag: "Cadence", spoken: "अश्क" },
      ],
      hindi: [
        { text: "ग़म", tag: "Nuqta", spoken: "ग़म" },
        { text: "गम", tag: "Plain", spoken: "गम" },
        { text: "दर्द", tag: "Poetic", spoken: "दर्द" },
        { text: "रंज", tag: "Literary", spoken: "रंज" },
        { text: "उदासी", tag: "Soft", spoken: "उदासी" },
        { text: "मलाल", tag: "Ghazal", spoken: "मलाल" },
        { text: "अश्क", tag: "Cadence", spoken: "अश्क" },
      ],
      urdu: [
        { text: "غم", tag: "Standard", spoken: "ग़म" },
        { text: "درد", tag: "Poetic", spoken: "दर्द" },
        { text: "رنج", tag: "Literary", spoken: "रंज" },
        { text: "اداسی", tag: "Soft", spoken: "उदासी" },
        { text: "ملال", tag: "Ghazal", spoken: "मलाल" },
        { text: "اشک", tag: "Cadence", spoken: "अश्क" },
      ],
    },
    {
      keys: ["ishq", "ishk", "इश्क", "इश्क़", "عشق"],
      hinglish: [
        { text: "ishq", tag: "Nuqta", spoken: "इश्क़" },
        { text: "mohabbat", tag: "Classic", spoken: "मुहब्बत" },
        { text: "muhabbat", tag: "Flow", spoken: "मुहब्बत" },
        { text: "pyaar", tag: "Soft", spoken: "प्यार" },
        { text: "chahat", tag: "Cadence", spoken: "चाहत" },
        { text: "ulfat", tag: "Literary", spoken: "उल्फ़त" },
        { text: "junoon", tag: "Intense", spoken: "जुनून" },
      ],
      hindi: [
        { text: "इश्क़", tag: "Nuqta", spoken: "इश्क़" },
        { text: "इश्क", tag: "Plain", spoken: "इश्क" },
        { text: "मोहब्बत", tag: "Classic", spoken: "मुहब्बत" },
        { text: "मुहब्बत", tag: "Flow", spoken: "मुहब्बत" },
        { text: "प्यार", tag: "Soft", spoken: "प्यार" },
        { text: "चाहत", tag: "Cadence", spoken: "चाहत" },
        { text: "उल्फ़त", tag: "Literary", spoken: "उल्फ़त" },
        { text: "जुनून", tag: "Intense", spoken: "जुनून" },
      ],
      urdu: [
        { text: "عشق", tag: "Standard", spoken: "इश्क़" },
        { text: "محبت", tag: "Classic", spoken: "मुहब्बत" },
        { text: "پیار", tag: "Soft", spoken: "प्यार" },
        { text: "چاہت", tag: "Cadence", spoken: "चाहत" },
        { text: "الفت", tag: "Literary", spoken: "उल्फ़त" },
        { text: "جنون", tag: "Intense", spoken: "जुनून" },
      ],
    },
    {
      keys: ["zindagi", "jindagi", "zindgi", "जिंदगी", "ज़िंदगी", "زندگی"],
      hinglish: [
        { text: "zindagi", tag: "Nuqta", spoken: "ज़िंदगी" },
        { text: "zindgi", tag: "Short Behr", spoken: "ज़िंदगी" },
        { text: "hayaat", tag: "Literary", spoken: "हयात" },
        { text: "umr", tag: "Short", spoken: "उम्र" },
        { text: "safar", tag: "Poetic", spoken: "सफ़र" },
        { text: "jeewan", tag: "Hindi", spoken: "जीवन" },
      ],
      hindi: [
        { text: "ज़िंदगी", tag: "Nuqta", spoken: "ज़िंदगी" },
        { text: "ज़िन्दगी", tag: "Classic", spoken: "ज़िन्दगी" },
        { text: "जिंदगी", tag: "Plain", spoken: "जिंदगी" },
        { text: "हयात", tag: "Literary", spoken: "हयात" },
        { text: "उम्र", tag: "Short", spoken: "उम्र" },
        { text: "सफ़र", tag: "Poetic", spoken: "सफ़र" },
        { text: "जीवन", tag: "Hindi", spoken: "जीवन" },
      ],
      urdu: [
        { text: "زندگی", tag: "Standard", spoken: "ज़िंदगी" },
        { text: "حیات", tag: "Literary", spoken: "हयात" },
        { text: "عمر", tag: "Short", spoken: "उम्र" },
        { text: "سفر", tag: "Poetic", spoken: "सफ़र" },
        { text: "جیون", tag: "Classic", spoken: "जीवन" },
      ],
    },
    {
      keys: ["raat", "shab", "रात", "शब", "رات", "شب"],
      hinglish: [
        { text: "raat", tag: "Standard", spoken: "रात" },
        { text: "shab", tag: "Ghazal", spoken: "शब" },
        { text: "raina", tag: "Poetic", spoken: "रैना" },
        { text: "raatein", tag: "Plural", spoken: "रातें" },
        { text: "shaam", tag: "Cadence", spoken: "शाम" },
        { text: "andhera", tag: "Deep", spoken: "अंधेरा" },
      ],
      hindi: [
        { text: "रात", tag: "Standard", spoken: "रात" },
        { text: "शब", tag: "Ghazal", spoken: "शब" },
        { text: "रैना", tag: "Poetic", spoken: "रैना" },
        { text: "रातें", tag: "Plural", spoken: "रातें" },
        { text: "शाम", tag: "Cadence", spoken: "शाम" },
        { text: "अंधेरा", tag: "Deep", spoken: "अंधेरा" },
      ],
      urdu: [
        { text: "رات", tag: "Standard", spoken: "रात" },
        { text: "شب", tag: "Ghazal", spoken: "शब" },
        { text: "رینا", tag: "Poetic", spoken: "रैना" },
        { text: "راتیں", tag: "Plural", spoken: "रातें" },
        { text: "شام", tag: "Cadence", spoken: "शाम" },
        { text: "اندھیرا", tag: "Deep", spoken: "अंधेरा" },
      ],
    },
    {
      keys: ["yaad", "याद", "یاد"],
      hinglish: [
        { text: "yaad", tag: "Standard", spoken: "याद" },
        { text: "yaadein", tag: "Plural", spoken: "यादें" },
        { text: "khayaal", tag: "Ghazal", spoken: "ख़याल" },
        { text: "tasavvur", tag: "Literary", spoken: "तसव्वुर" },
        { text: "zikr", tag: "Nuqta", spoken: "ज़िक्र" },
        { text: "ehsaas", tag: "Soft", spoken: "एहसास" },
      ],
      hindi: [
        { text: "याद", tag: "Standard", spoken: "याद" },
        { text: "यादें", tag: "Plural", spoken: "यादें" },
        { text: "ख़याल", tag: "Ghazal", spoken: "ख़याल" },
        { text: "तसव्वुर", tag: "Literary", spoken: "तसव्वुर" },
        { text: "ज़िक्र", tag: "Nuqta", spoken: "ज़िक्र" },
        { text: "एहसास", tag: "Soft", spoken: "एहसास" },
      ],
      urdu: [
        { text: "یاد", tag: "Standard", spoken: "याद" },
        { text: "یادیں", tag: "Plural", spoken: "यादें" },
        { text: "خیال", tag: "Ghazal", spoken: "ख़याल" },
        { text: "تصور", tag: "Literary", spoken: "तसव्वुर" },
        { text: "ذکر", tag: "Nuqta", spoken: "ज़िक्र" },
        { text: "احساس", tag: "Soft", spoken: "एहसास" },
      ],
    },
    {
      keys: ["intezaar", "intezar", "इंतजार", "इंतज़ार", "انتظار"],
      hinglish: [
        { text: "intezaar", tag: "Nuqta", spoken: "इंतज़ार" },
        { text: "intezar", tag: "Short", spoken: "इंतज़ार" },
        { text: "intizaar", tag: "Classic", spoken: "इन्तिज़ार" },
        { text: "tadap", tag: "Poetic", spoken: "तड़प" },
        { text: "justaju", tag: "Literary", spoken: "जुस्तजू" },
        { text: "aas", tag: "Soft", spoken: "आस" },
      ],
      hindi: [
        { text: "इंतज़ार", tag: "Nuqta", spoken: "इंतज़ार" },
        { text: "इन्तिज़ार", tag: "Classic", spoken: "इन्तिज़ार" },
        { text: "इंतजार", tag: "Plain", spoken: "इंतजार" },
        { text: "तड़प", tag: "Poetic", spoken: "तड़प" },
        { text: "जुस्तजू", tag: "Literary", spoken: "जुस्तजू" },
        { text: "आस", tag: "Soft", spoken: "आस" },
      ],
      urdu: [
        { text: "انتظار", tag: "Standard", spoken: "इंतज़ार" },
        { text: "تڑپ", tag: "Poetic", spoken: "तड़प" },
        { text: "جستجو", tag: "Literary", spoken: "जुस्तजू" },
        { text: "آس", tag: "Soft", spoken: "आस" },
        { text: "آرزو", tag: "Ghazal", spoken: "आरज़ू" },
      ],
    },
    {
      keys: ["khwaab", "khwab", "sapna", "ख्वाब", "ख़्वाब", "सपना", "خواب", "سپنا"],
      hinglish: [
        { text: "khwaab", tag: "Nuqta", spoken: "ख़्वाब" },
        { text: "khwab", tag: "Short", spoken: "ख़्वाब" },
        { text: "sapna", tag: "Hindi", spoken: "सप्ना" },
        { text: "armaan", tag: "Ghazal", spoken: "अरमान" },
        { text: "aarzoo", tag: "Literary", spoken: "आरज़ू" },
        { text: "tamanna", tag: "Classic", spoken: "तमन्ना" },
      ],
      hindi: [
        { text: "ख़्वाब", tag: "Nuqta", spoken: "ख़्वाब" },
        { text: "ख्वाब", tag: "Plain", spoken: "ख्वाब" },
        { text: "सपना", tag: "Written", spoken: "सप्ना" },
        { text: "सप्ना", tag: "Spoken", spoken: "सप्ना" },
        { text: "अरमान", tag: "Ghazal", spoken: "अरमान" },
        { text: "आरज़ू", tag: "Literary", spoken: "आरज़ू" },
        { text: "तमन्ना", tag: "Classic", spoken: "तमन्ना" },
      ],
      urdu: [
        { text: "خواب", tag: "Standard", spoken: "ख़्वाब" },
        { text: "سپنا", tag: "Hindi", spoken: "सप्ना" },
        { text: "ارمان", tag: "Ghazal", spoken: "अरमान" },
        { text: "آرزو", tag: "Literary", spoken: "आरज़ू" },
        { text: "تمنا", tag: "Classic", spoken: "तमन्ना" },
      ],
    },
  ];

  // Normalize curated 50 entries + extra seeds into unified lexicon records
  const SEED_TRIPLETS = [
    ...CURATED_POETIC_LEXICON.map((e) => ({
      id: e.id,
      category: e.category,
      hinglish: e.hinglish,
      // For nuqta category, promote nuqta-accurate Devanagari (spokenHindi) as primary Hindi spelling
      // while preserving plain written form as writtenHindi; for schwa/izafat/vowel_flow keep standard
      // written Hindi primary and offer spokenHindi as a dedicated Spoken/Izafat/Flow suggestion chip.
      hindi: e.category === "nuqta" ? e.spokenHindi : e.hindi,
      writtenHindi: e.hindi,
      spokenHindi: e.spokenHindi,
      urdu: e.urdu,
      aliases: e.aliases || [],
    })),
    ...EXTRA_SEED_TRIPLETS,
  ];

  // Virtual Keyboard Layouts
  const HINDI_ROWS = [
    {
      label: "Nuqta & Diacritics (नुक़्ता / हलन्त)",
      cls: "vkb-key--nuqta",
      keys: ["क़", "ख़", "ग़", "ज़", "फ़", "ड़", "ढ़", "़", "ँ", "ं", "ः", "्", "।"],
    },
    {
      label: "Vowels & Matras (स्वर व मात्राएँ)",
      cls: "vkb-key--matra",
      keys: ["अ", "आ", "इ", "ई", "उ", "ऊ", "ए", "ऐ", "ओ", "औ", "ा", "ि", "ी", "ु", "ू", "ृ", "े", "ै", "ो", "ौ"],
    },
    {
      label: "Consonants (व्यंजन)",
      cls: "",
      keys: [
        "क", "ख", "ग", "घ", "च", "छ", "ज", "झ", "ट", "ठ", "ड", "ढ", "ण",
        "त", "थ", "द", "ध", "न", "प", "फ", "ब", "भ", "म",
        "य", "र", "ल", "व", "श", "ष", "स", "ह", "क्ष", "त्र", "ज्ञ",
      ],
    },
  ];

  const URDU_ROWS = [
    {
      label: "اردو حروف (Row 1)",
      cls: "vkb-key--urdu",
      keys: ["ا", "آ", "ب", "پ", "ت", "ٹ", "ث", "ج", "چ", "ح", "خ", "د", "ڈ", "ذ"],
    },
    {
      label: "اردو حروف (Row 2)",
      cls: "vkb-key--urdu",
      keys: ["ر", "ڑ", "ز", "ژ", "س", "ش", "ص", "ض", "ط", "ظ", "ع", "غ", "ف", "ق"],
    },
    {
      label: "اردو حروف و علامات (Row 3)",
      cls: "vkb-key--urdu",
      keys: ["ک", "گ", "ل", "م", "ن", "ں", "و", "ہ", "ھ", "ء", "ی", "ے", "ِ", "،", "۔", "؟"],
    },
  ];

  const EDITOR_IDS = ["rawInput", "convertedHindiText", "convertedUrduText", "convertedHinglishText", "introStoryText"];
  // Unicode-safe word character matcher:
  // Includes Devanagari letters + all combining matras/halant/nuqta/anusvara/chandrabindu (\u0900-\u0963, \u0966-\u097F),
  // Urdu/Arabic letters & diacritics (excluding Urdu punctuation ،؛؟۔), ZWJ/ZWNJ (\u200C-\u200D), Latin/digits/hyphen/apostrophe.
  function isWordChar(ch) {
    if (!ch) return false;
    const c = ch.charCodeAt(0);
    return (
      (c >= 0x0900 && c <= 0x0963) ||
      (c >= 0x0966 && c <= 0x097F) ||
      (c >= 0x0610 && c <= 0x061A) ||
      (c >= 0x0620 && c <= 0x065F) ||
      (c >= 0x066E && c <= 0x06D3) ||
      (c >= 0x06D5 && c <= 0x06FF) ||
      (c >= 0x0750 && c <= 0x077F) ||
      (c >= 0x08A0 && c <= 0x08FF) ||
      c === 0x200C ||
      c === 0x200D ||
      (c >= 0x41 && c <= 0x5A) ||
      (c >= 0x61 && c <= 0x7A) ||
      (c >= 0x30 && c <= 0x39) ||
      c === 0x27 ||
      c === 0x2D
    );
  }
  const WORD_CHAR_RE = { test: isWordChar };

  let activeEditorEl = null;
  let keyboardTargetEl = null;
  let activeVkbLang = "hindi";
  let rewriteEnabled = true;
  let userLexicon = []; // [{ id, category, hinglish, hindi, writtenHindi, urdu, spokenHindi, perVoiceOverrides, pronunciationTaught, aliases, count, learned, updatedAt }]
  let currentPredictions = [];
  let currentWordCtx = null; // { el, start, end, word, contextSnippet, lineIdx, wordIdx, lang }
  let lastVerifiedAudition = null; // Populated when user hears a word via Listen / chip 🔊 play cleanly

  // =========================================================================
  // 1. Lightweight Client-Side Phonetic & Edit-Distance Helpers (Zero Lag)
  // =========================================================================
  function levenshtein(a, b) {
    const s = String(a || "");
    const t = String(b || "");
    const m = s.length;
    const n = t.length;
    if (!m) return n;
    if (!n) return m;
    if (Math.abs(m - n) > 3) return 4;
    let prev = Array.from({ length: n + 1 });
    let curr = Array.from({ length: n + 1 });
    for (let j = 0; j <= n; j++) prev[j] = j;
    for (let i = 1; i <= m; i++) {
      curr[0] = i;
      for (let j = 1; j <= n; j++) {
        const cost = s[i - 1] === t[j - 1] ? 0 : 1;
        curr[j] = Math.min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost);
      }
      const tmp = prev;
      prev = curr;
      curr = tmp;
    }
    return prev[n];
  }

  function stripNuqta(s) {
    // NFD decomposes precomposed Devanagari nuqta letters (क़=U+0958..फ़=U+095E) into base + U+093C
    return String(s || "").normalize("NFD").replace(/\u093C/g, "").normalize("NFC");
  }

  // Strict per-script validators (NEVER allow wrong script characters to leak across editors)
  const hasDevanagari = (s) => /[\u0900-\u097F]/.test(String(s || ""));
  const hasHindi = hasDevanagari;
  const hasUrdu = (s) => /[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]/.test(String(s || ""));
  const hasLatin = (s) => /[A-Za-z]/.test(String(s || ""));
  const isStrictHinglish = (s) => {
    const t = String(s || "").trim();
    return Boolean(t) && hasLatin(t) && !hasDevanagari(t) && !hasUrdu(t);
  };
  const isStrictHindi = (s) => {
    const t = String(s || "").trim();
    return Boolean(t) && hasDevanagari(t) && !hasLatin(t) && !hasUrdu(t);
  };
  const isStrictUrdu = (s) => {
    const t = String(s || "").trim();
    return Boolean(t) && hasUrdu(t) && !hasLatin(t) && !hasDevanagari(t);
  };
  function matchesStrictScript(word, script) {
    if (script === "hinglish") return isStrictHinglish(word);
    if (script === "urdu") return isStrictUrdu(word);
    return isStrictHindi(word);
  }

  // Fast fallback Devanagari -> Roman Hinglish transliterator (strict ASCII Latin output only)
  function devanagariToRomanApprox(word) {
    const cons = {
      "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "ng",
      "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "n",
      "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
      "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
      "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
      "य": "y", "र": "r", "ल": "l", "व": "v", "श": "sh",
      "ष": "sh", "स": "s", "ह": "h",
    };
    const nuqtaCons = { "क": "q", "ख": "kh", "ग": "gh", "ज": "z", "फ": "f", "ड": "r", "ढ": "rh" };
    const vowels = { "अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au" };
    const matras = { "ा": "a", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo", "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au", "ँ": "n", "ं": "n", "ः": "h" };
    const chars = Array.from(String(word || "").normalize("NFD"));
    let out = "";
    for (let i = 0; i < chars.length; i++) {
      const ch = chars[i];
      if (ch === "-" || ch === " ") { out += ch; continue; }
      if (vowels[ch]) { out += vowels[ch]; continue; }
      if (cons[ch]) {
        let base = cons[ch];
        if (chars[i + 1] === "\u093C") {
          base = nuqtaCons[ch] || base;
          i++;
        }
        const next = chars[i + 1];
        if (next === "\u094D") {
          out += base;
          i++;
        } else if (matras[next]) {
          // Natural Hinglish: word-final ी reads as "i" (meri, teri, zindagi, khamoshi, apni)
          const isFinalMatra = (i + 1 === chars.length - 1);
          const mVal = (next === "ी" && isFinalMatra) ? "i" : matras[next];
          out += base + mVal;
          i++;
        } else {
          const isLast = i === chars.length - 1;
          out += isLast ? base : base + "a";
        }
      } else if (matras[ch]) {
        out += (ch === "ी" && i === chars.length - 1) ? "i" : matras[ch];
      }
    }
    return out.replace(/[^a-zA-Z0-9\s'-]/g, "").replace(/\s+/g, " ").trim().toLowerCase();
  }

  // Fast fallback Urdu Nastaliq -> Roman Hinglish transliterator (strict ASCII Latin output only)
  function urduToRomanApprox(word) {
    const map = {
      "آ": "aa", "ا": "a", "ب": "b", "پ": "p", "ت": "t", "ٹ": "t", "ث": "s",
      "ج": "j", "چ": "ch", "ح": "h", "خ": "kh", "د": "d", "ڈ": "d", "ذ": "z",
      "ر": "r", "ڑ": "r", "ز": "z", "ژ": "zh", "س": "s", "ش": "sh", "ص": "s",
      "ض": "z", "ط": "t", "ظ": "z", "ع": "a", "غ": "gh", "ف": "f", "ق": "q",
      "ک": "k", "گ": "g", "ل": "l", "م": "m", "ن": "n", "ں": "n", "و": "o",
      "ہ": "h", "ھ": "h", "ء": "", "ی": "i", "ے": "e", "ِ": "-e-", " ": " ", "-": "-",
    };
    const chars = Array.from(String(word || "").normalize("NFC"));
    let out = "";
    for (let i = 0; i < chars.length; i++) {
      const ch = chars[i];
      if (ch === "و" && i === 0) out += "w";
      else if (ch === "ی" && i === 0) out += "y";
      else if (map[ch] !== undefined) out += map[ch];
    }
    return out.replace(/-e-\s+/g, "-e-").replace(/[^a-zA-Z0-9\s'-]/g, "").replace(/\s+/g, " ").trim().toLowerCase();
  }

  // Fast fallback Urdu Nastaliq -> Devanagari approximation
  function urduToDevanagariApprox(word) {
    const rom = urduToRomanApprox(word);
    return rom ? hinglishToDevanagariApprox(rom) : "";
  }

  // Deterministic strict-script converter (guarantees zero cross-script leaks)
  function ensureStrictScript(word, targetScript, tripletHint = null) {
    const raw = String(word || "").trim();
    if (!raw) return "";
    const hint = tripletHint || findTripletByWord(raw);

    if (targetScript === "hinglish") {
      if (isStrictHinglish(raw)) return raw;
      if (hint && isStrictHinglish(hint.hinglish)) return hint.hinglish;
      const converted = hasDevanagari(raw)
        ? devanagariToRomanApprox(raw)
        : (hasUrdu(raw) ? urduToRomanApprox(raw) : raw.replace(/[^a-zA-Z0-9\s'-]/g, "").trim());
      return isStrictHinglish(converted) ? converted : "";
    }
    if (targetScript === "hindi") {
      if (isStrictHindi(raw)) return raw;
      if (hint && isStrictHindi(hint.hindi)) return hint.hindi;
      const converted = isStrictHinglish(raw)
        ? hinglishToDevanagariApprox(raw)
        : (hasUrdu(raw) ? urduToDevanagariApprox(raw) : raw.replace(/[^\u0900-\u097F\s-]/g, "").trim());
      return isStrictHindi(converted) ? converted : "";
    }
    if (targetScript === "urdu") {
      if (isStrictUrdu(raw)) return raw;
      if (hint && isStrictUrdu(hint.urdu)) return hint.urdu;
      const dev = hasDevanagari(raw) ? raw : (isStrictHinglish(raw) ? hinglishToDevanagariApprox(raw) : "");
      const converted = dev ? devanagariToUrduApprox(dev) : raw.replace(/[^\u0600-\u06FF\s-]/g, "").trim();
      return isStrictUrdu(converted) ? converted : "";
    }
    return raw;
  }

  function matchCaseLike(sample, target) {
    if (!sample || !target) return target;
    if (/^[A-Z][a-z]/.test(sample) && /^[a-z]/.test(target)) {
      return target[0].toUpperCase() + target.slice(1);
    }
    return target;
  }

  // Fast fallback Devanagari -> Urdu script approximation for unseen words
  function devanagariToUrduApprox(word) {
    const map = {
      "क़": "ق", "ख़": "خ", "ग़": "غ", "ज़": "ز", "फ़": "ف", "ड़": "ڑ", "ढ़": "ڑھ",
      "अ": "ا", "आ": "آ", "इ": "اِ", "ई": "ای", "उ": "اُ", "ऊ": "او", "ए": "اے", "ऐ": "اے", "ओ": "او", "औ": "او",
      "क": "ک", "ख": "کھ", "ग": "گ", "घ": "گھ", "च": "چ", "छ": "چھ", "ज": "ج", "झ": "جھ",
      "ट": "ٹ", "ठ": "ٹھ", "ड": "ڈ", "ढ": "ڈھ", "ण": "ن", "त": "ت", "थ": "تھ", "द": "د", "ध": "دھ", "न": "ن",
      "प": "پ", "फ": "پھ", "ब": "ب", "भ": "بھ", "म": "م", "य": "ی", "र": "ر", "ल": "ل", "व": "و",
      "श": "ش", "ष": "ش", "स": "س", "ह": "ہ",
      "ा": "ا", "ि": "", "ी": "ی", "ु": "", "ू": "و", "े": "ے", "ै": "ے", "ो": "و", "ौ": "و", "ं": "ن", "ँ": "ں", "्": "", "-": "ِ ",
    };
    const nfc = String(word || "").normalize("NFC");
    let out = "";
    for (let i = 0; i < nfc.length; i++) {
      const pair = nfc.slice(i, i + 2);
      if (map[pair] !== undefined) {
        out += map[pair];
        i++;
      } else if (map[nfc[i]] !== undefined) {
        out += map[nfc[i]];
      }
    }
    return out.trim();
  }

  // Fast fallback Hinglish -> Devanagari syllabic approximation for unseen Roman words
  function hinglishToDevanagariApprox(word) {
    const w = String(word || "").toLowerCase().replace(/[^a-z-]/g, "");
    if (!w) return "";
    const digraphs = [
      ["chh", "छ"], ["kh", "ख़"], ["gh", "ग़"], ["sh", "श"], ["ch", "च"],
      ["th", "थ"], ["dh", "ध"], ["ph", "फ़"], ["bh", "भ"], ["jh", "झ"],
      ["aa", "आ"], ["ee", "ई"], ["oo", "ऊ"], ["ai", "ऐ"], ["au", "औ"],
    ];
    const singles = {
      a: "अ", i: "इ", u: "उ", e: "ए", o: "ओ",
      k: "क", q: "क़", g: "ग", c: "क", j: "ज", z: "ज़", t: "त", d: "द",
      n: "न", p: "प", f: "फ़", b: "ब", m: "म", y: "य", r: "र", l: "ल",
      v: "व", w: "व", s: "स", h: "ह",
    };
    const matraMap = { aa: "ा", a: "", ee: "ी", i: "ि", oo: "ू", u: "ु", ai: "ै", e: "े", au: "ौ", o: "ो" };
    let out = "";
    let i = 0;
    let prevWasCons = false;
    while (i < w.length) {
      if (w[i] === "-") { out += "-"; i++; prevWasCons = false; continue; }
      // Check vowel matra when following a consonant
      if (prevWasCons) {
        const v2 = w.slice(i, i + 2);
        if (matraMap[v2] !== undefined) {
          out += matraMap[v2];
          i += 2;
          prevWasCons = false;
          continue;
        }
        if (matraMap[w[i]] !== undefined) {
          out += matraMap[w[i]];
          i += 1;
          prevWasCons = false;
          continue;
        }
      }
      let matched = false;
      for (const [pat, dev] of digraphs) {
        if (w.startsWith(pat, i)) {
          out += dev;
          i += pat.length;
          prevWasCons = !["aa", "ee", "oo", "ai", "au"].includes(pat);
          matched = true;
          break;
        }
      }
      if (matched) continue;
      const ch = w[i];
      if (singles[ch]) {
        out += singles[ch];
        prevWasCons = !"aiueo".includes(ch);
      }
      i++;
    }
    return out.trim();
  }

  // =========================================================================
  // 2. Persistent Cross-Sync Triplet Lexicon ({ hinglish, hindi, urdu })
  // =========================================================================
  function cleanLexToken(val) {
    let stripped = "";
    for (const ch of String(val || "")) {
      const c = ch.charCodeAt(0);
      if (c <= 0x1F || c === 0x7F || (c >= 0x200B && c <= 0x200D) || c === 0xFEFF) continue;
      stripped += ch;
    }
    return stripped.trim().normalize("NFC");
  }

  function sanitizeLexicon(entries) {
    const src = Array.isArray(entries) ? entries : [];
    const out = [];
    let changed = false;
    const findSeedByAny = (hg, hi, ur) => {
      const hiS = stripNuqta(hi);
      return SEED_TRIPLETS.find(
        (s) =>
          (hg && s.hinglish === hg) ||
          (hi && (s.hindi === hi || s.writtenHindi === hi || (hiS && stripNuqta(s.hindi) === hiS))) ||
          (ur && s.urdu === ur)
      ) || null;
    };

    for (const rawEntry of src) {
      if (!rawEntry || typeof rawEntry !== "object") {
        changed = true;
        continue;
      }
      const rawHg = String(rawEntry.hinglish || "");
      const rawHi = String(rawEntry.hindi || "");
      const rawUr = String(rawEntry.urdu || "");
      let hg = cleanLexToken(rawHg).toLowerCase();
      let hi = cleanLexToken(rawHi);
      let ur = cleanLexToken(rawUr);
      const writtenHi = cleanLexToken(rawEntry.writtenHindi || "");
      const spokenHi = cleanLexToken(rawEntry.spokenHindi || hi || "");

      const hasTaughtMeta = Boolean(
        rawEntry.pronunciationTaught ||
        (rawEntry.perVoiceOverrides && Object.keys(rawEntry.perVoiceOverrides).length > 0) ||
        (rawEntry.perVoiceModes && Object.keys(rawEntry.perVoiceModes).length > 0) ||
        (rawEntry.pronunciationMode && rawEntry.pronunciationMode !== "nuqta")
      );
      if (!hasTaughtMeta && (/\s/.test(hg) || /\s/.test(hi) || (hg.length <= 1 && hi.length > 2))) {
        changed = true;
        continue;
      }
      const seed = findSeedByAny(isStrictHinglish(hg) ? hg : "", isStrictHindi(hi) ? hi : "", isStrictUrdu(ur) ? ur : "");
      if (hg && !isStrictHinglish(hg)) {
        changed = true;
        hg = (seed && isStrictHinglish(seed.hinglish))
          ? seed.hinglish
          : (hasDevanagari(hg) ? devanagariToRomanApprox(hg) : (hasUrdu(hg) ? urduToRomanApprox(hg) : ""));
      }
      if (!hg && (hi || ur)) {
        changed = true;
        hg = (seed && isStrictHinglish(seed.hinglish))
          ? seed.hinglish
          : (isStrictHindi(hi) ? devanagariToRomanApprox(hi) : (isStrictUrdu(ur) ? urduToRomanApprox(ur) : ""));
      }
      if (hi && !isStrictHindi(hi)) {
        changed = true;
        hi = (seed && isStrictHindi(seed.hindi))
          ? seed.hindi
          : (isStrictHinglish(hi) ? hinglishToDevanagariApprox(hi) : (hasUrdu(hi) ? urduToDevanagariApprox(hi) : ""));
      }
      if (ur && !isStrictUrdu(ur)) {
        changed = true;
        ur = (seed && isStrictUrdu(seed.urdu))
          ? seed.urdu
          : (isStrictHindi(hi) ? devanagariToUrduApprox(hi) : "");
      }
      if (hg !== rawHg.trim().toLowerCase() || hi !== rawHi.trim() || ur !== rawUr.trim()) {
        changed = true;
      }
      if (!hg && !hi && !ur) {
        changed = true;
        continue;
      }
      const hiS = stripNuqta(hi);
      if (out.some((m) => (hg && m.hinglish === hg) || (hi && (m.hindi === hi || (hiS && stripNuqta(m.hindi) === hiS))))) {
        changed = true;
        continue;
      }
      out.push({
        ...rawEntry,
        hinglish: hg,
        hindi: hi,
        urdu: ur,
        writtenHindi: writtenHi,
        spokenHindi: spokenHi || hi,
      });
    }
    return { entries: out, changed };
  }

  function loadLexicon() {
    let saved = [];
    let needsMigration = false;
    try {
      needsMigration = safeStorageGet(LEXICON_MIGRATED_KEY) !== "1";
      const raw = safeStorageGet(LEXICON_STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed)) saved = parsed;
      }
    } catch {}

    const sanitized = sanitizeLexicon(saved);
    saved = sanitized.entries;
    const merged = [];
    let repairedSavedEntry = sanitized.changed;
    const findSeedByAny = (hg, hi, ur) => {
      const hiS = stripNuqta(hi);
      return SEED_TRIPLETS.find(
        (s) =>
          (hg && s.hinglish === hg) ||
          (hi && (s.hindi === hi || s.writtenHindi === hi || (hiS && stripNuqta(s.hindi) === hiS))) ||
          (ur && s.urdu === ur)
      ) || null;
    };

    const pushEntry = (e, isLearned) => {
      let hg = cleanLexToken(e.hinglish || "").toLowerCase();
      let hi = cleanLexToken(e.hindi || "");
      let ur = cleanLexToken(e.urdu || "");
      const writtenHi = cleanLexToken(e.writtenHindi || "");
      const spokenHi = cleanLexToken(e.spokenHindi || hi || "");
      const category = cleanLexToken(e.category || "");

      // Sanitize corrupted stored entries so old bad records can NEVER re-inject Hindi/Urdu or extra words/spaces!
      if (isLearned) {
        const hasTaughtMeta = Boolean(
          e.pronunciationTaught ||
          (e.perVoiceOverrides && Object.keys(e.perVoiceOverrides).length > 0) ||
          (e.perVoiceModes && Object.keys(e.perVoiceModes).length > 0) ||
          (e.pronunciationMode && e.pronunciationMode !== "nuqta")
        );
        // Drop legacy keystroke-corrupted entries (stray spaces / half-typed fragments) unless explicitly taught
        if (!hasTaughtMeta && (/\s/.test(hg) || /\s/.test(hi) || (hg.length <= 1 && hi.length > 2))) {
          repairedSavedEntry = true;
          return;
        }
        const seed = findSeedByAny(isStrictHinglish(hg) ? hg : "", isStrictHindi(hi) ? hi : "", isStrictUrdu(ur) ? ur : "");
        if (hg && !isStrictHinglish(hg)) {
          repairedSavedEntry = true;
          hg = (seed && isStrictHinglish(seed.hinglish))
            ? seed.hinglish
            : (hasDevanagari(hg) ? devanagariToRomanApprox(hg) : (hasUrdu(hg) ? urduToRomanApprox(hg) : ""));
        }
        if (!hg && (hi || ur)) {
          hg = (seed && isStrictHinglish(seed.hinglish))
            ? seed.hinglish
            : (isStrictHindi(hi) ? devanagariToRomanApprox(hi) : (isStrictUrdu(ur) ? urduToRomanApprox(ur) : ""));
        }
        if (hi && !isStrictHindi(hi)) {
          repairedSavedEntry = true;
          hi = (seed && isStrictHindi(seed.hindi))
            ? seed.hindi
            : (isStrictHinglish(hi) ? hinglishToDevanagariApprox(hi) : (hasUrdu(hi) ? urduToDevanagariApprox(hi) : ""));
        }
        if (ur && !isStrictUrdu(ur)) {
          repairedSavedEntry = true;
          ur = (seed && isStrictUrdu(seed.urdu))
            ? seed.urdu
            : (isStrictHindi(hi) ? devanagariToUrduApprox(hi) : "");
        }
      }
      const rawPerVoice = (e.perVoiceOverrides && typeof e.perVoiceOverrides === "object" && !Array.isArray(e.perVoiceOverrides))
        ? Object.fromEntries(
            Object.entries(e.perVoiceOverrides)
              .map(([vk, vv]) => [String(vk || "").trim(), String(vv || "").trim()])
              .filter(([vk, vv]) => vk && vv)
          )
        : {};
      const rawPerVoiceModes = (e.perVoiceModes && typeof e.perVoiceModes === "object" && !Array.isArray(e.perVoiceModes))
        ? Object.fromEntries(
            Object.entries(e.perVoiceModes)
              .map(([vk, vv]) => [String(vk || "").trim(), String(vv || "").trim()])
              .filter(([vk, vv]) => vk && ["nuqta", "syllable_break", "ipa", "soft_breath"].includes(vv))
          )
        : {};
      const pronMode = ["nuqta", "syllable_break", "ipa", "soft_breath"].includes(String(e.pronunciationMode || ""))
        ? String(e.pronunciationMode)
        : "nuqta";
      const seedMeta = typeof window.findPoeticPronunciationSeed === "function"
        ? window.findPoeticPronunciationSeed(hi || hg)
        : null;
      const sylFallback = String(e.syllableBreakFallback || (seedMeta && seedMeta.syllableBreakFallback) || "").trim();
      const ipaVal = String(e.ipa || (seedMeta && seedMeta.ipa) || "").trim();
      const softBreath = Boolean(e.softBreathAfter || pronMode === "soft_breath" || (seedMeta && seedMeta.softBreathAfter));
      const hasPerVoice = Object.keys(rawPerVoice).length > 0 || Object.keys(rawPerVoiceModes).length > 0;
      const pronTaught = Boolean(
        e.pronunciationTaught ||
        hasPerVoice ||
        pronMode !== "nuqta" ||
        (isLearned && spokenHi && hi && spokenHi !== hi)
      );
      if (!hg && !hi && !ur) return;
      const incomingAliases = Array.isArray(e.aliases)
        ? e.aliases.map((a) => stripNuqta(String(a || "").trim()).toLowerCase()).filter(Boolean)
        : [];
      const hiStripped = stripNuqta(hi);
      const existing = merged.find(
        (m) =>
          (hg && (m.hinglish === hg || m.aliases.includes(hg))) ||
          (hi && (m.hindi === hi || (hiStripped && stripNuqta(m.hindi) === hiStripped))) ||
          (ur && m.urdu === ur)
      );
      if (existing) {
        // Enrich saved learned entry with curated spokenHindi / writtenHindi / category / aliases
        if (!existing.id && e.id) existing.id = e.id;
        if (!existing.category && category) existing.category = category;
        if (!existing.writtenHindi && writtenHi) existing.writtenHindi = writtenHi;
        if (!existing.pronunciationTaught && (!existing.spokenHindi || existing.spokenHindi === existing.hindi) && spokenHi) {
          existing.spokenHindi = spokenHi;
        }
        if (!existing.hinglish && hg) existing.hinglish = hg;
        if (!existing.hindi && hi) existing.hindi = hi;
        if (!existing.urdu && ur) existing.urdu = ur;
        if (!existing.perVoiceOverrides || typeof existing.perVoiceOverrides !== "object") existing.perVoiceOverrides = {};
        if (!existing.perVoiceModes || typeof existing.perVoiceModes !== "object") existing.perVoiceModes = {};
        Object.entries(rawPerVoice).forEach(([vk, vv]) => {
          if (!existing.perVoiceOverrides[vk]) existing.perVoiceOverrides[vk] = vv;
        });
        Object.entries(rawPerVoiceModes).forEach(([vk, vv]) => {
          if (!existing.perVoiceModes[vk]) existing.perVoiceModes[vk] = vv;
        });
        if (!existing.syllableBreakFallback && sylFallback) existing.syllableBreakFallback = sylFallback;
        if (!existing.ipa && ipaVal) existing.ipa = ipaVal;
        if (!existing.pronunciationMode && pronMode) existing.pronunciationMode = pronMode;
        if (softBreath && !existing.softBreathAfter) existing.softBreathAfter = true;
        if (pronTaught) existing.pronunciationTaught = true;
        incomingAliases.forEach((a) => {
          if (a && !existing.aliases.includes(a)) existing.aliases.push(a);
        });
        if (hg && existing.hinglish !== hg && !existing.aliases.includes(hg)) existing.aliases.push(hg);
        existing.aliases = existing.aliases.slice(0, 10);
        return;
      }
      const rec = {
        id: String(e.id || `u_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`),
        category,
        hinglish: hg,
        hindi: hi,
        writtenHindi: writtenHi,
        spokenHindi: spokenHi || hi,
        syllableBreakFallback: sylFallback,
        ipa: ipaVal,
        softBreathAfter: softBreath,
        pronunciationMode: pronMode,
        urdu: ur,
        perVoiceOverrides: rawPerVoice,
        perVoiceModes: rawPerVoiceModes,
        pronunciationTaught: pronTaught,
        aliases: Array.from(new Set(incomingAliases)).slice(0, 10),
        count: Number(e.count || (isLearned ? 3 : 1)),
        learned: Boolean(e.learned || isLearned || pronTaught),
        updatedAt: Number(e.updatedAt || Date.now()),
      };
      merged.push(rec);
    };

    saved.forEach((e) => pushEntry(e, true));
    SEED_TRIPLETS.forEach((e) => pushEntry(e, false));
    userLexicon = merged;
    if (repairedSavedEntry || needsMigration) saveUserLexicon();
    else updateLexiconBadges();
    if (needsMigration) {
      safeStorageSet(LEXICON_MIGRATED_KEY, "1");
    }
  }

  function emitLexiconChange() {
    try {
      document.dispatchEvent(new CustomEvent("mehfil:lexiconchange", {
        detail: {
          totalLearned: userLexicon.filter((e) => e.learned).length,
          totalPronunciations: getTaughtPronunciations().length,
        },
      }));
    } catch {}
  }

  function saveUserLexicon() {
    const learnedOnly = userLexicon
      .filter((e) => e.learned || e.pronunciationTaught || (e.perVoiceOverrides && Object.keys(e.perVoiceOverrides).length > 0))
      .sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0))
      .slice(0, 400);
    safeStorageSet(LEXICON_STORAGE_KEY, JSON.stringify(learnedOnly));
    updateLexiconBadges();
    emitLexiconChange();
  }

  function getTaughtPronunciations() {
    return userLexicon
      .filter((e) => e.pronunciationTaught || (e.perVoiceOverrides && Object.keys(e.perVoiceOverrides).length > 0))
      .sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0));
  }

  function updateLexiconBadges() {
    const learnedCount = userLexicon.filter((e) => e.learned).length;
    const kbBadge = $("vkbLexiconCount");
    if (kbBadge) kbBadge.textContent = `${learnedCount} learned`;
    const syncBadge = $("crossSyncLearnedBadge");
    if (syncBadge) {
      syncBadge.textContent = learnedCount > 0 ? `Cross-Sync • ${learnedCount} learned` : "Cross-Sync Active";
    }
  }

  function teachPronunciation({
    displayWord = "",
    spokenHindi = "",
    voiceId = "",
    scope = "all",
    hinglish = "",
    urdu = "",
    mode = "nuqta",
    syllableBreakFallback = "",
    ipa = "",
    softBreathAfter = false,
  }) {
    const disp = String(displayWord || "").trim().normalize("NFC");
    const spoken = String(spokenHindi || "").trim().normalize("NFC");
    const vid = String(voiceId || "").trim();
    const safeMode = ["nuqta", "syllable_break", "ipa", "soft_breath"].includes(String(mode || ""))
      ? String(mode)
      : "nuqta";
    if (!disp || !spoken) return null;

    const dispLang = detectWordScript(disp, activeEditorEl);
    const hgIn = String(hinglish || "").trim().toLowerCase();
    const urIn = String(urdu || "").trim();
    const dispLow = disp.toLowerCase();
    const dispStripped = stripNuqta(disp);
    const seedMeta = typeof window.findPoeticPronunciationSeed === "function"
      ? window.findPoeticPronunciationSeed(disp)
      : null;

    let entry = userLexicon.find(
      (e) =>
        (e.hindi && e.hindi === disp) ||
        (e.writtenHindi && e.writtenHindi === disp) ||
        (e.urdu && e.urdu === disp) ||
        (e.hinglish && e.hinglish === dispLow) ||
        (dispLang === "hindi" && e.hindi && stripNuqta(e.hindi) === dispStripped)
    );

    const effSyl = String(syllableBreakFallback || (seedMeta && seedMeta.syllableBreakFallback) || (safeMode === "syllable_break" ? spoken : "")).trim();
    const effIpa = String(ipa || (seedMeta && seedMeta.ipa) || "").trim();
    const effBreath = Boolean(softBreathAfter || safeMode === "soft_breath");

    if (!entry) {
      const autoHi = dispLang === "hindi" ? disp : (dispLang === "hinglish" ? hinglishToDevanagariApprox(dispLow) : "");
      const autoHg = hgIn || (dispLang === "hinglish" ? dispLow : (autoHi ? devanagariToRomanApprox(autoHi) : ""));
      const autoUr = urIn || (dispLang === "urdu" ? disp : (autoHi ? devanagariToUrduApprox(autoHi) : ""));
      entry = {
        id: `u_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`,
        category: (seedMeta && seedMeta.category) || "taught",
        hinglish: autoHg,
        hindi: dispLang === "hindi" ? disp : (autoHi || disp),
        writtenHindi: dispLang === "hindi" ? disp : "",
        urdu: autoUr,
        spokenHindi: scope === "voice" && vid ? (autoHi || disp) : spoken,
        syllableBreakFallback: effSyl,
        ipa: effIpa,
        softBreathAfter: effBreath,
        pronunciationMode: scope === "voice" && vid ? "nuqta" : safeMode,
        perVoiceOverrides: {},
        perVoiceModes: {},
        pronunciationTaught: true,
        aliases: [],
        count: 4,
        learned: true,
        updatedAt: Date.now(),
      };
      userLexicon.unshift(entry);
    } else {
      if (!entry.perVoiceOverrides || typeof entry.perVoiceOverrides !== "object") entry.perVoiceOverrides = {};
      if (!entry.perVoiceModes || typeof entry.perVoiceModes !== "object") entry.perVoiceModes = {};
      if (!Array.isArray(entry.aliases)) entry.aliases = [];
      if (hgIn && !entry.hinglish) entry.hinglish = hgIn;
      if (urIn && !entry.urdu) entry.urdu = urIn;
      if (effSyl) entry.syllableBreakFallback = effSyl;
      if (effIpa) entry.ipa = effIpa;
      if (dispLang === "hindi" && entry.hindi !== disp && !entry.writtenHindi) entry.writtenHindi = disp;
      const aliasNorm = stripNuqta(disp).toLowerCase();
      if (aliasNorm && aliasNorm !== entry.hinglish && aliasNorm !== stripNuqta(entry.hindi).toLowerCase() && !entry.aliases.includes(aliasNorm)) {
        entry.aliases.unshift(aliasNorm);
        entry.aliases = entry.aliases.slice(0, 10);
      }
      entry.count = (entry.count || 1) + 2;
      entry.learned = true;
      entry.pronunciationTaught = true;
      entry.updatedAt = Date.now();
    }

    if (scope === "voice" && vid) {
      entry.perVoiceOverrides[vid] = spoken;
      entry.perVoiceModes[vid] = safeMode;
    } else {
      entry.spokenHindi = spoken;
      entry.pronunciationMode = safeMode;
      entry.softBreathAfter = effBreath;
      if (safeMode === "syllable_break") entry.syllableBreakFallback = spoken;
      if (vid && entry.perVoiceOverrides && entry.perVoiceOverrides[vid]) {
        delete entry.perVoiceOverrides[vid];
      }
      if (vid && entry.perVoiceModes && entry.perVoiceModes[vid]) {
        delete entry.perVoiceModes[vid];
      }
    }

    saveUserLexicon();
    return entry;
  }

  function deletePronunciation(idOrWord, voiceId = "") {
    const key = String(idOrWord || "").trim();
    if (!key) return false;
    const entry = userLexicon.find((e) => e.id === key || e.hindi === key || e.writtenHindi === key || e.hinglish === key || e.urdu === key);
    if (!entry) return false;

    if (voiceId && entry.perVoiceOverrides && entry.perVoiceOverrides[voiceId]) {
      delete entry.perVoiceOverrides[voiceId];
      const stillHasOverrides = Object.keys(entry.perVoiceOverrides).length > 0;
      const seedMatch = SEED_TRIPLETS.find((s) => (s.id && s.id === entry.id) || (s.hinglish && s.hinglish === entry.hinglish));
      if (!stillHasOverrides && (!entry.spokenHindi || entry.spokenHindi === entry.hindi || (seedMatch && entry.spokenHindi === seedMatch.spokenHindi))) {
        entry.pronunciationTaught = false;
      }
      entry.updatedAt = Date.now();
      saveUserLexicon();
      return true;
    }

    const seedMatch = SEED_TRIPLETS.find((s) => (s.id && s.id === entry.id) || (s.hinglish && s.hinglish === entry.hinglish));
    if (seedMatch) {
      entry.spokenHindi = seedMatch.spokenHindi || seedMatch.hindi;
      entry.perVoiceOverrides = {};
      entry.pronunciationTaught = false;
      entry.learned = false;
      entry.updatedAt = Date.now();
    } else {
      userLexicon = userLexicon.filter((e) => e !== entry);
    }
    saveUserLexicon();
    return true;
  }

  function resolveSpokenForWord(word, voiceId = "") {
    const raw = String(word || "").trim().normalize("NFC");
    if (!raw) return { spoken: "", mode: "nuqta", ipa: "", source: "none", entry: null };
    const vid = String(voiceId || "").trim();
    const entry = findTripletByWord(raw);
    const seedMeta = typeof window.findPoeticPronunciationSeed === "function"
      ? window.findPoeticPronunciationSeed(raw)
      : null;
    if (entry) {
      const pvMode = (vid && entry.perVoiceModes && entry.perVoiceModes[vid]) || "";
      const effMode = pvMode || entry.pronunciationMode || (seedMeta && seedMeta.softBreathAfter ? "soft_breath" : "nuqta");
      const effIpa = entry.ipa || (seedMeta && seedMeta.ipa) || "";
      if (vid && entry.perVoiceOverrides && entry.perVoiceOverrides[vid]) {
        return { spoken: entry.perVoiceOverrides[vid], mode: effMode, ipa: effIpa, source: "per_voice_override", entry };
      }
      if (entry.pronunciationTaught && entry.spokenHindi) {
        const outSp = effMode === "syllable_break"
          ? (entry.syllableBreakFallback || entry.spokenHindi)
          : entry.spokenHindi;
        return { spoken: outSp, mode: effMode, ipa: effIpa, source: "learned_global", entry };
      }
      if (entry.spokenHindi) {
        return { spoken: entry.spokenHindi, mode: effMode, ipa: effIpa, source: `curated_${entry.category || "seed"}`, entry };
      }
    }
    if (seedMeta) {
      return {
        spoken: seedMeta.spokenHindi,
        mode: seedMeta.softBreathAfter ? "soft_breath" : "nuqta",
        ipa: seedMeta.ipa || "",
        source: `seed_${seedMeta.category}`,
        entry: seedMeta,
      };
    }
    return { spoken: raw, mode: "nuqta", ipa: "", source: "display", entry: entry || null };
  }

  function exportPronunciationsJson() {
    const items = getTaughtPronunciations().map((e) => ({
      id: e.id,
      hinglish: e.hinglish || "",
      hindi: e.writtenHindi || e.hindi || "",
      urdu: e.urdu || "",
      spokenHindi: e.spokenHindi || e.hindi || "",
      syllableBreakFallback: e.syllableBreakFallback || "",
      ipa: e.ipa || "",
      softBreathAfter: Boolean(e.softBreathAfter),
      pronunciationMode: e.pronunciationMode || "nuqta",
      perVoiceOverrides: e.perVoiceOverrides || {},
      perVoiceModes: e.perVoiceModes || {},
      updatedAt: e.updatedAt || Date.now(),
    }));
    return JSON.stringify(items, null, 2);
  }

  function importPronunciationsJson(rawJson) {
    const parsed = JSON.parse(String(rawJson || "[]"));
    const arr = Array.isArray(parsed) ? parsed : (Array.isArray(parsed?.entries) ? parsed.entries : []);
    let imported = 0;
    arr.forEach((item) => {
      if (!item || typeof item !== "object") return;
      const disp = String(item.hindi || item.word || item.hinglish || "").trim();
      const sp = String(item.spokenHindi || item.pronunciation || "").trim();
      const pv = item.perVoiceOverrides && typeof item.perVoiceOverrides === "object" ? item.perVoiceOverrides : {};
      if (disp && sp) {
        teachPronunciation({
          displayWord: disp,
          spokenHindi: sp,
          scope: "all",
          hinglish: item.hinglish || "",
          urdu: item.urdu || "",
        });
        imported++;
      }
      Object.entries(pv).forEach(([vid, vSpoken]) => {
        if (disp && vid && vSpoken) {
          teachPronunciation({
            displayWord: disp,
            spokenHindi: String(vSpoken),
            voiceId: vid,
            scope: "voice",
            hinglish: item.hinglish || "",
            urdu: item.urdu || "",
          });
          if (!sp) imported++;
        }
      });
    });
    return imported;
  }

  function learnTriplet({ hinglish = "", hindi = "", urdu = "", alias = "" }) {
    let hg = String(hinglish || "").trim().toLowerCase().replace(/^[^a-z0-9]+|[^a-z0-9'-]+$/gi, "");
    let hi = String(hindi || "").trim();
    let ur = String(urdu || "").trim();
    // Strict per-script guards before saving into persistent lexicon
    if (hg && !isStrictHinglish(hg)) hg = ensureStrictScript(hg, "hinglish");
    if (hi && !isStrictHindi(hi)) hi = ensureStrictScript(hi, "hindi");
    if (ur && !isStrictUrdu(ur)) ur = ensureStrictScript(ur, "urdu");
    if (!hg && hi) hg = ensureStrictScript(hi, "hinglish");
    if (!hg && ur) hg = ensureStrictScript(ur, "hinglish");
    const rawAlias = String(alias || "").trim();
    const normAlias = rawAlias ? stripNuqta(rawAlias).toLowerCase() : "";
    if (!hg && !hi && !ur) return null;

    const hiStripped = stripNuqta(hi);
    let entry = userLexicon.find(
      (e) =>
        (hg && e.hinglish === hg) ||
        (hi && (e.hindi === hi || (hiStripped && stripNuqta(e.hindi) === hiStripped))) ||
        (ur && e.urdu === ur) ||
        (normAlias && Array.isArray(e.aliases) && e.aliases.includes(normAlias))
    );
    if (entry) {
      if (hg) entry.hinglish = hg;
      if (hi) entry.hindi = hi;
      if (ur) entry.urdu = ur;
      if (!Array.isArray(entry.aliases)) entry.aliases = [];
      if (normAlias && normAlias !== hg && normAlias !== hiStripped.toLowerCase() && normAlias !== ur && !entry.aliases.includes(normAlias)) {
        entry.aliases.unshift(normAlias);
        entry.aliases = entry.aliases.slice(0, 6);
      }
      entry.count = (entry.count || 1) + 2;
      entry.learned = true;
      entry.updatedAt = Date.now();
    } else {
      const aliases = normAlias && normAlias !== hg && normAlias !== hiStripped.toLowerCase() && normAlias !== ur ? [normAlias] : [];
      entry = { hinglish: hg, hindi: hi, urdu: ur, aliases, count: 3, learned: true, updatedAt: Date.now() };
      userLexicon.unshift(entry);
    }
    saveUserLexicon();
    return entry;
  }

  function findTripletByWord(word) {
    const raw = String(word || "").trim();
    if (!raw) return null;
    const low = raw.toLowerCase();
    const stripped = stripNuqta(raw);
    const strippedLow = stripped.toLowerCase();
    const sorted = [...userLexicon].sort((a, b) => {
      if (a.learned !== b.learned) return a.learned ? -1 : 1;
      return (b.count || 0) - (a.count || 0);
    });
    const lexHit =
      sorted.find(
        (e) =>
          e.hinglish === low ||
          e.hindi === raw ||
          e.writtenHindi === raw ||
          e.spokenHindi === raw ||
          e.urdu === raw ||
          (Array.isArray(e.aliases) && (e.aliases.includes(low) || e.aliases.includes(strippedLow)))
      ) ||
      sorted.find((e) => stripped && e.hindi && stripNuqta(e.hindi) === stripped) ||
      null;
    if (lexHit) return lexHit;

    initSpellDictionary();
    return (
      spellIndex.entries.find(
        (e) => e.hinglish === low || e.hindi === raw || e.urdu === raw || (stripped && e.hiStripped === stripped)
      ) ||
      (spellIndex.hiTypoMap.get(raw) || [])[0] ||
      (spellIndex.hgTypoMap.get(low) || [])[0] ||
      null
    );
  }

  // Called automatically by app.js after /api/transliterate so learned spellings persist
  // STRICTLY whitespace-preserving: NEVER strips, merges, or collapses spaces or adds extra words!
  function applyLearnedToText(sourceText, convertedText, targetLang) {
    if (!sourceText || !convertedText) return convertedText;
    const srcIsHindi = hasDevanagari(sourceText) && !hasLatin(sourceText);
    const srcField = srcIsHindi ? "hindi" : "hinglish";
    const learnedEntries = userLexicon.filter(
      (e) =>
        e.learned &&
        e[srcField] &&
        e[targetLang] &&
        !/\s/.test(String(e[srcField]).trim()) &&
        !/\s/.test(String(e[targetLang]).trim())
    );
    if (!learnedEntries.length) return convertedText;

    const mapBySrc = new Map();
    learnedEntries.forEach((e) => {
      const k = srcField === "hinglish"
        ? String(e.hinglish).trim().toLowerCase()
        : String(e.hindi).normalize("NFC").trim();
      if (k) mapBySrc.set(k, String(e[targetLang]).trim());
    });

    const srcLines = String(sourceText).split("\n");
    const outLines = String(convertedText).split("\n");
    for (let li = 0; li < Math.min(srcLines.length, outLines.length); li++) {
      // Preserve every single whitespace run verbatim via capturing split
      const srcParts = srcLines[li].split(/(\s+)/);
      const outParts = outLines[li].split(/(\s+)/);
      const srcWordIdxs = [];
      const outWordIdxs = [];
      for (let i = 0; i < srcParts.length; i++) {
        if (srcParts[i] && !/^\s+$/.test(srcParts[i])) srcWordIdxs.push(i);
      }
      for (let i = 0; i < outParts.length; i++) {
        if (outParts[i] && !/^\s+$/.test(outParts[i])) outWordIdxs.push(i);
      }
      if (!srcWordIdxs.length || srcWordIdxs.length !== outWordIdxs.length) continue;

      let changed = false;
      for (let wi = 0; wi < srcWordIdxs.length; wi++) {
        const sTok = srcParts[srcWordIdxs[wi]];
        const oIdx = outWordIdxs[wi];
        const oTok = outParts[oIdx];
        const cleanSrc = srcField === "hinglish"
          ? sTok.toLowerCase().replace(/^[^a-z0-9]+|[^a-z0-9'-]+$/gi, "")
          : sTok.normalize("NFC").replace(/^[।॥,.?!،؛۔؟"'()]+|[।॥,.?!،؛۔؟"'()]+$/g, "");
        if (!cleanSrc || !mapBySrc.has(cleanSrc)) continue;

        const leadPunct = oTok.match(/^[।॥,.?!،؛۔؟"'()]+/)?.[0] || "";
        const trailPunct = oTok.match(/[।॥,.?!،؛۔؟"'()]+$/)?.[0] || "";
        const learnedWord = ensureStrictScript(mapBySrc.get(cleanSrc), targetLang);
        if (learnedWord && !/\s/.test(learnedWord)) {
          const core = targetLang === "hinglish"
            ? matchCaseLike(oTok.slice(leadPunct.length, oTok.length - trailPunct.length), learnedWord)
            : learnedWord;
          outParts[oIdx] = `${leadPunct}${core}${trailPunct}`;
          changed = true;
        }
      }
      if (changed) outLines[li] = outParts.join("");
    }
    return outLines.join("\n");
  }

  // =========================================================================
  // 3. Accurate Unicode Active-Word Detection & Exact Cursor Insertion
  // =========================================================================
  function detectWordScript(word, fallbackEl) {
    const s = String(word || "");
    if (/[\u0600-\u06FF]/.test(s) && !/[\u0900-\u097F]/.test(s)) return "urdu";
    if (/[\u0900-\u097F]/.test(s)) return "hindi";
    if (/[A-Za-z]/.test(s)) return "hinglish";
    return detectEditorLang(fallbackEl);
  }

  function detectEditorLang(el) {
    if (!el) return "hindi";
    if (el.id === "convertedUrduText") return "urdu";
    if (el.id === "convertedHindiText") return "hindi";
    if (el.id === "convertedHinglishText") return "hinglish";
    if (el.id === "introStoryText") {
      const val = el.value || "";
      if (/[\u0600-\u06FF]/.test(val) && !/[\u0900-\u097F]/.test(val)) return "urdu";
      if (/[\u0900-\u097F]/.test(val)) return "hindi";
      if (/[A-Za-z]/.test(val)) return "hinglish";
      return getActiveScriptMode(activeVkbLang === "urdu" ? "urdu" : "hindi");
    }
    const val = el.value || "";
    if (/[\u0600-\u06FF]/.test(val) && !/[\u0900-\u097F]/.test(val)) return "urdu";
    if (/[\u0900-\u097F]/.test(val)) return "hindi";
    if (/[A-Za-z]/.test(val)) return "hinglish";
    return activeVkbLang === "urdu" ? "urdu" : "hindi";
  }

  function getActiveEditor() {
    if (activeEditorEl && !activeEditorEl.classList.contains("hidden") && activeEditorEl.offsetParent !== null) {
      return activeEditorEl;
    }
    const ae = document.activeElement;
    if (ae && EDITOR_IDS.includes(ae.id) && !ae.classList.contains("hidden") && ae.offsetParent !== null) {
      activeEditorEl = ae;
      return ae;
    }
    const convertedPane = $("hinglishConvertedPane");
    if (convertedPane && !convertedPane.classList.contains("hidden")) {
      for (const id of ["convertedHindiText", "convertedUrduText", "convertedHinglishText"]) {
        const el = $(id);
        if (el && !el.classList.contains("hidden")) return el;
      }
    }
    return $("rawInput");
  }

  function getWordAtCursor(el) {
    if (!el) return null;
    const text = el.value || "";
    if (!text) return null;
    const selStart = Math.max(0, Math.min(text.length, el.selectionStart ?? 0));
    const selEnd = Math.max(selStart, Math.min(text.length, el.selectionEnd ?? selStart));

    let start = selStart;
    let end = selEnd;

    if (selStart !== selEnd) {
      // User highlighted text: trim leading/trailing whitespace & punctuation cleanly
      while (start < end && !WORD_CHAR_RE.test(text[start])) start++;
      while (end > start && !WORD_CHAR_RE.test(text[end - 1])) end--;
      if (start >= end) return null;
      const selected = text.slice(start, end);
      if (/\s/.test(selected)) return null;
    } else {
      // Caret inside or right at the boundary of a word: expand to full Unicode word edges
      if (start > 0 && !WORD_CHAR_RE.test(text[start] || "") && WORD_CHAR_RE.test(text[start - 1])) {
        // Caret sits right after a word (common right after typing or clicking word end)
        end = start;
        while (start > 0 && WORD_CHAR_RE.test(text[start - 1])) start--;
      } else if (WORD_CHAR_RE.test(text[start] || "")) {
        while (start > 0 && WORD_CHAR_RE.test(text[start - 1])) start--;
        while (end < text.length && WORD_CHAR_RE.test(text[end])) end++;
      } else {
        return null;
      }
    }

    const word = text.slice(start, end).trim();
    if (!word) return null;

    const before = text.slice(0, start);
    const linesBefore = before.split(/\r?\n/);
    const lineIdx = linesBefore.length - 1;
    const linePrefix = linesBefore[lineIdx] || "";
    const wordIdx = linePrefix.trim() ? linePrefix.trim().split(/\s+/).length : 0;

    // Extract current line boundaries and short up-to-3-word context snippet around active word
    const lineStart = text.lastIndexOf("\n", Math.max(0, start - 1)) + 1;
    const nextNl = text.indexOf("\n", end);
    const lineEnd = nextNl === -1 ? text.length : nextNl;
    const lineText = text.slice(lineStart, lineEnd);

    const allLines = text.split(/\r?\n/);
    const currentLineWords = (allLines[lineIdx] || "").trim().split(/\s+/).filter(Boolean);
    const snippetStart = Math.max(0, wordIdx - 1);
    const snippetEnd = Math.min(currentLineWords.length, wordIdx + 2);
    const contextSnippet = currentLineWords.slice(snippetStart, snippetEnd).join(" ").trim() || word;

    return {
      el,
      start,
      end,
      lineStart,
      lineEnd,
      lineText,
      word,
      contextSnippet,
      lineIdx,
      wordIdx,
      lang: detectWordScript(word, el),
    };
  }

  function getKeyboardInsertTarget() {
    if (keyboardTargetEl && !keyboardTargetEl.classList.contains("hidden") && keyboardTargetEl.offsetParent !== null) {
      return keyboardTargetEl;
    }
    return getActiveEditor();
  }

  function insertTextAtCursor(textToInsert) {
    const el = getKeyboardInsertTarget();
    if (!el) return;
    el.focus();
    const start = el.selectionStart ?? el.value.length;
    const end = el.selectionEnd ?? start;
    if (typeof el.setRangeText === "function") {
      el.setRangeText(textToInsert, start, end, "end");
    } else {
      el.value = el.value.slice(0, start) + textToInsert + el.value.slice(end);
      const nextPos = start + textToInsert.length;
      if (typeof el.setSelectionRange === "function") el.setSelectionRange(nextPos, nextPos);
    }
    el.dispatchEvent(new Event("input", { bubbles: true }));
    if (EDITOR_IDS.includes(el.id)) {
      refreshPredictionsForEditor(el);
    }
  }

  function backspaceAtCursor() {
    const el = getKeyboardInsertTarget();
    if (!el) return;
    el.focus();
    const start = el.selectionStart ?? el.value.length;
    const end = el.selectionEnd ?? start;
    if (start !== end) {
      if (typeof el.setRangeText === "function") el.setRangeText("", start, end, "end");
      else el.value = el.value.slice(0, start) + el.value.slice(end);
    } else if (start > 0) {
      if (typeof el.setRangeText === "function") el.setRangeText("", start - 1, start, "end");
      else el.value = el.value.slice(0, start - 1) + el.value.slice(start);
    }
    el.dispatchEvent(new Event("input", { bubbles: true }));
    if (EDITOR_IDS.includes(el.id)) {
      refreshPredictionsForEditor(el);
    }
  }

  function announceStatus(msg) {
    const live = $("editorImeLiveStatus");
    if (live) live.textContent = msg;
  }

  // =========================================================================
  // 4. Auto Cross-Sync Across Hinglish <-> Hindi <-> Urdu (Strict Script Guard)
  // =========================================================================
  function getTextareaExpectedScript(textarea) {
    if (!textarea) return null;
    if (textarea.id === "convertedHinglishText") return "hinglish";
    if (textarea.id === "convertedHindiText") return "hindi";
    if (textarea.id === "convertedUrduText") return "urdu";
    if (textarea.id === "rawInput") {
      const splitOpen = $("hinglishConvertedPane") && !$("hinglishConvertedPane").classList.contains("hidden");
      const val = textarea.value || "";
      const latinCount = (val.match(/[A-Za-z]/g) || []).length;
      const devCount = (val.match(/[\u0900-\u097F]/g) || []).length;
      const urCount = (val.match(/[\u0600-\u06FF]/g) || []).length;
      if (splitOpen && latinCount >= 2) return "hinglish";
      if (latinCount > 0 && latinCount >= devCount && latinCount >= urCount) return "hinglish";
      if (urCount > 0 && urCount >= devCount) return "urdu";
      if (devCount > 0) return "hindi";
      return getActiveScriptMode("hindi");
    }
    return null;
  }

  // Called ONLY on explicit 1-click spelling suggestion selection (never mid-keystroke).
  // Delegates actual cross-pane text syncing to app.js's whitespace-preserving bidirectional sync
  // so spaces are never removed and word indices never collide or duplicate words.
  function crossSyncWordEdit(ctx, editedWord) {
    if (!ctx || !editedWord) return;
    const cleanEdited = editedWord.replace(/[।॥,.?!،؛۔؟]+$/g, "").trim();
    if (!cleanEdited || /\s/.test(cleanEdited)) return;

    const existing = findTripletByWord(cleanEdited) || findTripletByWord(ctx.word);
    const editedLang = detectWordScript(cleanEdited, ctx.el);

    const hgWord = ensureStrictScript(
      editedLang === "hinglish"
        ? cleanEdited
        : (existing && isStrictHinglish(existing.hinglish) ? existing.hinglish : cleanEdited),
      "hinglish",
      existing
    );
    const hiWord = ensureStrictScript(
      editedLang === "hindi"
        ? cleanEdited
        : (existing && isStrictHindi(existing.hindi) ? existing.hindi : cleanEdited),
      "hindi",
      existing
    );
    const urWord = ensureStrictScript(
      editedLang === "urdu"
        ? cleanEdited
        : (existing && isStrictUrdu(existing.urdu) ? existing.urdu : (hiWord || cleanEdited)),
      "urdu",
      existing
    );

    if (hgWord && hiWord && !/\s/.test(hgWord) && !/\s/.test(hiWord)) {
      learnTriplet({ hinglish: hgWord, hindi: hiWord, urdu: urWord, alias: ctx.word !== cleanEdited ? ctx.word : "" });
    }
    if (ctx.el && typeof window.triggerBidirectionalScriptSync === "function") {
      window.triggerBidirectionalScriptSync(ctx.el);
    }
  }

  // =========================================================================
  // 5. Real Hindustani Dictionary Spell-Checker (Hindi / Urdu / Hinglish)
  // =========================================================================
  const spellIndex = {
    ready: false,
    entries: [],
    exactHi: new Set(),
    exactHg: new Set(),
    exactUr: new Set(),
    hiTypoMap: new Map(),
    hiStrippedMap: new Map(),
    hiPhonMap: new Map(),
    hgTypoMap: new Map(),
    hgPhonMap: new Map(),
    urPhonMap: new Map(),
  };

  function hindiPhoneticKey(word) {
    return stripNuqta(String(word || "").normalize("NFC"))
      .replace(/ी/g, "ि")
      .replace(/ू/g, "ु")
      .replace(/ै/g, "े")
      .replace(/ौ/g, "ो")
      .replace(/ँ/g, "ं")
      .replace(/[शष]/g, "स")
      .replace(/व/g, "ब")
      .replace(/छ/g, "च")
      .replace(/ण/g, "न")
      .replace(/्/g, "")
      .replace(/(.)\1+/g, "$1")
      .trim();
  }

  function hinglishPhoneticKey(word) {
    return String(word || "")
      .toLowerCase()
      .replace(/[^a-z-]/g, "")
      .replace(/chh/g, "ch")
      .replace(/ph/g, "f")
      .replace(/sh/g, "s")
      .replace(/kh/g, "k")
      .replace(/gh/g, "g")
      .replace(/q/g, "k")
      .replace(/z/g, "j")
      .replace(/v/g, "w")
      .replace(/ee|ea|ey|y/g, "i")
      .replace(/oo|ou/g, "u")
      .replace(/aa/g, "a")
      .replace(/ei|ai/g, "e")
      .replace(/([a-z])\1+/g, "$1")
      .trim();
  }

  function urduPhoneticKey(word) {
    return String(word || "")
      .normalize("NFC")
      .replace(/[صث]/g, "س")
      .replace(/[ذضظ]/g, "ز")
      .replace(/ط/g, "ت")
      .replace(/ح/g, "ہ")
      .replace(/ق/g, "ک")
      .replace(/ي/g, "ی")
      .replace(/ة/g, "ہ")
      .replace(/آ/g, "ا")
      .trim();
  }

  function pushMapArr(map, key, val) {
    if (!key) return;
    let arr = map.get(key);
    if (!arr) {
      arr = [];
      map.set(key, arr);
    }
    if (!arr.includes(val)) arr.push(val);
  }

  function initSpellDictionary() {
    if (spellIndex.ready) return;
    spellIndex.ready = true;
    const rawRows = Array.isArray(window.MEHFIL_SPELL_DICT) ? window.MEHFIL_SPELL_DICT : [];
    const seenHi = new Set();

    const addDictRow = (hi, hg, ur, vhgList = [], whiList = []) => {
      const cleanHi = String(hi || "").normalize("NFC").trim();
      const cleanHg = String(hg || "").trim().toLowerCase();
      const cleanUr = String(ur || "").normalize("NFC").trim();
      if (!cleanHi && !cleanHg && !cleanUr) return;
      if (cleanHi && seenHi.has(cleanHi)) return;
      if (cleanHi) seenHi.add(cleanHi);

      const rec = {
        hindi: cleanHi,
        hinglish: isStrictHinglish(cleanHg) ? cleanHg : "",
        urdu: isStrictUrdu(cleanUr) ? cleanUr : "",
        spokenHindi: cleanHi,
        hiStripped: cleanHi ? stripNuqta(cleanHi) : "",
        hiPhon: cleanHi ? hindiPhoneticKey(cleanHi) : "",
        hgPhon: isStrictHinglish(cleanHg) ? hinglishPhoneticKey(cleanHg) : "",
        urPhon: isStrictUrdu(cleanUr) ? urduPhoneticKey(cleanUr) : "",
      };
      spellIndex.entries.push(rec);

      if (rec.hindi && isStrictHindi(rec.hindi)) {
        spellIndex.exactHi.add(rec.hindi);
        pushMapArr(spellIndex.hiStrippedMap, rec.hiStripped, rec);
        pushMapArr(spellIndex.hiPhonMap, rec.hiPhon, rec);
      }
      if (rec.hinglish) {
        spellIndex.exactHg.add(rec.hinglish);
        pushMapArr(spellIndex.hgPhonMap, rec.hgPhon, rec);
      }
      if (rec.urdu) {
        spellIndex.exactUr.add(rec.urdu);
        pushMapArr(spellIndex.urPhonMap, rec.urPhon, rec);
      }

      vhgList.forEach((v) => {
        const cv = String(v || "").trim().toLowerCase();
        if (cv && isStrictHinglish(cv) && cv !== rec.hinglish) {
          pushMapArr(spellIndex.hgTypoMap, cv, rec);
          pushMapArr(spellIndex.hgPhonMap, hinglishPhoneticKey(cv), rec);
        }
      });
      whiList.forEach((w) => {
        const cw = String(w || "").normalize("NFC").trim();
        if (cw && isStrictHindi(cw) && cw !== rec.hindi) {
          pushMapArr(spellIndex.hiTypoMap, cw, rec);
          pushMapArr(spellIndex.hiPhonMap, hindiPhoneticKey(cw), rec);
        }
      });
    };

    rawRows.forEach((row) => {
      if (!Array.isArray(row)) return;
      const [hi, hg, ur, vhgCsv, whiCsv] = row;
      const vhg = vhgCsv ? String(vhgCsv).split(",").filter(Boolean) : [];
      const whi = whiCsv ? String(whiCsv).split(",").filter(Boolean) : [];
      addDictRow(hi, hg, ur, vhg, whi);
    });

    // Also index curated seeds in case hindustani_spell_dict.js isn't loaded in unit harness
    SEED_TRIPLETS.forEach((s) => {
      addDictRow(s.hindi, s.hinglish, s.urdu, s.aliases || [], s.writtenHindi && s.writtenHindi !== s.hindi ? [s.writtenHindi] : []);
    });
  }

  function isKnownCorrectDictionaryWord(word, targetScript) {
    initSpellDictionary();
    const raw = String(word || "").normalize("NFC").trim();
    if (!raw) return false;
    if (targetScript === "hinglish") {
      const low = raw.toLowerCase();
      if (spellIndex.hgTypoMap.has(low) && !spellIndex.exactHg.has(low)) return false;
      return spellIndex.exactHg.has(low) || userLexicon.some((e) => e.learned && e.hinglish === low);
    }
    if (targetScript === "urdu") {
      return spellIndex.exactUr.has(raw) || userLexicon.some((e) => e.learned && e.urdu === raw);
    }
    if (spellIndex.hiTypoMap.has(raw) && !spellIndex.exactHi.has(raw)) return false;
    return spellIndex.exactHi.has(raw) || userLexicon.some((e) => e.learned && e.hindi === raw);
  }

  function lookupDictionaryCorrections(word, targetScript, limit = 8) {
    initSpellDictionary();
    const raw = String(word || "").normalize("NFC").trim();
    const low = raw.toLowerCase();
    const stripped = stripNuqta(raw);
    const out = [];
    const seen = new Set([targetScript === "hinglish" ? low : raw]);

    const pushRec = (rec, tag) => {
      if (!rec) return;
      const txt = targetScript === "hinglish" ? rec.hinglish : (targetScript === "urdu" ? rec.urdu : rec.hindi);
      if (!txt || !matchesStrictScript(txt, targetScript)) return;
      const dk = targetScript === "hinglish" ? txt.toLowerCase() : txt;
      if (seen.has(dk)) return;
      seen.add(dk);
      out.push({
        text: targetScript === "hinglish" ? matchCaseLike(raw, txt) : txt,
        tag,
        triplet: rec,
        spokenHindi: rec.spokenHindi || rec.hindi || txt,
      });
    };

    if (targetScript === "hindi") {
      // 1. Exact known typo / nuqta / vowel trap correction (e.g. जमाना->ज़माना, चुपना->छुपना, सुकुन->सुकून)
      (spellIndex.hiTypoMap.get(raw) || []).forEach((r) => pushRec(r, "✓ Correct"));
      (spellIndex.hiStrippedMap.get(stripped) || []).forEach((r) => pushRec(r, "Nuqta"));
      // 2. Phonetic-key real dictionary matches (matra/nuqta/consonant confusion fixes)
      const pk = hindiPhoneticKey(raw);
      (spellIndex.hiPhonMap.get(pk) || []).forEach((r) => pushRec(r, "✓ Spelling"));
      // 3. Weighted edit distance across entire 944-word dictionary (skip when already a valid dictionary word)
      if (!isKnownCorrectDictionaryWord(raw, targetScript) && out.length < limit && stripped.length >= 2) {
        const scored = [];
        const maxDist = stripped.length <= 3 ? 1 : 2;
        for (const r of spellIndex.entries) {
          if (!r.hindi || r.hindi === raw) continue;
          if (Math.abs(r.hiStripped.length - stripped.length) > maxDist) continue;
          const d = levenshtein(stripped, r.hiStripped);
          if (d <= maxDist) {
            const sameStart = r.hiStripped[0] === stripped[0] ? 0 : 0.4;
            const prefixBonus = r.hiStripped.startsWith(stripped) || stripped.startsWith(r.hiStripped) ? -0.35 : 0;
            scored.push({ r, score: d + sameStart + prefixBonus });
          }
        }
        scored.sort((a, b) => a.score - b.score);
        scored.slice(0, limit).forEach(({ r }) => pushRec(r, "Dictionary"));
      }
    } else if (targetScript === "hinglish") {
      // 1. Exact typo / non-standard Hinglish variant -> canonical Hinglish (e.g. intzar->intezaar, khamosi->khamoshi, mohabat->mohabbat)
      (spellIndex.hgTypoMap.get(low) || []).forEach((r) => pushRec(r, "✓ Correct"));
      // 2. Phonetic-key real dictionary matches (handles missing/extra vowels, double letters, z/j, ph/f, sh/s)
      const pk = hinglishPhoneticKey(low);
      (spellIndex.hgPhonMap.get(pk) || []).forEach((r) => pushRec(r, "✓ Spelling"));
      // 3. Weighted edit distance across entire 944-word dictionary (skip when already a valid dictionary word)
      if (!isKnownCorrectDictionaryWord(raw, targetScript) && out.length < limit && low.length >= 2) {
        const scored = [];
        const maxDist = low.length <= 3 ? 1 : 2;
        for (const r of spellIndex.entries) {
          if (!r.hinglish || r.hinglish === low) continue;
          if (Math.abs(r.hinglish.length - low.length) > maxDist + 1) continue;
          const d = levenshtein(low, r.hinglish);
          const pd = pk && r.hgPhon ? levenshtein(pk, r.hgPhon) : d;
          const bestD = Math.min(d, pd + 0.3);
          if (bestD <= maxDist) {
            const sameStart = r.hinglish[0] === low[0] ? 0 : 0.45;
            const prefixBonus = r.hinglish.startsWith(low) ? -0.35 : 0;
            scored.push({ r, score: bestD + sameStart + prefixBonus });
          }
        }
        scored.sort((a, b) => a.score - b.score);
        scored.slice(0, limit).forEach(({ r }) => pushRec(r, "Dictionary"));
      }
    } else if (targetScript === "urdu") {
      // 1. Urdu homophone phonetic-key dictionary matches (س/ص/ث, ز/ذ/ض/ظ, ت/ط, ک/ق, ہ/ح)
      const pk = urduPhoneticKey(raw);
      (spellIndex.urPhonMap.get(pk) || []).forEach((r) => pushRec(r, "✓ Correct"));
      // 2. Edit-distance matches across Urdu dictionary entries (skip when already a valid dictionary word)
      if (!isKnownCorrectDictionaryWord(raw, targetScript) && out.length < limit && raw.length >= 2) {
        const scored = [];
        const maxDist = raw.length <= 3 ? 1 : 2;
        for (const r of spellIndex.entries) {
          if (!r.urdu || r.urdu === raw) continue;
          if (Math.abs(r.urdu.length - raw.length) > maxDist) continue;
          const d = levenshtein(raw, r.urdu);
          if (d <= maxDist) {
            const sameStart = r.urdu[0] === raw[0] ? 0 : 0.4;
            scored.push({ r, score: d + sameStart });
          }
        }
        scored.sort((a, b) => a.score - b.score);
        scored.slice(0, limit).forEach(({ r }) => pushRec(r, "Dictionary"));
      }
    }

    return out.slice(0, limit);
  }

  function generateConservativeOrthographyFallback(word, targetScript) {
    // Only used when a brand-new unseen word has zero hits in the 944-word dictionary
    const out = [];
    const seen = new Set([word, word.toLowerCase()]);
    const push = (w, tag) => {
      if (w && matchesStrictScript(w, targetScript) && !seen.has(w)) {
        seen.add(w);
        out.push({ text: w, tag, learned: false, spokenHindi: targetScript === "hindi" ? w : (ensureStrictScript(w, "hindi") || w) });
      }
    };
    if (targetScript === "hindi") {
      const nuqtaPairs = [["क", "क़"], ["ख", "ख़"], ["ग", "ग़"], ["ज", "ज़"], ["फ", "फ़"]];
      for (const [plain, nuqta] of nuqtaPairs) {
        if (word.includes(plain) && !word.includes(nuqta)) push(word.replace(plain, nuqta), "Nuqta");
        if (out.length >= 3) break;
      }
      if (/-ए-/.test(word)) push(word.replace(/-ए-/g, "े "), "Izafat");
      if (word.includes("ं")) push(word.replace("ं", "ँ"), "Bindu");
    } else if (targetScript === "urdu") {
      const swaps = [["س", "ص"], ["ز", "ذ"], ["ت", "ط"], ["ک", "ق"], ["ہ", "ح"]];
      for (const [a, b] of swaps) {
        if (word.includes(a)) push(word.replace(a, b), "Urdu");
        if (out.length >= 3) break;
      }
    }
    return out;
  }

  function getActiveScriptMode(fallbackLang) {
    if ($("scriptModeBtnUrdu")?.getAttribute("aria-pressed") === "true") return "urdu";
    if ($("scriptModeBtnHinglish")?.getAttribute("aria-pressed") === "true") return "hinglish";
    if ($("scriptModeBtnHindi")?.getAttribute("aria-pressed") === "true") return "hindi";
    return fallbackLang || "hindi";
  }

  function resolvePredictionTargetScript(ctx) {
    if (!ctx) return getActiveScriptMode("hindi");
    if (ctx.el) {
      if (ctx.el.id === "convertedHinglishText") return "hinglish";
      if (ctx.el.id === "convertedHindiText") return "hindi";
      if (ctx.el.id === "convertedUrduText") return "urdu";
    }
    if (ctx.lang === "hinglish") return "hinglish";
    if (ctx.lang === "urdu") return "urdu";
    if (ctx.lang === "hindi") return "hindi";
    return getActiveScriptMode("hindi");
  }

  function buildPredictionsForContext(ctx) {
    if (!ctx || !ctx.word) return [];
    initSpellDictionary();
    const MAX_OPTIONS = 8;
    const word = ctx.word;
    const low = word.toLowerCase();
    const stripped = stripNuqta(word);
    const strippedLow = stripped.toLowerCase();
    const targetScript = resolvePredictionTargetScript(ctx);
    const wordIsCorrect = isKnownCorrectDictionaryWord(word, targetScript);
    ctx.isSpellingCorrect = wordIsCorrect;

    const candidates = [];
    const seen = new Set();

    const add = (text, tag, learned, triplet = null, spokenOverride = "") => {
      let clean = String(text || "").trim();
      if (!clean) return;
      // STRICT SCRIPT LOCK: never allow mixed-script chips
      if (!matchesStrictScript(clean, targetScript)) return;
      if (targetScript === "hinglish") clean = matchCaseLike(word, clean);
      // NEVER repeat the exact word the user already typed!
      const isSameAsTyped = targetScript === "hinglish"
        ? clean.toLowerCase() === low
        : clean === word;
      if (isSameAsTyped) return;

      const dedupeKey = targetScript === "hinglish" ? clean.toLowerCase() : clean;
      if (seen.has(dedupeKey)) return;
      seen.add(dedupeKey);

      const resolvedSpoken =
        String(spokenOverride || "").trim() ||
        (triplet && (triplet.spokenHindi || triplet.hindi)) ||
        ensureStrictScript(clean, "hindi", triplet) ||
        clean;
      candidates.push({
        text: clean,
        tag,
        learned: Boolean(learned),
        triplet,
        spokenHindi: resolvedSpoken,
        script: targetScript,
      });
    };

    const sortedLex = [...userLexicon].sort((a, b) => {
      if (a.learned !== b.learned) return a.learned ? -1 : 1;
      if (a.learned && b.learned && (b.updatedAt || 0) !== (a.updatedAt || 0)) {
        return (b.updatedAt || 0) - (a.updatedAt || 0);
      }
      return (b.count || 0) - (a.count || 0);
    });

    const addLearnedTriplet = (e) => {
      if (targetScript === "hinglish" && e.hinglish) {
        add(e.hinglish, "★ Learned", true, e, e.spokenHindi || e.hindi);
      } else if (targetScript === "urdu" && e.urdu) {
        add(e.urdu, "★ Learned", true, e, e.spokenHindi || e.hindi);
      } else if (targetScript === "hindi" && e.hindi) {
        add(e.hindi, "★ Learned", true, e, e.spokenHindi || e.hindi);
      }
    };

    // Priority 1: User's own learned spelling corrections (exact, nuqta-loose, alias, or fuzzy <= 1)
    for (const e of sortedLex) {
      if (!e.learned) break;
      const isHit =
        (targetScript === "hinglish" && (e.hinglish === low || (e.aliases || []).includes(low) || (low.length >= 3 && e.hinglish && levenshtein(low, e.hinglish) <= 1))) ||
        (targetScript === "hindi" && (e.hindi === word || stripNuqta(e.hindi) === stripped || (e.aliases || []).includes(strippedLow) || (stripped.length >= 3 && e.hindi && levenshtein(stripped, stripNuqta(e.hindi)) <= 1))) ||
        (targetScript === "urdu" && (e.urdu === word || (e.aliases || []).includes(word) || (word.length >= 3 && e.urdu && levenshtein(word, e.urdu) <= 1)));
      if (isHit) addLearnedTriplet(e);
      if (candidates.length >= MAX_OPTIONS) break;
    }

    // Priority 2: Real 944-Word Hindustani Dictionary Spell-Check Corrections!
    // (When misspelled/missing nuqta, shows verified correct spellings FIRST!)
    const dictHits = lookupDictionaryCorrections(word, targetScript, MAX_OPTIONS);
    for (const dh of dictHits) {
      add(dh.text, dh.tag, false, dh.triplet, dh.spokenHindi);
      if (candidates.length >= MAX_OPTIONS) break;
    }

    // Priority 3: Curated Poetic Dictionary Inflections / Spoken Forms / Synonyms (NEVER repeating typed word!)
    if (candidates.length < MAX_OPTIONS) {
      const seedMatch = SEED_TRIPLETS.find(
        (s) =>
          (targetScript === "hindi" && (s.hindi === word || s.writtenHindi === word || stripNuqta(s.hindi) === stripped)) ||
          (targetScript === "hinglish" && (s.hinglish === low || (s.aliases || []).includes(low))) ||
          (targetScript === "urdu" && s.urdu === word)
      );
      if (seedMatch && targetScript === "hindi") {
        if (seedMatch.hindi && seedMatch.hindi !== word) add(seedMatch.hindi, "✓ Correct", false, seedMatch, seedMatch.spokenHindi);
        if (seedMatch.spokenHindi && seedMatch.spokenHindi !== word) {
          const spTag = seedMatch.category === "izafat" ? "Izafat" : (seedMatch.category === "vowel_flow" ? "Flow" : (seedMatch.category === "schwa" ? "Spoken" : "Nuqta"));
          add(seedMatch.spokenHindi, spTag, false, seedMatch, seedMatch.spokenHindi);
        }
      }
      const family = POETIC_CADENCE_FAMILIES.find(
        (f) => f.keys.includes(low) || f.keys.includes(word) || f.keys.includes(stripped)
      );
      if (family && Array.isArray(family[targetScript])) {
        for (const item of family[targetScript]) {
          add(item.text, item.tag, false, findTripletByWord(item.text), item.spoken);
          if (candidates.length >= MAX_OPTIONS) break;
        }
      }
    }

    // Priority 4: Conservative orthography fallback ONLY if an unseen word had < 2 dictionary matches
    if (candidates.length < 2) {
      const fallback = generateConservativeOrthographyFallback(word, targetScript);
      for (const v of fallback) {
        add(v.text, v.tag, false, null, v.spokenHindi || "");
        if (candidates.length >= MAX_OPTIONS) break;
      }
    }

    return candidates.slice(0, MAX_OPTIONS);
  }

  const MAX_CLIENT_DICT_CACHE = 100;
  const dictLookupCache = new Map();
  let dictLookupTimer = null;
  let dictLookupAbort = null;
  let lookupSeq = 0;

  function _setClientDictCache(key, val) {
    if (!key) return;
    if (dictLookupCache.has(key)) dictLookupCache.delete(key);
    dictLookupCache.set(key, val);
    while (dictLookupCache.size > MAX_CLIENT_DICT_CACHE) {
      const oldest = dictLookupCache.keys().next().value;
      if (oldest === undefined) break;
      dictLookupCache.delete(oldest);
    }
  }

  function _invalidateClientDictCache() {
    dictLookupCache.clear();
  }

  function _formatSourceBadgeLabel(source, fallbackTag = "Dict") {
    const src = String(source || "").trim().toLowerCase();
    if (src === "trained_tts" || src === "owner_overlay" || src === "synced_user" || src === "saved") return "Saved";
    if (src === "r2_dict" || src === "dict") return "Dict";
    if (src === "online_free" || src === "web") return "Web";
    if (src === "ai_cache" || src === "gemini" || src === "ai") return "AI";
    return fallbackTag;
  }

  function _getActiveStudioVoiceId() {
    const quick = document.getElementById("voiceQuickSelect")?.value;
    return String(quick || "").trim();
  }

  function _pickSpokenForVoiceOrScript(payload, targetScript = "", voiceId = "") {
    if (!payload || typeof payload !== "object") return "";
    const vid = String(voiceId || _getActiveStudioVoiceId() || "").toLowerCase();
    const sc = String(targetScript || "").toLowerCase();
    const spHi = String(payload.spoken_hi || payload.spokenHindi || payload.overrides?.["hi-IN"] || "").trim();
    const spUr = String(payload.spoken_ur || payload.urdu || payload.overrides?.["ur-PK"] || "").trim();
    const spEn = String(payload.spoken_en || payload.hinglish || payload.overrides?.["en-IN"] || "").trim();
    if (sc === "urdu" || vid.startsWith("ur-") || /\b(kabir|salman|gul|uzma|asad)\b/.test(vid)) {
      return spUr || spHi || "";
    }
    if (sc === "hinglish" || vid.startsWith("en-") || /\b(aarav|ananya|neerja|prabhat)\b/.test(vid)) {
      return spEn || spHi || "";
    }
    return spHi || spUr || spEn || "";
  }

  function _updateSpokenHintUi(ctx) {
    const hintBadge = $("rewriteSpokenHint");
    if (!hintBadge) return;
    if (!ctx || !ctx.word) {
      hintBadge.textContent = "";
      hintBadge.classList.add("hidden");
      return;
    }
    const targetScript = resolvePredictionTargetScript(ctx);
    const activeVoice = _getActiveStudioVoiceId();
    const payload = ctx.dictPayload || (currentPredictions[0] ? {
      display_word: currentPredictions[0].display_word || currentPredictions[0].text,
      spoken_hi: currentPredictions[0].spoken_hi || currentPredictions[0].triplet?.spokenHindi || "",
      spoken_ur: currentPredictions[0].spoken_ur || currentPredictions[0].triplet?.urdu || "",
      spoken_en: currentPredictions[0].spoken_en || currentPredictions[0].triplet?.hinglish || "",
    } : null);
    const spoken = _pickSpokenForVoiceOrScript(payload, targetScript, activeVoice);
    if (spoken) {
      hintBadge.textContent = `Spoken as: ${spoken}`;
      hintBadge.title = `TTS engine reads "${spoken}" (${activeVoice || targetScript})`;
      hintBadge.classList.remove("hidden");
    } else {
      hintBadge.textContent = "";
      hintBadge.classList.add("hidden");
    }
  }

  function _normalizeComparableWord(w, targetScript = "") {
    const clean = String(w || "").normalize("NFC").replace(/[।॥,.?!;:—–\-،؛۔؟\s]+/g, "").trim();
    if (!clean) return "";
    if (targetScript === "urdu") return clean.replace(/[\u064B-\u065F\u0670]/g, "");
    if (targetScript === "hinglish") return clean.toLowerCase();
    return stripNuqta(clean).toLowerCase();
  }

  function _sameNormalizedBaseWord(a, b, targetScript = "") {
    const na = _normalizeComparableWord(a, targetScript);
    const nb = _normalizeComparableWord(b, targetScript);
    return Boolean(na && nb && na === nb);
  }

  function _mergeDictHitIntoPredictions(ctx, dictRes) {
    if (!ctx || !dictRes || !dictRes.success) return [];
    const targetScript = resolvePredictionTargetScript(ctx);
    const dispWord = String(dictRes.display_word || dictRes.canonical || dictRes.hindi || "").trim();
    const rawMeaningCue = String(dictRes.meaning_cue || dictRes.meaning || "").trim();
    const matchesCtxWord = _sameNormalizedBaseWord(dispWord || dictRes.word, ctx.word, targetScript);
    const meaningCue = matchesCtxWord ? rawMeaningCue : "";
    const spokenHi = String(dictRes.spoken_hi || dictRes.overrides?.["hi-IN"] || dictRes.spokenHindi || dispWord).trim();
    const spokenUr = String(dictRes.spoken_ur || dictRes.overrides?.["ur-PK"] || dictRes.urdu || "").trim();
    const spokenEn = String(dictRes.spoken_en || dictRes.overrides?.["en-IN"] || dictRes.hinglish || "").trim();

    ctx.dictMeaning = meaningCue;
    ctx.dictMiss = dictRes.found === false;
    ctx.dictSource = dictRes.source || "";
    ctx.dictPayload = {
      display_word: dispWord,
      meaning_cue: meaningCue,
      ipa: String(dictRes.ipa || "").trim(),
      spoken_hi: spokenHi,
      spoken_ur: spokenUr,
      spoken_en: spokenEn,
    };

    const base = buildPredictionsForContext(ctx);
    const seen = new Set(base.map((p) => (targetScript === "hinglish" ? p.text.toLowerCase() : p.text)));
    const extra = [];

    const pushSuggestionObj = (sug, idxHint = 0) => {
      if (!sug || typeof sug !== "object") return;
      const candHi = String(sug.spoken_hi || spokenHi || "").trim();
      const candUr = String(sug.spoken_ur || spokenUr || "").trim();
      const candEn = String(sug.spoken_en || spokenEn || "").trim();
      const candDisp = String(sug.display_word || dispWord || "").trim();
      const candIpa = String(sug.ipa || dictRes.ipa || "").trim();
      const sameAsDictTarget = _sameNormalizedBaseWord(candDisp, dispWord || ctx.word, targetScript);
      const candMeaning = String(sug.meaning || sug.meaning_cue || (sameAsDictTarget ? meaningCue : "")).trim();
      const candSrc = String(sug.source || dictRes.source || "").trim();
      const badgeLabel = _formatSourceBadgeLabel(sug.source_label || candSrc, "Dict");

      let insertTxt = candDisp;
      if (targetScript === "urdu") {
        insertTxt = hasUrdu(candDisp)
          ? candDisp
          : (candUr ? candUr.replace(/[\u064B-\u065F\u0670]/g, "") || candUr : "");
      } else if (targetScript === "hinglish") {
        if (!hasHindi(candDisp) && !hasUrdu(candDisp) && /[A-Za-z]/.test(candDisp)) {
          insertTxt = candDisp;
        } else {
          insertTxt = candEn;
        }
      } else if (targetScript === "hindi") {
        insertTxt = hasHindi(candDisp) ? candDisp : candHi;
      }

      const clean = String(insertTxt || "").trim();
      if (!clean) return;
      if (clean === ctx.word && idxHint > 0) return;
      if (!matchesStrictScript(clean, targetScript)) return;
      const k = targetScript === "hinglish" ? clean.toLowerCase() : clean;
      if (seen.has(k)) return;
      seen.add(k);
      extra.push({
        text: clean,
        display_word: candDisp || clean,
        ipa: candIpa,
        meaning: candMeaning,
        meaning_cue: candMeaning,
        spoken_hi: candHi || (targetScript === "hindi" ? clean : ""),
        spoken_ur: candUr || (targetScript === "urdu" ? clean : ""),
        spoken_en: candEn || (targetScript === "hinglish" ? clean : ""),
        tag: badgeLabel,
        source: candSrc || "r2_dict",
        sourceLabel: badgeLabel,
        learned: candSrc === "trained_tts" || candSrc === "owner_overlay",
        triplet: {
          hindi: hasHindi(candDisp) ? candDisp : (candHi || clean),
          spokenHindi: candHi || clean,
          urdu: candUr,
          hinglish: candEn || (targetScript === "hinglish" ? clean : ""),
        },
        spokenHindi: candHi || clean,
        overrides: { "hi-IN": candHi, "ur-PK": candUr, "en-IN": candEn },
        script: targetScript,
      });
    };

    const sugList = Array.isArray(dictRes.suggestions) ? dictRes.suggestions : [];
    if (dictRes.found !== false) {
      sugList.forEach((s, i) => pushSuggestionObj(s, i));
      if (!sugList.length && dispWord) {
        pushSuggestionObj({
          display_word: dispWord,
          ipa: dictRes.ipa || "",
          meaning: meaningCue,
          spoken_hi: spokenHi,
          spoken_ur: spokenUr,
          spoken_en: spokenEn,
          source: dictRes.source || "r2_dict",
        }, 0);
      }
    }

    const baseMerged = base.map((item) => ({
      ...item,
      display_word: item.display_word || item.text,
      ipa: item.ipa || "",
      source: item.source || (item.learned ? "trained_tts" : "local"),
      sourceLabel: _formatSourceBadgeLabel(item.source || (item.learned ? "trained_tts" : ""), item.tag || "Dict"),
      meaning_cue: item.meaning_cue || (_sameNormalizedBaseWord(item.text, dispWord || ctx.word, targetScript) ? meaningCue : ""),
      spoken_hi: item.spoken_hi || item.triplet?.spokenHindi || spokenHi || item.text,
      spoken_ur: item.spoken_ur || item.triplet?.urdu || spokenUr || "",
      spoken_en: item.spoken_en || item.triplet?.hinglish || spokenEn || "",
    }));
    return [...extra, ...baseMerged].slice(0, 8);
  }

  function _scheduleAsyncDictLookup(ctx, currentPreds) {
    if (!ctx || !ctx.word || String(ctx.word).trim().length < 2) return;
    const targetScript = resolvePredictionTargetScript(ctx);
    const cacheKey = `${ctx.word.trim().toLowerCase()}|${targetScript}`;
    if (dictLookupCache.has(cacheKey)) {
      const cached = dictLookupCache.get(cacheKey);
      ctx.dictMeaning = cached?.meaning_cue || cached?.meaning || "";
      ctx.dictMiss = cached?.found === false;
      ctx.dictSource = cached?.source || "";
      ctx.dictPayload = {
        display_word: cached?.display_word || ctx.word,
        meaning_cue: cached?.meaning_cue || cached?.meaning || "",
        ipa: cached?.ipa || "",
        spoken_hi: cached?.spoken_hi || "",
        spoken_ur: cached?.spoken_ur || "",
        spoken_en: cached?.spoken_en || "",
      };
      return;
    }

    clearTimeout(dictLookupTimer);
    if (dictLookupAbort) {
      try { dictLookupAbort.abort(); } catch {}
      dictLookupAbort = null;
    }
    const seq = ++lookupSeq;
    const wordSnap = ctx.word;
    dictLookupTimer = setTimeout(async () => {
      const controller = typeof AbortController === "function" ? new AbortController() : null;
      dictLookupAbort = controller;
      try {
        const res = await fetch(
          `/api/rewrite/lookup?word=${encodeURIComponent(wordSnap)}&script=${encodeURIComponent(targetScript)}`,
          { method: "GET", credentials: "same-origin", signal: controller ? controller.signal : undefined }
        );
        if (!res.ok) return;
        const data = await res.json();
        _setClientDictCache(cacheKey, data);
        if (seq !== lookupSeq || !currentWordCtx || currentWordCtx.word !== wordSnap) return;
        ctx.dictMiss = data.found === false;
        const merged = _mergeDictHitIntoPredictions(ctx, data);
        const filtered = (data.found === false)
          ? merged.filter((m) => m.learned || (m.source && m.source !== "local" && m.tag !== "Variant"))
          : merged;
        renderPredictionBar(ctx, filtered.length ? filtered : (data.found === false ? [] : currentPreds));
      } catch (err) {
        if (err && err.name === "AbortError") return;
      }
    }, 180);
  }

  function _matchesVerifiedAudition(aud, ctx) {
    if (!aud || !ctx || !ctx.word) return false;
    const sc = resolvePredictionTargetScript(ctx);
    return _sameNormalizedBaseWord(aud.word || aud.display_word, ctx.word, sc) ||
      _sameNormalizedBaseWord(aud.display_word || aud.word, ctx.word, sc);
  }

  function _updateOwnerCartesiaAbButtonUi(ctx) {
    const btn = $("rewriteOpenCartesiaAbBtn");
    if (!btn) return;
    const isOwner = Boolean(window.MehfilAuthState?.isOwner);
    const hasWord = Boolean(ctx && ctx.word);
    btn.classList.toggle("hidden", !(isOwner && hasWord));
    if (hasWord) {
      btn.title = `Open Cartesia vs. Edge-TTS A/B Word Fixer for "${ctx.word}"`;
    }
  }

  function _updateAddTtsButtonUi(ctx) {
    const btn = $("rewriteAddTtsBtn");
    if (!btn) return;
    if (!ctx || !ctx.word || !_matchesVerifiedAudition(lastVerifiedAudition, ctx)) {
      btn.classList.add("hidden");
      btn.classList.remove("is-saved");
      btn.disabled = false;
      return;
    }
    const targetScript = resolvePredictionTargetScript(ctx);
    const savedSpoken = ctx.dictSource === "trained_tts"
      ? _pickSpokenForVoiceOrScript(ctx.dictPayload, targetScript, lastVerifiedAudition.voice_id || _getActiveStudioVoiceId())
      : "";
    const sameSaved = Boolean(
      lastVerifiedAudition.saved ||
      (ctx.dictSource === "trained_tts" &&
        lastVerifiedAudition.spoken_used &&
        savedSpoken &&
        String(savedSpoken).normalize("NFC").trim() === String(lastVerifiedAudition.spoken_used).normalize("NFC").trim())
    );
    btn.classList.remove("hidden");
    btn.classList.toggle("is-saved", sameSaved);
    btn.disabled = sameSaved;
    if (sameSaved) {
      btn.textContent = "✓ In TTS Dict";
      btn.title = "Already saved with this verified pronunciation in your TTS Dictionary";
    } else {
      btn.textContent = "＋ Add to TTS Dict";
      btn.title = `Save "${lastVerifiedAudition.display_word || ctx.word}" spoken pronunciation to TTS Dictionary`;
    }
  }

  function _commitWordToTtsDictionary({ word, display_word, script, ipa = "", spoken_hi = "", spoken_ur = "", spoken_en = "", onSaved = null }) {
    const disp = String(display_word || word || "").trim();
    const rawWord = String(word || disp).trim();
    if (!disp) return;
    const isOwner = Boolean(window.MehfilAuthState?.isOwner);
    const cleanIpa = String(ipa || "").trim();
    const effHi = String(spoken_hi || (cleanIpa ? "" : disp)).trim();
    const effUr = String(spoken_ur || "").trim();
    const effEn = String(spoken_en || "").trim();
    _invalidateClientDictCache();
    if (window.MehfilPronunciationEngine?.invalidateListenAudioCache) {
      window.MehfilPronunciationEngine.invalidateListenAudioCache(disp);
      if (rawWord && rawWord !== disp) window.MehfilPronunciationEngine.invalidateListenAudioCache(rawWord);
    }
    if (typeof window.invalidateMehfilAudioPreviewCache === "function") {
      window.invalidateMehfilAudioPreviewCache();
    }
    const nextCacheKey = `${disp.toLowerCase()}|${script}`;
    _setClientDictCache(nextCacheKey, {
      success: true,
      found: true,
      source: "trained_tts",
      word: disp,
      display_word: disp,
      meaning_cue: "",
      meaning: "",
      ipa: cleanIpa,
      spoken_hi: effHi,
      spoken_ur: effUr,
      spoken_en: effEn,
      overrides: { "hi-IN": effHi, "ur-PK": effUr, "en-IN": effEn },
      suggestions: [{
        display_word: disp,
        ipa: cleanIpa,
        meaning: "",
        spoken_hi: effHi,
        spoken_ur: effUr,
        spoken_en: effEn,
        source: "trained_tts",
        source_label: "Saved",
      }],
    });
    try {
      fetch("/api/rewrite/apply", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          word: rawWord,
          display_word: disp,
          script,
          ipa: cleanIpa,
          spoken_hi: effHi,
          spoken_ur: effUr,
          spoken_en: effEn,
          meaning: "",
          promote_global: isOwner,
        }),
      })
        .then(async (r) => {
          const data = await r.json().catch(() => ({}));
          if (!r.ok) {
            throw new Error(data?.detail || `Save failed (HTTP ${r.status})`);
          }
          return data;
        })
        .then((data) => {
          if (data && data.success) {
            if (data.lexicon_hash) {
              if (typeof window.setMehfilLexiconHash === "function") {
                window.setMehfilLexiconHash(data.lexicon_hash);
              } else {
                window.__mehfilLexiconHash = String(data.lexicon_hash);
                safeStorageSet("mehfil_lexicon_hash", String(data.lexicon_hash));
              }
            }
            if (window.MehfilPronunciationEngine?.invalidateListenAudioCache) {
              window.MehfilPronunciationEngine.invalidateListenAudioCache(disp);
              if (rawWord && rawWord !== disp) window.MehfilPronunciationEngine.invalidateListenAudioCache(rawWord);
            }
            if (typeof window.invalidateMehfilAudioPreviewCache === "function") {
              window.invalidateMehfilAudioPreviewCache();
            }
            if (Array.isArray(data.lexicon_entries) && window.MehfilPronunciationEngine?.mergeSyncedEntries) {
              window.MehfilPronunciationEngine.mergeSyncedEntries(data.lexicon_entries);
            }
            if (typeof onSaved === "function") onSaved(data);
            if (typeof window.showFavToast === "function") {
              window.showFavToast(
                isOwner
                  ? (data.message || "Saved globally — click Give Voice to Verse to verify")
                  : (data.message || "Saved to your personal TTS dictionary"),
                true
              );
            }
          }
        })
        .catch((err) => {
          if (typeof window.showErrorToast === "function") {
            window.showErrorToast(err?.message || "Could not save pronunciation override.");
          }
        });
    } catch {}
  }

  function applyPrediction(index) {
    const pick = currentPredictions[index];
    const ctx = currentWordCtx;
    if (!pick || !ctx || !ctx.el) return;

    const el = ctx.el;
    const expectedScript = getTextareaExpectedScript(el) || resolvePredictionTargetScript(ctx);
    const safeReplacement = ensureStrictScript(pick.text, expectedScript, pick.triplet);
    if (!safeReplacement) return;
    const replacement = expectedScript === "hinglish" ? matchCaseLike(ctx.word, safeReplacement) : safeReplacement;

    el.focus();
    const expectedCaret = ctx.start + replacement.length;

    if (typeof el.setRangeText === "function") {
      el.setRangeText(replacement, ctx.start, ctx.end, "end");
    } else {
      el.value = el.value.slice(0, ctx.start) + replacement + el.value.slice(ctx.end);
    }
    if (typeof el.setSelectionRange === "function") {
      el.setSelectionRange(expectedCaret, expectedCaret);
    }

    el.dispatchEvent(new Event("input", { bubbles: true }));

    // Record chosen spelling into persistent cross-sync lexicon with strict script enforcement
    const isSameWordRewrite = _sameNormalizedBaseWord(ctx.word, replacement, expectedScript);
    if (pick.triplet) {
      const updated = { ...pick.triplet, alias: (isSameWordRewrite && ctx.word !== replacement) ? ctx.word : "" };
      if (expectedScript === "hindi") updated.hindi = replacement;
      else if (expectedScript === "urdu") updated.urdu = replacement;
      else updated.hinglish = replacement.toLowerCase();
      learnTriplet(updated);
    }
    if (el.id !== "introStoryText") {
      crossSyncWordEdit(ctx, replacement);
    } else if (typeof window.updateIntroWordMeter === "function") {
      window.updateIntroWordMeter();
    }

    // Automatic Scoped Write-Back to TTS Dictionary (`POST /api/rewrite/apply`)
    const sameDictPayload = _sameNormalizedBaseWord(ctx.dictPayload?.display_word || "", replacement, expectedScript);
    const syncedHi = String(pick.spoken_hi || pick.overrides?.["hi-IN"] || pick.triplet?.spokenHindi || (sameDictPayload ? ctx.dictPayload?.spoken_hi : "") || replacement).trim();
    const syncedUr = String(pick.spoken_ur || pick.overrides?.["ur-PK"] || pick.triplet?.urdu || (sameDictPayload ? ctx.dictPayload?.spoken_ur : "") || "").trim();
    const syncedEn = String(pick.spoken_en || pick.overrides?.["en-IN"] || pick.triplet?.hinglish || (sameDictPayload ? ctx.dictPayload?.spoken_en : "") || "").trim();
    const syncedIpa = String(pick.ipa || (sameDictPayload ? ctx.dictPayload?.ipa : "") || "").trim();

    _commitWordToTtsDictionary({
      word: isSameWordRewrite ? ctx.word : replacement,
      display_word: replacement,
      script: expectedScript,
      ipa: syncedIpa,
      spoken_hi: syncedHi,
      spoken_ur: syncedUr,
      spoken_en: syncedEn,
    });

    announceStatus(`Replaced ${ctx.word} with ${replacement}`);
    refreshPredictionsForEditor(el);
  }

  function updateScrollArrows() {
    const rail = $("rewriteScrollRail");
    const leftBtn = $("rewriteScrollLeftBtn");
    const rightBtn = $("rewriteScrollRightBtn");
    if (!rail || !leftBtn || !rightBtn) return;
    const maxScroll = Math.max(0, (rail.scrollWidth || 0) - (rail.clientWidth || 0));
    const hasOverflow = maxScroll > 4;
    leftBtn.classList.toggle("hidden", !hasOverflow || (rail.scrollLeft || 0) <= 2);
    rightBtn.classList.toggle("hidden", !hasOverflow || (rail.scrollLeft || 0) >= maxScroll - 2);
  }

  function _hasEditorWordSelected(ctx) {
    return Boolean(ctx && ctx.word && ctx.el && !ctx.el.classList.contains("hidden"));
  }

  async function _triggerExplicitAskAi(ctx, btnEl) {
    if (!ctx || !ctx.word) return;
    const targetScript = resolvePredictionTargetScript(ctx);
    if (btnEl) {
      btnEl.disabled = true;
      btnEl.textContent = "⏳ Asking AI…";
    }
    try {
      const res = await fetch("/api/rewrite/resolve-capped", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          word: ctx.word,
          script: targetScript,
          context_line: ctx.contextSnippet || "",
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.success) {
        throw new Error(data.detail || `AI lookup failed (HTTP ${res.status})`);
      }
      const cacheKey = `${ctx.word.trim().toLowerCase()}|${targetScript}`;
      _setClientDictCache(cacheKey, data);
      if (currentWordCtx && currentWordCtx.word === ctx.word) {
        ctx.dictMiss = false;
        const merged = _mergeDictHitIntoPredictions(ctx, data);
        renderPredictionBar(ctx, merged);
      }
    } catch (err) {
      if (typeof window.showErrorToast === "function") {
        window.showErrorToast(err?.message || "Could not resolve word with AI.");
      }
      if (btnEl) {
        btnEl.disabled = false;
        btnEl.textContent = "✨ Ask AI";
      }
    }
  }

  function _isAutoEngineMode() {
    return typeof window.getEngineMode === "function" && window.getEngineMode() === "auto";
  }

  function renderPredictionBar(ctx, predictions) {
    const bar = $("rewriteSuggestionBar");
    const badge = $("rewriteActiveWordBadge");
    const actions = $("rewriteWordActions");
    const hint = $("rewriteEmptyHint");
    const list = $("rewriteChipList");
    const rail = $("rewriteScrollRail");
    if (!bar || !list) return;

    if (_isAutoEngineMode()) {
      bar.classList.add("hidden");
      if (dictLookupAbort) {
        try { dictLookupAbort.abort(); } catch {}
        dictLookupAbort = null;
      }
      currentPredictions = [];
      currentWordCtx = null;
      return;
    }

    const showForWord = _hasEditorWordSelected(ctx);
    const shouldShow = Boolean(rewriteEnabled || showForWord);
    bar.classList.toggle("hidden", !shouldShow);
    if (!shouldShow) return;

    const clearList = () => {
      if (typeof list.replaceChildren === "function") list.replaceChildren();
      else list.innerHTML = "";
    };

    if (!ctx) {
      if (badge) {
        badge.textContent = "Word: —";
        badge.classList.add("is-idle");
        badge.classList.remove("is-correct");
      }
      if (actions) actions.classList.add("is-idle");
      lastVerifiedAudition = null;
      _updateSpokenHintUi(null);
      _updateAddTtsButtonUi(null);
      _updateOwnerCartesiaAbButtonUi(null);
      if (hint) {
        hint.textContent = "Click or select a word to Rewrite or listen";
        hint.classList.remove("hidden");
      }
      clearList();
      currentPredictions = [];
      currentWordCtx = null;
      updateScrollArrows();
      try { document.dispatchEvent(new CustomEvent("mehfil:activeword", { detail: null })); } catch {}
      return;
    }

    currentWordCtx = ctx;
    if (!_matchesVerifiedAudition(lastVerifiedAudition, ctx)) {
      lastVerifiedAudition = null;
    }
    currentPredictions = predictions || [];
    if (hint) {
      if (currentPredictions.length === 0 && !ctx.dictMiss) {
        hint.textContent = ctx.isSpellingCorrect ? "✓ Spelling looks correct" : "Checking dictionary…";
        hint.classList.remove("hidden");
      } else {
        hint.classList.add("hidden");
      }
    }
    if (badge) {
      badge.textContent = ctx.isSpellingCorrect ? `Word: ${ctx.word} ✓` : `Word: ${ctx.word}`;
      badge.classList.remove("hidden", "is-idle");
      badge.classList.toggle("is-correct", Boolean(ctx.isSpellingCorrect));
    }
    if (actions) actions.classList.remove("hidden", "is-idle");
    _updateSpokenHintUi(ctx);
    _updateAddTtsButtonUi(ctx);
    _updateOwnerCartesiaAbButtonUi(ctx);
    clearList();

    currentPredictions.forEach((cand, idx) => {
      const pill = document.createElement("div");
      const isUrdu = cand.script === "urdu" || hasUrdu(cand.text);
      pill.className = `predict-chip-pill ${cand.learned ? "predict-chip-pill--learned" : ""}`;

      // 1. Word text button -> rewrites word cleanly & triggers Tier-3 TTS write-back
      const wordBtn = document.createElement("button");
      wordBtn.type = "button";
      wordBtn.className = `predict-chip-word ${isUrdu ? "urdu-font" : "poetry-font"}`;
      wordBtn.title = `Rewrite as "${cand.text}"${cand.ipa ? ` (/${cand.ipa}/)` : ""}${idx < 5 ? ` (Alt+${idx + 1})` : ""}`;
      const wordSpan = document.createElement("span");
      wordSpan.textContent = cand.text;
      const srcLabel = _formatSourceBadgeLabel(cand.sourceLabel || cand.source, cand.tag || "Dict");
      const tagSpan = document.createElement("span");
      tagSpan.className = "rewrite-source-badge";
      tagSpan.dataset.source = cand.source || srcLabel;
      tagSpan.textContent = srcLabel;
      wordBtn.appendChild(wordSpan);
      wordBtn.appendChild(tagSpan);
      wordBtn.addEventListener("mousedown", (e) => e.preventDefault());
      wordBtn.addEventListener("click", () => applyPrediction(idx));

      // 2. Per-chip Audition button (🔊) -> auditions candidate standalone on free edge-tts
      const playBtn = document.createElement("button");
      playBtn.type = "button";
      playBtn.className = "predict-chip-audition";
      playBtn.setAttribute("aria-label", `Audition ${cand.text}`);
      playBtn.title = `Hear "${cand.text}" in active voice`;
      playBtn.textContent = "🔊";
      playBtn.addEventListener("mousedown", (e) => e.preventDefault());
      playBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        if (window.MehfilPronunciationEngine && typeof window.MehfilPronunciationEngine.auditionCandidate === "function") {
          window.MehfilPronunciationEngine.auditionCandidate({
            candidate: cand,
            ctx,
            chipEl: pill,
            buttonEl: playBtn,
          });
        }
      });

      pill.appendChild(wordBtn);
      pill.appendChild(playBtn);
      list.appendChild(pill);
    });

    if (ctx.dictMiss) {
      const missWrap = document.createElement("div");
      missWrap.className = "rewrite-miss-wrap";
      const missPill = document.createElement("span");
      missPill.className = "rewrite-miss-pill";
      missPill.textContent = "Not in dictionary";
      missWrap.appendChild(missPill);

      const askAiBtn = document.createElement("button");
      askAiBtn.type = "button";
      askAiBtn.className = "rewrite-ask-ai-btn";
      askAiBtn.title = "Resolve spelling and pronunciation with AI (explicit click only)";
      askAiBtn.textContent = "✨ Ask AI";
      askAiBtn.addEventListener("mousedown", (e) => e.preventDefault());
      askAiBtn.addEventListener("click", () => _triggerExplicitAskAi(ctx, askAiBtn));
      missWrap.appendChild(askAiBtn);

      if (window.MehfilAuthState && window.MehfilAuthState.isOwner && typeof window.openOwnerPronTrainer === "function") {
        const trainBtn = document.createElement("button");
        trainBtn.type = "button";
        trainBtn.className = "rewrite-train-cartesia-btn";
        trainBtn.title = "Open Owner Cartesia Word Trainer (<= 60 chars)";
        trainBtn.textContent = "🛠️ Train (Cartesia)";
        trainBtn.addEventListener("mousedown", (e) => e.preventDefault());
        trainBtn.addEventListener("click", () => window.openOwnerPronTrainer(String(ctx.word || "").slice(0, 60)));
        missWrap.appendChild(trainBtn);
      }

      list.appendChild(missWrap);
    }

    if (rail) rail.scrollLeft = 0;
    updateScrollArrows();
    setTimeout(updateScrollArrows, 30);
    try { document.dispatchEvent(new CustomEvent("mehfil:activeword", { detail: ctx })); } catch {}
  }

  function refreshPredictionsForEditor(el, { explicitSelection = false } = {}) {
    if (_isAutoEngineMode()) {
      renderPredictionBar(null, []);
      return;
    }
    const target = el || getActiveEditor();
    if (!target) {
      renderPredictionBar(null, []);
      return;
    }
    const ctx = getWordAtCursor(target);
    if (!ctx) {
      renderPredictionBar(null, []);
      return;
    }
    if (!rewriteEnabled && !explicitSelection) {
      const selStart = target.selectionStart ?? 0;
      const selEnd = target.selectionEnd ?? selStart;
      if (selStart === selEnd) {
        renderPredictionBar(null, []);
        return;
      }
    }
    let preds = buildPredictionsForContext(ctx);
    const targetScript = resolvePredictionTargetScript(ctx);
    const cacheKey = `${ctx.word.trim().toLowerCase()}|${targetScript}`;
    if (dictLookupCache.has(cacheKey)) {
      const cached = dictLookupCache.get(cacheKey);
      ctx.dictMeaning = cached?.meaning || cached?.meaning_cue || "";
      ctx.dictMiss = cached?.found === false;
      const merged = _mergeDictHitIntoPredictions(ctx, cached);
      if (ctx.dictMiss) {
        preds = merged.filter((m) => m.learned || (m.source && m.source !== "local" && m.tag !== "Variant"));
      } else if (merged.length) {
        preds = merged;
      }
    } else {
      _scheduleAsyncDictLookup(ctx, preds);
    }
    renderPredictionBar(ctx, preds);
  }

  function setRewriteEnabled(isOn) {
    if (isOn && _isAutoEngineMode()) {
      rewriteEnabled = false;
      const btnA = $("rewriteToggleBtn");
      const barA = $("rewriteSuggestionBar");
      if (btnA) btnA.setAttribute("aria-pressed", "false");
      if (barA) barA.classList.add("hidden");
      return;
    }
    rewriteEnabled = Boolean(isOn);
    const btn = $("rewriteToggleBtn");
    const bar = $("rewriteSuggestionBar");
    if (btn) btn.setAttribute("aria-pressed", rewriteEnabled ? "true" : "false");
    safeStorageSet(REWRITE_TOGGLE_KEY, rewriteEnabled ? "1" : "0");
    if (rewriteEnabled) {
      if (bar) bar.classList.remove("hidden");
      refreshPredictionsForEditor(getActiveEditor(), { explicitSelection: true });
    } else {
      refreshPredictionsForEditor(getActiveEditor(), { explicitSelection: false });
    }
  }

  // =========================================================================
  // 6. Collapsible Hindi & Urdu Virtual Keyboard Renderer
  // =========================================================================
  function renderVirtualKeyboard(lang) {
    activeVkbLang = lang === "urdu" ? "urdu" : "hindi";
    const tabHi = $("vkbTabHindi");
    const tabUr = $("vkbTabUrdu");
    if (tabHi) tabHi.setAttribute("aria-pressed", activeVkbLang === "hindi" ? "true" : "false");
    if (tabUr) tabUr.setAttribute("aria-pressed", activeVkbLang === "urdu" ? "true" : "false");

    const container = $("vkbKeysContainer");
    if (!container) return;
    container.innerHTML = "";

    const rows = activeVkbLang === "urdu" ? URDU_ROWS : HINDI_ROWS;
    rows.forEach((row) => {
      const sec = document.createElement("div");
      const lbl = document.createElement("div");
      lbl.className = "vkb-row-label";
      lbl.textContent = row.label;
      sec.appendChild(lbl);

      const grid = document.createElement("div");
      grid.className = `vkb-keys-grid ${activeVkbLang === "urdu" ? "is-rtl" : ""}`;
      row.keys.forEach((ch) => {
        const k = document.createElement("button");
        k.type = "button";
        k.className = `vkb-key ${row.cls}`;
        k.textContent = ch;
        k.setAttribute("aria-label", `Insert ${ch}`);
        k.addEventListener("mousedown", (e) => e.preventDefault());
        k.addEventListener("click", () => insertTextAtCursor(ch));
        grid.appendChild(k);
      });
      sec.appendChild(grid);
      container.appendChild(sec);
    });

    const actRow = document.createElement("div");
    actRow.className = "vkb-keys-grid pt-1";
    const actions = [
      { label: "Space", aria: "Insert space", fn: () => insertTextAtCursor(" ") },
      { label: activeVkbLang === "urdu" ? "۔ (Stop)" : "। (विराम)", aria: "Insert sentence stop", fn: () => insertTextAtCursor(activeVkbLang === "urdu" ? "۔" : "।") },
      { label: "↵ Line", aria: "Insert new line", fn: () => insertTextAtCursor("\n") },
      { label: "⌫ Delete", aria: "Delete character before cursor", fn: () => backspaceAtCursor() },
    ];
    actions.forEach((act) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "vkb-key vkb-key--action";
      b.textContent = act.label;
      b.setAttribute("aria-label", act.aria);
      b.addEventListener("mousedown", (e) => e.preventDefault());
      b.addEventListener("click", act.fn);
      actRow.appendChild(b);
    });
    container.appendChild(actRow);
  }

  function setVirtualKeyboardOpen(isOpen) {
    const dock = $("virtualKeyboardDock");
    const toggleBtn = $("virtualKbToggleBtn");
    if (!dock || !toggleBtn) return;
    dock.classList.toggle("hidden", !isOpen);
    toggleBtn.setAttribute("aria-pressed", isOpen ? "true" : "false");
    if (isOpen) renderVirtualKeyboard(activeVkbLang);
  }

  // =========================================================================
  // 7. Single-Row Script Switcher Controller (Hindi | Urdu | Hinglish)
  // =========================================================================
  async function handleScriptModeClick(mode) {
    const rawEl = $("rawInput");
    const rawVal = rawEl ? rawEl.value : "";
    const rawTrim = rawVal.trim();
    const rawScript = typeof window.detectScriptOfText === "function"
      ? window.detectScriptOfText(rawTrim)
      : detectEditorLang(rawEl);

    if (typeof window.setHinglishReciteTarget === "function") {
      window.setHinglishReciteTarget(mode);
    }

    if (mode === "urdu") renderVirtualKeyboard("urdu");
    else if (mode === "hindi") renderVirtualKeyboard("hindi");

    if (!rawTrim) {
      if (typeof window.setSplitColumnsVisible === "function") window.setSplitColumnsVisible(false);
      if (rawEl) {
        rawEl.dir = mode === "urdu" ? "rtl" : (mode === "hinglish" ? "ltr" : "auto");
        rawEl.classList.toggle("poetry-editor-urdu", mode === "urdu");
        activeEditorEl = rawEl;
        rawEl.focus();
        refreshPredictionsForEditor(rawEl);
      }
      announceStatus(`${mode === "urdu" ? "Urdu" : (mode === "hinglish" ? "Hinglish" : "Hindi")} mode active`);
      return;
    }

    // If requested script differs from rawInput's script -> open live bidirectional split & convert!
    if (mode !== rawScript) {
      if (typeof window.syncSourcePaneHeaderLabel === "function") {
        window.syncSourcePaneHeaderLabel(rawScript);
      }
      if (typeof window.setSplitColumnsVisible === "function") {
        window.setSplitColumnsVisible(true);
      }
      if (typeof window.syncScriptsFromSource === "function") {
        await window.syncScriptsFromSource(rawVal, rawScript, "rawInput");
      }
      const targetBox = mode === "urdu"
        ? $("convertedUrduText")
        : (mode === "hinglish" ? $("convertedHinglishText") : $("convertedHindiText"));
      if (targetBox && !targetBox.classList.contains("hidden")) {
        activeEditorEl = targetBox;
        targetBox.focus();
        refreshPredictionsForEditor(targetBox);
      }
    } else {
      // Same script as rawInput -> close duplicate split pane and focus rawInput (already synced!)
      if (typeof window.setSplitColumnsVisible === "function") {
        window.setSplitColumnsVisible(false);
      }
      if (rawEl) {
        rawEl.dir = mode === "urdu" ? "rtl" : (mode === "hinglish" ? "ltr" : "auto");
        rawEl.classList.toggle("poetry-editor-urdu", mode === "urdu");
        activeEditorEl = rawEl;
        rawEl.focus();
        refreshPredictionsForEditor(rawEl);
      }
    }
    announceStatus(`${mode === "urdu" ? "Urdu" : (mode === "hinglish" ? "Hinglish" : "Hindi")} script active`);
  }

  function initToolbarFocusFallback() {
    const bar = $("scriptModeToolbar");
    if (!bar || "focusGroup" in HTMLElement.prototype) return;
    const items = Array.from(bar.querySelectorAll("button"));
    if (!items.length) return;
    items.forEach((b, i) => { b.tabIndex = i === 0 ? 0 : -1; });
    bar.addEventListener("focusin", ({ target }) => {
      if (items.includes(target)) {
        items.forEach((b) => { b.tabIndex = b === target ? 0 : -1; });
      }
    });
    bar.addEventListener("keydown", (e) => {
      const idx = items.indexOf(document.activeElement);
      if (idx < 0) return;
      const rtl = getComputedStyle(bar).direction === "rtl";
      let nextIdx = null;
      if (e.key === "ArrowRight") nextIdx = (idx + (rtl ? -1 : 1) + items.length) % items.length;
      else if (e.key === "ArrowLeft") nextIdx = (idx + (rtl ? 1 : -1) + items.length) % items.length;
      else if (e.key === "Home") nextIdx = 0;
      else if (e.key === "End") nextIdx = items.length - 1;
      if (nextIdx !== null) {
        e.preventDefault();
        items[nextIdx].focus();
      }
    });
  }

  // =========================================================================
  // 8. Wire Events & Public Cross-Sync API
  // =========================================================================
  function bindEditorEvents() {
    EDITOR_IDS.forEach((id) => {
      const el = $(id);
      if (!el) return;
      ["click", "mouseup", "select"].forEach((evName) => {
        el.addEventListener(evName, () => {
          activeEditorEl = el;
          keyboardTargetEl = el;
          refreshPredictionsForEditor(el, { explicitSelection: true });
        });
      });
      el.addEventListener("focus", () => {
        activeEditorEl = el;
        keyboardTargetEl = el;
        if (rewriteEnabled) refreshPredictionsForEditor(el, { explicitSelection: false });
      });
      el.addEventListener("keyup", (e) => {
        if (e.isComposing || e.keyCode === 229) return;
        activeEditorEl = el;
        refreshPredictionsForEditor(el, { explicitSelection: false });
      });
      el.addEventListener("input", () => {
        activeEditorEl = el;
        refreshPredictionsForEditor(el, { explicitSelection: false });
      });
      // IME-safe Alt+1..Alt+5 quick accept for top 5 visible predictive chips
      el.addEventListener("keydown", (e) => {
        if (e.isComposing || e.keyCode === 229) return;
        if (e.altKey && !e.ctrlKey && !e.metaKey && e.key >= "1" && e.key <= "5") {
          const pickIdx = parseInt(e.key, 10) - 1;
          if (currentPredictions[pickIdx]) {
            e.preventDefault();
            applyPrediction(pickIdx);
          }
        }
      });
    });

    // Catch mobile touch / keyboard selection changes immediately
    document.addEventListener("selectionchange", () => {
      const ae = document.activeElement;
      if (ae && EDITOR_IDS.includes(ae.id)) {
        activeEditorEl = ae;
        refreshPredictionsForEditor(ae);
      }
    });

    ["scriptModeBtnHindi", "scriptModeBtnUrdu", "scriptModeBtnHinglish"].forEach((id) => {
      const btn = $(id);
      if (!btn) return;
      btn.addEventListener("click", () => handleScriptModeClick(btn.dataset.scriptMode || "hindi"));
    });

    $("rewriteToggleBtn")?.addEventListener("click", () => {
      setRewriteEnabled(!rewriteEnabled);
    });

    $("rewriteAddTtsBtn")?.addEventListener("mousedown", (e) => e.preventDefault());
    $("rewriteAddTtsBtn")?.addEventListener("click", () => {
      if (!currentWordCtx || !lastVerifiedAudition || !_matchesVerifiedAudition(lastVerifiedAudition, currentWordCtx)) return;
      const targetScript = resolvePredictionTargetScript(currentWordCtx);
      const disp = String(lastVerifiedAudition.display_word || currentWordCtx.word || "").trim();
      const baseSpoken = String(lastVerifiedAudition.spoken_used || "").trim();
      const lp = currentWordCtx.dictPayload || {};
      const spHi = String(lastVerifiedAudition.spoken_hi || lp.spoken_hi || (targetScript === "hindi" ? (baseSpoken || disp) : disp)).trim();
      const spUr = String(lastVerifiedAudition.spoken_ur || lp.spoken_ur || (targetScript === "urdu" ? (baseSpoken || disp) : "")).trim();
      const spEn = String(lastVerifiedAudition.spoken_en || lp.spoken_en || (targetScript === "hinglish" ? (baseSpoken || disp) : "")).trim();
      lastVerifiedAudition = { ...lastVerifiedAudition, saved: true };
      currentWordCtx.dictSource = "trained_tts";
      currentWordCtx.dictPayload = {
        ...lp,
        display_word: disp,
        spoken_hi: spHi,
        spoken_ur: spUr,
        spoken_en: spEn,
        ipa: lastVerifiedAudition.ipa || lp.ipa || "",
      };
      _updateAddTtsButtonUi(currentWordCtx);
      _commitWordToTtsDictionary({
        word: disp,
        display_word: disp,
        script: targetScript,
        ipa: lastVerifiedAudition.ipa || lp.ipa || "",
        spoken_hi: spHi,
        spoken_ur: spUr,
        spoken_en: spEn,
        onSaved: () => refreshPredictionsForEditor(currentWordCtx?.el || getActiveEditor()),
      });
    });

    $("rewriteOpenCartesiaAbBtn")?.addEventListener("mousedown", (e) => e.preventDefault());
    $("rewriteOpenCartesiaAbBtn")?.addEventListener("click", () => {
      if (!window.MehfilAuthState?.isOwner) return;
      const word = String(currentWordCtx?.word || "").trim();
      if (typeof window.openOwnerPronTrainer === "function") {
        window.openOwnerPronTrainer(word);
      }
    });

    document.addEventListener("mehfil:authchange", () => {
      _updateOwnerCartesiaAbButtonUi(currentWordCtx);
    });

    document.addEventListener("mehfil:dictionary-updated", () => {
      _invalidateClientDictCache();
      refreshPredictionsForEditor(currentWordCtx?.el || getActiveEditor());
    });

    document.addEventListener("mehfil:audition-played", (ev) => {
      const det = ev && ev.detail;
      if (!det || (!det.word && !det.display_word)) return;
      lastVerifiedAudition = { ...det, saved: false };
      if (currentWordCtx && _matchesVerifiedAudition(lastVerifiedAudition, currentWordCtx)) {
        const existingLp = currentWordCtx.dictPayload || {};
        currentWordCtx.dictPayload = {
          ...existingLp,
          display_word: det.display_word || existingLp.display_word || currentWordCtx.word,
          spoken_hi: det.spoken_hi || existingLp.spoken_hi || "",
          spoken_ur: det.spoken_ur || existingLp.spoken_ur || "",
          spoken_en: det.spoken_en || existingLp.spoken_en || "",
          ipa: det.ipa || existingLp.ipa || "",
        };
        _updateSpokenHintUi(currentWordCtx);
        _updateAddTtsButtonUi(currentWordCtx);
      }
    });

    $("virtualKbToggleBtn")?.addEventListener("click", () => {
      const dock = $("virtualKeyboardDock");
      const openNow = dock ? dock.classList.contains("hidden") : false;
      setVirtualKeyboardOpen(openNow);
    });
    $("vkbCloseBtn")?.addEventListener("click", () => setVirtualKeyboardOpen(false));
    $("vkbTabHindi")?.addEventListener("click", () => renderVirtualKeyboard("hindi"));
    $("vkbTabUrdu")?.addEventListener("click", () => renderVirtualKeyboard("urdu"));

    // Horizontal Scroll Rail: mouse-wheel vertical-to-horizontal scroll + desktop left/right arrows
    const rail = $("rewriteScrollRail");
    const leftBtn = $("rewriteScrollLeftBtn");
    const rightBtn = $("rewriteScrollRightBtn");
    if (rail) {
      rail.addEventListener("wheel", (e) => {
        const maxScroll = Math.max(0, rail.scrollWidth - rail.clientWidth);
        if (maxScroll <= 4) return;
        if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) {
          const atLeft = rail.scrollLeft <= 1 && e.deltaY < 0;
          const atRight = rail.scrollLeft >= maxScroll - 1 && e.deltaY > 0;
          if (atLeft || atRight) return;
          e.preventDefault();
          rail.scrollLeft += e.deltaY;
          updateScrollArrows();
        }
      }, { passive: false });
      rail.addEventListener("scroll", updateScrollArrows, { passive: true });
      window.addEventListener("resize", updateScrollArrows, { passive: true });
    }
    if (leftBtn && rail) {
      leftBtn.addEventListener("mousedown", (e) => e.preventDefault());
      leftBtn.addEventListener("click", () => {
        if (typeof rail.scrollBy === "function") rail.scrollBy({ left: -180, behavior: "smooth" });
        else rail.scrollLeft = Math.max(0, (rail.scrollLeft || 0) - 180);
        setTimeout(updateScrollArrows, 220);
      });
    }
    if (rightBtn && rail) {
      rightBtn.addEventListener("mousedown", (e) => e.preventDefault());
      rightBtn.addEventListener("click", () => {
        if (typeof rail.scrollBy === "function") rail.scrollBy({ left: 180, behavior: "smooth" });
        else rail.scrollLeft = (rail.scrollLeft || 0) + 180;
        setTimeout(updateScrollArrows, 220);
      });
    }
  }

  function getActiveListenPayload() {
    if (!currentWordCtx || !currentWordCtx.word) return null;
    const targetScript = resolvePredictionTargetScript(currentWordCtx);
    const activeVoice = _getActiveStudioVoiceId();
    const topSug = currentPredictions.find((p) => p.spoken_hi || p.spoken_ur || p.spoken_en) || currentPredictions[0] || null;
    const payload = currentWordCtx.dictPayload || (topSug ? {
      display_word: topSug.display_word || topSug.text,
      meaning_cue: topSug.meaning_cue || "",
      spoken_hi: topSug.spoken_hi || "",
      spoken_ur: topSug.spoken_ur || "",
      spoken_en: topSug.spoken_en || "",
    } : null);
    const spoken_override = _pickSpokenForVoiceOrScript(payload, targetScript, activeVoice);
    return {
      word: currentWordCtx.word,
      script: targetScript,
      voice_id: activeVoice,
      spoken_override,
      spoken_hi: payload?.spoken_hi || "",
      spoken_ur: payload?.spoken_ur || "",
      spoken_en: payload?.spoken_en || "",
      ipa: payload?.ipa || "",
      display_word: payload?.display_word || currentWordCtx.word,
      meaning_cue: payload?.meaning_cue || currentWordCtx.dictMeaning || "",
    };
  }

  function refreshAndGetActiveWordContext() {
    if (currentWordCtx && currentWordCtx.word) return currentWordCtx;
    const ed = getActiveEditor();
    if (ed) {
      refreshPredictionsForEditor(ed, { explicitSelection: true });
    }
    return currentWordCtx;
  }

  window.MehfilCrossSync = {
    applyLearnedToText,
    sanitizeLexicon,
    learnTriplet,
    teachPronunciation,
    deletePronunciation,
    resolveSpokenForWord,
    ensureStrictScript,
    hinglishToDevanagariApprox,
    isStrictHinglish,
    isStrictHindi,
    isStrictUrdu,
    getTaughtPronunciations,
    exportPronunciationsJson,
    importPronunciationsJson,
    getActiveWordContext: () => currentWordCtx,
    refreshAndGetActiveWordContext,
    getActiveListenPayload,
    invalidateRewriteCache: _invalidateClientDictCache,
    updateSpokenHint: () => _updateSpokenHintUi(currentWordCtx),
    getLexicon: () => [...userLexicon],
    getCuratedLexicon: () => CURATED_POETIC_LEXICON.map((e) => ({ ...e })),
    setKeyboardTargetEl: (el) => { keyboardTargetEl = el || activeEditorEl; },
    openVirtualKeyboardFor: (el, lang = "hindi") => {
      keyboardTargetEl = el || activeEditorEl;
      activeVkbLang = lang === "urdu" ? "urdu" : "hindi";
      setVirtualKeyboardOpen(true);
      if (el && typeof el.focus === "function") el.focus();
    },
    onScriptModeChanged: (mode) => {
      if (mode === "urdu" || mode === "hindi") {
        activeVkbLang = mode;
        const dock = $("virtualKeyboardDock");
        if (dock && !dock.classList.contains("hidden")) renderVirtualKeyboard(mode);
      }
    },
  };

  document.addEventListener("DOMContentLoaded", () => {
    initSpellDictionary();
    loadLexicon();
    const savedToggle = safeStorageGet(REWRITE_TOGGLE_KEY);
    rewriteEnabled = savedToggle === "1";
    bindEditorEvents();
    initToolbarFocusFallback();
    renderVirtualKeyboard("hindi");
    setRewriteEnabled(rewriteEnabled);
  });
})();
