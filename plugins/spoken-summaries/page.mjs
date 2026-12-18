// Spoken summaries (README.md here). The page side: one switch (Read aloud, in the status bar, localStorage coteam.voiceon, off at first). While it is
// on, every message sent from this page asks for a spoken summary (the `send` handler's fields), and every team's summaries come from one feed
// (coteam.feed), read here one after another wherever the human is. What is read is the browser's voice (coteam.voice) or, for `say:Silero <name>`,
// one the plugin's program renders (the `speak` call) and one Audio element plays. The feed is followed from the moment this window starts
// reading, nothing older.
// shortcut: an answer that came before the very first read of the cursor (a turn ending within that one request) isn't heard.
// shortcut: two windows with the switch on read one at a time (a Web Lock: the other waits and takes over from "now" when it ends; start(true) steals it).
// A window that loses the lock stops at once (what it was reading and what waited is dropped, a read in flight is ignored).
// Only the `coteam` object is used; what other plugins need comes back from the default function (coteam.get("spoken-summaries")).
// Before you change this, read docs/dev/plugins.md.
const SWITCH = "coteam.voiceon", VOICE = "coteam.voice", LANG = "coteam.voicelang", SPEAK_WAIT = 100000, FEED_WAIT = 12000, STALL = 5000;  // STALL: a sound that is no further after this long is given up
// shortcut: browser voices don't give their gender, so they send none; Silero's names are kept by hand, as the program's list is
const GENDER = { "say:Silero xenia": "f", "say:Silero baya": "f", "say:Silero kseniya": "f", "say:Silero aidar": "m" };
const saved = k => { try { return localStorage.getItem(k) || ""; } catch (e) { return ""; } };
const save = (k, v) => { try { localStorage.setItem(k, v); } catch (e) {} };
const tag = lang => lang.replaceAll("_", "-");  // the program writes ru_RU

