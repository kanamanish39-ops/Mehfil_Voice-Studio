import sys
import tempfile
import unittest
import unicodedata
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import main
from backend import ime_predictor, phonetic_memory


class TestHindustaniKeyboardIME(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp_dir.name)
        self._orig_mem_json = phonetic_memory.MEMORY_FILE
        self._orig_mem_db = phonetic_memory.MEMORY_DB_FILE
        phonetic_memory.MEMORY_FILE = self.tmp_path / "pronunciation_memory.json"
        phonetic_memory.MEMORY_DB_FILE = self.tmp_path / "pronunciation_memory.db"
        phonetic_memory._MEMORY_CACHE = None
        ime_predictor.invalidate_ime_predictor_cache()
        self.client = TestClient(main.app)

    def tearDown(self) -> None:
        phonetic_memory.MEMORY_FILE = self._orig_mem_json
        phonetic_memory.MEMORY_DB_FILE = self._orig_mem_db
        phonetic_memory._MEMORY_CACHE = None
        ime_predictor.invalidate_ime_predictor_cache()
        self.tmp_dir.cleanup()

    def test_01_tier2_nuqta_hindi_and_urdu_predictions_sub30ms(self) -> None:
        """Hindi & Urdu poetic words return accurate NFC nuqta/Nastaliq predictions quickly."""
        cases = [
            ("ghazal", "hi", "ग़ज़ल"),
            ("khamoshi", "hi", "ख़ामोशी"),
            ("fariyaad", "hi", "फ़रियाद"),
            ("waqt", "hi", "वक़्त"),
            ("waqt", "ur", "وقت"),
            ("ghazal", "ur", "غزل"),
            ("khamoshi", "ur", "خاموشی"),
            ("ख़ा", "hi", "ख़ाक"),
            ("وق", "ur", "وقت"),
        ]
        # Warm index once before measuring response latencies
        self.client.get("/api/ime/lexicon-bundle")

        for token, script, expected_word in cases:
            res = self.client.post("/api/ime/predict", json={
                "token": token,
                "context_before": "",
                "script": script,
                "limit": 5,
            })
            self.assertEqual(res.status_code, 200, res.text)
            data = res.json()
            self.assertTrue(data["success"])
            self.assertLess(data["elapsed_ms"], 30.0, f"Latency too high for {token}/{script}: {data['elapsed_ms']}ms")
            words = [s["word"] for s in data["suggestions"]]
            self.assertIn(expected_word, words, f"Missing {expected_word} in {words} for {token}/{script}")
            for w in words:
                self.assertEqual(w, unicodedata.normalize("NFC", w), f"Non-NFC output: {w!r}")

        # Verify classic Hindi khamoshi ordering (#1 ख़ामोशी before undotted खामोशी)
        r_kh = self.client.post("/api/ime/predict", json={"token": "khamoshi", "script": "hi", "limit": 5}).json()
        kh_words = [s["word"] for s in r_kh["suggestions"]]
        self.assertEqual(kh_words[0], "ख़ामोशी")
        self.assertIn("खामोशी", kh_words)

    def test_02_tier1_pronunciation_memory_priority_and_cache_invalidation(self) -> None:
        """Saved Pronunciation Memory rule always surfaces as Tier 1 candidate #1 immediately."""
        phonetic_memory.save_memory_rule(
            original_word="customshair",
            verified_phonetic="क़सीदा",
            rule_note="User Priority Memory",
            voice_locale="hi-IN",
        )
        res = self.client.post("/api/ime/predict", json={"token": "customshair", "script": "hi", "limit": 5})
        self.assertEqual(res.status_code, 200)
        sugs = res.json()["suggestions"]
        self.assertGreaterEqual(len(sugs), 1)
        self.assertEqual(sugs[0]["word"], "क़सीदा")
        self.assertEqual(sugs[0]["tier"], 1)
        self.assertEqual(sugs[0]["source"], "pronunciation_memory")

    def test_03_izafat_and_next_word_poetic_completions(self) -> None:
        """Typing दर्द-ए- or دردِ surfaces classical izafat completions in Hindi & Urdu."""
        res_hi = self.client.post("/api/ime/predict", json={
            "token": "",
            "context_before": "दर्द-ए-",
            "script": "hi",
            "limit": 5,
        }).json()
        self.assertTrue(res_hi["is_izafat_context"])
        hi_words = [s["word"] for s in res_hi["suggestions"]]
        self.assertIn("दिल", hi_words)
        self.assertIn("ग़म", hi_words)

        res_ur = self.client.post("/api/ime/predict", json={
            "token": "",
            "context_before": "دردِ ",
            "script": "ur",
            "limit": 5,
        }).json()
        self.assertTrue(res_ur["is_izafat_context"])
        ur_words = [s["word"] for s in res_ur["suggestions"]]
        self.assertIn("دل", ur_words)
        self.assertIn("غم", ur_words)

    def test_04_tier3_fallback_and_lexicon_bundle_endpoint(self) -> None:
        """Unseen Roman words fall back cleanly to NFC Devanagari/Urdu & bundle returns trie data."""
        res_fb = self.client.post("/api/ime/predict", json={
            "token": "khamoshiyaan",
            "script": "hi",
            "limit": 5,
        }).json()
        self.assertGreaterEqual(len(res_fb["suggestions"]), 1)
        self.assertEqual(res_fb["suggestions"][0]["word"], unicodedata.normalize("NFC", res_fb["suggestions"][0]["word"]))

        bundle = self.client.get("/api/ime/lexicon-bundle").json()
        self.assertTrue(bundle["success"])
        self.assertGreater(len(bundle["hi"]), 500)
        self.assertGreater(len(bundle["ur"]), 500)
        self.assertIn("दर्द-ए", bundle["izafat_hi"])
        self.assertIn("دردِ", bundle["izafat_ur"])

    def test_05_frontend_layouts_nuqta_urdu_letters_and_zero_blur_wiring(self) -> None:
        """Frontend includes full Devanagari nuqta row, full Urdu letters, Aerab, toggles, and focus guard."""
        html = (ROOT_DIR / "static" / "index.html").read_text(encoding="utf-8")
        js = (ROOT_DIR / "static" / "ime_keyboard.js").read_text(encoding="utf-8")
        css = (ROOT_DIR / "static" / "style.css").read_text(encoding="utf-8")

        self.assertIn("ime_keyboard.js", html)
        self.assertIn("stageImeDock", html)
        self.assertIn("mainImeDock", html)
        self.assertIn("Predictions Only", html)
        self.assertIn("HindustaniKeyboardIME.setMode", html)

        # Every Hindi nuqta consonant
        for ch in ("क़", "ख़", "ग़", "ज़", "ड़", "ढ़", "फ़", "य़"):
            self.assertIn(ch, js)

        # Every Urdu alphabet character explicitly specified
        for ch in "ابپتٹثجچحخدڈذرڑزژسشصضطظعغفقکگلمنںوہھءیے":
            self.assertIn(ch, js, f"Missing Urdu key: {ch}")

        # Focus-preservation guard on every key/chip
        self.assertIn('onmousedown="event.preventDefault()"', js)
        self.assertIn('.normalize("NFC")', js)
        self.assertIn(".ime-dock", css)
        # Scroll chaining & non-clipped docked IME CSS invariants
        self.assertRegex(css, r"\.poetry-editor\s*\{[^}]*overscroll-behavior:\s*auto;")
        self.assertNotIn("background-attachment: fixed", css)
        self.assertRegex(css, r"\.ime-dock-main-compact\s*\{[^}]*max-height:\s*none;")
        self.assertIn("overscroll-contain", html)
        # Resizable, full-width fill, and character-type differentiation invariants
        self.assertIn(".ime-key-row-fill", css)
        self.assertIn(".ime-key-conjunct", css)
        self.assertIn(".ime-key-sign", css)
        self.assertIn(".ime-key-ur-special", css)
        self.assertIn("data-ime-resize-handle", html)
        self.assertIn("HindustaniKeyboardIME.stepSize", html)
        self.assertIn('id="illuminatedFolioShell" class="w-full flex flex-col', html)
        self.assertNotIn("max-w-[920px]", html)

    def test_06_dom_flows_focus_caret_hindi_urdu_modes_and_shortcuts(self) -> None:
        """Executes static/ime_keyboard.js in a Node DOM VM verifying all 4 interactive IME flows."""
        import subprocess
        script = r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

