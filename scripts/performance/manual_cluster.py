"""Read-only cluster checks and owned-process cleanup for manual capacity runs."""

from datetime import datetime, timezone
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import signal
import subprocess


class GateError(RuntimeError):
    pass


def need(condition, reason):
    if not condition:
        raise GateError(reason)


class ProcessGroups:
    @staticmethod
    def exists(group):
        try:
            os.killpg(group, 0)
            return True
        except ProcessLookupError:
            return False

    @staticmethod
    def stop(child):
        if ProcessGroups.exists(child.pid):
            os.killpg(child.pid, signal.SIGINT)
        try:
            child.wait(timeout=45)
        except subprocess.TimeoutExpired:
            if ProcessGroups.exists(child.pid):
                os.killpg(child.pid, signal.SIGKILL)
            child.wait(timeout=5)


class Cluster:
    def __init__(self):
        self.base = [
            "sudo",
            "-n",
            "/usr/local/bin/k3s",
            "kubectl",
            "--context",
            "default",
            "--request-timeout=10s",
        ]

    def command(self, args):
        p = subprocess.run(
            [*self.base, *args], capture_output=True, text=True, timeout=20
        )
        need(p.returncode == 0, "cluster_read_failed")
        need(len(p.stdout) <= 1048576, "cluster_response_too_large")
        return json.loads(p.stdout)

    def get(self, kind, name, namespace=None):
        return self.command(
            [
                *(["--namespace", namespace] if namespace else []),
                "get",
                kind + "/" + name,
                "-o",
                "json",
            ]
        )

    def selected(self, namespace, selector):
        return self.command(
            ["--namespace", namespace, "get", "pods", "-l", selector, "-o", "json"]
        )["items"]

    def dataset(self):
        # User IDs match the API's hex encoding; menu IDs retain the baseline manifest's shell encoding.
        # Project IDs/counts only; passwords, tokens and customer fields never leave MongoDB.
        code = Path(__file__).with_name("dataset-receipt.mjs").read_text()
        return self.command(
            [
                "--namespace",
                "staging",
                "exec",
                "deployment/mongo",
                "--",
                "mongo",
                "--quiet",
                "howl2go-staging",
                "--eval",
                code,
            ]
        )

    def provider_objects(self):
        return self.command(
            [
                "--namespace",
                "staging",
                "get",
                "configmaps,services,deployments,pods",
                "-l",
                "app.kubernetes.io/name=howl2go-provider-fixture",
                "-o",
                "json",
            ]
        )["items"]


