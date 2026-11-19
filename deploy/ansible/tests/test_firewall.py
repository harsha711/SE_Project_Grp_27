"""Check the shared firewall script against a fake nft that keeps its rules in a file."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "files/firewall.sh"
# Lists rules as `nft -a list chain` does on Ubuntu 24.04, and applies the delete and insert lines of a batch.
FAKE_NFT = """#!{0}
import json, os, re, sys
args, fail = sys.argv[1:], os.environ["FAIL"]
state = json.load(open(os.environ["STATE"]))
if args[:2] == ["-a", "list"]:
    if fail == "list":
        sys.exit(42)
    for handle, rule in state.get(args[-1], []):
        print(f"\\t\\t{{rule}} # handle {{handle}}")
    sys.exit(0)
batch = sys.stdin.read()
if args[0] == "--check":
    open(os.environ["CHECKED"], "w").write(batch)
    sys.exit(42 if fail == "check" else 0)
if fail == "apply":
    sys.exit(42)
open(os.environ["APPLIED"], "w").write(batch)
for line in batch.splitlines():
    delete = re.fullmatch(r"delete rule ip filter (\\S+) handle (\\d+)", line)
    if delete:
        state[delete[1]] = [rule for rule in state[delete[1]] if rule[0] != int(delete[2])]
    else:
        chain, rule = re.fullmatch(r"insert rule ip filter (\\S+) (.*)", line).groups()
        state["next"] += 1
        state.setdefault(chain, []).insert(0, [state["next"], rule])
