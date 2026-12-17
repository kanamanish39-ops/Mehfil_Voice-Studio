"""
Mehfil Voice Studio - Dual-Mode Hindustani Phonemizer (G2P) & IPA Override Engine
==================================================================================
Solves Urdu/Hindi nuqta collapse in standard G2P pipelines:
- Mode A (Neural API / Native Voices): Generates native-script acoustic respellings
  for Edge-TTS (`hi-IN-*`, `ur-IN-*`, `en-IN-*`), Veena, and Svara (preserving nuqtas
  `क़, ख़, ग़, ज़, फ़`, schwa-deletion halants `्`, and vocalized Nastaliq cues).
- Mode B (IPA / VITS / XTTS / eSpeak-NG): Maps Devanagari/Urdu/Hinglish into strict
  Hindustani IPA preserving /q/, /x/, /ɣ/, /z/, /f/, /ɽ/, /ɽʱ/, and /dʒ/, using
  `phonemizer` + `espeak-ng` (Urdu) when installed or zero-dependency Hindustani G2P
  fallback, while honoring `data/pronunciation_memory.json` custom overrides first.
"""

from __future__ import annotations

import importlib.util
import re
import shutil
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from backend.phonetic_background import CORE_POETIC_LEXICON
from backend.phonetic_lookup import BUILTIN_POETIC_IPA
from backend.phonetic_memory import list_memory_rules
from backend.talaffuz_cleaner import DEFAULT_CLEANER

_CURATED_IPA_OVERRIDES: Dict[str, str] = {
    "ग़ज़ल": "/ɣəzəl/",
    "फ़रियाद": "/fərɪjaːd̪/",
    "ख़ामोशी": "/xaːmoːʃiː/",
    "क़यामत": "/qəjaːmət̪/",
    "मंज़िल": "/mənzɪl/",
    "मंजिल": "/məndʒɪl/",
    "ज़ू": "/zuː/",
    "ज़ेबरा": "/zeːbraː/",
    "ज़ीरो": "/ziːroː/",
    "जग": "/dʒəɡ/",
    "जैम": "/dʒɛːm/",
    "ख़ुदा": "/xʊd̪aː/",
    "गुज़ारिश": "/ɡʊzaːrɪʃ/",
    "ख़्वाहिश": "/xʷaːɦɪʃ/",
    "क़दम": "/qəd̪əm/",
    "क़ायनात": "/qaːjnaːt̪/",
    "मुसलसल": "/mʊsəlsəl/",
    "तह्त-उल-लफ़्ज़": "/t̪əɦt̪ʊl ləfz/",
    "ग़मगुसार": "/ɣəmɡʊsaːr/",
    "फ़लक": "/fələk/",
    "ज़ुल्फ़": "/zʊlf/",
    "वक़्त": "/ʋəqt̪/",
    "इश्क़": "/ɪʃq/",
    "राज़": "/raːz/",
    "राज": "/raːdʒ/",
    "नज़्म": "/nəzm/",
    "लफ़्ज़": "/ləfz/",
    "अल्फ़ाज़": "/əlfaːz/",
    "नब्ज़": "/nəbz/",
    "ज़ख़्म": "/zəxm/",
    "इंतज़ार": "/ɪnt̪ɪzaːr/",
    "शफ़क़": "/ʃəfəq/",
    "ज़मीन": "/zəmiːn/",
    "ज़माना": "/zəmaːnaː/",
    "जमाना": "/dʒəmaːnaː/",
    "ज़िगर": "/zɪɡər/",
    "जिगर": "/dʒɪɡər/",
    "बेहया": "/beːɦəjaː/",
}

