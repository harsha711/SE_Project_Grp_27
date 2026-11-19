"""Check that production-changing scripts take one lock and fail before changing anything while another run holds it."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


RELEASE = Path(__file__).resolve().parents[3] / "scripts/release"
# Keeps the Lease in a JSON file, with the API server's create and replace rules. Every other call is recorded.
FAKE_KUBECTL = """#!{0}
import json, os, sys, yaml
args, path = sys.argv[1:], os.environ["STATE"]
state = json.load(open(path))
lease = state["lease"]
if args[:1] in (["create"], ["replace"]):
    new = yaml.safe_load(sys.stdin)
    assert new["kind"] == "Lease", new
    if args[0] == "create" and lease:
        sys.exit('Error from server (AlreadyExists): leases.coordination.k8s.io "production-change" already exists')
    if args[0] == "replace" and (not lease or new["metadata"]["resourceVersion"] != lease["version"]):
        sys.exit("Error from server (Conflict): the object has been modified")
    state["lease"] = dict(new["spec"], version=str(int(lease["version"]) + 1 if lease else 1))
elif args[:2] == ["get", "lease"]:
    if "--ignore-not-found" in args:
        print(lease["holderIdentity"] + "\\t" + lease["version"] if lease else "")
        if state.get("taken_over_after_read"):
            # Another run takes the lock over between this read and the delete.
            state["lease"] = dict(lease, holderIdentity="release 43", version=str(int(lease["version"]) + 1))
    elif not lease:
        sys.exit("Error from server (NotFound)")
    else:
        print("\\t".join([lease["holderIdentity"], lease["renewTime"], str(lease["leaseDurationSeconds"]), lease["version"]]))
elif args[:2] == ["delete", "--raw"]:
    assert args[2] == "/apis/coordination.k8s.io/v1/namespaces/production/leases/production-change", args
    if json.load(sys.stdin)["preconditions"]["resourceVersion"] != lease.get("version"):
        sys.exit("Error from server (Conflict): the ResourceVersion in the precondition does not match")
    state["lease"] = {{}}
else:
    state["other"].append(args[:2])
