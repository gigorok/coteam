// Talk (README.md here), the page part: a button on the rail opens the assistant's window and a loop. Listen (voice-input's record()), `say` to the
// program, speak what `next` gives (spoken-summaries' say()). The mic stays open meanwhile: speech before its voice has begun goes on with what
// was said, speech while it speaks cuts it short. Nothing of it is kept: closing drops it.
// Only the `coteam` object is used; the other two plugins are reached through coteam.get(), each time anew.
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
const sleep = ms => new Promise(r => setTimeout(r, ms));
// The button's states: its word, and its disc's shape (a path, and its stroke where not 2), so colour is not what says it.
const BARS = "M4 10v4M8 7v10M12 4v16M16 7v10M20 10v4";
const FACES = {
  off: ["Talk", BARS], noassistant: ["Talk", BARS], listening: ["Listening", BARS],
  thinking: ["Thinking", "M6 12h.01M12 12h.01M18 12h.01", 3.4],
  looking: ["Looking", "M16 10.5a5.5 5.5 0 1 1-11 0a5.5 5.5 0 1 1 11 0M15 15l5 5"],
  speaking: ["Speaking", "M4 9.5v5h3.5L12 18V6L7.5 9.5zM15.5 9a4.5 4.5 0 0 1 0 6M18.2 6.3a8 8 0 0 1 0 11.4"],
  order: ["Yes or no?", "M8.5 9a3.5 3.5 0 1 1 5.2 3.1c-1.2.7-1.7 1.3-1.7 2.6M12 18.8h.01", 2.4],
  micoff: ["Mic off", "M4 10v4M8 9v6M12 12v8M16 14v3M20 10v4M4 4l16 16"],
  error: ["Stopped", "M12 5v8M12 18h.01", 2.6],
};
const PLACE = "coteam.talkplace";  // where the human left the window: [px from the right edge, px from the bottom]
const place = () => { try { const p = JSON.parse(saved(PLACE)); return p?.length === 2 && p.every(Number.isFinite) ? p : null; } catch (e) { return null; } };
const svg = (tag, attrs, ...kids) => { const e = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const k in attrs) e.setAttribute(k, attrs[k]); e.append(...kids); return e; };

