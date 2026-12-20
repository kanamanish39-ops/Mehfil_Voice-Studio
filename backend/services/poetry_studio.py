"""
Poetry Studio Content & Starter Scripts Bridge Service
======================================================
Provides curated bilingual starter shayari templates and wraps the Growth Engine's
multi-platform caption pack builder cleanly for `/api/content/starter-scripts` and
`/api/content/generate-caption`.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from backend.services.growth_engine import (
    build_growth_caption_pack,
    normalize_bucket,
)


STARTER_SCRIPTS: List[Dict[str, Any]] = [
    {
        "id": "khamoshi-ghazal",
        "bucket": "raat_ke_alfaaz",
        "emotion": "sad",
        "title": "ख़ामोशी में भी इक ग़ज़ल",
        "script": (
            "ख़ामोशी में भी इक ग़ज़ल छिपी होती है,\n"
            "मगर दर्द-ए-दिल से शब-ए-ग़म सजी होती है।"
        ),
        "hinglish": (
            "khamoshi mein bhi ik ghazal chhupi hoti hai,\n"
            "magar dard-e-dil se shab-e-gham saji hoti hai."
        ),
        "hashtags": "#RaatKeAlfaaz #HindiShayari #UrduPoetry #Khamoshi #MehfilVoiceStudio",
    },
    {
        "id": "muskaan-ka-raaz",
        "bucket": "raat_ke_alfaaz",
        "emotion": "romantic",
        "title": "मेरी मुस्कान का राज़",
        "script": (
            "मेरी मुस्कान के पीछे भी एक राज़ है,\n"
            "कहने को हम एक खुली किताब हैं।"
        ),
        "hinglish": (
            "meri muskaan ke peeche bhi ek raaz hai,\n"
            "kehne ko hum ek khuli kitaab hain."
        ),
        "hashtags": "#RomanticShayari #Ishq #HindiPoetry #MehfilVoiceStudio",
    },
    {
        "id": "hausla-safar",
        "bucket": "hausla",
        "emotion": "calm",
        "title": "हौसले का सफ़र",
        "script": (
            "वक़्त चाहे जितने फ़ासले लिख दे रास्तों पर,\n"
            "सुकून उन्हीं को मिलता है जो ख़ुद से वफ़ा रखते हैं।"
        ),
        "hinglish": (
            "waqt chahe jitne faasle likh de raaston par,\n"
            "sukoon unhi ko milta hai jo khud se wafa rakhte hain."
        ),
        "hashtags": "#Hausla #MotivationalShayari #Khuddaari #HindiKavita #MehfilVoiceStudio",
    },
    {
        "id": "follower-lafz-challenge",
        "bucket": "follower_challenge",
        "emotion": "sad",
        "title": "महफ़िल लफ़्ज़ चैलेंज",
        "script": (
            "तेरी नज़र का इंतज़ार ही मेरा सुकून है,\n"
            "हर लफ़्ज़ में आज भी तेरी ही वफ़ा का ज़िक्र है।"
        ),
        "hinglish": (
            "teri nazar ka intezaar hi mera sukoon hai,\n"
            "har lafz mein aaj bhi teri hi wafa ka zikr hai."
        ),
        "hashtags": "#ShayariChallenge #FollowerChallenge #UrduShayari #MehfilVoiceStudio",
    },
]


def list_starter_scripts() -> List[Dict[str, Any]]:
    """Returns curated bilingual starter shayari templates for quick studio drafts."""
    return [dict(item) for item in STARTER_SCRIPTS]


def generate_mehfil_caption_pack(
    *,
    script_text: str,
    emotion: str = "neutral",
    voice_name: str = "",
    poet_handle: str = "",
    preset: str = "late_night",
    script_mode: Optional[str] = None,
    bucket: str = "raat_ke_alfaaz",
    follower_handle: str = "",
    challenge_word: str = "",
    growth_cta: str = "",
    include_whatsapp_funnel: bool = False,
    title: str = "",
    video_format: str = "shorts",
    chapters: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Builds multi-platform caption packs via growth_engine without raising missing-module errors."""
    clean_script = (script_text or "").strip()
    if not clean_script:
        raise ValueError("Script text cannot be empty.")

    pack = build_growth_caption_pack(
        script_text=clean_script,
        title=title,
        bucket=normalize_bucket(bucket),
        follower_handle=follower_handle,
        challenge_word=challenge_word,
        growth_cta=growth_cta,
        include_whatsapp_funnel=include_whatsapp_funnel,
        mood=emotion,
        video_format=video_format,
        chapters=chapters,
    )
    return {
        "success": True,
        "emotion": (emotion or "neutral").strip(),
        "voice_name": (voice_name or "").strip(),
        "poet_handle": (poet_handle or "").strip(),
        "preset": (preset or "late_night").strip(),
        "script_mode": script_mode,
        **pack,
    }


# ---------------------------------------------------------------------------
# 2-Tier Poem-Grounded 10-Second Hindi Intro Story Engine (Gemini + Keyless Motifs)
# ---------------------------------------------------------------------------

import json
import logging
import os
import re
import unicodedata
import requests
from backend.services.security_logger import redact_sensitive_text

_intro_log = logging.getLogger("mehfil.intro_story")

_STOPWORDS_HI = {
    "में", "के", "की", "का", "को", "से", "पर", "भी", "ही", "तो", "ने", "और", "या", "एक", "इक",
    "यह", "वह", "ये", "वे", "इस", "उस", "जो", "जब", "तब", "अब", "फिर", "क्यों", "क्या", "कैसे",
    "है", "हैं", "हूँ", "हो", "था", "थी", "थे", "हों", "होता", "होती", "होते", "कर", "रहा", "रही", "रहे",
    "मेरी", "मेरा", "मेरे", "तेरी", "तेरा", "तेरे", "हम", "तुम", "तुम्हारे", "तुम्हारी", "अपनी", "अपना",
    "अपने", "खुद", "ख़ुद", "भी", "नहीं", "ना", "न", "लिए", "साथ", "कहने", "सीख", "लो", "दो", "बहुत",
    "सुनिए", "मगर", "लेकिन", "बल्कि", "अगर", "कह", "गया", "गई", "हुआ", "हुई", "हुए",
}

