"""Run the production tasks against a fake cluster across failed runs, reruns and hand edits."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import yaml


TASKS = Path(__file__).resolve().parents[1] / "roles/production/tasks"
KEY = "new-dummy-key"
OLD_URI = "mongodb://howl2go:pw@10.40.128.10:27017/howl2go?authSource=admin"
NEW_URI = "mongodb://howl2go:pw@10.40.128.20:27017/howl2go?authSource=admin"
MENU = 1146
REVISION = "3f2a9c1"
RELEASED = {"backend-blue": "howl2go-backend:1.0.0", "backend-green": "howl2go-backend:1.0.1",
            "frontend-blue": "howl2go-frontend:1.0.0", "frontend-green": "howl2go-frontend:1.0.1"}

# Keeps the Secret, Deployment annotations, seed Job and menu count in a JSON file, like the API server and MongoDB would.
FAKE_K3S = r'''#!/usr/bin/env python3
import base64, json, os, sys
import yaml
from pathlib import Path
state = Path(os.environ["STATE"])
data = json.loads(state.read_text())
args = sys.argv[2:]
data["argv"] += args
out, rc = "", 0
if args[:3] == ["get", "secret", "backend-secrets"]:
    if "{.metadata.resourceVersion}" in args[-1]:
        out = str(data["version"])
    elif data["uri"] is not None:
        out = " ".join(["backend-secrets"] + [base64.b64encode(data[k].encode()).decode() for k in ("uri", "key")])
elif args[:2] == ["create", "-n"] and args[-1] == "-":
    body = sys.stdin.read()
    if body.startswith("{"):
        data["uri"] = json.loads(body)["stringData"]["MONGODB_URI"]
        data["key"] = json.loads(body)["stringData"]["GROQ_API_KEY"]
        data["version"] += 1
    else:
        data["seeds"] += 1
        data["seed_images"] += [line.split()[-1] for line in body.splitlines() if line.strip().startswith("image:")]
        data["seed_pull_secrets"] = yaml.safe_load(body)["spec"]["template"]["spec"].get("imagePullSecrets")
        # A failing import stops part way through the menu
        data["job"] = "failed" if data["seed_fails"] else "succeeded"
        data["menu"] = 300 if data["seed_fails"] else data["full_menu"]
elif args[:2] == ["get", "deployments"]:
    out = "".join(f"{name}={image}\n" for name, image in data["slots"].items())
elif args[0] == "get" and args[1].startswith("deployment/"):
    out = data["slots"][args[1].split("/")[1]]
elif args[:2] == ["patch", "secret"]:
    patch = json.load(sys.stdin)["stringData"]
    data["patches"].append(patch)
    data["uri"], data["key"] = patch.get("MONGODB_URI", data["uri"]), patch.get("GROQ_API_KEY", data["key"])
    data["version"] += 1
elif args[0] == "patch" and args[1].startswith("deployment/"):
    name = args[1].split("/")[1]
    new = json.loads(args[args.index("-p") + 1])["spec"]["template"]["metadata"]["annotations"]
    old = data["annotations"].setdefault(name, {})
    if all(old.get(k) == v for k, v in new.items()):
        out = f"deployment.apps/{name} patched (no change)"
    else:
        old.update(new)
        data["restarts"].append(name)
        out = f"deployment.apps/{name} patched"
elif args[:2] == ["get", "service"]:
    out = "blue"
elif args[:2] == ["rollout", "status"]:
    pass
elif args[:3] == ["get", "job", "seed-fastfood"]:
    if data["job"] is not None:
        out = "seed-fastfood " + ("1" if data["job"] == "succeeded" else "")
elif args[:3] == ["get", "configmap", "menu-seed-pending"]:
    out = "configmap/menu-seed-pending" if data["pending"] else ""
elif args[:3] == ["create", "configmap", "menu-seed-pending"]:
    data["pending"] = True
elif args[:3] == ["delete", "configmap", "menu-seed-pending"]:
    data["pending"] = False
elif args[0] == "delete":
    if data["job"] is not None:
        out = 'job.batch "seed-fastfood" deleted'
    data["job"] = None
elif args[:2] == ["create", "configmap"]:
    pass
elif args[0] == "wait":
    rc = 0 if data["job"] == "succeeded" else 1
else:
    sys.exit(f"unexpected call: {args}")
state.write_text(json.dumps(data))
print(out, end="")
sys.exit(rc)
'''

# Creates only the slots that are missing, on the tag it is given, like setup-production.sh. The playbook runs it with
# bash, so bash hands it to Python.
FAKE_SETUP = r'''exec python3 - "$@" <<'PY'
import json, os, sys
from pathlib import Path
if Path(os.environ["FAIL_SETUP"]).exists():
    sys.exit(1)
# The run already holds the production lock, so the script must work under its name.
assert os.environ["LOCK_HOLDER"] == "ansible-playbook test", os.environ.get("LOCK_HOLDER")
state = Path(os.environ["STATE"])
data = json.loads(state.read_text())
for name in ("backend-blue", "backend-green", "frontend-blue", "frontend-green"):
    data["slots"].setdefault(name, f"howl2go-{name.split('-')[0]}:{sys.argv[2]}")
state.write_text(json.dumps(data))
print("[setup] 0 created")
PY
'''

FAKE_DOCKER = '#!/usr/bin/env python3\nimport json, os\nprint("COUNT=%d" % json.load(open(os.environ["STATE"]))["menu"])\n'


@unittest.skipUnless(shutil.which("ansible-playbook"), "Ansible is needed to run the production tasks")
class ProductionRerunTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.state = root / "state.json"
        self.set_state(uri=OLD_URI, version=7, annotations={}, restarts=[], job="succeeded", menu=MENU,
                       full_menu=MENU, seeds=0, seed_fails=False, pending=False, seed_images=[], slots=dict(RELEASED), key="", patches=[], argv=[])
        for name, body in (("k3s", FAKE_K3S), ("docker", FAKE_DOCKER)):
            (root / name).write_text(body)
            (root / name).chmod(0o700)
        # The setup script fails while this file exists, standing in for an API timeout.
        self.fail_setup = root / "fail-setup"
        setup = root / "scripts/release/setup-production.sh"
        setup.parent.mkdir(parents=True)
        setup.write_text(FAKE_SETUP)
        # Everything up to the HTTP checks, which need a real cluster.
        tasks = yaml.safe_load((TASKS / "main.yml").read_text())
        end = next(i for i, t in enumerate(tasks) if t["name"] == "Find the live backend Service address")
        (root / "main.yml").write_text(yaml.safe_dump(tasks[:end]).replace("/usr/local/bin/k3s", str(root / "k3s")))
        shutil.copy(TASKS / "count.yml", root / "count.yml")
        shutil.copytree(TASKS.parents[2] / "group_vars", root / "group_vars")
        (root / "play.yml").write_text(yaml.safe_dump([{
            "hosts": "localhost", "gather_facts": False,
            "vars": {"db_host": "db1", "revision_dir": str(root), "source_revision": {"stdout": REVISION},
                     "production_lock_holder": "ansible-playbook test"},
            "tasks": [{"ansible.builtin.include_tasks": str(root / "main.yml")}]}]))
        seed = root / "deploy/staging/seed/seed-job.yaml"
        seed.parent.mkdir(parents=True)
        shutil.copy(Path(__file__).resolve().parents[2] / "staging/seed/seed-job.yaml", seed)
        (root / "inventory").write_text(
            "localhost ansible_connection=local\n"
            "db1 ansible_connection=local mongo_app_user=howl2go mongo_app_password=pw mongo_bind_ip=10.40.128.20\n")
        self.cmd = ["ansible-playbook", "-i", str(root / "inventory"), str(root / "play.yml")]
        self.env = dict(os.environ, STATE=str(self.state), ANSIBLE_NOCOLOR="1", FAIL_SETUP=str(self.fail_setup),
                        PATH=f"{root}:{os.environ['PATH']}", GROQ_API_KEY="")

    def set_state(self, **changes):
        data = json.loads(self.state.read_text()) if self.state.exists() else {}
        data.update(changes)
        self.state.write_text(json.dumps(data))

    def data(self):
        return json.loads(self.state.read_text())

    def run_play(self, ok=True):
        result = subprocess.run(self.cmd, env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result

    def test_rerun_restarts_the_backend_after_a_failed_run_patched_the_secret(self):
        self.fail_setup.touch()
        self.run_play(ok=False)
        self.assertEqual(self.data()["uri"], NEW_URI)
        self.assertEqual(self.data()["restarts"], [])

        self.fail_setup.unlink()
        self.run_play()
        self.assertEqual(self.data()["restarts"], ["backend-blue", "backend-green"])

        self.assertIn("changed=0", self.run_play().stdout)
        self.assertEqual(self.data()["restarts"], ["backend-blue", "backend-green"])

    def test_rerun_restarts_the_backend_after_a_hand_edit_to_the_secret(self):
        self.run_play()
        # Someone points the Secret elsewhere and restarts by hand, which leaves the playbook's annotation as it was.
        self.set_state(uri="mongodb://other:27017/howl2go", version=self.data()["version"] + 1)
        self.run_play()
        self.assertEqual(self.data()["uri"], NEW_URI)
        self.assertEqual(self.data()["restarts"], ["backend-blue", "backend-green"] * 2)

    def test_a_key_onto_an_empty_or_different_one_is_set_once_and_restarts_the_backend(self):
        for old in ("", "old-dummy-key"):
            for key in (KEY, 'dummy-"quoted"\\back $HOME `id` %s & {{ x }} \'end'):
                with self.subTest(old=old, key=key):
                    self.set_state(uri=NEW_URI, key=old, patches=[], restarts=[], argv=[])
                    self.env["GROQ_API_KEY"] = key
                    self.cmd.append("-vvv")
                    output = self.run_play().stdout
                    self.cmd.pop()
                    # Nothing but the key is in the patch, so the URI, JWT and session secrets keep their values
                    self.assertEqual(self.data()["patches"], [{"GROQ_API_KEY": key}])
                    self.assertEqual(self.data()["restarts"], ["backend-blue", "backend-green"])
                    for value in (key, json.dumps(key)[1:-1]):
                        self.assertNotIn(value, output)
                        self.assertFalse(any(value in arg for arg in self.data()["argv"]))

                    self.assertIn("changed=0", self.run_play().stdout)
                    self.assertEqual(len(self.data()["patches"]), 1)
                    self.assertEqual(self.data()["restarts"], ["backend-blue", "backend-green"])

    def test_without_a_key_the_stored_one_stays(self):
        self.set_state(uri=NEW_URI, key=KEY)
        self.run_play()
        self.assertEqual((self.data()["key"], self.data()["patches"]), (KEY, []))

    def test_rerun_restarts_the_backend_after_a_failed_run_set_the_key(self):
        self.set_state(uri=NEW_URI)
        self.run_play()
        self.set_state(restarts=[])
        self.env["GROQ_API_KEY"] = KEY
        self.fail_setup.touch()
        self.run_play(ok=False)
        self.assertEqual((self.data()["key"], self.data()["restarts"]), (KEY, []))

        self.fail_setup.unlink()
        self.run_play()
        self.assertEqual((len(self.data()["patches"]), self.data()["restarts"]), (1, ["backend-blue", "backend-green"]))
        self.assertIn("changed=0", self.run_play().stdout)

    def test_a_secret_without_a_uri_gets_both_values(self):
        self.set_state(uri="")
        self.env["GROQ_API_KEY"] = KEY
        self.run_play()
        self.assertEqual((self.data()["uri"], self.data()["key"]), (NEW_URI, KEY))
        self.assertEqual(self.data()["restarts"], ["backend-blue", "backend-green"])

    def test_a_new_secret_gets_the_key(self):
        self.set_state(uri=None, job=None, menu=0, slots={})
        self.env["GROQ_API_KEY"] = KEY
        self.run_play()
        self.assertEqual((self.data()["key"], self.data()["patches"]), (KEY, []))
        self.assertIn("changed=0", self.run_play().stdout)

    def test_a_blank_production_namespace_starts_on_this_revision_and_seeds_once(self):
        self.set_state(uri=None, job=None, menu=0, slots={})
        self.run_play()
        self.assertEqual((self.data()["uri"], self.data()["seeds"]), (NEW_URI, 1))
        self.assertEqual(set(self.data()["slots"].values()),
                         {f"howl2go-backend:{REVISION}", f"howl2go-frontend:{REVISION}"})
        self.assertEqual(self.data()["seed_images"], [f"howl2go-backend:{REVISION}"])
        self.assertIn("changed=0", self.run_play().stdout)

    def test_a_seed_that_failed_part_way_runs_again_until_it_finishes(self):
        self.set_state(job=None, menu=0, seed_fails=True)
        self.run_play(ok=False)
        self.assertEqual((self.data()["menu"], self.data()["pending"]), (300, True))

        self.set_state(seed_fails=False)
        self.run_play()
        self.assertEqual((self.data()["seeds"], self.data()["menu"], self.data()["pending"]), (2, MENU, False))
        self.assertIn("changed=0", self.run_play().stdout)
        self.assertEqual(self.data()["seeds"], 2)

    def test_a_menu_loaded_without_this_playbook_is_left_alone(self):
        self.set_state(job=None, menu=300)
        self.run_play()
        self.assertEqual((self.data()["seeds"], self.data()["menu"]), (0, 300))

    def test_the_seed_runs_the_live_backend_image_not_this_revision(self):
        self.set_state(job=None, menu=0)
        self.run_play()
        self.assertEqual(self.data()["seed_images"], [RELEASED["backend-blue"]])
        # A released image may only be in the private registry
        self.assertEqual(self.data()["seed_pull_secrets"], [{"name": "ghcr-pull"}])

    def test_a_slot_on_a_moving_tag_stops_the_run_before_any_change(self):
        for image in ("howl2go-backend:dev", "howl2go-backend:latest", "howl2go-backend",
                      "registry.local:5000/howl2go-backend"):
            with self.subTest(image=image):
                self.set_state(uri=OLD_URI, version=7, restarts=[], slots=dict(RELEASED, **{"backend-green": image}))
                self.assertIn("backend-green=", self.run_play(ok=False).stdout)
                self.assertEqual((self.data()["uri"], self.data()["version"], self.data()["restarts"]),
                                 (OLD_URI, 7, []))


if __name__ == "__main__":
    unittest.main()
