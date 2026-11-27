"""Bounded dedicated-staging capacity study; no deployment or production action."""

import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import math
import uuid
import os
from pathlib import Path
import signal
import subprocess
import time
import urllib.parse
import urllib.request

OWNER = "howl2go.dev/capacity-owner"


def need(value, reason):
    if not value:
        raise ValueError(reason)


def protocol(rates, seconds, replicas):
    need(
        isinstance(rates, list)
        and 2 <= len(rates) <= 8
        and all(type(r) is int and 10 <= r <= 160 and r % 10 == 0 for r in rates)
        and rates == sorted(set(rates)),
        "invalid_rates",
    )
    need(type(seconds) is int and 60 <= seconds <= 300, "invalid_seconds")
    need(
        isinstance(replicas, list)
        and all(type(n) is int for n in replicas)
        and replicas in ([1, 2], [1, 2, 3]),
        "replicas_must_be_one_two_or_one_two_three",
    )
    need(len(rates) * len(replicas) * (seconds + 180) + 1320 <= 7200, "study_too_long")
    return {
        "rates": rates,
        "seconds": seconds,
        "replicas": replicas,
        "criterion": {
            "client_p95_ms_max": 500,
            "failure_rate_max": 0.01,
            "dropped_iterations_max": 0,
            "throughput_fraction_min": 0.95,
            "restart_delta_max": 0,
        },
        "note": "Exploratory client capacity criterion, not a replacement for server SLO policy.",
    }


def assess(report, rate, seconds):
    reasons = []
    runs = report.get("runs", [])
    if len(runs) != 1 or not isinstance(runs[0].get("measurement"), dict):
        return {"healthy": False, "reasons": ["missing_measurement"]}
    run = runs[0]
    m = run["measurement"]
    nums = [
        m.get("latency", {}).get("p95_ms"),
        m.get("failure_rate"),
        m.get("achieved_rps"),
        m.get("observed_seconds"),
    ]
    if not all(type(n) in (int, float) and math.isfinite(n) and n >= 0 for n in nums):
        return {"healthy": False, "reasons": ["invalid_measurement"]}
    if (
        m.get("scheduled_seconds") != seconds
        or m.get("observed_seconds", 0) < seconds - 1
    ):
        reasons.append("short_measurement")
    if not run.get("assessment", {}).get("healthy"):
        reasons.append("unhealthy_or_incomplete_telemetry")
    if m.get("latency", {}).get("p95_ms", float("inf")) > 500:
        reasons.append("client_latency")
    if m.get("failure_rate", 1) > 0.01:
        reasons.append("failure_rate")
    if m.get("dropped_iterations") != 0:
        reasons.append("dropped_iterations")
    if m.get("achieved_rps", 0) < rate * 0.95:
        reasons.append("throughput")
    if run.get("telemetry", {}).get("summary", {}).get("restart_delta") != 0:
        reasons.append("restarts_or_missing_evidence")
    return {
        "healthy": not reasons,
        "reasons": reasons,
        "measurement": m,
        "resources": run.get("telemetry", {}).get("summary"),
    }


def bounds(cases):
    result = {}
    for replicas in sorted({1, 2} | {case["replicas"] for case in cases}):
        selected = [c for c in cases if c["replicas"] == replicas]
        good = [c["rate"] for c in selected if c["assessment"]["healthy"]]
        failed = [c["rate"] for c in selected if not c["assessment"]["healthy"]]
        result[str(replicas)] = {
            "sustainable_measured_rps": max(good) if good else None,
            "first_unhealthy_offered_rps": min(failed) if failed else None,
            "saturation_observed": bool(failed),
            "exact_maximum_claimed": False,
        }
    return result


