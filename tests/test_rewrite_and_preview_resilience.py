"""Regression tests verifying:
1. Real Node.js execution of Rewrite suggestions & pronunciation trainer across Hindi, Urdu,
   English, and Hinglish (catching undeclared identifiers such as `hasHindi` / `VALID_TTS_MODES`).
2. Serverless Vercel (`bom1`, no `numpy`) resilience and Edge -> Azure F0 -> Google Chirp 3: HD
   failover with R2 repeat-hit 0-quota caching & safe redacted 503 error JSON on total failure across
   `/api/voices/preview`, `/api/voice/preview-word`, and `/api/dictionary/listen`.
"""

from __future__ import annotations

import asyncio
from contextlib import ExitStack
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, Tuple
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydub import AudioSegment

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import main as app_main  # noqa: E402
import backend.quota_guard as qg  # noqa: E402
import backend.tts_engine as te  # noqa: E402
import backend.voice_registry as vr  # noqa: E402
from backend.services import instagram_service as igs  # noqa: E402
from backend.services import r2_audio_cache as rac  # noqa: E402
from backend.services import r2_storage as r2s  # noqa: E402
from backend.services import supabase_service as sb_svc  # noqa: E402


def _make_mem_r2(store: Dict[str, Tuple[bytes, str]]):
    def _is_cfg() -> bool:
        return True

    def _put(data: bytes, *, key: str, content_type: str = "audio/mpeg", cache_control: Any = None, timeout: Any = None):
        store[key] = (bytes(data), content_type)
        return {"success": True, "key": key}

    def _get(key: str, *, timeout: Any = None):
        if key not in store:
            raise FileNotFoundError(key)
        return bytes(store[key][0])

    def _head(key: str, *, timeout: Any = None) -> bool:
        return key in store

    return _is_cfg, _put, _get, _head


class TestRewriteAndPreviewResilience(unittest.TestCase):
    def test_node_rewrite_and_pronunciation_trainer_real_execution(self):
        node_bin = shutil.which("node")
        self.assertIsNotNone(node_bin, "Node.js must be installed to run frontend execution regression test")

        node_script = r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

function makeClassList(initial = []) {
  const set = new Set(initial);
  return {
    add(...cls) { cls.forEach((c) => c && set.add(c)); },
    remove(...cls) { cls.forEach((c) => set.delete(c)); },
    toggle(c, force) {
      if (force === undefined) {
        if (set.has(c)) { set.delete(c); return false; }
        set.add(c); return true;
      }
      if (force) { set.add(c); return true; }
      set.delete(c); return false;
    },
    contains(c) { return set.has(c); },
    _replaceFromString(s) {
      set.clear();
      String(s || '').split(/\s+/).filter(Boolean).forEach((c) => set.add(c));
    },
    _toString() { return Array.from(set).join(' '); },
  };
}

function makeEl(id = '', tagName = 'DIV') {
  const listeners = new Map();
  const attrs = new Map();
  const classList = makeClassList();
  const el = {
    id,
    tagName: String(tagName || 'DIV').toUpperCase(),
    value: '',
    selectionStart: 0,
    selectionEnd: 0,
    disabled: false,
    checked: false,
    hidden: false,
    dir: 'auto',
    tabIndex: 0,
    scrollLeft: 0,
    scrollWidth: 400,
    clientWidth: 400,
    offsetParent: {},
    style: { setProperty(){} },
    dataset: {},
    children: [],
    options: [],
    selectedIndex: 0,
    classList,
    get className() { return classList._toString(); },
    set className(v) { classList._replaceFromString(v); },
    _textContent: '',
    get textContent() {
      if (this.children.length > 0 && !this._textContent) {
        return this.children.map((c) => c.textContent || '').join('');
      }
      return this._textContent;
    },
    set textContent(v) { this._textContent = String(v ?? ''); },
    innerHTML: '',
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    removeEventListener() {},
    dispatchEvent(ev) { this.dispatch(ev && ev.type, ev); return true; },
    dispatch(type, ev = {}) {
      const eventObj = Object.assign({ type, target: this, preventDefault(){}, stopPropagation(){} }, ev);
      for (const fn of (listeners.get(type) || [])) fn(eventObj);
    },
    appendChild(child) { this.children.push(child); return child; },
    replaceChildren(...items) { this.children = items; },
    insertAdjacentElement() {},
    querySelector(sel) {
      if (sel === 'button') return this.children[0] || null;
      return null;
    },
    querySelectorAll(sel) {
      if (sel === 'button' || sel === '.predict-chip-word') {
        const out = [];
        const walk = (node) => {
          for (const ch of (node.children || [])) {
            if (sel === 'button' && ch.tagName === 'BUTTON') out.push(ch);
            if (sel === '.predict-chip-word' && ch.classList && ch.classList.contains('predict-chip-word')) out.push(ch);
            walk(ch);
          }
        };
        walk(this);
        return out;
      }
      return [];
    },
    closest() { return null; },
    setAttribute(k, v) { attrs.set(k, String(v)); },
    getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
    focus() { docStub.activeElement = this; this.dispatch('focus'); },
    select() {},
    setSelectionRange(a, b) { this.selectionStart = a; this.selectionEnd = b; },
    setRangeText(txt, a, b) {
      this.value = this.value.slice(0, a) + txt + this.value.slice(b);
      this.selectionStart = this.selectionEnd = a + txt.length;
    },
    getBoundingClientRect() { return { top: 0, left: 0, right: 120, bottom: 32, width: 120, height: 32 }; },
  };
  return el;
}

