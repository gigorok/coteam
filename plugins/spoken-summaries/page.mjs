// Spoken summaries (README.md here). The page side: one switch (Read aloud, in the status bar, localStorage coteam.voiceon, off at first). While it is
// on, every message sent from this page asks for a spoken summary (the `send` handler's fields), and every team's summaries come from one feed
// (coteam.feed), read here one after another wherever the human is. What is read is the browser's voice (coteam.voice) or, for `say:Silero <name>`,
// one the plugin's program renders (the `speak` call) and one Audio element plays. The feed is followed from the moment this window starts
// reading, nothing older.
// shortcut: an answer that came before the very first read of the cursor (a turn ending within that one request) isn't heard.
// shortcut: two windows with the switch on read one at a time (a Web Lock: the other waits and takes over from "now" when it ends; start(true) steals it).
// A window that loses the lock stops at once (what it was reading and what waited is dropped, a read in flight is ignored).
// Only the `coteam` object is used; what voice-input needs comes back from the default function (coteam.get("spoken-summaries")).
const SWITCH = "coteam.voiceon", VOICE = "coteam.voice", LANG = "coteam.voicelang", SPEAK_WAIT = 80000, FEED_WAIT = 12000;
// shortcut: browser voices don't give their gender, so they send none; Silero's names are kept by hand, as the program's list is
const GENDER = { "say:Silero xenia": "f", "say:Silero baya": "f", "say:Silero kseniya": "f", "say:Silero aidar": "m" };
const saved = k => { try { return localStorage.getItem(k) || ""; } catch (e) { return ""; } };
const save = (k, v) => { try { localStorage.setItem(k, v); } catch (e) {} };
const tag = lang => lang.replaceAll("_", "-");  // the program writes ru_RU

