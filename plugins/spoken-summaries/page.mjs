// Spoken summaries (README.md here): the voice Talk speaks with. `say(text)` speaks with the chosen voice (the Voice picker in this plugin's card): the browser's or,
// for `say:Silero <name>`, one the plugin's program renders (the `speak` call) and one Audio element plays. Nothing else: no switch, no feed, no summaries.
// Only the `coteam` object is used; what other plugins need comes back from the default function (coteam.get("spoken-summaries")).
// Before you change this, read docs/dev/plugins.md.
const VOICE = "coteam.voice", LANG = "coteam.voicelang", SPEAK_WAIT = 100000, STALL = 5000;  // STALL: a sound that is no further after this long is given up
const saved = k => { try { return localStorage.getItem(k) || ""; } catch (e) { return ""; } };
const save = (k, v) => { try { localStorage.setItem(k, v); } catch (e) {} };
const tag = lang => lang.replaceAll("_", "-");  // the program writes ru_RU

export default function (coteam) {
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
  const voice = () => saved(VOICE), lang = () => saved(LANG);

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
  coteam.add("settings", h("label", null, "Voice", el("small", "", "What Talk speaks with. Silero voices are listed once its python and model above are found."), picker));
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
