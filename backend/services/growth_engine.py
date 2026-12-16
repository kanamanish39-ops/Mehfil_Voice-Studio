"""
Growth Engine utilities for Mehfil Voice Studio.
Handles Content Buckets, Follower Word Challenge formatting,
rotatable Growth CTAs, YouTube chapter timestamps,
link-free Facebook Group captions, and WhatsApp Channel copy-paste formatting.
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional


WHATSAPP_CHANNEL_FUNNEL_LINE = (
    "Join our WhatsApp Channel for daily copy-paste shayari & HD status images (link in bio)."
)

VALID_BUCKETS = ("raat_ke_alfaaz", "hausla", "follower_challenge")

CONTENT_BUCKETS: Dict[str, Dict[str, Any]] = {
    "raat_ke_alfaaz": {
        "id": "raat_ke_alfaaz",
        "label": "Raat Ke Alfaaz",
        "subtitle": "Late-Night Emotion",
        "schedule_badge": "Best after 9:00 PM IST",
        "default_hashtags": (
            "#RaatKeAlfaaz #LateNightShayari #HindiShayari #UrduPoetry "
            "#Khamoshi #EmotionalShayari #MehfilVoiceStudio #PoetryReels"
        ),
        "default_cta": "Save this for 2 AM thoughts when words feel heavy.",
        "ctas": [
            "Save this for 2 AM thoughts when words feel heavy.",
            "Tag someone who understands your silence.",
            "Which misra stayed with you — 1 or 2? Comment below.",
        ],
        "fb_question": "What keeps you awake after midnight — memories or unfinished conversations?",
    },
    "hausla": {
        "id": "hausla",
        "label": "Hausla",
        "subtitle": "Strength & Self-Respect",
        "schedule_badge": "Best 7:00-10:00 AM IST",
        "default_hashtags": (
            "#Hausla #MorningMotivation #SelfRespectShayari #HindiKavita "
            "#Khuddaari #HindustaniPoetry #MehfilVoiceStudio #SuccessMindset"
        ),
        "default_cta": "Save this reminder for the mornings you almost gave up.",
        "ctas": [
            "Save this reminder for the mornings you almost gave up.",
            "Comment 'HAUSLA' if you are building quietly right now.",
            "Share this with one person chasing a hard goal today.",
        ],
        "fb_question": "What keeps your self-respect strong on tough days?",
    },
    "follower_challenge": {
        "id": "follower_challenge",
        "label": "Follower Word Challenge",
        "subtitle": "Subscriber Word Reply",
        "schedule_badge": "Best within 24h of request",
        "default_hashtags": (
            "#ShayariChallenge #RequestedWord #FollowerChallenge #HindiShayari "
            "#UrduShayari #MehfilVoiceStudio #LivePoetry"
        ),
        "default_cta": "Drop YOUR 1 word in the comments — next shayari could be yours!",
        "ctas": [
            "Drop YOUR 1 word in the comments — next shayari could be yours!",
            "Comment a word + tag a friend for the next episode.",
            "Did this verse match the mood of that word? Rate 1-10 below.",
        ],
        "fb_question": "Which single word should I turn into tomorrow's couplet? Drop it below!",
    },
}

GROWTH_CTA_PRESETS: List[Dict[str, str]] = [
    {
        "id": "save_late_night",
        "label": "Save 2 AM",
        "text": "Save this for 2 AM thoughts when words feel heavy.",
    },
    {
        "id": "comment_word",
        "label": "Drop Word Challenge",
        "text": "Drop 1 word in the comments for tomorrow's shayari!",
    },
    {
        "id": "tag_silent",
        "label": "Tag Someone",
        "text": "Tag someone who understands your silence without explanations.",
    },
    {
        "id": "hausla_reply",
        "label": "Comment HAUSLA",
        "text": "Comment 'HAUSLA' if you are rebuilding yourself quietly.",
    },
    {
        "id": "rate_misra",
        "label": "Line 1 vs Line 2",
        "text": "Which line hit deepest — 1 or 2? Tell us below.",
    },
    {
        "id": "share_story",
        "label": "Story Share Prompt",
        "text": "Share to your Story if someone needed to hear this tonight.",
    },
]

COMPILATION_BG_PRESETS: Dict[str, Dict[str, str]] = {
    "rain_parchment": {
        "id": "rain_parchment",
        "label": "Gentle Rain on Parchment",
        "bg_hex": "#EFE5D6",
        "card_hex": "#F8F2E7",
        "ink_hex": "#1F1A17",
        "accent_hex": "#9A3412",
        "muted_hex": "#6E5A49",
    },
    "fireplace_glow": {
        "id": "fireplace_glow",
        "label": "Warm Fireplace Glow",
        "bg_hex": "#2A1810",
        "card_hex": "#3A2218",
        "ink_hex": "#FAF3E8",
        "accent_hex": "#D97706",
        "muted_hex": "#D6BFA9",
    },
}

_URL_REGEX = re.compile(
    r"(?:https?://\S+|www\.\S+|\b[a-zA-Z0-9-]+\.(?:com|in|org|net|io|co|me|ly|chat)(?:/\S*)?)",
    flags=re.IGNORECASE,
)


def normalize_bucket(bucket: Optional[str]) -> str:
    val = (bucket or "").strip().lower()
    return val if val in CONTENT_BUCKETS else "raat_ke_alfaaz"


def get_bucket_metadata(bucket: Optional[str] = None) -> Dict[str, Any]:
    if bucket:
        return dict(CONTENT_BUCKETS[normalize_bucket(bucket)])
    return {
        "buckets": [CONTENT_BUCKETS[k] for k in VALID_BUCKETS],
        "ctas": GROWTH_CTA_PRESETS,
        "compilation_bgs": list(COMPILATION_BG_PRESETS.values()),
        "whatsapp_funnel_line": WHATSAPP_CHANNEL_FUNNEL_LINE,
    }


def format_challenge_pill(follower_handle: Optional[str], challenge_word: Optional[str]) -> str:
    word = re.sub(r"[\r\n\t]+", " ", (challenge_word or "")).strip()[:48]
    handle = re.sub(r"[\r\n\t]+", " ", (follower_handle or "")).strip()[:48]
    if not word and not handle:
        return ""
    if word and handle:
        return f'Requested word: "{word}" — {handle}'
    if word:
        return f'Requested word: "{word}"'
    return f"Dedicated to {handle}"


def strip_urls_for_facebook_group(text: str) -> str:
    """Removes URLs and bio-link spam so Facebook Group captions stay 100% native."""
    if not text:
        return ""
    cleaned = _URL_REGEX.sub("", text)
    cleaned = re.sub(r"\(\s*\)", "", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    lines = [ln.rstrip() for ln in cleaned.splitlines()]
    out_lines: List[str] = []
    blank_streak = 0
    for ln in lines:
        if not ln.strip():
            blank_streak += 1
            if blank_streak <= 1:
                out_lines.append("")
        else:
            blank_streak = 0
            out_lines.append(ln.strip())
    return "\n".join(out_lines).strip()


def format_timestamp(seconds: float) -> str:
    sec = max(0, int(round(float(seconds))))
    hours = sec // 3600
    minutes = (sec % 3600) // 60
    rem = sec % 60
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{rem:02d}"
    return f"{minutes:02d}:{rem:02d}"


def format_youtube_chapters(chapters: Optional[List[Dict[str, Any]]]) -> str:
    if not chapters:
        return ""
    lines: List[str] = []
    for idx, ch in enumerate(chapters):
        start_sec = float(ch.get("start_sec") if ch.get("start_sec") is not None else ch.get("startSec") or 0)
        if idx == 0 and start_sec > 0:
            start_sec = 0.0
        title = re.sub(r"[\r\n\t]+", " ", str(ch.get("title") or f"Track {idx + 1}")).strip()[:80]
        lines.append(f"{format_timestamp(start_sec)} {title}")
    return "\n".join(lines)


def get_public_whatsapp_channel_url() -> str:
    return (
        os.environ.get("NEXT_PUBLIC_WHATSAPP_CHANNEL_URL")
        or os.environ.get("WHATSAPP_CHANNEL_INVITE_URL")
        or ""
    ).strip()


def build_whatsapp_status_copy_text(
    *,
    script_text: str,
    title: str = "",
    bucket: str = "",
    follower_handle: str = "",
    challenge_word: str = "",
    channel_url: Optional[str] = None,
) -> str:
    """Formats clean copy-pasteable shayari text for WhatsApp Status / Channel readers."""
    lines = [ln.strip() for ln in (script_text or "").splitlines()]
    body = "\n".join(lines).strip()
    pill = format_challenge_pill(follower_handle, challenge_word)
    parts: List[str] = []
    if pill:
        parts.append(f"✨ {pill}")
    elif title.strip():
        parts.append(f"✨ {title.strip()}")
    if body:
        parts.append(body)
    parts.append("— Mehfil Voice Studio")
    invite = (channel_url if channel_url is not None else get_public_whatsapp_channel_url()).strip()
    if invite:
        parts.append(f"Daily Shayari & Status: {invite}")
    return "\n\n".join(parts)[:1800].strip()


def build_growth_caption_pack(
    *,
    script_text: str,
    title: str = "",
    bucket: str = "raat_ke_alfaaz",
    follower_handle: str = "",
    challenge_word: str = "",
    growth_cta: str = "",
    include_whatsapp_funnel: bool = False,
    mood: str = "",
    base_hashtags: str = "",
    video_format: str = "shorts",
    chapters: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    bucket_key = normalize_bucket(bucket)
    meta = CONTENT_BUCKETS[bucket_key]
    pill = format_challenge_pill(follower_handle, challenge_word)
    cta = (growth_cta or "").strip() or meta["default_cta"]
    hashtags = (base_hashtags or "").strip() or meta["default_hashtags"]

    excerpt_lines = [ln.strip() for ln in (script_text or "").splitlines() if ln.strip()][:6]
    excerpt = "\n".join(excerpt_lines)

    ig_parts: List[str] = []
    if pill:
        ig_parts.append(f"✍️ {pill}")
    elif title.strip():
        ig_parts.append(f"🎙️ {title.strip()}")
    if excerpt:
        ig_parts.append(excerpt)
    ig_parts.append(f"👉 {cta}")
    if include_whatsapp_funnel:
        ig_parts.append(WHATSAPP_CHANNEL_FUNNEL_LINE)
    if hashtags:
        ig_parts.append(hashtags)
    instagram_caption = "\n\n".join(ig_parts)[:2150].strip()

    # Facebook Group caption MUST stay clean and free of external URLs
    fb_group_parts: List[str] = []
    if pill:
        fb_group_parts.append(pill)
    if excerpt:
        fb_group_parts.append(excerpt)
    fb_group_parts.append(meta["fb_question"])
    fb_group_caption = strip_urls_for_facebook_group("\n\n".join(fb_group_parts))

    fb_page_parts: List[str] = []
    if pill:
        fb_page_parts.append(f"✍️ {pill}")
    if excerpt:
        fb_page_parts.append(excerpt)
    fb_page_parts.append(f"💬 {cta}")
    if hashtags:
        fb_page_parts.append(hashtags)
    facebook_page_caption = "\n\n".join(fb_page_parts)[:2000].strip()

    chapter_block = format_youtube_chapters(chapters)
    yt_parts: List[str] = []
    if pill:
        yt_parts.append(pill)
    elif title.strip():
        yt_parts.append(title.strip())
    if excerpt:
        yt_parts.append(excerpt)
    yt_parts.append(cta)
    if chapter_block:
        yt_parts.append("Chapters:\n" + chapter_block)
    if video_format != "long_form":
        if hashtags and "#shorts" not in hashtags.lower():
            yt_parts.append(f"#Shorts {hashtags}")
        elif hashtags:
            yt_parts.append(hashtags)
        else:
            yt_parts.append("#Shorts #HindiShayari #UrduShayari #MehfilVoiceStudio")
    else:
        clean_long_tags = re.sub(r"#shorts\b", "", hashtags, flags=re.IGNORECASE).strip()
        if clean_long_tags:
            yt_parts.append(clean_long_tags)
    youtube_description = "\n\n".join(yt_parts)[:4900].strip()

    wa_image_caption = (
        f"{pill}\n\n{cta}" if pill else (f"{title.strip()}\n\n{cta}" if title.strip() else cta)
    )[:700].strip()
    whatsapp_status_text = build_whatsapp_status_copy_text(
        script_text=script_text,
        title=title,
        bucket=bucket_key,
        follower_handle=follower_handle,
        challenge_word=challenge_word,
    )

    return {
        "bucket": bucket_key,
        "bucket_label": meta["label"],
        "schedule_badge": meta["schedule_badge"],
        "challenge_pill": pill,
        "growth_cta": cta,
        "include_whatsapp_funnel": bool(include_whatsapp_funnel),
        "hashtags": hashtags,
        "instagram_caption": instagram_caption,
        "youtube_description": youtube_description,
        "facebook_page_caption": facebook_page_caption,
        "facebook_group_caption": fb_group_caption,
        "whatsapp_image_caption": wa_image_caption,
        "whatsapp_status_text": whatsapp_status_text,
        "chapters_text": chapter_block,
    }
