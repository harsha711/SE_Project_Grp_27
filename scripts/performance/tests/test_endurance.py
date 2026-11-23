import json
import http.client
import os
from pathlib import Path
import signal
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import endurance

launch_capacity = endurance.capacity


class EnduranceTests(unittest.TestCase):
    def test_sampler_records_truncated_http_and_continues(self):
        from unittest.mock import Mock

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "samples.jsonl"
            stop = Mock()
            stop.is_set.side_effect = [False, False, True]
            query = Mock(
                side_effect=[
                    http.client.IncompleteRead(b"partial"),
                    {"mongodb_cpu_cores": 0.1},
                ]
            )
            sampler = SimpleNamespace(sample=lambda: {"generator_processes": 1})
            endurance.sample_resources(stop, path, sampler, query)
            rows = [json.loads(line) for line in path.read_text().splitlines()]
            self.assertEqual(rows[0]["error"], "IncompleteRead")
            self.assertEqual(rows[1]["mongodb_cpu_cores"], 0.1)
            self.assertEqual(query.call_count, 2)

    def test_operating_rate_requires_all_three_healthy_bounds_and_keeps_headroom(self):
        bounds = {str(n): {"sustainable_measured_rps": 40} for n in (1, 2, 3)}
        self.assertEqual(endurance.operating_rate(bounds), 20)
        bounds["3"]["sustainable_measured_rps"] = 10
        self.assertEqual(endurance.operating_rate(bounds), 10)
        bounds["3"]["sustainable_measured_rps"] = None
        with self.assertRaises(ValueError):
            endurance.operating_rate(bounds)

    @staticmethod
    def fake_capacity(root, env, output, plan, cancelled=None):
        output.mkdir()
        (output / "study.json").write_text(json.dumps({"cleanup_verified": True}))
        return {
            "capacity_bounds": {
                str(n): {"sustainable_measured_rps": 40} for n in (1, 2, 3)
            }
        }

    def fixture(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        metadata = root / "metadata.json"
        metadata.write_text("{}")
        ref = root / "reference.json"
        ref.write_text(
            json.dumps(
                {
                    "metadata": {},
                    "staging_baseline_qualified": True,
                    "source": {
                        "commit": "b" * 40,
                        "dirty": False,
                        "workload_sha256": "c" * 64,
                    },
                }
            )
        )
        lease = root / "lease"
        lease.touch()
        env = {
            "PERF_METADATA_FILE": str(metadata),
            "REFERENCE_BASELINE_FILE": str(ref),
            "CANDIDATE_COMMIT": "a" * 40,
            "REFERENCE_COMMIT": "a" * 40,
            "EXPECTED_CLUSTER_UID": "cluster",
            "K6_BIN": "/usr/local/bin/k6",
        }
        cluster = SimpleNamespace(
            get=lambda *a: {"metadata": {"annotations": {}}},
            command=lambda *a: {"items": []},
        )
        for name, value in [
            ("validate", lambda *a: None),
            ("targets", lambda *a: None),
            ("receipt", lambda *a: {"backend_ready": 2}),
            ("Cluster", lambda: cluster),
            (
                "Resources",
                lambda **kwargs: SimpleNamespace(
                    sample=lambda: {"generator_processes": 0}
                ),
            ),
            ("capacity", self.fake_capacity),
        ]:
            p = patch.object(endurance, name, value)
            p.start()
            self.addCleanup(p.stop)
        real_open = Path.open

        def open_path(path, *args, **kwargs):
            return real_open(
                lease if str(path) == "/var/lib/howl2go-gate/jobs/lease" else path,
                *args,
                **kwargs
            )

        p = patch.object(Path, "open", open_path)
        p.start()
        self.addCleanup(p.stop)

        def command(args, **kwargs):
            if "--input-type=module" in args:
                return SimpleNamespace(
                    returncode=0,
                    stdout=json.dumps(
                        {
                            "commit": "b" * 40,
                            "dirty": False,
                            "workload_sha256": "c" * 64,
                        }
                    ),
                )
            return SimpleNamespace(returncode=0, stdout="b" * 40)

        p = patch.object(endurance.subprocess, "run", side_effect=command)
        p.start()
        self.addCleanup(p.stop)
        p = patch.object(endurance.time, "sleep")
        p.start()
        self.addCleanup(p.stop)
        return root, env

    def test_capacity_cancellation_allows_full_replica_cleanup_grace(self):
        from unittest.mock import Mock

        root, env = self.fixture()
        child = Mock(pid=123, returncode=1)
        child.poll.return_value = None

        def finish(**kwargs):
            child.poll.return_value = 1
            return 1

        child.wait.side_effect = finish
        with patch.object(
            endurance.subprocess, "Popen", return_value=child
        ), patch.object(endurance.ProcessGroups, "exists", return_value=False):
            with self.assertRaisesRegex(ValueError, "interrupted"):
                launch_capacity(
                    root,
                    env,
                    root / "capacity",
                    {"rates": [10, 20], "seconds": 180},
                    cancelled=lambda: True,
                )
        self.assertFalse((root / "capacity-environment.json").exists())
        child.send_signal.assert_called_once_with(signal.SIGTERM)
        child.wait.assert_called_once_with(timeout=300)

    def test_changed_workload_refuses_before_capacity_or_output(self):
        root, env = self.fixture()
        path = Path(env["REFERENCE_BASELINE_FILE"])
        ref = json.loads(path.read_text())
        ref["source"]["workload_sha256"] = "d" * 64
        path.write_text(json.dumps(ref))
        with patch.object(endurance, "capacity") as start:
            with self.assertRaisesRegex(ValueError, "reference_workload_mismatch"):
                endurance.execute(root, env, root / "results")
        start.assert_not_called()
        self.assertFalse((root / "results").exists())

    def test_short_soak_is_rejected_and_cleanup_is_still_verified(self):
        root, env = self.fixture()
        seen = []

        def launch(*args, **kwargs):
            e = kwargs["env"]
            seen.append(e)
            path = Path(e["PERF_OUTPUT_DIR"]) / "vcl" / e["PERF_RUN_ID"]
            path.mkdir(parents=True)
            (path / "report.json").write_text(
                json.dumps(
                    {
                        "runs": [
                            {
                                "assessment": {"healthy": True},
                                "measurement": {
                                    "scheduled_seconds": 7200,
                                    "observed_seconds": 2,
                                },
                            }
                        ]
                    }
                )
            )
            return SimpleNamespace(pid=123, returncode=0, poll=lambda: 0)

        with patch.object(
            endurance.subprocess, "Popen", side_effect=launch
        ), patch.object(endurance.ProcessGroups, "stop"), patch.object(
            endurance.ProcessGroups, "exists", return_value=False
        ):
            with self.assertRaisesRegex(ValueError, "short_soak"):
                endurance.execute(root, env, root / "results")
        report = json.loads((root / "results/report.json").read_text())
        self.assertFalse(report["completed"])
        self.assertTrue(report["cleanup_verified"])
        self.assertEqual(report["error"], "short_soak")
        self.assertEqual(seen[-1]["PERF_DURATION"], "7200s")
        self.assertEqual(seen[-1]["PERF_RATE"], "20")

    def test_cancellation_stops_owned_load_and_restores_original_handler(self):
        root, env = self.fixture()
        old = signal.getsignal(signal.SIGTERM)

        def launch(*args, **kwargs):
            os.kill(os.getpid(), signal.SIGTERM)
            return SimpleNamespace(pid=123, returncode=1, poll=lambda: None)

        with patch.object(
            endurance.subprocess, "Popen", side_effect=launch
        ), patch.object(endurance.ProcessGroups, "stop") as stop, patch.object(
            endurance.ProcessGroups, "exists", return_value=False
        ):
            with self.assertRaisesRegex(ValueError, "interrupted"):
                endurance.execute(root, env, root / "results")
        stop.assert_called_once()
        self.assertEqual(signal.getsignal(signal.SIGTERM), old)
        self.assertTrue(
            json.loads((root / "results/report.json").read_text())["cleanup_verified"]
        )


if __name__ == "__main__":
    unittest.main()
