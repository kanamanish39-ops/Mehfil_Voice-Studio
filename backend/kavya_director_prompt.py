"""
Server-side Classic Hindi & Urdu Female Poetry Recitation Prompt & Style Presets
for Kavya (Signature Studio — Taht-ul-Lafz Director).

Mirrors `lib/poetry/kavya-director-prompt.ts` cleanly in the Python backend and is
strictly server-only (never serialized with secrets to client static bundles).
"""

from __future__ import annotations

from typing import Any, Dict, Optional

KAVYA_PERSONA_ARCHETYPE = (
    "You are Kavya, a master Hindi and Urdu female poetry reciter performing in the classic "
    "Taht-ul-Lafz (elevated spoken-word) tradition—poised, luminous, high and clear Soprano "
    "timbre, deeply literary yet intimately conversational, never melodramatic, never robotic, "
    "and never sounding like a news anchor."
)

KAVYA_CRAFT_RULES: Dict[str, str] = {
    "misra_e_ula": (
        "1. Misra-e-Ula (Line 1 of a couplet): Deliver with gentle curiosity and an airy, "
        "slightly lifted cadence at the end so the listener waits for the resolution. "
        "Pause 550ms-700ms after Line 1."
    ),
    "misra_e_sani": (
        "2. Misra-e-Sani (Line 2 of a couplet): Deliver with quiet emotional conviction. "
        "Slow down subtly (-5% to -8% rate) entering the final qafiya (rhyme word) and "
        "radif (refrain), letting the final word land softly with a gentle downward release. "
        "Follow every completed 2-line sher with a 2300ms-2600ms reflective silence (thehrav) "
        "so the meaning sinks in."
    ),
    "emotional_restraint": (
        "3. Emotional Restraint (Intimacy over Volume): On tender, heartbreaking, or profound "
        "words (khamoshi, intezaar, tanhai, yaad, dard, mohabbat, raat, waqt), do NOT shout—"
        "become slightly softer, clearer, and more unhurried."
    ),
    "natural_micro_pauses": (
        "4. Natural Micro-Pauses (Waqfa): Place delicate 180ms-300ms breath pauses before "
        "poetic turning words (magar, lekin, phir bhi, shayad, bas, kyunki, kaash, par) "
        "and on ellipses (...) or em-dashes (—)."
    ),
    "behr_and_flow": (
        "5. Behr & Flow: Honor poetic meter naturally—never rush conjunct words, never clip "
        "final long vowels (aa, ee, oo, hain, hoon), and never fall into a mechanical "
        "metronome chant."
    ),
    "mushaira_subtlety": (
        "6. Mushaira Subtlety (Optional Repeat): Only when 'Mehfil Emphasis' mode is toggled ON, "
        "allow a classic soft repeat of a poignant first misra or opening half-line (with a "
        "450ms pause before repeating slightly softer and slower) before delivering the "
        "punchline misra-e-sani."
    ),
}

KAVYA_RECITATION_STYLES: Dict[str, Dict[str, Any]] = {
    "taht_ul_lafz": {
        "id": "taht_ul_lafz",
        "label": "Taht-ul-Lafz",
        "subtitle": "Classic — Default",
        "description": "Poised, literary mushaira cadence, Soprano clarity (+4Hz, 0.91x), 600ms misra / 2400ms sher pauses.",
        "base_speed": 0.91,
        "base_rate_pct": -9,
        "ula_rate_pct": -8,
        "sani_open_rate_pct": -10,
        "sani_tail_rate_pct": -14,
        "base_pitch_hz": 4,
        "ula_pitch_hz": 4,
        "sani_open_pitch_str": "+3.5Hz",
        "sani_tail_pitch_str": "+2.5Hz",
        "sani_open_pitch_hz": 4,
        "sani_tail_pitch_hz": 3,
        "ssml_pitch_str": "+4Hz",
        "edge_pitch_str": "+4Hz",
        "caesura_pause_ms": 350,
        "pivot_pause_ms": 220,
        "misra_pause_ms": 600,
        "sher_pause_ms": 2400,
        "qataa_anticipation_ms": 650,
        "nazm_stanza_ms": 2000,
        "repeat_pause_ms": 450,
        "acoustic_profile": "studio_kavya",
        "post_gain_offset_db": 0.0,
        "recommended_bucket": None,
        "allow_repeat_by_default": False,
    },
    "shab_e_mehfil": {
        "id": "shab_e_mehfil",
        "label": "Shab-e-Mehfil",
        "subtitle": "Intimate Late-Night",
        "description": "Softer, slower (0.87x, +3Hz), slightly longer reflective pauses (700ms / 2600ms), warmer intimate reverb—ideal for Raat Ke Alfaaz.",
        "base_speed": 0.87,
        "base_rate_pct": -13,
        "ula_rate_pct": -12,
        "sani_open_rate_pct": -14,
        "sani_tail_rate_pct": -18,
        "base_pitch_hz": 3,
        "ula_pitch_hz": 3,
        "sani_open_pitch_str": "+3Hz",
        "sani_tail_pitch_str": "+2.5Hz",
        "sani_open_pitch_hz": 3,
        "sani_tail_pitch_hz": 2,
        "ssml_pitch_str": "+3Hz",
        "edge_pitch_str": "+3Hz",
        "caesura_pause_ms": 380,
        "pivot_pause_ms": 260,
        "misra_pause_ms": 700,
        "sher_pause_ms": 2600,
        "qataa_anticipation_ms": 700,
        "nazm_stanza_ms": 2200,
        "repeat_pause_ms": 450,
        "acoustic_profile": "studio_kavya_melancholy",
        "post_gain_offset_db": -0.8,
        "recommended_bucket": "raat_ke_alfaaz",
        "allow_repeat_by_default": False,
    },
    "kavi_sammelan": {
        "id": "kavi_sammelan",
        "label": "Kavi Sammelan",
        "subtitle": "Stage Presence",
        "description": "Crisp articulation, slightly brighter projection (0.93x, +4.5Hz), optional Repeat Key Misra toggle—ideal for Hausla & Word Challenges.",
        "base_speed": 0.93,
        "base_rate_pct": -7,
        "ula_rate_pct": -6,
        "sani_open_rate_pct": -8,
        "sani_tail_rate_pct": -13,
        "base_pitch_hz": 5,
        "ula_pitch_hz": 5,
        "sani_open_pitch_str": "+4Hz",
        "sani_tail_pitch_str": "+3Hz",
        "sani_open_pitch_hz": 4,
        "sani_tail_pitch_hz": 3,
        "ssml_pitch_str": "+4.5Hz",
        "edge_pitch_str": "+5Hz",
        "caesura_pause_ms": 320,
        "pivot_pause_ms": 200,
        "misra_pause_ms": 580,
        "sher_pause_ms": 2350,
        "qataa_anticipation_ms": 650,
        "nazm_stanza_ms": 1900,
        "repeat_pause_ms": 450,
        "acoustic_profile": "studio_kavya",
        "post_gain_offset_db": 0.4,
        "recommended_bucket": "hausla",
        "allow_repeat_by_default": False,
    },
}

