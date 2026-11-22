import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "resilience/tests"))
import staging_pod_recovery as gate
from test_plan_pod_recovery import inventory

ENV = dict(
    GITHUB_SHA="a" * 40,
    GITHUB_REF_NAME="release/v1.0.0",
    GITHUB_RUN_ID="900",
    GITHUB_RUN_ATTEMPT="1",
    TEST_EMAIL="fixture@example.invalid",
    TEST_PASSWORD="fixture-only",
    TARGET_ENV="staging",
    KUBE_CONTEXT="fixture-context",
)
LIMITS = (gate.ROOT / "monitoring/slo-thresholds.conf").read_text()


def initial():
    data = inventory()
    for obj in data:
        if obj["kind"] == "Deployment":
            obj["spec"]["template"]["metadata"]["labels"]["version"] = ENV["GITHUB_SHA"]
            obj["spec"]["template"]["spec"]["containers"][0]["image"] = (
                "registry/backend:" + ENV["GITHUB_SHA"]
            )
        if obj["kind"] == "Pod":
            obj["metadata"]["labels"]["version"] = ENV["GITHUB_SHA"]
            obj["spec"]["containers"][0]["image"] = (
                "registry/backend:" + ENV["GITHUB_SHA"]
            )
    return data


class Clock:
    def __init__(self):
        self.value = 0

    def mono(self):
        return self.value

    def wall(self):
        return 1700000000 + self.value

    def sleep(self, value):
        self.value += value


class Client:
    def __init__(self, clock):
        self.clock = clock
        self.context = "fixture-context"
        self.cluster_uid = "cluster-uid"
        self.data = initial()
        self.deleted = None
        self.calls = 0
        self.released = False
        self.delay = 6
        self.ambiguous = False
        self.cancel = False
        self.changed = False
        self.snapshots = 0
        self.held = False

    def snapshot(self, _deadline):
        self.snapshots += 1
        data = copy.deepcopy(self.data)
        if self.changed and self.clock.value >= 20:
            next(o for o in data if o["kind"] == "Pod")["metadata"]["uid"] = "foreign"
        if self.deleted is not None:
            target = next(
                o
                for o in data
                if o["kind"] == "Pod" and o["metadata"]["uid"] == "pod-a"
            )
            ep = next(o for o in data if o["kind"] == "EndpointSlice")
            if self.clock.value - self.deleted >= self.delay:
                target["metadata"].update(
                    uid="replacement", name="backend-c", resourceVersion="2"
                )
                for endpoint in ep["endpoints"]:
                    if endpoint["targetRef"]["uid"] == "pod-a":
                        endpoint["targetRef"]["uid"] = "replacement"
            else:
                target["metadata"]["deletionTimestamp"] = "fixture"
                ep["endpoints"] = [
                    e for e in ep["endpoints"] if e["targetRef"]["uid"] != "pod-a"
                ]
        return data

    def service(self, _name, namespace, _deadline):
        return {
            "metadata": {"namespace": namespace},
            "spec": {"clusterIP": "10.43.0.20", "ports": [{"port": 9090}]},
        }

    def acquire(self, _nonce, _plan, _deadline):
        if self.held:
            raise gate.Refusal("lock_held")
        self.held = True
        return "own-lock"

    def release(self, _nonce, uid, _deadline):
        assert uid == "own-lock"
        self.released = True
        self.held = False

    def delete(self, target, _deadline):
        self.calls += 1
        assert target["uid"] == "pod-a" and target["resource_version"] == "1"
        self.deleted = self.clock.value
        if self.cancel:
            gate.CANCELLED = True
        if self.ambiguous:
            raise gate.Refusal("delete_unconfirmed")


class Ledger:
    def __init__(self, clock):
        self.clock = clock
        self.first = clock.wall()
        self.failures = self.dropped = 0
        self.requests = 0
        self.operations = {}
        self.drain()

    def drain(self):
        self.requests = int(min(300, self.clock.value) * 5)
        self.operations = dict(
            cart=self.requests * 8 // 10,
            login=self.requests // 10,
            profile=self.requests // 10,
        )

    def state(self):
        self.drain()
        return dict(
            requests=self.requests,
            failures=self.failures,
            dropped=self.dropped,
            operations=dict(self.operations),
        )


