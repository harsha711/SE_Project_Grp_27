#!/usr/bin/env python3
"""Unprivileged runner client; no caller-selected root command or configuration."""
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time


def run(command=None):
    command = command or ["sudo", "-n", "/usr/local/libexec/howl2go-endurance"]
    cancelled = False

    def cancel(*_):
        nonlocal cancelled
        cancelled = True

    previous = {
        s: signal.signal(s, cancel)
        for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
    }
    parent = os.getppid()
    child = None
    try:
        child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        while child.poll() is None and not cancelled and os.getppid() == parent:
            try:
                child.stdin.write(b"PING\n")
                child.stdin.flush()
            except BrokenPipeError:
                break
            time.sleep(1)
        # EOF triggers root-owned cleanup independently of further runner signals.
        try:
            child.stdin.close()
        except BrokenPipeError:
            pass
        child.wait()
        receipt = child.stdout.read().decode().strip()
        if receipt:
            if not re.fullmatch(
                r"/var/lib/howl2go-performance/public/[0-9]{8}T[0-9]{6}Z-[0-9]+",
                receipt,
            ):
                raise ValueError("Unexpected export receipt")
            if os.environ.get("GITHUB_OUTPUT"):
                with Path(os.environ["GITHUB_OUTPUT"]).open("a") as stream:
                    stream.write("artifact_path=" + receipt + "\n")
        return 130 if cancelled else child.returncode
    finally:
        if child:
            if not child.stdin.closed:
                child.stdin.close()
            child.stdout.close()
        for sig, handler in previous.items():
            signal.signal(sig, handler)


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("No arguments accepted")
    raise SystemExit(run())
