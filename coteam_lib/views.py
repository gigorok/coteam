"""What the CLI and the page show: models, commands, members, logs, pins, usage and the overview."""
import base64
import json
import os
import re
import shutil
import tempfile
import textwrap
import threading
from collections import Counter, deque
import signal
import stat
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

from . import core
from .core import *
from .settings import *
from .roster import *
from .messages import *
from .clis import *
from .teams import *
from .turns import bg_tasks, read_pid, run_file, turn_topic


# Claude Code can't list its models: update this table when one is released (https://code.claude.com/docs/en/model-config)
# shortcut: what the aliases mean on the Anthropic API; on Bedrock or Vertex some are older, set ANTHROPIC_DEFAULT_*_MODEL there
CLAUDE_MODELS = {"opus": ("claude-opus-5-5", "Opus 5.5"), "sonnet": ("claude-sonnet-5-5", "Sonnet 5.5"),
                 "haiku": ("claude-haiku-5-5", "Haiku 5.5"), "fable": ("claude-fable-5-2", "Fable 5.2")}


# The default effort per model, from the same page. A model not here: unknown
CLAUDE_EFFORT = {**dict.fromkeys(("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2"), "medium"),
                 **dict.fromkeys(("claude-fable-5-1", "claude-fable-5", "claude-opus-5", "claude-sonnet-5", "claude-opus-4-8",
                                  "claude-opus-4-6", "claude-sonnet-4-6"), "high"), "claude-opus-4-7": "xhigh"}


def claude_effort(model_id, settings, env):
    """{effort, efforts}: what a member on this model with no effort set runs at (coteam passes no --effort then), None if
    unknown, and the levels the model takes. CLAUDE_CODE_EFFORT_LEVEL, then the user settings' modelSettings and effortLevel,
    then the model's default, all under maxEffortLevel."""
    # shortcut: user settings only; project and managed settings, /effort in a session and an organization's default or cap aren't seen
    # shortcut: a provider id (us.anthropic.claude-opus-4-6-v1:0) matches neither modelSettings.claude-opus-4-6 nor
    # CLAUDE_EFFORT; map those ids when someone runs on Bedrock or Vertex
    canon = lambda m: re.sub(r"-\d{8}$", "", claude_model(m, env)["id"].partition("[")[0])  # noqa: E731
    levels, base = EFFORTS["claude"], canon(model_id)
    default = CLAUDE_EFFORT.get(base)
    efforts = [e for e in levels if not (e == "xhigh" and base.endswith("-4-6"))] if default else None
    per = settings.get("modelSettings")
    per = per if isinstance(per, dict) else {}
    mine = {}
    for k in sorted(per, key=lambda k: k == base):  # an alias or dated key counts; the canonical one last, so it wins
        if canon(k) == base and isinstance(per[k], dict):
            mine.update(per[k])
    cap = mine.get("maxEffortLevel", settings.get("maxEffortLevel"))
    level = env.get("CLAUDE_CODE_EFFORT_LEVEL")
    if level in ("auto", "unset"):
        # no level is sent (the API's own default applies), except under a cap: then the model's default, lowered to it
        level = default if cap in levels[:-1] else None
    elif level not in levels:
        level = mine.get("effortLevel")
        if level not in levels[:-1]:  # settings take no "max"
            level = settings.get("effortLevel")
            # the user settings' top-level key is ignored by Opus 5.5, Fable 5.2 and newer: the ones that default to medium
            if level not in levels[:-1] or default in (None, "medium"):
                level = default
    if level and cap in levels:
        level = levels[min(levels.index(level), levels.index(cap))]
    if level and efforts and level not in efforts:
        level = "high"  # the one gap is xhigh on 4.6: Claude Code takes the highest level below it
    return {"effort": level, "efforts": efforts}


def claude_model(model, env):
    """An alias or an id -> {id, alias, name}. "opus[1m]" keeps its suffix on all three."""
    word, bracket, ctx = model.partition("[")
    alias = word if word in CLAUDE_MODELS else None
    mid = alias and env.get(f"ANTHROPIC_DEFAULT_{alias.upper()}_MODEL") or (CLAUDE_MODELS[alias][0] if alias else word)
    if "[" not in mid:
        mid += bracket + ctx
    base, bracket, ctx = mid.partition("[")
    found = re.fullmatch(r"claude-([a-z]+)-(\d+(?:-\d{1,2})*)(?:-\d{8})?", base)  # claude-opus-5-6 -> Opus 5.6
    name = dict(CLAUDE_MODELS.values()).get(base) or (f"{found[1].capitalize()} {found[2].replace('-', '.')}" if found else base)
    return {"id": mid, "alias": model if alias else None, "name": name + bracket + ctx}


def models():
    """GET /api/models. cli: per CLI, `models` to offer (built-in, then the human's own from config.json) and `default`, what no
    model set runs (None if unknown), each {id, alias, name, effort, efforts}: effort is what a member with none set runs at,
    efforts the levels the model takes, both None if unknown. Codex's come from the list the codex CLI caches."""
    try:
        cache = json.loads((core.CODEX_DIR / "models_cache.json").read_text())["models"]
        rows = [m for m in cache if isinstance(m, dict) and isinstance(m.get("slug"), str)]  # a bad row is skipped, not the list
    except (OSError, ValueError, KeyError, TypeError):
        rows = []
    rows.sort(key=lambda m: m["priority"] if isinstance(m.get("priority"), (int, float)) else 99)
    slugs = [m["slug"] for m in rows if m.get("visibility") == "list"]
    by_slug = {m["slug"]: m for m in rows}
    (settings, env), mine = claude_settings(), config().get("models", {})
    effort = codex_key("model_reasoning_effort")

    def claude(m):
        got = claude_model(m, env)
        return {**got, **claude_effort(got["id"], settings, env)}

    def codex(m):
        row = by_slug.get(m, {})
        has, own = row.get("supported_reasoning_levels"), row.get("default_reasoning_level")
        # only the levels coteam can pass (EFFORTS): "ultra" is left out
        efforts = [e for e in EFFORTS["codex"] if any(isinstance(x, dict) and x.get("effort") == e for x in has)] if isinstance(has, list) else None
        return {"id": m, "alias": None, "name": row.get("display_name") or m,
                "effort": effort or (own if isinstance(own, str) else None), "efforts": efforts}

    resolve = {"claude": claude, "codex": codex}
    default = {c: default_model(c) for c in CLIS}
    out = {}
    for cli, built in (("claude", CLAUDE_MODELS), ("codex", slugs)):
        offered = [resolve[cli](m) for m in built]
        for m in mine.get(cli, []):
            if m not in [x["alias"] or x["id"] for x in offered]:  # by what a menu submits: an exact id pins, its alias moves
                offered.append(resolve[cli](m))
        d = default[cli]
        out[cli] = {"models": offered, "default": resolve[cli](d) if d != "default" else None}
    return {"cli": out}


def mcp_available():
    """GET /api/mcp: mcp_known for the team's folder, repo and members' workdirs, as [{name, source}]. claude.ai connectors can't
    be picked one by one (their names have spaces), so they load only when the team picks no list."""
    return [{"name": n, "source": s} for n, s in mcp_known([m["workdir"] for m in roster().values() if isinstance(m, dict) and m.get("workdir")])]


def app_config():
    """GET /api/config: per CLI, on, path ("" = the bare name), installed (with the binary turns would run), model and effort
    for hires that name none ("" = the CLI's default); models: per CLI, the ids the human added; whisper: {bin, model} and
    silero: {python, model} as saved, each with ok, whether /api/transcribe or a Silero voice would run."""
    c = config()
    return {cli: {"on": cli_on(cli), "path": c.get(cli, {}).get("path", ""), "installed": cli_installed(cli),
                  "model": c.get(cli, {}).get("model", ""), "effort": c.get(cli, {}).get("effort", "")} for cli in CLIS} | {"terminal": c.get("terminal", ""), "awake": c.get("awake", "off"),
                                                                     "models": {cli: c.get("models", {}).get(cli, []) for cli in CLIS},
                                                                     **{t: dict.fromkeys(keys, "") | c.get(t, {}) | {"ok": bool(found())}
                                                                        for (t, keys), found in zip(TOOL_PATHS.items(), (whisper, silero))}}


