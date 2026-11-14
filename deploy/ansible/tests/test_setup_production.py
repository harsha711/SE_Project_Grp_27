"""Check that setup-production.sh creates slots on one fixed image tag, against a fake kubectl."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[3] / "scripts/release/setup-production.sh"


class SetupProductionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.sent = root / "sent"
        (root / "kubectl").write_text(f'#!/bin/bash\ncat > "{self.sent}"\necho "deployment.apps/backend-blue created"\n')
        (root / "kubectl").chmod(0o700)
        self.env = dict(os.environ, PATH=f"{root}:{os.environ['PATH']}")

    def run_setup(self, *args):
        return subprocess.run(["bash", str(SCRIPT), *args], env=self.env, capture_output=True, text=True)

    def test_every_slot_gets_the_tag_as_image_and_version(self):
        result = self.run_setup("production", "1.2.0")
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = [line.strip() for line in self.sent.read_text().splitlines()
                 if line.strip().startswith(("image:", "version:"))]
        self.assertEqual(sorted(set(lines)), ['image: howl2go-backend:1.2.0', 'image: howl2go-frontend:1.2.0',
                                              'version: "1.2.0"'])
        self.assertEqual(len(lines), 8)

    def test_moving_or_malformed_tags_are_refused_before_kubectl(self):
        for args in (("production", "dev"), ("production", "latest"), ("production", "a/b"),
                     ("production", "-x"), ("production", ""), ("production",)):
            with self.subTest(args=args):
                self.assertEqual(self.run_setup(*args).returncode, 1)
                self.assertFalse(self.sent.exists())


if __name__ == "__main__":
    unittest.main()
