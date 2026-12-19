"""
Pre-Synthesis Pronunciation Engine for Mehfil Voice Studio.

Provides a deterministic, display-preserving pre-synthesis pronunciation layer
(`apply_pronunciation_rules`) that runs right before any voice agent generates speech
(single-word audition, sample preview, or full recitation) without ever mutating
the visible poem text, saved scripts, subtitles, or Reel/Card visuals.

Resolution priority (longest-first, Unicode-safe whole-word/phrase matching):
  1. Matching perVoiceOverrides[voice_id] from user's learned lexicon
  2. Matching global spokenHindi from user's learned lexicon
  3. Built-in curated Hindi/Urdu poetic pronunciation rules (nuqta + smooth izafat)
"""

from __future__ import annotations

import re
import unicodedata
from html import escape as xml_escape
from typing import Any, Dict, List, Optional, Sequence, Tuple

# Unicode-safe word-character class matching Devanagari (letters + combining matras/nuqta/halant/anusvara/chandrabindu),
# Urdu/Arabic letters & diacritics (excluding Urdu punctuation ،؛؟۔), ZWJ/ZWNJ, and Latin/digits.
_WORD_CHAR_CLASS = (
    r"\u0900-\u0963\u0966-\u097F"
    r"\u0610-\u061A\u0620-\u065F\u066E-\u06D3\u06D5-\u06FF\u0750-\u077F\u08A0-\u08FF"
    r"\u200C\u200DA-Za-z0-9"
)
_BOUNDARY_LEFT = rf"(?<![{_WORD_CHAR_CLASS}])"
_BOUNDARY_RIGHT = rf"(?![{_WORD_CHAR_CLASS}])"

# Built-in curated Hindi/Urdu poetic rules (Priority 3: nuqta + smooth izafat linking).
# Only applied when no higher-priority user override exists.
CURATED_POETIC_PRONUNCIATION_RULES: List[Dict[str, str]] = [
    # Izafat smooth linking (removes awkward robotic pause on hyphenated -ए-)
    {"match": "दर्द-ए-दिल", "spokenHindi": "दर्दे दिल", "category": "izafat"},
    {"match": "शब-ए-ग़म", "spokenHindi": "शबे ग़म", "category": "izafat"},
    {"match": "शब-ए-गम", "spokenHindi": "शबे ग़म", "category": "izafat"},
    {"match": "दिल-ए-नादाँ", "spokenHindi": "दिले नादाँ", "category": "izafat"},
    {"match": "दिल-ए-नादान", "spokenHindi": "दिले नादाँ", "category": "izafat"},
    {"match": "हाल-ए-दिल", "spokenHindi": "हाले दिल", "category": "izafat"},
    {"match": "ग़म-ए-दुनिया", "spokenHindi": "ग़मे दुनिया", "category": "izafat"},
    {"match": "गम-ए-दुनिया", "spokenHindi": "ग़मे दुनिया", "category": "izafat"},
    {"match": "सफ़र-ए-ज़िंदगी", "spokenHindi": "सफ़रे ज़िंदगी", "category": "izafat"},
    {"match": "सफर-ए-जिंदगी", "spokenHindi": "सफ़रे ज़िंदगी", "category": "izafat"},
    {"match": "इश्क़-ए-हक़ीक़ी", "spokenHindi": "इश्क़े हक़ीक़ी", "category": "izafat"},
    {"match": "इश्क-ए-हकीकी", "spokenHindi": "इश्क़े हक़ीक़ी", "category": "izafat"},
    {"match": "याद-ए-माज़ी", "spokenHindi": "यादे माज़ी", "category": "izafat"},
    {"match": "याद-ए-माजी", "spokenHindi": "यादे माज़ी", "category": "izafat"},
    {"match": "तह-ए-दिल", "spokenHindi": "तहे दिल", "category": "izafat"},
    {"match": "सुकून-ए-क़ल्ब", "spokenHindi": "सुकूने क़ल्ब", "category": "izafat"},
    {"match": "सुकून-ए-कल्ब", "spokenHindi": "सुकूने क़ल्ब", "category": "izafat"},
    # Core nuqta restoration (non-ambiguous poetic forms)
    {"match": "वक्त", "spokenHindi": "वक़्त", "category": "nuqta"},
    {"match": "खामोशी", "spokenHindi": "ख़ामोशी", "category": "nuqta"},
    {"match": "इंतजार", "spokenHindi": "इंतज़ार", "category": "nuqta"},
    {"match": "जिंदगी", "spokenHindi": "ज़िंदगी", "category": "nuqta"},
    {"match": "गम", "spokenHindi": "ग़म", "category": "nuqta"},
    {"match": "जिक्र", "spokenHindi": "ज़िक्र", "category": "nuqta"},
    {"match": "ख्वाब", "spokenHindi": "ख़्वाब", "category": "nuqta"},
    {"match": "नज्म", "spokenHindi": "नज़्म", "category": "nuqta"},
    {"match": "गजल", "spokenHindi": "ग़ज़ल", "category": "nuqta"},
    {"match": "इश्क", "spokenHindi": "इश्क़", "category": "nuqta"},
    {"match": "लफ्ज", "spokenHindi": "लफ़्ज़", "category": "nuqta"},
    {"match": "महफिल", "spokenHindi": "महफ़िल", "category": "nuqta"},
    {"match": "करीब", "spokenHindi": "क़रीब", "category": "nuqta"},
    {"match": "खुदा", "spokenHindi": "ख़ुदा", "category": "nuqta"},
    {"match": "गुजारिश", "spokenHindi": "गुज़ारिश", "category": "nuqta"},
    {"match": "फकत", "spokenHindi": "फ़क़त", "category": "nuqta"},
    {"match": "आशिक", "spokenHindi": "आशिक़", "category": "nuqta"},
    {"match": "शख्स", "spokenHindi": "शख़्स", "category": "nuqta"},
    {"match": "जख्म", "spokenHindi": "ज़ख़्म", "category": "nuqta"},
    {"match": "जरूरत", "spokenHindi": "ज़रूरत", "category": "nuqta"},
]


