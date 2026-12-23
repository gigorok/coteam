#!/usr/bin/env python3
"""Stands in for Chrome under tests/chrome.mjs: notes "pid guard-pid profile" in $FAKE_CHROME, writes the DevTools port file into
its --user-data-dir and waits. It ends by itself after two minutes, so a failed test leaves nothing for good."""
# Before you change this, read docs/dev/tests.md.
import os
import sys
import time
from pathlib import Path

profile = next(a.split("=", 1)[1] for a in sys.argv if a.startswith("--user-data-dir="))
Path(os.environ["FAKE_CHROME"]).write_text(f"{os.getpid()} {os.getppid()} {profile}")
if os.environ.get("FAKE_CHROME_DIES"):
    sys.exit(1)
(Path(profile) / "DevToolsActivePort").write_text("9999\n/devtools/browser/fake\n")
time.sleep(120)
