/* ==========================================================================
   Mehfil Voice Studio — Built-in Poetic Nuqta, Syllable-Break, IPA &
   Vowel-Trap Seed Lexicon + Master Calibration Paragraph
   ========================================================================== */
(function () {
  "use strict";

  const MASTER_CALIBRATION_PARAGRAPH =
    "इस ख़ामोश ज़माने में, तेरी नज़र का इंतज़ार ही मेरा सुकून है। " +
    "हर लफ़्ज़ में तेरी वफ़ा का ज़िक्र है, और हर ख़्वाब में बस तेरा ही ख़याल। " +
    "वक़्त ने चाहे जितने फ़ासले दिए हों, पर इस दिल के ज़ख़्म आज भी तेरे इश्क़ से आज़ाद नहीं हुए।";

  const CALIBRATION_PHONEMES = [
    { id: "z", label: "ज़", hint: "ज़माने, नज़र, इंतज़ार, लफ़्ज़, ज़िक्र, ज़ख़्म, आज़ाद" },
    { id: "f", label: "फ़", hint: "लफ़्ज़, वफ़ा, फ़ासले" },
    { id: "q", label: "क़", hint: "वक़्त, इश्क़" },
    { id: "kh", label: "ख़", hint: "ख़ामोश, ख़्वाब, ख़याल, ज़ख़्म" },
    { id: "gh", label: "ग़", hint: "ग़ज़ल, ग़म, ग़लती" },
    { id: "nasal", label: "आँ/ें", hint: "आँखें, यादें, बातें, में, हों" },
    { id: "long_u", label: "ू", hint: "सुकून, जुनून, ज़रूरत" },
    { id: "h_breath", label: "ह-breath", hint: "बेपनाह, निगाह, तबाह" },
  ];

  const POETIC_PRONUNCIATION_SEED = [
    // 1. Soft "Z" Sound (ज़ vs ज)
    { hinglish: "zamana", hinglishVariants: ["zamana", "zamaana", "zamaanaa"], wrongHindi: ["जमाना"], displayHindi: "ज़माना", spokenHindi: "ज़माना", syllableBreakFallback: "ज़-माना", ipa: "zə.mɑː.nɑː", softBreathAfter: false, category: "z_nuqta" },
    { hinglish: "zamaane", hinglishVariants: ["zamane", "zamaane"], wrongHindi: ["जमाने"], displayHindi: "ज़माने", spokenHindi: "ज़माने", syllableBreakFallback: "ज़-माने", ipa: "zə.mɑː.neː", softBreathAfter: false, category: "z_nuqta" },
    { hinglish: "zindagi", hinglishVariants: ["zindagi", "zindgi", "jindagi"], wrongHindi: ["जिन्दगी", "जिंदगी"], displayHindi: "ज़िंदगी", spokenHindi: "ज़िंदगी", syllableBreakFallback: "ज़िन्-दगी", ipa: "zɪn.d̪ə.ɡiː", softBreathAfter: false, category: "z_nuqta" },
    { hinglish: "zaroorat", hinglishVariants: ["zaroorat", "zarurat", "jaroorat"], wrongHindi: ["जरुरत", "जरूरत"], displayHindi: "ज़रूरत", spokenHindi: "ज़रूरत", syllableBreakFallback: "ज़-रूरत", ipa: "zə.ruː.rət̪", softBreathAfter: false, category: "z_nuqta" },
    { hinglish: "intezaar", hinglishVariants: ["intezaar", "intezar", "intizaar", "intazaar"], wrongHindi: ["इन्तजार", "इंतजार"], displayHindi: "इंतज़ार", spokenHindi: "इंतज़ार", syllableBreakFallback: "इंत-ज़ार", ipa: "ɪn.t̪ə.zɑːr", softBreathAfter: false, category: "z_nuqta" },
    { hinglish: "nazar", hinglishVariants: ["nazar", "najar"], wrongHindi: ["नजर"], displayHindi: "नज़र", spokenHindi: "नज़र", syllableBreakFallback: "न-ज़र", ipa: "nə.zər", softBreathAfter: false, category: "z_nuqta" },
    { hinglish: "zikr", hinglishVariants: ["zikr", "jikr"], wrongHindi: ["जिक्र"], displayHindi: "ज़िक्र", spokenHindi: "ज़िक्र", syllableBreakFallback: "ज़िक्-र", ipa: "zɪkr", softBreathAfter: false, category: "z_nuqta" },
    { hinglish: "zakhm", hinglishVariants: ["zakhm", "jakhm"], wrongHindi: ["जख्म"], displayHindi: "ज़ख़्म", spokenHindi: "ज़ख़्म", syllableBreakFallback: "ज़-ख़्म", ipa: "zəxm", softBreathAfter: false, category: "z_nuqta" },
    { hinglish: "azaad", hinglishVariants: ["azaad", "azad", "aazaad"], wrongHindi: ["आजाद"], displayHindi: "आज़ाद", spokenHindi: "आज़ाद", syllableBreakFallback: "आ-ज़ाद", ipa: "ɑː.zɑːd̪", softBreathAfter: false, category: "z_nuqta" },
    { hinglish: "izhaar", hinglishVariants: ["izhaar", "izhar", "ijhaar"], wrongHindi: ["इजहार"], displayHindi: "इज़हार", spokenHindi: "इज़हार", syllableBreakFallback: "इज़-हार", ipa: "ɪz.hɑːr", softBreathAfter: false, category: "z_nuqta" },
    { hinglish: "ghazal", hinglishVariants: ["ghazal", "gazal", "gajal"], wrongHindi: ["गजल"], displayHindi: "ग़ज़ल", spokenHindi: "ग़ज़ल", syllableBreakFallback: "ग़-ज़ल", ipa: "ɣə.zəl", softBreathAfter: false, category: "z_nuqta" },

    // 2. Soft "F" Sound (फ़ vs फ)
    { hinglish: "safar", hinglishVariants: ["safar", "saphar"], wrongHindi: ["सफर"], displayHindi: "सफ़र", spokenHindi: "सफ़र", syllableBreakFallback: "स-फ़र", ipa: "sə.fər", softBreathAfter: false, category: "f_nuqta" },
    { hinglish: "lafz", hinglishVariants: ["lafz", "lafj", "laphz"], wrongHindi: ["लफ्ज", "लफ्ज़"], displayHindi: "लफ़्ज़", spokenHindi: "लफ़्ज़", syllableBreakFallback: "लफ़्-ज़", ipa: "ləfz", softBreathAfter: false, category: "f_nuqta" },
    { hinglish: "wafa", hinglishVariants: ["wafa", "wafaa", "vafa"], wrongHindi: ["वफा"], displayHindi: "वफ़ा", spokenHindi: "वफ़ा", syllableBreakFallback: "व-फ़ा", ipa: "ʋə.fɑː", softBreathAfter: false, category: "f_nuqta" },
    { hinglish: "khafa", hinglishVariants: ["khafa", "khafaa"], wrongHindi: ["खफा"], displayHindi: "ख़फ़ा", spokenHindi: "ख़फ़ा", syllableBreakFallback: "ख़-फ़ा", ipa: "xə.fɑː", softBreathAfter: false, category: "f_nuqta" },
    { hinglish: "afsos", hinglishVariants: ["afsos", "aphsos"], wrongHindi: ["अफसोस"], displayHindi: "अफ़सोस", spokenHindi: "अफ़सोस", syllableBreakFallback: "अफ़-सोस", ipa: "əf.soːs", softBreathAfter: false, category: "f_nuqta" },
    { hinglish: "fark", hinglishVariants: ["fark", "farq", "phark"], wrongHindi: ["फर्क"], displayHindi: "फ़र्क़", spokenHindi: "फ़र्क़", syllableBreakFallback: "फ़र्-क़", ipa: "fərq", softBreathAfter: false, category: "f_nuqta" },
    { hinglish: "faasla", hinglishVariants: ["faasla", "fasla"], wrongHindi: ["फासला"], displayHindi: "फ़ासला", spokenHindi: "फ़ासला", syllableBreakFallback: "फ़ास-ला", ipa: "fɑːs.lɑː", softBreathAfter: false, category: "f_nuqta" },
    { hinglish: "faasle", hinglishVariants: ["faasle", "fasle"], wrongHindi: ["फासले"], displayHindi: "फ़ासले", spokenHindi: "फ़ासले", syllableBreakFallback: "फ़ास-ले", ipa: "fɑːs.leː", softBreathAfter: false, category: "f_nuqta" },

    // 3. Deep Throat Sounds (क़, ख़, ग़)
    { hinglish: "khwaab", hinglishVariants: ["khwaab", "khwab", "khaab"], wrongHindi: ["ख्वाब"], displayHindi: "ख़्वाब", spokenHindi: "ख़्वाब", syllableBreakFallback: "ख़्-वाब", ipa: "xʋɑːb", softBreathAfter: false, category: "guttural_nuqta" },
    { hinglish: "khamoshi", hinglishVariants: ["khamoshi", "khaamoshi"], wrongHindi: ["खामोशी"], displayHindi: "ख़ामोशी", spokenHindi: "ख़ामोशी", syllableBreakFallback: "ख़ा-मोशी", ipa: "xɑː.moː.ʃiː", softBreathAfter: false, category: "guttural_nuqta" },
    { hinglish: "khamosh", hinglishVariants: ["khamosh", "khaamosh"], wrongHindi: ["खामोश"], displayHindi: "ख़ामोश", spokenHindi: "ख़ामोश", syllableBreakFallback: "ख़ा-मोश", ipa: "xɑː.moːʃ", softBreathAfter: false, category: "guttural_nuqta" },
    { hinglish: "khayal", hinglishVariants: ["khayal", "khayaal", "khyal"], wrongHindi: ["ख्याल", "खयाल"], displayHindi: "ख़याल", spokenHindi: "ख़याल", syllableBreakFallback: "ख़-याल", ipa: "xə.jɑːl", softBreathAfter: false, category: "guttural_nuqta" },
    { hinglish: "waqt", hinglishVariants: ["waqt", "vakt", "waqat"], wrongHindi: ["वक्त"], displayHindi: "वक़्त", spokenHindi: "वक़्त", syllableBreakFallback: "व-क़्त", ipa: "ʋəqt̪", softBreathAfter: false, category: "guttural_nuqta" },
    { hinglish: "ishq", hinglishVariants: ["ishq", "ishk"], wrongHindi: ["इश्क"], displayHindi: "इश्क़", spokenHindi: "इश्क़", syllableBreakFallback: "इश्-क़", ipa: "ɪʃq", softBreathAfter: false, category: "guttural_nuqta" },
    { hinglish: "gham", hinglishVariants: ["gham", "gam"], wrongHindi: ["गम"], displayHindi: "ग़म", spokenHindi: "ग़म", syllableBreakFallback: "ग़म", ipa: "ɣəm", softBreathAfter: false, category: "guttural_nuqta" },
    { hinglish: "ghalti", hinglishVariants: ["ghalti", "galti"], wrongHindi: ["गलती"], displayHindi: "ग़लती", spokenHindi: "ग़लती", syllableBreakFallback: "ग़ल-ती", ipa: "ɣəl.t̪iː", softBreathAfter: false, category: "guttural_nuqta" },

    // 4. Vowel, Compound & Ending Traps
    { hinglish: "humsafar", hinglishVariants: ["humsafar", "hamsafar"], wrongHindi: ["हमसफर"], displayHindi: "हमसफ़र", spokenHindi: "हमसफ़र", syllableBreakFallback: "हम-सफ़र", ipa: "həm.sə.fər", softBreathAfter: false, category: "vowel_ending_trap" },
    { hinglish: "mehfil", hinglishVariants: ["mehfil", "mahfil"], wrongHindi: ["महफिल"], displayHindi: "महफ़िल", spokenHindi: "महफ़िल", syllableBreakFallback: "मह-फ़िल", ipa: "mɛɦ.fɪl", softBreathAfter: false, category: "vowel_ending_trap" },
    { hinglish: "bepanah", hinglishVariants: ["bepanah", "bepanaah"], wrongHindi: ["बेपनाह"], displayHindi: "बेपनाह", spokenHindi: "बेपनाह", syllableBreakFallback: "बे-पनाह", ipa: "beː.pə.nɑːɦ", softBreathAfter: true, category: "vowel_ending_trap" },
    { hinglish: "nigah", hinglishVariants: ["nigah", "nigaah"], wrongHindi: ["निगाह"], displayHindi: "निगाह", spokenHindi: "निगाह", syllableBreakFallback: "नि-गाह", ipa: "nɪ.ɡɑːɦ", softBreathAfter: true, category: "vowel_ending_trap" },
    { hinglish: "tabah", hinglishVariants: ["tabah", "tabaah"], wrongHindi: ["तबाह"], displayHindi: "तबाह", spokenHindi: "तबाह", syllableBreakFallback: "त-बाह", ipa: "t̪ə.bɑːɦ", softBreathAfter: true, category: "vowel_ending_trap" },
    { hinglish: "aankhein", hinglishVariants: ["aankhein", "aankhen", "ankhein"], wrongHindi: ["आंखे", "आँखे", "आंखें"], displayHindi: "आँखें", spokenHindi: "आँखें", syllableBreakFallback: "आँ-खें", ipa: "ɑ̃ː.kʰẽː", softBreathAfter: false, category: "vowel_ending_trap" },
    { hinglish: "yaadein", hinglishVariants: ["yaadein", "yaaden", "yadein"], wrongHindi: ["यादे"], displayHindi: "यादें", spokenHindi: "यादें", syllableBreakFallback: "या-दें", ipa: "jɑː.d̪ẽː", softBreathAfter: false, category: "vowel_ending_trap" },
    { hinglish: "baatein", hinglishVariants: ["baatein", "baaten", "batein"], wrongHindi: ["बाते"], displayHindi: "बातें", spokenHindi: "बातें", syllableBreakFallback: "बा-तें", ipa: "bɑː.t̪ẽː", softBreathAfter: false, category: "vowel_ending_trap" },
    { hinglish: "sukoon", hinglishVariants: ["sukoon", "sukun"], wrongHindi: ["सुकुन"], displayHindi: "सुकून", spokenHindi: "सुकून", syllableBreakFallback: "सु-कून", ipa: "sʊ.kuːn", softBreathAfter: false, category: "vowel_ending_trap" },
    { hinglish: "junoon", hinglishVariants: ["junoon", "junun"], wrongHindi: ["जुनुन"], displayHindi: "जुनून", spokenHindi: "जुनून", syllableBreakFallback: "जु-नून", ipa: "dʒʊ.nuːn", softBreathAfter: false, category: "vowel_ending_trap" },
  ];

  function stripNuqta(s) {
    return String(s || "").normalize("NFD").replace(/\u093C/g, "").normalize("NFC");
  }

  function findPoeticSeedEntry(word) {
    const raw = String(word || "").normalize("NFC").trim();
    if (!raw) return null;
    const low = raw.toLowerCase();
    const stripped = stripNuqta(raw);
    for (const e of POETIC_PRONUNCIATION_SEED) {
      if (e.hinglish === low || (Array.isArray(e.hinglishVariants) && e.hinglishVariants.includes(low))) return e;
      if (e.displayHindi === raw || e.spokenHindi === raw) return e;
      if (Array.isArray(e.wrongHindi) && e.wrongHindi.includes(raw)) return e;
      if (stripped && stripNuqta(e.displayHindi) === stripped) return e;
    }
    return null;
  }

  window.MEHFIL_POETIC_PRONUNCIATION_SEED = POETIC_PRONUNCIATION_SEED;
  window.MEHFIL_MASTER_CALIBRATION_TEXT = MASTER_CALIBRATION_PARAGRAPH;
  window.MEHFIL_CALIBRATION_PHONEMES = CALIBRATION_PHONEMES;
  window.findPoeticPronunciationSeed = findPoeticSeedEntry;
})();