VOICES = {"list": None, "retry": 0.0}  # shortcut: listed once per server, so a newly downloaded voice shows after a restart
SPEAK_MAX = 1000  # characters, as a spoken summary is cut at
SAY_TIMEOUT = 10  # seconds
SAY_RETRY = 60  # seconds before a failed listing is tried again
# shortcut: one `say` at a time, and a request still queued renders though its page has gone (a page plays one at a time);
# a pool, or a check for that, if it is felt
# shortcut: a render running when the server exits isn't stopped (`say` ends by itself in seconds) and may leave its temp
# folder; track the child as AWAKE does if that matters
SAY_LOCK = threading.Lock()


def say_bin():
    """macOS `say`, or None where there is none. COTEAM_SAY (tests) stands in for it."""
    return os.environ.get("COTEAM_SAY") or ("/usr/bin/say" if sys.platform == "darwin" else None)


def voices():
    """[{name, lang}] of the voices `say` has, the downloaded ones WebKit hides from the page included, then Silero's if set up."""
    if VOICES["list"] is None:  # a cached list needs no lock, which a render holds
        with SAY_LOCK:
            if VOICES["list"] is None and say_bin() and time.monotonic() >= VOICES["retry"]:
                try:
                    out = subprocess.run([say_bin(), "-v", "?"], stdin=subprocess.DEVNULL, capture_output=True, timeout=SAY_TIMEOUT, check=True).stdout
                except (OSError, subprocess.SubprocessError):
                    VOICES["retry"] = time.monotonic() + SAY_RETRY
                else:
                    # "Eddy (German (Germany)) de_DE    # Hallo!": a long name leaves one space before the locale; some are listed twice
                    found = re.findall(r"^(.+?)[ \t]+([a-z]{2,3}[_-]\w+)[ \t]+#", out.decode("utf-8", "replace"), re.M)
                    VOICES["list"] = [{"name": n, "lang": lang} for n, lang in dict(found).items()]
    return (VOICES["list"] or []) + ([{"name": SILERO + v, "lang": "ru_RU"} for v in SILERO_VOICES] if silero() else [])


def speak(voice, text):
    """(audio, its content type) of `text` read by `voice`, for the page to play: a macOS voice as AAC (.m4a), a Silero one as WAV."""
    if voice not in [v["name"] for v in voices()]:  # say itself exits 0 for a voice it doesn't have
        raise Err("no such voice")
    if not isinstance(text, str) or not text.strip() or len(text) > SPEAK_MAX:
        raise Err(f"text must be 1 to {SPEAK_MAX} characters")
    if voice.startswith(SILERO):
        return silero_speak(voice[len(SILERO):], text), "audio/wav"
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "a.m4a")
        try:
            # text on stdin, so it can't be an option; "[[slnc 60000]]" and the like are commands to say, so break them up
            if not SAY_LOCK.acquire(timeout=SAY_TIMEOUT):  # not forever: each waiter holds a thread and a socket
                raise Err("busy: another answer is being spoken")
            try:
                subprocess.run([say_bin(), "-v", voice, "-o", out, "--file-format=m4af", "--data-format=aac", "-f", "-"],
                               input=re.sub(r"\[(?=\[)", "[ ", text).encode(), capture_output=True, timeout=SAY_TIMEOUT, check=True)
            finally:
                SAY_LOCK.release()
            audio = Path(out).read_bytes()
        except (OSError, subprocess.SubprocessError) as e:
            raise Err(f"say failed: {type(e).__name__}") from None
    if not audio:  # an empty 200 would play as silence and keep the page from falling back
        raise Err("say wrote no audio")
    return audio, "audio/mp4"


SILERO = "Silero "  # what its voices are named with in /api/voices
# the speakers every listed v5_*_ru model has; shortcut: eugene (not in v5_4_ru) is left out, ask the model if it is missed
SILERO_VOICES = ("xenia", "baya", "aidar", "kseniya")
SILERO_TIMEOUT = 60  # seconds: a run takes about 2, the first after a reboot more
SILERO_CHUNK = 500  # characters a call: the model refuses somewhere past 1000
# shortcut: one run at a time and each loads the model (about 2 s, 1 GB); a process kept loaded if that is felt. As whisper,
# a run going on when the server exits isn't stopped
SILERO_LOCK = threading.Lock()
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
    return [c for s in sentences for c in textwrap.wrap(s, SILERO_CHUNK) if re.search("[а-яё]", c)]


def silero():
    """(python, model) for the Silero voices, None unless both are there."""
    c = config().get("silero", {})
    python, model = c.get("python", ""), c.get("model", "")
    return (python, model) if os.path.isfile(python) and os.access(python, os.X_OK) and os.path.isfile(model) else None


def silero_speak(speaker, text):
    """`text` read by Silero's `speaker`, as a WAV."""
    found, chunks = silero(), silero_chunks(text)
    if not found:
        raise Err("silero is not set up: see Settings")
    if not chunks:
        raise Err("nothing to say")
    if not SILERO_LOCK.acquire(timeout=SAY_TIMEOUT):
        raise Err("busy: another answer is being spoken")
    try:
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "a.wav")
            run_group([found[0], "-I", "-c", SILERO_PY, found[1], speaker, out], SILERO_TIMEOUT, "\n".join(chunks).encode("utf-8", "replace"))
            audio = Path(out).read_bytes()
    except (OSError, subprocess.SubprocessError) as e:
        raise Err(f"silero failed: {type(e).__name__}") from None
    finally:
        SILERO_LOCK.release()
    if len(audio) <= 44:  # nothing, or the header `wave` writes with no frames: it would play as silence, with no fallback
        raise Err("silero wrote no audio")
    return audio


def run_group(argv, timeout, stdin=None):
    """argv's stdout (`stdin`: bytes to give it), in a process group of its own, so the timeout kills a wrapper's workers too."""
    with subprocess.Popen(argv, stdin=subprocess.DEVNULL if stdin is None else subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, start_new_session=True) as p:
        try:
            out = p.communicate(stdin, timeout=timeout)[0]
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            raise  # leaving the block waits for it
    if p.returncode:
        raise subprocess.CalledProcessError(p.returncode, argv[0])
    return out


WHISPER_TIMEOUT = 60  # seconds
WHISPER_PROMPT_MAX = 500
# shortcut: one run at a time (a model takes gigabytes) and it loads the model each time; whisper-server if the second or so is
# felt. A run going on when the server exits isn't stopped (in its own group, Ctrl-C doesn't reach it: a hung one stays) and
# may leave its temp folder; track the child as AWAKE does if that matters
WHISPER_LOCK = threading.Lock()


def whisper():
    """(binary, model) for transcribe, None unless both are there. The binary is COTEAM_WHISPER (tests), else the config's,
    else whisper-cli, looked up as a CLI's is."""
    c = config().get("whisper", {})
    exe = shutil.which(os.environ.get("COTEAM_WHISPER") or c.get("bin") or "whisper-cli", path=turn_path())
    model = c.get("model", "")
    return (exe, model) if exe and os.path.isfile(model) else None


# [BLANK_AUDIO], [ Silence ], (музыка): what whisper prints where nobody speaks. Only standing alone: not f(x) or a[0]
# shortcut: words whisper puts in brackets of their own go too; list the markers if that loses speech
NON_SPEECH = re.compile(r"(?<!\S)(?:\[[^\[\]]*\]|\([^()]*\))(?!\S)")


def transcribe(audio, lang, prompt=None):
    """The words in `audio` (a base64 WAV), by whisper.cpp on this machine; "" if there are none."""
    found = whisper()
    if not found:
        raise Err("whisper is not set up: see Settings")
    if not isinstance(lang, str) or not re.fullmatch(r"[A-Za-z]{2,3}(-[A-Za-z0-9]+)*", lang):
        raise Err("lang must be a language tag like ru-RU")
    if prompt is not None and (not isinstance(prompt, str) or len(prompt) > WHISPER_PROMPT_MAX):
        raise Err(f"prompt must be text of at most {WHISPER_PROMPT_MAX} characters")
    if not WHISPER_LOCK.acquire(blocking=False):  # no queue: a waiting request would hold its recording
        raise Err("busy: another recording is being transcribed")
    try:
        try:
            wav = base64.b64decode(audio, validate=True)
        except (TypeError, ValueError):
            raise Err("audio must be base64") from None
        if wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
            raise Err("audio must be a WAV file")
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "a.wav")
            try:
                Path(f).write_bytes(wav)
                out = run_group([found[0], "-m", found[1], "-l", lang.split("-")[0].lower(), "-nt", "-np",
                                 *(["--prompt", prompt] if prompt else []), "-f", f], WHISPER_TIMEOUT)
            except (OSError, subprocess.SubprocessError) as e:
                raise Err(f"whisper failed: {type(e).__name__}") from None
    finally:
        WHISPER_LOCK.release()
    return " ".join(NON_SPEECH.sub("", out.decode("utf-8", "replace")).split())


