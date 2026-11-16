"""Exercise target validation and the real CLI with isolated kubectl fixtures."""
import contextlib
import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "plan_pod_recovery.py"
SPEC = importlib.util.spec_from_file_location("planner", SCRIPT)
planner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(planner)


def owner(kind, uid):
    return [{"kind": kind, "uid": uid, "controller": True}]


def resource(kind, name, uid):
    return {"kind": kind, "metadata": {"name": name, "namespace": "staging",
            "uid": uid, "resourceVersion": "1", "labels": dict(planner.LABELS)}}


def inventory():
    container = {"name": "backend", "image": "howl2go-backend:dev",
                 "ports": [{"name": "http", "containerPort": 4000}],
                 "resources": {"requests": {"cpu": "100m", "memory": "128Mi"}}}
    deployment = resource("Deployment", "backend", "deployment-uid")
    deployment["metadata"]["generation"] = 3
    deployment["spec"] = {"replicas": 2, "selector": {"matchLabels": dict(planner.LABELS)},
                          "template": {"metadata": {"labels": {"version": "dev"}},
                                       "spec": {"containers": [container]}}}
    deployment["status"] = dict.fromkeys(
        ["replicas", "updatedReplicas", "readyReplicas", "availableReplicas"], 2)
    deployment["status"]["observedGeneration"] = 3
    service = resource("Service", "backend", "service-uid")
    service["spec"] = {"selector": dict(planner.LABELS), "clusterIP": "10.43.0.10",
                       "ports": [{"port": 4000, "targetPort": "http"}]}
    rs = resource("ReplicaSet", "backend-rs", "rs-uid")
    rs["metadata"]["ownerReferences"] = owner("Deployment", "deployment-uid")
    endpoints = resource("EndpointSlice", "backend-slice", "slice-uid")
    endpoints["metadata"]["labels"]["kubernetes.io/service-name"] = "backend"
    endpoints["metadata"]["ownerReferences"] = owner("Service", "service-uid")
    endpoints.update(ports=[{"port": 4000}], endpoints=[])
    pods = []
    for suffix, ip in [("b", "10.42.0.2"), ("a", "10.42.0.3")]:
        pod = resource("Pod", "backend-" + suffix, "pod-" + suffix)
        pod["metadata"].update(ownerReferences=owner("ReplicaSet", "rs-uid"))
        pod["metadata"]["labels"]["version"] = "dev"
        pod["spec"] = {"containers": [copy.deepcopy(container)], "nodeName": "fixture-node"}
        pod["status"] = {"phase": "Running", "conditions": [{"type": "Ready", "status": "True"}],
                         "podIPs": [{"ip": ip}], "containerStatuses": [{"name": "backend",
                         "ready": True, "imageID": "containerd://sha256:" + "a" * 64,
                         "restartCount": 0, "state": {"running": {}}}]}
        endpoints["endpoints"].append({"targetRef": {"kind": "Pod", "namespace": "staging",
                                      "uid": pod["metadata"]["uid"]},
                                      "conditions": {"ready": True}, "addresses": [ip]})
        pods.append(pod)
    return [deployment, service, rs, *pods, endpoints]


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.data = inventory()

    def reject_changes(self, changes):
        for path, value in changes:
            with self.subTest(path=path, value=value):
                data = copy.deepcopy(self.data)
                parent = data
                for key in path[:-1]:
                    parent = parent[key]
                parent[path[-1]] = value
                with self.assertRaises(planner.PlanError):
                    planner.build_plan("fixture-context", data)

    def test_valid_plan_is_deterministic_read_only_and_does_not_mutate_input(self):
        original = copy.deepcopy(self.data)
        plan = planner.build_plan("fixture-context", self.data)
        self.assertEqual(plan["target"], {"name": "backend-a", "uid": "pod-a"})
        self.assertFalse(plan["execution_allowed"])
        self.assertEqual(plan["scope"], "target-inventory-only")
        self.assertEqual(len(plan["fingerprint"]), 64)
        self.assertEqual(plan, planner.build_plan("fixture-context", list(reversed(self.data))))
        self.assertEqual(self.data, original)

    def test_output_excludes_environment_secrets_and_annotations(self):
        for obj in self.data:
            obj["metadata"]["annotations"] = {"private": "fixture-private-value"}
        self.data[3]["spec"]["containers"][0]["env"] = [{"name": "PASSWORD", "value": "fixture-private-value"}]
        result = json.dumps(planner.build_plan("fixture-context", self.data))
        self.assertNotIn("fixture-private-value", result)
        self.assertNotIn("PASSWORD", result)

    def test_namespace_name_and_resource_identity(self):
        changes = [([i, "metadata", "namespace"], "production") for i in range(6)]
        changes += [([i, "metadata", "name"], "frontend") for i in [0, 1]]
        changes += [([i, "metadata", key], "") for i in range(6) for key in ["uid", "resourceVersion"]]
        changes += [([3, "metadata", "deletionTimestamp"], "2026-01-01T00:00:00Z")]
        self.reject_changes(changes)

    def test_complete_rollout_and_observed_generation_are_required(self):
        changes = [([0, "status", key], value) for key in
                   ["replicas", "updatedReplicas", "readyReplicas", "availableReplicas"]
                   for value in [0, 1, 3, "2", None]]
        changes += [([0, "spec", "replicas"], value) for value in [0, 1, 3, "2"]]
        changes += [([0, "metadata", "generation"], value) for value in [0, True, "3"]]
        changes += [([0, "status", "observedGeneration"], 2)]
        self.reject_changes(changes)

    def test_service_routing_and_selectors_are_validated(self):
        self.reject_changes([([1, "spec", key], value) for key, value in [
            ("selector", {}), ("type", "ExternalName"), ("clusterIP", "None"),
            ("clusterIP", 1),
            ("publishNotReadyAddresses", True), ("ports", [])]] +
            [([1, "spec", "ports", 0, "targetPort"], "wrong"),
             ([0, "spec", "selector"], {"matchLabels": {"slot": "blue"}})])

    def test_pod_and_container_readiness(self):
        self.reject_changes([([3, "status", "phase"], "Pending"),
            ([3, "status", "conditions"], []), ([3, "status", "containerStatuses"], []),
            ([3, "status", "containerStatuses", 0, "ready"], False),
            ([3, "status", "containerStatuses", 0, "state"], {"running": None}),
            ([3, "status", "containerStatuses", 0, "state"], {"waiting": {}})])

    def test_stale_ownership_and_mixed_versions_images_or_resources(self):
        self.reject_changes([([2, "metadata", "ownerReferences"], owner("Deployment", "wrong-uid")),
            ([3, "metadata", "ownerReferences"], owner("ReplicaSet", "wrong-uid")),
            ([3, "metadata", "labels", "version"], "other"),
            ([3, "spec", "containers", 0, "image"], "other:dev"),
            ([3, "spec", "containers", 0, "resources"], {}),
            ([3, "status", "containerStatuses", 0, "imageID"], "different-image"),
            ([3, "status", "containerStatuses", 0, "restartCount"], -1)])

    def test_endpoints_must_be_ready_owned_and_match_both_pod_uids_and_ips(self):
        base = [5, "endpoints", 0]
        self.reject_changes([(base + ["targetRef", "uid"], "old-pod"),
            (base + ["targetRef", "namespace"], "production"),
            (base + ["conditions", "ready"], False), (base + ["conditions", "terminating"], True),
            (base + ["addresses"], ["10.42.0.99"]), (base + ["addresses"], []),
            ([5, "endpoints"], []), ([5, "ports"], [{"port": 9999}]),
            ([5, "metadata", "ownerReferences"], owner("Service", "old-service"))])

    def test_mixed_replicasets_and_duplicate_pod_names_are_rejected(self):
        self.reject_changes([([4, "metadata", "name"], "backend-b")])
        other = copy.deepcopy(self.data[2])
        other["metadata"].update(name="older-rs", uid="older-rs")
        self.data.append(other)
        self.data[3]["metadata"]["ownerReferences"] = owner("ReplicaSet", "older-rs")
        with self.assertRaises(planner.PlanError):
            planner.build_plan("fixture-context", self.data)

    def test_missing_duplicate_or_malformed_inventory_is_rejected(self):
        for data in [None, {}, [], [None], self.data[:-1], self.data + [self.data[0]],
                     self.data[:4] + self.data[5:], self.data[:4] + [self.data[3]] + self.data[5:]]:
            with self.subTest(data_type=type(data).__name__), self.assertRaises(planner.PlanError):
                planner.build_plan("fixture-context", data)

    def test_invalid_context_is_rejected_before_collection(self):
        for value in ["", " ", "-bad", "x" * 254, "context\nnext"]:
            with self.subTest(value=value), patch.object(planner.subprocess, "run") as run:
                with self.assertRaises(planner.PlanError):
                    planner.collect(value)
                run.assert_not_called()

    def test_cli_requires_context_and_refuses_namespace_or_execute_options(self):
        for argv in [[], ["--context", "fixture-context", "--namespace", "production"],
                     ["--context", "fixture-context", "--execute"]]:
            with patch.object(planner, "collect") as collect, contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    planner.main(argv)
                self.assertEqual(error.exception.code, 2)
                collect.assert_not_called()

    def test_collection_failure_hides_sensitive_stderr_and_stops(self):
        error = subprocess.CalledProcessError(1, ["kubectl"], stderr="fixture-private-value")
        output, errors = io.StringIO(), io.StringIO()
        with patch.object(planner.subprocess, "run", side_effect=error) as run:
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                self.assertEqual(planner.main(["--context", "fixture-context"]), 1)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(output.getvalue(), "")
        self.assertNotIn("fixture-private-value", errors.getvalue())

    def test_malformed_and_timed_out_collection_cannot_produce_a_plan(self):
        for payload in ["not JSON", "null", '{}', '{"kind":"List","items":null}']:
            with patch.object(planner.subprocess, "run") as run:
                run.return_value.stdout = payload
                with self.assertRaises(planner.PlanError):
                    planner.collect("fixture-context")
        with patch.object(planner.subprocess, "run", side_effect=subprocess.TimeoutExpired("kubectl", 20)):
            with self.assertRaises(planner.PlanError):
                planner.collect("fixture-context")

    def test_endpoint_slice_list_response_and_process_deadlines(self):
        responses = [
            {"kind": "List", "items": self.data[:2]},
            {"kind": "List", "items": self.data[2:5]},
            {"kind": "EndpointSliceList", "items": self.data[5:]},
        ]
        with patch.object(planner.subprocess, "run") as run:
            run.side_effect = [subprocess.CompletedProcess([], 0, json.dumps(x)) for x in responses]
            self.assertEqual(planner.collect("fixture-context"), self.data)
            for call in run.call_args_list:
                self.assertEqual(call.kwargs["timeout"], 20)
                self.assertTrue(call.kwargs["check"])

    def test_real_cli_uses_only_three_bounded_staging_gets(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "data.json").write_text(json.dumps(self.data))
            stub = root / "kubectl"
            stub.write_text('''#!/usr/bin/env python3
import json, os, pathlib, sys
root = pathlib.Path(os.environ['FIXTURE_ROOT'])
args = sys.argv[1:]
with (root / 'calls').open('a') as out: out.write(json.dumps(args) + '\\n')
kind = args[args.index('get') + 1]
allowed = {'deployment/backend': ['Deployment', 'Service'],
           'replicasets,pods': ['ReplicaSet', 'Pod'], 'endpointslices': ['EndpointSlice']}[kind]
print(json.dumps({'kind':'List','items':[x for x in json.loads((root/'data.json').read_text()) if x['kind'] in allowed]}))
''')
            stub.chmod(0o700)
            env = dict(os.environ, PATH=str(root) + os.pathsep + os.environ["PATH"], FIXTURE_ROOT=str(root))
            result = subprocess.run([sys.executable, str(SCRIPT), "--context", "fixture-context"],
                                    env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(json.loads(result.stdout)["execution_allowed"])
            calls = [json.loads(line) for line in (root / "calls").read_text().splitlines()]
            self.assertEqual(len(calls), 3)
            for call in calls:
                self.assertEqual(call[:7], ["--context", "fixture-context", "--namespace", "staging",
                                          "--request-timeout=10s", "get", call[6]])
                self.assertEqual(call[-2:], ["-o", "json"])


class DeadlineTests(unittest.TestCase):
    def test_expired_inventory_deadline_never_calls_kubectl(self):
        with patch.object(planner.subprocess, "run") as run:
            with self.assertRaises(planner.PlanError):
                planner.collect("fixture-context", deadline=1, clock=lambda: 1)
            run.assert_not_called()

    def test_slow_first_read_does_not_start_another_read(self):
        times = iter([0, 2])
        with patch.object(planner.subprocess, "run") as run:
            run.return_value.stdout = '{"kind":"List","items":[]}'
            with self.assertRaises(planner.PlanError):
                planner.collect("fixture-context", deadline=1, clock=lambda: next(times))
            self.assertEqual(run.call_count, 1)
            self.assertEqual(run.call_args.kwargs["timeout"], 1)
            self.assertIn("--request-timeout=1.000000s", run.call_args.args[0])


class ComponentTests(unittest.TestCase):
    def test_frontend_library_selection_preserves_backend_defaults_and_global_labels(self):
        values=json.loads(json.dumps(inventory()).replace('backend','frontend').replace('4000','3000'))
        original=dict(planner.LABELS)
        self.assertEqual(planner.build_plan('fixture',values,component='frontend')['service']['port'],3000)
        self.assertEqual(planner.LABELS,original)
        self.assertEqual(planner.build_plan('fixture',inventory())['service']['port'],4000)
        with self.assertRaises(planner.PlanError):planner.build_plan('fixture',values)

    def test_unknown_component_is_rejected_before_inventory_collection(self):
        with patch.object(planner.subprocess,'run') as run:
            with self.assertRaises(planner.PlanError):planner.collect('fixture',component='production')
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
