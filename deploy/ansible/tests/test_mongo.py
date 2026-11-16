"""Check the database host scripts against fake nft and docker commands."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


FILES = Path(__file__).resolve().parents[1] / "roles/mongo/files"
# `nft -a list chain` output, captured on Ubuntu 24.04: set elements in numeric order, comma and space separated
CURRENT = ('\t\tip saddr { 10.40.131.29, 10.40.131.81 } tcp dport 27017 accept '
           'comment "howl2go-mongo 10.40.131.29,10.40.131.81" # handle 9\n')


class MongoScriptTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.rules = self.root / "rules"
        self.calls = self.root / "calls"
        self.env_file = self.root / "mongo.env"
        self.env_file.write_text("MONGO_INITDB_ROOT_USERNAME=howl2go\n")
        (self.root / "nft").write_text(
            '#!/bin/bash\n'
            'if [[ "$1" == -a ]]; then cat "$RULES" 2>/dev/null; exit 0; fi\n'
            'if [[ "$1" == --check ]]; then cat >/dev/null; exit 0; fi\n'
            'cat > "$RULES.applied"\n'
        )
        (self.root / "docker").write_text(
            '#!/bin/bash\n'
            'echo "$*" >> "$CALLS"\n'
            'if [[ "$1 $2" == "container ls" ]]; then\n'
            '  [[ -z "$LS_RC" ]] || exit "$LS_RC"; echo other-mongo; [[ -z "$HAVE" ]] || echo howl2go-mongo; fi\n'
            'if [[ "$1" == inspect ]]; then [[ -z "$INSPECT_RC" ]] || exit "$INSPECT_RC"; echo "$HAVE"; fi\n'
            'if [[ "$1 $2" == "image inspect" ]]; then [[ -n "$IMAGE_PRESENT" ]] || exit 1; fi\n'
            'if [[ "$1" == pull ]]; then exit "${PULL_RC:-0}"; fi\n'
            'if [[ "$1" == exec ]]; then echo DUMP; exit "${EXEC_RC:-0}"; fi\n'
        )
        for tool in ("nft", "docker"):
            (self.root / tool).chmod(0o700)
        self.env = dict(os.environ, PATH=f"{self.root}:{os.environ['PATH']}", RULES=str(self.rules),
                        CALLS=str(self.calls), HAVE="", MONGO_PEERS="10.40.131.29,10.40.131.81")

    def run_script(self, name, *args, **env):
        return subprocess.run(["bash", str(FILES / name), *args], env=dict(self.env, **env), capture_output=True,
                              text=True)

    def applied(self):
        path = Path(f"{self.rules}.applied")
        return path.read_text().splitlines() if path.exists() else []

    def test_firewall_adds_one_scoped_rule_then_does_nothing(self):
        result = self.run_script("firewall.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("FIREWALL_UPDATED", result.stdout)
        self.assertEqual(self.applied(), [
            'insert rule ip filter INPUT ip saddr { 10.40.131.29,10.40.131.81 } tcp dport 27017 '
            'accept comment "howl2go-mongo 10.40.131.29,10.40.131.81"'])
        self.rules.write_text(CURRENT)
        result = self.run_script("firewall.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("FIREWALL_UPDATED", result.stdout)

    def test_firewall_replaces_older_rules_including_an_unlisted_one(self):
        self.rules.write_text('... accept comment "howl2go-mongo" # handle 44\n'
                              '... accept comment "howl2go-mongo 10.40.131.15" # handle 45\n'
                              '... accept comment "howl2go-peers 10.40.131.29" # handle 46\n')
        result = self.run_script("firewall.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.applied()[:2], ["delete rule ip filter INPUT handle 44",
                                              "delete rule ip filter INPUT handle 45"])
        self.assertEqual(len(self.applied()), 3)

    def test_firewall_removes_a_stale_rule_next_to_the_current_one(self):
        self.rules.write_text(CURRENT +
                              '... accept comment "howl2go-mongo 10.40.131.29,10.40.131.15" # handle 10\n'
                              '... accept comment "vcl-mongo 10.40.131.15" # handle 11\n')
        result = self.run_script("firewall.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("FIREWALL_UPDATED", result.stdout)
        self.assertEqual(self.applied(), [
            "delete rule ip filter INPUT handle 9",
            "delete rule ip filter INPUT handle 10",
            'insert rule ip filter INPUT ip saddr { 10.40.131.29,10.40.131.81 } tcp dport 27017 '
            'accept comment "howl2go-mongo 10.40.131.29,10.40.131.81"'])

    def test_firewall_leaves_other_tags_that_share_the_prefix(self):
        self.rules.write_text(CURRENT +
                              '... accept comment "howl2go-mongodb-backup 10.40.131.15" # handle 12\n')
        result = self.run_script("firewall.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("FIREWALL_UPDATED", result.stdout)

    def test_firewall_replaces_a_hand_edited_rule_that_keeps_the_comment(self):
        for body in ("tcp dport 27017 accept", "ip saddr 0.0.0.0/0 accept",
                     "ip saddr { 10.40.131.29, 10.40.131.81 } tcp dport { 22, 27017 } accept"):
            with self.subTest(body=body):
                self.rules.write_text(f'\t\t{body} comment "howl2go-mongo 10.40.131.29,10.40.131.81" # handle 9\n')
                result = self.run_script("firewall.sh")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("FIREWALL_UPDATED", result.stdout)
                self.assertEqual(self.applied()[0], "delete rule ip filter INPUT handle 9")

    def test_firewall_matches_how_nft_prints_one_peer_and_unsorted_peers(self):
        for peers, listed in (("10.40.128.86", "10.40.128.86"),
                              ("10.40.10.1,10.40.9.1", "{ 10.40.9.1, 10.40.10.1 }")):
            with self.subTest(peers=peers):
                self.env["MONGO_PEERS"] = peers
                self.rules.write_text(f'\t\tip saddr {listed} tcp dport 27017 accept comment "howl2go-mongo {peers}" # handle 3\n')
                result = self.run_script("firewall.sh")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("FIREWALL_UPDATED", result.stdout)

    def test_firewall_rejects_invalid_peers(self):
        for peers in ("", "10.40.131.29 } accept", "10.40.131.29,"):
            with self.subTest(peers=peers):
                self.env["MONGO_PEERS"] = peers
                self.assertNotEqual(self.run_script("firewall.sh").returncode, 0)
                self.assertEqual(self.applied(), [])

    def test_container_is_left_alone_when_it_matches(self):
        self.env["HAVE"] = 'true mongo:4.4 host ["--bind_ip","127.0.0.1,10.40.128.220"] volume:howl2go-mongo'
        result = self.run_script("mongo.sh", "10.40.128.220", "mongo:4.4", str(self.env_file))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("MONGO_STARTED", result.stdout)
        self.assertEqual(len(self.calls.read_text().splitlines()), 2)

    def test_published_port_container_is_replaced_with_host_networking(self):
        self.env["HAVE"] = 'true mongo:4.4 bridge ["mongod"] volume:howl2go-mongo'
        result = self.run_script("mongo.sh", "10.40.128.220", "mongo:4.4", str(self.env_file))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("MONGO_STARTED", result.stdout)
        calls = self.calls.read_text().splitlines()
        self.assertEqual(calls[2:5], ["image inspect mongo:4.4", "pull mongo:4.4", "rm -f howl2go-mongo"])
        self.assertIn("--network host", calls[5])
        self.assertIn("-v howl2go-mongo:/data/db", calls[5])
        self.assertNotIn(" -p ", calls[5])
        self.assertTrue(calls[5].endswith("mongo:4.4 --bind_ip 127.0.0.1,10.40.128.220"))

    def test_container_with_its_data_elsewhere_is_left_running(self):
        for mount in ("volume:0f3a9c", "bind:", "volume:other-mongo"):
            with self.subTest(mount=mount):
                self.calls.unlink(missing_ok=True)
                self.env["HAVE"] = f'true mongo:4.4 bridge ["mongod"] {mount}'
                result = self.run_script("mongo.sh", "10.40.128.220", "mongo:4.4", str(self.env_file))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("outside the howl2go-mongo volume", result.stderr)
                self.assertEqual(len(self.calls.read_text().splitlines()), 2)

    def test_a_docker_error_is_not_read_as_no_container(self):
        # The container keeps its data on a bind mount, so replacing it would bring the database back empty.
        self.env["HAVE"] = 'true mongo:4.4 bridge ["mongod"] bind:'
        for failing in ("LS_RC", "INSPECT_RC"):
            with self.subTest(failing=failing):
                self.calls.unlink(missing_ok=True)
                result = self.run_script("mongo.sh", "10.40.128.220", "mongo:4.4", str(self.env_file),
                                         **{failing: "1"})
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("rm -f", self.calls.read_text())
                self.assertNotIn("MONGO_STARTED", result.stdout)

    def test_failed_pull_keeps_the_running_container(self):
        self.env.update(HAVE='true mongo:4.4 bridge ["mongod"] volume:howl2go-mongo', PULL_RC="1")
        result = self.run_script("mongo.sh", "10.40.128.220", "mongo:5.0", str(self.env_file))
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("rm -f howl2go-mongo", self.calls.read_text())

    def test_present_image_is_not_pulled_again(self):
        self.env.update(HAVE='true mongo:4.4 bridge ["mongod"] volume:howl2go-mongo', IMAGE_PRESENT="1")
        result = self.run_script("mongo.sh", "10.40.128.220", "mongo:4.4", str(self.env_file))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("pull", self.calls.read_text())

    def test_bad_inputs_touch_no_container(self):
        cases = [("10.40.128.220; rm", str(self.env_file)), ("10.40.128.220", str(self.root / "missing"))]
        for bind_ip, env_file in cases:
            with self.subTest(bind_ip=bind_ip, env_file=env_file):
                self.assertNotEqual(self.run_script("mongo.sh", bind_ip, "mongo:4.4", env_file).returncode, 0)
                self.assertFalse(self.calls.exists())


    def backups(self):
        return sorted(p.name for p in (self.root / "backups").iterdir())

    def test_backup_writes_a_dump_without_passing_the_password(self):
        result = self.run_script("backup.sh", str(self.root / "backups"), "7")
        self.assertEqual(result.returncode, 0, result.stderr)
        [name] = self.backups()
        self.assertRegex(name, r"^howl2go-\d{8}T\d{6}Z\.archive\.gz$")
        self.assertEqual((self.root / "backups" / name).read_text(), "DUMP\n")
        self.assertEqual((self.root / "backups" / name).stat().st_mode & 0o777, 0o600)
        call = self.calls.read_text()
        self.assertIn("exec howl2go-mongo sh -c", call)
        self.assertNotIn("--password", call)

    def test_backup_keeps_only_the_newest_dumps(self):
        backups = self.root / "backups"
        backups.mkdir()
        for day in range(1, 10):
            (backups / f"howl2go-202611{day:02d}T030000Z.archive.gz").write_text("old")
        (backups / "notes.txt").write_text("kept")
        result = self.run_script("backup.sh", str(backups), "7")
        self.assertEqual(result.returncode, 0, result.stderr)
        names = self.backups()
        self.assertIn("notes.txt", names)
        dumps = [n for n in names if n.endswith(".archive.gz")]
        self.assertEqual(len(dumps), 7)
        self.assertNotIn("howl2go-20261103T030000Z.archive.gz", dumps)
        self.assertIn("howl2go-20261104T030000Z.archive.gz", dumps)

    def test_failed_backup_keeps_the_old_dumps(self):
        backups = self.root / "backups"
        backups.mkdir()
        old = [f"howl2go-202611{day:02d}T030000Z.archive.gz" for day in range(1, 8)]
        for name in old:
            (backups / name).write_text("old")
        self.env["EXEC_RC"] = "1"
        self.assertNotEqual(self.run_script("backup.sh", str(backups), "7").returncode, 0)
        self.assertEqual([n for n in self.backups() if n.endswith(".archive.gz")], old)

    def test_backup_rejects_a_bad_count_before_dumping(self):
        for keep in ("0", "-1", "x", ""):
            with self.subTest(keep=keep):
                self.assertNotEqual(self.run_script("backup.sh", str(self.root / "backups"), keep).returncode, 0)
                self.assertFalse(self.calls.exists())

    def test_backup_leaves_another_runs_unfinished_dump_alone(self):
        backups = self.root / "backups"
        backups.mkdir()
        # A run started earlier, still writing.
        (backups / ".partial").write_text("HALF")
        (backups / ".partial.other1").write_text("HALF")
        result = self.run_script("backup.sh", str(backups), "7")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((backups / ".partial").read_text(), "HALF")
        self.assertEqual((backups / ".partial.other1").read_text(), "HALF")
        [dump] = [n for n in self.backups() if n.endswith(".archive.gz")]
        self.assertEqual((backups / dump).read_text(), "DUMP\n")

    def test_failed_backup_leaves_no_unfinished_file(self):
        self.env["EXEC_RC"] = "1"
        self.assertNotEqual(self.run_script("backup.sh", str(self.root / "backups"), "7").returncode, 0)
        self.assertEqual(self.backups(), [])

    def test_restore_reads_the_dump_and_refuses_a_missing_or_cut_off_one(self):
        dump = self.root / "dump.archive.gz"
        subprocess.run(["sh", "-c", f"echo data | gzip > {dump}"], check=True)
        result = self.run_script("restore.sh", str(dump))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("RESTORED", result.stdout)
        self.assertIn("exec -i howl2go-mongo sh -c", self.calls.read_text())
        self.calls.unlink()
        cut = self.root / "cut.archive.gz"
        cut.write_bytes(dump.read_bytes()[:-4])
        for path in (str(self.root / "missing"), str(cut)):
            with self.subTest(path=path):
                self.assertNotEqual(self.run_script("restore.sh", path).returncode, 0)
                self.assertFalse(self.calls.exists())


if __name__ == "__main__":
    unittest.main()