def _nfc(text: Any) -> str:
    return unicodedata.normalize("NFC", str(text or "")).strip()


def _is_urdu_voice(voice_id: str) -> bool:
    vid = str(voice_id or "").strip().lower()
    return vid.startswith("ur-") or "urdu" in vid


def _is_devanagari(text: str) -> bool:
    return bool(re.search(r"[\u0900-\u097F]", text or ""))


def _is_urdu_script(text: str) -> bool:
    return bool(re.search(r"[\u0600-\u06FF]", text or ""))


def _is_latin_only(text: str) -> bool:
    return bool(re.search(r"[A-Za-z]", text or "")) and not _is_devanagari(text) and not _is_urdu_script(text)


def _extract_keys_from_entry(entry: Dict[str, Any]) -> List[str]:
    """Collects all whole-word display keys an entry should match."""
    keys: List[str] = []
    for field in ("hindi", "writtenHindi", "urdu", "hinglish", "word", "match"):
        val = _nfc(entry.get(field, ""))
        if val and val not in keys:
            keys.append(val)
    aliases = entry.get("aliases")
    if isinstance(aliases, list):
        for a in aliases:
            val = _nfc(a)
            if val and val not in keys:
                keys.append(val)
    return keys


def _build_rule_table(
    voice_id: str,
    lexicon_entries: Optional[Sequence[Dict[str, Any]]] = None,
    include_curated_defaults: bool = True,
) -> List[Tuple[str, str, str, int]]:
    """
    Returns sorted rules as tuples: (match_key, spoken_form, source_tag, priority_rank).
    Priority:
      1 = perVoiceOverrides[voice_id]
      2 = global spokenHindi from user's learned lexicon
      3 = built-in curated Hindi/Urdu poetic rules (nuqta + smooth izafat)
    Longest match_key wins on equal or higher priority; explicit user rules override curated rules.
    """
    vid = str(voice_id or "").strip()
    urdu_voice = _is_urdu_voice(vid)

    # Map normalized match_key (lowercased for Latin) -> (orig_key, spoken, source, priority)
    best_by_key: Dict[str, Tuple[str, str, str, int]] = {}

    def register(key: str, spoken: str, source: str, priority: int) -> None:
        k = _nfc(key)
        sp = _nfc(spoken)
        if not k or not sp:
            return
        lookup = k.lower() if _is_latin_only(k) else k
        prev = best_by_key.get(lookup)
        if prev is None or priority < prev[3]:
            best_by_key[lookup] = (k, sp, source, priority)

    # 1 & 2: User lexicon entries
    if lexicon_entries:
        for raw_entry in lexicon_entries:
            if not isinstance(raw_entry, dict):
                continue
            keys = _extract_keys_from_entry(raw_entry)
            if not keys:
                continue

            per_voice = raw_entry.get("perVoiceOverrides")
            voice_override = ""
            if isinstance(per_voice, dict) and vid:
                voice_override = _nfc(per_voice.get(vid, ""))

            global_spoken = _nfc(raw_entry.get("spokenHindi") or raw_entry.get("pronunciation") or "")
            is_user_taught = bool(
                voice_override
                or raw_entry.get("pronunciationTaught")
                or raw_entry.get("learned")
                or (global_spoken and global_spoken != _nfc(raw_entry.get("hindi", "")))
            )

            if voice_override:
                for k in keys:
                    register(k, voice_override, "per_voice_override", 1)
            elif global_spoken and is_user_taught:
                for k in keys:
                    # Do not force Devanagari global override onto Urdu script for Urdu voices
                    # unless the user explicitly taught an Urdu-key rule or per-voice override.
                    if urdu_voice and _is_urdu_script(k) and _is_devanagari(global_spoken) and not raw_entry.get("pronunciationTaught"):
                        continue
                    register(k, global_spoken, "learned_global", 2)

    # 3: Built-in curated Hindi/Urdu poetic rules (nuqta + izafat)
    if include_curated_defaults and not urdu_voice:
        for rule in CURATED_POETIC_PRONUNCIATION_RULES:
            register(rule["match"], rule["spokenHindi"], f"curated_{rule['category']}", 3)

    # Sort longest match key first so compound phrases ("दर्द-ए-दिल") always beat single words ("दिल")
    rules = list(best_by_key.values())
    rules.sort(key=lambda item: (-len(item[0]), item[3]))
    return rules


