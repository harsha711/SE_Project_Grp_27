"""Export bounded identity-redacted measurement records, never logs or accounts."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import zipfile


def scrub(value):
    if isinstance(value, dict):
        return {
            k: scrub(v)
            for k, v in value.items()
            if k
            not in {
                "cluster_uid",
                "experiment_owner_uid",
                "uid",
                "node",
                "target",
                "backendUrl",
                "usersFile",
                "password",
                "passwords",
                "PERF_USERS_FILE",
                "PERF_METADATA_FILE",
                "REFERENCE_BASELINE_FILE",
            }
            and (k != "users" or type(v) is int)
        }
    if isinstance(value, list):
        return [scrub(v) for v in value]
    if isinstance(value, str) and (
        "http://" in value or "https://" in value or "/private/" in value
    ):
        return "redacted diagnostic; see private operator records"
    return value


def safe_measurement(value):
    keys = {
        "schema_version",
        "requests",
        "failures",
        "dropped_iterations",
        "observed_seconds",
        "scheduled_seconds",
        "measured_seconds",
        "achieved_rps",
        "failure_rate",
        "latency",
        "operations",
        "thresholds",
        "p50_ms",
        "p95_ms",
        "p99_ms",
        "cart",
        "login",
        "profile",
        "metric",
        "expression",
        "passed",
    }
    symbols = {
        "perf_failures",
        "perf_requests",
        "dropped_iterations",
        "count==0",
        "count>0",
        "p(99)>=0",
    }
    symbols |= {
        f"{metric}{{operation:{operation}}}"
        for metric in ("perf_requests", "perf_latency")
        for operation in ("cart", "login", "profile")
    }
    if isinstance(value, dict):
        return set(value) <= keys and all(safe_measurement(v) for v in value.values())
    if isinstance(value, list):
        return all(safe_measurement(v) for v in value)
    if isinstance(value, str):
        return value in symbols
    return (
        value is None
        or type(value) is bool
        or (type(value) in (int, float) and math.isfinite(value))
    )


def export(source, destination):
    source = source.resolve(strict=True)
    files = {}
    for path in sorted(source.rglob("*.json")):
        if path.name not in ("report.json", "study.json"):
            continue
        if path.is_symlink() or not path.resolve().is_relative_to(source):
            raise ValueError("Unsafe evidence path")
        raw = path.read_bytes()
        if len(raw) > 16 * 1024 * 1024:
            raise ValueError("Evidence file too large")
        data = json.loads(raw)
        allowed = {
            "schema_version",
            "test",
            "namespace",
            "source",
            "candidate_commit",
            "application_commit",
            "capacity_report",
            "capacity_report_sha256",
            "started_at",
            "completed_at",
            "ended_at",
            "completed",
            "passed",
            "soak_passed",
            "profile",
            "workload",
            "run_id",
            "platform",
            "environment",
            "generated_at",
            "median_of_run_results",
            "metadata",
            "runs",
            "cases",
            "capacity_bounds",
            "hpa",
            "protocol",
            "cleanup_verified",
            "final_receipt",
            "operating_rps",
            "error",
            "completed_repeats",
            "comparable",
            "staging_baseline_qualified",
        }
        record = scrub({k: v for k, v in data.items() if k in allowed})
        record["original_sha256"] = hashlib.sha256(raw).hexdigest()
        files[str(path.relative_to(source))] = (
            json.dumps(record, indent=2, allow_nan=False) + "\n"
        ).encode()
    # k6 measurement summaries contain only numeric metrics and fixed threshold labels.
    # Preserve their exact bytes rather than treating redacted wrappers as raw reports.
    for path in sorted(source.rglob("run-*.json")):
        if path.is_symlink() or not path.resolve().is_relative_to(source):
            raise ValueError("Unsafe measurement path")
        raw = path.read_bytes()
        if len(raw) > 16 * 1024 * 1024:
            raise ValueError("Measurement too large")
        value = json.loads(raw)
        if (
            not isinstance(value, dict)
            or type(value.get("schema_version")) is not int
            or value["schema_version"] != 1
            or not safe_measurement(value)
        ):
            raise ValueError("Unsafe measurement schema")
        files[str(path.relative_to(source))] = raw
    resources = source / "node-generator.jsonl"
    if resources.exists():
        if resources.is_symlink() or resources.stat().st_size > 16 * 1024 * 1024:
            raise ValueError("Unsafe resource evidence")
        rows = [scrub(json.loads(line)) for line in resources.read_text().splitlines()]
        files["node-generator.jsonl"] = "".join(
            json.dumps(r, allow_nan=False) + "\n" for r in rows
        ).encode()
    if (
        not files
        or len(files) > 100
        or sum(map(len, files.values())) > 64 * 1024 * 1024
    ):
        raise ValueError("Missing or oversized evidence")
    manifest = {
        "schema_version": 1,
        "identity_redacted": True,
        "files": {name: hashlib.sha256(raw).hexdigest() for name, raw in files.items()},
    }
    files["manifest.json"] = (json.dumps(manifest, indent=2) + "\n").encode()
    destination.mkdir(parents=True, exist_ok=False)
    archive = destination / "measurements.zip"
    with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED) as z:
        for name, raw in files.items():
            z.writestr(name, raw)
    (destination / "summary.json").write_bytes(
        files.get("report.json", b'{"completed":false}\n')
    )
    (destination / "sha256.txt").write_text(
        hashlib.sha256(archive.read_bytes()).hexdigest() + "  measurements.zip\n"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    export(args.source, args.destination)
