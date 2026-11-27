import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from manual_cluster import Cluster, GateError, ProcessGroups, receipt, targets, validate

COMMIT = "a" * 40

UID = "12345678-1234-4234-8234-123456789abc"


def environment():
    return dict(
        TARGET_ENV="staging",
        PERF_PLATFORM="vcl",
        KUBE_CONTEXT="default",
        CANDIDATE_COMMIT=COMMIT,
        REFERENCE_COMMIT="b" * 40,
        EXPECTED_CLUSTER_UID=UID,
        GATE_RUN_ID="contract",
        PERF_USERS_FILE="users.json",
        PERF_METADATA_FILE="metadata.json",
        REFERENCE_BASELINE_FILE="baseline.json",
        BACKEND_URL="http://backend:4000",
        FRONTEND_URL="http://frontend:3000",
        PROMETHEUS_URL="http://prometheus:9090",
    )


class DatasetReceiptContracts(unittest.TestCase):
    def test_shell_program_only_reads_isolated_identifiers_and_counts(self):
        cluster = Cluster()
        with patch.object(cluster, "command", return_value={}) as command:
            cluster.dataset()
        arguments = command.call_args.args[0]
        self.assertEqual(
            arguments[:5], ["--namespace", "staging", "exec", "deployment/mongo", "--"]
        )
        self.assertEqual(arguments[7:9], ["howl2go-staging", "--eval"])
        # The fixture exposes only read APIs, so an added write cannot pass silently.
        harness = """
const vm = require('node:vm');
const fs = require('node:fs');
const calls = [];
function collection(name, rows) {
  return {
    find(query, projection) {
      calls.push([name, query, projection]);
      const cursor = { sort() { return cursor; }, map(fn) { return rows.map(fn); } };
      return cursor;
    },
    countDocuments(query) { calls.push([name, query]); return rows.length; },
  };
}
const db = {
  users: collection('users', [{ _id: { valueOf: () => 'user-id' } }]),
  fastfooditems: collection('menu', [{ _id: { toString: () => 'menu-id' } }]),
  carts: collection('carts', [{ items: [1, 2] }]),
};
const result = JSON.parse(vm.runInNewContext(fs.readFileSync(0, 'utf8'), { db }));
process.stdout.write(JSON.stringify({ result, calls }));
"""
        result = subprocess.run(
            ["node", "-e", harness],
            input=arguments[-1],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        value = json.loads(result.stdout)
        self.assertEqual(
            value["result"],
            {"users": ["user-id"], "total": 1, "menu": ["menu-id"], "carts": [2]},
        )
        self.assertEqual(
            value["calls"],
            [
                ["users", {"role": "user"}, {"_id": 1}],
                ["users", {}],
                ["menu", {}, {"_id": 1}],
                ["carts", {}, {"items": 1}],
            ],
        )


class FakeCluster:
    def __init__(self):
        self.owner = UID
        self.production = []
        self.fixtures = []
        self.env = [
            {"name": "MONGODB_URI", "value": "mongodb://mongo:27017/howl2go-staging"}
        ]
        self.image = COMMIT
        self.ready = 2
        self.data = {"users": ["one"], "total": 1, "menu": ["menu"], "carts": [0]}

    def get(self, kind, name, namespace=None):
        if kind == "namespace":
            return {
                "metadata": {
                    "uid": UID,
                    "annotations": {"howl2go.dev/experiment-cluster": self.owner},
                }
            }
        if kind == "service":
            return {
                "spec": {
                    "clusterIP": {
                        "backend": "10.43.1.2",
                        "frontend": "10.43.1.3",
                        "monitoring-kube-prometheus-prometheus": "10.43.1.4",
                    }[name],
                    "ports": [
                        {
                            "port": {
                                "backend": 4000,
                                "frontend": 3000,
                                "monitoring-kube-prometheus-prometheus": 9090,
                            }[name]
                        }
                    ],
                    "selector": {
                        "app.kubernetes.io/name": "howl2go",
                        "app.kubernetes.io/component": name,
                    },
                }
            }
        return {
            "metadata": {"generation": 1},
            "status": {
                **{
                    key: self.ready
                    for key in [
                        "replicas",
                        "readyReplicas",
                        "availableReplicas",
                        "updatedReplicas",
                    ]
                },
                "observedGeneration": 1,
            },
            "spec": {
                "replicas": 2,
                "template": {
                    "metadata": {"labels": {"version": self.image}},
                    "spec": {
                        "containers": [
                            {
                                "name": name,
                                "image": "howl2go-" + name + ":" + self.image,
                                "env": self.env,
                            }
                        ]
                    },
                },
            },
        }

    def selected(self, namespace, selector):
        return self.production if namespace == "production" else self.fixtures

    def dataset(self):
        return copy.deepcopy(self.data)

    def provider_objects(self):
        return copy.deepcopy(self.fixtures)


class ManualClusterContracts(unittest.TestCase):
    def test_load_targets_must_be_the_actual_staging_and_monitoring_services(self):
        env = {
            **environment(),
            "BACKEND_URL": "http://10.43.1.2:4000",
            "FRONTEND_URL": "http://10.43.1.3:3000",
            "PROMETHEUS_URL": "http://10.43.1.4:9090",
        }
        targets(FakeCluster(), env)
        for key in ["BACKEND_URL", "FRONTEND_URL", "PROMETHEUS_URL"]:
            with self.subTest(key=key), self.assertRaises(GateError):
                targets(FakeCluster(), {**env, key: "https://production.example.com"})

    def test_explicit_staging_commit_cluster_and_job_inputs_are_mandatory(self):
        validate(environment())
        for change in [
            {"TARGET_ENV": "production"},
            {"KUBE_CONTEXT": "other"},
            {"PERF_PLATFORM": "local"},
            {"KUBE_NAMESPACE": "production"},
            {"EXPECTED_CLUSTER_UID": ""},
            {"CANDIDATE_COMMIT": "main"},
            {"REFERENCE_COMMIT": "dev"},
            {"GATE_RUN_ID": "../escape"},
            {"FRONTEND_URL": ""},
        ]:
            with self.subTest(change=change), self.assertRaises(GateError):
                validate({**environment(), **change})

    def test_receipt_refuses_wrong_scope_image_database_dataset_or_unclean_processes(
        self,
    ):
        metadata = {
            "dataset": {
                "revision": "sha256:"
                + hashlib.sha256(
                    json.dumps(
                        {"users": ["one"], "menu": ["menu"]}, sort_keys=True
                    ).encode()
                ).hexdigest(),
                "users": 1,
                "cart_items_per_user": 0,
            }
        }
        result = receipt(FakeCluster(), metadata, COMMIT, UID, True)
        self.assertEqual(result["backend_ready"], 2)
        for key, value in [
            ("owner", "other"),
            ("production", [{}]),
            ("fixtures", [{}]),
            ("ready", 1),
            ("image", "b" * 40),
            ("env", []),
            (
                "env",
                [{"name": "MONGODB_URI", "value": "mongodb://mongo:27017/howl2go"}],
            ),
        ]:
            client = FakeCluster()
            setattr(client, key, value)
            with self.subTest(key=key), self.assertRaises(GateError):
                receipt(client, metadata, COMMIT, UID, True)
        client = FakeCluster()
        client.data["users"] = ["changed"]
        with self.assertRaises(GateError):
            receipt(client, metadata, COMMIT, UID, True)
        with self.assertRaises(GateError):
            receipt(FakeCluster(), metadata, COMMIT, UID, False)


class ProcessGroupContracts(unittest.TestCase):
    def test_cleanup_stops_the_owned_group_and_preserves_an_unrelated_process(self):
        owned = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        unrelated = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            self.assertTrue(ProcessGroups.exists(owned.pid))
            ProcessGroups.stop(owned)
            self.assertIsNotNone(owned.poll())
            self.assertFalse(ProcessGroups.exists(owned.pid))
            self.assertIsNone(unrelated.poll())
        finally:
            for child in [owned, unrelated]:
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=5)
