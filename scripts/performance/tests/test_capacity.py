import copy
import json
import itertools
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from capacity import protocol, assess, bounds, execute, OWNER


class CapacityContracts(unittest.TestCase):
    def setUp(self):
        self.report = {
            "runs": [
                {
                    "assessment": {"healthy": True},
                    "measurement": {
                        "scheduled_seconds": 180,
                        "observed_seconds": 180,
                        "latency": {"p95_ms": 400},
                        "failure_rate": 0,
                        "achieved_rps": 10,
                        "dropped_iterations": 0,
                    },
                    "telemetry": {"summary": {"restart_delta": 0}},
                }
            ]
        }

    def test_plan_rejects_all_bad_inputs_before_any_mutation(self):
        for rates, seconds, reps in [
            ([], 180, [1, 2]),
            ([10, 15], 180, [1, 2]),
            ([20, 10], 180, [1, 2]),
            ([10, 10], 180, [1, 2]),
            ([10, 200], 180, [1, 2]),
            ([10, 20], 0, [1, 2]),
            ([10, 20], 180, [0, 2]),
            ([10, True], 180, [1, 2]),
        ]:
            with (
                self.subTest(rates=rates, seconds=seconds),
                self.assertRaises(ValueError),
            ):
                protocol(rates, seconds, reps)
        self.assertEqual(
            protocol([10, 20], 180, [1, 2])["criterion"]["client_p95_ms_max"], 500
        )

    def test_three_replica_protocol_is_bounded_and_legacy_default_remains_valid(self):
        self.assertEqual(
            protocol([10, 20, 40, 80, 160], 180, [1, 2, 3])["replicas"], [1, 2, 3]
        )
        self.assertEqual(protocol([10, 20], 180, [1, 2])["replicas"], [1, 2])
        for replicas in ([3], [1, 3], [1, 2, 4], [1, 2, True]):
            with self.assertRaises(ValueError):
                protocol([10, 20], 180, replicas)
        with self.assertRaisesRegex(ValueError, "study_too_long"):
            protocol([10, 20, 40, 80, 160], 300, [1, 2, 3])
        result = bounds(
            [
                {"replicas": 3, "rate": 40, "assessment": {"healthy": True}},
                {"replicas": 3, "rate": 80, "assessment": {"healthy": False}},
            ]
        )
        self.assertEqual(result["3"]["sustainable_measured_rps"], 40)
        self.assertEqual(result["3"]["first_unhealthy_offered_rps"], 80)

    def test_capacity_limits_and_missing_or_nonfinite_evidence_fail_closed(self):
        self.assertTrue(assess(self.report, 10, 180)["healthy"])
        for key, value in [
            ("achieved_rps", 9),
            ("dropped_iterations", 1),
            ("failure_rate", 0.02),
            ("observed_seconds", 60),
            ("achieved_rps", float("nan")),
        ]:
            report = copy.deepcopy(self.report)
            report["runs"][0]["measurement"][key] = value
            with self.subTest(key=key):
                self.assertFalse(assess(report, 10, 180)["healthy"])
        report = copy.deepcopy(self.report)
        report["runs"][0]["telemetry"]["summary"]["restart_delta"] = 1
        self.assertFalse(assess(report, 10, 180)["healthy"])
        self.assertFalse(assess({}, 10, 180)["healthy"])

    def test_bounds_report_observed_bracket_without_inventing_an_exact_maximum(self):
        cases = [
            {"replicas": 1, "rate": 10, "assessment": {"healthy": True}},
            {"replicas": 1, "rate": 20, "assessment": {"healthy": False}},
            {"replicas": 2, "rate": 10, "assessment": {"healthy": True}},
        ]
        result = bounds(cases)
        self.assertEqual(result["1"]["sustainable_measured_rps"], 10)
        self.assertEqual(result["1"]["first_unhealthy_offered_rps"], 20)
        self.assertFalse(result["2"]["saturation_observed"])
        self.assertFalse(result["2"]["exact_maximum_claimed"])

    def execution_fixture(self, foreign=False):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        metadata = root / "metadata.json"
        metadata.write_text("{}")
        state = {
            "metadata": {
                "uid": "deployment-original",
                "resourceVersion": "1",
                "generation": 1,
                "annotations": {},
            },
            "spec": {"replicas": 2, "template": {"fixed": "application"}},
            "status": {},
        }

        class Cluster:
            base = ["fixture"]

            def get(inner, kind, name, namespace=None):
                if kind == "namespace":
                    return {"metadata": {"uid": "cluster-fixture"}}
                n = state["spec"]["replicas"]
                state["status"] = {
                    key: n
                    for key in (
                        "replicas",
                        "readyReplicas",
                        "availableReplicas",
                        "updatedReplicas",
                    )
                }
                state["status"]["observedGeneration"] = state["metadata"]["generation"]
                return copy.deepcopy(state)

            def selected(inner, *args):
                return []

            def command(inner, args):
                if "patch" not in args:
                    return {"items": []}
                ops = json.loads(args[args.index("-p") + 1])
                for op in ops:
                    path = op["path"]
                    if op["op"] == "test":
                        continue
                    if path == "/metadata/annotations":
                        state["metadata"]["annotations"] = op["value"]
                    elif path == "/spec/replicas":
                        state["spec"]["replicas"] = op["value"]
                    elif op["op"] == "remove":
                        state["metadata"]["annotations"].pop(OWNER)
                state["metadata"]["resourceVersion"] = str(
                    int(state["metadata"]["resourceVersion"]) + 1
                )
                return copy.deepcopy(state)

        fake = SimpleNamespace(
            Cluster=Cluster,
            ProcessGroups=SimpleNamespace(),
            receipt=lambda *a: None,
            targets=lambda *a: None,
            validate=lambda *a: None,
        )
        env = {
            "PERF_METADATA_FILE": str(metadata),
            "CANDIDATE_COMMIT": "a" * 40,
            "EXPECTED_CLUSTER_UID": "cluster-fixture",
        }

        def fail(*args, **kwargs):
            if foreign:
                state["metadata"]["uid"] = "foreign-deployment"
            raise OSError("fixture launcher failure")

        clock = itertools.count(0, 100)
        with (
            patch.dict(sys.modules, manual_cluster=fake),
            patch("capacity.time.monotonic", side_effect=lambda: next(clock)),
            patch("capacity.subprocess.Popen", side_effect=fail),
        ):
            with self.assertRaises((OSError, ValueError)):
                execute(
                    root,
                    env,
                    root / "out",
                    protocol([10, 20], 180, [1, 2]),
                    root / "lease",
                )
        return state, json.loads((root / "out/study.json").read_text())

    def test_restoration_ignores_repeated_signals_and_restores_handlers(self):
        import signal

        signals = (signal.SIGINT, signal.SIGTERM)
        previous = {sig: signal.getsignal(sig) for sig in signals}
        original = signal.signal
        with patch("capacity.signal.signal", wraps=original) as handlers:
            state, result = self.execution_fixture()
        for sig in signals:
            changes = [
                call.args[1] for call in handlers.call_args_list if call.args[0] == sig
            ]
            self.assertIn(signal.SIG_IGN, changes[1:-1])
            self.assertEqual(signal.getsignal(sig), previous[sig])
        self.assertTrue(result["cleanup_verified"])
        self.assertEqual(state["spec"]["replicas"], 2)

    def test_failed_load_launcher_restores_replicas_and_releases_owned_annotation(self):
        state, result = self.execution_fixture()
        self.assertEqual(state["spec"]["replicas"], 2)
        self.assertNotIn(OWNER, state["metadata"]["annotations"])
        self.assertTrue(result["cleanup_verified"])
        self.assertEqual(result["error"], "OSError")

    def test_foreign_replacement_is_preserved_and_cleanup_is_not_claimed(self):
        state, result = self.execution_fixture(foreign=True)
        self.assertEqual(state["metadata"]["uid"], "foreign-deployment")
        self.assertEqual(state["spec"]["replicas"], 1)
        self.assertFalse(result["cleanup_verified"])


if __name__ == "__main__":
    unittest.main()
