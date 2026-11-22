#!/usr/bin/env python3
"""Report staging SLI changes; this command never authorizes release promotion."""
import argparse
from datetime import datetime, timezone
import hashlib
import io
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from staging_common import identity, NoRedirect

MAX_BYTES, MAX_AGE = 8 * 1024 * 1024, 86400


def need(value, code):
    if not value:
        raise ValueError(code)


def encode(value):
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()


def number(value):
    need(
        type(value) in (int, float) and math.isfinite(value) and value >= 0,
        "invalid_measurement",
    )
    return value


def stamp(value):
    at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    need(at.tzinfo is not None, "invalid_timestamp")
    return at.timestamp()


def sanitize(report, expected, now):
    need(
        type(report.get("schema_version")) is int
        and report["schema_version"] == 1
        and report.get("namespace") == "staging"
        and report.get("check") == "staging-sli"
        and all(report.get(k) == v for k, v in expected.items()),
        "wrong_report_scope",
    )
    need(
        report.get("execution") in ("github-actions", "manual-validation")
        and re.fullmatch(
            r"release/[A-Za-z0-9][A-Za-z0-9._-]{0,62}", report.get("release", "")
        )
        and re.fullmatch("[a-f0-9]{40}", report.get("version", ""))
        and re.fullmatch(r"[1-9][0-9]*\.[1-9][0-9]*", report.get("run_id", "")),
        "invalid_report_identity",
    )
    start, end = stamp(report["started_at"]), stamp(report["ended_at"])
    need(now - MAX_AGE <= start < end <= now + 5, "stale_or_future_report")
    client, server = report["client"], report["server"]
    need(
        isinstance(client, dict)
        and isinstance(server, dict)
        and server.get("evidence_complete") is True,
        "incomplete_candidate",
    )
    values = {
        k: number(client[k])
        for k in [
            "requests",
            "failures",
            "dropped_iterations",
            "error_ratio",
            "core_p95_seconds",
            "auth_p95_seconds",
        ]
    }
    need(
        values["requests"] > 0
        and values["failures"] <= values["requests"]
        and all(
            float(values[k]).is_integer()
            for k in ["requests", "failures", "dropped_iterations"]
        )
        and math.isclose(
            values["error_ratio"],
            values["failures"] / values["requests"],
            abs_tol=1e-12,
        ),
        "invalid_measurement",
    )
    for key in ["measured_seconds", "achieved_rps"]:
        values[key] = None if client.get(key) is None else number(client[key])
    if values["measured_seconds"] is not None:
        need(
            values["measured_seconds"] >= 300
            and values["achieved_rps"] is not None
            and math.isclose(
                values["achieved_rps"],
                values["requests"] / values["measured_seconds"],
                rel_tol=1e-9,
            ),
            "invalid_throughput",
        )
    else:
        need(values["achieved_rps"] is None, "invalid_throughput")
    need(
        type(report.get("passed")) is bool
        and type(client.get("passed")) is bool
        and type(server.get("server_slo_pass")) is bool,
        "invalid_verdict",
    )
    need(
        not report["passed"] or (client["passed"] and server["server_slo_pass"]),
        "invalid_verdict",
    )
    return {
        **{
            k: report[k]
            for k in [
                "schema_version",
                "namespace",
                "check",
                "version",
                "run_id",
                "execution",
                "release",
                "started_at",
                "ended_at",
                "passed",
            ]
        },
        "client": {**values, "passed": client["passed"]},
        "server": {
            "evidence_complete": True,
            "server_slo_pass": server["server_slo_pass"],
        },
    }