AWAKE = {"proc": None, "logged": False}  # the `coteam ui` process's one keep-awake child


def awake_cmd():
    """The command that blocks idle system sleep for as long as this process lives, or None where there is none.
    COTEAM_CAFFEINATE (tests) stands in for caffeinate."""
    fake, me = os.environ.get("COTEAM_CAFFEINATE"), str(os.getpid())
    if fake or sys.platform == "darwin":
        return [fake or "/usr/bin/caffeinate", "-i", "-w", me]
    exe = sys.platform.startswith("linux") and shutil.which("systemd-inhibit")
    # tail ends when the server does, even after a crash; `sleep infinity` would hold the computer awake until reboot
    return [exe, "--what=idle", "--who=coteam", "--why=coteam is running", "tail", f"--pid={me}", "-f", "/dev/null"] if exe else None


def awake_active():
    return bool(AWAKE["proc"]) and AWAKE["proc"].poll() is None  # poll() also reaps one that died


def awake_status():
    return {"mode": config().get("awake", "off"), "active": awake_active(), "supported": awake_cmd() is not None}


def awake_failed(why):
    if not AWAKE["logged"]:  # once until it is no longer wanted: the server retries every tick
        print(f"keep awake: {why}", flush=True)
        AWAKE["logged"] = True


def stop_awake():
    proc, AWAKE["proc"] = AWAKE["proc"], None
    if proc is None:
        return
    if proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGKILL)  # its group: systemd-inhibit's command would outlive it
        except OSError:
            pass
    proc.wait()


def anyone_working():
    for t in teams():
        try:
            use_team(t["id"])  # archived since teams() listed it: Err, go on
            if any(busy(n) for n in roster()):
                return True
        except (Err, ValueError, OSError, TypeError):  # an unreadable team: quietly, this runs every tick
            pass
    return False


def keep_awake():
    """Start or stop the keep-awake child as the `awake` setting wants it now. Never raises: the server loop calls it."""
    try:
        mode = config().get("awake", "off")
        want = mode == "on" or mode == "agent" and anyone_working()
        if not want:
            AWAKE["logged"] = False
            return stop_awake()
        if awake_active():
            return
        if AWAKE["proc"] is not None:
            awake_failed(f"stopped by itself (exit {AWAKE['proc'].returncode})")
        cmd = awake_cmd()
        if cmd:
            AWAKE["proc"] = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                             start_new_session=True)
    except Exception as e:  # never take the server down
        awake_failed(f"{type(e).__name__}: {e}")


def save_config(changes):
    """POST /api/config: {cli: {on?, path?, model?, effort?}, terminal?, awake?, models?: {cli: [id]}, whisper?: {bin?, model?}, silero?: {python?, model?}},
    any subset; checked whole, then only the given keys are saved (a CLI's model list is replaced)."""
    term = changes.get("terminal", False) if isinstance(changes, dict) else False  # False: not given (null is refused below)
    awake = None
    if isinstance(changes, dict) and "awake" in changes:
        awake = changes["awake"]
        if awake not in AWAKE_MODES:
            raise Err(f"unknown awake mode {awake!r}; one of {', '.join(AWAKE_MODES)}")
    mine = {}
    if isinstance(changes, dict) and "models" in changes:
        mine = changes["models"]
        if not (isinstance(mine, dict) and all(cli in CLIS and isinstance(v, list) and all(isinstance(x, str) and MODEL.fullmatch(x) and x != "default" for x in v)
                                               for cli, v in mine.items())):
            raise Err("models must be {cli: [model ids]}, an id being letters, digits and . : / [ ] _ -, at most 80, and not 'default'")
    tools = {}
    for t, keys in TOOL_PATHS.items():
        if isinstance(changes, dict) and t in changes:
            tools[t] = v = changes[t]
            if not (isinstance(v, dict) and all(k in keys and tool_path(k, x) for k, x in v.items())):
                first = "an absolute path or a bare name" if keys[0] == "bin" else "an absolute path"
                raise Err(f"{t} must be {{{', '.join(keys)}}}: {keys[0]} {first}, model an absolute path; empty clears")
    if isinstance(changes, dict):
        changes = {k: v for k, v in changes.items() if k not in ("terminal", "awake", "models", *TOOL_PATHS)}
    if not isinstance(changes, dict) or not all(cli in CLIS and isinstance(v, dict) for cli, v in changes.items()):
        raise Err(f"expected {{cli: {{on, path, model, effort}}, terminal}} with cli one of {', '.join(CLIS)}")
    if term is not False and term != "" and term not in TERMINALS:
        raise Err(f"unknown terminal {term!r}; one of {', '.join(TERMINALS)}, or empty for Auto")
    for cli, v in changes.items():
        for k, x in v.items():
            if k == "on" and not isinstance(x, bool):
                raise Err(f"{cli} on must be true or false")
            if k == "path" and not good_path(x):
                raise Err(f"bad {cli} path: give an absolute path or a bare name")
            if k == "model" and x != "" and not (isinstance(x, str) and MODEL.fullmatch(x)):  # what hire takes
                raise Err(f"unknown {cli} model {x!r}")
            if k == "effort" and x != "" and x not in EFFORTS[cli]:
                raise Err(f"unknown {cli} effort {x!r}")
            if k not in ("on", "path", "model", "effort"):
                raise Err(f"unknown setting {cli}.{k}")
    with locked(None, block=False, wait=5, at=core.ROOT / "config.json.lock") as ok:  # two servers can share a root
        if not ok:
            raise Err("the app settings are being saved elsewhere; try again")
        c = config()
        for cli, v in changes.items():
            c[cli] = {**c.get(cli, {}), **v}
        if term is not False:
            c = {k: x for k, x in c.items() if k != "terminal"} | ({"terminal": term} if term else {})
        if awake:
            c["awake"] = awake
        if mine:
            c["models"] = {**c.get("models", {}), **{cli: list(dict.fromkeys(v)) for cli, v in mine.items()}}
        for t, v in tools.items():
            c[t] = {**c.get(t, {}), **v}
        write_json(core.ROOT / "config.json", c, indent=2)  # tmp + rename, the tmp only ever written under the lock
    return app_config()


def commands(name):
    """Slash commands (skills included) a Claude member's session can run, as its last turn's init event listed them;
    [] before a first turn, and for Codex. Nothing is started to find out: a CLI run outside a turn would skip the team's sandbox."""
    if archived(core.HOME) or roster().get(check_name(name), {}).get("state") == "fired":  # no composer; archived also covers a half-done restore
        return []
    if member(name).get("cli", "claude") != "claude":
        return []
    try:
        got = json.loads(read("logs", f"{name}.commands.json"))
    except (OSError, ValueError, RecursionError):
        return []
    return [c for c in got if isinstance(c, str)] if isinstance(got, list) else []  # the member can write the file


def background(name):
    """Background tasks of a running turn; a file left by a crash counts for nothing once the member isn't busy."""
    return bg_tasks(name) if busy(name) else []


DRAFT_MAX = 256 * 1024  # bytes of the draft file read: the 20000 characters it holds, even all emoji (12 bytes each as json.dumps escapes them); a longer file is the member's, not coteam's


def draft(name, topic=None):
    """The answer a running turn is writing so far ({text, ts}), or None; topic: only if the turn is in it. Only while the CLI's pid file exists: a draft left by a
    crash can't show in the moment between a new drainer taking the run lock and its turn clearing it."""
    if not busy(name) or read_pid(run_file(f"{name}.pid")) is None:
        return None
    try:
        with open_safe(path("logs", f"{name}.draft.json"), "rb") as f:
            raw = f.read(DRAFT_MAX + 1)
        d = json.loads(raw) if len(raw) <= DRAFT_MAX else None
        ok = isinstance(d["text"], str) and isinstance(d["ts"], str) and len(d["ts"]) <= 64  # the member can write it
        # the file's own topic and turn id: the next turn may have started, and a move since the draft began puts it elsewhere
        return {"text": d["text"][-20000:], "ts": d["ts"]} if ok and (not topic or eff_topic(d, read_moves(name)) == topic) else None
    except (OSError, Err, ValueError, KeyError, TypeError, RecursionError):  # a deeply nested file overflows the parser's stack
        return None


