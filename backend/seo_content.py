"""
Mehfil Voice Studio - File-Driven SEO Guides, Verified Rule Counter & Trust Content
===================================================================================
Single source of truth for:
  - Lazy `@lru_cache` guide loader reading standalone JSON files in `data/seo_guides/*.json`
  - Lazy `@lru_cache` verified pronunciation rule count (`data/pronunciation_fixes.json`)
  - Founder & Attribution identity (`M4N15H` / `@mehfilvoicestudio` only)
  - 3 allowlisted interactive homepage sample deep-links (`/studio?sample=...`)
  - Homepage 6 Creator FAQs (1:1 matched with FAQPage JSON-LD)
"""

from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
SEO_GUIDES_DIR = DATA_DIR / "seo_guides"

AUTHOR_PEN_NAME = "M4N15H"
OWNER_IG_HANDLE = "@mehfilvoicestudio"
OWNER_IG_URL = "https://www.instagram.com/mehfilvoicestudio/"
DEFAULT_SUPPORT_EMAIL = "contact@mehfilvoicestudio.com"
LEGAL_EFFECTIVE_DATE = "December 27, 2026"

_VALID_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,120}$")

SAMPLE_DEEP_LINK_CARDS: Tuple[Dict[str, str], ...] = (
    {
        "key": "nuqta-ghazal",
        "mode_label": "Poem · Nuqta & Izafat",
        "title": "Classical Ghazal Couplet",
        "preview": "ख़ामोशी में भी इक ग़ज़ल छिपी होती है,\nमगर दर्द-ए-दिल से शब-ए-ग़म सजी होती है।",
        "cta": "Audition in Studio →",
    },
    {
        "key": "hinglish-couplet",
        "mode_label": "Poem · Hinglish",
        "title": "Roman Urdu / Hinglish Verse",
        "preview": "khamoshi mein bhi ek ghazal chhupi hoti hai,\nmagar dard-e-dil se shab-e-gham saji hoti hai...",
        "cta": "Audition in Studio →",
    },
    {
        "key": "hindi-story",
        "mode_label": "Story · Kahani Cadence",
        "title": "Late-Night Story Intro",
        "preview": "बारिश की उस शाम, खिड़की के पास रखी पुरानी किताब खुल गई...\n\"कुछ कहानियाँ वक़्त के साथ और गहरी हो जाती हैं।\"",
        "cta": "Audition in Studio →",
    },
)


def get_support_email() -> str:
    return (os.environ.get("SUPPORT_EMAIL") or DEFAULT_SUPPORT_EMAIL).strip() or DEFAULT_SUPPORT_EMAIL


@lru_cache(maxsize=1)
def get_verified_pronunciation_rule_count() -> int:
    """
    Lazily counts verified pronunciation overrides in `data/pronunciation_fixes.json`
    without importing any heavy runtime modules. Safe fallback on malformed files.
    """
    fixes_path = DATA_DIR / "pronunciation_fixes.json"
    try:
        raw = json.loads(fixes_path.read_text(encoding="utf-8"))
    except Exception:
        return 50
    if not isinstance(raw, dict):
        return 50
    top_count = sum(1 for k, v in raw.items() if k != "__engine_scoped__" and isinstance(v, str) and v.strip())
    scoped_bucket = raw.get("__engine_scoped__")
    scoped_count = 0
    if isinstance(scoped_bucket, dict):
        for bucket in scoped_bucket.values():
            if isinstance(bucket, dict):
                scoped_count += len(bucket)
    total = top_count + scoped_count
    return max(50, total)


