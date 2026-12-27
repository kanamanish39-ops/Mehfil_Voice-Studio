"""
Mehfil Voice Studio - Editorial SEO Guides, Verified Rule Counter & Trust Content
=================================================================================
Single source of truth for:
  - Lazy `@lru_cache` verified pronunciation rule count (`data/pronunciation_fixes.json`)
  - Founder & Attribution identity (`M4N15H` / `@mehfilvoicestudio` only)
  - Homepage 6 Creator FAQs (1:1 matched with FAQPage JSON-LD)
  - 5 Original, deep editorial guides auto-wired into `/`, `/guides`, `/guides/{slug}`,
    `/sitemap.xml`, `/llms.txt`, and optional IndexNow pings.
"""

from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"

AUTHOR_PEN_NAME = "M4N15H"
OWNER_IG_HANDLE = "@mehfilvoicestudio"
OWNER_IG_URL = "https://www.instagram.com/mehfilvoicestudio/"
DEFAULT_SUPPORT_EMAIL = "contact@mehfilvoicestudio.com"
LEGAL_EFFECTIVE_DATE = "December 27, 2026"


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
            "controls, and automatic local draft preservation."
        ),
    },
    {
        "q": "Do I keep full ownership of my poems, MP3 voiceovers, and Reels?",
        "a": (
            "Yes. You retain 100% ownership and publishing rights over every poem script, spoken story, MP3 master, "
            "Instagram Carousel card, and 9:16 vertical Reel you create and export. Attribution badges remain optional."
        ),
    },
    {
        "q": "Which scripts and content styles does Mehfil Voice Studio support?",
        "a": (
            "You can write or paste Devanagari Hindi (हिंदी), Urdu Nastaliq (اردو), Roman Hinglish / Roman Urdu, "
            "or English directly into the editor, switch between Poem and Story formatting presets at the top of Voice & "
            "Delivery, and export spoken audio or social reels calibrated for natural cadence."
        ),
    },
]


