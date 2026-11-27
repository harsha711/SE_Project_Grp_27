"""Check the deploy runner: only the deploy workflows run on it, and the admin and registration tokens stay off hosts."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

import yaml

ROLE = Path(__file__).resolve().parents[1] / "roles/runner"
CHECK = ROLE / "files/check-job.sh"
REPO = "octo/howl2go"


def check(workflow_ref, repository=REPO):
    env = dict(os.environ, GITHUB_WORKFLOW_REF=workflow_ref, GITHUB_REPOSITORY=repository)
    return subprocess.run(["bash", str(CHECK)], env=env, capture_output=True, text=True).returncode


class JobCheckTests(unittest.TestCase):
    def test_the_deploy_workflows_run_from_the_branches_they_deploy(self):
        for ref in (f"{REPO}/.github/workflows/production.yml@refs/heads/main",
                    f"{REPO}/.github/workflows/release-branch.yml@refs/heads/release/v0.5.0"):
            with self.subTest(ref=ref):
                self.assertEqual(check(ref), 0)

    def test_every_other_workflow_branch_or_repository_is_refused(self):
        for ref, repository in (
                (f"{REPO}/.github/workflows/production.yml@refs/heads/dev", REPO),
                (f"{REPO}/.github/workflows/production.yml@refs/pull/12/merge", REPO),
                (f"{REPO}/.github/workflows/release-branch.yml@refs/heads/main", REPO),
                (f"{REPO}/.github/workflows/release-branch.yml@refs/heads/feature/release/x", REPO),
                (f"{REPO}/.github/workflows/backend-ci.yml@refs/heads/main", REPO),
                (f"{REPO}/.github/workflows/production.yml@refs/heads/mainline", REPO),
                (f"fork/howl2go/.github/workflows/production.yml@refs/heads/main", REPO),
                (f"/.github/workflows/production.yml@refs/heads/main", ""),
                ("", REPO)):
            with self.subTest(ref=ref, repository=repository):
                self.assertEqual(check(ref, repository), 1)


class RunnerRoleTests(unittest.TestCase):
    def setUp(self):
        self.tasks = yaml.safe_load((ROLE / "tasks/main.yml").read_text())
        self.defaults = yaml.safe_load((ROLE / "defaults/main.yml").read_text())
        register = next(t for t in self.tasks if t["name"] == "Register the runner")
        self.block = {t["name"]: t for t in register["block"]}

    def test_the_release_is_pinned_and_checked(self):
        download = next(t for t in self.tasks if t["name"] == "Download the pinned runner release")
        self.assertIn("{{ runner_version }}", download["ansible.builtin.get_url"]["url"])
        self.assertEqual(download["ansible.builtin.get_url"]["checksum"], "sha256:{{ runner_sha256 }}")
        self.assertRegex(self.defaults["runner_sha256"], "^[0-9a-f]{64}$")

    def test_it_registers_with_only_the_deploy_label_after_deleting_the_last_reservations_runner(self):
        argv = self.block["Register the runner with only the deploy label"]["ansible.builtin.command"]["argv"]
        self.assertEqual(argv[argv.index("--labels") + 1], "deploy")
        self.assertIn("--no-default-labels", argv)
        self.assertNotIn("--replace", argv)  # it keeps the old session alive
        self.assertEqual(argv[:3], ["runuser", "-u", "{{ runner_user }}"])
        names = list(self.block)
        self.assertLess(names.index("Delete the previous reservation's runner"), names.index("Register the runner with only the deploy label"))
        delete = self.block["Delete the previous reservation's runner"]
        self.assertEqual(delete["ansible.builtin.uri"]["method"], "DELETE")
        self.assertIn("selectattr('name', 'eq', runner_name)", delete["loop"])
        for name in ("Find the previous reservation's runner", "Delete the previous reservation's runner"):
            self.assertEqual(self.block[name]["delegate_to"], "localhost")
            self.assertTrue(self.block[name]["no_log"])

    def test_the_tokens_stay_out_of_arguments_environments_and_logs(self):
        ask = self.block["Ask GitHub for a registration token"]
        self.assertEqual(ask["delegate_to"], "localhost")
        self.assertTrue(ask["no_log"])
        register = self.block["Register the runner with only the deploy label"]
        argv = " ".join(register["ansible.builtin.command"]["argv"])
        self.assertNotIn("--token", argv)
        self.assertNotIn("runner_registration", argv)
        self.assertNotIn("environment", register)
        self.assertEqual(register["ansible.builtin.command"]["stdin"], "token={{ runner_registration.json.token }}")
        self.assertTrue(register["no_log"])
        wait = next(t for t in self.tasks if t["name"] == "Wait for the runner to show online in the repository")
        self.assertEqual(wait["delegate_to"], "localhost")
        self.assertTrue(wait["no_log"])

    def test_the_stdin_wrapper_hands_the_token_on_exactly(self):
        argv = self.block["Register the runner with only the deploy label"]["ansible.builtin.command"]["argv"]
        script = argv[argv.index("-c") + 1].replace('exec ./config.sh "$@"', 'printf "%s|%s" "$ACTIONS_RUNNER_INPUT_TOKEN" "$*"')
        # Ansible adds a trailing newline to stdin by default (stdin_add_newline); without one must work too.
        for token in ("AABBCC", "", "a=b"):
            for end in ("\n", ""):
                with self.subTest(token=token, newline=bool(end)):
                    out = subprocess.run(["bash", "-c", script, "config", "--unattended"], input="token=" + token + end,
                                         capture_output=True, text=True, check=True).stdout
                    self.assertEqual(out, token + "|--unattended")

    def test_the_job_check_and_its_settings_are_owned_by_root(self):
        settings = next(t for t in self.tasks if t["name"] == "Set the runner's environment and job check")
        self.assertEqual(settings["ansible.builtin.copy"]["owner"], "root")
        env = next(i for i in settings["loop"] if i["name"] == ".env")["content"]
        self.assertIn("ACTIONS_RUNNER_HOOK_JOB_STARTED={{ runner_dir }}/check-job.sh", env)
        # Without it every kubectl call in a job warns about the server's root-only K3s config directory
        self.assertIn("K3S_CONFIG_FILE=/dev/null", env)

    def test_a_restart_stops_the_old_listener(self):
        unit = (ROLE / "templates/howl2go-runner.service.j2").read_text()
        self.assertIn("Environment=RUNNER_MANUALLY_TRAP_SIG=1", unit)
        self.assertIn("KillMode=mixed", unit)

    def test_the_repository_is_read_from_every_form_of_origin_remote(self):
        remotes = ["github-ncsu:octo/howl2go.git", "git@github.com:octo/howl2go.git", "https://github.com/octo/howl2go.git",
                   "https://github.com/octo/howl2go", "ssh://git@github.com:22/octo/howl2go.git/"]
        with tempfile.TemporaryDirectory() as temp:
            playbook = Path(temp) / "render.yml"
            playbook.write_text(yaml.safe_dump([{
                "hosts": "localhost", "gather_facts": False, "vars_files": [str(ROLE / "defaults/main.yml")],
                "tasks": [{"ansible.builtin.debug": {"msg": "{{ runner_repository }}"}, "loop": remotes,
                           "vars": {"runner_origin": {"stdout": "{{ item }}"}}}]}]))
            out = subprocess.run(["ansible-playbook", "-i", "localhost,", "-c", "local", str(playbook)],
                                 env=dict(os.environ, ANSIBLE_LOCALHOST_WARNING="False"),
                                 capture_output=True, text=True, check=True).stdout
        self.assertEqual(out.count('"msg": "octo/howl2go"'), len(remotes), out)


if __name__ == "__main__":
    unittest.main()