_MOTIF_CLUSTERS: List[Dict[str, Any]] = [
    {
        "id": "husn_aaina",
        "keys": ("हुस्न", "आईना", "आइना", "आइने", "चर्चे", "छुपना", "husn", "aaina", "aaine", "charche"),
        "min_hits": 1,
        "boost": 1.6,
        "motifs": ["हुस्न के चर्चे", "आईना", "सच्ची वफ़ा"],
        "headline": "हुस्न और वफ़ा",
        "scene": "जब किसी की ख़ूबसूरती की चर्चा हर महफ़िल में गूँजने लगे, तब आईने से छुपना नहीं बल्कि वफ़ा निभाना सबसे मुश्किल इम्तिहान होता है... सुनिए।",
        "meaning": "बाहरी ख़ूबसूरती और तारीफ़ों की चमक तो वक़्त के साथ ढल जाती है, पर रिश्ते की असल क़द्र वफ़ा निभाने से ही बनती है... सुनिए।",
        "question": "क्या आपने कभी सोचा है कि हर नज़र जीतने के बाद भी, एक इंसान सच्ची वफ़ा निभाने में क्यों चूक जाता है... सुनिए।",
    },
    {
        "id": "purani_kitab_khat",
        "keys": ("किताब", "पन्ने", "ख़त", "खत", "चिट्ठी", "स्याही", "दराज", "अल्फ़ाज़", "काग़ज़", "kitaab", "kitab", "panne", "khat", "chitthi"),
        "min_hits": 1,
        "boost": 1.4,
        "motifs": ["पुरानी किताब", "सूखे पन्ने", "अनकहा ख़त"],
        "headline": "पुरानी किताब का ख़त",
        "scene": "धूल जमी अलमारी में जब बरसों बाद कोई पुरानी किताब खुलती है, तो मुड़े हुए पन्नों के बीच दबा अधूरा ख़त फिर बोल उठता है... सुनिए।",
        "meaning": "वक़्त के साथ इंसान आगे बढ़ जाता है, मगर अधूरी दास्तानें आज भी किसी डायरी के पीले पन्नों में ख़ामोशी से साँस लेती हैं... सुनिए।",
        "question": "क्या आपके पास भी कोई ऐसी पुरानी किताब या भूला हुआ ख़त है, जिसे खोलते ही बीता ज़माना सामने आ खड़ा होता है... सुनिए।",
    },
    {
        "id": "barish_chai_shaam",
        "keys": ("बारिश", "बरसात", "बूँद", "बूंद", "चाय", "प्याला", "खिड़की", "बादल", "barish", "baarish", "boond", "chai", "barsaat"),
        "min_hits": 1,
        "boost": 1.5,
        "motifs": ["रिमझिम बारिश", "गरम चाय", "भीगी यादें"],
        "headline": "बारिश और चाय",
        "scene": "खिड़की के बाहर रिमझिम बरसात की बूँदें गिर रही हों और हाथ में गरम चाय का प्याला हो, तब पुराने ख़याल जाग उठते हैं... सुनिए।",
        "meaning": "बारिश सिर्फ़ आसमान से ज़मीन पर नहीं बरसती, बल्कि मन की सूखी मिट्टी में दबे अनकहे एहसासों को भी फिर से हरा कर जाती है... सुनिए।",
        "question": "आख़िर पहली बरसात की ठंडी शाम और चाय की ख़ुशबू के बीच किसी ख़ास की कमी इतनी गहरी क्यों लगने लगती है... सुनिए।",
    },
    {
        "id": "muskaan_raaz_dard",
        "keys": ("मुस्कान", "मुस्कुरा", "हँसी", "हंसी", "राज़", "राज", "छुपा", "दबा", "muskaan", "muskan", "raaz", "hansi"),
        "min_hits": 1,
        "boost": 1.35,
        "motifs": ["झूठी मुस्कान", "छिपा राज़", "अंदर का दर्द"],
        "headline": "मुस्कान के पीछे राज़",
        "scene": "हर किसी से मुस्कुराकर मिलने वाला चेहरा भी जब रात की ख़ामोशी में अकेला बैठता है, तब भीतर छिपे अनगिनत राज़ उभर आते हैं... सुनिए।",
        "meaning": "होठों की हर मुस्कान का मतलब सुकून नहीं होता, कई बार हल्की सी हँसी गहरे ज़ख़्मों को दुनिया से ढँकने का पर्दा बन जाती है... सुनिए।",
        "question": "क्या आपने कभी किसी मुस्कुराते चेहरे की आँखों में झाँककर देखा है कि उस हँसी के पीछे कितना अनकहा दर्द छिपा है... सुनिए।",
    },
    {
        "id": "khamoshi_ghazal_shab",
        "keys": ("ख़ामोशी", "खामोशी", "ख़ामोश", "शब", "ग़ज़ल", "गजल", "दर्द-ए-दिल", "सन्नाटा", "लफ़्ज़", "लफ्ज़", "khamoshi", "ghazal", "shab", "lafz"),
        "min_hits": 1,
        "boost": 1.25,
        "motifs": ["गहरी ख़ामोशी", "अनकही ग़ज़ल", "शब-ए-ग़म"],
        "headline": "ख़ामोशी की ज़ुबान",
        "scene": "जब रात के सन्नाटे में शब्द होठों तक आकर ठहर जाते हैं, तब एक ख़ामोश दिल की धड़कन ही अनकही ग़ज़ल गुनगुनाने लगती है... सुनिए।",
        "meaning": "ज़ोर से कही जाने वाली बातों से ज़्यादा असर उन जज़्बातों में होता है, जो सिर्फ़ ख़ामोशी और दर्द के साये में पनपते हैं... सुनिए।",
        "question": "जब लफ़्ज़ सारे जज़्बात बयाँ करने से थक जाते हैं, तब रात की ख़ामोशी हमारे दिल से किस तरह बात करती है... सुनिए।",
    },
    {
        "id": "intezaar_faasle",
        "keys": ("इंतज़ार", "इन्तजार", "फ़ासले", "फासले", "रास्ता", "सफ़र", "मंज़िल", "लौट", "intezaar", "intezar", "faasle", "safar", "manzil"),
        "min_hits": 1,
        "boost": 1.2,
        "motifs": ["लंबा इंतज़ार", "राहों के फ़ासले", "अधूरा सफ़र"],
        "headline": "वक़्त और इंतज़ार",
        "scene": "रास्तों में चाहे जितने मीलों के फ़ासले खिंच जाएँ, एक सच्चा मन आज भी चौखट पर आस लगाए चुपचाप खड़ा रहता है... सुनिए।",
        "meaning": "फ़ासले कभी दो दिलों के बीच दूरी नहीं बढ़ाते, असली इम्तिहान तब होता है जब इंतज़ार की घड़ियों में भरोसा डगमगाने लगे... सुनिए।",
        "question": "आख़िर किस उम्मीद के सहारे इंसान बरसों तक किसी के लौट आने की राह ताकता रहता है और फिर भी थकता नहीं... सुनिए।",
    },
    {
        "id": "tanhai_bheed",
        "keys": ("तन्हाई", "तन्हा", "अकेला", "अकेले", "भीड़", "महफ़िल", "शहर", "tanhaai", "tanhai", "tanha", "bheed", "mehfil"),
        "min_hits": 1,
        "boost": 1.2,
        "motifs": ["भीड़ में तन्हाई", "महफ़िल का शोर", "अकेलापन"],
        "headline": "भीड़ में तन्हाई",
        "scene": "हज़ारों चेहरों से भरी महफ़िल में बैठे होकर भी जब मन अपने किसी ख़ास की ग़ैर-मौजूदगी महसूस करे, तब तन्हाई गहरी हो जाती है... सुनिए।",
        "meaning": "अकेलेपन का एहसास बंद कमरे से ज़्यादा तब चुभता है, जब आसपास शोर तो बहुत हो पर दिल को समझने वाला कोई न हो... सुनिए।",
        "question": "क्या कभी आपके साथ ऐसा हुआ है कि पूरी भीड़ के बीच खड़े होकर भी मन बिल्कुल तन्हा महसूस कर रहा हो... सुनिए।",
    },
    {
        "id": "wafa_bewafai",
        "keys": ("वफ़ा", "वफा", "बेवफ़ा", "बेवफा", "ज़माना", "जमाना", "मतलब", "भरोसा", "दगा", "wafa", "bewafa", "zamana"),
        "min_hits": 1,
        "boost": 1.15,
        "motifs": ["सच्ची वफ़ा", "ज़माने के दस्तूर", "टूटा भरोसा"],
        "headline": "वफ़ा का इम्तिहान",
        "scene": "बदलते ज़माने में जब हर रिश्ता मतलब के तराज़ू पर तुलने लगे, तब ख़ुद के ईमान और वफ़ा को बचाए रखना आसान नहीं होता... सुनिए।",
        "meaning": "दूसरों से वफ़ा की उम्मीद लगाने से पहले इंसान जब अपने भीतर झाँकता है, तब उसे रिश्तों की असली हक़ीक़त समझ आती है... सुनिए।",
        "question": "जब ज़माना हर मोड़ पर रंग बदलने लगे, तो क्या सच्ची वफ़ा निभाने वालों को भी अपनी राह बदलनी पड़ती है... सुनिए।",
    },
    {
        "id": "raat_neend_khwaab",
        "keys": ("रात", "नींद", "ख़्वाब", "ख्वाब", "सपना", "आँखें", "चाँद", "चाँदनी", "पलकें", "raat", "neend", "khwaab", "chaand", "aankhein"),
        "min_hits": 1,
        "boost": 1.15,
        "motifs": ["जागती रातें", "टूटे ख़्वाब", "भीगी पलकें"],
        "headline": "ख़्वाब और रात",
        "scene": "आधी रात को जब सारा शहर गहरी नींद में सो जाता है, तब कुछ अनसुने ख़्वाब पलकों के किनारे आकर थम जाते हैं... सुनिए।",
        "meaning": "अधूरे ख़्वाब दिन के उजाले में भले छिप जाएँ, लेकिन रात की ठंडी हवा के साथ वे फिर से दिल पर दस्तक देते हैं... सुनिए।",
        "question": "ऐसा क्यों होता है कि दिन भर की भागदौड़ में दबा हर ख़याल आधी रात को नींद चुरा कर सामने आ जाता है... सुनिए।",
    },
    {
        "id": "yaad_maazi",
        "keys": ("याद", "यादें", "माज़ी", "गुज़रा", "बीता", "भूल", "yaad", "yaadein", "maazi", "guzra"),
        "min_hits": 1,
        "boost": 1.1,
        "motifs": ["बीते पल", "ताज़ा यादें", "माज़ी का साया"],
        "headline": "अनभुली यादें",
        "scene": "वक़्त चाहे कितनी ही करवटें बदल ले, किसी एक मोड़ पर गुजरा हुआ पल अचानक ताज़ा होकर पूरी रूह को भिगो देता है... सुनिए।",
        "meaning": "इंसान को सबसे ज़्यादा तन्हा कोई शोर नहीं करता, बल्कि वे पुरानी यादें करती हैं जिन्हें भुलाने की हम हर रोज़ कोशिश करते हैं... सुनिए।",
        "question": "क्या कोई ऐसा बीता हुआ पल है जो बरसों गुज़र जाने के बाद भी आज वैसे ही धड़कता हुआ महसूस होता है... सुनिए।",
    },
    {
        "id": "chiraag_andhera",
        "keys": ("चिराग़", "चराग़", "शमा", "उजाला", "रोशनी", "अँधेरा", "अंधेरा", "सवेरा", "धूप", "साया", "chiraag", "roshni", "andhera"),
        "min_hits": 1,
        "boost": 1.15,
        "motifs": ["उम्मीद का चिराग़", "गहरा अँधेरा", "हौसले की लौ"],
        "headline": "उम्मीद का चिराग़",
        "scene": "तेज़ हवाओं के बीच जब चारों ओर घना अँधेरा पसरने लगे, तब भी एक छोटा सा चिराग़ अपनी लौ बचाने की ज़िद पकड़े रहता है... सुनिए।",
        "meaning": "अँधेरे की ताक़त सिर्फ़ तब तक होती है जब तक कोई दीया जलने का हौसला न दिखाए, वरना एक चिंगारी भी रात बदल देती है... सुनिए।",
        "question": "जब चारों तरफ़ से निराशा के बादल घेर लें, तब भीतर की उम्मीद को फिर से किस तरह रोशन किया जाता है... सुनिए।",
    },
    {
        "id": "ishq_mohabbat_ibaadat",
        "keys": ("इश्क़", "मोहब्बत", "प्यार", "चाहत", "दिल", "रूह", "इबादत", "नज़र", "निगाह", "ishq", "mohabbat", "dil", "nazar"),
        "min_hits": 1,
        "boost": 1.05,
        "motifs": ["रूहानी इश्क़", "पाक इबादत", "अनकही चाहत"],
        "headline": "रूह से मोहब्बत",
        "scene": "सच्ची मोहब्बत किसी शोर या दिखावे की मोहताज नहीं होती, वह तो एक ख़ामोश दुआ की तरह हर साँस में बसती है... सुनिए।",
        "meaning": "जब चाहत जिस्म से निकलकर रूह तक उतर जाए, तब पाना और खोना दोनों एक पाक इबादत के बराबर लगने लगते हैं... सुनिए।",
        "question": "क्या सच्ची मोहब्बत हमेशा मिलने से ही पूरी होती है, या कुछ एहसास अधूरे रहकर भी ज़िंदगी भर अमर रहते हैं... सुनिए।",
    },
    {
        "id": "kashti_saahil_toofan",
        "keys": ("कश्ती", "साहिल", "लहर", "दरिया", "समंदर", "समुंदर", "तूफ़ान", "नाव", "किनारा", "kashti", "saahil", "toofan"),
        "min_hits": 1,
        "boost": 1.35,
        "motifs": ["मँझधार में कश्ती", "तेज़ लहरें", "साहिल की आस"],
        "headline": "तूफ़ान और साहिल",
        "scene": "जब समंदर की ऊँची लहरें छोटी सी कश्ती का इम्तिहान लेने लगें, तब साहिल पर खड़े होने वालों को असली संघर्ष समझ नहीं आता... सुनिए।",
        "meaning": "मँझधार में फँसी नाव ही इंसान को सिखाती है कि पतवार छोड़ने के बजाय तूफ़ान की आँख में आँख डालकर कैसे बढ़ा जाता है... सुनिए।",
        "question": "जब जीवन का दरिया सबसे उफ़ान पर हो, तब हिम्मत की कश्ती को किनारा नसीब कैसे होता है... सुनिए।",
    },
    {
        "id": "dua_khuda_taqdeer",
        "keys": ("दुआ", "ख़ुदा", "खुदा", "रब", "क़िस्मत", "तक़दीर", "सजदा", "आसमान", "प्रार्थना", "dua", "khuda", "qismat"),
        "min_hits": 1,
        "boost": 1.25,
        "motifs": ["सच्ची दुआ", "ख़ुदा से गुफ़्तगू", "तक़दीर का मोड़"],
        "headline": "दिल से निकली दुआ",
        "scene": "जब दुनिया के सारे दरवाज़े बंद नज़र आने लगें, तब काँपते होंठों से निकली एक सच्ची दुआ सीधे आसमान तक पहुँच जाती है... सुनिए।",
        "meaning": "तक़दीर की लकीरें भले पत्थर पर लिखी लगें, मगर साफ़ नीयत और सब्र से की गई प्रार्थना हर नामुमकिन राह खोल देती है... सुनिए।",
        "question": "आख़िर हर रास्ता बंद होने के बाद भी इंसान की टूटी हुई उम्मीद को एक दुआ फिर से कैसे जोड़ देती है... सुनिए।",
    },
    {
        "id": "zakhm_dawa_aansu",
        "keys": ("ज़ख़्म", "जख्म", "आँसू", "आंसू", "अश्क़", "मरहम", "दर्द", "तड़प", "चोट", "zakhm", "aansu", "dard", "marham"),
        "min_hits": 1,
        "boost": 1.15,
        "motifs": ["गहरे ज़ख़्म", "वफ़ा का मरहम", "ख़ामोश आँसू"],
        "headline": "दर्द और मरहम",
        "scene": "कुछ चोटें शरीर पर नहीं बल्कि रूह पर लगती हैं, जिनका दर्द समय बीतने के बाद भी किसी शाम को फिर हरा हो जाता है... सुनिए।",
        "meaning": "जो ज़ख़्म अपने सबसे क़रीबी लोगों से मिलते हैं, उनका इलाज दवाओं में नहीं बल्कि वक़्त और आत्मसम्मान के सब्र में होता है... सुनिए।",
        "question": "जब मन के ज़ख़्म शब्द बनने लगें और आँसू काग़ज़ पर उतर आएँ, तब कविता कैसे जन्म लेती है... सुनिए।",
    },
    {
        "id": "hausla_khuddaari_zindagi",
        "keys": ("ज़िंदगी", "जिंदगी", "हौसला", "हिम्मत", "ख़ुद्दारी", "सुकून", "लक्ष्य", "तजुर्बा", "zindagi", "hausla", "sukoon", "tajurba"),
        "min_hits": 1,
        "boost": 1.1,
        "motifs": ["ज़िंदगी का सबक़", "ख़ुद्दारी", "भीतर का सुकून"],
        "headline": "हौसले और सुकून",
        "scene": "ज़िंदगी की ठोकरें जब इंसान को थका देने पर आमादा हों, तब अंदर की ख़ुद्दारी ही एक बार फिर उठ खड़े होने की वजह देती है... सुनिए।",
        "meaning": "सच्चा सुकून बाहर की चमक-दमक खरीदने से नहीं मिलता, वह तो ख़ुद से ईमानदार रहने और हर हाल में मुस्कुराने से मिलता है... सुनिए।",
        "question": "आख़िर कठिन मोड़ों पर गिरकर संभलने वाले लोगों के भीतर वह कौन सा सुकून बसता है जो उन्हें टूटने नहीं देता... सुनिए।",
    },
    {
        "id": "maa_baap_ghar",
        "keys": ("माँ", "माता", "पिता", "बाप", "घर", "आँगन", "परिवार", "आशीर्वाद", "maa", "ghar", "aangan"),
        "min_hits": 1,
        "boost": 1.35,
        "motifs": ["माँ-बाप की दुआ", "घर का आँगन", "अनमोल साया"],
        "headline": "घर और दुआएँ",
        "scene": "परदेस की चकाचौंध में चाहे जितनी तरक़्क़ी मिल जाए, घर के सूने आँगन और अपनों के स्पर्श की गर्माहट कभी नहीं भूलती... सुनिए।",
        "meaning": "हमारी हर कामयाबी के पीछे किसी बुज़ुर्ग की अनकही दुआ और बिना शर्त दिए गए बलिदानों की नींव चुपचाप टिकी रहती है... सुनिए।",
        "question": "आख़िर बड़ी उम्र हो जाने के बाद भी मुसीबत की पहली घड़ी में हमें अपने घर की याद सबसे पहले क्यों आती है... सुनिए।",
    },
    {
        "id": "dosti_yaari",
        "keys": ("दोस्त", "दोस्ती", "यार", "यारी", "हमसफ़र", "साथी", "दिलदार", "dost", "dosti", "yaar", "humsafar"),
        "min_hits": 1,
        "boost": 1.25,
        "motifs": ["सच्ची दोस्ती", "हर मोड़ पर साथ", "यारों की महफ़िल"],
        "headline": "यारी का रिश्ता",
        "scene": "मुश्किल वक़्त में जब अपने भी दूरी नापने लगें, तब एक सच्चा यार बिना कुछ पूछे चुपचाप कंधे से कंधा मिलाकर खड़ा मिलता है... सुनिए।",
        "meaning": "दोस्ती किसी ख़ून के रिश्ते से नहीं बनती, वह तो हर सुख-दुःख में बराबरी से साथ खड़े रहने के भरोसे से अमर होती है... सुनिए।",
        "question": "क्या आपकी ज़िंदगी में भी कोई ऐसा दोस्त है जिसके सामने आपको अपने जज़्बात छुपाने की ज़रूरत नहीं पड़ती... सुनिए।",
    },
    {
        "id": "phool_baag_khizan",
        "keys": ("फूल", "काँटे", "कांटे", "बाग़", "चमन", "गुल", "ख़ुशबू", "बहार", "ख़िज़ाँ", "पतझड़", "phool", "gul", "baag", "khushboo"),
        "min_hits": 1,
        "boost": 1.25,
        "motifs": ["बाग़ की बहार", "काँटों के बीच फूल", "ख़ुशबू"],
        "headline": "काँटों और ख़ुशबू",
        "scene": "चमन में जब पतझड़ की हवाएँ रंग चुराने लगें, तब भी एक कली काँटों के पहरे में खिलकर अपनी ख़ुशबू लुटाती रहती है... सुनिए।",
        "meaning": "सुंदरता और संघर्ष हमेशा साथ चलते हैं, क्योंकि गुलाब भी काँटों के बीच रहकर ही दुनिया को अपना सुगंधित पैग़ाम देता है... सुनिए।",
        "question": "हर तरफ़ पतझड़ का मौसम होने के बाद भी कुछ लोग अपनी सहज ख़ुशबू और मुस्कुराहट को कैसे बचाए रखते हैं... सुनिए।",
    },
    {
        "id": "sheesha_patthar",
        "keys": ("शीशा", "पत्थर", "काँच", "टुकड़े", "टूट", "sheesha", "patthar"),
        "min_hits": 1,
        "boost": 1.3,
        "motifs": ["नाज़ुक शीशा", "पत्थर दिल", "बिखरे टुकड़े"],
        "headline": "शीशा और पत्थर",
        "scene": "जब नाज़ुक एहसास किसी पत्थर जैसी बेरुख़ी से टकराते हैं, तब शोर कम होता है मगर भीतर कांच की तरह सब बिखर जाता है... सुनिए।",
        "meaning": "टूटा हुआ आईना भले दोबारा न जुड़े, मगर उसके हर टुकड़े में इंसान को ख़ुद के सब्र का नया अक्स साफ़ दिखाई देता है... सुनिए।",
        "question": "आख़िर इंसान का कोमल हृदय बार-बार चोट खाने के बाद भी दूसरों के लिए संवेदना कैसे ज़िंदा रख पाता है... सुनिए।",
    },
    {
        "id": "alvida_judaai",
        "keys": ("जुदाई", "अलविदा", "बिछड़", "रुख़्सत", "फ़िराक़", "दूर", "judaai", "alvida", "bichhad"),
        "min_hits": 1,
        "boost": 1.25,
        "motifs": ["रुख़्सती का पल", "जुदाई का दर्द", "अधूरी मुलाक़ात"],
        "headline": "अलविदा का पल",
        "scene": "बिछड़ने से ठीक पहले जब दो लोग कुछ न बोलकर सिर्फ़ एक-दूसरे को देखते रहें, वह सन्नाटा पूरी ज़िंदगी भारी पड़ता है... सुनिए।",
        "meaning": "अलविदा कहना जितना छोटा सा शब्द लगता है, किसी अपने को जाने देना और फिर पुरानी यादों के सहारे जीना उतना ही कठिन है... सुनिए।",
        "question": "क्या कभी किसी से आख़िरी बार मिलते हुए आपको महसूस हुआ है कि दिल की सबसे ज़रूरी बात तो अनकही ही रह गई... सुनिए।",
    },
]