function makeEl(tag, id) {
  const listeners = {};
  const attrs = {};
  const classes = new Set();
  const el = {
    tagName: tag.toUpperCase(),
    id: id || '',
    value: '',
    selectionStart: 0,
    selectionEnd: 0,
    style: {},
    dataset: {},
    innerHTML: '',
    classList: {
      add: (...cs) => cs.forEach(c => classes.add(c)),
      remove: (...cs) => cs.forEach(c => classes.delete(c)),
      toggle: (c, force) => {
        if (force === true) classes.add(c);
        else if (force === false) classes.delete(c);
        else classes.has(c) ? classes.delete(c) : classes.add(c);
      },
      contains: (c) => classes.has(c),
    },
    setAttribute: (k, v) => { attrs[k] = String(v); },
    getAttribute: (k) => attrs[k] ?? null,
    addEventListener: (ev, fn) => { (listeners[ev] = listeners[ev] || []).push(fn); },
    dispatchEvent: (ev) => {
      ev.target = ev.target || el;
      ev.preventDefault = ev.preventDefault || (() => { ev.defaultPrevented = true; });
      ev.stopPropagation = ev.stopPropagation || (() => { ev.propagationStopped = true; });
      (listeners[ev.type] || []).forEach(fn => fn(ev));
    },
    focus: () => { doc.activeElement = el; el.dispatchEvent({ type: 'focus' }); },
    blur: () => { if (doc.activeElement === el) doc.activeElement = doc.body; el.dispatchEvent({ type: 'blur' }); },
    setSelectionRange: (s, e) => { el.selectionStart = s; el.selectionEnd = e; },
    contains: (other) => other === el,
    querySelector: (sel) => (el._qMap && el._qMap[sel]) || null,
  };
  return el;
}

