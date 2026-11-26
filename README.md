# 🌙 Mehfil Voice Studio (महफ़िल वॉइस स्टूडियो)

A 100% local-first, keyless Hindi/Urdu/Hinglish Shayari-to-Speech studio engineered to recite poetry in *taht-ul-lafz* style and export broadcast-mastered MP3 audio (`44100 Hz`, `-16 LUFS`).

---

## ✨ Key Capabilities

1. **Direct Diary Recitation (`Paste Shayari`)**:
   - Recites directly from your raw verse—preserving user line breaks (`\n`) as natural *misra* pauses and blank lines (`\n\n`) as deep *sher* breaks without mutating your written text.
2. **Zero-Latency Background Phonetics & Tri-Script Engine**:
   - In-memory (`< 2ms`) pronunciation lexicon with Unicode NFC normalization, enforcing classical Urdu *nuqtas* (`ज़`, `ख़`, `ग़`, `फ़`, `क़`) and matching each voice actor's native script (Devanagari, Perso-Arabic Urdu, or Hinglish).
3. **Distinct Native Indian Voice Roster & Local Reference Voices**:
   - Features **Jay (`jay-poetic-ai`)** adaptive Shayar, **Dhruv** conditioned reference clone (`backend/voices/dhruv.mp3`), `+ Add Your Voice` local clone uploader, and distinct live Indian neural voices (`hi-IN`, `ur-IN`, `ur-PK`, `en-IN`, `mr-IN`).
4. **12-Emotion Engine + Poet Reciter Styles**:
   - Clean safe-zone prosody + phase-linear EQ coloration and `-16.0 LUFS` pre-normalization so quiet (*Whispering*, *Sad*) vs projected (*Angry*, *Excited*) dynamics shine cleanly without robotic distortion.
5. **7 Broadcast-Mastered Background Soundscapes (`-16 LUFS`)**:
   - **Acoustic Guitar**, **Bansuri Flute**, **Midnight Rain**, **Soft Mehfil Piano**, **Sitar & Tanpura**, **Dard Sarangi**, and **Santoor Twilight** with smooth `-4.5 dB` auto-ducking.

---

## 🚀 Quickstart

1. **Install Dependencies** (FFmpeg must also be installed on PATH):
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

3. **Open the Studio**:
   Navigate to [http://127.0.0.1:8000](http://127.0.0.1:8000).
