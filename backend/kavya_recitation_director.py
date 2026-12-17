"""
Kavya Poetic Structure & Taht-ul-Lafz Recitation Director Engine.

Mirrors `lib/poetry/recitation-director.ts` cleanly in the Python backend:
- Auto-detects poetic form: 2-line Sher/Ghazal couplets (with radif + qafiya detection across 4+ lines),
  4-line Qataa/Rubai (650ms anticipatory pause before Line 4 punchline), and free-verse Nazm
  (1800ms-2200ms blank-line stanza breaks).
- Computes Lyric Soprano line- & clause-level prosody envelopes centered on Kavya's
  Soprano baseline (`0.91x / +4Hz` in `taht_ul_lafz`, `0.87x / +3Hz` in `shab_e_mehfil`,
  `0.93x / +4.5Hz` in `kavi_sammelan`, always clamped within `[+2Hz, +6Hz]` by default).
- Marks tender words (Intimacy over Volume), turning-word & ellipsis/dash micro-pauses
  (180ms-300ms waqfa), final qafiya+radif landing deceleration (`0.85x-0.87x`, `+2.5Hz`),
  and optional Mehfil Emphasis soft repeat (`450ms` pause before repeating softer & slower).
- Emits multi-provider compatible structures: XML-escaped Azure SSML, Edge-TTS neural units,
  Gemini-TTS / Chirp 3 HD prompt+segments, ElevenLabs / Sarvam / Local Veena timed units.
"""

from __future__ import annotations

import html
import re
import unicodedata
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.emotion_engine import (
    EMOTION_INTENSITY_SCALES,
    KAVYA_SIGNATURE_EQ_FILTERS,
    compute_kavya_signature_prosody,
    resolve_emotion_key,
)
from backend.kavya_director_prompt import (
    build_kavya_director_system_prompt,
    get_kavya_recitation_style_preset,
    resolve_kavya_recitation_style,
)
from backend.kavya_talaffuz import normalize_kavya_talaffuz

# Tender words for Rule 3 (Emotional Restraint: intimacy over volume — softer, clearer, unhurried)
KAVYA_TENDER_WORDS = frozenset({
    "ख़ामोशी", "ख़ामोश", "ख़ामोशियाँ", "खामोशी",
    "इंतज़ार", "इंतजार",
    "तन्हाई", "तनहाई", "तन्हा",
    "याद", "यादें", "यादों",
    "दर्द", "दर्दे-दिल", "शबे-ग़म", "शामे-ग़म", "दिले-नादाँ", "दिले-नादान", "ग़मे-दिल",
    "मोहब्बत", "मुहब्बत", "इश्क़",
    "रात", "रातें", "रातों", "शब",
    "वक़्त", "ग़म", "अश्क़", "आँसू", "ख़्वाब", "ख़्वाबों",
    "khamoshi", "intezaar", "tanhai", "yaad", "dard", "mohabbat", "raat", "waqt",
})

# Poetic turning words for Rule 4 (Natural Micro-Pauses: 180ms-300ms waqfa breath before pivots)
_TURNING_WORDS_SINGLE = (
    "मगर", "लेकिन", "शायद", "क्योंकि", "क्यूँकि", "काश", "बस", "पर",
    "magar", "lekin", "shayad", "kyunki", "kaash", "bas", "par",
)
_TURNING_PHRASES = (
    "फिर भी",
    "phir bhi",
)

_TOKEN_RE = re.compile(r"[\w\u0900-\u0963\u0966-\u097F\u0620-\u065F\u066E-\u06D3\u06D5-\u06FF'\u2019\u02BC-]+")
_END_PUNCT_RE = re.compile(r"[\s।॥۔.,!?;:'\"…—–-]+$")
_WORD_ONLY_RE = re.compile(r"[^\w\u0900-\u0963\u0966-\u097F\u0620-\u065F\u066E-\u06D3\u06D5-\u06FF-]+")


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text or "")


def _clean_word_token(tok: str) -> str:
    return _WORD_ONLY_RE.sub("", _nfc(tok)).strip()


def _extract_words(line: str) -> List[str]:
    return [w for w in (_clean_word_token(m.group(0)) for m in _TOKEN_RE.finditer(line or "")) if w]


def extract_tender_words(line: str) -> List[str]:
    found: List[str] = []
    seen = set()
    for w in _extract_words(line):
        lw = w.lower()
        if (w in KAVYA_TENDER_WORDS or lw in KAVYA_TENDER_WORDS) and w not in seen:
            seen.add(w)
            found.append(w)
    return found