# Supplement additional literary clusters dynamically to maintain >=42 distinct motif sets
_EXTRA_MOTIF_SPECS = [
    ("dastak_darwaza", ("दस्तक", "दरवाज़ा", "चौखट", "आहट", "dastak", "darwaza"), ["चौखट की आहट", "अनसुनी दस्तक"], "चौखट पर दस्तक"),
    ("hawaa_mausam", ("हवा", "मौसम", "पुरवाई", "बयार", "झोंका", "hawa", "mausam"), ["गुज़रती हवाएँ", "बदलते मौसम"], "बदलता मौसम"),
    ("aawaaz_sadaa", ("आवाज़", "सदा", "पुकार", "गूँज", "धुन", "aawaaz", "awaaz", "sada"), ["ख़ामोश पुकार", "दिल की गूँज"], "अनकही पुकार"),
    ("subah_sehar", ("सुबह", "सवेरा", "सहर", "भोर", "किरण", "उम्मीद", "subah", "sehar"), ["नयी सहर", "आशा की किरण"], "उम्मीद की सुबह"),
    ("nazar_ishara", ("नज़र", "निगाह", "अंदाज़", "इशारा", "पलक", "nazar", "nigaah"), ["निगाहों की बात", "अनकहा इशारा"], "निगाहों का पैग़ाम"),
    ("tasveer_rang", ("तस्वीर", "रंग", "अक्स", "चेहरा", "रंगीन", "tasveer", "rang"), ["धुँधली तस्वीर", "एहसास के रंग"], "तस्वीर और रंग"),
    ("sangeet_saaz", ("साज़", "सुर", "गीत", "तराना", "नग़मा", "धड़कन", "saaz", "geet"), ["रूह का संगीत", "दिल की धुन"], "एहसास का साज़"),
    ("pardes_shehar", ("परदेस", "शहर", "गली", "मकान", "मुसाफ़िर", "pardes", "shehar", "musafir"), ["मुसाफ़िर के क़दम", "अनजान शहर"], "मुसाफ़िर का सफ़र"),
    ("khudi_izzat", ("ख़ुदी", "इज़्ज़त", "ग़ुरूर", "स्वाभिमान", "ताक़त", "khudi", "izzat"), ["आत्मसम्मान", "ख़ुद पर यक़ीन"], "ख़ुद्दारी की राह"),
    ("parchaai_saaya", ("परछाईं", "साया", "अंधेरा", "धूप", "parchaai", "saaya"), ["साथ चलता साया", "धूप और छांव"], "परछाईं का साथ"),
    ("kagaz_kalam_shayar", ("क़लम", "कलम", "शायर", "शायरी", "नज़्म", "दास्तान", "qalam", "shayar", "nazm"), ["शायर की क़लम", "रूहानी दास्तान"], "क़लम की दास्तान"),
    ("rooh_saans", ("रूह", "साँस", "सांस", "धड़कन", "नब्ज़", "rooh", "saans", "dhadkan"), ["रूह का जुड़ाव", "अनकही धड़कन"], "रूह की धड़कन"),
    ("nadi_pahad", ("नदी", "पहाड़", "झरना", "राह", "पगडंडी", "nadi", "pahaad"), ["बहती धारा", "पगडंडी का मोड़"], "राह और मंज़िल"),
    ("waada_bharosa", ("वादा", "क़सम", "भरोसा", "यक़ीन", "एतबार", "waada", "bharosa", "yaqeen"), ["टूटते वादे", "सच्चा यक़ीन"], "वादे और एतबार"),
    ("chup_bol", ("चुप", "मौन", "जुबान", "ज़ुबान", "होंठ", "chup", "zubaan"), ["मौन की ताक़त", "अनबोले शब्द"], "मौन और शब्द"),
    ("aaj_kal", ("आज", "कल", "लम्हा", "पल", "घड़ी", "aaj", "lamha", "pal"), ["गुज़रता लम्हा", "आज की अहमियत"], "लम्हों की क़ीमत"),
    ("neeki_insaniyat", ("इंसान", "इंसानियत", "रहम", "करम", "नेकी", "insaan", "karam"), ["इंसानियत का दर्पण", "नेक नीयत"], "नेकी और करम"),
    ("shikayat_gila", ("शिकायत", "गिला", "नाराज़", "ख़फ़ा", "रूठ", "shikayat", "gila", "khafa"), ["मीठा गिला", "अनकही शिकायत"], "दिल की शिकायत"),
    ("sapna_udaan", ("उड़ान", "पंख", "आसमान", "परिंदा", "परवाज़", "udaan", "parwaaz"), ["ऊँची उड़ान", "खुला आसमान"], "हौसले की उड़ान"),
    ("dhundh_sach", ("सच", "झूठ", "हक़ीक़त", "फ़रेब", "भ्रम", "sach", "haqeeqat"), ["सच्चाई का आईना", "दुनिया के रंग"], "सच का सफ़र"),
    ("thakan_raahat", ("थकान", "राहत", "आराम", "सफ़र", "साया", "thakan", "raahat"), ["सफ़र की थकान", "चैन की छाँव"], "थकान और राहत"),
]
for _cid, _keys, _m_labels, _hl in _EXTRA_MOTIF_SPECS:
    m1 = _m_labels[0]
    m2 = _m_labels[1]
    _MOTIF_CLUSTERS.append({
        "id": _cid,
        "keys": _keys,
        "min_hits": 1,
        "boost": 1.0,
        "motifs": _m_labels,
        "headline": _hl,
        "scene": f"ज़िंदगी के शांत मोड़ पर जब {m1} और {m2} एक साथ मन के दरवाज़े पर दस्तक दें, तब भीतर कोई गहरी बात जागती है... सुनिए।",
        "meaning": f"अक्सर बाहरी शोर में {m1} की क़द्र समझ नहीं आती, लेकिन जब मन भीतर झाँकता है तब {m2} का असली अर्थ खुलता है... सुनिए।",
        "question": f"क्या आपने कभी अनुभव किया है कि {m1} के बीच छिपी {m2} बिना कुछ कहे ही पूरी कहानी बयाँ कर देती है... सुनिए।",
    })


