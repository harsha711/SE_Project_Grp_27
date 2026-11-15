"""Exercise command failures and repeat runs without Docker or a cluster."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "files/images.sh"


class ImageImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source with spaces" / "revision"
        (self.source / "deploy/staging").mkdir(parents=True)
        (self.source / "deploy/staging/deploy.sh").touch()
        self.calls = self.root / "calls"
        for name in ("docker", "k3s"):
            command = self.root / name
            command.write_text(
                '#!/bin/bash\n'
                'echo "${0##*/} $*" >> "$CALLS"\n'
                'if [[ "${0##*/}:$1" == "$FAIL" ]]; then exit 42; fi\n'
                'if [[ "${0##*/}" == k3s ]]; then cat >/dev/null; fi\n'
                'if [[ "$1" == save ]]; then echo image-data; fi\n'
            )
            command.chmod(0o700)
        self.env = dict(os.environ, PATH=f"{self.root}:{os.environ['PATH']}",
                        CALLS=str(self.calls), FAIL="")

    def run_import(self, source=None):
        return subprocess.run(["bash", str(SCRIPT), str(source or self.source)],
                              env=self.env, capture_output=True, text=True)

    def test_builds_both_images_then_imports(self):
        result = self.run_import()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("IMAGES_IMPORTED", result.stdout)
        calls = self.calls.read_text()
        self.assertEqual(calls.count("docker build"), 2)
        for image in ("howl2go-backend", "howl2go-frontend"):
            self.assertIn(f"-t {image}:revision -t {image}:dev", calls)
        self.assertIn("docker save howl2go-backend:revision howl2go-backend:dev "
                      "howl2go-frontend:revision howl2go-frontend:dev", calls)
        self.assertIn("k3s ctr images import -", calls)
        # Only the playbook marks success, after rollout and HTTP checks.
        self.assertFalse((self.source.parent / "deployed-revision").exists())

    def test_unchanged_revision_runs_no_commands(self):
        (self.source.parent / "deployed-revision").write_text("revision\n")
        result = self.run_import()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("IMAGES_IMPORTED", result.stdout)
        self.assertFalse(self.calls.exists())

    def test_changed_revision_rebuilds(self):
        (self.source.parent / "deployed-revision").write_text("older\n")
        result = self.run_import()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("IMAGES_IMPORTED", result.stdout)

    def test_returning_to_last_good_revision_rebuilds(self):
        # A succeeded; B imported then failed its checks; a rerun of A must not trust the old marker.
        good = self.source.parent / "good"
        (good / "deploy/staging").mkdir(parents=True)
        (good / "deploy/staging/deploy.sh").touch()
        (self.source.parent / "deployed-revision").write_text("good\n")
        self.assertEqual(self.run_import().returncode, 0)
        result = self.run_import(good)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("IMAGES_IMPORTED", result.stdout)

    def test_failures_never_report_success(self):
        for failure in ("docker:build", "docker:save", "k3s:ctr"):
            with self.subTest(failure=failure):
                self.env["FAIL"] = failure
                result = self.run_import()
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("IMAGES_IMPORTED", result.stdout)
                self.assertFalse((self.source.parent / "deployed-revision").exists())

    def test_missing_source_runs_no_commands(self):
        result = self.run_import(self.root / "missing")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.calls.exists())


if __name__ == "__main__":
    unittest.main()
