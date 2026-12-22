"""
Mehfil Voice Studio - Resumable Multi-Language R2 Dictionary Builder & Uploader
=============================================================================
Streams large open linguistic corpora cleanly on Windows without unpacking
multi-GB files to disk, builds deterministic gzipped ASCII shards via
`backend/services/dict_sharding.py`, skips unchanged shards by SHA-256 comparison
against `dict/manifest.json`, and uploads concurrently to Cloudflare R2.

Usage:
  python -B scripts/build_and_upload_r2_dict.py --local-dir tmp_dict_build
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tarfile
import time
import unicodedata
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple
import zipfile

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

# Prevent Windows console UnicodeEncodeError on Devanagari/Urdu logs
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

REQUIRED_R2_ENV_KEYS = ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET_NAME")
OPTIONAL_R2_ENV_KEYS = ("R2_PUBLIC_URL", "R2_ENDPOINT_URL")


def _parse_env_file_lines(path: Path) -> Dict[str, str]:
    """Pure-stdlib `.env` parser: strips UTF-8 BOM, blank/# comments, `export `, and quotes."""
    parsed: Dict[str, str] = {}
    if not path.is_file():
        return parsed
    raw_txt = path.read_text(encoding="utf-8-sig", errors="replace")
    for raw_line in raw_txt.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export ") and "=" in line:
            line = line[7:].strip()
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        key = k.strip()
        if not key or not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", key):
            continue
        val = v.strip()
        if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
            val = val[1:-1]
        elif " #" in val:
            val = val.split(" #", 1)[0].rstrip()
        parsed[key] = val
    return parsed


def load_local_env_files(env_file: Optional[Path] = None, *, root_dir: Path = ROOT_DIR) -> List[Path]:
    """
    Loads optional `--env-file`, `.env.local`, and `.env` cleanly using `os.environ.setdefault`
    so explicit shell environment variables always take highest priority.
    """
    loaded_files: List[Path] = []
    candidates: List[Path] = []
    if env_file is not None:
        candidates.append(Path(env_file))
    for default_name in (".env.local", ".env"):
        cand = root_dir / default_name
        if cand not in candidates:
            candidates.append(cand)

    for path in candidates:
        if not path.is_file():
            continue
        kv = _parse_env_file_lines(path)
        for k, v in kv.items():
            if v and not (os.environ.get(k) or "").strip():
                os.environ[k] = v
        loaded_files.append(path)

    # Derive R2_ACCOUNT_ID cleanly if only R2_ENDPOINT_URL is provided
    ep = (os.environ.get("R2_ENDPOINT_URL") or "").strip()
    if ep and not (os.environ.get("R2_ACCOUNT_ID") or "").strip():
        m = re.match(r"^https?://([a-zA-Z0-9_-]+)\.r2\.cloudflarestorage\.com", ep)
        if m:
            os.environ.setdefault("R2_ACCOUNT_ID", m.group(1))
    return loaded_files


def has_required_r2_credentials() -> Tuple[bool, List[str]]:
    missing = [k for k in REQUIRED_R2_ENV_KEYS if not (os.environ.get(k) or "").strip()]
    return (len(missing) == 0), missing


def check_r2_env_status(env_file: Optional[Path] = None, *, root_dir: Path = ROOT_DIR) -> int:
    """
    Loads `.env` silently and prints ONLY which R2 variable names are `SET`, `AUTO`,
    or `MISSING` (never printing any secret values). Exits 0 if all required keys exist, else 2.
    """
    load_local_env_files(env_file=env_file, root_dir=root_dir)
    for k in REQUIRED_R2_ENV_KEYS:
        state = "SET" if (os.environ.get(k) or "").strip() else "MISSING"
        print(f"{k}: {state}")
    for k in OPTIONAL_R2_ENV_KEYS:
        if (os.environ.get(k) or "").strip():
            state = "SET"
        elif k == "R2_ENDPOINT_URL" and (os.environ.get("R2_ACCOUNT_ID") or "").strip():
            state = "AUTO (derived from R2_ACCOUNT_ID)"
        else:
            state = "OPTIONAL (unset)"
        print(f"{k}: {state}")
    ok, _ = has_required_r2_credentials()
    return 0 if ok else 2


load_local_env_files()

import httpx

