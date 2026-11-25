from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
import urllib.error
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import report_performance as module

NOW = 1800000000
ENV = dict(
    GITHUB_SHA="a" * 40,
    GITHUB_REF_NAME="release/v1.0.0",
    GITHUB_RUN_ID="200",
    GITHUB_RUN_ATTEMPT="1",
    GITHUB_REPOSITORY="example/project",
)
CONTEXT = {
    "cluster_uid": "cluster",
    "workload_sha256": "b" * 64,
    "resources": {"cpu": "200m"},
}


def at(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


def report(run="200.1", version="a" * 40, end=NOW - 10, core=0.05, auth=0.2, rps=5):
    return {
        "schema_version": 1,
        **module.identity(ENV),
        "run_id": run,
        "version": version,
        "passed": True,
        "started_at": at(end - 300),
        "ended_at": at(end),
        "client": {
            "requests": 1500,
            "failures": 0,
            "dropped_iterations": 0,
            "error_ratio": 0,
            "core_p95_seconds": core,
            "auth_p95_seconds": auth,
            "passed": True,
            "measured_seconds": 1500 / rps,
            "achieved_rps": rps,
        },
        "server": {"evidence_complete": True, "server_slo_pass": True},
    }


def archive(value=None, context=None, mutate=None):
    value = report("100.1", "c" * 40, NOW - 400) if value is None else value
    raw, meta = module.envelope(
        value,
        CONTEXT if context is None else context,
        ENV["GITHUB_REPOSITORY"],
        "d" * 64,
    )
    if mutate:
        mutate(meta)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("current-report.json", raw)
        z.writestr("current-context.json", module.encode(meta))
    return out.getvalue()


class CompareTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.addCleanup(patch.stopall)
        patch.object(module, "ROOT", self.root).start()
        source = self.root / "artifacts/release-checks/200.1"
        source.mkdir(parents=True)
        self.source = source / "report.json"
        self.source.write_bytes(module.encode(report()))
        self.path = self.root / "reference.zip"
        self.path.write_bytes(archive())

    def run_report(self, path=None, **kwargs):
        return module.execute(
            ENV, path, capture_context=lambda *_: CONTEXT, now=NOW, **kwargs
        )

    def output(self):
        return json.loads(
            (
                self.root / "artifacts/release-comparisons/200.1/comparison.json"
            ).read_text()
        )

    def test_matching_reference_produces_observations_only(self):
        self.assertEqual(self.run_report(self.path), 0)
        value = self.output()
        self.assertTrue(value["non_blocking"])
        self.assertEqual(value["status"], "observed_changes")
        self.assertNotIn("passed", value)
        self.assertEqual(value["flags"], [])
        markdown = (self.root / "artifacts/release-comparisons/200.1/comparison.md").read_text()
        self.assertIn("fixed-rate load generator, not system capacity", markdown)

    def test_latency_and_throughput_flags_do_not_fail_the_command(self):
        self.source.write_bytes(module.encode(report(core=0.07, auth=0.3, rps=4)))
        self.assertEqual(self.run_report(self.path), 0)
        self.assertEqual(len(self.output()["flags"]), 3)

    def test_context_mismatch_never_claims_comparable_performance(self):
        self.path.write_bytes(archive(context={"cluster_uid": "other"}))
        self.assertEqual(self.run_report(self.path), 0)
        self.assertEqual(self.output()["status"], "not_comparable")
        self.assertEqual(self.output()["measurements"], {})

    def test_missing_reference_is_explicit_and_current_report_is_retained(self):
        self.assertEqual(self.run_report(), 0)
        self.assertEqual(self.output()["status"], "no_reference")
        self.assertTrue(
            (
                self.root / "artifacts/release-comparisons/200.1/current-report.json"
            ).exists()
        )

    def test_old_reports_without_throughput_never_become_zero_throughput(self):
        value = report("100.1", "c" * 40, NOW - 400)
        value["client"].pop("measured_seconds")
        value["client"].pop("achieved_rps")
        self.path.write_bytes(archive(value))
        self.assertEqual(self.run_report(self.path), 0)
        self.assertEqual(
            self.output()["measurements"]["achieved_rps"], {"status": "unavailable"}
        )

    def test_checksum_failure_retains_unavailable_report_and_does_not_modify_source(
        self,
    ):
        before = self.source.read_bytes()
        self.path.write_bytes(
            archive(mutate=lambda m: m.update(report_sha256="0" * 64))
        )
        self.assertEqual(self.run_report(self.path), 1)
        self.assertEqual(self.output()["reason"], "reference_checksum_mismatch")
        self.assertEqual(self.source.read_bytes(), before)

    def test_extra_secret_fields_are_not_republished(self):
        value = report()
        value["private"] = "fixture-secret-marker"
        self.source.write_bytes(module.encode(value))
        self.assertEqual(self.run_report(self.path), 0)
        for path in (self.root / "artifacts/release-comparisons/200.1").glob("*"):
            self.assertNotIn("fixture-secret-marker", path.read_text())

    def test_reference_scope_and_freshness_are_enforced(self):
        for changes in [
            {"namespace": "production"},
            {"version": "not-a-commit"},
            {"ended_at": at(NOW + 100)},
            {"started_at": at(NOW - 90000)},
            {"passed": False},
        ]:
            value = report("100.1", "c" * 40, NOW - 400)
            value.update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                module.unpack(archive(value), {}, ENV["GITHUB_REPOSITORY"], NOW)

    def test_repeated_run_cannot_overwrite_a_previous_report(self):
        self.assertEqual(self.run_report(), 0)
        before = self.output()
        with self.assertRaises(FileExistsError):
            self.run_report()
        self.assertEqual(self.output(), before)

    def test_manual_reference_is_rejected_in_actions_before_any_output(self):
        with self.assertRaises(ValueError):
            module.execute({**ENV, "GITHUB_ACTIONS": "true"}, self.path, now=NOW)
        self.assertFalse((self.root / "artifacts/release-comparisons").exists())

    def test_archive_path_traversal_and_duplicate_documents_are_rejected(self):
        for name in ["../payload", "/payload", "current-report.json"]:
            out = io.BytesIO(self.path.read_bytes())
            with zipfile.ZipFile(out, "a") as z:
                z.writestr(name, b"{}")
            with self.subTest(name=name), self.assertRaises(ValueError):
                module.unpack(out.getvalue(), {}, ENV["GITHUB_REPOSITORY"], NOW)

    def test_nonfinite_and_inconsistent_measurements_are_rejected(self):
        for key, bad in [
            ("requests", True),
            ("failures", -1),
            ("core_p95_seconds", float("nan")),
            ("error_ratio", 0.5),
            ("achieved_rps", 50),
        ]:
            value = report()
            value["client"][key] = bad
            with self.subTest(key=key), self.assertRaises(ValueError):
                module.sanitize(value, {}, NOW)


class GithubTests(unittest.TestCase):
    def test_api_credential_is_not_forwarded_to_signed_storage(self):
        client = module.Github("example/project", "fixture-api-token")
        calls = []

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                pass

            def read(self, _limit):
                return b"archive"

        def open_request(request, **_):
            calls.append(request)
            if len(calls) == 1:
                raise urllib.error.HTTPError(
                    request.full_url,
                    302,
                    "redirect",
                    {"Location": "https://storage.example.invalid/blob"},
                    None,
                )
            return Response()

        with patch.object(client.opener, "open", side_effect=open_request):
            self.assertEqual(
                client.get("/actions/artifacts/1/zip", archive=True), b"archive"
            )
        self.assertEqual(
            calls[0].get_header("Authorization"), "Bearer fixture-api-token"
        )
        self.assertIsNone(calls[1].get_header("Authorization"))

    def test_threshold_equality_is_not_a_regression(self):
        before = report()
        after = report()
        for key in ["core_p95_seconds", "auth_p95_seconds"]:
            after["client"][key] = before["client"][key] * 1.2
        after["client"]["achieved_rps"] = before["client"]["achieved_rps"] * 0.95
        self.assertEqual(module.compare(before, after, True)["flags"], [])

    def test_previous_run_selection_excludes_self_wrong_branch_and_expired_artifacts(
        self,
    ):
        client = module.Github("example/project", "fixture-token")
        runs = [
            {
                "id": 200,
                "conclusion": "success",
                "head_branch": "release/v2",
                "created_at": at(NOW - 100),
            },
            {
                "id": 150,
                "conclusion": "success",
                "head_branch": "dev",
                "created_at": at(NOW - 200),
            },
            {
                "id": 100,
                "conclusion": "success",
                "head_branch": "release/v1",
                "created_at": at(NOW - 400),
                "head_sha": "c" * 40,
            },
        ]

        def get(path, *_, **kwargs):
            if "workflows/" in path:
                return {"workflow_runs": runs}
            if path.endswith("/artifacts?per_page=100"):
                self.assertIn("/100/", path)
                return {
                    "artifacts": [
                        {
                            "id": 1,
                            "name": "staging-comparison-100-1",
                            "expired": False,
                            "size_in_bytes": 100,
                        }
                    ]
                }
            return archive()

        with patch.object(client, "get", side_effect=get):
            _, expected, source = client.previous("200", NOW)
        self.assertEqual(expected["run_id"], "100.1")
        self.assertEqual(source["workflow_run"], 100)
