"""Import a sanitized endurance export into the existing internal Prometheus receiver."""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/release"))
from publish_check import receiver  # noqa: E402
from staging_common import NoRedirect  # noqa: E402


def read_export(path):
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        if (len(entries) > 101 or sum(entry.file_size for entry in entries) > 65 * 1024**2
                or len({entry.filename for entry in entries}) != len(entries)):
            raise ValueError("Invalid archive size or duplicate entries")
        manifest = json.loads(archive.read("manifest.json"))
        if manifest.get("schema_version") != 1 or manifest.get("identity_redacted") is not True:
            raise ValueError("Expected a sanitized endurance export")
        files = manifest["files"]
        if set(files) != set(archive.namelist()) - {"manifest.json"}:
            raise ValueError("Archive and manifest differ")
        records = {}
        for name, digest in files.items():
            raw = archive.read(name)
            if hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError("Archive checksum mismatch")
            if name.endswith(("/report.json", "/study.json")) or name == "report.json":
                records[name] = json.loads(raw)
        return records


def points(records, execution):
    if not re.fullmatch(r"[1-9][0-9]{0,19}-[1-9][0-9]{0,5}", execution):
        raise ValueError("Use the numeric Actions run ID and attempt, separated by a dash")
    report = records["report.json"]
    if report.get("schema_version") != 1 or report.get("test") != "dedicated-staging-endurance":
        raise ValueError("Expected a dedicated staging endurance report")
    result = []

    def add(stage, values, replicas=0, rate=0):
        if type(replicas) is not int or replicas not in (0, 1, 2, 3):
            raise ValueError("Invalid replica count")
        if type(rate) is not int or not 0 <= rate <= 10000:
            raise ValueError("Invalid offered rate")
        tags = {"namespace": "staging", "execution": execution, "stage": stage,
                "replicas": str(replicas), "offered_rps": str(rate)}
        for name, value in values.items():
            if value is None:
                continue
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                raise ValueError("Invalid measurement")
            result.append({"name": "capacity_" + name, "value": value, "tags": tags})

    def measurement(values):
        values = values or {}
        return {key: values.get(key) for key in (
            "achieved_rps", "requests", "failure_rate", "dropped_iterations", "observed_seconds",
        )} | {key: (values.get("latency") or {}).get(key) for key in ("p95_ms", "p99_ms")}

    add("study", {key: int(report[key]) for key in ("completed", "cleanup_verified", "soak_passed")
                  if type(report.get(key)) is bool})
    study = records.get("capacity/study.json", {})
    for case in study.get("cases", []):
        if case["replicas"] not in (1, 2, 3) or case["rate"] <= 0:
            raise ValueError("Invalid capacity case")
        add("replica-comparison", measurement(case["assessment"].get("measurement")) | {
            "healthy": int(case["assessment"]["healthy"] is True),
        }, case["replicas"], case["rate"])
    for replicas, bound in (study.get("capacity_bounds") or {}).items():
        if replicas not in ("1", "2", "3"):
            raise ValueError("Invalid capacity bound")
        add("capacity-bound", {key: bound.get(key) for key in (
            "sustainable_measured_rps", "first_unhealthy_offered_rps",
        )}, int(replicas))
    hpa = study.get("hpa") or {}
    if hpa:
        load_assessment = (hpa.get("load") or {}).get("assessment") or {}
        add("hpa", measurement(load_assessment.get("measurement")) | {
            key: hpa.get(key) for key in ("scale_up_ready_seconds", "scale_down_ready_seconds")
        })
    for case in report.get("runs", []):
        stage = case["name"]
        if stage not in ("spike", "post-spike-control", "soak"):
            raise ValueError("Unknown endurance stage")
        path = f"cases/vcl/{stage}/report.json"
        rows = records[path]["runs"]
        if case["report"] != path or len(rows) != 1:
            raise ValueError("Unexpected endurance measurement report")
        add(stage, measurement(rows[0].get("measurement")) | {"healthy": int(case["healthy"] is True)})
    identities = {(p["name"], *p["tags"].values()) for p in result}
    if not result or len(result) > 300 or len(identities) != len(result):
        raise ValueError("Missing, duplicate or excessive measurements")
    return result


def verify(url, samples, execution, started):
    tag_names = ("namespace", "execution", "stage", "replicas", "offered_rps")

    def identity(name, tags):
        return name, tuple(tags[key] for key in tag_names)

    expected = {identity("k6_" + p["name"], p["tags"]): p["value"] for p in samples}
    selector = '{__name__=~"k6_capacity_.+",namespace="staging",execution="' + execution + '"}'
    query = 'label_replace(' + selector + ',"published_metric","$1","__name__","(.+)")'
    opener = build_opener(ProxyHandler({}), NoRedirect())

    def fetch(expression):
        with opener.open(url + "/api/v1/query?" + urlencode({"query": expression}), timeout=5) as response:
            raw = response.read(1048577)
        if len(raw) > 1048576:
            raise ValueError("Prometheus verification response exceeds limit")
        payload = json.loads(raw)
        if (payload.get("status") != "success" or payload.get("warnings")
                or payload["data"]["resultType"] != "vector"):
            raise ValueError("Prometheus verification query failed")
        return {identity(row["metric"]["published_metric"], row["metric"]): float(row["value"][1])
                for row in payload["data"]["result"]}

    for _ in range(5):
        observed = fetch(query)
        timestamps = fetch("timestamp(" + query + ")")
        if (observed.keys() == timestamps.keys() == expected.keys()
                and all(math.isclose(observed[key], value, rel_tol=1e-12, abs_tol=1e-9)
                        and started - 1 <= timestamps[key] <= time.time() + 1
                        for key, value in expected.items())):
            return
        time.sleep(1)
    raise ValueError("Published samples could not be verified in Prometheus")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--execution", required=True)
    parser.add_argument("--publish", action="store_true", help="Write to the current cluster's monitoring service")
    args = parser.parse_args()
    samples = points(read_export(args.archive), args.execution)
    if not args.publish:
        print(json.dumps(samples, indent=2))
        return
    url = receiver()
    with tempfile.TemporaryDirectory() as directory:
        payload = Path(directory) / "metrics.json"
        payload.write_text(json.dumps(samples))
        env = {key: os.environ[key] for key in ("PATH", "HOME", "TMPDIR") if key in os.environ}
        env.update(CAPACITY_METRICS_FILE=str(payload), K6_NO_USAGE_REPORT="true",
                   K6_PROMETHEUS_RW_SERVER_URL=url + "/api/v1/write")
        started = time.time()
        subprocess.run(["k6", "run", "--quiet", "--out", "experimental-prometheus-rw",
                        str(ROOT / "tests/k6/publish-capacity.js")],
                       env=env, check=True, timeout=30)
    verify(url, samples, args.execution, started)
    print(f"Verified {len(samples)} samples for execution {args.execution}")


if __name__ == "__main__":
    main()