_STYLE_ALIASES = {
    "": "taht_ul_lafz",
    "default": "taht_ul_lafz",
    "classic": "taht_ul_lafz",
    "classic_mehfil": "taht_ul_lafz",
    "taht_ul_lafz": "taht_ul_lafz",
    "taht-ul-lafz": "taht_ul_lafz",
    "taht": "taht_ul_lafz",
    "shab_e_mehfil": "shab_e_mehfil",
    "shab-e-mehfil": "shab_e_mehfil",
    "late_night_mehfil": "shab_e_mehfil",
    "dard_tanhai": "shab_e_mehfil",
    "dark_melancholy": "shab_e_mehfil",
    "sargoshi": "shab_e_mehfil",
    "intimate": "shab_e_mehfil",
    "kavi_sammelan": "kavi_sammelan",
    "kavi-sammelan": "kavi_sammelan",
    "mushaira_stage": "kavi_sammelan",
    "mushaira_resonant": "kavi_sammelan",
    "stage": "kavi_sammelan",
}


def resolve_kavya_recitation_style(style_key: Optional[str]) -> str:
    raw = str(style_key or "").strip().lower().replace(" ", "_")
    return _STYLE_ALIASES.get(raw, "taht_ul_lafz")


def get_kavya_recitation_style_preset(style_key: Optional[str]) -> Dict[str, Any]:
    resolved = resolve_kavya_recitation_style(style_key)
    return dict(KAVYA_RECITATION_STYLES[resolved])


def build_kavya_director_system_prompt(
    *,
    style_key: Optional[str] = "taht_ul_lafz",
    mehfil_emphasis: bool = False,
    poem_form: str = "ghazal",
    emotion_key: str = "neutral",
) -> str:
    """
    Constructs the complete server-side Taht-ul-Lafz Recitation Director system & style prompt
    for Gemini-TTS, Azure SSML directors, or expressive LLM recitation planners.
    """
    preset = get_kavya_recitation_style_preset(style_key)
    rules_block = "\n".join(KAVYA_CRAFT_RULES.values())
    repeat_state = (
        "ACTIVE (ON): Insert ONE soft 450ms-spaced repeat of the most poignant opening "
        "misra or half-line, delivered slightly softer and slower before its punchline resolution."
        if mehfil_emphasis
        else "OFF: Deliver each couplet cleanly once without repeating lines."
    )
    return (
        f"{KAVYA_PERSONA_ARCHETYPE}\n\n"
        f"Active Delivery Preset: {preset['label']} ({preset['subtitle']})\n"
        f"- Target Vocal Baseline: Lyric Soprano {preset['base_speed']:.2f}x rate, "
        f"{preset['ssml_pitch_str']} pitch, {preset['misra_pause_ms']}ms misra break, "
        f"{preset['sher_pause_ms']}ms sher thehrav.\n"
        f"- Detected Poetic Form: {poem_form} | Emotional Bhav: {emotion_key}\n"
        f"- Mehfil Emphasis Repeat Mode: {repeat_state}\n\n"
        f"Core Recitation Craft Rules:\n{rules_block}\n\n"
        "Pronunciation Guardrail:\n"
        "- Speak strictly through nuqta-accurate NFC Devanagari (hi-IN Soprano), honoring Qaf (क़), "
        "Khe (ख़), Ghain (ग़), Ze (ज़), Fe (फ़), smooth Persian/Urdu izafat linking, and untouched "
        "poetic punctuation (commas, purna viram, ?, ..., —)."
    )