def find_turning_word_splits(line: str) -> List[Dict[str, Any]]:
    """
    Identifies authentic poetic turning-word positions (magar, lekin, phir bhi, shayad, bas,
    kyunki, kaash, par) inside a line where >= 2 spoken words precede the pivot and >= 1 follows,
    so a delicate 180ms-300ms breath pause sounds expressive rather than choppy.
    """
    text = _nfc(line).strip()
    if not text:
        return []
    matches: List[Tuple[int, str]] = []
    all_pivots = list(_TURNING_PHRASES) + list(_TURNING_WORDS_SINGLE)
    pat = re.compile(
        r"(?<![\w\u0900-\u0963\u0966-\u097F\u0620-\u065F\u066E-\u06D3\u06D5-\u06FF-])("
        + "|".join(re.escape(p) for p in all_pivots)
        + r")(?![\w\u0900-\u0963\u0966-\u097F\u0620-\u065F\u066E-\u06D3\u06D5-\u06FF-])",
        re.IGNORECASE,
    )
    splits: List[Dict[str, Any]] = []
    for m in pat.finditer(text):
        left = text[: m.start()].strip()
        right = text[m.start() :].strip()
        left_words = _extract_words(left)
        right_words = _extract_words(right)
        # Skip single "पर" when clearly used as locative postposition ("दिल पर", "रास्ते पर") vs leading conjunction ("पर वोह...")
        tok = m.group(1)
        if tok == "पर":
            preceded_by_punct = bool(re.search(r"[,;—–…\.]$", left))
            if not preceded_by_punct:
                continue
        # Only pause before conjunction/turn when substantial clause precedes & follows
        if len(left_words) >= 2 and len(right_words) >= 2:
            splits.append({"offset": m.start(), "word": tok})
            matches.append((m.start(), tok))
    return splits


def _split_line_at_turning_and_caesura(line: str, pivot_pause_ms: int = 220, caesura_pause_ms: int = 350) -> List[Dict[str, Any]]:
    """
    Splits a single poetic line only at genuine explicit ellipses (... / …), dashes (— / –),
    or verified turning-word boundaries (`find_turning_word_splits`) so mid-phrase breaths stay
    natural (`180-300ms` before pivots, `350ms` on ellipses/dashes).
    """
    work = _nfc(line).strip()
    if not work:
        return []

    events: List[Tuple[int, int, str, int]] = []  # (start, end, kind, pause_ms)
    for m in re.finditer(r"\s*(?:\.{3,}|…|[—–])\s*", work):
        events.append((m.start(), m.end(), "caesura", caesura_pause_ms))
    for sp in find_turning_word_splits(work):
        off = int(sp["offset"])
        if not any(abs(off - ev[0]) <= 3 or (ev[0] <= off <= ev[1]) for ev in events):
            events.append((off, off, "turning_word", pivot_pause_ms))
    events.sort(key=lambda x: x[0])

    if not events:
        return [{"text": work, "pause_after_ms": 0, "pause_type": None}]

    segments: List[Dict[str, Any]] = []
    cursor = 0
    for start, end, kind, p_ms in events:
        chunk = work[cursor:start].strip()
        if chunk:
            segments.append({"text": chunk, "pause_after_ms": p_ms, "pause_type": kind})
        cursor = end
    tail = work[cursor:].strip()
    if tail:
        segments.append({"text": tail, "pause_after_ms": 0, "pause_type": None})
    elif segments:
        segments[-1]["pause_after_ms"] = 0
        segments[-1]["pause_type"] = None
    return segments


def _detect_radif_and_qafiya(couplets: List[Tuple[str, Optional[str]]]) -> Dict[str, Any]:
    """
    Detects shared trailing end-refrain (`radif`) and preceding rhyming words (`qafiya`) across
    2+ couplets' second lines (`misra_e_sani`), or falls back to closing tail words on single shers.
    """
    sani_words_list = [_extract_words(sani) for _, sani in couplets if sani]
    if len(sani_words_list) < 2:
        tail = sani_words_list[0][-2:] if (sani_words_list and len(sani_words_list[0]) >= 3) else (sani_words_list[0][-1:] if sani_words_list else [])
        return {
            "radif_tokens": tail[-1:] if tail else [],
            "radif_text": " ".join(tail[-1:]) if tail else "",
            "qafiya_words": tail[:1] if len(tail) >= 2 else [],
            "has_shared_radif": False,
        }

    # Find longest common suffix of trailing words across >= 2 couplets
    min_len = min(len(ws) for ws in sani_words_list)
    common_rev: List[str] = []
    for k in range(1, min(min_len, 4) + 1):
        candidates = [ws[-k] for ws in sani_words_list]
        if len(set(candidates)) == 1:
            common_rev.append(candidates[0])
        elif len(couplets) >= 3:
            # Allow 1 outlier couplet in multi-couplet ghazal if majority matches identically
            most_common = max(set(candidates), key=candidates.count)
            if candidates.count(most_common) >= max(2, len(candidates) - 1):
                common_rev.append(most_common)
            else:
                break
        else:
            break

    radif_tokens = list(reversed(common_rev))
    qafiya_words: List[str] = []
    r_len = len(radif_tokens)
    for ws in sani_words_list:
        q_idx = len(ws) - r_len - 1
        if 0 <= q_idx < len(ws):
            qafiya_words.append(ws[q_idx])
    return {
        "radif_tokens": radif_tokens,
        "radif_text": " ".join(radif_tokens),
        "qafiya_words": qafiya_words,
        "has_shared_radif": bool(radif_tokens),
    }


