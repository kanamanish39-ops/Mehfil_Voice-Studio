"""
Mehfil Voice Studio — Offline Gemini Coach & Emotion Calibration CLI Runner
===========================================================================
Runs bulk Stage 1 vocabulary seeding, Stage 2 batched Audio-Judge pronunciation
audits (with resume checkpoints), and 12-mood Emotion Engine calibration sweeps
safely on your local machine without hitting Vercel serverless timeouts or read-only
filesystem guards.

Examples:
  python -B scripts/train_agents_with_gemini.py --mode vocab --count 200 --engine hi-IN
  python -B scripts/train_agents_with_gemini.py --mode audio-pronunciation --engine hi-IN --batch-size 12 --limit 60
  python -B scripts/train_agents_with_gemini.py --mode calibrate-emotions --engine hi-IN --moods all
  python -B scripts/train_agents_with_gemini.py --mode audio-pronunciation --dry-run
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.config import DATA_DIR  # noqa: E402
from backend.emotion_engine import EMOTION_CALIBRATION_FILE, EMOTION_PROFILES  # noqa: E402
from backend.gemini_emotion_director import (  # noqa: E402
    WEBSITE_DISTINCT_VOICE_SPECS,
    async_calibrate_voice_role_pair_with_gemini,
    async_train_distinct_voice_tone_with_gemini,
    calibrate_mood_with_gemini,
    rank_best_human_pairs_with_gemini,
    verify_studio_audio_with_gemini,
)
from backend.gemini_voice_coach import (  # noqa: E402
    ENGINE_GROUPS,
    PENDING_COACH_FILE,
    REPRESENTATIVE_VOICE_BY_GROUP,
    approve_clean_pending_fixes,
    audit_and_train_word_batch,
    seed_hindustani_vocab_batch,
)
from backend.poetic_pronunciation_seed import POETIC_PRONUNCIATION_SEED  # noqa: E402
from backend.script_sync import convert_poem_all_scripts  # noqa: E402
from backend.universal_phonetics import _atomic_write_json, load_engine_scoped_fixes  # noqa: E402

DEFAULT_CHECKPOINT_FILE = DATA_DIR / ".coach_cli_checkpoint.json"

DEFAULT_THEMES = (
    "classical urdu ghazal longing and heartache",
    "sufi spirituality and nocturnal mehfil",
    "hindustani dastaan storytelling and dialogue",
    "everyday conversational hindi-urdu nuances with nuqta and schwa traps",
    "literary hindi tatsam conjuncts and soft vowel endings",
    "monsoon dusk romance and silent separation imagery",
    "philosophical couplets on time, fate, and memory",
    "intimate storytelling scenes with expressive emotional beats",
)


def _load_checkpoint(path: Path) -> Dict[str, Any]:
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as fh:
                d = json.load(fh)
            if isinstance(d, dict):
                return d
        except Exception:
            pass
    return {"completed_batches": {}, "calibrated_moods": {}}


def _matches_engine_script(word: str, engine_group: str) -> bool:
    if not word:
        return False
    has_dev = any("\u0900" <= ch <= "\u097f" for ch in word)
    has_ur = any("\u0600" <= ch <= "\u06ff" for ch in word)
    has_lat = any(("a" <= ch.lower() <= "z") for ch in word)
    if engine_group == "ur-PK":
        return has_ur and not has_dev and not has_lat
    if engine_group == "en-IN":
        return has_lat and not has_dev and not has_ur
    return has_dev and not has_ur and not has_lat


def _collect_target_words(
    engine_group: str,
    pending_path: Path,
    limit: int,
    *,
    skip_locked: bool = True,
) -> List[str]:
    words: List[str] = []
    seen = set()
    locked = load_engine_scoped_fixes(engine_group) if skip_locked else {}
    locked_clean = {
        (k.lower() if engine_group == "en-IN" else k)
        for k, v in (locked or {}).items()
        if int((v or {}).get("after_score", 9) or 9) >= 9
    }

    if pending_path.exists():
        try:
            with open(pending_path, "r", encoding="utf-8") as fh:
                p_doc = json.load(fh)
            for item in p_doc.get("vocab_entries", []):
                item_eg = str(item.get("engine_group") or "").strip()
                if engine_group == "ur-PK":
                    w = str(item.get("urdu_nastaliq") or (item.get("word") if item_eg == "ur-PK" else "") or "").strip()
                elif engine_group == "en-IN":
                    if item_eg and item_eg != "en-IN":
                        continue
                    w = str(item.get("word") or "").strip()
                else:
                    if item_eg and item_eg != "hi-IN":
                        continue
                    w = str(item.get("canonical_nuqta_hindi") or item.get("word") or "").strip()
                if not _matches_engine_script(w, engine_group):
                    continue
                dk = w.lower() if engine_group == "en-IN" else w
                if w and dk not in seen and dk not in locked_clean:
                    seen.add(dk)
                    words.append(w)
        except Exception:
            pass

    for seed in POETIC_PRONUNCIATION_SEED:
        if engine_group == "en-IN":
            w = str(seed.get("hinglish") or "").strip()
        elif engine_group == "ur-PK":
            hi_w = str(seed.get("spokenHindi") or seed.get("displayHindi") or "").strip()
            w = str(seed.get("urdu") or (convert_poem_all_scripts(hi_w, source_script="hindi").get("urdu") if hi_w else "") or "").strip()
            # Ensure genuine Urdu script (zero Devanagari leakage)
            if not w or any("\u0900" <= ch <= "\u097f" for ch in w):
                w = ""
        else:
            w = str(seed.get("displayHindi") or seed.get("spokenHindi") or "").strip()
        dk = w.lower() if engine_group == "en-IN" else w
        if w and dk not in seen and dk not in locked_clean:
            seen.add(dk)
            words.append(w)

    return words[:max(1, int(limit))]


def run_vocab_mode(args: argparse.Namespace) -> int:
    total_target = max(1, int(args.count))
    batch_size = max(5, min(50, int(args.batch_size)))
    pending_path = Path(args.pending_file) if args.pending_file else PENDING_COACH_FILE
    sleep_sec = max(0.0, 60.0 / max(1.0, float(args.rpm))) if not args.dry_run else 0.0

    script_map = {"ur-PK": "urdu", "en-IN": "hinglish"}.get(args.engine, "hindi")
    added_total = 0
    batch_idx = 0

    print(f"[VOCAB-SEED] Engine={args.engine} | Script={script_map} | Target={total_target} | DryRun={args.dry_run}")
    while added_total < total_target:
        theme = DEFAULT_THEMES[batch_idx % len(DEFAULT_THEMES)]
        ask_count = min(batch_size, total_target - added_total)
        res = seed_hindustani_vocab_batch(
            words_or_theme=f"{theme} (batch {batch_idx + 1})",
            target_script=script_map,
            batch_size=ask_count,
            engine_group=args.engine,
            pending_path=pending_path,
            dry_run=bool(args.dry_run),
        )
        added_total += int(res.get("added_count", 0))
        batch_idx += 1
        print(
            f"  Batch #{batch_idx}: +{res.get('added_count', 0)} staged "
            f"(dups skipped={res.get('skipped_duplicates', 0)}, model={res.get('model_used')}) | "
            f"Total={added_total}/{total_target}"
        )
        if args.dry_run or batch_idx >= 8 or int(res.get("added_count", 0)) == 0:
            break
        if sleep_sec > 0 and added_total < total_target:
            time.sleep(sleep_sec)

    print(f"[VOCAB-SEED] Complete: {added_total} entries -> {pending_path}")
    return 0


def run_audio_pronunciation_mode(args: argparse.Namespace) -> int:
    pending_path = Path(args.pending_file) if args.pending_file else PENDING_COACH_FILE
    ckpt_path = Path(args.checkpoint_file) if args.checkpoint_file else DEFAULT_CHECKPOINT_FILE
    ckpt = _load_checkpoint(ckpt_path)

    words = _collect_target_words(args.engine, pending_path, limit=args.limit, skip_locked=not bool(args.force))
    batch_size = max(1, min(15, int(args.batch_size)))
    voice_id = args.voice or REPRESENTATIVE_VOICE_BY_GROUP.get(args.engine, "hi-IN-MadhurNeural")
    sleep_sec = max(0.0, 60.0 / max(1.0, float(args.rpm))) if not args.dry_run else 0.0

    batches = [words[i:i + batch_size] for i in range(0, len(words), batch_size)]
    print(
        f"[AUDIO-PRONUNCIATION] Engine={args.engine} | Voice={voice_id} | Words={len(words)} | "
        f"Batches={len(batches)} | DryRun={args.dry_run}"
    )

    for idx, batch in enumerate(batches, start=1):
        sig = hashlib.sha256(f"{args.engine}|{voice_id}|{'|'.join(batch)}".encode("utf-8")).hexdigest()[:16]
        if not args.force and ckpt.get("completed_batches", {}).get(sig):
            print(f"  Batch {idx}/{len(batches)} [SKIPPED via checkpoint {sig}]")
            continue

        # Offline deterministic synth stub in --dry-run mode if Edge-TTS / network isn't desired
        synth_stub = (lambda **kwargs: (b"ID3" + b"\x00" * 256, "audio/mp3")) if args.dry_run else None
        res = audit_and_train_word_batch(
            words=batch,
            engine_group=args.engine,
            sample_voice_id=voice_id,
            max_rounds=args.max_rounds,
            pending_path=pending_path,
            synthesizer_fn=synth_stub,
            dry_run=bool(args.dry_run),
            save_previews=not args.dry_run,
        )
        scores = [f"{r['word']}:{r.get('before_score')}->{r.get('after_score')}" for r in res.get("word_results", [])[:5]]
        print(
            f"  Batch {idx}/{len(batches)}: rounds={res.get('rounds_run')} | staged={res.get('staged_count')} | "
            f"samples={', '.join(scores)}"
        )
        ckpt.setdefault("completed_batches", {})[sig] = {
            "engine_group": args.engine,
            "count": len(batch),
            "staged": res.get("staged_count", 0),
            "ts": round(time.time(), 2),
        }
        if not args.dry_run:
            _atomic_write_json(ckpt_path, ckpt)
        if sleep_sec > 0 and idx < len(batches):
            time.sleep(sleep_sec)

    print(f"[AUDIO-PRONUNCIATION] Done -> {pending_path}")
    return 0


def run_calibrate_emotions_mode(args: argparse.Namespace) -> int:
    cal_path = Path(args.calibration_file) if args.calibration_file else EMOTION_CALIBRATION_FILE
    voice_id = args.voice or REPRESENTATIVE_VOICE_BY_GROUP.get(args.engine, "hi-IN-MadhurNeural")
    if str(args.moods or "all").strip().lower() == "all":
        target_moods = list(EMOTION_PROFILES.keys())
    else:
        target_moods = [m.strip().lower() for m in str(args.moods).split(",") if m.strip()]

    sleep_sec = max(0.0, 60.0 / max(1.0, float(args.rpm))) if not args.dry_run else 0.0
    print(
        f"[EMOTION-CALIBRATION] Engine={args.engine} | Voice={voice_id} | Moods={len(target_moods)} | "
        f"DryRun={args.dry_run}"
    )

    target_sc = float(getattr(args, "target_score", 9.0) or 9.0)
    synth_stub = (lambda **kwargs: (b"ID3" + b"\x00" * 256, "audio/mp3")) if args.dry_run else None
    improved_count = 0
    for idx, mood_key in enumerate(target_moods, start=1):
        res = calibrate_mood_with_gemini(
            mood_key=mood_key,
            engine_group=args.engine,
            sample_voice_id=voice_id,
            max_rounds=args.max_rounds,
            cal_path=cal_path,
            synthesizer_fn=synth_stub,
            dry_run=bool(args.dry_run),
            contrast_mode=True,
            skip_if_calibrated=bool(args.skip_existing),
            target_score=target_sc,
            refine_existing=True,
        )
        if res.get("skipped_existing"):
            print(f"  [{idx}/{len(target_moods)}] mood={res['mood_key']:10s} | KEPT_EXISTING ({res['calibrated_score']:.2f})")
            continue
        if res.get("improved"):
            improved_count += 1
        print(
            f"  [{idx}/{len(target_moods)}] mood={res['mood_key']:10s} | "
            f"{res['baseline_score']:.2f} -> {res['calibrated_score']:.2f} | "
            f"contrast={res.get('contrast_clarity', 0):.1f} id={res.get('voice_identity_preserved', 0):.1f} | "
            f"improved={res['improved']} | model={res['model_used']}"
        )
        if sleep_sec > 0 and idx < len(target_moods):
            time.sleep(sleep_sec)

    print(f"[EMOTION-CALIBRATION] Complete: {improved_count}/{len(target_moods)} moods improved -> {cal_path}")
    return 0


def run_voice_roles_mode(args: argparse.Namespace) -> int:
    import asyncio
    from backend.voice_profiles import PROTECTED_LOCKED_VOICES

    cal_path = Path(args.calibration_file) if args.calibration_file else EMOTION_CALIBRATION_FILE
    voices = [vid for vid in WEBSITE_DISTINCT_VOICE_SPECS.keys() if vid not in PROTECTED_LOCKED_VOICES]
    if args.voice:
        voices = [v.strip() for v in str(args.voice).split(",") if v.strip() and v.strip() not in PROTECTED_LOCKED_VOICES]

    target_sc = float(getattr(args, "target_score", 9.0) or 9.0)
    sleep_sec = max(0.0, 60.0 / max(1.0, float(args.rpm))) if not args.dry_run else 0.0
    print(f"[VOICE-ROLES] Calibrating Voice 1 (Storyteller) vs Voice 2 (Poet) for {len(voices)} voices (Target>={target_sc:.1f}, DryRun={args.dry_run})")
    from backend.emotion_engine import load_emotion_calibrations
    existing_vcals = (load_emotion_calibrations(cal_path).get("voice_calibrations") or {}) if args.skip_existing else {}
    for idx, vid in enumerate(voices, start=1):
        v1_prev = float(((existing_vcals.get(vid) or {}).get("voice1_narrator") or {}).get("calibrated_score") or 0.0)
        if args.skip_existing and v1_prev >= target_sc:
            print(f"  [{idx}/{len(voices)}] {vid:24s} | KEPT_EXISTING (score={v1_prev:.2f})")
            continue
        res = asyncio.run(
            async_calibrate_voice_role_pair_with_gemini(
                vid,
                cal_path=cal_path,
                max_rounds=min(5, int(args.max_rounds or 4)),
                target_score=target_sc,
                refine_existing=True,
                dry_run=bool(args.dry_run),
            )
        )
        r1 = res["roles"]["voice1_narrator"]
        r2 = res["roles"]["voice2_poet"]
        print(
            f"  [{idx}/{len(voices)}] {vid:24s} | V1(Story) score={r1['score']:.2f} rate={r1['params']['rate_delta_pct']:+d}% pitch={r1['params']['pitch_delta_pct']:+.1f} "
            f"| V2(Poet) score={r2['score']:.2f} rate={r2['params']['rate_delta_pct']:+d}% pitch={r2['params']['pitch_delta_pct']:+.1f} (rounds={res.get('rounds_run', 1)})"
        )
        if sleep_sec > 0 and idx < len(voices):
            time.sleep(sleep_sec)

    pair_res = rank_best_human_pairs_with_gemini(cal_path=cal_path, dry_run=bool(args.dry_run))
    print(f"[VOICE-ROLES] Ranked {pair_res['pair_count']} distinct real-human Voice 1 <-> Voice 2 pairs -> {cal_path}")
    return 0


def run_distinct_voices_mode(args: argparse.Namespace) -> int:
    import asyncio
    from backend.emotion_engine import load_emotion_calibrations
    from backend.voice_profiles import PROTECTED_LOCKED_VOICES

    cal_path = Path(args.calibration_file) if args.calibration_file else EMOTION_CALIBRATION_FILE
    target_sc = float(getattr(args, "target_score", 9.0) or 9.0)
    voices = [vid for vid in WEBSITE_DISTINCT_VOICE_SPECS.keys() if vid not in PROTECTED_LOCKED_VOICES]
    if args.voice:
        voices = [v.strip() for v in str(args.voice).split(",") if v.strip() and v.strip() not in PROTECTED_LOCKED_VOICES]

    existing_vtp = (load_emotion_calibrations(cal_path).get("voice_tone_profiles") or {}) if args.skip_existing else {}
    sleep_sec = max(0.0, 60.0 / max(1.0, float(args.rpm))) if not args.dry_run else 0.0
    print(f"[DISTINCT-VOICES] Training {len(voices)} website voice models via Gemini (excluding Madhur & Kavya, Target>={target_sc:.1f})")
    for idx, vid in enumerate(voices, start=1):
        prev_rec = existing_vtp.get(vid) or {}
        if args.skip_existing and float(prev_rec.get("composite_score") or 0.0) >= target_sc and float(prev_rec.get("tone_distinctiveness") or 0.0) >= 8.5:
            print(f"  [{idx}/{len(voices)}] {vid:24s} | KEPT_EXISTING (score={prev_rec.get('composite_score'):.2f}, dist={prev_rec.get('tone_distinctiveness'):.1f})")
            continue
        res = asyncio.run(
            async_train_distinct_voice_tone_with_gemini(
                vid,
                cal_path=cal_path,
                max_rounds=min(5, int(args.max_rounds or 4)),
                target_score=target_sc,
                refine_existing=True,
                dry_run=bool(args.dry_run),
            )
        )
        p = res.get("params") or {}
        print(
            f"  [{idx}/{len(voices)}] {vid:24s} vs {res.get('compare_to'):22s} | score={res.get('composite_score'):.2f} "
            f"(dist={res.get('tone_distinctiveness'):.1f}, nat={res.get('human_naturalness'):.1f}) | "
            f"rate={p.get('rate_offset',0):+d}% pitch={p.get('pitch_offset',0):+d}Hz eq='{res.get('eq_filter','')}' (r={res.get('rounds_run',1)})"
        )
        if sleep_sec > 0 and idx < len(voices):
            time.sleep(sleep_sec)

    pair_res = rank_best_human_pairs_with_gemini(cal_path=cal_path, dry_run=bool(args.dry_run))
    print(f"[DISTINCT-VOICES] Updated {len(voices)} distinct voice tone profiles + {pair_res['pair_count']} pairs -> {cal_path}")
    return 0


def run_converge_all_mode(args: argparse.Namespace) -> int:
    """
    Runs iterative convergence passes (Pronunciation Coach + 12-Mood Engine + Voice 1/Voice 2 Roles)
    until targets reach `args.target_score` or `args.max_passes` completes, followed by real
    end-to-end audio verification with Gemini Audio Judge.
    """
    from backend.emotion_engine import load_emotion_calibrations

    target_sc = float(getattr(args, "target_score", 9.0) or 9.0)
    max_passes = max(1, min(5, int(getattr(args, "max_passes", 2) or 2)))
    cal_path = Path(args.calibration_file) if args.calibration_file else EMOTION_CALIBRATION_FILE
    pending_path = Path(args.pending_file) if args.pending_file else PENDING_COACH_FILE
    all_moods = ["sad", "romantic", "calm", "serious", "narration", "friendly", "whispering", "happy", "angry", "excited", "fearful", "neutral"]

    print(f"[CONVERGE-ALL] Starting multi-pass Gemini coaching loop (target={target_sc:.1f}, max_passes={max_passes}, DryRun={args.dry_run})")
    for p_idx in range(1, max_passes + 1):
        print(f"\n=== CONVERGENCE PASS {p_idx}/{max_passes} ===")
        # 0) Distinct Per-Voice Timbre & Register Training (All 19 website voices except Kavya & Madhur)
        args.skip_existing = True
        run_distinct_voices_mode(args)

        # 1) Voice 1 vs Voice 2 Roles (refine any below target_score, excluding Kavya & Madhur)
        args.skip_existing = True
        run_voice_roles_mode(args)

        # 2) Emotional Engine Moods across hi-IN, ur-PK, en-IN (refine any missing or < target_score)
        cal_doc = load_emotion_calibrations(cal_path)
        cals = cal_doc.get("calibrations") or {}
        for eg_name in ("hi-IN", "ur-PK", "en-IN"):
            eg_map = cals.get(eg_name) or {}
            todo_moods = [m for m in all_moods if float((eg_map.get(m) or {}).get("calibrated_score") or 0.0) < target_sc]
            if not todo_moods:
                print(f"[CONVERGE-MOODS] {eg_name}: all 12 moods >= {target_sc:.1f}!")
                continue
            print(f"[CONVERGE-MOODS] {eg_name}: tuning {len(todo_moods)} moods (< {target_sc:.1f}): {','.join(todo_moods)}")
            saved_eng = args.engine
            saved_moods = args.moods
            saved_skip = args.skip_existing
            args.engine = eg_name
            args.moods = ",".join(todo_moods)
            args.skip_existing = False
            run_calibrate_emotions_mode(args)
            args.engine = saved_eng
            args.moods = saved_moods
            args.skip_existing = saved_skip

        # 3) Pronunciation Coach across hi-IN, ur-PK, en-IN for uncovered words
        for eg_name in ("hi-IN", "ur-PK", "en-IN"):
            saved_eng = args.engine
            args.engine = eg_name
            run_audio_pronunciation_mode(args)
            args.engine = saved_eng
            if getattr(args, "auto_approve_clean", False) and not args.dry_run:
                ap_res = approve_clean_pending_fixes(pending_path=pending_path, min_after_score=9, allow_ear_check=False)
                print(f"[AUTO-APPROVE] {eg_name}: locked={ap_res['approved_count']}, skipped_ear={ap_res['skipped_ear_check']}, remaining_pending={ap_res['remaining_pending']}")

        # Check convergence across roles & moods
        refreshed = load_emotion_calibrations(cal_path)
        rem_roles = sum(1 for v in (refreshed.get("voice_calibrations") or {}).values() if float((v.get("voice1_narrator") or {}).get("calibrated_score") or 0.0) < target_sc)
        rem_moods = sum(
            1
            for eg_n in ("hi-IN", "ur-PK", "en-IN")
            for m in all_moods
            if float((((refreshed.get("calibrations") or {}).get(eg_n) or {}).get(m) or {}).get("calibrated_score") or 0.0) < target_sc
        )
        print(f"[CONVERGE-STATUS] After pass {p_idx}: voices_below_target={rem_roles}, moods_below_target={rem_moods}")
        if rem_roles == 0 and rem_moods == 0:
            break

    print("\n=== END-TO-END LIVE AUDIO VERIFICATION ===")
    ver = verify_studio_audio_with_gemini(dry_run=bool(args.dry_run))
    print(f"[VERIFY-AUDIO] Overall={ver.get('overall_score')} | Passed={ver.get('passed')} | Model={ver.get('model_used')}")
    for c in ver.get("clips", []):
        print(f"  - {c.get('label')}: score={c.get('overall_score')} | sep={c.get('voice_separation')} | pron={c.get('pronunciation')} | {c.get('verdict')}")
    return 0


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Mehfil Gemini Coach & Emotion Calibrator CLI")
    parser.add_argument("--mode", required=True, choices=["vocab", "audio-pronunciation", "calibrate-emotions", "distinct-voices", "voice-roles", "rank-pairs", "converge-all", "verify-audio"])
    parser.add_argument("--engine", default="hi-IN", choices=list(ENGINE_GROUPS))
    parser.add_argument("--voice", default=None, help="Optional override voice_id inside the engine group")
    parser.add_argument("--count", type=int, default=200, help="Vocab count for --mode vocab")
    parser.add_argument("--batch-size", type=int, default=12, help="Words per batched audio clip (1..15) or vocab batch")
    parser.add_argument("--limit", type=int, default=60, help="Max words for --mode audio-pronunciation")
    parser.add_argument("--moods", default="all", help="'all' or comma-separated mood keys for --mode calibrate-emotions")
    parser.add_argument("--max-rounds", type=int, default=4, help="Max Gemini refinement rounds per batch/mood/voice (1..6)")
    parser.add_argument("--max-passes", type=int, default=2, help="Outer convergence passes for --mode converge-all")
    parser.add_argument("--target-score", type=float, default=9.0, help="Target Gemini score (default 9.0) before stopping refinement")
    parser.add_argument("--auto-approve-clean", action="store_true", help="Automatically lock non-guttural pronunciation fixes verified >= 9")
    parser.add_argument("--rpm", type=float, default=10.0, help="Target Gemini requests per minute throttle")
    parser.add_argument("--dry-run", action="store_true", help="Run full pipeline cleanly without external Gemini API calls")
    parser.add_argument("--force", action="store_true", help="Ignore resume checkpoint for audio-pronunciation")
    parser.add_argument("--skip-existing", action="store_true", help="Keep already-calibrated perfect records untouched")
    parser.add_argument("--pending-file", default=None, help="Optional override path for gemini_coach_pending.json")
    parser.add_argument("--calibration-file", default=None, help="Optional override path for emotion_calibration.json")
    parser.add_argument("--checkpoint-file", default=None, help="Optional override path for resume checkpoint JSON")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    if args.mode == "vocab":
        return run_vocab_mode(args)
    if args.mode == "audio-pronunciation":
        return run_audio_pronunciation_mode(args)
    if args.mode == "distinct-voices":
        return run_distinct_voices_mode(args)
    if args.mode == "voice-roles":
        return run_voice_roles_mode(args)
    if args.mode == "rank-pairs":
        res = rank_best_human_pairs_with_gemini(
            cal_path=Path(args.calibration_file) if args.calibration_file else EMOTION_CALIBRATION_FILE,
            dry_run=bool(args.dry_run),
        )
        print(f"[RANK-PAIRS] Ranked {res['pair_count']} pairs cleanly.")
        return 0
    if args.mode == "verify-audio":
        ver = verify_studio_audio_with_gemini(dry_run=bool(args.dry_run))
        print(f"[VERIFY-AUDIO] Overall={ver.get('overall_score')} | Passed={ver.get('passed')} | Model={ver.get('model_used')}")
        for c in ver.get("clips", []):
            print(f"  - {c.get('label')}: score={c.get('overall_score')} | sep={c.get('voice_separation')} | pron={c.get('pronunciation')} | {c.get('verdict')}")
        return 0 if ver.get("passed") else 1
    if args.mode == "converge-all":
        return run_converge_all_mode(args)
    return run_calibrate_emotions_mode(args)


if __name__ == "__main__":
    raise SystemExit(main())
