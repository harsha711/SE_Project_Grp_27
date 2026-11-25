import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'staging_sli.py'
spec = importlib.util.spec_from_file_location('staging_sli', SCRIPT)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)
LIMITS_TEXT = (gate.ROOT / 'monitoring/slo-thresholds.conf').read_text()
LIMITS = gate.policy(LIMITS_TEXT)
ENV = dict(GITHUB_SHA='a' * 40, GITHUB_REF_NAME='release/v1.0.0', GITHUB_RUN_ID='123',
           GITHUB_RUN_ATTEMPT='1', TEST_EMAIL='fixture@example.com', TEST_PASSWORD='fixture-only')


def measurement():
    values = {'release_requests': {'count': 1800}, 'release_failures': {'count': 0},
              'release_latency{route_class:core}': {'p(95)': 50},
              'release_latency{route_class:auth}': {'p(95)': 200}}
    for operation, count in [('cart', 1440), ('login', 180), ('profile', 180)]:
        values[f'release_requests{{operation:{operation}}}'] = {'count': count}
    return {'metrics': {key: {'values': value} for key, value in values.items()}}


def read(kind, name, namespace):
    selector = {'app.kubernetes.io/name': 'howl2go', 'app.kubernetes.io/component': 'backend'}
    metadata = dict(namespace=namespace, uid=name, generation=1)
    if kind == 'service':
        return {'metadata': metadata, 'spec': dict(clusterIP='10.43.0.10', selector=selector,
                ports=[{'port': 4000 if namespace == 'staging' else 9090}])}
    return {'metadata': metadata, 'spec': {'replicas': 2, 'template': {
        'metadata': {'labels': dict(selector, version=ENV['GITHUB_SHA'])},
        'spec': {'containers': [{'name': 'backend', 'image': 'registry/backend:' + ENV['GITHUB_SHA']}]}}},
        'status': dict(observedGeneration=1, replicas=2, updatedReplicas=2, readyReplicas=2, availableReplicas=2)}


def query(expression, at):
    auth = 'route_class="auth"' in expression
    value = at - 10 if expression.startswith('timestamp(') else (
        5 if 'request_rate' in expression else 0 if 'error_ratio' in expression else 0.2 if auth else 0.05)
    return {'status': 'success', 'data': {'resultType': 'vector', 'result': [{
        'metric': dict(namespace='staging', component='backend', version=ENV['GITHUB_SHA'],
                       route_class='auth' if auth else 'core'), 'value': [at, str(value)]}]}}


class GateTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        (root / 'monitoring').mkdir()
        (root / 'monitoring/slo-thresholds.conf').write_text(LIMITS_TEXT)
        self.root = root
        self.patch = patch.object(gate, 'ROOT', root)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def load(self, _config, _env, directory):
        (directory / 'client.json').write_text(json.dumps(measurement()))
        return 0

    def run_gate(self, **kwargs):
        return gate.execute(ENV, read=read, load=self.load, query=query,
                            now=iter([1700000000, 1700000360, 1700000361]).__next__, **kwargs)

    def report(self):
        return json.loads((self.root / 'artifacts/release-checks/123.1/report.json').read_text())

    def test_healthy_candidate_passes_and_report_has_no_credentials(self):
        self.assertEqual(self.run_gate(), 0)
        self.assertTrue(self.report()['passed'])
        self.assertNotIn(ENV['TEST_PASSWORD'], json.dumps(self.report()))
        self.assertTrue(self.report()['client']['checks']['no_dropped_iterations'])

    def test_throughput_uses_finite_elapsed_time_and_missing_timing_is_unknown(self):
        data = measurement()
        value = gate.client_measurement(data, LIMITS)
        self.assertIsNone(value['measured_seconds'])
        self.assertIsNone(value['achieved_rps'])
        data['metrics']['release_elapsed_ms'] = {'values': {'max': 360000}}
        value = gate.client_measurement(data, LIMITS)
        self.assertEqual(value['measured_seconds'], 360)
        self.assertEqual(value['achieved_rps'], 5)
        for bad in [True, -1, float('nan'), float('inf')]:
            data['metrics']['release_elapsed_ms']['values']['max'] = bad
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                gate.client_measurement(data, LIMITS)

    def test_policy_window_is_exactly_five_minutes(self):
        seen = []
        def load(config, env, directory):
            seen.append(config['seconds'])
            return self.load(config, env, directory)
        self.assertEqual(gate.execute(ENV, read, load, query,
            iter([1700000000, 1700000300, 1700000301]).__next__), 0)
        self.assertEqual(seen, [300])
        self.assertTrue(self.report()['passed'])

    def test_shared_identity_accepts_a_distinct_check_name(self):
        self.assertEqual(gate.identity(ENV, 'backend-pod-recovery')['check'], 'backend-pod-recovery')
        with self.assertRaises(ValueError): gate.identity(ENV, 'unsafe/name')

    def test_bad_server_slo_fails_even_with_healthy_client(self):
        def bad(expression, at):
            result = query(expression, at)
            if 'error_ratio' in expression and not expression.startswith('timestamp('):
                result['data']['result'][0]['value'][1] = '0.1'
            return result
        self.assertEqual(gate.execute(ENV, read, self.load, bad,
            iter([1700000000, 1700000360, 1700000361]).__next__), 1)
        self.assertFalse(self.report()['server']['server_slo_pass'])

    def test_missing_server_evidence_fails(self):
        self.assertEqual(gate.execute(ENV, read, self.load, lambda *_: {},
            iter([1700000000, 1700000360, 1700000361]).__next__), 1)
        self.assertFalse(self.report()['server']['evidence_complete'])

    def test_client_failure_and_latency_boundary_fail(self):
        for key, field, value in [('release_failures', 'count', 50),
                                  ('release_latency{route_class:core}', 'p(95)', 300),
                                  ('release_latency{route_class:auth}', 'p(95)', 1000),
                                  ('release_requests{operation:login}', 'count', 0)]:
            data = measurement()
            data['metrics'][key]['values'][field] = value
            if key.startswith('release_requests{'):
                data['metrics']['release_requests']['values']['count'] = sum(
                    data['metrics'][f'release_requests{{operation:{name}}}']['values']['count']
                    for name in ('cart', 'login', 'profile'))
            self.assertFalse(gate.client_measurement(data, LIMITS)['passed'])

    def test_missing_and_nonfinite_client_measurements_are_rejected(self):
        for value in [None, -1, float('nan'), float('inf'), True]:
            data = measurement()
            data['metrics']['release_requests']['values']['count'] = value
            with self.assertRaises(ValueError): gate.client_measurement(data, LIMITS)

    def test_dropped_iterations_are_not_ignored(self):
        data = measurement()
        data['metrics']['dropped_iterations'] = {'values': {'count': 1}}
        self.assertFalse(gate.client_measurement(data, LIMITS)['passed'])

    def test_unsafe_identity_never_reads_cluster_or_creates_output(self):
        for key, value in [('GITHUB_SHA', 'dev'), ('GITHUB_REF_NAME', 'main'),
                           ('GITHUB_RUN_ID', '../escape'), ('TEST_PASSWORD', '')]:
            env = dict(ENV, **{key: value})
            with self.assertRaises(ValueError):
                gate.execute(env, read=lambda *_: self.fail('unexpected cluster read'))
        self.assertFalse((self.root / 'artifacts').exists())

    def test_wrong_namespace_or_unready_candidate_never_starts_load(self):
        for case in ['namespace', 'ready', 'version', 'selector']:
            def unsafe(kind, name, namespace):
                item = read(kind, name, namespace)
                if kind == 'deployment':
                    if case == 'namespace': item['metadata']['namespace'] = 'production'
                    if case == 'ready': item['status']['readyReplicas'] = 1
                    if case == 'version': item['spec']['template']['metadata']['labels']['version'] = 'b' * 40
                if kind == 'service' and name == 'backend' and case == 'selector': item['spec']['selector']['slot'] = 'blue'
                return item
            with self.assertRaises(ValueError):
                gate.execute(ENV, unsafe, lambda *_: self.fail('unexpected load'))
        self.assertFalse((self.root / 'artifacts').exists())

    def test_declared_replica_count_is_respected(self):
        for replicas in [1, 2, 3]:
            def scaled(kind, name, namespace):
                item = read(kind, name, namespace)
                if kind == 'deployment':
                    item['spec']['replicas'] = replicas
                    for key in ['replicas', 'updatedReplicas', 'readyReplicas', 'availableReplicas']:
                        item['status'][key] = replicas
                return item
            self.assertEqual(gate.snapshot(ENV['GITHUB_SHA'], scaled)['desired_replicas'], replicas)
            def incomplete(kind, name, namespace):
                item = scaled(kind, name, namespace)
                if kind == 'deployment': item['status']['readyReplicas'] = replicas - 1
                return item
            with self.assertRaises(ValueError): gate.snapshot(ENV['GITHUB_SHA'], incomplete)

    def test_preflight_prints_only_allowlisted_reason(self):
        output = io.StringIO()
        with patch('sys.stderr', output):
            self.assertEqual(gate.main(dict(ENV, GITHUB_SHA='private-invalid-value')), 1)
        self.assertIn('invalid_version', output.getvalue())
        self.assertNotIn('private-invalid-value', output.getvalue())
        self.assertNotIn(ENV['TEST_PASSWORD'], output.getvalue())
        self.assertEqual(gate.refusal_code(ValueError('private server response')), 'collection_failed')

    def test_external_services_are_rejected(self):
        for mutate in [lambda s: s.update(clusterIP='8.8.8.8'), lambda s: s.update(type='LoadBalancer'),
                       lambda s: s.update(externalIPs=['8.8.8.8'])]:
            service = read('service', 'backend', 'staging')
            mutate(service['spec'])
            with self.assertRaises(ValueError): gate.service_url(service, 4000)

    def test_candidate_changes_fail_and_partial_evidence_remains(self):
        calls = 0
        def changed(kind, name, namespace):
            nonlocal calls
            value = read(kind, name, namespace)
            if kind == 'deployment':
                calls += 1
                if calls == 2: value['metadata']['uid'] = 'replacement'
            return value
        self.assertEqual(gate.execute(ENV, changed, self.load, query,
            iter([1700000000, 1700000360, 1700000361]).__next__), 1)
        self.assertEqual(self.report()['reason'], 'candidate_changed')

    def test_interruption_is_failed_and_preserves_report(self):
        def stopped(*_): raise InterruptedError('private runtime error')
        self.assertEqual(gate.execute(ENV, read, stopped, query,
            iter([1700000000, 1700000001]).__next__), 1)
        self.assertFalse(self.report()['passed'])
        self.assertNotIn('private runtime error', json.dumps(self.report()))

    def test_repeated_run_cannot_reuse_passing_report(self):
        self.assertEqual(self.run_gate(), 0)
        with self.assertRaises(FileExistsError): self.run_gate()

    def test_short_window_fails(self):
        self.assertEqual(gate.execute(ENV, read, self.load, query,
            iter([1700000000, 1700000010, 1700000011]).__next__), 1)
        self.assertEqual(self.report()['reason'], 'short_traffic_window')

    def test_timeout_terminates_owned_load(self):
        class Child:
            pid = 12345
            waits = 0
            def wait(self, timeout=None):
                self.waits += 1
                if self.waits == 1: raise subprocess.TimeoutExpired('k6', timeout)
                return -15
            def poll(self): return None
        child = Child()
        with patch.object(gate.subprocess, 'Popen', return_value=child), patch.object(gate.os, 'killpg', create=True) as kill:
            with self.assertRaises(subprocess.TimeoutExpired):
                gate.run_load({'seconds': 360}, ENV, self.root)
        kill.assert_called_once_with(child.pid, gate.signal.SIGTERM)


if __name__ == '__main__': unittest.main()
