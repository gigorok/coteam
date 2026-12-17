#!/usr/bin/env python3
"""Spoken summaries: run by coteam as `python -I server.py <call>` for a call, and as `... run` for the program that stays (see
design/plugins/PLAN.md section 2). A call: stdin one line of JSON, {"settings": {"python", "model"}, "args": {...}, "data"}; stdout the
reply. An error is exit 1 with one readable line on stderr. Imports nothing from coteam. Calls: `voices` (JSON [{name, lang}], [] while
Silero isn't set up) and `speak` (args voice and text; a WAV on stdout), which renders the text with Silero's model in the settings' own
Python (it has torch; coteam's has not).

The program that stays keeps that Python with the model loaded, from the first answer until none has come for IDLE seconds. A call asks
it over a socket in the data folder, and loads the model itself, as ever, wherever that fails: an answer is never lost to it."""
# Before you change this, read docs/dev/plugins.md.
import contextlib
import json
import os
import re
import select
import socket
import struct
import subprocess
import sys
import tempfile
import textwrap
import threading
import time

PREFIX = "Silero "  # what its voices are named with
# the speakers every listed v5_*_ru model has; shortcut: eugene (not in v5_4_ru) is left out, ask the model if it is missed
VOICES = ("xenia", "baya", "aidar", "kseniya")
SPEAK_MAX = 1000  # characters, as a spoken summary is cut at
CHUNK = 500  # characters a call: the model refuses somewhere past 1000
SOCK = "silero.sock"  # in the data folder, and used by this name from inside it: a socket's whole path must be under ~104 bytes
IDLE = 600  # seconds with no answer to render before the loaded model is freed
START = 10  # seconds Python has to load torch and the model
# shortcut: one limit for any length, so a slow machine's long answer is rendered twice; scale it with the text if that shows
RENDER = 10  # seconds it has for one answer; the longest answer took 3 s here, loading included; a slower machine takes more
WAIT = START + RENDER  # all a call gives the program that stays. plugin.json's timeout is this on top of 60 s, so the old way keeps all of those
RETRY = 600  # after a failed start, a crash or a hang, that Python and model are left alone this long: no endless restarts
AUDIO_MAX = 64 * 1024 * 1024  # bytes of one answer's WAV; 1000 characters are under 20 MB

# run by the configured python with -I. Loading the .pt runs its code. Two ways: argv model, speaker, out.wav and stdin a chunk a line
# (one answer, then it ends); argv model alone to stay, stdin a [speaker, chunks] line each and stdout a length (4 bytes) and a WAV each,
# an empty one first, once loaded, and for an answer that failed
SILERO_PY = """
import array, io, json, os, struct, sys, warnings, wave
warnings.filterwarnings("ignore")
kept = len(sys.argv) == 2
if kept:  # the replies keep stdout to themselves: whatever torch prints goes where stderr does, nowhere
    replies = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
import torch
model = torch.package.PackageImporter(sys.argv[1]).load_pickle("tts_models", "model")


def render(out, speaker, lines):
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(48000)
        for line in lines:
            audio = model.apply_tts(text=line, speaker=speaker, sample_rate=48000)
            w.writeframes(array.array("h", (audio.clamp(-1, 1) * 32767).short().tolist()).tobytes())


def send(data):
    replies.write(struct.pack("<I", len(data)) + data)
    replies.flush()


if not kept:
    render(sys.argv[3], sys.argv[2], sys.stdin.buffer.read().decode().splitlines())
else:
    send(b"")
    for request in sys.stdin.buffer:
        out = io.BytesIO()
        try:
            render(out, *json.loads(request))
        except Exception:
            out = io.BytesIO()
        send(out.getvalue())
"""

# the model speaks Russian letters only and drops the rest, so Latin words and numbers are spelled in Russian first
# shortcut: letter by letter, no dictionary (acronyms read as words), cardinals only whatever the case around them, "процентов"
# after any number, and "5 100" is read as one number, as thousands are written
TRANSLIT = dict(zip("abcdefghijklmnopqrstuvwxyz", "а б к д е ф г х и дж к л м н о п к р с т у в в кс и з".split())) | {
    "sh": "ш", "ch": "ч", "zh": "ж", "kh": "х", "th": "т", "ph": "ф", "wh": "в", "ck": "к", "qu": "кв", "ce": "се", "ci": "си",
    "cy": "си", "oo": "у", "ee": "и", "ea": "и", "ai": "ей", "ay": "ей", "oi": "ой", "oy": "ой", "ou": "ау", "ya": "я",
    "ye": "е", "yu": "ю", "yo": "йо"}
LATIN = re.compile("|".join(sorted(TRANSLIT, key=len, reverse=True)))  # the pairs first
ONES = ("ноль один два три четыре пять шесть семь восемь девять десять одиннадцать двенадцать тринадцать четырнадцать "
        "пятнадцать шестнадцать семнадцать восемнадцать девятнадцать").split()