def plan(name):
    """The running turn's checklist ([] if none), under the same conditions as draft(): a left-over file counts for nothing."""
    if not busy(name) or read_pid(run_file(f"{name}.pid")) is None:
        return []
    try:
        with open_safe(path("logs", f"{name}.plan.json"), "rb") as f:
            raw = f.read(DRAFT_MAX + 1)  # 100 steps of 200 characters fit, even all emoji
        return plan_steps((s.get("text"), s.get("status")) for s in json.loads(raw)) if len(raw) <= DRAFT_MAX else []  # the member can write it
    except (OSError, Err, ValueError, TypeError, AttributeError, RecursionError):
        return []


def out_tokens(name, m):
    """Output tokens the running turn has generated, or None (not working, nothing from the model yet, Codex). Like plan(),
    only with a CLI on record, and shape-checked: the member can write the file."""
    if m.get("cli", "claude") != "claude" or not busy(name) or read_pid(run_file(f"{name}.pid")) is None:
        return None
    try:
        with open_safe(path("logs", f"{name}.tokens.json"), "rb") as f:
            n = json.loads(f.read(64))
    except (OSError, Err, ValueError, RecursionError):
        return None
    return n if type(n) is int and 0 <= n < 10 ** 12 else None


def compacting(name, m):
    """When the running turn's compaction began (ISO time), or None: no compaction, not working, Codex. Like out_tokens(),
    only with a CLI on record, and shape-checked: the member can write the file."""
    if m.get("cli", "claude") != "claude" or not busy(name) or read_pid(run_file(f"{name}.pid")) is None:
        return None
    try:
        with open_safe(path("logs", f"{name}.compacting.json"), "rb") as f:
            t = json.loads(f.read(100))
    except (OSError, Err, ValueError, RecursionError):
        return None
    try:
        datetime.strptime(t, "%Y-%m-%dT%H:%M:%S+00:00")  # what now() writes, and a real date
    except (TypeError, ValueError):
        return None
    return t


TAIL_BYTES = 16384
TMP_ROOT = []  # [path, fd] of the CLI's temp root, resolved and opened once: a later swap of that path can't move bg_tail's walk
ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|[ -/]*[0-~])|[\x00-\x08\x0b-\x1f\x7f]")  # CSI, OSC, other escapes, control chars but \t \n


