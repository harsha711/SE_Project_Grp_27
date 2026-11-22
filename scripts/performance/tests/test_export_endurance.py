import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from export_endurance import export


class ExportTests(unittest.TestCase):
    def test_private_targets_accounts_and_logs_are_not_exported(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "job"
            source.mkdir()
            (source / "report.json").write_text(
                json.dumps(
                    {
                        "completed": False,
                        "workload": {
                            "mix": {"cart": 0.8, "login": 0.1, "profile": 0.1},
                            "vus_per_operation": 20,
                        },
                        "cleanup_verified": True,
                        "target": {"backend": "http://private:4000"},
                        "cluster_uid": "cluster-secret",
                        "metadata": {"dataset": {"users": 10}},
                        "users": [{"password": "secret-password"}],
                        "runs": [{"error": "Cannot read http://private:9090"}],
                    }
                )
            )
            original = b'{ "schema_version": 1, "requests": 5, "failures": 0 }\n'
            (source / "run-1.json").write_bytes(original)
            (source / "private.log").write_text("secret-password")
            (source / "accounts.json").write_text('["secret-password"]')
            export(source, root / "public")
            with zipfile.ZipFile(root / "public/measurements.zip") as archive:
                self.assertEqual(archive.read("run-1.json"), original)
                raw = archive.read("report.json")
                text = raw.decode()
                self.assertNotIn("secret-password", text)
                self.assertNotIn("cluster-secret", text)
                self.assertNotIn("http://", text)
                self.assertNotIn("private.log", archive.namelist())
                record = json.loads(raw)
                self.assertEqual(record["metadata"]["dataset"]["users"], 10)
                self.assertFalse(record["completed"])
                self.assertEqual(record["workload"]["vus_per_operation"], 20)
                manifest = json.loads(archive.read("manifest.json"))
                self.assertEqual(
                    manifest["files"]["report.json"], hashlib.sha256(raw).hexdigest()
                )

    def test_symlink_is_rejected_before_creating_public_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "job"
            source.mkdir()
            secret = root / "private.json"
            secret.write_text("{}")
            (source / "report.json").symlink_to(secret)
            with self.assertRaises(ValueError):
                export(source, root / "public")
            self.assertFalse((root / "public").exists())


if __name__ == "__main__":
    unittest.main()
