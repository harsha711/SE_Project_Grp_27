"""Check that the Groq key reaches the staging deploy script on stdin, never in the command Ansible runs over SSH."""
from pathlib import Path
import subprocess
import unittest

import yaml

SITE = Path(__file__).resolve().parents[1] / "site.yml"


class GroqKeyTests(unittest.TestCase):
    def setUp(self):
        play = yaml.safe_load(SITE.read_text())[0]
        tasks = play["tasks"][0]["block"]
        self.task = next(t for t in tasks if t["name"] == "Deploy staging without logging the optional Groq key")

    def test_the_key_is_not_in_the_environment_or_arguments(self):
        self.assertNotIn("GROQ_API_KEY", self.task["environment"])
        self.assertNotIn("GROQ", " ".join(self.task["ansible.builtin.command"]["argv"][3:]))
        self.assertTrue(self.task["no_log"])

    def test_the_wrapper_hands_the_key_on_exactly(self):
        argv = self.task["ansible.builtin.command"]["argv"]
        show = 'printf "%s|" "$GROQ_API_KEY" "$line"'
        # Ansible adds a trailing newline to stdin by default (stdin_add_newline); without one must work too.
        for key in ("gsk_abc 123", "", "a=b", "key=x"):
            for end in ("\n", ""):
                with self.subTest(key=key, newline=bool(end)):
                    out = subprocess.run(["bash", "-c", argv[2].replace('exec bash "$1"', show), argv[3]],
                                         input="key=" + key + end, capture_output=True, text=True, check=True).stdout
                    self.assertEqual(out, key + "||")


if __name__ == "__main__":
    unittest.main()