const elCache = new Map();
const docListeners = new Map();
const docStub = {
  readyState: 'loading',
  documentElement: makeEl('html', 'HTML'),
  body: makeEl('body', 'BODY'),
  head: makeEl('head', 'HEAD'),
  activeElement: null,
  getElementById(id) {
    if (!elCache.has(id)) {
      const tag = /(?:Input|Text)$/.test(id) ? 'TEXTAREA' : (/Btn$/.test(id) ? 'BUTTON' : (/Select$/.test(id) ? 'SELECT' : 'DIV'));
      elCache.set(id, makeEl(id, tag));
    }
    return elCache.get(id);
  },
  querySelector() { return null; },
  querySelectorAll() { return []; },
  createElement(tag) { return makeEl('', tag); },
  createTextNode(t) { return { textContent: String(t || '') }; },
  addEventListener(type, fn) {
    if (!docListeners.has(type)) docListeners.set(type, []);
    docListeners.get(type).push(fn);
  },
  dispatchEvent(ev) {
    for (const fn of (docListeners.get(ev.type) || [])) fn(ev);
  },
  execCommand() { return true; },
};

// Seed required Rewrite & Voice DOM elements
['rawInput', 'convertedHindiText', 'convertedUrduText', 'convertedHinglishText',
 'rewriteSuggestionBar', 'rewriteChipList', 'rewriteActiveWordBadge',
 'rewriteWordActions', 'rewriteEmptyHint', 'rewriteSpokenHint', 'rewriteAddTtsBtn', 'rewriteToggleBtn',
 'scriptModeBtnHindi', 'scriptModeBtnUrdu', 'scriptModeBtnHinglish',
 'rewriteListenBtn', 'rewriteListenSlowBtn', 'voiceQuickSelect'].forEach((id) => docStub.getElementById(id));
docStub.getElementById('rewriteAddTtsBtn').classList.add('hidden');

docStub.getElementById('scriptModeBtnHindi').setAttribute('aria-pressed', 'true');
const vSel = docStub.getElementById('voiceQuickSelect');
vSel.value = 'hi-IN-MadhurNeural';
vSel.options = [{ value: 'hi-IN-MadhurNeural', text: 'Madhur' }];