const byId = {
  modalLyricsBox: makeEl('textarea', 'modalLyricsBox'),
  rawInput: makeEl('textarea', 'rawInput'),
  convertedHindiText: makeEl('textarea', 'convertedHindiText'),
  convertedUrduText: makeEl('textarea', 'convertedUrduText'),
  hinglishConvertedPane: makeEl('div', 'hinglishConvertedPane'),
  reciteScriptUrdu: makeEl('input', 'reciteScriptUrdu'),
  'scriptModeBtn-keep_original': makeEl('button', 'scriptModeBtn-keep_original'),
  'scriptModeBtn-hinglish': makeEl('button', 'scriptModeBtn-hinglish'),
  stageImeDock: makeEl('div', 'stageImeDock'),
  mainImeDock: makeEl('div', 'mainImeDock'),
  'stageScriptBtn-urdu': makeEl('button', 'stageScriptBtn-urdu'),
  'stageScriptBtn-hindi': makeEl('button', 'stageScriptBtn-hindi'),
};
const mainDockListeners = {};
const _origMainAdd = byId.mainImeDock.addEventListener;
byId.mainImeDock.addEventListener = (ev, fn) => {
  (mainDockListeners[ev] = mainDockListeners[ev] || []).push(fn);
  _origMainAdd(ev, fn);
};
const mainSubs = setupDock(byId.mainImeDock, 'main');

function setupDock(dock, handleKey) {
  dock.classList.add('hidden');
  dock._rect = { left: 100, top: 200, width: 520, height: 220 };
  dock.getBoundingClientRect = () => ({
    left: dock.style.left ? parseFloat(dock.style.left) : dock._rect.left,
    top: dock.style.top ? parseFloat(dock.style.top) : dock._rect.top,
    width: dock.style.width ? parseFloat(dock.style.width) : dock._rect.width,
    height: dock._rect.height,
  });
  const pred = makeEl('div');
  const keys = makeEl('div');
  const hiB = makeEl('button');
  const urB = makeEl('button');
  const handle = makeEl('div');
  handle.setAttribute('data-ime-drag-handle', handleKey);
  const resetBtn = makeEl('button');
  resetBtn.setAttribute('data-ime-reset-pos', handleKey);
  resetBtn.classList.add('hidden');
  const resizeHandle = makeEl('div');
  resizeHandle.setAttribute('data-ime-resize-handle', handleKey);
  const resetSizeBtn = makeEl('button');
  resetSizeBtn.setAttribute('data-ime-reset-size', handleKey);
  resetSizeBtn.classList.add('hidden');
  const sizeLabel = makeEl('span');
  sizeLabel.setAttribute('data-ime-size-label', handleKey);
  dock._qMap = {
    '[data-ime-pred-bar]': pred,
    '[data-ime-keys-wrap]': keys,
    "[data-ime-script-btn='hi']": hiB,
    "[data-ime-script-btn='ur']": urB,
    [`[data-ime-drag-handle="${handleKey}"]`]: handle,
    '.ime-dock-topbar': handle,
    [`[data-ime-reset-pos="${handleKey}"]`]: resetBtn,
    [`[data-ime-resize-handle="${handleKey}"]`]: resizeHandle,
    [`[data-ime-reset-size="${handleKey}"]`]: resetSizeBtn,
    [`[data-ime-size-label="${handleKey}"]`]: sizeLabel,
  };
  return { pred, keys, hiB, urB, handle, resetBtn, resizeHandle, resetSizeBtn, sizeLabel };
}
const stageSubs = setupDock(byId.stageImeDock, 'stage');
byId['scriptModeBtn-keep_original'].setAttribute('aria-pressed', 'true');
byId.hinglishConvertedPane.classList.add('hidden');

