"""
Cross-Learning & Reciter-Friendly Hindi <-> Hinglish Engine.

Keeps the Paste Shayari Hindi side and the Hinglish version synchronized word-for-word,
resolves words that sound rich/natural in Hindi into reciter-friendly Hinglish spellings
so en-IN / human reciters never stumble on dense clusters or false schwas, and persists
bidirectional cross-learned word pairs across edits and TTS compilers.
"""

from __future__ import annotations

import difflib
import json
import re
import threading
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.config import DATA_DIR

CROSS_LEARNING_FILE = DATA_DIR / "cross_learning_memory.json"

_LOCK = threading.RLock()
_STATE_CACHE: Optional[Dict[str, Any]] = None

_HAS_DEV_RE = re.compile(r"[\u0900-\u097F]")
_HAS_LATIN_RE = re.compile(r"[A-Za-z]")
_UNICODE_BOUNDARY_L = r"(?<![\w\u0900-\u097F\u0600-\u06FF])"
_UNICODE_BOUNDARY_R = r"(?![\w\u0900-\u097F\u0600-\u06FF])"


# High-value curated reciter-friendly Hinglish spellings for Hindi/Urdu shayari words
# that frequently get mangled by naive Romanizers (e.g. musalasal, beqraaree, shabanam).
RECITER_FRIENDLY_HINGLISH_MAP: Dict[str, str] = {
    "मुसलसल": "musalsal",
    "शबनम": "shabnam",
    "नफ़रत": "nafrat",
    "हसरत": "hasrat",
    "फ़ितरत": "fitrat",
    "दिलकश": "dilkash",
    "ख़ुदग़र्ज़": "khud-gharz",
    "दरबदर": "dar-badar",
    "बेक़रारी": "be-qaraaree",
    "बेकरारी": "be-karaaree",
    "दिलनशीं": "dil-nasheen",
    "परवरिश": "parwarish",
    "आवारगी": "aawaargi",
    "ग़मगुसार": "gham-gusaar",
    "कहकशाँ": "kehkashaan",
    "तह्त-उल-लफ़्ज़": "teht-ul-lafz",
    "बेचैन": "be-chain",
    "बेइंतिहा": "be-intihaa",
    "बेरुख़ी": "be-rukhee",
    "मुक़द्दर": "muqaddar",
    "मुकद्दर": "mukaddar",
    "चाँदनी": "chaandni",
    "ख़ुशबू": "khushboo",
    "ख़ूबसूरत": "khoobsoorat",
    "गुज़ारिश": "guzaarish",
    "मुलाक़ात": "mulaaqaat",
    "आज़माइश": "aazmaaish",
    "मसरूफ़": "masroof",
    "तसल्ली": "tasallee",
    "तक़दीर": "taqdeer",
    "क़यामत": "qayaamat",
    "फ़रियाद": "fariyaad",
    "तन्हाई": "tanhaaee",
    "ख़ामोशी": "khaamoshee",
    "ख़ामोश": "khaamosh",
    "ज़िंदगी": "zindagee",
    "ज़िन्दगी": "zindagee",
    "जिंदगी": "jindagee",
    "मंज़िल": "manzil",
    "मंजिल": "manjil",
    "इंतज़ार": "intezaar",
    "इंतिज़ार": "intizaar",
    "इन्तज़ार": "intezaar",
    "ख़ुदाया": "khudaayaa",
    "जुदाई": "judaaee",
    "रुसवाई": "ruswaaee",
    "शिकायत": "shikaayat",
    "हिकायत": "hikaayat",
    "अफ़साना": "afsaanaa",
    "फ़साना": "fasaanaa",
    "तमन्ना": "tamannaa",
    "मुहब्बत": "muhabbat",
    "मोहब्बत": "mohabbat",
    "आरज़ू": "aarzoo",
    "दरमियान": "darmiyaan",
    "परवाज़": "parwaaz",
    "मुंतज़िर": "muntazir",
    "मुन्तज़िर": "muntazir",
    "मेहफ़िल": "mehfil",
    "महफ़िल": "mehfil",
    "ख़ुशबुओं": "khushbuon",
    "सिसकियाँ": "siskiyaan",
    "ख़्वाहिश": "khwaahish",
    "ख़्वाहिशें": "khwaahishein",
    "तस्वीर": "tasweer",
    "गुलज़ार": "gulzaar",
    "ज़ुल्मत": "zulmat",
    "क़ुदरत": "qudrat",
    "हक़ीक़त": "haqeeqat",
    "दिल-ए-नादाँ": "dil-e-nadaan",
    "दर्द-ए-दिल": "dard-e-dil",
    "शब-ए-ग़म": "shab-e-gham",
    "ग़म-ए-दिल": "gham-e-dil",
    "अंदाज़-ए-बयाँ": "andaaz-e-bayaan",
    "तेरे": "tere",
    "मेरे": "mere",
    "हमारे": "hamaare",
    "कहीं": "kaheen",
    "यहीं": "yaheen",
    "बेरहम": "bayrehem",
    "बे-रहम": "bayrehem",
    "बेरह्म": "bayrehem",
    "बे-रह्म": "bayrehem",
    "बेरेह्म": "bayrehem",
    "बेरेहम": "bayrehem",
    "बेरैह्म": "bayrehem",
    "बेरैहेम": "bayrehem",
}


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", re.sub(r"[\u200b\ufeff]", "", text or "")).strip()