def capture(env, report):
    context = env.get("KUBE_CONTEXT")
    command = [
        "kubectl",
        *(["--context", context] if context else []),
        "--request-timeout=10s",
    ]

    def read(*args):
        raw = subprocess.check_output(
            [*command, "get", *args, "-o", "json"], timeout=15
        )
        need(len(raw) <= 1048576, "cluster_response_too_large")
        return json.loads(raw)

    deployment = read("deployment/backend", "-n", "staging")
    need(
        deployment["spec"]["template"]["metadata"]["labels"]["version"]
        == report["version"],
        "candidate_changed",
    )
    spec = deployment["spec"]["template"]["spec"]
    container = spec["containers"][0]
    nodes = read("nodes")["items"]
    return {
        "cluster_uid": read("namespace/kube-system")["metadata"]["uid"],
        "namespace_uid": read("namespace/staging")["metadata"]["uid"],
        "mongo_service_uid": read("service/mongo", "-n", "staging")["metadata"]["uid"],
        "nodes": sorted(
            [
                {
                    "uid": n["metadata"]["uid"],
                    "capacity": n["status"]["capacity"],
                    "runtime": n["status"]["nodeInfo"]["containerRuntimeVersion"],
                }
                for n in nodes
            ],
            key=lambda n: n["uid"],
        ),
        "replicas": deployment["spec"]["replicas"],
        "resources": container.get("resources", {}),
        "lifecycle": container.get("lifecycle", {}),
        "scheduling": {
            k: spec.get(k)
            for k in [
                "affinity",
                "tolerations",
                "nodeSelector",
                "terminationGracePeriodSeconds",
            ]
        },
        "performance_env": [
            e
            for e in container.get("env", [])
            if e["name"]
            in [
                "NODE_ENV",
                "NODE_OPTIONS",
                "FAULT_ERROR_RATE",
                "FAULT_LATENCY_MS",
                "FAULT_DELAY_START_S",
            ]
        ],
        "workload_sha256": hashlib.sha256(
            (ROOT / "tests/k6/release-sli.js").read_bytes()
        ).hexdigest(),
    }


def envelope(report, context, repository, source_hash):
    raw = encode(report)
    return raw, {
        "schema_version": 1,
        "repository": repository,
        "version": report["version"],
        "run_id": report["run_id"],
        "execution": report["execution"],
        "context": context,
        "report_sha256": hashlib.sha256(raw).hexdigest(),
        "source_report_sha256": source_hash,
    }


def unpack(data, expected, repository, now):
    need(len(data) <= MAX_BYTES, "archive_too_large")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        infos = archive.infolist()
        need(
            len(infos) <= 50 and sum(i.file_size for i in infos) <= 2 * 1024 * 1024,
            "archive_too_large",
        )
        for item in infos:
            path = PurePosixPath(item.filename)
            need(
                not path.is_absolute()
                and ".." not in path.parts
                and "\\" not in item.filename
                and (item.external_attr >> 16) & 0o170000 != 0o120000,
                "unsafe_archive",
            )
        names = [i.filename for i in infos]
        need(
            names.count("current-report.json")
            == names.count("current-context.json")
            == 1,
            "missing_reference_files",
        )
        raw = archive.read("current-report.json")
        meta = json.loads(archive.read("current-context.json"))
    need(
        type(meta.get("schema_version")) is int
        and meta["schema_version"] == 1
        and meta.get("repository") == repository
        and meta.get("report_sha256") == hashlib.sha256(raw).hexdigest(),
        "reference_checksum_mismatch",
    )
    reference = sanitize(json.loads(raw), expected, now)
    need(
        reference["passed"]
        and all(meta.get(k) == reference[k] for k in ["run_id", "version", "execution"])
        and isinstance(meta.get("context"), dict),
        "unbound_reference",
    )
    return reference, meta