export default function (coteam) {
  const { h, el, guard, poll } = coteam, synth = window.speechSynthesis, bar = h("span", { class: "limvoice" });
  if (!synth) {  // nothing can be read here: no switch, no ask
    coteam.add("settings", el("p", "muted", "This browser can't speak, so nothing can be read aloud here."));
    return { on: () => false, start() {}, busy: () => false, hush() {}, hold() {}, read: async () => false, lang: () => "", gender: () => "", onQuiet() {}, onStopped() {} };
  }
  synth.getVoices();  // WebKit has no list until it was first asked: ask now, so the first summary gets the chosen voice
  const player = new Audio();  // one for all
  // reading: the utterance being read, held until it ends (a cancelled one may never say so); held: this window reads the feed;
  // holding: a microphone is recording, so nothing is read (hold())
  let reading = null, queue = [], at = null, gen = 0, feeding = null, discard = false, held = false, asked = null, free = null;
  let blocked = false, holding = false, dead = false, sig = "", sayVoices = [], voiceAsk = 0;
  const quiet = [], stopped = [], tell = list => list.forEach(f => { try { f(); } catch (e) {} });
  const on = () => !dead && saved(SWITCH) === "1";
  const busy = () => !!reading || queue.length > 0;  // something is read or waits: Stop voice shows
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
  // Stops what is being read; the next waits for the mic (hold) or its turn. Also where the browser may go on talking (a reload).
  function hush() { if (reading) { reading = null; synth.cancel(); player.pause(); } draw(); }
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
  // New summaries into the queue, then read; resolves true when a read succeeded (here, in this generation), false when nothing was asked (off, no lock,
  // a read already on) or the generation changed. A failed read keeps the cursor: the next one asks again, and it rejects, unless the generation changed (nobody wants it).
  function tick() {
    if (!on() || !held || feeding) return;
    const me = feeding = {}, g = gen;
    return me.p = (async () => {
      let timer;
      try {
        // a read that never answers is given up (the race has settled: its late answer is nobody's), and the next tick asks again from the same cursor
        const d = await Promise.race([coteam.feed(at), new Promise((_, no) => { timer = setTimeout(() => no(new Error("The spoken answers didn't come.")), FEED_WAIT); })]);
        if (g !== gen) return false;  // switched off, or on again, meanwhile
        at = d.next;
        if (discard) discard = false; else queue.push(...d.items || []);  // Stop voice since the last good read: the cursor moves on, what it brought isn't read
        pump(); quietNow();
        return true;
      } catch (e) {
        if (g !== gen) return false;  // an error that comes after Off (or a change of window or switch) is nobody's
        throw e;
      } finally { clearTimeout(timer); if (feeding === me) feeding = null; }
    })();
  }
  const tickP = poll(tick);
  // A read that began after this call, with what it brought on its way to being read (voice-input waits for it after its turn ended): true if it succeeded,
  // false in every other case (failed or timed out, which shows as a poll's error does; nothing asked: off, no lock; the generation changed). Never rejects.
  async function read() {
    try { while (feeding) await feeding.p.catch(() => {}); return (await tick()) === true; }
    catch (e) { guard(async () => { throw e; })(); return false; }
  }
  // The one being read ends (or fails), the mic stops, a summary comes: read the next, unless a mic is recording (it would be heard).
  function pump() {
    if (reading || holding || !on() || !held || !queue.length) return;
    const it = queue.shift(), c = coteam.chat();
    // who speaks comes first, unless that member's chat is the one open and in view
    const here = c.shown && c.team === it.team && c.member === it.member;
    const u = new SpeechSynthesisUtterance(`${here ? "" : `${it.team_name || it.team}, ${it.display || it.member}. `}${it.text}`);
    const want = voice();
    const over = () => { if (reading !== u) return; reading = null; draw(); pump(); quietNow(); };
    u.onend = u.onerror = over;
    const silero = want.startsWith("say:") && want.slice(4);
    const speak = () => {
      if (reading !== u) return;  // hushed while waiting for the list
      const v = synth.getVoices().find(v => v.voiceURI === want);  // none, or one that is gone: the system's, in the chosen language (the summary was asked in it)
      if (v) u.voice = v; else if (lang()) u.lang = lang();
      synth.speak(u);
      // a browser that never says end or error: not speaking and nothing pending a few seconds on means it is over
      const t0 = Date.now(), iv = setInterval(() => {
        if (reading !== u) clearInterval(iv);
        else if (Date.now() - t0 > 5000 && !synth.speaking && !synth.pending) { clearInterval(iv); over(); }
      }, 1000);
    };
    reading = u; draw();
    if (silero) playSilero(u, silero, speak, over);
    else if (!want || synth.getVoices().length) speak();
    else new Promise(ok => { synth.addEventListener("voiceschanged", ok, { once: true }); setTimeout(ok, 1000); }).then(speak);  // the list isn't in yet
  }
  // Silero's voice: rendered, then played; fallback (the browser's own voice) when it can't render, over when it has played.
  async function playSilero(u, name, fallback, over) {
    let url;
    const ctl = new AbortController(), cut = setTimeout(() => ctl.abort(), SPEAK_WAIT);  // the call gives up after 60 s (and waits 10 s at most before): then the browser's voice
    try { url = URL.createObjectURL(await coteam.call("speak", { voice: name, text: u.text }, ctl.signal)); } catch (e) {}
    clearTimeout(cut);
    if (reading === u) {
      if (!url) fallback();  // the program can't: the browser's own voice, whose end is over
      else {
        await new Promise(done => {
          // one element for all: a pause of an earlier, stopped sound may arrive late, so only its own end, really paused or ended, counts
          player.onended = player.onpause = () => { if (player.src === url && (player.paused || player.ended)) done(); };
          player.onerror = () => { if (player.src === url && player.error) done(); };  // a decode error leaves it neither paused nor ended
          player.src = url;
          player.play().catch(e => {
            // no click on the page yet, most likely: say so once
            if (reading === u && !blocked) { blocked = true; guard(async () => { throw new Error(`Can't play the spoken answer: ${e.message}`); })(); }
            done();
          });
        });
        over();
      }
    }
    if (url) URL.revokeObjectURL(url);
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
    hush,  // this one only: what waits goes on after hold(false), or at once without a hold
    hold(v) { holding = !!v; if (!v) pump(); },  // true while a mic records: nothing starts then
    read,  // true: a feed read that began after this call succeeded in this window (what it brought is queued); false: any other case
    lang, gender,
    onQuiet: fn => { quiet.push(fn); },  // nothing is read or waits (after an item, or a feed read)
    onStopped: fn => { stopped.push(fn); },  // Stop voice, Read aloud turned off, another window took over, or this plugin turned off
  };
}