json.dump(state, open(os.environ["STATE"], "w"))
"""
POD_API = 'iifname "cni0" ip saddr 10.42.0.0/16 tcp dport { 6443, 9100, 10250 } accept comment "howl2go-pod-api"'
PEERS = ('ip saddr { 10.40.131.29, 10.40.131.81 } meta l4proto . th dport { tcp . 10250, udp . 8472, tcp . 6443, tcp . 9100 } '
         'accept comment "howl2go-peers 10.40.131.29,10.40.131.81"')
MONGO = 'ip saddr { 10.40.131.29, 10.40.131.81 } tcp dport 27017 accept comment "howl2go-mongo 10.40.131.29,10.40.131.81"'


class FirewallTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / "state.json"
        self.applied_file = self.root / "applied"
        self.checked = self.root / "checked"
        self.set_rules()
        (self.root / "nft").write_text(FAKE_NFT.format(sys.executable))
        (self.root / "nft").chmod(0o700)
        self.env = dict(os.environ, PATH=f"{self.root}:{os.environ['PATH']}", STATE=str(self.state),
                        CHECKED=str(self.checked), APPLIED=str(self.applied_file), FAIL="")
        self.env.pop("K3S_PEERS", None)
        self.env.pop("MONGO_PEERS", None)

    def set_rules(self, **chains):
        self.state.write_text(json.dumps({"next": 100, **chains}))

    def rules(self, chain):
        return [rule for _, rule in json.loads(self.state.read_text()).get(chain, [])]

    def applied(self):
        return self.applied_file.read_text().splitlines()

    def run_rules(self, **env):
        return subprocess.run(["bash", str(SCRIPT)], env=dict(self.env, **env), capture_output=True, text=True)

    def assert_updates_once(self, **env):
        """The run repairs the rules, and the run after it finds nothing to change."""
        result = self.run_rules(**env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("FIREWALL_UPDATED", result.stdout)
        before = self.state.read_text()
        result = self.run_rules(**env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("FIREWALL_UPDATED", result.stdout)
        self.assertEqual(self.state.read_text(), before)


class K3sFirewallTests(FirewallTests):
    def setUp(self):
        super().setUp()
        self.env["K3S_PEERS"] = "10.40.131.29,10.40.131.81"

    def test_scoped_rules_are_checked_then_applied_once(self):
        self.assert_updates_once()
        self.assertEqual(self.checked.read_text(), self.applied_file.read_text())
        self.assertEqual(self.rules("INPUT"), [PEERS, POD_API])
        self.assertEqual(self.rules("FORWARD"), [
            'oifname "cni0" ip daddr 10.42.0.0/16 accept comment "howl2go-pod-ingress"',
            'iifname "cni0" ip saddr 10.42.0.0/16 accept comment "howl2go-pod-egress"'])

    def test_changed_peers_replace_the_old_rule(self):
        self.assert_updates_once()
        self.assert_updates_once(K3S_PEERS="10.40.131.29,10.40.131.15")
        self.assertEqual(len(self.applied()), 2)
        self.assertEqual(self.rules("INPUT")[1], POD_API)
        self.assertIn("{ 10.40.131.15, 10.40.131.29 }", self.rules("INPUT")[0])

    def test_a_stale_rule_next_to_the_current_one_is_removed(self):
        self.set_rules(INPUT=[[7, PEERS], [8, PEERS.replace("131.81", "131.15")], [9, POD_API],
                              [10, '... accept comment "vcl-peers 10.40.131.15"']])
        self.assert_updates_once()
        self.assertEqual([line for line in self.applied() if " INPUT " in line],
                         ["delete rule ip filter INPUT handle 7", "delete rule ip filter INPUT handle 8",
                          f"insert rule ip filter INPUT {PEERS}"])
        self.assertEqual(self.rules("INPUT"), [PEERS, POD_API, '... accept comment "vcl-peers 10.40.131.15"'])

    def test_a_hand_edited_rule_that_keeps_its_comment_is_replaced(self):
        for chain, tagged, edited in (
                ("INPUT", PEERS, PEERS.replace("{ 10.40.131.29, 10.40.131.81 }", "0.0.0.0/0")),
                ("INPUT", PEERS, PEERS.replace("udp . 8472, ", "udp . 8472, tcp . 22, ")),
                ("INPUT", POD_API, POD_API.replace('iifname "cni0" ', "")),
                ("FORWARD", None, 'accept comment "howl2go-pod-ingress"')):
            with self.subTest(edited=edited):
                self.set_rules()
                self.assert_updates_once()
                state = json.loads(self.state.read_text())
                state[chain] = [[handle, edited if (tagged is None and "pod-ingress" in rule) or rule == tagged else rule]
                                for handle, rule in state[chain]]
                self.state.write_text(json.dumps(state))
                self.assert_updates_once()
                self.assertNotIn(edited, self.rules(chain))
                self.assertEqual(len(self.rules(chain)), 2)

    def test_tags_that_only_share_the_prefix_are_left_alone(self):
        lookalikes = [[20, '... accept comment "howl2go-peers-old 10.40.131.15"'],
                      [21, '... accept comment "howl2go-pod-api2"']]
        self.set_rules(INPUT=lookalikes)
        self.assert_updates_once()
        self.assertEqual(self.rules("INPUT")[2:], [rule for _, rule in lookalikes])

    def test_one_node_and_unsorted_nodes_match_how_nft_prints_them(self):
        for peers, listed in (("10.40.128.86", "ip saddr 10.40.128.86 meta"),
                              ("10.40.10.1,10.40.9.1", "ip saddr { 10.40.9.1, 10.40.10.1 } meta")):
            with self.subTest(peers=peers):
                self.set_rules()
                self.assert_updates_once(K3S_PEERS=peers)
                self.assertIn(listed, self.rules("INPUT")[0])

    def test_invalid_peers_change_nothing(self):
        for peers in ("", "10.40.131.29 } accept", "10.40.131.29,", "eth0"):
            with self.subTest(peers=peers):
                result = self.run_rules(K3S_PEERS=peers)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(self.applied_file.exists())

    def test_failures_stop_without_reporting_success(self):
        for failure in ("list", "check", "apply"):
            with self.subTest(failure=failure):
                result = self.run_rules(FAIL=failure)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("FIREWALL_UPDATED", result.stdout)
                self.assertFalse(self.applied_file.exists())

    def test_the_node_list_comes_from_the_inventory_not_from_the_hosts_in_the_run(self):
        # --limit shrinks ansible_play_hosts_all, so a list built from it drops the other nodes' access.
        play = (ROOT / "site.yml").read_text()
        peers = next(line for line in play.splitlines() if line.strip().startswith("k3s_peers:"))
        self.assertIn("k3s_nodes |", peers)
        self.assertIn("k3s_nodes: \"{{ groups['all'] | difference(groups['db'] | default([])) }}\"", play)
        self.assertNotIn("ansible_play_hosts", peers)


class MongoFirewallTests(FirewallTests):
    def setUp(self):
        super().setUp()
        self.env["MONGO_PEERS"] = "10.40.131.29,10.40.131.81"

    def test_one_scoped_rule_is_added_and_no_k3s_rule(self):
        self.assert_updates_once()
        self.assertEqual(self.rules("INPUT"), [MONGO])
        self.assertEqual(self.rules("FORWARD"), [])

    def test_older_rules_are_replaced_including_one_without_a_node_list(self):
        self.set_rules(INPUT=[[44, '... accept comment "howl2go-mongo"'],
                              [45, '... accept comment "howl2go-mongo 10.40.131.15"'],
                              [46, '... accept comment "howl2go-peers 10.40.131.29"']])
        self.assert_updates_once()
        self.assertEqual(self.rules("INPUT"), [MONGO, '... accept comment "howl2go-peers 10.40.131.29"'])

    def test_a_stale_rule_next_to_the_current_one_is_removed(self):
        self.set_rules(INPUT=[[9, MONGO], [10, MONGO.replace("131.81", "131.15")],
                              [11, '... accept comment "howl2go-mongodb-backup 10.40.131.15"']])
        self.assert_updates_once()
        self.assertEqual(self.rules("INPUT"), [MONGO, '... accept comment "howl2go-mongodb-backup 10.40.131.15"'])

    def test_a_hand_edited_rule_that_keeps_its_comment_is_replaced(self):
        for body in ("tcp dport 27017 accept", "ip saddr 0.0.0.0/0 accept",
                     "ip saddr { 10.40.131.29, 10.40.131.81 } tcp dport { 22, 27017 } accept"):
            with self.subTest(body=body):
                self.set_rules(INPUT=[[9, f'{body} comment "howl2go-mongo 10.40.131.29,10.40.131.81"']])
                self.assert_updates_once()
                self.assertEqual(self.rules("INPUT"), [MONGO])

    def test_a_current_rule_is_left_alone(self):
        for peers, listed in (("10.40.128.86", "10.40.128.86"), ("10.40.10.1,10.40.9.1", "{ 10.40.9.1, 10.40.10.1 }")):
            with self.subTest(peers=peers):
                self.set_rules(INPUT=[[3, f'ip saddr {listed} tcp dport 27017 accept comment "howl2go-mongo {peers}"']])
                result = self.run_rules(MONGO_PEERS=peers)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("FIREWALL_UPDATED", result.stdout)

    def test_invalid_peers_change_nothing(self):
        for peers in ("", "10.40.131.29 } accept", "10.40.131.29,"):
            with self.subTest(peers=peers):
                self.assertNotEqual(self.run_rules(MONGO_PEERS=peers).returncode, 0)
                self.assertFalse(self.applied_file.exists())


del FirewallTests  # the shared base has no tests of its own


if __name__ == "__main__":
    unittest.main()