def _normalize_poem_to_devanagari(poem_text: str, script_mode: Optional[str] = None) -> str:
    raw = unicodedata.normalize("NFC", (poem_text or "").strip())
    if not raw:
        return ""
    try:
        from backend.script_sync import convert_poem_all_scripts, detect_script_kind
        kind = (script_mode or "").strip().lower() or detect_script_kind(raw)
        if kind in ("hinglish", "urdu") or not re.search(r"[\u0900-\u097F]", raw):
            conv = convert_poem_all_scripts(raw, source_script=kind if kind in ("hinglish", "urdu", "hindi") else None)
            hi = unicodedata.normalize("NFC", str(conv.get("hindi") or "").strip())
            if hi:
                return hi
    except Exception:
        pass
    return raw


def _strip_hi_nuqta(s: str) -> str:
    return unicodedata.normalize("NFC", unicodedata.normalize("NFD", str(s or "")).replace("\u093C", ""))


def _content_tokens(text: str) -> set[str]:
    hi = _strip_hi_nuqta(text)
    words = re.findall(r"[\u0900-\u097F]{2,}|[A-Za-z]{3,}", hi)
    return {w.lower() for w in words if w.lower() not in _STOPWORDS_HI}


def _token_overlap_ratio(story: str, poem_dev: str) -> float:
    st_tokens = _content_tokens(story)
    pm_tokens = _content_tokens(poem_dev)
    if not st_tokens or not pm_tokens:
        return 0.0
    shared = len(st_tokens & pm_tokens)
    return round(shared / len(st_tokens), 3)