def bg_tail(name, task_id):
    """The last lines of a running background Bash command's output file. The member can write background.json, so the
    file is found from coteam's own state, the way Claude Code places it (real runs and its code, Nov 2026):
    realpath(CLAUDE_CODE_TMPDIR or /tmp)/claude-<uid>/<slug of the workdir>/<session id>/tasks/<id>.output, walked below
    that prefix without following symlinks, a plain file; the recorded path must be that one. At most TAIL_BYTES of it."""
    m = member(name)
    out = next((t.get("out") for t in background(name) if t.get("id") == task_id and task_id), None)
    if not isinstance(out, str):
        raise Err("that background task isn't running any more")
    # shortcut: the server's own CLAUDE_CODE_TMPDIR, while the CLI gets its drainer's (a `coteam say` passes its caller's on), and no
    # tail for a workdir over 200 characters (Claude adds a hash) or Claude's short-temp-dirs variant; read where the CLI says if those matter
    sid, slug = str(m.get("session_id")), re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(m["workdir"]))
    if not TMP_ROOT:
        try:
            p = os.path.realpath(os.environ.get("CLAUDE_CODE_TMPDIR") or "/tmp")
            TMP_ROOT[:] = [p, os.open(p, os.O_RDONLY | os.O_DIRECTORY)]
        except OSError:
            raise Err("can't read that task's output") from None
    prefix, root = TMP_ROOT
    parts = [f"claude-{os.getuid()}", slug, sid, "tasks", f"{task_id}.output"]
    if not re.fullmatch(r"[\w-]+", task_id) or not re.fullmatch(r"[\w-]+", sid) or len(slug) > 200 or out != os.path.join(prefix, *parts):
        raise Err("that task's output isn't in the CLI's tasks folder")
    try:
        fd = os.dup(root)
    except OSError:
        raise Err("can't read that task's output") from None
    try:
        for part in parts[:-1]:
            nfd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = nfd
        f = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)  # nonblock: a fifo must not hang the server
    except OSError:
        raise Err("can't read that task's output") from None
    finally:
        os.close(fd)
    with os.fdopen(f, "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:  # a hard link would show a file from elsewhere
            raise Err("can't read that task's output")
        f.seek(max(0, st.st_size - TAIL_BYTES))
        data = f.read(TAIL_BYTES)
    lines = data.decode(errors="replace").replace("\r\n", "\n").split("\n")
    if st.st_size > TAIL_BYTES:
        lines = lines[1:]  # cut mid-line
    lines = [ANSI.sub("", ln.split("\r")[-1]) for ln in lines]  # a progress bar redraws its line after \r: keep the last
    while lines and not lines[-1].strip():
        lines.pop()
    return {"text": "\n".join(lines[-15:])}


def subagents(tasks):
    return sum(bool(t.get("agent")) for t in tasks)


def status_mtime(name):
    """When the status file was written (None: no file): the age of a stale "working" line, and the time of the lead's "Needs you" item."""
    try:
        return datetime.fromtimestamp(path("status", f"{name}.md").stat().st_mtime, timezone.utc).isoformat(timespec="seconds")  # like a log ts: the page sorts them as text
    except OSError:
        return None


def last_worked(name, entries):
    """When the member last worked: its newest line that a turn itself wrote. Not an incoming message (it may be the member's
    own, logged before the CLI starts), nor a coteam line (a member may be named coteam; "last" counts those too)."""
    # shortcut: null once later lines push those out of the log tail; a self-sent message logged before the mark still counts
    return next((e["ts"] for e in reversed(entries) if e["from"] == name and e["kind"] in ("msg", "tool", "result") and not e.get("incoming")), None)


def moves_gen(name):
    """Changes whenever a turn of this member's chat is moved to another topic, so the open chat knows to read its log again."""
    try:
        return os.lstat(run_file(f"{name}.moves.json")).st_mtime_ns
    except OSError:
        return 0


def members():
    """Everyone the team has had, fired ones too (state, fired_at), so their chats stay readable; the page filters."""
    r, gone = hued_roster(), archived(core.HOME)  # the overview has no rows for an archived team's chat: its "worked" comes from here
    topics = read_topics()
    return [{"name": n, "display": m.get("display", n), "cli": m.get("cli", "claude"),
             "model": m.get("model") or m.get("last_model") or default_model(m.get("cli", "claude")), "ran": m.get("last_model"), "effort": m.get("effort"), "permanent": bool(m.get("permanent")), "voice": m.get("voice") is True,  # transitional: the old page's button; remove with POST /api/voice
             "icon": icon_of(n, m, read("roles", f"{n}.md")), "hue": m["hue"], "busy": on and busy(n), "turn": read_pid(run_file(f"{n}.pid")) if on else None, "background": bg, "draft": draft(n) if on else None, "plan": plan(n) if on else [], "out_tokens": out_tokens(n, m) if on else None, "compacting": compacting(n, m) if on else None, "subagents": subagents(bg), "queued": queued(n) if on else 0, "topics": topic_marks(n, on, topics), "moves": moves_gen(n), "answers": log_marks(n)[1].get(None, []) if on and not gone else [], "role": read("roles", f"{n}.md"),
             "status": read("status", f"{n}.md"), "status_ts": status_mtime(n), "groups": m["groups"], "repo": m["repo"], "workdir": m["workdir"], "branch": m.get("branch"),
             "suggestion": m.get("suggestion", ""), "context": context_use(m) if on else None, "state": m["state"], "fired_at": m.get("fired_at"),
             "worked": last_worked(n, tail(path("logs", f"{n}.jsonl"))) if gone else None}
            for n, m in r.items() for on in [m["state"] == "active"] for bg in [background(n) if on else []]]  # a fired member is only read: skip the costly per-member reads


def is_entry(e):  # what the page and the overview need from a log line; anything else is skipped
    return isinstance(e, dict) and all(isinstance(e.get(k), str) for k in ("ts", "from", "kind", "text"))


MARKS = {}  # log path -> (what stat said, last, answers): an unchanged log isn't reread on each members poll
ANSWERS = 20  # answer times kept per topic, and with none; the page shows a longer unread count as "20+"


def starts_turn(e, name):
    """Whether a line of name's log is what a turn answers: marked `incoming`; in logs from before the mark, a reply or
    someone else's message."""
    return bool(e.get("incoming")) or e["kind"] == "reply" or e["kind"] == "msg" and e["from"] != name


TURN_IN_LINE = re.compile(r'"turn": "([0-9a-f]{12})"')  # as log() writes it


def log_marks(name):
    """({topic: time of its last log line}, {topic: times of its latest answers, newest first}). Under None: the answers
    with no topic, which count as the tree's badge does (unreadForYou, app.js): any of the lead's, else those of turns the
    human started (a result's `to` is "you" after a member's reply too)."""
    p = path("logs", f"{name}.jsonl")
    try:
        st = os.lstat(p)  # before the read: a line added in between changes it, so the next poll reads again
        key = (st.st_ino, st.st_size, st.st_mtime_ns, moves_gen(name))  # a turn moved to another topic counts there
        if p in MARKS and MARKS[p][0] == key:
            return MARKS[p][1:]
        moves = read_moves(name)
        text = read("logs", f"{name}.jsonl", strict=True)  # a failed read isn't remembered
    except (OSError, Err):
        return {}, {}
    last, answers, asker = {}, {}, "you"  # asker: whose line started the turn; unknown counts as the human
    # shortcut: a changed log is reread whole, for every active member; keep the times apart if logs get big
    for line in text.splitlines():
        if not any(word in line for word in ('"topic"', '"turn"', '"result"', '"incoming"', '"msg"', '"reply"')):  # tool lines are most of a log
            continue
        try:
            e = log_entry(line)
        except ValueError:
            continue
        if not is_entry(e):
            continue
        if starts_turn(e, name):
            asker = e["from"]
        if e.get("topic") is not None and not topic_id(e["topic"]) and e.get("turn") not in moves:
            continue
        topic = eff_topic(e, moves)
        if topic:
            last[topic] = e["ts"]
        if e["kind"] == "result" and (e.get("to") == "you" and (topic or asker == "you") or not topic and name == "lead"):
            times = answers.setdefault(topic, [])
            times.insert(0, e["ts"])
            del times[ANSWERS:]
    MARKS[p] = key, last, answers
    return last, answers


def topic_marks(name, on, topics):
    """The member's topics, each with what its tab is marked by: the time of its last log line, of its last answer to the
    human and of those before it (the page counts the ones it hasn't seen), how many messages wait in it, and whether the
    running turn is in it."""
    mine = [t for t in topics if t["member"] == name]
    if not mine:
        return []
    last, answers = log_marks(name)
    moves = read_moves(name) if on else {}
    waiting = Counter(line_topic(l, moves) for l in read("queue", f"{name}.jsonl").splitlines()) if on else {}
    running = turn_topic(name) if on and busy(name) and read_pid(run_file(f"{name}.pid")) else None
    return [{**t, "last": last.get(t["id"], t["created"]), "answered": answers.get(t["id"], [None])[0], "answers": answers.get(t["id"], []), "queued": waiting.get(t["id"], 0),
             "running": running == t["id"]} for t in mine]


def read_log(name, after, limit=0, before=None, topic=None):
    """Log lines after `after`; or, with a limit, the last `limit` lines before line `before` (default: the end).
    `start` is the first line returned: the page knows there are older ones while it is above 0. topic: that topic's
    entries only; the limit then counts entries, and `start` is 0 once there are no older ones of that topic."""
    check_name(name)
    if topic is not None and not topic_id(topic):
        raise Err("bad topic id")
    lines = read("logs", f"{name}.jsonl", strip=False).split("\n")[:-1]  # drop a partly written last line; it is picked up next poll
    # shortcut: rereads the whole log on every poll; tail by byte offset if logs get big
    end = len(lines) if before is None else max(0, min(before, len(lines)))
    start = after if limit <= 0 else 0 if topic else max(0, end - limit)
    entries, at = [], []
    moves = read_moves(name)
    into = {t for t, m in moves.items() if m["topic"] == topic} if topic else ()  # the turns moved into this topic
    for i, line in enumerate(lines[start:end], start):
        if topic and topic not in line and not into.intersection(TURN_IN_LINE.findall(line)):  # not worth parsing
            continue
        try:
            e = log_entry(line)
        except ValueError:  # one bad line must not break every poll; next still counts it
            continue
        if not is_entry(e) or e["kind"] == "result":  # result: the feed's mark, the text is in the chat already
            continue
        mv, was = moves.get(e.get("turn")), topic_id(e.get("topic"))
        now_in = eff_topic(e, moves)
        if mv:  # the turn was moved: where it is now; the incoming line also says by whom and from where
            e.pop("topic", None)
            e.update(topic_tag(now_in))
            if e.get("incoming") and now_in != was:
                e["filed"] = {"by": mv["by"], "from": was, "to": now_in}
        if topic and was == topic and now_in != topic and e.get("incoming") and mv:  # moved away: the line alone, for the page to link on
            e.pop("filed", None)
            e["moved"] = {"to": now_in, "by": mv["by"]}
            now_in = topic
        if not topic or now_in == topic:
            # shortcut: members write their logs and queues, so one can forge `voice` here (spoken) or `page` there
            # (asks for a summary); if that matters, keep page marks and summaries in the run folder
            if not isinstance(e.get("voice", ""), str):  # members write their logs; the page speaks it
                del e["voice"]
            entries.append(e)
            at.append(i)
    if topic and limit > 0:
        start = at[-limit] if len(at) > limit else 0
        entries = entries[-limit:]
    out = {"entries": entries, "next": len(lines), "start": start}
    if before is None:  # the first load and the tail poll, not Show older: the draft is read after the entries, and run_turn drops it before it logs the full answer, so a snapshot may have neither but never both
        out["draft"] = draft(name, topic)
    return out


SEARCH_MAX = 50  # hits in one reply


def search_log(name, q):
    """The messages in a member's whole chat log that contain q, ignoring case: at most SEARCH_MAX, newest first."""
    check_name(name)
    q = q.strip()
    if len(q) < 2:
        raise Err("search for at least 2 characters")
    q, hits, found = q.casefold(), deque(maxlen=SEARCH_MAX), 0
    try:
        with open_safe(path("logs", f"{name}.jsonl"), "r") as f:
            for line in f:  # shortcut: parses the whole log on each search; keep an index if logs get big
                if not line.endswith("\n"):  # partly written: read_log drops it too, so the page couldn't jump to it
                    break
                try:
                    e = log_entry(line)
                except ValueError:
                    continue
                if is_entry(e) and e["kind"] in ("msg", "reply", "error", "event") and q in e["text"].casefold():
                    hits.append({k: e[k] for k in ("ts", "from", "kind", "text")})
                    found += 1
    except (OSError, Err):  # missing or not a plain file: no log, as read() takes it
        pass
    return {"hits": list(hits)[::-1], "more": found > SEARCH_MAX}


MAX_PINS = 50  # per member; at the limit a new pin is refused until one is unpinned


def read_pins(name, strict=False):
    """The member's pins. The member can write the file, so only well-shaped ones are served (no NaN or nesting reaches the
    page). strict (set_pin): a damaged, blank or unreadable file fails instead, so it isn't written over."""
    check_name(name)
    text = read("pins", f"{name}.json", strip=not strict, strict=strict)
    try:
        # read() says "" for a missing file and for an empty one; strict takes an empty one as damaged, not as "no pins yet"
        got = json.loads(text) if text or strict and os.path.lexists(path("pins", f"{name}.json")) else []
    except (ValueError, RecursionError):
        got = None
    pins = [p for p in got if isinstance(p, dict) and set(p) == {"key", "who", "ts", "text"} and all(isinstance(v, str) for v in p.values())] if isinstance(got, list) else []
    if strict and (not isinstance(got, list) or len(pins) != len(got)):
        raise ValueError(f"pins/{name}.json is damaged: fix or delete it")
    return pins


def set_pin(name, key, who, ts, text, on):
    """Pin (or unpin) one message of a member's chat. The page's key for a message is ts|from|hash(text); the snippet is kept so a
    pin outlives its message. Only the page's server reads this file: no member turn touches it."""
    member(name)
    if not key or len(key) > 200:
        raise Err("bad message key")
    with locked(f"{name}.pins"):
        pins = [p for p in read_pins(name, strict=True) if p["key"] != key]
        if on:
            if len(pins) >= MAX_PINS:
                raise Err(f"{MAX_PINS} pins is the most; unpin one first")
            pins.append({"key": key, "who": who[:50], "ts": ts[:40], "text": " ".join(text.split())[:200]})
        os.close(dir_fd(path("pins"), make=True))
        write_json(path("pins", f"{name}.json"), pins)
    return pins


def usage():
    info = team_info(core.HOME)
    return {**read_usage(), "cap_usd": info.get("cap_usd"), "cap_tokens": info.get("cap_tokens")}


def usage_rows(strict=False):
    """usage.jsonl rows with cost_usd made per turn. Claude's figure is the session's running total, so a turn
    costs the rise over that session's previous figure (a rehired name starts a new session); a lower figure counts whole.
    Codex's tokens are running totals too (Claude's are per turn), handled the same way.
    Rows without a session id (older ones) are tracked per member.
    A Codex row gets cost_usd from CODEX_PRICES (API list price, so dollar caps count Codex too); `estimate` marks a
    guess: an older row without cached tokens (all input priced in full) or one whose model is read from the roster."""
    # shortcut: rereads usage.jsonl on every poll; keep running totals if it gets big
    last, prior, rows = {}, {}, []
    try:
        ros = roster()
    except (ValueError, OSError, KeyError, TypeError, AttributeError):
        ros = {}
    lines = read("usage.jsonl", strict=strict).splitlines()
    for line in lines:
        try:
            u = json.loads(line)
        except ValueError:
            continue  # a line still being written
        sid, old = u.get("session"), prior.get(u["member"], 0) is None
        prior[u["member"]] = sid
        base = lambda k: (u["member"], sid, k) in last or bool(sid and old and (u["member"], None, k) in last)  # noqa: E731
        # the first cached figure after rows without one may hold those rows' cached tokens too
        unknown = u.get("cli") == "codex" and u.get("tokens_cached") is not None and not base("tokens_cached") and base("tokens_in")
        for k in ("cost_usd", "tokens_in", "tokens_cached", "tokens_out") if u.get("cli") == "codex" else ("cost_usd",):
            c, key = u.get(k), (u["member"], sid, k)
            prev = last.get(key, 0)
            if key not in last and sid and old:
                prev = last.get((u["member"], None, k), 0)  # first row with a session id continues the member's older, session-less figure
            if c is not None:
                # a backfill holds earlier turns' amount: count it whole, and it joins the running total
                u[k] = c if u.get("backfill") else (c - prev if c >= prev else c)
                last[key] = prev + c if u.get("backfill") else c
        if u.get("cli") == "codex" and u.get("cost_usd") is None:
            m = ros.get(u["member"]) or {}
            model = u.get("model") or m.get("price_model") or m.get("model") or m.get("last_model") or default_model("codex")
            if model in CODEX_PRICES:
                p_in, p_cached, p_out = CODEX_PRICES[model]
                n_in = u.get("tokens_in") or 0
                cached = min(u.get("tokens_cached") or 0, n_in)  # a session that began before this field can overshoot once
                u["cost_usd"] = ((n_in - cached) * p_in + cached * p_cached + (u.get("tokens_out") or 0) * p_out) / 1e6
                u["estimate"] = u.get("tokens_cached") is None or unknown or not u.get("model") or bool(u.get("model_guess"))
        rows.append(u)
    return rows


def read_usage(strict=False):
    """Spend per member and for the whole team, fired members included (strict: Err for an unreadable ledger)."""
    total, by = {"cost_usd": 0.0, "tokens_in": 0, "tokens_out": 0, "turns": 0, "estimate": False}, {}
    for u in usage_rows(strict):
        for t in (total, by.setdefault(u["member"], dict.fromkeys(total, 0))):
            t["turns"] += u.get("turns", 1)  # a backfill line stands for several earlier turns
            t["estimate"] = bool(t["estimate"] or u.get("estimate"))
            for k in ("cost_usd", "tokens_in", "tokens_out"):
                t[k] += u.get(k) or 0
    return {"total": total, "members": by}


def print_usage():
    u = usage()
    for n, t in sorted(u["members"].items()) + [("TOTAL", u["total"])]:
        print(f"{n:16} {'~' if t['estimate'] else ' '}${t['cost_usd']:8.2f} {t['tokens_in']:>12,} in {t['tokens_out']:>10,} out {t['turns']:>5} turns")
    caps = [f"${u['cap_usd']:.2f}" if u["cap_usd"] is not None else "", f"{u['cap_tokens']:,} tokens" if u["cap_tokens"] is not None else ""]
    if any(caps):
        print(f"spend cap: {' or '.join(c for c in caps if c)}" + (f" (reached: {over_cap()})" if over_cap() else ""))
    print("$ is Claude's API list price for the turns (an estimate on a subscription); Codex's is priced from its tokens (~ includes older turns guessed).")


# --- overview: everything the dashboard, the teams list and the rail show, for all teams at once ----------

DEFAULT_SHARED = "# Shared context for every member"


def tail(p, max_bytes=128 * 1024):
    """The last JSON lines of a log, without reading all of it (the server answers one request at a time)."""
    try:
        with open_safe(p, "rb") as f:
            size = f.seek(0, 2)
            f.seek(max(0, size - max_bytes))
            lines = f.read().decode(errors="replace").split("\n")
    except (Err, OSError):
        return []
    if size > max_bytes:
        lines = lines[1:]  # cut in the middle
    out = []
    for line in lines[:-1]:  # the last one may be half written
        try:
            e = log_entry(line)
        except ValueError:
            continue
        if is_entry(e):
            out.append(e)
    return out


def when(ts):
    try:
        t = datetime.fromisoformat(ts)
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)  # a naive time would break comparisons
    except (TypeError, ValueError):
        return None