const dictResponses = {
  'खामोशी|hindi': {
    success: true, found: true, display_word: 'ख़ामोशी', canonical: 'ख़ामोशी',
    meaning_cue: 'silence / hush', spoken_hi: 'ख़ा-मोशी', spoken_ur: 'خَاموشِی', spoken_en: 'khaa-mo-shee',
    source: 'r2_dict',
    suggestions: [{ display_word: 'ख़ामोशी', spoken_hi: 'ख़ा-मोशी', spoken_ur: 'خَاموشِی', spoken_en: 'khaa-mo-shee', meaning: 'silence', source: 'r2_dict' }],
  },
  'خاموشی|urdu': {
    success: true, found: true, display_word: 'خاموشی', canonical: 'خاموشی',
    meaning_cue: 'silence', spoken_hi: 'ख़ामोशी', spoken_ur: 'خَاموشِی', spoken_en: 'khaa-mo-shee',
    source: 'r2_dict',
    suggestions: [{ display_word: 'خاموشی', spoken_hi: 'ख़ामोशी', spoken_ur: 'خَاموشِی', spoken_en: 'khaa-mo-shee', meaning: 'silence', source: 'r2_dict' }],
  },
  'pronunciation|hinglish': {
    success: true, found: true, display_word: 'pronunciation', canonical: 'pronunciation',
    meaning_cue: 'spoken articulation', spoken_hi: 'प्रनन्सिएशन', spoken_ur: 'تلفظ', spoken_en: 'pruh-nuhn-see-ay-shuhn',
    source: 'r2_dict',
    suggestions: [{ display_word: 'pronunciation', spoken_hi: 'प्रनन्सिएशन', spoken_en: 'pruh-nuhn-see-ay-shuhn', meaning: 'articulation', source: 'r2_dict' }],
  },
  'khamoshi|hinglish': {
    success: true, found: true, display_word: 'khamoshi', canonical: 'khamoshi',
    meaning_cue: 'silence / hush', spoken_hi: 'ख़ामोशी', spoken_ur: 'خَاموشِی', spoken_en: 'khaa-mo-shee',
    source: 'r2_dict',
    suggestions: [{ display_word: 'khamoshi', spoken_hi: 'ख़ामोशी', spoken_ur: 'خَاموشِی', spoken_en: 'khaa-mo-shee', meaning: 'silence', source: 'r2_dict' }],
  },
  'ग़ज़ल|hindi': {
    success: true, found: true, display_word: 'ग़ज़ल', canonical: 'ग़ज़ल',
    meaning_cue: 'classical rhyming love poem', spoken_hi: 'ग़-ज़ल', spoken_ur: 'غَزَل', spoken_en: 'gha-zal',
    source: 'trained_tts',
    suggestions: [{ display_word: 'ग़ज़ल', spoken_hi: 'ग़-ज़ल', spoken_ur: 'غَزَل', spoken_en: 'gha-zal', meaning: 'classical rhyming love poem', source: 'trained_tts' }],
  },
  'ग़ज़|hindi': {
    success: true, found: true, display_word: 'ग़ज़', canonical: 'ग़ज़',
    meaning_cue: 'A measure of length, yard, or a measurement unit.', spoken_hi: 'ग़ज़', spoken_ur: 'گز', spoken_en: 'gaz',
    source: 'r2_dict',
    suggestions: [{ display_word: 'ग़ज़ल', spoken_hi: 'ग़-ज़ल', spoken_ur: 'غَزَل', spoken_en: 'gha-zal', meaning: 'classical rhyming love poem', source: 'trained_tts' }],
  },
};

