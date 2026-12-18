"""
Optional local RVC v2 voice-conversion bridge for Kavya (Signature Studio).

Runs Applio's isolated Python 3.12 CUDA worker (`tools/rvc/.venv`) over stdin/stdout
JSON IPC so:
  - Main project `.venv` and Vercel serverless deployment stay 100% dependency-free.
  - Multi-GB RVC toolkits and `.pth`/`.index` weights stay strictly local & git-ignored.
  - On Vercel (or any host without `data/rvc_models/kavya/kavya.pth`), `is_kavya_rvc_available()`
    returns False in <0.1ms and Kavya's standard pipeline runs untouched.
"""

from __future__ import annotations

import atexit
import json
import os
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

from pydub import AudioSegment

_REPO_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_RVC_ROOT = _REPO_ROOT / "tools" / "rvc"
_DEFAULT_MODEL_DIR = _REPO_ROOT / "data" / "rvc_models" / "kavya"
_DEFAULT_CONFIG_FILE = _REPO_ROOT / "data" / "rvc_models" / "applio_config.json"
_DEFAULT_LOGS_DIR = _REPO_ROOT / "data" / "rvc_models" / "logs"

_DEFAULT_CONVERSION_PARAMS: Dict[str, Any] = {
    "pitch": 0,
    "index_rate": 0.75,
    "volume_envelope": 0.25,
    "protect": 0.33,
    "edge_pitch": -3,
    "edge_index_rate": 0.70,
    "edge_protect": 0.35,
    "f0_method": "rmvpe",
    "embedder_model": "contentvec",
    "formant_shifting": False,
    "formant_qfrency": 1.0,
    "formant_timbre": 1.0,
    "f0_autotune": False,
    "f0_autotune_strength": 1.0,
    "proposed_pitch": False,
    "proposed_pitch_threshold": 155.0,
    "cleanup_mode": "off",
    "cleanup_strength": 12.0,
    "preferred_source": "local_veena",
}


def _env_disabled() -> bool:
    flag = str(os.environ.get("MEHFIL_KAVYA_RVC", "1")).strip().lower()
    return flag in ("0", "false", "off", "no", "disabled")


