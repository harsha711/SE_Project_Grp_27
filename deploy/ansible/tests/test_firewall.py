"""Check scoped firewall transactions without changing the host firewall."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "roles/k3s/files/firewall.sh"


class FirewallTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / "rules"
        self.checked = self.root / "checked"
        nft = self.root / "nft"
        nft.write_text(
            '#!/bin/bash\n'
            'set -eu\n'
            'if [[ "$1" == list ]]; then\n'
            '  [[ "$FAIL" != list ]] || exit 42\n'
            '  if [[ -f "$STATE" ]]; then cat "$STATE"; fi\n'
            'elif [[ "$1" == --check ]]; then\n'
            '  cat > "$CHECKED"\n'
            '  [[ "$FAIL" != check ]] || exit 42\n'
            'else\n'
            '  [[ "$FAIL" != apply ]] || exit 42\n'
            '  cat > "$STATE"\n'
            'fi\n'
        )
        nft.chmod(0o700)
        self.env = dict(os.environ, PATH=f"{self.root}:{os.environ['PATH']}",
                        STATE=str(self.state), CHECKED=str(self.checked), FAIL="")

    def run_rules(self):
        return subprocess.run(["bash", str(SCRIPT)], env=self.env,
                              capture_output=True, text=True)

    def test_scoped_rules_are_checked_then_applied_once(self):
        result = self.run_rules()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("FIREWALL_UPDATED", result.stdout)
        self.assertEqual(self.checked.read_text(), self.state.read_text())
        rules = self.state.read_text().splitlines()
        self.assertEqual(len(rules), 3)
        self.assertTrue(all('"cni0"' in rule and "10.42.0.0/16" in rule for rule in rules))
        self.assertIn("tcp dport { 6443, 10250 }", rules[0])
        self.assertTrue(all(rule.startswith("insert rule ip filter ") for rule in rules))
        result = self.run_rules()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("FIREWALL_UPDATED", result.stdout)

    def test_failures_stop_without_reporting_success(self):
        for failure in ("list", "check", "apply"):
            with self.subTest(failure=failure):
                self.env["FAIL"] = failure
                result = self.run_rules()
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("FIREWALL_UPDATED", result.stdout)
                self.assertFalse(self.state.exists())


if __name__ == "__main__":
    unittest.main()