class Child:
    def __init__(self, clock, directory):
        self.clock = clock
        self.directory = directory
        self.returncode = None

    def poll(self):
        if self.clock.value >= 302 and self.returncode is None:
            self.returncode = 0
            values = {
                "release_requests": {"count": 1500},
                "release_failures": {"count": 0},
                "release_latency{route_class:core}": {"p(95)": 50},
                "release_latency{route_class:auth}": {"p(95)": 200},
            }
            for operation, count in [("cart", 1200), ("login", 150), ("profile", 150)]:
                values[f"release_requests{{operation:{operation}}}"] = {"count": count}
            (self.directory / "client.json").write_text(
                json.dumps({"metrics": {k: {"values": v} for k, v in values.items()}})
            )
        return self.returncode


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "monitoring").mkdir()
        (self.root / "monitoring/slo-thresholds.conf").write_text(LIMITS)
        self.clock = Clock()
        self.client = Client(self.clock)
        self.addCleanup(patch.stopall)
        patch.object(gate, "ROOT", self.root).start()
        patch.object(gate, "CANCELLED", False).start()
        self.assess = patch.object(
            gate,
            "assess_window",
            return_value={"evidence_complete": True, "server_slo_pass": True},
        ).start()
        self.ledger = Ledger(self.clock)
        self.child = None
        self.stopped = False

    def start(self, _config, _env, directory, **kwargs):
        self.assertIn("points_path", kwargs)
        self.child = Child(self.clock, directory)
        return self.child

    def stop(self, child):
        self.stopped = True
        child.returncode = -15 if child.returncode is None else child.returncode
        return True

    def invoke(self):
        return gate.execute(
            ENV,
            client=self.client,
            start=self.start,
            stop=self.stop,
            probe=lambda *_: True,
            clock=self.clock.mono,
            now=self.clock.wall,
            sleep=self.clock.sleep,
            ledger_factory=lambda *_: self.ledger,
        )

    def report(self):
        return json.loads(
            (
                self.root
                / "artifacts/release-checks/900.1/backend-pod-recovery/report.json"
            ).read_text()
        )

    def test_one_late_failure_preserves_accepted_recovery_and_uses_slo_budget(self):
        original = self.ledger.drain

        def late_failure():
            original()
            self.ledger.failures = int(self.clock.value >= 250)

        self.ledger.drain = late_failure
        original_measurement = gate.client_measurement

        def summary(data, limits):
            data["metrics"]["release_failures"]["values"]["count"] = 1
            return original_measurement(data, limits)

        with patch.object(gate, "client_measurement", side_effect=summary):
            self.assertEqual(self.invoke(), 0)
        report = self.report()
        self.assertEqual(report["reason"], "passed")
        self.assertEqual(report["client"]["failures"], 1)
        self.assertLess(report["recovery_seconds"], 180)
        self.assertGreaterEqual(report["stable_seconds"], 30)

    def test_existing_lock_has_explicit_reason_without_deletion(self):
        import subprocess

        client = gate.Cluster("fixture-context", lambda: 0)
        error = subprocess.CalledProcessError(
            1, "kubectl", stderr="Error from server (AlreadyExists): lock exists"
        )
        with patch.object(gate.subprocess, "run", side_effect=error):
            with self.assertRaisesRegex(gate.Refusal, "^lock_held$"):
                client.raw("create", "/api/v1/namespaces/staging/configmaps", 10, {})

    def test_one_uid_deletion_functional_stability_and_cleanup_pass(self):
        self.assertEqual(self.invoke(), 0)
        r = self.report()
        self.assertTrue(r["passed"])
        self.assertEqual(self.client.calls, 1)
        self.assertLessEqual(r["recovery_seconds"], 180)
        self.assertGreaterEqual(r["stable_seconds"], 30)
        self.assertTrue(r["cleanup"]["verified"])
        self.assertTrue(r["lock_released"])
        self.assertTrue(self.stopped)
        self.assertNotIn(ENV["TEST_PASSWORD"], json.dumps(r))
        self.assertEqual(r["check"], "backend-pod-recovery")

    def test_timeout_fails_but_late_reconciliation_is_verified(self):
        self.client.delay = 240
        self.assertEqual(self.invoke(), 1)
        r = self.report()
        self.assertEqual(r["reason"], "recovery_deadline")
        self.assertTrue(r["cleanup"]["verified"])
        self.assertEqual(self.client.calls, 1)
        self.assertTrue(self.stopped)
        self.assertTrue(self.client.released)

    def test_signal_after_deletion_stops_load_and_verifies_replacement(self):
        self.client.cancel = True
        self.assertEqual(self.invoke(), 1)
        r = self.report()
        self.assertEqual(r["reason"], "interrupted")
        self.assertTrue(r["cleanup"]["verified"])
        self.assertEqual(self.client.calls, 1)
        self.assertTrue(self.stopped)

    def test_ambiguous_response_is_not_retried_or_promoted(self):
        self.client.ambiguous = True
        self.assertEqual(self.invoke(), 1)
        r = self.report()
        self.assertFalse(r["delete_confirmed"])
        self.assertEqual(r["reason"], "delete_unconfirmed")
        self.assertEqual(self.client.calls, 1)
        self.assertTrue(r["cleanup"]["verified"])

    def test_stale_target_aborts_before_deletion(self):
        self.client.changed = True
        self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.client.calls, 0)

    def test_foreign_lock_never_starts_load_or_deletes(self):
        self.client.held = True
        self.assertEqual(self.invoke(), 1)
        self.assertIsNone(self.child)
        self.assertEqual(self.client.calls, 0)
        self.assertFalse(self.client.released)

    def test_unconfirmed_cleanup_keeps_lock_and_failure_verdict(self):
        self.client.delay = 1000
        self.assertEqual(self.invoke(), 1)
        r = self.report()
        self.assertEqual(r["reason"], "cleanup_incomplete")
        self.assertEqual(r["failure_reason"], "recovery_deadline")
        self.assertFalse(r["cleanup"]["verified"])
        self.assertFalse(self.client.released)

    def test_server_failure_cannot_be_overridden_by_recovery(self):
        self.assess.return_value = {"evidence_complete": True, "server_slo_pass": False}
        self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.report()["reason"], "slo_failed")

    def test_repeated_run_preserves_report_without_new_deletion(self):
        self.assertEqual(self.invoke(), 0)
        original = self.report()
        with self.assertRaises(FileExistsError):
            self.invoke()
        self.assertEqual(self.client.calls, 1)
        self.assertEqual(self.report(), original)

    def test_bad_scope_account_or_context_never_reads_or_mutates_cluster(self):
        for update in [
            {"TARGET_ENV": "production"},
            {"KUBE_CONTEXT": ""},
            {"TEST_PASSWORD": ""},
            {"KUBE_NAMESPACE": "production"},
        ]:
            with self.subTest(update=update), self.assertRaises(ValueError):
                gate.execute({**ENV, **update}, client=self.client)
        self.assertEqual(self.client.snapshots, 0)
        self.assertEqual(self.client.calls, 0)

    def test_delete_sends_uid_and_resource_version_to_exact_staging_pod(self):
        client = gate.Cluster("fixture-context", lambda: 0)
        responses = [
            {"metadata": {"uid": "cluster"}},
            {"kind": "Pod", "metadata": {"uid": "target-uid"}},
        ]
        with patch.object(client, "raw", side_effect=responses) as raw:
            client.delete(
                {"name": "backend-a", "uid": "target-uid", "resource_version": "42"}, 10
            )
        self.assertEqual(
            raw.call_args.args,
            (
                "delete",
                "/api/v1/namespaces/staging/pods/backend-a",
                10,
                {"preconditions": {"uid": "target-uid", "resourceVersion": "42"}},
            ),
        )