export default function (coteam) {
  const { h, el } = coteam;
  let cur = null, ctx = null, watched = null;  // cur: the open Talk's state, null when Talk is off
  const ears = () => coteam.get("voice-input"), voice = () => coteam.get("spoken-summaries");
  const missing = () => !ears()?.record ? "Voice input" : !voice()?.say ? "Spoken summaries" : "";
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
  const card = h("div", { class: "talk-order", role: "group", "aria-label": "An order waiting for your yes", "aria-live": "polite", hidden: true });
  const main = h("button", { type: "button", onclick: () => { if (cur) { cur.reopens = 0; interrupt(cur); } } });
  const end = h("button", { type: "button", class: "danger", onclick: () => close(true) }, "End Talk");
  const less = h("button", { type: "button", class: "talk-min", "aria-label": "Minimise", title: "Minimise: Talk goes on", onclick: () => minimise() },
    svg("svg", { viewBox: "0 0 12 12", width: 12, height: 12, "aria-hidden": "true" }, svg("path", { d: "M2 9.5h8" })));
  const foot = h("div", { class: "talk-foot" }, main, end);
  const panel = h("div", { id: "talk-panel", class: "talk-panel", role: "region", "aria-label": "Assistant", hidden: true },
    h("div", { class: "talk-head", onpointerdown: e => grab(e) }, el("b", "", title), h("span", { class: "talk-now" }, state, looking), less), log, card, note, foot);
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
  const face = s => !s ? "off" : s.none ? "noassistant" : s.order ? "order" : s.rec?.spoken ? "listening" : s.sound && !s.said ? "speaking"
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
    panel.hidden = !s || s.mini && !s.order;  // minimised: only an order that waits for a yes shows, as its card
    if (!s) return;
    settle();
    if (s.rec && (s.sound || s.answering || s.parts.length)) s.rec.quiet = false;
    set(state, s.rec?.spoken ? "Listening…" : s.sound && !s.said ? s.rec && beside() ? "Speaking: speak to interrupt" : "Speaking…"
      : s.none ? "" : s.paused ? "Paused" : !s.talk ? "Starting…" : s.sound || s.answering || s.parts.length ? "Thinking…" : !s.rec && voice()?.busy() ? "Speaking…" : "Listening…");
    main.hidden = listening(s);
    foot.hidden = s.none;  // no assistant: nothing to listen with, and no chat of one to open
    less.setAttribute("aria-label", s.none ? "Close" : "Minimise"); less.setAttribute("title", s.none ? "Close" : "Minimise: Talk goes on");
    if (s.none) title.removeAttribute("href"); else title.setAttribute("href", CHAT);
    called(); clock(s);
    set(main, busy(s) ? "Stop and listen" : "Listen");
  }
  function minimise() {
    const had = panel.contains(document.activeElement) && !card.contains(document.activeElement);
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
      sound: 0, tries: 0, reopens: 0, turn: 0, told: 0, min: 0, max: 0, flying: new Set(), order: null, last: null };
    try { ctx ||= new AudioContext(); ctx.resume()?.catch?.(() => {}); } catch (e) {}  // in the click: WebKit keeps one made elsewhere silent
    log.replaceChildren(); set(note, ""); setOrder(s, null);
    s.timer = setInterval(() => { if (live(s)) { called(); clock(s); } resume(s); }, 200);
    listen(s);  // still in the click: WebKit wants the first recording there
    follow(s);
    draw(); less.focus();
  }
  function close(focus) {
    const s = cur;
    if (!s) return;
    cur = null; clearInterval(s.timer); stopRec(s); ears()?.release?.(); if (s.sound) voice()?.hush(); s.ctl.abort(); if (s.talk) shut(s.talk);
    log.replaceChildren(); card.replaceChildren(); card.hidden = true; set(note, ""); draw();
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
  // Speech given up unwritten: what comes after may be a fragment of it, so no spoken yes for the order on screen.
  const lose = (s, r) => { if (r?.spoken && s.order) s.order.lost = true; };
  // Every recording, and what was sent that may still be added to, is given up.
  function stopRec(s) {
    const all = [s.rec, ...s.parts];
    s.rec = null; s.parts = []; s.said = null;
    for (const r of all) { lose(s, r); r?.ctl.abort(); }
  }
  // the mic stays off until Listen is pressed (answers from leads are still told); the line says why
  // calm: nothing is wrong, the mic is just off (the button says so, and not that Talk stopped)
  function pause(s, why, link, calm) {
    stopRec(s); ears()?.release?.(); s.paused = why; s.broke = !calm; s.answering = false;
    note.replaceChildren(why, ...link ? [" ", h("a", { href: "#/plugins" }, "Open Plugins")] : []);
    draw();
  }
  const needs = (s, what) => pause(s, `Talk needs the ${what} plugin: switch it on on the Plugins page.`, true);
  function chatTook(s) { pause(s, "The chat is using the microphone. Press Listen to go on with Talk.", false, true); s.chat = true; }
  // never beside the chat's mic or Conversation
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
    Object.assign(s, { paused: "", chat: false, answering: false }); set(note, "");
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
    // spoken: speech has begun; order: the one a spoken yes may send; quiet: nothing of Talk's went on all along; text: its words, once written
    // a spoken yes sends an order only from a recording that began after its read-back was played to the end
    const r = s.rec = { ctl: new AbortController(), spoken: false, order: s.order?.read ? s.order : undefined, quiet: true, text: null };
    mic.record({ pause: pauseS(), signal: r.ctl.signal, keep: true,
      aside: () => s.sound > 0 && !s.parts.length,  // Talk's own voice isn't held until speech begins
      onset: () => voice()?.audible?.() ? OVER : undefined,
      prompt: lang => prompt(s.words, lang),
      onSpeech: quiet => { if (s.rec === r) spoke(s, r, quiet); },
      onLoud: loud => { r.loud = loud; if (!loud && r.old && s.rec === r) unhear(s); },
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
  function spoke(s, r, quiet) {
    const v = voice(), loud = !!v?.audible?.();
    if (!r.spoken) r.heard = heardAnswer(s);  // as it begins: an answer that ends while the words are written was not heard before them
    r.spoken = true;
    r.cut = !!(s.sound && s.order && !s.order.read);  // over a read-back that isn't out yet
    r.on ||= onScreen();  // what is open as they begin: they may click on while the words are written
    ask_words(s, r.on);
    // already going as the recording began: it may be the end of what was said over the read-back, never a yes
    // shortcut: the browser's recognition can't tell (no `quiet`) and hears only from when it started, so speech already going then counts
    // as new; refuse a spoken yes there if the end of something else ever sends an order
    if (quiet === false) r.order = undefined;
    if (loud && s.sound) s.said = null;
    if (s.said || s.parts.length) { if (loud) v.hush(); return draw(); }  // no voice for it yet: the same sentence goes on (flush() joins it)
    // interrupting: the rest of the answer is dropped; a card stays, its read-back not heard
    if (loud || s.sound || s.answering) { v?.hush(); newTurn(s); s.answering = false; }
    draw();
  }
  function heard(s, r, text) {
    if (r.ctl.signal.aborted) return;
    if (s.rec === r) s.rec = null;
    r.text = text; if (text) s.tries = 0; else lose(s, r);
    r.on ||= onScreen();
    if (!s.parts.includes(r)) s.parts.push(r);
    flush(s);
    // a sound with no words cut the read-back short: it is read once more, so that a yes can count
    const o = s.order;
    // read again from the start, it is asked anew: a yes after that is to it
    if (!text && r.cut && o && !o.read && !o.again && !s.paused && !s.answering && !s.parts.length) { o.again = true; o.lost = false; voice()?.hush(); speak(s, o.say, o); draw(); }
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
    // an order's id goes along only if it would for every part that had speech, those that came to no words too
    const said = s.said ? [s.said] : [], all = [...said, ...taken.filter(p => p.spoken || p.text)];
    const order = all.every(p => p.order === all[0].order) ? all[0].order : undefined;
    if (s.said) { voice()?.hush(); s.said.line.remove(); s.said = null; }
    send(s, [...said, ...got].map(p => p.text).join(" "), order === s.order && !order?.lost ? order?.id : undefined, all[0].on, all[0].heard);
  }
  function click() {  // the phrase is taken
    try {
      const o = ctx.createOscillator(), g = ctx.createGain(), t = ctx.currentTime;
      o.frequency.value = 660; g.gain.setValueAtTime(0.05, t); g.gain.exponentialRampToValueAtTime(0.001, t + 0.08);
      o.connect(g); g.connect(ctx.destination); o.start(t); o.stop(t + 0.1);
    } catch (e) {}
  }
  function interrupt(s) { stopRec(s); newTurn(s); listen(s); }
  // What was on its way for an earlier answer is dropped from now on.
  function newTurn(s) { s.min = s.max + 1; return ++s.turn; }
  // `say` or `order`: the reply's `a` is the new answer's. null: it isn't this Talk's any more.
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
  // The assistant's answer the person has heard to its end, or undefined: its own words (items with coteam's id for it, `answer`), every
  // sentence played to its end, the answer ended, and nothing said after it (s.last, see take()). Taken as speech begins; the program
  // passes the id on, and coteam's note says "heard to its end" only while that is still the assistant's latest answer, as its turn begins.
  const heardAnswer = s => { const l = s.last; return l && l.ended && l.n && !l.bad && l.ok === l.n ? l.id : undefined; };
  // on: the chat that was open as its first part began; answer: the answer heard to its end then
  async function send(s, text, order, on, answer) {
    const to = s.order && whom(s.order), read = s.order?.read ? s.order.id : undefined;
    const said = line("you", "You:", text); setOrder(s, null);
    s.said = order ? null : { text, order: undefined, line: said, on, heard: answer };  // a yes that may send an order is never added to
    const turn = s.turn + 1;
    try {
      const r = await ask(s, "say", { text, ...on, order, read, answer });
      if (r?.kept && s.said?.line === said) s.said = null;  // it was about the order: what comes next isn't more of it
      // no yes after all: what is added still goes with it, and until then nothing is posted for it
      else if (r?.asked && turn === s.turn) s.said ||= { text, order: undefined, line: said, on, heard: answer };
      if (r && (r.sent || to)) line("sys", "", r.sent ? `Order sent${to ? ` to ${to}` : ""}.` : r.kept ? "Not sent yet: Talk asks again. Say “yes” or “да” after it, or press Send."
        : "Order not sent: it was dropped.");
    } catch (e) {
      if (!live(s) || turn !== s.turn) return;
      if (to) line("sys", "", "The order's answer didn't come: look in the lead's chat.");
      if (!s.paused) pause(s, `That didn't reach Talk: ${e.message}`);
    }
    if (live(s)) { draw(); resume(s); }
  }
  async function decide(s, yes) {
    const o = s.order;
    if (!o || !live(s)) return;
    const turn = s.turn + 1;
    setOrder(s, null); stopRec(s); voice()?.hush(); s.paused = ""; set(note, "");
    try {
      const r = await ask(s, "order", { order: o.id, send: yes });
      if (r) line("sys", "", r.sent ? `Order sent to ${whom(o)}.` : `Order not sent to ${o.member ? whom(o) : (o.team_name || o.team) + inTopic(o)}.`);
    } catch (e) {
      if (!live(s) || turn !== s.turn) return;
      line("err", "", e.message); s.answering = false;
    }
    if (live(s)) { draw(); resume(s); }
  }
  // member: only for one who isn't the team's lead
  const inTopic = o => o.topic_name ? `, topic ${o.topic_name}` : "";
  const whom = o => (o.member ? `${o.member_name || o.member} in ${o.team_name || o.team}` : `the lead of ${o.team_name || o.team}`) + inTopic(o);
  function setOrder(s, o) {
    const had = card.contains?.(document.activeElement);
    s.order = o; card.hidden = !o;
    card.replaceChildren(...o ? [h("p", null, ...o.member ? ["To ", el("b", "", o.member_name || o.member), " in ", el("b", "", o.team_name || o.team)]
        : ["To the lead of ", el("b", "", o.team_name || o.team)],
        ...o.topic_name ? [", topic ", el("b", "", o.topic_name)] : [], ":"), el("blockquote", "talk-words", o.text),
      h("p", { class: "talk-heard" }, o.heard ? `Heard: ${o.heard}` : ""),
      h("div", { class: "talk-acts" }, h("button", { type: "button", class: "primary", onclick: () => decide(s, true) }, "Send"),
        h("button", { type: "button", onclick: () => decide(s, false) }, "Don't send"))] : []);
    if (had && !o) (s.mini ? button : less).focus();
  }
  // The program has another Talk, or none: nothing of this one's answers or orders is left.
  function over(s, why) {
    stopRec(s); ears()?.release?.(); if (s.sound) voice()?.hush(); setOrder(s, null);  // the mic isn't live while Talk reconnects
    Object.assign(s, { id: null, talk: null, looking: null, last: null, min: 0, max: 0, answering: false });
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
        // not over the chat's conversation, and not before its number says whether it is cut short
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
    const who = it.member_name ? `${it.member_name} in ${it.team_name || it.team}:`
      : !it.result || it.look || it.team === "assistant" ? `${coteam.assistant()}:` : `${it.team_name || it.team}:`;
    if (it.order) { it.order.say = it.say; setOrder(s, it.order); }
    // the assistant's own words, sentence by sentence (`answer`: the program gives it to no retelling, Talk's own line or another's answer);
    // anything else said after them means they weren't the last thing heard
    if (it.say) s.last = !it.answer ? null : s.last?.id === it.answer ? s.last : { id: it.answer, n: 0, ok: 0, bad: 0, ended: false };
    if (it.say && it.answer) s.last.n++;
    if (it.end && it.answer && s.last?.id === it.answer) s.last.ended = true;
    if (it.say) { line(it.result ? "result" : "it", who, it.say); speak(s, it.say, it.order, it.result, it.answer && s.last); }
    if (it.done !== undefined && s.order?.id === it.done) { setOrder(s, null); line("sys", "", "Order not sent: no answer in time."); }
    if (it.error) {
      line("err", who, it.error);
      if (!it.result) return pause(s, "Talk couldn't answer. Press Listen to try again.");
    }
    if (it.end && !it.result && s.answering) { s.answering = false; if (!s.sound) s.said = null; }  // an answer with nothing to say
    draw(); resume(s);
  }
  function speak(s, text, order, result, last) {
    const v = voice();
    if (!v?.say) return needs(s, "Spoken summaries");
    const said = s.said;
    s.sound++;
    if (!beside()) unhear(s);  // it would hold the reading
    v.say(text).catch(() => false).then(ok => {
      if (last) last[ok ? "ok" : "bad"]++;
      // what hears from before the end may hold the voice: a new one begins, though not in the middle of a sound, which it would cut
      if (ok && order) { order.read = true; if (s.rec) s.rec.old = true; if (!s.rec?.loud) unhear(s); }
      s.sound--;
      // the answer has had its voice, or can't have one (unless the person holds it back by going on)
      if (!result && s.said === said && !s.parts.length && !s.rec?.spoken) s.said = null;
      if (live(s)) { draw(); resume(s); }
    });
  }

  // ---------- keys, the card's setting, what the page tells ----------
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
  draw();  // the button as it is before any Talk
  coteam.on("plugins", () => { const gone = missing(); if (cur && gone) needs(cur, gone); });
  coteam.on("off", () => { close(); removeEventListener("keydown", onKey); removeEventListener("pagehide", onLeave); try { ctx?.close()?.catch?.(() => {}); } catch (e) {} });
}