const capturedApplyPayloads = [];
const capturedListenPayloads = [];
let timerSeq = 0;
const pendingTimers = [];
const winStub = {
  console,
  document: docStub,
  location: { origin: 'https://example.test', pathname: '/', search: '', hash: '', href: 'https://example.test/' },
  navigator: { clipboard: { writeText: async () => {} }, userAgent: 'node' },
  history: { replaceState(){}, pushState(){} },
  localStorage: { _m: new Map([['mehfil_rewrite_bar_open_v1', '1']]), getItem(k){ return this._m.has(k) ? this._m.get(k) : null; }, setItem(k,v){ this._m.set(k, String(v)); }, removeItem(k){ this._m.delete(k); } },
  sessionStorage: { _m: new Map(), getItem(k){ return this._m.has(k) ? this._m.get(k) : null; }, setItem(k,v){ this._m.set(k, String(v)); }, removeItem(k){ this._m.delete(k); } },
  HTMLElement: function HTMLElement(){},
  addEventListener(){},
  removeEventListener(){},
  dispatchEvent(){},
  setTimeout(fn) { const id = ++timerSeq; pendingTimers.push({ id, fn }); return id; },
  clearTimeout(id) {
    const idx = pendingTimers.findIndex((t) => t.id === id);
    if (idx >= 0) pendingTimers.splice(idx, 1);
  },
  setInterval: () => 0,
  clearInterval: () => {},
  requestAnimationFrame: (fn) => { fn(); return 1; },
  cancelAnimationFrame: () => {},
  fetch: async (url, opts = {}) => {
    const u = new URL(String(url), 'https://example.test');
    if (u.pathname === '/api/rewrite/lookup') {
      const w = (u.searchParams.get('word') || '').trim().toLowerCase();
      const s = (u.searchParams.get('script') || 'hindi').trim().toLowerCase();
      const payload = dictResponses[`${w}|${s}`] || { success: true, found: false, suggestions: [] };
      return { ok: true, status: 200, json: async () => payload };
    }
    if (u.pathname === '/api/rewrite/apply') {
      try { capturedApplyPayloads.push(JSON.parse(opts.body || '{}')); } catch {}
      return { ok: true, status: 200, json: async () => ({ success: true, lexicon_entries: [] }) };
    }
    if (u.pathname === '/api/dictionary/listen') {
      let body = {};
      try { body = JSON.parse(opts.body || '{}'); } catch {}
      capturedListenPayloads.push(body);
      return {
        ok: true,
        status: 200,
        json: async () => ({
          success: true,
          word: body.word || '',
          display_word: body.display_word || body.word || '',
          spoken_used: body.spoken_override || body.spoken_hi || body.word || '',
          spoken_hi: body.spoken_hi || body.spoken_override || body.word || '',
          spoken_ur: body.spoken_ur || '',
          spoken_en: body.spoken_en || '',
          slow: Boolean(body.slow),
          rate_applied: body.slow ? '-22%' : '-10%',
          audio_data_url: 'data:audio/mpeg;base64,AA==',
        }),
      };
    }
    return { ok: true, status: 200, json: async () => ({ success: true, audio_data_url: 'data:audio/mpeg;base64,AA==' }) };
  },
  URL,
  URLSearchParams,
  Blob,
  FormData,
  Headers,
  AbortController,
  TextEncoder,
  TextDecoder,
  Audio: function Audio(){ this.play = async () => {}; this.pause = () => {}; this.load = () => {}; this.setAttribute = () => {}; this.getAttribute = () => null; },
  CustomEvent: function(n, o){ this.type = n; this.detail = o && o.detail; },
  Event: function(n){ this.type = n; },
  matchMedia: () => ({ matches: false, addEventListener(){} }),
  getComputedStyle: () => ({ direction: 'ltr', getPropertyValue: () => '' }),
  innerWidth: 1280,
};
winStub.HTMLElement.prototype = {};
winStub.window = winStub;
winStub.globalThis = winStub;
winStub.self = winStub;

const ctx = vm.createContext(winStub);
for (const rel of [
  'static/poetic_pronunciation_seed.js',
  'static/hindustani_spell_dict.js',
  'static/editor_keyboard_ime.js',
  'static/pronunciation_trainer.js',
]) {
  vm.runInContext(fs.readFileSync(rel, 'utf8'), ctx, { filename: rel });
}

docStub.dispatchEvent({ type: 'DOMContentLoaded' });

async function flushTimers() {
  while (pendingTimers.length > 0) {
    const item = pendingTimers.shift();
    await item.fn();
  }
}

