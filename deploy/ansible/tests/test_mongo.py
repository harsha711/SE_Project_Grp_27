"""Check the database host scripts against a fake docker command."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


FILES = Path(__file__).resolve().parents[1] / "roles/mongo/files"


class MongoScriptTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.calls = self.root / "calls"
        self.env_file = self.root / "mongo.env"
        self.env_file.write_text("MONGO_INITDB_ROOT_USERNAME=howl2go\n")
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
        (self.root / "docker").chmod(0o700)
        self.env = dict(os.environ, PATH=f"{self.root}:{os.environ['PATH']}",
                        CALLS=str(self.calls), HAVE="")

    def run_script(self, name, *args, **env):
        return subprocess.run(["bash", str(FILES / name), *args], env=dict(self.env, **env), capture_output=True,
                              text=True)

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

    def test_restore_tries_the_dump_on_a_separate_database_before_replacing_the_live_one(self):
        dump = self.root / "dump.archive.gz"
        subprocess.run(["sh", "-c", f"echo data | gzip > {dump}"], check=True)
        self.assertEqual(self.run_script("restore.sh", str(dump)).returncode, 0)
        calls = self.calls.read_text()
        self.assertEqual(calls.count("mongorestore"), 2)
        self.assertLess(calls.index("--nsTo howl2go_restore_check.*"), calls.rindex("mongorestore"))
        self.assertEqual(calls.count("dropDatabase"), 1)
        self.assertIn("exec howl2go-mongo sh -c", calls)
        self.calls.unlink()
        # A dump mongorestore can't read stops at the separate database, which is still dropped.
        result = self.run_script("restore.sh", str(dump), EXEC_RC="1")
        self.assertEqual(result.returncode, 1)
        self.assertIn("left as it was", result.stderr)
        calls = self.calls.read_text()
        self.assertEqual(calls.count("mongorestore"), 1)
        self.assertEqual(calls.count("dropDatabase"), 1)


if __name__ == "__main__":
    unittest.main()