export default function (coteam) {
  const { h, el, guard, poll } = coteam, synth = window.speechSynthesis, bar = h("span", { class: "limvoice" });
  if (!synth) {  // nothing can be read here: no switch, no ask
    coteam.add("settings", el("p", "muted", "This browser can't speak, so nothing can be read aloud here."));
    return { on: () => false, start() {}, busy: () => false, audible: () => false, hush() {}, hold() {}, read: async () => false, lang: () => "", gender: () => "", onQuiet() {}, onStopped() {}, say: async () => false };
  }
  synth.getVoices();  // WebKit has no list until it was first asked: ask now, so the first summary gets the chosen voice
  const player = new Audio();  // one for all
  // reading: the utterance being read, held until it ends (a cancelled one may never say so), and `current` its item; held: this window reads the feed;
  // holding: a microphone is recording, so nothing is read (hold()). said: what say() was given and isn't over yet, ahead of the feed's queue;
  // making: the last of Silero's renders for it, so they are made one after another and ahead of their turn to play
  // waiting: what was ready to sound while a mic records, to go on at hold(false); cut: ends the wait for the sound that is playing
  let current = null, said = [], making = Promise.resolve(), waiting = [], cut = null;
  const release = () => waiting.splice(0).forEach(f => f());
  let reading = null, queue = [], at = null, gen = 0, feeding = null, discard = false, held = false, asked = null, free = null;
  let blocked = false, holding = false, dead = false, sig = "", sayVoices = [], voiceAsk = 0;
  const quiet = [], stopped = [], tell = list => list.forEach(f => { try { f(); } catch (e) {} });
  const on = () => !dead && saved(SWITCH) === "1";
  const busy = () => !!reading || queue.length > 0 || said.length > 0;  // something is read or waits: Stop voice shows
  const voice = () => saved(VOICE), lang = () => saved(LANG), gender = () => GENDER[voice()] || "";
  const quietNow = () => { if (!busy()) tell(quiet); };

  function draw() {
    const now = JSON.stringify([on(), busy()]);
    if (now === sig) return;  // same picture: keep the buttons (and the focus in them)
    sig = now;
    const foc = bar.contains(document.activeElement) && document.activeElement.dataset.voice, isOn = on();
    bar.replaceChildren(...[
      busy() && h("button", { type: "button", class: "limawake", "data-voice": "hush", title: "Stop reading aloud and drop what waits",
        onclick: () => { stopVoice(); tell(stopped); } }, "Stop voice"),
      h("button", { type: "button", class: `limawake${isOn ? " active" : " muted"}`, "data-voice": "switch", "aria-pressed": String(isOn),
        title: `Read each answer's summary aloud, wherever you are: ${isOn ? "on" : "off"}`, onclick: () => setOn(!on()) },
        h("span", { "aria-hidden": "true" }, "♪"), el("span", "", `Read aloud: ${isOn ? "On" : "Off"}`))].filter(Boolean));  // replaceChildren would draw a false as text
    if (foc) (bar.querySelector(`[data-voice="${foc}"]`) || bar.querySelector('[data-voice="switch"]'))?.focus();
  }
  // (a stalled or paused sound fires no event at pause(), so its wait is ended here)
  function silence() { if (reading) { reading = null; synth.cancel(); player.pause(); cut?.(false); release(); } }
  // Stops what is being read and everything say() was given; the feed's next waits for the mic (hold) or its turn. Also where the browser may go on talking (a reload).
  function hush() {
    silence(); making = Promise.resolve();
    for (const it of said.splice(0)) { it.done(false); it.sound?.then(url => url && URL.revokeObjectURL(url)); }
    draw();
  }
  // Stop voice: this one and everything that waits, and what a read in flight brings. That is `discard`: kept until a read succeeds and moves
  // the cursor, so a read that times out and is asked again from the old cursor doesn't bring it back (a summary that came between the click and that read is dropped too).
  function stopVoice() { if (feeding) discard = true; queue = []; hush(); }
  function setOn(v) { save(SWITCH, v ? "1" : "0"); sync(); }
  function sync() {  // the switch changed, here or in another window; also the page's start
    gen++; at = null; discard = false;
    if (on()) { lock(); tickP(); }  // read the feed's end now: a send soon after must find it read
    else { asked?.abort(); asked = null; free?.(); free = null; held = false; stopVoice(); tell(stopped); }
    draw();
  }
  // steal: a conversation starts here, so this window reads, and the one that did goes back to waiting (it takes over again from "now")
  function lock(steal) {
    if (held || asked && !steal) return;
    if (!navigator.locks) { held = true; return; }
    asked?.abort();
    const ctl = asked = new AbortController();
    navigator.locks.request("coteam-voice", steal ? { steal: true } : { signal: ctl.signal }, () => new Promise(done => {
      asked = null;
      if (!on()) return done();  // turned off while it waited
      held = true; at = null; discard = false; free = done;
      tickP();
    })).catch(() => {
      if (ctl.signal.aborted) return;  // a newer request took its place
      held = false; free = null; asked = null;  // another window stole it: this one stops at once
      gen++; stopVoice(); tell(stopped);
      if (on()) lock();
    });
  }
  // New summaries into the queue, then read. The poll shows a failure and clears it at the next good read; a failed read keeps the cursor, so the next one asks
  // again. Nothing is asked when off, with no lock or while a read is on. `me.ok` says this read succeeded here (not after a change of window or switch).
  function tick() {
    if (!on() || !held || feeding) return;
    const me = feeding = {}, g = gen;
    return me.p = (async () => {
      let timer;
      try {
        // a read that never answers is given up (the race has settled: its late answer is nobody's), and the next tick asks again from the same cursor
        const d = await Promise.race([coteam.feed(at), new Promise((_, no) => { timer = setTimeout(() => no(new Error("The spoken answers didn't come.")), FEED_WAIT); })]);
        if (g !== gen) return;  // switched off, or on again, meanwhile
        at = d.next;
        if (discard) discard = false; else queue.push(...d.items || []);  // Stop voice since the last good read: the cursor moves on, what it brought isn't read
        pump(); quietNow();
        me.ok = true;
      } catch (e) {
        if (g !== gen) return;  // an error that comes after Off (or a change of window or switch) is nobody's
        throw e;
      } finally { clearTimeout(timer); if (feeding === me) feeding = null; }
    })();
  }
  const tickP = poll(tick);
  // A read that began after this call, with what it brought on its way to being read (voice-input waits for it after its turn ended): true if it succeeded,
  // false in every other case (failed or timed out, which shows as a poll's error does and clears at the next good read; nothing asked: off, no lock; the
  // generation changed). Never rejects: poll() catches.
  async function read() {
    while (feeding) await feeding.p.catch(() => {});
    const p = tickP(), me = feeding;
    await p; return !!me?.ok;
  }
  // The one being read ends (or fails), the mic stops, something comes: read the next, unless a mic is recording (it would be heard).
  // What say() was given goes first, with the switch on or off; the feed's summaries only with it on, in the window that reads.
  function pump() {
    if (reading || holding || dead) return;
    const it = said[0] || (on() && held ? queue.shift() : undefined);
    if (!it) return;
    let text = it.text;
    if (!it.done) {  // a summary: who speaks comes first, unless that member's chat is the one open and in view
      const c = coteam.chat(), here = c.shown && c.team === it.team && c.member === it.member;
      const asst = it.team === "assistant" && it.member === "lead";  // the personal assistant: its name only, not "Assistant, lead."
      // the page's name for it, which is "Assistant" too where the overview has no row for it (a failed request): then the item's own, unless that is only the id
      const name = () => coteam.assistant() !== "Assistant" ? coteam.assistant() : it.team_name && it.team_name !== it.team ? it.team_name : "Assistant";
      text = `${here ? "" : asst ? `${name()}. ` : `${it.team_name || it.team}, ${it.display || it.member}. `}${text}`;
    }
    const u = new SpeechSynthesisUtterance(text), want = it.voice ?? voice();
    const over = heard => {
      if (reading !== u) return;
      reading = null;
      if (it.done) { said.shift(); it.done(heard); }
      draw(); pump(); quietNow();
    };
    u.onend = () => over(true); u.onerror = () => over(false);
    const silero = want.startsWith("say:") && want.slice(4);
    const speak = () => {
      if (reading !== u) return;  // hushed while waiting for the list
      if (holding) return void waiting.push(speak);  // a mic began to record meanwhile
      const v = synth.getVoices().find(v => v.voiceURI === want);  // none, or one that is gone: the system's, in the chosen language (the summary was asked in it)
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
    reading = u; current = it; draw();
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
  // Speak this now with the chosen voice. Resolves once its sound has ended (true), or it was stopped (hush, Stop voice, a pause) or couldn't be played (false).
  // Several play in the order given. A summary being read is cut, and read again after them.
  // shortcut: it doesn't take the windows' lock, so it can talk over a summary read in another window; take it if that is heard
  function say(text) {
    if (dead) return Promise.resolve(false);
    return new Promise(done => {
      const it = { text, done, voice: voice() };
      said.push(it);
      if (it.voice.startsWith("say:")) it.sound = making = making.then(() => said.includes(it) ? render(text, it.voice.slice(4)) : undefined);
      if (reading && !current.done) { queue.unshift(current); silence(); }
      draw(); pump();
    });
  }

  // The Voice picker in this plugin's card: System default, Silero's voices (`say:<name>`), the browser's. Its language goes along, for the summary and the mic.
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
  // only when the program lists voices and not that one: while it isn't set up the choice stays (reading uses the browser's voice meanwhile).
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
  coteam.add("settings", h("label", null, "Voice", el("small", "", "Read aloud in the bottom bar reads with it. Silero voices are listed once its python and model above are found."), picker));
  fill(); synth.onvoiceschanged = fill;
  loadVoices();

  const onStorage = e => { if (e.key === SWITCH) sync(); };  // another window
  addEventListener("storage", onStorage);
  addEventListener("pagehide", hush);  // some browsers go on talking through a reload
  coteam.add("status", bar);
  coteam.on("send", () => on() ? { lang: lang(), gender: gender() } : undefined);  // "" is dropped by the server, the plugin still counts as asked (an empty object wouldn't be sent)
  coteam.on("tick", tickP);
  coteam.on("settings", loadVoices);
  coteam.on("off", () => {  // turned off: silence at once
    dead = true; gen++;
    asked?.abort(); asked = null; free?.(); free = null; held = false;
    stopVoice(); tell(stopped);
    removeEventListener("storage", onStorage); removeEventListener("pagehide", hush);
    synth.onvoiceschanged = null;
  });
  if (on()) sync(); else draw();
  return {
    on,
    start() { if (!on()) setOn(true); lock(true); },  // turn it on and read in this window, which takes it from another one
    busy,
    audible: () => !!reading && (synth.speaking || !player.paused),  // a sound is coming out, so a mic beside it would hear it
    hush,  // the one being read, and all say() was given: the summaries that wait go on after hold(false), or at once without a hold
    say,
    hold(v) { holding = !!v; if (!v) { release(); pump(); } },  // true while a mic records: nothing starts then
    read,  // true: a feed read that began after this call succeeded in this window (what it brought is queued); false: any other case
    lang, gender,
    onQuiet: fn => { quiet.push(fn); },  // nothing is read or waits (after an item, or a feed read)
    onStopped: fn => { stopped.push(fn); },  // Stop voice, Read aloud turned off, another window took over, or this plugin turned off
  };
}
