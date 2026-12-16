"""
Mehfil Voice Studio - Built-In Kalam Library & Caption Generator Service
======================================================================
Loads the 5 curated nuqta-accurate launch scripts (data/starter_mehfil_scripts.json)
and provides one-click Instagram/Facebook/WhatsApp caption + comment question +
balanced 12-tag set generation matched to the poem's language (Hindi/Urdu/Hinglish).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config import DATA_DIR, SEED_DATA_DIR
from backend.seo_hashtags import generate_instagram_seo_pack

_CORE_SAAS_TAGS = [
    "#mehfilvoicestudio",
    "#tahtullafz",
    "#hindishayari",
    "#urdushayari",
]

_PRESET_EXTRA_TAGS: Dict[str, List[str]] = {
    "late_night": ["#latenightshayari", "#midnightpoetry", "#sukoon", "#brokenheartquotes"],
    "classical_ghazal": ["#urduadab", "#mushaira", "#ghazal", "#puranakagaz"],
    "viral_reel": ["#shayarireels", "#voiceoverindia", "#poetrycommunity", "#reelkarofeelkaro"],
}

_PRESET_INTROS: Dict[str, Dict[str, str]] = {
    "hindi": {
        "late_night": "रात के सन्नाटे में कुछ अल्फ़ाज़ ख़ुद ही दिल पर दस्तक देते हैं... 🌙🎙️",
        "classical_ghazal": "तह्त-उल-लफ़्ज़ की नफ़ासत और पुराने काग़ज़ की ख़ुशबू... ✒️📜",
        "viral_reel": "हर शेर एक अनकही कहानी कहता है — सुनिए दिल से... ✨🎧",
    },
    "urdu": {
        "late_night": "رات کی خاموشی میں کچھ الفاظ دل پر دستک دیتے ہیں... 🌙🎙️",
        "classical_ghazal": "تحت اللفظ انداز اور کلاسیکی اردو ادب کی محفل... ✒️📜",
        "viral_reel": "ہر شعر ایک ان کہی کہانی سناتا ہے... ✨🎧",
    },
    "hinglish": {
        "late_night": "Kuch alfaaz raat ke sannate mein dil par seedha dastak dete hain... 🌙🎙️",
        "classical_ghazal": "Taht-ul-Lafz andaaz aur asli Urdu talaffuz ki mehfil... ✒️📜",
        "viral_reel": "Har sher apne andar ek poori kahani rakhta hai... ✨🎧",
    },
}

_COMMENT_QUESTIONS: Dict[str, Dict[str, str]] = {
    "hindi": {
        "sad": "इस शायरी की कौन-सी लाइन आपके दिल के सबसे क़रीब रही? कमेंट में लिखें 👇🤍",
        "romantic": "ये अल्फ़ाज़ आप किस ख़ास के नाम करना चाहेंगे? उन्हें टैग करें ✨👇",
        "default": "आप इन लफ़्ज़ों को 1 से 10 में क्या एहसास देंगे? अपनी राय बताएं 🖋️💬",
    },
    "urdu": {
        "sad": "اس غزل کا کون سا مصرع آپ کے دل کے قریب لگا؟ کمنٹ میں لکھیں 👇🤍",
        "romantic": "یہ الفاظ کس کے نام کرنا چاہیں گے؟ انہیں ٹیگ کریں ✨👇",
        "default": "اس کلام پر اپنی رائے ضرور دیں — آپ کا پسندیدہ لفظ کون سا ہے؟ 🖋️💬",
    },
    "hinglish": {
        "sad": "Is shayari ki kaun-si line aapke dil ko sabse zyada chhoo gayi? Comment mein likhein 👇🤍",
        "romantic": "Yeh alfaaz aap kiske naam karna chahenge? Unhe tag karein ✨👇",
        "default": "Aapne kabhi aisa ehsaas mehsoos kiya hai? Apni kahani comments mein share karein 💬🤍",
    },
}


def _starter_scripts_path() -> Path:
    runtime_cand = DATA_DIR / "starter_mehfil_scripts.json"
    if runtime_cand.exists():
        return runtime_cand
    return SEED_DATA_DIR / "starter_mehfil_scripts.json"


def list_starter_scripts() -> List[Dict[str, Any]]:
    path = _starter_scripts_path()
    if not path.exists():
        return []
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
        return items if isinstance(items, list) else []
    except Exception:
        return []


def _detect_script_language(script_text: str, script_mode: Optional[str] = None) -> str:
    mode = (script_mode or "").strip().lower()
    if re.search(r"[\u0600-\u06FF]", script_text or "") and not re.search(r"[\u0900-\u097F]", script_text or ""):
        return "urdu"
    if mode == "urdu" and re.search(r"[\u0600-\u06FF]", script_text or ""):
        return "urdu"
    if mode == "hinglish":
        return "hinglish"
    if re.search(r"[A-Za-z]{2,}", script_text or "") and not re.search(r"[\u0900-\u097F]", script_text or ""):
        return "hinglish"
    return "hindi"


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
    raw_script = (script_text or "").strip()
    if not raw_script:
        raise ValueError("Poetry script text is required to generate a caption.")

    from backend.services.growth_engine import build_growth_caption_pack

    lang = _detect_script_language(raw_script, script_mode=script_mode)
    preset_key = preset if preset in _PRESET_EXTRA_TAGS else "late_night"
    emo_key = (emotion or "neutral").strip().lower()
    mood_bucket = "sad" if emo_key in ("sad", "serious", "whispering", "calm", "fearful") else ("romantic" if emo_key in ("romantic", "happy", "friendly") else "default")

    seo_pack = generate_instagram_seo_pack(
        script=raw_script,
        emotion=emo_key,
        voice_name=voice_name,
        poet_handle=poet_handle,
        seo_mode="reels",
        script_mode=script_mode,
    )

    # Assemble balanced 12-tag set anchored on core Mehfil Voice Studio + poem tags
    seen = set()
    tags_12: List[str] = []

    def _add_tag(tag: str) -> None:
        t = tag.strip()
        if not t:
            return
        if not t.startswith("#"):
            t = "#" + t
        low = t.lower()
        if low in seen or len(tags_12) >= 12:
            return
        seen.add(low)
        tags_12.append(t)

    for core in _CORE_SAAS_TAGS:
        _add_tag(core)
    for pt in (seo_pack.get("poem_tags") or [])[:4]:
        _add_tag(pt)
    for ex in _PRESET_EXTRA_TAGS.get(preset_key, []):
        _add_tag(ex)
    for fallback in (seo_pack.get("hashtags") or []):
        _add_tag(fallback)
        if len(tags_12) >= 12:
            break

    intro = _PRESET_INTROS.get(lang, _PRESET_INTROS["hindi"]).get(preset_key, _PRESET_INTROS["hindi"]["late_night"])
    comment_q = _COMMENT_QUESTIONS.get(lang, _COMMENT_QUESTIONS["hindi"]).get(mood_bucket, _COMMENT_QUESTIONS["hindi"]["default"])

    credit = ""
    if (poet_handle or "").strip():
        h = poet_handle.strip()
        if not h.startswith("@") and " " not in h:
            h = f"@{h}"
        credit = f"✒️ {h} • "
    credit += "🎙️ mehfilvoicestudio.com"

    hashtags_line = " ".join(tags_12[:12])
    growth_pack = build_growth_caption_pack(
        script_text=raw_script,
        title=title,
        bucket=bucket,
        follower_handle=follower_handle,
        challenge_word=challenge_word,
        growth_cta=growth_cta,
        include_whatsapp_funnel=include_whatsapp_funnel,
        mood=emo_key,
        base_hashtags=hashtags_line,
        video_format=video_format,
        chapters=chapters,
    )
    pill = growth_pack.get("challenge_pill") or ""
    cta_line = growth_pack.get("growth_cta") or comment_q
    caption_body = (
        f"{'✍️ ' + pill + chr(10) + chr(10) if pill else ''}{intro}\n\n{raw_script}\n\n👉 {cta_line}\n\n{credit}"
    )
    if include_whatsapp_funnel:
        from backend.services.growth_engine import WHATSAPP_CHANNEL_FUNNEL_LINE
        caption_body = f"{caption_body}\n\n{WHATSAPP_CHANNEL_FUNNEL_LINE}"
    full_caption = f"{caption_body}\n\n{hashtags_line}"

    return {
        "success": True,
        "language": lang,
        "preset": preset_key,
        "intro_hook": intro,
        "comment_question": cta_line,
        "caption_body": caption_body,
        "hashtags": tags_12[:12],
        "hashtags_str": hashtags_line,
        "full_caption": full_caption,
        "seo_keywords": seo_pack.get("seo_keywords", ""),
        "alt_text": seo_pack.get("alt_text", ""),
        "bucket": growth_pack["bucket"],
        "bucket_label": growth_pack["bucket_label"],
        "schedule_badge": growth_pack["schedule_badge"],
        "challenge_pill": pill,
        "growth_cta": cta_line,
        "instagram_caption": full_caption,
        "youtube_description": growth_pack["youtube_description"],
        "facebook_page_caption": growth_pack["facebook_page_caption"],
        "facebook_group_caption": growth_pack["facebook_group_caption"],
        "whatsapp_image_caption": growth_pack["whatsapp_image_caption"],
        "whatsapp_status_text": growth_pack["whatsapp_status_text"],
    }