_URDU_VOCALIZED_MAP: Dict[str, str] = {
    "ग़ज़ल": "غَزَل",
    "क़यामत": "قَیَامَت",
    "ख़ुदा": "خُدَا",
    "मुसलसल": "مُسَلْسَل",
    "तह्त-उल-लफ़्ज़": "تَحْتُ اللَّفْظ",
    "नज़्म": "نَظْم",
    "वक़्त": "وَقْت",
    "अक्स": "عَکْس",
    "इश्क़": "عِشْق",
    "ख़ामोशी": "خَامُوشِی",
    "ज़िंदगी": "زِنْدَگِی",
    "मंज़िल": "مَنْزِل",
    "फ़रियाद": "فَرْیَاد",
    "गुज़ारिश": "گُزَارِش",
    "क़ायनात": "کَائِنَات",
    "ख़्वाहिश": "خْوَاہِش",
    "ज़ुल्फ़": "زُلْف",
    "क़दम": "قَدَم",
    "फ़लक": "فَلَک",
    "ग़मगुसार": "غَمْگُسَار",
}

# Consonants preserving nuqtas faithfully without collapsing /q,x,ɣ,z,f/ -> /k,kʰ,g,dʒ,pʰ/
_DEV_CONSONANT_IPA: Dict[str, str] = {
    "क़": "q",
    "ख़": "x",
    "ग़": "ɣ",
    "ज़": "z",
    "ड़": "ɽ",
    "ढ़": "ɽʱ",
    "फ़": "f",
    "य़": "j",
    "क": "k",
    "ख": "kʰ",
    "ग": "ɡ",
    "घ": "ɡʱ",
    "ङ": "ŋ",
    "च": "tʃ",
    "छ": "tʃʰ",
    "ज": "dʒ",
    "झ": "dʒʱ",
    "ञ": "ɲ",
    "ट": "ʈ",
    "ठ": "ʈʰ",
    "ड": "ɖ",
    "ढ": "ɖʱ",
    "ण": "ɳ",
    "त": "t̪",
    "थ": "t̪ʰ",
    "द": "d̪",
    "ध": "d̪ʱ",
    "न": "n",
    "प": "p",
    "फ": "pʰ",
    "ब": "b",
    "भ": "bʱ",
    "म": "m",
    "य": "j",
    "र": "r",
    "ल": "l",
    "व": "ʋ",
    "श": "ʃ",
    "ष": "ʂ",
    "स": "s",
    "ह": "ɦ",
}

_DEV_VOWEL_IPA: Dict[str, str] = {
    "अ": "ə",
    "आ": "aː",
    "इ": "ɪ",
    "ई": "iː",
    "उ": "ʊ",
    "ऊ": "uː",
    "ऋ": "rɪ",
    "ए": "eː",
    "ऐ": "ɛː",
    "ओ": "oː",
    "औ": "ɔː",
    "ऑ": "ɒː",
}

_DEV_MATRA_IPA: Dict[str, str] = {
    "ा": "aː",
    "ि": "ɪ",
    "ी": "iː",
    "ु": "ʊ",
    "ू": "uː",
    "ृ": "rɪ",
    "े": "eː",
    "ै": "ɛː",
    "ो": "oː",
    "ौ": "ɔː",
    "ॉ": "ɒː",
}

_HAS_DEV_RE = re.compile(r"[\u0900-\u097F]")
_HAS_URDU_RE = re.compile(r"[\u0600-\u06FF]")
_HAS_LATIN_RE = re.compile(r"[A-Za-z]")


def is_espeak_phonemizer_available() -> bool:
    """Checks dynamically whether `phonemizer` package and `espeak-ng` CLI are installed."""
    has_pkg = importlib.util.find_spec("phonemizer") is not None
    has_bin = bool(shutil.which("espeak-ng") or shutil.which("espeak"))
    return has_pkg and has_bin