class Github:
    def __init__(self, repository, token):
        need(
            re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository) and token,
            "github_access_required",
        )
        self.base, self.token = "https://api.github.com/repos/" + repository, token
        self.opener = urllib.request.build_opener(
            NoRedirect(), urllib.request.ProxyHandler({})
        )

    def get(self, path, limit=1048576, archive=False):
        req = urllib.request.Request(
            self.base + path,
            headers={
                "Authorization": "Bearer " + self.token,
                "Accept": "application/vnd.github+json",
                "User-Agent": "howl2go-release-comparison",
            },
        )
        try:
            response = self.opener.open(req, timeout=10)
        except urllib.error.HTTPError as error:
            if not archive or error.code != 302:
                raise
            location = error.headers["Location"]
            target = urllib.parse.urlsplit(location)
            need(
                target.scheme == "https"
                and target.hostname
                and target.port in (None, 443)
                and not target.username
                and not target.password,
                "invalid_artifact_redirect",
            )
            # The signed storage URL is supplied by GitHub; never forward the API credential to it.
            response = self.opener.open(urllib.request.Request(location), timeout=10)
        with response:
            raw = response.read(limit + 1)
        need(len(raw) <= limit, "reference_response_too_large")
        return raw if archive else json.loads(raw)

    def previous(self, current_run, now):
        runs = self.get(
            "/actions/workflows/release-branch.yml/runs?event=push&status=success&per_page=20"
        )["workflow_runs"]
        checked = 0
        for run in runs:
            need(type(run.get("id")) is int and run["id"] > 0, "invalid_workflow_run")
            if (
                str(run["id"]) == current_run
                or run.get("conclusion") != "success"
                or not str(run.get("head_branch", "")).startswith("release/")
                or now - stamp(run["created_at"]) > MAX_AGE
            ):
                continue
            need(stamp(run["created_at"]) <= now + 5, "future_workflow_run")
            attempt = run.get("run_attempt", 1)
            need(type(attempt) is int and attempt > 0, "invalid_workflow_run")
            if checked >= 5:
                break
            checked += 1
            artifacts = self.get(f"/actions/runs/{run['id']}/artifacts?per_page=100")[
                "artifacts"
            ]
            name = f"staging-comparison-{run['id']}-{attempt}"
            choices = [
                a
                for a in artifacts
                if a.get("name") == name and a.get("expired") is False
            ]
            if not choices:
                continue
            need(
                len(choices) == 1
                and type(choices[0]["id"]) is int
                and choices[0]["size_in_bytes"] <= MAX_BYTES,
                "invalid_reference_artifact",
            )
            item = choices[0]
            data = self.get(
                f"/actions/artifacts/{item['id']}/zip", MAX_BYTES, archive=True
            )
            return (
                data,
                {
                    "run_id": f"{run['id']}.{attempt}",
                    "version": run["head_sha"],
                    "execution": "github-actions",
                    "release": run["head_branch"],
                },
                {
                    "workflow_run": run["id"],
                    "attempt": attempt,
                    "artifact_id": item["id"],
                    "archive_sha256": hashlib.sha256(data).hexdigest(),
                    "origin": "github-actions",
                },
            )
        return None


def compare(reference, candidate, same_context):
    result = {"status": "not_comparable", "flags": [], "measurements": {}}
    if not same_context:
        result["reason"] = "workload_or_environment_changed"
        return result
    for key in ["core_p95_seconds", "auth_p95_seconds", "achieved_rps"]:
        before, after = reference["client"].get(key), candidate["client"].get(key)
        if before is None or after is None or before == 0:
            result["measurements"][key] = {"status": "unavailable"}
            continue
        ratio = after / before
        result["measurements"][key] = {
            "reference": before,
            "candidate": after,
            "ratio": ratio,
            "change_percent": (ratio - 1) * 100,
        }
        if (
            key == "achieved_rps"
            and ratio < 0.95
            and not math.isclose(ratio, 0.95, rel_tol=1e-12)
        ) or (
            key != "achieved_rps"
            and ratio > 1.2
            and not math.isclose(ratio, 1.2, rel_tol=1e-12)
        ):
            result["flags"].append(key + "_change")
    result["status"] = "observed_changes"
    result["reason"] = "informational_shared_staging"
    return result