const docListeners = {};
const modeBtns = ['on', 'predictions_only', 'off'].map(m => {
  const b = makeEl('button');
  b.setAttribute('data-ime-mode', m);
  return b;
});

const doc = {
  body: makeEl('body', 'body'),
  activeElement: null,
  getElementById: (id) => byId[id] || null,
  querySelectorAll: (sel) => sel === '[data-ime-mode]' ? modeBtns : [],
  addEventListener: (ev, fn) => { (docListeners[ev] = docListeners[ev] || []).push(fn); },
};
doc.body.contains = () => true;
doc.activeElement = doc.body;

const mockBundle = {
  success: true,
  hi: [
    { w: 'ग़ज़ल', r: 'ghazal', a: ['ghazal', 'gazal'], t: 2, s: 1000, n: 'nuqta' },
    { w: 'ख़ामोशी', r: 'khamoshi', a: ['khamoshi', 'khaamoshi'], t: 2, s: 1000, n: 'nuqta' },
    { w: 'ख़ामोश', r: 'khamosh', a: ['khamosh'], t: 2, s: 900, n: 'nuqta' },
    { w: 'ख़ाक', r: 'khaak', a: ['khaak'], t: 2, s: 900, n: 'nuqta' },
    { w: 'दिल', r: 'dil', a: ['dil'], t: 2, s: 950, n: 'core' },
  ],
  ur: [
    { w: 'وقت', v: 'وَقْت', r: 'waqt', a: ['waqt'], t: 2, s: 1000, n: 'nuqta' },
    { w: 'غزل', v: 'غَزَل', r: 'ghazal', a: ['ghazal'], t: 2, s: 950, n: 'nuqta' },
  ],
  memory_rules: [],
  izafat_hi: { 'दर्द-ए': ['दिल', 'ग़म', 'तन्हाई'] },
  izafat_ur: { 'دردِ': ['دل', 'غم', 'تنہائی'] },
  next_hi: {},
  next_ur: {},
};

const ls = {};
const winListeners = {};
const sandbox = {
  window: null,
  innerWidth: 1200,
  innerHeight: 800,
  document: doc,
  localStorage: {
    getItem: k => ls[k] ?? null,
    setItem: (k, v) => { ls[k] = String(v); },
    removeItem: k => { delete ls[k]; },
  },
  addEventListener: (ev, fn) => { (winListeners[ev] = winListeners[ev] || []).push(fn); },
  Event: class { constructor(type, opts) { this.type = type; Object.assign(this, opts); } },
  fetch: async (url) => ({ ok: true, json: async () => url.includes('bundle') ? mockBundle : { success: true, suggestions: [] } }),
  setTimeout, clearTimeout,
  console,
};
sandbox.window = sandbox;
vm.runInNewContext(fs.readFileSync('static/ime_keyboard.js', 'utf8'), sandbox);