def load_custom_ipa_dictionary() -> Dict[str, Dict[str, str]]:
    """
    Merges curated IPA entries, CORE_POETIC_LEXICON, BUILTIN_POETIC_IPA, and persistent
    user overrides from `data/pronunciation_memory.json` into a normalized dictionary.
    """
    merged: Dict[str, Dict[str, str]] = {}

    for k, meta in CORE_POETIC_LEXICON.items():
        ck = DEFAULT_CLEANER.clean(k)
        if ck:
            merged[ck] = {
                "ipa": str(meta.get("ipa") or "").strip(),
                "phonetic_tts": str(meta.get("dev") or ck).strip(),
                "source": "core_poetic_lexicon",
            }

    for k, (ipa_val, respell) in BUILTIN_POETIC_IPA.items():
        ck = DEFAULT_CLEANER.clean(k)
        if ck and ck not in merged:
            merged[ck] = {
                "ipa": ipa_val.strip(),
                "phonetic_tts": DEFAULT_CLEANER.clean(respell) or ck,
                "source": "builtin_poetic_ipa",
            }

    for k, ipa_val in _CURATED_IPA_OVERRIDES.items():
        ck = DEFAULT_CLEANER.clean(k)
        if ck:
            prev = merged.get(ck, {})
            merged[ck] = {
                "ipa": ipa_val,
                "phonetic_tts": prev.get("phonetic_tts") or ck,
                "source": "curated_hindustani_ipa",
            }

    # Persistent user rules from data/pronunciation_memory.json always take highest precedence
    for rec in list_memory_rules():
        orig = DEFAULT_CLEANER.clean(rec.get("original") or rec.get("original_word") or "")
        phon = DEFAULT_CLEANER.clean(rec.get("phonetic_tts") or rec.get("verified_phonetic") or "")
        if not orig or not phon:
            continue
        custom_ipa = str(rec.get("ipa") or "").strip()
        if not custom_ipa:
            custom_ipa = _word_to_hindustani_ipa(phon)
        key = orig.lower() if (_HAS_LATIN_RE.search(orig) and not _HAS_DEV_RE.search(orig)) else orig
        merged[key] = {
            "ipa": custom_ipa,
            "phonetic_tts": phon,
            "source": "pronunciation_memory",
        }

    return merged


def _word_to_hindustani_ipa(word: str) -> str:
    """
    Converts a single Devanagari/Urdu/Latin word into Hindustani IPA preserving
    /q/, /x/, /ɣ/, /z/, /f/, /ɽ/, /ɽʱ/, and /dʒ/ without nuqta collapse.
    """
    clean = DEFAULT_CLEANER.clean(word)
    if not clean:
        return ""

    if _HAS_URDU_RE.search(clean) and not _HAS_DEV_RE.search(clean):
        from backend.jay_scripts import urdu_to_jay_devanagari
        clean = DEFAULT_CLEANER.clean(urdu_to_jay_devanagari(clean))
    elif _HAS_LATIN_RE.search(clean) and not _HAS_DEV_RE.search(clean):
        from backend.hinglish_engine import _syllabic_word_to_devanagari, transliterate_hinglish_line
        dev_guess = transliterate_hinglish_line(clean, target_script="hindi", use_cache=False, poetic_pauses=False)
        if _HAS_LATIN_RE.search(dev_guess):
            dev_guess = _syllabic_word_to_devanagari(clean)
        clean = DEFAULT_CLEANER.clean(dev_guess)

    # Group base + combining nuqta (\u093C) into single phonological units
    units: List[str] = []
    for ch in clean:
        if ch == "\u093C" and units and (units[-1] + "\u093C") in _DEV_CONSONANT_IPA:
            units[-1] = units[-1] + "\u093C"
        else:
            units.append(ch)

    out: List[str] = []
    i = 0
    n = len(units)
    while i < n:
        u = units[i]
        if u in _DEV_VOWEL_IPA:
            out.append(_DEV_VOWEL_IPA[u])
            i += 1
        elif u in _DEV_CONSONANT_IPA:
            c_ipa = _DEV_CONSONANT_IPA[u]
            nxt = units[i + 1] if i + 1 < n else ""
            if nxt in _DEV_MATRA_IPA:
                out.append(c_ipa + _DEV_MATRA_IPA[nxt])
                i += 2
            elif nxt == "\u094D":  # halant: no schwa
                out.append(c_ipa)
                i += 2
            elif nxt in ("\u0902", "\u0901"):  # anusvara / chandrabindu
                vowel = "ə"
                out.append(c_ipa + vowel + ("̃" if nxt == "\u0901" else "n"))
                i += 2
            elif nxt == "\u0903":  # visarga
                out.append(c_ipa + "əɦ")
                i += 2
            else:
                # Word-final bare consonant drops schwa unless single letter or post-halant cluster
                is_word_end = (i == n - 1)
                prev_halant = (i >= 1 and units[i - 1] == "\u094D")
                if is_word_end and len(units) >= 2 and not prev_halant:
                    out.append(c_ipa)
                else:
                    out.append(c_ipa + "ə")
                i += 1
        elif u in _DEV_MATRA_IPA:
            out.append(_DEV_MATRA_IPA[u])
            i += 1
        elif u == "\u0902":
            out.append("n")
            i += 1
        elif u == "\u0901":
            out.append("̃")
            i += 1
        elif u == "\u0903":
            out.append("ɦ")
            i += 1
        elif u in ("-", "–", "—"):
            out.append(" ")
            i += 1
        else:
            i += 1

    joined = "".join(out).strip()
    return f"/{joined}/" if joined else ""