def apply_pronunciation_rules(
    display_text: str,
    voice_id: str = "",
    lexicon_entries: Optional[Sequence[Dict[str, Any]]] = None,
    *,
    provider: str = "plain",
    include_curated_defaults: bool = True,
) -> Dict[str, Any]:
    """
    Applies pre-synthesis pronunciation overrides cleanly without mutating display_text.

    Args:
        display_text: Visible poem text shown in editor / Reel / subtitles.
        voice_id: Target voice agent ID (used to resolve perVoiceOverrides[voice_id]).
        lexicon_entries: User's persistent lexicon entries ({ hinglish, hindi, urdu, spokenHindi, perVoiceOverrides }).
        provider: "plain" (clean phonetic Devanagari for edge-tts/local/neural engines) or
                  "ssml" (XML-escaped `<sub alias="SPOKEN">DISPLAY</sub>` for raw Azure SSML).
        include_curated_defaults: Whether to apply Priority 3 built-in poetic nuqta + izafat defaults.

    Returns:
        {
          "display_text": original unchanged display text,
          "spoken_text": pre-processed clean phonetic text ready for synthesis,
          "ssml_text": SSML-escaped text with `<sub alias="...">` tags for SSML-capable engines,
          "applied_rules": [{ "display": ..., "spoken": ..., "source": ... }]
        }
    """
    original = str(display_text or "")
    if not original.strip():
        return {
            "display_text": original,
            "spoken_text": original,
            "ssml_text": xml_escape(original),
            "applied_rules": [],
        }

    normalized = unicodedata.normalize("NFC", original)
    rules = _build_rule_table(
        voice_id=voice_id,
        lexicon_entries=lexicon_entries,
        include_curated_defaults=include_curated_defaults,
    )
    if not rules:
        return {
            "display_text": original,
            "spoken_text": normalized,
            "ssml_text": xml_escape(normalized),
            "applied_rules": [],
        }

    # Build a single-pass longest-first regex so replacements never cascade into each other
    # and partial substrings inside longer words are never corrupted.
    pattern_parts: List[str] = []
    exact_map: Dict[str, Tuple[str, str]] = {}
    lower_map: Dict[str, Tuple[str, str]] = {}

    for match_key, spoken_form, source_tag, _prio in rules:
        if _is_latin_only(match_key):
            lower_map[match_key.lower()] = (spoken_form, source_tag)
            pattern_parts.append(f"(?i:{re.escape(match_key)})")
        else:
            exact_map[match_key] = (spoken_form, source_tag)
            pattern_parts.append(re.escape(match_key))

    combined_re = re.compile(rf"{_BOUNDARY_LEFT}(?:{'|'.join(pattern_parts)}){_BOUNDARY_RIGHT}")

    applied: List[Dict[str, str]] = []
    seen_applied = set()

    plain_chunks: List[str] = []
    ssml_chunks: List[str] = []
    last_idx = 0

    for m in combined_re.finditer(normalized):
        start, end = m.span()
        matched_display = m.group(0)
        plain_chunks.append(normalized[last_idx:start])
        ssml_chunks.append(xml_escape(normalized[last_idx:start]))

        hit = exact_map.get(matched_display) or lower_map.get(matched_display.lower())
        if hit and hit[0] != matched_display:
            spoken_form, source_tag = hit
            plain_chunks.append(spoken_form)
            ssml_chunks.append(
                f'<sub alias="{xml_escape(spoken_form, quote=True)}">{xml_escape(matched_display)}</sub>'
            )
            dedupe_key = (matched_display, spoken_form, source_tag)
            if dedupe_key not in seen_applied:
                seen_applied.add(dedupe_key)
                applied.append({
                    "display": matched_display,
                    "spoken": spoken_form,
                    "source": source_tag,
                })
        else:
            plain_chunks.append(matched_display)
            ssml_chunks.append(xml_escape(matched_display))
        last_idx = end

    plain_chunks.append(normalized[last_idx:])
    ssml_chunks.append(xml_escape(normalized[last_idx:]))

    spoken_text = "".join(plain_chunks)
    ssml_text = "".join(ssml_chunks)

    return {
        "display_text": original,
        "spoken_text": ssml_text if provider == "ssml" else spoken_text,
        "plain_text": spoken_text,
        "ssml_text": ssml_text,
        "applied_rules": applied,
    }