from backend.services.dict_sharding import (
    DICT_MANIFEST_KEY,
    OWNER_OVERLAY_KEY,
    compute_shard_key,
    decode_r2_json_bytes,
    encode_gzip_json_bytes,
    normalize_lookup_key,
    strip_urdu_aerab,
)
from backend.services.r2_storage import (
    _sigv4_headers,
    _sigv4_headers_with_query,
    download_media_bytes_by_key,
    head_media_exists_by_key,
    is_r2_configured,
    upload_media_bytes,
)

try:
    import boto3  # type: ignore
except ImportError:
    boto3 = None  # Optional: falls back seamlessly to SigV4 r2_storage helper

KAIKKI_HINDI_URL = "https://kaikki.org/dictionary/Hindi/kaikki.org-dictionary-Hindi.jsonl.gz"
KAIKKI_URDU_URL = "https://kaikki.org/dictionary/Urdu/kaikki.org-dictionary-Urdu.jsonl.gz"
IPA_DICT_EN_UK_URL = "https://raw.githubusercontent.com/open-dict-data/ipa-dict/master/data/en_UK.txt"
IPA_DICT_EN_US_URL = "https://raw.githubusercontent.com/open-dict-data/ipa-dict/master/data/en_US.txt"
DAKSHINA_TAR_URL = "https://storage.googleapis.com/gresearch/dakshina/dakshina_dataset_v1.0.tar"

_DEV_RE = re.compile(r"[\u0900-\u097F]")
_UR_RE = re.compile(r"[\u0600-\u06FF]")


def _clean_text(val: Any) -> str:
    return unicodedata.normalize("NFC", str(val or "")).strip()


def _download_resumable(
    url: str,
    dest: Path,
    *,
    force: bool = False,
    timeout_sec: float = 120.0,
    max_retries: int = 3,
) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size > 0 and not force:
        print(f"  [cache hit] {dest.name} ({dest.stat().st_size:,} bytes)")
        return dest

    tmp_part = dest.with_name(dest.name + ".part")
    last_exc: Optional[Exception] = None
    for attempt in range(max_retries):
        try:
            existing_bytes = tmp_part.stat().st_size if tmp_part.is_file() and not force else 0
            headers = {"User-Agent": "MehfilVoiceStudio-DictBuilder/1.0"}
            if existing_bytes > 0:
                headers["Range"] = f"bytes={existing_bytes}-"
            with httpx.Client(timeout=timeout_sec, follow_redirects=True) as client:
                with client.stream("GET", url, headers=headers) as resp:
                    if resp.status_code == 416 and tmp_part.is_file() and tmp_part.stat().st_size > 0:
                        tmp_part.replace(dest)
                        return dest
                    resp.raise_for_status()
                    append_mode = resp.status_code == 206 and existing_bytes > 0
                    mode = "ab" if append_mode else "wb"
                    with open(tmp_part, mode) as fh:
                        for chunk in resp.iter_bytes(chunk_size=131072):
                            if chunk:
                                fh.write(chunk)
            tmp_part.replace(dest)
            print(f"  [downloaded] {dest.name} ({dest.stat().st_size:,} bytes)")
            return dest
        except Exception as exc:
            last_exc = exc
            wait = 1.5 * (2 ** attempt)
            print(f"  [retry {attempt + 1}/{max_retries}] {dest.name}: {exc} (waiting {wait:.1f}s)")
            time.sleep(wait)

    raise RuntimeError(f"Failed downloading {url}: {last_exc}")


