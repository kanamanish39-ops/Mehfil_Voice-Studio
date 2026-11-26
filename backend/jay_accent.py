"""
Compatibility Linguistic Helpers for Jay & Poetic Text Processing
=================================================================
Delegates Devanagari nuqta, izafat, and natural schwa handling cleanly to
backend.reader_accent without artificial rubberband formant shifting or EQ warping.
"""

from pydub import AudioSegment

from backend.reader_accent import (
    apply_hindi_broadcast_talaffuz,
    IZAFAT_SMOOTHING_PATTERNS,
    EDGE_HINDI_SCHWA_RULES,
)

IZAFAT_SMOOTHING = [(p.pattern, r) for p, r in IZAFAT_SMOOTHING_PATTERNS]
SCHWA_DELETION_RULES = [(p.pattern, r) for p, r in EDGE_HINDI_SCHWA_RULES]


def apply_jay_accent_phonetics(text: str, **kwargs) -> str:
    """Applies clean Hindi broadcast talaffuz, nuqtas, and izafat smoothing."""
    return apply_hindi_broadcast_talaffuz(text, for_xtts=False)


def apply_jay_acoustic_voice_signature(segment: AudioSegment, **kwargs) -> AudioSegment:
    """
    Applies Jay's clean 44.1kHz chest-resonance EQ (equalizer=f=165:t=q:w=1.1:g=3.2,
    treble=g=-1.5:f=4500) via shared voice_profiles helper (zero asetrate distortion).
    """
    from backend.voice_profiles import apply_voice_profile_acoustic_signature
    return apply_voice_profile_acoustic_signature(segment, {"id": "jay-poetic-ai"}, **kwargs)


apply_jay_vocal_warmth = apply_jay_acoustic_voice_signature