def _espeak_phonemize(text: str) -> Optional[str]:
    if not is_espeak_phonemizer_available():
        return None
    try:
        from phonemizer import phonemize  # type: ignore
        return phonemize(
            text,
            language="ur",
            backend="espeak",
            strip=True,
            preserve_punctuation=True,
            with_stress=True,
        )
    except Exception:
        return None


class TalaffuzG2PEngine:
    """
    Unified Dual-Mode G2P Engine for Hindustani shayari:
    - Neural API mode: emits native-script acoustic respelling (no SSML `<phoneme>` leakage).
    - IPA mode: preserves /q, x, ɣ, z, f/ using custom `pronunciation_memory.json`
      overrides + `phonemizer`/`espeak-ng` (Urdu) or rule-based Hindustani IPA G2P.
    """

    def __init__(self) -> None:
        self.cleaner = DEFAULT_CLEANER

    def phonemize_to_ipa(
        self,
        text: str,
        *,
        use_espeak_if_available: bool = True,
    ) -> Dict[str, Any]:
        cleaned = self.cleaner.clean(text)
        if not cleaned:
            return {"cleaned_text": "", "ipa": "", "applied_overrides": [], "g2p_backend": "none"}

        custom_dict = load_custom_ipa_dictionary()
        tokens = re.split(r"(\s+|[,\.।?!…۔،;:\"'()\[\]]+)", cleaned)
        ipa_parts: List[str] = []
        applied_overrides: List[Dict[str, str]] = []
        espeak_used = False

        for tok in tokens:
            if not tok or not re.search(r"[\u0900-\u097F\u0600-\u06FFA-Za-z]", tok):
                ipa_parts.append(tok)
                continue

            lookup_key = tok.lower() if (_HAS_LATIN_RE.search(tok) and not _HAS_DEV_RE.search(tok)) else tok
            hit = custom_dict.get(tok) or custom_dict.get(lookup_key)
            if hit and hit.get("ipa"):
                ipa_val = hit["ipa"]
                ipa_parts.append(ipa_val.strip("/"))
                applied_overrides.append({
                    "word": tok,
                    "ipa": ipa_val,
                    "source": hit.get("source", "override"),
                })
                continue

            if use_espeak_if_available:
                esp = _espeak_phonemize(tok)
                if esp:
                    espeak_used = True
                    ipa_parts.append(esp.strip("/"))
                    continue

            ipa_parts.append(_word_to_hindustani_ipa(tok).strip("/"))

        ipa_str = re.sub(r"\s+", " ", "".join(ipa_parts)).strip()
        if ipa_str:
            ipa_str = f"/{ipa_str}/"

        return {
            "cleaned_text": cleaned,
            "ipa": ipa_str,
            "applied_overrides": applied_overrides,
            "g2p_backend": "espeak-ng(ur)+custom" if espeak_used else "hindustani_rule_g2p+custom",
        }

    def generate_neural_api_respelling(
        self,
        text: str,
        *,
        voice_meta: Optional[Dict[str, Any]] = None,
        vocalize_urdu: bool = True,
        meter_hyphens: bool = False,
    ) -> Dict[str, Any]:
        cleaned = self.cleaner.clean(text)
        if not cleaned:
            return {"cleaned_text": "", "tts_text": "", "script_target": "hindi", "applied_phonetics": []}

        from backend.reader_accent import prepare_professional_reading

        v_meta = dict(voice_meta or {"id": "hi-IN-MadhurNeural", "engine": "edge_tts", "language": "Hindi"})
        tts_text, applied = prepare_professional_reading(cleaned, v_meta)

        v_id = str(v_meta.get("synthesis_voice_id") or v_meta.get("id") or "").lower()
        lang = str(v_meta.get("language") or "").lower()
        is_urdu = v_id.startswith("ur-") or "urdu" in lang

        if is_urdu and vocalize_urdu:
            for dev_k, ur_aerab in _URDU_VOCALIZED_MAP.items():
                if dev_k in cleaned:
                    plain_ur = _URDU_VOCALIZED_MAP.get(dev_k)
                    if plain_ur:
                        from backend.phonetic_trainer import compile_urdu_script
                        unvoc = compile_urdu_script(dev_k).rstrip("۔.")
                        if unvoc and unvoc in tts_text:
                            tts_text = tts_text.replace(unvoc, plain_ur)

        if meter_hyphens and not is_urdu and _HAS_DEV_RE.search(tts_text):
            from backend.phonetic_memory import _acoustic_syllable_respell
            words = tts_text.split(" ")
            tts_text = " ".join(
                _acoustic_syllable_respell(w) if len(w) >= 4 and _HAS_DEV_RE.search(w) and "-" not in w else w
                for w in words
            )

        return {
            "cleaned_text": cleaned,
            "tts_text": DEFAULT_CLEANER.clean(tts_text),
            "script_target": "urdu" if is_urdu else ("en_in" if v_id.startswith("en-in") else "hindi"),
            "applied_phonetics": applied,
        }

    def convert(
        self,
        text: str,
        *,
        voice_meta: Optional[Dict[str, Any]] = None,
        mode: str = "auto",
        include_ipa: bool = True,
    ) -> Dict[str, Any]:
        v_meta = dict(voice_meta or {"id": "hi-IN-MadhurNeural", "engine": "edge_tts", "language": "Hindi"})
        eng = str(v_meta.get("engine") or "").lower()
        resolved_mode = mode
        if mode == "auto":
            resolved_mode = "ipa" if ("vits" in eng or "espeak" in eng) else "neural_api"

        ipa_info = self.phonemize_to_ipa(text) if (include_ipa or resolved_mode == "ipa") else {}
        neural_info = self.generate_neural_api_respelling(text, voice_meta=v_meta)

        return {
            "mode": resolved_mode,
            "cleaned_text": neural_info["cleaned_text"],
            "tts_text": ipa_info.get("ipa", "") if resolved_mode == "ipa" else neural_info["tts_text"],
            "ipa": ipa_info.get("ipa", ""),
            "g2p_backend": ipa_info.get("g2p_backend", "hindustani_rule_g2p+custom"),
            "applied_overrides": ipa_info.get("applied_overrides", []),
            "applied_phonetics": neural_info.get("applied_phonetics", []),
        }


DEFAULT_G2P = TalaffuzG2PEngine()
