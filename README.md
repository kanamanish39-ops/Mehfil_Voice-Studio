# 🌙 Mehfil Voice Studio (महफ़िल वॉइस स्टूडियो)

A dedicated local Hindi/Urdu Shayari-to-Speech studio engineered to recite poetry like an emotional human Shayar (*taht-ul-lafz* style) and export ready-to-use MP3 audio for Instagram Reels & YouTube Shorts.

---

## ✨ Features

1. **Hinglish-to-Devanagari Transliteration**:
   - Paste Hinglish (e.g. `meri muskan ke peeche bhi ek raaz hai...`), and it automatically transliterates to authentic Devanagari script.
2. **Authentic Urdu Nuqta & Talaffuz Dictionary**:
   - Enforces nuqtas (`ज़`, `ख़`, `ग़`, `फ़`, `क़`) on classic vocabulary: `राज़`, `जज़्बात`, `ज़िद`, `ज़रूर`, `ज़िंदगी`, `नज़र`, `इंतज़ार`, `ग़ज़ल`, `ख़ुद`, `ख़ामोशी`, `ख़्वाब`, `ख़याल`, `ख़ुदा`, `ग़ुरूर`, `ग़म`, `ग़लत`, `दफ़न`, `फ़िक्र`, `अफ़सोस`, `वफ़ा`, `हैं`, `मैं`, `यहाँ`, `नहीं`.
3. **Pacing & Couplet Splitter (Waqfa Engine)**:
   - Line-by-line synthesis so the voice softens naturally at the end of every line.
   - Exact emotional pauses via `pydub`:
     - **450ms** suspense pause after the first line of a couplet (*misra-e-oola*).
     - **1100ms (1.1s)** deep emotional pause between couplets (*shers*).
4. **Dual Voice Engine**:
   - **Default (Free & Unlimited)**: Edge-TTS `hi-IN-MadhurNeural` (Male) and `hi-IN-SwaraNeural` (Female).
   - **Optional (Sarvam AI Bulbul v2)**: Real-time high-fidelity Indian speech with `abhilash` and `karun` voices.
5. **Cinematic Ambient Piano Mixer**:
   - Synthesizes a warm, melancholic procedural ambient piano/pad track in D minor.
   - Mixes at `-18 dB` under the voiceover with a **1-second intro swell** and a **2-second smooth fade-out**.
6. **Instagram Reels Ready**:
   - Clean MP3 export (`shayari_voiceover.mp3`) with waveform preview.

---

## 🚀 Quickstart

1. **Install Dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

2. **Start the Studio**:
   ```bash
   python main.py
   ```
   Or:
   ```bash
   uvicorn main:app --host 127.0.0.1 --port 8000 --reload
   ```

3. **Open the Studio in Browser**:
   Navigate to [http://127.0.0.1:8000](http://127.0.0.1:8000).
