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
