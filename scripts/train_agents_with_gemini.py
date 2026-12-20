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
from backend.gemini_emotion_director import calibrate_mood_with_gemini  # noqa: E402
from backend.gemini_voice_coach import (  # noqa: E402
    ENGINE_GROUPS,
    PENDING_COACH_FILE,
    REPRESENTATIVE_VOICE_BY_GROUP,
    audit_and_train_word_batch,
    seed_hindustani_vocab_batch,
)
from backend.poetic_pronunciation_seed import POETIC_PRONUNCIATION_SEED  # noqa: E402
from backend.universal_phonetics import _atomic_write_json  # noqa: E402

DEFAULT_CHECKPOINT_FILE = DATA_DIR / ".coach_cli_checkpoint.json"

DEFAULT_THEMES = (
    "classical urdu ghazal longing and heartache",
    "sufi spirituality and nocturnal mehfil",
    "hindustani dastaan storytelling and dialogue",
    "everyday conversational hindi-urdu nuances with nuqta and schwa traps",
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


def _collect_target_words(engine_group: str, pending_path: Path, limit: int) -> List[str]:
    words: List[str] = []
    seen = set()

    if pending_path.exists():
        try:
            with open(pending_path, "r", encoding="utf-8") as fh:
                p_doc = json.load(fh)
            for item in p_doc.get("vocab_entries", []):
                w = str(item.get("canonical_nuqta_hindi") or item.get("word") or "").strip()
                if w and w not in seen:
                    seen.add(w)
                    words.append(w)
        except Exception:
            pass

    for seed in POETIC_PRONUNCIATION_SEED:
        w = (
            str(seed.get("hinglish") or "")
            if engine_group == "en-IN"
            else str(seed.get("displayHindi") or seed.get("spokenHindi") or "")
        ).strip()
        if w and w not in seen:
            seen.add(w)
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

    words = _collect_target_words(args.engine, pending_path, limit=args.limit)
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


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Mehfil Gemini Coach & Emotion Calibrator CLI")
    parser.add_argument("--mode", required=True, choices=["vocab", "audio-pronunciation", "calibrate-emotions"])
    parser.add_argument("--engine", default="hi-IN", choices=list(ENGINE_GROUPS))
    parser.add_argument("--voice", default=None, help="Optional override voice_id inside the engine group")
    parser.add_argument("--count", type=int, default=200, help="Vocab count for --mode vocab")
    parser.add_argument("--batch-size", type=int, default=12, help="Words per batched audio clip (1..15) or vocab batch")
    parser.add_argument("--limit", type=int, default=60, help="Max words for --mode audio-pronunciation")
    parser.add_argument("--moods", default="all", help="'all' or comma-separated mood keys for --mode calibrate-emotions")
    parser.add_argument("--max-rounds", type=int, default=3, help="Max Gemini retry rounds per batch/mood (1..3)")
    parser.add_argument("--rpm", type=float, default=10.0, help="Target Gemini requests per minute throttle")
    parser.add_argument("--dry-run", action="store_true", help="Run full pipeline cleanly without external Gemini API calls")
    parser.add_argument("--force", action="store_true", help="Ignore resume checkpoint for audio-pronunciation")
    parser.add_argument("--skip-existing", action="store_true", help="Keep already-calibrated moods untouched during contrast sweep")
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
    return run_calibrate_emotions_mode(args)


if __name__ == "__main__":
    raise SystemExit(main())