def detect_kavya_poetic_form(
    normalized_text: str,
) -> Dict[str, Any]:
    """
    Auto-detects poetic form (`ghazal` | `qataa` | `nazm`) from line grouping,
    stanza breaks, punctuation cadence, and shared couplet radif.
    """
    cleaned = _nfc(normalized_text or "").replace("\r\n", "\n").strip()
    if not cleaned:
        return {"poem_form": "ghazal", "stanzas": [], "flat_lines": [], "radif_info": _detect_radif_and_qafiya([])}

    stanza_blocks = [b.strip() for b in re.split(r"\n\s*\n+", cleaned) if b.strip()]
    stanzas: List[List[str]] = []
    for blk in stanza_blocks:
        lines = [l.strip() for l in blk.splitlines() if l.strip()]
        if lines:
            stanzas.append(lines)

    flat_lines: List[Tuple[int, int, str]] = []
    for s_idx, s_lines in enumerate(stanzas):
        for l_idx, l_txt in enumerate(s_lines):
            flat_lines.append((s_idx, l_idx, l_txt))

    total_lines = len(flat_lines)
    if total_lines <= 2:
        couplets = [(flat_lines[0][2], flat_lines[1][2] if total_lines == 2 else None)]
        return {
            "poem_form": "ghazal",
            "stanzas": stanzas,
            "flat_lines": flat_lines,
            "radif_info": _detect_radif_and_qafiya(couplets),
        }

    # Multi-stanza 2-line couplets -> Ghazal
    if len(stanzas) >= 2 and all(len(s) == 2 for s in stanzas):
        couplets = [(s[0], s[1]) for s in stanzas]
        return {
            "poem_form": "ghazal",
            "stanzas": stanzas,
            "flat_lines": flat_lines,
            "radif_info": _detect_radif_and_qafiya(couplets),
        }

    # Multi-stanza uneven or >=3-line stanzas -> Free-verse Nazm
    if len(stanzas) >= 2 and any(len(s) != 2 for s in stanzas):
        return {
            "poem_form": "nazm",
            "stanzas": stanzas,
            "flat_lines": flat_lines,
            "radif_info": {"radif_tokens": [], "radif_text": "", "qafiya_words": [], "has_shared_radif": False},
        }

    # Single stanza of 4 lines: check shared couplet radif (L2 == L4 end words) or alternating comma/viram pairs
    if len(stanzas) == 1 and total_lines == 4:
        l1, l2, l3, l4 = stanzas[0]
        couplet_pair_test = _detect_radif_and_qafiya([(l1, l2), (l3, l4)])
        alternating_punct_pairs = l2.endswith(("।", "!", "?")) and l3.endswith((",", "…", "...")) and l4.endswith(("।", "!", "?"))
        # Check whether L1 and L2 rhyme (AABA rubai) vs (ABCB qataa)
        if couplet_pair_test["has_shared_radif"] or alternating_punct_pairs:
            return {
                "poem_form": "ghazal",
                "stanzas": stanzas,
                "flat_lines": flat_lines,
                "radif_info": couplet_pair_test,
            }
        return {
            "poem_form": "qataa",
            "stanzas": stanzas,
            "flat_lines": flat_lines,
            "radif_info": {"radif_tokens": [], "radif_text": "", "qafiya_words": [], "has_shared_radif": False},
        }

    # Even number of lines >= 4 in single stanza -> check shared couplet radif
    if len(stanzas) == 1 and total_lines % 2 == 0 and total_lines >= 4:
        couplets = [(stanzas[0][i], stanzas[0][i + 1]) for i in range(0, total_lines, 2)]
        radif_test = _detect_radif_and_qafiya(couplets)
        if radif_test["has_shared_radif"]:
            return {
                "poem_form": "ghazal",
                "stanzas": stanzas,
                "flat_lines": flat_lines,
                "radif_info": radif_test,
            }

    return {
        "poem_form": "nazm",
        "stanzas": stanzas,
        "flat_lines": flat_lines,
        "radif_info": {"radif_tokens": [], "radif_text": "", "qafiya_words": [], "has_shared_radif": False},
    }


def _split_sani_opening_and_landing(line_text: str, radif_info: Dict[str, Any]) -> Tuple[str, str, str]:
    """
    Separates a Misra-e-Sani line into `(opening_clause, landing_tail, qafiya_word)` where
    `landing_tail` contains the final qafiya + radif (or closing 1-2 poetic words when short)
    so SSML and WordBoundary post-processing can ease cadence by `-5%` to `-8%` entering it.
    """
    txt = _nfc(line_text).strip()
    words = _extract_words(txt)
    if len(words) < 3:
        return txt, "", ""

    radif_tokens = list(radif_info.get("radif_tokens") or [])
    r_len = len(radif_tokens)
    tail_word_count = min(max(1, r_len + 1) if r_len > 0 else 2, max(1, len(words) - 1))

    # Locate start index in `txt` of `tail_word_count`th word from the end
    matches = list(_TOKEN_RE.finditer(txt))
    if len(matches) <= tail_word_count:
        return txt, "", ""

    split_match = matches[-tail_word_count]
    qafiya_word = _clean_word_token(split_match.group(0))
    opening = txt[: split_match.start()].strip()
    landing = txt[split_match.start() :].strip()
    return opening, landing, qafiya_word


def _pick_key_repeat_fragment(misra_text: str) -> Tuple[str, bool]:
    """
    When Mehfil Emphasis mode is ON, selects either a poignant opening half-line
    (if comma/dash/long misra >= 8 words) or the full misra for the soft 450ms repeat.
    """
    txt = _nfc(misra_text).strip()
    words = _extract_words(txt)
    if len(words) >= 8:
        comma_parts = [p.strip() for p in re.split(r"\s*[,—–]\s*", txt) if p.strip()]
        if len(comma_parts) >= 2 and len(_extract_words(comma_parts[0])) >= 3:
            return f"{comma_parts[0]}...", True
    return txt, False


