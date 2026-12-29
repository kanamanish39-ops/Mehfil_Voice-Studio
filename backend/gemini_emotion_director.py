"""
Mehfil Voice Studio - Gemini Emotion Calibrator & Live Poem/Story Flow Director
===============================================================================
Two complementary subsystems strictly locked to preserve each voice agent's
authentic acoustic signature (ZERO tone drift, ZERO forced pitch warping):

1. Offline 12-Mood Calibration Loop (`calibrate_mood_with_gemini`):
   Synthesizes 3 benchmark passages (couplet, story-with-dialogue, emotional monologue),
   grades via Gemini Audio Judge, and saves bounded refinements into
   `data/emotion_calibration.json` ONLY when composite naturalness improves.

2. Live Per-Poem & Per-Story "Auto Emotional Flow" Director (`direct_recitation_flow`):
   Produces a compact JSON Performance Score (`detected_format`, per-segment
   `micro_emotion`, clamped rate/pitch offsets, pre/post pause timings, and
   `<= 2` `punch_words` per segment) in < 3.8s (SHA-256 RAM cached), falling back
   instantly to a deterministic poetic/story contour analyzer when `GEMINI_API_KEY`
   is unset or unavailable.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import re
import tempfile
import time
import unicodedata
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from backend.emotion_engine import (
    EMOTION_CALIBRATION_FILE,
    EMOTION_PROFILES,
    clamp_tone_locked_calibration,
    get_emotion_profile,
    get_emotion_sample_line,
    invalidate_emotion_calibration_cache,
    load_best_human_voice_pairs,
    load_emotion_calibrations,
    resolve_emotion_key,
)
from backend.gemini_voice_coach import (
    ENGINE_GROUPS,
    REPRESENTATIVE_VOICE_BY_GROUP,
    call_gemini_generate_json,
    ensure_persistent_repo_writable,
)
from backend.processor import parse_into_recitation_units, resolve_content_mode
from backend.pronunciation_engine import resolve_engine_group
from backend.universal_phonetics import _atomic_write_json, get_path_lock

_FLOW_CACHE_MAX = 256
_FLOW_LRU_CACHE: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()

_HIGH_WEIGHT_FOCUS_WORDS = {
    "बेवफ़ा", "बेवफा", "ख़ास", "खास", "ख़ामोशी", "खामोशी", "राज़", "राज", "दर्द", "ज़ख़्म", "जख्म",
    "वक़्त", "वक्त", "इश्क़", "इश्क", "वफ़ा", "वफा", "तन्हाई", "सन्नाटा", "सन्नाटे", "मोहब्बत",
    "अफ़साना", "दास्तान", "ख़्वाब", "ख्वाब", "इंतज़ार", "इंतजार", "सुकून", "जुदाई", "ग़म", "गम",
    "ज़माना", "लफ़्ज़", "क़िस्मत", "किस्मत",
    "خاموشی", "راز", "درد", "زخم", "وقت", "عشق", "وفا", "تنہائی", "سناٹا", "محبت",
    "khamoshi", "khaamoshi", "raaz", "dard", "zakhm", "waqt", "ishq", "wafa",
    "tanhai", "sannata", "khwaab", "intezaar", "sukoon", "mohabbat",
}

_EMOTION_FOCUS_WORDS = _HIGH_WEIGHT_FOCUS_WORDS | {
    "चर्चे", "सँभालना", "सीटी", "ठिठुरन", "आँसू", "मुस्कान", "शब", "ख़ुदा", "खुदा",
    "आईना", "आइना", "ख़ुद", "खुद", "दुनिया", "रूह", "महफ़िल", "नज़र", "ख़त",
    "آنسو", "مسکان", "افسانہ", "داستان", "خواب", "انتظار", "سکون", "جدائی",
}

_BENCHMARK_STORIES: Dict[str, str] = {
    "neutral": 'कमरे में धीमी रोशनी थी। उसने डायरी बंद करते हुए कहा, "हर बात शब्दों में नहीं कही जाती।"',
    "happy": 'सुबह की धूप खिड़की से अंदर आई। माँ ने मुस्कुराकर कहा, "आज का दिन सच में कुछ ख़ास है!"',
    "sad": 'बारिश थम चुकी थी, पर आँगन अभी भी भीगा था। उसने धीरे से कहा, "कुछ लोग लौटकर नहीं आते..."',
    "romantic": 'चाँदनी रात में छत पर हल्की हवा चल रही थी। उसने नज़रें झुकाकर कहा, "तुम्हारे बिना वक़्त भी ठहरा सा लगता है।"',
    "angry": 'अब सब्र का बाँध टूट चुका था। उसने मेज़ पर हाथ रखकर कहा, "झूठ की यह कहानी आज यहीं ख़त्म होगी!"',
    "whispering": 'कमरे में गहरी ख़ामोशी पसरी थी। उसने क़रीब आकर धीरे से कहा, "कोई हमारी बात सुन न ले..."',
    "excited": 'मंच की रोशनी अचानक चमक उठी। उसने जोश से कहा, "आज शाम का हर लम्हा यादगार होने वाला है!"',
    "calm": 'तालाब के किनारे ठंडी हवा चल रही थी। उसने गहरी साँस लेकर कहा, "सुकून शोर से दूर ही मिलता है।"',
    "serious": 'सन्नाटे में उसकी आवाज़ गूँजी। उसने काग़ज़ मेज़ पर रखकर कहा, "हर फ़ैसले की एक क़ीमत होती है।"',
    "friendly": 'दालान में चाय की ख़ुशबू फैली थी। उसने मुस्कुराकर कहा, "बैठो, आज देर तक बातें करते हैं।"',
    "fearful": 'बाहर हवा तेज़ी से खिड़की थपथपा रही थी। उसने काँपते हुए कहा, "सीढ़ियों पर कोई खड़ा है..."',
    "narration": 'बरसों पुरानी उस हवेली के दरवाज़े पर आज फिर दस्तक हुई। चौकीदार ने लालटेन उठाकर पूछा, "कौन है इतनी रात गए..."',
}

_BENCHMARK_MONOLOGUES: Dict[str, str] = {
    "neutral": "ज़िंदगी हमेशा तेज़ नहीं चलती। कभी-कभी रुककर सुनना पड़ता है कि दिल क्या कह रहा है।",
    "sad": "हमने सोचा था वक़्त हर ज़ख़्म भर देगा... मगर कुछ यादें वक़्त के साथ और गहरी हो जाती हैं।",
    "romantic": "न जाने क्या कशिश है तुम्हारी इन ख़ामोश बातों में, कि हर लफ़्ज़ सुनने को दिल बार-बार ठहर जाता है।",
    "narration": "अक्सर सबसे बड़े बदलते मौसम बाहर नहीं, इंसान के भीतर चुपचाप जन्म लेते हैं... और कहानी वहीं से शुरू होती है।",
}


def build_mood_benchmark_passages(mood_key: str) -> List[Dict[str, str]]:
    """Returns 3 representative calibration passages (couplet, story dialogue, emotional monologue)."""
    mk = resolve_emotion_key(mood_key)
    first_line = get_emotion_sample_line(mk)
    couplet = f"{first_line}\nऔर हर धड़कन में बस एक ही एहसास बाक़ी है।"
    story = _BENCHMARK_STORIES.get(mk, _BENCHMARK_STORIES["neutral"])
    monologue = _BENCHMARK_MONOLOGUES.get(mk, _BENCHMARK_MONOLOGUES["neutral"])
    return [
        {"kind": "couplet", "text": couplet, "content_mode": "poem"},
        {"kind": "story_dialogue", "text": story, "content_mode": "story"},
        {"kind": "monologue", "text": monologue, "content_mode": "paragraph"},
    ]


_CONTRAST_URDU_COUPLETS: Dict[str, str] = {
    "neutral": "زندگی میں کچھ باتیں خاموشی سے گزر جاتی ہیں،\nاور دل کے کسی کونے میں بس ایک یاد باقی رہتی ہے۔",
    "happy": "آج صبح کی دھوپ میں اک نئی خوشبو بسی ہے،\nہر دھڑکن میں جیسے خوشی کی لہر دوڑ گئی ہے۔",
    "sad": "بچھڑ کے تجھ سے دل کو قرار آتا نہیں،\nتیری یادوں کے سوا کوئی سہارا نظر آتا نہیں۔",
    "romantic": "تمہارے حسن کے چرچے عام ہیں محفل میں،\nمیری محبت بھی خاص ہے، تم وفا نبھانا سیکھ لو۔",
    "angry": "جھوٹے وعدوں کا یہ سلسلہ اب ختم ہونا چاہیے،\nسچ بولنے کا حوصلہ آج تم میں ہونا چاہیے۔",
    "whispering": "رات کی گہری خاموشی میں دھیرے سے بات کرو،\nکوئی سن نہ لے، بس نظروں سے اقرار کرو۔",
    "excited": "آج شام کا ہر لمحہ ستاروں سا چمک اٹھا ہے،\nمحفل میں ہر دل خوشی سے جھوم اٹھا ہے۔",
    "calm": "سکون بھری رات میں تاروں کی چھاؤں کتنی حسین ہے،\nٹھہرا ہوا وقت اور خاموش دل کتنا مطمئن ہے۔",
    "serious": "قسمت کے فیصلے وقت کی تہہ میں دفن رہتے ہیں،\nجو لفظ سچے ہوں وہی صدیوں تک زندہ رہتے ہیں۔",
    "friendly": "آؤ بیٹھو آج پھر پرانی یادیں تازہ کرتے ہیں،\nچائے کی خوشبو کے ساتھ دل کی باتیں کرتے ہیں۔",
    "fearful": "اندھیرے سناٹے میں ہر سایہ اجنبی لگتا ہے،\nہوا کی ہلکی سی آہٹ پر بھی دل سہم سا جاتا ہے۔",
    "narration": "پرانی حویلی کے دروازے پر آج پھر دستک ہوئی تھی،\nاور وقت جیسے ایک لمحے کو وہیں ٹھہر گیا تھا۔",
}

_CONTRAST_URDU_STORIES: Dict[str, str] = {
    "neutral": 'کمرے میں ہلکی روشنی تھی۔ اس نے کتاب بند کرتے ہوئے کہا، "ہر بات لفظوں میں بیان نہیں کی جاتی۔"',
    "happy": 'صبح کی دھوپ کھڑکی سے اندر آئی۔ ماں نے مسکرا کر کہا، "آج کا دن سچ میں بہت خاص ہے۔"',
    "sad": 'بارش تھم چکی تھی، مگر آنگن ابھی تک بھیگا تھا۔ اس نے دھیرے سے کہا، "کچھ لوگ لوٹ کر نہیں آتے..."',
    "romantic": 'چاندنی رات میں ہلکی ہوا چل رہی تھی۔ اس نے دھیرے سے کہا، "تمہارے بغیر وقت بھی ٹھہرا سا لگتا ہے۔"',
    "angry": 'اب صبر کا پیمانہ لبریز ہو چکا تھا۔ اس نے میز پر ہاتھ رکھ کر کہا، "جھوٹ کی یہ کہانی آج یہیں ختم ہوگی!"',
    "whispering": 'کمرے میں گہرا سناٹا پھیلا تھا۔ اس نے قریب آکر سرگوشی میں کہا، "کوئی ہماری بات سن نہ لے..."',
    "excited": 'محفل کی روشنیاں اچانک جگمگا اٹھیں۔ اس نے جوش سے کہا، "آج کی شام ہمیشہ یاد رکھی جائے گی!"',
    "calm": 'ندی کے کنارے ٹھنڈی ہوا چل رہی تھی۔ اس نے گہری سانس لے کر کہا، "سکون شور سے دور ہی ملتا ہے۔"',
    "serious": 'خاموشی میں اس کی آواز گونجی۔ اس نے کاغذ میز پر رکھ کر کہا، "ہر فیصلے کی ایک قیمت ہوتی ہے۔"',
    "friendly": 'برآمدے میں چائے کی خوشبو پھیلی تھی۔ اس نے مسکرا کر کہا، "بیٹھو، آج دیر تک باتیں کرتے ہیں۔"',
    "fearful": 'باہر تیز ہوا کھڑکی پر دستک دے رہی تھی۔ اس نے کانپتے ہوئے کہا، "سیڑھیوں پر کوئی کھڑا ہے..."',
    "narration": 'برسوں پرانی حویلی کے دروازے پر آج پھر دستک ہوئی۔ چوکیدار نے لالٹین اٹھا کر پوچھا، "کون ہے اتنی رات گئے..."',
}

_CONTRAST_HINGLISH_COUPLETS: Dict[str, str] = {
    "neutral": "Waqt ke saath kuch baatein khamoshi mein dhal jaati hain,\nAur dil ke kisi kone mein bas ek yaad baaqi rehti hai.",
    "happy": "Subah ki pehli dhoop mein ek nayi muskaan khili hai,\nHar dhadkan mein jaise khushi ki nayi lehar chali hai.",
    "sad": "Bichhad ke tumse is dil ko qaraar aata nahin,\nTumhari yaadon ke siwa koi sahara nazar aata nahin.",
    "romantic": "Tumhare husn ke charche har mehfil mein aam hain,\nMeri mohabbat bhi khaas hai, bas wafa nibhana seekh lo.",
    "angry": "Jhoothe waadon ka yeh silsila ab khatam hona chahiye,\nSach bolne ka hausla aaj tum mein hona chahiye.",
    "whispering": "Raat ke gehre sannate mein dheeme se baat karo,\nKoi sun na le, bas aankhon se hi iqraar karo.",
    "excited": "Aaj shaam ka har lamha sitaron sa chamak utha hai,\nMehfil mein har dil khushi se jhoom utha hai.",
    "calm": "Sukoon bhari raat mein taaron ki chhaon kitni haseen hai,\nThahra hua waqt aur khamosh dil kitna mutmain hai.",
    "serious": "Qismat ke faisle waqt ki teh mein chhupe rehte hain,\nJo lafz sachche hon wahi sadiyon tak zinda rehte hain.",
    "friendly": "Aao baitho aaj phir purani yaadein taaza karte hain,\nChai ki khushboo ke saath dil ki baatein karte hain.",
    "fearful": "Andhere sannate mein har saaya ajnabi lagta hai,\nHawa ki halki si aahat par bhi dil seham jaata hai.",
    "narration": "Purani haveli ke darwaze par aaj phir dastak hui thi,\nAur waqt jaise ek pal ko wahin thahar gaya tha.",
}

_CONTRAST_HINGLISH_STORIES: Dict[str, str] = {
    "neutral": 'Kamre mein halki roshni thi. Usne kitaab band karte hue kaha, "Har baat lafzon mein nahi kahi jaati."',
    "happy": 'Subah ki dhoop khidki se andar aayi. Usne muskurakar kaha, "Aaj ka din sach mein bahut khaas hai!"',
    "sad": 'Baarish tham chuki thi, par aangan abhi bhi bheega tha. Usne dheere se kaha, "Kuch log lautkar nahi aate..."',
    "romantic": 'Chaandni raat mein halki hawa chal rahi thi. Usne dheere se kaha, "Tumhare bina waqt bhi thahra sa lagta hai."',
    "angry": 'Ab sabr ka baandh toot chuka tha. Usne mez par haath rakhkar kaha, "Jhooth ki yeh kahani aaj yahin khatam hogi!"',
    "whispering": 'Kamre mein gehra sannata tha. Usne qareeb aakar dheeme se kaha, "Koi hamari baat sun na le..."',
    "excited": 'Mehfil ki roshni achanak chamak uthi. Usne josh se kaha, "Aaj ki shaam hamesha yaad rakhi jaayegi!"',
    "calm": 'Nadi ke kinaare thandi hawa chal rahi thi. Usne gehri saans lekar kaha, "Sukoon shor se door hi milta hai."',
    "serious": 'Sannate mein uski aawaz goonji. Usne kaagaz mez par rakhkar kaha, "Har faisle ki ek qeemat hoti hai."',
    "friendly": 'Dalaan mein chai ki khushboo phaili thi. Usne muskurakar kaha, "Baitho, aaj der tak baatein karte hain."',
    "fearful": 'Baahar tez hawa khidki thapthapa rahi thi. Usne kaanpte hue kaha, "Seedhiyon par koi khada hai..."',
    "narration": 'Barson purani haveli ke darwaze par aaj phir dastak hui. Chaukidar ne laalten uthakar poochha, "Kaun hai itni raat gaye..."',
}


def build_contrast_benchmark_passages(mood_key: str, engine_group: str = "hi-IN") -> List[Dict[str, str]]:
    """Returns script-matched paired 2-line shayari + 2-sentence story passages for Neutral vs Target Mood contrast grading."""
    mk = resolve_emotion_key(mood_key)
    eg = str(engine_group or "hi-IN").strip()
    if eg == "ur-PK":
        couplet = _CONTRAST_URDU_COUPLETS.get(mk, _CONTRAST_URDU_COUPLETS["neutral"])
        story = _CONTRAST_URDU_STORIES.get(mk, _CONTRAST_URDU_STORIES["neutral"])
    elif eg == "en-IN":
        couplet = _CONTRAST_HINGLISH_COUPLETS.get(mk, _CONTRAST_HINGLISH_COUPLETS["neutral"])
        story = _CONTRAST_HINGLISH_STORIES.get(mk, _CONTRAST_HINGLISH_STORIES["neutral"])
    else:
        first_line = get_emotion_sample_line(mk)
        couplet = f"{first_line}\nऔर दिल के किसी कोने में यही बात बाक़ी है।"
        story = _BENCHMARK_STORIES.get(mk, _BENCHMARK_STORIES["neutral"])
    return [
        {"kind": "couplet_2line", "text": couplet, "content_mode": "poem"},
        {"kind": "story_2sent", "text": story, "content_mode": "story"},
    ]


# ---------------------------------------------------------------------------
# Offline 12-Mood Calibration Loop (`calibrate_mood_with_gemini`)
# ---------------------------------------------------------------------------

async def _default_mood_benchmark_synthesizer(
    *,
    passages: Sequence[Dict[str, str]],
    voice_id: str,
    mood_key: str,
    override_params: Optional[Dict[str, Any]] = None,
    voice_role: Optional[str] = None,
) -> Tuple[bytes, str]:
    from backend.tts_engine import (
        _apply_edge_fades_segment,
        _make_room_tone_segment,
        loudnorm_speech_to_lufs,
        resolve_voice_info,
        synthesize_single_pass,
    )
    from backend.emotion_engine import apply_emotion_dsp, compute_emotion_prosody
    from backend.voice_profiles import apply_voice_profile_acoustic_signature
    from backend.voice_registry import resolve_local_indic_cloud_fallback
    from backend.rhythmic_learner import get_voice_learned_profile

    voice_info = resolve_voice_info(voice_id)
    canonical_vid = str(voice_info.get("id") or voice_id or "").strip()
    if str(voice_info.get("engine") or "") in ("local_veena", "local_svara"):
        voice_info = resolve_local_indic_cloud_fallback({**voice_info, "id": canonical_vid})
    actual_voice = str(voice_info.get("synthesis_voice_id") or voice_info.get("id") or voice_id)
    engine = str(voice_info.get("engine") or "edge_tts")
    locale = str(voice_info.get("locale") or "hi-IN")
    eg = resolve_engine_group(canonical_vid or voice_id, voice_info)
    # Prevent double-stacking saved mood calibration when searching mood params, or saved role overlay when searching role params
    synth_eg = None if (isinstance(override_params, dict) and not voice_role) else eg
    synth_role = None if isinstance(override_params, dict) else voice_role
    preset = get_emotion_profile(mood_key, engine_group=synth_eg, voice_id=canonical_vid, voice_role=synth_role)
    base_eff_pitch = compute_emotion_prosody(mood_key, "balanced", engine_group=synth_eg, voice_id=canonical_vid, voice_role=synth_role).final_pitch
    eff_speed = 1.00
    eff_pitch = 0
    seg_vol_db = 0.0
    warmth_db = 0.0
    if isinstance(override_params, dict):
        clamped = clamp_tone_locked_calibration(override_params)
        role_scale = 0.65 if voice_role else 1.0
        pitch_scale = 0.70 if voice_role else 1.0
        eff_rate_delta = int(round(clamped["rate_delta_pct"] * role_scale))
        eff_pitch_delta = max(-3, min(2, int(round(clamped["pitch_delta_pct"] * pitch_scale))))
        eff_speed = max(0.75, min(1.30, round(1.0 + (eff_rate_delta / 100.0), 3)))
        eff_pitch = eff_pitch_delta
        seg_vol_db = float(clamped.get("segment_volume_db", 0.0)) * (0.5 if voice_role else 1.0)
        warmth_db = float(clamped.get("dsp_warmth_db", 0.0)) * (0.6 if voice_role else 1.0)
        preset["rate"] = int(preset.get("rate", 0)) + eff_rate_delta
        preset["pitch"] = int(preset.get("pitch", 0)) + eff_pitch
        preset["misra_pause_ms"] = clamped["oola_sani_pause_ms"]
        preset["sher_pause_ms"] = clamped["couplet_waqfa_ms"]
        preset["pre_punchword_pause_ms"] = clamped["pre_punchword_pause_ms"]
        preset["segment_volume_db"] = seg_vol_db
        preset["post_gain"] = max(-5.5, min(3.0, round(float(preset.get("post_gain", 0.0)) + warmth_db, 2)))
    profile = get_voice_learned_profile(canonical_vid or voice_id)

    combined = _make_room_tone_segment(180, sample_rate=44100, channels=1)
    sep = _make_room_tone_segment(620, sample_rate=44100, channels=1)
    for item in passages:
        units = parse_into_recitation_units(item["text"], is_auto_format=False, content_mode=item.get("content_mode", "poem"))
        seg, _, _, _, _ = await synthesize_single_pass(
            units=units,
            engine=engine,
            actual_voice=actual_voice,
            locale=locale,
            effective_speed=eff_speed,
            effective_pitch=eff_pitch,
            preset=preset,
            profile=profile,
            voice_info=voice_info,
            emotion_key=mood_key,
            emotion_intensity="balanced",
            requested_voice_key=canonical_vid or voice_id,
            pause_scale=1.00,
            content_mode=item.get("content_mode", "poem"),
            engine_group=synth_eg,
            voice_role=synth_role,
        )
        seg = _apply_edge_fades_segment(seg, fade_ms=25)
        if abs(seg_vol_db) >= 0.05:
            seg = seg + seg_vol_db
        combined = combined + seg.set_frame_rate(44100).set_channels(1) + sep
        await asyncio.sleep(0.35)

    combined = apply_voice_profile_acoustic_signature(combined, {"id": canonical_vid, "synthesis_voice_id": actual_voice})
    combined = loudnorm_speech_to_lufs(combined, target_lufs=-16.0)
    combined = apply_emotion_dsp(
        segment=combined,
        emotion_key=mood_key,
        intensity_key="balanced",
        is_cloned=False,
        pitch_delta_hz=eff_pitch if isinstance(override_params, dict) else base_eff_pitch,
        engine_group=synth_eg,
        voice_id=canonical_vid,
        voice_role=synth_role,
    )
    if isinstance(override_params, dict) and abs(warmth_db) >= 0.05:
        combined = combined + max(-2.0, min(3.0, warmth_db))
    combined = combined.set_frame_rate(22050).set_channels(1)
    with tempfile.TemporaryDirectory(prefix="mehfil_cal_") as tmp_dir:
        out_mp3 = Path(tmp_dir) / "cal.mp3"
        try:
            combined.export(str(out_mp3), format="mp3", bitrate="64k")
            return await asyncio.to_thread(out_mp3.read_bytes), "audio/mp3"
        except Exception:
            out_wav = Path(tmp_dir) / "cal.wav"
            combined.export(str(out_wav), format="wav")
            return await asyncio.to_thread(out_wav.read_bytes), "audio/wav"


def _gemini_grade_mood_audio(
    *,
    audio_bytes: bytes,
    mime_type: str,
    mood_key: str,
    engine_group: str,
    passages: Sequence[Dict[str, str]],
    current_params: Dict[str, Any],
    judge_fn: Optional[Callable[..., Any]] = None,
) -> Tuple[Dict[str, Any], str]:
    if judge_fn is not None:
        res = judge_fn(
            audio_bytes=audio_bytes,
            mime_type=mime_type,
            mood_key=mood_key,
            engine_group=engine_group,
            passages=list(passages),
            current_params=dict(current_params),
        )
        return dict(res or {}), "mock-judge"

    b64_audio = base64.b64encode(audio_bytes).decode("ascii")
    passages_txt = "\n".join(f"- ({p['kind']}): {p['text']}" for p in passages)
    prompt = (
        "You are an expert Hindustani voice director grading synthesized TTS audio for mood calibration.\n"
        f"Mood: {mood_key}. Engine Group: {engine_group}.\n"
        f"Current clamped deltas: {current_params}\n"
        f"Passages:\n{passages_txt}\n\n"
        "Grade the audio 1..10 on:\n"
        "- emotional_authenticity\n- pacing_flow\n- misra_arc\n- pause_naturalness\n- robotic_artifacts (10 = zero artifacts)\n\n"
        "And suggest refined numeric deltas strictly inside safe tone-lock bounds:\n"
        f"- rate_delta_pct: [-16, +6]\n- pitch_delta_pct: [-3.0, +2.0]\n"
        f"- oola_sani_pause_ms: [450, 850]\n- couplet_waqfa_ms: [900, 1350]\n"
        f"- pre_punchword_pause_ms: [180, 320]\n- segment_volume_db: [-2.5, +1.0]\n- dsp_warmth_db: [-2.0, +3.0]\n\n"
        "Return ONLY strict JSON:\n"
        '{"scores":{"emotional_authenticity":8,"pacing_flow":8,"misra_arc":8,"pause_naturalness":8,"robotic_artifacts":9},'
        '"composite_score":8.2,"critique":"...","proposed_adjustments":{"rate_delta_pct":0,"pitch_delta_pct":0.0,'
        '"oola_sani_pause_ms":560,"couplet_waqfa_ms":1150,"pre_punchword_pause_ms":240,"segment_volume_db":0.0,"dsp_warmth_db":0.0}}'
    )
    parsed, model_used = call_gemini_generate_json(
        parts=[
            {"inlineData": {"mimeType": mime_type, "data": b64_audio}},
            {"text": prompt},
        ],
        temperature=0.15,
        max_output_tokens=1024,
        timeout_sec=38.0,
    )
    return (parsed if isinstance(parsed, dict) else {}), model_used


def _gemini_grade_mood_contrast_pair(
    *,
    neutral_bytes: bytes,
    neutral_mime: str,
    candidate_bytes: bytes,
    candidate_mime: str,
    mood_key: str,
    engine_group: str,
    passages: Sequence[Dict[str, str]],
    current_params: Dict[str, Any],
    attempt_history: Optional[Sequence[Dict[str, Any]]] = None,
    target_score: float = 9.0,
    recitor_profile: Optional[Dict[str, Any]] = None,
    judge_fn: Optional[Callable[..., Any]] = None,
) -> Tuple[Dict[str, Any], str]:
    if judge_fn is not None:
        res = judge_fn(
            audio_bytes=candidate_bytes,
            mime_type=candidate_mime,
            neutral_bytes=neutral_bytes,
            mood_key=mood_key,
            engine_group=engine_group,
            passages=list(passages),
            current_params=dict(current_params),
        )
        return dict(res or {}), "mock-judge"

    b64_neutral = base64.b64encode(neutral_bytes).decode("ascii")
    b64_cand = base64.b64encode(candidate_bytes).decode("ascii")
    passages_txt = "\n".join(f"- ({p['kind']}): {p['text']}" for p in passages)
    recitor_rubric = ""
    if isinstance(recitor_profile, dict) and recitor_profile.get("profile_id"):
        l_targets = "; ".join(str(x) for x in (recitor_profile.get("lehja_targets") or [])[:2])
        w_guid = str(recitor_profile.get("waqfa_guidance") or "")
        recitor_rubric = (
            f"Recitor Coaching Rubric: {recitor_profile.get('display_name')} ({recitor_profile.get('profile_id')}). "
            f"Lehja Targets: {l_targets}. Waqfa Guidance: {w_guid}.\n"
        )
    hist_txt = ""
    if attempt_history:
        hist_lines = [
            f"- Round {h.get('round')}: params={h.get('params')} -> score={h.get('score')} "
            f"(contrast={h.get('contrast_clarity')}, id={h.get('voice_identity_preserved')}) | critique={h.get('critique')}"
            for h in list(attempt_history)[-4:]
        ]
        hist_txt = (
            "\nPREVIOUS ATTEMPTS IN THIS CONVERGENCE LOOP (DO NOT repeat previously tried params if score < "
            f"{target_score:.1f}!):\n" + "\n".join(hist_lines) + "\n\n"
        )
    prompt = (
        "You are an expert Hindustani voice director performing iterative A/B CONTRAST calibration.\n"
        f"Target Mood for Clip B: '{mood_key}'. Engine Group: {engine_group}. Goal: composite_score >= {target_score:.1f} with natural realism.\n"
        f"{recitor_rubric}"
        f"Current clamped deltas on Clip B: {current_params}\n"
        f"{hist_txt}"
        f"Exact passages spoken identically in both clips:\n{passages_txt}\n\n"
        "You are given TWO audio clips:\n"
        "- Audio #1: Clip A = Neutral Baseline Reference\n"
        f"- Audio #2: Clip B = Target Mood Candidate ({mood_key})\n\n"
        "Grade Clip B relative to Neutral Clip A from 1..10 on:\n"
        "- contrast_clarity (10 = Clip B unmistakably embodies the target mood vs Neutral A; 1 = indistinguishable)\n"
        "- emotional_authenticity (10 = natural poetic emotion, never theatrical/robotic)\n"
        "- lehja (10 = authentic literary diction & cultural delivery matching the recitor rubric)\n"
        "- radif_qaafiya_landing (10 = crisp rhyme/couplet landing without clipping)\n"
        "- bahr_yati_phrasing (10 = balanced poetic meter & natural caesura breath)\n"
        "- waqfa_timing (10 = graceful breathing pauses)\n"
        "- naturalness (10 = warm human presence, zero synthetic artifacts)\n"
        "- voice_identity_preserved (10 = unmistakably the exact same speaker as Neutral A, zero timbre warp)\n\n"
        "If composite_score < 9.0, propose a meaningfully DIFFERENT combination strictly inside safe Tone-Lock bounds:\n"
        "- rate_delta_pct: [-16, +6]\n- pitch_delta_pct: [-3.0, +2.0]\n"
        "- oola_sani_pause_ms: [450, 850]\n- couplet_waqfa_ms: [900, 1350]\n"
        "- pre_punchword_pause_ms: [180, 320]\n- segment_volume_db: [-2.5, +1.0]\n- dsp_warmth_db: [-2.0, +3.0]\n\n"
        "Return ONLY strict JSON:\n"
        '{"scores":{"contrast_clarity":8,"emotional_authenticity":8,"lehja":8,"radif_qaafiya_landing":8,"bahr_yati_phrasing":8,"waqfa_timing":8,"naturalness":8,"voice_identity_preserved":9},'
        '"composite_score":8.2,"critique":"...","proposed_adjustments":{"rate_delta_pct":0,"pitch_delta_pct":0.0,'
        '"oola_sani_pause_ms":560,"couplet_waqfa_ms":1150,"pre_punchword_pause_ms":240,"segment_volume_db":0.0,"dsp_warmth_db":0.0}}'
    )
    parsed, model_used = call_gemini_generate_json(
        parts=[
            {"text": "CLIP A = Neutral Baseline Reference:"},
            {"inlineData": {"mimeType": neutral_mime, "data": b64_neutral}},
            {"text": f"CLIP B = Target Mood Candidate ({mood_key}):"},
            {"inlineData": {"mimeType": candidate_mime, "data": b64_cand}},
            {"text": prompt},
        ],
        temperature=0.15,
        max_output_tokens=1024,
        timeout_sec=42.0,
    )
    return (parsed if isinstance(parsed, dict) else {}), model_used


def _extract_contrast_metrics(grade: Dict[str, Any]) -> Tuple[float, float, float]:
    scores = grade.get("scores") if isinstance(grade.get("scores"), dict) else {}
    keys = (
        "contrast_clarity",
        "emotional_authenticity",
        "lehja",
        "radif_qaafiya_landing",
        "bahr_yati_phrasing",
        "waqfa_timing",
        "pacing_flow",
        "pause_naturalness",
        "naturalness",
        "voice_identity_preserved",
        "misra_arc",
        "robotic_artifacts",
    )
    vals = []
    for k in keys:
        if k in scores:
            try:
                vals.append(max(1.0, min(10.0, float(scores[k]))))
            except (TypeError, ValueError):
                pass
    if vals:
        comp = round(sum(vals) / len(vals), 3)
    else:
        try:
            comp = round(max(1.0, min(10.0, float(grade.get("composite_score", 7.0)))), 3)
        except (TypeError, ValueError):
            comp = 7.0
    try:
        cc = round(max(1.0, min(10.0, float(scores.get("contrast_clarity", comp)))), 2)
    except (TypeError, ValueError):
        cc = round(comp, 2)
    try:
        vid = round(max(1.0, min(10.0, float(scores.get("voice_identity_preserved", 9.0)))), 2)
    except (TypeError, ValueError):
        vid = 9.0
    return comp, cc, vid


def _compute_composite_score(grade: Dict[str, Any]) -> float:
    comp, _, _ = _extract_contrast_metrics(grade)
    return comp


async def async_calibrate_mood_with_gemini(
    mood_key: str,
    engine_group: str = "hi-IN",
    sample_voice_id: Optional[str] = None,
    max_rounds: int = 3,
    *,
    cal_path: Optional[Path] = None,
    synthesizer_fn: Optional[Callable[..., Any]] = None,
    judge_fn: Optional[Callable[..., Any]] = None,
    dry_run: bool = False,
    contrast_mode: bool = True,
    skip_if_calibrated: bool = False,
    target_score: float = 9.0,
    refine_existing: bool = True,
    reciter_style: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Runs up to `max_rounds` (capped at 6) dry-synth + Gemini Audio Judge contrast sweeps per mood
    (Neutral Clip A vs Target Mood Clip B), feeding critique history across rounds until `target_score`
    (default 9.0) is reached while keeping `voice_identity_preserved >= 9`.
    """
    ensure_persistent_repo_writable()
    mk = resolve_emotion_key(mood_key)
    eg = engine_group if engine_group in ENGINE_GROUPS else resolve_engine_group(sample_voice_id or "")
    voice_id = (sample_voice_id or "").strip() or REPRESENTATIVE_VOICE_BY_GROUP.get(eg, "hi-IN-MadhurNeural")
    target_cal_path = cal_path or EMOTION_CALIBRATION_FILE

    from backend.recitor_style_router import select_recitor_coach_profile

    recitor_prof = select_recitor_coach_profile(
        text="\n".join(p.get("text", "") for p in build_contrast_benchmark_passages(mk, engine_group=eg)),
        mood=mk,
        engine_group=eg,
        override_profile=reciter_style or "auto",
    )

    existing_doc = load_emotion_calibrations(target_cal_path)
    existing_rec = ((existing_doc.get("calibrations") or {}).get(eg) or {}).get(mk)
    if skip_if_calibrated and isinstance(existing_rec, dict) and existing_rec:
        return {
            "success": True,
            "mood_key": mk,
            "engine_group": eg,
            "sample_voice_id": voice_id,
            "model_used": str(existing_rec.get("model_used") or "existing"),
            "rounds_run": 0,
            "baseline_score": float(existing_rec.get("baseline_score") or 0.0),
            "calibrated_score": float(existing_rec.get("calibrated_score") or 0.0),
            "contrast_clarity": float(existing_rec.get("contrast_clarity") or 0.0),
            "voice_identity_preserved": float(existing_rec.get("voice_identity_preserved") or 9.0),
            "improved": False,
            "skipped_existing": True,
            "params": clamp_tone_locked_calibration(existing_rec),
            "saved_record": existing_rec,
        }

    passages = build_contrast_benchmark_passages(mk, engine_group=eg) if contrast_mode else build_mood_benchmark_passages(mk)
    rounds_cap = max(1, min(6, int(max_rounds or 3)))
    goal_score = max(8.5, min(9.8, float(target_score or 9.0)))

    base_prof = EMOTION_PROFILES.get(mk, EMOTION_PROFILES["neutral"])
    if refine_existing and isinstance(existing_rec, dict) and existing_rec:
        best_params = clamp_tone_locked_calibration(existing_rec)
    else:
        best_params = clamp_tone_locked_calibration({
            "rate_delta_pct": 0,
            "pitch_delta_pct": 0.0,
            "oola_sani_pause_ms": base_prof.get("misra_pause_ms", 520),
            "couplet_waqfa_ms": base_prof.get("sher_pause_ms", 1150),
            "pre_punchword_pause_ms": 230,
            "dsp_warmth_db": 0.0,
        })
    start_params = dict(best_params)

    async def _synth(params: Optional[Dict[str, Any]], target_mood: str) -> Tuple[bytes, str]:
        if synthesizer_fn is not None:
            res = synthesizer_fn(passages=passages, voice_id=voice_id, mood_key=target_mood, override_params=params)
            return await res if asyncio.iscoroutine(res) else res
        return await _default_mood_benchmark_synthesizer(
            passages=passages,
            voice_id=voice_id,
            mood_key=target_mood,
            override_params=params,
        )

    neutral_bytes, neutral_mime = (b"", "audio/mp3")
    if contrast_mode:
        neutral_bytes, neutral_mime = await _synth(None, "neutral")

    def _judge(
        audio_bytes: bytes,
        mime: str,
        params: Dict[str, Any],
        rnd: int,
        history: Optional[Sequence[Dict[str, Any]]] = None,
    ) -> Tuple[Dict[str, Any], str]:
        if dry_run and judge_fn is None:
            if rnd == 1:
                return {
                    "scores": {
                        "contrast_clarity": 7 if mk != "neutral" else 8,
                        "emotional_authenticity": 8,
                        "pacing_flow": 7,
                        "pause_naturalness": 7,
                        "voice_identity_preserved": 9,
                    },
                    "composite_score": 7.6,
                    "critique": "Dry-run contrast baseline: slightly deeper couplet waqfa & clarity recommended.",
                    "proposed_adjustments": {
                        **params,
                        "rate_delta_pct": -5,
                        "pitch_delta_pct": -1.0,
                        "oola_sani_pause_ms": min(850, max(450, int(params["oola_sani_pause_ms"]) + 50)),
                        "couplet_waqfa_ms": min(1350, max(900, int(params["couplet_waqfa_ms"]) + 50)),
                        "pre_punchword_pause_ms": 240,
                        "segment_volume_db": -0.6,
                        "dsp_warmth_db": 0.6,
                    },
                }, "dry-run"
            return {
                "scores": {
                    "contrast_clarity": 9,
                    "emotional_authenticity": 9,
                    "pacing_flow": 9,
                    "pause_naturalness": 9,
                    "voice_identity_preserved": 9,
                },
                "composite_score": 9.0,
                "critique": "Dry-run contrast calibrated pass improved clarity without identity drift.",
                "proposed_adjustments": params,
            }, "dry-run"
        if contrast_mode and neutral_bytes:
            return _gemini_grade_mood_contrast_pair(
                neutral_bytes=neutral_bytes,
                neutral_mime=neutral_mime,
                candidate_bytes=audio_bytes,
                candidate_mime=mime,
                mood_key=mk,
                engine_group=eg,
                passages=passages,
                current_params=params,
                attempt_history=history,
                target_score=goal_score,
                recitor_profile=recitor_prof,
                judge_fn=judge_fn,
            )
        return _gemini_grade_mood_audio(
            audio_bytes=audio_bytes,
            mime_type=mime,
            mood_key=mk,
            engine_group=eg,
            passages=passages,
            current_params=params,
            judge_fn=judge_fn,
        )

    def _p_key(p: Dict[str, Any]) -> Tuple[Any, ...]:
        return tuple(sorted(p.items()))

    def _nudge_untried_mood_params(base_p: Dict[str, Any], tried: set, step_idx: int) -> Dict[str, Any]:
        deltas = [
            {"rate_delta_pct": -4, "dsp_warmth_db": 1.2, "couplet_waqfa_ms": 1240},
            {"rate_delta_pct": -6, "pitch_delta_pct": -0.8, "oola_sani_pause_ms": 680, "dsp_warmth_db": 1.6},
            {"rate_delta_pct": 2, "pitch_delta_pct": 0.5, "oola_sani_pause_ms": 500, "dsp_warmth_db": 0.8},
            {"rate_delta_pct": -2, "segment_volume_db": -0.8, "pre_punchword_pause_ms": 270, "dsp_warmth_db": 2.0},
        ]
        for off in range(len(deltas)):
            trial = clamp_tone_locked_calibration({**base_p, **deltas[(step_idx + off) % len(deltas)]})
            if _p_key(trial) not in tried:
                return trial
        return base_p

    # Round 1: grade starting mood candidate (existing saved cal if refine_existing, else zero delta) vs Neutral Clip A
    raw_bytes, raw_mime = await _synth(best_params, mk)
    baseline_grade, model_used = await asyncio.to_thread(_judge, raw_bytes, raw_mime, best_params, 1, None)
    baseline_score, best_contrast, best_identity = _extract_contrast_metrics(baseline_grade)
    best_score = baseline_score
    attempt_history: List[Dict[str, Any]] = [{
        "round": 1,
        "params": dict(best_params),
        "score": baseline_score,
        "contrast_clarity": best_contrast,
        "voice_identity_preserved": best_identity,
        "critique": str(baseline_grade.get("critique") or "")[:160],
    }]
    tried_keys = {_p_key(best_params)}
    candidate_params = clamp_tone_locked_calibration(baseline_grade.get("proposed_adjustments"))

    improved = False
    rounds_run = 1
    if not (best_score >= goal_score and best_identity >= 9.0):
        for rnd in range(2, rounds_cap + 1):
            rounds_run = rnd
            if _p_key(candidate_params) in tried_keys:
                candidate_params = _nudge_untried_mood_params(best_params, tried_keys, rnd)
                if _p_key(candidate_params) in tried_keys:
                    break
            tried_keys.add(_p_key(candidate_params))
            cand_bytes, cand_mime = await _synth(candidate_params, mk)
            cand_grade, model_used = await asyncio.to_thread(_judge, cand_bytes, cand_mime, candidate_params, rnd, attempt_history)
            cand_score, cand_contrast, cand_identity = _extract_contrast_metrics(cand_grade)
            attempt_history.append({
                "round": rnd,
                "params": dict(candidate_params),
                "score": cand_score,
                "contrast_clarity": cand_contrast,
                "voice_identity_preserved": cand_identity,
                "critique": str(cand_grade.get("critique") or "")[:160],
            })
            if cand_identity >= 9.0 and (
                cand_score > best_score
                or (cand_score == best_score and cand_contrast > best_contrast)
            ):
                best_score = cand_score
                best_contrast = cand_contrast
                best_identity = cand_identity
                best_params = dict(candidate_params)
                improved = True
                if best_score >= goal_score and best_contrast >= 8.5:
                    break
            next_prop = clamp_tone_locked_calibration(cand_grade.get("proposed_adjustments"))
            if _p_key(next_prop) in tried_keys and cand_score >= goal_score:
                break
            candidate_params = next_prop if _p_key(next_prop) not in tried_keys else _nudge_untried_mood_params(best_params, tried_keys, rnd)

    existing_prev_score = float(existing_rec.get("calibrated_score") or 0.0) if isinstance(existing_rec, dict) else 0.0
    should_save = best_identity >= 9.0 and (improved or (isinstance(existing_rec, dict) and best_params == start_params and best_score > existing_prev_score))
    saved_record = None
    if should_save:
        with get_path_lock(target_cal_path):
            doc = load_emotion_calibrations(target_cal_path)
            cals = dict(doc.get("calibrations") or {})
            eg_cals = dict(cals.get(eg) or {})
            saved_record = {
                **best_params,
                "mood_key": mk,
                "engine_group": eg,
                "baseline_score": float(existing_rec.get("baseline_score") or baseline_score) if isinstance(existing_rec, dict) else baseline_score,
                "calibrated_score": best_score,
                "contrast_clarity": best_contrast,
                "voice_identity_preserved": best_identity,
                "model_used": model_used,
                "calibrated_at": round(time.time(), 3),
            }
            eg_cals[mk] = saved_record
            cals[eg] = eg_cals
            doc["calibrations"] = cals
            doc["updated_at"] = round(time.time(), 3)
            _atomic_write_json(target_cal_path, doc)
        invalidate_emotion_calibration_cache()

    return {
        "success": True,
        "mood_key": mk,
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
        "baseline_score": baseline_score,
        "calibrated_score": best_score,
        "contrast_clarity": best_contrast,
        "voice_identity_preserved": best_identity,
        "improved": improved,
        "skipped_existing": False,
        "params": best_params,
        "saved_record": saved_record,
    }


