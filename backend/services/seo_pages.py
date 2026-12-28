"""
Mehfil Voice Studio - Server-Rendered Editorial SEO, Legal & Discovery Builders
================================================================================
Generates fast, zero-JS-required Purana Kagaz HTML for `/`, `/guides`, `/guides/{slug}`,
`/privacy-policy`, `/terms`, and `/contact`, plus machine-readable discovery documents:
`/sitemap.xml`, `/robots.txt`, `/llms.txt`, `/ads.txt`.

Security & Privacy Guarantees:
  - Strict HTML escaping on all dynamic text and attribute values.
  - JSON-LD safely escapes `</` as `<\\/` inside `<script type="application/ld+json">`.
  - AdSense meta + script inject ONLY on editorial pages (`/` and `/guides/*`) when a
    validated `ADSENSE_PUBLISHER_ID` (`^pub-\\d{10,20}$`) is present; NEVER on `/studio`,
    `/privacy-policy`, `/terms`, or `/contact`.
  - Public attribution strictly uses pen name `M4N15H` and `@mehfilvoicestudio`.
"""

from __future__ import annotations

import html as _html
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence
from xml.sax.saxutils import escape as _xml_escape

from backend.seo_content import (
    AUTHOR_PEN_NAME,
    HOMEPAGE_FAQS,
    LEGAL_EFFECTIVE_DATE,
    OWNER_IG_HANDLE,
    OWNER_IG_URL,
    SAMPLE_DEEP_LINK_CARDS,
    get_all_guides_with_meta,
    get_guide_by_slug,
    get_seo_guides,
    get_support_email,
    get_verified_pronunciation_rule_count,
    load_promo_media_meta,
)

STATIC_MEDIA_DIR = Path(__file__).resolve().parent.parent.parent / "static" / "media"

DEFAULT_PUBLIC_BASE_URL = "https://mehfilvoicestudio.com"
_ADSENSE_PUB_RE = re.compile(r"^pub-\d{10,20}$")
_INDEXNOW_KEY_RE = re.compile(r"^[A-Za-z0-9-]{8,128}$")
_SITE_VERIFICATION_RE = re.compile(r"^[A-Za-z0-9_-]{10,128}$")
_CF_BEACON_TOKEN_RE = re.compile(r"^[a-fA-F0-9]{32}$")
_RESERVED_KEY_STEMS = frozenset({"robots", "ads", "llms", "sitemap", "favicon", "manifest", "sw"})

PUBLIC_SEO_CACHE_HEADERS: Dict[str, str] = {
    "Cache-Control": "public, max-age=300, stale-while-revalidate=3600",
    "X-Content-Type-Options": "nosniff",
}


def get_public_base_url() -> str:
    raw = (os.environ.get("PUBLIC_BASE_URL") or DEFAULT_PUBLIC_BASE_URL).strip().rstrip("/")
    return raw if raw.startswith("http") else DEFAULT_PUBLIC_BASE_URL


def get_validated_adsense_publisher_id() -> str:
    raw = (os.environ.get("ADSENSE_PUBLISHER_ID") or "").strip().lower()
    if raw.startswith("ca-"):
        raw = raw[3:]
    return raw if _ADSENSE_PUB_RE.fullmatch(raw) else ""


def get_validated_indexnow_key() -> str:
    raw = (os.environ.get("INDEXNOW_KEY") or "").strip()
    if not _INDEXNOW_KEY_RE.fullmatch(raw):
        return ""
    if raw.lower() in _RESERVED_KEY_STEMS:
        return ""
    return raw


def get_validated_google_site_verification() -> str:
    raw = (os.environ.get("GOOGLE_SITE_VERIFICATION") or "").strip()
    return raw if _SITE_VERIFICATION_RE.fullmatch(raw) else ""


def get_validated_bing_site_verification() -> str:
    raw = (os.environ.get("BING_SITE_VERIFICATION") or "").strip()
    return raw if _SITE_VERIFICATION_RE.fullmatch(raw) else ""


def get_validated_cloudflare_analytics_token() -> str:
    raw = (os.environ.get("CLOUDFLARE_WEB_ANALYTICS_TOKEN") or "").strip()
    return raw.lower() if _CF_BEACON_TOKEN_RE.fullmatch(raw) else ""


def _validate_promo_media_url(raw: str) -> str:
    val = (raw or "").strip()
    if not val or len(val) > 512 or any(ch.isspace() or ord(ch) < 32 for ch in val):
        return ""
    lower = val.lower()
    if lower.startswith("https://") or val.startswith("/static/"):
        return val
    return ""


def get_validated_promo_video_url() -> str:
    override = _validate_promo_media_url(os.environ.get("PROMO_VIDEO_URL") or "")
    if override:
        return override
    if (STATIC_MEDIA_DIR / "mehfil-promo-1x1.mp4").is_file():
        return "/static/media/mehfil-promo-1x1.mp4"
    return "/static/media/mehfil-promo-1x1.mp4"


def get_validated_promo_poster_url() -> str:
    override = _validate_promo_media_url(os.environ.get("PROMO_VIDEO_POSTER_URL") or "")
    if override:
        return override
    return "/static/media/mehfil-promo-1x1-poster.jpg"


def _h(value: Any) -> str:
    return _html.escape(str(value or ""), quote=True)