def _format_rate(rate_pct: int) -> str:
    clamped = max(-35, min(20, int(round(rate_pct))))
    return f"{clamped:+d}%"


def _format_pitch_ssml(pitch_val: float) -> str:
    clamped = max(-6.0, min(10.0, float(pitch_val)))
    if abs(clamped - round(clamped)) < 0.05:
        return f"{int(round(clamped)):+d}Hz"
    return f"{clamped:+.1f}Hz"


def _format_pitch_edge(pitch_val: float) -> str:
    clamped = max(-6, min(10, int(round(float(pitch_val)))))
    return f"{clamped:+d}Hz"


def _format_vol(vol_pct: int) -> str:
    clamped = max(-18, min(15, int(round(vol_pct))))
    return f"{clamped:+d}%"


def build_kavya_line_ssml(
    line_spec: Dict[str, Any],
    *,
    voice_name: str = "hi-IN-SwaraNeural",
    express_style: Optional[str] = "empathetic",
    xml_document: bool = True,
) -> str:
    """
    Generates valid, XML-escaped SSML for a single directed line / clause:
    - Encodes `<break>` tags (`180-300ms` turning-word waqfa, `350ms` ellipses/dashes).
    - Wraps tender words (`ख़ामोशी`, `इंतज़ार`, `तन्हाई`, etc.) in gentle low-volume intimacy.
    - Nests `<prosody>` slowdown (`-5% to -8%`, `+2.5Hz`, gentle volume) on final *qafiya + radif* landing.
    """
    rate_str = str(line_spec.get("ssml_rate_str") or line_spec.get("rate_str") or "-9%")
    pitch_str = str(line_spec.get("ssml_pitch_str") or line_spec.get("pitch_str") or "+4Hz")
    vol_str = str(line_spec.get("vol_str") or "+0%")
    text = str(line_spec.get("text") or "").strip()
    opening = str(line_spec.get("opening_clause") or "").strip()
    landing = str(line_spec.get("landing_clause") or "").strip()
    tender_words = set(line_spec.get("tender_words") or [])
    pivot_ms = int(line_spec.get("pivot_pause_ms") or 220)
    caesura_ms = int(line_spec.get("caesura_pause_ms") or 350)

    def _render_span_with_restraint_and_waqfa(span_txt: str, *, include_waqfa: bool = True) -> str:
        sub_segs = _split_line_at_turning_and_caesura(span_txt, pivot_pause_ms=pivot_ms, caesura_pause_ms=caesura_ms) if include_waqfa else [{"text": span_txt, "pause_after_ms": 0}]
        chunks_out: List[str] = []
        for sg in sub_segs:
            raw_seg = str(sg.get("text") or "")
            if not tender_words:
                rendered = html.escape(raw_seg)
            else:
                # Highlight tender words gently without breaking XML escaping
                parts: List[str] = []
                last_end = 0
                pat = re.compile(
                    r"(?<![\w\u0900-\u0963\u0966-\u097F-])("
                    + "|".join(re.escape(tw) for tw in sorted(tender_words, key=len, reverse=True))
                    + r")(?![\w\u0900-\u0963\u0966-\u097F-])"
                )
                for m in pat.finditer(raw_seg):
                    if m.start() > last_end:
                        parts.append(html.escape(raw_seg[last_end:m.start()]))
                    parts.append(
                        f"<prosody rate='-4%' volume='-10%'>{html.escape(m.group(1))}</prosody>"
                    )
                    last_end = m.end()
                if last_end < len(raw_seg):
                    parts.append(html.escape(raw_seg[last_end:]))
                rendered = "".join(parts)
            chunks_out.append(rendered)
            p_after = int(sg.get("pause_after_ms") or 0)
            if p_after > 0:
                chunks_out.append(f"<break time='{p_after}ms'/>")
        return " ".join(c for c in chunks_out if c).strip()

    if landing and opening and line_spec.get("is_misra_e_sani"):
        open_markup = _render_span_with_restraint_and_waqfa(opening, include_waqfa=True)
        land_rate = str(line_spec.get("tail_rate_str") or "-14%")
        land_pitch = str(line_spec.get("tail_ssml_pitch_str") or "+2.5Hz")
        land_vol = str(line_spec.get("tail_vol_str") or "-5%")
        land_markup = _render_span_with_restraint_and_waqfa(landing, include_waqfa=False)
        inner_prosody = (
            f"<prosody rate='{rate_str}' pitch='{pitch_str}' volume='{vol_str}'>{open_markup} "
            f"<prosody rate='{land_rate}' pitch='{land_pitch}' volume='{land_vol}'>{land_markup}</prosody>"
            f"</prosody>"
        )
    else:
        body_markup = _render_span_with_restraint_and_waqfa(text, include_waqfa=True)
        inner_prosody = f"<prosody rate='{rate_str}' pitch='{pitch_str}' volume='{vol_str}'>{body_markup}</prosody>"

    if not xml_document:
        return inner_prosody

    clean_style = re.sub(r"[^a-zA-Z0-9_-]", "", str(express_style or "").strip())
    use_style = bool(clean_style and str(voice_name) == "hi-IN-SwaraNeural")
    if use_style:
        return (
            f"<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' "
            f"xmlns:mstts='https://www.w3.org/2001/mstts' xml:lang='hi-IN'>"
            f"<voice name='{html.escape(voice_name)}'>"
            f"<mstts:express-as style='{clean_style}'>{inner_prosody}</mstts:express-as>"
            f"</voice></speak>"
        )
    return (
        f"<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='hi-IN'>"
        f"<voice name='{html.escape(voice_name)}'>{inner_prosody}</voice></speak>"
    )


