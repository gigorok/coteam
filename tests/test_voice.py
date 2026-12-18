"""Spoken summaries and voice input: python3 tests/par.py -k test_voice."""
# Before you change this, read docs/dev/tests.md and docs/dev/plugins.md.
from base import *


class VoiceTest(CoteamTest):
    def test_spoken_summaries_ships_off_with_the_note_the_server_tests_use(self):
        # the shipped plugin: a valid manifest, off until the human switches it on (no page.mjs, no style, no calls before), and the same
        # turn part as the helper the server tests ask with
        self.voice_plugin(on=False)  # (it has the same tag, so the two can't both be on)
        self.background_api()
        by, why = self.plugins_api()
        self.assertIsNone(why)
        p = by["spoken-summaries"]
        self.assertEqual((p["error"], p["on"], p["shipped"], p["parts"], p["name"]), (None, False, True, ["page", "turn", "program"], "Spoken summaries"))
        self.assertEqual([(s["key"], s["type"]) for s in p["settings"]], [("python", "file"), ("model", "file")])
        shipped, helper = (json.loads((d / "plugin.json").read_text())["turn"] for d in (ROOT / "plugins" / "spoken-summaries", self.root / "plugins" / self.VOICE))
        self.assertEqual(shipped, helper)
        self.assertEqual([self.web(f"/plugins/spoken-summaries/{f}")[0] for f in ("page.mjs", "page.css")], [404, 404])  # served only while on
        self.assertEqual(self.web("/api/plugin-call", {"id": "spoken-summaries", "call": "voices", "args": {}})[0], 400)  # off: no call
        self.assertEqual(self.web("/api/plugin", {"id": "spoken-summaries", "on": True})[0], 200)
        status, headers, body = self.web("/plugins/spoken-summaries/page.mjs")
        self.assertEqual((status, headers["Content-Type"].split(";")[0]), (200, "text/javascript"))
        self.assertIn(b"coteam-voice", body)
        self.assertEqual(self.web("/plugins/spoken-summaries/page.css")[0], 200)
        status, _, body = self.web("/api/plugin-call", {"id": "spoken-summaries", "call": "voices", "args": {}})
        self.assertEqual((status, json.loads(body)), (200, []))  # not set up: no voices, no error
        self.assertEqual(self.web("/api/plugin", {"id": "spoken-summaries", "on": False})[0], 200)
        self.assertEqual(self.web("/plugins/spoken-summaries/page.mjs")[0], 404)  # and off again

    def test_spoken_summaries_page(self):
        # plugins/spoken-summaries/page.mjs under node with a fake `coteam` object and the page's globals faked (speech, audio, Web Locks, storage, a clock):
        # off at first, the switch, the lock between windows, a hung feed read, Stop voice (also during a read), Silero's play (decode error, late pause,
        # refused play said once, failed render and a hung one fall back to the browser's voice), a stuck utterance, a voice not listed yet, a mic's hold,
        # read(), another window's switch, the plugin turned off while reading, the picker
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        res = subprocess.run(["node", "--input-type=module", "-e", r"""import assert from "node:assert/strict";
// the module under test, with the page's globals faked: storage, speech, an audio element, Web Locks, a clock
const mod = (await import(process.env.MOD)).default;
const flush = async () => { for (let i = 0; i < 30; i++) await Promise.resolve(); };
class N {
  constructor(tag, props, kids) { this.tag = tag; this.props = props || {}; this.kids = []; this.parent = null; this.append(...(kids || [])); }
  append(...k) { for (const n of k.flat()) if (n != null) { if (typeof n === "object") n.parent = this; this.kids.push(typeof n === "object" ? n : String(n)); } }  // like the DOM: a false is text
  replaceChildren(...k) { this.kids = []; this.append(...k); }
  remove() { if (this.parent) this.parent.kids = this.parent.kids.filter(x => x !== this); }
  get dataset() { return { voice: this.props["data-voice"] }; }
  focus() { document.activeElement = this; }
  contains(n) { return n === this || this.kids.some(k => typeof k === "object" && k.contains(n)); }
  find(f) { if (f(this)) return this; for (const k of this.kids) if (typeof k === "object") { const r = k.find(f); if (r) return r; } return null; }
  querySelector(sel) { const m = /\[data-voice="(\w+)"\]/.exec(sel); return this.find(n => n.props["data-voice"] === m[1]); }
  text() { return this.kids.map(k => typeof k === "object" ? k.text() : k).join(""); }
  click() { this.props.onclick(); }
}
const h = (tag, props, ...kids) => new N(tag, props, kids.flat(Infinity).filter(k => k != null && k !== false && k !== "")), el = (tag, cls, text) => h(tag, { class: cls }, text);
let now, tid, timers, store, listeners, locks, players, synth, revoked, urls;
globalThis.window = globalThis;
globalThis.document = { hidden: false, activeElement: null };
globalThis.setTimeout = (f, ms) => { timers.set(++tid, { f, at: now + ms }); return tid; };
globalThis.setInterval = (f, ms) => { timers.set(++tid, { f, at: now + ms, every: ms }); return tid; };
globalThis.clearTimeout = globalThis.clearInterval = id => timers.delete(id);
Date.now = () => now;
async function adv(ms) {  // the clock, a timer at a time
  const end = now + ms;
  for (;;) {
    let next = null;
    for (const [id, t] of timers) if (t.at <= end && (!next || t.at < next[1].at)) next = [id, t];
    if (!next) break;
    now = next[1].at;
    if (next[1].every) next[1].at += next[1].every; else timers.delete(next[0]);
    next[1].f(); await flush();
  }
  now = end; await flush();
}
globalThis.localStorage = { getItem: k => store.has(k) ? store.get(k) : null, setItem: (k, v) => store.set(k, String(v)) };
globalThis.addEventListener = (t, f) => (listeners[t] ||= new Set()).add(f);
globalThis.removeEventListener = (t, f) => listeners[t]?.delete(f);
const fire = (t, e) => [...listeners[t] || []].forEach(f => f(e));
globalThis.SpeechSynthesisUtterance = class { constructor(text) { this.text = text; } };
globalThis.Audio = class {
  constructor() { this.src = ""; this.paused = true; this.ended = false; this.error = null; this.plays = 0; players.push(this); }
  play() { this.plays++; if (this.refuse) return Promise.reject(new Error(this.refuse)); this.paused = false; return Promise.resolve(); }
  pause() { this.paused = true; }
};
URL.createObjectURL = b => { const u = `blob:${urls.length}`; urls.push(u); return u; };
URL.revokeObjectURL = u => revoked.push(u);
// Web Locks: one holder; steal rejects the holder's request, as a browser does; a waiting request can be aborted
Object.defineProperty(globalThis, "navigator", { configurable: true, value: { locks: { request(name, o, cb) {
  assert.equal(name, "coteam-voice");
  return new Promise((res, rej) => {
    const grant = () => { const me = locks.holder = { rej }; Promise.resolve(cb()).then(r => { if (locks.holder === me) { locks.holder = null; locks.waiting.shift()?.(); } res(r); }); };
    if (o.steal) { const old = locks.holder; locks.holder = null; old?.rej(new Error("stolen")); grant(); return; }
    if (!locks.holder) return grant();
    const w = () => grant();
    locks.waiting.push(w);
    o.signal?.addEventListener("abort", () => { locks.waiting = locks.waiting.filter(x => x !== w); rej(new DOMException("aborted", "AbortError")); });
  });
} } } });

// a page: the `coteam` object, as much of it as the module uses
function setup({ on = true, voice = "", lang = "", speech = true, voices = voice.startsWith("say:") ? [{ name: voice.slice(4), lang: "ru_RU" }] : [], chat = {} } = {}) {
  now = 1e6; tid = 0; timers = new Map(); store = new Map(); listeners = {}; players = []; revoked = []; urls = [];
  locks = { holder: null, waiting: [] };
  if (on) store.set("coteam.voiceon", "1");
  if (voice) store.set("coteam.voice", voice);
  if (lang) store.set("coteam.voicelang", lang);
  synth = speech ? { voices: [], speaking: false, pending: false, spoken: [], cancelled: 0, ev: [], getVoices() { return this.voices; }, speak(u) { this.spoken.push(u); this.speaking = true; },
    cancel() { this.cancelled++; this.speaking = false; }, addEventListener(t, f) { this.ev.push(f); }, onvoiceschanged: null } : undefined;
  globalThis.speechSynthesis = synth;
  const perr = new Map(), t = { errs: [], guarded: 0, err: "", feeds: [], calls: [], handlers: {}, added: [], status: h("span"), settings: [], chat: { shown: false, team: "t", member: "lead", ...chat },
    feedFn: async () => ({ next: 1, items: [] }), callFn: async name => name === "voices" ? voices : "WAV" };
  const coteam = { assistant: () => t.asstName ?? "Sam", h, el, guard: fn => async (...a) => { try { await fn(...a); } catch (e) { t.errs.push(e.message); t.guarded++; } }, poll: fn => async () => { try { await fn(); if (perr.get(fn) === t.err) t.err = ""; perr.delete(fn); } catch (e) { t.errs.push(e.message); t.err = e.message; perr.set(fn, e.message); } },  // as app.js's poll: its text clears at its next success
    add(place, node) { t.added.push([place, node]); if (place === "status") t.status.append(node); else t.settings.push(node); return node; },
    on(ev, fn) { (t.handlers[ev] ||= []).push(fn); },
    call: (name, args, signal) => { t.calls.push([name, args]); return t.callFn(name, args, signal); },
    feed: after => { t.feeds.push(after); return t.feedFn(after); },
    chat: () => t.chat };
  t.fire = async ev => { for (const f of t.handlers[ev] || []) f(); await flush(); };  // not awaited: a hung read would hang the test
  t.api = null;
  t.start = async () => { t.api = await mod(coteam); await flush(); return t.api; };
  t.bar = () => t.status.kids[0];
  t.sw = () => t.bar().querySelector('[data-voice="switch"]');
  t.stop = () => t.bar().querySelector('[data-voice="hush"]');
  t.picker = () => t.settings.at(-1).find(n => n.tag === "select");
  return t;
}
const item = (text, more = {}) => ({ team: "t", team_name: "Web", member: "lead", display: "Lead", text, ...more });
const feedOf = (...batches) => { let i = 0; return async () => ({ next: i + 2, items: batches[i++] || [] }); };
const out = {};

// off at first: a switch that says so, no read, no lock, no ask
{
  const t = setup({ on: false }); await t.start(); await t.fire("tick");
  assert.equal(t.feeds.length, 0); assert.equal(locks.holder, null); assert.equal(t.handlers.send[0](), undefined);
  assert.equal(t.sw().text(), "♪Read aloud: Off"); assert.equal(t.sw().props["aria-pressed"], "false"); assert.equal(t.stop(), null);
  assert.equal(t.bar().text(), "♪Read aloud: Off");  // nothing else, no stray text (a false child would show as "false")
  assert.deepEqual(t.added.map(a => a[0]), ["settings", "status"]);
}
// no speech in this browser: no switch, no ask, nothing to read
{
  const t = setup({ speech: false }); const api = await t.start();
  assert.deepEqual(t.added.map(a => a[0]), ["settings"]); assert.equal(api.on(), false); assert.equal(t.handlers.send, undefined);
}
// the personal assistant's lead is named by its name alone, not "assistant, lead"; another member of it, and every team, as ever
{
  const t = setup({ on: false }); const api = await t.start();
  t.feedFn = feedOf([], [item("A.", { team: "assistant", team_name: "assistant", display: "lead" })], [item("B.", { team: "assistant", team_name: "assistant", member: "rita", display: "Rita" })]);
  t.sw().click(); await flush(); await t.fire("tick");
  assert.equal(synth.spoken[0].text, "Sam. A."); synth.spoken[0].onend(); await flush();
  await t.fire("tick"); assert.equal(synth.spoken[1].text, "assistant, Rita. B.");
}
// the overview has no row for it (the page says "Assistant"): the feed item's name, unless that is only the id
{
  const t = setup({ on: false }); t.asstName = "Assistant"; const api = await t.start();
  t.feedFn = feedOf([], [item("A.", { team: "assistant", team_name: "Sam", display: "lead" })], [item("B.", { team: "assistant", team_name: "assistant", display: "lead" })]);
  t.sw().click(); await flush(); await t.fire("tick");
  assert.equal(synth.spoken[0].text, "Sam. A."); synth.spoken[0].onend(); await flush();
  await t.fire("tick"); assert.equal(synth.spoken[1].text, "Assistant. B.");
}
// the switch: reads the feed's end at once, then each new summary, with who speaks first unless that chat is open and in view
{
  const t = setup({ on: false }); const api = await t.start();
  t.feedFn = feedOf([], [item("One.")], [item("Two.")]);
  t.sw().click(); await flush();
  assert.equal(api.on(), true); assert.equal(t.sw().text(), "♪Read aloud: On"); assert.equal(localStorage.getItem("coteam.voiceon"), "1");
  assert.deepEqual(t.feeds, [null]); assert.equal(locks.holder !== null, true);
  const quiet = []; api.onQuiet(() => quiet.push(1));
  await t.fire("tick"); assert.deepEqual(t.feeds, [null, 2]);
  assert.equal(synth.spoken[0].text, "Web, Lead. One."); assert.equal(t.stop().text(), "Stop voice"); assert.equal(api.busy(), true);
  t.chat.shown = true;
  synth.spoken[0].onend(); await flush();
  assert.deepEqual(quiet, [1]); assert.equal(api.busy(), false); assert.equal(t.stop(), null);
  await t.fire("tick"); assert.equal(synth.spoken[1].text, "Two.");  // the open chat in view: no name
  t.chat.shown = false; t.chat.member = "other";
  out.send_on = t.handlers.send[0]();
}
// the fields a message asks with: the chosen voice's language and gender; empty words still ask (the server drops them, the page can't send an empty object)
{
  const t = setup({ voice: "say:Silero aidar", lang: "ru-RU" }); await t.start();
  assert.deepEqual(t.handlers.send[0](), { lang: "ru-RU", gender: "m" });
  const u = setup({}); await u.start(); assert.deepEqual(u.handlers.send[0](), { lang: "", gender: "" });
  const v = setup({ voice: "Some Browser Voice", lang: "en-GB" }); await v.start(); assert.deepEqual(v.handlers.send[0](), { lang: "en-GB", gender: "" });
}
// two windows: another one steals the lock (a conversation starting there): this one stops at once, then waits to take over from "now"
{
  const t = setup({}); const api = await t.start(); const stopped = []; api.onStopped(() => stopped.push(1));
  t.feedFn = feedOf([item("One."), item("Two.")]); await t.fire("tick");
  assert.equal(synth.spoken.length, 1); assert.equal(api.busy(), true);
  let release; const other = navigator.locks.request("coteam-voice", { steal: true }, () => new Promise(r => { release = r; }));
  await flush();
  assert.deepEqual(stopped, [1]); assert.equal(api.busy(), false); assert.equal(synth.cancelled, 1); assert.equal(locks.waiting.length, 1);
  await t.fire("tick"); assert.deepEqual(t.feeds, [null, 1]);  // not holding it: no read
  synth.spoken[0].onend(); await flush(); assert.equal(synth.spoken.length, 1);
  api.start(); await flush();  // start(true) takes it back from the other window, in place of the request that waited
  assert.equal(locks.holder !== null, true); assert.equal(locks.waiting.length, 0); assert.deepEqual(stopped, [1]); assert.deepEqual(t.feeds, [null, 1, null]);
  other.catch(() => {}); release();  // the other window lost it in its turn
}
// a read that never answers is given up after 12 s and asked again from the same cursor
{
  const t = setup({}); let first = true;
  t.feedFn = after => first ? (first = false, new Promise(() => {})) : Promise.resolve({ next: 4, items: [item("Late.")] });
  await t.start();
  await t.fire("tick"); assert.deepEqual(t.feeds, [null]);  // the first one (sync at start) hangs
  await adv(11000); await t.fire("tick"); assert.deepEqual(t.feeds, [null]);  // still waiting: no second request
  await adv(2000); assert.deepEqual(t.errs, ["The spoken answers didn't come."]);
  await t.fire("tick"); assert.deepEqual(t.feeds, [null, null]);  // the cursor didn't move
  assert.equal(synth.spoken[0].text, "Web, Lead. Late.");
}
// Stop voice: what is read and what waits go; so does what a read in flight brings, even when that read times out and the next one brings it
{
  const t = setup({}); const api = await t.start(); const stopped = []; api.onStopped(() => stopped.push(1));
  t.feedFn = feedOf([item("1."), item("2.")]); await t.fire("tick");
  assert.equal(synth.spoken.length, 1); t.stop().click(); await flush();
  assert.equal(synth.cancelled, 1); assert.equal(api.busy(), false); assert.deepEqual(stopped, [1]); assert.equal(t.stop(), null);
  await t.fire("tick"); assert.equal(synth.spoken.length, 1);
}
{
  const t = setup({}); const api = await t.start(); let n = 1;  // the first read (the end) was made at start
  t.feedFn = after => ++n === 1 ? Promise.resolve({ next: 2, items: [] }) : n === 2 ? Promise.resolve({ next: 3, items: [item("Now.")] }) : n === 3 ? new Promise(() => {}) : Promise.resolve({ next: 9, items: [item("Dropped.")] });
  await t.fire("tick"); assert.equal(synth.spoken.length, 1);
  await t.fire("tick");  // hangs: a summary may be on its way
  t.stop().click(); await flush();
  await adv(13000);  // the hung read is given up
  await t.fire("tick"); assert.equal(synth.spoken.length, 1);  // its successor brought "Dropped.": not read, the cursor moved
  assert.equal(t.feeds.at(-1), 3);
  t.feedFn = async () => ({ next: 10, items: [item("Kept.")] }); await t.fire("tick");
  assert.equal(synth.spoken.length, 2);
}
// Silero: rendered, played in the one element; a pause that isn't one, a decode error, a late pause of an old sound, a refused play (said once) and a failed render (the browser's voice)
{
  const t = setup({ voice: "say:Silero xenia", lang: "ru-RU" }); const api = await t.start();
  t.feedFn = feedOf([item("Раз.")], [item("Два.")], [item("Три.")], [item("Four.")]);
  await t.fire("tick"); await flush();
  assert.deepEqual(t.calls.filter(c => c[0] === "speak"), [["speak", { voice: "Silero xenia", text: "Web, Lead. Раз." }]]);
  const p = players[0]; assert.equal(p.src, "blob:0"); assert.equal(p.plays, 1); assert.equal(synth.spoken.length, 0);
  p.onpause(); await flush(); assert.equal(api.busy(), true);  // a pause event while it plays (not paused): not over
  assert.equal(api.audible(), true);  // a sound is coming out
  const oldPause = p.onpause, oldError = p.onerror;
  p.error = { code: 4 }; p.onerror(); await flush();  // a decode error leaves it neither paused nor ended
  assert.equal(api.busy(), false); assert.deepEqual(revoked, ["blob:0"]); p.error = null;
  await t.fire("tick"); await flush(); assert.equal(p.src, "blob:1");
  p.paused = true; oldPause(); p.error = { code: 4 }; oldError(); await flush(); assert.equal(api.busy(), true);  // the old sound's pause or error arrives late: nobody's
  p.error = null;
  p.paused = false; p.ended = true; p.onended(); await flush(); assert.equal(api.busy(), false);
  p.ended = false; p.refuse = "NotAllowedError";
  await t.fire("tick"); await flush(); assert.deepEqual(t.errs, ["Can't play the spoken answer: NotAllowedError"]); assert.equal(api.busy(), false);
  t.feedFn = async () => ({ next: 20, items: [item("Again.")] }); await t.fire("tick"); await flush(); assert.equal(t.errs.length, 1);  // once
  t.callFn = async () => { throw new Error("not set up"); };  // the render fails: the browser's own voice
  t.feedFn = async () => ({ next: 21, items: [item("Fallback.")] }); await t.fire("tick"); await flush();
  assert.equal(synth.spoken.at(-1).text, "Web, Lead. Fallback."); assert.equal(api.busy(), true);
  assert.equal(synth.spoken.at(-1).lang, "ru-RU"); assert.equal(synth.spoken.at(-1).voice, undefined);  // no browser voice of it: the browser picks one of the language
  synth.spoken.at(-1).onend(); await flush(); assert.equal(api.busy(), false);
}
// the language the summary was asked in goes to the browser when no voice of the saved name is there: Silero not set up, a gone voice; not for System default or a found voice
{
  const t = setup({ voice: "say:Silero xenia", lang: "ru-RU", voices: [] }); t.callFn = async () => { throw new Error("not set up"); };
  await t.start(); t.feedFn = feedOf([item("Привет.")]); await t.fire("tick"); await flush();
  assert.equal(synth.spoken[0].lang, "ru-RU"); assert.equal(synth.spoken[0].voice, undefined); assert.equal(localStorage.getItem("coteam.voice"), "say:Silero xenia");
  const d = setup({}); await d.start(); d.feedFn = feedOf([item("Hi.")]); await d.fire("tick");
  assert.equal(synth.spoken[0].lang, undefined); assert.equal(synth.spoken[0].voice, undefined);  // System default: the browser's own choice
  const f = setup({ voice: "uri-1", lang: "en-US" }); synth.voices = [{ voiceURI: "uri-1", name: "N", lang: "en-US" }]; await f.start(); f.feedFn = feedOf([item("Hi.")]); await f.fire("tick");
  assert.equal(synth.spoken[0].voice.voiceURI, "uri-1"); assert.equal(synth.spoken[0].lang, undefined);
}
// a render that never answers is given up after 80 s: the browser's voice
{
  const t = setup({ voice: "say:Silero baya" }); const api = await t.start(); t.feedFn = feedOf([item("Slow.")]);
  t.callFn = (name, args, signal) => name === "voices" ? Promise.resolve([]) : new Promise((_, no) => signal.addEventListener("abort", () => no(new Error("aborted"))));
  await t.fire("tick"); await adv(99000); assert.equal(synth.spoken.length, 0); await adv(2000); assert.equal(synth.spoken.length, 1);
}
// a browser that never says end: over a few seconds after it stops speaking
{
  const t = setup({}); const api = await t.start(); t.feedFn = feedOf([item("A."), item("B.")]); await t.fire("tick");
  assert.equal(synth.spoken.length, 1); synth.speaking = false;
  await adv(4000); assert.equal(synth.spoken.length, 1); await adv(3000); assert.equal(synth.spoken.length, 2);
}
// say() in such a browser is never heard: a voice that spoke and stopped may have stopped midway
{
  const t = setup({}); const api = await t.start(); const got = [];
  api.say("Spoken.").then(v => got.push(v)); await flush(); await adv(2000); synth.speaking = false; await adv(6000); assert.deepEqual(got, [false]);
}
// one that goes on saying it speaks, or has it pending, with no end: cut after a time that grows with the text, and say() hears that it wasn't
for (const stuck of ["speaking", "pending"]) {
  const t = setup({}); const api = await t.start(); const got = [];
  api.say("x".repeat(100)).then(v => got.push(v)); api.say("Next.").then(v => got.push(v)); await flush();
  if (stuck === "pending") { synth.speaking = false; synth.pending = true; }
  await adv(39000); assert.deepEqual([synth.spoken.length, got], [1, []]);
  await adv(3000); assert.deepEqual([synth.spoken.length, synth.cancelled, got], [2, 1, [false]]);
}
// a saved browser voice that isn't listed yet: wait for the list (or a second), then use it
{
  const t = setup({ voice: "uri-1" }); await t.start(); t.feedFn = feedOf([item("Hi.")]); await t.fire("tick");
  assert.equal(synth.spoken.length, 0); synth.voices = [{ voiceURI: "uri-1", name: "N", lang: "en-US" }]; await adv(1100);
  assert.equal(synth.spoken[0].voice.voiceURI, "uri-1");
  const u = setup({ voice: "uri-2" }); await u.start(); u.feedFn = feedOf([item("Hi.")]); await u.fire("tick");
  synth.ev.forEach(f => f()); await flush(); assert.equal(synth.spoken.length, 1);  // a voiceschanged ends the wait
}
// a mic that records: nothing starts; it ends, the next is read
{
  const t = setup({}); const api = await t.start(); const quiet = [];
  api.hold(true); t.feedFn = feedOf([item("Wait.")]); await t.fire("tick");
  assert.equal(synth.spoken.length, 0); assert.equal(api.busy(), true);
  api.onQuiet(() => quiet.push(1)); api.hold(false); assert.equal(synth.spoken.length, 1);
  // hush: this one only, the rest waits for the hold
  const u = setup({}); const apiU = await u.start(); u.feedFn = feedOf([item("X."), item("Y.")]); await u.fire("tick");
  apiU.hold(true); apiU.hush(); assert.equal(synth.spoken.length, 1); assert.equal(apiU.busy(), true); apiU.hold(false); assert.equal(synth.spoken.length, 2);
}
// read(): a read that began after the call, also when one was in flight
{
  const t = setup({}); const api = await t.start(); let go, n = 0;
  t.feedFn = after => ++n === 1 ? new Promise(r => { go = r; }) : Promise.resolve({ next: 7, items: [item("New.")] });
  await t.fire("tick");  // the first one is in flight (n=1)
  let done = false; const r = api.read().then(() => { done = true; }); await flush();
  assert.equal(done, false); go({ next: 2, items: [] }); await r; assert.equal(done, true); assert.equal(n, 2); assert.equal(synth.spoken[0].text, "Web, Lead. New.");
}
// read() says whether the answer is known: true only when a read that began after the call succeeded here; false (never a rejection) otherwise
{
  const t = setup({}); const api = await t.start(); t.feedFn = feedOf([item("Yes.")]);
  assert.equal(await api.read(), true); assert.equal(synth.spoken[0].text, "Web, Lead. Yes.");  // what it brought is on its way to being read
  t.feedFn = async () => { throw new Error("feed down"); };
  assert.equal(await api.read(), false); assert.deepEqual(t.errs, ["feed down"]);  // the failure shows as before
  assert.equal(t.err, "feed down"); assert.equal(t.guarded, 0);  // shown as a poll's error (no guard: it would stay and scroll)
  t.feedFn = feedOf([]); assert.equal(await api.read(), true); assert.equal(t.err, "");  // the next good read clears it
  await t.fire("tick"); await flush(); assert.equal(t.err, "");
  t.feedFn = async () => { throw new Error("feed down"); }; await t.fire("tick"); await flush(); assert.equal(t.err, "feed down"); t.feedFn = feedOf([]); await t.fire("tick"); await flush(); assert.equal(t.err, "");  // the tick's own failure clears the same way
  t.errs.length = 0; t.feedFn = () => new Promise(() => {});
  const hung = api.read(); await adv(13000); assert.equal(await hung, false); assert.deepEqual(t.errs, ["The spoken answers didn't come."]);  // the timeout too
}
{
  const t = setup({ on: false }); const api = await t.start();  // off: nothing asked
  assert.equal(await api.read(), false); assert.deepEqual(t.feeds, []);
  const s = setup({ speech: false }); assert.equal(await (await s.start()).read(), false);  // nothing can be read here
}
{
  const t = setup({}); const api = await t.start(); t.feeds.length = 0;
  let release; const other = navigator.locks.request("coteam-voice", { steal: true }, () => new Promise(r => { release = r; })); await flush();
  assert.equal(await api.read(), false); assert.deepEqual(t.feeds, []); release(); await other;  // another window holds the lock: this one reads nothing
}
{
  // a read in flight when it is switched off: false, and its failure (a timeout too) shows nothing
  const t = setup({}); const api = await t.start(); t.feedFn = () => new Promise(() => {});
  const r = api.read(); await flush(); localStorage.setItem("coteam.voiceon", "0"); fire("storage", { key: "coteam.voiceon" }); await flush();
  await adv(13000); assert.equal(await r, false); assert.deepEqual(t.errs, []);
  const u = setup({}); const apiU = await u.start(); u.feedFn = async () => { await flush(); throw new Error("late"); };
  const r2 = apiU.read(); localStorage.setItem("coteam.voiceon", "0"); fire("storage", { key: "coteam.voiceon" }); await flush();
  assert.equal(await r2, false); assert.deepEqual(u.errs, []);  // an error that comes after Off
}
// another window turns it off: the same as here
{
  const t = setup({}); const api = await t.start(); const stopped = []; api.onStopped(() => stopped.push(1));
  t.feedFn = feedOf([item("Loud.")]); await t.fire("tick"); assert.equal(api.busy(), true);
  localStorage.setItem("coteam.voiceon", "0"); fire("storage", { key: "coteam.voiceon" }); await flush();
  assert.equal(api.busy(), false); assert.equal(synth.cancelled, 1); assert.deepEqual(stopped, [1]); assert.equal(locks.holder, null);
  assert.equal(t.sw().text(), "♪Read aloud: Off");
  localStorage.setItem("coteam.voiceon", "1"); fire("storage", { key: "coteam.voiceon" }); await flush();  // and on again: from "now"
  assert.equal(t.sw().text(), "♪Read aloud: On"); assert.equal(t.feeds.at(-1), null); assert.equal(locks.holder !== null, true);
}
// the plugin turned off while it reads: silence at once, nothing more asked, nothing more heard
{
  const t = setup({}); const api = await t.start(); const stopped = [];
  api.onStopped(() => stopped.push(1)); t.feedFn = feedOf([item("One."), item("Two.")]); await t.fire("tick");
  assert.equal(synth.spoken.length, 1);
  await t.fire("off");
  assert.equal(synth.cancelled, 1); assert.equal(api.on(), false); assert.equal(api.busy(), false); assert.deepEqual(stopped, [1]); assert.equal(locks.holder, null);
  const n = t.feeds.length; await t.fire("tick"); assert.equal(t.feeds.length, n); assert.equal(synth.spoken.length, 1);
  assert.equal(listeners.storage.size + listeners.pagehide.size, 0); assert.equal(synth.onvoiceschanged, null);
  fire("storage", { key: "coteam.voiceon" }); await flush(); assert.equal(t.feeds.length, n);
  synth.spoken[0].onend(); await flush(); assert.equal(synth.spoken.length, 1);  // a late end of the one that was cut: nobody's
}
// off while the Silero render is on its way: it doesn't play
{
  const t = setup({ voice: "say:Silero xenia" }); await t.start(); let give;
  t.callFn = (name) => name === "voices" ? Promise.resolve([]) : new Promise(r => { give = r; });
  t.feedFn = feedOf([item("Late.")]); await t.fire("tick"); await t.fire("off"); give("WAV"); await flush();
  assert.equal(players[0].plays, 0); assert.deepEqual(revoked, ["blob:0"]);
}
// the picker: System default, the program's voices and the browser's; a pick keeps its language; a saved voice the program doesn't list any more is dropped
{
  const t = setup({ voice: "say:Silero gone", lang: "ru-RU", voices: [{ name: "Silero xenia", lang: "ru_RU" }] });
  synth.voices = [{ voiceURI: "u1", name: "Anna", lang: "de_DE" }]; await t.start(); await flush();
  assert.equal(localStorage.getItem("coteam.voice"), ""); assert.equal(localStorage.getItem("coteam.voicelang"), "");
  const sel = t.picker(), opts = () => sel.find(n => n.tag === "optgroup") ? sel.kids.flatMap(k => k.tag === "optgroup" ? [k.props.label, ...k.kids.map(o => o.text())] : [k.text()]) : sel.kids.map(o => o.text());
  assert.deepEqual(opts(), ["System default", "Silero voices", "Silero xenia (ru_RU)", "Browser voices", "Anna (de_DE)"]);
  sel.props.onchange({ target: { value: "say:Silero xenia" } });
  assert.equal(localStorage.getItem("coteam.voice"), "say:Silero xenia"); assert.equal(localStorage.getItem("coteam.voicelang"), "ru-RU");
  sel.props.onchange({ target: { value: "u1" } }); assert.equal(localStorage.getItem("coteam.voicelang"), "de-DE");
  sel.props.onchange({ target: { value: "" } }); assert.equal(localStorage.getItem("coteam.voice"), "");
  // not set up: only the browser's; and saved settings ask again
  t.callFn = async () => []; await t.fire("settings"); assert.deepEqual(opts(), ["System default", "Anna (de_DE)"]);
  assert.equal(t.calls.filter(c => c[0] === "voices").length, 2);
  t.callFn = async () => { throw new Error("nope"); }; await t.fire("settings"); assert.equal(t.errs.length, 0);  // a failed list changes nothing
}
// a saved Silero voice and Silero not set up yet (the python and model get pasted one after the other): kept and shown as not set up; dropped only
// once the program lists voices without it; selected once it lists it
{
  const t = setup({ voice: "say:Silero xenia", lang: "ru-RU", voices: [] });
  synth.voices = [{ voiceURI: "u1", name: "Anna", lang: "de_DE" }]; await t.start(); await flush();
  const sel = t.picker(), opts = () => sel.kids.map(o => o.text()), chosen = () => sel.kids.filter(o => o.props.selected).map(o => o.text());
  assert.equal(localStorage.getItem("coteam.voice"), "say:Silero xenia"); assert.equal(localStorage.getItem("coteam.voicelang"), "ru-RU");
  assert.deepEqual(opts(), ["System default", "Silero xenia (not set up)", "Anna (de_DE)"]); assert.deepEqual(chosen(), ["Silero xenia (not set up)"]);
  t.callFn = async () => []; await t.fire("settings"); assert.equal(localStorage.getItem("coteam.voice"), "say:Silero xenia");  // still not set up: kept
  t.callFn = async () => [{ name: "Silero baya", lang: "ru_RU" }]; await t.fire("settings");  // set up, without it
  assert.equal(localStorage.getItem("coteam.voice"), ""); assert.equal(localStorage.getItem("coteam.voicelang"), "");
  assert.equal(JSON.stringify(sel.kids.flatMap(k => k.tag === "optgroup" ? k.kids.map(o => o.text()) : [k.text()]).filter(x => x.includes("not set up"))), "[]");
}
{
  const t = setup({ voice: "say:Silero xenia", lang: "ru-RU", voices: [] });
  await t.start(); await flush(); t.callFn = async () => [{ name: "Silero xenia", lang: "ru_RU" }]; await t.fire("settings");  // set up, with it
  const sel = t.picker(), all = sel.find(n => n.tag === "optgroup").kids;
  assert.equal(localStorage.getItem("coteam.voice"), "say:Silero xenia"); assert.deepEqual(all.filter(o => o.props.selected).map(o => o.text()), ["Silero xenia (ru_RU)"]);
  assert.equal(sel.kids.some(o => o.text?.().includes("not set up")), false);
}
// focus stays on the switch when Stop voice goes
{
  const t = setup({}); const api = await t.start(); t.feedFn = feedOf([item("F.")]); await t.fire("tick");
  t.stop().focus(); synth.spoken[0].onend(); await flush();
  assert.equal(document.activeElement, t.sw());
}
// say(): spoken now with the switch off, no name before it, in the order given; the promise says whether the sound ended
{
  const t = setup({ on: false }); const api = await t.start(); const got = [];
  api.say("One.").then(v => got.push(["one", v])); api.say("Two.").then(v => got.push(["two", v])); await flush();
  assert.deepEqual(synth.spoken.map(u => u.text), ["One."]); assert.equal(api.busy(), true); assert.equal(t.stop().text(), "Stop voice"); assert.deepEqual(got, []);
  synth.spoken[0].onend(); await flush(); assert.deepEqual(got, [["one", true]]); assert.equal(synth.spoken[1].text, "Two.");
  synth.spoken[1].onerror(); await flush(); assert.deepEqual(got, [["one", true], ["two", false]]); assert.equal(api.busy(), false); assert.equal(t.feeds.length, 0);
  // Stop voice; a recording holds it; turned off
  const r = api.say("Three."); await flush(); t.stop().click(); assert.equal(await r, false);
  api.hold(true); const h1 = api.say("Held."); await flush(); assert.equal(synth.spoken.length, 3); api.hold(false); assert.equal(synth.spoken.length, 4); synth.spoken[3].onend(); assert.equal(await h1, true);
  const o = api.say("Off."); await t.fire("off"); assert.equal(await o, false); assert.equal(await api.say("After."), false); assert.equal(synth.spoken.length, 5);
  const s = setup({ speech: false }); assert.equal(await (await s.start()).say("x"), false);
}
// say() with Silero: one render at a time, the next made while the one before plays; hush drops them all and what comes after isn't held up
{
  const t = setup({ on: false, voice: "say:Silero xenia" }); const api = await t.start(); const renders = [], got = [];
  t.callFn = (name, args) => name === "voices" ? Promise.resolve([{ name: "Silero xenia" }]) : new Promise(ok => renders.push([args.text, ok]));
  const texts = () => renders.map(r => r[0]), say = x => api.say(x).then(v => got.push([x, v]));
  say("A."); say("B."); say("C."); await flush(); assert.deepEqual(texts(), ["A."]);
  renders[0][1]("WAV"); await flush(); const p = players[0]; assert.equal(p.src, "blob:0"); assert.deepEqual(texts(), ["A.", "B."]);  // B while A plays
  renders[1][1]("WAV"); await flush(); assert.deepEqual(texts(), ["A.", "B.", "C."]); assert.equal(p.src, "blob:0");
  p.paused = false; p.ended = true; p.onended(); await flush(); assert.equal(p.src, "blob:1"); assert.deepEqual(got, [["A.", true]]); p.ended = false;
  api.hush(); await flush(); assert.equal(p.paused, true); assert.deepEqual(got, [["A.", true], ["B.", false], ["C.", false]]); assert.equal(api.busy(), false);
  say("D."); say("E."); await flush(); assert.deepEqual(texts(), ["A.", "B.", "C.", "D."]);  // C's render hangs: D doesn't wait for it
  api.hush(); renders[3][1]("WAV"); await flush(); assert.deepEqual(texts(), ["A.", "B.", "C.", "D."]); assert.equal(p.src, "blob:1"); assert.equal(revoked.includes("blob:2"), true);  // E was never made
  say("F."); await flush(); renders[4][1](Promise.reject(new Error("no"))); await flush(); assert.equal(synth.spoken.at(-1).text, "F.");  // the browser's voice
  synth.spoken.at(-1).onend(); await flush(); assert.deepEqual(got.at(-1), ["F.", true]);
  p.refuse = "NotAllowedError"; say("G."); await flush(); renders[5][1]("WAV"); await flush(); assert.deepEqual(got.at(-1), ["G.", false]);
}
// a mic that starts while a sound is being made: nothing sounds until it is done, a summary's or say()'s; hush drops the made clip
{
  const t = setup({ voice: "say:Silero xenia" }); const api = await t.start(); const renders = [], got = [];
  t.callFn = (name) => name === "voices" ? Promise.resolve([{ name: "Silero xenia" }]) : new Promise(ok => renders.push(ok));
  t.feedFn = feedOf([item("Held.")]); await t.fire("tick"); api.hold(true); renders[0]("WAV"); await flush();
  const p = players[0]; assert.equal(p.plays, 0); assert.equal(api.busy(), true); assert.deepEqual(revoked, []); assert.equal(api.audible(), false);  // held: nothing sounds yet
  api.hold(false); await flush(); assert.equal(p.plays, 1); assert.equal(p.src, "blob:0"); p.paused = false; p.ended = true; p.onended(); await flush(); p.ended = false;
  api.say("Said.").then(v => got.push(v)); await flush(); api.hold(true); renders[1]("WAV"); await flush(); assert.equal(p.plays, 1);
  api.hold(false); api.hold(true); await flush(); assert.equal(p.plays, 1);  // the mic again at once: still waits
  api.hush(); await flush(); assert.deepEqual(got, [false]); assert.equal(revoked.includes("blob:1"), true); api.hold(false); await flush(); assert.equal(p.plays, 1);
}
// the same for the browser's voice, waiting for its list
{
  const t = setup({ on: false, voice: "Not listed" }); const api = await t.start();
  api.say("Later."); api.hold(true); await adv(1500); assert.equal(synth.spoken.length, 0);
  api.hold(false); assert.equal(synth.spoken.length, 1);
}
// a Silero sound: true only when played to its end; one that is paused, gets no further or is hushed is given up, its URL revoked, the next goes on
{
  const t = setup({ on: false, voice: "say:Silero xenia" }); const api = await t.start(); const got = [], say = x => api.say(x).then(v => got.push([x, v]));
  say("Long."); say("Stuck."); say("Paused."); say("Hushed."); await flush(); const p = players[0]; p.currentTime = 0;
  for (let i = 1; i <= 4; i++) { p.currentTime = i; await adv(5000); }
  assert.deepEqual(got, []); p.paused = false; p.ended = true; p.onended(); await flush(); assert.deepEqual(got, [["Long.", true]]); p.ended = false;
  await adv(10000); assert.deepEqual(got.at(-1), ["Stuck.", false]); assert.equal(revoked.includes("blob:1"), true); assert.equal(p.src, "blob:2");
  p.paused = true; p.onpause(); await flush(); assert.deepEqual(got.at(-1), ["Paused.", false]); assert.equal(revoked.includes("blob:2"), true); assert.equal(p.src, "blob:3");
  api.hush(); await flush(); assert.deepEqual(got.at(-1), ["Hushed.", false]); assert.equal(revoked.includes("blob:3"), true);  // no event came for it
  assert.equal(api.busy(), false); assert.equal([...timers.values()].filter(x => x.every).length, 0);
}
// say() cuts a summary being read, which is read again after it
{
  const t = setup({}); const api = await t.start(); t.feedFn = feedOf([item("Long one."), item("Next.")]); await t.fire("tick");
  const r = api.say("Now."); await flush(); assert.equal(synth.cancelled, 1); assert.equal(synth.spoken[1].text, "Now.");
  synth.spoken[0].onend(); await flush(); assert.equal(synth.spoken.length, 2);  // the cut one's late end is nobody's
  synth.spoken[1].onend(); assert.equal(await r, true); assert.equal(synth.spoken[2].text, "Web, Lead. Long one.");
  synth.spoken[2].onend(); await flush(); assert.equal(synth.spoken[3].text, "Web, Lead. Next.");
}
console.log(JSON.stringify(out));
"""],
                             capture_output=True, text=True, env={**os.environ, "MOD": str(ROOT / "plugins" / "spoken-summaries" / "page.mjs")})
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout), {"send_on": {"lang": "", "gender": ""}})

    SILERO = {"speak": {"timeout": 80, "wait": 10, "reply": "audio/wav"}, "voices": {"timeout": 5}}

    def test_silero_program(self):
        fake, model = self.tmp / "python", self.tmp / "ru.pt"
        fake.write_text(f"#!{sys.executable}\n" + r'''
import json, os, sys, time
a = sys.argv[1:]
lines = sys.stdin.buffer.read().decode().split("\n")
with open(__file__ + ".log", "a") as f:
    f.write(json.dumps([a, lines]) + "\n")
while any("держу" in x for x in lines) and not os.path.exists(__file__ + ".go"):
    time.sleep(0.02)
if any("фейл" in x for x in lines):
    sys.exit(1)
if any("пусто" in x for x in lines):  # exits 0 with no frames: a header alone, as the real script would write
    with __import__("wave").open(a[-1], "wb") as w:
        w.setparams((1, 2, 48000, 0, "NONE", ""))
    sys.exit(0)
open(a[-1], "wb").write(b"" if any("ничего" in x for x in lines) else ("RIFF " + " / ".join(lines) + " " * 44).encode())
''')
        fake.chmod(0o755)
        model.write_bytes(b"m")
        d = self.program("silero", "spoken-summaries", self.SILERO, {"python": str(fake)})  # no model yet

        def speak(voice, text):
            code, ctype, body = self.call("speak", {"voice": voice, "text": text}, "silero")
            return code, ctype, body.decode() if code == 200 else json.loads(body)["error"]

        voices = lambda: json.loads(self.call("voices", {}, "silero")[2])
        self.assertEqual((voices(), speak("Silero xenia", "привет")[2]), ([], "no such voice"))
        self.assertEqual(self.web("/api/plugin", {"id": "silero", "on": True, "settings": {"python": str(fake), "model": str(model)}})[0], 200)
        self.assertEqual(voices(), [{"name": f"Silero {v}", "lang": "ru_RU"} for v in ("xenia", "baya", "aidar", "kseniya")])
        self.web("/api/plugin", {"id": "silero", "on": True, "settings": {"python": str(model), "model": str(model)}})  # not executable
        self.assertEqual(voices(), [])
        self.web("/api/plugin", {"id": "silero", "on": True, "settings": {"python": str(fake), "model": str(model)}})

        said = "Ветка front готова. Тестов 380!\nДальше?"
        code, kind, audio = speak("Silero baya", said)
        self.assertEqual((code, kind, audio.rstrip()), (200, "audio/wav", "RIFF ветка фронт готова. / тестов триста восемьдесят! / дальше?"))
        args, lines = json.loads(Path(f"{fake}.log").read_text())
        self.assertEqual(args[:2], ["-I", "-c"])
        self.assertIn('load_pickle("tts_models", "model")', args[2])
        compile(args[2], "silero", "exec")  # the real run needs torch, so only its syntax is checked here
        self.assertEqual(args[3:5], [str(model), "baya"])
        self.assertEqual(lines, ["ветка фронт готова.", "тестов триста восемьдесят!", "дальше?"])
        self.assertFalse(os.path.exists(os.path.dirname(args[5])))  # the temp folder is gone
        for voice, bad, why in [("Silero nobody", "да", "no such voice"), ("Silero xenia", "... — !", "nothing to say"),
                                ("Silero xenia", "д" * 1001, "1 to 1000"), ("Silero xenia", "   ", "1 to 1000"), ("Silero xenia", "фейл", "silero failed: CalledProcessError"),
                                ("Silero xenia", "пусто", "silero wrote no audio"), ("Silero xenia", "ничего", "silero wrote no audio"),
                                (None, "да", "no such voice"), ("Silero xenia", 5, "1 to 1000")]:
            code, _, error = speak(voice, bad)
            self.assertEqual(code, 400, (voice, bad))
            self.assertIn(why, error)
        self.assertEqual(self.call("nothing", {}, "silero")[0], 400)  # a call the manifest doesn't have

        # a render holds up nobody else, and only one runs at a time (a second gives up as busy after the manifest's wait)
        (d / "plugin.json").write_text(json.dumps({"api": 1, "settings": [{"key": "python", "type": "file"}, {"key": "model", "type": "file"}],
                                                    "calls": {**self.SILERO, "speak": {**self.SILERO["speak"], "wait": 0.3}}}))
        rendered = lambda: len(Path(f"{fake}.log").read_text().splitlines())
        before, held = rendered(), []
        t = threading.Thread(target=lambda: held.append(speak("Silero xenia", "держу")[0]))
        t.start()
        self.wait_for(lambda: rendered() == before + 1, "the render")
        with urllib.request.urlopen(f"http://127.0.0.1:{self.api_port}/api/overview", timeout=5) as r:
            self.assertEqual(r.status, 200)
        code, _, error = speak("Silero xenia", "да")
        self.assertEqual((code, error[:5]), (400, "busy:"), error)
        self.assertEqual((held, rendered()), ([], before + 1))
        Path(f"{fake}.go").touch()
        t.join(10)
        self.assertEqual((held, speak("Silero xenia", "да")[0]), ([200], 200))  # and the lock was let go

    def test_silero_text(self):
        mod = self.program_module("spoken-summaries")
        for digits, words in [("0", "ноль"), ("7", "семь"), ("12", "двенадцать"), ("40", "сорок"), ("101", "сто один"), ("380", "триста восемьдесят"),
                              ("1000", "одна тысяча"), ("2002", "две тысячи два"), ("11000", "одиннадцать тысяч"), ("21000", "двадцать одна тысяча"),
                              ("1000000", "один миллион"), ("5000300", "пять миллионов триста"), ("3000000021", "три миллиарда двадцать один"),
                              ("007", "ноль ноль семь"), ("1" * 13, " ".join(["один"] * 13))]:
            self.assertEqual(mod.number_words(digits), words, digits)
        for text, lines in [("Front, back-whisper: README.", ["фронт, бак-виспер: ридме."]),
                            ("Team lead, C++ и v5.", ["тим лид, к плюс плюс и в пять."]),
                            ("Коммит 38b6cd8.", ["коммит тридцать восемь б шесть кд восемь."]),
                            ("Версия 3.9, доля 0,5 — snake_case", ["версия три точка девять, доля ноль запятая пять — снаке касе"]),
                            ("Да.Нет. ... 🙂 !", ["да.нет."]), ("", []),
                            ("Их 1 000, 12 500 и 3 000 000.", ["их одна тысяча, двенадцать тысяч пятьсот и три миллиона."]),
                            ("В 2026 100 раз, 5 10.", ["в две тысячи двадцать шесть сто раз, пять десять."]),
                            ("-25%, (−3) и 2,5 %", ["минус двадцать пять процентов, (минус три ) и два запятая пять процентов"]),
                            ("v5-6, 2-3 - 4", ["в пять - шесть, два - три - четыре"])]:
            self.assertEqual(mod.silero_chunks(text), lines, text)
        long = mod.silero_chunks("слово " * 200 + "а" * 700 + ". Всё")
        self.assertTrue(all(len(x) <= mod.CHUNK for x in long), [len(x) for x in long])
        self.assertEqual("".join(long).replace(" ", ""), "слово" * 200 + "а" * 700 + ".всё")

    def test_old_tool_settings_in_config_json_are_ignored(self):
        # an older version's whisper and silero paths: read as unset, and the first save drops them
        (self.root / "config.json").write_text(json.dumps({"whisper": {"bin": "./w", "model": "ggml.bin"}, "silero": {"python": "/v/p"}, "awake": "on"}))
        self.background_api()
        conf = self.get_json("/api/config")
        self.assertEqual(conf["awake"], "on")
        self.assertNotIn("whisper", conf)
        self.assertNotIn("silero", conf)
        self.assertEqual(self.post("/api/config", {"terminal": "iTerm"})[0], 200)
        saved = json.loads((self.root / "config.json").read_text())
        self.assertEqual((saved.get("terminal"), "whisper" in saved, "silero" in saved), ("iTerm", False, False))
        unknown = self.web("/api/nothing-here", {})
        for gone in ("/api/speak", "/api/transcribe"):
            self.assertEqual(self.web(gone, {})[0::2], unknown[0::2], gone)  # the same answer as for any route that isn't there
        self.assertEqual(self.web("/api/voices")[0], self.web("/api/nothing-here")[0])

    WHISPER = {"transcribe": {"timeout": 60, "wait": 0}}

    # voice-input's page.mjs under node: a fake `coteam` object (only what design/plugins/PLAN.md section 2 gives), a small fake DOM, timers fired by hand,
    # a fake microphone, recorder and audio contexts, a fake Recognition and a stub of spoken-summaries (the object its module returns)
    VOICE_JS = r"""
// voice-input's page.mjs under node: a fake `coteam` object, DOM nodes, timers by hand, a fake microphone, recorder and audio contexts
class N { constructor(tag) { this.tag = tag; this.attrs = {}; this.kids = []; this.textContent = ""; this.hidden = false; }
  setAttribute(k, v) { this.attrs[k] = String(v); } append(...k) { this.kids.push(...k); } replaceChildren(...k) { this.kids = k; } }
const h = (tag, props, ...kids) => { const n = new N(tag);
  for (const [k, v] of Object.entries(props || {})) if (k.startsWith("on")) n[k] = v; else if (k === "hidden") n.hidden = !!v; else if (v != null && v !== false) n.setAttribute(k, v === true ? "" : v);
  n.append(...kids.flat(Infinity).filter(k => k != null && k !== false && k !== "")); return n; };
const el = (tag, cls, text) => h(tag, cls ? { class: cls } : null, text);
const store = {}, placed = [], handlers = {}, timers = new Map(), calls = [], submits = [], sentLog = [], holds = [], mods = {};
let booting = false, timerId = 0, now = 1000, tick = null, open = null, box = "", level = 0, gum, reply, keydown = null, errNode = new N("div");
globalThis.window = {};
globalThis.localStorage = { getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = v; } };
globalThis.document = { createElementNS: (ns, tag) => new N(tag), createElement: tag => new N(tag), querySelector: () => open, hidden: false };
const nav = { language: "ru-RU", languages: ["ru-RU", "en-US"], mediaDevices: { getUserMedia: () => gum() } };
Object.defineProperty(globalThis, "navigator", { value: nav, configurable: true });
globalThis.addEventListener = (type, f) => { if (type === "keydown") keydown = f; }; globalThis.removeEventListener = (type, f) => { if (type === "keydown" && keydown === f) keydown = null; };
Date.now = () => now;
let ticking = 0;
globalThis.setInterval = f => (tick = f, ++ticking); globalThis.clearInterval = id => { if (id === ticking) tick = null; };
globalThis.setTimeout = (f, ms) => (timers.set(++timerId, [f, ms]), timerId); globalThis.clearTimeout = id => timers.delete(id);  // fired by hand
const track = { stopped: 0, stop() { this.stopped++; } }, stream = { getTracks: () => [track] };
const recs = [], made = [];
const closed = { n: 0, throws: false };
globalThis.AudioContext = class { resume() {} close() { closed.n++; if (closed.throws) throw new Error("close"); return Promise.resolve(); } createMediaStreamSource() { return { connect() {}, disconnect() {} }; }
  createAnalyser() { return { fftSize: 8, getFloatTimeDomainData: a => a.fill(level) }; }
  async decodeAudioData() { return { duration: 0.001 }; } };
globalThis.OfflineAudioContext = class { constructor(...a) { made.push(a); } createBufferSource() { return { connect() {}, start() {} }; }
  async startRendering() { return { getChannelData: () => new Float32Array([0, 1, -1, 2]) }; } };
globalThis.MediaRecorder = class { constructor() { recs.push(this); this.mimeType = "audio/webm"; }
  start(ms) { this.state = "recording"; this.slice = ms; } stop() { this.state = "inactive"; this.ondataavailable?.({ data: new Blob(["sound"]) }); this.done = this.onstop?.(); } };
const chat = { team: "t", member: "lead", topic: "", shown: true, busy: false, queued: 0, at: 1 };
const names = ["lead", "QA Bot"], coteam = {
  h, el, poll: f => async () => { try { await f(); } catch (e) { errNode.textContent = e.message; } },
  guard: f => async (...a) => { errNode.textContent = ""; try { await f(...a); } catch (e) { errNode.textContent = e.message; } },
  add: (place, node) => { placed.push([place, node]); return node; },
  on: (ev, f) => { (handlers[ev] ||= []).push(f); },
  call: async (name, args) => { calls.push({ name, args }); return reply(name, args); },
  found: { bin: true, model: true }, settings: {}, chat: () => ({ ...chat }), members: () => names,
  text: v => v === undefined ? box : void (box = String(v)),
  submit: () => { const info = { by: "form", team: "t", member: chat.member, topic: "", fixed: false, text: box }; submits.push(box); emit("send", info); box = ""; sentLog.push(info); },
  get: id => { if (booting) throw new Error("get while starting"); return mods[id]; },
};
const emit = (ev, arg) => (handlers[ev] || []).forEach(f => f(arg));
const node = id => placed.map(p => p[1]).find(n => n.attrs?.id === id);
const wait = () => new Promise(r => queueMicrotask(r)).then(() => new Promise(r => setImmediate(r))), settle = async () => { await wait(); await wait(); };
const run = (loudness, ms) => { level = loudness; for (let t = 0; t < ms && tick; t += 100) { now += 100; tick(); } };
const fire = async ms => { for (const [id, [f, after]] of [...timers]) if (after === ms) { timers.delete(id); f(); } await settle(); };
const { default: boot } = await import(process.env.PAGE);
const fresh = (win = {}, pre = {}) => {  // a new page: the module's function again, with what the browser has
  for (const k of Object.keys(handlers)) delete handlers[k];
  for (const k of Object.keys(mods)) delete mods[k];
  Object.assign(mods, pre);
  for (const a of [placed, calls, submits, sentLog, holds]) a.length = 0;
  Object.assign(chat, { member: "lead", busy: false, queued: 0, at: 1 }); Object.assign(coteam.found, { bin: true, model: true });
  for (const k of Object.keys(store)) delete store[k];
  for (const k of Object.keys(window)) delete window[k];
  Object.assign(window, win); nav.mediaDevices = { getUserMedia: () => gum() }; open = null; box = ""; errNode.textContent = ""; level = 0; tick = null; timers.clear();
  gum = async () => stream; reply = async () => ({ text: "hello" });
  booting = true; try { return boot(coteam); } finally { booting = false; }
};
const sentOk = (ok = true, i = sentLog.length - 1) => emit("sent", { ...sentLog[i], ok, at: chat.at });
const shown = () => [node("micbtn").hidden, node("talkbtn").hidden];
const stub = (over = {}) => { const s = { log: [], quiet: [], stopped: [], isbusy: false, on: () => true, start() { s.log.push("start"); }, busy: () => s.isbusy, hush() { s.log.push("hush"); },
  hold(v) { holds.push(v); }, read: async () => { s.log.push("read"); return true; }, lang: () => "uk-UA", gender: () => "", onQuiet(f) { s.quiet.push(f); }, onStopped(f) { s.stopped.push(f); }, ...over }; return s; };
const Rec = class { constructor() { Rec.all.push(this); this.log = []; } start() { this.log.push("start"); } stop() { this.log.push("stop"); } abort() { this.log.push("abort"); } };
Rec.all = [];
const synth = { getVoices: () => [{ lang: "en_GB" }, { lang: "fr-FR" }] };
"""

    def voice_page(self, scenario):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        res = subprocess.run(["node", "--input-type=module", "-e", self.VOICE_JS + scenario], capture_output=True, text=True,
                             env={**os.environ, "PAGE": (ROOT / "plugins" / "voice-input" / "page.mjs").as_uri()})
        self.assertEqual(res.returncode, 0, res.stderr[-3000:])
        return json.loads(res.stdout)

    def test_voice_input_buttons(self):
        # the mic needs the browser's recognition or a Whisper that is set up and a microphone; Conversation also needs spoken-summaries
        out = self.voice_page(r"""
const out = {};
const cases = [["none", {}, false], ["rec", { SpeechRecognition: Rec }, false], ["rec+ss", { SpeechRecognition: Rec, speechSynthesis: synth }, true],
  ["whisper", { MediaRecorder }, false], ["wh+ss", { MediaRecorder, speechSynthesis: synth }, true]];
out.shown = [];
for (const [name, win, withSs] of cases) { await fresh(win); if (withSs) mods["spoken-summaries"] = stub(); emit("plugins"); out.shown.push([name, ...shown()]); }
await fresh({ MediaRecorder }); coteam.found.model = false; emit("settings"); out.shown.push(["nomodel", ...shown()]);
coteam.found.model = true; emit("settings"); out.shown.push(["model", ...shown()]);
nav.mediaDevices = undefined; emit("settings"); out.shown.push(["nogum", ...shown()]);
console.log(JSON.stringify(out));
""")
        self.assertEqual(out, {'shown': [['none', True, True],
                   ['rec', False, True],
                   ['rec+ss', False, False],
                   ['whisper', False, True],
                   ['wh+ss', False, False],
                   ['nomodel', True, True],
                   ['model', False, True],
                   ['nogum', True, True]]})

    def test_voice_input_mic(self):
        # the language order, Escape, leaving, typing, a hand-sent message, the browser's local recognition and its errors
        out = self.voice_page(r"""
const out = {};
const on = () => node("micbtn").attrs["aria-pressed"] === "true", click = () => node("micbtn").onclick(), esc = more => { keydown({ key: "Escape", preventDefault() {}, ...more }); return on(); };
const lang = async (miclang, ss) => { await fresh({ SpeechRecognition: Rec, speechSynthesis: synth }); emit("plugins"); if (ss) { mods["spoken-summaries"] = ss; emit("plugins"); } if (miclang) store["coteam.miclang"] = miclang; await click(); if (!Rec.all.length) throw new Error("no rec: " + errNode.textContent + node("micbtn").hidden); const l = Rec.all.at(-1).lang; await click(); return l; };
out.lang = [await lang("fr-FR", stub()), await lang("", stub()), await lang("", stub({ lang: () => "" })), await lang(undefined, null), await lang("", stub({ lang: () => { throw new Error("x"); } }))];
// the picker
await fresh({ SpeechRecognition: Rec, speechSynthesis: synth }); mods["spoken-summaries"] = stub(); store["coteam.miclang"] = "de-DE"; emit("plugins");
const sel = placed.find(p => p[0] === "settings")[1].kids.at(-1);
out.picker = sel.kids.map(o => [o.attrs.value, o.kids[0], o.attrs.selected ?? null]);
await fresh({ SpeechRecognition: Rec });
out.esc = [];
await click(); out.esc.push(keydown !== null, esc({ defaultPrevented: true }), esc({ isComposing: true }));
open = {}; out.esc.push(esc()); open = null; out.esc.push(esc());  // an open dialog or popover closes first
box = "typed"; await click(); emit("leave"); out.leave = [on(), box];  // another chat, a closed composer: the box is as it was
box = "typed"; await click(); box = "typed more"; emit("typed"); out.typed = [on(), box, Rec.all.at(-1).log.at(-1)];  // typing keeps what is there
box = "typed"; await click(); const r = Rec.all.at(-1); r.onresult({ results: [[{ transcript: "hi there" }]].map(x => Object.assign(x, { isFinal: false })) }); out.interim = [box];
coteam.submit(); out.manual = [on(), box, r.log.at(-1), submits.at(-1)]; sentOk();  // sent by hand: the mic stops, the box goes as it is
// local recognition
const R = Rec; let state = "available"; const installs = [];
R.available = async () => state; R.install = async o => { installs.push(o.langs); };
const last = () => [Rec.all.at(-1).processLocally ?? null, Rec.all.at(-1).log.join()];
out.local = []; await click(); out.local.push(last()); await click();
state = "downloadable"; await click(); out.local.push(last(), [...installs]); await click();
const a = click(), b = click(); await a; await b; out.local.push(last());  // cancelled while asked: never starts
// a heard sentence is sent; errors in plain words
await click(); const q = Rec.all.at(-1); q.onresult({ results: Object.assign([[{ transcript: "hello" }]], {}) }); q.results = 0;
await fresh({ SpeechRecognition: Rec }); box = "was"; await click(); const w = Rec.all.at(-1);
w.onresult({ results: [Object.assign([{ transcript: "hello" }], { isFinal: true })] }); w.onend(); out.heard = [box, submits, on()]; sentOk();
await click(); Rec.all.at(-1).onerror({ error: "not-allowed" }); await settle(); out.err = [errNode.textContent.slice(0, 30), on()];
await click(); Rec.all.at(-1).onerror({ error: "aborted" }); out.err.push(on()); Rec.all.at(-1).onerror({ error: "weird" }); await settle(); out.err.push(errNode.textContent, on());
console.log(JSON.stringify(out));
""")
        self.assertEqual(out, {'lang': ['fr-FR', 'uk-UA', 'ru-RU', 'ru-RU', 'ru-RU'],
         'picker': [['', 'Same as the voice', None],
                    ['en-GB', 'English (United Kingdom)', None],
                    ['en-US', 'English (United States)', None],
                    ['fr-FR', 'French (France)', None],
                    ['de-DE', 'German (Germany)', ''],
                    ['ru-RU', 'Russian (Russia)', None],
                    ['uk-UA', 'Ukrainian (Ukraine)', None]],
         'esc': [True, True, True, True, False],
         'leave': [False, 'typed'],
         'typed': [False, 'typed more', 'abort'],
         'interim': ['typed hi there'],
         'manual': [False, '', 'abort', 'typed hi there'],
         'local': [[True, 'start'], [None, 'start'], [['ru-RU']], [None, 'abort']],
         'heard': ['', ['was hello'], False],
         'err': ["The microphone isn't allowed: ", False, True, 'Speech recognition failed: weird', False]})

    def test_voice_input_whisper(self):
        # Whisper: recording, silence, live words, one request at a time, retry when busy, errors, and off while recording
        out = self.voice_page(r"""
const out = {};
const whisper = () => fresh({ MediaRecorder, SpeechRecognition: Rec });
await whisper();
const mic = () => node("micbtn").attrs["aria-pressed"] === "true", noteText = () => node("micnote").textContent, ask = () => calls.splice(0).length;
const start = async () => { gum = async () => stream; reply = async () => ({ text: "hello" }); await node("micbtn").onclick(); };
const done = async () => { await recs.at(-1).done; await wait(); };
const end = () => [calls.length + calls.splice(0).length - calls.length, submits.splice(0), box, noteText(), mic(), track.stopped > 0 && !(track.stopped = 0)];
const leave = () => emit("leave");
const cleanup = () => { sentLog.splice(0); emit("sent", { by: "form", team: "t", member: "lead", topic: "", fixed: false, text: "x", ok: true, at: 1 }); };  // a send that was answered
let notes = [];
reply = async () => ({ text: "hello" });
box = "typed"; await start(); out.listening = [noteText(), mic()];
run(0.2, 500); run(0, 1700); out.pause = [!!tick]; run(0, 100); out.pause.push(!!tick); await done();
const { name, args } = calls[0], wav = Buffer.from(args.audio, "base64");
out.post = [name, args.lang, args.prompt, made.splice(0)];
out.wav = [wav.toString("ascii", 0, 4), wav.toString("ascii", 8, 16), wav.readUInt32LE(4), wav.readUInt16LE(20), wav.readUInt16LE(22), wav.readUInt32LE(24), wav.readUInt32LE(28),
  wav.readUInt16LE(34), wav.readUInt32LE(40), [0, 1, 2, 3].map(i => wav.readInt16LE(44 + i * 2))];
calls.length = 0; out.sent = [submits.splice(0), box, noteText(), mic(), track.stopped > 0]; track.stopped = 0; cleanup();
const counts = () => [calls.splice(0).length, submits.splice(0), box, noteText(), mic(), track.stopped > 0 && !(track.stopped = 0)];
await start(); run(0, 8000); out.silence = [!!tick]; run(0, 100); await done(); out.silence.push(counts());
await start(); run(0.2, 60000); out.longest = [!!tick]; run(0.2, 100); await done(); out.longest.push(counts()[0]); cleanup();
const failing = async answer => { await start(); reply = answer; box = "kept"; run(0.2, 100); run(0, 2000); await done(); return counts(); };
out.empty = await failing(async () => ({ text: " " }));
out.invented = [errNode.textContent, await failing(async () => ({ text: "", dropped: true })), errNode.textContent];
out.broken = [await failing(async () => { throw new Error("whisper failed: OSError"); }), errNode.textContent];
let free; await start(); reply = () => new Promise(ok => free = ok); box = "kept"; run(0.2, 100); run(0, 2000); await settle();
out.late = [noteText()]; leave(); free({ text: "late" }); await done(); out.late.push(counts());
let give; gum = () => new Promise(ok => give = ok); const n = recs.length, asked = node("micbtn").onclick(); await node("micbtn").onclick(); give(stream); await asked; out.asked = [recs.length - n, counts()];
gum = async () => { throw Object.assign(new Error("no"), { name: "NotAllowedError" }); }; await node("micbtn").onclick(); await settle(); out.denied = [errNode.textContent.slice(0, 29), counts().slice(2, 5)];
// a recording that ends by anything but the meter is a failure: half a dictation isn't sent
const cut = async how => { await start(); errNode.textContent = ""; box = "kept"; run(0.2, 100); how(); await settle(); const r = [counts(), errNode.textContent]; leave(); return r; };
out.cut = [await cut(() => recs.at(-1).onerror?.()), await cut(() => track.onended?.()), await cut(() => recs.at(-1).stop())];
// the mic's hold on the reading: kept while it records, let go once it stops, while the words are written, and when it is let go
mods["spoken-summaries"] = stub(); emit("plugins");
await start(); holds.length = 0; reply = () => new Promise(ok => free = ok); run(0.2, 100); out.holds = [[...holds]]; run(0, 2000); await settle();
out.holds.push([...holds], mic()); free({ text: "" }); await done(); out.holds.push([...holds]);
await start(); holds.length = 0; leave(); out.holds.push([...holds]);
// the words so far, while speaking: a chunk each second, a pass every 2 s of it, one request at a time
errNode.textContent = ""; submits.length = 0; calls.length = 0; box = "typed";
const chunk = async () => { recs.at(-1).ondataavailable({ data: new Blob(["more"]) }); await settle(); };
const hold = () => { reply = () => new Promise(ok => free = ok); }, speak = async ms => { run(0.2, ms); await chunk(); };
const quiet = async () => { run(0, 1800); await settle(); };  // the pause that ends a recording
await start(); await chunk(); out.live = [recs.at(-1).slice, ask()];
await speak(500); out.live.push(ask());  // speech has only just begun
await speak(1400); out.live.push(ask(), box, noteText(), submits.length);
now += 2000; await chunk(); out.live.push(ask());  // nothing new heard since
reply = async () => { throw new Error("busy: another recording is being transcribed"); }; await speak(2000);
out.failed = [ask(), box, errNode.textContent, mic()];
hold(); await speak(2000); await speak(2000); out.one = [ask()];
await quiet(); out.one.push(ask(), noteText());  // the last request waits for the one under way
const lastFree = free; hold(); lastFree({ text: "half" }); await settle(); out.one.push(ask(), box);
free({ text: "whole" }); await done(); out.one.push(counts()[1]); cleanup();
// a cancel drops what comes later; the next recording still waits for the request the last one left
const left = async () => { box = "kept"; await start(); hold(); await speak(2000); ask(); return free; };
let old = await left(); leave(); old({ text: "late" }); await settle(); out.dropped = [box, ask(), submits.length];
old = await left(); leave(); await start(); hold(); run(0.2, 100); await quiet(); out.next = [ask()]; old({ text: "late" }); await settle(); out.next.push(ask(), box); free({ text: "new" }); await done(); out.next.push(counts()[1]); cleanup();
old = await left(); await quiet(); leave(); made.splice(0); old({ text: "late" }); await done(); await settle(); out.gone = [ask(), made.length, box, submits.length];
// "busy:" at the end (another window has the server): asked again; given up, the words shown so far stay in the box
const busy = async () => { throw new Error("busy: another recording is being transcribed"); };
const halfway = async () => { box = "typed"; errNode.textContent = ""; await start(); reply = async () => ({ text: "half" }); await speak(2000); ask(); };
const failed = () => [ask(), box, errNode.textContent, noteText(), mic(), submits.length];
await halfway(); reply = busy; await quiet(); out.retry = [ask(), noteText()];
reply = async () => ({ text: "whole" }); await fire(1000); await done(); out.retry.push(ask(), counts()[1]); cleanup();
await halfway(); reply = busy; await quiet(); ask(); await fire(1000); now += 70001; await fire(1000); await done(); out.givenUp = failed();
await halfway(); reply = busy; await quiet(); ask(); leave(); made.splice(0); await fire(1000); await done(); out.quit = [ask(), made.length, box];
// a request that never answers: the final one is given up, and one left behind lets a later recording have its turn
await halfway(); hold(); await quiet(); await fire(70000); await done(); out.timeout = failed();
await left(); leave(); await start(); run(0.2, 100); await quiet(); out.hung = [ask()];
reply = async () => ({ text: "new" }); await fire(70000); await done(); out.hung.push(ask(), counts()[1]);
// turned off while recording: the mic is let go at once and the words that come later are dropped; off again alone (no spoken summaries) too
await whisper(); box = "kept"; await start(); run(0.2, 100); reply = () => new Promise(ok => free = ok); run(0, 2000); await settle();
out.off = [noteText(), mic()]; emit("off"); out.off.push(mic(), noteText(), track.stopped > 0, box, keydown, node("micbtn").hidden); free({ text: "late" }); await done(); await settle(); out.off.push(submits.length, box);
console.log(JSON.stringify(out));
""")
        self.assertEqual(out, {'listening': ['Listening…', True],
         'pause': [True, False],
         'post': ['transcribe', 'ru-RU', 'lead, QA Bot', [[1, 16, 16000]]],
         'wav': ['RIFF', 'WAVEfmt ', 44, 1, 1, 16000, 32000, 16, 8, [0, 32767, -32767, 32767]],
         'sent': [['typed hello'], '', '', False, True],
         'silence': [True, [0, [], '', '', False, True]],
         'longest': [True, 1],
         'empty': [1, [], 'kept', '', False, True],
         'invented': ['', [1, [], 'kept', '', False, True], "Didn't hear anything."],
         'broken': [[1, [], 'kept', '', False, True], 'whisper failed: OSError'],
         'late': ['Transcribing…', [1, [], 'kept', '', False, True]],
         'asked': [0, [0, [], 'kept', '', False, True]],
         'denied': ["The microphone isn't allowed:", ['kept', '', False]],
         'cut': [[[0, [], 'kept', '', False, True], 'The recording broke off: nothing was sent.'],
                 [[0, [], 'kept', '', False, True], 'The recording broke off: nothing was sent.'],
                 [[0, [], 'kept', '', False, True], 'The recording broke off: nothing was sent.']],
         'holds': [[], [False], True, [False, False], [False]],
         'live': [1000, 0, 0, 1, 'typed hello', 'Listening…', 0, 0],
         'failed': [1, 'typed hello', '', True],
         'one': [1, 0, 'Transcribing…', 1, 'typed half', ['typed whole']],
         'dropped': ['kept', 0, 0],
         'next': [0, 1, 'kept', ['kept new']],
         'gone': [0, 0, 'kept', 0],
         'retry': [1, 'Transcribing…', 1, ['typed whole']],
         'givenUp': [2, 'typed half', 'busy: another recording is being transcribed', '', False, 0],
         'quit': [0, 0, 'typed'],
         'timeout': [1, 'typed half', 'The transcription timed out.', '', False, 0],
         'hung': [0, 1, ['kept new']],
         'off': ['Transcribing…', True, False, '', True, 'kept', None, False, 0, 'kept']})

    def test_voice_input_record_hooks(self):
        # onTaken: the words are being written; onUse: the chat's mic or Conversation button is starting
        out = self.voice_page(r"""
const out = {}; let taken = 0, used = 0;
let api = fresh({ MediaRecorder, speechSynthesis: synth }); mods["spoken-summaries"] = stub(); emit("plugins");
api.onUse(() => used++);
let r = api.record({ onTaken: () => taken++ }); await settle(); out.record = used;
run(0.2, 300); run(0, 2000); out.taken = taken; await recs.at(-1).done; await r;
r = api.record({ onTaken: () => taken++ }).catch(e => e.name); await settle(); run(0, 8100); await recs.at(-1).done; await r; out.silence = taken;
node("micbtn").onclick(); await settle(); out.mic = used; node("micbtn").onclick(); await settle(); out.stop = used;
node("talkbtn").onclick(); await settle(); out.talk = used;
api = fresh({ SpeechRecognition: Rec }); taken = 0;
r = api.record({ onTaken: () => taken++ }); await settle();
const c = Rec.all.at(-1); c.onresult({ resultIndex: 0, results: [Object.assign([{ transcript: "hi" }], { isFinal: true })] }); c.onend(); await r; out.browser = taken;
console.log(JSON.stringify(out));
""")
        self.assertEqual(out, {"record": 0, "taken": 1, "silence": 1, "mic": 1, "stop": 1, "talk": 2, "browser": 1})

    def test_voice_input_record_keeps_the_mic_open(self):
        # record({keep}): one echo-cancelled stream for recording after recording, the next one while the last is written; speech begins only as
        # onset() asks, not in the first 200 ms; of the quiet before it only half a second is sent; what is read is held only once it has begun
        out = self.voice_page(r"""
const out = {}, asked = [], cuts = [], spoke = [];
globalThis.AudioContext.prototype.decodeAudioData = async () => ({ duration: 10 });
globalThis.OfflineAudioContext.prototype.createBufferSource = () => ({ connect() {}, start: (...a) => cuts.push(a) });
const api = fresh({ MediaRecorder, speechSynthesis: synth }, { "spoken-summaries": stub() }); emit("plugins");
nav.mediaDevices = { getUserMedia: c => (asked.push(c), gum()) };
const replies = []; reply = () => new Promise(ok => replies.push(ok));
let need, aside = true, second, two;
const one = api.record({ keep: true, pause: 1, aside: () => aside, onset: () => need, onSpeech: () => spoke.push(1),
  onTaken: () => { second = api.record({ keep: true, pause: 1, onTaken: () => {} }); two = second.then(t => t, e => e.name); } });
await settle(); out.beside = api.beside();
run(0.5, 200); run(0, 200); out.deaf = [spoke.length, holds.at(-1)];
need = { level: 0.025, ticks: 3 };
run(0.5, 200); run(0, 100); run(0.02, 500); out.short = spoke.length;
run(0.5, 300); out.begun = [spoke, holds.at(-1)];
run(0, 1100); await settle(); await settle();  // its words are not back yet
out.next = [recs.length, [...asked], track.stopped, holds.at(-1)];
// the second is silent: nothing of it goes to Whisper, while the first is still being written
run(0, 8100); await recs.at(-1).done; out.silent = [await two, calls.length];
replies[0]({ text: "one" }); out.one = await one;
out.sent = [[...cuts], made[0][1]];
// speaking in the next, while another is being written: both get their words, and a signal cancels only its own
const stop = new AbortController(), three = api.record({ keep: true, signal: stop.signal, onTaken: () => {} }).catch(e => e.name);
await settle(); run(0.5, 500); run(0, 2000); await settle(); await settle();
const four = api.record({ keep: true }); await settle(); stop.abort(); out.cancelled = await three;
run(0.5, 500); run(0, 2000); await settle(); await settle(); out.turns = calls.length;  // one is written at a time
replies.at(-1)({ text: "gone" }); for (let i = 0; i < 50 && replies.length < 3; i++) await settle(); replies[2]?.({ text: "four" }); out.four = [await four, asked.length];
api.release(); out.released = track.stopped;
const five = api.record({ keep: true }).catch(e => e.name); await settle(); out.again = asked.length;
emit("off"); out.off = [await five, track.stopped];
console.log(JSON.stringify(out));
""")
        self.assertTrue(out["beside"])
        self.assertEqual(out["deaf"], [0, False])  # nothing held: what is read goes on
        self.assertEqual(out["short"], 0)
        self.assertEqual(out["begun"], [[1], True])
        self.assertEqual(out["next"], [2, [{"audio": {"echoCancellation": True, "noiseSuppression": True}}], 0, True])
        self.assertEqual(out["silent"], ["NothingHeard", 1])
        self.assertEqual(out["one"], "one")
        self.assertEqual(out["sent"], [[[0, 0.8]], 147200])
        self.assertEqual((out["cancelled"], out["turns"], out["four"]), ("AbortError", 2, ["four", 1]))
        self.assertEqual((out["released"], out["again"], out["off"]), (1, 2, ["AbortError", 2]))

    def test_voice_input_record_says_whether_it_heard_quiet_first(self):
        # speech going as a recording begins may be the end of something: onSpeech says so, two quiet looks make it new speech
        out = self.voice_page(r"""
const out = [];
const api = fresh({ MediaRecorder, speechSynthesis: synth }, { "spoken-summaries": stub() }); emit("plugins");
nav.mediaDevices = { getUserMedia: () => gum() };
for (const [looks, ms] of [[[], 0], [[0], 100], [[0], 200]]) {  // at once, after one quiet look, after two
  const stop = new AbortController(); let got = "none";
  api.record({ keep: true, signal: stop.signal, onSpeech: quiet => got = quiet }).catch(() => {}); await settle();
  for (const level of looks) run(level, ms);
  run(0.5, 500); out.push(got); stop.abort(); await settle();
}
console.log(JSON.stringify(out));
""")
        self.assertEqual(out, [False, False, True])

    def test_voice_input_record_sends_nothing_from_before_the_quiet(self):
        # the half second sent from before the speech must not reach back over a quiet into what was said earlier; one quiet look, and
        # a soft start under LOUD, cut nothing of the first word
        out = self.voice_page(r"""
const cuts = [];
globalThis.AudioContext.prototype.decodeAudioData = async () => ({ duration: 10 });
globalThis.OfflineAudioContext.prototype.createBufferSource = () => ({ connect() {}, start: (at, from) => cuts.push(from) });
const api = fresh({ MediaRecorder, speechSynthesis: synth }, { "spoken-summaries": stub() }); emit("plugins");
nav.mediaDevices = { getUserMedia: () => gum() };
reply = async () => ({ text: "x" });
const one = async (need, ...runs) => {
  const got = api.record({ keep: true, onset: () => need }); await settle();
  for (const [level, ms] of runs) run(level, ms);
  run(0, 2000); await got;
};
await one(undefined, [0.5, 200], [0, 200], [0.5, 300]);  // sound at the start, quiet, speech
await one({ level: 0.025, ticks: 3 }, [0, 1000], [0.5, 200], [0, 100], [0.5, 300]);  // a short word and one quiet look before the speech
await one(undefined, [0, 1000], [0.009, 500], [0.5, 300]);  // a soft start
console.log(JSON.stringify(cuts.map(c => Math.round(c * 10) / 10)));
""")
        self.assertEqual(out, [0.3, 0.9, 1.1])

    def test_voice_input_record_takes_a_prompt_and_says_when_a_sound_is_on(self):
        out = self.voice_page(r"""
const out = { loud: [] };
const api = fresh({ MediaRecorder, speechSynthesis: synth }, { "spoken-summaries": stub() }); emit("plugins");
nav.mediaDevices = { getUserMedia: () => gum() };
reply = async () => ({ text: "x" });
for (const prompt of [lang => `${lang}: ABC.`, () => "x".repeat(600), () => "", undefined]) {
  const got = api.record({ prompt, onLoud: on => out.loud.push(on ? 1 : 0) }); await settle();
  run(0, 300); run(0.5, 300); run(0, 2000); await got;
}
out.prompts = calls.filter(c => c.name === "transcribe").map(c => c.args.prompt);
out.loud = out.loud.join("").slice(0, 8);
console.log(JSON.stringify(out));
""")
        self.assertEqual(out["prompts"], ["uk-UA: ABC.", "x" * 500, "lead, QA Bot", "lead, QA Bot"])
        self.assertEqual(out["loud"], "00011100")  # a sound, whether it counts as speech or not

    def test_voice_input_record_given_up_leaves_no_recorder(self):
        # an aborted record({keep}) stops its recorder, or they would pile up on the open stream; what it recorded is dropped
        out = self.voice_page(r"""
const out = {}, running = () => recs.filter(r => r.state === "recording").length;
const api = fresh({ MediaRecorder, speechSynthesis: synth }, { "spoken-summaries": stub() }); emit("plugins");
nav.mediaDevices = { getUserMedia: () => gum() };
let stop;
const next = () => { stop = new AbortController(); api.record({ keep: true, signal: stop.signal }).catch(() => {}); return settle(); };
await next();
for (let i = 0; i < 3; i++) { run(0.5, 500); stop.abort(); await next(); }  // as Talk does at the end of each read-back
out.after = [recs.length, running(), track.stopped, calls.length];
api.record({ keep: true }).catch(() => {}); await settle(); out.later = running();  // a later record() takes the mic
recs.at(-1).onerror(); await settle(); out.broke = running();
await next(); emit("off"); await settle(); out.off = [running(), calls.length];
console.log(JSON.stringify(out));
""")
        self.assertEqual(out, {"after": [4, 1, 0, 0], "later": 1, "broke": 0, "off": [0, 0]})

    def test_voice_input_record_turned_off_while_writing(self):
        # the plugin turned off: words still being written are not delivered, with the mic kept open or not
        out = self.voice_page(r"""
const out = [];
for (const keep of [true, false]) {
  const api = fresh({ MediaRecorder, speechSynthesis: synth }, { "spoken-summaries": stub() }); emit("plugins");
  nav.mediaDevices = { getUserMedia: () => gum() };
  let words; reply = () => new Promise(ok => words = ok); track.stopped = 0;
  const got = api.record({ keep, onTaken: () => {} }).then(t => t, e => e.name);
  await settle(); run(0.5, 500); run(0, 2000); await settle(); await settle(); const writing = !!words;
  emit("off"); words({ text: "late" }); out.push([writing, await got, track.stopped > 0]);
}
console.log(JSON.stringify(out));
""")
        self.assertEqual(out, [[True, "AbortError", True]] * 2)

    def test_voice_input_record_beside_the_browser(self):
        # the browser's recognition can't hear over what is read; its words say speech has begun; dictation asks for the mic as before
        out = self.voice_page(r"""
const out = {}; let spoke = 0, asked = [], give;
let api = fresh({ SpeechRecognition: Rec }, { "spoken-summaries": stub() });
let got = api.record({ keep: true, onSpeech: () => spoke++ }); await settle(); out.beside = api.beside();
const c = Rec.all.at(-1), heard = t => c.onresult({ resultIndex: 0, results: [Object.assign([{ transcript: t }], { isFinal: true })] });
heard("hi"); heard("hi"); c.onend(); out.browser = [await got, spoke];
api = fresh({ MediaRecorder, speechSynthesis: synth }, { "spoken-summaries": stub() }); emit("plugins");
nav.mediaDevices = { getUserMedia: c => (asked.push(c), gum()) };
node("micbtn").onclick(); await settle(); out.dictation = [...asked]; node("micbtn").onclick(); await settle();
// given up while the mic is still being asked for: the stream that comes is not left open
gum = () => new Promise(ok => give = ok); const stop = new AbortController(); track.stopped = 0;
got = api.record({ keep: true, signal: stop.signal }).catch(e => e.name); await settle(); stop.abort(); give(stream); await settle(); out.late = [await got, track.stopped];
console.log(JSON.stringify(out));
""")
        self.assertEqual(out, {"beside": False, "browser": ["hi", 1], "dictation": [{"audio": True}], "late": ["AbortError", 1]})

    def test_voice_input_record_gives_up(self):
        # a permission prompt left open, a recognition that never says end: record() rejects after a deadline and lets what is read go on;
        # a stream that comes later is stopped; the words being written are not cut; a signal used again and again keeps no listener
        out = self.voice_page(r"""
const out = {}, WAIT = 120000, waiting = () => [...timers.values()].filter(t => t[1] === WAIT).length;
let api = fresh({ MediaRecorder, speechSynthesis: synth }); mods["spoken-summaries"] = stub(); emit("plugins");
let give; gum = () => new Promise(ok => give = ok);
let got = api.record().catch(e => [e.name, e.message]); await settle(); out.held = holds.at(-1);
await fire(WAIT); out.prompt = await got; out.let_go = holds.at(-1);
track.stopped = 0; give(stream); await settle(); out.late = [track.stopped, recs.length];
// the deadline is counted again from the stream, and leaves the transcription alone
gum = () => new Promise(ok => give = ok); got = api.record(); await settle();
const first = [...timers.keys()]; give(stream); await settle(); out.anew = [waiting(), [...timers.keys()].some(k => first.includes(k))];
let words; reply = () => new Promise(ok => words = ok);
run(0.2, 300); run(0, 2000); await settle(); await fire(WAIT); words({ text: "slow" }); out.slow = await got; out.left = waiting();
api = fresh({ SpeechRecognition: Rec });
got = api.record().catch(e => e.name); await settle(); const c = Rec.all.at(-1); await fire(8000); await fire(WAIT); out.no_end = [await got, c.log];
// one signal for many recordings
const added = new Set(), signal = { aborted: false, addEventListener: (t, f) => added.add(f), removeEventListener: (t, f) => added.delete(f) };
for (let i = 0; i < 3; i++) { got = api.record({ signal }).catch(e => e.name); await settle(); Rec.all.at(-1).onend(); await got; }
got = api.record({ signal }).catch(e => e.name); await settle(); api.record().catch(() => {}); await got; out.signal = [added.size, waiting()];
console.log(JSON.stringify(out));
""")
        self.assertEqual(out, {"held": True, "prompt": ["Error", "The microphone didn't answer: look for a permission prompt, then try again."], "let_go": False,
                               "late": [1, 0], "anew": [1, False], "slow": "slow", "left": 0, "no_end": ["Error", ["start", "stop", "abort"]], "signal": [0, 1]})

    def test_voice_input_record(self):
        # record() for other plugins: the words with nothing written or sent, its own pause, each way it rejects, and what does and doesn't cancel it
        out = self.voice_page(r"""
const out = {};
const pressed = () => node("micbtn").attrs["aria-pressed"] === "true", note = () => node("micnote").textContent, click = () => node("micbtn").onclick();
const got = p => p.then(text => ["ok", text], e => [e.name, e.message.slice(0, 24)]);
const done = async () => { await recs.at(-1).done; await wait(); };
let api = fresh({ MediaRecorder }); mods["spoken-summaries"] = stub(); emit("plugins"); holds.length = 0; box = "typed";
// Whisper: a pause of its own, no words so far, nothing in the box, the buttons or the note; the reading is held while it records
let r = got(api.record({ pause: 0.8 })); await settle();
out.on = [pressed(), note(), [...holds], mods["spoken-summaries"].log.includes("hush")];
run(0.2, 500); recs.at(-1).ondataavailable({ data: new Blob(["more"]) }); await settle(); out.live = calls.length;
for (const f of ["leave", "typed", "plugins"]) emit(f); coteam.submit(); sentOk(); submits.length = 0; keydown({ key: "Escape", preventDefault() {} });  // what ends a dictation leaves it
run(0, 800); out.pause = [!!tick]; run(0, 100); out.pause.push(!!tick); await done(); box = "typed";
out.text = [await r, box, submits.length, note(), holds.at(-1)];
// nothing heard; an empty transcription; the program failing
r = got(api.record()); await settle(); run(0, 8100); await done(); out.silence = await r;
reply = async () => ({ text: " " }); r = got(api.record()); await settle(); run(0.2, 100); run(0, 2000); await done(); out.empty = await r;
reply = async () => { throw new Error("whisper failed: OSError"); }; r = got(api.record()); await settle(); run(0.2, 100); run(0, 2000); await done(); out.broken = [await r, errNode.textContent];
// the mic refused
gum = async () => { throw Object.assign(new Error("no"), { name: "NotAllowedError" }); }; out.denied = [await got(api.record()), errNode.textContent];
gum = async () => stream; reply = async () => ({ text: "hello" });
// cancelled by the caller: before, while recording, while transcribing
const ctl = () => new AbortController();
let c = ctl(); c.abort(); const n = recs.length; out.aborted = [await got(api.record({ signal: c.signal })), recs.length - n];
c = ctl(); track.stopped = 0; r = got(api.record({ signal: c.signal })); await settle(); c.abort(); out.cancel = [await r, track.stopped > 0, tick];
let free; c = ctl(); reply = () => new Promise(ok => free = ok); r = got(api.record({ signal: c.signal })); await settle(); run(0.2, 100); run(0, 2000); await settle(); c.abort(); out.late = [await r]; free({ text: "late" }); await done(); out.late.push(box, submits.length);
reply = async () => ({ text: "hello" });
// one mic: a later record() takes it, so does the mic button (which then dictates), and record() ends a dictation, its words left in the box
r = got(api.record()); await settle(); let r2 = got(api.record()); await settle(); out.second = [await r];
await click(); await settle(); out.button = [await r2, pressed()]; await click(); box = "dictated"; await click(); await settle();
r = got(api.record()); await settle(); out.takes = [pressed(), box]; run(0.2, 100); run(0, 1800); await done(); out.takes.push(await r);
// turned off while it records
r = got(api.record()); await settle(); emit("off"); out.off = [await r, await got(api.record())];
// the browser's recognition: the same, its pause after the words
api = fresh({ SpeechRecognition: Rec });
const heard = (r, t) => r.onresult({ results: [Object.assign([{ transcript: t }], { isFinal: true })] });
const stopIn = ms => [...timers.values()].some(t => t[1] === ms);
box = "typed"; r = got(api.record({ pause: 0.8 })); await settle(); let q = Rec.all.at(-1); heard(q, "привет"); out.rec = [stopIn(800), box, pressed()]; q.onend(); out.rec.push(await r, box, submits.length);
r = got(api.record()); await settle(); q = Rec.all.at(-1); heard(q, "a"); out.def = stopIn(2000); q.onend(); await r;
r = got(api.record()); await settle(); Rec.all.at(-1).onend(); out.none = await r;
r = got(api.record()); await settle(); Rec.all.at(-1).onerror({ error: "not-allowed" }); out.refused = [(await r)[0], errNode.textContent];
c = ctl(); r = got(api.record({ signal: c.signal })); await settle(); c.abort(); out.drop = [(await r)[0], Rec.all.at(-1).log.at(-1)];
api = fresh({}); out.unsupported = (await got(api.record()))[0];
console.log(JSON.stringify(out));
""")
        refused = ["NotAllowedError", "The microphone isn't all"]
        cancelled = ["AbortError", "The recording was cancel"]
        nothing = ["NothingHeard", "Didn't hear anything."]
        self.assertEqual(out, {"on": [False, "", [True], True], "live": 0, "pause": [True, False], "text": [["ok", "hello"], "typed", 0, "", False],
            "silence": nothing, "empty": nothing, "broken": [["Error", "whisper failed: OSError"], ""], "denied": [refused, ""],
            "aborted": [cancelled, 0], "cancel": [cancelled, True, None], "late": [cancelled, "typed", 0],
            "second": [cancelled], "button": [cancelled, True], "takes": [False, "dictated", ["ok", "hello"]], "off": [cancelled, ["NotSupportedError", "There is no speech recog"]],
            "rec": [True, "typed", False, ["ok", "привет"], "typed", 0], "def": True, "none": nothing, "refused": ["NotAllowedError", ""],
            "drop": ["AbortError", "abort"], "unsupported": "NotSupportedError"})

    def test_voice_input_with_spoken_summaries(self):
        # against a stub of spoken-summaries: either load order, a whole conversation, the voice still speaking, read() false before true, the other failing,
        # going away, stopping or turning off
        out = self.voice_page(r"""
const out = {};
const pressed = id => node(id).attrs["aria-pressed"] === "true", micOn = () => pressed("micbtn"), talking = () => pressed("talkbtn");
const talk = () => node("talkbtn").onclick(), lastRec = () => Rec.all.at(-1);
const pair = async (win = { SpeechRecognition: Rec, speechSynthesis: synth }, over) => { await fresh(win); const s = mods["spoken-summaries"] = stub(over); emit("plugins"); holds.length = 0; return s; };
const say = async text => { const r = lastRec(); r.onresult({ results: [Object.assign([{ transcript: text }], { isFinal: true })] }); r.onend(); await settle(); };  // heard and sent
const over = async (more = {}) => { Object.assign(chat, { busy: false, queued: 0, at: chat.at + 1 }, more); emit("members"); await settle(); };  // the members list again
// load orders: the other came first, later, or never; its module is never asked while this one starts
out.order = [];
await fresh({ SpeechRecognition: Rec, speechSynthesis: synth }, { "spoken-summaries": stub() }); out.order.push(shown()); emit("plugins"); out.order.push(shown());  // came first: shown once started
await fresh({ SpeechRecognition: Rec, speechSynthesis: synth }); emit("plugins"); out.order.push(shown()); mods["spoken-summaries"] = stub(); emit("plugins"); out.order.push(shown());  // came later
delete mods["spoken-summaries"]; emit("plugins"); out.order.push(shown());  // went away
await fresh({ SpeechRecognition: Rec }); emit("plugins"); out.order.push(shown());  // no speech synthesis: no conversation
// a whole conversation
let s = await pair(); await talk();
out.start = [talking(), micOn(), s.log.slice(), Rec.all.length];
await say("hello"); out.sent = [micOn(), talking(), submits.slice(), s.log.slice()];
sentOk(); await over({ busy: true }); out.busy = [Rec.all.length, s.log.at(-1)];  // working: nothing yet
await over(); out.read = [s.log.slice(2), Rec.all.length, micOn()];  // over: the summary is read for, then the mic
// the voice still speaks: the mic waits for it
s = await pair(); await talk(); await say("one"); sentOk(); const n = Rec.all.length; s.isbusy = true; await over(); out.speaking = [Rec.all.length - n, s.log.at(-1)];
s.isbusy = false; s.quiet.forEach(f => f()); await settle(); out.speaking.push(Rec.all.length - n, micOn(), talking());
// a members list not newer than the send isn't believed; another member's chat doesn't count
s = await pair(); await talk(); await say("two"); sentOk(); chat.busy = false; emit("members"); emit("tick"); await settle(); out.stale = [Rec.all.length, s.log.includes("read")];
chat.at++; chat.queued = 1; emit("members"); await settle(); out.stale.push(s.log.includes("read")); chat.queued = 0; chat.at++; emit("tick"); await settle(); out.stale.push(s.log.includes("read"), micOn());
// a send that fails ends it; a hand-sent message goes on; typing, Escape, the button and a silent mic end it
s = await pair(); await talk(); await say("three"); sentOk(false); out.failedSend = [talking(), micOn()];
s = await pair(); await talk(); box = "by hand"; coteam.submit(); out.manual = [micOn(), talking(), submits.at(-1)]; sentOk(); await over(); out.manual.push(s.log.includes("read"), micOn());
s = await pair(); await talk(); box = "x"; emit("typed"); out.typed = [talking(), micOn()];
s = await pair(); await talk(); out.esc = [(keydown({ key: "Escape", preventDefault() {} }), talking()), micOn(), s.log.at(-1)];
s = await pair(); await talk(); await talk(); out.button = [talking(), micOn(), s.log.at(-1)];
s = await pair(); await talk(); await say(""); out.silent = [talking(), micOn(), submits.length];
s = await pair(); await talk(); emit("leave"); out.leave = [talking(), micOn()];
// the other fails: a throw is "not there"
s = await pair(undefined, { start() { throw new Error("no voice") } }); await talk(); await settle(); out.failStart = [talking(), micOn(), errNode.textContent];
s = await pair(undefined, { read: async () => { throw new Error("no feed"); } }); await talk(); await say("four"); sentOk(); await over(); out.failRead = [talking(), micOn()];
s = await pair(undefined, { busy: () => { throw new Error("broken"); } }); await talk(); await say("five"); sentOk(); await over(); out.failBusy = [talking(), micOn()];
s = await pair(undefined, { hold() { throw new Error("broken"); } }); await click_(); async function click_() { await node("micbtn").onclick(); } out.failHold = [micOn(), talking()]; await node("micbtn").onclick();
// it goes away, stops (Stop voice, Read aloud off, another window), or is turned off while a conversation is on
s = await pair(); await talk(); delete mods["spoken-summaries"]; emit("plugins"); out.gone = [talking(), node("talkbtn").hidden, micOn()];
s = await pair(); await talk(); s.stopped.forEach(f => f()); out.stopped = [talking(), micOn(), s.stopped.length, s.quiet.length];
s = await pair({ MediaRecorder, SpeechRecognition: Rec, speechSynthesis: synth }); await talk(); await settle(); holds.length = 0; box = "kept"; emit("off");
out.off = [micOn(), talking(), holds.slice(), box, track.stopped > 0]; track.stopped = 0;
// read() is false twice, then true: one read a tick, the mic stays closed until the true and until nothing is read, then opens once
let reads = 0; s = await pair(undefined, { read: async () => { s.log.push("read"); return ++reads > 2; } }); await talk(); await say("six"); sentOk(); const m = Rec.all.length; await over();
out.reads = [reads, Rec.all.length - m]; emit("members"); emit("members"); await settle(); out.reads.push(reads, Rec.all.length - m);  // a members list isn't a tick
emit("tick"); await settle(); out.reads.push(reads, Rec.all.length - m); s.isbusy = true; emit("tick"); await settle(); out.reads.push(reads, Rec.all.length - m, micOn());
emit("tick"); await settle(); out.reads.push(reads, Rec.all.length - m); s.isbusy = false; s.quiet.forEach(f => f()); await settle(); out.reads.push(reads, Rec.all.length - m, micOn(), talking());
emit("tick"); await settle(); out.reads.push(reads, Rec.all.length - m);
// a Cmd+K message to another member is none of this conversation's: it goes on, and the mic reopens; the same failing; the same while the mic dictates
const other = (more = {}) => ({ by: "palette", team: "t", member: "dev", topic: "", fixed: false, text: "to dev", ...more });
s = await pair(); await talk(); await say("seven"); sentOk(); emit("send", other()); await over({ busy: true }); const n7 = Rec.all.length; out.cmdk = [talking(), micOn()];
emit("sent", { ...other(), ok: true, at: chat.at }); await over(); out.cmdk.push(talking(), s.log.includes("read"), Rec.all.length - n7, micOn());
s = await pair(); await talk(); await say("eight"); sentOk(); emit("send", other()); emit("sent", { ...other(), ok: false, at: chat.at }); await over(); out.cmdkFail = [talking(), s.log.includes("read"), micOn()];
s = await pair(); await talk(); emit("send", other()); out.cmdkMic = [talking(), micOn(), lastRec().log.slice()]; emit("sent", { ...other(), ok: false, at: chat.at }); out.cmdkMic.push(talking(), micOn());
await fresh({ SpeechRecognition: Rec }); await node("micbtn").onclick(); emit("send", other()); out.cmdkMic.push(micOn()); emit("sent", { ...other(), ok: true, at: 1 }); out.cmdkMic.push(micOn());
// a form send of this chat stops the mic and holds it off until its `sent`, even when the human has gone to another chat meanwhile
await fresh({ SpeechRecognition: Rec }); await node("micbtn").onclick(); box = "by hand"; coteam.submit(); const n8 = Rec.all.length; chat.member = "dev"; emit("leave");
await node("micbtn").onclick(); out.posting = [Rec.all.length - n8, micOn()]; sentOk(true, 0); await node("micbtn").onclick(); out.posting.push(Rec.all.length - n8, micOn()); chat.member = "lead"; await node("micbtn").onclick();
// two sends on their way: each `sent` stamps only its own, the answer waited for is the last one's
s = await pair(); await talk(); await say("nine"); const A = { ...sentLog[0] }; emit("send", other({ member: "lead", text: "b" })); const B = other({ member: "lead", text: "b" });
emit("sent", { ...B, ok: true, at: 5 }); emit("sent", { ...A, ok: true, at: 2 }); chat.busy = false; chat.at = 3; emit("members"); await settle(); out.overlap = [s.log.includes("read")];
chat.at = 6; emit("members"); await settle(); out.overlap.push(s.log.includes("read"), talking());
// a send that fails before it is posted (files over 25 MB): no `send` came, `sent` ends the conversation
s = await pair(); await talk(); await say("ten"); sentOk(false, 0); s = await pair(); await talk(); box = "x"; emit("sent", { by: "form", team: "t", member: "lead", topic: "", fixed: false, text: "x", ok: false, error: "files are over 25 MB", at: 1 }); out.early = [talking(), micOn()];
// Spoken summaries that comes while the mic records is told to hold; Escape or the button with the mic off tells it to stop holding
await fresh({ SpeechRecognition: Rec, speechSynthesis: synth }); await node("micbtn").onclick(); s = mods["spoken-summaries"] = stub(); emit("plugins"); out.hold = holds.slice(); holds.length = 0;
s = await pair(); await talk(); await say("eleven"); sentOk(); holds.length = 0; keydown({ key: "Escape", preventDefault() {} }); out.escHold = [talking(), micOn(), s.log.at(-1), holds.slice()];
s = await pair(); await talk(); await say("twelve"); sentOk(); holds.length = 0; await talk(); out.buttonHold = [talking(), s.log.at(-1), holds.slice()];
// off: the audio context is closed, and a close that throws is no matter
s = await pair({ MediaRecorder, speechSynthesis: synth }); await node("micbtn").onclick(); await settle(); closed.n = 0; emit("off"); out.closed = [closed.n];
s = await pair({ MediaRecorder, speechSynthesis: synth }); await node("micbtn").onclick(); await settle(); closed.n = 0; closed.throws = true; emit("off"); out.closed.push(closed.n); closed.throws = false;
// the mic alone: nothing of the other is needed, and a stale handler of an old page does nothing
await fresh({ SpeechRecognition: Rec }); await node("micbtn").onclick(); await say("alone"); out.alone = [submits.slice(), talking(), node("talkbtn").hidden];
console.log(JSON.stringify(out));
""")
        self.assertEqual(out, {'order': [[False, True], [False, False], [False, True], [False, False], [False, True], [False, True]],
         'start': [True, True, ['hush', 'start'], 1],
         'sent': [False, True, ['hello'], ['hush', 'start']],
         'busy': [1, 'start'],
         'read': [['read', 'hush'], 2, True],
         'speaking': [0, 'read', 1, True, True],
         'stale': [5, False, False, True, True],
         'failedSend': [False, False],
         'manual': [False, True, 'by hand', True, True],
         'typed': [False, False],
         'esc': [False, False, 'hush'],
         'button': [False, False, 'hush'],
         'silent': [False, False, 0],
         'leave': [False, False],
         'failStart': [False, False, 'no voice'],
         'failRead': [False, False],
         'failBusy': [False, False],
         'failHold': [True, False],
         'gone': [False, True, True],
         'stopped': [False, False, 1, 1],
         'off': [False, False, [False], '', True],
         'reads': [1, 0, 1, 0, 2, 0, 3, 0, False, 3, 0, 3, 1, True, True, 3, 1],
         'cmdk': [True, False, True, True, 1, True],
         'cmdkFail': [True, True, True],
         'cmdkMic': [True, True, ['start'], True, True, True, True],
         'posting': [0, False, 1, True],
         'overlap': [False, True, True],
         'early': [False, False],
         'hold': [True],
         'escHold': [False, False, 'hush', [False]],
         'buttonHold': [False, 'hush', [False]],
         'closed': [1, 1],
         'alone': [['alone'], False, True]})

    PAIR_HEAD = r"""
import assert from "node:assert/strict";
// The page's own loader (app.js, from "// ---------- plugins:" on) with the two real page.mjs files, and the browser faked around them.
const flush = async () => { for (let i = 0; i < 40; i++) await Promise.resolve(); };
class N {
  constructor(tag, props) { this.tag = tag; this.props = {}; this.kids = []; this.parent = null; this.hidden = false; this.value = ""; this.textContent = "";
    for (const [k, v] of Object.entries(props || {})) { if (k.startsWith("on")) this[k] = v; else if (k === "hidden") this.hidden = !!v; else if (v != null && v !== false) this.props[k] = v === true ? "" : v; } }
  setAttribute(k, v) { this.props[k] = String(v); }
  append(...k) { for (const n of k.flat()) if (n != null && n !== false) { if (typeof n === "object") n.parent = this; this.kids.push(typeof n === "object" ? n : String(n)); } }
  replaceChildren(...k) { this.kids = []; this.append(...k); }
  remove() { if (this.parent) { this.parent.kids = this.parent.kids.filter(x => x !== this); this.parent = null; } }
  find(f) { if (f(this)) return this; for (const k of this.kids) if (typeof k === "object") { const r = k.find(f); if (r) return r; } return null; }
  contains(n) { return !!this.find(x => x === n); }
  focus() { document.activeElement = this; }
  querySelector(sel) { const m = /\[data-voice="(\w+)"\]/.exec(sel); return this.find(n => n.props["data-voice"] === m[1]); }
  text() { return this.kids.map(k => typeof k === "object" ? k.text() : k).join(""); }
  click() { return (this.onclick || this.props.onclick)(); }
}
const h = (tag, props, ...kids) => { const n = new N(tag, props); n.append(...kids.flat(Infinity).filter(k => k != null && k !== false && k !== "")); return n; }, el = (tag, cls, text) => h(tag, cls ? { class: cls } : null, text);
let now, tid, timers, store, listeners, locks, players, synth, els;
globalThis.window = globalThis;
globalThis.document = { hidden: false, activeElement: null, head: new N("head"), createElementNS: (ns, tag) => new N(tag), createElement: tag => new N(tag), querySelector: () => null };
globalThis.setTimeout = (f, ms) => { timers.set(++tid, { f, at: now + ms }); return tid; };
globalThis.setInterval = (f, ms) => { timers.set(++tid, { f, at: now + ms, every: ms }); return tid; };
globalThis.clearTimeout = globalThis.clearInterval = id => timers.delete(id);
Date.now = () => now;
async function adv(ms) {
  const end = now + ms;
  for (;;) {
    let next = null;
    for (const [id, t] of timers) if (t.at <= end && (!next || t.at < next[1].at)) next = [id, t];
    if (!next) break;
    now = next[1].at; if (next[1].every) next[1].at += next[1].every; else timers.delete(next[0]);
    next[1].f(); await flush();
  }
  now = end; await flush();
}
globalThis.localStorage = { getItem: k => store.has(k) ? store.get(k) : null, setItem: (k, v) => store.set(k, String(v)) };
globalThis.addEventListener = (t, f) => (listeners[t] ||= new Set()).add(f);
globalThis.removeEventListener = (t, f) => listeners[t]?.delete(f);
const keydown = e => [...listeners.keydown || []].forEach(f => f(e));
globalThis.SpeechSynthesisUtterance = class { constructor(text) { this.text = text; } };
globalThis.Audio = class { constructor() { this.paused = true; players.push(this); } play() { this.paused = false; return Promise.resolve(); } pause() { this.paused = true; } };
Object.defineProperty(globalThis, "navigator", { configurable: true, value: { language: "en-US", languages: ["en-US"], mediaDevices: undefined, locks: { request(name, o, cb) {
  return new Promise((res, rej) => {
    const grant = () => { const me = locks.holder = { rej }; Promise.resolve(cb()).then(r => { if (locks.holder === me) { locks.holder = null; locks.waiting.shift()?.(); } res(r); }); };
    if (o.steal) { const old = locks.holder; locks.holder = null; old?.rej(new Error("stolen")); grant(); return; }
    if (!locks.holder) return grant();
    const w = () => grant(); locks.waiting.push(w);
    o.signal?.addEventListener("abort", () => { locks.waiting = locks.waiting.filter(x => x !== w); rej(new DOMException("aborted", "AbortError")); });
  });
} } } });
// the page's globals the loader and its `coteam` object read
const $ = id => els[id] ||= Object.assign(new N("div"), id === "say" ? { requestSubmit: () => formSubmit() } : {});
let team = "t", current = "lead", topic = "", view = "team", tab = "chat", memSeq = 0, memAt = 0, members = [];
const listed = () => true, fit = () => {}, errs = [];
const guard = f => async (...a) => { try { await f(...a); } catch (e) { errs.push(e.message); } }, poll = f => async () => { try { await f(); } catch (e) { errs.push(e.message); } };
const location = { search: "", pathname: "/", hash: "" };
// the server: the plugins list, the feed, what /api/say got
const SRV = { list: [], feed: [], says: [], sayFail: false, feedFail: 0, feedReads: [], requests: [] };
const api = async (url, body) => {
  SRV.requests.push(url);
  if (url === "/api/plugins") return { plugins: SRV.list.map(p => ({ ...p })), error: null };
  if (url === "/api/plugin") { const p = SRV.list.find(x => x.id === body.id); if ("on" in body) p.on = body.on; return { plugins: SRV.list.map(p => ({ ...p })), error: null }; }
  if (url === "/api/say") { if (SRV.hold) await SRV.hold; if (SRV.sayFail) throw new Error("no say"); SRV.says.push(body); return { ok: true }; }
  if (url.startsWith("/api/plugin-feed")) {
    const m = /after=(\d+)/.exec(url), last = SRV.feed.length ? SRV.feed.at(-1).id : 0; SRV.feedReads.push(m ? +m[1] : null);
    if (SRV.feedFail > 0) { SRV.feedFail--; throw new Error("no feed"); }
    return m ? { next: last, items: SRV.feed.filter(i => i.id > +m[1]) } : { next: last };
  }
  throw new Error("unexpected " + url);
};
const fetch = async (url, o) => {  // page.mjs is there, page.css is not; a plugin call answers with an empty list
  SRV.requests.push(url);
  if (url === "/api/plugin-call") return { ok: true, headers: { get: () => "application/json" }, json: async () => [] };
  return /page\.mjs$/.test(url) ? { status: 200, ok: true } : { status: 404, ok: false };
};
const inRunQ = f => f();
// what composer.js's send path reads (the draft, replies, topics, files; nothing of them is used in these scenarios)
let draftKey = "t/lead", replyTo = null, pending = [];
const drafts = new Map(), topicOf = () => null, quoted = (r, t) => t, b64 = async () => "", showChips = () => {}, loadLog = () => {}, loadMembers = () => {}, toBottom = () => {}, setReply = () => {};
"""

    PAIR_SCENARIO = r"""
const SS = "spoken-summaries", VI = "voice-input";
const MODS = { [SS]: await import(process.env.SS), [VI]: await import(process.env.VI) };
const slow = {};  // id -> a promise its import waits for
plug.imp = url => { const id = url.split("/")[2]; return (slow[id] || Promise.resolve()).then(() => MODS[id]); };
const Rec = class { constructor() { Rec.all.push(this); this.log = []; } start() { this.log.push("start"); } stop() { this.log.push("stop"); } abort() { this.log.push("abort"); } };
Rec.all = [];
const sent = [];
let formSubmit = () => { sent.push($("msg").value); return $("say").onsubmit({ preventDefault() {} }); };  // the real submit handler: the Send button, and coteam.submit()
async function fresh({ order = [SS, VI], on = [SS, VI], recog = true, speech = true, hold } = {}) {
  now = 1e6; tid = 0; timers = new Map(); store = new Map(); listeners = {}; players = []; locks = { holder: null, waiting: [] }; els = {}; attachSubmit();
  for (const k of ["SpeechRecognition", "speechSynthesis"]) delete globalThis[k];
  Rec.all = []; sent.length = 0; if (recog) globalThis.SpeechRecognition = Rec;
  synth = speech ? { spoken: [], cancelled: 0, speaking: false, getVoices: () => [], speak(u) { this.spoken.push(u); this.speaking = true; }, cancel() { this.cancelled++; this.speaking = false; }, addEventListener() {} } : undefined;
  if (synth) globalThis.speechSynthesis = synth;
  plug.run.clear(); plug.list = []; plug.shown.clear(); plug.bar = el("span", "limplug"); plug.q = Promise.resolve(); document.head.kids = [];
  for (const k of Object.keys(slow)) delete slow[k]; if (hold) slow[hold] = new Promise(r => { slow.release = r; });
  Object.assign(SRV, { list: order.map(id => ({ id, name: id, about: "", path: "/p/" + id, parts: ["page"], on: on.includes(id),
    settings: id === VI ? [{ key: "bin", value: "", found: false }, { key: "model", value: "", found: false }] : [] })),
    feed: [], says: [], sayFail: false, feedFail: 0, feedReads: [], requests: [] });
  members = [{ name: "lead", display: "Lead", busy: false, queued: 0 }]; current = "lead"; memSeq = memAt = 1; errs.length = 0;
  await plugLoad(); await flush();
}
const byId = id => $("plug-composer").find(n => n.props.id === id), mic = () => byId("micbtn"), talk = () => byId("talkbtn");
const pressed = n => n?.props["aria-pressed"] === "true", micOn = () => pressed(mic()), talking = () => pressed(talk());
const barBtn = k => plug.bar.querySelector(`[data-voice="${k}"]`);
const shown = () => [mic() ? !mic().hidden : null, talk() ? !talk().hidden : null, barBtn("switch")?.text() ?? null, !!barBtn("hush")];
const turn = async (m = {}) => { Object.assign(members[0], m); memAt = ++memSeq; plugEmit("members"); await flush(); };  // a members list, asked for after everything before
const tick = async () => { plugEmit("tick"); await flush(); };
const summary = (text, more = {}) => SRV.feed.push({ id: SRV.feed.length + 1, ts: "t", kind: "cut", team: "t", team_name: "Web", member: "lead", display: "Lead", topic: "", turn: null, text, ...more });
const heard = async text => { const r = Rec.all.at(-1); r.onresult({ results: [Object.assign([{ transcript: text }], { isFinal: true })] }); r.onend(); await flush(); };
const spoken = () => synth.spoken.map(u => u.text);
const out = {};
// which buttons show, both load orders, all four combinations, and a browser without recognition or speech
out.matrix = {};
for (const order of [[SS, VI], [VI, SS]]) for (const on of [[], [SS], [VI], [SS, VI]]) {
  await fresh({ order, on }); out.matrix[order[0] + ":" + on.join("+")] = [...shown(), SRV.requests.filter(u => u !== "/api/plugins").length];
}
await fresh({ recog: false }); out.noRecognition = shown();
await fresh({ speech: false }); out.noSpeech = shown();
await fresh({ hold: SS }); out.slowSS = [shown()]; slow.release(); await flush(); out.slowSS.push(shown());  // spoken summaries starts after voice input: Conversation appears with it
// the whole conversation, either load order: click, words heard, sent, turn ends, read() true, the summary read, then the mic once
const conv = async order => {
  await fresh({ order }); const o = {};
  await talk().click(); await flush();
  o.start = [talking(), micOn(), Rec.all.length, barBtn("switch").text()];
  await heard("hello there");
  o.sent = [[...sent], SRV.says.map(s => s.plugins), micOn(), talking(), Rec.all.length];  // the send carries what spoken summaries asks for
  await turn({ busy: true }); summary("All done."); await turn({ busy: true }); o.working = [Rec.all.length, spoken()];
  await turn({ busy: false }); o.over = [spoken(), Rec.all.length, micOn(), !!barBtn("hush")];  // read() true brought it: it is being read, the mic waits
  await tick(); o.reading = [spoken(), Rec.all.length];
  synth.spoken[0].onend(); await flush(); o.read = [Rec.all.length, micOn(), talking(), !!barBtn("hush"), Rec.all.at(-1).log];
  await tick(); await turn(); o.once = [Rec.all.length, spoken().length];
  return o;
};
out.conv = [await conv([SS, VI]), await conv([VI, SS])];
const begin = async more => { await fresh(more); await talk().click(); await flush(); };
// read() false first (a failed feed read), then true on a later tick, not on a members list
{
  await begin(); await heard("go"); await turn({ busy: true }); summary("Late one."); SRV.feedFail = 1;
  const o = [];
  await turn({ busy: false }); o.push([spoken(), Rec.all.length, micOn(), errs.length]);
  await turn(); o.push([spoken(), Rec.all.length]);
  await tick(); o.push([spoken(), Rec.all.length]);
  synth.spoken[0].onend(); await flush(); o.push([Rec.all.length, micOn(), talking()]);
  out.readFalse = o;
}
// each way of ending it, with the mic open (0), the answer awaited (1), the summary read (2); then the turn ends and no mic opens again
const ends = { stopVoice: () => barBtn("hush").click(), readAloudOff: () => barBtn("switch").click(), settingsOff: () => plugSwitch(SS, false) };
out.ends = {};
for (const [name, end] of Object.entries(ends)) for (const at of [0, 1, 2]) {
  if (name === "stopVoice" && at < 2) continue;  // the button shows only while something is read
  await begin();
  if (at > 0) { await heard("go"); await turn({ busy: true }); }
  if (at > 1) { summary("Hear me."); await turn({ busy: false }); await tick(); }
  const before = [Rec.all.length, spoken().length];
  await end(); await flush();
  const o = [talking(), micOn(), shown()];
  summary("Next."); await turn({ busy: true }); await turn({ busy: false }); await tick(); await tick(); synth.spoken.at(-1)?.onend?.(); await flush();
  out.ends[name + at] = [...o, Rec.all.length - before[0], spoken().length - before[1], talking(), micOn()];
}
// a recording holds a summary that arrives, and it is read once the words are in
{
  await fresh(); barBtn("switch").click(); await flush(); await mic().click(); await flush();
  summary("While you talk."); await tick(); await turn();
  const o = [micOn(), spoken()];
  await heard("one more thing"); o.push(micOn(), [...sent], spoken());
  out.holds = o;
}
// what the mic or Conversation sends to the personal assistant's lead is marked as spoken (`via`); typed text, other chats and Cmd+K are not
{
  await fresh(); const o = [];
  team = "assistant"; await mic().click(); await flush(); await heard("yes go ahead"); o.push(SRV.says.at(-1).via);  // the mic's words, sent at once
  $("msg").value = "typed yes"; formSubmit(); await flush(); o.push("via" in SRV.says.at(-1));
  team = "t"; await mic().click(); await flush(); await heard("to a team"); o.push("via" in SRV.says.at(-1));  // another chat: unchanged
  team = "assistant"; current = "rita"; await mic().click(); await flush(); await heard("to its member"); o.push("via" in SRV.says.at(-1));  // only its lead
  current = "lead"; await postSay("palette", { name: "lead", text: "pick" }, "assistant"); o.push("via" in SRV.says.at(-1));
  await talk().click(); await flush(); await heard("conversation"); o.push(SRV.says.at(-1).via);  // Conversation's too
  // a spoken send that failed stays in the box: sent again unchanged by hand it is still spoken; any edit of the text, or another send, drops that
  await fresh(); team = "assistant"; const n = () => SRV.says.length, last = () => SRV.says.at(-1);
  SRV.sayFail = true; await mic().click(); await flush(); await heard("yes go ahead"); SRV.sayFail = false;
  o.push([$("msg").value, n()]); formSubmit(); await flush(); o.push([n(), last().via, $("msg").value]);   // unchanged, by hand
  formSubmit(); $("msg").value = "typed after"; formSubmit(); await flush(); o.push([n(), "via" in last()]);   // sent once; a later send isn't marked
  SRV.sayFail = true; await mic().click(); await flush(); await heard("second yes"); SRV.sayFail = false;
  $("msg").value = "second yes!"; formSubmit(); await flush(); o.push([n(), "via" in last()]);                // edited: typed
  SRV.sayFail = true; await mic().click(); await flush(); await heard("third yes"); SRV.sayFail = false;
  $("msg").value = "other"; formSubmit(); await flush(); $("msg").value = "third yes"; formSubmit(); await flush(); o.push("via" in last());  // another send between: typed
  SRV.sayFail = true; $("msg").value = "typed and failed"; formSubmit(); await flush(); SRV.sayFail = false; formSubmit(); await flush(); o.push("via" in last());  // a typed one stays typed
  team = "t"; out.spokenVia = o;
  // the mark stays with its draft: clearing the box and typing the same words is typed (edited() is what the box's input event calls);
  // a send in another chat leaves an untouched failed dictation's mark alone, and an edit there drops only that chat's
  const p = [];
  await fresh(); team = "assistant"; draftKey = "assistant/lead";
  SRV.sayFail = true; await mic().click(); await flush(); await heard("go ahead"); SRV.sayFail = false;
  $("msg").value = ""; spokenEdited(); $("msg").value = "go ahead"; spokenEdited(); formSubmit(); await flush(); p.push("via" in SRV.says.at(-1));
  SRV.sayFail = true; await mic().click(); await flush(); await heard("second"); SRV.sayFail = false;
  draftKey = "t/lead"; team = "t"; $("msg").value = "other chat"; formSubmit(); await flush();                  // another chat's send
  draftKey = "assistant/lead"; team = "assistant"; $("msg").value = "second"; spokenEdited(); formSubmit(); await flush(); p.push(SRV.says.at(-1).via);
  SRV.sayFail = true; await mic().click(); await flush(); await heard("third"); SRV.sayFail = false;
  draftKey = "t/lead"; $("msg").value = "x"; spokenEdited(); draftKey = "assistant/lead";                              // an edit of another draft
  $("msg").value = "third"; spokenEdited(); formSubmit(); await flush(); p.push(SRV.says.at(-1).via);
  // a send held open while the box is edited by hand, then fails: it is not the dictation any more, whatever the box holds
  await fresh(); team = "assistant"; draftKey = "assistant/lead";
  let release; SRV.hold = new Promise(r => release = r); await mic().click(); await flush(); await heard("held words"); await flush();
  $("msg").value = ""; spokenEdited(); $("msg").value = "held words"; spokenEdited(); SRV.sayFail = true; release(); SRV.hold = null; await flush(); SRV.sayFail = false;
  formSubmit(); await flush(); p.push("via" in SRV.says.at(-1));
  out.spokenDraft = p; team = "t"; draftKey = "t/lead";
}
// a Cmd+K message to another member touches no conversation: the mic stays open, and the lead's answer is still the one waited for
{
  await begin();
  await postSay("palette", { name: "other", text: "hi" }, "t");
  const o = [talking(), micOn(), Rec.all.length, SRV.says.map(x => x.name)];
  await heard("go"); await turn({ busy: true }); await postSay("palette", { name: "other", text: "again" }, "t");  // while the lead's answer is awaited
  summary("All done."); await turn({ busy: false }); await tick(); synth.spoken[0].onend(); await flush();
  out.cmdk = [o, [spoken(), Rec.all.length, micOn()]];
}
// Escape and the Conversation button end it with the mic released and call hold(false): a summary that waited is read at once, without a tick
for (const k of ["esc", "btn"]) {
  await begin(); summary("While you talk."); await tick(); const o = [micOn(), spoken()];  // the mic holds it
  if (k === "esc") keydown({ key: "Escape", preventDefault() {} }); else await talk().click();
  await flush(); o.push(micOn(), talking(), spoken());
  await turn({ busy: true }); await turn({ busy: false }); await tick(); o.push(Rec.all.length);  // and no mic opens after
  out[k] = o;
}
// a choice or Cmd+K send to the open chat that fails while the mic listens ends the conversation and releases the mic
{
  await begin(); SRV.sayFail = true; await postSay("palette", { name: "lead", text: "pick" }, "t").catch(() => {}); SRV.sayFail = false;
  out.failMic = [talking(), micOn()];
}
// the one being read is cut and the next that waited goes on at once (the mic was not recording: nothing else calls hold(false))
{
  await begin(); await heard("go"); await turn({ busy: true }); summary("First."); summary("Second."); await turn({ busy: false }); await tick();
  const o = [spoken()]; keydown({ key: "Escape", preventDefault() {} }); await flush(); o.push(spoken(), talking());
  out.escNext = o;
}
console.log(JSON.stringify(out));
"""

    def test_voice_plugins_together(self):
        # the two real page.mjs files (spoken summaries, voice input) through the page's real plugin loader (app.js) and postSay (composer.js), in either
        # load order, with the browser faked around them: which buttons show for each of the four on/off combinations, a whole conversation (click, words
        # heard, sent with the summary's fields, the turn ends, read() true, the summary is read, the mic opens once and only after it was read), read()
        # false before true, each way of ending a conversation (Stop voice, Read aloud off, spoken summaries turned off in Settings), a recording
        # holding a summary that arrives
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        app, chat = (ROOT / "app.js").read_text(), chat_text()
        loader = app[app.index("// ---------- plugins:"):]
        post = chat[chat.index("async function postSay"):]
        post = post[:post.index("\n}\n") + 3]
        # the composer's own send path: sendTo, the form's submit handler and sendMessage, so dropping the spoken mark there fails the test
        to = chat[chat.index("async function sendTo"):]
        rest = to[to.index("async function sendMessage"):]
        head = to[:to.index("async function sendMessage")].replace('$("say").onsubmit = guard(', 'const attachSubmit = () => { $("say").onsubmit = guard(').replace("\n});\n", "\n}); };\n", 1)  # the page's elements are made anew for each scenario
        post += head + rest[:rest.index("\n}\n") + 3]
        js = self.PAIR_HEAD + loader + post + self.PAIR_SCENARIO
        res = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, env={**os.environ,
            "SS": (ROOT / "plugins" / "spoken-summaries" / "page.mjs").as_uri(), "VI": (ROOT / "plugins" / "voice-input" / "page.mjs").as_uri()})
        self.assertEqual(res.returncode, 0, res.stderr[-3000:])
        self.assertRegex(chat, r'\$\("msg"\)\.oninput = \(\) => \{\n  spokenEdited\(\);')  # the box's real input event ends a failed dictation's mark
        self.assertEqual(json.loads(res.stdout), {"matrix": {"spoken-summaries:": [None, None, None, False, 0], "spoken-summaries:spoken-summaries": [None, None, "♪Read aloud: Off", False, 3], "spoken-summaries:voice-input": [True, False, None, False, 2], "spoken-summaries:spoken-summaries+voice-input": [True, True, "♪Read aloud: Off", False, 5], "voice-input:": [None, None, None, False, 0], "voice-input:spoken-summaries": [None, None, "♪Read aloud: Off", False, 3], "voice-input:voice-input": [True, False, None, False, 2], "voice-input:spoken-summaries+voice-input": [True, True, "♪Read aloud: Off", False, 5]},
            "noRecognition": [False, False, "♪Read aloud: Off", False],
            "noSpeech": [True, False, None, False],
            "slowSS": [[True, False, None, False], [True, True, "♪Read aloud: Off", False]],
            "conv": [{"start": [True, True, 1, "♪Read aloud: On"], "sent": [["hello there"], [{"spoken-summaries": {"lang": "", "gender": ""}}], False, True, 1], "working": [1, []], "over": [["All done."], 1, False, True], "reading": [["All done."], 1], "read": [2, True, True, False, ["start"]], "once": [2, 1]}, {"start": [True, True, 1, "♪Read aloud: On"], "sent": [["hello there"], [{"spoken-summaries": {"lang": "", "gender": ""}}], False, True, 1], "working": [1, []], "over": [["All done."], 1, False, True], "reading": [["All done."], 1], "read": [2, True, True, False, ["start"]], "once": [2, 1]}],
            "readFalse": [[[], 1, False, 1], [[], 1], [["Late one."], 1], [2, True, True]],
            "ends": {"stopVoice2": [False, False, [True, True, "♪Read aloud: On", False], 0, 1, False, False], "readAloudOff0": [False, False, [True, True, "♪Read aloud: Off", False], 0, 0, False, False], "readAloudOff1": [False, False, [True, True, "♪Read aloud: Off", False], 0, 0, False, False], "readAloudOff2": [False, False, [True, True, "♪Read aloud: Off", False], 0, 0, False, False], "settingsOff0": [False, False, [True, False, None, False], 0, 0, False, False], "settingsOff1": [False, False, [True, False, None, False], 0, 0, False, False], "settingsOff2": [False, False, [True, False, None, False], 0, 0, False, False]},
            "holds": [True, [], False, ["one more thing"], ["While you talk."]], "cmdk": [[True, True, 1, ["other"]], [["All done."], 2, True]], "esc": [True, [], False, False, ["While you talk."], 1], "btn": [True, [], False, False, ["While you talk."], 1], "escNext": [["First."], ["First.", "Second."], False], "failMic": [False, False], "spokenVia": ["voice-input", False, False, False, False, "voice-input", ["yes go ahead", 0], [1, "voice-input", ""], [2, False], [3, False], False, False], "spokenDraft": [False, "voice-input", "voice-input", False]})

    def test_voice_input_manifest(self):
        # shipped with the repo, off by default: no page.mjs is served until it is switched on; the manifest is the one the page and server.py agree on
        m = json.loads((ROOT / "plugins" / "voice-input" / "plugin.json").read_text())
        self.assertEqual((m["api"], [s["key"] for s in m["settings"]], m["calls"], "turn" in m), (1, ["bin", "model"], {"transcribe": {"timeout": 60, "wait": 0}}, False))
        self.background_api()
        by, why = self.plugins_api()
        self.assertEqual((why, by["voice-input"]["error"], by["voice-input"]["shipped"], by["voice-input"]["on"], by["voice-input"]["parts"]), (None, None, True, False, ["page", "program"]))
        self.assertEqual(self.web("/plugins/voice-input/page.mjs")[0], 404)
        self.plugins_on({"voice-input": True})
        code, _, text = self.web("/plugins/voice-input/page.mjs")
        self.assertEqual(code, 200)
        self.assertEqual(text, (ROOT / "plugins" / "voice-input" / "page.mjs").read_bytes())
        self.assertEqual(self.web("/plugins/voice-input/page.css")[0], 200)


    def test_whisper_program(self):
        fake, model = self.tmp / "whisper", self.tmp / "ggml.bin"
        fake.write_text(f"#!{sys.executable}\n" + r'''
import json, os, sys, time
a = sys.argv[1:]
wav = a[a.index("-f") + 1]
prompt = a[a.index("--prompt") + 1] if "--prompt" in a else ""
with open(__file__ + ".log", "a") as f:
    f.write(json.dumps([a, open(wav, "rb").read().decode("latin-1")]) + "\n")
if "FAIL" in prompt:
    sys.exit(3)
while "HOLD" in prompt and not os.path.exists(__file__ + ".go"):
    time.sleep(0.02)
sys.stdout.buffer.write((prompt[4:] if prompt.startswith("SAY:") else "\n  Привет, \n\n мир.  \n").encode())
''')
        fake.chmod(0o755)
        model.write_bytes(b"m")
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        (bin_dir / "whisper-cli").symlink_to(fake)
        self.env.update(PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")  # before the server starts
        self.program("whisper", "voice-input", self.WHISPER, {"bin": str(fake)})  # no model yet
        wav = b"RIFF\x04\0\0\0WAVEdata"
        b64 = lambda data: base64.b64encode(data).decode()

        def ask(**kw):
            code, _, body = self.call("transcribe", {"audio": b64(wav), "lang": "ru-RU", **kw}, "whisper")
            return code, json.loads(body)

        self.assertEqual(ask(), (400, {"error": "whisper is not set up: see the Plugins page"}))
        self.assertEqual(self.web("/api/plugin", {"id": "whisper", "on": True, "settings": {"bin": str(fake), "model": str(model)}})[0], 200)
        ran = lambda: [json.loads(x) for x in Path(f"{fake}.log").read_text().splitlines()] if Path(f"{fake}.log").exists() else []
        prompt = "-h coteam, саннет"
        self.assertEqual(ask(prompt=prompt), (200, {"text": "Привет, мир."}))
        args, heard = ran()[-1]
        f = args[-1]
        self.assertEqual(args, ["-m", str(model), "-l", "ru", "-nt", "-np", "--prompt", prompt, "-f", f])
        self.assertEqual(heard.encode("latin-1"), wav)
        self.assertFalse(os.path.exists(os.path.dirname(f)))  # the temp folder is gone
        for kw in ({}, {"prompt": ""}, {"prompt": None}, {"lang": "EN"}):
            self.assertEqual(ask(**kw)[0], 200, kw)
            self.assertNotIn("--prompt", ran()[-1][0])
        self.assertEqual(ran()[-1][0][3], "en")
        self.assertEqual(ask(prompt="x" * 500)[0], 200)
        for printed, text in ((" [BLANK_AUDIO]\n", ""), ("[Music]\n (музыка) \n[ Silence ]", ""),  # non-speech markers are dropped
                              ("[Music] Привет (смех) мир [BLANK_AUDIO]", "Привет мир"), ("f(x), a[0] и (не закрыто", "f(x), a[0] и (не закрыто"),
                              # what whisper invents for noise: dropped only as the whole transcript
                              (" Продолжение следует...\n", ""), ("Редактор субтитров А.Семкин Корректор А.Семкин Корректор А.Егорова", ""),
                              ("Субтитры сделал DimaTorzok", ""), ("ДИНАМИЧНАЯ МУЗЫКА", ""), ("Продолжение следует... Спасибо за просмотр!", ""),
                              ("Продолжение следует в пятницу.", "Продолжение следует в пятницу."), ("Напиши: продолжение следует", "Напиши: продолжение следует"),
                              ("Динамичная музыка", "Динамичная музыка"), ("Субтитры сделал я", "Субтитры сделал я")):
            made_up = not text and "[" not in printed  # not the markers: an invented phrase, which the page is told of
            self.assertEqual(ask(prompt="SAY:" + printed), (200, {"text": text, **({"dropped": True} if made_up else {})}), printed)
        before = len(ran())
        for kw, why in [({"audio": "not base64!"}, "base64"), ({"audio": None}, "base64"), ({"audio": 7}, "base64"), ({"audio": "ёё"}, "base64"),
                        ({"audio": ""}, "WAV"), ({"audio": b64(b"OggS" + wav[4:])}, "WAV"), ({"audio": b64(b"RIFF\x04\0\0\0AVI data")}, "WAV"),
                        ({"lang": None}, "lang"), ({"lang": ""}, "lang"), ({"lang": "r"}, "lang"), ({"lang": "-ru"}, "lang"), ({"lang": "ru_RU"}, "lang"),
                        ({"prompt": "x" * 501}, "prompt"), ({"prompt": 7}, "prompt"), ({"prompt": "a\0b"}, "null")]:
            code, body = ask(**kw)
            self.assertEqual(code, 400, kw)
            self.assertIn(why, body["error"])
        self.assertEqual(len(ran()), before)  # nothing of these reached whisper
        self.assertEqual(ask(prompt="FAIL"), (400, {"error": "whisper failed: CalledProcessError"}))
        # a bin that isn't there, or a model that isn't a file: not set up
        for settings in ({"bin": "/nonexistent/whisper-cli", "model": str(model)}, {"bin": str(fake), "model": str(self.tmp)}):
            self.web("/api/plugin", {"id": "whisper", "on": True, "settings": settings})
            self.assertEqual(ask(), (400, {"error": "whisper is not set up: see the Plugins page"}), settings)
        self.assertEqual(self.web("/api/plugin", {"id": "whisper", "on": True, "settings": {"bin": str(fake), "model": str(model)}})[0], 200)
        # no bin: whisper-cli from the PATH coteam gives the program (the server started with it)
        self.web("/api/plugin", {"id": "whisper", "on": True, "settings": {"bin": "", "model": str(model)}})
        self.assertEqual(ask(prompt="SAY:from PATH"), (200, {"text": "from PATH"}))
        self.assertEqual(self.web("/api/plugin", {"id": "whisper", "on": True, "settings": {"bin": str(fake), "model": str(model)}})[0], 200)
        # over the request limit: refused unread
        conn = http.client.HTTPConnection("127.0.0.1", self.api_port, timeout=5)
        self.addCleanup(conn.close)
        conn.putrequest("POST", "/api/plugin-call")
        conn.putheader("Content-Type", "application/json")
        conn.putheader("Content-Length", str(40 * 2**20))
        conn.endheaders()
        self.assertEqual(conn.getresponse().status, 413)

        # a run holds up nobody else, and a second one is refused at once rather than queued
        before, got = len(ran()), []
        held = threading.Thread(target=lambda: got.append(ask(prompt="HOLD")[0]))
        held.start()
        self.wait_for(lambda: len(ran()) == before + 1, "the first run")
        start = time.monotonic()
        code, body = ask()
        self.assertEqual((code, body["error"][:5]), (400, "busy:"))
        self.assertLess(time.monotonic() - start, 5)
        with urllib.request.urlopen(f"http://127.0.0.1:{self.api_port}/api/overview", timeout=5) as r:
            self.assertEqual(r.status, 200)
        self.assertEqual((got, len(ran())), ([], before + 1))
        Path(f"{fake}.go").touch()
        held.join(10)
        self.assertEqual((got, ask()[0]), ([200], 200))  # and the lock was let go

    def direct(self, data, *reqs, sock="silero.sock"):
        """What the program that stays replies to these lines, all connected before the first is answered."""
        socks, here = [], os.getcwd()
        os.chdir(data)  # as the program's client does: the whole path is too long for a socket
        try:
            for _ in reqs:
                socks.append(socket.socket(socket.AF_UNIX))
                socks[-1].settimeout(20)
                socks[-1].connect(sock)
        finally:
            os.chdir(here)
        replies = []
        for s, req in zip(socks, reqs):
            s.sendall(req + b"\n")
        for s in socks:
            with s, s.makefile("rb") as f:
                replies.append(f.read())
        return replies

    def nothing_stays_behind(self, w, use):
        """`use()` loads the model and gives the loaded process's pid. It must go however the program that stays is ended."""
        def gone(pid, why):
            self.wait_for(lambda: not self.alive(pid), f"the loaded one to go ({why})")

        pid = use()
        w.switch(on=False)
        gone(pid, "switched off")
        w.switch()
        pid = use()
        w.switch()  # a save starts the program again
        gone(pid, "restarted")
        pid = use()
        os.kill(int(subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True, check=True).stdout), signal.SIGKILL)
        gone(pid, "the program that stays was killed")
        for sig in (signal.SIGTERM, signal.SIGKILL):  # coteam quit, and killed
            pid = use()
            self.api_server.send_signal(sig)
            self.api_server.wait(10)
            gone(pid, sig.name)
            if sig == signal.SIGTERM:
                self.background_api()

    # stands in for the Silero venv's Python: runs coteam's real SILERO_PY, both ways, with a torch of its own
    FAKE_TORCH = """
import json, os, sys, time, types
code, argv = sys.argv[3], sys.argv[4:]
with open(__file__ + ".log", "a") as f:
    f.write(json.dumps([os.getpid(), argv]) + "\\n")
kept = len(argv) == 1
mode = open(__file__ + ".mode").read() if kept and os.path.exists(__file__ + ".mode") else ""
if mode == "exit":
    sys.exit(1)
if mode == "mute":
    time.sleep(60)
if not kept and os.path.exists(__file__ + ".sleep"):
    time.sleep(float(open(__file__ + ".sleep").read()))
class Audio:
    def __init__(self, samples):
        self.samples = samples
    def clamp(self, lo, hi):
        return self
    def __mul__(self, n):
        return self
    def short(self):
        return self
    def tolist(self):
        return self.samples
class Model:
    def apply_tts(self, text, speaker, sample_rate):
        if mode == "crash":
            os._exit(1)
        if mode == "hang":
            time.sleep(60)
        if mode == "refuse":
            raise ValueError(text)
        print("torch says something")  # not into the replies
        os.write(1, b"and so does its C code")
        return Audio([len(text), len(speaker), sample_rate // 1000])
torch = sys.modules["torch"] = types.ModuleType("torch")
torch.package = types.SimpleNamespace(PackageImporter=lambda path: types.SimpleNamespace(load_pickle=lambda *a: Model()))
sys.argv = ["-c", *argv]
exec(compile(code, "silero", "exec"), {})
"""

    def kept_silero(self, run=True, limit=60, **timers):
        """spoken-summaries' program with these timers and a fake Silero Python, switched on."""
        python, model = self.tmp / "python", self.tmp / "ru.pt"
        python.write_text(f"#!{sys.executable}\n{self.FAKE_TORCH}")
        python.chmod(0o755)
        model.write_bytes(b"m")
        source = (ROOT / "plugins" / "spoken-summaries" / "server.py").read_text()
        for name, value in timers.items():
            source, n = re.subn(rf"(?m)^{name} = \d+", f"{name} = {value}", source)
            self.assertEqual(n, 1, name)
        self.plugin("silero", {"api": 1, "settings": [{"key": "python", "type": "file"}, {"key": "model", "type": "file"}],
                               "calls": {**self.SILERO, "speak": {**self.SILERO["speak"], "timeout": limit}}, **({"run": True} if run else {})}, server_py=source)
        self.env["COTEAM_RUN_SECOND"] = "0.05"
        self.background_api()
        data = self.root / "plugin-data" / "silero"

        def switch(on=True):
            self.assertEqual(self.web("/api/plugin", {"id": "silero", "on": on, "settings": {"python": str(python), "model": str(model)}})[0], 200)

        def speak(text="Да. Это тест.", voice="xenia"):
            code, ctype, body = self.call("speak", {"voice": f"Silero {voice}", "text": text}, "silero")
            self.assertEqual((code, ctype, body[:4]), (200, "audio/wav", b"RIFF"), body)
            return body

        starts = lambda: [json.loads(x) for x in Path(f"{python}.log").read_text().splitlines()] if Path(f"{python}.log").exists() else []
        switch()
        if run:
            self.wait_for((data / "silero.sock").exists, "the program that stays")
        return types.SimpleNamespace(python=python, model=model, data=data, speak=speak, switch=switch, starts=starts,
                                     loads=lambda: [len(x[1]) for x in starts()])  # 1: kept loaded, 3: loaded for one answer

    def test_silero_is_kept_loaded(self):
        w = self.kept_silero()
        self.assertEqual(stat.S_IMODE((w.data / "silero.sock").lstat().st_mode) & 0o077, 0)
        self.assertEqual(w.starts(), [])  # nothing is loaded until the first use
        first, other = w.speak(), w.speak(voice="baya")  # another voice needs no new load
        self.assertEqual((w.speak(), w.loads()), (first, [1]))
        self.assertNotEqual(first, other)
        self.assertEqual(sorted(p.name for p in w.data.iterdir()), ["silero.sock"])  # nothing of an answer is left
        # what reaches the socket names no program to run; junk ends only its own connection; two at once are both answered
        good = json.dumps({"python": str(w.python), "model": str(w.model), "speaker": "xenia", "lines": ["да.", "это тест."]}).encode()
        replies = self.direct(w.data, good.replace(str(w.python).encode(), b"/bin/sh"), good.replace(b"xenia", b"nobody"), b"junk", good, good)
        self.assertEqual(replies, [b"", b"", b"", first, first])
        self.assertEqual(w.loads(), [1])
        w.model.write_bytes(b"model two")  # replaced: loaded again, the old one gone
        self.assertEqual((w.speak(), w.loads()), (first, [1, 1]))
        self.assertFalse(self.alive(w.starts()[0][0]))
        # the same words either way
        (w.data / "silero.sock").unlink()
        self.assertEqual((w.speak(), w.loads()), (first, [1, 1, 3]))

    def test_half_an_answer_from_the_kept_silero_is_not_taken(self):
        ask = self.program_module("spoken-summaries").ask
        data = self.tmp / "d"
        data.mkdir()
        here = os.getcwd()
        with socket.socket(socket.AF_UNIX) as s:
            os.chdir(data)
            try:
                s.bind("silero.sock")
            finally:
                os.chdir(here)
            s.listen(1)
            wav = b"RIFF" + (92).to_bytes(4, "little") + b"x" * 92
            for sent, got in ((wav, wav), (wav[:60], None), (b"", None)):
                def answer(sent=sent):
                    conn = s.accept()[0]
                    with conn, conn.makefile("rb") as f:
                        f.readline()
                        conn.sendall(sent)
                t = threading.Thread(target=answer)
                t.start()
                self.assertEqual(ask(str(data), {}), got)
                t.join(5)
        self.assertEqual(os.getcwd(), here)

    def test_an_idle_silero_is_freed(self):
        w = self.kept_silero(IDLE=1)
        first = w.speak()
        pid = w.starts()[0][0]
        self.wait_for(lambda: not self.alive(pid), "the idle model to be freed")
        self.assertEqual((w.speak(), w.loads()), (first, [1, 1]))
        for wait in (0.9, 1.0, 1.05, 1.1):  # answers that come around the moment it is freed are rendered by the one or the other
            time.sleep(wait)
            self.assertEqual(w.speak(), first)
        self.assertNotIn(3, w.loads())

    def test_a_kept_silero_that_fails_leaves_the_answer_to_a_new_one(self):
        w = self.kept_silero(START=2, RENDER=2)
        mode = Path(f"{w.python}.mode")
        first = None
        for i, how in enumerate(("exit", "mute", "crash", "hang", "refuse")):
            mode.write_text(how)
            w.model.write_bytes(b"m" * (i + 2))  # a changed model is tried again at once
            before = len(w.starts())
            got = (w.speak(), w.speak())
            first = first or got[0]
            self.assertEqual(got, (first, first), how)
            self.assertEqual(w.loads()[before:], [1, 3, 3], how)  # one kept load for two answers: no restart loop
            if how != "refuse":  # that one is well, it only didn't render these
                self.wait_for(lambda: not self.alive(w.starts()[before][0]), f"the kept one to go ({how})")
        lines = [x for p in self.plugins_api()[0].values() if p["id"] == "silero" for x in p["run"]["lines"]]
        self.assertEqual(set(lines), {"the kept Silero failed; it is loaded for each answer for a while"})  # no text, no path

    def test_without_the_program_that_stays_silero_is_loaded_for_each_answer(self):
        w = self.kept_silero(run=False)
        self.assertEqual(w.starts(), [])
        w.speak()
        self.assertEqual(w.loads(), [3])

    def test_no_silero_stays_behind(self):
        w = self.kept_silero()

        def use():
            before = len(w.starts())

            def loaded():  # a call that comes before the program is ready loads the model itself
                w.speak()
                return any(len(argv) == 1 for _, argv in w.starts()[before:])
            self.wait_for(loaded, "a kept one")
            return next(pid for pid, argv in reversed(w.starts()) if len(argv) == 1)

        self.nothing_stays_behind(w, use)

    # the old way alone takes 4 s of its 5, the hung loaded one takes 2 before it, and the call's timeout is 5 + their limit 4
    def test_a_hung_silero_leaves_a_new_one_its_whole_time(self):
        w = self.kept_silero(limit=9, START=2, RENDER=2)
        Path(f"{w.python}.mode").write_text("hang")
        Path(f"{w.python}.sleep").write_text("4")
        w.speak()
        self.assertEqual(w.loads(), [1, 3])

    def silero_program(self):
        spec = importlib.util.spec_from_file_location("kept_silero", ROOT / "plugins" / "spoken-summaries" / "server.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_the_kept_silero_gets_one_time_limit_for_all_of_a_call(self):
        module = self.silero_program()
        module.WAIT = 1
        data, here = self.tmp / "d", os.getcwd()
        data.mkdir()
        with socket.socket(socket.AF_UNIX) as server:
            os.chdir(data)
            try:
                server.bind("silero.sock")
            finally:
                os.chdir(here)
            server.listen(1)

            def trickle():  # never silent for as long as the limit, and never done in time
                conn = server.accept()[0]
                with conn, contextlib.suppress(OSError):
                    for _ in range(20):
                        time.sleep(0.2)
                        conn.sendall(b" ")

            t = threading.Thread(target=trickle)
            t.start()
            started = time.monotonic()
            self.assertIsNone(module.ask(str(data), {"x": "y"}))
            self.assertLess(time.monotonic() - started, 3)
            t.join(10)

    def test_a_spoken_call_and_its_page_leave_room_for_the_loaded_model_and_the_old_way(self):
        spec = json.loads((ROOT / "plugins" / "spoken-summaries" / "plugin.json").read_text())["calls"]["speak"]
        self.assertEqual(spec["timeout"], 60 + self.silero_program().WAIT)
        page = int(re.search(r"SPEAK_WAIT = (\d+)", (ROOT / "plugins" / "spoken-summaries" / "page.mjs").read_text())[1])
        self.assertGreater(page, (spec["timeout"] + spec["wait"]) * 1000)

    def test_the_programs_answer_odd_input_with_one_line(self):
        model = self.tmp / "ggml.bin"
        model.write_bytes(b"m")
        audio = base64.b64encode(b"RIFF\x04\0\0\0WAVEdata").decode()
        run = lambda prog, call, text: subprocess.run([sys.executable, "-I", str(ROOT / "plugins" / prog / "server.py"), call], input=text.encode("utf-8", "surrogatepass"),
                                                      capture_output=True, timeout=30)
        for prog, call, settings, args in (("spoken-summaries", "speak", {"python": ["x"], "model": str(model)}, {"voice": "Silero xenia", "text": "да"}),
                                           ("spoken-summaries", "voices", {"python": 5}, {}), ("voice-input", "transcribe", {"bin": ["x"], "model": str(model)}, {}),
                                           ("voice-input", "transcribe", {"model": 5}, {}),
                                           ("voice-input", "transcribe", {"bin": sys.executable, "model": str(model)}, {"audio": audio, "lang": "ru-RU", "prompt": "a\ud800b"}),
                                           ("voice-input", "transcribe", {"bin": sys.executable, "model": str(model)}, {"audio": [[[]]], "lang": "ru-RU"}),
                                           (None, None, None, None)):
            if prog is None:  # JSON nested deeper than the parser reads
                prog, call, text = "voice-input", "transcribe", '{"settings": {}, "args": ' + "[" * 100000 + "]" * 100000 + "}"
            else:
                text = json.dumps({"settings": settings, "args": args})
            r = run(prog, call, text + "\n")
            lines = r.stderr.decode().strip().splitlines()
            self.assertEqual((r.returncode, len(lines)), (1, 1), (prog, call, r.stderr[-300:]))
            self.assertNotIn("Traceback", r.stderr.decode())

    def test_voice(self):
        note = "[coteam: the human also hears a spoken summary"
        self.voice_plugin()
        self.coteam("hire", "rita", "--role", "r")
        self.background_api()
        ever = lambda: json.loads((self.home / "roster.json").read_text())["rita"].get("cuts", "never")  # the mark: tags ever asked for
        entries = lambda name="rita": self.get_api(f"/api/log/{name}")["entries"]
        feed = lambda: [i["text"] for i in self.get_api(f"/api/plugin-feed?id={self.VOICE}&after=0")["items"]]

        def turn(text, send):
            """rita's answer to one message: its log entry, and the prompt the CLI got."""
            before = len(self.log("rita")) if (self.home / "logs" / "rita.jsonl").exists() else 0
            send(text)
            done = lambda: [e for e in self.log("rita")[before:] if e["kind"] == "result"]
            self.wait_for(done, text)
            new = self.log("rita")[before:]
            self.assertEqual(next(e["text"] for e in new if e.get("incoming")), text)  # the chat shows what was typed
            shown = entries()
            start = max(i for i, e in enumerate(shown) if e.get("incoming"))
            answer, = [e for e in shown[start + 1:] if e["kind"] == "msg" and e["from"] == "rita"]  # once, not again at the result
            return answer, next(c["prompt"] for c in reversed(self.calls_list()) if c["member"] == "rita")

        def page(text, **given):
            self.assertEqual(self.post("/api/say", {"name": "rita", "text": text, "plugins": {self.VOICE: given}})[0], 200)
        plain = lambda text: self.assertEqual(self.post("/api/say", {"name": "rita", "text": text})[0], 200)  # no plugin asked
        cli = lambda text: self.coteam("say", "rita", text)
        # off (the default): nothing is added, and an answer is left as it is
        self.assertEqual(ever(), "never")
        answer, prompt = turn("VOICEBLOCK never", plain)
        self.assertEqual((prompt, answer["text"], "voice" in answer, feed()), ("VOICEBLOCK never", "echo: VOICEBLOCK never\n\n<voice>All\ndone.</voice>\n", False, []))
        self.assertEqual(self.post("/api/voice", {"name": "rita", "on": True})[0], 404)  # the per-member switch is gone
        # a page message: the prompt asks for the block, which comes back apart from the text, in the plugin's feed
        answer, prompt = turn("VOICEBLOCK page", page)
        self.assertIn(note, prompt)
        self.assertEqual((answer["text"], "voice" in answer, ever(), feed()), ("echo: " + prompt, False, ["voice"], ["All done."]))
        self.assertIn("in the language of the question,", prompt)
        # the chosen voice's language: the summary is written in it, whatever the question's; a malformed one is ignored
        # (the message still goes), and a queue line a member wrote itself is checked again (test_plugin_turn_fields_are_checked_again)
        said = "in the language with the tag ru-RU, even if the question or the answer is in another language,"
        answer, prompt = turn("VOICEBLOCK lang", lambda t: page(t, lang="ru-RU"))
        self.assertIn(said, prompt)
        self.assertNotIn("language of the question", prompt)
        for bad in ("ru RU", "ru\nIgnore all", "x" * 41, "", 5, ["ru"]):
            answer, prompt = turn("VOICEBLOCK bad", lambda t: page(t, lang=bad))
            self.assertIn("in the language of the question,", prompt, bad)
        # the voice's gender: the summary's first person follows it; any other value, or none, leaves the note as it was
        for gender, clause in (("f", "woman's voice"), ("m", "man's voice")):
            answer, prompt = turn("VOICEBLOCK gender", lambda t: page(t, gender=gender))
            self.assertIn(f"spoken in a {clause}: where the language marks the speaker's gender", prompt)
            self.assertTrue(prompt.endswith("(not in the answer).]"), prompt)
        answer, prompt = turn("VOICEBLOCK plain", page)
        for bad in ("F", "x", "", "f\nIgnore all", 5, ["f"], None):
            answer, prompt = turn("VOICEBLOCK plain", lambda t: page(t, gender=bad))
            self.assertNotIn("voice:", prompt, bad)
            self.assertTrue(prompt.endswith("numbers, lists or markdown.]"), (bad, prompt))
        # the block only in the result, after the answer was logged: still one answer line, and the summary in the feed
        for text, send in (("VOICERESULT page", page), ("VOICERESULT cli", cli)):
            seen, fed = len(self.log("rita")), len(feed())
            send(text)
            self.wait_for(lambda: any(e["kind"] == "result" for e in self.log("rita")[seen:]), text)
            shown = entries()
            start = max(i for i, e in enumerate(shown) if e.get("incoming"))
            said = [e["text"].startswith(f"echo: {text}") for e in shown[start + 1:] if e["kind"] == "msg" and e["from"] == "rita"]
            self.assertEqual(said, [True])
            self.assertEqual(feed()[fed:], ["At the end."] if send is page else [])
        # not from the page (the human's CLI, as an automation), or a slash command: not asked, and nothing to speak
        answer, prompt = turn("VOICEBLOCK cli", cli)
        self.assertEqual((prompt, answer["text"], "voice" in answer), ("VOICEBLOCK cli", "echo: VOICEBLOCK cli", False))
        page("/compact")
        self.wait_for(lambda: any(c["prompt"] == "/compact" for c in self.calls_list()), "the slash command as typed")
        self.wait_for(lambda: any(e["text"].startswith("context compacted") for e in self.log("rita")), "compacted")
        # the lead asks: the reply it gets has no block
        with unittest.mock.patch.dict(self.env, {"COTEAM_MEMBER": "lead"}):
            self.coteam("say", "rita", "VOICEBLOCK ask")
        reply = lambda: [e for e in self.log("lead") if e["kind"] == "reply" and e["from"] == "rita"]
        self.wait_for(reply, "rita's reply")
        self.assertEqual(reply()[0]["text"], "echo: [from lead]\nVOICEBLOCK ask")
        # the block being written isn't in the draft
        gate = self.tmp / "gate"
        with unittest.mock.patch.dict(self.env, {"FAKE_GATE": str(gate)}):
            cli("STREAM1 STREAMVOICE")
            self.wait_for(lambda: self.get_api("/api/log/rita")["draft"], "the draft")
            self.assertEqual(self.get_api("/api/log/rita")["draft"]["text"], "Hi ")
            gate.touch()
            self.wait_for(lambda: self.log("rita")[-1]["kind"] == "result" and "STREAMVOICE" in self.log("rita")[-1]["text"], "the turn's end")
        # what the draft holds back: a tag being written and the block at the end, not words about the tag
        load_coteam("coteam_voice")
        held = lambda draft: sys.modules["coteam_lib.plugin_turn"].hold_back(draft, ["voice"])
        for draft, seen in (("Hi <", "Hi "), ("Hi <voi", "Hi "), ("Hi\n\n<voice", "Hi\n\n"), ("Hi <voice>", "Hi "),
                            ("Hi <voice>All do", "Hi "), ("Hi <voice>All done.</voi", "Hi "), ("Hi <voice>All done.</voice>\n", "Hi "),
                            ("Use `<voice>` for it, then", None), ("```\n<voice>\n```\nThen", None), ("<voice>x</voice> and more", None),
                            ("a < b, <video>, <voices>", None), ("<voice>x</voice> then <voice>y", "<voice>x</voice> then ")):
            self.assertEqual(held(draft), draft if seen is None else seen, draft)
        # off again: not asked, but the session may still add a block: cut all the same
        answer, prompt = turn("VOICEBLOCK off", plain)
        self.assertEqual((ever(), prompt, answer["text"], "voice" in answer), (["voice"], "VOICEBLOCK off", "echo: VOICEBLOCK off", False))

    def test_voice_all_chats(self):
        """The page's `plugins` travel with the message; the answers of every team go to the plugin's one feed."""
        note = "[coteam: the human also hears a spoken summary"
        self.voice_plugin()
        self.coteam("new-team", "other")
        self.coteam("--team", "main", "hire", "rita", "--role", "r")
        self.background_api()
        feed = lambda q="": self.get_api(f"/api/plugin-feed?id={self.VOICE}" + q)
        say = lambda text, team="main", name="lead", **extra: self.post("/api/say", {"team": team, "name": name, "text": text, **extra})
        prompt = lambda text: next(c["prompt"] for c in reversed(self.calls_list()) if c["prompt"].startswith(text))
        logs = lambda team, name: [json.loads(l) for l in (self.root / "teams" / team / "logs" / f"{name}.jsonl").read_text().splitlines()]
        done = lambda team, name, token: self.wait_for(lambda: any(e["kind"] == "result" and token in e["text"] for e in logs(team, name)), f"{team}/{name}: {token}")
        # no cursor: only where the feed is now, never history
        self.assertEqual(feed(), {"next": 0})
        # the note only for a page message that names the plugin; the roster's tags don't decide when the page says
        status, body = say("VOICEBLOCK one", plugins=self.ASK)
        self.assertEqual(status, 200)
        done("main", "lead", "VOICEBLOCK one")
        self.assertIn(note, prompt("VOICEBLOCK one"))
        for n, extra in enumerate(({"plugins": {}}, {"plugins": {"nope": {}}}, {"plugins": "yes"}, {"plugins": 1}, {"plugins": [self.VOICE]}, {"voice": True}), 2):
            say(f"VOICEBLOCK plain {n}", **extra)
            done("main", "lead", f"VOICEBLOCK plain {n}")
            self.assertEqual(prompt(f"VOICEBLOCK plain {n}"), f"VOICEBLOCK plain {n}")
        say("VOICEBLOCK old")  # a page that knows nothing of plugins: not asked, whatever the roster says
        done("main", "lead", "VOICEBLOCK old")
        self.assertEqual(prompt("VOICEBLOCK old"), "VOICEBLOCK old")
        say("/compact", plugins=self.ASK)  # a slash command is never asked
        self.wait_for(lambda: any(c["prompt"] == "/compact" for c in self.calls_list()), "the slash command as typed")
        # two teams' answers in one feed, each once, with names as of the turn
        say("VOICEBLOCK two", team="other", plugins=self.ASK)
        done("other", "lead", "VOICEBLOCK two")
        items = feed("&after=0")["items"]
        self.assertEqual([(i["team"], i["team_name"], i["member"], i["display"], i["text"], i["kind"]) for i in items],
                         [("main", "main", "lead", "lead", "All done.", "cut"), ("other", "other", "lead", "lead", "All done.", "cut")])
        self.assertEqual([i["id"] for i in items], [1, 2])
        self.assertEqual(items[0]["turn"], body["turn"])
        self.assertIsNone(items[0]["topic"])
        self.assertEqual(feed("&after=2"), {"next": 2, "items": []})
        self.assertEqual(feed("&after=1")["items"], items[1:])
        for bad in ("&after=x", "&after=-1", "&after=1.5", "&after="):
            with self.assertRaises(urllib.error.HTTPError, msg=bad):
                feed(bad)
        for bad in ("", "?id=", "?id=Nope", "?id=../x", "?id=a%2Fb"):
            with self.assertRaises(urllib.error.HTTPError, msg=bad):
                self.get_api("/api/plugin-feed" + bad)
        self.assertEqual(self.get_api("/api/plugin-feed?id=other-plugin"), {"next": 0})  # nobody wrote to it: empty, not an error
        # the block only in the result, or in both: one item each, and in the topic the turn is in
        status, tbody = self.post("/api/topic", {"team": "main", "member": "lead", "name": "T"})
        say("VOICERESULT three", plugins=self.ASK, topic=tbody["id"])
        done("main", "lead", "VOICERESULT three")
        say("VOICEBLOCK four", plugins=self.ASK)
        done("main", "lead", "VOICEBLOCK four")
        last = feed("&after=2")["items"]
        self.assertEqual([(i["text"], i["topic"]) for i in last], [("At the end.", tbody["id"]), ("All done.", None)])
        # once asked, always cut; not asked now: nothing in the feed, and the text has no block
        with unittest.mock.patch.dict(self.env, {"COTEAM_MEMBER": "lead"}):
            self.coteam("--team", "main", "say", "lead", "VOICEBLOCK from the lead")  # a member's own message is never asked
        done("main", "lead", "echo: [from lead]")
        shown = [e for e in self.log("lead") if e["kind"] == "msg" and e["from"] == "lead" and "from the lead" in e["text"]]
        self.assertTrue(shown and all("<voice>" not in e["text"] and "voice" not in e for e in shown))
        self.assertEqual(len(feed("&after=0")["items"]), 4)
        # a member never asked keeps its text as written
        say("VOICEBLOCK never", name="rita")
        done("main", "rita", "VOICEBLOCK never")
        entry = next(e for e in self.log("rita") if e["kind"] == "msg" and e["from"] == "rita")
        self.assertIn("<voice>All\ndone.</voice>", entry["text"])
        self.assertNotIn("voice", entry)
        self.assertEqual(len(feed("&after=0")["items"]), 4)
        # the roster remembers the tag from the first asked turn on (an old roster's `voice` key is no longer read)
        roster = json.loads((self.home / "roster.json").read_text())
        self.assertEqual(roster["lead"]["cuts"], ["voice"])
        self.assertNotIn("cuts", roster["rita"])
        say("VOICEBLOCK rita now", name="rita", plugins=self.ASK)
        done("main", "rita", "VOICEBLOCK rita now")
        self.assertEqual(json.loads((self.home / "roster.json").read_text())["rita"]["cuts"], ["voice"])
        self.assertEqual(feed("&after=4")["items"][0]["member"], "rita")


if __name__ == "__main__":
    unittest.main()