json.dump(state, open(path, "w"))
"""
SCRIPTS = (("deploy-candidate.sh", "backend", "howl2go-backend:1.2.0", "1.2.0", "production"),
           ("switch-slot.sh", "backend", "production"),
           ("rollback.sh", "backend", "production"))


class ProductionLockTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.state = root / "state.json"
        self.set_lease({})
        (root / "kubectl").write_text(FAKE_KUBECTL.format(sys.executable))
        (root / "kubectl").chmod(0o700)
        self.env = dict(os.environ, PATH=f"{root}:{os.environ['PATH']}", STATE=str(self.state), OUT_DIR=str(root / "out"))
        self.env.pop("LOCK_HOLDER", None)

    def set_lease(self, lease):
        self.state.write_text(json.dumps({"lease": lease, "other": []}))

    def held_by(self, holder, renewed="2999-01-01T00:00:00.000000Z"):
        self.set_lease({"holderIdentity": holder, "renewTime": renewed, "leaseDurationSeconds": 1800, "version": "7"})

    def data(self):
        return json.loads(self.state.read_text())

    def run_script(self, *args, **env):
        return subprocess.run(["bash", str(RELEASE / args[0]), *args[1:]], env=dict(self.env, **env),
                              capture_output=True, text=True)

    def test_every_script_fails_before_touching_production_while_another_run_holds_the_lock(self):
        for args in SCRIPTS + (("setup-production.sh", "production", "1.2.0"), ("lock.sh", "acquire", "production")):
            with self.subTest(script=args[0]):
                self.held_by("ansible-playbook abc123")
                result = self.run_script(*args, LOCK_HOLDER="release 42" if args[0] == "lock.sh" else "")
                self.assertEqual(result.returncode, 1)
                self.assertIn("locked by 'ansible-playbook abc123'", result.stderr)
                self.assertIn("kubectl delete lease production-change -n production", result.stderr)
                self.assertEqual(self.data()["other"], [])
                self.assertEqual(self.data()["lease"]["holderIdentity"], "ansible-playbook abc123")

    def test_a_script_on_its_own_releases_the_lock_when_it_exits_even_on_failure(self):
        for args in SCRIPTS:
            with self.subTest(script=args[0]):
                self.set_lease({})
                # The fake cluster has no Services, so each script fails after taking the lock.
                result = self.run_script(*args)
                self.assertEqual(result.returncode, 1)
                self.assertNotIn("locked by", result.stderr)
                self.assertNotEqual(self.data()["other"], [])
                self.assertEqual(self.data()["lease"], {})

    def test_scripts_run_under_the_holder_of_a_release_wide_lock_and_leave_it_held(self):
        result = self.run_script("lock.sh", "acquire", "production", LOCK_HOLDER="release 42")
        self.assertEqual(result.returncode, 0, result.stderr)
        for args in SCRIPTS:
            with self.subTest(script=args[0]):
                result = self.run_script(*args, LOCK_HOLDER="release 42")
                self.assertNotIn("locked by", result.stderr)
                self.assertEqual(self.data()["lease"]["holderIdentity"], "release 42")
        # Someone else can neither release it nor work under it.
        self.assertEqual(self.run_script("lock.sh", "release", "production", LOCK_HOLDER="other").returncode, 0)
        self.assertEqual(self.data()["lease"]["holderIdentity"], "release 42")
        self.assertEqual(self.run_script("rollback.sh", "backend", "production").returncode, 1)
        result = self.run_script("lock.sh", "release", "production", LOCK_HOLDER="release 42")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.data()["lease"], {})

    def test_a_lock_left_by_a_crashed_run_is_taken_over_once_it_expires(self):
        self.held_by("release 41", renewed="2020-01-01T00:00:00.000000Z")
        result = self.run_script("lock.sh", "acquire", "production", LOCK_HOLDER="release 42")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("taking over", result.stdout)
        self.assertEqual(self.data()["lease"]["holderIdentity"], "release 42")

    def test_a_lock_taken_over_while_being_released_stays_with_its_new_holder(self):
        self.held_by("release 42")
        state = self.data()
        self.state.write_text(json.dumps(dict(state, taken_over_after_read=True)))
        result = self.run_script("lock.sh", "release", "production", LOCK_HOLDER="release 42")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("changed hands", result.stdout)
        self.assertEqual(self.data()["lease"]["holderIdentity"], "release 43")

    def test_a_lock_with_an_unreadable_time_stays_held(self):
        self.held_by("release 41", renewed="soon")
        self.assertEqual(self.run_script("lock.sh", "acquire", "production", LOCK_HOLDER="release 42").returncode, 1)
        self.assertEqual(self.data()["lease"]["holderIdentity"], "release 41")

    def test_bad_input_is_refused_before_kubectl(self):
        for args, holder in ((("lock.sh", "acquire", "production"), ""), (("lock.sh", "acquire", "production"), 'a"b'),
                             (("lock.sh", "acquire", "Bad_NS"), "release 42"), (("lock.sh", "hold", "production"), "release 42")):
            with self.subTest(args=args, holder=holder):
                self.assertEqual(self.run_script(*args, LOCK_HOLDER=holder).returncode, 1)
                self.assertEqual(self.data(), {"lease": {}, "other": []})


class PlaybookLockHolderTests(unittest.TestCase):
    def setUp(self):
        import yaml
        self.site = yaml.safe_load((RELEASE.parents[1] / "deploy/ansible/site.yml").read_text())

    def play(self, name):
        return next(p for p in self.site if p["name"] == name)

    def test_the_lock_is_taken_before_the_first_change_under_this_runs_own_name(self):
        block = self.play("Provision VCL staging")["tasks"][0]
        names = [t["name"] for t in block["block"]]
        self.assertLess(names.index("Name this run's lock holder"), names.index("Take the production lock before changing any host"))
        self.assertLess(names.index("Take the production lock before changing any host"), names.index("Install the K3s platform"))
        holder = block["block"][names.index("Name this run's lock holder")]["ansible.builtin.set_fact"]["production_lock_holder"]
        # A commit alone would let two runs of it share the lock.
        self.assertIn("now(", holder)
        self.assertIn("random", holder)
        take = block["block"][names.index("Take the production lock before changing any host")]
        self.assertEqual(take["environment"]["LOCK_HOLDER"], "{{ production_lock_holder }}")

    def test_every_play_releases_the_lock_when_it_fails(self):
        for name in ("Provision VCL staging", "Provision the production database host"):
            with self.subTest(play=name):
                [block] = self.play(name)["tasks"]
                self.assertEqual(block["rescue"][0]["ansible.builtin.include_tasks"], "tasks/release-lock-after-failure.yml")
        [block] = self.play("Deploy production against the database host")["tasks"]
        self.assertEqual(block["block"][0]["name"], "Take the production lock")
        for task in (block["block"][0], block["always"][0]):
            self.assertEqual(task["environment"]["LOCK_HOLDER"], "{{ production_lock_holder }}")

    def test_a_run_without_a_database_host_still_takes_the_lock_and_releases_it(self):
        # Such a run still changes K3s, Traefik and monitoring in a cluster that may run production.
        block = self.play("Provision VCL staging")["tasks"][0]["block"]
        check = next(t for t in block if t["name"] == "Check whether the cluster is running")
        self.assertEqual(check["when"], "k3s_is_server")
        # Released at the end of this play, not in the production play: with an inline inventory there is no server
        # group, so that play matches no host and never runs.
        self.assertEqual(self.play("Deploy production against the database host")["hosts"], "server")
        self.assertEqual(block[-1]["name"], "Release the production lock when the inventory has no database host")
        release = block[-1]
        [skip] = self.play("Deploy production against the database host")["pre_tasks"]
        self.assertEqual(skip["ansible.builtin.meta"], "end_play")
        self.assertEqual(release["ansible.builtin.command"]["argv"][2:], ["release", "production"])
        self.assertIn("groups['db'] | default([]) | length == 0", release["when"])
        self.assertIn("production_lock_taken.rc", release["when"])
        self.assertEqual(release["environment"]["LOCK_HOLDER"], "{{ production_lock_holder }}")


if __name__ == "__main__":
    unittest.main()