def _has_hi_z(text: str) -> bool:
    s = _nfc(text)
    return "\u095b" in s or "\u091c\u093c" in s


def _strip_punct(tok: str) -> Tuple[str, str, str]:
    m = re.match(r'^([^\w\u0900-\u097F\u0600-\u06FF]*)(.*?)([^\w\u0900-\u097F\u0600-\u06FF]*)$', tok or "")
    if not m:
        return "", tok, ""
    return m.group(1), m.group(2), m.group(3)


def _phonetic_skeleton(latin_or_hindi: str) -> str:
    """Rough consonant-skeleton similarity key to distinguish spelling fixes vs word replacements."""
    s = str(latin_or_hindi or "").lower().strip()
    s = re.sub(r"[aeiouyh]", "", s)
    s = re.sub(r"([a-z])\1+", r"\1", s)
    return s


def _default_state() -> Dict[str, Any]:
    return {"version": 1, "hindi_to_hinglish": {}, "hinglish_to_hindi": {}}


def _load_state() -> Dict[str, Any]:
    global _STATE_CACHE
    with _LOCK:
        if _STATE_CACHE is not None:
            return _STATE_CACHE
        if CROSS_LEARNING_FILE.exists():
            try:
                raw = json.loads(CROSS_LEARNING_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    st = {
                        "version": 1,
                        "hindi_to_hinglish": dict(raw.get("hindi_to_hinglish") or {}),
                        "hinglish_to_hindi": dict(raw.get("hinglish_to_hindi") or {}),
                    }
                    _STATE_CACHE = st
                    return st
            except Exception as exc:
                print(f"[CROSS-LEARN-WARN] Could not read {CROSS_LEARNING_FILE}: {exc}")
        _STATE_CACHE = _default_state()
        return _STATE_CACHE


def _save_state(st: Dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CROSS_LEARNING_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(CROSS_LEARNING_FILE)


def get_cross_learned_summary() -> Dict[str, Any]:
    st = _load_state()
    return {
        "hindi_to_hinglish_count": len(st["hindi_to_hinglish"]),
        "hinglish_to_hindi_count": len(st["hinglish_to_hindi"]),
        "hindi_to_hinglish": dict(st["hindi_to_hinglish"]),
        "hinglish_to_hindi": dict(st["hinglish_to_hindi"]),
    }


def _push_pair_to_runtime_engines(hindi_word: str, hinglish_word: str, teach_reverse_to_hindi: bool = True) -> None:
    """Syncs newly cross-learned words into hinglish_engine runtime lexicon immediately."""
    try:
        from backend import hinglish_engine as he

        hi_clean = _nfc(hindi_word)
        hg_clean = re.sub(r"\s+", " ", (hinglish_word or "").strip())
        hg_low = hg_clean.lower()
        if teach_reverse_to_hindi and hi_clean and hg_low and re.fullmatch(r"[a-z][a-z\-]{1,40}", hg_low):
            # Honor hard-'ज' vs explicit-'ज़' lock
            if ("j" in hg_low and "z" not in hg_low and _has_hi_z(hi_clean)) or (
                not _has_hi_z(hi_clean) and "ज" in hi_clean and "z" in hg_low
            ):
                pass
            else:
                he.FULL_HINGLISH_LEXICON[hg_low] = hi_clean
                if "-" not in hg_low:
                    he.refresh_user_phonetic_overrides({hg_low: hi_clean})
        with he._CACHE_LOCK:
            he._LINE_CACHE.clear()
    except Exception:
        pass


def learn_hindi_hinglish_pair(
    hindi_word: str,
    hinglish_word: str,
    *,
    note: str = "Cross-learned Hindi <-> Hinglish reciter pair",
    teach_hinglish_to_hindi: bool = True,
    persist: bool = True,
) -> Optional[Dict[str, str]]:
    """
    Stores a verified Hindi <-> Hinglish reciter pair safely while respecting
    the locked hard-'ज' (`j`) vs explicit-'ज़' (`z`) distinction.
    """
    hi_clean = _nfc(hindi_word)
    hg_clean = re.sub(r"\s+", " ", (hinglish_word or "").strip())
    if not hi_clean or not hg_clean:
        return None
    if not _HAS_DEV_RE.search(hi_clean) or not _HAS_LATIN_RE.search(hg_clean):
        return None
    # Prevent half-typed single bare Devanagari consonants (e.g. 'ब' while typing 'बे-रहम') from poisoning syllables
    if len(hi_clean) == 1 and re.fullmatch(r"[\u0915-\u0939]", hi_clean):
        return None
    if len(hi_clean.split()) > 4 or len(hg_clean.split()) > 5:
        return None

    hg_low = hg_clean.lower()
    # Respect hard-J vs Z invariant
    if "\u091c" in hi_clean and not _has_hi_z(hi_clean) and "z" in hg_low:
        return None
    if _has_hi_z(hi_clean) and "j" in hg_low and "z" not in hg_low:
        return None

    now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
    with _LOCK:
        st = _load_state()
        prev_rec = st["hindi_to_hinglish"].get(hi_clean) or {}
        st["hindi_to_hinglish"][hi_clean] = {
            "hindi": hi_clean,
            "hinglish": hg_clean,
            "note": note,
            "hits": int(prev_rec.get("hits") or 0) + 1,
            "updated_at": now_iso,
        }
        if teach_hinglish_to_hindi and re.fullmatch(r"[a-z][a-z\s\-']{1,40}", hg_low):
            prev_rev = st["hinglish_to_hindi"].get(hg_low) or {}
            st["hinglish_to_hindi"][hg_low] = {
                "hinglish": hg_clean,
                "hindi": hi_clean,
                "hits": int(prev_rev.get("hits") or 0) + 1,
                "updated_at": now_iso,
            }
        if persist:
            _save_state(st)

    _push_pair_to_runtime_engines(hi_clean, hg_clean, teach_reverse_to_hindi=teach_hinglish_to_hindi)
    return {"hindi": hi_clean, "hinglish": hg_clean, "note": note}


def apply_cross_learned_hinglish(text: str, *, for_en_in: bool = False) -> str:
    """
    Applies cross-learned Hindi -> Hinglish mappings (and curated reciter-friendly spellings)
    over Devanagari tokens while respecting Longest-First Unicode word boundaries.
    """
    clean = _nfc(text)
    if not clean or not _HAS_DEV_RE.search(clean):
        return clean

    st = _load_state()
    combined: Dict[str, str] = dict(RECITER_FRIENDLY_HINGLISH_MAP)
    for k, rec in (st.get("hindi_to_hinglish") or {}).items():
        if isinstance(rec, dict) and rec.get("hinglish"):
            combined[_nfc(k)] = str(rec["hinglish"]).strip()

    if for_en_in:
        # Remove plain en-IN homographs if already handled downstream; convert `-e-` izafat to smooth ' ay '
        combined_norm = {
            k: re.sub(r"([A-Za-z])-e-([A-Za-z])", r"\1 ay \2", v)
            for k, v in combined.items()
        }
    else:
        combined_norm = combined

    ordered_keys = sorted(combined_norm.keys(), key=len, reverse=True)
    out = clean
    for hi_key in ordered_keys:
        if hi_key in out:
            pat = re.compile(f"{_UNICODE_BOUNDARY_L}{re.escape(hi_key)}{_UNICODE_BOUNDARY_R}")
            out = pat.sub(lambda _m, rep=combined_norm[hi_key]: rep, out)
    return out


def hindi_to_reciter_hinglish_token(dev_token: str, *, for_en_in: bool = False, ignore_auto_learned: bool = False) -> str:
    """Converts a single Devanagari word/token into reciter-friendly Hinglish."""
    tok = _nfc(dev_token)
    if not tok or not _HAS_DEV_RE.search(tok):
        return tok

    # 1. Check Pronunciation Memory overrides first if mapped to Latin/Devanagari
    try:
        from backend.phonetic_memory import apply_pronunciation_memory
        mem_out, _ = apply_pronunciation_memory(tok, increment_usage=False)
        if mem_out and not _HAS_DEV_RE.search(mem_out):
            return mem_out.strip()
        if mem_out and mem_out != tok:
            tok = _nfc(mem_out)
    except Exception:
        pass

    # 2. Check cross-learned + curated reciter-friendly map
    st = _load_state()
    learned_rec = (st.get("hindi_to_hinglish") or {}).get(tok)
    if isinstance(learned_rec, dict) and learned_rec.get("hinglish"):
        note_str = str(learned_rec.get("note") or "")
        is_manual_rec = ("Hinglish reciter edit" in note_str) or ("Reciter-friendly" in note_str) or ("Manual" in note_str)
        if not ignore_auto_learned or is_manual_rec:
            val = str(learned_rec["hinglish"]).strip()
            return re.sub(r"([A-Za-z])-e-([A-Za-z])", r"\1 ay \2", val) if for_en_in else val

    if tok in RECITER_FRIENDLY_HINGLISH_MAP:
        val = RECITER_FRIENDLY_HINGLISH_MAP[tok]
        return re.sub(r"([A-Za-z])-e-([A-Za-z])", r"\1 ay \2", val) if for_en_in else val

    # 3. Check if Devanagari has an explicit syllable hyphen (`ख़ा-मो-शी` -> `khaa-mo-shee`, `मुसल-सल` -> `musal-sal`)
    if "-" in tok and "-ए-" not in tok and "-ओ-" not in tok:
        parts = [hindi_to_reciter_hinglish_token(p, for_en_in=for_en_in) for p in tok.split("-") if p.strip()]
        if parts:
            return "-".join(parts)

    # 4. EN_IN map + fixed devanagari_to_roman_hinglish
    from backend.phonetic_trainer import EN_IN_INDIAN_ROMAN_MAP
    from backend.processor import devanagari_to_roman_hinglish

    if tok in EN_IN_INDIAN_ROMAN_MAP:
        rom = EN_IN_INDIAN_ROMAN_MAP[tok]
        return rom if for_en_in else re.sub(r"\b([a-z]+)\s+ay\s+([a-z]+)\b", r"\1-e-\2", rom)

    rom = devanagari_to_roman_hinglish(tok)
    # Polish awkward Hinglish clusters for reciters without losing hard-J vs Z distinction
    rom = re.sub(r"\b([a-z]*)q([rl])", r"\1qa\2", rom)
    rom = re.sub(r"([^aeiou])aa$", r"\1aa", rom)
    return rom


def _reciter_hinglish_line_from_hindi(hindi_line: str) -> str:
    clean = _nfc(hindi_line)
    if not clean:
        return ""
    tokens = re.split(r"(\s+)", clean)
    rebuilt: List[str] = []
    for raw_tok in tokens:
        if not raw_tok or raw_tok.isspace():
            rebuilt.append(raw_tok)
            continue
        lead, core, trail = _strip_punct(raw_tok)
        trail = trail.replace("।", ".").replace("۔", ".").replace("،", ",").replace("؟", "?")
        lead = lead.replace("،", ",")
        if core and _HAS_DEV_RE.search(core):
            rom_core = hindi_to_reciter_hinglish_token(core, for_en_in=False)
            rebuilt.append(f"{lead}{rom_core}{trail}")
        else:
            rebuilt.append(f"{lead}{core}{trail}")
    return "".join(rebuilt).replace("।", ".").strip()


def _merge_line_edits_hindi_to_hinglish(
    prev_hi: str,
    cur_hi: str,
    prev_hg: str,
    *,
    learn_pairs: bool = True,
) -> Tuple[str, List[Dict[str, str]]]:
    """
    Synchronizes edits made in Hindi (`prev_hi -> cur_hi`) back into the paired Hinglish line
    (`prev_hg`), preserving untouched Hinglish words while updating changed words (including
    nuqta, matra, and gemination edits) with reciter-friendly Hinglish spellings and
    cross-learning incremental pairs.
    """
    if not prev_hg.strip() or not prev_hi.strip():
        return _reciter_hinglish_line_from_hindi(cur_hi), []

    hi_old = [t for t in prev_hi.strip().split() if t]
    hi_new = [t for t in cur_hi.strip().split() if t]
    hg_old = [t for t in prev_hg.strip().split() if t]

    if not hi_old or not hi_new:
        return _reciter_hinglish_line_from_hindi(cur_hi), []

    sm = difflib.SequenceMatcher(a=hi_old, b=hi_new, autojunk=False)
    opcodes = sm.get_opcodes()
    changed_tokens = sum((j2 - j1) for tag, _i1, _i2, j1, j2 in opcodes if tag in ("insert", "replace"))
    # Avoid batch-poisoning vocabulary when user pastes an entirely different line/poem
    allow_auto_learn = bool(learn_pairs and changed_tokens <= max(2, len(hi_new) // 2))

    # Even if pre-edit token counts differed (e.g. hyphen/space split), detect & learn word edits
    if len(hi_old) != len(hg_old):
        learned_mismatch: List[Dict[str, str]] = []
        if allow_auto_learn:
            for tag, _i1, _i2, j1, j2 in opcodes:
                if tag in ("insert", "replace"):
                    for nt in hi_new[j1:j2]:
                        _, new_core, _ = _strip_punct(nt)
                        if new_core and _HAS_DEV_RE.search(new_core) and len(new_core) >= 2:
                            conv = hindi_to_reciter_hinglish_token(new_core, ignore_auto_learned=True)
                            if _HAS_LATIN_RE.search(conv):
                                item = learn_hindi_hinglish_pair(new_core, conv, note="Cross-synced Hindi word change")
                                if item:
                                    learned_mismatch.append(item)
        return _reciter_hinglish_line_from_hindi(cur_hi), learned_mismatch

    merged: List[str] = []
    learned: List[Dict[str, str]] = []

    for tag, i1, i2, j1, j2 in opcodes:
        if tag == "equal":
            merged.extend(hg_old[i1:i2])
        elif tag == "delete":
            continue
        elif tag == "insert":
            for t in hi_new[j1:j2]:
                lead, core, trail = _strip_punct(t)
                trail = trail.replace("।", ".").replace("،", ",").replace("؟", "?")
                conv = hindi_to_reciter_hinglish_token(core) if _HAS_DEV_RE.search(core) else core
                merged.append(f"{lead}{conv}{trail}")
                if allow_auto_learn and _HAS_DEV_RE.search(core) and len(core) >= 2 and _HAS_LATIN_RE.search(conv):
                    item = learn_hindi_hinglish_pair(core, conv, note="Cross-synced inserted Hindi word")
                    if item:
                        learned.append(item)
        elif tag == "replace":
            old_slice = hi_old[i1:i2]
            new_slice = hi_new[j1:j2]
            hg_slice = hg_old[i1:i2]
            for idx, nt in enumerate(new_slice):
                lead, new_core, trail = _strip_punct(nt)
                trail = trail.replace("।", ".").replace("،", ",").replace("؟", "?")
                if not new_core or not _HAS_DEV_RE.search(new_core):
                    merged.append(f"{lead}{new_core}{trail}")
                    continue

                old_core = _strip_punct(old_slice[idx])[1] if idx < len(old_slice) else ""
                old_hg_core = _strip_punct(hg_slice[idx])[1] if idx < len(hg_slice) else ""

                # Always update the Hinglish side when the Hindi token actually changed (nuqta, matra, spelling)
                rec_hg = hindi_to_reciter_hinglish_token(new_core, ignore_auto_learned=(old_core != new_core))
                if old_core != new_core and old_hg_core and rec_hg.lower() == old_hg_core.lower():
                    # Re-derive phonetically if a stale cached pair returned the pre-edit Hinglish form
                    rec_hg = hindi_to_reciter_hinglish_token(new_core, ignore_auto_learned=True)

                merged.append(f"{lead}{rec_hg}{trail}")
                if allow_auto_learn and len(new_core) >= 2 and _HAS_LATIN_RE.search(rec_hg):
                    note_txt = (
                        f"Cross-learned Hindi fix ({old_core} -> {new_core})"
                        if (old_core and old_core != new_core)
                        else "Cross-synced Hindi word change"
                    )
                    item = learn_hindi_hinglish_pair(new_core, rec_hg, note=note_txt)
                    if item:
                        learned.append(item)

    return re.sub(r"[ \t]+", " ", " ".join(merged)).strip(), learned


def convert_hindi_to_hinglish_and_urdu(
    hindi_text: str,
    *,
    previous_hindi: str = "",
    hinglish_text: str = "",
    learn: bool = True,
) -> Dict[str, Any]:
    """
    Converts/syncs Hindi Devanagari text -> reciter-friendly Hinglish + Urdu Nastaliq.
    Aligns both lines and words via SequenceMatcher so unchanged lines/words remain intact
    even when lines are added or edited, while changed Hindi words update & cross-learn.
    """
    from backend.processor import devanagari_to_urdu_script
    from backend.reader_accent import apply_poetic_pauses, canonicalize_poetic_devanagari

    raw_hi_lines = (hindi_text or "").splitlines()
    prev_hi_lines = (previous_hindi or "").splitlines()
    prev_hg_lines = (hinglish_text or "").splitlines()

    use_line_diff = bool(previous_hindi.strip() and hinglish_text.strip() and len(prev_hi_lines) == len(prev_hg_lines))

    out_hinglish_lines: List[str] = [""] * len(raw_hi_lines)
    out_urdu_lines: List[str] = [""] * len(raw_hi_lines)
    all_learned: List[Dict[str, str]] = []

    if use_line_diff:
        norm_prev = [_nfc(ln) for ln in prev_hi_lines]
        norm_cur = [_nfc(ln) for ln in raw_hi_lines]
        line_sm = difflib.SequenceMatcher(a=norm_prev, b=norm_cur, autojunk=False)
        line_ops = line_sm.get_opcodes()
        equal_nonempty = sum(1 for tag, i1, i2, _j1, _j2 in line_ops if tag == "equal" and any(norm_prev[k] for k in range(i1, i2)))
        # If user pasted an entirely new multi-line poem with 0 matching lines and >1 line, don't force-diff unrelated poems
        is_unrelated_bulk_paste = (len(raw_hi_lines) > 1 and len(prev_hi_lines) > 1 and equal_nonempty == 0)

        if is_unrelated_bulk_paste:
            use_line_diff = False
        else:
            for tag, i1, i2, j1, j2 in line_ops:
                if tag == "equal":
                    for off in range(j2 - j1):
                        cur_idx = j1 + off
                        prev_idx = i1 + off
                        stripped = norm_cur[cur_idx]
                        out_hinglish_lines[cur_idx] = prev_hg_lines[prev_idx] if stripped else ""
                elif tag == "insert":
                    for cur_idx in range(j1, j2):
                        stripped = norm_cur[cur_idx]
                        out_hinglish_lines[cur_idx] = _reciter_hinglish_line_from_hindi(stripped) if stripped else ""
                elif tag == "replace":
                    span_old = i2 - i1
                    span_new = j2 - j1
                    for off in range(span_new):
                        cur_idx = j1 + off
                        stripped = norm_cur[cur_idx]
                        if not stripped:
                            out_hinglish_lines[cur_idx] = ""
                            continue
                        if off < span_old and norm_prev[i1 + off] and prev_hg_lines[i1 + off].strip():
                            hg_ln, line_learned = _merge_line_edits_hindi_to_hinglish(
                                norm_prev[i1 + off],
                                stripped,
                                prev_hg_lines[i1 + off],
                                learn_pairs=learn,
                            )
                            out_hinglish_lines[cur_idx] = hg_ln
                            all_learned.extend(line_learned)
                        else:
                            out_hinglish_lines[cur_idx] = _reciter_hinglish_line_from_hindi(stripped)

    for idx, hi_ln in enumerate(raw_hi_lines):
        stripped = _nfc(hi_ln)
        if not stripped:
            out_hinglish_lines[idx] = ""
            out_urdu_lines[idx] = ""
            continue
        if not use_line_diff:
            out_hinglish_lines[idx] = _reciter_hinglish_line_from_hindi(stripped)
        canon_hi = canonicalize_poetic_devanagari(stripped)
        ur_ln = devanagari_to_urdu_script(canon_hi).replace(",", "،")
        ur_ln = apply_poetic_pauses(ur_ln, script_type="urdu", insert_pauses=True)
        out_urdu_lines[idx] = ur_ln

    summary = get_cross_learned_summary()
    return {
        "success": True,
        "hinglish": "\n".join(out_hinglish_lines),
        "urdu": "\n".join(out_urdu_lines),
        "learned_pairs": all_learned,
        "cross_learned_count": summary["hindi_to_hinglish_count"],
    }


def learn_from_hinglish_edit(
    hindi_text: str,
    prev_hinglish: str,
    new_hinglish: str,
) -> Dict[str, Any]:
    """
    When user tweaks hard-to-read Hinglish spellings in the Hinglish side while
    Hindi verses exist on the opposite side, detects changed tokens (even across
    hyphen or space splits like `kash ma kash`) and cross-learns
    `hindi_word -> reciter_friendly_hinglish`.
    """
    hi_lines = (hindi_text or "").splitlines()
    old_lines = (prev_hinglish or "").splitlines()
    new_lines = (new_hinglish or "").splitlines()
    learned: List[Dict[str, str]] = []

    if len(hi_lines) == len(old_lines) == len(new_lines):
        for hi_ln, old_hg, new_hg in zip(hi_lines, old_lines, new_lines):
            hi_toks = [t for t in _nfc(hi_ln).split() if t]
            old_toks = [t for t in old_hg.strip().split() if t]
            new_toks = [t for t in new_hg.strip().split() if t]
            if not hi_toks or not old_toks or not new_toks:
                continue

            if len(hi_toks) == len(old_toks) == len(new_toks):
                for ht, ot, nt in zip(hi_toks, old_toks, new_toks):
                    _, hi_core, _ = _strip_punct(ht)
                    _, old_core, _ = _strip_punct(ot)
                    _, new_core, _ = _strip_punct(nt)
                    if (
                        hi_core
                        and new_core
                        and new_core != old_core
                        and _HAS_DEV_RE.search(hi_core)
                        and _HAS_LATIN_RE.search(new_core)
                    ):
                        item = learn_hindi_hinglish_pair(
                            hi_core,
                            new_core,
                            note="Cross-learned from Hinglish reciter edit",
                            teach_hinglish_to_hindi=True,
                        )
                        if item:
                            learned.append(item)
            elif len(hi_toks) == len(old_toks):
                sm = difflib.SequenceMatcher(a=old_toks, b=new_toks, autojunk=False)
                for tag, i1, i2, j1, j2 in sm.get_opcodes():
                    if tag == "replace" and (i2 - i1) == 1 and 1 <= (j2 - j1) <= 3:
                        _, hi_core, _ = _strip_punct(hi_toks[i1])
                        joined_new = " ".join(_strip_punct(tok)[1] for tok in new_toks[j1:j2]).strip()
                        if hi_core and joined_new and _HAS_DEV_RE.search(hi_core) and _HAS_LATIN_RE.search(joined_new):
                            item = learn_hindi_hinglish_pair(
                                hi_core,
                                joined_new,
                                note="Cross-learned from Hinglish reciter edit",
                                teach_hinglish_to_hindi=True,
                            )
                            if item:
                                learned.append(item)

    summary = get_cross_learned_summary()
    return {
        "success": True,
        "learned_pairs": learned,
        "cross_learned_count": summary["hindi_to_hinglish_count"],
    }


def apply_cross_learned_hinglish_to_hindi(text: str) -> Tuple[str, List[Dict[str, str]]]:
    """
    Applies cross-learned Hinglish -> Hindi pairs (including hyphenated reciter spellings
    like `be-qaraaree` -> `बेक़रारी`) so Hinglish -> Hindi translation improves continuously.
    """
    clean = str(text or "")
    if not clean or not _HAS_LATIN_RE.search(clean):
        return clean, []

    st = _load_state()
    rev_map = st.get("hinglish_to_hindi") or {}
    if not rev_map:
        return clean, []

    from backend.hinglish_engine import HOMOGRAPH_DEVANAGARI, _ENGLISH_GRAMMAR_ANCHORS, score_clause_hinglish

    is_hg_clause = score_clause_hinglish(clean)["is_hinglish"]
    out = clean
    hits: List[Dict[str, str]] = []
    ordered_keys = sorted(rev_map.keys(), key=len, reverse=True)
    for hg_low in ordered_keys:
        rec = rev_map.get(hg_low) or {}
        hi_val = _nfc(str(rec.get("hindi") or ""))
        if not hg_low or not hi_val:
            continue
        if not is_hg_clause and (hg_low in HOMOGRAPH_DEVANAGARI or hg_low in _ENGLISH_GRAMMAR_ANCHORS):
            continue
        pat = re.compile(f"{_UNICODE_BOUNDARY_L}{re.escape(hg_low)}{_UNICODE_BOUNDARY_R}", re.IGNORECASE)
        if pat.search(out):
            out = pat.sub(lambda _m, rep=hi_val: rep, out)
            hits.append({"hinglish": hg_low, "hindi": hi_val})
    return out, hits