(async () => {
  const chipList = docStub.getElementById('rewriteChipList');

  const cases = [
    { boxId: 'convertedHindiText', word: 'खामोशी', expectedChip: 'ख़ामोशी', btnId: 'scriptModeBtnHindi' },
    { boxId: 'convertedUrduText', word: 'خاموشی', expectedChip: 'خاموشی', btnId: 'scriptModeBtnUrdu' },
    { boxId: 'convertedHinglishText', word: 'pronunciation', expectedChip: 'pronunciation', btnId: 'scriptModeBtnHinglish' },
    { boxId: 'convertedHinglishText', word: 'khamoshi', expectedChip: 'khamoshi', btnId: 'scriptModeBtnHinglish' },
  ];

  for (const tc of cases) {
    ['scriptModeBtnHindi', 'scriptModeBtnUrdu', 'scriptModeBtnHinglish'].forEach((bid) => {
      docStub.getElementById(bid).setAttribute('aria-pressed', bid === tc.btnId ? 'true' : 'false');
    });
    const ed = docStub.getElementById(tc.boxId);
    ed.value = tc.word;
    ed.selectionStart = 0;
    ed.selectionEnd = tc.word.length;
    ed.focus();
    ed.dispatch('click');
    await flushTimers();

    const chips = chipList.querySelectorAll('.predict-chip-word').map((b) => b.textContent);
    assert(chips.some((txt) => txt.includes(tc.expectedChip)), `Missing chip ${tc.expectedChip} in ${JSON.stringify(chips)}`);

    const listenPayload = ctx.MehfilCrossSync.getActiveListenPayload();
    assert(listenPayload && listenPayload.word === tc.word, `Unexpected listenPayload for ${tc.word}`);
  }

  // Known correct word `ग़ज़ल` must NEVER surface unrelated edit-distance chips like `गुल` or any meaning note/tooltip
  ['scriptModeBtnHindi', 'scriptModeBtnUrdu', 'scriptModeBtnHinglish'].forEach((bid) => {
    docStub.getElementById(bid).setAttribute('aria-pressed', bid === 'scriptModeBtnHindi' ? 'true' : 'false');
  });
  const ghEd = docStub.getElementById('convertedHindiText');
  ghEd.value = 'ग़ज़ल';
  ghEd.selectionStart = 0;
  ghEd.selectionEnd = ghEd.value.length;
  ghEd.focus();
  ghEd.dispatch('click');
  await flushTimers();
  const ghChipBtns = chipList.querySelectorAll('.predict-chip-word');
  const ghChips = ghChipBtns.map((b) => b.textContent);
  assert(!ghChips.some((txt) => txt.includes('गुल')), `Unexpected unrelated fuzzy chip गुल for ग़ज़ल: ${JSON.stringify(ghChips)}`);
  assert(!ghChipBtns.some((b) => String(b.title || '').includes('classical rhyming love poem')), `Unexpected meaning cue in tooltip: ${JSON.stringify(ghChipBtns.map((b) => b.title))}`);

  // Prefix `ग़ज़` ("measure of length...") -> clicking `ग़ज़ल` chip MUST NOT save `ग़ज़` or yard meaning onto `ग़ज़ल`
  ghEd.value = 'ग़ज़';
  ghEd.selectionStart = 0;
  ghEd.selectionEnd = ghEd.value.length;
  ghEd.focus();
  ghEd.dispatch('click');
  await flushTimers();
  const firstChipBtn = chipList.querySelectorAll('.predict-chip-word').find((b) => b.textContent.includes('ग़ज़ल'));
  assert(firstChipBtn, 'Expected ग़ज़ल suggestion button');
  firstChipBtn.dispatch('click');
  await flushTimers();
  const lastApply = capturedApplyPayloads[capturedApplyPayloads.length - 1];
  assert(lastApply && lastApply.word === 'ग़ज़ल' && lastApply.display_word === 'ग़ज़ल', `Prefix polluted apply word: ${JSON.stringify(lastApply)}`);
  assert(!String(lastApply.meaning || '').includes('measure of length'), `Stale prefix meaning leaked into apply: ${JSON.stringify(lastApply)}`);

  // Verified Add-to-TTS-Dict workflow: hidden before Listen, visible as `＋ Add to TTS Dict` after Listen plays cleanly, saves on click
  ghEd.value = 'ज़माना';
  ghEd.selectionStart = 0;
  ghEd.selectionEnd = ghEd.value.length;
  ghEd.focus();
  ghEd.dispatch('click');
  await flushTimers();
  const addTtsBtn = docStub.getElementById('rewriteAddTtsBtn');
  assert(addTtsBtn.classList.contains('hidden'), 'Expected #rewriteAddTtsBtn hidden before listening');
  const listenBtn = docStub.getElementById('rewriteListenBtn');
  const slowBtn = docStub.getElementById('rewriteListenSlowBtn');
  const listenCountBefore = capturedListenPayloads.length;
  listenBtn.dispatch('click');
  for (let i = 0; i < 6; i++) await new Promise((r) => setImmediate(r));
  assert(capturedListenPayloads.length === listenCountBefore + 1, 'Expected initial Listen fetch');
  assert(capturedListenPayloads[capturedListenPayloads.length - 1].slow === false, 'Expected default slow=false');
  assert(!addTtsBtn.classList.contains('hidden'), 'Expected #rewriteAddTtsBtn visible right after Listen speaks cleanly');
  assert(addTtsBtn.textContent.includes('Add to TTS Dict'), `Unexpected Add to TTS Dict label: ${addTtsBtn.textContent}`);

  // Repeat Listen click on the exact same word + mode hits 0 ms client cache (0 extra fetch calls)
  listenBtn.dispatch('click');
  for (let i = 0; i < 4; i++) await new Promise((r) => setImmediate(r));
  assert(capturedListenPayloads.length === listenCountBefore + 1, 'Expected 0ms repeat Listen hit without extra fetch');

  // Toggle Slow (-22%) -> separate cache entry -> fetches once with slow: true
  slowBtn.dispatch('click');
  assert(slowBtn.getAttribute('aria-pressed') === 'true', 'Expected Slow toggle aria-pressed=true');
  listenBtn.dispatch('click');
  for (let i = 0; i < 6; i++) await new Promise((r) => setImmediate(r));
  assert(capturedListenPayloads.length === listenCountBefore + 2, 'Expected Slow Listen fetch');
  assert(capturedListenPayloads[capturedListenPayloads.length - 1].slow === true, 'Expected slow=true when Slow pill active');

  // Saving via Add to TTS Dict posts /api/rewrite/apply and invalidates cached Listen entry for that word
  const beforeLen = capturedApplyPayloads.length;
  addTtsBtn.dispatch('click');
  for (let i = 0; i < 6; i++) await new Promise((r) => setImmediate(r));
  assert(capturedApplyPayloads.length === beforeLen + 1, 'Clicking #rewriteAddTtsBtn must post /api/rewrite/apply');
  assert(capturedApplyPayloads[capturedApplyPayloads.length - 1].meaning === '', 'Meaning cue should be omitted on Add to TTS Dict');
  assert(addTtsBtn.textContent.includes('In TTS Dict') && addTtsBtn.disabled === true, `Expected saved state after click, got ${addTtsBtn.textContent}`);

  listenBtn.dispatch('click');
  for (let i = 0; i < 6; i++) await new Promise((r) => setImmediate(r));
  assert(capturedListenPayloads.length === listenCountBefore + 3, 'Expected Listen cache invalidation after /api/rewrite/apply');

  // Exercise VALID_TTS_MODES path in pronunciation_trainer.js (must throw zero ReferenceError)
  const pronRes = ctx.MehfilPronunciationEngine.applyPronunciationRules('ज़माना', 'hi-IN-MadhurNeural', null, { forcedMode: 'syllable_break' });
  assert(pronRes && pronRes.plainText, 'Expected applyPronunciationRules output');
  console.log('NODE_REWRITE_OK');
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""
        proc = subprocess.run(
            [node_bin, "-"],
            input=node_script,
            cwd=str(ROOT_DIR),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"Node execution failed (rc={proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
        )
        self.assertIn("NODE_REWRITE_OK", proc.stdout)
        index_html = (ROOT_DIR / "static" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("rewriteMeaningNote", index_html)
        self.assertIn("rewriteAddTtsBtn", index_html)

    def test_build_tts_store_entry_blocks_same_script_prefix_aliases(self):
        from backend.services.rewrite_dictionary import _build_tts_store_entry

        entry = _build_tts_store_entry(
            original_word="ग़ज़",
            display_word="ग़ज़ल",
            lang="hi",
            spoken_hi="ग़-ज़ल",
            meaning="classical rhyming love poem",
        )
        self.assertEqual(entry["word"], "ग़ज़ल")
        self.assertNotIn("ग़ज़", entry["aliases"])
        self.assertNotIn("गज", entry["aliases"])
        self.assertIn("गजल", entry["aliases"])

    def test_preview_resilience_without_numpy_and_cloud_failover(self):
        mem_r2: Dict[str, Tuple[bytes, str]] = {}
        is_cfg, put_fn, get_fn, head_fn = _make_mem_r2(mem_r2)
        sample_48k = AudioSegment.silent(duration=300, frame_rate=48000).set_channels(1)
        recorded_charges: list[tuple[str, int]] = []

        def _track_charge(prov: str, chars: int, **kwargs):
            recorded_charges.append((prov, int(chars)))
            return int(chars)

        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            td_path = Path(td)
            out_dir = td_path / "out"
            exp_dir = td_path / "exp"
            prev_dir = td_path / "previews"
            for d in (out_dir, exp_dir, prev_dir):
                d.mkdir(parents=True, exist_ok=True)

            prod_env = {
                "VERCEL": "1",
                "VERCEL_REGION": "bom1",
                "TOKEN_ENCRYPTION_KEY": "b" * 64,
                "META_APP_SECRET": "test-meta-secret-7890",
                "OWNER_ALLOWED_INSTAGRAM_IDS": "88776655",
            }

            async def _edge_fail(*args, **kwargs):
                raise RuntimeError("403 NoAudioReceived from Edge-TTS on datacenter IP")

            async def _az_ok(*, text: str, voice_id: str, **kwargs):
                qg.record_usage("azure", len(text))
                return sample_48k, [], "hi-IN-MadhurNeural"

            async def _az_fail(*args, **kwargs):
                raise te.CloudProviderFailover("azure-f0", "Azure F0 HTTP 429 rate limited", status_code=429)

            async def _google_ok(*, text: str, voice_id: str, **kwargs):
                qg.record_usage("google", len(text))
                return sample_48k, [], "hi-IN-Chirp3-HD-Achird"

            stack.enter_context(patch.dict(os.environ, prod_env, clear=False))
            stack.enter_context(patch.dict(sys.modules, {"numpy": None}))
            stack.enter_context(patch.object(sb_svc, "_LOCAL_STORE_PATH", td_path / "store.json"))
            stack.enter_context(patch.object(sb_svc, "is_supabase_configured", return_value=False))
            stack.enter_context(patch.object(app_main, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(app_main, "EXPORTS_DIR", exp_dir))
            stack.enter_context(patch.object(te, "OUTPUT_STATIC_DIR", out_dir))
            stack.enter_context(patch.object(te, "EXPORTS_DIR", exp_dir))
            stack.enter_context(patch.object(vr, "PREVIEWS_DIR", prev_dir))
            stack.enter_context(patch.object(r2s, "is_r2_configured", side_effect=is_cfg))
            stack.enter_context(patch.object(r2s, "upload_media_bytes", side_effect=put_fn))
            stack.enter_context(patch.object(r2s, "download_media_bytes_by_key", side_effect=get_fn))
            stack.enter_context(patch.object(r2s, "head_media_exists_by_key", side_effect=head_fn))
            stack.enter_context(patch.object(rac, "is_r2_configured", side_effect=is_cfg))
            stack.enter_context(patch.object(rac, "upload_media_bytes", side_effect=put_fn))
            stack.enter_context(patch.object(rac, "download_media_bytes_by_key", side_effect=get_fn))
            stack.enter_context(patch.object(rac, "head_media_exists_by_key", side_effect=head_fn))
            stack.enter_context(patch.object(qg, "record_usage", side_effect=_track_charge))
            client = stack.enter_context(TestClient(app_main.app))
            if True:
                prof = sb_svc.upsert_instagram_creator(
                    ig_user_id="88776655",
                    ig_username="tester",
                    instagram_user_id="88776655",
                    instagram_app_scoped_id="88776655",
                    instagram_username="tester",
                    access_token="IGAATestTok999",
                )
                tok = igs.create_session_token(
                    profile_id=str(prof.get("id") or prof.get("profile_id")),
                    ig_user_id="88776655",
                    ig_username="tester",
                )
                client.cookies.set(igs.SESSION_COOKIE_NAME, tok)

                # 1. POST /api/voice/preview-word works with `numpy=None` & recovers on Azure F0 -> R2 caches repeat
                with (
                    patch.object(te, "synthesize_phrase_edge_tts", side_effect=_edge_fail),
                    patch.object(te, "synthesize_azure_f0", side_effect=_az_ok),
                ):
                    pw1 = client.post(
                        "/api/voice/preview-word",
                        json={"word": "ख़ामोशी", "voice": "hi-IN-MadhurNeural", "tempo": 0.92},
                    )
                    self.assertEqual(pw1.status_code, 200, pw1.text)
                    self.assertEqual(pw1.headers.get("X-TTS-Engine"), "azure-f0")
                    self.assertIn("data:audio/mpeg;base64,", pw1.json()["audio_data_url"])
                    charges_after_first = len(recorded_charges)
                    self.assertEqual(charges_after_first, 1)

                    pw2 = client.post(
                        "/api/voice/preview-word",
                        json={"word": "ख़ामोशी", "voice": "hi-IN-MadhurNeural", "tempo": 0.92},
                    )
                    self.assertEqual(pw2.status_code, 200)
                    self.assertEqual(pw2.headers.get("X-Mehfil-Cache"), "HIT")
                    self.assertEqual(len(recorded_charges), charges_after_first)

                # 2. POST /api/dictionary/listen falls back edge -> azure -> Google Chirp 3: HD -> R2 caches repeat
                recorded_charges.clear()
                with (
                    patch.object(te, "synthesize_phrase_edge_tts", side_effect=_edge_fail),
                    patch.object(te, "synthesize_azure_f0", side_effect=_az_fail),
                    patch.object(te, "synthesize_google_chirp3_hd", side_effect=_google_ok),
                ):
                    dl1 = client.post(
                        "/api/dictionary/listen",
                        json={"word": "रचना", "voice_id": "hi-IN-SwaraNeural"},
                    )
                    self.assertEqual(dl1.status_code, 200, dl1.text)
                    j1 = dl1.json()
                    self.assertEqual(j1["tts_engine"], "google-chirp3-hd")
                    self.assertEqual(len(recorded_charges), 1)
                    self.assertEqual(recorded_charges[0][0], "google")

                    dl2 = client.post(
                        "/api/dictionary/listen",
                        json={"word": "रचना", "voice_id": "hi-IN-SwaraNeural"},
                    )
                    self.assertEqual(dl2.status_code, 200)
                    self.assertTrue(dl2.json()["cache_hit"])
                    self.assertEqual(len(recorded_charges), 1)

                # 3. GET /api/voices/preview falls back edge -> Azure F0 -> R2 caches repeat
                with (
                    patch.object(te, "synthesize_phrase_edge_tts", side_effect=_edge_fail),
                    patch.object(te, "synthesize_azure_f0", side_effect=_az_ok),
                ):
                    vp1 = client.get(
                        "/api/voices/preview",
                        params={"voice_id": "hi-IN-MadhurNeural", "emotion": "neutral"},
                    )
                    self.assertEqual(vp1.status_code, 200, vp1.text)
                    self.assertEqual(vp1.headers.get("X-Mehfil-Cache"), "MISS")

                    vp2 = client.get(
                        "/api/voices/preview",
                        params={"voice_id": "hi-IN-MadhurNeural", "emotion": "neutral"},
                    )
                    self.assertEqual(vp2.status_code, 200)
                    self.assertEqual(vp2.headers.get("X-Mehfil-Cache"), "HIT")

                # 4. Total exhaustion NEVER returns HTTP 500 and NEVER leaks secrets in JSON detail
                secret_token = "".join(("AI", "zaSyFakePreviewLeakCheck987654321"))
                async def _edge_leak(*args, **kwargs):
                    raise RuntimeError(f"upstream failed with key={secret_token}")

                async def _google_fail(*args, **kwargs):
                    raise te.CloudProviderFailover("google-chirp3-hd", "Google HTTP 403", status_code=403)

                with (
                    patch.object(te, "synthesize_phrase_edge_tts", side_effect=_edge_leak),
                    patch.object(te, "synthesize_azure_f0", side_effect=_az_fail),
                    patch.object(te, "synthesize_google_chirp3_hd", side_effect=_google_fail),
                ):
                    f_pw = client.post("/api/voice/preview-word", json={"word": "ज़माना", "voice": "hi-IN-MadhurNeural"})
                    self.assertEqual(f_pw.status_code, 503)
                    self.assertIn("no-store", f_pw.headers.get("cache-control", "").lower())
                    self.assertNotIn(secret_token, f_pw.text)

                    f_dl = client.post("/api/dictionary/listen", json={"word": "वफ़ा", "voice_id": "hi-IN-MadhurNeural"})
                    self.assertEqual(f_dl.status_code, 503)
                    self.assertIn("no-store", f_dl.headers.get("cache-control", "").lower())
                    self.assertNotIn(secret_token, f_dl.text)

                    f_vp = client.get("/api/voices/preview", params={"voice_id": "hi-IN-MadhurNeural", "emotion": "happy"})
                    self.assertEqual(f_vp.status_code, 503)
                    self.assertIn("no-store", f_vp.headers.get("cache-control", "").lower())
                    self.assertNotIn(secret_token, f_vp.text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
