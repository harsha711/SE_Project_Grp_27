import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server_sli as sli


VERSION = 'a' * 40
POLICY = '''WINDOW_SECONDS=300
MIN_REQUESTS=100
MAX_ERROR_RATIO=0.01
BACKEND_CORE_MAX_P95_SECONDS=0.3
BACKEND_AUTH_MAX_P95_SECONDS=1
FRONTEND_MAX_P95_SECONDS=0.5
'''
WINDOW = {'start': '2026-11-16T04:00:00Z', 'end': '2026-11-16T04:05:00Z'}


def response(expression, at):
    route = 'auth' if 'route_class="auth"' in expression else 'core'
    number = at - 15 if expression.startswith('timestamp(') else (
        10 if 'request_rate' in expression else 0 if 'error_ratio' in expression else 0.4 if route == 'auth' else 0.05)
    return {'status': 'success', 'data': {'resultType': 'vector', 'result': [{
        'metric': {'namespace': 'staging', 'component': 'backend', 'version': VERSION, 'route_class': route},
        'value': [at, str(number)],
    }]}}


class SliTests(unittest.TestCase):
    def setUp(self):
        self.policy = sli.policy(POLICY)

    def test_healthy_server_metrics_pass_absolute_limits_with_original_recording_windows(self):
        value = sli.assess_window(WINDOW, VERSION, self.policy, response)
        self.assertTrue(value['server_slo_pass']); self.assertTrue(value['evidence_complete'])
        record = value['records']['core_p95_seconds']
        self.assertEqual(record['recorded_at'], '2026-11-16T04:04:45+00:00')
        self.assertEqual(record['rolling_window_start'], '2026-11-16T03:59:45+00:00')

    def test_short_fault_window_is_not_presented_as_an_isolated_five_minute_server_window(self):
        value = sli.assess_window({**WINDOW, 'start': '2026-11-16T04:04:40Z'}, VERSION, self.policy, response)
        self.assertTrue(value['short_client_window_overlaps_other_traffic'])
        self.assertEqual(value['client_window']['seconds'], 20)
        self.assertEqual(value['server_window_seconds'], 300)

    def test_exact_latency_limit_fails_while_auth_has_its_own_limit(self):
        def query(expression, at):
            value = response(expression, at)
            if 'latency' in expression and 'core' in expression and not expression.startswith('timestamp('):
                value['data']['result'][0]['value'][1] = '0.3'
            return value
        value = sli.assess_window(WINDOW, VERSION, self.policy, query)
        self.assertTrue(value['evidence_complete']); self.assertFalse(value['server_slo_pass'])
        self.assertFalse(value['checks']['core_p95_under_absolute_limit'])
        self.assertTrue(value['checks']['auth_p95_under_absolute_limit'])

    def test_error_ratio_and_request_count_are_independent_required_checks(self):
        for metric, number, key in [('error_ratio', '0.02', 'server_error_ratio_within_budget'),
                                    ('request_rate', '0.1', 'enough_server_requests')]:
            def query(expression, at):
                value = response(expression, at)
                if metric in expression and not expression.startswith('timestamp('):
                    value['data']['result'][0]['value'][1] = number
                return value
            value = sli.assess_window(WINDOW, VERSION, self.policy, query)
            self.assertTrue(value['evidence_complete']); self.assertFalse(value['checks'][key])

    def test_missing_duplicate_and_wrong_scope_are_incomplete_not_zero_or_pass(self):
        for mode in ['missing', 'duplicate', 'namespace', 'version']:
            def query(expression, at):
                value = response(expression, at); rows = value['data']['result']
                if mode == 'missing': rows.clear()
                elif mode == 'duplicate': rows.append(copy.deepcopy(rows[0]))
                else: rows[0]['metric'][mode] = 'wrong'
                return value
            with self.subTest(mode=mode):
                value = sli.assess_window(WINDOW, VERSION, self.policy, query)
                self.assertFalse(value['evidence_complete']); self.assertFalse(value['server_slo_pass'])
                self.assertEqual(value['checks'], {}); self.assertEqual(value['records'], {})

    def test_nonfinite_negative_and_stale_samples_are_incomplete(self):
        for number in ['NaN', '+Inf', '-1', '-Inf']:
            def query(expression, at):
                value = response(expression, at); value['data']['result'][0]['value'][1] = number; return value
            self.assertFalse(sli.assess_window(WINDOW, VERSION, self.policy, query)['evidence_complete'])
        def stale(expression, at):
            value = response(expression, at)
            if expression.startswith('timestamp('): value['data']['result'][0]['value'][1] = str(at - 61)
            return value
        self.assertFalse(sli.assess_window(WINDOW, VERSION, self.policy, stale)['evidence_complete'])

    def test_query_failures_are_allowlisted_without_exposing_error_details(self):
        def broken(*_args): raise RuntimeError('private connection detail')
        value = sli.assess_window(WINDOW, VERSION, self.policy, broken)
        self.assertEqual(set(value['errors'].values()), {'query_failed'})
        self.assertNotIn('private', str(value))

    def test_misaligned_recording_rules_do_not_certify_a_combined_window(self):
        def query(expression, at):
            value = response(expression, at)
            if expression.startswith('timestamp(') and 'auth' in expression:
                value['data']['result'][0]['value'][1] = str(at - 30)
            return value
        value = sli.assess_window(WINDOW, VERSION, self.policy, query)
        self.assertFalse(value['evidence_complete']); self.assertIn('recording_alignment', value['errors'])

    def test_scope_and_missing_client_windows_fail_before_query(self):
        for report in [{'namespace': 'production'}, {'namespace': 'staging', 'traffic': {}}]:
            with self.assertRaises(ValueError): sli.supplement(report, VERSION, self.policy, response)
        for version in ['bad', VERSION + '"}']:
            with self.assertRaises(ValueError): sli.assess_window(WINDOW, version, self.policy, response)

    def test_policy_parser_never_evaluates_shell_and_rejects_duplicate_or_missing_keys(self):
        for text in [POLICY + 'WINDOW_SECONDS=300\n', POLICY.replace('MIN_REQUESTS=100\n', ''),
                     POLICY.replace('300', '$(touch x)'), POLICY.replace('300', '0')]:
            with self.subTest(text=text), self.assertRaises(ValueError): sli.policy(text)

    def test_prometheus_url_refuses_credentials_redirect_paths_and_unsupported_schemes(self):
        for url in ['file:///etc/passwd', 'http://user:password@localhost', 'http://localhost/private',
                    'http://localhost/?token=private', '']:
            with self.assertRaises(ValueError): sli.Prometheus(url)

    def test_complete_supplement_retains_frontend_and_client_scope_limits(self):
        value = sli.supplement({'namespace': 'staging', 'traffic': dict.fromkeys(['control', 'fault', 'recovery'], WINDOW)},
                               VERSION, self.policy, response)
        self.assertTrue(value['server_slo_pass'])
        self.assertEqual(value['frontend_ingress_slo'], 'not-measured-by-direct-service-traffic')
        self.assertTrue(all(w['client_failures_and_drops_remain_separate'] for w in value['windows'].values()))


if __name__ == '__main__':
    unittest.main()
