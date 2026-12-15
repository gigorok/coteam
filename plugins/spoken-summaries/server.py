#!/usr/bin/env python3
"""Spoken summaries: one program per call, run by coteam as `python -I server.py <call>` (see design/plugins/PLAN.md section 2).
stdin: one line of JSON, {"settings": {"python", "model"}, "args": {...}}. stdout: the reply. An error is exit 1 with one readable line
on stderr. Imports nothing from coteam. Calls: `voices` (JSON [{name, lang}], [] while Silero isn't set up) and `speak` (args voice and
text; a WAV on stdout), which renders the text with Silero's model in the settings' own Python (it has torch; coteam's has not)."""
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import textwrap

PREFIX = "Silero "  # what its voices are named with
# the speakers every listed v5_*_ru model has; shortcut: eugene (not in v5_4_ru) is left out, ask the model if it is missed
VOICES = ("xenia", "baya", "aidar", "kseniya")
SPEAK_MAX = 1000  # characters, as a spoken summary is cut at
# a run takes about 2 s, the first after a reboot more. The manifest's timeout (60) is over this, so the run is ended here, with its
# folder cleaned; core's kill at the manifest's timeout can't be caught
TIMEOUT = 55
CHUNK = 500  # characters a call: the model refuses somewhere past 1000
# shortcut: each call loads the model (about 2 s, 1 GB); a process kept loaded if that is felt (a later stage's long-running program)

# run by the configured python with -I: argv is model, speaker, out.wav; stdin a chunk a line. Loading the .pt runs its code.
SILERO_PY = """
import array, sys, warnings, wave
warnings.filterwarnings("ignore")
import torch
path, speaker, out = sys.argv[1:]
model = torch.package.PackageImporter(path).load_pickle("tts_models", "model")
with wave.open(out, "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(48000)
    for line in sys.stdin.buffer.read().decode().splitlines():
        audio = model.apply_tts(text=line, speaker=speaker, sample_rate=48000)
        w.writeframes(array.array("h", (audio.clamp(-1, 1) * 32767).short().tolist()).tobytes())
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
    return (python, model) if os.path.isfile(python) and os.access(python, os.X_OK) and os.path.isfile(model) else None


def voices(settings):
    return [{"name": PREFIX + v, "lang": "ru_RU"} for v in VOICES] if found(settings) else []


def speak(settings, args):
    voice, text = args.get("voice"), args.get("text")
    if voice not in [v["name"] for v in voices(settings)]:
        fail("no such voice")
    if not isinstance(text, str) or not text.strip() or len(text) > SPEAK_MAX:
        fail(f"text must be 1 to {SPEAK_MAX} characters")
    chunks = silero_chunks(text)
    if not chunks:
        fail("nothing to say")
    python, model = found(settings)
    with tempfile.TemporaryDirectory() as d:  # a TERM raises SystemExit (main), so this goes too
        out = os.path.join(d, "a.wav")
        # no session of its own: a call that is ended takes the Python with it, in core's process group
        try:
            subprocess.run([python, "-I", "-c", SILERO_PY, model, voice[len(PREFIX):], out], input="\n".join(chunks).encode("utf-8", "replace"),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=TIMEOUT, check=True)
            with open(out, "rb") as f:
                audio = f.read()
        except subprocess.TimeoutExpired:
            fail(f"silero took over {TIMEOUT} s")  # shortcut: only the Python is killed here; what it started is left to core's group kill
        except (OSError, subprocess.SubprocessError) as e:
            fail(f"silero failed: {type(e).__name__}")
    if len(audio) <= 44:  # nothing, or the header `wave` writes with no frames: it would play as silence, with no fallback
        fail("silero wrote no audio")
    return audio


def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit("stopped"))
    call = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        req = json.loads(sys.stdin.readline())
        settings, args = req["settings"], req["args"]
    except (ValueError, KeyError, TypeError):
        fail("no JSON on stdin: {settings, args}")
    if not isinstance(settings, dict) or not isinstance(args, dict):
        fail("settings and args must be objects")
    if call == "voices":
        sys.stdout.write(json.dumps(voices(settings)))
    elif call == "speak":
        sys.stdout.buffer.write(speak(settings, args))
    else:
        fail(f"no call {call[:40]!r}")


if __name__ == "__main__":
    main()
