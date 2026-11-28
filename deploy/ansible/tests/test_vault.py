"""Run site.yml's secret checks against throwaway vaults: where the values come from and what stops the run."""
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile
import unittest

import yaml

ANSIBLE = Path(__file__).resolve().parents[1]
SITE = yaml.safe_load((ANSIBLE / "site.yml").read_text())
NAMES = ("Load the Ansible Vault file", "Check GRAFANA_ADMIN_PASSWORD on the controller",
         "Check GROQ_API_KEY on the controller")
VAULT = ("vault_groq_api_key: 'vault-dummy-groq'\nvault_grafana_admin_password: 'VaultDummy12345'\n"
         "vault_github_admin_token: 'vault-dummy-github'\n")


@unittest.skipUnless(shutil.which("ansible-vault"), "Ansible is needed to run the secret checks")
class VaultTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        shutil.copytree(ANSIBLE / "group_vars", self.root / "group_vars")
        self.seen = self.root / "seen"
        # The server writes what its roles would get; the agent comes first, so run_once runs the checks there.
        (self.root / "inventory").write_text(
            "[agents]\nagent1 ansible_connection=local\n[server]\nserver1 ansible_connection=local\n")
        values = {"dest": str(self.seen), "content": "{{ groq_api_key }}|{{ grafana_admin_password }}"}
        self.token = self.root / "token"
        # What the runner role would get, from its own default
        runner = yaml.safe_load((ANSIBLE / "roles/runner/defaults/main.yml").read_text())["runner_admin_token"]
        token = {"dest": str(self.token), "content": runner + "|"}
        (self.root / "site.yml").write_text(yaml.safe_dump([
            {"hosts": "all", "gather_facts": False, "any_errors_fatal": True,
             "vars": {"k3s_server_host": "server1"},
             "pre_tasks": [t for t in SITE[0]["pre_tasks"] if t["name"] in NAMES],
             "tasks": [{"ansible.builtin.file": {"path": str(self.root / "{{ inventory_hostname }}-changed"),
                                                 "state": "touch"}}]},
            # Like the production play, a later one: the values have to last.
            {"hosts": "server", "gather_facts": False,
             "tasks": [{"ansible.builtin.copy": values, "no_log": True},
                       {"ansible.builtin.copy": token, "no_log": True}]}]))
        self.password = self.root / "password"
        self.password.write_text("dummy-vault-password\n")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("ANSIBLE_")}
        self.env.update(ANSIBLE_NOCOLOR="1", GROQ_API_KEY="", GRAFANA_ADMIN_PASSWORD="", GITHUB_ADMIN_TOKEN="")

    def vault(self, content=VAULT, encrypt=True):
        path = self.root / "vault.yml"
        path.write_text(content)
        if encrypt:
            subprocess.run(["ansible-vault", "encrypt", "--vault-password-file", str(self.password), str(path)],
                           env=self.env, capture_output=True, check=True)

    def run_play(self, *args, password=True, ok=True):
        self.seen.unlink(missing_ok=True)
        cmd = ["ansible-playbook", "-vvv", "-i", str(self.root / "inventory"), str(self.root / "site.yml"), *args]
        if password:
            cmd += ["--vault-password-file", str(self.password)]
        result = subprocess.run(cmd, env=self.env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode == 0, ok, output)
        for value in ("vault-dummy-groq", "VaultDummy12345", "vault-dummy-github", "dummy-vault-password"):
            self.assertNotIn(value, output)
        if not ok:
            self.assertEqual(list(self.root.glob("*-changed")), [], output)
            self.assertIn("Nothing was changed.", output)
        return output

    def test_every_check_runs_before_anything_is_changed(self):
        names = [t["name"] for t in SITE[0]["pre_tasks"]]
        self.assertEqual([n for n in names if n in NAMES], list(NAMES))
        self.assertLess(names.index(NAMES[-1]), names.index("Allocate a temporary controller archive"))

    def test_the_secrets_are_read_in_one_place(self):
        lookup = re.compile(r"lookup\([^)]*(GROQ_API_KEY|GRAFANA_ADMIN_PASSWORD|GITHUB_ADMIN_TOKEN)")
        files = [p for p in ANSIBLE.rglob("*.yml") if lookup.search(p.read_text())]
        self.assertEqual(files, [ANSIBLE / "group_vars/all.yml"])

    def test_vault_values_reach_the_server(self):
        self.vault()
        self.run_play()
        self.assertEqual(self.seen.read_text(), "vault-dummy-groq|VaultDummy12345")

    def test_a_set_environment_variable_wins_and_an_empty_one_does_not(self):
        self.vault()
        self.env["GROQ_API_KEY"] = "env-dummy-groq"
        self.run_play()
        self.assertEqual(self.seen.read_text(), "env-dummy-groq|VaultDummy12345")
        self.env.update(GROQ_API_KEY="", GRAFANA_ADMIN_PASSWORD="EnvDummy123456")
        self.run_play()
        self.assertEqual(self.seen.read_text(), "vault-dummy-groq|EnvDummy123456")

    def test_the_runner_token_comes_from_the_vault_unless_the_environment_sets_one(self):
        self.vault()
        self.run_play()
        self.assertEqual(self.token.read_text(), "vault-dummy-github|")
        self.env["GITHUB_ADMIN_TOKEN"] = "env-dummy-github"
        self.run_play()
        self.assertEqual(self.token.read_text(), "env-dummy-github|")
        # Without either, the role sees an empty token and skips registration.
        self.env["GITHUB_ADMIN_TOKEN"] = ""
        self.vault(VAULT.replace("'vault-dummy-github'", "''"))
        self.run_play()
        self.assertEqual(self.token.read_text(), "|")

    def test_without_a_vault_file_the_environment_is_enough(self):
        for key in ("env-dummy-groq", ""):
            self.env.update(GROQ_API_KEY=key, GRAFANA_ADMIN_PASSWORD="EnvDummy123456")
            self.run_play(password=False)
            self.assertEqual(self.seen.read_text(), f"{key}|EnvDummy123456")

    def test_a_vault_that_cannot_be_decrypted_stops_the_run(self):
        self.vault()
        # Not even when the environment has both values: the run would silently differ from the vault.
        self.env.update(GROQ_API_KEY="env-dummy-groq", GRAFANA_ADMIN_PASSWORD="EnvDummy123456")
        self.assertIn("vault password is missing or wrong", self.run_play(password=False, ok=False))
        self.password.write_text("another-password\n")
        self.assertIn("vault password is missing or wrong", self.run_play(ok=False))

    def test_a_damaged_or_plain_text_vault_stops_the_run(self):
        self.vault(encrypt=False)
        self.run_play(ok=False)
        self.vault("just text\n")
        self.run_play(ok=False)
        self.vault()
        path = self.root / "vault.yml"
        path.write_text(path.read_text()[:-40] + "\n")
        self.run_play(ok=False)

    def test_an_invalid_grafana_password_stops_the_run_from_either_source(self):
        for bad in ("", "short", "VaultDummy-12345", "VaultDummy12345 "):
            with self.subTest(bad=bad):
                self.vault(f"vault_grafana_admin_password: '{bad}'\n")
                self.env["GRAFANA_ADMIN_PASSWORD"] = ""
                self.run_play(ok=False)
                if bad:
                    self.vault()
                    self.env["GRAFANA_ADMIN_PASSWORD"] = bad
                    self.run_play(ok=False)

    def test_a_missing_or_empty_groq_key_is_allowed_and_a_two_line_one_is_not(self):
        for line in ("", "vault_groq_api_key:\n", "vault_groq_api_key: ''\n"):
            self.vault(line + "vault_grafana_admin_password: 'VaultDummy12345'\n")
            self.run_play()
            self.assertEqual(self.seen.read_text(), "|VaultDummy12345")
        for marker in list(self.root.glob("*-changed")):
            marker.unlink()
        self.vault("vault_groq_api_key: |\n  vault-dummy-groq\nvault_grafana_admin_password: 'VaultDummy12345'\n")
        self.run_play(ok=False)

    def test_the_vault_cannot_replace_other_variables(self):
        self.vault(VAULT + "groq_api_key: 'replaced'\n")
        self.run_play()
        self.assertEqual(self.seen.read_text(), "vault-dummy-groq|VaultDummy12345")

    def test_a_run_without_the_server_needs_no_vault_password(self):
        self.vault()
        self.run_play("--limit", "agent1", password=False)
        self.run_play("--limit", "server1")
        self.assertEqual(self.seen.read_text(), "vault-dummy-groq|VaultDummy12345")

    def test_the_example_holds_no_usable_value(self):
        self.vault((ANSIBLE / "vault.example.yml").read_text())
        self.run_play(ok=False)


if __name__ == "__main__":
    unittest.main()
