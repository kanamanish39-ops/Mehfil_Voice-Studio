"""
Mehfil Voice Studio - Nuqta-Heavy Fine-Tuning Dataset Builder & Auditor
=======================================================================
1. Generates `data/nuqta_prompts.json` containing 60 rhythmic, emotionally varied
   Hindi/Urdu shayari recording prompts rich in क़, ख़, ग़, ज़, फ़, ड़, ढ़ consonants
   with slow poetic pause/breath markers (`...`, `—`).
2. Validates `metadata.csv` transcripts and associated audio files (resampling to
   22.05kHz or 24kHz mono PCM, trimming excess dead air while preserving breath pauses,
   enforcing NFC + intact \\u0958-\\u095F / \\u093C nuqtas, and flagging Urdu-root words
   missing required nuqtas before training).
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import soundfile as sf

from backend.config import BASE_DIR, DATA_DIR
from backend.talaffuz_cleaner import COMBINING_NUQTA, DEFAULT_CLEANER

PROMPTS_FILE = DATA_DIR / "nuqta_prompts.json"

# 60 emotionally varied, nuqta-dense recording prompts with authentic shayari pause cadence
_RAW_NUQTA_PROMPTS: List[Tuple[str, str]] = [
    ("sad", "ख़ामोशी में लिपटी एक गुज़ारिश है... ज़माने से ज़रा दूर, मंज़िल की फ़रियाद है।"),
    ("romantic", "ज़ुल्फ़ों के साये में ग़ज़ल गुनगुनाती है... ख़्वाहिशों का क़ाफ़िला, धीरे-धीरे पास आता है।"),
    ("serious", "वक़्त की रफ़्तार पर इख़्तियार किसका था... तह्त-उल-लफ़्ज़ में दर्ज, हर क़दम का हिसाब है।"),
    ("narration", "बज़्म-ए-फ़लक के नीचे क़ायनात ख़ामोश थी... मुसलसल जलते रहे, ख़्वाब के चिराग़ यहाँ।"),
    ("sad", "ज़ख़्म गहरा था मगर ज़िक्र ना किया... ग़मगुसार बनके वक़्त ने, हर राज़ पर पर्दा डाल दिया।"),
    ("romantic", "नज़रें झुकीं तो हया का क़र्ज़ अदा हुआ... फ़लक से उतरी चाँदनी, ख़ामोश लफ़्ज़ों में बयां हुई।"),
    ("whispering", "धीमे से एक फ़रियाद हवा में घुल गई... ज़िंदगी की दहलीज़ पर, ख़ुशबू-ए-ग़ज़ल ठहर गई।"),
    ("calm", "मुसलसल बहती रही यादों की नहर... क़फ़स से आज़ाद होकर, रूह को सुकून मिल गया।"),
    ("angry", "ज़ुल्म और ग़फ़लत का यह फ़ैसला ना क़ुबूल है... ख़ुद्दार क़लम के अल्फ़ाज़, बग़ावत लिखते हैं।"),
    ("excited", "शफ़क़ के रंगों से आगाज़ हुआ है सफ़र... आज़ाद परवाज़ पर, हर फ़साना मुक़म्मल हुआ है!"),
    ("friendly", "सुनिए ग़ज़ल की महफ़िल में बैठकर ज़रा... तहज़ीब-ए-दिल से, दोस्ताना गुफ़्तगू आज की जाए।"),
    ("fearful", "ज़ंजीर खनकी... और ख़ौफ़ की सर्द आह से, पूरी क़ायनात एक पल को सहम गई।"),
    ("sad", "काग़ज़ पे बिखरे अश्कों का कोई क़सूर ना था... बेवफ़ाई की सज़ा, मुक़द्दर में लिखी गई थी।"),
    ("romantic", "तेरी आरज़ू में बेक़रार हर शब गुज़री... ख़ुशबू-ए-ज़ुल्फ़ ने, साँसों को मेहकाया है।"),
    ("serious", "फ़र्ज़ और क़र्ज़ का फ़ासला समझना ज़रूरी है... हक़ीक़त के आईने में, कोई ग़लती माफ़ नहीं होती।"),
    ("narration", "कोह-ए-हिमालय के पार सर्द फ़ज़ाएँ थीं... मुसाफ़िर के क़दम, मंज़िल की ख़बर लाए थे।"),
    ("sad", "क़तरा-ए-अश्क जो पलकों से फिसल गया... ज़मीन-ओ-फ़लक का सन्नाटा, ज़ोर से रो पड़ा।"),
    ("romantic", "ग़ुरूर-ए-हुस्न भी तेरी सादगी पे फ़िदा है... मसरूफ़ निगाहों ने, एक राज़ छुपा रखा है।"),
    ("whispering", "इजाज़त हो तो एक नज़्म कहूँ... तुम्हारे कानों तक, सिर्फ़ साँसों की आवाज़ जाए।"),
    ("calm", "फ़ितरत की गोद में ग़म भी धुंधला पड़ता है... क़नात और सब्र से, ज़िंदगी सँवर जाती है।"),
    ("angry", "फ़रेब की बुनियाद पर क़स्र नहीं टिकते... ग़ैरत-ए-इंसान अब, हर ज़ंजीर तोड़ देगी!"),
    ("excited", "ताज़ा हवा में ग़ज़ल के अशआर गूँज उठे... कामयाबी के साज़ पर, क़दम झूम उठे!"),
    ("friendly", "अरे जनाब, ज़रा तशरीफ़ तो लाइए... मुस्कान के साथ, एक कप क़हवा पिया जाए।"),
    ("fearful", "अँधेरी गली में ख़फ़गी का साया था... बेज़ार क़दमों से, रूह तक काँप उठी।"),
    ("sad", "ख़ज़ाना लुट गया... और ख़बर भी ना हुई, ग़रीब-ए-शहर की फ़रियाद अनसुनी रह गई।"),
    ("romantic", "तेरे फ़िराक़ में काग़ज़ सियाह करता हूँ... हर सतर पर ज़िक्र-ए-वफ़ा, ग़ज़ल बन जाता है।"),
    ("serious", "इल्म और ज़हन का संगम लाज़िमी है... तफ़सीर-ए-वक़्त को, सलीक़े से पढ़ना चाहिए।"),
    ("narration", "पुराने क़िले की फ़सील से झाँकता चाँद... गुज़रे ज़माने की, हर दास्तान सुनाता रहा।"),
    ("sad", "तक़दीर के फ़ैसले पे एतराज़ किसको था... ख़ुदा से बस इतनी गुज़ारिश, कि सब्र अता कर दे।"),
    ("romantic", "बाज़ू में तेरे आकर बेख़ुदी छा गई... निगाह-ए-करम से, हर ज़ख़्म भर गया।"),
    ("whispering", "ख़्वाबों की सरहद पे ज़रा आहिस्ता बोलो... नाज़ुक एहसास कहीं, बिखर ना जाए।"),
    ("calm", "सुबह की अज़ान और फ़ज्र की ख़ुशबू... ज़हन की सारी उलझनें, आहिस्ता ख़त्म कर देती है।"),
    ("angry", "ख़ामोश रहकर बहुत ज़हर पिया हमने... अब हर लफ़्ज़, शमशीर की धार बन चुका है!"),
    ("excited", "आफ़ताब निकला और फ़िज़ाएँ खिल उठीं... मुंतज़िर निगाहों को, आज मंज़िल मिल ही गई!"),
    ("friendly", "मुशायरे की रौनक़ आप सबसे कायम है... दिल खोलकर दाद दीजिए, ज़िंदादिली ज़रूरी है।"),
    ("fearful", "बर्फ़ीली रात में खिड़की पर दस्तक हुई... ख़ामोश कमरे में, सन्नाटा और गहरा गया।"),
    ("sad", "मज़लूम की आह फ़लक को हिला देती है... क़यामत की सुबह, हर हिसाब बराबर होगा।"),
    ("romantic", "शफ़क़ की लाली में तेरा चेहरा नज़र आया... मख़मली शाम ने, ग़ज़ल का मक़ता सजा दिया।"),
    ("serious", "क़ानून-ए-क़ुदरत में कोई ज़ोर-ज़बरदस्ती नहीं... जैसा अमल करोगे, वैसा ही अंजाम पाओगे।"),
    ("narration", "ग़ालिब के कूचे में आज भी वह ज़ायका है... तह्त-उल-लफ़्ज़ की गूँज, दीवारों में बसी है।"),
    ("sad", "बेज़ारी के आलम में ख़ुद से ख़फ़ा रहे... आईने के सामने, अपने ही ज़ख़्म गिनते रहे।"),
    ("romantic", "फ़ुर्सत के लम्हों में तेरी ख़ैर माँगते हैं... सादगी-ए-अंदाज़ में, पूरा फ़लसफ़ा बसा है।"),
    ("whispering", "ज़रा क़रीब आओ... दिल का एक पुराना राज़, आज बयाँ करना है।"),
    ("calm", "दरिया के किनारे फ़िक्रों और ग़म को बहा दिया... ख़ुशगवार फ़ज़ा ने, ज़ख़्मी माथे को चूम लिया।"),
    ("angry", "ग़द्दारी का दाग़ वक़्त भी ना धो सका... ज़मीर के फ़ैसले से, कोई भाग नहीं सकता!"),
    ("excited", "क़ायनात ने आज नई ग़ज़ल लिखी है... बुलंद हौसलों और रफ़्तार ने, हर ज़ंजीर पार कर ली!"),
    ("friendly", "यूँ ही मुसलसल मिलते रहा कीजिए... फ़ासले घटेंगे, तो महफ़िल में रौनक़ बढ़ेगी।"),
    ("fearful", "ज़लज़ले की आहट से ज़मीन हिल उठी... हर शख़्स, दुआ-ए-ख़ैर माँगने लगा।"),
    ("sad", "आरज़ू अधूरी रह गई... और मुसाफ़िर, ख़ाली हाथ सफ़र से लौट आया।"),
    ("romantic", "ख़ुमार-ए-इश्क़ में होश किसको रहता है... तेरी ज़ुल्फ़ की गिरह में, पूरा ज़माना बंधा है।"),
    ("serious", "फ़ज़ीलत लफ़्ज़ों की नहीं, किरदार की होती है... ज़िम्मेदारी का बोझ, हर कोई नहीं उठा सकता।"),
    ("narration", "तारीख़ के पन्नों पर सोने से दर्ज है... मुजाहिद की क़ुर्बानी, हमेशा ज़िंदा रहेगी।"),
    ("sad", "ग़फ़लत में गँवा दिए वो ख़ूबसूरत दिन... अब सिर्फ़ तन्हाई, और फ़रियाद बाक़ी है।"),
    ("romantic", "क़सम से... तेरी हँसी में कोई जादू ज़रूर है, जो हर तल्ख़ लम्हे को, ग़ज़ल बना देता है।"),
    ("whispering", "ख़ामोश पत्तों की सरसराहट में किसी का पैग़ाम है... सुनसान बाग़ में, पुरानी ख़्वाहिशें जाग उठी हैं।"),
    ("calm", "नीले फ़लक तले ख़ामोश गुफ़्तगू चली... दिल के तमाम फ़ैसले, इत्मीनान से हो गए।"),
    ("angry", "मज़ाक़ समझ रखा था हमारी शराफ़त को... अब जवाब, पूरे वक़ार और क़ायदे से मिलेगा!"),
    ("sad", "सड़क के मोड़ पर लड़ाई नहीं, दुआ थी... दौड़ते क़दमों ने, ख़्वाब की मंज़िल तक राह बदली।"),
    ("romantic", "पढ़ाई की राह पर बूढ़ी आँखें भी बढ़ीं... बेहया हँसी ने, ज़माने की रोशनी भी फीकी कर दी।"),
    ("calm", "चढ़ाई से लौटकर, पढ़ाई ने फिर बुलाया... बढ़ते क़दमों की लड़ाई में, फ़ैसला ज़माने ने नहीं, हौसले ने किया।"),
]

# High-frequency Urdu/Persian roots in Devanagari that REQUIRE nuqta before training
MISSING_NUQTA_ROOT_CHECKS: Dict[str, str] = {
    "गजल": "ग़ज़ल",
    "गज़ल": "ग़ज़ल",
    "ग़जल": "ग़ज़ल",
    "फरियाद": "फ़रियाद",
    "खामोशी": "ख़ामोशी",
    "खामोश": "ख़ामोश",
    "खुदा": "ख़ुदा",
    "खुदी": "ख़ुदी",
    "कयामत": "क़यामत",
    "कायनात": "क़ायनात",
    "वक्त": "वक़्त",
    "मंजिल": "मंज़िल",
    "नज्म": "नज़्म",
    "नजम": "नज़्म",
    "इश्क": "इश्क़",
    "फैसला": "फ़ैसला",
    "फासला": "फ़ासला",
    "फासले": "फ़ासले",
    "गम": "ग़म",
    "गमगुसार": "ग़मगुसार",
    "ख्वाब": "ख़्वाब",
    "ख्वाहिश": "ख़्वाहिश",
    "जख्म": "ज़ख़्म",
    "जुल्फ": "ज़ुल्फ़",
    "जुल्फें": "ज़ुल्फ़ें",
    "कागज": "काग़ज़",
    "कागज़": "काग़ज़",
    "फलक": "फ़लक",
    "लफ्ज": "लफ़्ज़",
    "लफ्ज़": "लफ़्ज़",
    "अल्फाज": "अल्फ़ाज़",
    "महफिल": "महफ़िल",
    "गुजारिश": "गुज़ारिश",
    "इंतजार": "इंतज़ार",
    "जरूर": "ज़रूर",
    "जरूरत": "ज़रूरत",
    "जमीन": "ज़मीन",
    "फर्ज": "फ़र्ज़",
    "कर्ज": "क़र्ज़",
    "कदम": "क़दम",
    "तकदीर": "तक़दीर",
    "हकीकत": "हक़ीक़त",
    "गुरूर": "ग़ुरूर",
    "फरेब": "फ़रेब",
    "फुर्सत": "फ़ुर्सत",
    "आजाद": "आज़ाद",
    "जंजीर": "ज़ंजीर",
    "रफ्तार": "रफ़्तार",
    "बेकरार": "बेक़रार",
    "शफक": "शफ़क़",
    "खजाना": "ख़ज़ाना",
    "फसल": "फ़स्ल",
    "फसाना": "फ़साना",
    "अफसाना": "अफ़साना",
    "इख़तियार": "इख़्तियार",
    "इख्तियार": "इख़्तियार",
}


def build_nuqta_prompts_bank() -> List[Dict[str, Any]]:
    """Builds and verifies all 60 NFC-normalized nuqta-rich recording prompts."""
    bank: List[Dict[str, Any]] = []
    for idx, (emotion, raw_text) in enumerate(_RAW_NUQTA_PROMPTS, start=1):
        cleaned = DEFAULT_CLEANER.clean(raw_text)
        tokens = re.findall(r"[\u0900-\u097F\-]+", cleaned)
        nuqta_words = [t for t in tokens if COMBINING_NUQTA in t]
        inv = DEFAULT_CLEANER.nuqta_inventory(cleaned)
        missing = find_missing_nuqta_words(cleaned)
        bank.append({
            "id": f"nuqta_{idx:02d}",
            "emotion": emotion,
            "text": cleaned,
            "nuqta_words": nuqta_words,
            "nuqta_counts": inv,
            "missing_nuqta_flags": missing,
            "has_breath_markers": ("..." in cleaned or "—" in cleaned),
        })
    return bank


def generate_nuqta_prompts_file(output_path: Optional[Path] = None) -> Path:
    """Writes `data/nuqta_prompts.json` cleanly on disk and validates every prompt."""
    target = Path(output_path) if output_path else PROMPTS_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    prompts = build_nuqta_prompts_bank()
    target.write_text(json.dumps(prompts, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def find_missing_nuqta_words(text: str) -> List[Dict[str, str]]:
    """Detects Urdu/Persian root words in Devanagari transcripts missing required nuqtas."""
    norm = DEFAULT_CLEANER.clean(text)
    if not norm:
        return []
    flags: List[Dict[str, str]] = []
    seen: set[str] = set()
    for token in re.findall(r"[\u0900-\u097F]+", norm):
        if token in MISSING_NUQTA_ROOT_CHECKS and token not in seen:
            seen.add(token)
            flags.append({
                "found": token,
                "expected": MISSING_NUQTA_ROOT_CHECKS[token],
            })
    return flags


def _read_metadata_rows(csv_path: Path) -> List[Tuple[str, str]]:
    """Reads LJSpeech pipe-delimited or standard CSV metadata into (audio_ref, transcript) pairs."""
    raw_lines = [ln for ln in csv_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if not raw_lines:
        return []

    rows: List[Tuple[str, str]] = []
    first = raw_lines[0]
    if "|" in first:
        for line in raw_lines:
            parts = [p.strip() for p in line.split("|")]
            if len(parts) < 2:
                continue
            if parts[0].lower() in ("audio", "audio_file", "file", "id", "path"):
                continue
            audio_ref = parts[0]
            transcript = parts[-1]
            rows.append((audio_ref, transcript))
        return rows

    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames and any(fn.lower() in ("text", "transcript", "sentence", "normalized_text") for fn in reader.fieldnames):
            audio_col = next((fn for fn in reader.fieldnames if fn.lower() in ("audio", "audio_file", "file", "path", "id", "wav")), reader.fieldnames[0])
            text_col = next((fn for fn in reader.fieldnames if fn.lower() in ("normalized_text", "transcript", "text", "sentence")), reader.fieldnames[-1])
            for rec in reader:
                a_val = str(rec.get(audio_col) or "").strip()
                t_val = str(rec.get(text_col) or "").strip()
                if a_val:
                    rows.append((a_val, t_val))
        else:
            fh.seek(0)
            for row in csv.reader(fh):
                if len(row) >= 2:
                    rows.append((row[0].strip(), row[-1].strip()))
    return rows


def process_audio_clip(
    audio_path: Path,
    *,
    target_sr: int = 22050,
    output_path: Optional[Path] = None,
    trim_thresh_db: float = -48.0,
    keep_lead_ms: int = 140,
    keep_tail_ms: int = 180,
) -> Dict[str, Any]:
    """
    Loads an audio clip, converts to mono, resamples cleanly to `target_sr` (22050/24000),
    trims excessive outer dead air while strictly keeping 140ms lead / 180ms tail breath
    headroom (and keeping mid-clip poetic pauses untouched), and optionally writes WAV PCM_16.
    """
    from scipy.signal import resample_poly

    data, orig_sr = sf.read(str(audio_path), always_2d=True, dtype="float32")
    mono = np.mean(data, axis=1)

    if orig_sr != target_sr and len(mono) > 0:
        g = math.gcd(int(orig_sr), int(target_sr))
        up = int(target_sr) // g
        down = int(orig_sr) // g
        mono = resample_poly(mono, up, down).astype(np.float32)

    # Outer envelope trimming only (>10ms windows) preserving natural onset/breath tail
    win = max(1, int(0.015 * target_sr))
    lin_thresh = 10.0 ** (float(trim_thresh_db) / 20.0)
    abs_wav = np.abs(mono)
    active = np.where(abs_wav >= lin_thresh)[0]
    if len(active) > 0:
        pad_l = int((keep_lead_ms / 1000.0) * target_sr)
        pad_r = int((keep_tail_ms / 1000.0) * target_sr)
        start_idx = max(0, int(active[0]) - pad_l)
        end_idx = min(len(mono), int(active[-1]) + pad_r)
        if end_idx > start_idx:
            mono = mono[start_idx:end_idx]

    # Soft peak safety limit (-0.8 dBFS) without altering soft breath dynamics
    peak = float(np.max(np.abs(mono))) if len(mono) else 0.0
    if peak > 0.92:
        mono = (mono * (0.91 / peak)).astype(np.float32)

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(output_path), mono, target_sr, subtype="PCM_16")

    duration_sec = round(len(mono) / float(target_sr), 3) if target_sr else 0.0
    return {
        "orig_sr": int(orig_sr),
        "target_sr": int(target_sr),
        "duration_sec": duration_sec,
        "peak": round(peak, 4),
    }


def audit_and_prepare_dataset(
    dataset_dir: Path,
    *,
    metadata_filename: str = "metadata.csv",
    target_sr: int = 22050,
    output_dir: Optional[Path] = None,
    write_clean_metadata: bool = True,
    minimum_phoneme_occurrences: int = 5,
    minimum_phoneme_samples: int = 2,
) -> Dict[str, Any]:
    """
    Scans `metadata.csv` and `.wav` files in `dataset_dir`, enforces NFC + intact
    \\u093C / \\u0958-\\u095F nuqtas, flags Urdu roots missing nuqtas, and resamples/trims
    audio files when `output_dir` is provided.
    """
    base_dir = Path(dataset_dir)
    csv_path = base_dir / metadata_filename
    if not csv_path.exists():
        raise FileNotFoundError(f"Missing metadata file: {csv_path}")

    rows = _read_metadata_rows(csv_path)
    issues: List[Dict[str, Any]] = []
    clean_rows: List[Tuple[str, str]] = []
    missing_nuqta_warnings: List[Dict[str, Any]] = []
    audio_stats: List[Dict[str, Any]] = []
    total_nuqta_chars = 0
    phoneme_names = ("qa", "kha", "gha", "za", "dda", "ddha", "fa")
    nuqta_phoneme_counts = {sound: 0 for sound in phoneme_names}
    nuqta_phoneme_samples = {sound: 0 for sound in phoneme_names}

    for line_no, (audio_ref, transcript) in enumerate(rows, start=1):
        cleaned = DEFAULT_CLEANER.clean(transcript)
        nfc_raw = unicodedata.normalize("NFC", transcript or "").strip()
        is_nfc_clean = (cleaned == nfc_raw) and bool(cleaned)
        total_nuqta_chars += cleaned.count(COMBINING_NUQTA)
        inventory = DEFAULT_CLEANER.nuqta_inventory(cleaned)
        for sound in phoneme_names:
            occurrences = inventory.get(sound, 0)
            nuqta_phoneme_counts[sound] += occurrences
            nuqta_phoneme_samples[sound] += int(occurrences > 0)

        missing = find_missing_nuqta_words(cleaned)
        if missing:
            missing_nuqta_warnings.append({
                "line": line_no,
                "audio": audio_ref,
                "transcript": cleaned,
                "missing": missing,
            })

        cand_paths = [
            base_dir / audio_ref,
            base_dir / f"{audio_ref}.wav",
            base_dir / "wavs" / audio_ref,
            base_dir / "wavs" / f"{audio_ref}.wav",
        ]
        wav_path = next((p for p in cand_paths if p.exists() and p.is_file()), None)
        if wav_path is None:
            issues.append({"line": line_no, "audio": audio_ref, "issue": "missing_audio_file"})
        else:
            out_wav = (Path(output_dir) / "wavs" / f"{wav_path.stem}.wav") if output_dir else None
            a_stat = process_audio_clip(wav_path, target_sr=target_sr, output_path=out_wav)
            audio_stats.append({"line": line_no, "audio": wav_path.name, **a_stat})
            if a_stat["duration_sec"] < 0.4:
                issues.append({"line": line_no, "audio": wav_path.name, "issue": "clip_too_short", "duration_sec": a_stat["duration_sec"]})

        if not is_nfc_clean:
            issues.append({"line": line_no, "audio": audio_ref, "issue": "unicode_normalization_or_control_chars"})

        if not missing and wav_path is not None and is_nfc_clean:
            clean_rows.append((audio_ref, cleaned))

    if write_clean_metadata and output_dir is not None:
        out_csv = Path(output_dir) / "metadata_clean.csv"
        out_csv.parent.mkdir(parents=True, exist_ok=True)
        out_csv.write_text(
            "\n".join(f"{a}|{t}" for a, t in clean_rows) + ("\n" if clean_rows else ""),
            encoding="utf-8",
        )

    phoneme_coverage_gaps = {
        sound: {"occurrences": nuqta_phoneme_counts[sound], "samples": nuqta_phoneme_samples[sound]}
        for sound in phoneme_names
        if nuqta_phoneme_counts[sound] < minimum_phoneme_occurrences
        or nuqta_phoneme_samples[sound] < minimum_phoneme_samples
    }

    return {
        "total_rows": len(rows),
        "clean_rows": len(clean_rows),
        "flagged_rows": len(missing_nuqta_warnings),
        "total_nuqta_chars": total_nuqta_chars,
        "nuqta_phoneme_counts": nuqta_phoneme_counts,
        "nuqta_phoneme_samples": nuqta_phoneme_samples,
        "phoneme_coverage_minimum": {"occurrences": minimum_phoneme_occurrences, "samples": minimum_phoneme_samples},
        "phoneme_coverage_gaps": phoneme_coverage_gaps,
        "missing_nuqta_warnings": missing_nuqta_warnings,
        "audio_files_processed": len(audio_stats),
        "audio_stats": audio_stats,
        "issues": issues,
        "ready_for_training": (len(issues) == 0 and len(missing_nuqta_warnings) == 0 and not phoneme_coverage_gaps and len(rows) > 0),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Mehfil Nuqta-Dense Dataset Builder & Auditor")
    parser.add_argument("--generate-prompts", action="store_true", help="Write 60 nuqta prompts to data/nuqta_prompts.json")
    parser.add_argument("--audit-dir", type=str, default="", help="Path to dataset directory containing metadata.csv and wavs/")
    parser.add_argument("--output-dir", type=str, default="", help="Optional output directory for resampled WAVs + metadata_clean.csv")
    parser.add_argument("--target-sr", type=int, default=22050, choices=(22050, 24000), help="Target mono sample rate (22050 or 24000)")
    args = parser.parse_args()

    if args.generate_prompts or not args.audit_dir:
        out_json = generate_nuqta_prompts_file()
        prompts = json.loads(out_json.read_text(encoding="utf-8"))
        print(f"Generated {len(prompts)} nuqta-dense poetry prompts at: {out_json}")

    if args.audit_dir:
        report = audit_and_prepare_dataset(
            Path(args.audit_dir),
            target_sr=args.target_sr,
            output_dir=Path(args.output_dir) if args.output_dir else None,
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