def build_kavya_ssml(plan: Dict[str, Any], *, voice_name: str = "hi-IN-SwaraNeural") -> str:
    """Renders the entire directed poetic timeline into a single inspectable XML SSML document."""
    body_parts: List[str] = []
    for u in plan.get("units") or []:
        utype = u.get("type")
        if utype == "phrase":
            body_parts.append(
                build_kavya_line_ssml(u, voice_name=voice_name, express_style="empathetic", xml_document=False)
            )
        elif utype == "pause":
            dur = max(80, min(3200, int(u.get("duration_ms") or 600)))
            body_parts.append(f"<break time='{dur}ms'/>")
    return (
        f"<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' "
        f"xmlns:mstts='https://www.w3.org/2001/mstts' xml:lang='hi-IN'>"
        f"<voice name='{html.escape(voice_name)}'>"
        f"<mstts:express-as style='empathetic'>{' '.join(body_parts)}</mstts:express-as>"
        f"</voice></speak>"
    )


def plan_kavya_recitation(
    raw_script: str,
    *,
    style_key: Optional[str] = "taht_ul_lafz",
    emotion_key: Optional[str] = "neutral",
    emotion_intensity: str = "balanced",
    manual_speed: Optional[float] = None,
    manual_pitch: Optional[int] = None,
    mehfil_emphasis: Optional[bool] = None,
    apply_memory: bool = True,
    increment_memory_usage: bool = False,
) -> Dict[str, Any]:
    """
    Executes Sections 1-3 cleanly for Kavya (`veena-kavya`):
      1. Normalizes script via `normalize_kavya_talaffuz` (NFC nuqta Devanagari, izafat linking, preserved punctuation).
      2. Detects poetic form (`ghazal` / `qataa` / `nazm`) & shared `radif` / `qafiya`.
      3. Builds line- & segment-level Soprano prosody envelope (`0.92x/+4Hz` ula -> `600ms`,
         `0.90x/+3.5Hz` sani opening -> `0.85x-0.87x/+2.5Hz` qafiya+radif landing -> `2400ms`,
         with optional `450ms` soft Mushaira repeat when `mehfil_emphasis=True`).
      4. Emits ordered `units` (direct-ready for Edge-TTS / Local Veena / Azure / ElevenLabs / Gemini-TTS)
         plus full inspectable `ssml` and `director_prompt`.
    """
    resolved_style = resolve_kavya_recitation_style(style_key)
    style_preset = get_kavya_recitation_style_preset(resolved_style)
    resolved_emo = resolve_emotion_key(emotion_key)
    emo_scale = EMOTION_INTENSITY_SCALES.get((emotion_intensity or "balanced").strip().lower(), 1.0)
    emphasis_on = bool(style_preset.get("allow_repeat_by_default", False) if mehfil_emphasis is None else mehfil_emphasis)

    talaffuz_res = normalize_kavya_talaffuz(
        raw_script,
        apply_memory=apply_memory,
        increment_memory_usage=increment_memory_usage,
    )
    norm_text = talaffuz_res["normalized_text"]
    form_info = detect_kavya_poetic_form(norm_text)
    poem_form = form_info["poem_form"]
    stanzas = form_info["stanzas"]
    radif_info = form_info["radif_info"]

    # Emotion-level modulation extracted cleanly relative to Kavya Soprano baseline
    # (never double-adding slider rate/pitch or style preset offsets)
    emo_p_ula = compute_kavya_signature_prosody(
        resolved_emo,
        emotion_intensity,
        is_misra_e_sani=False,
    )
    neut_p = compute_kavya_signature_prosody(
        "neutral",
        emotion_intensity,
        is_misra_e_sani=False,
    )
    eff_speed = float(manual_speed) if manual_speed is not None else float(style_preset["base_speed"])
    eff_pitch = int(round(manual_pitch)) if manual_pitch is not None else int(style_preset["base_pitch_hz"])
    user_rate_delta = int(round((eff_speed - float(style_preset["base_speed"])) * 100))
    user_pitch_delta = int(eff_pitch - int(style_preset["base_pitch_hz"]))
    emo_rate_delta = int(emo_p_ula.final_rate - neut_p.final_rate)
    emo_pitch_delta = int(emo_p_ula.final_pitch - neut_p.final_pitch)
    emo_vol_delta = int(round(emo_p_ula.vol_pct))

    def _clamp_pitch_val(val: float) -> float:
        if user_pitch_delta == 0:
            # Default Soprano contour always stays within [+2.0Hz, +6.0Hz]
            return max(2.0, min(6.0, val))
        return max(-6.0, min(10.0, val))

    flat_entries: List[Tuple[int, int, str]] = list(form_info["flat_lines"])
    total_lines = len(flat_entries)
    total_stanzas = len(stanzas)

    # Determine which single opening poignant misra gets the soft Mushaira repeat when `mehfil_emphasis=True`
    repeat_target_idx: Optional[int] = None
    if emphasis_on and total_lines >= 2:
        # Pick line 0 (opening misra-e-ula) or line of final couplet if single couplet; opening sher misra-e-ula is quintessential mushaira style
        repeat_target_idx = 0

    lines_meta: List[Dict[str, Any]] = []
    units: List[Dict[str, Any]] = []

    misra_pause_ms = int(style_preset["misra_pause_ms"])
    sher_pause_ms = int(style_preset["sher_pause_ms"])
    qataa_ant_ms = int(style_preset["qataa_anticipation_ms"])
    nazm_stanza_ms = int(style_preset["nazm_stanza_ms"])
    pivot_pause_ms = int(style_preset["pivot_pause_ms"])
    caesura_pause_ms = int(style_preset["caesura_pause_ms"])
    repeat_pause_ms = int(style_preset["repeat_pause_ms"])

    for idx, (s_idx, l_in_stanza, raw_line) in enumerate(flat_entries):
        stanza_len = len(stanzas[s_idx])
        is_last_line = idx == total_lines - 1
        is_last_in_stanza = l_in_stanza == stanza_len - 1
        has_next_line = not is_last_line

        if poem_form == "qataa":
            # Lines 1-3 build subtle progression; Line 4 is punchline after 650ms anticipatory pause
            is_sani = l_in_stanza == stanza_len - 1
            role = "qataa_punchline" if is_sani else f"qataa_build_{l_in_stanza + 1}"
            prog_rate = int(style_preset["ula_rate_pct"]) - (l_in_stanza if l_in_stanza < 3 else 3)
            line_rate_pct = prog_rate + user_rate_delta + emo_rate_delta
            line_pitch_f = _clamp_pitch_val(float(style_preset["ula_pitch_hz"] if not is_sani else 3.5) + user_pitch_delta + emo_pitch_delta * 0.5)
        elif poem_form == "nazm":
            is_sani = is_last_in_stanza or is_last_line
            role = "nazm_stanza_close" if is_sani else "nazm_verse"
            line_rate_pct = int(style_preset["sani_open_rate_pct"] if is_sani else style_preset["ula_rate_pct"]) + user_rate_delta + emo_rate_delta
            base_pf = float(3.5 if is_sani else style_preset["ula_pitch_hz"])
            line_pitch_f = _clamp_pitch_val(base_pf + user_pitch_delta + emo_pitch_delta * 0.5)
        else:
            # Ghazal / Sher paired couplets
            if stanza_len == 2:
                is_sani = l_in_stanza == 1
            else:
                is_sani = (idx % 2 == 1) or is_last_line
            role = "misra_e_sani" if is_sani else "misra_e_ula"
            base_rate_used = int(style_preset["sani_open_rate_pct"] if is_sani else style_preset["ula_rate_pct"])
            line_rate_pct = base_rate_used + user_rate_delta + emo_rate_delta
            base_pf = 3.5 if is_sani else float(style_preset["ula_pitch_hz"])
            line_pitch_f = _clamp_pitch_val(base_pf + user_pitch_delta + emo_pitch_delta * 0.5)

        # Ensure line punctuation reinforces open lift (Ula) vs soft settle (Sani) while preserving ? / ... / —
        line_clean = _nfc(raw_line).strip()
        if line_clean and not re.search(r"[?।!…]$|\.{2,}$", line_clean):
            core = re.sub(r"[,،।\.۔]+$", "", line_clean).strip()
            if not is_sani and has_next_line:
                line_clean = f"{core},"
            elif is_sani:
                line_clean = f"{core}।"

        opening_clause, landing_clause, qafiya_word = (
            _split_sani_opening_and_landing(line_clean, radif_info) if is_sani else (line_clean, "", "")
        )
        # Landing qafiya + radif curve: -5% to -8% extra slowdown (0.85x-0.87x in Taht-ul-Lafz) and +2.5Hz settled soprano
        tail_rate_pct = int(style_preset["sani_tail_rate_pct"]) + user_rate_delta + emo_rate_delta
        tail_pitch_raw = float(2.5 if style_preset["id"] != "kavi_sammelan" else 3.0) + user_pitch_delta + (emo_pitch_delta * 0.4)
        tail_pitch_f = _clamp_pitch_val(tail_pitch_raw)
        tail_vol_pct = max(-15, min(15, emo_vol_delta - 5))

        tender_words = extract_tender_words(line_clean)
        turning_splits = find_turning_word_splits(line_clean)

        # Determine trailing inter-line / inter-couplet / inter-stanza pause
        if is_last_line:
            pause_after_ms = 0
            pause_type = None
        elif poem_form == "qataa":
            if l_in_stanza == stanza_len - 2:
                pause_after_ms = qataa_ant_ms
                pause_type = "qataa_anticipation"
            elif is_last_in_stanza:
                pause_after_ms = sher_pause_ms
                pause_type = "sher"
            else:
                pause_after_ms = misra_pause_ms
                pause_type = "misra"
        elif poem_form == "nazm":
            if is_last_in_stanza:
                pause_after_ms = nazm_stanza_ms
                pause_type = "stanza"
            else:
                pause_after_ms = misra_pause_ms
                pause_type = "misra"
        else:
            if is_sani or is_last_in_stanza:
                pause_after_ms = sher_pause_ms
                pause_type = "sher"
            else:
                pause_after_ms = misra_pause_ms
                pause_type = "misra"

        sub_segments = _split_line_at_turning_and_caesura(
            line_clean,
            pivot_pause_ms=pivot_pause_ms,
            caesura_pause_ms=caesura_pause_ms,
        )

        rate_str = _format_rate(line_rate_pct)
        ssml_pitch_str = _format_pitch_ssml(line_pitch_f)
        edge_pitch_str = _format_pitch_edge(line_pitch_f)
        vol_str = _format_vol(emo_vol_delta)
        tail_rate_str = _format_rate(tail_rate_pct)
        tail_ssml_pitch_str = _format_pitch_ssml(tail_pitch_f)
        tail_edge_pitch_str = _format_pitch_edge(tail_pitch_f)
        tail_vol_str = _format_vol(tail_vol_pct)

        line_record = {
            "line_index": idx,
            "stanza_index": s_idx,
            "total_stanzas": total_stanzas,
            "role": role,
            "is_misra_e_sani": is_sani,
            "text": line_clean,
            "opening_clause": opening_clause,
            "landing_clause": landing_clause,
            "qafiya_word": qafiya_word,
            "rate_str": rate_str,
            "ssml_rate_str": rate_str,
            "pitch_str": edge_pitch_str,
            "ssml_pitch_str": ssml_pitch_str,
            "vol_str": vol_str,
            "tail_rate_str": tail_rate_str,
            "tail_pitch_str": tail_edge_pitch_str,
            "tail_ssml_pitch_str": tail_ssml_pitch_str,
            "tail_vol_str": tail_vol_str,
            "tail_rate_ratio": round(max(0.88, min(0.96, 1.0 + (tail_rate_pct - line_rate_pct) / 100.0)), 3),
            "tender_words": tender_words,
            "turning_word_splits": turning_splits,
            "pivot_pause_ms": pivot_pause_ms,
            "caesura_pause_ms": caesura_pause_ms,
            "pause_after_ms": pause_after_ms,
            "pause_type": pause_type,
            "will_repeat": idx == repeat_target_idx,
        }
        lines_meta.append(line_record)

        # Emit synthesis units (each subsegment separated by delicate turning-word / caesura waqfa)
        for seg_i, sg in enumerate(sub_segments):
            is_last_seg = seg_i == len(sub_segments) - 1
            seg_text = str(sg["text"] or "").strip()
            if not seg_text:
                continue
            units.append({
                "type": "phrase",
                "text": seg_text,
                "full_line_text": line_clean,
                "misra_num": idx + 1,
                "line_index": idx,
                "clause_index": seg_i,
                "clause_count": len(sub_segments),
                "stanza_index": s_idx,
                "total_stanzas": total_stanzas,
                "is_odd_misra": not is_sani,
                "is_misra_e_sani": is_sani and is_last_seg,
                "is_caesura_fragment": len(sub_segments) > 1,
                "is_repeat_misra": False,
                "flow_role": role,
                "rate_str": rate_str,
                "ssml_rate_str": rate_str,
                "pitch_str": edge_pitch_str,
                "ssml_pitch_str": ssml_pitch_str,
                "vol_str": vol_str,
                "opening_clause": opening_clause if is_last_seg else seg_text,
                "landing_clause": landing_clause if (is_sani and is_last_seg and landing_clause and landing_clause in seg_text) else "",
                "tail_rate_str": tail_rate_str,
                "tail_pitch_str": tail_edge_pitch_str,
                "tail_ssml_pitch_str": tail_ssml_pitch_str,
                "tail_vol_str": tail_vol_str,
                "tail_rate_ratio": line_record["tail_rate_ratio"],
                "tender_words": [tw for tw in tender_words if tw in seg_text],
                "turning_word_splits": turning_splits,
                "pivot_pause_ms": pivot_pause_ms,
                "caesura_pause_ms": caesura_pause_ms,
            })
            if sg.get("pause_after_ms", 0) > 0:
                units.append({
                    "type": "pause",
                    "pause_type": sg.get("pause_type") or "caesura",
                    "duration_ms": int(sg["pause_after_ms"]),
                    "preserve_flow_duration": True,
                    "phrase_hint": seg_text,
                })

        # Optional Rule 6 Mushaira Emphasis: 450ms pause + softer, slower repeat of poignant Misra 1
        if idx == repeat_target_idx and has_next_line:
            rep_text, _ = _pick_key_repeat_fragment(line_clean)
            rep_rate_pct = line_rate_pct - 5
            rep_pitch_f = _clamp_pitch_val(line_pitch_f - 0.5)
            rep_vol_pct = max(-18, emo_vol_delta - 12)
            units.append({
                "type": "pause",
                "pause_type": "repeat_breath",
                "duration_ms": repeat_pause_ms,
                "preserve_flow_duration": True,
                "phrase_hint": line_clean,
            })
            units.append({
                "type": "phrase",
                "text": rep_text,
                "full_line_text": rep_text,
                "misra_num": idx + 1,
                "line_index": idx,
                "clause_index": 0,
                "clause_count": 1,
                "stanza_index": s_idx,
                "total_stanzas": total_stanzas,
                "is_odd_misra": True,
                "is_misra_e_sani": False,
                "is_caesura_fragment": False,
                "is_repeat_misra": True,
                "repeat_gain_db": -2.0,
                "flow_role": "mehfil_repeat",
                "rate_str": _format_rate(rep_rate_pct),
                "ssml_rate_str": _format_rate(rep_rate_pct),
                "pitch_str": _format_pitch_edge(rep_pitch_f),
                "ssml_pitch_str": _format_pitch_ssml(rep_pitch_f),
                "vol_str": _format_vol(rep_vol_pct),
                "opening_clause": rep_text,
                "landing_clause": "",
                "tail_rate_str": _format_rate(rep_rate_pct),
                "tail_pitch_str": _format_pitch_edge(rep_pitch_f),
                "tail_ssml_pitch_str": _format_pitch_ssml(rep_pitch_f),
                "tail_vol_str": _format_vol(rep_vol_pct),
                "tail_rate_ratio": 1.0,
                "tender_words": extract_tender_words(rep_text),
                "turning_word_splits": [],
                "pivot_pause_ms": pivot_pause_ms,
                "caesura_pause_ms": caesura_pause_ms,
            })

        if pause_after_ms > 0 and pause_type:
            units.append({
                "type": "pause",
                "pause_type": pause_type,
                "duration_ms": int(pause_after_ms),
                "preserve_flow_duration": True,
                "phrase_hint": line_clean,
            })

    plan: Dict[str, Any] = {
        "voice_id": "veena-kavya",
        "voice_locked_hi_in": True,
        "recitation_style": resolved_style,
        "style_label": style_preset["label"],
        "style_subtitle": style_preset["subtitle"],
        "mehfil_emphasis": emphasis_on,
        "emotion_key": resolved_emo,
        "emotion_intensity": emotion_intensity,
        "poem_form": poem_form,
        "poem_structure": poem_form,
        "stanza_count": total_stanzas,
        "line_count": total_lines,
        "radif": radif_info.get("radif_text", ""),
        "qafiya_words": list(radif_info.get("qafiya_words") or []),
        "has_shared_radif": bool(radif_info.get("has_shared_radif")),
        "pauses_ms": {
            "caesura": caesura_pause_ms,
            "pivot": pivot_pause_ms,
            "misra": misra_pause_ms,
            "sher": sher_pause_ms,
            "qataa_anticipation": qataa_ant_ms,
            "nazm_stanza": nazm_stanza_ms,
            "repeat": repeat_pause_ms,
        },
        "talaffuz": talaffuz_res,
        "normalized_script": norm_text,
        "lines": lines_meta,
        "units": units,
        "acoustic_profile": style_preset["acoustic_profile"],
        "post_gain_offset_db": round(float(style_preset["post_gain_offset_db"]), 2),
        "director_prompt": build_kavya_director_system_prompt(
            style_key=resolved_style,
            mehfil_emphasis=emphasis_on,
            poem_form=poem_form,
            emotion_key=resolved_emo,
        ),
    }
    plan["ssml"] = build_kavya_ssml(plan, voice_name="hi-IN-SwaraNeural")
    return plan


