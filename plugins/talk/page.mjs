// Talk (README.md here), the page part: a button on the rail opens the assistant's window and a loop. Listen (voice-input's record()), `say` to the
// program, speak what `next` gives (the voice below, `speaker()`). The mic stays open meanwhile: speech before its voice has begun goes on with what
// was said, speech while it speaks cuts it short. Nothing of it is kept: closing drops it.
// Only the `coteam` object is used; voice-input is reached through coteam.get(), each time anew, and reaches the voice through ours (coteam.get("talk")).
// shortcut: a page reloaded or closed doesn't send `close`: the program ends that Talk at the next `open`.
// Before you change this, read docs/dev/talk.md.
const KEY = "coteam.talkpause", PAUSE = 1.5, TRIES = 2, LINES = 30;
const INTERRUPT = "coteam.talkinterrupt";  // "0": the mic doesn't listen while Talk speaks
const MODEL = "coteam.talkmodel";  // the model that answers, sent with each `open`
// while a voice is coming out, speech has to be this loud (RMS of the mic, 0..1) for this many looks in a row (100 ms each) to count:
// raise them if Talk hears itself, lower them if it misses you
const OVER = { level: 0.025, ticks: 3 };
const LOOK_QUIET = 300000;  // for this long from when a look began, quiet isn't held against the person
const VOICE_WAIT = 15000;  // shortcut: a voice slower than this to start (Silero loading) lets a look go before it is heard
const CALL_WAIT = 60000;  // over every call's own limits (plugin.json: 45 s and 5 s of waiting): it ends only a call that went missing
const saved = key => { try { return localStorage.getItem(key); } catch (e) { return null; } };
const save = (key, v) => { try { localStorage.setItem(key, v); } catch (e) {} };
const pauseS = () => { const v = Number(saved(KEY)); return v >= 0.3 && v <= 5 ? v : PAUSE; };
const model = () => saved(MODEL) === "haiku" ? "haiku" : "sonnet";
const VOICE = "coteam.voice", LANG = "coteam.voicelang", SPEAK_WAIT = 100000, STALL = 5000;  // STALL: a sound that is no further after this long is given up
const tag = lang => lang.replaceAll("_", "-");  // the program writes ru_RU
const sleep = ms => new Promise(r => setTimeout(r, ms));
// The button's states: its word, and its disc's shape (a path, and its stroke where not 2), so colour is not what says it.
const BARS = "M4 10v4M8 7v10M12 4v16M16 7v10M20 10v4";
const FACES = {
  off: ["Talk", BARS], noassistant: ["Talk", BARS], listening: ["Listening", BARS],
  thinking: ["Thinking", "M6 12h.01M12 12h.01M18 12h.01", 3.4],
  looking: ["Looking", "M16 10.5a5.5 5.5 0 1 1-11 0a5.5 5.5 0 1 1 11 0M15 15l5 5"],
  speaking: ["Speaking", "M4 9.5v5h3.5L12 18V6L7.5 9.5zM15.5 9a4.5 4.5 0 0 1 0 6M18.2 6.3a8 8 0 0 1 0 11.4"],
  micoff: ["Mic off", "M4 10v4M8 9v6M12 12v8M16 14v3M20 10v4M4 4l16 16"],
  error: ["Stopped", "M12 5v8M12 18h.01", 2.6],
};
const PLACE = "coteam.talkplace";  // where the human left the window: [px from the right edge, px from the bottom]
const place = () => { try { const p = JSON.parse(saved(PLACE)); return p?.length === 2 && p.every(Number.isFinite) ? p : null; } catch (e) { return null; } };
const svg = (tag, attrs, ...kids) => { const e = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const k in attrs) e.setAttribute(k, attrs[k]); e.append(...kids); return e; };