def _json_ld_tag(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return f'<script type="application/ld+json">{raw}</script>'


def _adsense_head_tags(include_adsense: bool) -> str:
    if not include_adsense:
        return ""
    pub_id = get_validated_adsense_publisher_id()
    if not pub_id:
        return ""
    ca_id = f"ca-{pub_id}"
    return (
        f'\n  <meta name="google-adsense-account" content="{_h(ca_id)}">'
        f'\n  <script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={_h(ca_id)}" '
        f'crossorigin="anonymous"></script>'
    )


def _verification_head_tags(include_verification: bool) -> str:
    if not include_verification:
        return ""
    parts: List[str] = []
    g_tok = get_validated_google_site_verification()
    b_tok = get_validated_bing_site_verification()
    if g_tok:
        parts.append(f'\n  <meta name="google-site-verification" content="{_h(g_tok)}">')
    if b_tok:
        parts.append(f'\n  <meta name="msvalidate.01" content="{_h(b_tok)}">')
    return "".join(parts)


def _cloudflare_analytics_script(include_analytics: bool) -> str:
    if not include_analytics:
        return ""
    token = get_validated_cloudflare_analytics_token()
    if not token:
        return ""
    beacon_cfg = json.dumps({"token": token}, separators=(",", ":"))
    return (
        f'\n  <script defer src="https://static.cloudflareinsights.com/beacon.min.js" '
        f"data-cf-beacon='{beacon_cfg}'></script>"
    )


def _render_shell(
    *,
    title: str,
    description: str,
    canonical_path: str,
    body_html: str,
    og_type: str = "website",
    robots: str = "index, follow, max-image-preview:large",
    include_adsense: bool = False,
    json_ld_objects: Sequence[Any] = (),
    active_nav: str = "about",
    extra_head_html: str = "",
    extra_scripts_html: str = "",
) -> str:
    base_url = get_public_base_url()
    clean_path = "/" if canonical_path == "/" else "/" + canonical_path.lstrip("/")
    canonical_url = f"{base_url}{clean_path}"
    og_image_url = f"{base_url}/static/icons/og-card.png"
    json_ld_html = "\n  ".join(_json_ld_tag(item) for item in json_ld_objects)
    is_indexable = not str(robots or "").strip().lower().startswith("noindex")
    adsense_html = _adsense_head_tags(include_adsense)
    verification_html = _verification_head_tags(is_indexable)
    cf_analytics_html = _cloudflare_analytics_script(is_indexable)

    nav_about_cls = "seo-nav-link is-active" if active_nav == "about" else "seo-nav-link"
    nav_guides_cls = "seo-nav-link is-active" if active_nav == "guides" else "seo-nav-link"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover">
  <meta name="theme-color" content="#f6eedc">
  <meta name="apple-mobile-web-app-title" content="Mehfil Studio">
  <meta name="apple-mobile-web-app-capable" content="yes">
  <meta name="mobile-web-app-capable" content="yes">
  <meta name="robots" content="{_h(robots)}">{verification_html}{adsense_html}
  <title>{_h(title)}</title>
  <meta name="description" content="{_h(description)}">
  <link rel="canonical" href="{_h(canonical_url)}">
  <meta property="og:type" content="{_h(og_type)}">
  <meta property="og:site_name" content="Mehfil Voice Studio">
  <meta property="og:title" content="{_h(title)}">
  <meta property="og:description" content="{_h(description)}">
  <meta property="og:url" content="{_h(canonical_url)}">
  <meta property="og:image" content="{_h(og_image_url)}">
  <meta property="og:image:width" content="1200">
  <meta property="og:image:height" content="630">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{_h(title)}">
  <meta name="twitter:description" content="{_h(description)}">
  <meta name="twitter:image" content="{_h(og_image_url)}">
  <link rel="manifest" href="/manifest.webmanifest">
  <link rel="icon" type="image/png" href="/static/images/favicon-64.png">
  <link rel="apple-touch-icon" href="/static/icons/apple-touch-icon.png">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Noto+Nastaliq+Urdu:wght@400;600&family=Noto+Serif+Devanagari:wght@400;600;700&family=Playfair+Display:ital,wght@0,600;0,700;1,600;1,700&family=Tiro+Devanagari+Hindi:ital@0;1&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="/static/seo.css?v=3.4">{extra_head_html}
  {json_ld_html}
</head>
<body>
  <header class="seo-header">
    <div class="seo-container seo-header-inner">
      <a href="/" class="seo-brand" aria-label="Mehfil Voice Studio Home">
        <img src="/static/images/mehfil-logo.png" alt="Mehfil Voice Studio logo" width="44" height="44" class="seo-logo">
        <span class="seo-brand-text">
          <span class="seo-brand-title">Mehfil Voice Studio</span>
          <span class="seo-brand-sub">Voice to Verse (V2V)</span>
        </span>
      </a>
      <nav aria-label="Primary navigation" class="seo-nav">
        <a href="/" class="{nav_about_cls}">About</a>
        <a href="/guides" class="{nav_guides_cls}">Guides</a>
        <a href="/studio" class="seo-cta-nav">Open Voice Studio &rarr;</a>
      </nav>
    </div>
  </header>

  <main id="mainContent" class="seo-main">
    {body_html}
  </main>

  <footer class="seo-footer">
    <div class="seo-container seo-footer-grid">
      <div>
        <strong class="seo-footer-brand">Mehfil Voice Studio</strong>
        <p class="seo-footer-note">Voice to Verse (V2V) — Built for authentic Hindi, Urdu &amp; Hinglish shayari recitation and storytelling by {_h(AUTHOR_PEN_NAME)} (<a href="{_h(OWNER_IG_URL)}" rel="noopener noreferrer">{_h(OWNER_IG_HANDLE)}</a>).</p>
      </div>
      <nav aria-label="Footer links" class="seo-footer-links">
        <a href="/studio">Open Voice Studio</a>
        <a href="/guides">Guides</a>
        <a href="/privacy-policy">Privacy Policy</a>
        <a href="/terms">Terms of Use</a>
        <a href="/contact">Contact</a>
        <a href="/sitemap.xml">Sitemap</a>
      </nav>
    </div>
  </footer>{cf_analytics_html}
  {extra_scripts_html}
</body>
</html>"""


def render_about_homepage_html() -> str:
    base_url = get_public_base_url()
    floored_nuqta_count = max(50, (get_verified_pronunciation_rule_count() // 10) * 10)
    guides = get_all_guides_with_meta()
    promo_meta = load_promo_media_meta()
    promo_secs = int(promo_meta["duration_seconds"])
    promo_dur_label = f"0:{promo_secs:02d}"
    promo_video_url = get_validated_promo_video_url()
    promo_poster_url = get_validated_promo_poster_url()
    promo_video_abs = promo_video_url if promo_video_url.startswith("https://") else f"{base_url}{promo_video_url}"
    promo_poster_abs = promo_poster_url if promo_poster_url.startswith("https://") else f"{base_url}{promo_poster_url}"
    calligraphy_fonts_href = "https://fonts.googleapis.com/css2?family=Charm:wght@400;700&family=Great+Vibes&display=swap"
    home_head_html = (
        f'\n  <link rel="preload" as="image" href="{_h(promo_poster_url)}" fetchpriority="high">'
        f'\n  <link href="{_h(calligraphy_fonts_href)}" rel="stylesheet">'
    )

    guide_cards_html = "\n".join(
        f"""        <article class="seo-card seo-guide-card">
          <div class="seo-card-meta">
            <span class="seo-pill">{_h(g['category'])}</span>
            <span class="seo-meta-muted">{int(g['reading_minutes'])} min read</span>
          </div>
          <h3><a href="{_h(g['url_path'])}">{_h(g['short_title'])}</a></h3>
          <p>{_h(g['description'])}</p>
          <a href="{_h(g['url_path'])}" class="seo-read-more">Read guide &rarr;</a>
        </article>"""
        for g in guides
    )

    faq_items_html = "\n".join(
        f"""      <details class="seo-faq-item">
        <summary>{_h(item['q'])}</summary>
        <p>{_h(item['a'])}</p>
      </details>"""
        for item in HOMEPAGE_FAQS
    )

    sample_cards_html = "\n".join(
        f"""        <a href="/studio?sample={_h(card['key'])}" class="seo-card seo-sample-card">
          <div class="seo-card-meta">
            <span class="seo-pill">{_h(card['mode_label'])}</span>
            <span class="seo-meta-muted">$0 Instant Studio Load</span>
          </div>
          <h3>{_h(card['title'])}</h3>
          <p class="seo-sample-verse">{_h(card['preview'])}</p>
          <span class="seo-read-more">{_h(card['cta'])}</span>
        </a>"""
        for card in SAMPLE_DEEP_LINK_CARDS
    )

    body_html = f"""
    <!-- 1. Borderless Purana Kagaz Literary Folio Hero + Archival 1:1 Vinyl Sleeve -->
    <section class="seo-hero-folio">
      <div class="seo-container">
        <div class="hero-folio-wash">
          <div class="hero-folio-grid">
            <div class="hero-copy-col">
              <p class="hero-folio-eyebrow">
                <svg class="hero-nib-icon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                  <path d="M12 19l7-7 3 3-7 7-3-3z"/>
                  <path d="M18 13l-1.5-7.5L2 2l3.5 14.5L13 18l5-5z"/>
                  <path d="M2 2l7.586 7.586"/>
                  <circle cx="11" cy="11" r="2"/>
                </svg>
                <span>Voice to Verse &middot; Mehfil-e-Sukhan</span>
              </p>
              <h1 class="hero-folio-title">Give Your Hindi, Urdu &amp; Hinglish Shayari <span class="hero-calligraphy-accent">the Voice It Deserves</span></h1>
              <svg class="hero-ink-underline" viewBox="0 0 260 14" preserveAspectRatio="none" aria-hidden="true">
                <defs>
                  <linearGradient id="heroInkGrad" x1="0" y1="0" x2="1" y2="0">
                    <stop offset="0%" stop-color="#8A371C" stop-opacity="0.82"/>
                    <stop offset="62%" stop-color="#B6863E" stop-opacity="0.72"/>
                    <stop offset="100%" stop-color="#8A371C" stop-opacity="0.18"/>
                  </linearGradient>
                </defs>
                <path d="M3 9.5C64 2.8 148 2.2 256 7.4C198 10.2 114 11.4 22 10.8" stroke="url(#heroInkGrad)"/>
              </svg>
              <p class="hero-folio-lead">Generic text-to-speech tools rush through couplets, flatten emotion, and mispronounce <em class="literary-term">nuqta</em> and <em class="literary-term">izafat</em>. Mehfil Voice Studio is a literary voice studio built specifically for ghazals, nazms, spoken-word poetry, and audio stories&mdash;complete with natural poetic pauses (<em class="literary-term">thehraav</em>), verified pronunciation rules, and instant MP3 &amp; Reel exports.</p>
              <div class="hero-folio-actions">
                <a href="/studio" class="seo-btn-primary">Open Voice Studio &rarr;</a>
                <a id="hero-try-couplet-cta" href="/studio?sample=nuqta-ghazal" class="seo-btn-secondary hero-btn-ghost">Try This Couplet</a>
                <a href="/guides" class="hero-guide-link">Read Guides</a>
              </div>
              <div class="hero-colophon" aria-label="Studio capabilities">
                <span class="hero-colophon-specs">{floored_nuqta_count}+ Nuqta Rules &middot; Free Forever &middot; Encrypted BYOK &middot; Hindi, Urdu &amp; Hinglish</span>
                <span class="hero-colophon-sig">&mdash; {_h(AUTHOR_PEN_NAME)}</span>
              </div>
            </div>

            <div class="hero-media-col">
              <figure class="hero-video-figure">
                <div class="hero-video-sleeve">
                  <video id="mehfilPromoVideo" class="promo-video-1x1" controls playsinline webkit-playsinline preload="none" width="1080" height="1080" poster="{_h(promo_poster_url)}">
                    <source src="{_h(promo_video_url)}" type="video/mp4">
                    <track kind="captions" src="/static/media/mehfil-promo-1x1.vtt" srclang="hi" label="Hindi / English">
                  </video>
                  <button type="button" class="promo-play-overlay" id="mehfilPromoPlayBtn" aria-label="Play {promo_secs}-second Mehfil Voice Studio demo with sound">
                    <span class="promo-play-badge" aria-hidden="true">
                      <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor"><path d="M8 5.5v13l11-6.5-11-6.5z"/></svg>
                    </span>
                    <span class="promo-play-label">Play with Sound &middot; {_h(promo_dur_label)}</span>
                  </button>
                </div>
                <figcaption class="hero-video-caption">Hear the difference in {promo_secs}s &mdash; Generic AI vs. Mehfil Nuqta &amp; Thehraav</figcaption>
              </figure>
            </div>
          </div>
        </div>
      </div>
    </section>

    <div class="seo-container folio-divider" aria-hidden="true">
      <span class="folio-divider-fleuron">&#10087;</span>
    </div>

    <!-- 2. Why Mehfil Exists + 3. Verbatim Founder's Note -->
    <section class="seo-section">
      <div class="seo-container seo-story-grid">
        <div class="seo-story-copy">
          <h2 class="seo-narrative-heading">Why Mehfil Exists</h2>
          <p>
            Every poetic tradition carries its own breathing geometry. A two-line Urdu sher does not move at the cadence of a
            product demo or news broadcast: a consonant like <em>क़</em> or <em>ख़</em> carries emotional texture, linked phrases like
            <em>दर्द-ए-दिल</em> rely on gentle vowel bridging, and the silence separating two couplets is where meaning echoes.
          </p>
          <p>
            Mehfil Voice Studio was engineered from the ground up around Hindustani poetry and literary storytelling&mdash;giving every writer
            direct control over pronunciation, delivery rhythm, ambient beds, and mobile-ready publishing from a single desk.
          </p>
        </div>

        <aside class="seo-founder-card" aria-labelledby="founderNoteHeading">
          <h2 id="founderNoteHeading" class="seo-narrative-heading">A Note from the Founder</h2>
          <p class="seo-founder-letter">I didn't set out to build a software tool&mdash;I just wanted to hear my own Hindi and Urdu <em class="literary-term">shayari</em> read aloud the way it sounded in my head.</p>
          <p class="seo-founder-letter">
            Every time I tried standard text-to-speech apps for my spoken-word reels, they rushed past the silence between two lines, dropped the <em class="literary-term">nuqta</em>,
            and turned heartfelt Urdu couplets into flat announcements. So I started building a quiet corner for myself&mdash;tuning pronunciation rules one word
            at a time, teaching voices to pause with <em class="literary-term">thehraav</em>, and designing a desk that felt like <em class="literary-term">Purana Kagaz</em> and late-night radio rather than
            a sterile dashboard.
          </p>
          <p class="seo-founder-letter">
            <strong>Mehfil Voice Studio</strong> is that desk, now open to every poet, storyteller, and creator who believes words deserve patience.
            Whether you are testing a midnight couplet for free or producing your next reel, I hope Mehfil helps your voice carry a little further.
          </p>
          <p class="seo-founder-sig">
            <strong>&mdash; {_h(AUTHOR_PEN_NAME)}</strong><br>
            <span>Poet &amp; Creator, Mehfil Voice Studio (<a href="{_h(OWNER_IG_URL)}" rel="noopener noreferrer">{_h(OWNER_IG_HANDLE)}</a>)</span>
          </p>
        </aside>
      </div>
    </section>

    <!-- Interactive "Try a Couplet in Studio" Deep-Link Strip ($0 Cost) -->
    <section class="seo-section seo-section-tinted" id="try-couplet">
      <div class="seo-container">
        <div class="seo-section-head">
          <h2>Try a Couplet in Studio</h2>
          <p>Open any curated sample directly inside <a href="/studio">/studio</a>&mdash;automatically matched to Poem or Story cadence at $0 cost.</p>
        </div>
        <div class="seo-samples-grid">
{sample_cards_html}
        </div>
      </div>
    </section>

    <!-- 4. Built for Real Talaffuz, Nuqta & Thehraav -->
    <section class="seo-section seo-section-tinted">
      <div class="seo-container">
        <div class="seo-section-head">
          <h2>Built for Real Talaffuz, Nuqta &amp; Thehraav</h2>
          <p>Five specialized linguistic safeguards preserve authentic Hindustani voice quality without corrupting visual captions.</p>
        </div>
        <div class="seo-pillars-grid">
          <article class="seo-card">
            <h3>Authentic Nuqta &amp; Talaffuz</h3>
            <p>Preserves all five Perso-Arabic nuqtas (<strong>क़, ख़, ग़, ज़, फ़</strong>) across <em>ख़ामोशी</em>, <em>क़यामत</em>, <em>ग़ज़ल</em>, and <em>वक़्त</em> cleanly.</p>
          </article>
          <article class="seo-card">
            <h3>Homograph Shield</h3>
            <p>Protects meaningful Hindi-Urdu minimal pairs&mdash;keeping <strong>सजा</strong> (adorn) distinct from <strong>सज़ा</strong> (punishment) and <strong>जरा</strong> distinct from <strong>ज़रा</strong>.</p>
          </article>
          <article class="seo-card">
            <h3>Izafat &amp; Wao-e-Atf</h3>
            <p>Glides poetic compounds like <strong>दर्द-ए-दिल</strong>, <strong>शब-ए-ग़म</strong>, and <strong>शाम-ओ-सहर</strong> naturally without robotic hyphen pauses.</p>
          </article>
          <article class="seo-card">
            <h3>Hinglish &amp; Roman Urdu</h3>
            <p>Converts Roman drafts cleanly so <em>qayamat</em>, <em>khamoshi</em>, and <em>mehfil</em> never mangle into broken English or mismatched Urdu syllables.</p>
          </article>
          <article class="seo-card">
            <h3>Poem vs. Story Cadence</h3>
            <p>Dedicated manual <strong>Poem | Story</strong> mode balances ghazal stillness (<em>thehraav</em>) against smooth kahani and audio-letter narration.</p>
          </article>
        </div>
      </div>
    </section>

    <!-- 5. Transparent Voice Engines Table -->
    <section class="seo-section">
      <div class="seo-container">
        <div class="seo-section-head">
          <h2>Transparent Voice Engines</h2>
          <p>Start free with zero keys, or unlock Studio AI neural engines securely using your own encrypted credentials.</p>
        </div>
        <div class="seo-table-wrap">
          <table class="seo-table">
            <thead>
              <tr>
                <th scope="col">Mode &amp; Engine</th>
                <th scope="col">Cost &amp; Quota</th>
                <th scope="col">Best For</th>
                <th scope="col">Privacy &amp; Access</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td><strong>Manual &middot; Edge-TTS</strong></td>
                <td>$0 Free Forever</td>
                <td>Instant poem drafts, custom pronunciation training, Hinglish &amp; Urdu tests</td>
                <td>Open access; no API key required</td>
              </tr>
              <tr>
                <td><strong>Auto &middot; Google Chirp 3: HD</strong></td>
                <td>BYOK (~1M free chars/mo on Google Cloud)</td>
                <td>Expressive late-night ghazals, warm multilingual narration, natural breath</td>
                <td>AES-256-GCM encrypted in your isolated per-user Vault</td>
              </tr>
              <tr>
                <td><strong>Auto &middot; Microsoft Azure F0</strong></td>
                <td>BYOK (500K free chars/mo on Azure Speech)</td>
                <td>SSML IPA phoneme control, Hindi/Urdu neural pacing, crisp reels</td>
                <td>AES-256-GCM encrypted with per-user &amp; provider binding</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </section>

    <!-- 6. Designed for Creators Across Every Screen -->
    <section class="seo-section seo-section-tinted">
      <div class="seo-container seo-creators-grid">
        <article class="seo-card">
          <h3>Three Distraction-Free Themes</h3>
          <p>Write comfortably across sun-warmed <strong>Purana Kagaz</strong>, quiet slate <strong>Twilight</strong>, and vintage amber <strong>Akashvani '78</strong>.</p>
        </article>
        <article class="seo-card">
          <h3>Reels, Shorts &amp; WhatsApp Ready</h3>
          <p>Export studio-normalized MP3 masters, 1080&times;1350 Cards, and 1080&times;1920 vertical Reels with mobile Web Share and direct publishing.</p>
        </article>
        <article class="seo-card">
          <h3>Installable Cross-OS PWA</h3>
          <p>Launches directly into <a href="/studio">/studio</a> across Android, iPhone, iPad, Windows, and macOS with lock-screen Media Session playback.</p>
        </article>
      </div>
    </section>

    <!-- 7. Learn the Craft: Featured Guides Preview Grid -->
    <section class="seo-section">
      <div class="seo-container">
        <div class="seo-section-head">
          <h2>Learn the Craft: Pronunciation &amp; Recitation Guides</h2>
          <p>Deep practical handbooks for Hindi, Urdu, and Hinglish spoken-word creators &mdash; <a href="/guides">browse all {len(guides)} literary guides</a>.</p>
        </div>
        <div class="seo-guides-grid">
{guide_cards_html}
        </div>
      </div>
    </section>

    <!-- 8. Frequently Asked Questions -->
    <section class="seo-section seo-section-tinted" id="faq">
      <div class="seo-container seo-faq-wrap">
        <div class="seo-section-head">
          <h2>Frequently Asked Questions</h2>
          <p>Clear answers on pricing, pronunciation accuracy, BYOK encryption, and exports.</p>
        </div>
        <div class="seo-faq-list">
{faq_items_html}
        </div>
      </div>
    </section>

    <!-- Closing CTA -->
    <section class="seo-closing-cta">
      <div class="seo-container seo-closing-inner">
        <h2>Ready to hear your next couplet come alive?</h2>
        <p>Step inside Mehfil Voice Studio and audition your verse in seconds.</p>
        <a href="/studio" class="seo-btn-primary">Enter Mehfil Voice Studio &rarr;</a>
      </div>
    </section>"""

    schemas = [
        {
            "@context": "https://schema.org",
            "@type": "Organization",
            "name": "Mehfil Voice Studio",
            "url": f"{base_url}/",
            "logo": f"{base_url}/static/icons/icon-512.png",
            "founder": {"@type": "Person", "name": AUTHOR_PEN_NAME},
            "sameAs": [OWNER_IG_URL],
            "contactPoint": {
                "@type": "ContactPoint",
                "email": get_support_email(),
                "contactType": "customer support",
            },
        },
        {
            "@context": "https://schema.org",
            "@type": "WebSite",
            "name": "Mehfil Voice Studio",
            "url": f"{base_url}/",
            "description": "Hindi, Urdu, Hinglish & English poetry recitation and storytelling voice studio.",
        },
        {
            "@context": "https://schema.org",
            "@type": "SoftwareApplication",
            "name": "Mehfil Voice Studio",
            "applicationCategory": "MultimediaApplication",
            "operatingSystem": "Web, Android, iOS, Windows, macOS",
            "url": f"{base_url}/studio",
            "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
        },
        {
            "@context": "https://schema.org",
            "@type": "VideoObject",
            "name": "Mehfil Voice Studio — Hindi & Urdu Shayari Pronunciation Demo",
            "description": "Before/after spoken showcase contrasting generic rushed TTS against Mehfil Voice Studio nuqta clarity and poetic thehraav.",
            "thumbnailUrl": [promo_poster_abs],
            "contentUrl": promo_video_abs,
            "uploadDate": LEGAL_EFFECTIVE_DATE,
            "duration": promo_meta["duration_iso"],
            "author": {"@type": "Person", "name": AUTHOR_PEN_NAME},
            "publisher": {
                "@type": "Organization",
                "name": "Mehfil Voice Studio",
                "logo": {"@type": "ImageObject", "url": f"{base_url}/static/icons/icon-512.png"},
            },
        },
        {
            "@context": "https://schema.org",
            "@type": "FAQPage",
            "mainEntity": [
                {
                    "@type": "Question",
                    "name": faq["q"],
                    "acceptedAnswer": {"@type": "Answer", "text": faq["a"]},
                }
                for faq in HOMEPAGE_FAQS
            ],
        },
    ]

    return _render_shell(
        title="Mehfil Voice Studio — Hindi, Urdu & Hinglish Poetry Voice Recitation",
        description=(
            "Turn Hindi, Urdu, Hinglish & English shayari and stories into expressive spoken-word audio and reels. "
            "Free Edge-TTS, encrypted BYOK Studio AI, and nuqta-accurate pronunciation."
        ),
        canonical_path="/",
        body_html=body_html,
        og_type="website",
        include_adsense=True,
        json_ld_objects=schemas,
        active_nav="about",
        extra_head_html=home_head_html,
        extra_scripts_html='<script defer src="/static/seo-promo.js?v=1.2"></script>',
    )


def render_guides_index_html() -> str:
    base_url = get_public_base_url()
    guides = get_all_guides_with_meta()
    cards = "\n".join(
        f"""        <article class="seo-card seo-guide-card">
          <div class="seo-card-meta">
            <span class="seo-pill">{_h(g['category'])}</span>
            <span class="seo-meta-muted">{int(g['reading_minutes'])} min &middot; Updated {_h(g['updated_date'])}</span>
          </div>
          <h2><a href="{_h(g['url_path'])}">{_h(g['title'])}</a></h2>
          <p>{_h(g['description'])}</p>
          <a href="{_h(g['url_path'])}" class="seo-read-more">Read full guide &rarr;</a>
        </article>"""
        for g in guides
    )

    body_html = f"""
    <section class="seo-hero seo-hero-compact">
      <div class="seo-container">
        <nav aria-label="Breadcrumb" class="seo-breadcrumb">
          <a href="/">Home</a> <span aria-hidden="true">/</span> <span aria-current="page">Guides</span>
        </nav>
        <h1>Shayari Pronunciation, Thehraav &amp; Creator Audio Guides</h1>
        <p class="seo-hero-sub">
          Practical guides on <em>nuqta</em> diction, <em>izafat</em> linking, poetic breath pacing, Roman Hinglish conversion,
          and vertical poetry reel production&mdash;written by {_h(AUTHOR_PEN_NAME)}.
        </p>
      </div>
    </section>

    <section class="seo-section">
      <div class="seo-container">
        <div class="seo-guides-grid">
{cards}
        </div>
      </div>
    </section>

    <section class="seo-closing-cta">
      <div class="seo-container seo-closing-inner">
        <h2>Try these techniques on your own couplets</h2>
        <p>Launch the interactive Mehfil Voice Studio for free in any browser.</p>
        <a href="/studio" class="seo-btn-primary">Open Voice Studio &rarr;</a>
      </div>
    </section>"""

    schemas = [
        {
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": "Shayari Pronunciation & Spoken-Word Audio Guides — Mehfil Voice Studio",
            "url": f"{base_url}/guides",
            "description": "Guides on nuqta, izafat, ghazal thehraav pacing, Hinglish voices, and vertical poetry Reels.",
            "mainEntity": {
                "@type": "ItemList",
                "numberOfItems": len(guides),
                "itemListElement": [
                    {
                        "@type": "ListItem",
                        "position": idx + 1,
                        "url": f"{base_url}{g['url_path']}",
                        "name": g["title"],
                    }
                    for idx, g in enumerate(guides)
                ],
            },
        },
        {
            "@context": "https://schema.org",
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "Home", "item": f"{base_url}/"},
                {"@type": "ListItem", "position": 2, "name": "Guides", "item": f"{base_url}/guides"},
            ],
        },
    ]

    return _render_shell(
        title="Shayari Pronunciation & Recitation Guides — Mehfil Voice Studio",
        description="Handbooks on Hindi & Urdu nuqta pronunciation, ghazal thehraav pacing, izafat, Hinglish conversion, and vertical shayari Reels.",
        canonical_path="/guides",
        body_html=body_html,
        og_type="website",
        include_adsense=True,
        json_ld_objects=schemas,
        active_nav="guides",
    )


def render_guide_detail_html(slug: str) -> Optional[str]:
    guide = get_guide_by_slug(slug)
    if not guide:
        return None
    base_url = get_public_base_url()
    all_guides = get_all_guides_with_meta()
    related = [g for g in all_guides if g["slug"] != guide["slug"]]

    toc_items = "\n".join(
        f'          <li><a href="#{_h(sec["id"])}">{_h(sec["heading"])}</a></li>'
        for sec in guide["sections"]
    )
    sections_html = "\n".join(
        f"""        <section id="{_h(sec['id'])}" class="seo-article-section">
          <h2>{_h(sec['heading'])}</h2>
          {sec['html']}
        </section>"""
        for sec in guide["sections"]
    )
    related_html = "\n".join(
        f"""        <article class="seo-card seo-guide-card">
          <div class="seo-card-meta">
            <span class="seo-pill">{_h(g['category'])}</span>
            <span class="seo-meta-muted">{int(g['reading_minutes'])} min read</span>
          </div>
          <h3><a href="{_h(g['url_path'])}">{_h(g['short_title'])}</a></h3>
          <p>{_h(g['description'])}</p>
        </article>"""
        for g in related
    )

    related_section_html = ""
    if related_html:
        related_section_html = f"""
    <section class="seo-section seo-section-tinted">
      <div class="seo-container">
        <div class="seo-section-head">
          <h2>More from Mehfil Guides</h2>
        </div>
        <div class="seo-guides-grid">
{related_html}
        </div>
      </div>
    </section>"""

    body_html = f"""
    <article class="seo-article-page">
      <div class="seo-container seo-article-container">
        <nav aria-label="Breadcrumb" class="seo-breadcrumb">
          <a href="/">Home</a> <span aria-hidden="true">/</span>
          <a href="/guides">Guides</a> <span aria-hidden="true">/</span>
          <span aria-current="page">{_h(guide['short_title'])}</span>
        </nav>

        <header class="seo-article-header">
          <span class="seo-pill">{_h(guide['category'])}</span>
          <h1>{_h(guide['title'])}</h1>
          <p class="seo-article-dek">{_h(guide['description'])}</p>
          <p class="seo-article-byline">
            Written by <strong>{_h(AUTHOR_PEN_NAME)}</strong> ({_h(OWNER_IG_HANDLE)}) &middot;
            {int(guide['reading_minutes'])} min read &middot;
            Updated <time datetime="{_h(guide['updated_date'])}">{_h(guide['updated_date'])}</time>
          </p>
        </header>

        <aside class="seo-toc" aria-label="Table of contents">
          <strong>In this guide</strong>
          <ol>
{toc_items}
          </ol>
        </aside>

        <div class="seo-article-body">
{sections_html}
        </div>

        <aside class="seo-article-cta">
          <h2>Test these pronunciation &amp; pacing rules live</h2>
          <p>Paste any couplet or story into Mehfil Voice Studio and hear natural nuance immediately for free.</p>
          <a href="/studio" class="seo-btn-primary">Open Voice Studio &rarr;</a>
        </aside>
      </div>
    </article>{related_section_html}"""

    schemas = [
        {
            "@context": "https://schema.org",
            "@type": "Article",
            "headline": guide["title"],
            "description": guide["description"],
            "image": f"{base_url}/static/icons/og-card.png",
            "datePublished": guide["published_date"],
            "dateModified": guide["updated_date"],
            "author": {"@type": "Person", "name": AUTHOR_PEN_NAME, "url": OWNER_IG_URL},
            "publisher": {
                "@type": "Organization",
                "name": "Mehfil Voice Studio",
                "logo": {"@type": "ImageObject", "url": f"{base_url}/static/icons/icon-512.png"},
            },
            "mainEntityOfPage": f"{base_url}{guide['url_path']}",
        },
        {
            "@context": "https://schema.org",
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "Home", "item": f"{base_url}/"},
                {"@type": "ListItem", "position": 2, "name": "Guides", "item": f"{base_url}/guides"},
                {"@type": "ListItem", "position": 3, "name": guide["short_title"], "item": f"{base_url}{guide['url_path']}"},
            ],
        },
    ]
    guide_faqs = guide.get("faqs") or []
    if guide_faqs:
        schemas.append(
            {
                "@context": "https://schema.org",
                "@type": "FAQPage",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": faq["q"],
                        "acceptedAnswer": {"@type": "Answer", "text": faq["a"]},
                    }
                    for faq in guide_faqs
                ],
            }
        )

    return _render_shell(
        title=f"{guide['short_title']} — Mehfil Voice Studio",
        description=guide["description"],
        canonical_path=guide["url_path"],
        body_html=body_html,
        og_type="article",
        include_adsense=True,
        json_ld_objects=schemas,
        active_nav="guides",
    )


def render_guide_not_found_html(bad_slug: str) -> str:
    clean_slug = _h(bad_slug[:80])
    body_html = f"""
    <section class="seo-section">
      <div class="seo-container seo-legal-doc">
        <span class="seo-pill">HTTP 404</span>
        <h1>Guide Not Found</h1>
        <p>We could not find a guide matching <code>/guides/{clean_slug}</code>. It may have been moved or renamed.</p>
        <div class="seo-hero-actions">
          <a href="/guides" class="seo-btn-primary">Browse All Guides</a>
          <a href="/studio" class="seo-btn-secondary">Open Voice Studio &rarr;</a>
        </div>
      </div>
    </section>"""
    return _render_shell(
        title="Guide Not Found (404) — Mehfil Voice Studio",
        description="Requested pronunciation or spoken-word guide could not be found.",
        canonical_path="/guides",
        robots="noindex, nofollow",
        include_adsense=False,
        body_html=body_html,
        active_nav="guides",
    )


def _legal_page_schemas(page_title: str, path: str, page_type: str = "WebPage") -> List[Dict[str, Any]]:
    base_url = get_public_base_url()
    return [
        {
            "@context": "https://schema.org",
            "@type": page_type,
            "name": page_title,
            "url": f"{base_url}{path}",
            "publisher": {"@type": "Organization", "name": "Mehfil Voice Studio", "url": f"{base_url}/"},
        },
        {
            "@context": "https://schema.org",
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "Home", "item": f"{base_url}/"},
                {"@type": "ListItem", "position": 2, "name": page_title, "item": f"{base_url}{path}"},
            ],
        },
    ]


def render_privacy_policy_html() -> str:
    support_email = get_support_email()
    body_html = f"""
    <article class="seo-section">
      <div class="seo-container seo-legal-doc">
        <nav aria-label="Breadcrumb" class="seo-breadcrumb">
          <a href="/">Home</a> <span aria-hidden="true">/</span> <span aria-current="page">Privacy Policy</span>
        </nav>
        <h1>Privacy Policy</h1>
        <p class="seo-meta-muted">Last Updated: <time datetime="2026-12-27">2026-12-27</time> &middot; Effective Date: {_h(LEGAL_EFFECTIVE_DATE)} &middot; Mehfil Voice Studio</p>

        <p>This Privacy Policy explains how Mehfil Voice Studio (operated by founder and creator <strong>{_h(AUTHOR_PEN_NAME)}</strong>, {_h(OWNER_IG_HANDLE)}) handles information across <code>/</code>, <code>/studio</code>, and <code>/guides/*</code>, including disclosures under India&rsquo;s Digital Personal Data Protection Act, 2023 (DPDPA), Google AdSense policies, and consent frameworks.</p>

        <h2>1. Data Categories &amp; Specific Purposes</h2>
        <ul>
          <li><strong>Account &amp; Sign-In Identifiers (Optional):</strong> Exploring Manual Edge-TTS mode requires no account. If you sign in with Google, Instagram, or YouTube, we process only the verified identity fields needed to establish your session (such as verified Google email/display name or connected creator handle).</li>
          <li><strong>AES-256-GCM Encrypted BYOK Keys:</strong> Signed-in members who supply their own Google Cloud Text-to-Speech or Microsoft Azure Speech keys store those credentials solely inside AES-256-GCM encrypted per-user vaults (unique nonces and per-user/per-provider authenticated data binding). Keys are decrypted strictly in server memory for the single purpose of invoking the cloud speech provider you selected&mdash;never written to browser <code>localStorage</code>, never embedded in URLs, never echoed back in API responses, and never shared across users.</li>
          <li><strong>Saved Verses, Preferences &amp; Audio Caching:</strong> Active drafts, saved Shayari pieces, voice favorites, theme choices, and studio preferences are stored locally in your browser (<code>localStorage</code>) and, for authenticated users, synced in isolated per-user object namespaces so favorites and cached audio masters work cleanly across reloads.</li>
          <li><strong>Audio &amp; Visual Exports:</strong> Synthesized MP3s, shared Cards, and vertical MP4 Reels are staged securely using user-scoped storage keys and signed access tokens.</li>
        </ul>

        <h2>2. Infrastructure &amp; Third-Party Processors</h2>
        <p>Mehfil Voice Studio relies strictly on the following cloud processors to deliver application hosting, storage, authentication, and optional Studio AI synthesis:</p>
        <ul>
          <li><strong>Vercel:</strong> Serverless web hosting, HTTP edge routing, TLS transport, and operational request diagnostics.</li>
          <li><strong>Cloudflare R2:</strong> Isolated per-user encrypted BYOK vaults, audio master caching, custom voice assets, and exported Card/Reel media staging.</li>
          <li><strong>Cloudflare Workers AI:</strong> When generating bespoke literary visuals inside Studio, submitted poem lines and tone hints are processed transiently with zero-training retention to direct and paint text-free scenes.</li>
          <li><strong>Google:</strong> Google Sign-In authentication (ID token verification), optional Bring-Your-Own-Key Google Cloud Text-to-Speech synthesis, and Google AdSense advertising served exclusively on public editorial pages.</li>
          <li><strong>Microsoft Azure:</strong> Optional Bring-Your-Own-Key Azure Speech F0 neural synthesis when explicitly chosen by a signed-in Studio AI user.</li>
        </ul>

        <h2>3. Signed Session Cookies</h2>
        <p>Authentication uses signed, <code>HttpOnly</code>, <code>SameSite=Lax</code> cookies (<code>mehfil_user_session</code> and creator session cookies) validated server-side on every request. Signing out clears active session cookies and flushes authenticated client runtime caches immediately.</p>

        <h2>4. Data Retention &amp; Deletion</h2>
        <ul>
          <li><strong>Transient Script Processing:</strong> Submitted poem and story text is processed transiently solely to generate your requested synthesis or transliteration and is never sold or used for third-party AI model training.</li>
          <li><strong>Session Cookies:</strong> Automatically expire after 14 days or clear immediately upon signing out.</li>
          <li><strong>Temporary Studio Outputs:</strong> Ephemeral local files clean up automatically on serverless container recycle or expiration windows.</li>
          <li><strong>Account, Saved Verses &amp; R2 Vaults:</strong> Account records, saved verses, favorite voice lists, encrypted BYOK keys, and cached per-user R2 objects are kept until you delete them in-app, disconnect your account, or submit an erasure request.</li>
          <li><strong>Erasure Fulfilment:</strong> Verified deletion requests are processed within <strong>7 business days</strong>.</li>
        </ul>

        <h2>5. Your Rights Under India&rsquo;s DPDPA 2023</h2>
        <p>Subject to applicable law, you may exercise the following rights regarding your personal data:</p>
        <ul>
          <li><strong>Right to Access:</strong> Request a clear summary of the personal data and processing activities linked to your account.</li>
          <li><strong>Right to Correction &amp; Erasure:</strong> Update inaccurate details or request permanent deletion of your encrypted BYOK vault, creator tokens, and user-scoped R2 objects.</li>
          <li><strong>Right to Withdraw Consent:</strong> To withdraw consent at any time without losing access to free local Edge-TTS tools, (1) click Sign Out in the header, (2) remove saved BYOK keys inside the Studio Keys dialog, (3) revoke connected social OAuth apps, and (4) clear cookies or opt out via <a href="https://adssettings.google.com" rel="noopener noreferrer">Google Ads Settings</a>.</li>
          <li><strong>Right to Grievance Redressal:</strong> Contact our designated Grievance Officer / creator desk (<strong>{_h(AUTHOR_PEN_NAME)}</strong>) at <a href="mailto:{_h(support_email)}">{_h(support_email)}</a>; we acknowledge and resolve privacy grievances within <strong>7 business days</strong>.</li>
          <li><strong>Right to Nominate:</strong> You may designate a nominee to exercise your privacy rights under the DPDPA in the event of death or incapacity by emailing our grievance desk from your verified address.</li>
        </ul>

        <h2>6. Editorial-Only Google AdSense &amp; CMP Consent Controls</h2>
        <p>To keep Mehfil Voice Studio free, Google AdSense and accredited vendors may serve advertisements <strong>strictly on public editorial pages</strong> (<code>/</code> and <code>/guides/*</code>)&mdash;never inside the interactive <code>/studio</code> editor, login flows, or legal/error pages.</p>
        <p>Where required by law (including the EEA, United Kingdom, and Switzerland), consent is collected through a Google-certified Consent Management Platform (CMP) supporting IAB TCF and Google Consent Mode v2. You may also opt out of personalized advertising anytime via <a href="https://adssettings.google.com" rel="noopener noreferrer">Google Ads Settings</a> or <a href="https://optout.aboutads.info" rel="noopener noreferrer">aboutads.info</a>.</p>

        <h2>7. Contact &amp; Grievance Desk</h2>
        <p>For privacy inquiries, data access, or erasure requests, email <a href="mailto:{_h(support_email)}">{_h(support_email)}</a> (Attn: {_h(AUTHOR_PEN_NAME)}, Mehfil Voice Studio).</p>
      </div>
    </article>"""
    return _render_shell(
        title="Privacy Policy — Mehfil Voice Studio",
        description="Privacy Policy for Mehfil Voice Studio covering India DPDPA rights, Google Sign-In, AES-256-GCM BYOK encryption, Vercel & Cloudflare R2 processors, and editorial AdSense CMP disclosures.",
        canonical_path="/privacy-policy",
        body_html=body_html,
        include_adsense=False,
        json_ld_objects=_legal_page_schemas("Privacy Policy", "/privacy-policy"),
        active_nav="about",
    )


def render_terms_html() -> str:
    support_email = get_support_email()
    body_html = f"""
    <article class="seo-section">
      <div class="seo-container seo-legal-doc">
        <nav aria-label="Breadcrumb" class="seo-breadcrumb">
          <a href="/">Home</a> <span aria-hidden="true">/</span> <span aria-current="page">Terms of Use</span>
        </nav>
        <h1>Terms of Use</h1>
        <p class="seo-meta-muted">Effective Date: {_h(LEGAL_EFFECTIVE_DATE)} &middot; Mehfil Voice Studio</p>

        <h2>1. Acceptable Use</h2>
        <p>Mehfil Voice Studio is provided to help poets, storytellers, and spoken-word creators recite and produce original Hindi, Urdu, Hinglish, and English works. You agree not to automate bulk scraping, attempt unauthorized access to another creator's keys or storage, or distribute abusive, infringing, or unlawful material.</p>

        <h2>2. Ownership of Poems, Audio &amp; Visual Exports</h2>
        <p>You retain full rights and responsibility for every poem script, spoken story, MP3 voiceover, social Card, and vertical Reel generated with your input.</p>

        <h2>3. BYOK Third-Party Cloud Quotas &amp; Billing</h2>
        <p>When using Bring-Your-Own-Key (BYOK) Studio AI engines (such as Google Cloud Text-to-Speech or Microsoft Azure Speech), usage charges and free-tier quotas apply strictly between you and your chosen cloud provider under their respective terms.</p>

        <h2>4. Fair Use &amp; Service Availability</h2>
        <p>Shared free tiers remain subject to fair-use rate limits to preserve reliable speed for every visitor. Services are provided \"as is\" without uninterrupted uptime warranties.</p>

        <h2>5. Questions</h2>
        <p>For questions about these Terms, reach us at <a href="mailto:{_h(support_email)}">{_h(support_email)}</a>.</p>
      </div>
    </article>"""
    return _render_shell(
        title="Terms of Use — Mehfil Voice Studio",
        description="Terms of Use governing acceptable use, creator rights, BYOK API quota responsibility, and fair use at Mehfil Voice Studio.",
        canonical_path="/terms",
        body_html=body_html,
        include_adsense=False,
        json_ld_objects=_legal_page_schemas("Terms of Use", "/terms"),
        active_nav="about",
    )


def render_contact_html() -> str:
    support_email = get_support_email()
    body_html = f"""
    <article class="seo-section">
      <div class="seo-container seo-legal-doc">
        <nav aria-label="Breadcrumb" class="seo-breadcrumb">
          <a href="/">Home</a> <span aria-hidden="true">/</span> <span aria-current="page">Contact</span>
        </nav>
        <h1>Contact Mehfil Voice Studio</h1>
        <p class="seo-meta-muted">Maintained by <strong>{_h(AUTHOR_PEN_NAME)}</strong> ({_h(OWNER_IG_HANDLE)})</p>

        <div class="seo-card seo-contact-card">
          <h2>Email Support &amp; Creator Feedback</h2>
          <p>For pronunciation requests, bug reports, account questions, or AdSense/copyright inquiries:</p>
          <p><a href="mailto:{_h(support_email)}" class="seo-contact-link">{_h(support_email)}</a></p>
          <p>Typical response window: <strong>2&ndash;3 business days</strong>.</p>
        </div>

        <div class="seo-card seo-contact-card">
          <h2>Official Social Channel</h2>
          <p>Follow spoken-word updates, feature releases, and poetry reels on Instagram:</p>
          <p><a href="{_h(OWNER_IG_URL)}" rel="noopener noreferrer" class="seo-contact-link">{_h(OWNER_IG_HANDLE)}</a></p>
        </div>
      </div>
    </article>"""
    return _render_shell(
        title="Contact — Mehfil Voice Studio",
        description="Contact Mehfil Voice Studio (M4N15H / @mehfilvoicestudio) for support, creator feedback, and legal inquiries.",
        canonical_path="/contact",
        body_html=body_html,
        include_adsense=False,
        json_ld_objects=_legal_page_schemas("Contact", "/contact", page_type="ContactPage"),
        active_nav="about",
    )


def get_public_sitemap_entries() -> List[Dict[str, str]]:
    base_url = get_public_base_url()
    iso_date = "2026-12-27"
    entries: List[Dict[str, str]] = [
        {"loc": f"{base_url}/", "lastmod": iso_date, "changefreq": "weekly", "priority": "1.0"},
        {"loc": f"{base_url}/studio", "lastmod": iso_date, "changefreq": "weekly", "priority": "0.9"},
        {"loc": f"{base_url}/guides", "lastmod": iso_date, "changefreq": "weekly", "priority": "0.9"},
    ]
    for g in get_seo_guides():
        entries.append(
            {
                "loc": f"{base_url}/guides/{g['slug']}",
                "lastmod": str(g.get("updated_date") or iso_date),
                "changefreq": "monthly",
                "priority": "0.8",
            }
        )
    for path in ("/privacy-policy", "/terms", "/contact"):
        entries.append(
            {"loc": f"{base_url}{path}", "lastmod": iso_date, "changefreq": "yearly", "priority": "0.4"}
        )
    return entries


def build_sitemap_xml() -> str:
    rows = []
    for entry in get_public_sitemap_entries():
        rows.append(
            "  <url>\n"
            f"    <loc>{_xml_escape(entry['loc'])}</loc>\n"
            f"    <lastmod>{_xml_escape(entry['lastmod'])}</lastmod>\n"
            f"    <changefreq>{_xml_escape(entry['changefreq'])}</changefreq>\n"
            f"    <priority>{_xml_escape(entry['priority'])}</priority>\n"
            "  </url>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(rows)
        + "\n</urlset>\n"
    )


def build_robots_txt() -> str:
    base_url = get_public_base_url()
    return (
        "User-agent: *\n"
        "Allow: /\n"
        "Allow: /studio\n"
        "Allow: /guides/\n"
        "Allow: /privacy-policy\n"
        "Allow: /terms\n"
        "Allow: /contact\n"
        "Disallow: /api/\n"
        f"Sitemap: {base_url}/sitemap.xml\n"
    )


def build_llms_txt() -> str:
    base_url = get_public_base_url()
    guide_lines = "\n".join(
        f"- [{g['title']}]({base_url}/guides/{g['slug']}): {g['description']}"
        for g in get_seo_guides()
    )
    return (
        "# Mehfil Voice Studio\n\n"
        "> Expressive Hindi, Urdu, Hinglish & English shayari and story voice recitation studio "
        "built by M4N15H (@mehfilvoicestudio).\n\n"
        "## Core Pages\n"
        f"- [About Mehfil Voice Studio]({base_url}/): Overview, founder's note by M4N15H, linguistic safeguards, and FAQ.\n"
        f"- [Interactive Voice Studio]({base_url}/studio): Free Edge-TTS + encrypted BYOK Google Chirp 3: HD & Azure F0 editor.\n"
        f"- [Shayari Pronunciation & Audio Guides]({base_url}/guides): Complete editorial handbook index.\n\n"
        "## Editorial Guides\n"
        f"{guide_lines}\n\n"
        "## Trust & Legal\n"
        f"- [Privacy Policy]({base_url}/privacy-policy)\n"
        f"- [Terms of Use]({base_url}/terms)\n"
        f"- [Contact]({base_url}/contact)\n"
    )


def build_ads_txt() -> str:
    pub_id = get_validated_adsense_publisher_id()
    if not pub_id:
        return "# Google AdSense ads.txt placeholder — configure ADSENSE_PUBLISHER_ID=pub-XXXXXXXXXXXXXXXX to activate.\n"
    return f"google.com, {pub_id}, DIRECT, f08c47fec0942fa0\n"