class DashboardTests(unittest.TestCase):
    def test_recovery_dashboard_preserves_scope_missing_values_and_fault_time(self):
        value = json.loads(
            (
                Path(__file__).resolve().parents[3]
                / "monitoring/dashboards/staging-pod-recovery.json"
            ).read_text()
        )
        self.assertEqual(value["uid"], "howl2go-staging-pod-recovery")
        for panel in value["panels"]:
            self.assertEqual(panel["fieldConfig"]["defaults"]["noValue"], "No result")
            for target in panel["targets"]:
                self.assertIn('namespace="staging"', target["expr"])
                self.assertIn('check="backend-pod-recovery"', target["expr"])
                self.assertNotIn("or vector(0)", target["expr"])
        annotation = value["annotations"]["list"][0]
        self.assertTrue(annotation["useValueForTime"])
        self.assertIn("k6_release_check_fault_seconds", annotation["expr"])
        self.assertIn('namespace="staging"', annotation["expr"])


class StreamTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "points"
        self.labels = gate.identity(ENV, "backend-pod-recovery")
        self.stream = gate.Traffic(self.path, self.labels, lambda: 1700000001)

    def point(self, metric, value, tags=None):
        return (
            json.dumps(
                {
                    "type": "Point",
                    "metric": metric,
                    "data": {
                        "value": value,
                        "time": datetime.fromtimestamp(
                            1700000000, timezone.utc
                        ).isoformat(),
                        "tags": {**self.labels, **(tags or {})},
                    },
                }
            )
            + "\n"
        )

    def test_partial_lines_and_unrelated_metrics_do_not_corrupt_counts(self):
        raw = self.point("release_requests", 1, {"operation": "cart"}) + self.point(
            "release_error_ratio", 0
        )
        self.path.write_text(raw[:-4])
        self.stream.drain()
        self.assertEqual(self.stream.requests, 0)
        with self.path.open("a") as f:
            f.write(raw[-4:])
        self.assertEqual(self.stream.state()["requests"], 1)
        self.assertEqual(self.stream.operations["cart"], 1)

    def test_bad_values_or_cross_run_tags_fail_closed(self):
        for point in [
            self.point("release_error_ratio", -1),
            self.point("release_error_ratio", True),
            self.point("release_requests", 1, {"operation": "other"}),
            self.point("release_error_ratio", 0, {"namespace": "production"}),
        ]:
            with self.subTest(point=point):
                self.path.write_text(point)
                stream = gate.Traffic(self.path, self.labels, lambda: 1700000001)
                with self.assertRaises(ValueError):
                    stream.drain()

    def test_truncated_stream_and_stale_samples_are_rejected(self):
        self.path.write_text(self.point("release_error_ratio", 0))
        self.stream.drain()
        self.path.write_text("")
        with self.assertRaises(ValueError):
            self.stream.drain()
        self.path.write_text(self.point("release_error_ratio", 0))
        stream = gate.Traffic(self.path, self.labels, lambda: 1700000010)
        with self.assertRaises(ValueError):
            stream.state()


