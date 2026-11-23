"""Manual dedicated-staging capacity, spike and two-hour endurance study."""

import argparse
import fcntl
import hashlib
import http.client
import json
import math
import os
import re
from pathlib import Path
import signal
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

from capacity import protocol, need, OWNER
from manual_cluster import Cluster, ProcessGroups, receipt, targets, validate
from resource_sampler import Resources


def sample_resources(stop, path, sampler, prometheus_resources):
    with path.open("x") as stream:
        while not stop.is_set():
            try:
                value = {**sampler.sample(), **prometheus_resources()}
            except (OSError, ValueError, http.client.HTTPException) as error:
                value = {"unix_seconds": time.time(), "error": type(error).__name__}
            stream.write(json.dumps(value, allow_nan=False) + "\n")
            stream.flush()
            stop.wait(15)


def operating_rate(bounds):
    values = [bounds[str(n)]["sustainable_measured_rps"] for n in (1, 2, 3)]
    need(all(type(n) is int and n >= 10 for n in values), "no_healthy_operating_rate")
    return min(40, max(10, int(min(values) / 2 / 10) * 10))


def capacity(root, env, output, plan, cancelled):
    # Keep the outer cancellation handler active while the child restores replicas.
    config = output.parent / "capacity-environment.json"
    config.write_text(json.dumps(env))
    child = None
    try:
        with (output.parent / "capacity-controller.log").open("x") as log:
            child = subprocess.Popen(
                [
                    sys.executable,
                    str(root / "scripts/performance/capacity.py"),
                    "--config",
                    str(config),
                    "--output",
                    str(output),
                    "--rates",
                    ",".join(map(str, plan["rates"])),
                    "--seconds",
                    str(plan["seconds"]),
                    "--replicas",
                    "1,2,3",
                    "--execute-staging",
                ],
                cwd=root,
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            deadline = time.monotonic() + 7500
            while child.poll() is None:
                need(not cancelled(), "interrupted")
                need(time.monotonic() < deadline, "capacity_timeout")
                time.sleep(1)
    finally:
        try:
            if child:
                if child.poll() is None:
                    child.send_signal(signal.SIGTERM)
                    try:
                        child.wait(timeout=300)
                    except subprocess.TimeoutExpired:
                        os.killpg(child.pid, signal.SIGKILL)
                        child.wait(timeout=5)
                need(
                    not ProcessGroups.exists(child.pid),
                    "capacity_process_group_still_running",
                )
        finally:
            config.unlink(missing_ok=True)
    need(child.returncode == 0, "capacity_controller_failed")
    result = json.loads((output / "study.json").read_text())
    need(result.get("cleanup_verified") is True, "capacity_cleanup_unverified")
    return result


def execute(root, env, output):
    validate(env)
    need(not output.exists() and not output.is_symlink(), "output_already_exists")
    metadata = json.loads(Path(env["PERF_METADATA_FILE"]).read_text())
    cluster = Cluster()

    def healthy():
        targets(cluster, env)
        need(
            not cluster.get("deployment", "backend", "staging")["metadata"]
            .get("annotations", {})
            .get(OWNER),
            "study_already_owned",
        )
        need(
            not any(
                h.get("spec", {}).get("scaleTargetRef", {}).get("name") == "backend"
                for h in cluster.command(["-n", "staging", "get", "hpa", "-o", "json"])[
                    "items"
                ]
            ),
            "existing_backend_hpa",
        )
        return receipt(
            cluster,
            metadata,
            env["CANDIDATE_COMMIT"],
            env["EXPECTED_CLUSTER_UID"],
            True,
        )

    healthy()
    need(Path(env.get("K6_BIN", "")).is_absolute(), "absolute_generator_required")
    need(
        Resources(executable=env["K6_BIN"]).sample()["generator_processes"] == 0,
        "generator_already_running",
    )
    version = subprocess.run(
        [env["K6_BIN"], "version"], capture_output=True, timeout=10
    )
    need(version.returncode == 0, "generator_unavailable")
    need(
        env["CANDIDATE_COMMIT"] == env["REFERENCE_COMMIT"], "reference_source_mismatch"
    )
    revision = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=10,
    )
    controller = revision.stdout.strip()
    need(
        revision.returncode == 0 and re.fullmatch("[a-f0-9]{40}", controller),
        "invalid_controller_source",
    )
    reference = json.loads(Path(env["REFERENCE_BASELINE_FILE"]).read_text())
    need(
        reference.get("staging_baseline_qualified") is True
        and reference.get("metadata") == metadata,
        "reference_not_qualified_or_mismatched",
    )
    current = subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            "import {sourceMetadata} from './scripts/performance/run-baseline.mjs'; console.log(JSON.stringify(sourceMetadata(process.cwd())));",
        ],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    need(current.returncode == 0, "cannot_identify_workload")
    current = json.loads(current.stdout)
    need(
        current.get("dirty") is False
        and reference.get("source", {}).get("dirty") is False
        and re.fullmatch("[a-f0-9]{64}", current.get("workload_sha256", ""))
        and reference.get("source", {}).get("workload_sha256")
        == current["workload_sha256"],
        "reference_workload_mismatch",
    )
    plan = protocol([10, 20, 40, 80, 160], 180, [1, 2, 3])
    # Parse every workload before the first scale or traffic operation.
    for profile, duration, rate in [
        ("spike", None, 10),
        ("load", "300s", 40),
        ("soak", "7200s", 40),
    ]:
        config = dict(env, PERF_PROFILE=profile, PERF_RATE=str(rate), PERF_REPEATS="1")
        config.pop("PERF_DURATION", None)
        if duration:
            config["PERF_DURATION"] = duration
        check = subprocess.run(
            ["node", "scripts/performance/run-baseline.mjs", "--plan"],
            cwd=root,
            env=config,
            capture_output=True,
            timeout=30,
        )
        need(check.returncode == 0, "invalid_workload_plan")
    output.mkdir(mode=0o700, parents=True)
    result = {
        "schema_version": 1,
        "test": "dedicated-staging-endurance",
        "source": controller,
        "application_commit": env["CANDIDATE_COMMIT"],
        "started_at": time.time(),
        "cleanup_verified": False,
        "completed": False,
        "runs": [],
    }

    def save():
        temporary = output / "report.tmp"
        temporary.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
        temporary.replace(output / "report.json")

    (output / "reference").mkdir()
    (output / "reference/report.json").write_bytes(
        Path(env["REFERENCE_BASELINE_FILE"]).read_bytes()
    )

    for raw in Path(env["REFERENCE_BASELINE_FILE"]).parent.glob("run-*.json"):
        need(not raw.is_symlink(), "unsafe_reference_measurement")
        shutil.copyfile(raw, output / "reference" / raw.name)

    def prometheus_resources():
        queries = {
            "backend_cpu_throttled_seconds_per_second": 'sum(rate(container_cpu_cfs_throttled_seconds_total{namespace="staging",container="backend"}[1m]))',
            "mongodb_cpu_cores": 'sum(rate(container_cpu_usage_seconds_total{namespace="staging",container="mongo"}[1m]))',
            "mongodb_memory_bytes": 'sum(container_memory_working_set_bytes{namespace="staging",container="mongo"})',
        }
        values = {}
        if not env.get("PROMETHEUS_URL"):
            return {"prometheus_errors": ["not_configured"]}
        for name, query in queries.items():
            try:
                url = (
                    env["PROMETHEUS_URL"]
                    + "/api/v1/query?"
                    + urllib.parse.urlencode({"query": query})
                )
                with urllib.request.urlopen(url, timeout=5) as response:
                    data = json.load(response)
                rows = data.get("data", {}).get("result", [])
                value = (
                    float(rows[0]["value"][1])
                    if data.get("status") == "success" and rows
                    else None
                )
                values[name] = (
                    value if value is not None and math.isfinite(value) else None
                )
            except (
                OSError,
                ValueError,
                KeyError,
                IndexError,
                http.client.HTTPException,
            ):
                values[name] = None
        return values

    stop = threading.Event()

    def sample():
        sample_resources(
            stop,
            output / "node-generator.jsonl",
            Resources(executable=env["K6_BIN"]),
            prometheus_resources,
        )

    thread = threading.Thread(target=sample)
    thread.start()
    child, lock = None, None
    cancelled = False

    def cancel(*_):
        nonlocal cancelled
        cancelled = True

    previous = {
        sig: signal.signal(sig, cancel) for sig in (signal.SIGINT, signal.SIGTERM)
    }
    try:
        save()
        result["capacity"] = capacity(
            root, env, output / "capacity", plan, cancelled=lambda: cancelled
        )
        result["capacity_report"] = "capacity/study.json"
        result["capacity_report_sha256"] = hashlib.sha256(
            (output / "capacity/study.json").read_bytes()
        ).hexdigest()
        result["capacity_bounds"] = result["capacity"]["capacity_bounds"]
        need(not cancelled, "interrupted")
        lock = Path("/var/lib/howl2go-gate/jobs/lease").open("a")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        healthy()
        # New pods need two scrapes before rate-based CPU telemetry is available.
        for _ in range(90):
            need(not cancelled, "interrupted")
            time.sleep(1)
        rate = operating_rate(result["capacity"]["capacity_bounds"])
        result["operating_rps"] = rate
        save()
        for label, profile, duration, offered in [
            ("spike", "spike", None, 10),
            ("post-spike-control", "load", "300s", rate),
            ("soak", "soak", "7200s", rate),
        ]:
            need(not cancelled, "interrupted")
            healthy()
            runenv = dict(
                env,
                PERF_PROFILE=profile,
                PERF_RATE=str(offered),
                PERF_REPEATS="1",
                PERF_WARMUP="30s",
                PERF_COOLDOWN="30s",
                PERF_VUS_PER_OPERATION="20",
                PERF_RUN_ID=label,
                PERF_OUTPUT_DIR=str(output / "cases"),
            )
            runenv.pop("PERF_DURATION", None)
            if duration:
                runenv["PERF_DURATION"] = duration
            with (output / (label + ".log")).open("x") as log:
                child = subprocess.Popen(
                    ["node", "scripts/performance/run-baseline.mjs"],
                    cwd=root,
                    env=runenv,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
                deadline = time.monotonic() + (7500 if label == "soak" else 600)
                while child.poll() is None:
                    need(not cancelled, "interrupted")
                    need(time.monotonic() < deadline, "workload_timeout")
                    time.sleep(1)
            ProcessGroups.stop(child)
            need(
                not ProcessGroups.exists(child.pid), "owned_load_process_still_running"
            )
            path = output / "cases/vcl" / label / "report.json"
            raw = path.read_bytes()
            report = json.loads(raw)
            run = report.get("runs", [{}])[0]
            passed = run.get("assessment", {}).get("healthy") is True
            result["runs"].append(
                {
                    "name": label,
                    "report": str(path.relative_to(output)),
                    "sha256": hashlib.sha256(raw).hexdigest(),
                    "exit_code": child.returncode,
                    "healthy": passed,
                }
            )
            save()
            if label == "soak":
                need(
                    run["measurement"]["scheduled_seconds"] == 7200
                    and run["measurement"]["observed_seconds"] >= 7199,
                    "short_soak",
                )
                result["completed"] = True
                result["soak_passed"] = passed
                save()
            if label != "spike":
                need(passed, label + "_unhealthy")
            healthy()
        result["completed"] = True
    except Exception as error:
        result["error"] = (
            str(error) if isinstance(error, ValueError) else type(error).__name__
        )
        raise
    finally:
        for sig in previous:
            signal.signal(sig, signal.SIG_IGN)
        try:
            if child:
                ProcessGroups.stop(child)
                need(
                    not ProcessGroups.exists(child.pid),
                    "owned_load_process_still_running",
                )
            need(
                Resources(executable=env["K6_BIN"]).sample()["generator_processes"]
                == 0,
                "generator_still_running",
            )
            capacity_report = output / "capacity/study.json"
            if capacity_report.exists():
                need(
                    json.loads(capacity_report.read_text()).get("cleanup_verified")
                    is True,
                    "capacity_cleanup_unverified",
                )
            result["final_receipt"] = healthy()
            result["cleanup_verified"] = True
        finally:
            stop.set()
            thread.join(timeout=20)
            result["completed_at"] = time.time()
            save()
            if lock:
                lock.close()
            for sig, handler in previous.items():
                signal.signal(sig, handler)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--execute-staging", action="store_true")
    args = parser.parse_args()
    need(args.execute_staging, "explicit_execution_required")
    os.umask(0o077)
    execute(
        Path(__file__).resolve().parents[2],
        json.loads(args.config.read_text()),
        args.output.resolve(),
    )
