#!/usr/bin/env python3
"""Voice input: run by coteam as `python -I server.py <call>` for a call, and as `... run` for the program that stays (see
design/plugins/PLAN.md section 2). A call: stdin one line of JSON, {"settings": {"bin", "model"}, "args": {...}, "data"}; stdout the reply. An error is exit 1 with one readable line
on stderr. Imports nothing from coteam. Call `transcribe`: args audio (a base64 16 kHz mono WAV), lang ("ru-RU"; whisper gets "ru")
and prompt (optional, up to 500 characters); replies {"text": ...}, "" where nobody speaks. Runs whisper.cpp on this machine.

The program that stays keeps whisper.cpp's `whisper-server` (the one beside whisper-cli) with the model loaded, from the first recording
until none has come for IDLE seconds. A call asks it over a socket in the data folder, and runs whisper-cli itself, as ever, wherever
that fails: a recording is never lost to it."""
import base64
import binascii
import contextlib
import http.client
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

PROMPT_MAX = 500
# One run at a time and no queue is the manifest's `wait: 0`: core refuses a second call at once, before its recording is read.
SOCK = "whisper.sock"  # in the data folder, and used by this name from inside it: a socket's whole path must be under ~104 bytes
IDLE = 600  # seconds with no recording before the loaded model is freed
START = 10  # seconds whisper-server has to load the model and listen
# shortcut: one limit for any length, so a slow machine's long recording is heard twice; scale it with the audio if that shows
HEAR = 10  # seconds it has for one recording; 47 s of speech took 2 s here, loading included; a slower machine takes more
WAIT = START + HEAR  # all a call gives the program that stays. plugin.json's timeout is this on top of 60 s, so whisper-cli keeps all of those
RETRY = 600  # after a failed start, a crash or a hang, that server and model are left alone this long: no endless restarts
ASK_MAX = 4 * 1024 * 1024  # bytes of a request to the program: 60 s of speech is under 3 MB

# [BLANK_AUDIO], [ Silence ], (музыка): what whisper prints where nobody speaks. Only standing alone: not f(x) or a[0]
# shortcut: words whisper puts in brackets of their own go too; list the markers if that loses speech
NON_SPEECH = re.compile(r"(?<!\S)(?:\[[^\[\]]*\]|\([^()]*\))(?!\S)")


def fail(why):
    sys.exit(why)  # stderr's one line, exit 1


def paths(settings):
    """(whisper-cli, model) as found now, "" or None for what isn't there."""
    exe, model = settings.get("bin") or "whisper-cli", settings.get("model", "")
    if not isinstance(exe, str) or not isinstance(model, str):
        fail("settings bin and model must be paths")
    return shutil.which(exe), model  # coteam gives the turns' PATH


def server_beside(exe):
    """whisper-server next to whisper-cli, else None. A program of another name (a wrapper) keeps being run as it is."""
    if os.path.basename(exe) != "whisper-cli":
        return None
    for d in (os.path.dirname(exe), os.path.dirname(os.path.realpath(exe))):
        server = os.path.join(d, "whisper-server")
        if os.path.isfile(server) and os.access(server, os.X_OK):
            return server
    return None


def request(port, method, path, timeout, body=None, headers={}):
    """(status, body) from whisper-server."""
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        c.request(method, path, body, headers)
        r = c.getresponse()
        return r.status, r.read(1024 * 1024)
    finally:
        c.close()