def _resolve_rvc_python(rvc_root: Path) -> Optional[Path]:
    override = str(os.environ.get("KAVYA_RVC_PYTHON", "")).strip()
    if override:
        p = Path(override)
        return p if p.is_file() else None
    candidates = [
        rvc_root / ".venv" / "Scripts" / "python.exe",
        rvc_root / ".venv" / "bin" / "python",
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def get_kavya_rvc_paths() -> Dict[str, Optional[Path]]:
    rvc_root = Path(os.environ.get("KAVYA_RVC_TOOL_DIR") or _DEFAULT_RVC_ROOT)
    model_dir = Path(os.environ.get("KAVYA_RVC_MODEL_DIR") or _DEFAULT_MODEL_DIR)
    pth_path = Path(os.environ.get("KAVYA_RVC_PTH") or (model_dir / "kavya.pth"))
    index_path = Path(os.environ.get("KAVYA_RVC_INDEX") or (model_dir / "kavya.index"))
    config_path = model_dir / "config.json"
    worker_script = rvc_root / "rvc" / "infer" / "worker.py"
    py_exe = _resolve_rvc_python(rvc_root)
    return {
        "rvc_root": rvc_root,
        "python": py_exe,
        "worker_script": worker_script if worker_script.is_file() else None,
        "pth": pth_path if pth_path.is_file() else None,
        "index": index_path if index_path.is_file() else None,
        "config": config_path if config_path.is_file() else None,
    }


def load_kavya_rvc_config() -> Dict[str, Any]:
    cfg = dict(_DEFAULT_CONVERSION_PARAMS)
    paths = get_kavya_rvc_paths()
    cfg_path = paths.get("config")
    if cfg_path and cfg_path.is_file():
        try:
            with cfg_path.open("r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception:
            pass
    return cfg


def get_remote_kavya_rvc_url() -> str:
    """Return validated server-only HTTPS URL for an optional free remote Kavya RVC v2 worker."""
    raw = str(os.environ.get("KAVYA_RVC_WORKER_URL") or "").strip().rstrip("/")
    if not raw:
        return ""
    low = raw.lower()
    if low.startswith("https://"):
        return raw
    # Allow loopback HTTP only in local development
    if not (os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME")):
        if low.startswith(("http://127.0.0.1", "http://localhost")):
            return raw
    return ""


def _has_local_kavya_rvc() -> bool:
    if os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
        return False
    paths = get_kavya_rvc_paths()
    return bool(paths["python"] and paths["worker_script"] and paths["pth"])


def is_kavya_rvc_available() -> bool:
    if _env_disabled():
        return False
    # Keep unit tests mocking TTS fast & deterministic unless explicitly enabled
    _in_unittest = False
    try:
        import sys as _sys
        _argv0 = str((_sys.argv or [""])[0]).replace("\\", "/").lower()
        if _argv0.endswith("/unittest/__main__.py") or _argv0.endswith("unittest/__main__.py"):
            _in_unittest = True
    except Exception:
        pass
    if (os.environ.get("PYTEST_CURRENT_TEST") or _in_unittest) and str(
        os.environ.get("MEHFIL_KAVYA_RVC_ALLOW_IN_TESTS", "")
    ).strip().lower() not in ("1", "true", "yes"):
        return False
    return _has_local_kavya_rvc() or bool(get_remote_kavya_rvc_url())


def get_kavya_rvc_preferred_source() -> str:
    """Return preferred dry-speech source ('edge_tts' or 'local_veena') when RVC is active."""
    if not is_kavya_rvc_available():
        return "local_veena"
    env_src = str(os.environ.get("MEHFIL_KAVYA_RVC_SOURCE", "")).strip().lower()
    if env_src in ("edge_tts", "local_veena"):
        return env_src
    cfg = load_kavya_rvc_config()
    src = str(cfg.get("preferred_source", "edge_tts")).strip().lower()
    return src if src in ("edge_tts", "local_veena") else "edge_tts"


def _release_competing_gpu_models() -> None:
    """Free local LLM / XTTS VRAM before running RVC on 4 GB GPUs."""
    try:
        import sys
        if "backend.local_indic_tts" in sys.modules:
            mod = sys.modules["backend.local_indic_tts"]
            unload_fn = getattr(mod, "_unload_active_llm", None)
            if callable(unload_fn):
                unload_fn()
    except Exception:
        pass
    try:
        import sys
        if "backend.voice_cloner" in sys.modules:
            vc_mod = sys.modules["backend.voice_cloner"]
            if getattr(vc_mod, "_XTTS_MODEL_SINGLETON", None) is not None:
                setattr(vc_mod, "_XTTS_MODEL_SINGLETON", None)
                try:
                    import torch
                    if torch.cuda.is_available():
                        torch.cuda.empty_cache()
                except Exception:
                    pass
    except Exception:
        pass


class _PersistentRvcWorker:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._proc: Optional[subprocess.Popen[str]] = None

    def _is_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def _ensure_started(self, timeout_sec: float = 90.0) -> None:
        if self._is_alive():
            return
        paths = get_kavya_rvc_paths()
        py_exe = paths["python"]
        worker_script = paths["worker_script"]
        rvc_root = paths["rvc_root"]
        if not py_exe or not worker_script or not rvc_root:
            raise RuntimeError("Local RVC worker environment is not installed.")

        env = os.environ.copy()
        env["PYTHONPATH"] = str(rvc_root)
        env["PYTHONUNBUFFERED"] = "1"
        env["APPLIO_CONFIG_FILE"] = str(_DEFAULT_CONFIG_FILE)
        env["APPLIO_LOGS_DIR"] = str(_DEFAULT_LOGS_DIR)

        creationflags = 0
        if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
            creationflags = subprocess.CREATE_NO_WINDOW

        proc = subprocess.Popen(
            [str(py_exe), str(worker_script)],
            cwd=str(rvc_root),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
            creationflags=creationflags,
        )
        self._proc = proc

        deadline = time.monotonic() + timeout_sec
        assert proc.stdout is not None
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                err_txt = ""
                if proc.stderr is not None:
                    try:
                        err_txt = proc.stderr.read().strip()
                    except Exception:
                        pass
                self._proc = None
                raise RuntimeError(f"RVC worker exited during startup (code {proc.returncode}): {err_txt[:400]}")
            line = proc.stdout.readline()
            if not line:
                time.sleep(0.05)
                continue
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if msg.get("_applio_ipc") and msg.get("type") == "ready":
                return

        self.shutdown()
        raise TimeoutError(f"RVC worker did not report ready within {timeout_sec:.0f}s.")

    def _send_and_wait(self, payload: Dict[str, Any], timeout_sec: float = 180.0) -> Dict[str, Any]:
        assert self._proc is not None
        assert self._proc.stdin is not None
        assert self._proc.stdout is not None

        job_id = payload.get("id")
        self._proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self._proc.stdin.flush()

        deadline = time.monotonic() + timeout_sec
        logs = []
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                err_txt = ""
                if self._proc.stderr is not None:
                    try:
                        err_txt = self._proc.stderr.read().strip()
                    except Exception:
                        pass
                self._proc = None
                raise RuntimeError(
                    f"RVC worker exited unexpectedly during job {job_id}: {err_txt[:400]}"
                )
            line = self._proc.stdout.readline()
            if not line:
                time.sleep(0.02)
                continue
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not msg.get("_applio_ipc"):
                continue
            mtype = msg.get("type")
            if mtype == "log":
                logs.append(str(msg.get("message", "")))
                continue
            if mtype == "unloaded" and payload.get("command") == "unload":
                return msg
            if mtype == "pong" and payload.get("command") == "ping":
                return msg
            if job_id and msg.get("id") not in (None, job_id):
                continue
            if mtype == "done":
                msg["_logs"] = logs
                return msg
            if mtype == "error":
                raise RuntimeError(f"RVC worker error: {msg.get('error')}")

        self.shutdown()
        raise TimeoutError(f"RVC job {job_id} timed out after {timeout_sec:.0f}s.")

    def convert_file(
        self,
        input_wav: Path,
        output_wav: Path,
        pth_path: Path,
        index_path: Optional[Path] = None,
        params: Optional[Dict[str, Any]] = None,
    ) -> Path:
        merged = load_kavya_rvc_config()
        if params:
            merged.update(params)

        with self._lock:
            _release_competing_gpu_models()
            self._ensure_started()
            job_id = f"kavya-{uuid.uuid4().hex[:10]}"
            worker_params = {
                "pthPath": str(pth_path),
                "indexPath": str(index_path) if (index_path and index_path.is_file()) else "",
                "pitch": int(round(float(merged.get("pitch", 0)))),
                "indexRate": float(merged.get("index_rate", 0.65)),
                "volumeEnvelope": float(merged.get("volume_envelope", 0.25)),
                "protect": float(merged.get("protect", 0.35)),
                "f0Method": str(merged.get("f0_method", "rmvpe")),
                "exportFormat": "WAV",
                "embedderModel": str(merged.get("embedder_model", "contentvec")),
                "formantShifting": bool(merged.get("formant_shifting", False)),
                "formantQfrency": float(merged.get("formant_qfrency", 1.0)),
                "formantTimbre": float(merged.get("formant_timbre", 1.0)),
                "f0Autotune": bool(merged.get("f0_autotune", False)),
                "f0AutotuneStrength": float(merged.get("f0_autotune_strength", 1.0)),
                "proposedPitch": bool(merged.get("proposed_pitch", False)),
                "proposedPitchThreshold": float(merged.get("proposed_pitch_threshold", 155.0)),
                "cleanupMode": str(merged.get("cleanup_mode", "off")),
                "cleanupStrength": float(merged.get("cleanup_strength", 12.0)),
            }
            resp = self._send_and_wait(
                {
                    "command": "infer",
                    "id": job_id,
                    "inputPath": str(input_wav),
                    "outputPath": str(output_wav),
                    "params": worker_params,
                }
            )
            out = Path(resp.get("outputPath") or output_wav)
            if not out.is_file() or out.stat().st_size < 100:
                raise RuntimeError(f"RVC conversion produced empty output at {out}")
            return out

    def unload(self) -> None:
        with self._lock:
            if not self._is_alive():
                return
            try:
                self._send_and_wait({"command": "unload", "id": "unload"}, timeout_sec=15.0)
            except Exception:
                self.shutdown()

    def shutdown(self) -> None:
        with self._lock:
            proc = self._proc
            self._proc = None
            if proc is not None:
                if proc.poll() is None:
                    try:
                        proc.terminate()
                        proc.wait(timeout=5)
                    except Exception:
                        try:
                            proc.kill()
                        except Exception:
                            pass
                for stream in (proc.stdin, proc.stdout, proc.stderr):
                    if stream is not None:
                        try:
                            stream.close()
                        except Exception:
                            pass


_WORKER = _PersistentRvcWorker()
atexit.register(_WORKER.shutdown)


def unload_rvc_worker() -> None:
    """Release RVC CUDA VRAM cleanly (safe no-op if worker is not running)."""
    _WORKER.unload()


def shutdown_rvc_worker() -> None:
    """Terminate the persistent RVC worker process cleanly."""
    _WORKER.shutdown()


def _preserve_waqfa_silences(
    src_seg: AudioSegment,
    conv_seg: AudioSegment,
    silence_thresh_dbfs: float = -58.0,
    min_pause_ms: int = 220,
    margin_ms: int = 45,
) -> AudioSegment:
    """
    Restore pure digital silence in poetic pause spans (`waqfa`) where the dry
    source speech was silent, with smooth cosine-like fade edges so vocal tails
    remain completely intact and pauses never pick up faint vocoder room hiss.
    """
    import numpy as np

    target_sr = 44100
    src_std = src_seg.set_frame_rate(target_sr).set_channels(1).set_sample_width(2)
    conv_std = conv_seg.set_frame_rate(target_sr).set_channels(1).set_sample_width(2)

    src_arr = np.frombuffer(src_std.raw_data, dtype=np.int16).astype(np.float32) / 32768.0
    conv_arr = np.frombuffer(conv_std.raw_data, dtype=np.int16).astype(np.float32) / 32768.0

    n = min(len(src_arr), len(conv_arr))
    if n < target_sr // 10:
        return conv_std

    src_arr = src_arr[:n]
    conv_arr = conv_arr[:n].copy()

    win = int(target_sr * 0.020)  # 20ms frames
    n_frames = n // win
    if n_frames <= 0:
        return conv_std

    frames = src_arr[: n_frames * win].reshape(n_frames, win)
    rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
    thresh_lin = 10.0 ** (silence_thresh_dbfs / 20.0)
    is_sil = rms < thresh_lin

    min_frames = max(1, int(round(min_pause_ms / 20.0)))
    margin_frames = max(1, int(round(margin_ms / 20.0)))
    fade_samples = int(target_sr * 0.025)

    mask = np.ones(n, dtype=np.float32)
    idx = 0
    while idx < n_frames:
        if not is_sil[idx]:
            idx += 1
            continue
        start = idx
        while idx < n_frames and is_sil[idx]:
            idx += 1
        end = idx
        if (end - start) >= min_frames:
            cut_s = (start + margin_frames) * win
            cut_e = (end - margin_frames) * win
            if cut_e > cut_s:
                mask[cut_s:cut_e] = 0.0
                # Smooth fade-out entering pause
                fo_s = max(0, cut_s - fade_samples)
                fo_len = cut_s - fo_s
                if fo_len > 1:
                    mask[fo_s:cut_s] = np.minimum(
                        mask[fo_s:cut_s],
                        np.linspace(1.0, 0.0, fo_len, dtype=np.float32),
                    )
                # Smooth fade-in leaving pause
                fi_e = min(n, cut_e + fade_samples)
                fi_len = fi_e - cut_e
                if fi_len > 1:
                    mask[cut_e:fi_e] = np.minimum(
                        mask[cut_e:fi_e],
                        np.linspace(0.0, 1.0, fi_len, dtype=np.float32),
                    )

    conv_arr *= mask
    pcm16 = np.clip(np.round(conv_arr * 32767.0), -32768, 32767).astype(np.int16)
    return AudioSegment(
        data=pcm16.tobytes(),
        sample_width=2,
        frame_rate=target_sr,
        channels=1,
    )


def _convert_via_remote_rvc_worker(
    src_std: AudioSegment,
    *,
    source_backend: str = "edge_tts",
    pitch_semitones: Optional[int] = None,
    timeout_sec: float = 20.0,
) -> AudioSegment:
    """POSTs dry 44.1kHz mono WAV to an optional free remote Kavya RVC v2 worker (HF Space or Cloudflare Tunnel)."""
    import io
    import requests

    base_url = get_remote_kavya_rvc_url()
    if not base_url:
        raise RuntimeError("KAVYA_RVC_WORKER_URL not configured")
    endpoint = f"{base_url}/convert" if not base_url.endswith("/convert") else base_url
    headers: Dict[str, str] = {"Accept": "audio/wav"}
    token = str(os.environ.get("KAVYA_RVC_WORKER_TOKEN") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"

    buf = io.BytesIO()
    src_std.export(buf, format="wav")
    form_data: Dict[str, str] = {"source_backend": str(source_backend or "edge_tts")}
    if pitch_semitones is not None:
        form_data["pitch"] = str(int(pitch_semitones))

    resp = requests.post(
        endpoint,
        headers=headers,
        data=form_data,
        files={"audio": ("kavya_dry.wav", buf.getvalue(), "audio/wav")},
        timeout=timeout_sec,
    )
    if resp.status_code != 200 or len(resp.content) < 500:
        raise RuntimeError(f"Remote Kavya RVC worker returned HTTP {resp.status_code} ({len(resp.content)} bytes)")
    return (
        AudioSegment.from_file(io.BytesIO(resp.content), format="wav")
        .set_frame_rate(44100)
        .set_channels(1)
        .set_sample_width(2)
    )


def convert_kavya_segment_with_rvc(
    segment: AudioSegment,
    *,
    source_backend: str = "local_veena",
    pitch_semitones: Optional[int] = None,
    pth_override: Optional[Path] = None,
    index_override: Optional[Path] = None,
    params_override: Optional[Dict[str, Any]] = None,
    preserve_silences: bool = True,
) -> AudioSegment:
    """
    Convert a dry Kavya speech AudioSegment through Kavya RVC v2 (local GPU worker
    if installed, or optional free remote RVC worker via KAVYA_RVC_WORKER_URL).
    Returns a standardized 44100 Hz mono 16-bit AudioSegment.
    """
    src_std = segment.set_frame_rate(44100).set_channels(1).set_sample_width(2)
    paths = get_kavya_rvc_paths()
    pth = pth_override or paths["pth"]
    index = index_override if index_override is not None else paths["index"]

    if (not pth or not pth.is_file() or not paths["python"] or not paths["worker_script"]) and get_remote_kavya_rvc_url():
        conv_seg = _convert_via_remote_rvc_worker(
            src_std,
            source_backend=source_backend,
            pitch_semitones=pitch_semitones,
        )
        if preserve_silences:
            conv_seg = _preserve_waqfa_silences(src_std, conv_seg)
        return conv_seg

    if not pth or not pth.is_file():
        raise FileNotFoundError(f"Kavya RVC checkpoint not found: {pth}")

    cfg = load_kavya_rvc_config()
    params: Dict[str, Any] = {}
    if str(source_backend or "").strip().lower() == "edge_tts":
        params["pitch"] = int(cfg.get("edge_pitch", -3))
        params["index_rate"] = float(cfg.get("edge_index_rate", 0.70))
        params["protect"] = float(cfg.get("edge_protect", 0.35))
    if params_override:
        params.update(params_override)
    if pitch_semitones is not None:
        params["pitch"] = int(pitch_semitones)

    in_path: Optional[Path] = None
    out_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(prefix="kavya_rvc_in_", suffix=".wav", delete=False) as tf_in:
            in_path = Path(tf_in.name)
        with tempfile.NamedTemporaryFile(prefix="kavya_rvc_out_", suffix=".wav", delete=False) as tf_out:
            out_path = Path(tf_out.name)

        with in_path.open("wb") as fh_in:
            src_std.export(fh_in, format="wav")

        final_wav = _WORKER.convert_file(
            input_wav=in_path,
            output_wav=out_path,
            pth_path=pth,
            index_path=index,
            params=params,
        )
        with Path(final_wav).open("rb") as fh_out:
            conv_seg = (
                AudioSegment.from_file(fh_out, format="wav")
                .set_frame_rate(44100)
                .set_channels(1)
                .set_sample_width(2)
            )
        if preserve_silences:
            conv_seg = _preserve_waqfa_silences(src_std, conv_seg)
        return conv_seg
    finally:
        for p in (in_path, out_path):
            if p is not None:
                try:
                    p.unlink(missing_ok=True)
                except Exception:
                    pass