export default function (coteam, makeVoice = speaker) {  // the second argument is for the tests: a voice that makes no sound
  const { h, el } = coteam;
  let cur = null, ctx = null, watched = null;  // cur: the open Talk's state, null when Talk is off
  const ears = () => coteam.get("voice-input"), voice = () => sound;
  const missing = () => !ears()?.record ? "Voice input" : "";
  const live = s => s === cur;
  // coteam.call with a deadline, so one that never answers doesn't stop the loop
  const call = (name, args, outer) => new Promise((ok, no) => {
    const ctl = new AbortController(), cut = () => ctl.abort();
    const late = setTimeout(() => { no(new Error("no answer in time")); cut(); }, CALL_WAIT);
    outer?.addEventListener("abort", cut, { once: true });
    coteam.call(name, args, ctl.signal).then(ok, no).finally(() => { clearTimeout(late); outer?.removeEventListener("abort", cut); });
  });

  // ---------- the button and the window ----------
  const CHAT = "#/teams/assistant/chat/lead";
  const title = h("a", { href: CHAT, title: "Open the assistant's chat" }, "Assistant");
  const looking = h("span", { class: "talk-looking" });  // not in the status: a clock would be read out each second
  const state = h("span", { class: "talk-state", role: "status" }), note = h("p", { class: "talk-note", role: "status" });
  const log = h("div", { class: "talk-log", tabindex: "0", "aria-label": "This talk" });
  const main = h("button", { type: "button", onclick: () => { if (cur) { cur.reopens = 0; interrupt(cur); } } });
  const mute = h("button", { type: "button", "aria-pressed": "false", onclick: () => { if (cur) cur.muted ? unmute(cur) : silence(cur); } }, "Mic off");  // pressed: the mic is off
  const end = h("button", { type: "button", class: "danger", onclick: () => close(true) }, "End Talk");
  const less = h("button", { type: "button", class: "talk-min", "aria-label": "Minimise", title: "Minimise: Talk goes on", onclick: () => minimise() },
    svg("svg", { viewBox: "0 0 12 12", width: 12, height: 12, "aria-hidden": "true" }, svg("path", { d: "M2 9.5h8" })));
  const foot = h("div", { class: "talk-foot" }, main, mute, end);
  const panel = h("div", { id: "talk-panel", class: "talk-panel", role: "region", "aria-label": "Assistant", hidden: true },
    h("div", { class: "talk-head", onpointerdown: e => grab(e) }, el("b", "", title), h("span", { class: "talk-now" }, state, looking), less), log, note, foot);
  const shape = svg("path", {}), word = el("span", "word", "");
  const button = h("button", { type: "button", class: "talk-btn", "aria-expanded": "false", "aria-controls": "talk-panel", title: "Talk with your assistant",
    onclick: () => { if (!cur) return start(); if (cur.none) return close(); cur.mini = !cur.mini; draw(); } },  // only End Talk ends a Talk
    h("span", { class: "disc", "aria-hidden": "true" }, svg("svg", { viewBox: "0 0 24 24" }, shape)), word);
  coteam.add("rail", button); coteam.add("status", panel);
  const set = (node, text) => { if (node.textContent !== text) node.textContent = text; };  // a status line is read out when it changes
  // whether the mic also listens while something is said: the human's setting, and only where record() can
  const beside = () => saved(INTERRUPT) !== "0" && !!ears()?.beside?.();
  // the person has the floor: the mic is on and nothing of Talk's is under way, or they are speaking
  const listening = s => !!s.rec && (s.rec.spoken || !s.sound && !s.answering && !s.parts.length);
  const busy = s => !listening(s) && (s.sound > 0 || !s.paused);  // something to cut short
  // what the button shows
  const face = s => !s ? "off" : s.none ? "noassistant" : s.muted ? "micoff" : s.rec?.spoken ? "listening" : s.sound && !s.said ? "speaking"
    : s.paused ? s.broke ? "error" : "micoff" : !s.talk || s.sound || s.answering || s.parts.length ? "thinking"
    : !s.rec && voice()?.busy() ? "speaking" : s.looking ? "looking" : "listening";
  let shown;  // the face on the button: redrawn only when it changes, so its animation isn't restarted
  function draw() {
    const s = cur, is = face(s);
    if (is !== shown) {
      const [text, d, width] = FACES[shown = is];
      button.setAttribute("class", `talk-btn ${is}`); shape.setAttribute("d", d); shape.setAttribute("stroke-width", width || 2); word.textContent = text;
    }
    button.setAttribute("aria-expanded", String(!!s && !s.mini));
    panel.hidden = !s || s.mini;
    if (!s) return;
    settle();
    if (s.rec && (s.sound || s.answering || s.parts.length)) s.rec.quiet = false;
    set(state, s.rec?.spoken ? "Listening…" : s.sound && !s.said ? s.muted ? "Speaking · Mic off" : s.rec && beside() ? "Speaking: speak to interrupt" : "Speaking…"
      : s.none ? "" : s.muted ? "Mic off" : s.paused ? "Paused" : !s.talk ? "Starting…" : s.sound || s.answering || s.parts.length ? "Thinking…" : !s.rec && voice()?.busy() ? "Speaking…" : "Listening…");
    main.hidden = listening(s) || s.muted && !busy(s);  // muted: only to stop what is being read
    mute.setAttribute("aria-pressed", String(!!s.muted));
    foot.hidden = s.none;  // no assistant: nothing to listen with, and no chat of one to open
    less.setAttribute("aria-label", s.none ? "Close" : "Minimise"); less.setAttribute("title", s.none ? "Close" : "Minimise: Talk goes on");
    if (s.none) title.removeAttribute("href"); else title.setAttribute("href", CHAT);
    called(); clock(s);
    set(main, busy(s) ? s.muted ? "Stop" : "Stop and listen" : "Listen");
  }
  function minimise() {
    const had = panel.contains(document.activeElement);
    if (cur.none) return close(had);  // no Talk to go on with: starting it again is what asks again
    cur.mini = true; draw();
    if (had) button.focus();  // what had it is gone; focus in the message box stays there
  }
  // The window is moved by its header. page.css keeps it inside the page, also a window made smaller since.
  let held = null;  // where it is while it is dragged
  function settle() {
    const at = held || place();
    panel.setAttribute("class", ["talk-panel", cur?.mini && "mini", cur?.none && "none", at && "moved"].filter(Boolean).join(" "));
    if (at) panel.setAttribute("style", `--r: ${at[0]}px; --b: ${at[1]}px`);
  }
  function grab(e) {
    if (e.button || e.target.closest("a, button")) return;
    e.preventDefault();  // no text selection
    const z = panel.getBoundingClientRect().width / panel.offsetWidth || 1;  // screen px per CSS px (the interface size)
    const from = getComputedStyle(panel), r = parseFloat(from.right), b = parseFloat(from.bottom);
    let moved = false;
    const move = m => {
      if (!m.buttons) return drop();  // let go where no event told of it
      moved = true;
      held = [r - (m.clientX - e.clientX) / z, b - (m.clientY - e.clientY) / z];
      settle();
    };
    const drop = () => {
      for (const [type, f] of on) removeEventListener(type, f);
      if (!moved) return;  // a click: it stays in its own place
      const at = getComputedStyle(panel);  // where it really is, after page.css
      save(PLACE, JSON.stringify([parseFloat(at.right), parseFloat(at.bottom)]));
      held = null; settle();
    };
    const on = [["pointermove", move], ["pointerup", drop], ["pointercancel", drop]];
    for (const [type, f] of on) addEventListener(type, f);
  }
  // the assistant's name, which may be changed while the panel is open
  function called() { const name = coteam.assistant(); set(title, name); panel.setAttribute("aria-label", name); }
  // since when the assistant has been looking, as the last `next` said it
  function clock(s) {
    const t = Math.floor((Date.now() - Date.parse(s.looking)) / 1000);
    set(looking, t >= -60 ? `looking, ${Math.floor(Math.max(t, 0) / 60)}:${String(Math.max(t, 0) % 60).padStart(2, "0")}` : "");
  }
  function line(kind, who, text) {
    const p = h("p", { class: `talk-${kind}` }, who && el("b", "", `${who} `), text);
    log.append(p);
    while (log.children.length > LINES) log.firstChild.remove();
    log.scrollTop = log.scrollHeight;
    return p;
  }

  // ---------- the loop ----------
  function start() {
    // rec: the recording that hears now; parts: taken ones whose words aren't sent yet; said: what was sent and has had no voice yet
    const s = cur = { words: "", ctl: new AbortController(), id: null, talk: null, none: false, mini: false, broke: false, looking: null, rec: null, parts: [], said: null, answering: false, paused: "", chat: false,
      sound: 0, tries: 0, reopens: 0, turn: 0, told: 0, min: 0, max: 0, flying: new Set(), muted: false };
    try { ctx ||= new AudioContext(); ctx.resume()?.catch?.(() => {}); } catch (e) {}  // in the click: WebKit keeps one made elsewhere silent
    log.replaceChildren(); set(note, "");
    s.timer = setInterval(() => { if (live(s)) { called(); clock(s); } resume(s); }, 200);
    listen(s);  // still in the click: WebKit wants the first recording there
    follow(s);
    draw(); less.focus();
  }
  function close(focus) {
    const s = cur;
    if (!s) return;
    cur = null; clearInterval(s.timer); stopRec(s); ears()?.release?.(); if (s.sound) voice()?.hush(); s.ctl.abort(); if (s.talk) shut(s.talk);
    log.replaceChildren(); set(note, ""); draw();
    if (focus) button.focus();
  }
  const shut = talk => coteam.call("close", { talk }).catch(() => {});
  // Has the mic on whenever it should be: not paused, and not where it would only hear Talk (unless it may be interrupted).
  function resume(s) {
    if (!live(s) || s.paused || s.chat) return;
    const v = voice(), open = beside();
    if (s.sound && s.said && v?.audible?.()) { s.said = null; draw(); }  // its voice has begun: what was said is answered
    // what was said and has no voice yet may go on; else a summary being read is waited for.
    // A mic that can't listen over the voice stays off while anything is to be read: it would hold it
    const more = s.said || s.parts.length;
    if (!s.rec && (open ? more || s.sound || !v?.busy() : !s.sound && (more || !s.answering && !v?.busy()))) record(s);
  }
  // A recording in which nobody has spoken is let go.
  function unhear(s) {
    const r = s.rec;
    if (r && !r.spoken) { s.rec = null; r.ctl.abort(); }
  }
  // Every recording, and what was sent that may still be added to, is given up.
  function stopRec(s) {
    const all = [s.rec, ...s.parts];
    s.rec = null; s.parts = []; s.said = null;
    for (const r of all) r?.ctl.abort();
  }
  // the mic stays off until Listen is pressed (answers from leads are still told); the line says why
  // calm: nothing is wrong, the mic is just off (the button says so, and not that Talk stopped)
  function pause(s, why, link, calm) {
    if (s.muted) why = why.replace("Press Listen", "Press the Mic off button");  // Listen is hidden while the person has the mic off: that button turns it on
    stopRec(s); ears()?.release?.(); s.paused = why; s.broke = !calm; s.answering = false;
    note.replaceChildren(why, ...link ? [" ", h("a", { href: "#/plugins" }, "Open Plugins")] : []);
    draw();
  }
  const needs = (s, what) => pause(s, `Talk needs the ${what} plugin: switch it on on the Plugins page.`, true);
  function chatTook(s) { pause(s, "The chat is using the microphone. Press Listen to go on with Talk.", false, true); s.chat = true; }
  // never beside the chat's mic
  function watch(mic) {
    if (mic && mic !== watched) { watched = mic; mic.onUse?.(() => { if (cur && !cur.none) chatTook(cur); }); }
  }

  function openTalk(s, again) {
    const p = s.id = (async () => {
      for (let i = 0; ; i++) try {
        const r = await call("open", { model: model() });
        // no assistant to talk to: no Talk, and the mic stays shut; only opening the panel again asks again
        if (r.no_assistant && live(s) && s.id === p) { s.id = null; s.none = true; s.mini = false; pause(s, r.no_assistant); }  // minimised meanwhile: the line must show
        return r.talk;
      } catch (e) {
        if (i >= 5 || !live(s) || !/isn't running yet|^busy:/.test(e.message)) throw e;  // just switched on: its program is starting
        await sleep(1000);
      }
    })();
    p.then(talk => {
      if (!talk) return;
      if (!live(s)) shut(talk);
      else if (s.id === p) {
        s.talk = talk; if (again) line("sys", "", "Talk's program started again: say that again.");
        draw(); resume(s);  // now it listens
      }
    }, e => { if (live(s) && s.id === p) { s.id = null; pause(s, `Talk didn't start: ${e.message}`); } });
  }
  // Listen at the human's word (Talk was opened, the button, Escape): nothing goes on being read.
  function listen(s) {
    Object.assign(s, { paused: "", chat: false, answering: false, muted: false }); set(note, "");
    voice()?.hush();
    ears()?.wake?.();  // still in the click, though the first recording waits for `open`
    watch(ears());  // the chat's mic may start before `open` answers: it pauses Talk then too
    if (!s.id) openTalk(s);
    record(s);
  }
  function record(s) {
    if (s.rec) return;
    const gone = missing();
    if (gone) return needs(s, gone);
    if (!s.talk) return;  // not before there is an assistant to talk to
    const mic = ears();
    watch(mic);
    // spoken: speech has begun; quiet: nothing of Talk's went on all along; text: its words, once written
    const r = s.rec = { ctl: new AbortController(), spoken: false, quiet: true, text: null };
    mic.record({ pause: pauseS(), signal: r.ctl.signal, keep: true,
      aside: () => s.sound > 0 && !s.parts.length,  // Talk's own voice isn't held until speech begins
      onset: () => voice()?.audible?.() ? OVER : undefined,
      prompt: lang => prompt(s.words, lang),
      onSpeech: () => { if (s.rec === r) spoke(s, r); },
      onTaken: () => { if (s.rec === r) { s.rec = null; s.parts.push(r); click(); draw(); resume(s); } },
    }).then(text => heard(s, r, text), e => unheard(s, r, e));
    draw();
  }
  // The chat on the screen, for `say`.
  const onScreen = () => { const c = coteam.chat(); return c.shown ? { team: c.team, member: c.member, topic: c.topic || undefined } : {}; };
  // Names and terms for Whisper to spell by: asked as speech begins and read as its words are written, so no recording waits for
  // them; until they come, those from before.
  function ask_words(s, on) {
    const talk = s.talk;
    call("words", { talk, ...on }, s.ctl.signal).then(r => { if (typeof r.words === "string" && s.talk === talk) s.words = r.words; }, () => {});
  }
  // In a sentence of the speech's language: Whisper goes by its prompt's style and language. "": voice-input's own.
  const prompt = (words, lang) => !words ? "" : /^ru/i.test(lang) ? `Речь о командах и задачах: ${words}.` : /^en/i.test(lang) ? `We talk about ${words}.` : words;
  // Speech began in r: what Talk was doing then decides what it is.
  function spoke(s, r) {
    const v = voice(), loud = !!v?.audible?.();
    r.spoken = true;
    r.on ||= onScreen();  // what is open as they begin: they may click on while the words are written
    ask_words(s, r.on);
    if (loud && s.sound) s.said = null;
    if (s.said || s.parts.length) { if (loud) v.hush(); return draw(); }  // no voice for it yet: the same sentence goes on (flush() joins it)
    // interrupting: the rest of the answer is dropped
    if (loud || s.sound || s.answering) { v?.hush(); newTurn(s); s.answering = false; }
    draw();
  }
  function heard(s, r, text) {
    // shortcut: a Whisper request already sent can't be cancelled (voice-input finishes it): its late text, after Mic off or any stop, lands here and is dropped
    if (r.ctl.signal.aborted) return;
    if (s.rec === r) s.rec = null;
    r.text = text; if (text) s.tries = 0;
    r.on ||= onScreen();
    if (!s.parts.includes(r)) s.parts.push(r);
    flush(s);
  }
  function unheard(s, r, e) {
    if (r.ctl.signal.aborted) return;
    const gone = missing();
    if (gone) return needs(s, gone);
    if (e.name === "AbortError") return chatTook(s);  // not ours (that is checked above): another recording took the mic
    if (e.name !== "NothingHeard") return pause(s, e.message);
    // one that ran while Talk thought or spoke (a cough may have cut it short) is no try of the person's
    // nor one while the assistant looks: the person waits, to answer by voice once told
    const waiting = Date.now() - Date.parse(s.looking) < LOOK_QUIET;
    if (r.quiet && !waiting && ++s.tries >= TRIES) return pause(s, "I didn't hear anything, so the mic is off. Answers from leads are still told. Press Listen to go on.", false, true);
    heard(s, r, "");
  }
  // What was taken goes as one text, once they are quiet again and all of it is written, with what was sent before it and not yet answered aloud.
  function flush(s) {
    const taken = s.rec?.spoken || s.parts.some(p => p.text === null) ? [] : s.parts.splice(0), got = taken.filter(p => p.text);
    if (!got.length) { draw(); return resume(s); }
    const said = s.said ? [s.said] : [], all = [...said, ...taken.filter(p => p.spoken || p.text)];
    if (s.said) { voice()?.hush(); s.said.line.remove(); s.said = null; }
    send(s, [...said, ...got].map(p => p.text).join(" "), all[0].on);
  }
  function click() {  // the phrase is taken
    try {
      const o = ctx.createOscillator(), g = ctx.createGain(), t = ctx.currentTime;
      o.frequency.value = 660; g.gain.setValueAtTime(0.05, t); g.gain.exponentialRampToValueAtTime(0.001, t + 0.08);
      o.connect(g); g.connect(ctx.destination); o.start(t); o.stop(t + 0.1);
    } catch (e) {}
  }
  function interrupt(s) {
    stopRec(s); newTurn(s);
    if (!s.muted) return listen(s);
    voice()?.hush(); s.answering = false; draw();  // the person turned the mic off: only the voice is stopped
  }
  // The person's own Mic off: the mic is let go of (not just ignored), what was being said is dropped, an answer on its way is still read.
  // Only the button or End Talk end it: a pause that comes later (the chat's mic, a page left) never turns the mic on.
  // A request not yet voiced (its sentence waits for the voice, a first part for what may follow it) is dropped whole: nothing said before is posted.
  function silence(s) {
    const unfinished = s.said || s.flying.size;
    s.muted = true; pause(s, "Mic off: Talk doesn't listen. Press the Mic off button again to go on.", false, true);
    if (unfinished && s.talk) { newTurn(s); cancel(s, s.talk); }
  }
  async function cancel(s, talk) {  // after a `say` still on its way, which it must not overtake
    while (s.flying.size && live(s)) await sleep(50);
    if (live(s) && s.talk === talk) call("cancel", { talk }, s.ctl.signal).catch(() => {});
  }
  function unmute(s) {  // no hush: an answer being read goes on, and the mic opens when it can
    Object.assign(s, { paused: "", chat: false, muted: false }); set(note, "");
    ears()?.wake?.(); watch(ears());
    if (!s.id) openTalk(s);  // the program was restarted and the reopening failed meanwhile
    draw(); resume(s);
  }
  // What was on its way for an earlier answer is dropped from now on.
  function newTurn(s) { s.min = s.max + 1; return ++s.turn; }
  // `say`: the reply's `a` is the new answer's. null: it isn't this Talk's any more.
  async function ask(s, name, args) {
    const turn = newTurn(s), id = s.id;
    s.answering = true; s.flying.add(turn); draw();
    let r, talk;
    try { talk = await id; if (!live(s) || s.id !== id) return null; r = await call(name, { talk, ...args }); }  // shut, or another Talk, meanwhile: not sent
    finally { s.flying.delete(turn); }
    if (!live(s) || s.id !== id) return null;
    if (r.over) { over(s, r.over); return null; }
    s.max = Math.max(s.max, r.a); s.min = Math.max(s.min, turn === s.turn ? r.a : r.a + 1);
    if (turn === s.turn) s.told = turn;
    s.reopens = 0;
    return r;
  }
  // on: the chat that was open as its first part began
  async function send(s, text, on) {
    s.said = { text, line: line("you", "You:", text), on };
    const turn = s.turn + 1;
    try { await ask(s, "say", { text, ...on }); }
    catch (e) {
      if (!live(s) || turn !== s.turn) return;
      if (!s.paused) pause(s, `That didn't reach Talk: ${e.message}`);
    }
    if (live(s)) { draw(); resume(s); }
  }
  // The program has another Talk, or none: nothing of this one's answers is left.
  function over(s, why) {
    stopRec(s); ears()?.release?.(); if (s.sound) voice()?.hush();  // the mic isn't live while Talk reconnects
    Object.assign(s, { id: null, talk: null, looking: null, min: 0, max: 0, answering: false });
    if (why !== "closed") return pause(s, "Talk was opened in another window. Press Listen to take it back.");
    if (++s.reopens > 3) return pause(s, "Talk's program keeps restarting. Press Listen to try again.");
    openTalk(s, true);
    draw(); resume(s);
  }
  // `next`, one at a time, all the while Talk is on.
  async function follow(s) {
    let bad = 0;
    while (live(s)) {
      const id = s.id;
      try {
        const talk = await id;
        if (!talk || s.chat) { await sleep(300); continue; }
        const item = await call("next", { talk }, s.ctl.signal);
        if (live(s) && s.id === id) { s.looking = item.looking; if (item.unsaved && s.unsaved !== talk) { line("sys", "", item.unsaved); s.unsaved = talk; } draw(); }  // at once, though the item may wait; unsaved: once a talk
        // not while the chat's mic is on, and not before its number says whether it is cut short
        // nor while the person goes on speaking: what they add may replace the answer
        while (live(s) && s.id === id && (s.chat || s.said && (s.rec?.spoken || s.parts.length) || unnumbered(s, item))) await sleep(300);
        bad = 0;
        if (!live(s) || s.id !== id) continue;
        if (item.over) over(s, item.over); else take(s, item);
        // The next `next` posts a look: after an answer's sentence it waits for the voice, so that going on until then replaces the look
        const till = Date.now() + VOICE_WAIT;
        while (item.say && !item.result && live(s) && s.id === id && s.said
          && (s.rec?.spoken || s.parts.length || s.flying.has(s.turn) || s.sound && Date.now() < till)) await sleep(100);
      } catch (e) {
        if (!live(s)) return;
        if (s.id === id && !/^busy:/.test(e.message) && ++bad === 3) { s.looking = null; pause(s, `Talk's program doesn't answer: ${e.message}`); }
        await sleep(Math.min(bad || 1, 5) * 1000);
      }
    }
  }
  // An item that came while this answer's request and an older one are both open: it can be either's
  const unnumbered = (s, it) => it.a !== undefined && !it.result && s.flying.has(s.turn) && s.flying.size > 1;
  function take(s, it) {
    if (it.a === undefined) return;  // nothing yet
    // of an answer that was cut short: below this one's number, or, while this one has none, maybe an open older request's
    if (!it.result && (it.a < s.min || s.told !== s.turn && [...s.flying].some(t => t !== s.turn))) return;
    if (!it.result) s.max = Math.max(s.max, it.a);  // a result has a number of its own, above the answer that is on
    const who = `${coteam.assistant()}:`;
    if (it.say) { line(it.result ? "result" : "it", who, it.say); speak(s, it.say, it.result); }
    if (it.error) {
      line("err", who, it.error);
      if (!it.result) return pause(s, "Talk couldn't answer. Press Listen to try again.");
    }
    if (it.end && !it.result && s.answering) { s.answering = false; if (!s.sound) s.said = null; }  // an answer with nothing to say
    draw(); resume(s);
  }
  function speak(s, text, result) {
    const v = voice(), said = s.said;
    s.sound++;
    if (!beside()) unhear(s);  // it would hold the reading
    v.say(text).catch(() => false).then(() => {
      s.sound--;
      // the answer has had its voice, or can't have one (unless the person holds it back by going on)
      if (!result && s.said === said && !s.parts.length && !s.rec?.spoken) s.said = null;
      if (live(s)) { draw(); resume(s); }
    });
  }

  // ---------- keys, settings, what the page tells ----------
  // Escape: stop the voice and listen; with nothing to stop, in the window, minimise it. An open dialog or menu takes it first.
  const onKey = e => {
    if (!cur || e.key !== "Escape" || e.defaultPrevented || e.isComposing || document.querySelector("dialog[open], [popover]:popover-open")) return;
    const stop = busy(cur);
    if (!stop && (cur.mini || !panel.contains(document.activeElement))) return;
    e.preventDefault();
    stop ? interrupt(cur) : minimise();
  };
  addEventListener("keydown", onKey);
  const onLeave = () => { if (cur && !cur.none) pause(cur, "The page was left, so the mic is off. Press Listen to go on.", false, true); };
  addEventListener("pagehide", onLeave);
  coteam.add("settings", h("label", null, "Pause", el("small", "", "Seconds of quiet after which Talk takes what you said."),
    h("input", { type: "number", min: "0.3", max: "5", step: "0.1", value: String(pauseS()),
      onchange: e => { save(KEY, e.target.value); e.target.value = String(pauseS()); } })));
  coteam.add("settings", h("label", { class: "check hint talk-interrupt" },
    h("input", { type: "checkbox", checked: saved(INTERRUPT) !== "0", onchange: e => save(INTERRUPT, e.target.checked ? "1" : "0") }),
    h("span", null, "Interrupt by voice", el("small", "", "Speak while it talks and it stops to listen. Turn it off if it hears itself."))));
  coteam.add("settings", h("label", { class: "talk-model" }, "Model",
    el("small", "", "Sonnet is quicker and more exact; Haiku uses less of your limit. Used from the next time you open Talk."),
    h("select", { onchange: e => save(MODEL, e.target.value) },
      [["sonnet", "Sonnet (default)"], ["haiku", "Haiku"]].map(([v, name]) => h("option", { value: v, selected: v === model() }, name)))));
  const sound = makeVoice(coteam);  // its Voice picker comes after Talk's own settings
  draw();  // the button as it is before any Talk
  coteam.on("plugins", () => { const gone = missing(); if (cur && gone) needs(cur, gone); });
  coteam.on("off", () => { close(); removeEventListener("keydown", onKey); removeEventListener("pagehide", onLeave); try { ctx?.close()?.catch?.(() => {}); } catch (e) {} });
  return sound;  // voice-input's: hold(), hush() and lang()
}

// The voice: `say(text)` speaks with the chosen voice (the Voice picker in Talk's card): the browser's or, for `say:Silero <name>`, one the program renders
// (the `speak` call) and one Audio element plays. What the other plugin needs, the mic's language and hold, comes back from Talk's default function.
export function speaker(coteam) {
  const { h, el, guard } = coteam, synth = window.speechSynthesis;
  if (!synth) {  // nothing can be spoken here
    coteam.add("settings", el("p", "muted", "This browser can't speak, so Talk has no voice here."));
    return { busy: () => false, audible: () => false, hush() {}, hold() {}, lang: () => "", say: async () => false };
  }
  synth.getVoices();  // WebKit has no list until it was first asked: ask now, so the first sentence gets the chosen voice
  const player = new Audio();  // one for all
  // reading: the utterance being spoken, held until it ends (a cancelled one may never say so); holding: a microphone is recording, so nothing starts (hold()).
  // said: what say() was given and isn't over yet; making: the last of Silero's renders for it, so they are made one after another and ahead of their turn to play
  // waiting: what was ready to sound while a mic records, to go on at hold(false); cut: ends the wait for the sound that is playing
  let said = [], making = Promise.resolve(), waiting = [], cut = null;
  const release = () => waiting.splice(0).forEach(f => f());
  let reading = null, blocked = false, holding = false, dead = false, sayVoices = [], voiceAsk = 0;
  const busy = () => !!reading || said.length > 0;  // something is spoken or waits
  const voice = () => saved(VOICE) || "", lang = () => saved(LANG) || "";

  // (a stalled or paused sound fires no event at pause(), so its wait is ended here)
  function silence() { if (reading) { reading = null; synth.cancel(); player.pause(); cut?.(false); release(); } }
  // Stops what is being spoken and everything say() was given. Also where the browser may go on talking (a reload).
  function hush() {
    silence(); making = Promise.resolve();
    for (const it of said.splice(0)) { it.done(false); it.sound?.then(url => url && URL.revokeObjectURL(url)); }
  }
  // The one being spoken ends (or fails), the mic stops: speak the next, unless a mic is recording (it would be heard).
  function pump() {
    if (reading || holding || dead) return;
    const it = said[0];
    if (!it) return;
    const text = it.text, u = new SpeechSynthesisUtterance(text), want = it.voice;
    const over = heard => {
      if (reading !== u) return;
      reading = null;
      said.shift(); it.done(heard);
      pump();
    };
    u.onend = () => over(true); u.onerror = () => over(false);
    const silero = want.startsWith("say:") && want.slice(4);
    const speak = () => {
      if (reading !== u) return;  // hushed while waiting for the list
      if (holding) return void waiting.push(speak);  // a mic began to record meanwhile
      const v = synth.getVoices().find(v => v.voiceURI === want);  // none, or one that is gone: the system's, in the chosen language
      if (v) u.voice = v; else if (lang()) u.lang = lang();
      synth.speak(u);
      // a browser that never says end or error: not speaking and nothing pending a few seconds on means it is over. One that goes on saying
      // it speaks is cut after far longer than a slow voice needs for the text. Neither counts as heard: it may have stopped midway.
      const t0 = Date.now(), most = 20000 + 200 * text.length, iv = setInterval(() => {
        if (reading !== u) clearInterval(iv);
        else if (Date.now() - t0 > most) { clearInterval(iv); u.onend = u.onerror = null; synth.cancel(); over(false); }
        else if (Date.now() - t0 > 5000 && !synth.speaking && !synth.pending) { clearInterval(iv); over(false); }
      }, 1000);
    };
    reading = u;
    if (silero) playSilero(u, it.sound || render(u.text, silero), speak, over);
    else if (!want || synth.getVoices().length) speak();
    else new Promise(ok => { synth.addEventListener("voiceschanged", ok, { once: true }); setTimeout(ok, 1000); }).then(speak);  // the list isn't in yet
  }
  // Silero's sound for `text` as a blob URL, undefined where the program can't. The call gives up after 80 s (and waits 10 s at most before).
  async function render(text, name) {
    const ctl = new AbortController(), cut = setTimeout(() => ctl.abort(), SPEAK_WAIT);
    try { return URL.createObjectURL(await coteam.call("speak", { voice: name, text }, ctl.signal)); } catch (e) {} finally { clearTimeout(cut); }
  }
  // Silero's voice: rendered, then played; fallback (the browser's own voice) when it can't render, over when it has played.
  async function playSilero(u, sound, fallback, over) {
    const url = await sound;
    while (reading === u && holding) await new Promise(ok => waiting.push(ok));  // a mic records: the made sound waits
    if (reading === u) {
      if (!url) fallback();  // the program can't: the browser's own voice, whose end is over
      else {
        const heard = await new Promise(done => {  // true: played to its end
          let was = -1;
          const end = v => { clearInterval(watch); if (cut === end) cut = null; done(v); };
          const watch = setInterval(() => { if (player.currentTime !== was) was = player.currentTime; else { player.pause(); end(false); } }, STALL);
          cut = end;
          // one element for all: a pause of an earlier, stopped sound may arrive late, so only its own end, really paused or ended, counts
          player.onended = player.onpause = () => { if (player.src === url && (player.paused || player.ended)) end(player.ended); };
          player.onerror = () => { if (player.src === url && player.error) end(false); };  // a decode error leaves it neither paused nor ended
          player.src = url;
          player.play().catch(e => {
            // no click on the page yet, most likely: say so once
            if (reading === u && !blocked) { blocked = true; guard(async () => { throw new Error(`Can't play the spoken answer: ${e.message}`); })(); }
            end(false);
          });
        });
        over(heard);
      }
    }
    if (url) URL.revokeObjectURL(url);
  }
  // Speak this now with the chosen voice. Resolves once its sound has ended (true), or it was stopped (hush, a pause) or couldn't be played (false).
  // Several play in the order given.
  function say(text) {
    if (dead) return Promise.resolve(false);
    return new Promise(done => {
      const it = { text, done, voice: voice() };
      said.push(it);
      if (it.voice.startsWith("say:")) it.sound = making = making.then(() => said.includes(it) ? render(text, it.voice.slice(4)) : undefined);
      pump();
    });
  }

  // The Voice picker in this plugin's card: System default, Silero's voices (`say:<name>`), the browser's. Its language goes along, for the mic.
  const keep = (want, v) => { save(VOICE, want); save(LANG, v ? tag(v.lang) : ""); };
  const picker = h("select", { id: "set-voice", onchange: e => {
    const want = e.target.value;
    keep(want, want.startsWith("say:") ? sayVoices.find(v => `say:${v.name}` === want) : synth.getVoices().find(v => v.voiceURI === want));
  } });
  function fill() {  // the browser may bring its list late
    const want = voice(), option = (value, v) => h("option", { value, selected: value === want }, `${v.name} (${v.lang})`);
    const own = synth.getVoices().map(v => option(v.voiceURI, v));
    const unlisted = want.startsWith("say:") && !sayVoices.some(v => `say:${v.name}` === want);  // saved, but Silero isn't set up yet: kept, shown as such
    picker.replaceChildren(h("option", { value: "" }, "System default"), ...unlisted ? [h("option", { value: want, selected: true }, `${want.slice(4)} (not set up)`)] : [], ...!sayVoices.length ? own : [
      h("optgroup", { label: "Silero voices" }, sayVoices.map(v => option(`say:${v.name}`, v))), h("optgroup", { label: "Browser voices" }, own)]);
  }
  // The program's voices ([] while Silero isn't set up); the newest answer wins. A saved Silero voice is dropped, as by picking System default,
  // only when the program lists voices and not that one: while it isn't set up the choice stays (speaking uses the browser's voice meanwhile).
  // shortcut: asked at start and when this plugin's settings are saved, not when its card opens: a change of the files by hand shows after a reload
  async function loadVoices() {
    const n = ++voiceAsk;
    try {
      const v = await coteam.call("voices", {});
      if (n !== voiceAsk || dead || !Array.isArray(v)) return;
      sayVoices = v;
      if (v.length && voice().startsWith("say:") && !v.some(x => `say:${x.name}` === voice())) keep("");
      fill();
    } catch (e) {}  // not set up, or the call failed: the browser's voices
  }
  coteam.add("settings", h("label", { class: "talk-voice" }, "Voice", el("small", "", "What Talk speaks with. Silero voices are listed once its python and model above are found."), picker));
  fill(); synth.onvoiceschanged = fill;
  loadVoices();

  addEventListener("pagehide", hush);  // some browsers go on talking through a reload
  coteam.on("settings", loadVoices);
  coteam.on("off", () => {  // turned off: silence at once
    dead = true;
    hush();
    removeEventListener("pagehide", hush);
    synth.onvoiceschanged = null;
  });
  return {
    busy,
    audible: () => !!reading && (synth.speaking || !player.paused),  // a sound is coming out, so a mic beside it would hear it
    hush,  // the one being spoken, and all say() was given
    say,
    hold(v) { holding = !!v; if (!v) { release(); pump(); } },  // true while a mic records: nothing starts then
    lang,  // the picked voice's language: voice-input's default for the mic
  };
}