def adapt_kavya_plan_for_provider(
    plan: Dict[str, Any],
    provider: str = "edge_tts",
    *,
    voice_name: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Universal Provider Adapter Compatibility (Section 3):
    - `azure`: complete XML-escaped SSML with `<break>`, `<mstts:express-as>`, `<prosody>`.
    - `edge_tts` / `local_veena` / `elevenlabs` / `sarvam`: discrete per-misra/clause speech
      units + explicit millisecond silence boundaries (`600ms` / `2400ms` / `650ms` / `450ms`).
    - `gemini_tts` / `chirp3_hd`: structured Taht-ul-Lafz style prompt + clean punctuated
      nuqta-Devanagari segments + explicit silence stitching instructions.
    """
    prov = (provider or "edge_tts").strip().lower()
    target_voice = voice_name or ("hi-IN-Chirp3-HD-Zephyr" if prov in ("gemini_tts", "chirp3_hd") else "hi-IN-SwaraNeural")
    if prov in ("azure", "azure_speech"):
        return {
            "provider": prov,
            "mode": "ssml",
            "voice": target_voice,
            "ssml": build_kavya_ssml(plan, voice_name=target_voice),
            "pauses_ms": dict(plan.get("pauses_ms") or {}),
        }
    if prov in ("gemini_tts", "chirp3_hd", "google_tts"):
        segments = []
        for u in plan.get("units") or []:
            if u.get("type") == "phrase":
                segments.append({
                    "type": "speech",
                    "text": u.get("text"),
                    "role": u.get("flow_role"),
                    "rate": u.get("rate_str"),
                    "pitch": u.get("ssml_pitch_str"),
                    "is_repeat": bool(u.get("is_repeat_misra")),
                })
            elif u.get("type") == "pause":
                segments.append({
                    "type": "silence",
                    "duration_ms": int(u.get("duration_ms") or 600),
                    "pause_type": u.get("pause_type"),
                })
        return {
            "provider": prov,
            "mode": "style_prompt_segments",
            "voice": target_voice,
            "style_prompt": plan.get("director_prompt", ""),
            "segments": segments,
            "stitch_silences_in_assembler": True,
            "pauses_ms": dict(plan.get("pauses_ms") or {}),
        }
    # Default: edge_tts / elevenlabs / sarvam / local_veena discrete timed unit assembly
    return {
        "provider": prov,
        "mode": "timed_units",
        "voice": target_voice,
        "units": list(plan.get("units") or []),
        "pauses_ms": dict(plan.get("pauses_ms") or {}),
        "assemble_with_exact_silences": True,
    }