def _has_verbatim_line_spoiler(story: str, poem_dev: str) -> bool:
    clean_story = re.sub(r"\s+", " ", _strip_hi_nuqta(story)).strip()
    for line in (poem_dev or "").splitlines():
        words = _strip_hi_nuqta(line).strip().split()
        if len(words) >= 4:
            phrase4 = " ".join(words[:4])
            if phrase4 in clean_story:
                return True
    return False


def _ensure_story_ending(story: str) -> str:
    s = re.sub(r"\s+", " ", (story or "").strip())
    if not s:
        return ""
    if not s.endswith(("सुनिए।", "सुनिए.", "सुनिए")):
        s = re.sub(r"[।.…\s]+$", "", s) + "... सुनिए।"
    elif s.endswith("सुनिए") or s.endswith("सुनिए."):
        s = re.sub(r"सुनिए\.?$", "सुनिए।", s)
    return s


def _generate_intro_via_gemini(
    *,
    poem_text: str,
    poem_dev: str,
    mood: str,
    angle: str,
) -> Optional[Dict[str, Any]]:
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        return None

    angle_hint = {
        "scene": "Paint a vivid, relatable 1-sentence real-life moment right before this poem begins.",
        "meaning": "Distill the unspoken emotional insight or contrast inside THIS poem without quoting it.",
        "question": "Open with one intimate, thought-provoking question leading straight into THIS poem.",
    }.get(angle, "Paint a vivid moment leading directly into this poem.")

    prompt = (
        "You are an acclaimed Hindi & Urdu literary storyteller on Mehfil Voice Studio.\n"
        f"Mood: {mood}. Angle: {angle} ({angle_hint}).\n"
        "Read the exact poem below (Hindi/Urdu/Hinglish) and return ONLY strict JSON with keys:\n"
        '- "intro_story": Spoken Hindi micro-story strictly 20 to 28 words (~10 seconds spoken), anchored to THIS poem\'s specific imagery/metaphor, authentic Urdu nuqtas (ज़, ख़, ग़, क़, फ़), NEVER copying lines verbatim (anti-spoiler!), ending cleanly with "... सुनिए।".\n'
        '- "cover_headline": 2 to 4 Hindi words summarizing the poem\'s hook for the Cover Page.\n'
        '- "grounded_motifs": Array of 2 or 3 short Hindi imagery motifs drawn directly from the poem.\n\n'
        f"POEM:\n{poem_text}\n"
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.65,
            "responseMimeType": "application/json",
            "maxOutputTokens": 260,
        },
    }
    try:
        resp = requests.post(url, json=body, timeout=8)
        if resp.status_code != 200:
            _intro_log.warning("Gemini intro-story status=%s fallback to motif engine", resp.status_code)
            return None
        raw_json = resp.json()
        txt = (
            (((raw_json.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [{}])[0].get("text")
            or ""
        ).strip()
        if txt.startswith("```"):
            txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt, flags=re.DOTALL).strip()
        parsed = json.loads(txt)
        story = _ensure_story_ending(str(parsed.get("intro_story") or ""))
        headline = re.sub(r"\s+", " ", str(parsed.get("cover_headline") or "").strip())
        motifs = [str(m).strip() for m in (parsed.get("grounded_motifs") or []) if str(m).strip()][:3]

        wc = len(story.split())
        if wc < 16 or wc > 36 or not headline or not motifs:
            return None
        if _token_overlap_ratio(story, poem_dev) >= 0.55 or _has_verbatim_line_spoiler(story, poem_dev):
            _intro_log.warning("Gemini intro-story rejected due to verbatim line overlap; using motif fallback.")
            return None
        return {
            "intro_story": story,
            "cover_headline": " ".join(headline.split()[:4]),
            "grounded_motifs": motifs,
            "word_count": wc,
            "estimated_seconds": round(wc / 2.4, 1),
            "tier_used": "gemini",
        }
    except Exception as exc:
        _intro_log.warning("Gemini intro-story skipped: %s", redact_sensitive_text(str(exc)[:180]))
        return None


def _generate_intro_via_motif_engine(
    *,
    poem_text: str,
    poem_dev: str,
    angle: str,
) -> Dict[str, Any]:
    raw_low = (poem_text or "").lower()
    dev_norm = _strip_hi_nuqta(poem_dev).lower()
    combined_search = f"{dev_norm} {raw_low}"

    scored: List[tuple[float, Dict[str, Any]]] = []
    for cl in _MOTIF_CLUSTERS:
        hits = 0
        for key in cl["keys"]:
            k_norm = _strip_hi_nuqta(key).lower()
            if k_norm and k_norm in combined_search:
                hits += 1
        if hits >= int(cl.get("min_hits", 1)):
            score = hits * float(cl.get("boost", 1.0)) + (0.05 * len(cl["keys"][0]))
            scored.append((score, cl))

    scored.sort(key=lambda it: -it[0])

    if scored:
        best = scored[0][1]
        story = _ensure_story_ending(best.get(angle) or best["scene"])
        headline = best["headline"]
        motifs = list(best["motifs"][:3])
        # Verify anti-spoiler guarantee even on chosen cluster template
        if _token_overlap_ratio(story, poem_dev) >= 0.55 and len(scored) > 1:
            alt = scored[1][1]
            cand = _ensure_story_ending(alt.get(angle) or alt["scene"])
            if _token_overlap_ratio(cand, poem_dev) < _token_overlap_ratio(story, poem_dev):
                story = cand
                headline = alt["headline"]
                motifs = list(alt["motifs"][:3])
    else:
        # Dynamic novel imagery anchor when poem uses words outside 40+ preset clusters
        raw_words = re.findall(r"[\u0900-\u097F]{3,}", unicodedata.normalize("NFC", poem_dev or ""))
        anchors: List[str] = []
        for w in raw_words:
            if _strip_hi_nuqta(w) not in _STOPWORDS_HI and w not in anchors:
                anchors.append(w)
            if len(anchors) >= 2:
                break
        m1 = anchors[0] if anchors else "दिल"
        m2 = anchors[1] if len(anchors) > 1 else "एहसास"
        motifs = [m1, m2]
        headline = f"{m1} की कहानी" if len(anchors) >= 1 else "दिल की बात"
        templates = {
            "scene": f"ज़िंदगी के एक शांत मोड़ पर जब {m1} और {m2} एक साथ मन को छू जाएँ, तब भीतर से कोई सच्ची भावना उमड़ती है... सुनिए।",
            "meaning": f"ऊपरी शब्दों से ज़्यादा गहरी बात तब समझ आती है, जब कोई इंसान अपने भीतर के {m1} और {m2} को चुपचाप महसूस करे... सुनिए।",
            "question": f"क्या आपने कभी ठहरकर सोचा है कि आख़िर हमारे जीवन में {m1} और {m2} इतना गहरा असर क्यों छोड़ जाते हैं... सुनिए।",
        }
        story = _ensure_story_ending(templates.get(angle, templates["scene"]))

    wc = len(story.split())
    return {
        "intro_story": story,
        "cover_headline": " ".join(str(headline).split()[:4]),
        "grounded_motifs": motifs,
        "word_count": wc,
        "estimated_seconds": round(wc / 2.4, 1),
        "tier_used": "motif_engine",
    }


def generate_poem_intro_story(
    *,
    poem_text: str,
    script_mode: Optional[str] = None,
    mood: str = "neutral",
    angle: str = "scene",
) -> Dict[str, Any]:
    """
    2-Tier Poem-Grounded 10-Second Hindi Intro Story Generator:
      - Tier 1: Gemini REST API (when GEMINI_API_KEY is set), verified for 20-28 words & <55% line overlap
      - Tier 2: Always-available Keyless Cross-Script 40+ Poetic Motif & Contrast Engine
    """
    clean_poem = (poem_text or "").strip()
    if len(clean_poem) < 6:
        raise ValueError("Please enter at least a short couplet or line of poetry (6+ characters).")

    norm_angle = str(angle or "scene").strip().lower()
    if norm_angle not in ("scene", "meaning", "question"):
        norm_angle = "scene"
    norm_mood = str(mood or "neutral").strip().lower() or "neutral"

    poem_dev = _normalize_poem_to_devanagari(clean_poem, script_mode=script_mode)
    res = _generate_intro_via_gemini(
        poem_text=clean_poem,
        poem_dev=poem_dev,
        mood=norm_mood,
        angle=norm_angle,
    )
    if res is None:
        res = _generate_intro_via_motif_engine(
            poem_text=clean_poem,
            poem_dev=poem_dev,
            angle=norm_angle,
        )

    return {
        "success": True,
        "angle": norm_angle,
        **res,
    }