def _iter_jsonl_lines(path: Path) -> Iterable[Dict[str, Any]]:
    is_gz = path.name.lower().endswith(".gz")
    if not is_gz:
        with open(path, "rb") as fb:
            is_gz = fb.read(2) == b"\x1f\x8b"
    opener: Callable[..., Any] = gzip.open if is_gz else open
    with opener(path, "rt", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            s = line.strip()
            if not s or not s.startswith("{"):
                continue
            try:
                obj = json.loads(s)
                if isinstance(obj, dict):
                    yield obj
            except Exception:
                continue


def _extract_kaikki_record(obj: Dict[str, Any], target_lang: str) -> Optional[Dict[str, str]]:
    word = _clean_text(obj.get("word") or "")
    if not word or len(word) > 64:
        return None
    if target_lang == "hi" and not _DEV_RE.search(word):
        return None
    if target_lang == "ur" and not _UR_RE.search(word):
        return None

    ipa = ""
    rom = ""
    for snd in (obj.get("sounds") or []):
        if not isinstance(snd, dict):
            continue
        if not ipa and snd.get("ipa"):
            ipa = _clean_text(snd.get("ipa")).strip("/[] ")[:120]
        if not rom and (snd.get("roman") or snd.get("transliteration")):
            rom = _clean_text(snd.get("roman") or snd.get("transliteration"))[:80]
        if ipa and rom:
            break

    for f in (obj.get("forms") or []):
        if not isinstance(f, dict):
            continue
        if not rom and ("roman" in (f.get("tags") or []) or f.get("tag") == "romanization"):
            cand_r = _clean_text(f.get("form") or "")
            if cand_r and not _DEV_RE.search(cand_r) and not _UR_RE.search(cand_r):
                rom = cand_r[:80]
                break

    meaning = ""
    for sense in (obj.get("senses") or []):
        if not isinstance(sense, dict):
            continue
        for gloss in (sense.get("glosses") or sense.get("raw_glosses") or []):
            g = _clean_text(gloss)
            if g and not g.lower().startswith("alternative form"):
                meaning = g[:60]
                break
        if meaning:
            break

    alt = ""
    for tr in (obj.get("translations") or obj.get("synonyms") or []):
        if isinstance(tr, dict):
            cw = _clean_text(tr.get("word") or "")
            if target_lang == "hi" and _UR_RE.search(cw):
                alt = cw[:64]
                break
            if target_lang == "ur" and _DEV_RE.search(cw):
                alt = cw[:64]
                break

    rec: Dict[str, str] = {"w": word}
    if ipa:
        rec["ipa"] = ipa
    if meaning:
        rec["m"] = meaning
    if alt:
        rec["alt"] = alt
    if rom:
        rec["rom"] = rom
    return rec


def parse_kaikki_dump(path: Path, target_lang: str, buckets: Dict[str, Dict[str, List[Dict[str, str]]]]) -> int:
    count = 0
    for obj in _iter_jsonl_lines(path):
        rec = _extract_kaikki_record(obj, target_lang)
        if not rec:
            continue
        shard_key = compute_shard_key(target_lang, rec["w"])
        norm_key = normalize_lookup_key(rec["w"], target_lang)
        if not norm_key:
            continue
        shard_map = buckets[shard_key]
        lst = shard_map.setdefault(norm_key, [])
        if not any(x.get("w") == rec["w"] and x.get("ipa", "") == rec.get("ipa", "") for x in lst):
            if len(lst) < 5:
                lst.append(rec)
                count += 1
    return count


def parse_ipa_dict_file(
    path: Path,
    buckets: Dict[str, Dict[str, List[Dict[str, str]]]],
    *,
    prefer_replace: bool = False,
) -> int:
    added = 0
    with open(path, "rt", encoding="utf-8-sig", errors="replace") as fh:
        for line in fh:
            s = line.strip()
            if not s or "\t" not in s:
                continue
            raw_w, raw_ipa = s.split("\t", 1)
            word = _clean_text(raw_w).strip()
            if not word or len(word) > 64 or not re.search(r"[A-Za-z]", word):
                continue
            first_ipa = raw_ipa.split(",")[0].strip().strip("/[] ")[:120]
            if not first_ipa:
                continue
            shard_key = compute_shard_key("en", word)
            norm_key = normalize_lookup_key(word, "en")
            if not norm_key:
                continue
            shard_map = buckets[shard_key]
            existing = shard_map.get(norm_key)
            rec = {"w": word.lower() if word.isascii() else word, "ipa": first_ipa}
            if not existing:
                shard_map[norm_key] = [rec]
                added += 1
            elif prefer_replace:
                shard_map[norm_key] = [rec]
    return added


def _ingest_translit_rows(
    rows: Iterable[Tuple[str, str, int]],
    script_target: str,
    rom_map: Dict[str, Dict[str, int]],
) -> None:
    for native_w, roman_w, attest_cnt in rows:
        rw = _clean_text(roman_w).lower()
        nw = _clean_text(native_w)
        if not rw or not nw or not re.search(r"[a-z]", rw):
            continue
        if script_target == "hi" and not _DEV_RE.search(nw):
            continue
        if script_target == "ur" and not _UR_RE.search(nw):
            continue
        counts = rom_map.setdefault(rw, {})
        counts[nw] = max(counts.get(nw, 0), int(attest_cnt or 1))


def stream_parse_dakshina_tar(tar_path: Path) -> Tuple[Dict[str, Dict[str, int]], Dict[str, Dict[str, int]]]:
    """
    Streams `dakshina_dataset_v1.0.tar` via `tarfile.open(..., mode='r|*')`
    extracting ONLY `hi/lexicons/hi.translit.sampled.*.tsv` and
    `ur/lexicons/ur.translit.sampled.*.tsv` (zero large disk extraction).
    """
    hi_map: Dict[str, Dict[str, int]] = {}
    ur_map: Dict[str, Dict[str, int]] = {}

    def _rows_from_fileobj(fobj: Any) -> Iterable[Tuple[str, str, int]]:
        for raw_line in fobj:
            try:
                line = raw_line.decode("utf-8", errors="replace").strip()
            except Exception:
                continue
            if not line:
                continue
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            native_tok = parts[0].strip()
            rom_tok = parts[1].strip()
            try:
                cnt = int(parts[2]) if len(parts) >= 3 else 1
            except ValueError:
                cnt = 1
            yield native_tok, rom_tok, cnt

    with tarfile.open(tar_path, mode="r|*") as tf:
        for member in tf:
            if not member.isfile():
                continue
            mname = member.name.replace("\\", "/")
            is_hi = "hi/lexicons/hi.translit.sampled." in mname and mname.endswith(".tsv")
            is_ur = "ur/lexicons/ur.translit.sampled." in mname and mname.endswith(".tsv")
            if not (is_hi or is_ur):
                continue
            fobj = tf.extractfile(member)
            if fobj is None:
                continue
            if is_hi:
                _ingest_translit_rows(_rows_from_fileobj(fobj), "hi", hi_map)
            else:
                _ingest_translit_rows(_rows_from_fileobj(fobj), "ur", ur_map)

    return hi_map, ur_map


def parse_aksharantar_file(path: Path, hi_map: Dict[str, Dict[str, int]], ur_map: Dict[str, Dict[str, int]]) -> int:
    """Optionally merges JSONL/TSV/ZIP Aksharantar transliteration pairs."""
    added = 0

    def _consume_lines(lines_iter: Iterable[str]) -> int:
        cnt_local = 0
        for line in lines_iter:
            s = line.strip()
            if not s:
                continue
            if s.startswith("{"):
                try:
                    obj = json.loads(s)
                except Exception:
                    continue
                nw = _clean_text(obj.get("native word") or obj.get("native_word") or obj.get("word") or "")
                rw = _clean_text(obj.get("english word") or obj.get("roman") or obj.get("rom") or "").lower()
                if not nw or not rw:
                    continue
                if _DEV_RE.search(nw):
                    hi_map.setdefault(rw, {})[nw] = hi_map.get(rw, {}).get(nw, 0) + 1
                    cnt_local += 1
                elif _UR_RE.search(nw):
                    ur_map.setdefault(rw, {})[nw] = ur_map.get(rw, {}).get(nw, 0) + 1
                    cnt_local += 1
            elif "\t" in s:
                p = s.split("\t")
                if len(p) >= 2:
                    a, b = _clean_text(p[0]), _clean_text(p[1])
                    nw, rw = (a, b.lower()) if (_DEV_RE.search(a) or _UR_RE.search(a)) else (b, a.lower())
                    if _DEV_RE.search(nw) and re.search(r"[a-z]", rw):
                        hi_map.setdefault(rw, {})[nw] = hi_map.get(rw, {}).get(nw, 0) + 1
                        cnt_local += 1
                    elif _UR_RE.search(nw) and re.search(r"[a-z]", rw):
                        ur_map.setdefault(rw, {})[nw] = ur_map.get(rw, {}).get(nw, 0) + 1
                        cnt_local += 1
        return cnt_local

    low = path.name.lower()
    if low.endswith(".zip"):
        with zipfile.ZipFile(path, "r") as zf:
            for nm in zf.namelist():
                if nm.endswith((".json", ".jsonl", ".tsv")):
                    with zf.open(nm) as zf_in:
                        added += _consume_lines((b.decode("utf-8", errors="replace") for b in zf_in))
    elif low.endswith(".gz"):
        with gzip.open(path, "rt", encoding="utf-8", errors="replace") as fh:
            added += _consume_lines(fh)
    else:
        with open(path, "rt", encoding="utf-8", errors="replace") as fh:
            added += _consume_lines(fh)
    return added


def parse_wikipron_dir(wikipron_dir: Path, buckets: Dict[str, Dict[str, List[Dict[str, str]]]]) -> int:
    """Optionally enriches IPA from WikiPron TSV files (`word\\tipa`)."""
    added = 0
    for tsv in sorted(wikipron_dir.glob("*.tsv")):
        low = tsv.name.lower()
        target_lang = "hi" if low.startswith(("hin", "hi")) else ("ur" if low.startswith(("urd", "ur")) else "en")
        with open(tsv, "rt", encoding="utf-8-sig", errors="replace") as fh:
            for line in fh:
                parts = line.strip().split("\t")
                if len(parts) < 2:
                    continue
                word = _clean_text(parts[0])
                ipa = _clean_text(parts[1]).replace(" ", "")[:120]
                if not word or not ipa:
                    continue
                shard_key = compute_shard_key(target_lang, word)
                norm_key = normalize_lookup_key(word, target_lang)
                if not norm_key:
                    continue
                lst = buckets[shard_key].setdefault(norm_key, [])
                if not any(x.get("w") == word for x in lst):
                    lst.append({"w": word, "ipa": ipa})
                    added += 1
                elif lst and not lst[0].get("ipa"):
                    lst[0]["ipa"] = ipa
    return added


def materialize_hinglish_shards(
    hi_map: Dict[str, Dict[str, int]],
    ur_map: Dict[str, Dict[str, int]],
    buckets: Dict[str, Dict[str, List[Dict[str, str]]]],
) -> int:
    """Keeps top 5 attested Devanagari/Urdu spellings per Romanized key."""
    all_keys = set(hi_map.keys()) | set(ur_map.keys())
    added = 0
    for rom in all_keys:
        norm_key = normalize_lookup_key(rom, "hinglish")
        if not norm_key:
            continue
        hi_top = [w for w, _ in sorted((hi_map.get(rom) or {}).items(), key=lambda kv: (-kv[1], kv[0]))[:5]]
        ur_top = [w for w, _ in sorted((ur_map.get(rom) or {}).items(), key=lambda kv: (-kv[1], kv[0]))[:5]]
        shard_key = compute_shard_key("hinglish", norm_key)
        lst = buckets[shard_key].setdefault(norm_key, [])
        seen_w = {x.get("w") for x in lst}
        for idx, hw in enumerate(hi_top):
            if hw in seen_w:
                continue
            seen_w.add(hw)
            rec: Dict[str, str] = {"w": hw, "rom": rom}
            if idx < len(ur_top):
                rec["alt"] = ur_top[idx]
            elif ur_top:
                rec["alt"] = ur_top[0]
            lst.append(rec)
            added += 1
        # If Urdu-only Romanization with zero Hindi hit
        if not hi_top:
            for uw in ur_top[:5]:
                if uw in seen_w:
                    continue
                seen_w.add(uw)
                lst.append({"w": uw, "alt": strip_urdu_aerab(uw), "rom": rom})
                added += 1
    return added


def _resolve_r2_s3_endpoint() -> Tuple[str, str]:
    acc = (os.environ.get("R2_ACCOUNT_ID") or "").strip()
    ep = (os.environ.get("R2_ENDPOINT_URL") or "").strip().rstrip("/")
    if ep:
        host = re.sub(r"^https?://", "", ep).split("/", 1)[0]
        return ep, host
    host = f"{acc}.r2.cloudflarestorage.com"
    return f"https://{host}", host


def _make_boto3_s3_client():
    if boto3 is None:
        return None
    acc = (os.environ.get("R2_ACCOUNT_ID") or "").strip()
    ep_url, _ = _resolve_r2_s3_endpoint()
    key_id = (os.environ.get("R2_ACCESS_KEY_ID") or "").strip()
    sec = (os.environ.get("R2_SECRET_ACCESS_KEY") or "").strip()
    if not ((acc or (os.environ.get("R2_ENDPOINT_URL") or "").strip()) and key_id and sec):
        return None
    return boto3.client(
        "s3",
        endpoint_url=ep_url,
        aws_access_key_id=key_id,
        aws_secret_access_key=sec,
        region_name="auto",
    )


def _upload_shard_object(s3_client: Any, bucket: str, key: str, raw_bytes: bytes, content_type: str) -> None:
    if s3_client is not None and bucket:
        # IMPORTANT: Do NOT set ContentEncoding="gzip" so boto3 and HTTP remain identical
        s3_client.put_object(Bucket=bucket, Key=key, Body=raw_bytes, ContentType=content_type)
        return
    if is_r2_configured():
        upload_media_bytes(raw_bytes, key=key, content_type=content_type, timeout=(4, 25))
        return
    # Direct SigV4 fallback when R2_PUBLIC_URL isn't set locally
    from urllib.parse import quote as url_quote

    access_key = (os.environ.get("R2_ACCESS_KEY_ID") or "").strip()
    secret_key = (os.environ.get("R2_SECRET_ACCESS_KEY") or "").strip()
    ep_url, host = _resolve_r2_s3_endpoint()
    clean_key = key.lstrip("/")
    encoded_path = "/".join(url_quote(part, safe="~._-") for part in f"{bucket}/{clean_key}".split("/"))
    canonical_uri = f"/{encoded_path}"
    payload_hash = hashlib.sha256(raw_bytes).hexdigest()
    headers = _sigv4_headers(
        method="PUT",
        host=host,
        canonical_uri=canonical_uri,
        payload_hash=payload_hash,
        content_type=content_type,
        access_key=access_key,
        secret_key=secret_key,
    )
    with httpx.Client(timeout=30.0) as client:
        resp = client.put(f"{ep_url}{canonical_uri}", headers=headers, content=raw_bytes)
        if resp.status_code not in (200, 201, 204):
            raise RuntimeError(f"R2 upload failed ({resp.status_code})")


def build_and_upload_r2_dictionary(
    *,
    local_dir: Path,
    skip_upload: bool = False,
    dry_run: bool = False,
    force_download: bool = False,
    hindi_jsonl: Optional[Path] = None,
    urdu_jsonl: Optional[Path] = None,
    wikipron_dir: Optional[Path] = None,
    aksharantar_file: Optional[Path] = None,
    ipa_en_uk: Optional[Path] = None,
    ipa_en_us: Optional[Path] = None,
    dakshina_tar: Optional[Path] = None,
    max_workers: int = 8,
) -> Dict[str, Any]:
    local_dir.mkdir(parents=True, exist_ok=True)
    buckets: Dict[str, Dict[str, List[Dict[str, str]]]] = defaultdict(dict)

    print("1/4 Preparing source corpora in:", local_dir)
    if not dry_run:
        hi_path = hindi_jsonl or _download_resumable(KAIKKI_HINDI_URL, local_dir / "kaikki_hindi.jsonl.gz", force=force_download)
        ur_path = urdu_jsonl or _download_resumable(KAIKKI_URDU_URL, local_dir / "kaikki_urdu.jsonl.gz", force=force_download)
        uk_path = ipa_en_uk or _download_resumable(IPA_DICT_EN_UK_URL, local_dir / "en_UK.txt", force=force_download)
        us_path = ipa_en_us or _download_resumable(IPA_DICT_EN_US_URL, local_dir / "en_US.txt", force=force_download)
        dak_path = dakshina_tar or _download_resumable(DAKSHINA_TAR_URL, local_dir / "dakshina_dataset_v1.0.tar", force=force_download)
    else:
        hi_path = hindi_jsonl
        ur_path = urdu_jsonl
        uk_path = ipa_en_uk
        us_path = ipa_en_us
        dak_path = dakshina_tar

    print("2/4 Streaming & sharding multi-language entries...")
    if hi_path and hi_path.is_file():
        n_hi = parse_kaikki_dump(hi_path, "hi", buckets)
        print(f"  + Hindi Kaikki records: {n_hi:,}")
    if ur_path and ur_path.is_file():
        n_ur = parse_kaikki_dump(ur_path, "ur", buckets)
        print(f"  + Urdu Kaikki records: {n_ur:,}")
    if us_path and us_path.is_file():
        n_us = parse_ipa_dict_file(us_path, buckets, prefer_replace=False)
        print(f"  + English en_US records: {n_us:,}")
    if uk_path and uk_path.is_file():
        n_uk = parse_ipa_dict_file(uk_path, buckets, prefer_replace=True)
        print(f"  + English en_UK records: {n_uk:,}")
    if wikipron_dir and wikipron_dir.is_dir():
        n_wp = parse_wikipron_dir(wikipron_dir, buckets)
        print(f"  + WikiPron enrichments: {n_wp:,}")

    hi_tr: Dict[str, Dict[str, int]] = {}
    ur_tr: Dict[str, Dict[str, int]] = {}
    if dak_path and dak_path.is_file():
        hi_tr, ur_tr = stream_parse_dakshina_tar(dak_path)
        print(f"  + Dakshina Roman keys: hi={len(hi_tr):,}, ur={len(ur_tr):,}")
    if aksharantar_file and aksharantar_file.is_file():
        n_ak = parse_aksharantar_file(aksharantar_file, hi_tr, ur_tr)
        print(f"  + Aksharantar pairs: {n_ak:,}")
    if hi_tr or ur_tr:
        n_hl = materialize_hinglish_shards(hi_tr, ur_tr, buckets)
        print(f"  + Hinglish translit records: {n_hl:,}")

    print("3/4 Serializing deterministic gzipped ASCII shards...")
    shards_dir = local_dir / "shards"
    counts = {"hi": 0, "ur": 0, "en": 0, "hinglish": 0}
    shard_counts = {"hi": 0, "ur": 0, "en": 0, "hinglish": 0}
    shard_bytes_map: Dict[str, bytes] = {}
    shard_meta: Dict[str, Dict[str, Any]] = {}

    for shard_key in sorted(buckets.keys()):
        shard_data = buckets[shard_key]
        parts = shard_key.split("/")
        lang_code = parts[1] if len(parts) >= 3 else "other"
        entry_total = sum(len(v) for v in shard_data.values())
        if lang_code in counts:
            counts[lang_code] += entry_total
            shard_counts[lang_code] += 1
        gz_bytes = encode_gzip_json_bytes(shard_data)
        sha = hashlib.sha256(gz_bytes).hexdigest()
        shard_bytes_map[shard_key] = gz_bytes
        shard_meta[shard_key] = {
            "sha256": sha,
            "keys": len(shard_data),
            "entries": entry_total,
            "bytes": len(gz_bytes),
        }
        out_path = shards_dir / Path(shard_key)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(gz_bytes)

    manifest = {
        "version": 1,
        "built_at": datetime.now(timezone.utc).isoformat(),
        "counts": counts,
        "shard_counts": shard_counts,
        "total_words": sum(counts.values()),
        "total_shards": len(shard_meta),
        "shards": shard_meta,
    }
    manifest_local = local_dir / "manifest.json"
    manifest_local.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    uploaded_count = 0
    skipped_unchanged = 0
    if not skip_upload and not dry_run:
        r2_ok, missing_keys = has_required_r2_credentials()
        if not r2_ok:
            raise RuntimeError(f"Missing R2 credentials in environment (.env / .env.local): {', '.join(missing_keys)}")

        print("4/4 Comparing SHA-256 against remote dict/manifest.json and uploading changed shards...")
        prev_shards: Dict[str, Dict[str, Any]] = {}
        try:
            prev_raw = download_media_bytes_by_key(DICT_MANIFEST_KEY, timeout=(3, 10))
            prev_manifest = decode_r2_json_bytes(prev_raw)
            if isinstance(prev_manifest.get("shards"), dict):
                prev_shards = prev_manifest["shards"]
        except FileNotFoundError:
            prev_shards = {}
        except Exception as exc:
            print(f"  [manifest check note] {exc}")

        to_upload: List[Tuple[str, bytes]] = []
        for s_key, gz_bytes in shard_bytes_map.items():
            old_sha = str((prev_shards.get(s_key) or {}).get("sha256") or "")
            new_sha = shard_meta[s_key]["sha256"]
            if old_sha and old_sha == new_sha:
                skipped_unchanged += 1
            else:
                to_upload.append((s_key, gz_bytes))

        s3_client = _make_boto3_s3_client()
        bucket_name = (os.environ.get("R2_BUCKET_NAME") or "").strip()

        if to_upload:
            with ThreadPoolExecutor(max_workers=max(1, min(16, int(max_workers)))) as pool:
                futs = {
                    pool.submit(_upload_shard_object, s3_client, bucket_name, k, b, "application/gzip"): k
                    for k, b in to_upload
                }
                for fut in as_completed(futs):
                    fut.result()
                    uploaded_count += 1

        # Upload manifest.json cleanly
        manifest_bytes = json.dumps(manifest, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        _upload_shard_object(s3_client, bucket_name, DICT_MANIFEST_KEY, manifest_bytes, "application/json")

        # Seed owner_overlay.json ONLY if missing
        try:
            overlay_exists = head_media_exists_by_key(OWNER_OVERLAY_KEY, timeout=(2, 4))
        except Exception:
            overlay_exists = False
        if not overlay_exists:
            seed_overlay = json.dumps(
                {"version": 1, "updated_at": datetime.now(timezone.utc).isoformat(), "entries": {}},
                ensure_ascii=False,
            ).encode("utf-8")
            _upload_shard_object(s3_client, bucket_name, OWNER_OVERLAY_KEY, seed_overlay, "application/json")
            print(f"  [seeded] {OWNER_OVERLAY_KEY}")
    else:
        print("4/4 Upload skipped (--skip-upload or --dry-run active).")

    summary = {
        "counts": counts,
        "shard_counts": shard_counts,
        "total_words": manifest["total_words"],
        "total_shards": manifest["total_shards"],
        "uploaded": uploaded_count,
        "skipped_unchanged": skipped_unchanged,
        "manifest_path": str(manifest_local),
    }
    print("DONE:", json.dumps(summary, ensure_ascii=False))
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build & upload shared-shard R2 dictionary for Mehfil Rewrite.")
    parser.add_argument("--env-file", default=None, help="Optional explicit .env file path to load before .env.local/.env.")
    parser.add_argument("--check-env", action="store_true", help="Print SET/MISSING status for R2 env vars without printing secrets, and exit.")
    parser.add_argument("--local-dir", default="tmp_dict_build", help="Working cache dir (gitignored).")
    parser.add_argument("--skip-upload", action="store_true", help="Build shards locally without uploading to R2.")
    parser.add_argument("--dry-run", action="store_true", help="Parse only explicitly passed local inputs without downloading or uploading.")
    parser.add_argument("--force-download", action="store_true", help="Re-download cached source dumps.")
    parser.add_argument("--hindi-jsonl", default=None, help="Optional local Kaikki Hindi .jsonl or .jsonl.gz file.")
    parser.add_argument("--urdu-jsonl", default=None, help="Optional local Kaikki Urdu .jsonl or .jsonl.gz file.")
    parser.add_argument("--wikipron-dir", default=None, help="Optional directory containing WikiPron TSV files.")
    parser.add_argument("--aksharantar-file", default=None, help="Optional local Aksharantar JSONL/TSV/ZIP file.")
    parser.add_argument("--ipa-en-uk", default=None, help="Optional local en_UK.txt IPA dict.")
    parser.add_argument("--ipa-en-us", default=None, help="Optional local en_US.txt IPA dict.")
    parser.add_argument("--dakshina-tar", default=None, help="Optional local dakshina_dataset_v1.0.tar.")
    parser.add_argument("--max-workers", type=int, default=8, help="Concurrent shard uploads.")
    args = parser.parse_args()

    env_path = Path(args.env_file) if args.env_file else None
    if args.check_env:
        return check_r2_env_status(env_file=env_path)
    load_local_env_files(env_file=env_path)

    build_and_upload_r2_dictionary(
        local_dir=Path(args.local_dir),
        skip_upload=bool(args.skip_upload),
        dry_run=bool(args.dry_run),
        force_download=bool(args.force_download),
        hindi_jsonl=Path(args.hindi_jsonl) if args.hindi_jsonl else None,
        urdu_jsonl=Path(args.urdu_jsonl) if args.urdu_jsonl else None,
        wikipron_dir=Path(args.wikipron_dir) if args.wikipron_dir else None,
        aksharantar_file=Path(args.aksharantar_file) if args.aksharantar_file else None,
        ipa_en_uk=Path(args.ipa_en_uk) if args.ipa_en_uk else None,
        ipa_en_us=Path(args.ipa_en_us) if args.ipa_en_us else None,
        dakshina_tar=Path(args.dakshina_tar) if args.dakshina_tar else None,
        max_workers=int(args.max_workers or 8),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
