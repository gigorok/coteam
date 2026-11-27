#!/usr/bin/env python3
"""The same tests in parallel, a fresh process each: python3 tests/par.py [-j N]

`python3 -m unittest discover tests` stays the reference. Each test makes its own scratch homes, so they share
no files; a process each keeps os.environ patches and module globals apart too.
"""
# shortcut: tests pick a server port by binding port 0 and letting it go; macOS hands ports out in sequence, so
# another worker won't get that one meanwhile. Where they're random, a rare clash is possible: let `ui` take port 0.
import argparse
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

TESTS = Path(__file__).resolve().parent
RULE = "=" * 70


def flatten(suite):
    for t in suite:
        yield from flatten(t) if isinstance(t, unittest.TestSuite) else [t]


def run(test):
    """One test in its own process: (its unittest output, {"failures": 1, ...}, tests it ran, passed)."""
    # a file, not a pipe: a process a test leaves behind would hold a pipe open and stall us
    with tempfile.TemporaryFile("w+", errors="replace") as out:
        code = subprocess.run([sys.executable, __file__, "--one", test], cwd=TESTS.parent, stdout=out, stderr=out).returncode
        out.seek(0)
        text = out.read()
    ran = re.findall(r"^Ran (\d+) tests? in ", text, re.M)
    end = re.findall(r"^(?:OK|FAILED)(?: \((.*)\))?$", text, re.M)
    counts = {k: int(v) for k, v in re.findall(r"([a-z ]+)=(\d+)(?:, )?", end[-1])} if end else {}
    if not ran or not end or (code and not (counts.keys() - {"skipped", "expected failures"})):  # it died: show all it said
        text = f"{RULE}\nERROR: {test}: the test process exited {code}\n{'-' * 70}\n{text}\n"
        return text, {"errors": 1}, int(ran[-1]) if ran else 1, False
    return text, counts, int(ran[-1]), code == 0


def report(test, text):
    """The FAIL/ERROR blocks of one run's output, without its own Ran/FAILED footer."""
    start = text.find(RULE)
    if start < 0:  # before Python 3.11 an unexpected success has no block
        return f"{RULE}\nUNEXPECTED SUCCESS: {test}\n"
    foot = text.rfind("-" * 70 + "\nRan ")
    return text[start:foot if foot > start else len(text)]


def main():
    ap = argparse.ArgumentParser(description="Run the tests in parallel.")
    ap.add_argument("-j", type=int, default=min(8, os.cpu_count() or 1), help="tests at once (default: %(default)s)")
    jobs = max(1, ap.parse_args().j)
    loader = unittest.TestLoader()
    ids = [t.id() for t in flatten(loader.discover(str(TESTS)))]
    if loader.errors:  # a worker couldn't load these by name, and the real traceback would be lost
        print("".join(f"{RULE}\n{e}\n" for e in loader.errors) + "FAILED: tests that don't load", file=sys.stderr)
        return 1
    began, totals, bad, ran, ok = time.perf_counter(), {}, [], 0, True
    pool = ThreadPoolExecutor(jobs)
    try:
        futures = {pool.submit(run, i): i for i in ids}
        for done in as_completed(futures):
            text, counts, n, passed = done.result()
            ran += n
            for k, v in counts.items():
                totals[k] = totals.get(k, 0) + v
            if not passed:
                ok = False
                bad.append(report(futures[done], text))
            mark = "." if passed and not counts else "F" if "failures" in counts else "E" if "errors" in counts else "s" if "skipped" in counts else "x" if passed else "u"
            print(mark, end="", file=sys.stderr, flush=True)
    except KeyboardInterrupt:  # don't start the rest; the running ones got the Ctrl+C too
        pool.shutdown(wait=False, cancel_futures=True)
        raise
    pool.shutdown()
    if ran != len(ids):  # a test that didn't run is not a pass
        ok = False
        bad.append(f"{RULE}\nERROR: found {len(ids)} tests but ran {ran}\n")
    summary = ", ".join(f"{k}={v}" for k, v in totals.items())
    print("\n" + "".join(bad) + "-" * 70 + f"\nRan {ran} tests in {time.perf_counter() - began:.3f}s (-j {jobs})\n\n"
          + ("OK" if ok else "FAILED") + (f" ({summary})" if summary else ""), file=sys.stderr)
    return 0 if ok and ids else 1


if __name__ == "__main__":
    if sys.argv[1:2] == ["--one"]:  # a worker: sys.path already has tests/ (this script's folder), add the repo as -m would
        sys.path.insert(1, str(TESTS.parent))
        unittest.main(module=None, argv=["unittest", sys.argv[2]])
    sys.exit(main())
