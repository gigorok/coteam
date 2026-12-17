// Voice input (README.md here): a mic button in the message box, and, where Spoken summaries is on too, a Conversation button.
// What is heard goes into the box after what was typed and is sent once the speaker stops. The browser hears, unless Whisper is set up in this
// plugin's settings: then this page records and the plugin's program (the `transcribe` call) writes the text.
// Other plugins get `record({pause, signal, onTaken, prompt, ...})`, `release()`, `wake()`, `beside()` and `onUse(fn)` from the default function
// (coteam.get("voice-input")): the same ears, nothing written or sent; onUse tells them when the chat's own mic or Conversation button starts.
// Only the `coteam` object is used. Spoken summaries is reached through coteam.get("spoken-summaries"), each time anew and never while starting:
// it may be off, not loaded yet, or broken, and then the mic works alone and a conversation ends.
// shortcut: a Whisper set up or turned off in another window is seen after a reload (the settings event comes from this window's own list).
// shortcut: a send that never reaches the server (no `sent` event) holds the mic for SEND_WAIT, then a conversation may go on.
// Before you change this, read docs/dev/plugins.md.
const LANG = "coteam.miclang", MIC_ERRORS = {
  "not-allowed": "The microphone isn't allowed: allow it for this page, or in System Settings > Privacy & Security.",
  "service-not-allowed": "Speech recognition isn't available: on a Mac, turn on Dictation or Siri and allow Speech Recognition in System Settings > Privacy & Security.",
  "no-speech": "Didn't hear anything.",
  network: "Speech recognition needs the network and couldn't reach it.",
};
// RMS above which it is speech; a pause that ends it; how long to wait for any; the longest recording; how often the words so far are asked for.
// shortcut: a fixed level and pauses; measure the room's noise, or make them settings, if speech is missed or a noisy room never goes quiet
const LOUD = 0.01, PAUSE = 1700, NOBODY = 8000, LONGEST = 60000, EVERY = 1800;  // a chunk comes each second: every second one
// One request that never answers is given up after ASK_WAIT (over the call's 60 s), or no later recording gets its turn.
const ASK_WAIT = 70000, SEND_WAIT = 30000, OTHER = "spoken-summaries";
// Another plugin's recording is given up after this long: an unanswered permission prompt, or a recognition that never says `end`, would hold what
// is read for ever. Counted again from when the microphone opens, so it leaves LONGEST whole; the transcription has its own limit (ASK_WAIT).
const HEAR_WAIT = 2 * LONGEST;
// record({keep}), the mic left open: cancel the page's own sound, not the person's; deaf at the start (another plugin's click as it takes a phrase);
// and of what was heard before speech began, only the last LEAD seconds go to Whisper (the first word whole, the quiet and any echo before it not).
const OPEN_MIC = { echoCancellation: true, noiseSuppression: true }, DEAF = 200, LEAD = 0.5;
// this many looks in a row at LOUD or under are quiet (one is a gap between words): onSpeech says whether the recording heard it first
const STILL = 2;
const saved = k => { try { return localStorage.getItem(k) || ""; } catch (e) { return ""; } };
const fault = (name, message) => Object.assign(new Error(message), { name });
const svg = (tag, attrs) => { const e = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const k in attrs) e.setAttribute(k, attrs[k]); return e; };
const stop = stream => stream?.getTracks().forEach(t => t.stop());
const icon = () => svg("svg", { width: 14, height: 14, viewBox: "0 0 14 14", fill: "none", stroke: "currentColor", "stroke-width": 1.5, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" });

export default function (coteam) {
  const { h, el, guard, poll } = coteam;
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  const note = h("span", { id: "micnote", role: "status" });
  const button = (id, label, title, ...shapes) => {
    const b = h("button", { type: "button", id, class: "round", "aria-label": label, title, "aria-pressed": "false", hidden: true }), i = icon();
    shapes.forEach(d => i.append(svg(d[0], d[1])));
    b.append(i);
    return b;
  };
  const micbtn = button("micbtn", "Speak", "Speak (sent when you stop)", ["rect", { x: 5, y: 1, width: 4, height: 7.5, rx: 2 }], ["path", { d: "M2.5 6.5a4.5 4.5 0 0 0 9 0M7 11v2M4.5 13h5" }]);
  const talkbtn = button("talkbtn", "Conversation", "Conversation: talk, hear the answer, talk again. Esc or silence ends it",
    ["path", { d: "M1.5 1.5h8v6H5L2.5 9.5v-2h-1z" }], ["path", { d: "M12.5 5v5.5h-1v2L9 10.5H6" }]);
  coteam.add("composer", note); coteam.add("composer", micbtn); coteam.add("composer", talkbtn);

  const uses = [], used = () => uses.forEach(f => { try { f(); } catch (e) {} });
  // {r, before, capturing, lent?, spoken?, off?}: the recognition or recording going on (r.abort() drops it), the box as it was, whether it still hears,
  // whether speech has begun; lent: it is another plugin's record(): nothing of it shows here, and what ends a dictation leaves it alone.
  // One that stopped hearing and only awaits its words is no longer `mic`, so the next one can start.
  let mic = null, kept = null;  // kept: the stream record({keep}) leaves open, until release()
  const asked = new Set();  // each unsettled record()'s cancel, those being written too
  let talk = null;  // while a conversation is on: {send: the last one, until the mic is back: {member, at: once posted, asking, read}}
  let posting = 0, dead = false, ears = null, asking = null, wired = null;  // posting: when a send began and had no answer yet

  // ---------- Spoken summaries, if it is there: a call into it that throws counts as "not there" and ends the conversation ----------
  let started = false;  // coteam.get is for handlers, not for the start: the first `plugins` event, which comes right after it, opens it
  const other = () => started ? coteam.get(OTHER) : undefined;
  function via(f, none) {
    try { const s = other(); return s ? f(s) : none; } catch (e) { endTalk(); return none; }
  }
  const voiceBusy = () => via(s => !!s.busy(), false);

  // ---------- what the buttons show ----------
  const whisperOn = () => !!coteam.found.bin && !!coteam.found.model && !!navigator.mediaDevices?.getUserMedia && !!window.MediaRecorder;
  function draw() {
    const hears = !dead && !!(Recognition || whisperOn());
    micbtn.hidden = !hears;
    const there = hears && !!window.speechSynthesis && !!other();
    talkbtn.hidden = !there;
    // stopped (Stop voice, Read aloud off, another window): the mic and the conversation end; one that came while recording is told to hold
    if (there) via(s => { if (wired !== s) { wired = s; s.onQuiet(again); s.onStopped(() => unmic()); s.hold(!!mic?.capturing); } });
    else if (talk) endTalk();  // spoken summaries went away
  }
  // a mic that records keeps what is read quiet; once it is done the reading goes on. One that records beside it (aside) does so only once spoken to.
  const holds = () => !!mic?.capturing && (!!mic.spoken || !mic.lent?.aside?.());
  let holding = false;
  const hold = () => via(s => s.hold(holding = holds()));
  function drawMic(text = "") {
    micbtn.setAttribute("aria-pressed", String(!!mic && !mic.lent)); note.textContent = mic?.lent ? "" : text;
    hold();
  }
  function speech(me, quiet) {  // quiet: heard before it began; the browser's recognition can't tell
    if (me.spoken) return;
    me.spoken = true; if (holds() !== holding) hold();
    me.lent?.onSpeech?.(quiet);
  }
  function drawTalk() { talkbtn.setAttribute("aria-pressed", String(!!talk)); }
  function endTalk(only) { if (talk && (!only || talk === only)) { talk = null; drawTalk(); } }
  // The language to listen for: the one picked in this plugin's card, else the voice's, else the browser's (in the Mac app, macOS's own).
  // Read from storage only: a wait at click time could lose the click, and the browser may not have its voices yet.
  const micLang = () => saved(LANG) || via(s => s.lang(), "") || navigator.language;
  const sending = () => posting > 0 && Date.now() - posting < SEND_WAIT;
  const fail = message => guard(async () => { throw new Error(message); })();

  // What is heard, into the box after what was typed.
  function showHeard(me, s) { if (!me.lent) coteam.text([me.before, s].filter(Boolean).join(/\s$/.test(me.before) ? "" : " ")); }
  // Nothing is sent. keep: leave the box as it is now (typed in), or "sent": it is being sent, so a conversation goes on.
  // Every other way of cancelling the mic ends a conversation too, the mic on or not.
  function unmic(keep) {
    if (keep !== "sent") endTalk();  // what is read goes on: only Stop voice, Escape and the talk button cut it
    if (!mic || mic.lent) return;
    const { r, before } = mic;
    mic = null; r.abort(); drawMic();
    if (!keep) coteam.text(before);
  }
  // The mic is done, with these words: they are sent as the Send button does it, so topic, files and reply go along.
  function heard(me, text) {
    if (mic === me) { mic = null; drawMic(); }
    if (me.lent) return text ? me.lent.resolve(text) : me.lent.reject(fault("NothingHeard", MIC_ERRORS["no-speech"]));
    if (text === null) fail(MIC_ERRORS["no-speech"]);
    if (!text) return unmic();  // nothing said ends a conversation; what was heard stays in the box, unsent
    showHeard(me, text);
    coteam.submit();
  }
  function micFail(message, keep, name = "Error") {
    if (mic?.lent) return unlend(fault(name, message));
    unmic(keep); fail(message);
  }
  // Another plugin's recording ends with nothing: the mic is let go, and its record() rejects.
  function unlend(why = fault("AbortError", "The recording was cancelled.")) {
    const me = mic;
    if (!me?.lent) return;
    mic = null; me.r.abort(); drawMic(); me.lent.reject(why);
  }
  // Another plugin's recording stopped hearing: the mic is free for its next one, which onTaken may start at once; this one's words come later.
  function taken(me) {
    mic = null;
    me.lent.cancel = () => { me.r.abort(); me.lent.reject(fault("AbortError", "The recording was cancelled.")); };
    me.lent.taken?.();
    drawMic();
  }

  // ---------- mic with Whisper ----------
  // One AudioContext for the page, made in a click: WebKit keeps one made elsewhere silent, and a conversation reopens the mic with no click.
  // Settles once the transcription under way is done, this recording's or an earlier one's: the call takes one at a time.
  function oneAsk(job) {
    let timer;
    const late = new Promise((_, no) => { timer = setTimeout(() => no(new Error("The transcription timed out.")), ASK_WAIT); });
    const done = Promise.race([job, late]).finally(() => clearTimeout(timer));
    asking = done.catch(() => {}).then(() => { asking = null; });
    return done;
  }
  // Listen until a pause, then ask for the words, and meanwhile for those so far. Every cancel is unmic: it lets the mic go, and what comes later is dropped.
  async function tape(lent) {
    wake();
    let stream, source, timer, rec;
    const end = () => { clearInterval(timer); source?.disconnect(); if (stream !== kept) stop(stream); };
    // given up: a recorder left running would go on recording a kept stream; its data is dropped
    const abort = () => { me.off = true; end(); if (rec?.state === "recording") { rec.ondataavailable = rec.onstop = null; rec.stop(); } };
    const me = { r: { abort }, before: coteam.text(), capturing: true, lent };
    const lost = () => { if (mic === me) { if (stream === kept) release(); micFail("The recording broke off: nothing was sent."); } };
    mic = me; drawMic("Listening…");
    try {
      const open = lent?.keep && kept?.getTracks().every(t => t.readyState !== "ended") && kept;
      const got = open || await navigator.mediaDevices.getUserMedia({ audio: lent?.keep ? OPEN_MIC : true });
      if (mic !== me) return got !== kept && stop(got);  // cancelled while asked
      stream = got;
      if (lent?.keep && got !== kept) { release(); kept = got; }
      me.lent?.arm();
      const meter = ears.createAnalyser(), samples = new Float32Array(meter.fftSize);
      const chunks = [], began = Date.now();
      rec = new MediaRecorder(stream);
      // loud: when it was last; asked: when words were last asked for (before the first time: when speech began);
      // run, first: the loud looks in a row and when they began; wanted: whether the meter stopped the recording, as any other end would send half a dictation
      let loud = 0, asked = 0, wanted = false, run = 0, first = 0;
      // the quiet looks in a row and when they began; still: when the last quiet run before the speech began (0: none, so speech was going
      // as this recording began), and nothing from before it is sent with `keep`
      let low = 0, since = 0, still = 0;
      const words = async () => {  // of all that is recorded so far
        const audio = await wav16k(new Blob(chunks, { type: rec.mimeType }), lent?.keep ? Math.max(0, (first - began) / 1000 - LEAD, (still - began) / 1000) : 0);
        if (me.off) return "";  // cancelled: not sent
        const lang = micLang(), prompt = (lent?.prompt?.(lang) || coteam.members().join(", ")).slice(0, 500);  // so it spells names right
        const r = await coteam.call("transcribe", { audio, lang, prompt });
        return r.dropped ? null : r.text.trim();  // null: the program threw it away, which the button says
      };
      rec.onerror = lost;
      stream.getTracks().forEach(t => { t.onended = lost; });  // unplugged, or taken away
      source = ears.createMediaStreamSource(stream); source.connect(meter);
      // shortcut: every pass is the whole recording, so a long one shows its words later; a browser that can't decode an
      // unfinished recording shows none until the end
      rec.ondataavailable = e => {
        chunks.push(e.data);
        const now = Date.now();
        if (lent || rec.state === "inactive" || asking || loud <= asked || now - asked < EVERY) return;
        asked = now;
        oneAsk(words()).then(text => { if (mic === me && text) showHeard(me, text); }, () => {});  // "busy:" and the like: the next pass will do
      };
      rec.onstop = async () => {
        end();  // the mic is let go once it has heard (a kept one stays open)
        if (mic !== me) return;
        if (!wanted) return lost();
        me.capturing = false;  // a summary may be read while the words are written
        if (!loud) return heard(me, "");  // silence isn't sent: whisper makes words up
        if (lent) taken(me); else drawMic("Transcribing…");
        try {
          // "busy:" here is another window's recording: ask again, for as long as one may take
          let text;
          for (const until = Date.now() + ASK_WAIT; text === undefined;) {
            while (asking) await asking;  // a second request meanwhile would be refused as busy
            if (me.off) return;
            try { text = await oneAsk(words()); } catch (e) {
              if (!e.message.startsWith("busy:") || Date.now() > until) throw e;
              await new Promise(r => setTimeout(r, 1000));
            }
          }
          if (!me.off) heard(me, text);
        } catch (e) {
          if (me.off) return;
          if (lent) lent.reject(fault("Error", e.message)); else micFail(e.message, true);  // the box keeps the words shown so far
        }
      };
      rec.start(1000);
      timer = setInterval(() => {
        meter.getFloatTimeDomainData(samples);
        const now = Date.now();
        // speech begins once the level has held for a few looks in a row (record()'s onset), and goes on at LOUD
        const need = !loud && lent?.onset?.() || { level: LOUD, ticks: 1 };
        const level = Math.hypot(...samples) / Math.sqrt(samples.length);
        if (level > LOUD) low = 0;
        else { if (!low++) since = now; if (low >= STILL && !loud) still = since; }
        if (level > need.level && now - began > (lent?.keep ? DEAF : 0)) {
          if (!run++) first = loud ? first : now;
          if (loud || run >= need.ticks) { asked ||= now; loud = now; speech(me, !!still); }
        } else run = 0;
        lent?.onLoud?.(level > LOUD);  // a sound is on, counted as speech or not
        if (lent?.aside && holds() !== holding) hold();
        if (loud ? now - loud > (lent?.ms ?? PAUSE) || now - began > LONGEST : !run && now - began > NOBODY) { clearInterval(timer); wanted = true; rec.stop(); }
      }, 100);
    } catch (e) {
      if (mic === me) micFail(e.name === "NotAllowedError" ? MIC_ERRORS["not-allowed"] : `The microphone failed: ${e.message}`, false, e.name);
    }
  }
  // A recording as whisper wants it, in base64: a 16 kHz mono 16-bit WAV. The offline context resamples and mixes down.
  async function wav16k(blob, from) {  // from: seconds left out at the start
    const audio = await ears.decodeAudioData(await blob.arrayBuffer());
    if (!(from < audio.duration)) from = 0;
    const off = new OfflineAudioContext(1, Math.ceil((audio.duration - from) * 16000), 16000), src = off.createBufferSource();
    src.buffer = audio; src.connect(off.destination); src.start(0, from);
    const pcm = (await off.startRendering()).getChannelData(0), wav = new DataView(new ArrayBuffer(44 + pcm.length * 2));
    const tag = (at, s) => [...s].forEach((c, i) => wav.setUint8(at + i, c.charCodeAt(0)));
    tag(0, "RIFF"); wav.setUint32(4, 36 + pcm.length * 2, true); tag(8, "WAVEfmt ");
    wav.setUint32(16, 16, true); wav.setUint16(20, 1, true); wav.setUint16(22, 1, true);  // PCM, one channel
    wav.setUint32(24, 16000, true); wav.setUint32(28, 32000, true); wav.setUint16(32, 2, true); wav.setUint16(34, 16, true);
    tag(36, "data"); wav.setUint32(40, pcm.length * 2, true);
    pcm.forEach((v, i) => wav.setInt16(44 + i * 2, Math.max(-1, Math.min(1, v)) * 32767, true));
    const bytes = new Uint8Array(wav.buffer);
    let s = ""; for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
    return btoa(s);
  }

  // ---------- mic with the browser's recognition ----------
  // Recognise on this machine where the browser can say so, and the audio stays here; a missing language is fetched for next time.
  // Elsewhere it is the browser's way: WebKit stays on the machine by itself where macOS can.
  async function preferLocal(r) {
    const options = { langs: [r.lang], processLocally: true };
    try {
      const state = await Recognition.available(options);
      if (state === "available") r.processLocally = true;
      else if (state === "downloadable" && mic?.r === r) Recognition.install(options).catch(() => {});
    } catch (e) {}  // it can't say: the browser's service
  }
  async function listen(lent) {
    if (!lent && sending()) return;  // the box still holds what is on its way: it would go twice
    unlend();  // one recording at a time: the later one has the mic
    if (!lent?.keep) via(s => s.hush());  // so it doesn't hear itself; a plugin that keeps the mic open minds that itself
    if (whisperOn()) return tape(lent);
    if (!Recognition) return;
    const r = new Recognition(), me = { r, before: coteam.text(), capturing: true, lent };
    let final = "", quiet;
    // WebKit need not stop by itself: stop after a pause, so it is sent
    // shortcut: fixed pauses; make them a setting if they cut people off
    const wait = ms => { clearTimeout(quiet); quiet = setTimeout(() => { if (mic === me) r.stop(); }, ms); };
    r.interimResults = true; r.continuous = false;
    r.onresult = e => {
      if (mic !== me) return;
      const parts = [...e.results], text = list => list.map(x => x[0].transcript).join("").trim();
      final = text(parts.filter(x => x.isFinal));
      showHeard(me, text(parts));
      if (text(parts)) speech(me);
      wait(lent?.ms ?? 2000);
    };
    r.onerror = e => {
      if (mic !== me || e.error === "aborted") return;  // what WebKit says when stopped with nothing heard
      const name = e.error === "no-speech" ? "NothingHeard" : e.error.endsWith("not-allowed") ? "NotAllowedError" : "Error";
      micFail(MIC_ERRORS[e.error] || `Speech recognition failed: ${e.error}`, false, name);
    };
    r.onend = () => {
      clearTimeout(quiet);
      if (mic !== me) return;
      if (final && me.lent) taken(me);
      heard(me, final);
    };
    mic = me; drawMic();
    r.lang = micLang();
    if (Recognition.available) await preferLocal(r);
    if (mic !== me) return;  // cancelled meanwhile
    try { r.start(); } catch (e) { if (lent) return unlend(e); unmic(); throw e; }
    wait(8000);  // nothing said at all
  }
  const dictating = () => !!mic && !mic.lent;
  micbtn.onclick = guard(() => { if (dictating()) return unmic(); used(); return listen(); });
  // For another plugin: listen once and resolve with the words; nothing is written in the box or sent. pause: seconds of quiet after speech that
  // end it (none: the mic button's). signal: aborting it lets the mic go. onTaken: the pause after speech was reached, the words are being written
  // (the next record() may start already). onSpeech(quiet): speech has begun; quiet false: it was
  // going as the recording began (no value with the browser's recognition, which can't tell). onLoud(bool): each look (10 a second), whether a sound is on,
  // counted as speech or not (Whisper only). prompt(lang): a text for Whisper to spell by, instead of the members' names, asked as the words are written. keep: leave the mic open for the next one, with echo cancelling, until release();
  // aside(): don't hold what is read until speech begins; onset(): {level, ticks} speech must reach to begin, asked anew at each look (none: any sound).
  // Rejects with an Error whose name says why: NothingHeard, NotAllowedError (the mic was refused), AbortError (cancelled, or another recording took
  // the mic), NotSupportedError, else Error.
  function record({ pause, signal, onTaken, onSpeech, onLoud, keep, aside, onset, prompt } = {}) {
    return new Promise((resolve, reject) => {
      if (signal?.aborted) return reject(fault("AbortError", "The recording was cancelled."));
      if (dead || !(Recognition || whisperOn())) return reject(fault("NotSupportedError", "There is no speech recognition here: see Voice input on the Plugins page."));
      unmic(true);  // a dictation or a conversation gives way; the words shown so far stay in the box
      let late;
      const over = f => v => { clearTimeout(late); signal?.removeEventListener("abort", stop); asked.delete(stop); f(v); };
      const lent = { ms: pause ? pause * 1000 : undefined, taken: onTaken, onSpeech, onLoud, keep, aside, onset, prompt, resolve: over(resolve), reject: over(reject) };
      const stop = () => { if (mic?.lent === lent) unlend(); else lent.cancel?.(); };
      lent.arm = () => {
        clearTimeout(late);
        late = setTimeout(() => { if (mic?.lent === lent && mic.capturing) unlend(fault("Error", "The microphone didn't answer: look for a permission prompt, then try again.")); }, HEAR_WAIT);
      };
      signal?.addEventListener("abort", stop, { once: true });
      asked.add(stop);
      lent.arm();
      listen(lent).catch(e => { if (mic?.lent === lent) unlend(e); lent.reject(e); });  // the second for one that threw before it had the mic
    });
  }
  function release() { stop(kept); kept = null; }
  // For a plugin whose first record() comes after an await: call this in the click, and the meter's AudioContext is made there.
  function wake() { ears ||= new AudioContext(); ears.resume(); }
  // on window, so it comes last: whatever is open takes its Escape first
  // the one being read first, then the mic, then what waits goes on (a mic that was off has told nothing to hold)
  const stopVoice = () => { via(s => s.hush()); unmic(); via(s => s.hold(false)); };
  const onKey = e => {
    if (e.key !== "Escape" || !dictating() && !talk || e.defaultPrevented || e.isComposing || document.querySelector("dialog[open], [popover]:popover-open")) return;
    e.preventDefault(); stopVoice();
  };
  addEventListener("keydown", onKey);

  // ---------- conversation ----------
  // Hands-free: the mic, what is heard is sent, the answer's summary is spoken, the mic again. unmic ends it.
  // shortcut: turning it off leaves voice answers on
  // The last send, if its turn has ended: by a members list asked for after it (an older one may not know of it yet).
  // shortcut: busy stays true while background tasks run, so the mic waits for them too
  function turnOver(send) {
    const c = coteam.chat();
    return c.team === send.info.team && c.member === send.info.member && c.at > send.at && !c.busy && !c.queued;
  }
  // Listen again once the turn has ended, its summary is queued (read) and nothing is read or waits (onQuiet comes back here).
  function again() {
    const mine = talk, send = mine?.send;
    if (dead || !send || mic || sending() || !turnOver(send)) return;
    if (!send.read) {
      if (send.asking) return;
      send.asking = true;
      // read() is true only once a feed read that began after this call has brought the summary; false (failed, timed out, another window holds it): try again on a later tick
      Promise.resolve().then(() => other().read()).then(ok => { if (ok === true) { send.read = true; again(); } else send.asking = "tick"; }, () => endTalk(mine));
      return;
    }
    if (voiceBusy() || talk !== mine) return;  // (a busy() that throws ended it)
    delete mine.send;
    poll(listen)();
  }
  talkbtn.onclick = guard(async () => {
    if (talk) return stopVoice();
    if (sending()) return;
    used();
    const mine = talk = {}; drawTalk();
    try {
      const started = dictating() || listen();  // at once, from the click
      other().start();  // a conversation is spoken answers: the switch comes on, and this window reads (a throw ends it, with the mic, and shows)
      await started;
    } catch (e) { if (talk === mine) unmic(); throw e; }  // a late failure leaves a newer conversation alone
  });

  // ---------- the Mic language, in this plugin's card ----------
  const langs = h("select", { id: "set-miclang", onchange: e => { try { localStorage.setItem(LANG, e.target.value); } catch (x) {} } });
  const langName = tag => { try { return new Intl.DisplayNames("en", { type: "language", languageDisplay: "standard" }).of(tag); } catch (x) { return tag; } };
  function fillLangs() {  // the browser may bring its list late
    const lang = saved(LANG), voices = window.speechSynthesis?.getVoices() || [];
    // shortcut: a language with no voice that the browser doesn't list isn't offered; take a typed one if someone needs it
    const tags = new Set([...voices.map(v => v.lang.replaceAll("_", "-")), ...navigator.languages, via(s => s.lang(), "")].filter(Boolean));
    if (lang) tags.add(lang);  // picked before, its voice gone or not listed yet
    langs.replaceChildren(h("option", { value: "" }, "Same as the voice"), ...[...tags].map(t => [langName(t), t]).sort((a, b) => a[0].localeCompare(b[0]))
      .map(([name, t]) => h("option", { value: t, selected: t === lang }, name)));
  }
  coteam.add("settings", h("label", null, "Mic language", el("small", "", "What the mic button in a chat listens for."), langs));
  fillLangs();
  if (window.speechSynthesis) window.speechSynthesis.addEventListener?.("voiceschanged", fillLangs);

  // ---------- what the page tells ----------
  // The sends of this chat that are on their way, each with its own `at`: a Cmd+K message to another member is none of this chat's, and two overlapping
  // ones (the form and the palette) each stamp only themselves. Only the form's submit stops the mic and holds it off a second one (it can't overlap itself).
  const here = info => { const c = coteam.chat(); return info.team === c.team && info.member === c.member; };
  const same = (a, b) => a.by === b.by && a.team === b.team && a.member === b.member && a.topic === b.topic && a.text === b.text;
  let sends = [];
  coteam.on("send", info => {
    if (info.by === "form") posting = Date.now();
    if (!here(info)) return;
    const s = { info };
    sends.push(s);
    if (info.by === "form" && mic) unmic("sent");  // sent by hand while listening: the box goes as it is, the mic stops, a conversation goes on
    if (talk) talk.send = s;
  });
  coteam.on("sent", info => {
    if (info.by === "form") posting = 0;  // whichever chat is open now
    const i = sends.findIndex(s => same(s.info, info)), s = sends[i];
    if (i < 0) { if (info.by === "form" && !info.ok && here(info)) { unmic("sent"); endTalk(); } return; }  // failed before it was posted (a file too big): as a send, the mic stops, and no answer will come
    sends.splice(i, 1);
    if (info.ok) s.at = info.at; else if (talk?.send === s) unmic();  // a send that failed ends it, the mic too (a choice or Cmd+K send while it listens)
  });
  coteam.on("leave", () => unmic());  // another chat or topic, a reply, a closed composer: nothing recorded is sent there
  coteam.on("typed", () => unmic(true));  // typing in the box takes over: the words are kept
  coteam.on("members", () => { draw(); again(); });
  coteam.on("plugins", () => { started = true; fillLangs(); draw(); });  // spoken summaries came, went, or failed
  coteam.on("settings", () => { fillLangs(); draw(); });
  coteam.on("tick", () => { if (talk?.send?.asking === "tick") talk.send.asking = false; again(); });  // one read a tick at most
  coteam.on("off", () => {  // turned off: the mic is let go at once and nothing unsent is written
    dead = true; unmic(); asked.forEach(f => f()); release(); removeEventListener("keydown", onKey);
    try { ears?.close()?.catch?.(() => {}); } catch (e) {}
    if (window.speechSynthesis) window.speechSynthesis.removeEventListener?.("voiceschanged", fillLangs);
  });
  draw();
  // beside: record() can hear over what is read (the page records itself, with echo cancelling); the browser's recognition can't
  return { record, release, wake: () => { if (whisperOn()) wake(); }, beside: whisperOn, onUse: fn => { uses.push(fn); } };
}