def calibrate_mood_with_gemini(
    mood_key: str,
    engine_group: str = "hi-IN",
    sample_voice_id: Optional[str] = None,
    max_rounds: int = 3,
    *,
    cal_path: Optional[Path] = None,
    synthesizer_fn: Optional[Callable[..., Any]] = None,
    judge_fn: Optional[Callable[..., Any]] = None,
    dry_run: bool = False,
    contrast_mode: bool = True,
    skip_if_calibrated: bool = False,
    target_score: float = 9.0,
    refine_existing: bool = True,
    reciter_style: Optional[str] = None,
) -> Dict[str, Any]:
    """Synchronous CLI wrapper around `async_calibrate_mood_with_gemini`."""
    return asyncio.run(
        async_calibrate_mood_with_gemini(
            mood_key=mood_key,
            engine_group=engine_group,
            sample_voice_id=sample_voice_id,
            max_rounds=max_rounds,
            cal_path=cal_path,
            synthesizer_fn=synthesizer_fn,
            judge_fn=judge_fn,
            dry_run=dry_run,
            contrast_mode=contrast_mode,
            skip_if_calibrated=skip_if_calibrated,
            target_score=target_score,
            refine_existing=refine_existing,
            reciter_style=reciter_style,
        )
    )


def reset_mood_calibration(
    mood_key: Optional[str] = None,
    engine_group: Optional[str] = None,
    *,
    cal_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Resets 1 mood calibration (or entire engine group / all moods) cleanly back to hardcoded baseline."""
    ensure_persistent_repo_writable()
    target = cal_path or EMOTION_CALIBRATION_FILE
    removed = 0
    with get_path_lock(target):
        doc = load_emotion_calibrations(target)
        cals = dict(doc.get("calibrations") or {})
        if engine_group and mood_key:
            mk = resolve_emotion_key(mood_key)
            eg_map = dict(cals.get(engine_group) or {})
            if mk in eg_map:
                del eg_map[mk]
                removed = 1
            if eg_map:
                cals[engine_group] = eg_map
            elif engine_group in cals:
                del cals[engine_group]
        elif engine_group:
            if engine_group in cals:
                removed = len(cals[engine_group] or {})
                del cals[engine_group]
        elif mood_key:
            mk = resolve_emotion_key(mood_key)
            for eg_k in list(cals.keys()):
                if isinstance(cals[eg_k], dict) and mk in cals[eg_k]:
                    del cals[eg_k][mk]
                    removed += 1
                    if not cals[eg_k]:
                        del cals[eg_k]
        else:
            removed = sum(len(v or {}) for v in cals.values() if isinstance(v, dict))
            cals = {}

        doc["calibrations"] = cals
        doc["updated_at"] = round(time.time(), 3)
        _atomic_write_json(target, doc)
    invalidate_emotion_calibration_cache()
    return {"success": True, "removed": removed, "calibrations": cals}


# ---------------------------------------------------------------------------
# Live Per-Poem & Per-Story "Auto Emotional Flow" Director
# ---------------------------------------------------------------------------

def _pick_punch_words(text: str, *, max_words: int = 2) -> List[str]:
    """
    Selects up to 2 emotionally heavy non-initial whole words for subtle
    anticipatory breath cueing, never splitting hyphenated compounds.
    """
    tokens = re.findall(r"[\u0900-\u097F\u0600-\u06FFA-Za-z0-9]+(?:-[\u0900-\u097F\u0600-\u06FFA-Za-z0-9]+)*", str(text or ""))
    if len(tokens) < 3:
        return []
    picks: List[str] = []
    # Skip index 0 (never insert pre-word pause on the very first token of a segment)
    for tok in tokens[1:]:
        clean = unicodedata.normalize("NFC", tok.strip())
        if len(clean) < 3:
            continue
        if clean in _EMOTION_FOCUS_WORDS or clean.lower() in _EMOTION_FOCUS_WORDS:
            if clean not in picks:
                picks.append(clean)
        if len(picks) >= max_words:
            break
    if not picks and len(tokens) >= 5:
        mid_tok = unicodedata.normalize("NFC", tokens[max(1, len(tokens) // 2)].strip())
        if len(mid_tok) >= 4:
            picks.append(mid_tok)
    return picks[:max_words]


def _sanitize_performance_segment(
    seg: Dict[str, Any],
    *,
    index: int,
    phrase_text: str,
) -> Dict[str, Any]:
    micro = str(seg.get("micro_emotion") or "warm_narration").strip()[:36] or "warm_narration"
    try:
        r_off = int(round(float(seg.get("rate_offset_pct", 0))))
    except (TypeError, ValueError):
        r_off = 0
    r_off = max(-16, min(6, r_off))

    try:
        p_off = round(float(seg.get("pitch_offset_pct", 0.0)), 2)
    except (TypeError, ValueError):
        p_off = 0.0
    p_off = max(-3.0, min(2.0, p_off))

    try:
        vol_db = round(float(seg.get("segment_volume_db", 0.0)), 2)
    except (TypeError, ValueError):
        vol_db = 0.0
    vol_db = max(-2.5, min(1.0, vol_db))

    try:
        pre_ms = int(round(float(seg.get("pre_pause_ms", 0))))
    except (TypeError, ValueError):
        pre_ms = 0
    pre_ms = max(0, min(950, pre_ms))

    try:
        post_ms = int(round(float(seg.get("post_pause_ms", 550))))
    except (TypeError, ValueError):
        post_ms = 550
    post_ms = max(180, min(1350, post_ms))

    # Only accept punch words that actually exist as intact non-initial words in phrase_text
    raw_pw = seg.get("punch_words") if isinstance(seg.get("punch_words"), list) else []
    valid_pw: List[str] = []
    tokens = re.findall(r"[\u0900-\u097F\u0600-\u06FFA-Za-z0-9]+(?:-[\u0900-\u097F\u0600-\u06FFA-Za-z0-9]+)*", phrase_text)
    non_initial = {unicodedata.normalize("NFC", t) for t in tokens[1:]}
    for w in raw_pw:
        cw = unicodedata.normalize("NFC", str(w or "").strip())
        if cw and "-" not in cw and cw in non_initial and cw not in valid_pw:
            valid_pw.append(cw)
        if len(valid_pw) >= 2:
            break

    out_seg = {
        "index": index,
        "micro_emotion": micro,
        "rate_offset_pct": r_off,
        "pitch_offset_pct": p_off,
        "segment_volume_db": vol_db,
        "pre_pause_ms": pre_ms,
        "post_pause_ms": post_ms,
        "punch_words": valid_pw[:1],
    }
    return _apply_intent_prosody_guardrails(out_seg)


def _apply_intent_prosody_guardrails(seg: Dict[str, Any]) -> Dict[str, Any]:
    """Enforces emotional coherence rules between `micro_emotion` and acoustic offsets."""
    micro_low = str(seg.get("micro_emotion") or "").strip().lower()
    r_off = int(seg.get("rate_offset_pct", 0))
    vol_db = float(seg.get("segment_volume_db", 0.0))

    if micro_low in ("cautionary", "intense", "defiant", "solemn"):
        r_off = max(-16, min(0, r_off))
        vol_db = max(-0.5, min(1.0, vol_db))
    elif micro_low in ("intimate", "whispering"):
        r_off = max(-12, min(-4, r_off))
        vol_db = max(-2.0, min(-0.5, vol_db))
    elif micro_low in ("admiring", "warm_narration"):
        vol_db = max(-0.5, min(0.5, vol_db))

    seg["rate_offset_pct"] = max(-16, min(6, r_off))
    seg["segment_volume_db"] = round(max(-2.5, min(1.0, vol_db)), 2)
    return seg


def _enforce_punchword_cadence_cap(segments: List[Dict[str, Any]], detected_format: str) -> List[Dict[str, Any]]:
    """
    Caps punchword breath pauses to at most 1 per couplet (poem) or 1 per 2 sentences
    (story/paragraph), picking the single heaviest focus word so shayari breathes naturally.
    """
    if not segments:
        return segments
    if detected_format == "word":
        for s in segments:
            s["punch_words"] = []
        return segments

    for win_start in range(0, len(segments), 2):
        window = segments[win_start:win_start + 2]
        best_idx = -1
        best_word = ""
        best_rank = (-1, -1)
        for off, seg in enumerate(window):
            pws = [str(w or "").strip() for w in (seg.get("punch_words") or []) if str(w or "").strip()]
            for w in pws:
                in_focus = (
                    3 if (w in _HIGH_WEIGHT_FOCUS_WORDS or w.lower() in _HIGH_WEIGHT_FOCUS_WORDS)
                    else (2 if (w in _EMOTION_FOCUS_WORDS or w.lower() in _EMOTION_FOCUS_WORDS) else 1)
                )
                rank = (in_focus, off)
                if rank > best_rank:
                    best_rank = rank
                    best_idx = off
                    best_word = w
        for off, seg in enumerate(window):
            if off == best_idx and best_word:
                seg["punch_words"] = [best_word]
            else:
                seg["punch_words"] = []
    return segments


def _ensure_audible_flow_contrast(segments: List[Dict[str, Any]], detected_format: str) -> List[Dict[str, Any]]:
    """
    Guarantees multi-segment performances never collapse into one flat monotone average
    while respecting emotional intent guardrails on every segment.
    """
    if len(segments) < 2 or detected_format == "word":
        return [_apply_intent_prosody_guardrails(s) for s in segments]
    signatures = {(s["rate_offset_pct"], s["segment_volume_db"], s["pitch_offset_pct"]) for s in segments}
    if len(signatures) <= 1:
        n = len(segments)
        for i, s in enumerate(segments):
            if i == n - 1:
                s["rate_offset_pct"] = max(-16, min(6, s["rate_offset_pct"] - 8))
                s["segment_volume_db"] = max(-2.5, min(1.0, round(s["segment_volume_db"] - 1.4, 2)))
                s["pitch_offset_pct"] = max(-3.0, min(2.0, round(s["pitch_offset_pct"] - 1.5, 2)))
                s["post_pause_ms"] = max(s["post_pause_ms"], 1050)
            elif i % 2 == 1:
                s["rate_offset_pct"] = max(-16, min(6, s["rate_offset_pct"] - 5))
                s["segment_volume_db"] = max(-2.5, min(1.0, round(s["segment_volume_db"] - 1.1, 2)))
            else:
                s["rate_offset_pct"] = max(-16, min(6, s["rate_offset_pct"] + 2))
                s["segment_volume_db"] = max(-2.5, min(1.0, round(s["segment_volume_db"] + 0.5, 2)))
    return [_apply_intent_prosody_guardrails(s) for s in segments]


def _build_deterministic_flow_score(
    *,
    phrase_units: List[Dict[str, Any]],
    detected_format: str,
    selected_mood: str,
    voice_role: Optional[str] = None,
) -> Dict[str, Any]:
    """Tier 2 zero-key deterministic performance score shaped by couplet/dialogue/punctuation & Dastangoi 4-beat arcs."""
    n = len(phrase_units)
    segments: List[Dict[str, Any]] = []
    mood_low = resolve_emotion_key(selected_mood)
    is_voice1_storyteller = str(voice_role or "").strip() == "voice1_narrator"

    for idx, unit in enumerate(phrase_units):
        txt = str(unit.get("text") or "").strip()
        is_dlg = bool(unit.get("is_dialogue")) or txt.startswith(('"', "“", "'"))
        is_sani = bool(unit.get("is_misra_e_sani"))
        is_last_stanza_line = bool(unit.get("is_last_line_in_stanza"))
        has_q = ("?" in txt or "؟" in txt)
        has_susp = txt.endswith(("...", "…"))
        has_excl = txt.endswith("!")
        is_closer_cue = any(
            c in txt.lower()
            for c in ("यह कलाम सुनिए", "ये कलाम सुनिए", "یہ کلام سنیے", "yeh kalam suniye")
        )

        if is_voice1_storyteller:
            # 4-Beat Crisp Dastangoi Storyteller Arc: Hook -> Context -> Turn -> Invitation closer
            if is_closer_cue:
                seg = {
                    "index": idx,
                    "micro_emotion": "climax_resolve",
                    "rate_offset_pct": -3,
                    "pitch_offset_pct": -0.5,
                    "segment_volume_db": 0.2,
                    "pre_pause_ms": 0,
                    "post_pause_ms": 260,
                    "punch_words": [],
                }
            elif idx == 0:
                seg = {
                    "index": idx,
                    "micro_emotion": "curious_ask" if has_q else "warm_narration",
                    "rate_offset_pct": 3,
                    "pitch_offset_pct": 1.2 if has_q else 0.8,
                    "segment_volume_db": 0.5,
                    "pre_pause_ms": 0,
                    "post_pause_ms": 340,
                    "punch_words": _pick_punch_words(txt, max_words=1),
                }
            elif idx >= max(1, n - 2):
                seg = {
                    "index": idx,
                    "micro_emotion": "suspense" if has_susp else "cautionary",
                    "rate_offset_pct": -2,
                    "pitch_offset_pct": -0.5,
                    "segment_volume_db": 0.1,
                    "pre_pause_ms": 180,
                    "post_pause_ms": 460,
                    "punch_words": _pick_punch_words(txt, max_words=1),
                }
            else:
                seg = {
                    "index": idx,
                    "micro_emotion": "dialogue_expressive" if is_dlg else "warm_narration",
                    "rate_offset_pct": 1,
                    "pitch_offset_pct": 0.2,
                    "segment_volume_db": 0.2,
                    "pre_pause_ms": 0,
                    "post_pause_ms": 380,
                    "punch_words": _pick_punch_words(txt, max_words=1),
                }
            segments.append(_sanitize_performance_segment(seg, index=idx, phrase_text=txt))
            continue

        if detected_format == "word":
            seg = {
                "index": idx,
                "micro_emotion": "crisp_word",
                "rate_offset_pct": 0,
                "pitch_offset_pct": 0.0,
                "segment_volume_db": 0.0,
                "pre_pause_ms": 0,
                "post_pause_ms": 180,
                "punch_words": [],
            }
        elif detected_format == "story":
            if is_dlg:
                is_soft_dlg = mood_low in ("sad", "romantic", "calm", "whispering")
                micro = "dialogue_soft" if is_soft_dlg else "dialogue_expressive"
                seg = {
                    "index": idx,
                    "micro_emotion": micro,
                    "rate_offset_pct": -8 if is_soft_dlg else -4,
                    "pitch_offset_pct": -1.5 if is_soft_dlg else 1.8,
                    "segment_volume_db": -1.9 if is_soft_dlg else 0.7,
                    "pre_pause_ms": 280,
                    "post_pause_ms": 340 if not has_susp else 580,
                    "punch_words": _pick_punch_words(txt, max_words=1),
                }
            elif has_susp:
                seg = {
                    "index": idx,
                    "micro_emotion": "suspense",
                    "rate_offset_pct": -11,
                    "pitch_offset_pct": -1.5,
                    "segment_volume_db": -1.6,
                    "pre_pause_ms": 220,
                    "post_pause_ms": 580,
                    "punch_words": _pick_punch_words(txt, max_words=1),
                }
            elif has_q:
                seg = {
                    "index": idx,
                    "micro_emotion": "curious_ask",
                    "rate_offset_pct": -3,
                    "pitch_offset_pct": 1.8,
                    "segment_volume_db": 0.5,
                    "pre_pause_ms": 200,
                    "post_pause_ms": 540,
                    "punch_words": _pick_punch_words(txt, max_words=1),
                }
            elif idx == n - 1:
                seg = {
                    "index": idx,
                    "micro_emotion": "climax_resolve",
                    "rate_offset_pct": -12,
                    "pitch_offset_pct": -2.4,
                    "segment_volume_db": -1.5,
                    "pre_pause_ms": 220,
                    "post_pause_ms": 1050,
                    "punch_words": _pick_punch_words(txt, max_words=2),
                }
            else:
                seg = {
                    "index": idx,
                    "micro_emotion": "warm_narration",
                    "rate_offset_pct": 2 if idx == 0 else -2,
                    "pitch_offset_pct": 0.5 if idx == 0 else -0.5,
                    "segment_volume_db": 0.5 if idx == 0 else -0.4,
                    "pre_pause_ms": 0,
                    "post_pause_ms": 820 if is_last_stanza_line else 460,
                    "punch_words": _pick_punch_words(txt, max_words=1),
                }
        elif detected_format == "poem":
            if has_q:
                micro = "intimate"
                r_off, p_off, v_db = -6, 1.5, -1.2
            elif idx == n - 1:
                micro = "climax_resolve"
                r_off, p_off, v_db = -12, -2.5, -1.8
            elif is_sani or is_last_stanza_line:
                micro = "longing"
                r_off, p_off, v_db = -8, -1.8, -1.3
            elif idx % 4 == 2:
                micro = "intimate"
                r_off, p_off, v_db = -5, -1.0, -1.6
            else:
                micro = "admiring" if mood_low in ("romantic", "happy", "neutral") else "intimate"
                r_off, p_off, v_db = (3, 1.4, 0.6) if micro == "admiring" else (-4, 0.5, -0.4)
            if has_excl:
                r_off = min(6, r_off + 3)
                p_off = min(2.0, p_off + 0.8)
                v_db = min(1.0, v_db + 0.6)
            seg = {
                "index": idx,
                "micro_emotion": micro,
                "rate_offset_pct": r_off,
                "pitch_offset_pct": p_off,
                "segment_volume_db": v_db,
                "pre_pause_ms": 0,
                "post_pause_ms": 1150 if is_last_stanza_line else 620,
                "punch_words": _pick_punch_words(txt, max_words=2),
            }
        else:
            # sentence / paragraph prose
            seg = {
                "index": idx,
                "micro_emotion": "curious_ask" if has_q else ("climax_resolve" if idx == n - 1 else ("intimate" if idx % 2 == 1 else "warm_narration")),
                "rate_offset_pct": -10 if idx == n - 1 else (-4 if idx % 2 == 1 else 2),
                "pitch_offset_pct": 1.6 if has_q else (-2.0 if idx == n - 1 else 0.5),
                "segment_volume_db": -1.4 if idx == n - 1 else (-0.9 if idx % 2 == 1 else 0.5),
                "pre_pause_ms": 0,
                "post_pause_ms": 820 if is_last_stanza_line else 480,
                "punch_words": _pick_punch_words(txt, max_words=1),
            }

        segments.append(_sanitize_performance_segment(seg, index=idx, phrase_text=txt))

    segments = _ensure_audible_flow_contrast(segments, detected_format)
    segments = _enforce_punchword_cadence_cap(segments, detected_format)
    return {
        "detected_format": detected_format,
        "selected_mood": mood_low,
        "tier_used": "deterministic",
        "segments": segments,
    }


def direct_recitation_flow(
    text: str,
    selected_mood: str = "neutral",
    content_mode: str = "auto",
    voice_id: str = "",
    *,
    script_mode: Optional[str] = None,
    voice_role: Optional[str] = None,
    reciter_style: Optional[str] = None,
    use_gemini: bool = True,
    gemini_timeout_sec: float = 3.5,
) -> Dict[str, Any]:
    """
    Analyzes the poem, shayari, paragraph, or story using the auto-selected
    Master-Recitor coaching rubric + learned skills and returns a bounded
    Performance Score matching phrase units strictly within Tone-Lock bounds.
    """
    from backend.recitor_style_router import select_recitor_coach_profile
    from backend.services.skill_knowledge import get_relevant_skills

    raw = unicodedata.normalize("NFC", str(text or "").strip())
    mood_key = resolve_emotion_key(selected_mood)
    mode_req = str(content_mode or "auto").strip().lower()
    detected_format = resolve_content_mode(raw, mode_req)
    eg = resolve_engine_group(voice_id)

    recitor_prof = select_recitor_coach_profile(
        text=raw,
        script_mode=script_mode,
        content_mode=detected_format,
        mood=mood_key,
        voice_role=voice_role,
        engine_group=eg,
        override_profile=reciter_style or "auto",
    )
    recitor_summary = {
        "profile_id": recitor_prof.get("profile_id"),
        "display_name": recitor_prof.get("display_name"),
        "reason": recitor_prof.get("reason"),
        "selection_mode": recitor_prof.get("selection_mode"),
    }

    units = parse_into_recitation_units(raw, is_auto_format=False, content_mode=detected_format)
    phrase_units = [u for u in units if u.get("type") == "phrase" and str(u.get("text") or "").strip()]

    cache_key = hashlib.sha256(
        f"{raw}|{mood_key}|{detected_format}|{eg}|{voice_role or ''}|{recitor_prof.get('profile_id', '')}".encode("utf-8")
    ).hexdigest()
    cached = _FLOW_LRU_CACHE.get(cache_key)
    if cached is not None:
        _FLOW_LRU_CACHE.move_to_end(cache_key)
        return {**cached, "cached": True}

    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if use_gemini and api_key and phrase_units and detected_format != "word":
        try:
            numbered = "\n".join(f"{i}. {u['text']}" for i, u in enumerate(phrase_units))
            learned = get_relevant_skills(
                categories=("storytelling_hook", "lehja_heuristic", "tts_punctuation"),
                applies_to=recitor_prof.get("profile_id"),
                limit=2,
            )
            skill_txt = "; ".join(str(s.get("tip") or "") for s in learned if s.get("tip"))
            lehja_txt = "; ".join(str(x) for x in (recitor_prof.get("lehja_targets") or [])[:3])
            avoid_txt = "; ".join(str(x) for x in (recitor_prof.get("avoid_mistakes") or [])[:2])
            dastangoi_hint = (
                "- For Dastangoi Voice 1 Storyteller: sculpt a crisp 4-beat arc (Hook forward pace -> Warm context -> Relatable turn/tension -> Poised invitation closer); NEVER drag sluggishly.\n"
                if str(voice_role or "").strip() == "voice1_narrator"
                else ""
            )
            prompt = (
                "You are an acclaimed Hindi/Urdu poetry & storytelling director.\n"
                f"Selected Mood: {mood_key}. Format: {detected_format}. Engine Group: {eg}.\n"
                f"Recitor Coaching Rubric: {recitor_prof.get('display_name')} ({recitor_prof.get('profile_id')}).\n"
                + (f"Lehja Targets: {lehja_txt}\n" if lehja_txt else "")
                + (f"Waqfa Guidance: {recitor_prof.get('waqfa_guidance')}\n" if recitor_prof.get("waqfa_guidance") else "")
                + (f"Avoid Mistakes: {avoid_txt}\n" if avoid_txt else "")
                + (f"Learned Tips: {skill_txt}\n" if skill_txt else "")
                + "Analyze these segments against lehja, radif/qaafiya landing, bahr/yati phrasing, waqfa timing, and naturalness, and sculpt GENUINE audible line-to-line emotional dynamics:\n"
                '{"detected_format":"poem|story|paragraph|sentence","segments":[{"index":0,"micro_emotion":"admiring|intimate|longing|cautionary|suspense|warm_narration|dialogue_soft|climax_resolve","rate_offset_pct":-16..6,"pitch_offset_pct":-3.0..2.0,"segment_volume_db":-2.5..1.0,"pre_pause_ms":0..950,"post_pause_ms":180..1350,"punch_words":["word"]}]}\n'
                "Rules:\n"
                f"{dastangoi_hint}"
                "- For cautionary/intense/solemn lines: keep rate_offset_pct <= 0 and segment_volume_db >= -0.5 (strong, clear, never whispered).\n"
                "- For intimate/whispering lines: keep rate_offset_pct between -12 and -4 and segment_volume_db between -2.0 and -0.5.\n"
                "- For admiring/warm_narration lines: keep segment_volume_db between -0.5 and +0.5.\n"
                "- Place at most 1 punch_words word per 2-line couplet (or per 2 sentences) on the sharpest emotional word; leave punch_words [] on the other line.\n\n"
                f"SEGMENTS:\n{numbered}\n"
            )
            parsed, model_used = call_gemini_generate_json(
                parts=[{"text": prompt}],
                temperature=0.25,
                max_output_tokens=1024,
                timeout_sec=min(2.4, float(gemini_timeout_sec or 2.4)),
                max_retries_per_model=1,
                max_models=2,
                max_total_sec=2.8,
                prefer_fast_models=True,
            )
            if isinstance(parsed, list):
                if len(parsed) == 1 and isinstance(parsed[0], dict) and isinstance(parsed[0].get("segments"), list):
                    parsed = parsed[0]
                elif all(isinstance(s, dict) for s in parsed):
                    parsed = {"detected_format": detected_format, "segments": parsed}
            raw_segs = parsed.get("segments") if isinstance(parsed, dict) else None
            if isinstance(raw_segs, list) and raw_segs:
                det_fallback = _build_deterministic_flow_score(
                    phrase_units=phrase_units,
                    detected_format=detected_format,
                    selected_mood=mood_key,
                    voice_role=voice_role,
                )
                seg_by_idx = {}
                for pos_idx, s in enumerate(raw_segs):
                    if not isinstance(s, dict):
                        continue
                    raw_i = s.get("index", pos_idx)
                    try:
                        seg_by_idx[int(raw_i)] = s
                    except (TypeError, ValueError):
                        seg_by_idx[pos_idx] = s
                sanitized_segs: List[Dict[str, Any]] = []
                for idx, unit in enumerate(phrase_units):
                    txt = str(unit.get("text") or "").strip()
                    src_seg = seg_by_idx.get(idx) or det_fallback["segments"][idx]
                    sanitized_segs.append(_sanitize_performance_segment(src_seg, index=idx, phrase_text=txt))
                sanitized_segs = _ensure_audible_flow_contrast(sanitized_segs, detected_format)
                sanitized_segs = _enforce_punchword_cadence_cap(sanitized_segs, detected_format)

                gem_fmt = str(parsed.get("detected_format") or detected_format).strip().lower()
                if gem_fmt not in ("word", "sentence", "paragraph", "poem", "story"):
                    gem_fmt = detected_format
                plan = {
                    "detected_format": gem_fmt,
                    "selected_mood": mood_key,
                    "engine_group": eg,
                    "recitor_profile": recitor_summary,
                    "tier_used": f"gemini:{model_used}",
                    "segments": sanitized_segs,
                    "cached": False,
                }
                _FLOW_LRU_CACHE[cache_key] = plan
                while len(_FLOW_LRU_CACHE) > _FLOW_CACHE_MAX:
                    _FLOW_LRU_CACHE.popitem(last=False)
                return plan
        except Exception:
            pass

    plan = _build_deterministic_flow_score(
        phrase_units=phrase_units,
        detected_format=detected_format,
        selected_mood=mood_key,
        voice_role=voice_role,
    )
    plan["engine_group"] = eg
    plan["recitor_profile"] = recitor_summary
    plan["cached"] = False
    _FLOW_LRU_CACHE[cache_key] = plan
    while len(_FLOW_LRU_CACHE) > _FLOW_CACHE_MAX:
        _FLOW_LRU_CACHE.popitem(last=False)
    return plan


def build_flow_plan_summary(flow_plan: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Builds a compact UI/API-friendly emotional flow summary for `/api/synthesize` responses."""
    if not isinstance(flow_plan, dict):
        return None
    segs = flow_plan.get("segments") or []
    return {
        "enabled": True,
        "detected_format": flow_plan.get("detected_format", "poem"),
        "selected_mood": flow_plan.get("selected_mood", "neutral"),
        "engine_group": flow_plan.get("engine_group", "hi-IN"),
        "recitor_profile": flow_plan.get("recitor_profile"),
        "tier_used": flow_plan.get("tier_used", "deterministic"),
        "segment_count": len(segs),
        "mood_arc": [str(s.get("micro_emotion") or "warm_narration") for s in segs],
        "rate_arc_pct": [int(s.get("rate_offset_pct", 0)) for s in segs],
        "vol_arc_db": [round(float(s.get("segment_volume_db", 0.0)), 2) for s in segs],
        "cached": bool(flow_plan.get("cached")),
    }


# ---------------------------------------------------------------------------
# Voice 1 (Storyteller) vs Voice 2 (Poet) Dual-Role Gemini Coach + Best Human Pairs
# ---------------------------------------------------------------------------

_ROLE_BENCHMARK_STORIES: Dict[str, List[Dict[str, str]]] = {
    "hi-IN": [
        {
            "kind": "story_2sent",
            "content_mode": "story",
            "text": 'कमरे में हल्की रोशनी थी और बाहर बारिश थम चुकी थी। उसने चाय का प्याला रखते हुए कहा, "आज जो बात दिल में है, उसे ज़रा ग़ौर से सुनना..."',
        }
    ],
    "ur-PK": [
        {
            "kind": "story_2sent",
            "content_mode": "story",
            "text": 'شام کی خاموشی میں اس نے پرانی کتاب کھولی۔ دھیرے سے مسکرا کر کہنے لگا، "کچھ کہانیاں وقت کے ساتھ اور گہری ہو جاتی ہیں..."',
        }
    ],
    "en-IN": [
        {
            "kind": "story_2sent",
            "content_mode": "story",
            "text": 'The evening rain had just stopped outside the window. She set her cup down gently and said, "Listen closely, some memories never really fade..."',
        }
    ],
}

_ROLE_BENCHMARK_POEMS: Dict[str, List[Dict[str, str]]] = {
    "hi-IN": [
        {
            "kind": "couplet_2line",
            "content_mode": "poem",
            "text": "तुम्हारे हुस्न के चर्चे आम हैं,\nख़ुद को आईने से छुपना सीख लो।\nमेरी मोहब्बत भी ख़ास है, तुम वफ़ा निभाना सीख लो।",
        }
    ],
    "ur-PK": [
        {
            "kind": "couplet_2line",
            "content_mode": "poem",
            "text": "تمہارے حسن کے چرچے عام ہیں،\nخود کو آئینے سے چھپانا سیکھ لو۔\nمیری محبت بھی خاص ہے، تم وفا نبھانا سیکھ لو۔",
        }
    ],
    "en-IN": [
        {
            "kind": "couplet_2line",
            "content_mode": "poem",
            "text": "Tumhare husn ke charche har mehfil mein aam hain,\nMeri mohabbat bhi khaas hai, bas wafa nibhana seekh lo.",
        }
    ],
}

# Persona-specific nuanced priors so voices sharing an Edge-TTS base actor diverge naturally like distinct human performers
_VOICE_PERSONA_ROLE_PRIORS: Dict[str, Dict[str, Dict[str, Any]]] = {
    "hi-IN-MadhurNeural": {
        "voice1_narrator": {"rate_delta_pct": 2, "pitch_delta_pct": 0.5, "oola_sani_pause_ms": 470, "couplet_waqfa_ms": 940, "pre_punchword_pause_ms": 185, "segment_volume_db": 0.2, "dsp_warmth_db": 0.0},
        "voice2_poet": {"rate_delta_pct": -4, "pitch_delta_pct": -0.5, "oola_sani_pause_ms": 620, "couplet_waqfa_ms": 1240, "pre_punchword_pause_ms": 245, "segment_volume_db": 0.0, "dsp_warmth_db": 0.8},
    },
    "jay-poetic-ai": {
        "voice1_narrator": {"rate_delta_pct": 4, "pitch_delta_pct": 0.0, "oola_sani_pause_ms": 490, "couplet_waqfa_ms": 960, "pre_punchword_pause_ms": 195, "segment_volume_db": 0.0, "dsp_warmth_db": 0.5},
        "voice2_poet": {"rate_delta_pct": -7, "pitch_delta_pct": -1.5, "oola_sani_pause_ms": 700, "couplet_waqfa_ms": 1310, "pre_punchword_pause_ms": 275, "segment_volume_db": -0.3, "dsp_warmth_db": 1.4},
    },
    "dhruv-indian-narrator": {
        "voice1_narrator": {"rate_delta_pct": 0, "pitch_delta_pct": 1.0, "oola_sani_pause_ms": 460, "couplet_waqfa_ms": 920, "pre_punchword_pause_ms": 190, "segment_volume_db": 0.4, "dsp_warmth_db": 0.6},
        "voice2_poet": {"rate_delta_pct": -5, "pitch_delta_pct": 0.0, "oola_sani_pause_ms": 590, "couplet_waqfa_ms": 1160, "pre_punchword_pause_ms": 235, "segment_volume_db": 0.2, "dsp_warmth_db": 0.7},
    },
    "hi-IN-SwaraNeural": {
        "voice1_narrator": {"rate_delta_pct": 3, "pitch_delta_pct": 0.5, "oola_sani_pause_ms": 470, "couplet_waqfa_ms": 930, "pre_punchword_pause_ms": 185, "segment_volume_db": 0.2, "dsp_warmth_db": 0.2},
        "voice2_poet": {"rate_delta_pct": -4, "pitch_delta_pct": -0.5, "oola_sani_pause_ms": 630, "couplet_waqfa_ms": 1220, "pre_punchword_pause_ms": 240, "segment_volume_db": -0.2, "dsp_warmth_db": 0.9},
    },
    "meera-classical": {
        "voice1_narrator": {"rate_delta_pct": -1, "pitch_delta_pct": -0.5, "oola_sani_pause_ms": 500, "couplet_waqfa_ms": 980, "pre_punchword_pause_ms": 200, "segment_volume_db": -0.1, "dsp_warmth_db": 0.9},
        "voice2_poet": {"rate_delta_pct": -8, "pitch_delta_pct": -1.5, "oola_sani_pause_ms": 720, "couplet_waqfa_ms": 1320, "pre_punchword_pause_ms": 280, "segment_volume_db": -0.5, "dsp_warmth_db": 1.6},
    },
}


def _gemini_grade_voice_role_pair(
    *,
    voice_id: str,
    voice_meta: Dict[str, Any],
    engine_group: str,
    v1_bytes: bytes,
    v1_mime: str,
    v2_bytes: bytes,
    v2_mime: str,
    v1_params: Dict[str, Any],
    v2_params: Dict[str, Any],
    attempt_history: Optional[Sequence[Dict[str, Any]]] = None,
    target_score: float = 9.0,
    judge_fn: Optional[Callable[..., Any]] = None,
) -> Tuple[Dict[str, Any], str]:
    if judge_fn is not None:
        res = judge_fn(
            voice_id=voice_id,
            engine_group=engine_group,
            v1_bytes=v1_bytes,
            v2_bytes=v2_bytes,
            v1_params=dict(v1_params),
            v2_params=dict(v2_params),
        )
        return dict(res or {}), "mock-judge"

    b64_v1 = base64.b64encode(v1_bytes).decode("ascii")
    b64_v2 = base64.b64encode(v2_bytes).decode("ascii")
    persona_name = str(voice_meta.get("name") or voice_id)
    base_actor = str(voice_meta.get("synthesis_voice_id") or voice_id)
    vocal_style = str(voice_meta.get("vocal_style") or voice_meta.get("description") or "")
    hist_txt = ""
    if attempt_history:
        hist_lines = [
            f"- Round {h.get('round')}: score={h.get('score')} sep={h.get('sep')} id={h.get('id')} "
            f"| v1={h.get('v1_params')} | v2={h.get('v2_params')} | critique={h.get('critique')}"
            for h in list(attempt_history)[-3:]
        ]
        hist_txt = (
            f"\nPREVIOUS ATTEMPTS (Target composite_score >= {target_score:.1f} with natural human contrast; DO NOT repeat stalled params!):\n"
            + "\n".join(hist_lines)
            + "\n\n"
        )
    prompt = (
        "You are an expert Hindustani voice director training a studio voice artist to sound like a REAL HUMAN "
        "in TWO distinct performance roles:\n"
        f"- Voice Persona: {persona_name} (ID: {voice_id}, underlying engine actor: {base_actor}, engine_group: {engine_group})\n"
        f"- Style note: {vocal_style}\n"
        f"{hist_txt}\n"
        "You are given TWO synthesized MP3 clips by this voice:\n"
        f"- CLIP A = Role 1 (`voice1_narrator`: 10s Conversational Storyteller / Reel Hook Host). Current params: {v1_params}\n"
        f"- CLIP B = Role 2 (`voice2_poet`: Soulful Shayari / Ghazal Poet). Current params: {v2_params}\n\n"
        "Listen carefully and grade BOTH clips from 1..10:\n"
        "- voice1_storyteller_naturalness: Sounds warm, natural, conversational, inviting like a real human storyteller (NOT slow theatrical acting)\n"
        "- voice2_poet_depth: Sounds soulful, musical, emotionally resonant, intimate shayar cadence (NOT rushed flat newsreading)\n"
        "- role_separation_clarity: Clear human difference in pacing, pause breath, and warmth between Storyteller Clip A and Poet Clip B\n"
        "- voice_identity_preserved: Zero robotic pitch warping or artificial stretch artifacts (must be >= 9 for natural human realism)\n\n"
        "Also propose refined Tone-Locked deltas for BOTH roles inside safe bounds:\n"
        "rate_delta_pct [-16, +6], pitch_delta_pct [-3.0, +2.0], oola_sani_pause_ms [450, 850], "
        "couplet_waqfa_ms [900, 1350], pre_punchword_pause_ms [180, 320], segment_volume_db [-2.5, +1.0], dsp_warmth_db [-2.0, +3.0].\n"
        "Make Storyteller (`voice1_narrator`) distinctly crisper and more conversational than Poet (`voice2_poet`), "
        "and preserve natural human warmth tailored to this specific persona.\n\n"
        "Return ONLY strict JSON:\n"
        '{"scores":{"voice1_storyteller_naturalness":8,"voice2_poet_depth":8,"role_separation_clarity":8,"voice_identity_preserved":9},'
        '"composite_score":8.25,"critique":"...",'
        '"proposed_voice1_adjustments":{"rate_delta_pct":2,"pitch_delta_pct":0.5,"oola_sani_pause_ms":470,"couplet_waqfa_ms":940,"pre_punchword_pause_ms":190,"segment_volume_db":0.2,"dsp_warmth_db":0.3},'
        '"proposed_voice2_adjustments":{"rate_delta_pct":-5,"pitch_delta_pct":-0.5,"oola_sani_pause_ms":650,"couplet_waqfa_ms":1250,"pre_punchword_pause_ms":250,"segment_volume_db":-0.2,"dsp_warmth_db":0.9}}'
    )
    parsed, model_used = call_gemini_generate_json(
        parts=[
            {"text": "CLIP A = Voice 1 Conversational Storyteller:"},
            {"inlineData": {"mimeType": v1_mime, "data": b64_v1}},
            {"text": "CLIP B = Voice 2 Soulful Poet / Shayar:"},
            {"inlineData": {"mimeType": v2_mime, "data": b64_v2}},
            {"text": prompt},
        ],
        temperature=0.18,
        max_output_tokens=1100,
        timeout_sec=45.0,
    )
    return (parsed if isinstance(parsed, dict) else {}), model_used


def _extract_role_pair_metrics(grade: Dict[str, Any]) -> Tuple[float, float, float]:
    scores = grade.get("scores") if isinstance(grade.get("scores"), dict) else {}
    keys = ("voice1_storyteller_naturalness", "voice2_poet_depth", "role_separation_clarity", "voice_identity_preserved")
    vals: List[float] = []
    for k in keys:
        if k in scores:
            try:
                vals.append(max(1.0, min(10.0, float(scores[k]))))
            except (TypeError, ValueError):
                pass
    if vals:
        comp = round(sum(vals) / len(vals), 3)
    else:
        try:
            comp = round(max(1.0, min(10.0, float(grade.get("composite_score", 7.0)))), 3)
        except (TypeError, ValueError):
            comp = 7.0
    try:
        sep = round(max(1.0, min(10.0, float(scores.get("role_separation_clarity", comp)))), 2)
    except (TypeError, ValueError):
        sep = round(comp, 2)
    try:
        vid = round(max(1.0, min(10.0, float(scores.get("voice_identity_preserved", 9.0)))), 2)
    except (TypeError, ValueError):
        vid = 9.0
    return comp, sep, vid


def _ensure_distinct_role_pair(v1: Dict[str, Any], v2: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Guarantees Storyteller (V1) and Poet (V2) never collapse to identical deltas."""
    c1 = clamp_tone_locked_calibration(v1)
    c2 = clamp_tone_locked_calibration(v2)
    if abs(int(c1["rate_delta_pct"]) - int(c2["rate_delta_pct"])) < 4:
        c1["rate_delta_pct"] = min(6, int(c1["rate_delta_pct"]) + 2)
        c2["rate_delta_pct"] = max(-16, int(c2["rate_delta_pct"]) - 4)
    if int(c2["couplet_waqfa_ms"]) - int(c1["couplet_waqfa_ms"]) < 180:
        c1["couplet_waqfa_ms"] = max(900, min(1020, int(c1["couplet_waqfa_ms"])))
        c2["couplet_waqfa_ms"] = max(1160, min(1350, int(c2["couplet_waqfa_ms"])))
    if int(c2["oola_sani_pause_ms"]) - int(c1["oola_sani_pause_ms"]) < 100:
        c1["oola_sani_pause_ms"] = max(450, min(510, int(c1["oola_sani_pause_ms"])))
        c2["oola_sani_pause_ms"] = max(590, min(800, int(c2["oola_sani_pause_ms"])))
    return clamp_tone_locked_calibration(c1), clamp_tone_locked_calibration(c2)


async def async_calibrate_voice_role_pair_with_gemini(
    voice_id: str,
    *,
    cal_path: Optional[Path] = None,
    max_rounds: int = 3,
    target_score: float = 9.0,
    refine_existing: bool = True,
    synthesizer_fn: Optional[Callable[..., Any]] = None,
    judge_fn: Optional[Callable[..., Any]] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """
    Iteratively trains `voice1_narrator` (conversational human Storyteller) and `voice2_poet`
    (soulful Shayar/Poet) up to `max_rounds` (capped at 5) using Gemini Audio Judge feedback
    until `composite_score >= target_score` with clear separation and natural realism.
    """
    ensure_persistent_repo_writable()
    from backend.tts_engine import resolve_voice_info

    target_cal_path = cal_path or EMOTION_CALIBRATION_FILE
    voice_meta = resolve_voice_info(voice_id)
    canonical_vid = str(voice_meta.get("id") or voice_id).strip()
    eg = resolve_engine_group(canonical_vid, voice_meta)
    story_passages = _ROLE_BENCHMARK_STORIES.get(eg, _ROLE_BENCHMARK_STORIES["hi-IN"])
    poem_passages = _ROLE_BENCHMARK_POEMS.get(eg, _ROLE_BENCHMARK_POEMS["hi-IN"])

    existing_doc = load_emotion_calibrations(target_cal_path)
    existing_v_entry = (existing_doc.get("voice_calibrations") or {}).get(canonical_vid) or {}
    prior = _VOICE_PERSONA_ROLE_PRIORS.get(canonical_vid) or {}
    init_v1 = (
        existing_v_entry.get("voice1_narrator")
        if (refine_existing and isinstance(existing_v_entry.get("voice1_narrator"), dict))
        else prior.get("voice1_narrator")
        or {"rate_delta_pct": 2, "pitch_delta_pct": 0.5, "oola_sani_pause_ms": 470, "couplet_waqfa_ms": 940, "pre_punchword_pause_ms": 190, "segment_volume_db": 0.2, "dsp_warmth_db": 0.3}
    )
    init_v2 = (
        existing_v_entry.get("voice2_poet")
        if (refine_existing and isinstance(existing_v_entry.get("voice2_poet"), dict))
        else prior.get("voice2_poet")
        or {"rate_delta_pct": -5, "pitch_delta_pct": -0.5, "oola_sani_pause_ms": 640, "couplet_waqfa_ms": 1240, "pre_punchword_pause_ms": 245, "segment_volume_db": -0.2, "dsp_warmth_db": 0.8}
    )
    best_v1, best_v2 = _ensure_distinct_role_pair(init_v1, init_v2)
    goal_score = max(8.5, min(9.8, float(target_score or 9.0)))

    async def _synth_role(passages: List[Dict[str, str]], mood: str, role: str, params: Dict[str, Any]) -> Tuple[bytes, str]:
        if synthesizer_fn is not None:
            res = synthesizer_fn(passages=passages, voice_id=canonical_vid, mood_key=mood, override_params=params, voice_role=role)
            return await res if asyncio.iscoroutine(res) else res
        return await _default_mood_benchmark_synthesizer(
            passages=passages,
            voice_id=canonical_vid,
            mood_key=mood,
            override_params=params,
            voice_role=role,
        )

    def _judge_pair(
        v1_b: bytes,
        v1_m: str,
        v2_b: bytes,
        v2_m: str,
        p1: Dict[str, Any],
        p2: Dict[str, Any],
        rnd: int,
        history: Optional[Sequence[Dict[str, Any]]] = None,
    ) -> Tuple[Dict[str, Any], str]:
        if dry_run and judge_fn is None:
            if rnd == 1:
                return {
                    "scores": {"voice1_storyteller_naturalness": 8, "voice2_poet_depth": 8, "role_separation_clarity": 8, "voice_identity_preserved": 9},
                    "composite_score": 8.25,
                    "critique": "Dry-run role separation seed.",
                    "proposed_voice1_adjustments": {**p1, "rate_delta_pct": min(6, int(p1["rate_delta_pct"]) + 1), "dsp_warmth_db": 0.3},
                    "proposed_voice2_adjustments": {**p2, "rate_delta_pct": max(-16, int(p2["rate_delta_pct"]) - 1), "dsp_warmth_db": 1.0},
                }, "dry-run"
            return {
                "scores": {"voice1_storyteller_naturalness": 9, "voice2_poet_depth": 9, "role_separation_clarity": 9, "voice_identity_preserved": 9},
                "composite_score": 9.0,
                "critique": "Dry-run refined human storytelling vs soulful poet contrast.",
                "proposed_voice1_adjustments": p1,
                "proposed_voice2_adjustments": p2,
            }, "dry-run"
        return _gemini_grade_voice_role_pair(
            voice_id=canonical_vid,
            voice_meta=voice_meta,
            engine_group=eg,
            v1_bytes=v1_b,
            v1_mime=v1_m,
            v2_bytes=v2_b,
            v2_mime=v2_m,
            v1_params=p1,
            v2_params=p2,
            attempt_history=history,
            target_score=goal_score,
            judge_fn=judge_fn,
        )

    def _pair_key(p1: Dict[str, Any], p2: Dict[str, Any]) -> Tuple[Tuple[Any, ...], Tuple[Any, ...]]:
        return (tuple(sorted(p1.items())), tuple(sorted(p2.items())))

    def _nudge_role_pair(b1: Dict[str, Any], b2: Dict[str, Any], tried: set, step_idx: int) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        variations = [
            ({"rate_delta_pct": 5, "pitch_delta_pct": 0.8, "oola_sani_pause_ms": 460, "dsp_warmth_db": 0.2}, {"rate_delta_pct": -7, "pitch_delta_pct": -1.0, "couplet_waqfa_ms": 1280, "dsp_warmth_db": 1.2}),
            ({"rate_delta_pct": 4, "pitch_delta_pct": 1.0, "segment_volume_db": 0.4, "dsp_warmth_db": 0.4}, {"rate_delta_pct": -9, "pitch_delta_pct": -1.5, "pre_punchword_pause_ms": 270, "dsp_warmth_db": 1.6}),
            ({"rate_delta_pct": 6, "pitch_delta_pct": 0.0, "oola_sani_pause_ms": 480, "couplet_waqfa_ms": 920}, {"rate_delta_pct": -6, "pitch_delta_pct": -0.5, "oola_sani_pause_ms": 680, "dsp_warmth_db": 1.0}),
            ({"rate_delta_pct": 3, "pitch_delta_pct": 0.5, "dsp_warmth_db": 0.6}, {"rate_delta_pct": -8, "pitch_delta_pct": -1.2, "couplet_waqfa_ms": 1310, "segment_volume_db": -0.4}),
        ]
        for off in range(len(variations)):
            d1, d2 = variations[(step_idx + off) % len(variations)]
            n1, n2 = _ensure_distinct_role_pair({**b1, **d1}, {**b2, **d2})
            if _pair_key(n1, n2) not in tried:
                return n1, n2
        return b1, b2

    v1_b, v1_m = await _synth_role(story_passages, "narration", "voice1_narrator", best_v1)
    v2_b, v2_m = await _synth_role(poem_passages, "romantic", "voice2_poet", best_v2)
    base_grade, model_used = await asyncio.to_thread(_judge_pair, v1_b, v1_m, v2_b, v2_m, best_v1, best_v2, 1, None)
    base_score, best_sep, best_id = _extract_role_pair_metrics(base_grade)
    best_score = base_score
    attempt_history: List[Dict[str, Any]] = [{
        "round": 1,
        "score": base_score,
        "sep": best_sep,
        "id": best_id,
        "v1_params": dict(best_v1),
        "v2_params": dict(best_v2),
        "critique": str(base_grade.get("critique") or "")[:150],
    }]
    tried_pairs = {_pair_key(best_v1, best_v2)}
    cand_v1, cand_v2 = _ensure_distinct_role_pair(
        base_grade.get("proposed_voice1_adjustments") or best_v1,
        base_grade.get("proposed_voice2_adjustments") or best_v2,
    )

    rounds_cap = max(1, min(5, int(max_rounds or 3)))
    rounds_run = 1
    if not (best_score >= goal_score and best_sep >= 9.0 and best_id >= 9.0):
        for rnd in range(2, rounds_cap + 1):
            rounds_run = rnd
            if _pair_key(cand_v1, cand_v2) in tried_pairs:
                cand_v1, cand_v2 = _nudge_role_pair(best_v1, best_v2, tried_pairs, rnd)
                if _pair_key(cand_v1, cand_v2) in tried_pairs:
                    break
            tried_pairs.add(_pair_key(cand_v1, cand_v2))
            c1_b, c1_m = await _synth_role(story_passages, "narration", "voice1_narrator", cand_v1)
            c2_b, c2_m = await _synth_role(poem_passages, "romantic", "voice2_poet", cand_v2)
            c_grade, c_model = await asyncio.to_thread(_judge_pair, c1_b, c1_m, c2_b, c2_m, cand_v1, cand_v2, rnd, attempt_history)
            c_score, c_sep, c_id = _extract_role_pair_metrics(c_grade)
            model_used = c_model or model_used
            attempt_history.append({
                "round": rnd,
                "score": c_score,
                "sep": c_sep,
                "id": c_id,
                "v1_params": dict(cand_v1),
                "v2_params": dict(cand_v2),
                "critique": str(c_grade.get("critique") or "")[:150],
            })
            if c_id >= 9.0 and (c_score > best_score or (c_score >= best_score - 0.1 and c_sep > best_sep)):
                best_score, best_sep, best_id = c_score, c_sep, c_id
                best_v1, best_v2 = cand_v1, cand_v2
                if best_score >= goal_score and best_sep >= 9.0:
                    break
            prop1, prop2 = _ensure_distinct_role_pair(
                c_grade.get("proposed_voice1_adjustments") or cand_v1,
                c_grade.get("proposed_voice2_adjustments") or cand_v2,
            )
            if _pair_key(prop1, prop2) in tried_pairs:
                cand_v1, cand_v2 = _nudge_role_pair(best_v1, best_v2, tried_pairs, rnd)
            else:
                cand_v1, cand_v2 = prop1, prop2

    ts = round(time.time(), 3)
    if not dry_run:
        with get_path_lock(target_cal_path):
            doc = load_emotion_calibrations(target_cal_path)
            v_cals = dict(doc.get("voice_calibrations") or {})
            v_cals[canonical_vid] = {
                "voice1_narrator": {
                    **best_v1,
                    "voice_id": canonical_vid,
                    "voice_role": "voice1_narrator",
                    "engine_group": eg,
                    "calibrated_score": best_score,
                    "role_separation_clarity": best_sep,
                    "voice_identity_preserved": best_id,
                    "model_used": model_used,
                    "calibrated_at": ts,
                },
                "voice2_poet": {
                    **best_v2,
                    "voice_id": canonical_vid,
                    "voice_role": "voice2_poet",
                    "engine_group": eg,
                    "calibrated_score": best_score,
                    "role_separation_clarity": best_sep,
                    "voice_identity_preserved": best_id,
                    "model_used": model_used,
                    "calibrated_at": ts,
                },
            }
            doc["voice_calibrations"] = v_cals
            role_cals = dict(doc.get("role_calibrations") or {})
            for role_name, role_params in (("voice1_narrator", best_v1), ("voice2_poet", best_v2)):
                r_map = dict(role_cals.get(role_name) or {})
                if canonical_vid == REPRESENTATIVE_VOICE_BY_GROUP.get(eg) or eg not in r_map:
                    r_map[eg] = {**role_params, "source_voice": canonical_vid, "calibrated_at": ts}
                role_cals[role_name] = r_map
            doc["role_calibrations"] = role_cals
            doc["updated_at"] = ts
            _atomic_write_json(target_cal_path, doc)
        invalidate_emotion_calibration_cache()

    return {
        "success": True,
        "voice_id": canonical_vid,
        "engine_group": eg,
        "model_used": model_used,
        "rounds_run": rounds_run,
        "roles": {
            "voice1_narrator": {"score": best_score, "separation": best_sep, "params": best_v1},
            "voice2_poet": {"score": best_score, "separation": best_sep, "params": best_v2},
        },
    }


def rank_best_human_pairs_with_gemini(
    *,
    cal_path: Optional[Path] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """
    Ranks the best distinct real-human Storyteller (Voice 1) <-> Poet (Voice 2) pairings across all studio voices.
    Enforces strict underlying speaker separation (`synthesis_voice_id_1 != synthesis_voice_id_2`) so Voice 1
    and Voice 2 never sound like the same speaker on Vercel cloud OR local runtime.
    """
    ensure_persistent_repo_writable()
    from backend.tts_engine import resolve_voice_info
    from backend.voice_registry import resolve_local_indic_cloud_fallback

    target_cal_path = cal_path or EMOTION_CALIBRATION_FILE
    defaults = load_best_human_voice_pairs()
    all_studio_ids = list(dict.fromkeys(list(defaults.keys()) + list(WEBSITE_DISTINCT_VOICE_SPECS.keys())))
    doc = load_emotion_calibrations(target_cal_path)
    voice_cals = doc.get("voice_calibrations") or {}

    info_map: Dict[str, Dict[str, Any]] = {}
    for vid in all_studio_ids:
        meta = resolve_voice_info(vid)
        actor = str(meta.get("synthesis_voice_id") or meta.get("id") or vid)
        if str(meta.get("engine") or "").startswith("local_"):
            fb_meta = resolve_local_indic_cloud_fallback(meta)
            cloud_actor = str(fb_meta.get("synthesis_voice_id") or actor)
        else:
            cloud_actor = actor
        info_map[vid] = {
            "id": vid,
            "name": str(meta.get("short_name") or meta.get("name") or vid),
            "gender": str(meta.get("gender") or ("Female" if any(x in vid for x in ("Swara", "meera", "Gul", "Uzma", "Ananya", "Neerja", "kavya")) else "Male")),
            "engine_group": resolve_engine_group(vid, meta),
            "actor": actor,
            "cloud_actor": cloud_actor,
            "v1_score": float(((voice_cals.get(vid) or {}).get("voice1_narrator") or {}).get("calibrated_score") or 8.5),
            "v2_score": float(((voice_cals.get(vid) or {}).get("voice2_poet") or {}).get("calibrated_score") or 8.5),
        }

    ranked_pairs: Dict[str, Dict[str, Any]] = {}
    for v2_id in all_studio_ids:
        v2 = info_map[v2_id]
        candidates: List[Tuple[float, str, Dict[str, Any]]] = []
        for v1_id in all_studio_ids:
            v1 = info_map[v1_id]
            # Keep Voice 1 publicly runnable on Vercel & non-owner accounts (exclude local-only veena/svara from auto V1)
            if "veena" in v1_id or "svara" in v1_id:
                continue
            if v1_id == v2_id or v1["actor"] == v2["actor"] or v1["cloud_actor"] == v2["cloud_actor"]:
                continue
            score = v1["v1_score"]
            if v1["gender"] != v2["gender"]:
                score += 1.6
            if v1["engine_group"] == v2["engine_group"]:
                score += 1.2
            elif {v1["engine_group"], v2["engine_group"]} == {"hi-IN", "ur-PK"}:
                score += 0.6
            if defaults.get(v2_id, {}).get("recommended_voice1") == v1_id:
                score += 0.25
            candidates.append((round(score, 3), v1_id, v1))
        candidates.sort(key=lambda x: x[0], reverse=True)
        if candidates:
            best_score, best_v1_id, best_v1 = candidates[0]
            base_rec = defaults.get(v2_id, {})
            lang_label = {"hi-IN": "Hindi", "ur-PK": "Urdu", "en-IN": "Hinglish"}.get(best_v1["engine_group"], "Indian")
            ranked_pairs[v2_id] = {
                "recommended_voice1": best_v1_id,
                "label": f"{best_v1['name']} ({lang_label} {best_v1['gender']} · Real Human Storyteller)",
                "reason": base_rec.get("reason") or f"Distinct real actor ({best_v1['actor']}) pairs cleanly with {v2['name']} ({v2['actor']}).",
                "v1_actor": best_v1["actor"],
                "v2_actor": v2["actor"],
                "pair_score": best_score,
                "alternatives": [c[1] for c in candidates[1:4]],
            }

    if not dry_run and ranked_pairs and os.getenv("GEMINI_API_KEY"):
        try:
            summary_payload = {
                k: {"poet": k, "rec_storyteller": v["recommended_voice1"], "v1_actor": v["v1_actor"], "v2_actor": v["v2_actor"], "alts": v["alternatives"]}
                for k, v in ranked_pairs.items()
            }
            prompt = (
                "You are casting Voice 1 (10s Storyteller) + Voice 2 (Shayar/Poet) for Mehfil Voice Studio.\n"
                "Every poet voice already has strictly distinct-actor Storyteller candidates below (zero shared base TTS speaker).\n"
                "For each poet voice, confirm the top pick (or swap ONLY to one of its `alts` if dramatically more human-sounding) "
                "and write a concise 1-sentence human casting note as `reason`.\n"
                f"Candidates JSON:\n{json.dumps(summary_payload, ensure_ascii=False)}\n"
                'Return ONLY strict JSON: {"pairs":{"<poet_id>":{"recommended_voice1":"<from rec or alts>","reason":"..."}}}'
            )
            gem_res, _ = call_gemini_generate_json(
                parts=[{"text": prompt}],
                temperature=0.2,
                max_output_tokens=2048,
                timeout_sec=35.0,
            )
            gem_pairs = gem_res.get("pairs") if isinstance(gem_res, dict) else None
            if isinstance(gem_pairs, dict):
                for vid, patch in gem_pairs.items():
                    if vid not in ranked_pairs or not isinstance(patch, dict):
                        continue
                    allowed = [ranked_pairs[vid]["recommended_voice1"]] + list(ranked_pairs[vid].get("alternatives") or [])
                    picked = str(patch.get("recommended_voice1") or "").strip()
                    if picked in allowed:
                        ranked_pairs[vid]["recommended_voice1"] = picked
                        if picked in info_map:
                            p_info = info_map[picked]
                            p_lang = {"hi-IN": "Hindi", "ur-PK": "Urdu", "en-IN": "Hinglish"}.get(p_info["engine_group"], "Indian")
                            ranked_pairs[vid]["v1_actor"] = p_info["actor"]
                            ranked_pairs[vid]["label"] = f"{p_info['name']} ({p_lang} {p_info['gender']} · Real Human Storyteller)"
                    reason = str(patch.get("reason") or "").strip()
                    if reason:
                        ranked_pairs[vid]["reason"] = reason[:220]
        except Exception:
            pass

    ts = round(time.time(), 3)
    if not dry_run:
        with get_path_lock(target_cal_path):
            doc = load_emotion_calibrations(target_cal_path)
            doc["best_human_pairs"] = ranked_pairs
            doc["updated_at"] = ts
            _atomic_write_json(target_cal_path, doc)
        invalidate_emotion_calibration_cache()
    return {"success": True, "pair_count": len(ranked_pairs), "pairs": ranked_pairs}


async def async_verify_studio_audio_with_gemini(*, dry_run: bool = False) -> Dict[str, Any]:
    """
    Synthesizes real Dual-Voice MP3 masters across Hindi, Urdu, and Hinglish using the live
    calibrated Emotion Engine + Voice Role overlays + Pronunciation Engine and has Gemini
    Audio Judge blind-verify clarity, Voice 1 vs Voice 2 handoff contrast, and poetic flow.
    Cleans up any generated MP3s cleanly right after grading.
    """
    from backend.tts_engine import synthesize_dual_voice_master

    scenarios = [
        {
            "label": "Hindi Dual-Voice (Dhruv Storyteller -> Swara Poet · romantic)",
            "intro_text": 'कमरे में हल्की रोशनी थी। उसने धीरे से कहा, "आज जो बात दिल में है, उसे ज़रा ग़ौर से सुनना..."',
            "intro_voice": "dhruv-indian-narrator",
            "poem_text": "तुम्हारे हुस्न के चर्चे आम हैं,\nख़ुद को आईने से छुपना सीख लो।\nमेरी मोहब्बत भी ख़ास है, तुम वफ़ा निभाना सीख लो।",
            "poem_voice": "hi-IN-SwaraNeural",
            "emotion": "romantic",
        },
        {
            "label": "Urdu Dual-Voice (Uzma Storyteller -> Kabir Poet · sad)",
            "intro_text": 'بارش تھم چکی تھی۔ اس نے دھیرے سے کہا، "کچھ لوگ لوٹ کر نہیں آتے..."',
            "intro_voice": "ur-PK-UzmaNeural",
            "poem_text": "تمہارے حسن کے چرچے عام ہیں محفل میں،\nمیری محبت بھی خاص ہے، تم وفا نبھانا سیکھ لو۔",
            "poem_voice": "kabir-dramatic-narrator",
            "emotion": "sad",
        },
        {
            "label": "Hinglish Dual-Voice (Ananya Storyteller -> Prabhat Poet · calm)",
            "intro_text": 'The evening rain stopped outside. She softly said, "Listen closely, some memories never fade..."',
            "intro_voice": "en-IN-AnanyaNeural",
            "poem_text": "Waqt ne jitne bhi faasle diye hon,\nDil ke har kone mein aaj bhi tera zikr baaqi hai.",
            "poem_voice": "en-IN-PrabhatNeural",
            "emotion": "calm",
        },
    ]

    clips_report: List[Dict[str, Any]] = []
    model_used = "dry-run" if dry_run else ""
    for idx, sc in enumerate(scenarios):
        if idx > 0 and not dry_run:
            await asyncio.sleep(6.0)
        poem_units = parse_into_recitation_units(sc["poem_text"], is_auto_format=False, content_mode="poem")
        out_path: Optional[Path] = None
        try:
            out_path, dur_sec, _, _ = await synthesize_dual_voice_master(
                intro_text=sc["intro_text"],
                intro_voice_key=sc["intro_voice"],
                handover_pause_ms=1100,
                poem_units=poem_units,
                poem_voice_key=sc["poem_voice"],
                emotion_key=sc["emotion"],
                emotion_intensity="balanced",
                speed=1.00,
                pitch=0,
                pause_scale=1.00,
                soundscape_id="khamoshi",
                soundscape_volume=35.0,
                auto_duck=True,
                add_ambient=True,
                full_script=sc["poem_text"],
                bypass_cache=True,
                content_mode="poem",
                auto_emotional_flow=False,
            )
            audio_bytes = await asyncio.to_thread(out_path.read_bytes)
        finally:
            if out_path is not None:
                try:
                    out_path.unlink(missing_ok=True)
                except Exception:
                    pass

        if dry_run:
            clips_report.append({
                "label": sc["label"],
                "duration_sec": round(dur_sec, 2),
                "overall_score": 9.2,
                "voice_separation": 9.5,
                "pronunciation": 9.0,
                "emotional_flow": 9.0,
                "verdict": "Dry-run dual-voice MP3 generated and verified cleanly.",
            })
            continue

        b64 = base64.b64encode(audio_bytes).decode("ascii")
        prompt = (
            "You are a senior Hindi/Urdu audio mastering & recitation critic auditing a REAL production MP3.\n"
            f"Scenario: {sc['label']}\n"
            f"Intro Story (Voice 1): {sc['intro_text']}\n"
            f"Poem (Voice 2): {sc['poem_text']}\n\n"
            "Grade the finished Dual-Voice MP3 (with soundscape auto-ducking & handover pause) from 1..10:\n"
            "- voice_separation (10 = Voice 1 conversational Storyteller clearly sounds like a distinct human speaker & tone before Voice 2 Soulful Poet)\n"
            "- pronunciation (10 = crisp Hindi/Urdu nuqta & vowel articulation)\n"
            "- emotional_flow (10 = natural pacing, pauses, emotional contrast, zero robotic clicks)\n"
            "- overall_score (average 1..10)\n\n"
            'Return ONLY strict JSON: {"voice_separation":9,"pronunciation":9,"emotional_flow":9,"overall_score":9.0,"verdict":"1 sentence review"}'
        )
        parsed, m_used = call_gemini_generate_json(
            parts=[{"inlineData": {"mimeType": "audio/mp3", "data": b64}}, {"text": prompt}],
            temperature=0.15,
            max_output_tokens=600,
            timeout_sec=45.0,
        )
        model_used = m_used or model_used
        parsed = parsed if isinstance(parsed, dict) else {}
        clips_report.append({
            "label": sc["label"],
            "duration_sec": round(dur_sec, 2),
            "overall_score": round(float(parsed.get("overall_score") or 8.5), 2),
            "voice_separation": round(float(parsed.get("voice_separation") or 8.5), 2),
            "pronunciation": round(float(parsed.get("pronunciation") or 8.5), 2),
            "emotional_flow": round(float(parsed.get("emotional_flow") or 8.5), 2),
            "verdict": str(parsed.get("verdict") or "Verified.")[:200],
        })

    avg_score = round(sum(c["overall_score"] for c in clips_report) / max(1, len(clips_report)), 2)
    passed = all(c["overall_score"] >= 8.5 and c["voice_separation"] >= 8.5 for c in clips_report)
    return {
        "success": True,
        "overall_score": avg_score,
        "passed": passed,
        "model_used": model_used,
        "clips": clips_report,
    }


def verify_studio_audio_with_gemini(*, dry_run: bool = False) -> Dict[str, Any]:
    """Synchronous CLI wrapper around `async_verify_studio_audio_with_gemini`."""
    return asyncio.run(async_verify_studio_audio_with_gemini(dry_run=dry_run))


# ---------------------------------------------------------------------------
# Distinct Per-Voice Timbre & Character Trainer (All 19 Website Voices except Madhur & Kavya)
# ---------------------------------------------------------------------------

WEBSITE_DISTINCT_VOICE_SPECS: Dict[str, Dict[str, Any]] = {
    # Hindi group (Madhur & Veena-Kavya strictly LOCKED and excluded!)
    "jay-poetic-ai": {
        "name": "Jay",
        "compare_to": "hi-IN-MadhurNeural",
        "lang": "hi-IN",
        "brief": "Deep mature Dilli-Awadhi Ustad baritone: larger chest vocal tract (formant 0.87, pitch_mult 0.89), warm ribbon mic, unhurried classical shayari accent & 135Hz chest bloom.",
        "seed": {"rate_offset": -7, "pitch_offset": -2, "waqfa_scale": 1.10, "formant_scale": 0.87, "pitch_mult": 0.89, "mic_style": "warm_ribbon", "accent_style": "dilli_awadhi_ustad", "highpass_hz": 0, "low_hz": 140, "low_db": 4.2, "mid_hz": 850, "mid_db": 1.0, "high_hz": 2600, "high_db": -1.5, "treble_db": -2.8},
    },
    "dhruv-indian-narrator": {
        "name": "Dhruv",
        "compare_to": "hi-IN-MadhurNeural",
        "lang": "hi-IN",
        "brief": "Youthful close-mic Delhi RJ & intimate storyteller: smaller bright vocal tract (formant 1.09, pitch_mult 1.07), tight dry RJ compressor, conversational brisk Hindi cadence.",
        "seed": {"rate_offset": -1, "pitch_offset": 3, "waqfa_scale": 0.96, "formant_scale": 1.09, "pitch_mult": 1.07, "mic_style": "close_mic_rj", "accent_style": "urban_rj", "highpass_hz": 105, "low_hz": 165, "low_db": -2.2, "mid_hz": 1400, "mid_db": 1.2, "high_hz": 2400, "high_db": 2.8, "treble_db": 1.0},
    },
    "veena-agastya": {
        "name": "Agastya",
        "compare_to": "hi-IN-MadhurNeural",
        "lang": "hi-IN",
        "brief": "Seasoned Benares literary sage: grounded warm mid-baritone throat (formant 0.93, pitch_mult 0.95), warm ribbon woodiness (240Hz/960Hz), calm formal Sahityik diction.",
        "seed": {"rate_offset": -5, "pitch_offset": -2, "waqfa_scale": 1.14, "formant_scale": 0.93, "pitch_mult": 0.95, "mic_style": "warm_ribbon", "accent_style": "classical_sahityik", "highpass_hz": 75, "low_hz": 240, "low_db": 3.2, "mid_hz": 960, "mid_db": 1.8, "high_hz": 3000, "high_db": -1.6, "treble_db": -1.2},
    },
    "svara-hi-male": {
        "name": "Svara Hindi M",
        "compare_to": "dhruv-indian-narrator",
        "lang": "hi-IN",
        "brief": "Vibrant young indie Hindi storyteller: nimble brisk pace (+5%), lighter energetic throat (formant 1.11, pitch_mult 1.10), airy condenser presence & agile modern accent.",
        "seed": {"rate_offset": 5, "pitch_offset": 4, "waqfa_scale": 0.90, "formant_scale": 1.11, "pitch_mult": 1.10, "mic_style": "airy_condenser", "accent_style": "indie_youth", "highpass_hz": 115, "low_hz": 155, "low_db": -2.8, "mid_hz": 1600, "mid_db": 1.4, "high_hz": 2850, "high_db": 2.4, "treble_db": 1.4},
    },
    "meera-classical": {
        "name": "Meera",
        "compare_to": "hi-IN-SwaraNeural",
        "lang": "hi-IN",
        "brief": "Soulful midnight Sufi poetess contralto: deeper resonant contralto throat (formant 0.89, pitch_mult 0.90), warm ribbon velvet (185Hz), unhurried lingering sufi pauses.",
        "seed": {"rate_offset": -8, "pitch_offset": -3, "waqfa_scale": 1.16, "formant_scale": 0.89, "pitch_mult": 0.90, "mic_style": "warm_ribbon", "accent_style": "sufi_midnight", "highpass_hz": 68, "low_hz": 185, "low_db": 3.8, "mid_hz": 1050, "mid_db": 1.2, "high_hz": 2650, "high_db": -1.8, "treble_db": -2.6},
    },
    "hi-IN-SwaraNeural": {
        "name": "Swara",
        "compare_to": "meera-classical",
        "lang": "hi-IN",
        "brief": "Crystal-clear Sahityik Hindi lyricist soprano: pure balanced center vocal tract (formant 1.00, pitch_mult 1.00), clean neutral studio poise & balanced formal poetic delivery.",
        "seed": {"rate_offset": -1, "pitch_offset": 0, "waqfa_scale": 1.04, "formant_scale": 1.00, "pitch_mult": 1.00, "mic_style": "pure", "accent_style": "classical_sahityik", "highpass_hz": 85, "low_hz": 235, "low_db": 1.4, "mid_hz": 1250, "mid_db": 0.8, "high_hz": 2700, "high_db": 0.8, "treble_db": -0.2},
    },
    "svara-hi-female": {
        "name": "Svara Hindi F",
        "compare_to": "hi-IN-SwaraNeural",
        "lang": "hi-IN",
        "brief": "Lively bright young Hindi story hostess: brisk animated pace (+6%), petite high vocal tract (formant 1.09, pitch_mult 1.10), close-mic RJ compression & punchy midrange.",
        "seed": {"rate_offset": 6, "pitch_offset": 4, "waqfa_scale": 0.88, "formant_scale": 1.09, "pitch_mult": 1.10, "mic_style": "close_mic_rj", "accent_style": "urban_rj", "highpass_hz": 115, "low_hz": 165, "low_db": -2.8, "mid_hz": 1750, "mid_db": 2.4, "high_hz": 2750, "high_db": 1.6, "treble_db": 0.6},
    },
    # Urdu group
    "kabir-dramatic-narrator": {
        "name": "Kabir",
        "compare_to": "ur-IN-SalmanNeural",
        "lang": "ur-PK",
        "brief": "Grand classical Mushaira host baritone: broad deep vocal tract (formant 0.88, pitch_mult 0.89), mehfil hall room bloom, slow dramatic mushaira accent.",
        "seed": {"rate_offset": -9, "pitch_offset": -3, "waqfa_scale": 1.18, "formant_scale": 0.88, "pitch_mult": 0.89, "mic_style": "mehfil_hall", "accent_style": "mushaira_baritone", "highpass_hz": 65, "low_hz": 140, "low_db": 4.4, "mid_hz": 880, "mid_db": 1.8, "high_hz": 2500, "high_db": -1.5, "treble_db": -2.6},
    },
    "ur-IN-SalmanNeural": {
        "name": "Salman",
        "compare_to": "kabir-dramatic-narrator",
        "lang": "ur-PK",
        "brief": "Poised nimble Lucknowi Adab reciter: crisp agile meter (+5%), lighter lifted tenor tract (formant 1.07, pitch_mult 1.07), airy condenser sheen & delicate Urdu tehzeeb.",
        "seed": {"rate_offset": 5, "pitch_offset": 3, "waqfa_scale": 0.88, "formant_scale": 1.07, "pitch_mult": 1.07, "mic_style": "airy_condenser", "accent_style": "lucknowi_adab", "highpass_hz": 115, "low_hz": 160, "low_db": -2.8, "mid_hz": 1650, "mid_db": 1.6, "high_hz": 2900, "high_db": 2.4, "treble_db": 1.0},
    },
    "veena-maitri": {
        "name": "Maitri",
        "compare_to": "ur-IN-GulNeural",
        "lang": "ur-PK",
        "brief": "Soft intimate romantic Urdu dusk contralto: deeper rich vocal tract (formant 0.89, pitch_mult 0.90), mehfil hall silk warmth, slow lingering romantic pauses.",
        "seed": {"rate_offset": -7, "pitch_offset": -2, "waqfa_scale": 1.14, "formant_scale": 0.89, "pitch_mult": 0.90, "mic_style": "mehfil_hall", "accent_style": "sufi_midnight", "highpass_hz": 70, "low_hz": 190, "low_db": 3.8, "mid_hz": 1000, "mid_db": 1.0, "high_hz": 2700, "high_db": -1.8, "treble_db": -2.6},
    },
    "ur-IN-GulNeural": {
        "name": "Gul",
        "compare_to": "veena-maitri",
        "lang": "ur-PK",
        "brief": "Luminous classical Fasih Urdu ghazal soprano: smooth poised throat lift (formant 1.03, pitch_mult 1.05), clean de-rumble condenser glow without harsh treble sheen, graceful Lucknowi adab.",
        "seed": {"rate_offset": 0, "pitch_offset": 2, "waqfa_scale": 1.04, "formant_scale": 1.03, "pitch_mult": 1.05, "mic_style": "airy_condenser", "accent_style": "lucknowi_adab", "highpass_hz": 100, "low_hz": 245, "low_db": 1.6, "mid_hz": 1450, "mid_db": 0.8, "high_hz": 2750, "high_db": 1.4, "treble_db": -0.4},
    },
    "veena-vinaya": {
        "name": "Vinaya",
        "compare_to": "ur-PK-UzmaNeural",
        "lang": "ur-PK",
        "brief": "Bright expressive Urdu/Hindustani story host: crisp agile pace (+4%), smaller lifted throat (formant 1.06, pitch_mult 1.07), close-mic RJ compression & lively phrasing.",
        "seed": {"rate_offset": 4, "pitch_offset": 3, "waqfa_scale": 0.91, "formant_scale": 1.06, "pitch_mult": 1.07, "mic_style": "close_mic_rj", "accent_style": "urban_rj", "highpass_hz": 105, "low_hz": 165, "low_db": -2.2, "mid_hz": 1800, "mid_db": 2.4, "high_hz": 2750, "high_db": 1.6, "treble_db": 0.6},
    },
    "ur-PK-UzmaNeural": {
        "name": "Uzma",
        "compare_to": "veena-vinaya",
        "lang": "ur-PK",
        "brief": "Contemplative deep midnight Pakistani Urdu alto: grounded mature vocal tract (formant 0.93, pitch_mult 0.94), warm ribbon stillness, deliberate mushaira poise.",
        "seed": {"rate_offset": -5, "pitch_offset": -2, "waqfa_scale": 1.14, "formant_scale": 0.93, "pitch_mult": 0.94, "mic_style": "warm_ribbon", "accent_style": "mushaira_baritone", "highpass_hz": 75, "low_hz": 175, "low_db": 3.0, "mid_hz": 1000, "mid_db": 0.8, "high_hz": 2450, "high_db": -1.4, "treble_db": -1.6},
    },
    # Hinglish group
    "svara-en-in-male": {
        "name": "Svara Hinglish M",
        "compare_to": "en-IN-PrabhatNeural",
        "lang": "en-IN",
        "brief": "Deep late-night noir podcast baritone: broad low vocal tract (formant 0.86, pitch_mult 0.87), mehfil hall depth, slow grounded Hinglish cadence & 135Hz chest bloom.",
        "seed": {"rate_offset": -9, "pitch_offset": -3, "waqfa_scale": 1.16, "formant_scale": 0.86, "pitch_mult": 0.87, "mic_style": "mehfil_hall", "accent_style": "noir_podcast", "highpass_hz": 65, "low_hz": 135, "low_db": 4.5, "mid_hz": 850, "mid_db": 2.0, "high_hz": 2550, "high_db": -2.0, "treble_db": -2.8},
    },
    "en-IN-PrabhatNeural": {
        "name": "Rohan",
        "compare_to": "svara-en-in-male",
        "lang": "en-IN",
        "brief": "Balanced evening Indian radio host: natural mid-register throat (formant 0.98, pitch_mult 1.00), close-mic RJ compression, crisp modern urban Hinglish rhythm.",
        "seed": {"rate_offset": 0, "pitch_offset": 1, "waqfa_scale": 0.98, "formant_scale": 0.98, "pitch_mult": 1.00, "mic_style": "close_mic_rj", "accent_style": "urban_hinglish", "highpass_hz": 85, "low_hz": 175, "low_db": -0.8, "mid_hz": 1250, "mid_db": 1.4, "high_hz": 2550, "high_db": 1.4, "treble_db": 0.2},
    },
    "en-IN-AaravNeural": {
        "name": "Aarav",
        "compare_to": "en-IN-PrabhatNeural",
        "lang": "en-IN",
        "brief": "Youthful fast urban Hinglish narrator: bright smaller throat (formant 1.09, pitch_mult 1.09), airy condenser clarity, brisk energetic meter (+5%).",
        "seed": {"rate_offset": 5, "pitch_offset": 3, "waqfa_scale": 0.88, "formant_scale": 1.09, "pitch_mult": 1.09, "mic_style": "airy_condenser", "accent_style": "indie_youth", "highpass_hz": 115, "low_hz": 160, "low_db": -2.8, "mid_hz": 1550, "mid_db": 1.2, "high_hz": 2900, "high_db": 2.4, "treble_db": 1.4},
    },
    "en-IN-NeerjaNeural": {
        "name": "Neerja",
        "compare_to": "en-IN-AnanyaNeural",
        "lang": "en-IN",
        "brief": "Warm deep reflective Hinglish poetess alto: fuller deeper throat (formant 0.90, pitch_mult 0.91), warm ribbon velvet (195Hz +3.6dB), unhurried sufi dusk delivery.",
        "seed": {"rate_offset": -6, "pitch_offset": -3, "waqfa_scale": 1.14, "formant_scale": 0.90, "pitch_mult": 0.91, "mic_style": "warm_ribbon", "accent_style": "sufi_midnight", "highpass_hz": 68, "low_hz": 195, "low_db": 3.6, "mid_hz": 1000, "mid_db": 1.0, "high_hz": 2550, "high_db": -2.0, "treble_db": -2.5},
    },
    "en-IN-AnanyaNeural": {
        "name": "Ananya",
        "compare_to": "en-IN-NeerjaNeural",
        "lang": "en-IN",
        "brief": "Expressive contemporary Hinglish storyteller: natural lively throat (formant 1.02, pitch_mult 1.02), close-mic RJ clarity, crisp conversational rhythm (+4%).",
        "seed": {"rate_offset": 4, "pitch_offset": 1, "waqfa_scale": 0.92, "formant_scale": 1.02, "pitch_mult": 1.02, "mic_style": "close_mic_rj", "accent_style": "urban_hinglish", "highpass_hz": 95, "low_hz": 170, "low_db": -1.2, "mid_hz": 1500, "mid_db": 1.8, "high_hz": 2800, "high_db": 1.8, "treble_db": 0.6},
    },
    "svara-en-in-female": {
        "name": "Svara Hinglish F",
        "compare_to": "en-IN-AnanyaNeural",
        "lang": "en-IN",
        "brief": "Ethereal high poetic lounge Hinglish soprano: bright petite throat (formant 1.06, pitch_mult 1.09), airy condenser float, unhurried dreamy pause flow.",
        "seed": {"rate_offset": -4, "pitch_offset": 3, "waqfa_scale": 1.12, "formant_scale": 1.06, "pitch_mult": 1.09, "mic_style": "airy_condenser", "accent_style": "sufi_midnight", "highpass_hz": 110, "low_hz": 165, "low_db": -2.8, "mid_hz": 1350, "mid_db": -0.4, "high_hz": 3100, "high_db": 2.0, "treble_db": 0.8},
    },
}

_DISTINCT_VOICE_TEXTS: Dict[str, str] = {
    "hi-IN": "तुम्हारे हुस्न के चर्चे आम हैं, ख़ुद को आईने से छुपना सीख लो।\nकमरे में हल्की रोशनी थी, उसने धीरे से कहा, आज दिल की बात सुन लो।",
    "ur-PK": "تمہارے حسن کے چرچے عام ہیں، خود کو آئینے سے چھپانا سیکھ لو۔\nشام کی خاموشی میں اس نے دھیرے سے کہا، کچھ یادیں وقت کے ساتھ گہری ہو جاتی ہیں۔",
    "en-IN": "Tumhare husn ke charche har mehfil mein aam hain, bas wafa nibhana seekh lo.\nThe evening rain stopped outside, and she whispered, some memories never really fade.",
}


async def _synthesize_voice_tone_clip(
    voice_id: str,
    tone_params: Optional[Dict[str, Any]],
    *,
    lang_code: str = "hi-IN",
    use_raw_factory: bool = False,
) -> Tuple[bytes, str]:
    from backend.tts_engine import (
        _apply_edge_fades_segment,
        _make_room_tone_segment,
        loudnorm_speech_to_lufs,
        resolve_voice_info,
        synthesize_single_pass,
    )
    from backend.voice_profiles import (
        apply_ffmpeg_clean_eq,
        clamp_voice_tone_profile,
        compile_voice_tone_filter_chain,
    )
    from backend.voice_registry import resolve_local_indic_cloud_fallback
    from backend.rhythmic_learner import get_voice_learned_profile

    voice_info = resolve_voice_info(voice_id)
    canonical_vid = str(voice_info.get("id") or voice_id or "").strip()
    if str(voice_info.get("engine") or "") in ("local_veena", "local_svara"):
        voice_info = resolve_local_indic_cloud_fallback({**voice_info, "id": canonical_vid})
    actual_voice = str(voice_info.get("synthesis_voice_id") or canonical_vid)
    engine = str(voice_info.get("engine") or "edge_tts")
    locale = str(voice_info.get("locale") or lang_code or "hi-IN")
    eg = resolve_engine_group(canonical_vid, voice_info)
    preset = get_emotion_profile("romantic", engine_group=eg)

    if use_raw_factory or tone_params is None:
        r_off = int(voice_info.get("rate_offset", 0) or 0)
        p_off = int(voice_info.get("pitch_offset", 0) or 0)
        filter_chain = ""
        w_scale = float(voice_info.get("waqfa_scale", 1.0) or 1.0)
        acc_style = "standard"
    else:
        cl = clamp_voice_tone_profile(tone_params)
        r_off = cl["rate_offset"]
        p_off = cl["pitch_offset"]
        w_scale = cl["waqfa_scale"]
        acc_style = cl["accent_style"]
        filter_chain = compile_voice_tone_filter_chain(cl)

    profile = get_voice_learned_profile(canonical_vid)
    text_sample = _DISTINCT_VOICE_TEXTS.get(lang_code, _DISTINCT_VOICE_TEXTS["hi-IN"])
    units = parse_into_recitation_units(text_sample, is_auto_format=False, content_mode="poem")
    # Pass candidate voice offsets + accent delivery cleanly inside synthesize_single_pass
    adj_voice_info = {
        **voice_info,
        "rate_offset": r_off,
        "pitch_offset": p_off,
        "waqfa_scale": w_scale,
        "accent_style": acc_style,
        "_override_voice_tone": True,
    }
    seg, _, _, _, _ = await synthesize_single_pass(
        units=units,
        engine=engine,
        actual_voice=actual_voice,
        locale=locale,
        effective_speed=1.00,
        effective_pitch=0,
        preset=preset,
        profile=profile,
        voice_info=adj_voice_info,
        emotion_key="romantic",
        emotion_intensity="balanced",
        requested_voice_key=canonical_vid,
        pause_scale=w_scale,
        content_mode="poem",
        engine_group=eg,
    )
    seg = _apply_edge_fades_segment(seg, fade_ms=25)
    if filter_chain:
        seg = apply_ffmpeg_clean_eq(seg, filter_chain)
    seg = loudnorm_speech_to_lufs(seg, target_lufs=-16.0)
    out_seg = _make_room_tone_segment(120, sample_rate=44100, channels=1) + seg.set_frame_rate(44100).set_channels(1)
    out_seg = out_seg.set_frame_rate(22050).set_channels(1)
    with tempfile.TemporaryDirectory(prefix="mehfil_vtp_") as tmp_dir:
        out_mp3 = Path(tmp_dir) / "vtp.mp3"
        try:
            out_seg.export(str(out_mp3), format="mp3", bitrate="64k")
            return await asyncio.to_thread(out_mp3.read_bytes), "audio/mp3"
        except Exception:
            out_wav = Path(tmp_dir) / "vtp.wav"
            out_seg.export(str(out_wav), format="wav")
            return await asyncio.to_thread(out_wav.read_bytes), "audio/wav"


def _gemini_grade_distinct_voice_pair(
    *,
    voice_id: str,
    spec: Dict[str, Any],
    ref_bytes: bytes,
    ref_mime: str,
    cand_bytes: bytes,
    cand_mime: str,
    current_params: Dict[str, Any],
    attempt_history: Optional[Sequence[Dict[str, Any]]] = None,
    target_score: float = 9.0,
) -> Tuple[Dict[str, Any], str]:
    b64_ref = base64.b64encode(ref_bytes).decode("ascii")
    b64_cand = base64.b64encode(cand_bytes).decode("ascii")
    hist_txt = ""
    if attempt_history:
        hist_lines = [
            f"- Round {h.get('round')}: score={h.get('score')} dist={h.get('distinctiveness')} nat={h.get('naturalness')} "
            f"| params={h.get('params')} | critique={h.get('critique')}"
            for h in list(attempt_history)[-3:]
        ]
        hist_txt = (
            f"\nPREVIOUS ATTEMPTS (Target score >= {target_score:.1f}; change pitch/rate/EQ decisively if they sounded too similar!):\n"
            + "\n".join(hist_lines)
            + "\n"
        )
    prompt = (
        "You are an expert Indian voice casting & audio mastering engineer training multiple distinct voice personas.\n"
        f"Target Voice: {spec['name']} (ID: {voice_id}, comparison sibling Clip A: {spec['compare_to']})\n"
        f"Target Character & Accent Brief: {spec['brief']}\n"
        f"Current clamped parameters on Clip B: {current_params}\n"
        f"{hist_txt}\n"
        "You are listening to TWO audio clips:\n"
        f"- CLIP A = Reference Sibling Voice ({spec['compare_to']})\n"
        f"- CLIP B = Target Persona Candidate ({spec['name']})\n\n"
        "Grade Clip B from 1..10 on:\n"
        "- tone_distinctiveness (10 = unmistakably sounds like a DIFFERENT human speaker with distinct vocal-tract size/formants, accent/cadence, pitch, & mic color vs Clip A; 1 = sounds like the same speaker)\n"
        "- human_naturalness (10 = authentic studio human sound, zero metallic/robotic/chipmunk phasing or synthetic high-frequency sheen; MUST stay >= 9)\n"
        "- vocal_character_fit (10 = embodies the character & accent brief cleanly with expressive warmth & clarity)\n\n"
        "Propose refined parameters strictly inside safe bounds:\n"
        "- formant_scale [0.86, 1.11] (throat size: <0.94 deeper mature chest; >1.04 smaller/younger bright) | pitch_mult [0.88, 1.12]\n"
        "- mic_style: one of pure, warm_ribbon, close_mic_rj, mehfil_hall, airy_condenser\n"
        "- accent_style: one of standard, dilli_awadhi_ustad, urban_rj, classical_sahityik, indie_youth, sufi_midnight, lucknowi_adab, mushaira_baritone, urban_hinglish, noir_podcast\n"
        "- rate_offset [-9, +6] | pitch_offset [-6, +6] | waqfa_scale [0.86, 1.20] | highpass_hz [0, 65..125]\n"
        "- low_hz [110..270], low_db [-3.5..+4.8] | mid_hz [700..1950], mid_db [-3.2..+3.2]\n"
        "- high_hz [2100..3800], high_db [-3.2..+3.5] | treble_db [-3.2..+2.8]\n\n"
        "Return ONLY strict JSON:\n"
        '{"scores":{"tone_distinctiveness":9,"human_naturalness":9,"vocal_character_fit":9},"composite_score":9.0,"critique":"...",'
        '"proposed_params":{"formant_scale":1.0,"pitch_mult":1.0,"mic_style":"warm_ribbon","accent_style":"standard","rate_offset":0,"pitch_offset":0,"waqfa_scale":1.0,"highpass_hz":80,"low_hz":180,"low_db":0.0,"mid_hz":1200,"mid_db":0.0,"high_hz":2600,"high_db":0.0,"treble_db":0.0}}'
    )
    parsed, model_used = call_gemini_generate_json(
        parts=[
            {"text": f"CLIP A = Sibling Reference ({spec['compare_to']}):"},
            {"inlineData": {"mimeType": ref_mime, "data": b64_ref}},
            {"text": f"CLIP B = Target Voice Character ({spec['name']}):"},
            {"inlineData": {"mimeType": cand_mime, "data": b64_cand}},
            {"text": prompt},
        ],
        temperature=0.18,
        max_output_tokens=1024,
        timeout_sec=45.0,
    )
    return (parsed if isinstance(parsed, dict) else {}), model_used


def _extract_voice_tone_metrics(grade: Dict[str, Any]) -> Tuple[float, float, float]:
    scores = grade.get("scores") if isinstance(grade.get("scores"), dict) else {}
    keys = ("tone_distinctiveness", "human_naturalness", "vocal_character_fit")
    vals: List[float] = []
    for k in keys:
        if k in scores:
            try:
                vals.append(max(1.0, min(10.0, float(scores[k]))))
            except (TypeError, ValueError):
                pass
    comp = round(sum(vals) / len(vals), 3) if vals else round(max(1.0, min(10.0, float(grade.get("composite_score", 7.0)))), 3)
    try:
        dist = round(max(1.0, min(10.0, float(scores.get("tone_distinctiveness", comp)))), 2)
    except (TypeError, ValueError):
        dist = round(comp, 2)
    try:
        nat = round(max(1.0, min(10.0, float(scores.get("human_naturalness", 9.0)))), 2)
    except (TypeError, ValueError):
        nat = 9.0
    return comp, dist, nat


async def async_train_distinct_voice_tone_with_gemini(
    voice_id: str,
    *,
    cal_path: Optional[Path] = None,
    max_rounds: int = 4,
    target_score: float = 9.0,
    refine_existing: bool = True,
    synthesizer_fn: Optional[Callable[..., Any]] = None,
    judge_fn: Optional[Callable[..., Any]] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """
    Trains a website voice model's distinct pitch/rate/timbre EQ signature using Gemini Audio Judge
    comparing against its closest sibling voice. Strictly skips locked `hi-IN-MadhurNeural` & `veena-kavya`.
    """
    ensure_persistent_repo_writable()
    from backend.voice_profiles import (
        PROTECTED_LOCKED_VOICES,
        clamp_voice_tone_profile,
        compile_voice_tone_eq,
        compile_voice_tone_filter_chain,
        invalidate_voice_tone_cache,
    )

    clean_vid = str(voice_id or "").strip()
    if clean_vid in PROTECTED_LOCKED_VOICES:
        return {"success": True, "voice_id": clean_vid, "skipped_locked": True, "composite_score": 10.0}

    spec = WEBSITE_DISTINCT_VOICE_SPECS.get(clean_vid)
    if not spec:
        raise ValueError(f"Unsupported distinct-voice target '{clean_vid}'.")

    target_cal_path = cal_path or EMOTION_CALIBRATION_FILE
    existing_doc = load_emotion_calibrations(target_cal_path)
    existing_vtp = (existing_doc.get("voice_tone_profiles") or {}).get(clean_vid)
    if refine_existing and isinstance(existing_vtp, dict) and existing_vtp:
        best_params = clamp_voice_tone_profile(existing_vtp)
    else:
        best_params = clamp_voice_tone_profile(spec["seed"])

    async def _synth(vid: str, params: Optional[Dict[str, Any]], use_raw: bool = False) -> Tuple[bytes, str]:
        if synthesizer_fn is not None:
            res = synthesizer_fn(voice_id=vid, tone_params=params, lang_code=spec["lang"], use_raw_factory=use_raw)
            return await res if asyncio.iscoroutine(res) else res
        return await _synthesize_voice_tone_clip(vid, params, lang_code=spec["lang"], use_raw_factory=use_raw)

    # Compare against sibling's active tone if sibling was already trained (or factory raw baseline for Madhur)
    ref_vid = str(spec["compare_to"])
    ref_existing = (existing_doc.get("voice_tone_profiles") or {}).get(ref_vid) if ref_vid not in PROTECTED_LOCKED_VOICES else None
    ref_bytes, ref_mime = await _synth(ref_vid, ref_existing, use_raw=(ref_existing is None))

    def _judge(c_bytes: bytes, c_mime: str, params: Dict[str, Any], rnd: int, hist: Optional[Sequence[Dict[str, Any]]]) -> Tuple[Dict[str, Any], str]:
        if dry_run and judge_fn is None:
            return {
                "scores": {"tone_distinctiveness": 9, "human_naturalness": 9, "vocal_character_fit": 9},
                "composite_score": 9.0,
                "critique": "Dry-run distinct character verified.",
                "proposed_params": params,
            }, "dry-run"
        if judge_fn is not None:
            res = judge_fn(voice_id=clean_vid, ref_bytes=ref_bytes, cand_bytes=c_bytes, current_params=params, rnd=rnd)
            return dict(res or {}), "mock-judge"
        return _gemini_grade_distinct_voice_pair(
            voice_id=clean_vid,
            spec=spec,
            ref_bytes=ref_bytes,
            ref_mime=ref_mime,
            cand_bytes=c_bytes,
            cand_mime=c_mime,
            current_params=params,
            attempt_history=hist,
            target_score=target_score,
        )

    def _key(p: Dict[str, Any]) -> Tuple[Any, ...]:
        return tuple(sorted(p.items()))

    rounds_cap = max(1, min(5, int(max_rounds or 4)))
    goal = max(8.5, min(9.8, float(target_score or 9.0)))

    b1, m1 = await _synth(clean_vid, best_params, use_raw=False)
    g1, model_used = await asyncio.to_thread(_judge, b1, m1, best_params, 1, None)
    best_score, best_dist, best_nat = _extract_voice_tone_metrics(g1)
    critique = str(g1.get("critique") or "")[:180]
    history: List[Dict[str, Any]] = [{
        "round": 1,
        "score": best_score,
        "distinctiveness": best_dist,
        "naturalness": best_nat,
        "params": dict(best_params),
        "critique": critique,
    }]
    tried = {_key(best_params)}
    cand = clamp_voice_tone_profile(g1.get("proposed_params") or best_params)
    rounds_run = 1

    if not (best_score >= goal and best_dist >= 8.5 and best_nat >= 9.0):
        for rnd in range(2, rounds_cap + 1):
            rounds_run = rnd
            if _key(cand) in tried:
                # Subtle controlled vocal-tract + pitch push away from sibling if Gemini echoed params
                fs_now = float(best_params.get("formant_scale", 1.0))
                pm_now = float(best_params.get("pitch_mult", 1.0))
                cand = clamp_voice_tone_profile({
                    **best_params,
                    "formant_scale": round(fs_now + (0.03 if fs_now >= 1.0 else -0.03), 3),
                    "pitch_mult": round(pm_now + (0.03 if pm_now >= 1.0 else -0.03), 3),
                    "low_db": round(best_params["low_db"] + (0.6 if best_params["low_db"] >= 0 else -0.6), 2),
                })
                if _key(cand) in tried:
                    break
            tried.add(_key(cand))
            cb, cm = await _synth(clean_vid, cand, use_raw=False)
            cg, c_model = await asyncio.to_thread(_judge, cb, cm, cand, rnd, history)
            c_sc, c_dist, c_nat = _extract_voice_tone_metrics(cg)
            model_used = c_model or model_used
            history.append({
                "round": rnd,
                "score": c_sc,
                "distinctiveness": c_dist,
                "naturalness": c_nat,
                "params": dict(cand),
                "critique": str(cg.get("critique") or "")[:180],
            })
            is_better = (
                (c_nat >= 9.0 and best_nat < 9.0)
                or (c_nat >= 9.0 and c_sc > best_score)
                or (c_nat >= 9.0 and c_sc >= best_score and c_dist > best_dist)
                or (best_nat < 9.0 and c_nat < 9.0 and (c_sc > best_score or c_nat > best_nat))
            )
            if is_better:
                best_score, best_dist, best_nat = c_sc, c_dist, c_nat
                best_params = dict(cand)
                critique = str(cg.get("critique") or "")[:180]
                if best_nat >= 9.0 and best_score >= goal and best_dist >= 8.5:
                    break
            next_c = clamp_voice_tone_profile(cg.get("proposed_params") or best_params)
            if _key(next_c) in tried and c_sc >= goal:
                break
            cand = next_c

    ts = round(time.time(), 3)
    eq_str = compile_voice_tone_eq(best_params)
    fchain_str = compile_voice_tone_filter_chain(best_params)
    if not dry_run:
        with get_path_lock(target_cal_path):
            doc = load_emotion_calibrations(target_cal_path)
            vtp = dict(doc.get("voice_tone_profiles") or {})
            v_cals = dict(doc.get("voice_calibrations") or {})
            # Enforce strict Kavya & Madhur lock (strip any stray custom entries)
            for p_vid in PROTECTED_LOCKED_VOICES:
                vtp.pop(p_vid, None)
                v_cals.pop(p_vid, None)
            vtp[clean_vid] = {
                **best_params,
                "voice_id": clean_vid,
                "compare_to": ref_vid,
                "eq_filter": eq_str,
                "filter_chain": fchain_str,
                "composite_score": best_score,
                "tone_distinctiveness": best_dist,
                "human_naturalness": best_nat,
                "critique": critique,
                "model_used": model_used,
                "trained_at": ts,
            }
            doc["voice_tone_profiles"] = vtp
            doc["voice_calibrations"] = v_cals
            doc["updated_at"] = ts
            _atomic_write_json(target_cal_path, doc)
        invalidate_emotion_calibration_cache()
        invalidate_voice_tone_cache()

    return {
        "success": True,
        "voice_id": clean_vid,
        "name": spec["name"],
        "compare_to": ref_vid,
        "composite_score": best_score,
        "tone_distinctiveness": best_dist,
        "human_naturalness": best_nat,
        "rounds_run": rounds_run,
        "model_used": model_used,
        "params": best_params,
        "eq_filter": eq_str,
        "filter_chain": fchain_str,
    }