def receipt(cluster, metadata, commit, expected_uid, groups_clean):
    uid = cluster.get("namespace", "kube-system")["metadata"]["uid"]
    namespace = cluster.get("namespace", "staging")
    need(
        uid == expected_uid
        and namespace["metadata"]
        .get("annotations", {})
        .get("howl2go.dev/experiment-cluster")
        == uid,
        "wrong_cluster_or_owner",
    )
    need(
        not cluster.selected("production", "app.kubernetes.io/name=howl2go"),
        "production_workload_present",
    )
    for component in ("backend", "frontend"):
        deployment = cluster.get("deployment", component, "staging")
        spec, status = deployment["spec"], deployment.get("status", {})
        need(
            spec["replicas"] == 2
            and all(
                status.get(key) == 2
                for key in (
                    "replicas",
                    "updatedReplicas",
                    "readyReplicas",
                    "availableReplicas",
                )
            )
            and status.get("observedGeneration")
            == deployment["metadata"]["generation"],
            "unhealthy_deployment",
        )
        template = spec["template"]
        containers = template["spec"]["containers"]
        need(
            len(containers) == 1
            and containers[0]["name"] == component
            and containers[0]["image"] == "howl2go-" + component + ":" + commit
            and template["metadata"]["labels"]["version"] == commit,
            "wrong_candidate_image",
        )
        if component == "backend":
            env = containers[0].get("env", [])
            need(
                [e for e in env if e.get("name") == "MONGODB_URI"]
                == [
                    {
                        "name": "MONGODB_URI",
                        "value": "mongodb://mongo:27017/howl2go-staging",
                    }
                ],
                "wrong_database",
            )
            need(
                not any(e.get("name") in ("GROQ_BASE_URL", "GROQ_API_KEY") for e in env)
                and not deployment["metadata"]
                .get("annotations", {})
                .get("howl2go.dev/provider-fixture"),
                "provider_not_restored",
            )
    need(not cluster.provider_objects(), "provider_not_restored")
    dataset = cluster.dataset()
    revision = (
        "sha256:"
        + hashlib.sha256(
            json.dumps(
                {"users": sorted(dataset["users"]), "menu": dataset["menu"]},
                sort_keys=True,
            ).encode()
        ).hexdigest()
    )
    declared = metadata["dataset"]
    need(
        revision == declared["revision"]
        and dataset["total"] == len(dataset["users"]) == declared["users"]
        and dataset["menu"]
        and all(count == declared["cart_items_per_user"] for count in dataset["carts"]),
        "dataset_changed",
    )
    need(groups_clean, "owned_process_still_running")
    return {
        "schema_version": 1,
        "namespace": "staging",
        "cluster_uid": uid,
        "experiment_owner_uid": uid,
        "candidate_commit": commit,
        "dataset_revision": revision,
        "database": "howl2go-staging",
        "backend_image": "howl2go-backend:" + commit,
        "backend_ready": 2,
        "frontend_ready": 2,
        "production_app_pods": 0,
        "provider_overrides_absent": True,
        "provider_fixtures": 0,
        "owned_load_processes": 0,
        "observed_at": datetime.now(timezone.utc).isoformat(),
    }


def validate(env):
    need(
        env.get("TARGET_ENV") == "staging"
        and env.get("PERF_PLATFORM") == "vcl"
        and env.get("KUBE_CONTEXT") == "default"
        and env.get("KUBE_NAMESPACE", "staging") == "staging",
        "explicit_staging_required",
    )
    for key in ("CANDIDATE_COMMIT", "REFERENCE_COMMIT"):
        need(
            re.fullmatch("[a-f0-9]{40}", env.get(key, "")) is not None, "invalid_commit"
        )
    need(
        re.fullmatch(
            r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}",
            env.get("EXPECTED_CLUSTER_UID", ""),
        )
        is not None,
        "invalid_cluster_uid",
    )
    need(
        re.fullmatch(r"[A-Za-z0-9][\w.-]{0,70}", env.get("GATE_RUN_ID", ""))
        is not None,
        "invalid_job_id",
    )
    need(
        all(
            env.get(k)
            for k in (
                "PERF_USERS_FILE",
                "PERF_METADATA_FILE",
                "REFERENCE_BASELINE_FILE",
                "BACKEND_URL",
                "FRONTEND_URL",
                "PROMETHEUS_URL",
            )
        ),
        "missing_configuration",
    )


def targets(cluster, env):
    for namespace, name, key, port, component in [
        ("staging", "backend", "BACKEND_URL", 4000, "backend"),
        ("staging", "frontend", "FRONTEND_URL", 3000, "frontend"),
        (
            "monitoring",
            "monitoring-kube-prometheus-prometheus",
            "PROMETHEUS_URL",
            9090,
            None,
        ),
    ]:
        service = cluster.get("service", name, namespace)
        spec = service["spec"]
        address = spec["clusterIP"]
        need(
            ipaddress.ip_address(address).is_private
            and any(p["port"] == port for p in spec["ports"])
            and env[key] == "http://" + address + ":" + str(port),
            "wrong_service_target",
        )
        if component:
            need(
                spec["selector"].get("app.kubernetes.io/name") == "howl2go"
                and spec["selector"].get("app.kubernetes.io/component") == component,
                "wrong_service_target",
            )
