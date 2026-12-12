"""
Mehfil Voice Studio - Instagram Viral Hashtags & SEO Pack Generator
==================================================================
Extracts poetic motifs, specific Hindi/Urdu/Hinglish keywords, active voice/emotion
context, and high-performing Instagram Reels/Post SEO captions directly from any poem.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.phonetic_trainer import _convert_hinglish_segments, urdu_to_jay_devanagari
from backend.processor import devanagari_to_roman_hinglish, normalize_nuqtas

# High-frequency Hindi/Urdu function words excluded from literal keyword extraction
_SEO_STOPWORDS = frozenset({
    "aaj", "aata", "aataa", "aate", "aati", "aaya", "aayaa", "aaye", "aayi", "ab",
    "agar", "aik", "andar", "apna", "apnaa", "apne", "apni", "aur", "baad", "baat",
    "bahut", "bas", "bhar", "bhee", "bhi", "chale", "chalta", "chalte", "dekha",
    "dekhaa", "dekho", "diya", "diyaa", "diye", "door", "ek", "gaya", "gayaa",
    "gaye", "gayi", "hai", "hain", "har", "hee", "hi", "ho", "hoga", "hogaa",
    "hogi", "hona", "hota", "hotaa", "hote", "hoti", "hu", "hua", "hue", "hui",
    "hum", "is", "iska", "iske", "iski", "isme", "itna", "itni", "jab", "jahan",
    "jaise", "jata", "jate", "jati", "jin", "jis", "jo", "kab", "kabhi", "kaha",
    "kahan", "kahi", "kahne", "kar", "kare", "karen", "karna", "karo", "karta",
    "karte", "karti", "ke", "kee", "kehna", "kehne", "ki", "kis", "kisi",
    "kiska", "kiske", "kiski", "ko", "koh", "koi", "kuch", "kuchh", "kya",
    "lekin", "liye", "magar", "main", "maine", "mainne", "may", "mein", "mera",
    "mere", "meree", "meri", "mila", "milaa", "mile", "mili", "mujhe", "na",
    "naa", "nahi", "nahin", "ne", "paas", "par", "pe", "peeche", "peechhay",
    "phir", "raha", "rahaa", "rahe", "rahi", "rehna", "sa", "sab", "sath",
    "saath", "se", "sirf", "tab", "tak", "tera", "tere", "teri", "tha", "thaa",
    "the", "thi", "thee", "to", "toh", "tu", "tum", "tumhare", "tujhe", "un",
    "unke", "unki", "us", "uska", "uske", "uski", "vahee", "waha", "wahan",
    "wahi", "wo", "woh", "ya", "yaa", "yahan", "yahi", "ye", "yeh", "yehi",
})

# Exact Hindi/Urdu poetic word/phrase -> crisp Instagram SEO hashtag mapping
_EXACT_POEM_KEYWORD_TAGS: Dict[str, str] = {
    "kal wo hi": "KalWoHi",
    "kal woh hi": "KalWoHi",
    "kal woh hee": "KalWoHi",
    "kal wohi": "KalWoHi",
    "sajda": "Sajda",
    "sajdaa": "Sajda",
    "mohtaj": "Mohtaj",
    "mohtaaj": "Mohtaj",
    "khidmat": "Khidmat",
    "khidamat": "Khidmat",
    "badal": "KhudSeMulakat",
    "ehsaas": "Ehsaas",
    "ahsaas": "Ehsaas",
    "nazar": "Nazar",
    "khud": "Khudi",
    "khudi": "Khudi",
    "khamoshi": "Khamoshi",
    "khamosh": "Khamoshi",
    "muskan": "Muskan",
    "muskaan": "Muskan",
    "raaz": "Raaz",
    "kitaab": "KhuliKitaab",
    "kitab": "KhuliKitaab",
    "rooh": "Rooh",
    "dafan": "DafanJazbaat",
    "jazbaat": "Jazbaat",
    "jazbat": "Jazbaat",
    "dastoor": "Dastoor",
    "ghuroor": "Ghuroor",
    "guroor": "Ghuroor",
    "zidd": "Zidd",
    "zid": "Zidd",
    "jigar": "Jigar",
    "khwab": "Khwab",
    "khwaab": "Khwab",
    "aankhein": "Aankhein",
    "fana": "Fanaa",
    "fanaa": "Fanaa",
    "zamaane": "Zamaana",
    "zamane": "Zamaana",
    "malaal": "Malaal",
    "malal": "Malaal",
    "khayaal": "Khayaal",
    "khayal": "Khayaal",
    "tanhai": "Tanhai",
    "tanhaai": "Tanhai",
    "mehfil": "Mehfil",
    "dard": "Dard",
    "ishq": "Ishq",
    "mohabbat": "Mohabbat",
    "wafa": "Wafa",
    "bewafa": "Bewafa",
    "intezar": "Intezaar",
    "intezaar": "Intezaar",
    "zikr": "Zikr",
    "nabz": "Nabz",
    "alfaaz": "Alfaaz",
    "alfaz": "Alfaaz",
    "waqt": "Waqt",
    "zindagi": "Zindagi",
    "safar": "Safar",
    "manzil": "Manzil",
    "baarish": "Baarish",
    "barish": "Baarish",
    "chaand": "Chaand",
    "chand": "Chaand",
    "raat": "Raat",
    "shab": "Shab",
    "yaad": "Yaadein",
    "yaadein": "Yaadein",
    "zakhm": "Zakhm",
    "aansu": "Aansu",
    "dil": "Dil",
    "rab": "Rab",
    "khuda": "Khuda",
    "sukoon": "Sukoon",
    "sukun": "Sukoon",
    "guzarish": "Guzarish",
    "guzaarish": "Guzarish",
    "guzaarishon": "Guzarish",
    "guzarishon": "Guzarish",
    "taareekh": "Taareekh",
    "tarikh": "Taareekh",
}

# Thematic motif clusters: (trigger_terms, niche_tags, seo_search_phrases)
_POETIC_THEME_RULES: Sequence[Tuple[Tuple[str, ...], Tuple[str, ...], Tuple[str, ...]]] = (
    (
        ("sajda", "sajdaa", "rab", "khuda", "dua", "ibadat", "maula", "khidmat", "khidamat"),
        ("RuhaniShayari", "DuaLines", "SufiThoughts"),
        ("sajda shayari", "spiritual urdu poetry"),
    ),
    (
        ("mohtaj", "mohtaaj", "khuddari", "ghuroor", "guroor", "dastoor", "auqat"),
        ("Khuddari", "SelfRespectShayari", "RealityQuotes"),
        ("self respect shayari", "khuddari urdu lines"),
    ),
    (
        ("badal", "khud", "ehsaas", "ahsaas", "andar", "aaina", "wajood"),
        ("EhsaasShayari", "SelfReflection", "InnerFeelings"),
        ("ehsaas shayari", "deep self reflection poetry"),
    ),
    (
        ("kal wo hi", "kal woh hi", "kal woh hee", "kal wohi", "kal", "yaad", "yaadein", "lamhe", "beete"),
        ("KalWoHi", "YaadeinShayari", "PuraniYaadein"),
        ("yaadein shayari", "memories hindi poetry reels"),
    ),
    (
        ("nazar", "aankhein", "nigaah", "khwab", "khwaab", "sapne"),
        ("NazarShayari", "Khwab", "AankhonKiBaat"),
        ("nazar shayari", "aankhein khwab poetry"),
    ),
    (
        ("khamoshi", "khamosh", "chup", "tanhai", "tanha", "akele", "raat", "shab"),
        ("Khamoshi", "Tanhai", "LateNightShayari"),
        ("khamoshi shayari", "late night tanhai poetry reels"),
    ),
    (
        ("raaz", "muskan", "muskaan", "rooh", "dafan", "jazbaat", "jazbat", "kitaab", "alfaaz"),
        ("Alfaaz", "UnspokenFeelings", "DilKiBaat"),
        ("jazbaat shayari", "unspoken feelings hindi poetry"),
    ),
    (
        ("dard", "zakhm", "aansu", "gham", "toota", "toote", "udaas"),
        ("DardShayari", "DardBhariShayari", "HeartTouchLines"),
        ("dard bhari shayari", "emotional sad poetry reels"),
    ),
    (
        ("ishq", "mohabbat", "pyar", "pyaar", "wafa", "bewafa", "mehboob", "intezaar", "intezar", "khayal", "khayaal"),
        ("MohabbatShayari", "IshqPoetry", "DilSe"),
        ("mohabbat shayari", "ishq romantic urdu poetry"),
    ),
    (
        ("mehfil", "ghazal", "gazal", "shayar", "shayari", "sher"),
        ("MehfilEShayari", "UrduGhazal", "Adab"),
        ("mehfil shayari", "taht ul lafz urdu ghazal"),
    ),
    (
        ("waqt", "zindagi", "safar", "manzil", "mod", "qismat", "kismat"),
        ("ZindagiShayari", "WaqtKiBaat", "LifePoetryHindi"),
        ("zindagi shayari", "deep life lines hindi"),
    ),
    (
        ("baarish", "barish", "chaand", "chand", "shaam", "hawa"),
        ("BaarishShayari", "ChaandPoetry", "AestheticReels"),
        ("baarish shayari", "aesthetic poetry status"),
    ),
)

_EMOTION_SEO_PROFILES: Dict[str, Dict[str, Any]] = {
    "dard": {
        "tags": ["SadShayari", "DardShayari", "BrokenHeartShayari", "EmotionalShayari"],
        "keywords": ["dard bhari shayari", "sad hindi shayari", "broken heart voiceover"],
    },
    "ishq": {
        "tags": ["RomanticShayari", "IshqShayari", "LovePoetry", "Mohabbat"],
        "keywords": ["romantic shayari", "ishq poetry audio", "mohabbat shayari"],
    },
    "junoon": {
        "tags": ["MotivationalPoetry", "JunoonShayari", "Inquilab", "MushairaVibes"],
        "keywords": ["powerful shayari recitation", "junoon nazm", "intense poetry"],
    },
    "tanhai": {
        "tags": ["LateNightShayari", "Tanhai", "MidnightThoughts", "CloseMicPoetry"],
        "keywords": ["late night shayari", "tanhai midnight poetry", "khamoshi shayari"],
    },
    "ruhani": {
        "tags": ["SufiPoetry", "RuhaniShayari", "Sukoon", "TahtUlLafz"],
        "keywords": ["sufi shayari audio", "ruhani kalam", "calming urdu poetry"],
    },
    "sad": {
        "tags": ["SadShayari", "BrokenHeartShayari", "EmotionalShayari"],
        "keywords": ["sad hindi shayari", "broken heart voiceover"],
    },
    "romantic": {
        "tags": ["RomanticShayari", "LovePoetryHindi", "IshqShayari"],
        "keywords": ["romantic shayari reels", "love urdu poetry"],
    },
    "angry": {
        "tags": ["AttitudeShayari", "KattarShayari", "BoldPoetry"],
        "keywords": ["bold attitude shayari", "powerful voiceover lines"],
    },
    "whispering": {
        "tags": ["MidnightShayari", "Sukoon", "WhisperPoetry"],
        "keywords": ["soft whisper shayari", "midnight calm reels"],
    },
    "calm": {
        "tags": ["SukoonShayari", "SufiVibes", "PeacefulPoetry"],
        "keywords": ["peaceful hindi shayari", "sukoon voice recitation"],
    },
    "serious": {
        "tags": ["DeepShayari", "RealityOfLife", "ThoughtProvoking"],
        "keywords": ["deep truth shayari", "meaningful life poetry"],
    },
    "excited": {
        "tags": ["MotivationalShayari", "Junoon", "InspirationalLines"],
        "keywords": ["motivational shayari", "inspiring hindi lines"],
    },
    "happy": {
        "tags": ["PositiveVibesHindi", "KhushiShayari", "FeelGoodPoetry"],
        "keywords": ["uplifting shayari reels", "happy poetic status"],
    },
    "narration": {
        "tags": ["StorytellingHindi", "VoiceOverArtist", "PoeticNarration"],
        "keywords": ["hindi storytelling voiceover", "poetic narration reels"],
    },
    "neutral": {
        "tags": ["DeepShayari", "2LineShayari", "PoetryVoiceOver"],
        "keywords": ["hindi urdu shayari voiceover", "deep 2 line poetry"],
    },
}

_VIRAL_DISCOVERY_TAGS: Tuple[str, ...] = (
    "Shayari",
    "HindiShayari",
    "UrduShayari",
    "ShayariReels",
    "ShayariLovers",
    "PoetryReels",
    "UrduPoetry",
    "HindiPoetry",
    "ShayariStatus",
    "PoetryCommunity",
    "HindiQuotes",
    "UrduLines",
    "InstaShayari",
    "InstagramReels",
    "ExplorePage",
    "ViralReels",
)

_SEO_MODE_LIMITS: Dict[str, Tuple[int, int, int]] = {
    # (max_hashtags, poem_cap, niche_cap)
    "minimal": (8, 3, 2),
    "reels": (15, 6, 4),
    "post": (22, 8, 6),
}


def _to_roman_tokens_text(script: str) -> str:
    """Normalizes Hindi, Urdu, or Hinglish text cleanly into lowercase Roman ASCII tokens."""
    clean = unicodedata.normalize("NFC", re.sub(r"[\u200b\ufeff]", "", script or "")).strip()
    if not clean:
        return ""
    if re.search(r"[\u0600-\u06FF]", clean):
        clean = urdu_to_jay_devanagari(clean)
    if re.search(r"[a-zA-Z]", clean):
        clean = _convert_hinglish_segments(clean)
    clean = normalize_nuqtas(clean)
    if re.search(r"[\u0900-\u097F]", clean):
        clean = devanagari_to_roman_hinglish(clean)
    return re.sub(r"\s+", " ", clean).lower().strip()


def _normalize_tag_name(raw_tag: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]", "", (raw_tag or "").lstrip("#"))
    if not cleaned:
        return ""
    return f"#{cleaned}"


def _append_unique_tag(bucket: List[str], seen_lower: set[str], raw_tag: str, limit: Optional[int] = None) -> None:
    if limit is not None and len(bucket) >= limit:
        return
    tag = _normalize_tag_name(raw_tag)
    if len(tag) < 3:
        return
    key = tag.lower()
    if key in seen_lower:
        return
    seen_lower.add(key)
    bucket.append(tag)


def generate_instagram_seo_pack(
    script: str,
    emotion: str = "neutral",
    voice_name: str = "",
    poet_handle: str = "",
    script_mode: Optional[str] = None,
    max_hashtags: Optional[int] = None,
    seo_mode: str = "reels",
) -> Dict[str, Any]:
    """
    Extracts poem-grounded hashtags, emotion/niche tags, discovery reach tags,
    search SEO phrases, hook line, Instagram Alt Text, first-comment CTA, SEO score,
    and a ready-to-paste Instagram caption directly from any Hindi/Urdu/Hinglish script.
    """
    mode_key = (seo_mode or "reels").strip().lower()
    if mode_key not in _SEO_MODE_LIMITS:
        mode_key = "reels"
    mode_total, poem_cap, niche_cap = _SEO_MODE_LIMITS[mode_key]
    target_total = max(5, min(30, int(max_hashtags))) if max_hashtags is not None else mode_total

    raw_script = (script or "").strip()
    if not raw_script:
        return {
            "seo_mode": mode_key,
            "poem_tags": [],
            "niche_tags": [],
            "viral_tags": [],
            "hashtags": [],
            "hashtags_str": "",
            "seo_keywords": "",
            "hook_line": "",
            "alt_text": "",
            "pinned_comment": "",
            "seo_score": 0,
            "seo_checklist": [],
            "full_caption": "",
            "extracted_keywords": [],
        }

    roman_text = _to_roman_tokens_text(raw_script)
    roman_words = re.findall(r"[a-z]{3,}", roman_text)

    seen_tags: set[str] = set()
    poem_tags: List[str] = []
    niche_tags: List[str] = []
    viral_tags: List[str] = []
    search_phrases: List[str] = []
    extracted_keywords: List[str] = []

    # 1. Exact phrase & content noun matches straight from the user's shayari (prefer >= 4 char poetic nouns first)
    padded_roman = f" {re.sub(r'[^a-z0-9]+', ' ', roman_text).strip()} "
    for phrase, pascal in _EXACT_POEM_KEYWORD_TAGS.items():
        if " " in phrase and f" {phrase} " in padded_roman:
            _append_unique_tag(poem_tags, seen_tags, pascal, limit=poem_cap)
            if phrase not in extracted_keywords:
                extracted_keywords.append(phrase)

    for min_len in (5, 3):
        for w in roman_words:
            if w in _EXACT_POEM_KEYWORD_TAGS and len(w) >= min_len:
                _append_unique_tag(poem_tags, seen_tags, _EXACT_POEM_KEYWORD_TAGS[w], limit=poem_cap)
                if w not in extracted_keywords:
                    extracted_keywords.append(w)

    # 2. Motif cluster matches (fills remaining poem tags + SEO search phrases)
    word_set = set(roman_words)
    for triggers, theme_tags, seo_terms in _POETIC_THEME_RULES:
        matched = any((t in padded_roman if " " in t else t in word_set) for t in triggers)
        if not matched:
            continue
        for tg in theme_tags:
            _append_unique_tag(poem_tags, seen_tags, tg, limit=poem_cap)
        for sp in seo_terms:
            if sp not in search_phrases:
                search_phrases.append(sp)

    # 3. Literal noun fallback directly from novel words in the poem itself
    for w in roman_words:
        if len(poem_tags) >= poem_cap:
            break
        if len(w) >= 4 and w not in _SEO_STOPWORDS and not w.endswith(("enge", "unga")):
            camel = w.capitalize()
            _append_unique_tag(poem_tags, seen_tags, camel, limit=poem_cap)
            if w not in extracted_keywords:
                extracted_keywords.append(w)

    # 4. Mood, voiceover format, and script-niche tags
    emo_key = (emotion or "neutral").strip().lower()
    emo_profile = _EMOTION_SEO_PROFILES.get(emo_key, _EMOTION_SEO_PROFILES["neutral"])
    for tg in emo_profile["tags"]:
        _append_unique_tag(niche_tags, seen_tags, tg, limit=niche_cap)
    for kw in emo_profile["keywords"]:
        if kw not in search_phrases:
            search_phrases.append(kw)

    has_urdu = bool(re.search(r"[\u0600-\u06FF]", raw_script)) or (script_mode == "urdu")
    _append_unique_tag(niche_tags, seen_tags, "UrduAdab" if has_urdu else "PoetryVoiceOver", limit=niche_cap)
    _append_unique_tag(niche_tags, seen_tags, "VoiceOverShayari", limit=niche_cap)
    if has_urdu:
        _append_unique_tag(niche_tags, seen_tags, "UrduGhazal", limit=niche_cap)
    else:
        _append_unique_tag(niche_tags, seen_tags, "HindiKavita", limit=niche_cap)

    # 5. Core viral discovery tags (capped cleanly at `target_total`)
    remaining_slots = max(2, target_total - len(poem_tags) - len(niche_tags))
    for tg in _VIRAL_DISCOVERY_TAGS:
        if len(viral_tags) >= remaining_slots:
            break
        _append_unique_tag(viral_tags, seen_tags, tg)

    all_hashtags = poem_tags + niche_tags + viral_tags
    hashtags_str = " ".join(all_hashtags)

    # 6. Instagram Search SEO keywords line + high-retention hook + Alt Text + Pinned Comment
    kw_tag_terms = [f"{k} shayari" for k in extracted_keywords[:2] if k not in " ".join(search_phrases)]
    for term in kw_tag_terms:
        search_phrases.insert(0, term)
    if "shayari voice over" not in " ".join(search_phrases):
        search_phrases.append("shayari voice over instagram reels")
    seo_keywords = ", ".join(search_phrases[:6])

    lines = [ln.strip() for ln in raw_script.splitlines() if ln.strip()]
    first_line = lines[0] if lines else raw_script
    clean_first = re.sub(r"[,।.!?\-–—…]+$", "", first_line).strip()
    if len(clean_first) > 72:
        clean_first = clean_first[:69].rstrip() + "..."
    hook_line = f'✨ "{clean_first}..." — वो एहसास जो लफ़्ज़ों में उतर आया 🎙️'

    roman_preview = re.sub(r"[,.;:!?\-–—…]+$", "", _to_roman_tokens_text(first_line)).strip()
    if len(roman_preview) > 90:
        roman_preview = roman_preview[:87].rstrip() + "..."

    credit_parts: List[str] = []
    if (poet_handle or "").strip():
        h = poet_handle.strip()
        if not h.startswith("@") and " " not in h:
            h = f"@{h}"
        credit_parts.append(f"✒️ {h}")
    if (voice_name or "").strip():
        clean_v = voice_name.split("(")[0].split("—")[0].strip()
        if clean_v:
            credit_parts.append(f"🎙️ Voice: {clean_v}")

    # Bilingual script + Romanized searchable text strengthens Instagram search indexing
    include_roman_search = bool(re.search(r"[\u0900-\u097F\u0600-\u06FF]", raw_script)) and bool(roman_preview)
    alt_lang = "Urdu" if has_urdu else "Hindi"
    alt_text = (
        f"{alt_lang} poetic shayari card & voiceover reel: '{clean_first}' "
        f"({roman_preview}) — aesthetic parchment calligraphy typography, {emo_key} mood."
    )

    pinned_comment = (
        "इस शायरी का कौन सा लफ़्ज़ आपके दिल के सबसे क़रीब है? नीचे लिखें 👇🤍"
        if emo_key in ("dard", "tanhai", "ruhani", "sad", "serious", "neutral", "calm", "whispering")
        else "ये अल्फ़ाज़ किसके नाम करना चाहेंगे? उन्हें टैग करें ✨👇"
    )

    caption_sections = [hook_line, "", raw_script]
    if include_roman_search:
        caption_sections.append(f"({roman_preview})")
    if credit_parts:
        caption_sections.append("")
        caption_sections.append(" • ".join(credit_parts))
    caption_sections.extend([
        "",
        "सेव करें 📌 | उस ख़ास को शेयर करें जिसे ये शेर समझ आए 🤍",
        "",
        f"🔍 Search: {seo_keywords}",
        "",
        hashtags_str,
    ])
    full_caption = "\n".join(caption_sections)

    seo_checklist = [
        {"label": "Script-extracted keywords", "passed": len(poem_tags) >= 2},
        {"label": "3-tier hashtag funnel", "passed": bool(poem_tags and niche_tags and viral_tags)},
        {"label": "High-retention hook line", "passed": bool(hook_line)},
        {"label": "IG Search terms & Alt Text", "passed": bool(seo_keywords and alt_text)},
        {"label": "Save / Share CTA & voice credit", "passed": True},
    ]
    seo_score = int(round(100 * sum(1 for c in seo_checklist if c["passed"]) / len(seo_checklist)))

    return {
        "seo_mode": mode_key,
        "poem_tags": poem_tags,
        "niche_tags": niche_tags,
        "viral_tags": viral_tags,
        "hashtags": all_hashtags,
        "hashtags_str": hashtags_str,
        "seo_keywords": seo_keywords,
        "hook_line": hook_line,
        "alt_text": alt_text,
        "pinned_comment": pinned_comment,
        "seo_score": seo_score,
        "seo_checklist": seo_checklist,
        "full_caption": full_caption,
        "extracted_keywords": extracted_keywords[:8],
    }