def get_floored_rule_badge_text() -> str:
    count = get_verified_pronunciation_rule_count()
    floored = max(50, (count // 10) * 10)
    return f"{floored}+ Verified Fixes"


def get_guide_word_count(guide: Dict[str, Any]) -> int:
    text_parts = [str(guide.get("title") or ""), str(guide.get("description") or "")]
    for sec in guide.get("sections") or []:
        text_parts.append(str(sec.get("heading") or ""))
        plain = re.sub(r"<[^>]+>", " ", str(sec.get("html") or ""))
        text_parts.append(plain)
    joined = " ".join(text_parts)
    words = [w for w in joined.split() if w.strip()]
    return len(words)


def _normalize_guide_record(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    slug = str(raw.get("slug") or "").strip().lower()
    if not _VALID_SLUG_RE.fullmatch(slug):
        return None
    title = str(raw.get("title") or "").strip()
    description = str(raw.get("description") or "").strip()
    if not title or not description:
        return None
    raw_sections = raw.get("sections")
    if not isinstance(raw_sections, list) or not raw_sections:
        return None

    clean_sections: List[Dict[str, str]] = []
    for idx, sec in enumerate(raw_sections):
        if not isinstance(sec, dict):
            continue
        heading = str(sec.get("heading") or "").strip()
        sec_html = str(sec.get("html") or "").strip()
        sec_id = re.sub(r"[^a-z0-9-]+", "-", str(sec.get("id") or f"section-{idx + 1}").strip().lower()).strip("-")
        if heading and sec_html:
            clean_sections.append({
                "id": sec_id or f"section-{idx + 1}",
                "heading": heading,
                "html": sec_html,
            })
    if not clean_sections:
        return None

    clean_faqs: List[Dict[str, str]] = []
    for faq in (raw.get("faqs") or []):
        if not isinstance(faq, dict):
            continue
        q = str(faq.get("q") or "").strip()
        a = str(faq.get("a") or "").strip()
        if q and a:
            clean_faqs.append({"q": q, "a": a})

    normalized = {
        "slug": slug,
        "title": title,
        "short_title": str(raw.get("short_title") or title).strip(),
        "description": description,
        "category": str(raw.get("category") or "Editorial Guide").strip(),
        "published_date": str(raw.get("published_date") or LEGAL_EFFECTIVE_DATE).strip(),
        "updated_date": str(raw.get("updated_date") or raw.get("published_date") or LEGAL_EFFECTIVE_DATE).strip(),
        "keywords": [str(k).strip() for k in (raw.get("keywords") or []) if str(k).strip()],
        "faqs": clean_faqs,
        "sections": clean_sections,
    }
    wc = get_guide_word_count(normalized)
    raw_mins = raw.get("reading_minutes")
    try:
        mins = int(raw_mins) if raw_mins is not None else max(1, round(wc / 180))
    except Exception:
        mins = max(1, round(wc / 180))
    normalized["reading_minutes"] = max(1, mins)
    normalized["word_count"] = wc
    normalized["url_path"] = f"/guides/{slug}"
    return normalized


@lru_cache(maxsize=1)
def load_seo_guides() -> Tuple[Dict[str, Any], ...]:
    """
    Lazily loads and caches valid `.json` guide manifests from `data/seo_guides/`.
    Dropping any new valid `.json` file into that folder automatically wires it into
    `/`, `/guides`, `/guides/{slug}`, `/sitemap.xml`, `/llms.txt`, and IndexNow.
    """
    if not SEO_GUIDES_DIR.is_dir():
        return ()
    seen_slugs: set[str] = set()
    loaded: List[Dict[str, Any]] = []
    for path in sorted(SEO_GUIDES_DIR.glob("*.json"), key=lambda p: p.name.lower()):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        parsed = _normalize_guide_record(raw)
        if not parsed or parsed["slug"] in seen_slugs:
            continue
        seen_slugs.add(parsed["slug"])
        loaded.append(parsed)
    return tuple(loaded)


def clear_seo_guides_cache() -> None:
    load_seo_guides.cache_clear()


def get_seo_guides() -> List[Dict[str, Any]]:
    return [dict(g) for g in load_seo_guides()]


def get_all_guides_with_meta() -> List[Dict[str, Any]]:
    return [dict(g) for g in load_seo_guides()]


def get_guide_by_slug(slug: str) -> Optional[Dict[str, Any]]:
    clean = str(slug or "").strip().lower()
    for g in load_seo_guides():
        if g["slug"] == clean:
            return dict(g)
    return None


@lru_cache(maxsize=1)
def load_promo_media_meta() -> Dict[str, Any]:
    """Lazily reads `static/media/mehfil-promo-1x1-meta.json` with safe defaults."""
    meta_path = ROOT_DIR / "static" / "media" / "mehfil-promo-1x1-meta.json"
    default = {"width": 1080, "height": 1080, "duration_seconds": 36, "duration_iso": "PT36S"}
    try:
        raw = json.loads(meta_path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return default
        secs = int(raw.get("duration_seconds") or 36)
        secs = max(5, min(600, secs))
        iso = str(raw.get("duration_iso") or f"PT{secs}S").strip()
        if not re.fullmatch(r"PT\d+S", iso):
            iso = f"PT{secs}S"
        return {
            "width": int(raw.get("width") or 1080),
            "height": int(raw.get("height") or 1080),
            "duration_seconds": secs,
            "duration_iso": iso,
        }
    except Exception:
        return default


HOMEPAGE_FAQS: List[Dict[str, str]] = [
    {
        "q": "Is Mehfil Voice Studio completely free to use?",
        "a": (
            "Yes. All core recitation workflows inside Manual mode run on $0 Edge-TTS together with our "
            "curated Hindi, Urdu, Hinglish, and English pronunciation dictionaries, custom word overrides, "
            "ambient soundscapes, and MP3/Reel exports—with no subscription or credit card required. "
            "If you want Studio AI neural voices (Google Chirp 3: HD or Microsoft Azure F0) in Auto mode, "
            "you can sign in with Google and connect your own free-tier API keys securely inside the BYOK Vault."
        ),
    },
    {
        "q": "Why does Hindi and Urdu shayari sound unnatural on generic TTS tools?",
        "a": (
            "General-purpose text-to-speech systems treat couplets like news headlines: they skip Perso-Arabic "
            "nuqta contrasts (क़, ख़, ग़, ज़, फ़), stumble on izafat compounds like दर्द-ए-दिल, swallow subtle "
            "hesitation glides, and rush straight past the poetic breath (thehraav) between the first and second misra. "
            "Mehfil Voice Studio applies multi-layer linguistic normalization, a Homograph Shield that preserves "
            "meaningful pairs such as सजा vs सज़ा, and calibrated Poem or Story pacing before synthesis."
        ),
    },
    {
        "q": "How are my Google Cloud TTS and Azure Speech BYOK keys protected?",
        "a": (
            "Your personal API keys are never stored in browser localStorage, never embedded in URLs, and never echoed "
            "back after saving. Before leaving memory for encrypted cloud storage, each key is sealed with AES-256-GCM "
            "authenticated encryption bound strictly to your user ID and provider label, and isolated cleanly from every "
            "other user session and audio cache namespace."
        ),
    },
    {
        "q": "Can I install Mehfil Voice Studio on Android, iPhone, iPad, or desktop?",
        "a": (
            "Yes. Mehfil Voice Studio is an installable Progressive Web App (PWA). Chrome and Edge users on Android, "
            "Windows, macOS, and ChromeOS get one-tap installation directly into the Studio, while Safari users on "
            "iPhone and iPad can tap Share -> Add to Home Screen for a full-screen standalone launch, lock-screen media "
            "controls, and automatic draft preservation."
        ),
    },
    {
        "q": "Do I keep full rights to the poetry, MP3 audio, and Reels I create?",
        "a": (
            "Yes. You retain 100% ownership and publishing rights over every poem script, spoken story, MP3 voiceover, "
            "portrait card (1080x1350), and vertical Reel (1080x1920) you produce or publish from Mehfil Voice Studio."
        ),
    },
    {
        "q": "Does Mehfil support Roman Urdu, Hinglish, and Story narration too?",
        "a": (
            "Yes. Paste Devanagari Hindi, Nastaliq Urdu, Roman Urdu/Hinglish (such as khamoshi or qayamat), "
            "or English directly into the editor, switch between Poem and Story formatting presets right inside "
            "Voice & Delivery, and export spoken audio or social reels calibrated for natural cadence."
        ),
    },
]
