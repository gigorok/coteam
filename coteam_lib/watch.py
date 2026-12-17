"""Runs a plugin's program that stays ("run": true) and ends it when this process's own stdin ends. The server holds the other
end of that pipe, so the program ends with the server however the server ends, SIGKILL too.
Run as a file: python -I watch.py <grace seconds> <lock fd> <program's argv...>
The first line of stdin goes on to the program; its end closes the program's stdin ("stop"), then TERM after `grace`, then KILL."""
# Before you change this, read docs/dev/plugins.md.
import os
import signal
import subprocess
import sys
import threading


def main():
    grace, lock, argv = float(sys.argv[1]), int(sys.argv[2]), sys.argv[3:]
    # stderr is ours, which the server reads; the lock stays held for as long as the program lives
    p = subprocess.Popen(argv, stdin=subprocess.PIPE, pass_fds=(lock,), start_new_session=True)

    def signal_all(sig):
        try:
            os.killpg(p.pid, sig)
        except (ProcessLookupError, PermissionError):  # gone (macOS: a group of zombies is EPERM)
            pass

    def watch():  # the program is over: whatever it left in its group goes too, and so do we
        code = p.wait()
        signal_all(signal.SIGKILL)
        os._exit(0 if code == 0 else 1)

    ended = threading.Thread(target=watch)
    ended.start()
    line = sys.stdin.buffer.readline()

    def give():
        try:
            p.stdin.write(line)
            p.stdin.flush()
        except OSError:
            pass

    writer = threading.Thread(target=give, daemon=True)  # a program that never reads must not keep us from seeing our stdin end
    writer.start()
    while sys.stdin.buffer.read1(4096):  # nothing more is sent: its end means stop
        pass
    writer.join(grace)
    if not writer.is_alive():
        try:
            p.stdin.close()
        except OSError:
            pass
    for sig in (signal.SIGTERM, signal.SIGKILL):
        ended.join(grace)  # returns only while the program still runs: watch() exits the process
        signal_all(sig)


if __name__ == "__main__":
    main()
