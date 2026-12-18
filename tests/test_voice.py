"""Talk's voice (speaker() and Silero) and voice input: python3 tests/par.py -k test_voice."""
# Before you change this, read docs/dev/tests.md and docs/dev/plugins.md.
from base import *


class VoiceTest(CoteamTest):
    def test_talk_has_the_voice_settings_and_calls(self):
        # Talk's manifest carries the voice: the Silero settings and the `voices` and `speak` calls, next to its own turn part; the voice is its page's, so no other plugin
        self.background_api()
        by, why = self.plugins_api()
        self.assertIsNone(why)
        self.assertNotIn("spoken-summaries", by)
        p = by["talk"]
        self.assertEqual((p["error"], p["on"]), (None, False))
        self.assertEqual([(s["key"], s["type"]) for s in p["settings"]], [("python", "file"), ("model", "file")])
        self.assertEqual(self.web("/api/plugin-call", {"id": "talk", "call": "voices", "args": {}})[0], 400)  # off: no call
        self.assertEqual(self.web("/api/plugin", {"id": "talk", "on": True})[0], 200)
        status, headers, body = self.web("/plugins/talk/page.mjs")
        self.assertEqual((status, headers["Content-Type"].split(";")[0]), (200, "text/javascript"))
        self.assertIn(b"SpeechSynthesisUtterance", body)
        status, _, body = self.web("/api/plugin-call", {"id": "talk", "call": "voices", "args": {}})
        self.assertEqual((status, json.loads(body)), (200, []))  # not set up: no voices, no error
        self.assertEqual(self.web("/api/plugin", {"id": "talk", "on": False})[0], 200)

    def test_talk_voice_page(self):
        # speaker() of plugins/talk/page.mjs under node with a fake `coteam` object and the page's globals faked (speech, audio, Web Locks, storage, a clock):
        # off at first, say() in order, Silero's play (decode error, late pause, refused play said once, failed render and a hung one fall back to the
        # browser's voice), a stuck utterance, a voice not listed yet, a mic's hold, hush, the plugin turned off while speaking, the picker
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        res = subprocess.run(["node", "--input-type=module", "-e", r"""import assert from "node:assert/strict";
// the module under test, with the page's globals faked: storage, speech, an audio element, a clock
const mod = (await import(process.env.MOD)).speaker;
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
let now, tid, timers, store, listeners, players, synth, revoked, urls;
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
// a page: the `coteam` object, as much of it as the module uses
function setup({ voice = "", lang = "", speech = true, voices = voice.startsWith("say:") ? [{ name: voice.slice(4), lang: "ru_RU" }] : [] } = {}) {
  now = 1e6; tid = 0; timers = new Map(); store = new Map(); listeners = {}; players = []; revoked = []; urls = [];
  if (voice) store.set("coteam.voice", voice);
  if (lang) store.set("coteam.voicelang", lang);
  synth = speech ? { voices: [], speaking: false, pending: false, spoken: [], cancelled: 0, ev: [], getVoices() { return this.voices; }, speak(u) { this.spoken.push(u); this.speaking = true; },
    cancel() { this.cancelled++; this.speaking = false; }, addEventListener(t, f) { this.ev.push(f); }, onvoiceschanged: null } : undefined;
  globalThis.speechSynthesis = synth;
  const perr = new Map(), t = { errs: [], guarded: 0, err: "", calls: [], handlers: {}, added: [], settings: [],
    callFn: async name => name === "voices" ? voices : "WAV" };
  const coteam = { assistant: () => t.asstName ?? "Sam", h, el, guard: fn => async (...a) => { try { await fn(...a); } catch (e) { t.errs.push(e.message); t.guarded++; } }, poll: fn => async () => { try { await fn(); if (perr.get(fn) === t.err) t.err = ""; perr.delete(fn); } catch (e) { t.errs.push(e.message); t.err = e.message; perr.set(fn, e.message); } },  // as app.js's poll: its text clears at its next success
    add(place, node) { t.added.push([place, node]); t.settings.push(node); return node; },
    on(ev, fn) { (t.handlers[ev] ||= []).push(fn); },
    call: (name, args, signal) => { t.calls.push([name, args]); return t.callFn(name, args, signal); },
    };
  t.fire = async ev => { for (const f of t.handlers[ev] || []) f(); await flush(); };  // not awaited: a hung read would hang the test
  t.api = null;
  t.start = async () => { t.api = await mod(coteam); await flush(); return t.api; };
  t.picker = () => t.settings.at(-1).find(n => n.tag === "select");
  return t;
}
const out = {};

// no switch and nothing in the status bar: the plugin only has the card's picker, and asks nothing of a message or the feed
{
  const t = setup({}); const api = await t.start(); await t.fire("tick");
  assert.deepEqual(t.added.map(a => a[0]), ["settings"]); assert.equal(t.handlers.send, undefined); assert.equal(t.handlers.tick, undefined);
  assert.deepEqual(Object.keys(api).sort(), ["audible", "busy", "hold", "hush", "lang", "say"]);
  assert.equal(api.lang(), "");
  const u = setup({ voice: "uri-1", lang: "en-GB" }); assert.equal((await u.start()).lang(), "en-GB");  // the picked voice's language: voice-input's mic default
}
// no speech in this browser: no voices, nothing to say
{
  const t = setup({ speech: false }); const api = await t.start();
  assert.deepEqual(t.added.map(a => a[0]), ["settings"]); assert.equal(await api.say("x"), false);
}
// the language of the picked voice goes to the browser when no voice of the saved name is there: Silero not set up, a gone voice; not for System default or a found voice
{
  const t = setup({ voice: "say:Silero xenia", lang: "ru-RU", voices: [] }); t.callFn = async () => { throw new Error("not set up"); };
  const api = await t.start(); api.say("Привет."); await flush();
  assert.equal(synth.spoken[0].lang, "ru-RU"); assert.equal(synth.spoken[0].voice, undefined); assert.equal(localStorage.getItem("coteam.voice"), "say:Silero xenia");
  const d = setup({}); const apiD = await d.start(); apiD.say("Hi."); await flush();
  assert.equal(synth.spoken[0].lang, undefined); assert.equal(synth.spoken[0].voice, undefined);  // System default: the browser's own choice
  const f = setup({ voice: "uri-1", lang: "en-US" }); synth.voices = [{ voiceURI: "uri-1", name: "N", lang: "en-US" }]; const apiF = await f.start(); apiF.say("Hi."); await flush();
  assert.equal(synth.spoken[0].voice.voiceURI, "uri-1"); assert.equal(synth.spoken[0].lang, undefined);
}
// Silero: rendered, played in the one element; a pause that isn't one, a decode error, a late pause of an old sound, a refused play (said once) and a failed render (the browser's voice)
{
  const t = setup({ voice: "say:Silero xenia", lang: "ru-RU" }); const api = await t.start(); const got = [], say = x => api.say(x).then(v => got.push([x, v]));
  say("Раз."); say("Два."); await flush();
  assert.deepEqual(t.calls.filter(c => c[0] === "speak").slice(0, 1), [["speak", { voice: "Silero xenia", text: "Раз." }]]);
  const p = players[0]; assert.equal(p.src, "blob:0"); assert.equal(p.plays, 1); assert.equal(synth.spoken.length, 0);
  p.onpause(); await flush(); assert.equal(api.busy(), true);  // a pause event while it plays (not paused): not over
  assert.equal(api.audible(), true);  // a sound is coming out
  const oldPause = p.onpause, oldError = p.onerror;
  p.error = { code: 4 }; p.onerror(); await flush();  // a decode error leaves it neither paused nor ended
  assert.deepEqual(got, [["Раз.", false]]); assert.equal(revoked[0], "blob:0"); p.error = null;
  assert.equal(p.src, "blob:1");  // the next one plays
  p.paused = true; oldPause(); p.error = { code: 4 }; oldError(); await flush(); assert.equal(got.length, 1);  // the old sound's pause or error arrives late: nobody's
  p.error = null; p.paused = false; p.ended = true; p.onended(); await flush(); assert.deepEqual(got.at(-1), ["Два.", true]); p.ended = false;
  assert.equal(api.busy(), false);
  p.refuse = "NotAllowedError"; say("Три."); await flush();
  assert.deepEqual(t.errs, ["Can't play the spoken answer: NotAllowedError"]); assert.deepEqual(got.at(-1), ["Три.", false]); assert.equal(api.busy(), false);
  say("Again."); await flush(); assert.equal(t.errs.length, 1);  // once
  t.callFn = async () => { throw new Error("not set up"); };  // the render fails: the browser's own voice
  say("Fallback."); await flush();
  assert.equal(synth.spoken.at(-1).text, "Fallback."); assert.equal(api.busy(), true);
  assert.equal(synth.spoken.at(-1).lang, "ru-RU"); assert.equal(synth.spoken.at(-1).voice, undefined);  // no browser voice of it: the browser picks one of the language
  synth.spoken.at(-1).onend(); await flush(); assert.equal(api.busy(), false);
}
// a render that never answers is given up after 80 s: the browser's voice
{
  const t = setup({ voice: "say:Silero baya" }); const api = await t.start();
  t.callFn = (name, args, signal) => name === "voices" ? Promise.resolve([]) : new Promise((_, no) => signal.addEventListener("abort", () => no(new Error("aborted"))));
  api.say("Slow."); await flush(); await adv(99000); assert.equal(synth.spoken.length, 0); await adv(2000); assert.equal(synth.spoken.length, 1);
}
// say() in a browser that never says end is never heard: a voice that spoke and stopped may have stopped midway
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
  const t = setup({ voice: "uri-1" }); const api = await t.start(); api.say("Hi."); await flush();
  assert.equal(synth.spoken.length, 0); synth.voices = [{ voiceURI: "uri-1", name: "N", lang: "en-US" }]; await adv(1100);
  assert.equal(synth.spoken[0].voice.voiceURI, "uri-1");
  const u = setup({ voice: "uri-2" }); const apiU = await u.start(); apiU.say("Hi."); await flush();
  synth.ev.forEach(f => f()); await flush(); assert.equal(synth.spoken.length, 1);  // a voiceschanged ends the wait
}
// a mic that records: nothing starts; it ends, the next is spoken; hush drops all that was given
{
  const t = setup({}); const api = await t.start();
  api.hold(true); api.say("Wait."); await flush();
  assert.equal(synth.spoken.length, 0); assert.equal(api.busy(), true);
  api.hold(false); assert.equal(synth.spoken.length, 1);
  const u = setup({}); const apiU = await u.start(); apiU.say("X."); apiU.say("Y."); await flush();
  apiU.hold(true); apiU.hush(); assert.equal(synth.spoken.length, 1); assert.equal(apiU.busy(), false); apiU.hold(false); assert.equal(synth.spoken.length, 1);
}
// the plugin turned off while it speaks: silence at once, nothing more asked, nothing more heard
{
  const t = setup({}); const api = await t.start(); const got = [];
  api.say("One.").then(v => got.push(v)); api.say("Two.").then(v => got.push(v)); await flush();
  assert.equal(synth.spoken.length, 1);
  await t.fire("off");
  assert.equal(synth.cancelled, 1); assert.equal(api.busy(), false); assert.deepEqual(got, [false, false]);
  assert.equal(listeners.pagehide.size, 0); assert.equal(synth.onvoiceschanged, null);
  assert.equal(await api.say("After."), false); assert.equal(synth.spoken.length, 1);
  synth.spoken[0].onend(); await flush(); assert.equal(synth.spoken.length, 1);  // a late end of the one that was cut: nobody's
}
// off while the Silero render is on its way: it doesn't play
{
  const t = setup({ voice: "say:Silero xenia" }); const api = await t.start(); let give;
  t.callFn = (name) => name === "voices" ? Promise.resolve([]) : new Promise(r => { give = r; });
  api.say("Late."); await flush(); await t.fire("off"); give("WAV"); await flush();
  assert.equal(players[0].plays, 0); assert.equal(revoked.includes("blob:0"), true);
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
// say(): spoken now, in the order given; the promise says whether the sound ended
{
  const t = setup({}); const api = await t.start(); const got = [];
  api.say("One.").then(v => got.push(["one", v])); api.say("Two.").then(v => got.push(["two", v])); await flush();
  assert.deepEqual(synth.spoken.map(u => u.text), ["One."]); assert.equal(api.busy(), true); assert.deepEqual(got, []);
  synth.spoken[0].onend(); await flush(); assert.deepEqual(got, [["one", true]]); assert.equal(synth.spoken[1].text, "Two.");
  synth.spoken[1].onerror(); await flush(); assert.deepEqual(got, [["one", true], ["two", false]]); assert.equal(api.busy(), false);
  const r = api.say("Three."); await flush(); api.hush(); assert.equal(await r, false);
  api.hold(true); const h1 = api.say("Held."); await flush(); assert.equal(synth.spoken.length, 3); api.hold(false); assert.equal(synth.spoken.length, 4); synth.spoken[3].onend(); assert.equal(await h1, true);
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
// a mic that starts while a sound is being made: nothing sounds until it is done; hush drops the made clip
{
  const t = setup({ voice: "say:Silero xenia" }); const api = await t.start(); const renders = [], got = [];
  t.callFn = (name) => name === "voices" ? Promise.resolve([{ name: "Silero xenia" }]) : new Promise(ok => renders.push(ok));
  api.say("Held.").then(v => got.push(v)); await flush(); api.hold(true); renders[0]("WAV"); await flush();
  const p = players[0]; assert.equal(p.plays, 0); assert.equal(api.busy(), true); assert.deepEqual(revoked, []); assert.equal(api.audible(), false);  // held: nothing sounds yet
  api.hold(false); await flush(); assert.equal(p.plays, 1); assert.equal(p.src, "blob:0"); p.paused = false; p.ended = true; p.onended(); await flush(); p.ended = false;
  api.say("Said.").then(v => got.push(v)); await flush(); api.hold(true); renders[1]("WAV"); await flush(); assert.equal(p.plays, 1);
  api.hold(false); api.hold(true); await flush(); assert.equal(p.plays, 1);  // the mic again at once: still waits
  api.hush(); await flush(); assert.deepEqual(got, [true, false]); assert.equal(revoked.includes("blob:1"), true); api.hold(false); await flush(); assert.equal(p.plays, 1);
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
console.log(JSON.stringify(out));
"""],
                             capture_output=True, text=True, env={**os.environ, "MOD": str(ROOT / "plugins" / "talk" / "page.mjs")})
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout), {})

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
        d = self.program("silero", "talk", self.SILERO, {"python": str(fake)})  # no model yet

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

    def test_silero_kept_model(self):
        # Talk's program that stays also keeps Silero's python loaded: a `speak` call is answered by it over silero.sock, with the fake python started once
        fake, model, data = self.tmp / "python", self.tmp / "ru.pt", Path(tempfile.mkdtemp(dir="/tmp"))  # a socket's whole path is under ~104 bytes
        fake.write_text(f"#!{sys.executable}\n" + r'''
import json, struct, sys
out = sys.stdout.buffer
def send(b): out.write(struct.pack("<I", len(b)) + b); out.flush()
with open(__file__ + ".log", "a") as f: f.write("started\n")
send(b"")
for line in sys.stdin.buffer:
    speaker, lines = json.loads(line)
    body = ("WAVE kept " + speaker + " " + "/".join(lines)).encode() + b" " * 40
    send(b"RIFF" + struct.pack("<I", len(body)) + body)
''')
        fake.chmod(0o755)
        model.write_bytes(b"m")
        settings = {"python": str(fake), "model": str(model)}
        server = str(ROOT / "plugins" / "talk" / "server.py")
        p = subprocess.Popen([sys.executable, "-I", server, "run"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             env={**os.environ, "COTEAM_RUN_SECOND": "0.1"})
        try:
            p.stdin.write(json.dumps({"settings": settings, "data": str(data), "url": "http://127.0.0.1:9"}).encode() + b"\n")
            p.stdin.flush()
            self.wait_for(lambda: (data / "silero.sock").exists(), "the socket")

            def speak(text):
                r = subprocess.run([sys.executable, "-I", server, "speak"], capture_output=True, timeout=20, input=json.dumps(
                    {"settings": settings, "args": {"voice": "Silero baya", "text": text}, "data": str(data)}).encode())
                self.assertEqual(r.returncode, 0, r.stderr)
                return r.stdout.decode()
            self.assertTrue(speak("Привет. Как дела?").endswith("WAVE kept baya привет./как дела?" + " " * 40))
            self.assertIn("kept", speak("Да"))
            self.assertEqual(Path(f"{fake}.log").read_text(), "started\n")  # one python for both
        finally:
            p.stdin.close()
            p.wait(10)
            shutil.rmtree(data, ignore_errors=True)
        self.assertFalse(self.alive(p.pid))

    def test_silero_text(self):
        mod = self.program_module("talk")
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
    # a fake microphone, recorder and audio contexts, a fake Recognition and a stub of Talk's voice (the object Talk's module returns)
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
const chat = { team: "t", member: "lead", topic: "", shown: true };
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
  Object.assign(chat, { member: "lead" }); Object.assign(coteam.found, { bin: true, model: true });
  for (const k of Object.keys(store)) delete store[k];
  for (const k of Object.keys(window)) delete window[k];
  Object.assign(window, win); nav.mediaDevices = { getUserMedia: () => gum() }; open = null; box = ""; errNode.textContent = ""; level = 0; tick = null; timers.clear();
  gum = async () => stream; reply = async () => ({ text: "hello" });
  booting = true; try { return boot(coteam); } finally { booting = false; }
};
const sentOk = (ok = true, i = sentLog.length - 1) => emit("sent", { ...sentLog[i], ok });
const shown = () => [node("micbtn").hidden];
const stub = (over = {}) => { const s = { log: [], isbusy: false, on: () => true, busy: () => s.isbusy, hush() { s.log.push("hush"); },
  hold(v) { holds.push(v); }, lang: () => "uk-UA", ...over }; return s; };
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
        # the mic needs the browser's recognition or a Whisper that is set up and a microphone; Talk changes nothing about it
        out = self.voice_page(r"""
const out = {};
const cases = [["none", {}, false], ["rec", { SpeechRecognition: Rec }, false], ["rec+ss", { SpeechRecognition: Rec, speechSynthesis: synth }, true],
  ["whisper", { MediaRecorder }, false], ["wh+ss", { MediaRecorder, speechSynthesis: synth }, true]];
out.shown = [];
for (const [name, win, withSs] of cases) { await fresh(win); if (withSs) mods["talk"] = stub(); emit("plugins"); out.shown.push([name, ...shown()]); }
await fresh({ MediaRecorder }); coteam.found.model = false; emit("settings"); out.shown.push(["nomodel", ...shown()]);
coteam.found.model = true; emit("settings"); out.shown.push(["model", ...shown()]);
nav.mediaDevices = undefined; emit("settings"); out.shown.push(["nogum", ...shown()]);
console.log(JSON.stringify(out));
""")
        self.assertEqual(out, {'shown': [['none', True], ['rec', False], ['rec+ss', False], ['whisper', False], ['wh+ss', False], ['nomodel', True], ['model', False], ['nogum', True]]})

    def test_voice_input_mic(self):
        # the language order, Escape, leaving, typing, a hand-sent message, the browser's local recognition and its errors
        out = self.voice_page(r"""
const out = {};
const on = () => node("micbtn").attrs["aria-pressed"] === "true", click = () => node("micbtn").onclick(), esc = more => { keydown({ key: "Escape", preventDefault() {}, ...more }); return on(); };
const lang = async (miclang, ss) => { await fresh({ SpeechRecognition: Rec, speechSynthesis: synth }); emit("plugins"); if (ss) { mods["talk"] = ss; emit("plugins"); } if (miclang) store["coteam.miclang"] = miclang; await click(); if (!Rec.all.length) throw new Error("no rec: " + errNode.textContent + node("micbtn").hidden); const l = Rec.all.at(-1).lang; await click(); return l; };
out.lang = [await lang("fr-FR", stub()), await lang("", stub()), await lang("", stub({ lang: () => "" })), await lang(undefined, null), await lang("", stub({ lang: () => { throw new Error("x"); } }))];
// the picker
await fresh({ SpeechRecognition: Rec, speechSynthesis: synth }); mods["talk"] = stub(); store["coteam.miclang"] = "de-DE"; emit("plugins");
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
const cleanup = () => { sentLog.splice(0); emit("sent", { by: "form", team: "t", member: "lead", topic: "", fixed: false, text: "x", ok: true }); };  // a send that was answered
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
mods["talk"] = stub(); emit("plugins");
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
// turned off while recording: the mic is let go at once and the words that come later are dropped; off again alone (no Talk) too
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
        # onTaken: the words are being written; onUse: the chat's mic button is starting
        out = self.voice_page(r"""
const out = {}; let taken = 0, used = 0;
let api = fresh({ MediaRecorder, speechSynthesis: synth }); mods["talk"] = stub(); emit("plugins");
api.onUse(() => used++);
let r = api.record({ onTaken: () => taken++ }); await settle(); out.record = used;
run(0.2, 300); run(0, 2000); out.taken = taken; await recs.at(-1).done; await r;
r = api.record({ onTaken: () => taken++ }).catch(e => e.name); await settle(); run(0, 8100); await recs.at(-1).done; await r; out.silence = taken;
node("micbtn").onclick(); await settle(); out.mic = used; node("micbtn").onclick(); await settle(); out.stop = used;
api = fresh({ SpeechRecognition: Rec }); taken = 0;
r = api.record({ onTaken: () => taken++ }); await settle();
const c = Rec.all.at(-1); c.onresult({ resultIndex: 0, results: [Object.assign([{ transcript: "hi" }], { isFinal: true })] }); c.onend(); await r; out.browser = taken;
console.log(JSON.stringify(out));
""")
        self.assertEqual(out, {"record": 0, "taken": 1, "silence": 1, "mic": 1, "stop": 1, "browser": 1})

    def test_voice_input_record_keeps_the_mic_open(self):
        # record({keep}): one echo-cancelled stream for recording after recording, the next one while the last is written; speech begins only as
        # onset() asks, not in the first 200 ms; of the quiet before it only half a second is sent; what is read is held only once it has begun
        out = self.voice_page(r"""
const out = {}, asked = [], cuts = [], spoke = [];
globalThis.AudioContext.prototype.decodeAudioData = async () => ({ duration: 10 });
globalThis.OfflineAudioContext.prototype.createBufferSource = () => ({ connect() {}, start: (...a) => cuts.push(a) });
const api = fresh({ MediaRecorder, speechSynthesis: synth }, { "talk": stub() }); emit("plugins");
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
const api = fresh({ MediaRecorder, speechSynthesis: synth }, { "talk": stub() }); emit("plugins");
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
const api = fresh({ MediaRecorder, speechSynthesis: synth }, { "talk": stub() }); emit("plugins");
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
const api = fresh({ MediaRecorder, speechSynthesis: synth }, { "talk": stub() }); emit("plugins");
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
const api = fresh({ MediaRecorder, speechSynthesis: synth }, { "talk": stub() }); emit("plugins");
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
  const api = fresh({ MediaRecorder, speechSynthesis: synth }, { "talk": stub() }); emit("plugins");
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
let api = fresh({ SpeechRecognition: Rec }, { "talk": stub() });
let got = api.record({ keep: true, onSpeech: () => spoke++ }); await settle(); out.beside = api.beside();
const c = Rec.all.at(-1), heard = t => c.onresult({ resultIndex: 0, results: [Object.assign([{ transcript: t }], { isFinal: true })] });
heard("hi"); heard("hi"); c.onend(); out.browser = [await got, spoke];
api = fresh({ MediaRecorder, speechSynthesis: synth }, { "talk": stub() }); emit("plugins");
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
let api = fresh({ MediaRecorder, speechSynthesis: synth }); mods["talk"] = stub(); emit("plugins");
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
let api = fresh({ MediaRecorder }); mods["talk"] = stub(); emit("plugins"); holds.length = 0; box = "typed";
// Whisper: a pause of its own, no words so far, nothing in the box, the buttons or the note; the reading is held while it records
let r = got(api.record({ pause: 0.8 })); await settle();
out.on = [pressed(), note(), [...holds], mods["talk"].log.includes("hush")];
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

    def test_voice_input_with_talk(self):
        # against a stub of Talk's voice: either load order, the mic alone, the other failing, going away, stopping or turning off
        out = self.voice_page(r"""
const out = {};
const pressed = id => node(id).attrs["aria-pressed"] === "true", micOn = () => pressed("micbtn"), lastRec = () => Rec.all.at(-1), click = () => node("micbtn").onclick();
const pair = async (win = { SpeechRecognition: Rec, speechSynthesis: synth }, over) => { await fresh(win); const s = mods["talk"] = stub(over); emit("plugins"); holds.length = 0; return s; };
const say = async text => { const r = lastRec(); r.onresult({ results: [Object.assign([{ transcript: text }], { isFinal: true })] }); r.onend(); await settle(); };  // heard and sent
// load orders: the other came first, later, or never; its module is never asked while this one starts; the mic shows in each
out.order = [];
await fresh({ SpeechRecognition: Rec, speechSynthesis: synth }, { "talk": stub() }); out.order.push(shown()); emit("plugins"); out.order.push(shown());
await fresh({ SpeechRecognition: Rec, speechSynthesis: synth }); emit("plugins"); out.order.push(shown()); mods["talk"] = stub(); emit("plugins"); out.order.push(shown());
delete mods["talk"]; emit("plugins"); out.order.push(shown());
// the mic listens, hushes what is read, holds it, and sends what is heard
let s = await pair(); await click();
out.start = [micOn(), s.log.slice(), Rec.all.length, holds.slice()];
await say("hello"); out.sent = [micOn(), submits.slice(), holds.slice()];
// typing, Escape, the button, a silent mic and leaving end it
s = await pair(); await click(); box = "x"; emit("typed"); out.typed = [micOn()];
s = await pair(); await click(); keydown({ key: "Escape", preventDefault() {} }); out.esc = [micOn(), s.log.at(-1), holds.slice()];
s = await pair(); await click(); await click(); out.button = [micOn(), s.log.at(-1)];
s = await pair(); await click(); await say(""); out.silent = [micOn(), submits.length];
s = await pair(); await click(); emit("leave"); out.leave = [micOn()];
// a send by hand while it listens stops it, and the box goes as it is
s = await pair(); await click(); box = "by hand"; coteam.submit(); out.manual = [micOn(), submits.at(-1)]; sentOk();
// the other fails: a throw is "not there", the mic works alone
s = await pair(undefined, { hush() { throw new Error("broken"); } }); await click(); out.failHush = [micOn()]; await click();
s = await pair(undefined, { hold() { throw new Error("broken"); } }); await click(); out.failHold = [micOn()]; await click();
// it goes away or is turned off while the mic listens
s = await pair(); await click(); delete mods["talk"]; emit("plugins"); out.gone = [micOn()];
s = await pair({ MediaRecorder, SpeechRecognition: Rec, speechSynthesis: synth }); await click(); await settle(); holds.length = 0; box = "kept"; emit("off");
out.off = [micOn(), holds.slice(), box, track.stopped > 0]; track.stopped = 0;
// a Cmd+K message to another member is none of the mic's: it stays open, also when that send fails
const other = (more = {}) => ({ by: "palette", team: "t", member: "dev", topic: "", fixed: false, text: "to dev", ...more });
await fresh({ SpeechRecognition: Rec }); await click(); emit("send", other()); out.cmdk = [micOn(), lastRec().log.slice()]; emit("sent", { ...other(), ok: false }); out.cmdk.push(micOn());
// a delayed form send of another chat (a file was being read) and its failure are none of this dictation: the mic stays open
await fresh({ SpeechRecognition: Rec }); await click(); const late = { by: "form", team: "t", member: "dev", topic: "", fixed: false, text: "late" };
emit("send", late); out.late = [micOn(), lastRec().log.slice()]; emit("sent", { ...late, ok: false, error: "files are over 25 MB" }); out.late.push(micOn(), lastRec().log.slice());
emit("sent", { ...late, team: "u", ok: false }); out.late.push(micOn());  // nor another team's, whose member has this chat's name
// a form send of this chat stops the mic and holds it off until its `sent`, even when the human has gone to another chat meanwhile
await fresh({ SpeechRecognition: Rec }); await click(); box = "by hand"; coteam.submit(); const n8 = Rec.all.length; chat.member = "dev"; emit("leave");
await click(); out.posting = [Rec.all.length - n8, micOn()]; sentOk(true, 0); await click(); out.posting.push(Rec.all.length - n8, micOn()); chat.member = "lead"; await click();
// a send that fails before it is posted (files over 25 MB): no `send` came, `sent` stops the mic
await fresh({ SpeechRecognition: Rec }); await click(); box = "x"; emit("sent", { by: "form", team: "t", member: "lead", topic: "", fixed: false, text: "x", ok: false, error: "files are over 25 MB" }); out.early = [micOn()];
// Talk that comes while the mic records is told to hold
await fresh({ SpeechRecognition: Rec, speechSynthesis: synth }); await click(); s = mods["talk"] = stub(); emit("plugins"); out.hold = holds.slice(); holds.length = 0;
// off: the audio context is closed, and a close that throws is no matter
s = await pair({ MediaRecorder, speechSynthesis: synth }); await click(); await settle(); closed.n = 0; emit("off"); out.closed = [closed.n];
s = await pair({ MediaRecorder, speechSynthesis: synth }); await click(); await settle(); closed.n = 0; closed.throws = true; emit("off"); out.closed.push(closed.n); closed.throws = false;
// the mic alone: nothing of the other is needed
await fresh({ SpeechRecognition: Rec }); await click(); await say("alone"); out.alone = [submits.slice()];
console.log(JSON.stringify(out));
""")
        self.assertEqual(out, {
            'order': [[False]] * 5,  # the mic is there whichever came first, or the other never
            'start': [True, ['hush'], 1, [True]], 'sent': [False, ['hello'], [True, False]],
            'typed': [False], 'esc': [False, 'hush', [True, False, False]], 'button': [False, 'hush'], 'silent': [False, 0], 'leave': [False],
            'manual': [False, 'by hand'], 'failHush': [True], 'failHold': [True],
            'gone': [True], 'off': [False, [False], '', True],
            'cmdk': [True, ['start'], True], 'late': [True, ['start'], True, ['start'], True], 'posting': [0, False, 1, True], 'early': [False], 'hold': [True], 'closed': [1, 1], 'alone': [['alone']]})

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
let team = "t", current = "lead", topic = "", view = "team", tab = "chat", memSeq = 0, members = [];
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
const drafts = new Map(), topicOf = () => null, openTopicId = () => undefined, openChat = () => {}, quoted = (r, t) => t, b64 = async () => "", showChips = () => {}, loadLog = () => {}, loadMembers = () => {}, toBottom = () => {}, setReply = () => {};
"""

    PAIR_SCENARIO = r"""
const SS = "talk", VI = "voice-input";  // Talk's voice alone: speaker() of its page, as its default export
const MODS = { [SS]: { default: (await import(process.env.SS)).speaker }, [VI]: await import(process.env.VI) };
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
  members = [{ name: "lead", display: "Lead", busy: false, queued: 0 }]; current = "lead"; memSeq = 1; errs.length = 0;
  await plugLoad(); await flush();
}
const byId = id => $("plug-composer").find(n => n.props.id === id), mic = () => byId("micbtn");
const pressed = n => n?.props["aria-pressed"] === "true", micOn = () => pressed(mic());
const shown = () => [mic() ? !mic().hidden : null];
const voice = () => plug.run.get(SS).mod;  // the voice, what Talk speaks through
const heard = async text => { const r = Rec.all.at(-1); r.onresult({ results: [Object.assign([{ transcript: text }], { isFinal: true })] }); r.onend(); await flush(); };
const spoken = () => synth.spoken.map(u => u.text);
const out = {};
// the mic button, both load orders, all four combinations, and a browser without recognition or speech
out.matrix = {};
for (const order of [[SS, VI], [VI, SS]]) for (const on of [[], [SS], [VI], [SS, VI]]) {
  await fresh({ order, on }); out.matrix[order[0] + ":" + on.join("+")] = [...shown(), SRV.requests.filter(u => u !== "/api/plugins").length];
}
await fresh({ recog: false }); out.noRecognition = shown();
await fresh({ speech: false }); out.noSpeech = shown();
// turning Talk off with the mic open: the mic goes on, it is not Talk's
{
  await fresh(); await mic().click(); await flush();
  const open = micOn(); await plugSwitch(SS, false); await flush();
  out.off = [open, micOn(), shown()];
}
// a recording holds what Talk says, and it is spoken once the words are in
{
  await fresh(); await mic().click(); await flush();
  voice().say("While you talk."); await flush();
  const o = [micOn(), spoken()];
  await heard("one more thing"); o.push(micOn(), [...sent], spoken());
  out.holds = o;
}
// what the mic sends to the personal assistant's lead is marked as spoken (`via`); typed text, other chats and Cmd+K are not
{
  await fresh(); const o = [];
  team = "assistant"; await mic().click(); await flush(); await heard("yes go ahead"); o.push(SRV.says.at(-1).via);  // the mic's words, sent at once
  $("msg").value = "typed yes"; formSubmit(); await flush(); o.push("via" in SRV.says.at(-1));
  team = "t"; await mic().click(); await flush(); await heard("to a team"); o.push("via" in SRV.says.at(-1));  // another chat: unchanged
  team = "assistant"; current = "rita"; await mic().click(); await flush(); await heard("to its member"); o.push("via" in SRV.says.at(-1));  // only its lead
  current = "lead"; await postSay("palette", { name: "lead", text: "pick" }, "assistant"); o.push("via" in SRV.says.at(-1));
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
// a Cmd+K message to another member touches nothing of the mic: it stays open, and a failing one leaves it so
{
  await fresh(); await mic().click(); await flush();
  await postSay("palette", { name: "other", text: "hi" }, "t");
  const o = [micOn(), Rec.all.length, SRV.says.map(x => x.name)];
  SRV.sayFail = true; await postSay("palette", { name: "lead", text: "pick" }, "t").catch(() => {}); SRV.sayFail = false;
  out.cmdk = [...o, micOn()];
}
// Escape with the mic open stops what Talk was to say (hush), lets the mic go and calls hold(false): nothing is spoken after
{
  await fresh(); await mic().click(); await flush(); voice().say("While you talk."); await flush(); const o = [micOn(), spoken()];  // the mic holds it
  keydown({ key: "Escape", preventDefault() {} }); await flush(); o.push(micOn(), spoken());
  out.esc = o;
}
console.log(JSON.stringify(out));
"""

    def test_voice_plugins_together(self):
        # Talk's voice (speaker()) and voice input's real page.mjs through the page's real plugin loader (app.js) and postSay (composer.js), in either
        # load order, with the browser faked around them: the mic button for each of the four on/off combinations, the mic ending when
        # Talk is turned off, a recording holding what Talk says, the spoken mark on what the mic sends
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
            "SS": (ROOT / "plugins" / "talk" / "page.mjs").as_uri(), "VI": (ROOT / "plugins" / "voice-input" / "page.mjs").as_uri()})
        self.assertEqual(res.returncode, 0, res.stderr[-3000:])
        self.assertRegex(chat, r'\$\("msg"\)\.oninput = \(\) => \{\n  spokenEdited\(\);')  # the box's real input event ends a failed dictation's mark
        self.assertEqual(json.loads(res.stdout), {
            'matrix': {'talk:': [None, 0], 'talk:talk': [None, 3], 'talk:voice-input': [True, 2], 'talk:talk+voice-input': [True, 5], 'voice-input:': [None, 0], 'voice-input:talk': [None, 3], 'voice-input:voice-input': [True, 2], 'voice-input:talk+voice-input': [True, 5]},
            'noRecognition': [False],
            'noSpeech': [True],
            'off': [True, True, [True]],
            'holds': [True, [], False, ['one more thing'], ['While you talk.']],
            'spokenVia': ['voice-input', False, False, False, False, ['yes go ahead', 0], [1, 'voice-input', ''], [2, False], [3, False], False, False],
            'spokenDraft': [False, 'voice-input', 'voice-input', False],
            'cmdk': [True, 1, ['other'], True],
            'esc': [True, [], False, []],
        })