(async () => {
  (docListeners['DOMContentLoaded'] || []).forEach(fn => fn());
  await new Promise(r => setTimeout(r, 30));
  const IME = sandbox.HindustaniKeyboardIME;
  const modalBox = byId.modalLyricsBox;

  // Flow 1: Hindi focus auto-opens dock + ghazal Space commit + virtual key prefix completion
  modalBox.focus();
  assert.strictEqual(byId.stageImeDock.classList.contains('hidden'), false);
  assert.strictEqual(byId.stageImeDock.getAttribute('dir'), 'ltr');
  assert.ok(stageSubs.keys.innerHTML.includes('क़') && stageSubs.keys.innerHTML.includes('फ़'));

  modalBox.value = 'ghazal';
  modalBox.setSelectionRange(6, 6);
  modalBox.dispatchEvent({ type: 'input' });
  const evSpace = { type: 'keydown', key: ' ', ctrlKey: false, metaKey: false, shiftKey: false };
  modalBox.dispatchEvent(evSpace);
  assert.strictEqual(evSpace.defaultPrevented, true);
  assert.strictEqual(modalBox.value, 'ग़ज़ल ');
  assert.strictEqual(doc.activeElement, modalBox);

  IME.insertChar('stage', 'ख़');
  IME.insertChar('stage', 'ा');
  const st1 = IME.getState('stage');
  assert.ok(st1.predictions.some(p => p.word === 'ख़ाक'));
  IME.commitCandidate('stage', 0, { appendSpace: true });
  assert.strictEqual(doc.activeElement, modalBox);

  // Flow 2: Urdu mode -> dir="rtl" + Aerab strip toggle + waqt Enter commit
  IME.setDockScript('stage', 'ur');
  modalBox.value = 'waqt';
  modalBox.setSelectionRange(4, 4);
  modalBox.dispatchEvent({ type: 'input' });
  assert.strictEqual(byId.stageImeDock.getAttribute('dir'), 'rtl');
  assert.strictEqual(modalBox.getAttribute('dir'), 'rtl');
  assert.ok(stageSubs.keys.innerHTML.includes('اعراب') && stageSubs.keys.innerHTML.includes('ے'));
  const evEnter = { type: 'keydown', key: 'Enter', ctrlKey: false, metaKey: false, shiftKey: false };
  modalBox.dispatchEvent(evEnter);
  assert.strictEqual(modalBox.value, 'وقت');
  IME.toggleAerab('stage');
  assert.ok(!stageSubs.keys.innerHTML.includes('ime-aerab-row'));
  IME.toggleAerab('stage');
  assert.ok(stageSubs.keys.innerHTML.includes('ime-aerab-row'));

  // Flow 3: Predictions Only vs Off
  IME.setMode('predictions_only');
  assert.strictEqual(byId.stageImeDock.classList.contains('hidden'), false);
  assert.strictEqual(stageSubs.keys.classList.contains('hidden'), true);
  assert.strictEqual(stageSubs.pred.classList.contains('hidden'), false);
  IME.setMode('off');
  assert.strictEqual(byId.stageImeDock.classList.contains('hidden'), true);

  // Flow 4: Mid-sentence cursor insertion + Backspace + NFC nuqta + Esc dismissal
  IME.setMode('on');
  IME.setDockScript('stage', 'hi');
  modalBox.value = 'मेरी ग़ज़ल अधूरी है';
  const insertAt = 'मेरी ग़ज़ल '.length;
  modalBox.setSelectionRange(insertAt, insertAt);
  IME.insertChar('stage', 'न');
  IME.insertChar('stage', 'य');
  IME.insertChar('stage', 'ी');
  IME.insertChar('stage', ' ');
  assert.strictEqual(modalBox.value, 'मेरी ग़ज़ल नयी अधूरी है');
  assert.strictEqual(modalBox.selectionStart, insertAt + 4);
  IME.backspace('stage');
  IME.backspace('stage');
  assert.strictEqual(modalBox.value, 'मेरी ग़ज़ल नयअधूरी है');

  // Combining nuqta preserves canonical NFC sequence and updates caret accurately before 'दम'
  modalBox.value = 'कदम';
  modalBox.setSelectionRange(1, 1);
  IME.insertChar('stage', '\u093C');
  assert.strictEqual(modalBox.value, 'क़दम'.normalize('NFC'));
  assert.strictEqual(modalBox.selectionStart, 2);
  IME.insertChar('stage', 'ी');
  assert.strictEqual(modalBox.value, 'क़ीदम'.normalize('NFC'));
  assert.strictEqual(modalBox.selectionStart, 3);

  modalBox.value = 'ghazal';
  modalBox.setSelectionRange(6, 6);
  modalBox.dispatchEvent({ type: 'input' });
  const evEsc = { type: 'keydown', key: 'Escape' };
  modalBox.dispatchEvent(evEsc);
  assert.strictEqual(evEsc.defaultPrevented, true);
  assert.strictEqual(modalBox.value, 'ghazal');

  // Flow 5: Movable Drag, Viewport Clamping, Zero Focus Loss, Persistence & 📌 Dock Reset
  const mDown = { type: 'mousedown', button: 0, clientX: 150, clientY: 220, target: stageSubs.handle };
  stageSubs.handle.dispatchEvent(mDown);
  assert.strictEqual(mDown.defaultPrevented, true, 'Dragging top bar must not steal textarea focus');
  assert.strictEqual(byId.stageImeDock.classList.contains('is-dragging'), true);
  assert.strictEqual(byId.stageImeDock.classList.contains('is-floating'), true);
  assert.strictEqual(stageSubs.resetBtn.classList.contains('hidden'), false, 'Dock reset button must appear when floating');

  // Drag well past bottom-right corner -> verify viewport bounds clamping
  (winListeners['mousemove'] || []).forEach(fn => fn({ type: 'mousemove', clientX: 4000, clientY: 3000 }));
  (winListeners['mouseup'] || []).forEach(fn => fn({ type: 'mouseup' }));
  assert.strictEqual(byId.stageImeDock.classList.contains('is-dragging'), false);
  assert.strictEqual(doc.activeElement, modalBox, 'Focus must remain in modalLyricsBox after drag');
  const clampedX = parseInt(byId.stageImeDock.style.left, 10);
  const clampedY = parseInt(byId.stageImeDock.style.top, 10);
  assert.ok(clampedX >= 8 && clampedX <= 1200 - 520 - 8, `Expected clamped X, got ${clampedX}`);
  assert.ok(clampedY >= 8 && clampedY <= 800 - 220 - 8, `Expected clamped Y, got ${clampedY}`);
  assert.ok(ls.mehfil_ime_pos_stage, 'Position must persist in localStorage');

  // Drag within normal bounds (e.g., move left + up) & reset via resetPosition
  const mDown2 = { type: 'mousedown', button: 0, clientX: 500, clientY: 400, target: stageSubs.handle };
  stageSubs.handle.dispatchEvent(mDown2);
  (winListeners['mousemove'] || []).forEach(fn => fn({ type: 'mousemove', clientX: 300, clientY: 250 }));
  (winListeners['mouseup'] || []).forEach(fn => fn({ type: 'mouseup' }));
  assert.strictEqual(IME.getState('stage').floatingPos.x, clampedX - 200);
  assert.strictEqual(IME.getState('stage').floatingPos.y, clampedY - 150);

  IME.resetPosition('stage');
  assert.strictEqual(byId.stageImeDock.classList.contains('is-floating'), false);
  assert.strictEqual(byId.stageImeDock.style.position, '');
  assert.strictEqual(stageSubs.resetBtn.classList.contains('hidden'), true);
  assert.strictEqual(ls.mehfil_ime_pos_stage, undefined, 'Resetting dock clears saved position');

  // Flow 6: Clicking Keyboard: On before focus + Hinglish Keep Original split opens #mainImeDock + all keys insert cleanly
  const byId2 = {
    modalLyricsBox: makeEl('textarea', 'modalLyricsBox'),
    rawInput: makeEl('textarea', 'rawInput'),
    convertedHindiText: makeEl('textarea', 'convertedHindiText'),
    convertedUrduText: makeEl('textarea', 'convertedUrduText'),
    hinglishConvertedPane: makeEl('div', 'hinglishConvertedPane'),
    reciteScriptUrdu: makeEl('input', 'reciteScriptUrdu'),
    'scriptModeBtn-keep_original': makeEl('button', 'scriptModeBtn-keep_original'),
    'scriptModeBtn-hinglish': makeEl('button', 'scriptModeBtn-hinglish'),
    stageImeDock: makeEl('div', 'stageImeDock'),
    mainImeDock: makeEl('div', 'mainImeDock'),
  };
  const mainSubs2 = setupDock(byId2.mainImeDock, 'main');
  setupDock(byId2.stageImeDock, 'stage');
  byId2.rawInput.value = 'Tum agar raadha ho';
  byId2.rawInput.setSelectionRange(18, 18);
  byId2.hinglishConvertedPane.classList.remove('hidden');
  byId2['scriptModeBtn-keep_original'].setAttribute('aria-pressed', 'true');

  const freshLs = {};
  const freshDocListeners = {};
  const doc2 = {
    body: makeEl('body', 'body'),
    activeElement: null,
    getElementById: (id) => byId2[id] || null,
    querySelectorAll: (sel) => sel === '[data-ime-mode]' ? modeBtns : [],
    addEventListener: (ev, fn) => { (freshDocListeners[ev] = freshDocListeners[ev] || []).push(fn); },
  };
  doc2.body.contains = () => true;
  doc2.activeElement = doc2.body;
  // Rebind textarea focus helper inside Flow 6 to update doc2.activeElement
  ['rawInput', 'convertedHindiText', 'convertedUrduText', 'modalLyricsBox'].forEach(k => {
    const t = byId2[k];
    t.focus = () => { doc2.activeElement = t; t.dispatchEvent({ type: 'focus' }); };
    t.blur = () => { if (doc2.activeElement === t) doc2.activeElement = doc2.body; t.dispatchEvent({ type: 'blur' }); };
  });
  const winListeners2 = {};
  const sandbox2 = {
    ...sandbox,
    window: null,
    localStorage: {
      getItem: k => freshLs[k] ?? null,
      setItem: (k, v) => { freshLs[k] = String(v); },
      removeItem: k => { delete freshLs[k]; },
    },
    addEventListener: (ev, fn) => { (winListeners2[ev] = winListeners2[ev] || []).push(fn); },
    document: doc2,
  };
  sandbox2.window = sandbox2;
  vm.runInNewContext(fs.readFileSync('static/ime_keyboard.js', 'utf8'), sandbox2);
  (freshDocListeners['DOMContentLoaded'] || []).forEach(fn => fn());
  await new Promise(r => setTimeout(r, 20));
  const IME2 = sandbox2.HindustaniKeyboardIME;

  // Clicking "Keyboard: On" before focusing any textarea must open #mainImeDock and focus #rawInput
  IME2.setMode('on');
  assert.strictEqual(byId2.mainImeDock.classList.contains('hidden'), false, 'setMode(on) must open mainImeDock even without prior focus');
  assert.strictEqual(doc2.activeElement, byId2.rawInput, 'setMode(on) must focus primary editor');
  assert.ok(mainSubs2.keys.innerHTML.includes('ख़') && mainSubs2.keys.innerHTML.includes('Space'), 'Full virtual keyboard keys must render');

  // Clicking a gap inside #mainImeDock must call preventDefault() so textarea keeps focus
  const gapDown = { type: 'mousedown', target: byId2.mainImeDock };
  byId2.mainImeDock.dispatchEvent(gapDown);
  assert.strictEqual(gapDown.defaultPrevented, true, 'Gap mousedown on dock must prevent focus loss');

  // Physical Space in Keep Original Hinglish split keeps Roman text intact while virtual keys insert Hindi
  const passiveSpace = { type: 'keydown', key: ' ', ctrlKey: false, metaKey: false, shiftKey: false };
  byId2.rawInput.dispatchEvent(passiveSpace);
  assert.notStrictEqual(passiveSpace.defaultPrevented, true, 'Keep Original Roman split typing should not hijack physical Space');
  IME2.insertChar('main', 'ख़');
  assert.ok(byId2.rawInput.value.endsWith('ख़'), 'Virtual key must insert directly into #rawInput');

  // Also test ALL 85 Hindi & 63 Urdu virtual keys parse and execute cleanly
  function decodeHtml(s) {
    return s.replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&lt;/g, '<').replace(/&gt;/g, '>');
  }
  for (const sc of ['hi', 'ur']) {
    IME2.setDockScript('main', sc);
    const html = mainSubs2.keys.innerHTML;
    const onclicks = [...html.matchAll(/onclick="([^"]+)"/g)].map(m => decodeHtml(m[1]));
    assert.ok(onclicks.length >= 60);
    for (const code of onclicks) {
      if (code.includes('toggleAerab') || code.includes('enter')) continue;
      byId2.rawInput.value = '';
      byId2.rawInput.setSelectionRange(0, 0);
      vm.runInNewContext(code, sandbox2);
      if (code.includes('insertChar')) {
        assert.ok(byId2.rawInput.value.length > 0, `Virtual key failed: ${code}`);
      }
    }
  }

  // Flow 7: Resizable keyboard (drag corner + stepSize + resetSize) + full-fit & type-class badges
  IME2.setDockScript('main', 'hi');
  const hiHtml = mainSubs2.keys.innerHTML;
  assert.ok(hiHtml.includes('ime-key-row-fill'), 'Hindi keys must stretch evenly across free space');
  assert.ok(hiHtml.includes('ime-key-nuqta') && hiHtml.includes('ime-key-vowel') && hiHtml.includes('ime-key-matra') && hiHtml.includes('ime-key-sign') && hiHtml.includes('ime-key-core') && hiHtml.includes('ime-key-conjunct') && hiHtml.includes('ime-key-punct'), 'Hindi layout must distinguish all 7 character types');

  IME2.setDockScript('main', 'ur');
  const urHtml = mainSubs2.keys.innerHTML;
  assert.ok(urHtml.includes('ime-key-row-fill'), 'Urdu keys must stretch evenly across free space');
  assert.ok(urHtml.includes('ime-key-core') && urHtml.includes('ime-key-ur-special') && urHtml.includes('ime-key-vowel') && urHtml.includes('ime-key-aerab') && urHtml.includes('ime-key-punct'), 'Urdu layout must distinguish all 5 character types');

  // Step size up & drag corner handle without losing editor focus
  byId2.rawInput.focus();
  const sz1 = IME2.stepSize('main', 0.2);
  assert.strictEqual(sz1.scale, 1.2);
  assert.strictEqual(byId2.mainImeDock.style['--ime-key-h'], '36px');
  assert.strictEqual(mainSubs2.sizeLabel.textContent, '120%');
  assert.strictEqual(mainSubs2.resetSizeBtn.classList.contains('hidden'), false);
  assert.strictEqual(doc2.activeElement, byId2.rawInput, 'stepSize must keep focus inside active textarea');

  // Corner resize drag adjusts both width and scale cleanly via mousemove/mouseup
  const rDown = { type: 'mousedown', button: 0, clientX: 500, clientY: 300, target: mainSubs2.resizeHandle };
  mainSubs2.resizeHandle.dispatchEvent(rDown);
  assert.strictEqual(rDown.defaultPrevented, true, 'Resize handle must not steal textarea focus');
  assert.strictEqual(byId2.mainImeDock.classList.contains('is-resizing'), true);
  (winListeners2['mousemove'] || []).forEach(fn => fn({ type: 'mousemove', clientX: 560, clientY: 344 }));
  (winListeners2['mouseup'] || []).forEach(fn => fn({ type: 'mouseup' }));
  assert.strictEqual(byId2.mainImeDock.classList.contains('is-resizing'), false);
  assert.strictEqual(byId2.mainImeDock.style.width, '640px');
  assert.strictEqual(doc2.activeElement, byId2.rawInput, 'Drag-resize end must keep focus in active textarea');
  IME2.setSize('main', 740, 1.3);
  assert.strictEqual(byId2.mainImeDock.style.width, '740px');
  assert.strictEqual(byId2.mainImeDock.style['--ime-key-h'], '39px');
  assert.ok(freshLs.mehfil_ime_size_main, 'Custom size must persist in localStorage');

  IME2.resetSize('main');
  assert.strictEqual(byId2.mainImeDock.style.width, '');
  assert.strictEqual(mainSubs2.sizeLabel.textContent, '100%');
  assert.strictEqual(mainSubs2.resetSizeBtn.classList.contains('hidden'), true);
  assert.strictEqual(freshLs.mehfil_ime_size_main, undefined, 'Resetting size clears saved storage');

  console.log('DOM_IME_FLOWS_OK');
})();
"""
        tmp_js = self.tmp_path / "verify_ime_dom.js"
        tmp_js.write_text(script, encoding="utf-8")
        proc = subprocess.run(["node", str(tmp_js)], cwd=str(ROOT_DIR), capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout}\nstderr={proc.stderr}")
        self.assertIn("DOM_IME_FLOWS_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
