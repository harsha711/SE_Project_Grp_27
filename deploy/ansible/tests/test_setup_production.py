"""Check that setup-production.sh creates slots on one fixed image tag, against a fake kubectl."""
import os
import re
import shutil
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

    def test_a_hardcoded_tag_that_only_resembles_the_tag_is_refused(self):
        # A copy of the script and manifests, with one slot pinned to another build
        copy = Path(self.temp.name) / "repo"
        shutil.copytree(SCRIPT.parent, copy / "scripts/release")
        shutil.copytree(SCRIPT.parents[2] / "deploy/production", copy / "deploy/production")
        manifest = copy / "deploy/production/backend-green.yaml"
        original = manifest.read_text()
        for pinned in ("1.2.0-old", "1x2x0"):
            with self.subTest(pinned=pinned):
                manifest.write_text(re.sub(r"(?m)^( *image: howl2go-backend):\S+$", rf"\1:{pinned}", original))
                result = subprocess.run(["bash", str(copy / "scripts/release/setup-production.sh"), "production",
                                         "1.2.0"], env=self.env, capture_output=True, text=True)
                self.assertEqual(result.returncode, 1)
                self.assertIn(f"howl2go-backend:{pinned}", result.stderr)
                self.assertFalse(self.sent.exists())


if __name__ == "__main__":
    unittest.main()
