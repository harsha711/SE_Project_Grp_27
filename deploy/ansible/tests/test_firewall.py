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
            'if [[ "$1" == list || "$2" == list ]]; then\n'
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
                        STATE=str(self.state), CHECKED=str(self.checked), FAIL="",
                        K3S_PEERS="10.40.131.29,10.40.131.81")

    def run_rules(self):
        return subprocess.run(["bash", str(SCRIPT)], env=self.env,
                              capture_output=True, text=True)

    def test_scoped_rules_are_checked_then_applied_once(self):
        result = self.run_rules()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("FIREWALL_UPDATED", result.stdout)
        self.assertEqual(self.checked.read_text(), self.state.read_text())
        rules = self.state.read_text().splitlines()
        self.assertEqual(len(rules), 4)
        self.assertTrue(all('"cni0"' in rule and "10.42.0.0/16" in rule for rule in rules[:3]))
        self.assertIn("tcp dport { 6443, 10250 }", rules[0])
        self.assertIn("ip saddr { 10.40.131.29,10.40.131.81 }", rules[3])
        self.assertIn("tcp . 6443, tcp . 10250, udp . 8472", rules[3])
        self.assertTrue(all(rule.startswith("insert rule ip filter ") for rule in rules))
        result = self.run_rules()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("FIREWALL_UPDATED", result.stdout)

    def test_changed_peers_replace_the_old_rule(self):
        self.assertEqual(self.run_rules().returncode, 0)
        pod_rules = self.state.read_text().splitlines()[:3]
        self.state.write_text("\n".join(pod_rules) + '\n... accept comment "howl2go-peers 10.40.131.29,10.40.131.15" # handle 17\n')
        result = self.run_rules()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.state.read_text().splitlines(), [
            "delete rule ip filter INPUT handle 17",
            'insert rule ip filter INPUT ip saddr { 10.40.131.29,10.40.131.81 } meta l4proto . th dport '
            '{ tcp . 6443, tcp . 10250, udp . 8472 } accept comment "howl2go-peers 10.40.131.29,10.40.131.81"',
        ])

    def test_invalid_peers_change_nothing(self):
        for peers in ("", "10.40.131.29 } accept", "10.40.131.29,", "eth0"):
            with self.subTest(peers=peers):
                self.env["K3S_PEERS"] = peers
                result = self.run_rules()
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(self.state.exists())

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
