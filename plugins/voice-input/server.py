#!/usr/bin/env python3
"""Voice input: one program per call, run by coteam as `python -I server.py <call>` (see design/plugins/PLAN.md section 2).
stdin: one line of JSON, {"settings": {"bin", "model"}, "args": {...}}. stdout: the reply. An error is exit 1 with one readable line
on stderr. Imports nothing from coteam. Call `transcribe`: args audio (a base64 16 kHz mono WAV), lang ("ru-RU"; whisper gets "ru")
and prompt (optional, up to 500 characters); replies {"text": ...}, "" where nobody speaks
(with "dropped": true where it was a phrase Whisper invents). Runs whisper.cpp on this machine."""
# Before you change this, read docs/dev/plugins.md.
import base64
import binascii
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

PROMPT_MAX = 500
# shortcut: each call loads the model (gigabytes, a second or so); whisper-server if that is felt. One run at a time and no queue is
# the manifest's `wait: 0`: core refuses a second call at once, before its recording is read.

# [BLANK_AUDIO], [ Silence ], (музыка): what whisper prints where nobody speaks. Only standing alone: not f(x) or a[0]
# shortcut: words whisper puts in brackets of their own go too; list the markers if that loses speech
NON_SPEECH = re.compile(r"(?<!\S)(?:\[[^\[\]]*\]|\([^()]*\))(?!\S)")
# What whisper is known to write for noise, subtitle credits from its training: dropped only where it is the whole transcript
# shortcut: a fixed list; add what else is seen
INVENTED = re.compile(r"(?:(?:продолжение следует|спасибо за просмотр|thanks? (?:you )?for watching|редактор субтитров а\. ?семкин"
                      r"|корректор а\. ?(?:семкин|егорова)|субтитры (?:сделал|создавал|делал|добавил) dimatorzok)[\s.!…]*)+", re.I)
CAPTION = re.compile(r"(?:(?:ДИНАМИЧНАЯ|СПОКОЙНАЯ) МУЗЫКА[\s.!…]*)+")  # in capitals only: said aloud, it comes in small letters


def fail(why):
    sys.exit(why)  # stderr's one line, exit 1


def transcribe(settings, args):
    exe, model = settings.get("bin") or "whisper-cli", settings.get("model", "")
    if not isinstance(exe, str) or not isinstance(model, str):
        fail("settings bin and model must be paths")
    exe = shutil.which(exe)  # coteam gives the turns' PATH
    if not (exe and os.path.isfile(model)):
        fail("whisper is not set up: see the Plugins page")
    audio, lang, prompt = args.get("audio"), args.get("lang"), args.get("prompt")
    if not isinstance(lang, str) or not re.fullmatch(r"[A-Za-z]{2,3}(-[A-Za-z0-9]+)*", lang):
        fail("lang must be a language tag like ru-RU")
    if prompt is not None and (not isinstance(prompt, str) or len(prompt) > PROMPT_MAX):
        fail(f"prompt must be text of at most {PROMPT_MAX} characters")
    if prompt and "\0" in prompt:
        fail("prompt must not contain a null character")
    try:
        wav = base64.b64decode(audio, validate=True)
    except (TypeError, ValueError, binascii.Error):
        fail("audio must be base64")
    if wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
        fail("audio must be a WAV file")
    with tempfile.TemporaryDirectory() as d:  # in the call's TMPDIR, which coteam removes however the call ends
        f = os.path.join(d, "a.wav")
        try:
            with open(f, "wb") as w:
                w.write(wav)
            # no session of its own: a call that is ended (its timeout, a switch-off) takes whisper with it, in core's process group
            out = subprocess.run([exe, "-m", model, "-l", lang.split("-")[0].lower(), "-nt", "-np", *(["--prompt", prompt] if prompt else []), "-f", f],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True).stdout
        except (OSError, subprocess.SubprocessError) as e:
            fail(f"whisper failed: {type(e).__name__}")
    text = " ".join(NON_SPEECH.sub("", out.decode("utf-8", "replace")).split())
    if INVENTED.fullmatch(text) or CAPTION.fullmatch(text):
        return {"text": "", "dropped": True}  # the mic button says nothing was heard: it may have been said
    return {"text": text}


def main():
    call = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        req = json.loads(sys.stdin.readline())
        settings, args = req["settings"], req["args"]
    except (ValueError, KeyError, TypeError, RecursionError):  # RecursionError: JSON nested too deep
        fail("no JSON on stdin: {settings, args}")
    if not isinstance(settings, dict) or not isinstance(args, dict):
        fail("settings and args must be objects")
    if call != "transcribe":
        fail(f"no call {call[:40]!r}")
    try:
        sys.stdout.write(json.dumps(transcribe(settings, args)))
    except (UnicodeError, RecursionError) as e:  # a prompt with a lone surrogate can't be an argument
        fail(f"transcribe failed: {type(e).__name__}")


if __name__ == "__main__":
    main()