class RealTrafficTests(unittest.TestCase):
    def test_real_k6_points_match_summary_and_exclude_credentials(self):
        import http.server
        import os
        import threading
        import time

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def respond(self, data, cookie=False):
                raw = json.dumps(data).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                if cookie:
                    self.send_header(
                        "Set-Cookie", "howl2go.sid=fixture; Path=/; HttpOnly"
                    )
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                if self.path == "/api/health":
                    return self.respond({"version": ENV["GITHUB_SHA"]})
                if self.path == "/api/cart":
                    return self.respond(
                        {
                            "success": True,
                            "data": {
                                "cart": {
                                    "id": "cart",
                                    "userId": "user",
                                    "items": [],
                                    "totalPrice": 0,
                                }
                            },
                        },
                        True,
                    )
                if self.path == "/api/users/profile":
                    return self.respond(
                        {
                            "success": True,
                            "data": {
                                "user": {
                                    "id": "user",
                                    "email": ENV["TEST_EMAIL"],
                                    "isActive": True,
                                }
                            },
                        }
                    )
                self.send_error(404)

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                return self.respond(
                    {
                        "success": True,
                        "data": {
                            "accessToken": "fixture-token",
                            "user": {"id": "user", "email": ENV["TEST_EMAIL"]},
                        },
                    }
                )

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(
            target=lambda: server.serve_forever(poll_interval=0.1)
        )
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as name:
                directory = Path(name)
                points = directory / "points.jsonl"
                labels = gate.identity(ENV, "backend-pod-recovery")
                config = dict(
                    **labels,
                    seconds=2,
                    backend_url=f"http://127.0.0.1:{server.server_port}",
                    limits=gate.policy(LIMITS),
                )
                child = gate.start_load(
                    config,
                    {**ENV, "PATH": os.environ["PATH"], "K6_BIN": os.environ["K6_BIN"]},
                    directory,
                    points_path=points,
                )
                try:
                    status = child.wait(timeout=20)
                finally:
                    gate.stop_load(child)
                self.assertEqual(status, 0)
                stream = gate.Traffic(points, labels, time.time)
                stream.drain()
                summary = json.loads((directory / "client.json").read_text())
                self.assertEqual(
                    stream.requests,
                    summary["metrics"]["release_requests"]["values"]["count"],
                )
                self.assertGreater(stream.requests, 0)
                self.assertEqual(stream.failures, 0)
                self.assertTrue(all(stream.operations.values()))
                self.assertNotIn(ENV["TEST_PASSWORD"], points.read_text())
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
            self.assertFalse(thread.is_alive())
