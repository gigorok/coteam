// Talk (README.md here), the page part: a button in the status bar opens a panel and a loop. Listen (voice-input's record()), `say` to the
// program, speak what `next` gives (spoken-summaries' say()), listen again. Nothing of it is kept: closing drops it.
// Only the `coteam` object is used; the other two plugins are reached through coteam.get(), each time anew.
// shortcut: a page reloaded or closed doesn't send `close`: the program ends that Talk at the next `open`.
const KEY = "coteam.talkpause", PAUSE = 0.8, TRIES = 2, LINES = 30;
const CALL_WAIT = 60000;  // over every call's own limits (plugin.json: 45 s and 5 s of waiting): it ends only a call that went missing
const saved = () => { try { return localStorage.getItem(KEY); } catch (e) { return null; } };
const pauseS = () => { const v = Number(saved()); return v >= 0.3 && v <= 5 ? v : PAUSE; };
const sleep = ms => new Promise(r => setTimeout(r, ms));

export default function (coteam) {
  const { h, el } = coteam;
  let cur = null, ctx = null, watched = null;  // cur: the open Talk's state, null when the panel is shut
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

  // ---------- the panel ----------
  const state = h("span", { class: "talk-state", role: "status" }), note = h("p", { class: "talk-note", role: "status" });
  const log = h("div", { class: "talk-log", tabindex: "0", "aria-label": "This talk" });
  const card = h("div", { class: "talk-order", role: "group", "aria-label": "An order waiting for your yes", "aria-live": "polite", hidden: true });
  const main = h("button", { type: "button", onclick: () => { if (cur) { cur.reopens = 0; interrupt(cur); } } });
  const end = h("button", { type: "button", onclick: () => close(true) }, "End Talk");
  const panel = h("div", { id: "talk-panel", class: "talk-panel", role: "region", "aria-label": "Talk", hidden: true },
    h("div", { class: "talk-head" }, el("b", "", "Talk"), state, end), log, card, note,
    h("div", { class: "talk-foot" }, main, el("small", "talk-hint", "Escape stops the voice and listens. End Talk closes and forgets this talk.")));
  const button = h("button", { type: "button", class: "limawake", "aria-expanded": "false", "aria-controls": "talk-panel", title: "Talk with your teams",
    onclick: () => cur ? close(true) : start() }, h("span", { "aria-hidden": "true" }, "◉"), el("span", "", "Talk"));
  coteam.add("status", button); coteam.add("status", panel);
  const set = (node, text) => { if (node.textContent !== text) node.textContent = text; };  // a status line is read out when it changes
  const listening = s => !!s.rec && !s.taken;
  // something to cut short: the voice, an answer on its way, or the words being written
  const busy = s => !listening(s) && (s.sound > 0 || !s.paused && (s.answering || s.again || !!s.rec));
  function draw() {
    button.setAttribute("aria-expanded", String(!!cur)); panel.hidden = !cur;
    const s = cur;
    if (!s) return;
    set(state, listening(s) ? "Listening…" : s.sound || s.again && voice()?.busy() ? "Speaking…" : s.paused ? "Paused" : s.answering || s.rec ? "Thinking…" : "Listening…");
    main.hidden = listening(s);
    set(main, busy(s) ? "Stop and listen" : "Listen");
  }
  function line(kind, who, text) {
    log.append(h("p", { class: `talk-${kind}` }, who && el("b", "", `${who} `), text));
    while (log.children.length > LINES) log.firstChild.remove();
    log.scrollTop = log.scrollHeight;
  }

  // ---------- the loop ----------
  function start() {
    const s = cur = { ctl: new AbortController(), id: null, talk: null, rec: null, taken: false, answering: false, again: false, paused: "", chat: false,
      sound: 0, tries: 0, reopens: 0, turn: 0, told: 0, min: 0, max: 0, flying: new Set(), order: null, seen: false };
    try { ctx ||= new AudioContext(); ctx.resume()?.catch?.(() => {}); } catch (e) {}  // in the click: WebKit keeps one made elsewhere silent
    log.replaceChildren(); set(note, ""); setOrder(s, null);
    // again: listen once nothing is being read, Talk's own or a summary
    s.timer = setInterval(() => resume(s), 200);
    listen(s);  // still in the click: WebKit wants the first recording there
    follow(s);
    draw(); end.focus();
  }
  function close(focus) {
    const s = cur;
    if (!s) return;
    cur = null; clearInterval(s.timer); stopRec(s); if (s.sound) voice()?.hush(); s.ctl.abort(); if (s.talk) shut(s.talk);
    log.replaceChildren(); card.replaceChildren(); card.hidden = true; set(note, ""); draw();
    if (focus) button.focus();
  }
  const shut = talk => coteam.call("close", { talk }).catch(() => {});
  function resume(s) { if (live(s) && s.again && !s.rec && !s.sound && !voice()?.busy()) listen(s); }
  function stopRec(s) { const c = s.rec; s.rec = null; c?.abort(); }
  // the mic stays off until Listen is pressed (answers from leads are still told); the line says why
  function pause(s, why, link) {
    stopRec(s); s.paused = why; s.answering = s.again = false;
    note.replaceChildren(why, ...link ? [" ", h("a", { href: "#/plugins" }, "Open Plugins")] : []);
    draw();
  }
  const needs = (s, what) => pause(s, `Talk needs the ${what} plugin: switch it on on the Plugins page.`, true);
  function chatTook(s) { pause(s, "The chat is using the microphone. Press Listen to go on with Talk."); s.chat = true; }

  function openTalk(s) {
    const p = s.id = (async () => {
      for (let i = 0; ; i++) try { return (await call("open", {})).talk; } catch (e) {
        if (i >= 5 || !live(s) || !/isn't running yet|^busy:/.test(e.message)) throw e;  // just switched on: its program is starting
        await sleep(1000);
      }
    })();
    p.then(talk => { if (!live(s)) shut(talk); else if (s.id === p) s.talk = talk; },
      e => { if (live(s) && s.id === p) { s.id = null; pause(s, `Talk didn't start: ${e.message}`); } });
  }
  const inSight = () => !document.hidden && card.getClientRects().length > 0;
  function listen(s) {
    if (s.rec) return;
    const gone = missing();
    if (gone) return needs(s, gone);
    const mic = ears();
    if (mic !== watched) { watched = mic; mic.onUse?.(() => { if (cur) chatTook(cur); }); }  // never beside the chat's mic or Conversation
    Object.assign(s, { paused: "", chat: false, again: false, answering: false, taken: false }); set(note, "");
    if (!s.id) openTalk(s);
    // the order's id goes with a spoken yes only if, for this very order, the read-back was spoken to its end before, or its words are in sight
    // all the while it is recorded
    const o = s.order, read = o?.read, ctl = s.rec = new AbortController();
    s.seen = inSight();
    mic.record({ pause: pauseS(), signal: ctl.signal, onTaken: () => { if (s.rec === ctl) { s.taken = true; click(); draw(); } } }).then(
      text => { if (s.rec !== ctl) return; s.rec = null; s.tries = 0; send(s, text, o && s.order === o && (read || s.seen && inSight()) ? o.id : undefined); },
      e => { if (s.rec !== ctl) return; s.rec = null; unheard(s, e); });
    draw();
  }
  function unheard(s, e) {
    const gone = missing();
    if (gone) return needs(s, gone);
    if (e.name === "AbortError") return chatTook(s);  // not ours (that is checked above): another recording took the mic
    if (e.name !== "NothingHeard") return pause(s, e.message);
    if (++s.tries >= TRIES) return pause(s, "I didn't hear anything, so the mic is off. Answers from leads are still told. Press Listen to go on.");
    s.again = true; draw(); resume(s);
  }
  function click() {  // the phrase is taken
    try {
      const o = ctx.createOscillator(), g = ctx.createGain(), t = ctx.currentTime;
      o.frequency.value = 660; g.gain.setValueAtTime(0.05, t); g.gain.exponentialRampToValueAtTime(0.001, t + 0.08);
      o.connect(g); g.connect(ctx.destination); o.start(t); o.stop(t + 0.1);
    } catch (e) {}
  }
  function interrupt(s) { voice()?.hush(); stopRec(s); newTurn(s); listen(s); }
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
  async function send(s, text, order) {
    const to = s.order?.team_name || s.order?.team, c = coteam.chat();
    line("you", "You:", text); setOrder(s, null);
    const turn = s.turn + 1;
    try {
      const r = await ask(s, "say", { text, team: c.shown ? c.team : undefined, order });
      if (r && (r.sent !== undefined || to)) line("sys", "", r.sent ? `Order sent${to ? ` to the lead of ${to}` : ""}.` : "Order not sent: it was dropped.");
    } catch (e) {
      if (!live(s) || turn !== s.turn) return;
      if (to) line("sys", "", "The order's answer didn't come: look in the lead's chat.");
      if (!s.paused) pause(s, `That didn't reach Talk: ${e.message}`);
    }
    if (live(s)) draw();
  }
  async function decide(s, yes) {
    const o = s.order;
    if (!o || !live(s)) return;
    const to = o.team_name || o.team, turn = s.turn + 1;
    setOrder(s, null); stopRec(s); voice()?.hush(); s.paused = ""; set(note, "");
    try {
      const r = await ask(s, "order", { order: o.id, send: yes });
      if (r) line("sys", "", r.sent ? `Order sent to the lead of ${to}.` : `Order not sent to ${to}.`);
    } catch (e) {
      if (!live(s) || turn !== s.turn) return;
      line("err", "", e.message); s.answering = false; s.again = true;
    }
    if (live(s)) { draw(); resume(s); }
  }
  function setOrder(s, o) {
    const had = card.contains?.(document.activeElement);
    s.order = o; card.hidden = !o;
    card.replaceChildren(...o ? [h("p", null, "To the lead of ", el("b", "", o.team_name || o.team), ":"), el("blockquote", "talk-words", o.text),
      h("p", { class: "talk-heard" }, o.heard ? `Heard: ${o.heard}` : ""),
      h("div", { class: "talk-acts" }, h("button", { type: "button", class: "primary", onclick: () => decide(s, true) }, "Send"),
        h("button", { type: "button", onclick: () => decide(s, false) }, "Don't send"))] : []);
    if (had && !o) end.focus();
  }
  // The program has another Talk, or none: nothing of this one's answers or orders is left.
  function over(s, why) {
    stopRec(s); if (s.sound) voice()?.hush(); setOrder(s, null);
    Object.assign(s, { id: null, talk: null, min: 0, max: 0, answering: false });
    if (why !== "closed") return pause(s, "Talk was opened in another window. Press Listen to take it back.");
    if (++s.reopens > 3) return pause(s, "Talk's program keeps restarting. Press Listen to try again.");
    line("sys", "", "Talk's program started again: say that again.");
    openTalk(s);
    if (!s.paused) s.again = true;
    draw();
  }
  // `next`, one at a time, all the while the panel is open.
  async function follow(s) {
    let bad = 0;
    while (live(s)) {
      const id = s.id;
      try {
        const talk = await id;
        if (!talk || s.chat) { await sleep(300); continue; }
        const item = await call("next", { talk }, s.ctl.signal);
        // not over the chat's conversation, and not before its number says whether it is cut short
        while (live(s) && s.id === id && (s.chat || unnumbered(s, item))) await sleep(300);
        bad = 0;
        if (!live(s) || s.id !== id) continue;
        if (item.over) over(s, item.over); else take(s, item);
      } catch (e) {
        if (!live(s)) return;
        if (s.id === id && !/^busy:/.test(e.message) && ++bad === 3) pause(s, `Talk's program doesn't answer: ${e.message}`);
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
    const who = it.result ? `${it.team_name || it.team}:` : "Talk:";
    if (it.order) setOrder(s, it.order);
    if (it.say) { line(it.result ? "result" : "it", who, it.say); speak(s, it.say, it.order); }
    if (it.done !== undefined && s.order?.id === it.done) { setOrder(s, null); line("sys", "", "Order not sent: no answer in time."); }
    if (it.error) {
      line("err", who, it.error);
      if (!it.result) return pause(s, "Talk couldn't answer. Press Listen to try again.");
    }
    if (it.end && !it.result && s.answering) { s.answering = false; s.again = true; }
    draw(); resume(s);
  }
  function speak(s, text, order) {
    const v = voice();
    if (!v?.say) return needs(s, "Spoken summaries");
    s.sound++;
    v.say(text).catch(() => false).then(ok => { if (ok && order) order.read = true; s.sound--; if (live(s)) { draw(); resume(s); } });
  }

  // ---------- keys, the card's setting, what the page tells ----------
  const onKey = e => {  // Escape: stop the voice and listen; an open dialog or menu takes it first
    if (!cur || e.key !== "Escape" || !busy(cur) || e.defaultPrevented || e.isComposing || document.querySelector("dialog[open], [popover]:popover-open")) return;
    e.preventDefault(); interrupt(cur);
  };
  addEventListener("keydown", onKey);
  const onHidden = () => { if (cur && document.hidden) cur.seen = false; };
  const onLeave = () => { if (cur) pause(cur, "The page was left, so the mic is off. Press Listen to go on."); };
  document.addEventListener("visibilitychange", onHidden); addEventListener("pagehide", onLeave);
  coteam.add("settings", h("label", null, "Pause", el("small", "", "Seconds of quiet after which Talk takes what you said."),
    h("input", { type: "number", min: "0.3", max: "5", step: "0.1", value: String(pauseS()),
      onchange: e => { try { localStorage.setItem(KEY, e.target.value); } catch (x) {} e.target.value = String(pauseS()); } })));
  coteam.on("plugins", () => { const gone = missing(); if (cur && gone) needs(cur, gone); });
  coteam.on("off", () => { close(); removeEventListener("keydown", onKey); document.removeEventListener("visibilitychange", onHidden); removeEventListener("pagehide", onLeave); try { ctx?.close()?.catch?.(() => {}); } catch (e) {} });
}
