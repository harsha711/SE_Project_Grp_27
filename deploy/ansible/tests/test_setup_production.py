"""Check that setup-production.sh creates slots on one fixed image tag, against a fake kubectl."""
import json
import os
import re
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[3] / "scripts/release/setup-production.sh"
PREVIOUS = "howl2go/previous-slot"
CANDIDATE = "howl2go/candidate-slot"
SLOTS = ["backend-blue", "backend-green", "frontend-blue", "frontend-green"]

# Keeps the Deployments and Service annotations in a JSON file. create makes the missing slots, like the API server.
FAKE_KUBECTL = """#!{0}
import json, re, sys
args, state = sys.argv[1:], json.load(open("{1}"))
if args[:2] == ["get", "deployment"]:
    if state.get("fail_get"):
        sys.exit("error: the server is currently unable to handle the request")
    print("deployment.apps/" + args[2] if args[2] in state["deployments"] else "", end="")
elif args[:2] == ["get", "service"]:
    key = re.search(r"annotations\\['([^']+)'\\]", args[-1]).group(1)
    print(state["annotations"].get(args[2], {{}}).get(key, ""), end="")
elif args[:2] == ["patch", "service"]:
    for key, value in json.loads(args[args.index("-p") + 1])["metadata"]["annotations"].items():
        assert value is None
        state["annotations"][args[2]].pop(key)
elif args[0] == "create":
    open("{2}", "w").write(sys.stdin.read())
    if state["fail_create"]:
        sys.exit("error: the server is currently unable to handle the request")
    for name in ["backend-blue", "backend-green", "frontend-blue", "frontend-green"]:
        if name in state["deployments"]:
            print(f'Error from server (AlreadyExists): deployments.apps "{{name}}" already exists')
        else:
            print(f"deployment.apps/{{name}} created")
            state["deployments"].append(name)
else:
    sys.exit(f"unexpected kubectl call: {{args}}")
json.dump(state, open("{1}", "w"))
"""


class SetupProductionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.sent = root / "sent"
        self.state = root / "state.json"
        self.set_state(deployments=[], annotations={}, fail_create=False)
        (root / "kubectl").write_text(FAKE_KUBECTL.format(sys.executable, self.state, self.sent))
        (root / "kubectl").chmod(0o700)
        self.env = dict(os.environ, PATH=f"{root}:{os.environ['PATH']}")

    def set_state(self, **state):
        self.state.write_text(json.dumps(state))

    def annotations(self):
        return json.loads(self.state.read_text())["annotations"]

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

    def test_a_recreated_slot_is_dropped_from_the_rollback_and_candidate_annotations(self):
        # The idle green slots were deleted to be recreated; their annotations still name them.
        annotations = {"backend": {PREVIOUS: "green", CANDIDATE: "green"}, "frontend": {PREVIOUS: "blue"}}
        self.set_state(deployments=["backend-blue", "frontend-blue", "frontend-green"], annotations=annotations,
                       fail_create=True)
        self.assertEqual(self.run_setup("production", "1.2.0").returncode, 1)
        # Cleared even though the create failed; frontend-blue still exists, so its record stays.
        self.assertEqual(self.annotations(), {"backend": {}, "frontend": {PREVIOUS: "blue"}})

        state = json.loads(self.state.read_text())
        self.set_state(**dict(state, fail_create=False))
        for _ in range(2):
            result = self.run_setup("production", "1.2.0")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self.annotations(), {"backend": {}, "frontend": {PREVIOUS: "blue"}})
        self.assertEqual(sorted(json.loads(self.state.read_text())["deployments"]), SLOTS)

    def test_a_failed_slot_lookup_keeps_the_annotations(self):
        # Every slot exists; an API error must not be read as a missing slot whose records can go.
        annotations = {"backend": {PREVIOUS: "green", CANDIDATE: "green"}, "frontend": {PREVIOUS: "blue"}}
        self.set_state(deployments=SLOTS, annotations=annotations, fail_create=False, fail_get=True)
        result = self.run_setup("production", "1.2.0")
        self.assertEqual(result.returncode, 1)
        self.assertIn("unable to handle the request", result.stderr)
        self.assertEqual(self.annotations(), annotations)
        self.assertFalse(self.sent.exists())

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