class Loaded:
    """The program that stays: at most one whisper-server. It takes its paths from its own settings only, never from a request:
    what can reach the socket must not say what gets run."""
    p = key = bad = None
    port, path, until = 0, "", 0

    def __init__(self, settings):
        self.settings = settings

    def free(self):
        p, self.p = self.p, None  # both threads come here
        if p:
            p.kill()
            p.wait()

    def start(self, key):
        self.free()
        server, model = key[0], key[1]
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        # it has no password and /load takes another model: only this machine, and every route behind a path nobody can guess
        # shortcut: the path shows in `ps`, to other users of this machine too; whisper-server takes it no other way
        self.path, self.key = "/" + secrets.token_hex(16), key
        self.p = subprocess.Popen([server, "-m", model, "--host", "127.0.0.1", "--port", str(self.port), "--request-path", self.path,
                                   "-bs", "5", "-bo", "5", "-nt"],  # whisper-cli's own search, so it hears the same
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # it prints what it hears
        end = time.monotonic() + START
        while self.p.poll() is None and time.monotonic() < end:
            with contextlib.suppress(OSError, http.client.HTTPException):  # it listens once the model is loaded
                if request(self.port, "GET", self.path + "/health", 1)[0] == 200:
                    return
            time.sleep(0.05)
        raise OSError("whisper-server didn't start")

    def hear(self, req, wav):
        """What is said in `wav`; raises wherever it can't tell, and the caller runs whisper-cli."""
        exe, model = paths(self.settings)
        if (req["exe"], req["model"]) != (exe, model):
            raise ValueError("other settings than this program was started with")
        server = server_beside(exe)
        if not server:
            raise ValueError("no whisper-server")
        key = (server, model, *[(s.st_mtime_ns, s.st_size, s.st_ino) for s in map(os.stat, (server, model))])
        if key == self.bad and time.monotonic() < self.until:
            raise ValueError("left alone")
        boundary = secrets.token_hex(16)
        body = b"".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                        for k, v in (("language", req["lang"]), ("prompt", req["prompt"]), ("response_format", "json")))
        body += (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\n\r\n'.encode() + wav
                 + f"\r\n--{boundary}--\r\n".encode())
        try:
            if key != self.key or not self.p or self.p.poll() is not None:
                self.start(key)
            status, reply = request(self.port, "POST", self.path + "/inference", HEAR, body,
                                    {"Content-Type": f"multipart/form-data; boundary={boundary}"})
        except (OSError, http.client.HTTPException):  # it didn't start, crashed or hangs
            self.free()
            self.bad, self.until = key, time.monotonic() + RETRY
            print("whisper-server failed; recordings go to whisper-cli for a while", file=sys.stderr, flush=True)
            raise
        if status != 200:
            raise ValueError("whisper-server refused it")
        return json.loads(reply.decode("utf-8", "replace"))["text"]


def stay():
    """`server.py run`: answers one call at a time on the socket. A recording that comes while the server is being freed waits in the
    socket's queue for the next one."""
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
                # anything odd closes the connection with no reply, and that call runs whisper-cli; nothing of it goes to a log
                with contextlib.suppress(Exception), conn.makefile("rb") as f:
                    req = json.loads(f.readline(ASK_MAX))
                    conn.sendall(json.dumps({"text": loaded.hear(req, base64.b64decode(req["audio"]))}).encode())


def ask(data, req):
    """What the loaded whisper-server heard, None if the program that stays can't say (not there, not yet, any trouble)."""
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
            text = json.loads(b"".join(iter(lambda: limit() or s.recv(65536), b"")))["text"]
        return text if isinstance(text, str) else None
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None


def transcribe(settings, args, data):
    exe, model = paths(settings)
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
    lang = lang.split("-")[0].lower()
    text = None
    if data and server_beside(exe):
        text = ask(data, {"exe": exe, "model": model, "lang": lang, "prompt": prompt or "", "audio": audio})
    if text is None:
        text = run_cli(exe, model, lang, prompt, wav)
    return {"text": " ".join(NON_SPEECH.sub("", text).split())}


def run_cli(exe, model, lang, prompt, wav):
    with tempfile.TemporaryDirectory() as d:  # in the call's TMPDIR, which coteam removes however the call ends
        f = os.path.join(d, "a.wav")
        try:
            with open(f, "wb") as w:
                w.write(wav)
            # no session of its own: a call that is ended (its timeout, a switch-off) takes whisper with it, in core's process group
            out = subprocess.run([exe, "-m", model, "-l", lang, "-nt", "-np", *(["--prompt", prompt] if prompt else []), "-f", f],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True).stdout
        except (OSError, subprocess.SubprocessError) as e:
            fail(f"whisper failed: {type(e).__name__}")
    return out.decode("utf-8", "replace")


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
    if call != "transcribe":
        fail(f"no call {call[:40]!r}")
    try:
        sys.stdout.write(json.dumps(transcribe(settings, args, req.get("data"))))
    except (UnicodeError, RecursionError) as e:  # a prompt with a lone surrogate can't be an argument
        fail(f"transcribe failed: {type(e).__name__}")


if __name__ == "__main__":
    main()