def execute(
    root, env, output, plan, lease_path=Path("/var/lib/howl2go-gate/jobs/lease")
):
    plan = protocol(plan["rates"], plan["seconds"], plan["replicas"])
    # Import only after argument validation; manual support does not activate a release runner.
    from manual_cluster import Cluster, ProcessGroups, receipt, targets, validate

    validate({**env, "GATE_RUN_ID": "capacity-study"})
    metadata = json.loads(Path(env["PERF_METADATA_FILE"]).read_text())
    cluster = Cluster()
    targets(cluster, env)
    receipt(
        cluster, metadata, env["CANDIDATE_COMMIT"], env["EXPECTED_CLUSTER_UID"], True
    )
    need(not output.exists() and not output.is_symlink(), "output_already_exists")
    original = cluster.get("deployment", "backend", "staging")
    need(
        not original["metadata"].get("annotations", {}).get(OWNER),
        "study_already_owned",
    )
    hpas = cluster.command(["-n", "staging", "get", "hpa", "-o", "json"])["items"]
    need(
        not any(
            h.get("spec", {}).get("scaleTargetRef", {}).get("name") == "backend"
            for h in hpas
        ),
        "existing_backend_hpa",
    )
    uid = original["metadata"]["uid"]
    template = original["spec"]["template"]
    owner = "capacity-" + uuid.uuid4().hex[:16]
    hpa_name = owner
    owned_hpa = None
    child = None
    cancelled = False
    claimed = False
    result = {
        "schema_version": 1,
        "test": "staging-capacity-study",
        "namespace": "staging",
        "protocol": plan,
        "candidate_commit": env["CANDIDATE_COMMIT"],
        "cluster_uid": env["EXPECTED_CLUSTER_UID"],
        "metadata": metadata,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "cases": [],
        "cleanup_verified": False,
    }

    def save():
        temp = output / "study.tmp"
        temp.write_text(json.dumps(result, indent=2, allow_nan=False))
        temp.replace(output / "study.json")

    def cancel(*_):
        nonlocal cancelled
        cancelled = True

    previous = {s: signal.signal(s, cancel) for s in (signal.SIGINT, signal.SIGTERM)}

    def guard(require_owner=True):
        need(not cancelled, "interrupted")
        need(
            cluster.get("namespace", "kube-system")["metadata"]["uid"]
            == env["EXPECTED_CLUSTER_UID"],
            "wrong_cluster",
        )
        need(
            not cluster.selected("production", "app.kubernetes.io/name=howl2go"),
            "production_workload_present",
        )
        current = cluster.get("deployment", "backend", "staging")
        need(
            current["metadata"]["uid"] == uid
            and current["spec"]["template"] == template,
            "deployment_changed",
        )
        if require_owner:
            need(
                current["metadata"].get("annotations", {}).get(OWNER) == owner,
                "study_owner_changed",
            )
        return current

    def patch(ops, require_owner=True):
        current = guard(require_owner)
        tests = [
            {"op": "test", "path": "/metadata/uid", "value": uid},
            {
                "op": "test",
                "path": "/metadata/resourceVersion",
                "value": current["metadata"]["resourceVersion"],
            },
        ]
        return cluster.command(
            [
                "-n",
                "staging",
                "patch",
                "deployment/backend",
                "--type=json",
                "-p",
                json.dumps(tests + ops),
                "-o",
                "json",
            ]
        )

    def wait_replicas(count):
        deadline = time.monotonic() + 180
        while True:
            current = guard()
            status = current.get("status", {})
            if (
                all(
                    status.get(k) == count
                    for k in (
                        "replicas",
                        "readyReplicas",
                        "updatedReplicas",
                        "availableReplicas",
                    )
                )
                and status.get("observedGeneration")
                == current["metadata"]["generation"]
            ):
                break
            need(time.monotonic() < deadline, "replica_recovery_timeout")
            time.sleep(3)

    def pause(seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            need(not cancelled, "interrupted")
            time.sleep(1)

    def sample_hpa():
        current = guard()
        record = {
            "elapsed_seconds": round(time.monotonic() - hpa_started, 3),
            "desired": current["spec"]["replicas"],
            "ready": current.get("status", {}).get("readyReplicas", 0),
            "hpa_status": cluster.get("hpa", hpa_name, "staging").get("status", {}),
        }
        # Instant samples retain the scaling transition even when a static baseline becomes incomparable.
        for name, query in [
            (
                "backend_cpu_cores",
                'sum(rate(container_cpu_usage_seconds_total{namespace="staging",pod=~"backend-.*",container="backend"}[1m]))',
            ),
            (
                "backend_memory_bytes",
                'sum(container_memory_working_set_bytes{namespace="staging",pod=~"backend-.*",container="backend"})',
            ),
        ]:
            url = (
                env["PROMETHEUS_URL"]
                + "/api/v1/query?"
                + urllib.parse.urlencode({"query": query})
            )
            with urllib.request.urlopen(url, timeout=10) as response:
                data = json.load(response)
            values = data.get("data", {}).get("result", [])
            record[name] = (
                float(values[0]["value"][1])
                if data.get("status") == "success" and values
                else None
            )
        result["hpa"]["samples"].append(record)

    def run_case(label, rate, seconds, hpa=False):
        nonlocal child
        guard()
        runenv = {
            **env,
            "PERF_PROFILE": "load",
            "PERF_RATE": str(rate),
            "PERF_DURATION": str(seconds) + "s",
            "PERF_REPEATS": "1",
            "PERF_WARMUP": "30s",
            "PERF_COOLDOWN": "30s",
            "PERF_VUS_PER_OPERATION": "20",
            "PERF_OUTPUT_DIR": str(output / "cases"),
            "PERF_RUN_ID": label,
        }
        with (output / (label + ".log")).open("x") as log:
            child = subprocess.Popen(
                ["node", "scripts/performance/run-baseline.mjs"],
                cwd=root,
                env=runenv,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            deadline = time.monotonic() + seconds + 180
            last = 0
            try:
                while child.poll() is None:
                    guard()
                    need(time.monotonic() < deadline, "case_timeout")
                    if hpa and time.monotonic() - last >= 10:
                        sample_hpa()
                        save()
                        last = time.monotonic()
                    time.sleep(1)
            finally:
                ProcessGroups.stop(child)
            need(
                not ProcessGroups.exists(child.pid), "owned_load_process_still_running"
            )
        path = output / "cases/vcl" / label / "report.json"
        need(path.is_file(), "missing_case_report")
        raw = path.read_bytes()
        report = json.loads(raw)
        return {
            "report": str(path.relative_to(output)),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "exit_code": child.returncode,
            "assessment": assess(report, rate, seconds),
        }

    lease = None
    hpa_attempted = False
    hpa_creation_confirmed = False
    try:
        lease = lease_path
        lease.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock = lease.open("a")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        output.mkdir(mode=0o700, parents=True)
        save()
        annotations = {**original["metadata"].get("annotations", {}), OWNER: owner}
        patch(
            [{"op": "add", "path": "/metadata/annotations", "value": annotations}],
            False,
        )
        claimed = True
        for count in plan["replicas"]:
            patch([{"op": "replace", "path": "/spec/replicas", "value": count}])
            wait_replicas(count)
            pause(90)
            for rate in plan["rates"]:
                case = run_case(f"replicas-{count}-rate-{rate}", rate, plan["seconds"])
                result["cases"].append({"replicas": count, "rate": rate, **case})
                save()
                if not case["assessment"]["healthy"]:
                    break
        result["capacity_bounds"] = bounds(result["cases"])
        save()
        patch([{"op": "replace", "path": "/spec/replicas", "value": 1}])
        wait_replicas(1)
        pause(90)
        hpa = {
            "apiVersion": "autoscaling/v2",
            "kind": "HorizontalPodAutoscaler",
            "metadata": {
                "name": hpa_name,
                "namespace": "staging",
                "annotations": {OWNER: owner},
            },
            "spec": {
                "scaleTargetRef": {
                    "apiVersion": "apps/v1",
                    "kind": "Deployment",
                    "name": "backend",
                },
                "minReplicas": 1,
                "maxReplicas": 2,
                "metrics": [
                    {
                        "type": "Resource",
                        "resource": {
                            "name": "cpu",
                            "target": {"type": "Utilization", "averageUtilization": 60},
                        },
                    }
                ],
                "behavior": {
                    "scaleDown": {
                        "stabilizationWindowSeconds": 30,
                        "policies": [
                            {"type": "Percent", "value": 100, "periodSeconds": 15}
                        ],
                    }
                },
            },
        }
        hpa_attempted = True
        proc = subprocess.run(
            [*cluster.base, "create", "-f", "-", "-o", "json"],
            input=json.dumps(hpa),
            text=True,
            capture_output=True,
            timeout=20,
        )
        need(proc.returncode == 0, "hpa_creation_failed")
        owned_hpa = json.loads(proc.stdout)["metadata"]["uid"]
        hpa_creation_confirmed = True
        hpa_started = time.monotonic()
        result["hpa"] = {"spec": hpa["spec"], "samples": [], "status": "running"}
        save()
        rate = (
            result["capacity_bounds"]["2"]["sustainable_measured_rps"]
            or plan["rates"][0]
        )
        result["hpa"]["load"] = run_case("hpa-load", rate, 300, True)
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            sample_hpa()
            save()
            pause(10)
        samples = result["hpa"]["samples"]
        up = next((s for s in samples if s["ready"] == 2), None)
        down = next(
            (
                s
                for s in samples
                if up
                and s["elapsed_seconds"] > up["elapsed_seconds"]
                and s["ready"] == 1
            ),
            None,
        )
        result["hpa"].update(
            status="observed",
            scale_up_ready_seconds=up["elapsed_seconds"] if up else None,
            scale_down_ready_seconds=down["elapsed_seconds"] if down else None,
            metrics_complete=bool(samples)
            and all(
                s["backend_cpu_cores"] is not None
                and s["backend_memory_bytes"] is not None
                for s in samples
            ),
        )
    except Exception as error:
        result["error"] = (
            str(error) if isinstance(error, ValueError) else type(error).__name__
        )
        raise
    finally:
        # Repeated cancellation must not interrupt restoration already in progress.
        for sig in previous:
            signal.signal(sig, signal.SIG_IGN)
        try:
            cancelled = False
            if hpa_attempted and not owned_hpa:
                matches = [
                    h
                    for h in cluster.command(
                        ["-n", "staging", "get", "hpa", "-o", "json"]
                    )["items"]
                    if h["metadata"]["name"] == hpa_name
                ]
                if matches:
                    need(
                        len(matches) == 1
                        and matches[0]["metadata"].get("annotations", {}).get(OWNER)
                        == owner,
                        "hpa_owner_changed",
                    )
                    owned_hpa = matches[0]["metadata"]["uid"]
            if owned_hpa:
                current = cluster.get("hpa", hpa_name, "staging")
                need(
                    current["metadata"]["uid"] == owned_hpa
                    and current["metadata"].get("annotations", {}).get(OWNER) == owner,
                    "hpa_owner_changed",
                )
                proc = subprocess.run(
                    [
                        *cluster.base,
                        "delete",
                        "--raw",
                        "/apis/autoscaling/v2/namespaces/staging/horizontalpodautoscalers/"
                        + hpa_name,
                        "-f",
                        "-",
                    ],
                    input=json.dumps({"preconditions": {"uid": owned_hpa}}),
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                need(proc.returncode == 0, "hpa_cleanup_failed")
            if claimed:
                patch([{"op": "replace", "path": "/spec/replicas", "value": 2}])
                wait_replicas(2)
                patch(
                    [
                        {
                            "op": "remove",
                            "path": "/metadata/annotations/howl2go.dev~1capacity-owner",
                        }
                    ]
                )
                receipt(
                    cluster,
                    metadata,
                    env["CANDIDATE_COMMIT"],
                    env["EXPECTED_CLUSTER_UID"],
                    True,
                )
                result["cleanup_verified"] = (
                    not hpa_attempted or hpa_creation_confirmed or owned_hpa is not None
                )
        finally:
            result["completed_at"] = datetime.now(timezone.utc).isoformat()
            if output.exists():
                save()
            if lease is not None and "lock" in locals():
                lock.close()
            for sig, handler in previous.items():
                signal.signal(sig, handler)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--rates", default="10,20,40,80,160")
    parser.add_argument("--seconds", type=int, default=180)
    parser.add_argument("--replicas", choices=["1,2", "1,2,3"], default="1,2")
    parser.add_argument("--execute-staging", action="store_true")
    args = parser.parse_args()
    plan = protocol(
        [int(r) for r in args.rates.split(",")],
        args.seconds,
        [int(n) for n in args.replicas.split(",")],
    )
    need(args.execute_staging, "explicit_execution_required")
    env = json.loads(args.config.read_text())
    root = Path(__file__).resolve().parents[2]
    execute(root, env, args.output.resolve(), plan)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
