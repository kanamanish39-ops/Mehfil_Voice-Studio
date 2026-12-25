"""
Pre-Synthesis 3-Mode Pronunciation Engine for Mehfil Voice Studio.

Deterministic, display-preserving pre-TTS pronunciation layer that runs right
before any voice agent generates speech (single-word audition, calibration test,
sample preview, or full recitation) without ever mutating visible poem text,
subtitles, or Reel/Card visuals.

Supported Per-Word TTS Modes:
  - "nuqta" (Mode A, Default): Nuqta-accurate Devanagari (`ज़माना`, `लफ़्ज़`, `सुकून`).
  - "syllable_break" (Mode B): Explicit syllable break (`ज़-माना`, `हम-सफ़र`, `मह-फ़िल`).
  - "ipa" (Mode C): XML-escaped SSML `<phoneme alphabet="ipa" ph="...">...</phoneme>`
    for SSML-capable engines, automatically falling back cleanly to Mode A/B in
    `plain_text` so non-SSML engines never read raw XML tags aloud.
  - "soft_breath": Adds gentle breath cue (`,` in plain text, `<break time="160ms"/>`
    in SSML) when `softBreathAfter` is set (e.g., `बेपनाह`, `निगाह`, `तबाह`) and the
    word is not already followed by punctuation.

Resolution Priority (longest-first Unicode whole-word matching):
  1. Matching perVoiceOverrides[voice_id] / perVoiceModes[voice_id] from user's learned lexicon
  2. Matching global spokenHindi / pronunciationMode from user's learned lexicon
  3. Built-in POETIC_PRONUNCIATION_SEED (nuqta, vowel/ending traps, IPA, soft breath) + smooth izafat
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import unicodedata
from html import escape as xml_escape
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.poetic_pronunciation_seed import (
    POETIC_PRONUNCIATION_SEED,
    build_raw_baseline_text,
    find_seed_entry,
)
from backend.hindustani_vocab_normalizer import normalize_numbers_and_symbols

MEHFIL_PACK_FILE = Path(__file__).resolve().parent.parent / "data" / "mehfil_edge_lexicon.json"
_PACK_LOCK = threading.Lock()
_PACK_CACHE_ENTRIES: Optional[Tuple[Dict[str, Any], ...]] = None
_PACK_CACHE_SHA20: str = "none"
_PACK_CACHE_SIG: Optional[Tuple[int, int]] = None

_COMPILED_EXPLICIT_LOCK = threading.Lock()
_COMPILED_EXPLICIT_CACHE: Dict[Tuple[Any, ...], Tuple[re.Pattern, Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]] = {}


def load_mehfil_edge_lexicon(*, force_reload: bool = False) -> Tuple[Tuple[Dict[str, Any], ...], str]:
    """
    Lazy-loads `data/mehfil_edge_lexicon.json` on first synthesis/lookup (never on module import)
    and caches the immutable tuple + SHA-256 prefix across requests.
    """
    global _PACK_CACHE_ENTRIES, _PACK_CACHE_SHA20, _PACK_CACHE_SIG
    try:
        st = MEHFIL_PACK_FILE.stat()
        sig: Optional[Tuple[int, int]] = (int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        sig = None

    with _PACK_LOCK:
        if not force_reload and _PACK_CACHE_ENTRIES is not None and _PACK_CACHE_SIG == sig:
            return _PACK_CACHE_ENTRIES, _PACK_CACHE_SHA20

        if sig is None or not MEHFIL_PACK_FILE.is_file():
            _PACK_CACHE_ENTRIES = ()
            _PACK_CACHE_SHA20 = "none"
            _PACK_CACHE_SIG = None
            return _PACK_CACHE_ENTRIES, _PACK_CACHE_SHA20

        raw_bytes = MEHFIL_PACK_FILE.read_bytes()
        sha20 = hashlib.sha256(raw_bytes).hexdigest()[:20]
        parsed = json.loads(raw_bytes.decode("utf-8"))
        raw_items = parsed.get("entries") if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
        norm_items: List[Dict[str, Any]] = []
        for item in raw_items or []:
            if not isinstance(item, dict):
                continue
            lang = str(item.get("lang") or "").strip().lower()
            word = normalize_indic_nfc(item.get("word") or "")
            if not word or lang not in ("hi", "ur", "hinglish", "en"):
                continue
            norm_items.append({
                "word": word,
                "lang": lang,
                "spoken_hi": normalize_indic_nfc(item.get("spoken_hi") or ""),
                "spoken_ur": _nfc(item.get("spoken_ur") or ""),
                "spoken_en": _nfc(item.get("spoken_en") or ""),
                "ipa": _nfc(item.get("ipa") or ""),
                "category": str(item.get("category") or "").strip(),
            })
        _PACK_CACHE_ENTRIES = tuple(norm_items)
        _PACK_CACHE_SHA20 = sha20
        _PACK_CACHE_SIG = sig
        return _PACK_CACHE_ENTRIES, _PACK_CACHE_SHA20


def get_mehfil_pack_count() -> int:
    entries, _ = load_mehfil_edge_lexicon()
    return len(entries)


def get_mehfil_pack_sha20() -> str:
    _, sha20 = load_mehfil_edge_lexicon()
    return sha20


def invalidate_explicit_matcher_cache() -> None:
    """Clears the compiled single-pass override matcher cache across store/auto-learned mutations."""
    with _COMPILED_EXPLICIT_LOCK:
        _COMPILED_EXPLICIT_CACHE.clear()

# Unicode-safe whole-word character class: Devanagari letters + combining marks,
# Urdu/Arabic letters & diacritics (explicitly EXCLUDING । ॥ ॰ ، ؛ ؟ ۔),
# ZWJ/ZWNJ, Latin/digits/underscore.
INDIC_WORD_CHAR_CLASS = (
    r"\u0900-\u0963\u0966-\u096F\u0971-\u097F"
    r"\u0610-\u061A\u0620-\u065F\u066E-\u06D3\u06D5-\u06DC\u06DF-\u06E8\u06EA-\u06FC"
    r"\u0750-\u077F\u08A0-\u08FF\u200C\u200DA-Za-z0-9_"
)
_WORD_CHAR_CLASS = INDIC_WORD_CHAR_CLASS
_BOUNDARY_LEFT = rf"(?<![{_WORD_CHAR_CLASS}])"
_BOUNDARY_RIGHT = rf"(?![{_WORD_CHAR_CLASS}])"
_TRAILING_PUNCT_RE = re.compile(r"^\s*[।॥,.?!;:—–\-،؛۔؟]")
_PERSO_ARABIC_NUQTA_RE = re.compile(r"([\u0915\u0916\u0917\u091C\u092B])\u093C")
_UNICODE_DASHES_RE = re.compile(r"[\u2010\u2011\u2012\u2013\u2014\u2015\u2212]")
_DASH_ALT_CLASS = r"[-\u2010\u2011\u2012\u2013\u2014\u2015\u2212]"


def normalize_dashes_for_matching(text: Any) -> str:
    """Folds typographic dashes/hyphens (–, —, ‑, −) to ASCII '-' for reliable compound matching."""
    return _UNICODE_DASHES_RE.sub("-", str(text or ""))


def _escape_key_pattern(mk: str) -> str:
    norm_mk = normalize_dashes_for_matching(mk)
    return "".join(_DASH_ALT_CLASS if ch == "-" else re.escape(ch) for ch in norm_mk)

_PRECOMPOSED_NUQTA_TRANS = str.maketrans({
    "\u0958": "\u0915\u093c",  # क़
    "\u0959": "\u0916\u093c",  # ख़
    "\u095a": "\u0917\u093c",  # ग़
    "\u095b": "\u091c\u093c",  # ज़
    "\u095c": "\u0921\u093c",  # ड़
    "\u095d": "\u0922\u093c",  # ढ़
    "\u095e": "\u092b\u093c",  # फ़
    "\u095f": "\u092f\u093c",  # य़
})

# Curated smooth izafat linking defaults (Priority 3 alongside POETIC_PRONUNCIATION_SEED)
CURATED_IZAFAT_RULES: List[Dict[str, str]] = [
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
]

VALID_MODES = {"nuqta", "syllable_break", "ipa", "soft_breath"}

# Words whose bare un-nuqta form is a distinct common Hindi word ("decorate", "rule/secret", "food", etc.).
# NEVER auto-nuqta them or auto-generate bare lookup aliases from Owner/Seed nuqta words.
PROTECTED_NUQTA_HOMOGRAPHS: frozenset[str] = frozenset({
    "सजा",
    "सजाएं",
    "सजाएँ",
    "सजाना",
    "सजाया",
    "सजाई",
    "सजाए",
    "सजाते",
    "सजाती",
    "सजाकर",
    "सजावट",
    "राज",
    "खाना",
    "खाने",
    "जंग",
    "फन",
    "जरा",
    "गज",
    "तेज",
    "जमा",
})


def normalize_indic_nfc(text: Any) -> str:
    """
    Canonicalizes text to Unicode NFC and decomposes legacy Devanagari precomposed
    nuqta codepoints (U+0958..U+095F -> base + U+093C), collapsing double nuqtas.
    """
    raw = str(text or "")
    if not raw:
        return ""
    s = unicodedata.normalize("NFC", raw).translate(_PRECOMPOSED_NUQTA_TRANS)
    return re.sub(r"\u093c+", "\u093c", s)


def _nfc(text: Any) -> str:
    return normalize_indic_nfc(text).strip()


def normalize_poem_overrides(poem_overrides: Any) -> List[Dict[str, Any]]:
    """
    Normalizes per-poem ('This Poem Only') overrides supplied as either a dict
    (`{word: spoken_or_obj}`) or a list of override dicts into uniform entries.
    """
    if not poem_overrides:
        return []
    out: List[Dict[str, Any]] = []
    if isinstance(poem_overrides, dict):
        for raw_w, val in poem_overrides.items():
            w = _nfc(raw_w)
            if not w:
                continue
            if isinstance(val, dict):
                entry = dict(val)
                entry.setdefault("word", w)
                out.append(entry)
            else:
                sp = _nfc(val)
                if sp:
                    out.append({"word": w, "spoken": sp})
    elif isinstance(poem_overrides, (list, tuple)):
        for item in poem_overrides:
            if isinstance(item, dict):
                w = _nfc(
                    item.get("word")
                    or item.get("display_word")
                    or item.get("hindi")
                    or item.get("urdu")
                    or item.get("hinglish")
                    or ""
                )
                if w:
                    entry = dict(item)
                    entry.setdefault("word", w)
                    out.append(entry)
    return out


def _is_urdu_voice(voice_id: str) -> bool:
    vid = str(voice_id or "").strip().lower()
    return vid.startswith("ur-") or "urdu" in vid or any(k in vid for k in ("kabir", "salman", "gul", "uzma"))


def resolve_engine_group(voice_id: str = "", voice_meta: Optional[Dict[str, Any]] = None) -> str:
    """Maps any Mehfil voice ID or metadata to its isolated phonetic/emotion engine group."""
    vid = str(voice_id or "").strip().lower()
    meta = voice_meta if isinstance(voice_meta, dict) else {}
    eng = str(meta.get("engine") or "").strip().lower()
    loc = str(meta.get("locale") or "").strip().lower()
    is_cloud_fb = bool(meta.get("is_cloud_fallback"))

    if meta.get("use_xtts") or meta.get("is_cloned") or eng in ("xtts-v2-clone", "cloud_clone", "local_indicf5", "local_chatterbox", "elevenlabs", "cartesia", "remote_gpu"):
        return "local-clone"
    if eng in ("local_veena", "local_svara") or (
        not is_cloud_fb and eng != "edge_tts" and (vid.startswith(("veena-", "svara-")) or vid in ("kavya", "agastya", "maitri", "vinaya"))
    ):
        return "local-veena"
    if vid.startswith(("custom_", "clone_")) or "arjun" in vid:
        return "local-clone"
    if loc.startswith("ur-") or (not is_cloud_fb and (vid.startswith("ur-") or "urdu" in vid or any(k in vid for k in ("kabir", "salman", "gul", "uzma")))):
        return "ur-PK"
    if loc.startswith("en-") or (not is_cloud_fb and (vid.startswith("en-") or any(k in vid for k in ("aarav", "ananya", "neerja", "prabhat")))):
        return "en-IN"
    return "hi-IN"


def _is_devanagari(text: str) -> bool:
    return bool(re.search(r"[\u0900-\u097F]", text or ""))


def _is_urdu_script(text: str) -> bool:
    return bool(re.search(r"[\u0600-\u06FF]", text or ""))


def _is_latin_only(text: str) -> bool:
    return bool(re.search(r"[A-Za-z]", text or "")) and not _is_devanagari(text) and not _is_urdu_script(text)


def _auto_syllable_break(word: str) -> str:
    """Generates a gentle hyphen syllable break if a custom word has no explicit fallback."""
    w = _nfc(word)
    if not w or "-" in w or " " in w or len(w) < 4:
        return w
    mid = max(2, len(w) // 2)
    # Avoid splitting right before a Devanagari combining matra/halant/nuqta/bindu
    while mid < len(w) and "\u0901" <= w[mid] <= "\u0963" and not ("\u0904" <= w[mid] <= "\u0939"):
        mid += 1
    if mid >= len(w):
        return w
    return f"{w[:mid]}-{w[mid:]}"


def _extract_keys_from_entry(entry: Dict[str, Any]) -> List[str]:
    keys: List[str] = []
    for field in (
        "display_word",
        "hindi",
        "displayHindi",
        "writtenHindi",
        "urdu",
        "hinglish",
        "word",
        "match",
    ):
        val = _nfc(entry.get(field, ""))
        if val and val not in keys:
            keys.append(val)
    for list_field in ("aliases", "wrongHindi", "hinglishVariants"):
        vals = entry.get(list_field)
        if isinstance(vals, list):
            for a in vals:
                val = _nfc(a)
                if val and val not in keys:
                    keys.append(val)
    return keys


def _build_rule_table(
    voice_id: str,
    lexicon_entries: Optional[Sequence[Dict[str, Any]]] = None,
    include_curated_defaults: bool = True,
    forced_mode: Optional[str] = None,
    voice_meta: Optional[Dict[str, Any]] = None,
    poem_overrides: Optional[Any] = None,
    include_mehfil_pack: bool = True,
) -> List[Dict[str, Any]]:
    vid = str(voice_id or "").strip()
    meta_loc = str((voice_meta or {}).get("locale") or "").strip().lower()
    urdu_voice = meta_loc.startswith("ur-") or _is_urdu_voice(vid)
    engine_group = resolve_engine_group(vid, voice_meta=voice_meta)
    # Cloud fallback & custom voices route cleanly via their resolved script locale
    if engine_group in ("local-veena", "local-clone") and (
        meta_loc.startswith("ur-") or meta_loc.startswith("en-in") or meta_loc.startswith("hi-")
    ):
        if meta_loc.startswith("ur-"):
            engine_group = "ur-PK"
        elif meta_loc.startswith("en-in"):
            engine_group = "en-IN"
        else:
            engine_group = "hi-IN"
    norm_forced_mode = forced_mode if forced_mode in VALID_MODES else None

    best_by_key: Dict[str, Dict[str, Any]] = {}

    def _register_core(
        key: str,
        spoken: str,
        source: str,
        priority: float,
        *,
        mode: str = "nuqta",
        syllable_fallback: str = "",
        ipa: str = "",
        soft_breath_after: bool = False,
        lock_exact: bool = False,
        is_blank_spoken: bool = False,
    ) -> None:
        k = normalize_dashes_for_matching(_nfc(key))
        sp = _nfc(spoken)
        clean_ipa_val = _nfc(ipa)
        blank_sp = bool(is_blank_spoken) or (not sp)
        if not k or (blank_sp and not clean_ipa_val):
            return
        lookup = k.lower() if _is_latin_only(k) else k
        prev = best_by_key.get(lookup)
        if prev is None or priority < prev["priority"]:
            best_by_key[lookup] = {
                "key": k,
                "spoken": sp,
                "source": source,
                "priority": priority,
                "mode": norm_forced_mode or (mode if mode in VALID_MODES else "nuqta"),
                "syllable_fallback": _nfc(syllable_fallback),
                "ipa": clean_ipa_val,
                "soft_breath_after": bool(soft_breath_after) or (norm_forced_mode == "soft_breath") or (mode == "soft_breath"),
                "lock_exact": bool(lock_exact),
                "is_blank_spoken": blank_sp,
            }

    def register(
        key: str,
        spoken: str,
        source: str,
        priority: float,
        *,
        mode: str = "nuqta",
        syllable_fallback: str = "",
        ipa: str = "",
        soft_breath_after: bool = False,
        lock_exact: bool = False,
        is_blank_spoken: bool = False,
    ) -> None:
        _register_core(
            key,
            spoken,
            source,
            priority,
            mode=mode,
            syllable_fallback=syllable_fallback,
            ipa=ipa,
            soft_breath_after=soft_breath_after,
            lock_exact=lock_exact,
            is_blank_spoken=is_blank_spoken,
        )
        k_nfc = _nfc(key)
        sp_nfc = _nfc(spoken)
        is_owner_or_poem = (
            source == "poem_override"
            or source.startswith("owner_store")
            or source in ("per_voice_override", "learned_global")
            or source.startswith("user_engine_")
        )
        if k_nfc and sp_nfc and not is_blank_spoken and _is_devanagari(k_nfc) and is_owner_or_poem:
            alias_k = _PERSO_ARABIC_NUQTA_RE.sub(r"\1", k_nfc)
            if alias_k and alias_k != k_nfc and alias_k not in PROTECTED_NUQTA_HOMOGRAPHS:
                _register_core(
                    alias_k,
                    sp_nfc,
                    source,
                    float(priority) + 0.25,
                    mode=mode,
                    syllable_fallback=syllable_fallback,
                    ipa=ipa,
                    soft_breath_after=soft_breath_after,
                    lock_exact=lock_exact,
                    is_blank_spoken=False,
                )

    # 0: Session / request-scoped "This Poem Only" overrides (strict highest precedence)
    for po in normalize_poem_overrides(poem_overrides):
        po_word = _nfc(po.get("word") or "")
        if not po_word:
            continue
        po_lock_exact = bool(po.get("lock_exact", False))
        po_ipa = _nfc(po.get("ipa") or "")
        if urdu_voice:
            po_spoken = _nfc(po.get("spoken_ur") or po.get("respelling") or po.get("spoken") or po.get("spokenHindi") or "")
            if not po_spoken or _is_devanagari(po_spoken):
                continue
        elif engine_group == "en-IN":
            po_spoken = _nfc(po.get("spoken_en") or po.get("respelling") or po.get("spoken") or po.get("hinglish") or "")
            if (not po_spoken and not po_ipa) or _is_devanagari(po_spoken) or _is_urdu_script(po_spoken):
                continue
        else:
            po_spoken = _nfc(po.get("spoken_hi") or po.get("respelling") or po.get("spoken") or po.get("spokenHindi") or "")
            if not po_spoken and not po_ipa:
                continue
        po_keys = [po_word]
        for alt_k in (po.get("display_word"), po.get("hindi"), po.get("urdu"), po.get("hinglish")):
            ak = _nfc(alt_k)
            if ak and ak not in po_keys:
                po_keys.append(ak)
        for pk in po_keys:
            register(
                pk,
                po_spoken,
                "poem_override",
                0.0,
                mode="ipa" if (po_ipa and forced_mode == "ipa") else "nuqta",
                ipa=po_ipa if not urdu_voice else "",
                lock_exact=po_lock_exact,
                is_blank_spoken=not bool(po_spoken),
            )

    # 1 & 2: User lexicon entries (higher than built-in seed defaults)
    if lexicon_entries:
        for raw_entry in lexicon_entries:
            if not isinstance(raw_entry, dict):
                continue
            keys = _extract_keys_from_entry(raw_entry)
            if not keys:
                continue

            seed_ref = find_seed_entry(raw_entry.get("hindi") or raw_entry.get("hinglish") or keys[0])
            per_voice = raw_entry.get("perVoiceOverrides")
            voice_override = _nfc(per_voice.get(vid, "")) if (isinstance(per_voice, dict) and vid) else ""
            per_voice_modes = raw_entry.get("perVoiceModes")
            voice_mode = _nfc(per_voice_modes.get(vid, "")) if (isinstance(per_voice_modes, dict) and vid) else ""

            per_engine = raw_entry.get("perEngineOverrides")
            engine_override = ""
            eg_key = "hi-IN" if engine_group in ("local-veena", "local-clone") and not urdu_voice else ("ur-PK" if urdu_voice else engine_group)
            if isinstance(per_engine, dict):
                engine_override = _nfc(per_engine.get(engine_group) or per_engine.get(eg_key) or "")
            if not engine_override:
                if eg_key == "ur-PK":
                    engine_override = _nfc(raw_entry.get("spoken_ur") or raw_entry.get("urdu") or "")
                elif eg_key == "en-IN":
                    engine_override = _nfc(raw_entry.get("spoken_en") or raw_entry.get("hinglish") or "")
                else:
                    engine_override = _nfc(raw_entry.get("spoken_hi") or "")

            if engine_override:
                # Strict script isolation: zero Devanagari/Latin bleeding across engine groups
                if eg_key == "ur-PK" and (_is_devanagari(engine_override) or not _is_urdu_script(engine_override)):
                    cand_ur = _nfc(raw_entry.get("spoken_ur") or raw_entry.get("urdu") or "")
                    engine_override = cand_ur if _is_urdu_script(cand_ur) else ""
                elif eg_key == "en-IN" and (_is_devanagari(engine_override) or _is_urdu_script(engine_override)):
                    cand_en = _nfc(raw_entry.get("spoken_en") or raw_entry.get("hinglish") or "")
                    engine_override = cand_en if _is_latin_only(cand_en) else ""

            global_mode = _nfc(raw_entry.get("pronunciationMode") or raw_entry.get("mode") or "")
            eff_mode = voice_mode or global_mode or "nuqta"
            if eff_mode not in VALID_MODES:
                eff_mode = "nuqta"

            global_spoken = _nfc(raw_entry.get("spokenHindi") or raw_entry.get("pronunciation") or "")
            syl_fb = _nfc(raw_entry.get("syllableBreakFallback") or (seed_ref or {}).get("syllableBreakFallback") or "")
            ipa_str = _nfc(raw_entry.get("ipa") or (seed_ref or {}).get("ipa") or "")
            soft_breath = bool(
                raw_entry.get("softBreathAfter")
                or eff_mode == "soft_breath"
                or ((seed_ref or {}).get("softBreathAfter") and not raw_entry.get("disableSoftBreath"))
            )

            is_user_taught = bool(
                voice_override
                or voice_mode
                or engine_override
                or raw_entry.get("pronunciationTaught")
                or raw_entry.get("learned")
                or (global_mode and global_mode != "nuqta")
                or (global_spoken and global_spoken != _nfc(raw_entry.get("hindi", "")))
            )

            if voice_override or voice_mode:
                sp = voice_override or engine_override or global_spoken or _nfc(raw_entry.get("hindi", ""))
                for k in keys:
                    register(
                        k,
                        sp,
                        "per_voice_override",
                        1.0,
                        mode=eff_mode,
                        syllable_fallback=syl_fb,
                        ipa=ipa_str,
                        soft_breath_after=soft_breath,
                        lock_exact=bool(raw_entry.get("lock_exact", False)),
                    )
                if eff_mode == "ipa" and ipa_str and sp and sp not in keys:
                    register(
                        sp,
                        sp,
                        "per_voice_override",
                        1.0,
                        mode="ipa",
                        syllable_fallback=syl_fb,
                        ipa=ipa_str,
                        soft_breath_after=soft_breath,
                        lock_exact=bool(raw_entry.get("lock_exact", False)),
                    )
            elif engine_override:
                for k in keys:
                    register(
                        k,
                        engine_override,
                        f"user_engine_{engine_group}",
                        2.0,
                        mode="nuqta" if eff_mode == "ipa" else eff_mode,
                        syllable_fallback=syl_fb,
                        ipa="" if urdu_voice else ipa_str,
                        soft_breath_after=soft_breath,
                        lock_exact=bool(raw_entry.get("lock_exact", False)),
                    )
            elif global_spoken and is_user_taught:
                for k in keys:
                    if urdu_voice and (_is_devanagari(global_spoken) or _is_latin_only(global_spoken)):
                        continue
                    if engine_group == "en-IN" and (_is_devanagari(global_spoken) or _is_urdu_script(global_spoken)):
                        continue
                    register(
                        k,
                        global_spoken,
                        "learned_global",
                        2.0,
                        mode=eff_mode,
                        syllable_fallback=syl_fb,
                        ipa=ipa_str,
                        soft_breath_after=soft_breath,
                        lock_exact=bool(raw_entry.get("lock_exact", False)),
                    )
                if eff_mode == "ipa" and ipa_str and global_spoken not in keys:
                    if not (urdu_voice and _is_devanagari(global_spoken) and not raw_entry.get("pronunciationTaught")):
                        register(
                            global_spoken,
                            global_spoken,
                            "learned_global",
                            2,
                            mode="ipa",
                            syllable_fallback=syl_fb,
                            ipa=ipa_str,
                            soft_breath_after=soft_breath,
                        )

    # 1.5: Persistent owner pronunciation_store (Supabase + R2 global overrides, non-mutating on data/pronunciation_fixes.json)
    try:
        from backend.pronunciation_store import load_store_entries, normalize_store_locale
        store_loc = normalize_store_locale("ur-IN" if urdu_voice else ("en-IN" if engine_group == "en-IN" else "hi-IN"))
        store_bucket = (load_store_entries() or {}).get(store_loc) or {}
        for s_entry in store_bucket.values():
            if not isinstance(s_entry, dict):
                continue
            s_word = _nfc(s_entry.get("word") or "")
            loc_field = "spoken_ur" if urdu_voice else ("spoken_en" if engine_group == "en-IN" else "spoken_hi")
            s_resp = _nfc(s_entry.get(loc_field) or s_entry.get("respelling") or "")
            s_ipa = _nfc(s_entry.get("ipa") or "")
            s_lock_exact = bool(s_entry.get("lock_exact", False))
            if not s_word or (not s_resp and not s_ipa):
                continue
            if s_resp and urdu_voice and _is_devanagari(s_resp):
                continue
            if s_resp and engine_group == "en-IN" and (_is_devanagari(s_resp) or _is_urdu_script(s_resp)):
                continue
            register(
                s_word,
                s_resp,
                f"owner_store_{store_loc}",
                1.5,
                mode="ipa" if (s_ipa and forced_mode == "ipa") else "nuqta",
                ipa=s_ipa,
                lock_exact=s_lock_exact,
                is_blank_spoken=not bool(s_resp),
            )
    except Exception:
        pass

    # 2.25: R2 Auto-Learned 4-Language Lexicon (strictly below Owner Vault, strictly above Base Pack)
    try:
        from backend.pronunciation_store import load_auto_learned_entries
        auto_map = load_auto_learned_entries()
        for a_ent in auto_map.values():
            if not isinstance(a_ent, dict):
                continue
            a_lang = str(a_ent.get("lang") or "").strip().lower()
            a_word = _nfc(a_ent.get("word") or "")
            if not a_word:
                continue
            if urdu_voice:
                if a_lang != "ur":
                    continue
                a_sp = _nfc(a_ent.get("spoken_ur") or "")
            elif engine_group == "en-IN":
                if a_lang not in ("en", "hinglish"):
                    continue
                a_sp = _nfc(a_ent.get("spoken_en") or "")
            else:
                if a_lang != "hi":
                    continue
                a_sp = _nfc(a_ent.get("spoken_hi") or "")
            if not a_sp:
                continue
            register(
                a_word,
                a_sp,
                "auto_learned",
                2.25,
                mode="nuqta",
                lock_exact=False,
                is_blank_spoken=False,
            )
    except Exception:
        pass

    # 2.5: 720+ Verified 4-Language Poem & Story Pack (lazy-loaded once; strictly below Poem/Owner/Auto-Learned)
    if include_mehfil_pack:
        try:
            pack_entries, _ = load_mehfil_edge_lexicon()
            for p_ent in pack_entries:
                p_lang = p_ent["lang"]
                if urdu_voice:
                    if p_lang != "ur":
                        continue
                    p_sp = p_ent["spoken_ur"]
                elif engine_group == "en-IN":
                    if p_lang not in ("en", "hinglish"):
                        continue
                    p_sp = p_ent["spoken_en"]
                else:
                    if p_lang != "hi":
                        continue
                    p_sp = p_ent["spoken_hi"]
                if not p_sp:
                    continue
                register(
                    p_ent["word"],
                    p_sp,
                    "mehfil_pack",
                    2.5,
                    mode="nuqta",
                    ipa=p_ent.get("ipa", ""),
                    lock_exact=False,
                    is_blank_spoken=False,
                )
        except Exception:
            pass

    # 3: Engine-scoped approved Gemini Coach rules (strictly isolated by engine_group — zero cross-script bleed)
    try:
        from backend.universal_phonetics import load_engine_scoped_fixes
        scoped_rules = load_engine_scoped_fixes(engine_group)
        for word_key, rule_info in scoped_rules.items():
            if not isinstance(rule_info, dict):
                continue
            sp_val = _nfc(rule_info.get("spoken") or rule_info.get("suggested_override") or "")
            if not sp_val:
                continue
            if urdu_voice and _is_devanagari(sp_val):
                continue
            r_mode = _nfc(rule_info.get("mode") or "nuqta")
            r_syl = _nfc(rule_info.get("syllable_break") or rule_info.get("syllableBreakFallback") or "")
            r_ipa = _nfc(rule_info.get("ipa") or "")
            register(
                word_key,
                sp_val,
                f"gemini_locked_{engine_group}",
                3,
                mode=r_mode,
                syllable_fallback=r_syl,
                ipa=r_ipa,
                soft_breath_after=(r_mode == "soft_breath"),
            )
    except Exception:
        pass

    # 4: Built-in POETIC_PRONUNCIATION_SEED + Smooth Izafat rules
    if include_curated_defaults and not urdu_voice:
        for rule in CURATED_IZAFAT_RULES:
            register(rule["match"], rule["spokenHindi"], "curated_izafat", 4, mode="nuqta")

        for seed in POETIC_PRONUNCIATION_SEED:
            seed_keys: List[str] = []
            for k in (
                [seed.get("displayHindi", ""), seed.get("hinglish", "")]
                + list(seed.get("wrongHindi", []))
                + list(seed.get("hinglishVariants", []))
            ):
                ck = _nfc(k)
                if ck and ck not in seed_keys:
                    if ck in PROTECTED_NUQTA_HOMOGRAPHS and ck != _nfc(seed.get("displayHindi", "")):
                        continue
                    seed_keys.append(ck)
            for k in seed_keys:
                register(
                    k,
                    seed["spokenHindi"],
                    f"seed_{seed['category']}",
                    4,
                    mode="soft_breath" if seed.get("softBreathAfter") else "nuqta",
                    syllable_fallback=seed.get("syllableBreakFallback", ""),
                    ipa=seed.get("ipa", ""),
                    soft_breath_after=bool(seed.get("softBreathAfter")),
                )

    rules = list(best_by_key.values())
    rules.sort(key=lambda item: (-len(item["key"]), item["priority"]))
    return rules


def apply_pronunciation_rules(
    display_text: str,
    voice_id: str = "",
    lexicon_entries: Optional[Sequence[Dict[str, Any]]] = None,
    *,
    provider: str = "plain",
    include_curated_defaults: bool = True,
    forced_mode: Optional[str] = None,
    raw_baseline: bool = False,
    voice_meta: Optional[Dict[str, Any]] = None,
    poem_overrides: Optional[Any] = None,
) -> Dict[str, Any]:
    """
    Applies 3-mode pre-synthesis pronunciation overrides cleanly without mutating display_text.

    Args:
        display_text: Visible poem text shown in editor / Reel / subtitles.
        voice_id: Target voice agent ID (resolves perVoiceOverrides[voice_id] & perVoiceModes[voice_id]).
        lexicon_entries: User's persistent lexicon entries.
        provider: "plain" (safe non-SSML / Python edge-tts) or "ssml" (raw Azure Speech SSML).
        include_curated_defaults: Apply built-in POETIC_PRONUNCIATION_SEED + izafat defaults.
        forced_mode: Optional explicit mode ("nuqta" | "syllable_break" | "ipa" | "soft_breath") for auditioning.
        raw_baseline: When True, strips nuqtas and skips all trained overrides for A/B calibration testing.
    """
    original = str(display_text or "")
    if not original.strip():
        return {
            "display_text": original,
            "spoken_text": original,
            "plain_text": original,
            "ssml_text": xml_escape(original),
            "applied_rules": [],
        }

    if raw_baseline:
        flat = build_raw_baseline_text(original)
        return {
            "display_text": original,
            "spoken_text": xml_escape(flat) if provider == "ssml" else flat,
            "plain_text": flat,
            "ssml_text": xml_escape(flat),
            "applied_rules": [{"display": "raw_baseline", "spoken": "nuqta_stripped", "source": "calibration_raw"}],
        }

    raw_nfc = normalize_indic_nfc(original)
    meta_loc = str((voice_meta or {}).get("locale") or "").strip().lower()
    urdu_voice = meta_loc.startswith("ur-") or _is_urdu_voice(voice_id)
    normalized = (
        normalize_numbers_and_symbols(raw_nfc, urdu_style=urdu_voice)
        if include_curated_defaults
        else raw_nfc
    )
    number_norm_applied = normalized != raw_nfc
    rules = _build_rule_table(
        voice_id=voice_id,
        lexicon_entries=lexicon_entries,
        include_curated_defaults=include_curated_defaults,
        forced_mode=forced_mode,
        voice_meta=voice_meta,
        poem_overrides=poem_overrides,
        include_mehfil_pack=False,
    )
    if not rules:
        base_rules = (
            [{"display": "numbers", "spoken": normalized, "mode": "number_normalizer", "ipa": "", "source": "number_normalizer"}]
            if number_norm_applied
            else []
        )
        return {
            "display_text": original,
            "spoken_text": xml_escape(normalized) if provider == "ssml" else normalized,
            "plain_text": normalized,
            "ssml_text": xml_escape(normalized),
            "applied_rules": base_rules,
        }

    pattern_parts: List[str] = []
    exact_map: Dict[str, Dict[str, Any]] = {}
    lower_map: Dict[str, Dict[str, Any]] = {}

    for rule in rules:
        mk = rule["key"]
        pat_tok = _escape_key_pattern(mk)
        if _is_latin_only(mk):
            lower_map[mk.lower()] = rule
            pattern_parts.append(f"(?i:{pat_tok})")
        else:
            exact_map[mk] = rule
            pattern_parts.append(pat_tok)

    combined_re = re.compile(rf"{_BOUNDARY_LEFT}(?:{'|'.join(pattern_parts)}){_BOUNDARY_RIGHT}")

    applied: List[Dict[str, str]] = []
    if number_norm_applied:
        applied.append({
            "display": raw_nfc,
            "spoken": normalized,
            "mode": "number_normalizer",
            "ipa": "",
            "source": "number_normalizer",
        })
    seen_applied = set()

    plain_chunks: List[str] = []
    ssml_chunks: List[str] = []
    last_idx = 0

    for m in combined_re.finditer(normalized):
        start, end = m.span()
        matched_display = m.group(0)
        matched_lookup = normalize_dashes_for_matching(matched_display)
        plain_chunks.append(normalized[last_idx:start])
        ssml_chunks.append(xml_escape(normalized[last_idx:start]))

        hit = exact_map.get(matched_lookup) or lower_map.get(matched_lookup.lower())
        if hit:
            mode = hit["mode"]
            spoken_nuqta = hit["spoken"] or matched_display
            syl_fb = hit["syllable_fallback"] or _auto_syllable_break(spoken_nuqta)
            ipa_str = hit["ipa"]
            has_trailing_punct = bool(_TRAILING_PUNCT_RE.match(normalized[end:]))
            add_breath = bool(hit["soft_breath_after"]) and not has_trailing_punct

            # Mode A/B/C selection (non-SSML plain_text NEVER emits raw XML tags)
            if mode == "syllable_break":
                plain_word = syl_fb
                ssml_word = f'<sub alias="{xml_escape(syl_fb, quote=True)}">{xml_escape(matched_display)}</sub>'
            elif mode == "ipa" and ipa_str:
                # Safe non-SSML fallback in plain_text; true SSML <phoneme> in ssml_text
                plain_word = spoken_nuqta
                ssml_word = f'<phoneme alphabet="ipa" ph="{xml_escape(ipa_str, quote=True)}">{xml_escape(spoken_nuqta)}</phoneme>'
            else:
                plain_word = spoken_nuqta
                if spoken_nuqta != matched_display:
                    ssml_word = f'<sub alias="{xml_escape(spoken_nuqta, quote=True)}">{xml_escape(matched_display)}</sub>'
                else:
                    ssml_word = xml_escape(matched_display)

            if add_breath:
                plain_word = f"{plain_word},"
                ssml_word = f'{ssml_word}<break time="160ms"/>'

            plain_chunks.append(plain_word)
            ssml_chunks.append(ssml_word)

            if plain_word != matched_display or ssml_word != xml_escape(matched_display) or (ipa_str and not urdu_voice):
                dedupe_key = (matched_display, plain_word, mode, hit["source"])
                if dedupe_key not in seen_applied:
                    seen_applied.add(dedupe_key)
                    applied.append({
                        "display": matched_display,
                        "spoken": plain_word,
                        "mode": mode,
                        "ipa": ipa_str,
                        "source": hit["source"],
                    })
        else:
            plain_chunks.append(matched_display)
            ssml_chunks.append(xml_escape(matched_display))
        last_idx = end

    plain_chunks.append(normalized[last_idx:])
    ssml_chunks.append(xml_escape(normalized[last_idx:]))

    plain_text = "".join(plain_chunks)
    ssml_text = "".join(ssml_chunks)

    return {
        "display_text": original,
        "spoken_text": ssml_text if provider == "ssml" else plain_text,
        "plain_text": plain_text,
        "ssml_text": ssml_text,
        "applied_rules": applied,
    }


def encode_pua_placeholder(index: int, start_tag: str = "\uE000", end_tag: str = "\uE001") -> str:
    """Encodes an integer slot index using pure Private-Use-Area codepoints (zero ASCII/Indic/IPA)."""
    nibbles = "".join(chr(0xE010 + int(h, 16)) for h in f"{max(0, int(index)):04x}")
    return f"{start_tag}{nibbles}{end_tag}"


def unwrap_pua_placeholders(text: str, placeholders: Sequence[tuple[str, str]]) -> str:
    """Restores all locked PUA placeholders back to their exact saved spoken strings."""
    out = str(text or "")
    for ph, spoken_val in placeholders:
        out = out.replace(ph, spoken_val)
    return out


def _get_compiled_explicit_matcher(
    *,
    voice_id: str,
    lexicon_entries: Optional[Sequence[Dict[str, Any]]],
    voice_meta: Optional[Dict[str, Any]],
    poem_overrides: Optional[Any],
    include_mehfil_pack: bool = True,
) -> Optional[Tuple[re.Pattern, Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]]:
    vid = str(voice_id or "").strip()
    meta_loc = str((voice_meta or {}).get("locale") or "").strip().lower()
    urdu_voice = meta_loc.startswith("ur-") or _is_urdu_voice(vid)
    engine_group = resolve_engine_group(vid, voice_meta=voice_meta)
    if engine_group in ("local-veena", "local-clone") and (
        meta_loc.startswith("ur-") or meta_loc.startswith("en-") or meta_loc.startswith("hi-")
    ):
        engine_group = "ur-PK" if meta_loc.startswith("ur-") else ("en-IN" if meta_loc.startswith("en-") else "hi-IN")

    pack_sha = get_mehfil_pack_sha20() if include_mehfil_pack else "off"
    store_rev = "none"
    auto_learned_rev = "none"
    try:
        from backend.pronunciation_store import get_auto_learned_revision, get_store_revision
        store_rev = get_store_revision()
        auto_learned_rev = get_auto_learned_revision()
    except Exception:
        pass
    fixes_sig: Any = "none"
    try:
        from backend.universal_phonetics import PRONUNCIATION_FIXES_FILE
        if PRONUNCIATION_FIXES_FILE.is_file():
            st = PRONUNCIATION_FIXES_FILE.stat()
            fixes_sig = (int(st.st_mtime_ns), int(st.st_size))
    except Exception:
        pass
    dyn_sig = ""
    if lexicon_entries or poem_overrides:
        dyn_payload = {
            "lex": list(lexicon_entries) if lexicon_entries else [],
            "po": normalize_poem_overrides(poem_overrides),
        }
        dyn_sig = hashlib.sha256(
            json.dumps(dyn_payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ).hexdigest()[:20]

    cache_key = (engine_group, urdu_voice, bool(include_mehfil_pack), store_rev, auto_learned_rev, pack_sha, fixes_sig, dyn_sig)
    with _COMPILED_EXPLICIT_LOCK:
        cached = _COMPILED_EXPLICIT_CACHE.get(cache_key)
        if cached is not None:
            return cached

    rules = _build_rule_table(
        voice_id=vid,
        lexicon_entries=lexicon_entries,
        include_curated_defaults=False,
        forced_mode=None,
        voice_meta=voice_meta,
        poem_overrides=poem_overrides,
        include_mehfil_pack=include_mehfil_pack,
    )
    if not rules:
        return None

    pattern_parts: List[str] = []
    exact_map: Dict[str, Dict[str, Any]] = {}
    lower_map: Dict[str, Dict[str, Any]] = {}
    for rule in rules:
        mk = rule["key"]
        pat_tok = _escape_key_pattern(mk)
        if _is_latin_only(mk):
            lower_map[mk.lower()] = rule
            pattern_parts.append(f"(?i:{pat_tok})")
        else:
            exact_map[mk] = rule
            pattern_parts.append(pat_tok)

    combined_re = re.compile(rf"{_BOUNDARY_LEFT}(?:{'|'.join(pattern_parts)}){_BOUNDARY_RIGHT}")
    compiled = (combined_re, exact_map, lower_map)
    with _COMPILED_EXPLICIT_LOCK:
        if len(_COMPILED_EXPLICIT_CACHE) >= 64:
            _COMPILED_EXPLICIT_CACHE.pop(next(iter(_COMPILED_EXPLICIT_CACHE)))
        _COMPILED_EXPLICIT_CACHE[cache_key] = compiled
    return compiled


def apply_explicit_overrides_locked(
    display_text: str,
    voice_id: str = "",
    lexicon_entries: Optional[Sequence[Dict[str, Any]]] = None,
    *,
    voice_meta: Optional[Dict[str, Any]] = None,
    poem_overrides: Optional[Any] = None,
) -> tuple[str, List[tuple[str, str]], List[Dict[str, str]]]:
    """
    Phase 1 of Two-Phase Placeholder-Locked Override Pipeline:
      1. Normalizes input + keys to NFC + decomposed base+nuqta.
      2. Uses a compiled single-pass O(N) regex cached by lexicon revision
         (`poem_overrides` > `pronunciation_store` > `mehfil_edge_lexicon.json` > `pronunciation_fixes.json`).
      3. Replaces every whole-word / compound match (longest-key-first, Indic-punct-safe)
         with an opaque pure-PUA placeholder so downstream auto-diction NEVER overwrites
         or mutates saved manual fixes.
    """
    original = str(display_text or "")
    raw_nfc = normalize_indic_nfc(original)
    if not raw_nfc.strip():
        return raw_nfc, [], []

    compiled = _get_compiled_explicit_matcher(
        voice_id=voice_id,
        lexicon_entries=lexicon_entries,
        voice_meta=voice_meta,
        poem_overrides=poem_overrides,
        include_mehfil_pack=True,
    )
    if compiled is None:
        return raw_nfc, [], []
    combined_re, exact_map, lower_map = compiled
    chunks: List[str] = []
    placeholders: List[tuple[str, str]] = []
    applied: List[Dict[str, str]] = []
    last_idx = 0

    for m in combined_re.finditer(raw_nfc):
        start, end = m.span()
        matched_display = m.group(0)
        matched_lookup = normalize_dashes_for_matching(matched_display)
        chunks.append(raw_nfc[last_idx:start])
        hit = exact_map.get(matched_lookup) or lower_map.get(matched_lookup.lower())
        if hit:
            if hit.get("is_blank_spoken") or not str(hit.get("spoken") or "").strip():
                chunks.append(matched_display)
                last_idx = end
                continue
            spoken_val = hit["spoken"]
            if hit["mode"] == "syllable_break":
                spoken_val = hit["syllable_fallback"] or _auto_syllable_break(spoken_val)
            has_trailing_punct = bool(_TRAILING_PUNCT_RE.match(raw_nfc[end:]))
            if hit["soft_breath_after"] and not has_trailing_punct:
                spoken_val = f"{spoken_val},"
            is_noop = (
                normalize_indic_nfc(spoken_val).strip().casefold()
                == normalize_indic_nfc(matched_display).strip().casefold()
            )
            if is_noop and not bool(hit.get("lock_exact")):
                chunks.append(matched_display)
                last_idx = end
                continue
            ph = encode_pua_placeholder(len(placeholders))
            placeholders.append((ph, spoken_val))
            chunks.append(ph)
            src_raw = str(hit["source"] or "")
            short_src = (
                "poem"
                if src_raw == "poem_override"
                else (
                    "auto_learned"
                    if src_raw == "auto_learned"
                    else (
                        "mehfil_pack"
                        if src_raw == "mehfil_pack"
                        else (
                            "owner"
                            if (
                                src_raw.startswith("owner_store")
                                or src_raw in ("per_voice_override", "learned_global")
                                or src_raw.startswith("user_engine_")
                            )
                            else "base"
                        )
                    )
                )
            )
            applied.append({
                "word": matched_display,
                "spoken": spoken_val,
                "from": matched_display,
                "to": spoken_val,
                "source": short_src,
                "raw_source": src_raw,
                "ipa": hit.get("ipa", ""),
            })
        else:
            chunks.append(matched_display)
        last_idx = end

    chunks.append(raw_nfc[last_idx:])
    return "".join(chunks), placeholders, applied


_CHIRP_UNSAFE_CATEGORIES: frozenset[str] = frozenset({
    "cluster",
    "sakin",
    "hinglish",
    "hinglish_compound",
    "hinglish_literary",
    "en",
    "literary_en",
    "en_phonetic",
    "edge_only",
    "syllable_break",
})
_CHIRP_SAFE_PACK_CATEGORIES: frozenset[str] = frozenset({
    "nuqta_fix",
    "nuqta_story",
    "nuqta_inflection",
    "izafat",
    "ur_izafat",
    "wao_atf",
    "wao",
    "ur_wao",
    "ur_wao_atf",
    "glide",
    "ah_eh_glide",
    "hindi_auto_diction",
    "urdu_spacing",
    "ur_kaf_yeh_norm",
    "aerab",
    "literary_urdu_nuqta",
    "urdu_nuqta",
    "phonetic_ipa",
})
_CHIRP_IPA_OR_XML_RE = re.compile(r"[<>\[\]ːˈˌ̪̯̩̃͡ʔʕʃʒɣŋʈɖɾɲɛɔæɪʊəɑɡ]")
_CHIRP_INDIC_HYPHEN_RE = re.compile(
    r"[\u0900-\u097F\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\u200C\u200D][-–—]"
    r"|[-–—][\u0900-\u097F\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\u200C\u200D]"
)
_CHIRP_RETROFLEX_RE = re.compile(r"\u0921\u093C|\u0922\u093C|ड़|ढ़")


def _count_non_nasal_devanagari_halants(text: str) -> int:
    return re.sub(r"[ङञणनम]\u094D", "", normalize_indic_nfc(text)).count("\u094D")


def is_chirp_safe_orthography(raw_word: Any, spoken: Any, *, category: str = "") -> bool:
    """
    Accepts genuine Chirp 3: HD orthography improvements (nuqta restoration,
    izafat/wao-e-atf linking, safe अह->एह glides, Nastaliq Urdu spacing) while
    strictly rejecting robotic Edge-TTS hacks (`ज़ख़म`/`वक़त` halant drops,
    `ग़-ज़ल` mid-word hyphens, `ग़ ज़ल` / `ख़ा, मोशी` single-word syllable splits,
    `guh-zul` / `poy-nyunt` English/Hinglish respellings, and `ह्` insertion).
    """
    rw = normalize_indic_nfc(str(raw_word or "")).strip()
    sp = normalize_indic_nfc(str(spoken or "")).strip()
    if not rw or not sp:
        return False
    if sp.casefold() == rw.casefold():
        return False
    if _CHIRP_IPA_OR_XML_RE.search(sp):
        return False

    cat_low = str(category or "").strip().lower()
    if cat_low in _CHIRP_UNSAFE_CATEGORIES or cat_low.startswith(("hinglish", "en_", "cluster", "sakin")):
        return False
    if cat_low and cat_low not in ("owner", "poem", "manual", "learned", "user") and cat_low not in _CHIRP_SAFE_PACK_CATEGORIES:
        return False

    if _CHIRP_INDIC_HYPHEN_RE.search(sp):
        return False

    # Reject single-word syllable/comma splits (e.g. `ग़ज़ल -> ग़ ज़ल`, `ख़ामोशी -> ख़ा, मोशी`)
    if not re.search(r"[\s\-–—,،]", rw) and re.search(r"[\s,،]", sp):
        return False
    if ("," not in rw and "،" not in rw) and ("," in sp or "،" in sp):
        return False

    if _is_devanagari(rw) or _is_devanagari(sp):
        # Preserve native retroflex ड़ / ढ़
        if len(_CHIRP_RETROFLEX_RE.findall(rw)) != len(_CHIRP_RETROFLEX_RE.findall(sp)):
            return False
        # Reject Edge-TTS cluster halant-dropping (e.g. `ज़ख़्म -> ज़ख़म`, `वक़्त -> वक़त`, `ख़त्म -> ख़तम`)
        if _count_non_nasal_devanagari_halants(sp) < _count_non_nasal_devanagari_halants(rw):
            return False
        # Reject Edge-TTS `ह्` schwa-suppression insertion (e.g. `महफ़िल -> मेह्फ़िल`)
        if re.search(r"ह\u094D", sp) and not re.search(r"ह\u094D", rw):
            return False

    # Keep natural Latin script un-hacked for Chirp 3: HD
    if _is_latin_only(rw):
        if "-" in sp and "-" not in rw:
            return False
        if " " not in rw and " " in sp:
            return False

    return True


def build_poetry_storyteller_modes(word: str) -> List[Dict[str, Any]]:
    """
    Returns up to 4 built-in Poetry / Storyteller audition modes for any word:
      1. Poetry (Nuqta)
      2. Syllable-Break
      3. IPA Lock (SSML)
      4. Storyteller (Soft Breath)
    """
    clean = _nfc(word)
    if not clean:
        return []
    seed = find_seed_entry(clean)
    spoken = seed["spokenHindi"] if seed else clean
    syl = (seed.get("syllableBreakFallback") if seed else "") or _auto_syllable_break(spoken)
    ipa = (seed.get("ipa") if seed else "") or ""

    modes: List[Dict[str, Any]] = [
        {
            "mode": "nuqta",
            "label": "Poetry (Nuqta)",
            "spokenHindi": spoken,
            "previewText": spoken,
            "ipa": ipa,
            "description": "Nuqta-accurate poetic Devanagari",
        },
        {
            "mode": "syllable_break",
            "label": "Syllable-Break",
            "spokenHindi": syl,
            "previewText": syl,
            "ipa": ipa,
            "description": "Forces clean syllable & nuqta separation",
        },
    ]
    if ipa:
        modes.append({
            "mode": "ipa",
            "label": "IPA Lock (SSML)",
            "spokenHindi": spoken,
            "previewText": spoken,
            "ipa": ipa,
            "ssmlPreview": f'<phoneme alphabet="ipa" ph="{xml_escape(ipa, quote=True)}">{xml_escape(spoken)}</phoneme>',
            "description": f"SSML IPA /{ipa}/ (auto-falls back safely on non-SSML voices)",
        })
    modes.append({
        "mode": "soft_breath",
        "label": "Storyteller (Soft Breath)",
        "spokenHindi": spoken,
        "previewText": f"{spoken},",
        "ipa": ipa,
        "softBreathAfter": True,
        "description": "Gentle trailing poetic breath pause",
    })
    return modes
