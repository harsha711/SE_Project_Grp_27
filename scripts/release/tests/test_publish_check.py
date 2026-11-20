import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location('publish_check', ROOT / 'scripts/release/publish_check.py')
publish = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publish)
ENV = dict(GITHUB_SHA='a' * 40, GITHUB_REF_NAME='release/v1.0.0', GITHUB_RUN_ID='123',
           GITHUB_RUN_ATTEMPT='1', CHECK_OUTCOME='success')


def report(passed=True):
    return dict(publish.labels(ENV), passed=passed, started_at='2026-11-19T00:00:00+00:00',
        ended_at='2026-11-19T00:06:00+00:00',
        client=dict(passed=passed, requests=1800, error_ratio=0 if passed else 0.1,
                    core_p95_seconds=0.05, auth_p95_seconds=0.2),
        server=dict(evidence_complete=True, server_slo_pass=passed))


class PublicationTests(unittest.TestCase):
    def test_healthy_and_failed_verdicts_are_distinct(self):
        for passed in [True, False]:
            values = publish.metrics(report(passed), publish.labels(ENV), 'success' if passed else 'failure')
            self.assertEqual(values['release_check_passed'], int(passed))
            self.assertEqual(values['release_check_complete'], 1)
            self.assertEqual(values['release_check_requests'], 1800)

    def test_incomplete_is_not_a_healthy_zero(self):
        value = report(False)
        value.update(client=None, server=None)
        values = publish.metrics(value, publish.labels(ENV), 'failure')
        self.assertEqual(values['release_check_complete'], 0)
        self.assertNotIn('release_check_error_ratio', values)
        self.assertNotIn('release_check_recovery_seconds', values)

    def test_inconsistent_pass_and_failed_workflow_are_rejected(self):
        value = report()
        with self.assertRaises(ValueError): publish.metrics(value, publish.labels(ENV), 'failure')
        value['server']['server_slo_pass'] = False
        with self.assertRaises(ValueError): publish.metrics(value, publish.labels(ENV), 'success')

    def test_wrong_scope_and_nonfinite_results_are_rejected(self):
        for field, value in [('namespace', 'production'), ('run_id', 'old'), ('version', 'b' * 40)]:
            bad = report()
            bad[field] = value
            with self.assertRaises(ValueError): publish.metrics(bad, publish.labels(ENV), 'success')
        for value in [-1, float('nan'), float('inf'), True, None]:
            bad = report()
            bad['client']['error_ratio'] = value
            with self.assertRaises(ValueError): publish.metrics(bad, publish.labels(ENV), 'success')

    def test_fault_and_recovery_are_only_published_when_provided(self):
        value = report()
        value.update(fault_at=1795046400, recovery_seconds=8)
        values = publish.metrics(value, publish.labels(ENV), 'success')
        self.assertEqual(values['release_check_fault_seconds'], 1795046400)
        self.assertEqual(values['release_check_recovery_seconds'], 8)

    def test_recovery_identity_is_separate_and_rejects_arbitrary_paths(self):
        labels = publish.labels({**ENV, 'CHECK_NAME': 'backend-pod-recovery'})
        self.assertEqual(labels['check'], 'backend-pod-recovery')
        for name in ['../staging-sli', '', 'production', 'unknown']:
            with self.subTest(name=name), self.assertRaises(ValueError):
                publish.labels({**ENV, 'CHECK_NAME': name})

    def test_recovery_pass_requires_complete_recovery_and_cleanup(self):
        labels = publish.labels({**ENV, 'CHECK_NAME': 'backend-pod-recovery'})
        value = report(); value.update(labels)
        with self.assertRaises(ValueError): publish.metrics(value, labels, 'success')
        value.update(delete_confirmed=True, load_stopped=True, lock_released=True,
                     cleanup={'verified': True}, recovery_seconds=8, readiness_seconds=5, stable_seconds=30,
                     limits={'recovery_seconds': 180, 'stable_seconds': 30})
        value['client']['dropped_iterations'] = 0
        metrics = publish.metrics(value, labels, 'success')
        self.assertEqual(metrics['release_check_recovery_seconds'], 8)
        self.assertEqual(metrics['release_check_readiness_seconds'], 5)
        self.assertEqual(metrics['release_check_recovery_complete'], 1)
        value['cleanup']['verified'] = False
        with self.assertRaises(ValueError): publish.metrics(value, labels, 'success')

    def test_failed_recovery_retains_observed_counts_without_fake_latency(self):
        labels = publish.labels({**ENV, 'CHECK_NAME': 'backend-pod-recovery'})
        value = {**report(False), **labels, 'client': None, 'server': None,
                 'traffic_observed': {'requests': 400, 'failures': 4, 'dropped_iterations': 0}}
        metrics = publish.metrics(value, labels, 'failure')
        self.assertEqual(metrics['release_check_requests'], 400)
        self.assertEqual(metrics['release_check_error_ratio'], 0.01)
        self.assertEqual(metrics['release_check_complete'], 0)
        self.assertNotIn('release_check_core_p95_seconds', metrics)

    def test_publication_failure_keeps_original_verdict_and_receipt(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(publish, 'ROOT', Path(directory)):
            path = Path(directory) / 'artifacts/release-checks/123.1'
            path.mkdir(parents=True)
            source = path / 'report.json'
            source.write_text(json.dumps(report(False)))
            before = source.read_bytes()
            with patch.object(publish, 'receiver', return_value='http://10.43.0.10:9090'), \
                 patch.object(publish.subprocess, 'run'), patch.object(publish, 'verify', side_effect=ValueError):
                with self.assertRaises(ValueError): publish.main(dict(ENV, CHECK_OUTCOME='failure'))
            self.assertEqual(source.read_bytes(), before)
            self.assertFalse(json.loads((path / 'publication.json').read_text())['published'])

    def test_missing_failed_report_emits_incomplete_but_missing_success_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(publish, 'ROOT', Path(directory)), \
             patch.object(publish, 'receiver', return_value='http://10.43.0.10:9090'), \
             patch.object(publish.subprocess, 'run'), patch.object(publish, 'verify'):
            with self.assertRaises(ValueError): publish.main(ENV)
            publish.main(dict(ENV, CHECK_OUTCOME='failure'))
            value = json.loads((Path(directory) / 'artifacts/release-checks/123.1/publication-metrics.json').read_text())
            self.assertEqual(value['metrics']['release_check_passed'], 0)
            self.assertEqual(value['metrics']['release_check_complete'], 0)

    def test_internal_receiver_and_dashboard_contract(self):
        values = (ROOT / 'monitoring/helm/values.yaml').read_text()
        self.assertIn('enableRemoteWriteReceiver: true', values)
        dashboard = json.loads((ROOT / 'monitoring/dashboards/staging-release-checks.json').read_text())
        self.assertEqual(dashboard['uid'], 'howl2go-staging-release-checks')
        for panel in dashboard['panels']:
            for target in panel['targets']:
                self.assertIn('namespace="staging"', target['expr'])
                self.assertNotIn('or vector(0)', target['expr'])
        self.assertFalse(dashboard.get('annotations', {}).get('list'))
        self.assertFalse(any('Recovery' in panel['title'] for panel in dashboard['panels']))

    def test_readback_requires_every_current_gauge_with_matching_scope(self):
        identity = publish.labels(ENV)
        values = {'release_check_passed': 0, 'release_check_complete': 1}
        def response(timestamp=False, missing=False, stale=False, wrong_scope=False):
            rows = [{'metric': dict(identity, __name__='k6_' + name),
                     'value': [1000, str(800 if stale else 1000 if timestamp else value)]}
                    for name, value in values.items()]
            if timestamp:
                for row in rows: row['metric']['published_metric'] = row['metric'].pop('__name__')
            if missing: rows.pop()
            if wrong_scope: rows[0]['metric']['namespace'] = 'production'
            return io.BytesIO(json.dumps({'status': 'success', 'data': {
                'resultType': 'vector', 'result': rows}}).encode())
        class Opener:
            calls = 0
            def __init__(self, **options): self.options = options
            def open(self, url, timeout=None):
                self.calls += 1
                return response(timestamp='timestamp%28' in url, **self.options)
        with patch.object(publish.urllib.request, 'build_opener', return_value=Opener()), \
             patch.object(publish.time, 'time', return_value=1001):
            publish.verify('http://fixture', identity, values, 1000)
        for options in [{'missing': True}, {'stale': True}, {'wrong_scope': True}]:
            with patch.object(publish.urllib.request, 'build_opener', return_value=Opener(**options)), \
                 patch.object(publish.time, 'time', return_value=1001), patch.object(publish.time, 'sleep'):
                with self.assertRaises(ValueError): publish.verify('http://fixture', identity, values, 1000)


if __name__ == '__main__': unittest.main()
