import hashlib
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest


@unittest.skipUnless(sys.platform == "linux", "GNU timeout/stat fixture runs on Linux")
class LauncherTests(unittest.TestCase):
    def test_cancellation_waits_for_cleanup_before_export(self):
        self.exercise("signals")

    def test_lost_client_pipe_restores_and_excludes_second_invocation(self):
        self.exercise("eof")

    def test_healthy_child_finishes_without_cancellation(self):
        self.exercise("healthy")

    def exercise(self, mode):
        # Only this disposable copy remaps installation paths and the expected owner.
        # The production launcher accepts no path/command overrides.
        original = Path(__file__).resolve().parents[1] / "endurance-launcher.sh"
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            base = root / "state"
            private = base / "private"
            private.mkdir(parents=True, mode=0o700)
            config = private / "environment.json"
            config.write_text("{}")
            config.chmod(0o600)
            install = root / "install"
            trusted = install / "trusted"
            (trusted / ".git").mkdir(parents=True)
            code = trusted / "scripts/performance"
            code.mkdir(parents=True)
            ready, restored = root / "ready", root / "restored"
            (code / "endurance.py").write_text(
                f"""import pathlib,signal,sys,time
out=pathlib.Path(sys.argv[sys.argv.index('--output')+1]);out.mkdir()
def cancel(*args):
 time.sleep(1);pathlib.Path({str(restored)!r}).write_text('restored');sys.exit(0)
signal.signal(signal.SIGTERM,cancel)
pathlib.Path({str(ready)!r}).write_text('ready')
while True:time.sleep(.1)
"""
            )
            (code / "export_endurance.py").write_text(
                f"""import pathlib,sys
assert pathlib.Path({str(restored)!r}).exists(), 'export raced cleanup'
out=pathlib.Path(sys.argv[2]);out.mkdir(parents=True);(out/'summary.json').write_text('{{"cleanup_verified":true}}')
"""
            )
            if mode == "healthy":
                controller = code / "endurance.py"
                controller.write_text(
                    controller.read_text().replace(
                        "while True:time.sleep(.1)", "time.sleep(.3);cancel()"
                    )
                )
            hashes = []
            for path in code.iterdir():
                hashes.append(
                    hashlib.sha256(path.read_bytes()).hexdigest()
                    + "  "
                    + str(path.relative_to(trusted))
                )
            (install / "trusted.sha256").write_text("\n".join(hashes) + "\n")
            # The production permission checks must not depend on the caller's umask.
            install.chmod(0o755)
            for path in install.rglob("*"):
                path.chmod(0o755 if path.is_dir() else 0o644)
            old = base / "public/earlier-run"
            old.mkdir(parents=True)
            (old / "summary.json").write_text('{"old":true}')
            text = (
                original.read_text()
                .replace("/var/lib/howl2go-performance", str(base))
                .replace("/opt/howl2go-performance", str(install))
                .replace("! -user root", "! -user " + str(os.getuid()))
                .replace(") == 0", ") == " + str(os.getuid()))
            )
            script = root / "launcher.sh"
            script.write_text(text)
            child = subprocess.Popen(
                ["bash", str(script)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
            try:
                child.stdin.write(b"PING\n")
                child.stdin.flush()
                end = time.monotonic() + 10
                while (
                    not ready.exists()
                    and child.poll() is None
                    and time.monotonic() < end
                ):
                    time.sleep(0.02)
                if not ready.exists():
                    _, errors = child.communicate(timeout=5)
                    self.fail("Launcher did not start: " + errors.decode())
                blocked = subprocess.run(
                    ["bash", str(script)],
                    input=b"PING\n",
                    capture_output=True,
                    timeout=5,
                )
                self.assertEqual(blocked.returncode, 1)
                self.assertIn(b"still owns the host", blocked.stderr)
                if mode == "healthy":
                    end = time.monotonic() + 5
                    while child.poll() is None and time.monotonic() < end:
                        try:
                            child.stdin.write(b"PING\n")
                            child.stdin.flush()
                        except BrokenPipeError:
                            break
                        time.sleep(0.05)
                    self.assertIsNotNone(child.poll())
                elif mode == "signals":
                    child.send_signal(signal.SIGTERM)
                    time.sleep(0.2)
                    child.send_signal(signal.SIGINT)
                else:
                    child.stdin.close()
                    child.stdin = None
                stdout, stderr = child.communicate(timeout=10)
                self.assertEqual(
                    child.returncode, 0 if mode == "healthy" else 130, stderr.decode()
                )
                self.assertTrue(restored.exists())
                published = Path(stdout.decode().strip())
                self.assertEqual(published.parent, base / "public")
                self.assertNotEqual(published, old)
                self.assertTrue((published / "summary.json").exists())
            finally:
                if child.poll() is None:
                    os.killpg(child.pid, signal.SIGKILL)
                    child.wait()
                if child.stdin is not None:
                    child.stdin.close()
                child.stdout.close()
                child.stderr.close()


if __name__ == "__main__":
    unittest.main()