def execute(
    env,
    reference_path=None,
    *,
    capture_context=capture,
    github_factory=Github,
    now=None,
):
    now = datetime.now(timezone.utc).timestamp() if now is None else now
    need(
        reference_path is None or env.get("GITHUB_ACTIONS") != "true",
        "manual_reference_not_allowed_in_actions",
    )
    labels = identity(env)
    repository = env.get("GITHUB_REPOSITORY", "")
    need(
        re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository),
        "repository_required",
    )
    output = ROOT / "artifacts/release-comparisons" / labels["run_id"]
    output.mkdir(parents=True, exist_ok=False)
    result = {
        "schema_version": 1,
        "non_blocking": True,
        "status": "candidate_unavailable",
        "reason": "incomplete",
        "candidate": labels,
        "reference": None,
        "flags": [],
        "measurements": {},
        "limits": [
            "Shared load and dataset contents are not controlled or independently attested.",
            "Context matching is not a qualified performance baseline or promotion decision.",
        ],
    }
    status = 0
    try:
        path = ROOT / "artifacts/release-checks" / labels["run_id"] / "report.json"
        need(path.stat().st_size <= 1048576, "candidate_too_large")
        source = path.read_bytes()
        candidate = sanitize(json.loads(source), labels, now)
        context = capture_context(env, candidate)
        raw, meta = envelope(
            candidate, context, repository, hashlib.sha256(source).hexdigest()
        )
        (output / "current-report.json").write_bytes(raw)
        (output / "current-context.json").write_bytes(encode(meta))
        if reference_path is not None:
            need(
                env.get("GITHUB_ACTIONS") != "true",
                "manual_reference_not_allowed_in_actions",
            )
            need(reference_path.stat().st_size <= MAX_BYTES, "archive_too_large")
            previous = (
                reference_path.read_bytes(),
                {"execution": labels["execution"]},
                {"origin": "manual-validation"},
            )
        elif env.get("GITHUB_ACTIONS") == "true":
            previous = github_factory(repository, env.get("GITHUB_TOKEN")).previous(
                env["GITHUB_RUN_ID"], now
            )
        else:
            previous = None
        if previous is None:
            result.update(
                status="no_reference", reason="no_recent_successful_reference_artifact"
            )
        else:
            data, expected, provenance = previous
            reference, ref_context = unpack(data, expected, repository, now)
            need(reference["run_id"] != candidate["run_id"], "same_run_reference")
            need(
                stamp(reference["ended_at"]) <= stamp(candidate["started_at"]),
                "overlapping_measurements",
            )
            result.update(
                compare(reference, candidate, ref_context["context"] == context)
            )
            result["reference"] = {
                **provenance,
                "version": reference["version"],
                "run_id": reference["run_id"],
                "report_sha256": ref_context["report_sha256"],
            }
            (output / "reference-summary.json").write_bytes(encode(reference))
    except Exception as error:
        codes = {
            "wrong_report_scope",
            "invalid_report_identity",
            "stale_or_future_report",
            "incomplete_candidate",
            "invalid_measurement",
            "invalid_throughput",
            "invalid_verdict",
            "archive_too_large",
            "unsafe_archive",
            "missing_reference_files",
            "reference_checksum_mismatch",
            "unbound_reference",
            "candidate_changed",
            "manual_reference_not_allowed_in_actions",
            "same_run_reference",
            "overlapping_measurements",
        }
        result["reason"] = (
            str(error)
            if isinstance(error, ValueError) and str(error) in codes
            else "reference_or_collection_unavailable"
        )
        result["status"] = "unavailable"
        status = 1
    finally:
        (output / "comparison.json").write_bytes(encode(result))
        lines = [
            "# Staging performance observations",
            "",
            "**Report only. This does not change either release gate.**",
            "Delivered RPS measures the fixed-rate load generator, not system capacity.",
            "",
            "Status: " + result["status"],
            "Reason: " + result["reason"],
            "",
            "| Metric | Reference | Candidate | Change |",
            "| --- | ---: | ---: | ---: |",
        ]
        for key, value in result["measurements"].items():
            if "ratio" in value:
                lines.append(
                    f"| {key} | {value['reference']:.6g} | {value['candidate']:.6g} | {value['change_percent']:+.2f}% |"
                )
            else:
                lines.append(f"| {key} | unavailable | unavailable | unavailable |")
        lines += [
            "",
            "Observed flags: " + (", ".join(result["flags"]) or "none"),
            "",
            *result["limits"],
        ]
        (output / "comparison.md").write_text("\n".join(lines) + "\n")
    print("Staging performance report: " + result["status"] + "; " + result["reason"])
    return status


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--reference-archive",
        type=Path,
        help="Manual validation only; forbidden in Actions",
    )
    args = parser.parse_args()
    try:
        raise SystemExit(execute(os.environ, args.reference_archive))
    except Exception:
        print(
            "::warning::Performance observations unavailable; release-gate verdicts are unchanged",
            file=sys.stderr,
        )
        raise SystemExit(1)