TENS = "двадцать тридцать сорок пятьдесят шестьдесят семьдесят восемьдесят девяносто".split()
HUNDREDS = "сто двести триста четыреста пятьсот шестьсот семьсот восемьсот девятьсот".split()
SCALES = ((10**9, ("миллиард", "миллиарда", "миллиардов")), (10**6, ("миллион", "миллиона", "миллионов")),
          (1000, ("тысяча", "тысячи", "тысяч")), (1, None))


def number_words(digits):
    """A run of digits as a Russian cardinal; digit by digit with a leading zero or past 12 digits."""
    if digits == "0" or len(digits) > 12 or digits.startswith("0"):
        return " ".join(ONES[int(d)] for d in digits)
    words = []
    for scale, forms in SCALES:
        group = int(digits) // scale % 1000
        if not group:
            continue
        hundreds, rest = divmod(group, 100)
        if hundreds:
            words.append(HUNDREDS[hundreds - 1])
        if rest >= 20:
            words.append(TENS[rest // 10 - 2])
            rest %= 10
        if rest:
            words.append({1: "одна", 2: "две"}.get(rest, ONES[rest]) if scale == 1000 else ONES[rest])  # тысяча is feminine
        if forms:
            n = group % 100
            words.append(forms[0 if n % 10 == 1 and n != 11 else 1 if 2 <= n % 10 <= 4 and not 12 <= n <= 14 else 2])
    return " ".join(words)


def silero_chunks(text):
    """`text` as the lines Silero is given: Russian letters for Latin words and numbers, a sentence each, a long one split."""
    text = LATIN.sub(lambda m: TRANSLIT[m[0]], text.lower())
    text = re.sub(r"(?<![0-9])[0-9]{1,3}(?:[ \u00a0\u2009\u202f][0-9]{3})+(?![0-9])", lambda m: "".join(m[0].split()), text)
    text = re.sub(r"(?<![^\s(«])[-−](?=[0-9])", "минус ", text)  # not the dash of "v5-6" or "2-3"
    text = re.sub(r"(?<=[0-9])\s?%", " процентов", text)
    text = re.sub(r"(?<=[0-9])[.,](?=[0-9])", lambda m: " точка " if m[0] == "." else " запятая ", text)
    text = re.sub(r"[0-9]+", lambda m: f" {number_words(m[0])} ", text)
    text = re.sub(r"[_~|]", " ", text.replace("+", " плюс "))  # to the model "+" marks a stress
    sentences = (re.sub(r" (?=[.,!?;:…])", "", " ".join(s.split())) for s in re.split(r"(?<=[.!?…])\s+|\n+", text))
    # a line with no letter to say makes the model fail
    return [c for s in sentences for c in textwrap.wrap(s, CHUNK) if re.search("[а-яё]", c)]


def fail(why):
    sys.exit(why)  # stderr's one line, exit 1


def found(settings):
    """(python, model) for the voices, None unless both are there."""
    python, model = settings.get("python", ""), settings.get("model", "")
    if not isinstance(python, str) or not isinstance(model, str):
        fail("settings python and model must be paths")
    return (python, model) if os.path.isfile(python) and os.access(python, os.X_OK) and os.path.isfile(model) else None


def voices(settings):
    return [{"name": PREFIX + v, "lang": "ru_RU"} for v in VOICES] if found(settings) else []


class Loaded:
    """The program that stays: at most one Python with the model. It takes its paths from its own settings only, never from a request:
    what can reach the socket must not say what gets run."""
    p = key = bad = None
    until = 0

    def __init__(self, settings):
        self.settings = settings

    def free(self):
        p, self.p = self.p, None  # both threads come here
        if p:
            p.kill()
            p.wait()

    def read(self, n, end):
        got = bytearray()
        while len(got) < n:
            if not select.select([self.p.stdout], [], [], max(0, end - time.monotonic()))[0]:
                raise OSError("silero hangs")
            part = os.read(self.p.stdout.fileno(), n - len(got))
            if not part:
                raise OSError("silero ended")
            got += part
        return bytes(got)

    def frame(self, seconds):
        end = time.monotonic() + seconds
        n = struct.unpack("<I", self.read(4, end))[0]
        if n > AUDIO_MAX:
            raise OSError("not a reply")
        return self.read(n, end)

    def start(self, key):
        self.free()
        self.key = key
        self.p = subprocess.Popen([key[0], "-I", "-c", SILERO_PY, key[1]], bufsize=0,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)  # errors quote the text
        self.frame(START)

    def render(self, req):
        """The WAV for `req`; raises, or gives nothing, wherever it can't, and the caller loads the model itself."""
        python, model = found(self.settings)
        if (req["python"], req["model"]) != (python, model):
            raise ValueError("other settings than this program was started with")
        speaker, lines = req["speaker"], req["lines"]
        if speaker not in VOICES or not (isinstance(lines, list) and all(isinstance(x, str) for x in lines)):
            raise ValueError("not a voice and lines")
        key = (python, model, *[(s.st_mtime_ns, s.st_size, s.st_ino) for s in map(os.stat, (python, model))])
        if key == self.bad and time.monotonic() < self.until:
            raise ValueError("left alone")
        try:
            if key != self.key or not self.p or self.p.poll() is not None:
                self.start(key)
            self.p.stdin.write(json.dumps([speaker, lines]).encode() + b"\n")
            return self.frame(RENDER)
        except OSError:  # it didn't start, crashed or hangs
            self.free()
            self.bad, self.until = key, time.monotonic() + RETRY
            print("the kept Silero failed; it is loaded for each answer for a while", file=sys.stderr, flush=True)
            raise


def stay():
    """`server.py run`: answers one call at a time on the socket. One that comes while the model is being freed waits in the socket's
    queue for the next."""
    start = json.loads(sys.stdin.readline())
    os.chdir(start["data"])
    loaded = Loaded(start["settings"])

    def stop():  # coteam is done with us: quit, or gone, or the plugin off, or new settings
        while os.read(0, 4096):
            pass
        loaded.free()
        os._exit(0)

    threading.Thread(target=stop, daemon=True).start()
    with contextlib.suppress(FileNotFoundError):
        os.unlink(SOCK)
    os.umask(0o077)  # the socket is for this user only, as its folder is
    with socket.socket(socket.AF_UNIX) as s:
        s.bind(SOCK)
        s.listen(8)
        while True:
            s.settimeout(IDLE if loaded.p else None)
            try:
                conn = s.accept()[0]
            except socket.timeout:
                loaded.free()
                continue
            with conn:
                conn.settimeout(5)  # one that connects and says nothing mustn't hold up the others
                # anything odd closes the connection with no reply, and that call loads the model; nothing of it goes to a log
                with contextlib.suppress(Exception), conn.makefile("rb") as f:
                    conn.sendall(loaded.render(json.loads(f.readline(1024 * 1024))))


def ask(data, req):
    """The WAV from the loaded model, None if the program that stays can't say (not there, not yet, any trouble)."""
    end = time.monotonic() + WAIT  # for all of it, not for each step: what is left of the call's time belongs to the old way
    try:
        with socket.socket(socket.AF_UNIX) as s:
            def limit():
                s.settimeout(max(0.001, end - time.monotonic()))
                if time.monotonic() >= end:  # one that trickles would pass the limit of each read
                    raise socket.timeout

            here = os.open(".", os.O_RDONLY)
            try:
                os.chdir(data)
                limit()
                s.connect(SOCK)
            finally:
                os.fchdir(here)
                os.close(here)
            limit()
            s.sendall(json.dumps(req).encode() + b"\n")  # sendall's timeout is for the whole of it
            audio = b"".join(iter(lambda: limit() or s.recv(65536), b""))
        # a whole WAV only: a program that is ended while it sends leaves half of one
        whole = len(audio) > 44 and audio[:4] == b"RIFF" and struct.unpack("<I", audio[4:8])[0] == len(audio) - 8
        return audio if whole else None
    except OSError:
        return None


def speak(settings, args, data):
    voice, text = args.get("voice"), args.get("text")
    if voice not in [v["name"] for v in voices(settings)]:
        fail("no such voice")
    if not isinstance(text, str) or not text.strip() or len(text) > SPEAK_MAX:
        fail(f"text must be 1 to {SPEAK_MAX} characters")
    chunks = silero_chunks(text)
    if not chunks:
        fail("nothing to say")
    python, model = found(settings)
    if data:
        audio = ask(data, {"python": python, "model": model, "speaker": voice[len(PREFIX):], "lines": chunks})
        if audio:
            return audio
    with tempfile.TemporaryDirectory() as d:  # in the call's TMPDIR, which coteam removes however the call ends
        out = os.path.join(d, "a.wav")
        # no session of its own: a call that is ended (its timeout, a switch-off) takes the Python with it, in core's process group
        try:
            subprocess.run([python, "-I", "-c", SILERO_PY, model, voice[len(PREFIX):], out], input="\n".join(chunks).encode("utf-8", "replace"),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            with open(out, "rb") as f:
                audio = f.read()
        except (OSError, subprocess.SubprocessError) as e:
            fail(f"silero failed: {type(e).__name__}")
    if len(audio) <= 44:  # nothing, or the header `wave` writes with no frames: it would play as silence, with no fallback
        fail("silero wrote no audio")
    return audio


def main():
    call = sys.argv[1] if len(sys.argv) > 1 else ""
    if call == "run":
        return stay()
    try:
        req = json.loads(sys.stdin.readline())
        settings, args = req["settings"], req["args"]
    except (ValueError, KeyError, TypeError, RecursionError):  # RecursionError: JSON nested too deep
        fail("no JSON on stdin: {settings, args}")
    if not isinstance(settings, dict) or not isinstance(args, dict):
        fail("settings and args must be objects")
    if call not in ("voices", "speak"):
        fail(f"no call {call[:40]!r}")
    try:
        if call == "voices":
            sys.stdout.write(json.dumps(voices(settings)))
        else:
            sys.stdout.buffer.write(speak(settings, args, req.get("data")))
    except (UnicodeError, RecursionError) as e:  # text that can't be encoded, args too deep to read
        fail(f"{call} failed: {type(e).__name__}")


if __name__ == "__main__":
    main()
