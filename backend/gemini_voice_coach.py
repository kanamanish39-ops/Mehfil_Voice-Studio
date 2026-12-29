"""
Mehfil Voice Studio - Gemini Voice Agent Trainer (Hindi/Urdu Vocab & Talaffuz Coach)
===================================================================================
3-Stage Gemini Coach pipeline scoped cleanly by engine group:
  ("hi-IN", "ur-PK", "en-IN", "local-veena", "local-clone")

Stage 1: Bulk Hindi/Urdu vocabulary & talaffuz seeder (`seed_hindustani_vocab_batch`)
Stage 2: Batched Audio Judge loop (`audit_and_train_word_batch`) with up to 3 rounds
         of listen -> critique -> targeted override -> retry and owner approval queue
Stage 3: Unseen tricky-word detector (`detect_unseen_tricky_words`) for pasted scripts

All Gemini requests authenticate strictly via the `x-goog-api-key` HTTP header,
enforce exponential backoff on 429/503 responses, scrub errors via
`redact_sensitive_text`, and never overwrite locked voice tones or cross-bleed
Devanagari rules into Urdu voices.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import os
import random
import re
import tempfile
import time
import unicodedata
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import requests

from backend.config import DATA_DIR, IS_READONLY_FS
from backend.poetic_pronunciation_seed import POETIC_PRONUNCIATION_SEED, find_seed_entry
from backend.pronunciation_engine import (
    CURATED_IZAFAT_RULES,
    VALID_MODES,
    _is_latin_only,
    _nfc,
    apply_pronunciation_rules,
    resolve_engine_group,
)
from backend.services.security_logger import redact_sensitive_text
from backend.universal_phonetics import (
    _atomic_write_json,
    get_path_lock,
    load_all_pronunciation_fixes,
    load_engine_scoped_fixes,
    save_engine_scoped_fix,
)

ENGINE_GROUPS: Tuple[str, ...] = ("hi-IN", "ur-PK", "en-IN", "local-veena", "local-clone")

REPRESENTATIVE_VOICE_BY_GROUP: Dict[str, str] = {
    "hi-IN": "hi-IN-MadhurNeural",
    "ur-PK": "ur-PK-AsadNeural",
    "en-IN": "en-IN-PrabhatNeural",
    "local-veena": "veena-kavya",
    "local-clone": "dhruv-indian-narrator",
}

PENDING_COACH_FILE = DATA_DIR / "gemini_coach_pending.json"

_VALID_ERROR_TYPES = {
    "nuqta_missing",
    "schwa_overpronounced",
    "vowel_length",
    "clipped_onset",
    "wrong_stress",
    "ok",
}
_GUTTURAL_TRIGGER_RE = re.compile(
    r"(?:[\u0958\u0959\u095aخغق]|(?:[कखग]\u093c))|\b(?:kh|gh|q)[a-z]*",
    re.IGNORECASE,
)
_MODEL_COOLDOWN_UNTIL: Dict[str, float] = {}
_STOPWORDS_SCAN = {
    "और", "लेकिन", "मगर", "अगर", "जब", "तब", "फिर", "भी", "ही", "तो", "में", "पर",
    "से", "के", "की", "को", "का", "है", "हैं", "था", "थी", "थे", "हो", "नहीं", "क्या",
    "यह", "वह", "इस", "उस", "हम", "तुम", "मैं", "मेरा", "मेरी", "तेरा", "तेरी", "एक",
    "और", "اور", "لیکن", "مگر", "اگر", "جب", "تب", "پھر", "بھی", "ہی", "تو", "میں",
    "پر", "سے", "کے", "کی", "کو", "کا", "ہے", "ہیں", "تھا", "تھی", "تھے", "نہیں",
    "aur", "lekin", "magar", "agar", "jab", "tab", "phir", "bhi", "toh", "mein",
    "par", "hai", "hain", "tha", "thi", "the", "nahi", "kya", "yeh", "woh", "hum", "tum",
}


def ensure_persistent_repo_writable() -> None:
    """
    Prevents silent ephemeral /tmp writes from masquerading as permanent repo
    training updates when running on Vercel read-only filesystems.
    """
    readonly_env = bool(IS_READONLY_FS or os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))
    if readonly_env:
        raise PermissionError(
            "Production serverless filesystem is read-only — run offline training locally via "
            "'python -B scripts/train_agents_with_gemini.py' (or save via Supabase/R2) and push updates."
        )


def get_gemini_model_chain() -> List[str]:
    """Returns ordered Gemini model chain honoring `GEMINI_COACH_MODEL` with fast multimodal fallbacks."""
    primary = (os.environ.get("GEMINI_COACH_MODEL") or "gemini-4-hydrogen").strip() or "gemini-4-hydrogen"
    env_fallback = (os.environ.get("GEMINI_COACH_FALLBACK_MODEL") or "").strip()
    candidates = [primary]
    if env_fallback:
        candidates.append(env_fallback)
    for m in ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.8-flash"):
        if m not in candidates:
            candidates.append(m)
    return candidates


def get_fast_runtime_gemini_chain() -> List[str]:
    """
    Latency-first Gemini model ordering for live user synthesis / intro-story endpoints:
    tries sub-second Flash-Lite models first before heavier reasoning/coach models.
    """
    explicit_live = (os.environ.get("GEMINI_LIVE_MODEL") or "").strip()
    env_fallback = (os.environ.get("GEMINI_COACH_FALLBACK_MODEL") or "").strip()
    coach_primary = (os.environ.get("GEMINI_COACH_MODEL") or "").strip()
    candidates: List[str] = []
    for m in (explicit_live, "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-2.5-flash-lite", env_fallback, coach_primary):
        if m and m not in candidates:
            candidates.append(m)
    return candidates


def _build_thinking_config_for_model(model_name: str, *, prefer_fast: bool) -> Optional[Dict[str, Any]]:
    """Minimal/low thinking configuration per Gemini model generation to eliminate tail timeouts."""
    if not prefer_fast:
        return None
    low = str(model_name or "").strip().lower()
    if low.startswith("gemini-3"):
        return {"thinkingLevel": "MINIMAL"}
    if low.startswith("gemini-4"):
        return {"thinkingLevel": "LOW"}
    if low.startswith("gemini-2.5"):
        return {"thinkingBudget": 0}
    return None


def _extract_json_from_gemini_response(resp_json: Dict[str, Any]) -> Any:
    candidates = resp_json.get("candidates") or []
    if not candidates:
        raise ValueError("Gemini returned zero candidates.")
    parts = ((candidates[0].get("content") or {}).get("parts")) or []
    raw_text = "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict)).strip()
    if not raw_text:
        raise ValueError("Gemini returned empty response text.")
    if raw_text.startswith("```"):
        raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.DOTALL).strip()
    return json.loads(raw_text)


def call_gemini_generate_json(
    *,
    parts: List[Dict[str, Any]],
    temperature: float = 0.2,
    max_output_tokens: int = 2048,
    timeout_sec: float = 20.0,
    max_retries_per_model: int = 3,
    model_override: Optional[str] = None,
    max_models: Optional[int] = None,
    max_total_sec: Optional[float] = None,
    prefer_fast_models: bool = False,
) -> Tuple[Any, str]:
    """
    Calls Gemini `v1beta/models/{model}:generateContent` strictly using
    header `x-goog-api-key` (never query parameters), `responseMimeType: application/json`,
    and clean exponential backoff on HTTP 429/503.
    Returns `(parsed_json, model_used)`.
    """
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured in environment.")

    if model_override and model_override.strip():
        models_all = [model_override.strip()]
    elif prefer_fast_models:
        models_all = get_fast_runtime_gemini_chain()
    else:
        models_all = get_gemini_model_chain()
    now_ts = time.time()
    healthy_models = [m for m in models_all if now_ts >= _MODEL_COOLDOWN_UNTIL.get(m, 0.0)]
    models = list(healthy_models) + [m for m in models_all if m not in healthy_models] if healthy_models else list(models_all)
    if max_models is not None and int(max_models) > 0:
        models = models[:int(max_models)]
    t_budget_start = time.monotonic()
    headers = {
        "x-goog-api-key": api_key,
        "Content-Type": "application/json",
    }
    body = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": temperature,
            "responseMimeType": "application/json",
            "maxOutputTokens": max_output_tokens,
        },
    }

    last_err: Optional[str] = None
    for model_name in models:
        if max_total_sec is not None:
            remaining = float(max_total_sec) - (time.monotonic() - t_budget_start)
            if remaining <= 0.35:
                break
            req_timeout = max(0.5, min(float(timeout_sec), remaining))
        else:
            req_timeout = float(timeout_sec)
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
        req_body: Dict[str, Any] = {
            "contents": body["contents"],
            "generationConfig": dict(body["generationConfig"]),
        }
        thinking_cfg = _build_thinking_config_for_model(model_name, prefer_fast=bool(prefer_fast_models))
        if thinking_cfg is not None:
            req_body["generationConfig"]["thinkingConfig"] = thinking_cfg
        for attempt in range(max(1, int(max_retries_per_model))):
            try:
                resp = requests.post(url, headers=headers, json=req_body, timeout=req_timeout)
            except requests.exceptions.Timeout as exc:
                last_err = redact_sensitive_text(str(exc), max_len=240)
                _MODEL_COOLDOWN_UNTIL[model_name] = time.time() + (45.0 if prefer_fast_models else 300.0)
                break  # Fail over immediately to next fallback model rather than multi-retrying a hung timeout
            except Exception as exc:
                last_err = redact_sensitive_text(str(exc), max_len=240)
                if attempt + 1 < max_retries_per_model:
                    time.sleep(min(6.0, 0.75 * (2 ** attempt) + random.uniform(0.05, 0.25)))
                    continue
                _MODEL_COOLDOWN_UNTIL[model_name] = time.time() + 60.0
                break

            if resp.status_code == 400 and "thinkingConfig" in req_body["generationConfig"] and "thinking" in (resp.text or "").lower():
                req_body["generationConfig"].pop("thinkingConfig", None)
                try:
                    resp = requests.post(url, headers=headers, json=req_body, timeout=req_timeout)
                except requests.exceptions.Timeout as exc:
                    last_err = redact_sensitive_text(str(exc), max_len=240)
                    _MODEL_COOLDOWN_UNTIL[model_name] = time.time() + (45.0 if prefer_fast_models else 300.0)
                    break
                except Exception as exc:
                    last_err = redact_sensitive_text(str(exc), max_len=240)
                    break

            if resp.status_code == 200:
                _MODEL_COOLDOWN_UNTIL.pop(model_name, None)
                try:
                    parsed = _extract_json_from_gemini_response(resp.json())
                    return parsed, model_name
                except Exception as parse_exc:
                    last_err = redact_sensitive_text(f"JSON parse failed: {parse_exc}", max_len=240)
                    break

            if resp.status_code in (429, 503):
                retry_hdr = resp.headers.get("Retry-After")
                try:
                    wait_s = float(retry_hdr) if retry_hdr else (1.2 * (2 ** attempt) + random.uniform(0.1, 0.4))
                except ValueError:
                    wait_s = 1.2 * (2 ** attempt)
                wait_s = max(0.4, min(12.0, wait_s))
                last_err = redact_sensitive_text(f"HTTP {resp.status_code} on {model_name}: {resp.text[:160]}", max_len=240)
                if attempt + 1 < max_retries_per_model:
                    time.sleep(wait_s)
                    continue
                _MODEL_COOLDOWN_UNTIL[model_name] = time.time() + 90.0
                break

            if resp.status_code in (400, 404):
                last_err = redact_sensitive_text(f"HTTP {resp.status_code} on {model_name}: {resp.text[:160]}", max_len=240)
                if resp.status_code == 404:
                    _MODEL_COOLDOWN_UNTIL[model_name] = time.time() + 600.0
                break  # Try next fallback model immediately

            last_err = redact_sensitive_text(f"HTTP {resp.status_code} on {model_name}: {resp.text[:160]}", max_len=240)
            break

    raise RuntimeError(f"Gemini Coach request failed across models {models}: {last_err or 'unknown error'}")


# ---------------------------------------------------------------------------
# Pending Queue Persistence (data/gemini_coach_pending.json)
# ---------------------------------------------------------------------------

def _default_pending_store() -> Dict[str, Any]:
    return {
        "version": 1,
        "updated_at": 0.0,
        "vocab_entries": [],
        "pending_fixes": [],
        "approved_history": [],
    }


def load_pending_coach_store(pending_path: Optional[Path] = None) -> Dict[str, Any]:
    path = pending_path or PENDING_COACH_FILE
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                data.setdefault("version", 1)
                data.setdefault("vocab_entries", [])
                data.setdefault("pending_fixes", [])
                data.setdefault("approved_history", [])
                return data
        except Exception:
            pass
    return _default_pending_store()


def _save_pending_coach_store(store: Dict[str, Any], pending_path: Optional[Path] = None) -> None:
    path = pending_path or PENDING_COACH_FILE
    store["updated_at"] = round(time.time(), 3)
    _atomic_write_json(path, store)


def _needs_human_ear_check(word: str, suggested: str = "", raw_flag: Any = False) -> bool:
    if bool(raw_flag):
        return True
    combined = unicodedata.normalize("NFD", f"{word} {suggested}")
    return bool(_GUTTURAL_TRIGGER_RE.search(combined))


# ---------------------------------------------------------------------------
# Stage 1: Bulk Hindi/Urdu Vocabulary & Talaffuz Seeder
# ---------------------------------------------------------------------------

def _seed_dedup_key_set() -> set[str]:
    keys: set[str] = set()
    for row in POETIC_PRONUNCIATION_SEED:
        for field in ("displayHindi", "spokenHindi", "hinglish"):
            val = _nfc(row.get(field, ""))
            if val:
                keys.add(val.lower() if _is_latin_only(val) else val)
    for k in load_all_pronunciation_fixes().keys():
        ck = _nfc(k)
        if ck:
            keys.add(ck.lower() if _is_latin_only(ck) else ck)
    return keys


def seed_hindustani_vocab_batch(
    words_or_theme: Any,
    target_script: str = "hindi",
    batch_size: int = 40,
    *,
    engine_group: Optional[str] = None,
    pending_path: Optional[Path] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """
    Stage 1: Generates & deduplicates literary Hindi/Urdu talaffuz entries into
    `data/gemini_coach_pending.json` without mutating user-locked rules.
    """
    ensure_persistent_repo_writable()
    safe_batch_size = max(1, min(60, int(batch_size or 40)))
    script_norm = (target_script or "hindi").strip().lower()
    if script_norm not in ("hindi", "urdu", "hinglish"):
        script_norm = "hindi"

    resolved_group = engine_group if engine_group in ENGINE_GROUPS else (
        "ur-PK" if script_norm == "urdu" else ("en-IN" if script_norm == "hinglish" else "hi-IN")
    )

    if isinstance(words_or_theme, (list, tuple)):
        input_words = [_nfc(w) for w in words_or_theme if _nfc(w)][:safe_batch_size]
        topic_desc = f"exact words: {', '.join(input_words)}"
    else:
        raw_theme = _nfc(words_or_theme or "classical ghazal and dastaan storytelling")
        input_words = []
        topic_desc = f"theme '{raw_theme}' ({safe_batch_size} rich poetic & storytelling words)"

    existing_keys = _seed_dedup_key_set()
    store = load_pending_coach_store(pending_path)
    for existing in store.get("vocab_entries", []):
        wk = _nfc(existing.get("word", ""))
        if wk:
            existing_keys.add(wk.lower() if _is_latin_only(wk) else wk)

    if dry_run:
        sample_candidates = input_words or ["अफ़साना", "तन्हाई", "मुलाक़ात", "दास्तान", "इबादत"]
        entries_raw = [
            {
                "word": w,
                "canonical_nuqta_hindi": w,
                "spoken_devanagari": w,
                "urdu_nastaliq": "",
                "izafat_form": "",
                "ipa": "",
                "syllable_break": w,
                "difficulty_note": "dry-run vocabulary sample",
            }
            for w in sample_candidates[:safe_batch_size]
        ]
        model_used = "dry-run"
    else:
        script_req = (
            '- For Target Script="hinglish": "word" MUST strictly be Romanized Hinglish letters (ASCII, zero Devanagari/Urdu chars).\n'
            '- For Target Script="urdu": "word" MUST match "urdu_nastaliq" strictly in Perso-Arabic Urdu script.\n'
            '- For Target Script="hindi": "word" MUST be pure Devanagari script (do NOT invent ज़ where standard Hindi uses hard ज unless loanword genuinely requires ज़).\n'
        )
        prompt = (
            "You are a master Hindi & Urdu linguistic coach (Ustad) calibrating TTS phonetics for Mehfil Voice Studio.\n"
            f"Target Script: {script_norm}. Engine Group: {resolved_group}.\n"
            f"Generate up to {safe_batch_size} DISTINCT entries (beyond basics like waqt/khamoshi/ishq/ghazal/zindagi/nazar) for {topic_desc}.\n"
            "Return ONLY strict JSON object: {\"entries\": [...]}\n"
            f"{script_req}"
            "Each item MUST have keys:\n"
            '- "word": input or literary word in exact Target Script\n'
            '- "canonical_nuqta_hindi": exact Devanagari literary form with proper nuqtas (क़ ख़ ग़ ज़ फ़)\n'
            '- "spoken_devanagari": schwa-deletion / halant-tuned Devanagari so Hindi neural TTS does not insert extra robotic "a" sounds\n'
            '- "urdu_nastaliq": accurate Urdu script word\n'
            '- "izafat_form": smooth izafat form if applicable, else ""\n'
            '- "ipa": crisp Hindustani IPA string\n'
            '- "syllable_break": hyphenated Devanagari fallback if nuqta is rushed\n'
            '- "difficulty_note": short note (<= 8 words) on tricky phoneme/vowel\n'
        )
        parsed, model_used = call_gemini_generate_json(
            parts=[{"text": prompt}],
            temperature=0.25,
            max_output_tokens=4096,
            timeout_sec=75.0,
        )
        entries_raw = parsed.get("entries", []) if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])

    added: List[Dict[str, Any]] = []
    skipped_dups = 0
    for raw in entries_raw:
        if not isinstance(raw, dict):
            continue
        word = _nfc(raw.get("word") or raw.get("canonical_nuqta_hindi") or "")
        if not word:
            continue
        dedup_k = word.lower() if _is_latin_only(word) else word
        if dedup_k in existing_keys:
            skipped_dups += 1
            continue
        existing_keys.add(dedup_k)
        item = {
            "id": f"voc_{uuid.uuid4().hex[:10]}",
            "word": word,
            "canonical_nuqta_hindi": _nfc(raw.get("canonical_nuqta_hindi") or word),
            "spoken_devanagari": _nfc(raw.get("spoken_devanagari") or raw.get("canonical_nuqta_hindi") or word),
            "urdu_nastaliq": _nfc(raw.get("urdu_nastaliq") or ""),
            "izafat_form": _nfc(raw.get("izafat_form") or ""),
            "ipa": _nfc(raw.get("ipa") or ""),
            "syllable_break": _nfc(raw.get("syllable_break") or word),
            "difficulty_note": _nfc(raw.get("difficulty_note") or ""),
            "engine_group": resolved_group,
            "target_script": script_norm,
            "needs_human_ear_check": _needs_human_ear_check(word, raw.get("spoken_devanagari", "")),
            "status": "seeded",
            "created_at": round(time.time(), 3),
        }
        added.append(item)

    with get_path_lock(pending_path or PENDING_COACH_FILE):
        latest = load_pending_coach_store(pending_path)
        latest["vocab_entries"].extend(added)
        _save_pending_coach_store(latest, pending_path)

    return {
        "success": True,
        "model_used": model_used,
        "engine_group": resolved_group,
        "target_script": script_norm,
        "added_count": len(added),
        "skipped_duplicates": skipped_dups,
        "entries": added,
    }


# ---------------------------------------------------------------------------
# Stage 2: Batched Audio Judge Loop (Listen -> Critique -> Fix -> Retry)
# ---------------------------------------------------------------------------

async def _default_batch_word_synthesizer(
    word_texts: Sequence[str],
    *,
    voice_id: str,
    pause_ms: int = 650,
) -> Tuple[bytes, str]:
    """
    Synthesizes 10-15 target words cleanly into ONE compact dry MP3 byte buffer
    separated by `pause_ms` silence inside an isolated temp directory.
    """
    from pydub import AudioSegment
    from backend.processor import parse_into_recitation_units
    from backend.tts_engine import synthesize_single_pass, resolve_voice_info, loudnorm_speech_to_lufs
    from backend.emotion_engine import get_emotion_profile
    from backend.rhythmic_learner import get_voice_learned_profile

    voice_info = resolve_voice_info(voice_id)
    actual_voice = str(voice_info.get("synthesis_voice_id") or voice_info.get("id") or voice_id)
    engine = str(voice_info.get("engine") or "edge_tts")
    locale = str(voice_info.get("locale") or "hi-IN")
    preset = get_emotion_profile("neutral")
    profile = get_voice_learned_profile(voice_id)

    gap = AudioSegment.silent(duration=max(300, int(pause_ms)), frame_rate=44100).set_channels(1)
    combined = AudioSegment.silent(duration=180, frame_rate=44100).set_channels(1)

    if engine == "edge_tts" and len(word_texts) > 1:
        sep_tok = "۔ " if locale.lower().startswith("ur") else (". " if locale.lower().startswith("en") else "। ")
        end_tok = sep_tok.strip()
        joined_phrase = sep_tok.join(str(w or "").strip() for w in word_texts if str(w or "").strip())
        if joined_phrase and not joined_phrase.endswith(("।", "۔", ".", "?", "!")):
            joined_phrase += end_tok
        try:
            seg, _, _, _, _ = await synthesize_single_pass(
                units=[{"type": "phrase", "text": joined_phrase, "is_misra_e_sani": False}],
                engine=engine,
                actual_voice=actual_voice,
                locale=locale,
                effective_speed=1.00,
                effective_pitch=0,
                preset=preset,
                profile=profile,
                voice_info=voice_info,
                emotion_key="neutral",
                emotion_intensity="balanced",
                requested_voice_key=voice_id,
                pause_scale=1.00,
                content_mode="word",
            )
            combined = combined + seg.set_frame_rate(44100).set_channels(1) + gap
            segments_built = True
        except Exception:
            segments_built = False
    else:
        segments_built = False

    if not segments_built:
        sem = asyncio.Semaphore(1)

        async def _synth_one(word_text: str):
            async with sem:
                units = parse_into_recitation_units(word_text, is_auto_format=False, content_mode="word")
                seg, _, _, _, _ = await synthesize_single_pass(
                    units=units,
                    engine=engine,
                    actual_voice=actual_voice,
                    locale=locale,
                    effective_speed=1.00,
                    effective_pitch=0,
                    preset=preset,
                    profile=profile,
                    voice_info=voice_info,
                    emotion_key="neutral",
                    emotion_intensity="balanced",
                    requested_voice_key=voice_id,
                    pause_scale=1.00,
                    content_mode="word",
                )
                return seg.set_frame_rate(44100).set_channels(1)

        segments = await asyncio.gather(*[_synth_one(w) for w in word_texts])
        for seg in segments:
            combined = combined + seg + gap

    combined = loudnorm_speech_to_lufs(combined + AudioSegment.silent(duration=160, frame_rate=44100).set_channels(1), target_lufs=-16.0)
    combined = combined.set_frame_rate(22050).set_channels(1)

    with tempfile.TemporaryDirectory(prefix="mehfil_coach_audio_") as tmp_dir:
        out_mp3 = Path(tmp_dir) / "batch.mp3"
        try:
            combined.export(str(out_mp3), format="mp3", bitrate="64k")
            return await asyncio.to_thread(out_mp3.read_bytes), "audio/mp3"
        except Exception:
            out_wav = Path(tmp_dir) / "batch.wav"
            combined.export(str(out_wav), format="wav")
            return await asyncio.to_thread(out_wav.read_bytes), "audio/wav"


def _run_batch_synthesizer_sync(
    word_texts: Sequence[str],
    *,
    voice_id: str,
    pause_ms: int = 650,
    synthesizer_fn: Optional[Callable[..., Any]] = None,
) -> Tuple[bytes, str]:
    if synthesizer_fn is not None:
        res = synthesizer_fn(word_texts=word_texts, voice_id=voice_id, pause_ms=pause_ms)
        if asyncio.iscoroutine(res):
            raise RuntimeError("Pass sync synthesizer_fn when calling sync audit wrapper, or use async_audit_and_train_word_batch.")
        return res

    coro = _default_batch_word_synthesizer(word_texts, voice_id=voice_id, pause_ms=pause_ms)
    return asyncio.run(coro)


def _is_ssml_supported_for_coach(sample_voice_id: str) -> bool:
    """Only Azure AI Speech voices with active AZURE_SPEECH_KEY + region support SSML IPA `<phoneme>` tags."""
    try:
        from backend.tts_engine import get_azure_speech_credentials

        key, region = get_azure_speech_credentials()
    except Exception:
        key = (os.environ.get("AZURE_SPEECH_KEY") or os.environ.get("SPEECH_KEY") or "").strip()
        region = (os.environ.get("AZURE_SPEECH_REGION") or os.environ.get("SPEECH_REGION") or "").strip()
    if not (key and region):
        return False
    vid = str(sample_voice_id or "").strip().lower()
    return vid in ("arjun-clipchamp", "arjun") or "arjun" in vid


def _normalize_compare_token(text: Any, engine_group: str = "hi-IN") -> str:
    clean = re.sub(r"\s+", " ", unicodedata.normalize("NFC", str(text or ""))).strip()
    if engine_group == "en-IN" or _is_latin_only(clean):
        return clean.lower()
    return clean


def _is_noop_override(word: Any, override: Any, engine_group: str = "hi-IN") -> bool:
    w_n = _normalize_compare_token(word, engine_group)
    ov_n = _normalize_compare_token(override, engine_group)
    return (not ov_n) or (ov_n == w_n)


def _exceeds_hyphen_limit(override_text: Any, engine_group: str = "hi-IN", original_word: Any = "") -> bool:
    """
    Enforces strict zero-stutter hyphen limits:
    - Rejects any override with >= 2 hyphens anywhere.
    - Rejects >= 1 hyphen for ur-PK, local-veena, and local-clone.
    - Rejects introducing hyphens into un-hyphenated en-IN Hinglish words (never h-ijr, zau-q, ka-fan).
    - For hi-IN compounds with 1 hyphen, rejects tiny 1-letter splits like त-बाह or ज़-ख़्म.
    """
    txt = _nfc(override_text)
    orig = _nfc(original_word)
    hyphens = len(re.findall(r"[-‐‑]", txt))
    if hyphens >= 2:
        return True
    if engine_group in ("ur-PK", "local-veena", "local-clone") and hyphens >= 1:
        return True
    if engine_group == "en-IN" and hyphens >= 1 and "-" not in orig:
        return True
    if engine_group == "hi-IN" and hyphens == 1:
        parts = [p.strip() for p in re.split(r"[-‐‑]", txt) if p.strip()]
        if len(parts) != 2:
            return True
        for part in parts:
            base_chars = re.sub(r"[\u0901-\u0903\u093c\u093e-\u094d\u0951-\u0954]", "", part)
            if len(base_chars) < 2:
                return True
    return False


_VALID_HI_NUQTA_SEQ = ("क़", "ख़", "ग़", "ज़", "फ़")


def _drops_valid_nuqta(word: Any, override: Any, engine_group: str = "hi-IN") -> bool:
    """Prevents coaching overrides from accidentally stripping valid क़/ख़/ग़/ज़/फ़ nuqtas present in input."""
    if engine_group != "hi-IN":
        return False
    w = _nfc(word)
    ov = _nfc(override)
    for tok in _VALID_HI_NUQTA_SEQ:
        if w.count(tok) > ov.count(tok):
            return True
    return False


def _has_devanagari_z(text: str) -> bool:
    n = unicodedata.normalize("NFC", str(text or ""))
    return ("\u095b" in n) or ("\u091c\u093c" in unicodedata.normalize("NFD", str(text or "")))


def _invents_z_from_j(word: Any, override: Any, engine_group: str = "hi-IN") -> bool:
    """Rejects coaching rewrites that turn plain hard-J (`ज`/`j`) into `ज़`/`z` when input lacks explicit Z."""
    w = _nfc(word)
    ov = _nfc(override)
    if not w or not ov:
        return False
    if engine_group == "en-IN" or _is_latin_only(w):
        if "z" not in w.lower() and "z" in ov.lower():
            return True
    elif any("\u0900" <= c <= "\u097f" for c in w):
        if not _has_devanagari_z(w) and _has_devanagari_z(ov):
            return True
    return False


def _strip_ssml_xml(text: Any) -> str:
    cleaned = re.sub(r"<[^>]+>", "", str(text or ""))
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", cleaned)).strip()


def _measure_audio_signature(audio_bytes: bytes, mime_type: str = "audio/mp3") -> Dict[str, Any]:
    """Computes lightweight acoustic signature `(len_bytes, dur_ms, rms_dbfs, pcm_sha256)` lazily."""
    raw = bytes(audio_bytes or b"")
    sig: Dict[str, Any] = {
        "len_bytes": len(raw),
        "dur_ms": 0,
        "rms_dbfs": -99.0,
        "pcm_sha256": hashlib.sha256(raw).hexdigest()[:20],
        "decoded": False,
    }
    if len(raw) <= 512:
        return sig
    try:
        from pydub import AudioSegment

        fmt = "wav" if "wav" in (mime_type or "").lower() else "mp3"
        seg = AudioSegment.from_file(io.BytesIO(raw), format=fmt)
        sig["dur_ms"] = int(len(seg))
        sig["rms_dbfs"] = round(float(seg.dBFS), 3) if seg.dBFS != float("-inf") else -90.0
        sig["pcm_sha256"] = hashlib.sha256(seg.raw_data).hexdigest()[:20]
        sig["decoded"] = True
    except Exception:
        pass
    return sig


def _has_real_acoustic_delta(raw_sig: Dict[str, Any], coached_sig: Dict[str, Any]) -> bool:
    if not raw_sig or not coached_sig:
        return False
    if raw_sig.get("decoded") and coached_sig.get("decoded"):
        dur_diff = abs(int(coached_sig.get("dur_ms", 0)) - int(raw_sig.get("dur_ms", 0)))
        rms_diff = abs(float(coached_sig.get("rms_dbfs", 0.0)) - float(raw_sig.get("rms_dbfs", 0.0)))
        return dur_diff >= 12 or rms_diff >= 0.15
    if raw_sig.get("pcm_sha256") != coached_sig.get("pcm_sha256"):
        return True
    return int(coached_sig.get("len_bytes", 0)) != int(raw_sig.get("len_bytes", 0))


def _engine_coaching_instructions(engine_group: str, allow_ipa: bool) -> str:
    if engine_group == "ur-PK":
        style_hint = (
            "ENGINE RULES (ur-PK Native Urdu Nastaliq — plain spoken Urdu text, ZERO hyphens, NO Devanagari, NO XML/SSML):\n"
            "- Insert explicit Urdu diacritics (*zabar/zer/pesh/tashdeed/hamza/izafat*), e.g., مُحَبَّت, وَقْت, غَزَل,\n"
            "  OR clear compound spacing (بے وفا) so ur-PK voices articulate short vowels cleanly.\n"
            "- STRICT: ZERO hyphens allowed in ur-PK overrides.\n"
        )
    elif engine_group == "en-IN":
        style_hint = (
            "ENGINE RULES (en-IN Hinglish Roman — plain spoken Roman spelling, NO Devanagari/Urdu, ZERO XML/SSML):\n"
            "- Use smooth phonetic English vowel respellings that glide cleanly on Indian-English TTS\n"
            "  (e.g., hakeekat, guzaarish, mohabbat, tanhaai, intezaar, maykhaana, maqaam, taareef, firaaq).\n"
            "- STRICT ZERO-HYPHEN RULE FOR SINGLE WORDS: Do NOT insert `-` inside single Hinglish words\n"
            "  (NEVER output h-ijr, zau-q, zik-r, ka-fan, qa-dam, a-zaad, ha-qee-qat).\n"
        )
    elif engine_group in ("local-veena", "local-clone"):
        style_hint = (
            "ENGINE RULES (Local Indic / Clone — pure natural Unicode Hindi/Urdu + punctuation only, ZERO hyphens, ZERO XML/SSML):\n"
            "- Bypass hyphen hacks completely (0 hyphens). Use clean Devanagari nuqtas (ज़ ख़ ग़ क़ फ़), halant schwa-drops\n"
            "  where natural, or smooth spacing (दर्दे दिल).\n"
        )
    else:
        style_hint = (
            "ENGINE RULES (hi-IN Devanagari Edge-TTS — pure spoken Devanagari text, NO XML/SSML):\n"
            "- Prefer halant schwa-deletion (अक्सर -> अक्स्‌र, रुख़सत -> रुख़्सत, धड़कन -> धड़्कन, रचना -> रच्ना),\n"
            "  explicit nuqtas (ज़ ख़ ग़ क़ फ़), natural vowel-length / nasalization adjustments, or smooth izafat (दर्दे दिल).\n"
            "- STRICT <= 1 HYPHEN RULE: At MOST 1 hyphen ONLY on a genuine 2-part compound (e.g., अभि-व्यक्ति, कृत-ज्ञता).\n"
            "- BANNED: NEVER split a word with 2+ hyphens (NO इत्-त-फ़ा-क़न or की-जी-ए-गा), and NEVER drop the first syllable's vowel illegally.\n"
        )
    if not allow_ipa:
        style_hint += (
            "- BANNED: Do NOT set suggested_fix_mode='ipa' and NEVER output `<phoneme>` XML tags (free voices ignore IPA).\n"
            "- Allowed suggested_fix_mode values ONLY: 'nuqta' or 'syllable_break'.\n"
        )
    return style_hint


def _gemini_grade_word_audio_batch(
    *,
    audio_bytes: bytes,
    mime_type: str,
    ordered_words: Sequence[str],
    engine_group: str,
    allow_ipa: bool = False,
    prior_attempts: Optional[Dict[str, Dict[str, Any]]] = None,
    recitor_profile: Optional[Dict[str, Any]] = None,
    learned_skills: Optional[Sequence[Dict[str, Any]]] = None,
    judge_fn: Optional[Callable[..., Any]] = None,
) -> Tuple[List[Dict[str, Any]], str]:
    if judge_fn is not None:
        res = judge_fn(
            audio_bytes=audio_bytes,
            mime_type=mime_type,
            ordered_words=list(ordered_words),
            engine_group=engine_group,
        )
        items = res.get("results", []) if isinstance(res, dict) else (res if isinstance(res, list) else [])
        return items, "mock-judge"

    b64_audio = base64.b64encode(audio_bytes).decode("ascii")
    word_list_str = "\n".join(f"{idx + 1}. {w}" for idx, w in enumerate(ordered_words))
    allowed_modes_str = '"nuqta" | "syllable_break" | "ipa"' if allow_ipa else '"nuqta" | "syllable_break"'
    rules_block = _engine_coaching_instructions(engine_group, allow_ipa=allow_ipa)
    recitor_block = ""
    if isinstance(recitor_profile, dict) and recitor_profile.get("profile_id"):
        t_focus = "; ".join(str(x) for x in (recitor_profile.get("talaffuz_focus") or [])[:3])
        l_targets = "; ".join(str(x) for x in (recitor_profile.get("lehja_targets") or [])[:2])
        avoid_txt = "; ".join(str(x) for x in (recitor_profile.get("avoid_mistakes") or [])[:2])
        recitor_block = (
            f"\nRECITOR TRADITION RUBRIC: {recitor_profile.get('display_name')} ({recitor_profile.get('profile_id')})\n"
            + (f"- Lehja Targets: {l_targets}\n" if l_targets else "")
            + (f"- Talaffuz Focus: {t_focus}\n" if t_focus else "")
            + (f"- Avoid Mistakes: {avoid_txt}\n" if avoid_txt else "")
        )
    skills_block = ""
    if learned_skills:
        s_lines = [f"- [{s.get('category', 'tip')}] {s.get('tip', '')}" for s in learned_skills[:3] if isinstance(s, dict) and s.get("tip")]
        if s_lines:
            skills_block = "\nACTIVE LEARNED SKILLS:\n" + "\n".join(s_lines) + "\n"
    history_block = ""
    if prior_attempts:
        hist_lines = []
        for w in ordered_words:
            pa = prior_attempts.get(w)
            if isinstance(pa, dict):
                hist_lines.append(
                    f"- {w}: previously tested `{pa.get('spoken')}` -> score={pa.get('score')}, "
                    f"heard_as={pa.get('heard_as')}, error={pa.get('error_type')}; rejected={pa.get('rejected', [])}"
                )
        if hist_lines:
            history_block = (
                "\nITERATIVE REFINEMENT HISTORY (DO NOT repeat previously rejected overrides!):\n"
                + "\n".join(hist_lines)
                + "\nIf the spoken audio NOW sounds clean and natural, score >= 9; if still < 9, propose a DIFFERENT valid fix.\n"
            )
    prompt = (
        "You are a strict Hindustani/Hindi/Urdu Ustad (pronunciation judge) inspecting synthesized TTS audio.\n"
        f"Engine Group: {engine_group}. The audio contains these {len(ordered_words)} words in exact order:\n"
        f"{word_list_str}\n\n"
        f"{rules_block}{recitor_block}{skills_block}{history_block}\n"
        "CRITICAL ANTI-NO-OP RULE:\n"
        "- If score_1_to_10 < 9, suggested_override MUST be audibly & textually DIFFERENT from the original `word`\n"
        "  (change spelling, halant, diacritic, vowel length, or syllable hyphens). NEVER echo the exact same word!\n\n"
        "Listen carefully to EVERY word and return ONLY strict JSON: {\"results\": [...]}\n"
        "Each element in results MUST include:\n"
        '- "word": exact word from list\n'
        '- "score_1_to_10": integer 1..10 (10 = flawless authentic diction)\n'
        '- "heard_as": phonetic description of how TTS actually sounded\n'
        '- "error_type": one of "nuqta_missing" | "schwa_overpronounced" | "vowel_length" | "clipped_onset" | "wrong_stress" | "ok"\n'
        f'- "suggested_fix_mode": strictly one of {allowed_modes_str}\n'
        '- "suggested_override": concrete spoken-text respelling in the native script of engine_group (must differ from word whenever score < 9)\n'
        '- "ipa": optional reference IPA metadata string (never used as spoken text)\n'
        '- "needs_human_ear_check": boolean (true for subtle gutturals ख़/ग़/क़ / خ/غ/ق)\n'
    )
    parsed, model_used = call_gemini_generate_json(
        parts=[
            {"inlineData": {"mimeType": mime_type, "data": b64_audio}},
            {"text": prompt},
        ],
        temperature=0.15,
        max_output_tokens=2048,
        timeout_sec=38.0,
    )
    items = parsed.get("results", []) if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
    return items, model_used


def _gemini_force_different_respellings(
    *,
    noop_words: Sequence[str],
    engine_group: str,
    allow_ipa: bool = False,
) -> Dict[str, Dict[str, str]]:
    """
    Targeted second-chance text prompt when Gemini returned `suggested_override == word`
    for words scoring < 9/10. Demands a real different spoken override per word.
    """
    if not noop_words:
        return {}
    rules_block = _engine_coaching_instructions(engine_group, allow_ipa=allow_ipa)
    words_block = "\n".join(f"- {w}" for w in noop_words)
    prompt = (
        f"Your previous pronunciation suggestion for Engine Group `{engine_group}` repeated the input or used too many hyphens.\n"
        "A no-op identical spelling changes ZERO audio, and >= 2 hyphens cause robotic stutters.\n\n"
        f"{rules_block}\n"
        "For EACH word below, output a GENUINELY DIFFERENT spoken-text respelling honoring the <= 1 hyphen rule:\n"
        f"{words_block}\n\n"
        'Return ONLY strict JSON: {"fixes": [{"word": "...", "suggested_fix_mode": "nuqta|syllable_break", "suggested_override": "..."}]}\n'
    )
    try:
        parsed, _ = call_gemini_generate_json(
            parts=[{"text": prompt}],
            temperature=0.25,
            max_output_tokens=1024,
            timeout_sec=20.0,
            max_retries_per_model=2,
        )
    except Exception:
        return {}

    fixes = parsed.get("fixes", []) if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
    out: Dict[str, Dict[str, str]] = {}
    for row in fixes:
        if not isinstance(row, dict):
            continue
        w = _nfc(row.get("word") or "")
        ov = _strip_ssml_xml(row.get("suggested_override") or "")
        mode = str(row.get("suggested_fix_mode") or "nuqta").strip().lower()
        if not allow_ipa and mode == "ipa":
            mode = "syllable_break" if "-" in ov else "nuqta"
        if w and ov and not _is_noop_override(w, ov, engine_group) and not _exceeds_hyphen_limit(ov, engine_group, w) and not _invents_z_from_j(w, ov, engine_group) and not _drops_valid_nuqta(w, ov, engine_group):
            out[w] = {"suggested_override": ov, "suggested_fix_mode": mode if mode in ("nuqta", "syllable_break", "ipa") else "nuqta"}
    return out


def purge_noop_pending_fixes(*, pending_path: Optional[Path] = None) -> Dict[str, Any]:
    """
    Removes no-op entries (`word == suggested_override`), banned `ipa` modes on non-SSML engines,
    multi-hyphen stutters (>= 2 hyphens, or any hyphen on ur-PK/local-veena/local-clone),
    or unimproved entries (`after_score <= before_score` or `after_score < 8`) from pending store.
    """
    ensure_persistent_repo_writable()
    p_path = pending_path or PENDING_COACH_FILE
    with get_path_lock(p_path):
        store = load_pending_coach_store(p_path)
        before_cnt = len(store.get("pending_fixes", []))
        kept: List[Dict[str, Any]] = []
        removed = 0
        for it in store.get("pending_fixes", []):
            if not isinstance(it, dict):
                removed += 1
                continue
            eg = str(it.get("engine_group") or "hi-IN")
            sample_vid = str(it.get("sample_voice_id") or "")
            allow_ipa = _is_ssml_supported_for_coach(sample_vid)
            mode = str(it.get("suggested_fix_mode") or "nuqta").strip().lower()
            w = _nfc(it.get("word") or "")
            sug = _strip_ssml_xml(it.get("suggested_override") or "")
            b_sc = int(it.get("before_score") or 0)
            a_sc = int(it.get("after_score") or 0)
            if (
                (not allow_ipa and mode == "ipa")
                or _is_noop_override(w, sug, eg)
                or _exceeds_hyphen_limit(sug, eg, w)
                or _invents_z_from_j(w, sug, eg)
                or _drops_valid_nuqta(w, sug, eg)
                or a_sc <= b_sc
                or a_sc < 8
            ):
                removed += 1
                continue
            kept.append(it)
        store["pending_fixes"] = kept
        _save_pending_coach_store(store, p_path)
    return {"success": True, "before": before_cnt, "kept": len(kept), "removed": removed}


async def async_audit_and_train_word_batch(
    words: Sequence[str],
    engine_group: str = "hi-IN",
    sample_voice_id: Optional[str] = None,
    max_rounds: int = 3,
    *,
    pending_path: Optional[Path] = None,
    synthesizer_fn: Optional[Callable[..., Any]] = None,
    judge_fn: Optional[Callable[..., Any]] = None,
    dry_run: bool = False,
    save_previews: bool = True,
    reciter_style_override: Optional[str] = None,
    context_text: str = "",
) -> Dict[str, Any]:
    """
    Stage 2: Batched Audio Judge Loop (10-15 words per clip, 650ms pauses, soundscape=none).
    Only words scoring < 9/10 are re-synthesized using `suggested_override` up to `max_rounds=3`.
    """
    ensure_persistent_repo_writable()
    eg = engine_group if engine_group in ENGINE_GROUPS else resolve_engine_group(sample_voice_id or "")
    voice_id = (sample_voice_id or "").strip() or REPRESENTATIVE_VOICE_BY_GROUP.get(eg, "hi-IN-MadhurNeural")
    clean_words: List[str] = []
    seen_w = set()
    for w in words or []:
        cw = _nfc(w)
        if cw and cw not in seen_w:
            seen_w.add(cw)
            clean_words.append(cw)
    clean_words = clean_words[:15]
    if not clean_words:
        raise ValueError("Provide at least 1 word to audit and train.")

    from backend.recitor_style_router import select_recitor_coach_profile
    from backend.services.skill_knowledge import get_relevant_skills

    recitor_prof = select_recitor_coach_profile(
        text=context_text or " ".join(clean_words),
        engine_group=eg,
        override_profile=reciter_style_override or "auto",
    )
    active_skills = get_relevant_skills(
        categories=("lehja_heuristic", "tts_punctuation"),
        applies_to=recitor_prof.get("profile_id"),
        limit=2,
    )

    rounds_cap = max(1, min(5, int(max_rounds or 3)))
    allow_ipa = _is_ssml_supported_for_coach(voice_id)

    async def _synth_clip(texts: Sequence[str]) -> Tuple[bytes, str]:
        if synthesizer_fn is not None:
            res = synthesizer_fn(word_texts=texts, voice_id=voice_id, pause_ms=650)
            if asyncio.iscoroutine(res):
                return await res
            return res
        return await _default_batch_word_synthesizer(texts, voice_id=voice_id, pause_ms=650)

    def _grade_clip(
        raw_bytes: bytes,
        mime: str,
        ordered: Sequence[str],
        round_idx: int,
        overrides: Dict[str, str],
        prior: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> Tuple[List[Dict[str, Any]], str]:
        if dry_run and judge_fn is None:
            out: List[Dict[str, Any]] = []
            for w in ordered:
                seed = find_seed_entry(w)
                sug = overrides.get(w) or (seed.get("spokenHindi") if seed else "") or w
                if not allow_ipa:
                    sug = _strip_ssml_xml(sug)
                mode = "syllable_break" if "-" in sug else "nuqta"
                sc = 7 if round_idx == 1 else 9
                out.append({
                    "word": w,
                    "score_1_to_10": sc,
                    "heard_as": w if round_idx == 1 else sug,
                    "error_type": "nuqta_missing" if (round_idx == 1 and sug != w) else "ok",
                    "suggested_fix_mode": mode,
                    "suggested_override": sug,
                    "ipa": "",
                    "needs_human_ear_check": _needs_human_ear_check(w, sug),
                })
            return out, "dry-run"
        return _gemini_grade_word_audio_batch(
            audio_bytes=raw_bytes,
            mime_type=mime,
            ordered_words=ordered,
            engine_group=eg,
            allow_ipa=allow_ipa,
            prior_attempts=prior,
            recitor_profile=recitor_prof,
            learned_skills=active_skills,
            judge_fn=judge_fn,
        )

    # Track per-word lifecycle across rounds
    state_by_word: Dict[str, Dict[str, Any]] = {
        w: {
            "word": w,
            "before_score": None,
            "after_score": 0,
            "needs_manual_phonetic": False,
            "acoustic_noop": False,
            "audio_delta_ms": 0,
            "rms_delta_db": 0.0,
        }
        for w in clean_words
    }
    overrides_by_word: Dict[str, Dict[str, Any]] = {}
    tried_overrides_by_word: Dict[str, List[str]] = {w: [] for w in clean_words}
    prior_attempts: Dict[str, Dict[str, Any]] = {}
    remaining = list(clean_words)
    raw_preview_url = ""
    coached_preview_url = ""
    raw_batch_sig: Dict[str, Any] = {}
    model_used = ""
    rounds_run = 0

    for rnd in range(1, rounds_cap + 1):
        if not remaining:
            break
        rounds_run = rnd
        synth_texts: List[str] = []
        for w in remaining:
            ov = overrides_by_word.get(w)
            if ov and ov.get("suggested_override"):
                # Compile single-word pronunciation using exact suggested override (never mutating stored display text)
                eff_mode = ov["suggested_fix_mode"]
                if not allow_ipa and eff_mode == "ipa":
                    eff_mode = "syllable_break" if "-" in ov["suggested_override"] else "nuqta"
                temp_entry = {
                    "hindi": w,
                    "word": w,
                    "spokenHindi": ov["suggested_override"],
                    "pronunciationMode": eff_mode,
                    "syllableBreakFallback": ov["suggested_override"] if eff_mode == "syllable_break" else "",
                    "ipa": ov.get("ipa", "") if allow_ipa else "",
                    "pronunciationTaught": True,
                }
                compiled = apply_pronunciation_rules(
                    display_text=w,
                    voice_id=voice_id,
                    lexicon_entries=[temp_entry],
                    provider="ssml" if allow_ipa else "plain",
                    include_curated_defaults=False,
                    forced_mode=eff_mode,
                )
                cand_txt = _strip_ssml_xml(compiled["plain_text"] or ov["suggested_override"]) if not allow_ipa else (compiled["plain_text"] or ov["suggested_override"])
                synth_texts.append(cand_txt or ov["suggested_override"])
            else:
                synth_texts.append(w)

        # Gate 2a: Refuse to re-synthesize Round 2+ if compiled text didn't change from raw words
        if rnd >= 2 and synth_texts == list(remaining):
            for w in remaining:
                state_by_word[w]["acoustic_noop"] = True
                state_by_word[w]["needs_manual_phonetic"] = True
            break

        audio_bytes, mime_type = await _synth_clip(synth_texts)
        cur_sig = _measure_audio_signature(audio_bytes, mime_type)

        if rnd == 1:
            raw_batch_sig = cur_sig
            raw_preview_url = ""
        else:
            if len(remaining) < len(clean_words) and not (dry_run and judge_fn is None):
                raw_sub_bytes, raw_sub_mime = await _synth_clip(remaining)
                compare_raw_sig = _measure_audio_signature(raw_sub_bytes, raw_sub_mime)
                raw_preview_url = ""
            else:
                compare_raw_sig = raw_batch_sig

            # Gate 2b: Acoustic-Delta Gate (must produce distinct waveform/bytes in live/injected synth)
            if not (dry_run and judge_fn is None) and not _has_real_acoustic_delta(compare_raw_sig, cur_sig):
                for w in remaining:
                    state_by_word[w]["acoustic_noop"] = True
                    state_by_word[w]["needs_manual_phonetic"] = True
                    state_by_word[w]["suggested_override"] = w
                break

            coached_preview_url = ""
            delta_ms = int(cur_sig.get("dur_ms", 0)) - int(compare_raw_sig.get("dur_ms", 0))
            delta_rms = round(float(cur_sig.get("rms_dbfs", 0.0)) - float(compare_raw_sig.get("rms_dbfs", 0.0)), 2)
            for w in remaining:
                state_by_word[w]["audio_delta_ms"] = delta_ms
                state_by_word[w]["rms_delta_db"] = delta_rms

        grades, model_used = await asyncio.to_thread(
            _grade_clip,
            audio_bytes,
            mime_type,
            remaining,
            rnd,
            {k: v.get("suggested_override", "") for k, v in overrides_by_word.items()},
            prior_attempts if rnd >= 2 else None,
        )

        # Map grades cleanly back to ordered words
        grade_map: Dict[str, Dict[str, Any]] = {}
        for idx, item in enumerate(grades):
            if not isinstance(item, dict):
                continue
            w_key = _nfc(item.get("word") or (remaining[idx] if idx < len(remaining) else ""))
            if w_key:
                grade_map[w_key] = item

        next_remaining: List[str] = []
        noop_words_for_retry: List[str] = []
        for idx_w, w in enumerate(remaining):
            spoken_now = synth_texts[idx_w] if idx_w < len(synth_texts) else w
            g = grade_map.get(w) or {}
            score = max(1, min(10, int(round(float(g.get("score_1_to_10") or 7)))))
            err_type = str(g.get("error_type") or "ok").strip().lower()
            if err_type not in _VALID_ERROR_TYPES:
                err_type = "ok" if score >= 9 else "nuqta_missing"
            fix_mode = str(g.get("suggested_fix_mode") or "nuqta").strip().lower()
            if fix_mode not in VALID_MODES:
                fix_mode = "nuqta"
            raw_sug = g.get("suggested_override") or overrides_by_word.get(w, {}).get("suggested_override") or w
            suggested_ov = _strip_ssml_xml(raw_sug) if not allow_ipa else _nfc(raw_sug)
            if not allow_ipa and fix_mode == "ipa":
                fix_mode = "syllable_break" if "-" in suggested_ov else "nuqta"
            # Enforce strict per-engine script purity so Gemini suggestions never cross-bleed scripts
            if eg == "ur-PK" and re.search(r"[\u0900-\u097F]", suggested_ov):
                suggested_ov = w
            elif eg == "en-IN" and re.search(r"[\u0900-\u097F\u0600-\u06FF]", suggested_ov):
                suggested_ov = w
            elif eg == "hi-IN" and re.search(r"[\u0600-\u06FF]", suggested_ov) and not re.search(r"[\u0900-\u097F]", suggested_ov):
                suggested_ov = w
            heard_as = _nfc(g.get("heard_as") or "")
            ipa_val = _nfc(g.get("ipa") or overrides_by_word.get(w, {}).get("ipa") or "")
            ear_flag = _needs_human_ear_check(w, suggested_ov, g.get("needs_human_ear_check"))

            rec = state_by_word[w]
            if rec["before_score"] is None:
                rec["before_score"] = score
            prev_best = int(rec.get("_best_after", 0) or 0)
            if score >= prev_best:
                rec["_best_after"] = score
                rec["after_score"] = score
                rec["heard_as"] = heard_as
                rec["error_type"] = err_type
                if rnd == 1 or score >= prev_best:
                    rec["suggested_fix_mode"] = fix_mode
                    rec["suggested_override"] = spoken_now if score >= 9 else suggested_ov
                    rec["ipa"] = ipa_val
                    rec["needs_human_ear_check"] = ear_flag

            if score < 9:
                if spoken_now != w and spoken_now not in tried_overrides_by_word[w]:
                    tried_overrides_by_word[w].append(spoken_now)
                prior_attempts[w] = {
                    "spoken": spoken_now,
                    "score": score,
                    "heard_as": heard_as,
                    "error_type": err_type,
                    "rejected": list(tried_overrides_by_word[w]),
                }
                # Gate 1: Text-Change & Hyphen-Cap Gate (<= 1 hyphen) & no-repeat guard
                already_tried = suggested_ov in tried_overrides_by_word[w]
                if _is_noop_override(w, suggested_ov, eg) or _exceeds_hyphen_limit(suggested_ov, eg, w) or _invents_z_from_j(w, suggested_ov, eg) or _drops_valid_nuqta(w, suggested_ov, eg) or already_tried:
                    noop_words_for_retry.append(w)
                else:
                    overrides_by_word[w] = {
                        "suggested_fix_mode": fix_mode,
                        "suggested_override": suggested_ov,
                        "ipa": ipa_val if allow_ipa else "",
                    }
                    next_remaining.append(w)
            elif spoken_now != w:
                # Word hit >= 9 using `spoken_now`; lock exact verified form
                rec["after_score"] = score
                rec["suggested_override"] = spoken_now
                rec["suggested_fix_mode"] = "syllable_break" if "-" in spoken_now else fix_mode

        for rec in state_by_word.values():
            rec.pop("_best_after", None)

        if noop_words_for_retry and rnd < rounds_cap:
            if not (dry_run and judge_fn is None):
                forced_map = await asyncio.to_thread(
                    _gemini_force_different_respellings,
                    noop_words=noop_words_for_retry,
                    engine_group=eg,
                    allow_ipa=allow_ipa,
                )
            else:
                forced_map = {}
            for w in noop_words_for_retry:
                fixed = forced_map.get(w)
                if (
                    fixed
                    and not _is_noop_override(w, fixed.get("suggested_override"), eg)
                    and not _exceeds_hyphen_limit(fixed.get("suggested_override"), eg, w)
                    and not _invents_z_from_j(w, fixed.get("suggested_override"), eg)
                    and not _drops_valid_nuqta(w, fixed.get("suggested_override"), eg)
                ):
                    f_ov = fixed["suggested_override"]
                    f_mode = fixed["suggested_fix_mode"]
                    if not allow_ipa and f_mode == "ipa":
                        f_mode = "syllable_break" if "-" in f_ov else "nuqta"
                    state_by_word[w]["suggested_override"] = f_ov
                    state_by_word[w]["suggested_fix_mode"] = f_mode
                    state_by_word[w]["needs_human_ear_check"] = _needs_human_ear_check(w, f_ov, state_by_word[w].get("needs_human_ear_check"))
                    overrides_by_word[w] = {"suggested_fix_mode": f_mode, "suggested_override": f_ov, "ipa": ""}
                    next_remaining.append(w)
                else:
                    state_by_word[w]["needs_manual_phonetic"] = True

        remaining = next_remaining

    # Gate 3: Strict Improvement + Anti-No-Op + Hyphen-Cap + Isolated Per-Word Delta Gate
    staged_items: List[Dict[str, Any]] = []
    for w in clean_words:
        rec = state_by_word[w]
        b_sc = int(rec.get("before_score") or 0)
        a_sc = int(rec.get("after_score") or b_sc)
        sug = _strip_ssml_xml(rec.get("suggested_override") or w) if not allow_ipa else _nfc(rec.get("suggested_override") or w)
        mode = str(rec.get("suggested_fix_mode") or "nuqta").strip().lower()
        if not allow_ipa and mode == "ipa":
            mode = "syllable_break" if "-" in sug else "nuqta"
        if rec.get("acoustic_noop") or rec.get("needs_manual_phonetic"):
            continue
        if _is_noop_override(w, sug, eg) or _exceeds_hyphen_limit(sug, eg, w) or _invents_z_from_j(w, sug, eg) or _drops_valid_nuqta(w, sug, eg):
            continue
        if (not allow_ipa) and mode == "ipa":
            continue
        if a_sc <= b_sc or a_sc < 8:
            continue

        # Measure true isolated single-word acoustic delta (raw word vs coached override)
        if not (dry_run and judge_fn is None):
            try:
                raw_w_bytes, raw_w_mime = await _synth_clip([w])
                coach_w_bytes, coach_w_mime = await _synth_clip([sug])
                raw_w_sig = _measure_audio_signature(raw_w_bytes, raw_w_mime)
                coach_w_sig = _measure_audio_signature(coach_w_bytes, coach_w_mime)
                if raw_w_sig.get("decoded") and coach_w_sig.get("decoded"):
                    if not _has_real_acoustic_delta(raw_w_sig, coach_w_sig):
                        rec["acoustic_noop"] = True
                        rec["needs_manual_phonetic"] = True
                        continue
                    rec["audio_delta_ms"] = int(coach_w_sig.get("dur_ms", 0)) - int(raw_w_sig.get("dur_ms", 0))
                    rec["rms_delta_db"] = round(float(coach_w_sig.get("rms_dbfs", 0.0)) - float(raw_w_sig.get("rms_dbfs", 0.0)), 2)
            except Exception:
                pass

        fix_id = f"fix_{uuid.uuid4().hex[:10]}"
        entry = {
            "fix_id": fix_id,
            "engine_group": eg,
            "sample_voice_id": voice_id,
            "word": w,
            "before_score": b_sc,
            "after_score": a_sc,
            "heard_as": rec.get("heard_as", ""),
            "error_type": rec.get("error_type", "ok"),
            "suggested_fix_mode": mode,
            "suggested_override": sug,
            "syllable_break": sug if mode == "syllable_break" else "",
            "ipa": rec.get("ipa", ""),
            "audio_delta_ms": int(rec.get("audio_delta_ms") or 0),
            "rms_delta_db": float(rec.get("rms_delta_db") or 0.0),
            "needs_human_ear_check": bool(rec.get("needs_human_ear_check")),
            "raw_preview_url": raw_preview_url,
            "coached_preview_url": coached_preview_url or raw_preview_url,
            "status": "pending",
            "created_at": round(time.time(), 3),
        }
        staged_items.append(entry)

    with get_path_lock(pending_path or PENDING_COACH_FILE):
        store = load_pending_coach_store(pending_path)
        existing_pending = [
            it for it in store.get("pending_fixes", [])
            if not (it.get("engine_group") == eg and it.get("word") in {s["word"] for s in staged_items})
        ]
        existing_pending.extend(staged_items)
        store["pending_fixes"] = existing_pending[-250:]
        _save_pending_coach_store(store, pending_path)

    return {
        "success": True,
        "engine_group": eg,
        "sample_voice_id": voice_id,
        "recitor_profile": {
            "profile_id": recitor_prof.get("profile_id"),
            "display_name": recitor_prof.get("display_name"),
            "reason": recitor_prof.get("reason"),
            "selection_mode": recitor_prof.get("selection_mode"),
        },
        "model_used": model_used,
        "rounds_run": rounds_run,
        "words_audited": len(clean_words),
        "staged_count": len(staged_items),
        "raw_preview_url": raw_preview_url,
        "coached_preview_url": coached_preview_url or raw_preview_url,
        "word_results": [state_by_word[w] for w in clean_words],
        "staged_fixes": staged_items,
    }


def audit_and_train_word_batch(
    words: Sequence[str],
    engine_group: str = "hi-IN",
    sample_voice_id: Optional[str] = None,
    max_rounds: int = 3,
    *,
    pending_path: Optional[Path] = None,
    synthesizer_fn: Optional[Callable[..., Any]] = None,
    judge_fn: Optional[Callable[..., Any]] = None,
    dry_run: bool = False,
    save_previews: bool = True,
    reciter_style_override: Optional[str] = None,
    context_text: str = "",
) -> Dict[str, Any]:
    """Synchronous CLI wrapper around `async_audit_and_train_word_batch`."""
    return asyncio.run(
        async_audit_and_train_word_batch(
            words=words,
            engine_group=engine_group,
            sample_voice_id=sample_voice_id,
            max_rounds=max_rounds,
            pending_path=pending_path,
            synthesizer_fn=synthesizer_fn,
            judge_fn=judge_fn,
            dry_run=dry_run,
            save_previews=save_previews,
            reciter_style_override=reciter_style_override,
            context_text=context_text,
        )
    )


def approve_pending_fix(fix_id: str, *, pending_path: Optional[Path] = None) -> Dict[str, Any]:
    """
    Commits an owner-approved pending fix permanently into
    `pronunciation_fixes.json['__engine_scoped__'][engine_group]` so runtime TTS
    and Reel exports pay zero Gemini API cost for trained words forever.
    """
    ensure_persistent_repo_writable()
    target_id = str(fix_id or "").strip()
    if not target_id:
        raise ValueError("fix_id is required.")

    p_path = pending_path or PENDING_COACH_FILE
    with get_path_lock(p_path):
        store = load_pending_coach_store(p_path)
        pending = list(store.get("pending_fixes", []))
        match_idx = next((i for i, it in enumerate(pending) if str(it.get("fix_id") or "") == target_id), None)
        if match_idx is None:
            raise KeyError(f"Pending fix '{target_id}' not found.")

        item = dict(pending.pop(match_idx))
        eg_val = str(item.get("engine_group") or "hi-IN")
        word_val = _nfc(item.get("word") or "")
        allow_ssml = _is_ssml_supported_for_coach(str(item.get("sample_voice_id") or ""))
        spoken_val = _strip_ssml_xml(item.get("suggested_override") or word_val) if not allow_ssml else _nfc(item.get("suggested_override") or word_val)
        mode_val = str(item.get("suggested_fix_mode") or "nuqta").strip().lower()
        if not allow_ssml and mode_val == "ipa":
            mode_val = "syllable_break" if "-" in spoken_val else "nuqta"
        if _is_noop_override(word_val, spoken_val, eg_val):
            raise ValueError(f"Refusing to lock no-op pronunciation override for '{word_val}'.")
        if _exceeds_hyphen_limit(spoken_val, eg_val, word_val):
            raise ValueError(f"Refusing to lock multi-hyphen/stutter pronunciation override '{spoken_val}' for '{word_val}'.")
        if _drops_valid_nuqta(word_val, spoken_val, eg_val):
            raise ValueError(f"Refusing to lock nuqta-dropping override '{spoken_val}' for '{word_val}'.")
        if _invents_z_from_j(word_val, spoken_val, eg_val):
            raise ValueError(f"Refusing to invent Z/ज़ from hard J for '{word_val}' -> '{spoken_val}'.")
        save_res = save_engine_scoped_fix(
            engine_group=eg_val,
            word=word_val,
            spoken=spoken_val,
            mode=mode_val,
            ipa=str(item.get("ipa") or "") if allow_ssml else "",
            syllable_fallback=str(item.get("syllable_break") or ""),
            meta={
                "before_score": item.get("before_score"),
                "after_score": item.get("after_score"),
                "needs_human_ear_check": bool(item.get("needs_human_ear_check")),
                "approved_at": round(time.time(), 3),
            },
        )
        if not save_res.get("success"):
            raise ValueError(save_res.get("error") or "Failed to lock pronunciation fix.")

        item["status"] = "approved"
        item["approved_at"] = round(time.time(), 3)
        history = list(store.get("approved_history", []))
        history.append(item)
        store["pending_fixes"] = pending
        store["approved_history"] = history[-200:]
        _save_pending_coach_store(store, p_path)

    return {"success": True, "approved": item, "locked_rule": save_res["rule"]}


def dismiss_pending_fix(fix_id: str, *, pending_path: Optional[Path] = None) -> Dict[str, Any]:
    """Removes a pending coach candidate without modifying active pronunciation rules."""
    ensure_persistent_repo_writable()
    target_id = str(fix_id or "").strip()
    if not target_id:
        raise ValueError("fix_id is required.")

    p_path = pending_path or PENDING_COACH_FILE
    with get_path_lock(p_path):
        store = load_pending_coach_store(p_path)
        pending = list(store.get("pending_fixes", []))
        kept = [it for it in pending if str(it.get("fix_id") or "") != target_id]
        if len(kept) == len(pending):
            raise KeyError(f"Pending fix '{target_id}' not found.")
        store["pending_fixes"] = kept
        _save_pending_coach_store(store, p_path)

    return {"success": True, "dismissed_id": target_id}


def approve_clean_pending_fixes(
    *,
    pending_path: Optional[Path] = None,
    min_after_score: int = 9,
    allow_ear_check: bool = False,
) -> Dict[str, Any]:
    """
    Safely locks pending pronunciation overrides verified at `after_score >= min_after_score`
    (with genuine acoustic delta, zero no-ops, and <= 1 hyphen). Skips `needs_human_ear_check`
    guttural items unless `allow_ear_check=True`.
    """
    ensure_persistent_repo_writable()
    purge_noop_pending_fixes(pending_path=pending_path)
    p_path = pending_path or PENDING_COACH_FILE
    store = load_pending_coach_store(p_path)
    candidates = list(store.get("pending_fixes", []))
    approved_words: List[str] = []
    skipped_ear = 0
    skipped_low = 0
    for item in candidates:
        fid = str(item.get("fix_id") or "")
        a_sc = int(item.get("after_score") or 0)
        b_sc = int(item.get("before_score") or 0)
        if a_sc < int(min_after_score) or a_sc <= b_sc:
            skipped_low += 1
            continue
        if bool(item.get("needs_human_ear_check")) and not allow_ear_check:
            skipped_ear += 1
            continue
        try:
            res = approve_pending_fix(fid, pending_path=p_path)
            if res.get("success"):
                approved_words.append(f"{item.get('engine_group')}:{item.get('word')}->{item.get('suggested_override')}")
        except Exception:
            pass
    after_store = load_pending_coach_store(p_path)
    return {
        "success": True,
        "approved_count": len(approved_words),
        "skipped_ear_check": skipped_ear,
        "skipped_low_score": skipped_low,
        "remaining_pending": len(after_store.get("pending_fixes", [])),
        "approved_words": approved_words,
    }


# ---------------------------------------------------------------------------
# Stage 3: Unseen Tricky-Word Detector
# ---------------------------------------------------------------------------

def detect_unseen_tricky_words(text: str, engine_group: str = "hi-IN", *, max_words: int = 15) -> Dict[str, Any]:
    """
    Scans Hindi/Urdu/Hinglish text for candidate nuqta, tatsam conjunct, or compound
    words not yet covered in the locked lexicon or curated poetic seed for `engine_group`.
    """
    raw = _nfc(text or "")
    eg = engine_group if engine_group in ENGINE_GROUPS else "hi-IN"
    if not raw:
        return {"engine_group": eg, "unseen_words": [], "total_tokens": 0}

    known: set[str] = set()
    for row in POETIC_PRONUNCIATION_SEED:
        for f in ("displayHindi", "spokenHindi", "hinglish"):
            v = _nfc(row.get(f, ""))
            if v:
                known.add(v.lower() if _is_latin_only(v) else v)
        for lst in ("wrongHindi", "hinglishVariants"):
            for v in row.get(lst, []) or []:
                cv = _nfc(v)
                if cv:
                    known.add(cv.lower() if _is_latin_only(cv) else cv)
    for r in CURATED_IZAFAT_RULES:
        m_val = _nfc(r.get("match", ""))
        if m_val:
            known.add(m_val)
    for k in load_all_pronunciation_fixes().keys():
        ck = _nfc(k)
        if ck:
            known.add(ck.lower() if _is_latin_only(ck) else ck)
    for k in load_engine_scoped_fixes(eg).keys():
        ck = _nfc(k)
        if ck:
            known.add(ck.lower() if _is_latin_only(ck) else ck)

    tokens = re.findall(r"[\u0900-\u097F\u0600-\u06FFa-zA-Z]+(?:-[\u0900-\u097F\u0600-\u06FFa-zA-Z]+)*", raw)
    unseen: List[str] = []
    seen_tok = set()
    for tok in tokens:
        c = _nfc(tok)
        low = c.lower()
        if len(c) < 4 or c in _STOPWORDS_SCAN or low in _STOPWORDS_SCAN:
            continue
        k = low if _is_latin_only(c) else c
        if k in known or k in seen_tok:
            continue
        is_tricky = bool(
            "-" in c
            or "्" in c
            or "\u093c" in unicodedata.normalize("NFD", c)
            or re.search(r"[खगजफकख़ग़ज़फ़क़]", c)
            or re.search(r"[خغزذضظفق]", c)
            or (re.search(r"(kh|gh|zh|qa|za|fa)", low) if _is_latin_only(c) else False)
        )
        if is_tricky:
            seen_tok.add(k)
            unseen.append(c)
            if len(unseen) >= max_words:
                break

    return {"engine_group": eg, "unseen_words": unseen, "total_tokens": len(tokens)}
