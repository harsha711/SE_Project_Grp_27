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
OLD_URI = "mongodb://howl2go:pw@10.40.128.10:27017/howl2go?authSource=admin"
NEW_URI = "mongodb://howl2go:pw@10.40.128.20:27017/howl2go?authSource=admin"
MENU = 1146

# Keeps the Secret, Deployment annotations, seed Job and menu count in a JSON file, like the API server and MongoDB would.
FAKE_K3S = r'''#!/usr/bin/env python3
import base64, json, os, sys
from pathlib import Path
state = Path(os.environ["STATE"])
data = json.loads(state.read_text())
args = sys.argv[2:]
out, rc = "", 0
if args[:3] == ["get", "secret", "backend-secrets"]:
    if "{.metadata.resourceVersion}" in args[-1]:
        out = str(data["version"])
    elif data["uri"] is not None:
        out = "backend-secrets " + base64.b64encode(data["uri"].encode()).decode()
elif args[:2] == ["create", "-n"] and args[-1] == "-":
    data["uri"] = json.load(sys.stdin)["stringData"]["MONGODB_URI"]
    data["version"] += 1
elif args[:2] == ["patch", "secret"]:
    data["uri"] = json.load(sys.stdin)["stringData"]["MONGODB_URI"]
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
elif args[0] == "delete":
    if data["job"] is not None:
        out = 'job.batch "seed-fastfood" deleted'
    data["job"] = None
elif args[:2] == ["create", "configmap"]:
    pass
elif args[:2] == ["create", "-n"]:
    data["seeds"] += 1
    data["job"] = "failed" if data["seed_fails"] else "succeeded"
    data["menu"] = 300 if data["seed_fails"] else data["full_menu"]
elif args[0] == "wait":
    rc = 0 if data["job"] == "succeeded" else 1
else:
    sys.exit(f"unexpected call: {args}")
state.write_text(json.dumps(data))
print(out, end="")
sys.exit(rc)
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
                       full_menu=MENU, seed_fails=False, seeds=0)
        for name, body in (("k3s", FAKE_K3S), ("docker", FAKE_DOCKER)):
            (root / name).write_text(body)
            (root / name).chmod(0o700)
        # The setup script fails while this file exists, standing in for an API timeout.
        self.fail_setup = root / "fail-setup"
        setup = root / "scripts/release/setup-production.sh"
        setup.parent.mkdir(parents=True)
        setup.write_text(f'[[ ! -e "{self.fail_setup}" ]] || exit 1\necho "[setup] 0 created"\n')
        # Everything up to the HTTP checks, which need a real cluster.
        tasks = yaml.safe_load((TASKS / "main.yml").read_text())
        end = next(i for i, t in enumerate(tasks) if t["name"] == "Find the live backend Service address")
        (root / "main.yml").write_text(yaml.safe_dump(tasks[:end]).replace("/usr/local/bin/k3s", str(root / "k3s")))
        shutil.copy(TASKS / "count.yml", root / "count.yml")
        (root / "play.yml").write_text(yaml.safe_dump([{
            "hosts": "localhost", "gather_facts": False,
            "vars": {"db_host": "db1", "revision_dir": str(root)},
            "tasks": [{"ansible.builtin.include_tasks": str(root / "main.yml")}]}]))
        (root / "inventory").write_text(
            "localhost ansible_connection=local\n"
            "db1 ansible_connection=local mongo_user=howl2go mongo_password=pw mongo_bind_ip=10.40.128.20\n")
        self.cmd = ["ansible-playbook", "-i", str(root / "inventory"), str(root / "play.yml")]
        self.env = dict(os.environ, STATE=str(self.state), ANSIBLE_NOCOLOR="1",
                        PATH=f"{root}:{os.environ['PATH']}")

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

    def test_a_blank_production_namespace_gets_a_secret_and_seed_once(self):
        self.set_state(uri=None, job=None, menu=0)
        self.run_play()
        self.assertEqual((self.data()["uri"], self.data()["seeds"]), (NEW_URI, 1))
        self.assertIn("changed=0", self.run_play().stdout)


if __name__ == "__main__":
    unittest.main()