def last_step(name, entries):
    """The running turn's latest tool call as one short line ("Bash: npm test"), or None. A file tool shows file names only."""
    for e in reversed(entries):
        if e["kind"] == "tool":
            line = " ".join(e["text"].split())
            tool, sep, rest = line.partition(": ")
            if tool in ("Read", "Edit", "Write", "NotebookEdit", "edit"):  # "edit" is Codex's, with a list
                line = tool + sep + ", ".join(os.path.basename(p) for p in rest.split(", "))
            return line if len(line) <= 80 else line[:79] + "…"
        if e["kind"] == "reply" or e["kind"] == "msg" and e["from"] != name:  # where this turn began
            return None
    return None


def member_view(name, m, now):
    """A member's state for the overview, from their log, status file, queue and run lock."""
    marked = tail(path("logs", f"{name}.jsonl"))
    # shortcut: the mark, like any later tool line, can push an answer of about 128 KB out of the tail (answer: null; the chat has it); read further back if that bites
    entries = [e for e in marked if e["kind"] != "result"]  # the result marks are only for the feed
    status_text = read("status", f"{name}.md")
    status = first_line(status_text)
    working, waiting = busy(name), queued(name)
    last_kind = next((e["kind"] for e in reversed(entries) if e.get("kind") != "tool"), None)
    state = ("working" if working else "queued" if waiting else "failed" if last_kind == "error"
             else "blocked" if status.lower().startswith("blocked") else "done" if status.lower().startswith("done")
             else "idle")
    start, tape = now - timedelta(hours=24), [""] * 48  # half hours, oldest first
    rank = {"": 0, "w": 1, "d": 2, "b": 3}
    for e in entries:
        t = when(e.get("ts"))
        if not t or t < start:
            continue
        cell = min(47, int((t - start).total_seconds() // 1800))
        mark = "b" if e["kind"] == "error" else "d" if e["kind"] == "msg" and e["from"] == name else "w"
        if e["kind"] != "event" and rank[mark] > rank[tape[cell]]:
            tape[cell] = mark
    pick = lambda cond: next(({"ts": e["ts"], "text": e["text"][:400]} for e in reversed(entries) if cond(e)), None)  # noqa: E731
    older = reversed(entries)
    answer = next(({"ts": e["ts"], "text": e["text"][:400]} for e in older if e["kind"] == "msg" and e["from"] == name and not e.get("incoming")), None)
    if answer:
        # who it answered: going on back, the first incoming entry. A turn's own earlier texts are "msg" from name.
        # shortcut: null when that entry is older than the log tail, so the page takes it as for the human (a very long turn's peer reply gets a dot); save the asker with the turn if that happens
        answer["to"] = next((e["from"] for e in older if starts_turn(e, name)), None)
    bg = background(name)
    return {"name": name, "display": m.get("display", name), "cli": m.get("cli", "claude"),
            "model": m.get("model") or m.get("last_model") or default_model(m.get("cli", "claude")), "model_set": m.get("model"), "ran": m.get("last_model"), "effort": m.get("effort"), "permanent": bool(m.get("permanent")),
            "session": session_token(m),  # the page ties a pending CLI switch to it
            "icon": icon_of(name, m, read("roles", f"{name}.md")), "hue": m["hue"], "role": first_line(read("roles", f"{name}.md")), "status": status, "state": state,
            # the page reads the lead's "Needs you:" line from this. shortcut: a line past 2000 characters is missed; send the parsed line if that happens
            "status_text": status_text[:2000] if name == "lead" else "", "status_ts": status_mtime(name),
            "queued": waiting, "subagents": subagents(bg), "bg_running": bool(bg), "bg": sum(not t.get("agent") for t in bg),
            "step": last_step(name, entries) if working else None,
            "plan": plan(name), "out_tokens": out_tokens(name, m), "compacting": compacting(name, m),
            "since": pick(lambda e: e["kind"] in ("msg", "reply") and e["from"] != name) if working else None,
            "answer": answer,
            "error": pick(lambda e: e["kind"] == "error"),
            "blocks": [{"ts": e["ts"], "domain": e["text"].split("\n")[0]} for e in entries if e["kind"] == "block"][-20:],
            "last": entries[-1]["ts"] if entries else None, "tape": tape,
            "worked": last_worked(name, marked),
            "branch": m.get("branch") or ("team folder" if not m.get("repo") else None), "entries": marked}


def log_turns(name, entries, running):
    """A member's turns, oldest first, worked out from their log lines: {start, end, outcome, from, text, sent}, plus
    `to_you` where a result was for the human. An incoming message starts one; nothing marks a good end, so `end` is its
    last line and only a result mark says "done"."""
    turns, cur = [], None
    for e in entries:
        ts, frm, kind, text = e["ts"], e["from"], e["kind"], e["text"]
        if starts_turn(e, name):
            cur = {"start": ts, "end": ts, "outcome": None, "from": frm, "text": first_line(text)[:200], "sent": e.get("sent"), "closed": False}
            turns.append(cur)
            continue
        own = frm == name and kind in ("msg", "tool", "result")
        if cur is None:
            if turns or not own:
                continue
            # the start is further back than the tail, or in a log since rotated: unknown
            cur = {"start": None, "end": ts, "outcome": None, "from": None, "text": None, "closed": False}
            turns.append(cur)
        if cur["closed"]:
            continue
        if own:
            cur["end"] = ts
            if kind == "result":
                cur["outcome"] = "done"
                if e.get("to") == "you":
                    cur["to_you"] = True
        elif frm != "coteam":
            continue
        elif kind == "event" and (text.startswith("stopped by ") or text == "stopped: app closed"):
            cur.update(end=ts, outcome="stopped", closed=True)
        elif kind == "error":
            if "the message is back in the queue" in text:  # it never ran; the retry logs it again
                turns.pop()
                cur = None
            elif text.startswith("turn failed"):
                cur.update(end=ts, outcome="failed", closed=True)
            elif text.startswith(("a later result failed", "process ended with exit")):
                cur.update(end=ts, outcome="failed")
        elif kind == "block":
            cur["end"] = ts
        elif kind == "event" and text.startswith("context compacted"):
            cur["end"] = ts
            if cur["text"] == "/compact":  # its answer is this line: the CLI's result is empty, so no mark
                cur["outcome"] = "done"
    if running and turns and not turns[-1]["closed"]:
        turns[-1].update(end=None, outcome=None)
    return [{**{k: t.get(k) for k in ("start", "end", "outcome", "from", "text", "sent")}, **({"to_you": True} if t.get("to_you") else {})} for t in turns]


def live(since=None):
    """Every team's turns and member-to-member messages since `since` (epoch seconds, or minutes back; default 60), for
    the Live page. Worked out from the log tails on read: nothing is recorded for it."""
    now = datetime.now(timezone.utc).timestamp()
    n = int(since or 60)
    if n <= 0:
        raise Err("since takes epoch seconds, or minutes back")
    cut = min(n if n >= 10**8 else now - n * 60, now)
    inside = lambda ts: ts is None or when(ts).timestamp() >= cut  # noqa: E731
    out, sent, rosters = [], [], {}
    for t in teams(with_archived=True):
        use_team(t["id"], archived_ok=True)
        gone = bool(t.get("archived"))
        lanes, arrows = [], []
        try:
            r = roster()
            for name, m in r.items():
                active = m["state"] == "active" and not gone
                # a CLI on record, not just busy(): the drainer holds its lock a while after a turn ended
                running = bool(active and busy(name) and read_pid(run_file(f"{name}.pid")))
                log_file = path("logs", f"{check_name(name)}.jsonl")
                try:  # a log untouched since before the window has nothing in it
                    fresh = running or log_file.stat().st_mtime >= cut
                except OSError:
                    fresh = False
                # shortcut: a 128 KB tail; a busy member's older turns in a long window drop off (the oldest one shown may
                # lack its start). Read further back when 6 h and 24 h come.
                entries = [e for e in tail(log_file) if when(e["ts"])] if fresh else []
                turns = [u for u in log_turns(name, entries, running) if inside(u["end"])]
                # shortcut: a message has an arrow once its turn starts, so a queued one has none yet; read the queues if it should
                for u in turns:
                    at = u.pop("sent")
                    at = at if when(at) else u["start"]  # older lines have no send time
                    frm, other, home = str(u["from"]).partition("@")  # "name@team": another team's member
                    if u["from"] != name and home != t["id"] and u["start"] and inside(at):
                        arrows.append({"from": frm, **({"from_team": home} if other else {}), "to": name, "team": t["id"], "t": at})
                if active or turns:
                    lanes.append({"name": name, "display": m.get("display", name), **({} if m["state"] == "active" else {"fired": True}), "turns": turns})
        except (ValueError, OSError, KeyError, TypeError, AttributeError, Err):  # as overview(): one bad team must not blank the rest
            out.append({"id": t["id"], "name": t["name"], "unreadable": True, "members": []})
            continue
        rosters[t["id"]] = r  # only once the scan succeeded: valid JSON of the wrong shape (null) can't be looked up in
        if lanes or not gone:
            out.append({"id": t["id"], "name": t["name"], **({"archived": True} if gone else {}), "members": lanes})
            sent += arrows
    # shortcut: this drops only names no roster has. Log lines are member-written, so one can still name a real member of
    # another team; keep the sender where members can't write if an arrow ever has to be trusted
    sent = [x for x in sent if x["from"] in rosters.get(x.get("from_team", x["team"]), ())]
    iso = lambda s: datetime.fromtimestamp(s, timezone.utc).isoformat(timespec="seconds")  # noqa: E731
    return {"since": iso(cut), "now": iso(now), "teams": out, "messages": sorted(sent, key=lambda x: when(x["t"]))}


def overview():
    now = datetime.now(timezone.utc)
    today = now.astimezone().date()
    days = [today - timedelta(days=i) for i in range(6, -1, -1)]
    week = {d: {"cost_usd": 0.0, "tokens": 0, "estimate": False} for d in days}
    stats = {"turns": 0, "failed": 0, "cost_usd": 0.0, "tokens": 0, "from_you": 0, "estimate": False}
    out, feed = [], []
    for t in teams(with_archived=True):
        use_team(t["id"], archived_ok=True)
        t = {**t, "home": str(core.HOME)}  # the page shortens file paths in it
        try:  # one team with unreadable files must not blank the others; read it all before touching the totals
            info, use = team_info(core.HOME), usage()
            roster = hued_roster()
            mem = [member_view(n, m, now) for n, m in roster.items() if m["state"] == "active"]
            fired = [{"name": n, "display": m.get("display", n), "cli": m.get("cli", "claude"), "icon": icon_of(n, m, read("roles", f"{n}.md")), "hue": m["hue"]}
                     for n, m in roster.items() if m["state"] != "active"]  # the page's tree lists them under the team
            rows = list(usage_rows())
        except (ValueError, OSError, KeyError, TypeError, AttributeError):  # AttributeError: valid JSON of the wrong shape
            out.append({**t, "unreadable": True, "context": "", "repo": None, "base": None, "folder": None, "favorite": False, "cap_usd": None, "cap_tokens": None,
                        "over": False, "total": {}, "by_member": {}, "members": [], "fired": [], "last": None})
            continue
        spent, guessed = None, False  # this team's spend this week; None: no turns (the dashboard leaves it out)
        for u in rows:
            d = (when(u.get("ts")) or now).astimezone().date()
            if d in week and not u.get("backfill"):  # backfills hold old turns, not this week's
                spent = (spent or 0) + (u.get("cost_usd") or 0)
                guessed |= bool(u.get("estimate"))
                week[d]["cost_usd"] += u.get("cost_usd") or 0
                week[d]["tokens"] += (u.get("tokens_in") or 0) + (u.get("tokens_out") or 0)
                week[d]["estimate"] |= bool(u.get("estimate"))
                if d == today:
                    stats["estimate"] |= bool(u.get("estimate"))
                    stats["turns"] += u.get("turns", 1)
                    stats["cost_usd"] += u.get("cost_usd") or 0
                    stats["tokens"] += (u.get("tokens_in") or 0) + (u.get("tokens_out") or 0)
        for m in mem:
            for e in m.pop("entries"):
                t_ = when(e.get("ts"))
                if t_ and t_.astimezone().date() == today:
                    stats["failed"] += e["kind"] == "error" and e["text"].startswith("turn failed")
                    stats["from_you"] += e["kind"] == "msg" and e["from"] == "you"
                # answers are the results marked as the human's; a log written before results were marked shows none
                answer = e["kind"] == "result" and e.get("to") == "you"
                if answer or e["kind"] in ("error", "block"):
                    feed.append({"seq": len(feed), "ts": e["ts"], "team": t["id"], "team_name": t["name"], "member": m["name"],
                                 "who": m["display"], "kind": "answer" if answer else e["kind"], "text": first_line(e["text"])[:200], "n": 1})
        context = read("shared.md")
        out.append({**t, "week_usd": spent, "week_estimate": guessed, "context": "" if context == DEFAULT_SHARED else context, "repo": info.get("repo"),
                    "base": info.get("base"), "folder": info.get("folder"), "favorite": info.get("favorite") == "true", "cap_usd": info.get("cap_usd"), "cap_tokens": info.get("cap_tokens"),
                    "over": over_cap(), "allow_domains": sandbox_list("allow_domains") if sandbox_on() else None, "total": use["total"], "by_member": use["members"], "members": mem, "fired": fired,
                    "last": max((m["last"] for m in mem if m["last"]), default=None)})
    # ts has whole seconds: within one, a member's rows stay together (line numbers don't compare across logs), in log order
    feed.sort(key=lambda e: (e["ts"], e["team"], e["member"], e.pop("seq")), reverse=True)
    day = lambda e: (when(e["ts"]) or now).astimezone().date()  # noqa: E731
    rows = []  # a run of one member's answers on one day folds into its newest; failures and blocks each keep their row
    for e in feed:
        if rows and e["kind"] == "answer" and all(rows[-1][k] == e[k] for k in ("team", "member", "kind")) and day(rows[-1]) == day(e):
            rows[-1]["n"] += 1
        else:
            rows.append(e)
    try:
        limits = json.loads((core.ROOT / "limits.json").read_text())
    except (OSError, ValueError):
        limits = {}
    for k, w in (limits.get("claude") or {}).items() if isinstance(limits, dict) and isinstance(limits.get("claude"), dict) else ():
        if k in CLAUDE_LIMIT_LABELS and isinstance(w, dict):
            w["label"] = CLAUDE_LIMIT_LABELS[k]  # saved labels are from older code
    return {"now": now.isoformat(timespec="seconds"), "teams": out, "feed": rows[:40], "today": stats, "limits": limits, "version": core.version(), "awake": awake_status(),
            "week": [{"day": d.isoformat(), **week[d]} for d in days]}


def ls():
    for m in (m for m in members() if m["state"] == "active"):
        state = "busy" if m["busy"] else "idle"
        print(f"{m['name']:16} {m['display'][:20]:20} {m['cli'] + (':' + m['model'] if m['model'] else ''):20} {state:5} {'permanent' if m['permanent'] else '':9} {first_line(m['role'])[:40]:40} {first_line(m['status'])}")


OPEN = "/usr/bin/open"
TERMINAL_WAIT = {"darwin": 2, "linux": 0.5}  # how long a request waits for the launcher; a global so tests on a loaded machine can raise it


def open_terminal(name):
    """Open the user's own terminal app in an active member's folder (the server is on this machine, localhost only).
    The folder never goes to the launcher as a document or a command: macOS runs a `cd` in a new shell window (a path that
    isn't a folder can only fail the cd), Linux starts the terminal with it as cwd (the saved app choice is ignored there: shortcut, add the same list when asked). Members control the folder, so no re-resolving a checked name."""
    wd = member(name)["workdir"]
    if not os.path.isdir(wd):
        raise Err(f"{name}'s folder {wd} doesn't exist")
    quiet = dict(start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    try:
        if sys.platform == "darwin":
            # The app is the saved choice; Auto: iTerm when the server runs in it, else Terminal. shortcut: only these four, others (WezTerm...) when asked
            app = config().get("terminal") or ("iTerm" if os.environ.get("TERM_PROGRAM") == "iTerm.app" else "Terminal")
            iterm = app == "iTerm"
            # An app that wasn't running opens a window of its own at launch: use it (wait for it a moment), or the click gives two windows.
            use = 'tell current session of current window to write text c' if iterm else 'do script c in window 1'
            fresh = ('create window with default profile\ntell current session of current window to write text c' if iterm else 'do script c')
            script = (f'on run argv\nset c to "cd -- " & quoted form of item 1 of argv\nset was to application "{app}" is running\n'
                      f'tell application "{app}"\nactivate\n'
                      'if was then\n' + fresh + '\nelse\nrepeat 50 times\nif (count of windows) > 0 then exit repeat\ndelay 0.1\nend repeat\n'
                      'if (count of windows) > 0 then\n' + use + '\nelse\n' + fresh + '\nend if\nend if\nend tell\nend run')
            # Ghostty and Alacritty take the folder as their own option, through `open` (a fixed argv, the folder only an item of it)
            cmd = {"Ghostty": [OPEN, "-na", "Ghostty", "--args", f"--working-directory={wd}"],
                   "Alacritty": [OPEN, "-na", "Alacritty", "--args", "--working-directory", wd]}.get(app) or [
                os.path.abspath(shutil.which("osascript") or "/usr/bin/osascript"), "-e", script, "--", wd]
            errf = tempfile.TemporaryFile()
            proc = subprocess.Popen(cmd, cwd="/", stderr=errf, **quiet)
            try:
                proc.wait(timeout=TERMINAL_WAIT["darwin"])
            except subprocess.TimeoutExpired:
                # e.g. macOS's first-time Automation prompt: the server is single-threaded, so the wait goes on in a thread and a failure lands in the member's chat
                logfile = path("logs", f"{name}.jsonl")
                threading.Thread(target=late_terminal, args=(proc, errf, logfile), daemon=True).start()
                return
            return finish_terminal(proc, errf)
        exe = next((p for p in map(shutil.which, ("x-terminal-emulator", "gnome-terminal", "konsole", "xfce4-terminal")) if p), None)
        if not exe:
            raise Err("no terminal app found")
        exe = os.path.abspath(exe)  # which() may give a relative path (relative PATH entry); the cwd change below would re-resolve it
        errf = tempfile.TemporaryFile()
        proc = subprocess.Popen([exe, *(["--working-directory", wd] if os.path.basename(exe) == "gnome-terminal" else [])], cwd=wd, stderr=errf, **quiet)
    except OSError as e:
        raise Err(f"can't open a terminal: {e}") from None
    # A terminal that stays up is left running; one that fails fast (no display, bad flags) is reported.
    # shortcut: a launcher that fails after 0.5 s goes unseen, so the request stays quick
    try:
        proc.wait(timeout=TERMINAL_WAIT["linux"])
    except subprocess.TimeoutExpired:
        return
    finish_terminal(proc, errf)


def finish_terminal(proc, errf):
    if proc.returncode:
        errf.seek(0)
        raise Err("can't open a terminal: " + (errf.read().decode(errors="replace").strip()[-200:] or f"exited {proc.returncode}"))


def late_terminal(proc, errf, logfile, cap=120):
    """A launcher still running after the request's short wait: wait for it here (killed after `cap` s), and tell the member's chat if it failed."""
    try:
        try:
            proc.wait(timeout=cap)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            errf.seek(0)
            raise Err(f"can't open a terminal: no answer after {cap} s") from None
        finish_terminal(proc, errf)
    except Err as e:
        try:  # not log(): it follows the server's current team, which has moved on
            with open_safe(logfile, "a") as f:
                f.write(json.dumps({"ts": now(), "from": "coteam", "kind": "error", "text": str(e)}) + "\n")
        except OSError:
            pass
