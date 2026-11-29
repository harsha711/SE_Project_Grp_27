import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from publish_capacity import points, read_export


class PublishCapacityTests(unittest.TestCase):
    def test_comparison_and_hpa_keep_measured_values_and_missing_cases(self):
        assessment = {
            "healthy": True,
            "measurement": {"achieved_rps": 39.8, "latency": {"p95_ms": 27}},
        }
        records = {
            "report.json": {
                "schema_version": 1,
                "test": "dedicated-staging-endurance",
                "completed": True,
            },
            "capacity/study.json": {
                "cases": [
                    {"replicas": 1, "rate": 40, "assessment": assessment},
                    {"replicas": 2, "rate": 40, "assessment": {"healthy": False}},
                ],
                "hpa": {
                    "load": {"assessment": assessment},
                    "scale_up_ready_seconds": 24.2,
                },
            },
        }
        samples = {
            (point["tags"]["stage"], point["tags"]["replicas"], point["name"]): point["value"]
            for point in points(records, "456-1")
        }
        self.assertEqual(samples["replica-comparison", "1", "capacity_achieved_rps"], 39.8)
        self.assertEqual(samples["replica-comparison", "1", "capacity_p95_ms"], 27)
        self.assertEqual(samples["replica-comparison", "2", "capacity_healthy"], 0)
        self.assertNotIn(("replica-comparison", "2", "capacity_achieved_rps"), samples)
        self.assertEqual(samples["hpa", "0", "capacity_achieved_rps"], 39.8)
        self.assertEqual(samples["hpa", "0", "capacity_scale_up_ready_seconds"], 24.2)

    def test_changed_archive_entry_is_rejected(self):
        original = b'{"completed":true}'
        manifest = {
            "schema_version": 1,
            "identity_redacted": True,
            "files": {"report.json": hashlib.sha256(original).hexdigest()},
        }
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "measurements.zip"
            with zipfile.ZipFile(archive, "w") as output:
                output.writestr("manifest.json", json.dumps(manifest))
                output.writestr("report.json", b'{"completed":false}')
            with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                read_export(archive)


if __name__ == "__main__":
    unittest.main()