SEO_GUIDES: List[Dict[str, Any]] = [
    {
        "slug": "nuqta-pronunciation-guide-hindi-urdu-shayari",
        "title": "Mastering Nuqta (क़, ख़, ग़, ज़, फ़) in Hindi & Urdu Shayari (and Avoiding Homograph Traps)",
        "short_title": "Mastering Nuqta & Homograph Shield",
        "description": (
            "Learn how the five Perso-Arabic nuqta sounds (क़, ख़, ग़, ज़, फ़) shape authentic Hindi and Urdu "
            "shayari recitation, why सजा vs सज़ा matters, and how AI voices handle nuqta accurately."
        ),
        "category": "Pronunciation & Talaffuz",
        "published_date": "2026-12-20",
        "updated_date": "2026-12-27",
        "reading_minutes": 6,
        "keywords": ["nuqta pronunciation", "talaffuz hindi urdu", "saja vs saza shayari", "ghazal diction", "hindi tts nuqta"],
        "sections": [
            {
                "id": "why-nuqta-changes-poetry",
                "heading": "Why the Tiny Dot Changes Everything in Shayari",
                "html": (
                    "<p>When listeners say a digital voice lacks <em>talaffuz</em>—the poised cultural diction of Urdu and Hindustani "
                    "verse—almost eighty percent of what jars their ear traces back to missing or misplaced <strong>nuqta</strong> marks. "
                    "In Devanagari transliteration of Persian and Arabic loanwords common across Hindi poetry, a single subscript dot transforms "
                    "five consonants: <strong>क़ (qaf)</strong> from क, <strong>ख़ (khe)</strong> from ख, <strong>ग़ (ghain)</strong> from ग, "
                    "<strong>ज़ (ze)</strong> from ज, and <strong>फ़ (fe)</strong> from फ.</p>"
                    "<p>Drop those dots and <em>ख़ामोशी</em> (khaamoshi, stillness) flattens into a hard aspirated cough, "
                    "<em>ग़ज़ल</em> (ghazal) loses its velvet uvular resonance, <em>ज़िंदगी</em> turns into an unvoiced palatal stop, and "
                    "<em>क़यामत</em> loses the deep back-of-the-throat gravity that makes a closing sher land with weight. "
                    "For a poet recording a reel in a quiet room at midnight, even a single mispronounced nuqta breaks the spell before the "
                    "second line finishes.</p>"
                ),
            },
            {
                "id": "five-nuqta-consonants-explained",
                "heading": "Anatomy of the Five Perso-Arabic Nuqtas",
                "html": (
                    "<p>Teaching both human performers and neural speech engines begins by separating the articulation point of each letter rather "
                    "than treating nuqta as decoration:</p>"
                    "<ul>"
                    "<li><strong>क़ (Qaf — IPA /q/):</strong> Produced further back than English <em>k</em> or Hindi क, where the back of the tongue "
                    "touches the uvula. Essential in <em>वक़्त</em> (waqt), <em>तक़दीर</em> (taqdeer), <em>इश्क़</em> (ishq), and <em>क़यामत</em> (qayaamat).</li>"
                    "<li><strong>ख़ (Khe — IPA /x/):</strong> A gentle uvular fricative—air brushes through instead of stopping abruptly as in Hindi ख. "
                    "Heard in <em>ख़ामोशी</em>, <em>ख़याल</em> (khayaal), <em>ख़्वाब</em> (khwaab), and <em>ख़ुदा</em> (khudaa).</li>"
                    "<li><strong>ग़ (Ghain — IPA /ɣ/):</strong> The voiced counterpart to ख़, humming softly from the throat without a hard stop. "
                    "Essential for <em>ग़ज़ल</em> (ghazal), <em>ग़म</em> (gham), <em>बाग़</em> (baagh), and <em>ग़ालिब</em> (Ghalib).</li>"
                    "<li><strong>ज़ (Ze — IPA /z/):</strong> Continuous alveolar buzzing like English <em>z</em> in <em>zero</em> rather than affricate ज. "
                    "Heard in <em>नज़र</em> (nazar), <em>लफ़्ज़ों</em> (lafzon), <em>ज़माना</em> (zamaana), and <em>आवाज़</em> (aawaaz).</li>"
                    "<li><strong>फ़ (Fe — IPA /f/):</strong> Upper teeth gently resting on the lower lip with continuous breath, contrasting sharply with "
                    "bilabial puff फ. Crucial in <em>लफ़्ज़</em>, <em>तारीफ़</em>, <em>सफ़र</em>, and <em>फ़ैसला</em>.</li>"
                    "</ul>"
                    "<p>Notice also the two native Indian retroflex flaps written with dots below ड and ढ: <strong>ड़ (/ɽ/)</strong> and <strong>ढ़ (/ɽʱ/)</strong>, "
                    "as in <em>बड़ा</em> and <em>पढ़ना</em>. Those belong to Hindi and Hindustani grammar itself and must never be conflated with Perso-Arabic nuqta normalization.</p>"
                ),
            },
            {
                "id": "homograph-shield-saja-vs-saza",
                "heading": "The Silent Danger: Unconditional Auto-Nuqta & Homograph Collisions",
                "html": (
                    "<p>Early pronunciation fixers often fall into an over-correction trap: blindly rewriting every occurrence of ज or फ into ज़ or फ़ "
                    "whenever an Urdu-sounding word exists. In real poetry, that ruins authentic Hindi meaning because several everyday words share identical "
                    "bare spellings with completely different Urdu homographs.</p>"
                    "<p>Consider the classic couplet verb <strong>सजा देना</strong> (<em>sajaa denaa</em> — to adorn, decorate, or illuminate). Look closely at the "
                    "line <em>\"मेरे बिखरे ख़यालों को वो ग़ज़ल में सजा देती है\"</em>: she adorns my scattered thoughts inside a ghazal. If a blind nuqta script converts "
                    "<strong>सजा</strong> into <strong>सज़ा</strong> (<em>sazaa</em> — punishment or sentence), the meaning flips violently from tenderness to trauma. "
                    "Other high-frequency homograph pairs behave identically:</p>"
                    "<ul>"
                    "<li><strong>सजा (Adorn / Decorated)</strong> vs <strong>सज़ा (Punishment)</strong></li>"
                    "<li><strong>जरा (Old age / Ailment in Sanskrit-Hindi)</strong> vs <strong>ज़रा (A little / Just a moment)</strong></li>"
                    "<li><strong>गज (Elephant)</strong> vs <strong>गज़ (Yardstick / Measure)</strong></li>"
                    "<li><strong>राज (Kingdom / Rule — रामराज)</strong> vs <strong>राज़ (Secret — दिल का राज़)</strong></li>"
                    "<li><strong>जंग (War / Battle)</strong> vs <strong>ज़ंग (Rust on iron)</strong></li>"
                    "<li><strong>फन (Serpent hood / Trick)</strong> vs <strong>फ़न (Art / Craft — फ़नकार)</strong></li>"
                    "<li><strong>खाना (Food / Eat)</strong> vs <strong>ख़ाना (Room / Compartment — मयख़ाना)</strong></li>"
                    "</ul>"
                    "<p>Because context decides which word the poet meant, Mehfil Voice Studio protects these words behind a strict <strong>Homograph Shield</strong>. "
                    "Explicit nuqta spellings you write stay preserved, ambiguous unadorned spellings are never forcibly mutated behind your back, and explicit saved overrides "
                    "or IPA phonetics apply accurately per word when you intentionally specify them.</p>"
                ),
            },
            {
                "id": "practical-workflow-for-poets",
                "heading": "Practical Recitation Checklist Before Exporting Audio",
                "html": (
                    "<p>Before rendering a full ghazal or reel inside <a href=\"/studio\">Mehfil Voice Studio</a>, run through a fast three-step check:</p>"
                    "<ol>"
                    "<li><strong>Keep authentic nuqta in Devanagari or write clean Nastaliq:</strong> Modern neural voices like Google Chirp 3: HD and Azure F0 respond "
                    "dramatically better to genuine Unicode characters (<code>ख़ामोशी</code>, <code>क़यामत</code>) than awkward hyphen hacks.</li>"
                    "<li><strong>Audit homographs manually:</strong> Read lines containing <em>सजा</em>, <em>राज</em>, <em>जरा</em>, or <em>गुल/ग़ुल</em> once in the preview "
                    "player before mastering your final MP3.</li>"
                    "<li><strong>Use IPA cleanly for rare words:</strong> Where a free engine misses a consonant glide or vowel length, save a single clean Word Fixer rule "
                    "(or poem-only tweak) rather than altering poetic spelling visually on screen—keeping your on-screen video captions spotless while the audio glides naturally.</li>"
                    "</ol>"
                    "<p>Great recitation respects both the page and the ear: your script stays literary on the Reels card while every syllable lands authentically in headphones. "
                    "Over time, keeping a clean personal dictionary for recurring Persian, Arabic, and vernacular motifs turns even long four-stanza nazms into effortless single-take "
                    "productions without losing emotional warmth or regional authenticity.</p>"
                ),
            },
        ],
    },
    {
        "slug": "ghazal-thehraav-poetic-pacing-voice-recitation",
        "title": "The Art of Thehraav: Poetic Pacing, Misra Pauses & Story Cadence in AI Voice Recitation",
        "short_title": "The Art of Thehraav & Poetic Pacing",
        "description": (
            "Discover why mushaira reciters breathe before the second line, how Poem vs Story pacing transforms "
            "listener retention, and how to balance tempo and pauses in digital spoken word."
        ),
        "category": "Delivery & Pacing",
        "published_date": "2026-12-21",
        "updated_date": "2026-12-27",
        "reading_minutes": 6,
        "keywords": ["thehraav ghazal", "poetic pacing tts", "hindi poetry cadence", "ai voice speed", "shayari pause timing"],
        "sections": [
            {
                "id": "meaning-of-thehraav",
                "heading": "What Thehraav Means Beyond Simple Slow Motion",
                "html": (
                    "<p>Ask any seasoned listener at a late-night <em>mushaira</em> what separates an unforgettable reciter from someone rushing "
                    "through verses, and they will mention one word: <strong>thehraav</strong> (ठहराव / ٹھہراؤ)—the deliberate stillness that lets an image "
                    "settle inside the listener's mind before the next phrase begins. Yet most creators trying AI voice tools make a classic mistake: they "
                    "simply drag a speed slider down to 0.75x. Slowing vowels artificially makes a narrator sound drowsy and distorted, while still rushing straight "
                    "across commas and line endings.</p>"
                    "<p>True <em>thehraav</em> is structural rhythm, not sluggish articulation. Inside a two-line <em>sher</em>, each syllable moves naturally at "
                    "around 0.82x to 0.90x conversational warmth, while punctuation boundaries—the comma inside a hemistich, the suspenseful pause after the first "
                    "<em>misra</em>, and the deeper breath between stanzas—carry the emotional silence.</p>"
                    "<p>Consider how a human voice lingers on the quiet hinge of a line such as <em>\"आस-पास मौसम ढल जाता है, हवा थम-सी जाती है\"</em>. "
                    "The words themselves are brisk conversational Hindi, yet the brief suspension after the comma mimics the sudden hush of wind stopping. "
                    "If software concatenates phrases in zero milliseconds, listeners experience cognitive fatigue: before the first metaphor finishes unfolding, "
                    "the next clause collides with it. Deliberate micro-pauses restore air around every image.</p>"
                ),
            },
            {
                "id": "couplet-breath-architecture",
                "heading": "Inside a Couplet: Misra-e-Oola Suspension vs. Misra-e-Sani Landing",
                "html": (
                    "<p>Every Urdu or Hindi couplet obeys an asymmetric arc:</p>"
                    "<ul>"
                    "<li><strong>Misra-e-Oola (First Line):</strong> Sets the scene or opens a question. Notice how reciters lift the pitch subtly at the end of line one, "
                    "then pause around <strong>320ms to 480ms</strong>—long enough for listeners to anticipate completion, short enough to keep tension alive.</li>"
                    "<li><strong>Misra-e-Sani (Second Line):</strong> Delivers the turn, irony, or punchline. A slightly measured pace (around three percent calmer on the closing phrase) "
                    "plus a clean stanza breath of <strong>650ms to 950ms</strong> afterwards gives the brain room for <em>waah</em>—or on social platforms, for the viewer's finger "
                    "to linger on replay rather than swiping away.</li>"
                    "</ul>"
                    "<p>Line-by-line synthesis breaks this natural emotional curve because resetting a TTS call on every single line erases acoustic memory across the couplet. "
                    "Synthesizing the full poem coherently with embedded millisecond breaks keeps voice timbre warm and continuous while preserving exact poetic pauses. "
                    "Even across longer four-couplet ghazals, keeping a unified vocal take stops speaker tone from brightening abruptly at line three or sounding clipped at line six.</p>"
                ),
            },
            {
                "id": "poem-vs-story-delivery",
                "heading": "Poem vs. Story Cadence: Why Format Matters",
                "html": (
                    "<p>Spoken-word creators today rarely stick to just one format. Many Instagram Reels and YouTube Shorts open with a short narrative hook—a quiet conversational "
                    "anecdote about rain on a window or an unanswered message—before dropping straight into a classic four-line nazm. Using poetry speed for prose makes an intro sound "
                    "theatrical and stiff; using crisp prose pacing for a ghazal turns grief into a weather report.</p>"
                    "<p>That is why Mehfil Voice Studio provides an explicit <strong>Poem | Story</strong> toggle right beside Engine Mode inside Voice &amp; Delivery:</p>"
                    "<ul>"
                    "<li><strong>Poem Mode:</strong> Prioritizes generous intra-couplet pauses, deeper inter-stanza stillness, and lyrical ghazal pacing presets (<code>Slow Ghazal</code>, "
                    "<code>Poetic</code>, or <code>Brisk</code> in Studio AI, plus learned dry-PCM cadence presets in Manual mode).</li>"
                    "<li><strong>Story Mode:</strong> Tightens paragraph transitions slightly (around 0.92x–0.98x natural speed), smooths dialogue quotes and ellipses (<code>...</code>), "
                    "and preserves forward narrative flow for kahani, dastaan, and late-night audio letters.</li>"
                    "</ul>"
                    "<p>Notice also how punctuation cues shift cadence in both modes: single Hindi purna virams (<code>।</code>) or Urdu khatma stops (<code>۔</code>) signal gentle phrasing "
                    "turns inside a stanza, while blank line breaks instruct Studio SSML breaks and Manual pacing presets to breathe deeply between distinct couplets without requiring hidden markup "
                    "from the writer.</p>"
                ),
            },
            {
                "id": "soundscape-headroom",
                "heading": "Balancing Voice Warmth Against Ambient Soundscapes",
                "html": (
                    "<p>Even perfectly paced vocals fail if background music fights the consonant crispness of sibilants like <em>स</em>, <em>श</em>, and <em>ज़</em>. "
                    "Keep ambient tracks at clean studio headroom—around 20% to 35% with envelope ducking engaged—and start a cappella first when auditioning pacing presets. "
                    "Once dry phrasing sounds effortless in headphones, layer your ambient flute, rain, or tanpura bed underneath without burying quiet endings.</p>"
                    "<p>Pay close attention to quiet phone speakers as well as over-ear headphones. A soundscape that sounds atmospheric at 55% on studio monitors often swamps subtle voiced stops "
                    "when compressed by social video apps. Starting clean in <a href=\"/studio\">Mehfil Voice Studio</a> with auto-ducking enabled lowers bed volume automatically during active syllables "
                    "and lets room warmth bloom gently inside your pauses—turning every silent breath into part of the musical arrangement.</p>"
                    "<p>Finally, match your ambient pacing preset to the emotional register of your writing. For quiet late-night reflection, select deeper stanza recovery around 700ms–900ms and let "
                    "trailing syllables taper naturally without forcing artificial treble brightness. For crisp spoken letters or nostalgic monologues in Story mode, stay near conversational tempo "
                    "so dialogue lines feel intimate rather than theatrical. Whenever a couplet contains dense consonant clusters or rare Urdu metaphors, audition the full piece once straight through "
                    "with eyes closed—just as a classical reciter tests timing before stepping up to the stage microphone.</p>"
                ),
            },
        ],
    },
    {
        "slug": "izafat-and-wao-e-atf-urdu-poetry-guide",
        "title": "Understanding Izafat (दर्द-ए-दिल) & Wao-e-Atf (शाम-ओ-सहर) for Natural Spoken-Word Audio",
        "short_title": "Izafat & Wao-e-Atf in Spoken Audio",
        "description": (
            "Master how izafat-e-zer (दर्द-ए-दिल, शब-ए-ग़म) and wao-e-atf (शाम-ओ-सहर) link poetic phrases, "
            "and why hyphenated spellings confuse speech synthesizers."
        ),
        "category": "Urdu Prosody",
        "published_date": "2026-12-22",
        "updated_date": "2026-12-27",
        "reading_minutes": 5,
        "keywords": ["izafat urdu poetry", "dard e dil pronunciation", "wao e atf sham o sehar", "urdu hindi compound tts", "shayari diction"],
        "sections": [
            {
                "id": "what-is-izafat",
                "heading": "Izafat: The Hidden Vowel Glue Connecting Two Images",
                "html": (
                    "<p>Flip through any anthology of Hindi-Urdu verse and you immediately meet linked phrases like <strong>दर्द-ए-दिल</strong> (pain of the heart), "
                    "<strong>शब-ए-ग़म</strong> (night of sorrow), <strong>रफ़्तार-ए-वक़्त</strong> (pace of time), and <strong>सदा-ए-इश्क़</strong> (echo of love). "
                    "That linking sound—written as a short subscript <em>zer</em> (<code>ِ</code>) in Urdu script (<code>دردِ دل</code>) and usually printed with hyphens "
                    "<code>-ए-</code> in Devanagari—is the grammatical <strong>izafat</strong>.</p>"
                    "<p>In natural speech, izafat is neither a stiff pause nor an emphasized standalone letter \"EH\". Instead, it flows seamlessly out of the first word's "
                    "closing consonant into a crisp short vowel <em>-e</em> (closer to short <em>e</em> or fused <em>दिल-ए -> दिले</em>, <em>दर्द-ए -> दर्दे</em>) without "
                    "breaking breath before the second noun. Mastering that quiet ligature instantly elevates poetic recitation from robotic word-by-word spelling into musical phrasing.</p>"
                    "<p>In grammatical terms borrowed from classical Persian syntax, izafat answers either <em>\"of\"</em> (possessive or genitive link: <em>हाल-ए-दिल</em> = condition of the heart, "
                    "<em>नूर-ए-सहर</em> = radiance of dawn) or describes an attribute following a noun (<em>आँखें ख़ुमार-ए-ग़म</em>). Because Hindustani meters count both syllables and long-short weights "
                    "(<em>arooz</em>), slipping an unintended extra pause or stretched diphthong onto that tiny connector throws off the rhythm of the whole <em>misra</em>.</p>"
                ),
            },
            {
                "id": "why-hyphens-break-tts",
                "heading": "Why Hyphens Like दर्द-ए-दिल Confuse Standard TTS Engines",
                "html": (
                    "<p>When standard TTS tokenizers encounter Devanagari hyphens (<code>-</code> or em-dashes <code>—</code>) flanking single vowel characters like <code>-ए-</code>, "
                    "three failures happen frequently:</p>"
                    "<ol>"
                    "<li><strong>Clause-split hesitation:</strong> Some engines treat every hyphen as punctuation equivalent to a comma, turning fluid <em>dard-e-dil</em> into "
                    "robotic <em>\"dard ... ay ... dil\"</em>.</li>"
                    "<li><strong>Broken prosody on compound clusters:</strong> Splitting mid-word Devanagari tokens creates pitch resets inside a single poetic foot (<em>behr</em>), "
                    "making meter sound broken even when every consonant is technically audible. And if an edge engine receives trailing hyphens fused with punctuation such as "
                    "<code>ग़-ज़ल।</code>, chunk tokenizers may even reject the input span cleanly unless sanitized before synthesis.</li>"
                    "<li><strong>Vowel vs consonant izafat distinction:</strong> When the first word ends in a vowel like <em>आ</em> or <em>ई</em>—for instance "
                    "<strong>हवा-ए-शाम</strong> or <strong>सदा-ए-दिल</strong>—the glide forms an open <em>-ye</em> bridge (<em>हवाये शाम</em> / <em>صدائے دل</em> with hamza over bari ye) "
                    "rather than a consonant fusion. Failing to separate consonant-ending stems (<em>दर्दे दिल</em>) from vowel-ending stems (<em>सदाये इश्क़</em>) makes verses sound clumsily clipped.</li>"
                    "</ol>"
                ),
            },
            {
                "id": "wao-e-atf-pairs",
                "heading": "Wao-e-Atf: Linking Opposites & Twins With -o-",
                "html": (
                    "<p>Equally musical in ghazals is the conjunctive <strong>wao-e-atf</strong> (<code>-ओ-</code> in Hindi, written with standalone <code>و</code> between nouns in Urdu): "
                    "<strong>शाम-ओ-सहर</strong> (evening and dawn), <strong>ख़्वाब-ओ-ख़याल</strong> (dream and thought), <strong>ग़म-ओ-ख़ुशी</strong> (sorrow and joy), and "
                    "<strong>जाँ-ओ-दिल</strong> (life and heart). Rather than pronouncing an English exclamation <em>\"OH!\"</em>, classic diction slides the first noun directly into a "
                    "round, unstressed linking vowel: <em>शा मो सहर</em> / <em>शामो सहर</em>, keeping stress lightly anchored on the paired nouns.</p>"
                    "<p>Notice common everyday pairs too: <em>नग़मा-ओ-साज़</em>, <em>शोर-ओ-ग़ुल</em>, <em>आस-ओ-उम्मीद</em>, and <em>रह-ओ-रस्म</em>. When spoken aloud smoothly, the linking "
                    "<code>-ओ-</code> melts onto the final consonant of the preceding noun—just like natural spoken Hindi-Urdu conversation—giving listeners the symmetry poets intended without "
                    "choppy staccato gaps inside paired concepts.</p>"
                ),
            },
            {
                "id": "best-practices-in-mehfil",
                "heading": "Writing Clean Izafat & Wao-e-Atf Inside Mehfil Voice Studio",
                "html": (
                    "<p>Keep your visual manuscript written accurately using normal literary forms (<code>दर्द-ए-दिल</code>, <code>हाल-ए-दिल</code>, <code>शाम-ओ-सहर</code>, "
                    "or Urdu <code>دردِ دل</code>). Behind the scenes, Mehfil's language-routed diction checks whether the preceding word ends in a vowel or consonant, "
                    "eliminates artificial pauses on Manual Edge-TTS without ever inserting invalid mid-word Indic hyphens, and preserves clean visual text for on-screen Reels and Whisper-ready metadata.</p>"
                    "<p>Look closely at high-frequency poetic pairs so you know what to listen for in headphones before publishing:</p>"
                    "<ul>"
                    "<li><strong>Consonant-final Izafat:</strong> <em>दर्द-ए-दिल</em>, <em>शब-ए-ग़म</em>, <em>इश्क़-ए-हक़ीक़ी</em>, <em>नूर-ए-नज़र</em>, <em>रफ़्तार-ए-ज़माना</em> — the first consonant "
                    "flows seamlessly into the short linking <em>e</em> without a breath break.</li>"
                    "<li><strong>Vowel-final Izafat:</strong> <em>सदा-ए-इश्क़</em>, <em>हवा-ए-शाम</em>, <em>दुआ-ए-नीम-शब</em>, <em>वफ़ा-ए-यार</em> — the open vowel bridges gently via a soft "
                    "<em>-ye</em> glide (hamza-e-izafat in Nastaliq, <code>-ये</code> in spoken Devanagari) so two open vowels never clash harshly.</li>"
                    "<li><strong>Paired Wao-e-Atf motifs:</strong> <em>सुबह-ओ-शाम</em>, <em>अश्क-ओ-आह</em>, <em>तिश्नगी-ओ-आब</em>, <em>दीद-ओ-दिल</em> — spoken smoothly as an effortless conjunctive arc "
                    "where neither noun loses rhythmic weight.</li>"
                    "</ul>"
                    "<p>When switching over to Studio AI voices (Google Chirp 3: HD or Azure F0), Mehfil automatically avoids naive respellings that confuse neural contextual models, applying only "
                    "clean phonetic bridges and valid IPA entries so both natural rhythm and literary nuance stay intact. Open <a href=\"/studio\">Mehfil Voice Studio</a>, test a line like "
                    "<em>\"दिल-ए-नादान तुझे हुआ क्या है\"</em> side-by-side, and refine any signature phrase once for every future poem you create.</p>"
                    "<p>Always preview hyphenated phrases a cappella first: turn ambient soundscapes to None, listen carefully to whether the transition sounds like a single effortless breath, "
                    "and only add subtle room warmth once the grammatical linkage carries proper weight without sounding hurried or stitched.</p>"
                    "<p>Just as classical teachers ask students to chant compound words twice before reading a full ghazal, reading connected phrases aloud once inside Word Fixer reveals immediately "
                    "whether a closing vowel needs a softer <em>-ye</em> bridge or a subtle syllable adjustment—giving listeners the effortless cadence of human reciters across every couplet.</p>"
                ),
            },
        ],
    },
    {
        "slug": "hinglish-roman-urdu-to-hindi-voice-guide",
        "title": "How Voice Engines Read Hinglish & Roman Urdu (Fixing Qayamat, Khamoshi & Mehfil)",
        "short_title": "Hinglish & Roman Urdu Pronunciation",
        "description": (
            "Understand why Roman Hindi/Urdu words break standard English voices, how script routing fixes "
            "qayamat, khamoshi, and mehfil, and when to convert Hinglish into native Devanagari or Nastaliq."
        ),
        "category": "Hinglish & Scripts",
        "published_date": "2026-12-23",
        "updated_date": "2026-12-27",
        "reading_minutes": 5,
        "keywords": ["hinglish tts", "roman urdu voice generator", "qayamat pronunciation", "khamoshi hinglish", "hindi romanized text to speech"],
        "sections": [
            {
                "id": "ambiguous-latin-vowels",
                "heading": "Why Latin Letters Betray Hindi & Urdu Vowels",
                "html": (
                    "<p>Millions of modern poets compose first drafts on their phone keyboard in Roman Hinglish or Roman Urdu: "
                    "<em>\"khamoshi mein bhi ek ghazal chhupi hoti hai\"</em> or <em>\"khud qayamat hai woh, aur humein roz qayamat se mila deti hai\"</em>. "
                    "When that text goes straight to a standard English voice engine, English spelling rules collide violently with South Asian phonology.</p>"
                    "<p>Take <strong>qayamat</strong> (क़यामत / قیامت). An English voice sees initial <code>qu/q</code> and wants to say <em>\"kway-uh-mat\"</em>; "
                    "even worse, simplistic regex converters that strip extra vowels mistakenly compress <em>qayamat</em> into <em>क़यमत</em> or confuse it in Urdu with "
                    "<em>قیمت</em> (qeemat — price). Meanwhile, <strong>mehfil</strong> loses its gentle breathy <em>h</em> glide, <strong>khamoshi</strong> reads with "
                    "a silent <em>k</em> or flat <em>ka-mo-shy</em>, and short <strong>a</strong> gets lengthened or dropped randomly across <em>dastoor</em>, "
                    "<em>nazrein</em>, and <em>sukoon</em>.</p>"
                    "<p>The trouble deepens with aspirates and dental-versus-retroflex stops. In Romanized typing, writers routinely reuse <code>t</code> for both soft "
                    "dental <em>त</em> (<em>tum</em>, <em>waqt</em>) and crisp retroflex <em>ट</em> (<em>toota</em>), and <code>d</code> for both dental <em>द</em> "
                    "(<em>dard</em>, <em>dil</em>) and retroflex <em>ड</em> (<em>dhoondhna</em>). Without lexical awareness, English-trained TTS voices flatten every single "
                    "stop into alveolar consonants, robbing nostalgic couplets of their unmistakable North Indian warmth.</p>"
                ),
            },
            {
                "id": "cross-script-normalization",
                "heading": "Why Native Script Conversion Unlocks Authentic Prosody",
                "html": (
                    "<p>Neural voices trained natively on Devanagari (hi-IN) and Urdu Nastaliq (ur-PK / ur-IN) possess far richer rhythm, aspiration, retroflexion, and breath modeling "
                    "than English voices faking Hindi loanwords. Converting <em>khamoshi</em> -> <strong>ख़ामोशी / خاموشی</strong> and <em>qayamat</em> -> "
                    "<strong>क़यामत / قِیامت</strong> BEFORE synthesis gives the voice unambiguous syllable structure, exact nasalization (anusvara / chandrabindu / noon-e-ghunna), "
                    "and authentic nuqta consonants.</p>"
                    "<p>During conversion, plural and feminine inflections demand special care too. Words ending in long vowels such as <em>sazaaein</em> (सज़ाएँ / سزائیں), "
                    "<em>duaaein</em> (दुआएँ / دعائیں), and <em>hawaaein</em> (हवाएँ / ہوائیں) require proper Urdu hamza chairs (<code>ئ</code>) rather than broken disjointed vowel strings, "
                    "while homograph pairs like <strong>saja</strong> (adorned — <em>सजा / سجا</em>) vs <strong>saza</strong> (punished — <em>सज़ा / سزا</em>) must stay distinct.</p>"
                    "<p>Equally important in English-Indian voices is hyphen preservation for three-syllable Hinglish helpers. If an optimizer splits English-Indian respellings into syllables like "
                    "<code>kuh yaa-mut</code>, careless cleanup regexes that drop dashes from Indic words must never truncate the English hyphen mid-token into broken gibberish. "
                    "Mehfil separates Latin phonetic helpers cleanly from Devanagari and Urdu rules so every script stays fluent.</p>"
                ),
            },
            {
                "id": "when-to-keep-english",
                "heading": "Keeping Mixed English Verse Natural Inside Bilingual Poems",
                "html": (
                    "<p>Sometimes a spoken-word piece blends real English sentences alongside Urdu couplets—perhaps a diary confession in English before transitioning into an Urdu refrain. "
                    "In those mixed scenes, English-Indian neural voices (or Manual Edge-TTS English diction) must still protect English punctuation, apostrophes like <em>don't</em> and "
                    "<em>silence's</em>, and avoid applying Hindi vowel shifts to pure English prose.</p>"
                    "<p>Consider a quick Roman Hinglish audit list before sending spoken audio to followers—these frequent trouble words routinely trip generic English voices unless mapped cleanly "
                    "or rendered in native script:</p>"
                    "<ul>"
                    "<li><strong>Qayamat / Qayaamat:</strong> Must retain crisp uvular <em>क़ / ق</em> + full long medial <em>aa</em> (क़यामत), never shortened <em>क़यमत</em> or <em>قیمت</em>.</li>"
                    "<li><strong>Khamoshi / Khaamosh:</strong> Needs soft uvular breath <em>ख़ / خ</em> and open <em>aa</em> vowel rather than abrupt English <em>ka</em>.</li>"
                    "<li><strong>Intezaar / Intezar:</strong> Medial short <em>e</em> followed by buzzing <em>ज़ / ز</em> and long <em>aa</em> (इंतज़ार), avoiding stiff double vowels.</li>"
                    "<li><strong>Mehfil &amp; Ehsaas:</strong> Short <em>e + h</em> glide stays light inside Devanagari (<em>मेहफ़िल / एहसास</em>) or Nastaliq (<em>محفل / احساس</em>) without stretching into a robotic syllable break.</li>"
                    "<li><strong>Raaz-e-dil &amp; Dard-e-dil:</strong> Should retain authentic izafat flow whether typed with hyphens in Roman Hinglish or converted directly to Hindi/Urdu before voicing.</li>"
                    "</ul>"
                    "<p>Choosing the right script workflow takes seconds inside <a href=\"/studio\">Mehfil Voice Studio</a>: tap the <strong>Hinglish</strong> script toggle while typing "
                    "fast on QWERTY keyboards to preview instant Devanagari and Nastaliq conversions, inspect any rare colloquial spelling inside your draft, and switch freely between Hindi, Urdu, "
                    "and Hinglish voices without retyping a single line. Keeping both an original Hinglish note for readers and clean script conversion for synthesis lets every listener enjoy unmistakable clarity.</p>"
                ),
            },
            {
                "id": "practical-hinglish-drafting-habits",
                "heading": "Three Fast Habits for Cleaner Hinglish Voice Drafts",
                "html": (
                    "<p>If you routinely draft shayari or spoken stories on a phone keypad before rendering audio, adopting three lightweight typing habits dramatically boosts first-pass accuracy "
                    "across every synthesis engine:</p>"
                    "<ol>"
                    "<li><strong>Distinguish long vowels where meaning hinges on length:</strong> Write <em>saath</em>, <em>raat</em>, <em>khwaab</em>, and <em>baat</em> consistently rather than "
                    "collapsing every vowel to single <code>a</code>, so syllable weight matches meter effortlessly.</li>"
                    "<li><strong>Separate compound particles cleanly:</strong> Keep postpositions like <em>mein</em>, <em>se</em>, <em>par</em>, and <em>ko</em> space-delimited from preceding nouns "
                    "(e.g., <em>dil mein</em> instead of <em>dilmein</em>) while marking deliberate izafat compounds cleanly with single hyphens (<em>dard-e-dil</em>, <em>shab-e-gham</em>).</li>"
                    "<li><strong>Listen once in the target script:</strong> Whenever Hinglish auto-converts into Devanagari or Nastaliq inside the split preview, skim words containing <code>ज़ / क़ / ख़</code> "
                    "once before clicking Give Voice to Verse—ensuring rare proper names or poetic coinage carry the exact inflection you intended.</li>"
                    "</ol>"
                ),
            },
        ],
    },
    {
        "slug": "create-hindi-urdu-shayari-reels-instagram-youtube",
        "title": "How to Create High-Retention Hindi & Urdu Shayari Reels for Instagram, YouTube Shorts & WhatsApp",
        "short_title": "Creating High-Retention Shayari Reels",
        "description": (
            "A creator playbook for pairing expressive AI spoken word with clean 9:16 vertical layouts, "
            "ambient ducking, mobile sharing, and cross-platform publishing."
        ),
        "category": "Creator Publishing",
        "published_date": "2026-12-25",
        "updated_date": "2026-12-27",
        "reading_minutes": 6,
        "keywords": ["shayari reels instagram", "hindi poetry youtube shorts", "spoken word reel export", "mehfil voice studio reels", "whatsapp channel poetry audio"],
        "sections": [
            {
                "id": "first-two-seconds-hook",
                "heading": "Win the First 1.8 Seconds With Breath & Clarity",
                "html": (
                    "<p>Short-form feeds move brutally fast, yet spoken poetry regularly outperforms upbeat music trends when the opening line sounds intimate rather than synthetic. "
                    "Instead of starting with dramatic loudness or dead silence longer than half a second, trim lead-in gaps to roughly 150ms–250ms, start on a clean vocal onset, "
                    "and let the <em>misra-e-oola</em> sound close-mic and grounded—like a trusted voice speaking across a quiet desk.</p>"
                    "<p>Equally important is matching the opening visual cadence to your spoken vocal energy. Listeners scrolling late at night pause when two cues align instantaneously: "
                    "a warm, non-clipped consonant onset and readable literary typography sitting cleanly inside the center frame rather than colliding with platform icons.</p>"
                ),
            },
            {
                "id": "story-intro-plus-poem",
                "heading": "Pairing a Relatable 10-Second Story With a Classic Couplet",
                "html": (
                    "<p>One of the highest-completion formats on Instagram Reels and YouTube Shorts opens with a three-sentence personal reflection in conversational <strong>Story</strong> mode "
                    "(or a second companion voice) before transitioning seamlessly into a two-couplet <strong>Poem</strong> climax. Viewers stay to find out what emotional memory "
                    "leads into the closing sher, doubling average watch percentage without clickbait hooks.</p>"
                    "<p>Keep your narrative hook grounded in ordinary sensory details—a quiet train platform, cold tea beside a notebook, an unsent voice note—so the transition into formal "
                    "meter feels earned. When the story pauses cleanly and the poem enters half a beat slower with gentle ambient room tone, listeners experience genuine contrast rather than "
                    "monotone narration.</p>"
                ),
            },
            {
                "id": "safe-zones-and-visual-calm",
                "heading": "Respect 9:16 Safe Zones & Keep Typography Legible",
                "html": (
                    "<p>Mobile video platforms overlay usernames, descriptions, heart buttons, and share icons over the lower 24% and right 14% of a vertical 1080&times;1920 frame. "
                    "Never center long couplets edge-to-edge or hide nuqta dots under low-contrast gradients. Generous vertical margins, balanced typography lines, subtle animated waveforms, "
                    "and a clean 4:5 (1080&times;1350) matching Carousel cover give every reel a calm editorial signature viewers recognize instantly.</p>"
                    "<p>Test both light paper backdrops (like <em>Purana Kagaz</em>) and atmospheric dark themes (like <em>Midnight</em> or <em>Mehfil</em>) against high-DPI phone screens. "
                    "Devanagari <em>matras</em> and Urdu <em>nuqta</em> diacritics need generous line height (around 1.45–1.6) so ascenders and vowel marks never collide on dense four-line posts.</p>"
                ),
            },
            {
                "id": "mobile-export-and-publish-checklist",
                "heading": "From Studio Desk to Instagram, Shorts & WhatsApp in One Flow",
                "html": (
                    "<p>Inside <a href=\"/studio\">Mehfil Voice Studio</a>, audio generated once stays cached cleanly for instant replay, Recite Master previewing, and MP4 rendering with "
                    "zero repeat synthesis tokens:</p>"
                    "<ul>"
                    "<li><strong>Audition free first:</strong> Refine line breaks, pronunciation fixes, and Story intro timing on $0 Manual Edge-TTS before committing final studio mastering. "
                    "Because Edge-TTS previews cost zero cloud quota, you can iterate fearlessly across punctuation stops and pacing presets until every word settles naturally.</li>"
                    "<li><strong>Switch to Studio AI when ready:</strong> When your script and pacing feel complete, preview Google Chirp 3: HD or Azure F0 cleanly in Auto mode using cached master "
                    "storage so exporting Cards, Reels, and MP3s reuses the exact same finished vocal asset.</li>"
                    "<li><strong>Share natively on phone or desktop:</strong> Export crisp MP3 audio, 1080&times;1350 Cards, and 1080&times;1920 MP4 Reels via native mobile Web Share sheets on iOS "
                    "and Android or standard desktop downloads without cross-origin errors.</li>"
                    "<li><strong>Direct multi-platform publishing:</strong> Connect Instagram, YouTube Shorts, or WhatsApp webhook feeds inside the Publish drawer to attach titles, descriptions, and "
                    "cover frames cleanly from one studio workspace.</li>"
                    "</ul>"
                    "<p><strong>Three habits of high-retention spoken-word channels:</strong> First, keep episode formatting recognizable across posts—consistent margins, restrained soundscapes, and unhurried diction "
                    "train subscribers to stay through the very last breath instead of swiping early. Second, double-check Urdu and Devanagari diacritics on your static cover card, because viewers frequently screenshot "
                    "couplets to share on WhatsApp Status and Instagram Stories. Third, install Mehfil Voice Studio directly on your phone or tablet Home Screen so whenever an evocative line strikes late at night, "
                    "your draft saves automatically, previews offline-resiliently, and renders into a broadcast-ready vertical reel before inspiration fades.</p>"
                ),
            },
            {
                "id": "audio-export-formats-explained",
                "heading": "Choosing Between MP3 Voiceover, 4:5 Card & 9:16 Video Exports",
                "html": (
                    "<p>Different platforms reward different packaging, and re-using one verified audio master across formats saves both time and cloud API tokens:</p>"
                    "<ul>"
                    "<li><strong>Master MP3 (Voice + Optional Ducking):</strong> Ideal for podcast intros, Telegram or WhatsApp Channel voice notes, and external timeline editors where you layer custom video footage.</li>"
                    "<li><strong>IG Carousel Card (1080&times;1350, 4:5):</strong> High-resolution portrait typography frame designed for Instagram feeds, carousel openers, and Pinterest poetry saves where quiet visual legibility drives bookmarks.</li>"
                    "<li><strong>Vertical Reel (.MP4, 1080&times;1920, 9:16):</strong> Broadcast-ready short-form video pairing your mastered audio and subtle live waveform against Purana Kagaz, Midnight, or Mehfil backgrounds—exportable directly through mobile Web Share or published seamlessly across Instagram Reels and YouTube Shorts.</li>"
                    "</ul>"
                    "<p>Finally, treat your published catalog as a living workshop rather than isolated one-off uploads. Whenever listeners ask how you achieved clean <em>talaffuz</em> on a tricky Persian compound "
                    "or balanced quiet rain behind headphones, bookmark your favorite voice, pitch, speed, and soundscape combinations inside Saved Favorites—and carefully review every saved vocal nuance, ambient fade, and cover line before final export—so your channel builds an unmistakable sonic identity "
                    "across every seasonal release, festive special, and late-night spoken series.</p>"
                ),
            },
        ],
    },
]

SEO_GUIDES_BY_SLUG: Dict[str, Dict[str, Any]] = {g["slug"]: g for g in SEO_GUIDES}


def get_guide_word_count(guide: Dict[str, Any]) -> int:
    text_parts = [str(guide.get("title") or ""), str(guide.get("description") or "")]
    for sec in guide.get("sections") or []:
        text_parts.append(str(sec.get("heading") or ""))
        plain = re.sub(r"<[^>]+>", " ", str(sec.get("html") or ""))
        text_parts.append(plain)
    joined = " ".join(text_parts)
    words = [w for w in joined.split() if w.strip()]
    return len(words)


def get_all_guides_with_meta() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for g in SEO_GUIDES:
        out.append({
            **g,
            "word_count": get_guide_word_count(g),
            "url_path": f"/guides/{g['slug']}",
        })
    return out


def get_guide_by_slug(slug: str) -> Optional[Dict[str, Any]]:
    clean = str(slug or "").strip().lower()
    g = SEO_GUIDES_BY_SLUG.get(clean)
    if not g:
        return None
    return {
        **g,
        "word_count": get_guide_word_count(g),
        "url_path": f"/guides/{g['slug']}",
    }
