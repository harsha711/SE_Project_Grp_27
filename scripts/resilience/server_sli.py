#!/usr/bin/env python3
"""Read absolute backend SLO evidence without changing staging or running load."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import urllib.parse
import urllib.request


FIELDS = {
    'WINDOW_SECONDS', 'MIN_REQUESTS', 'MAX_ERROR_RATIO',
    'BACKEND_CORE_MAX_P95_SECONDS', 'BACKEND_AUTH_MAX_P95_SECONDS',
    'FRONTEND_MAX_P95_SECONDS',
}
METRICS = {
    'request_rate': ('sli:request_rate:rate5m', 'core'),
    'error_ratio': ('sli:error_ratio:rate5m', 'core'),
    'core_p95_seconds': ('sli:latency_p95:rate5m', 'core'),
    'auth_p95_seconds': ('sli:latency_p95:rate5m', 'auth'),
}


def need(value, code):
    if not value:
        raise ValueError(code)


def policy(text):
    result = {}
    for line in text.splitlines():
        line = line.split('#', 1)[0].strip()
        if not line:
            continue
        match = re.fullmatch(r'([A-Z_0-9]+)=([0-9]+(?:\.[0-9]+)?)', line)
        need(match is not None, 'invalid_policy')
        key, value = match.groups()
        need(key in FIELDS and key not in result, 'invalid_policy')
        result[key] = float(value)
    need(set(result) == FIELDS and result['WINDOW_SECONDS'] == 300 and
         result['MIN_REQUESTS'] >= 1 and result['MIN_REQUESTS'].is_integer() and
         0 <= result['MAX_ERROR_RATIO'] <= 1 and
         all(math.isfinite(v) and v > 0 for k, v in result.items() if k != 'MAX_ERROR_RATIO'),
         'invalid_policy')
    return result


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args):
        return None


class Prometheus:
    def __init__(self, url):
        value = urllib.parse.urlsplit(url)
        need(value.scheme in ('http', 'https') and value.hostname and not value.username and
             not value.password and not value.query and not value.fragment and value.path in ('', '/'),
             'invalid_prometheus_url')
        self.url = url.rstrip('/')
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    def query(self, expression, at):
        query = urllib.parse.urlencode({'query': expression, 'time': at})
        with self.opener.open(self.url + '/api/v1/query?' + query, timeout=10) as response:
            data = response.read(1048577)
        need(len(data) <= 1048576, 'response_too_large')
        return json.loads(data)


def sample(payload, version, route_class, at):
    need(payload.get('status') == 'success' and not payload.get('warnings') and
         payload.get('data', {}).get('resultType') == 'vector', 'invalid_prometheus_result')
    values = payload['data'].get('result')
    need(isinstance(values, list) and len(values) == 1, 'missing_or_duplicate_series')
    value = values[0]
    labels = value.get('metric', {})
    need(all(labels.get(k) == expected for k, expected in {
        'namespace': 'staging', 'component': 'backend', 'version': version,
        'route_class': route_class,
    }.items()), 'wrong_metric_scope')
    timestamp, number = map(float, value['value'])
    need(math.isfinite(timestamp) and abs(timestamp - at) <= 0.001 and
         math.isfinite(number) and number >= 0, 'invalid_metric_value')
    return number


def iso(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat()


def assess_window(window, version, limits, query):
    need(isinstance(version, str) and re.fullmatch('[a-f0-9]{40}', version), 'invalid_version')
    start = datetime.fromisoformat(window['start'].replace('Z', '+00:00')).timestamp()
    end = datetime.fromisoformat(window['end'].replace('Z', '+00:00')).timestamp()
    need(math.isfinite(start) and math.isfinite(end) and start < end, 'invalid_client_window')
    records, errors = {}, {}
    for key, (metric, route_class) in METRICS.items():
        expression = (metric + '{namespace="staging",component="backend",version="' + version +
                      '",route_class="' + route_class + '"}')
        try:
            value = sample(query(expression, end), version, route_class, end)
            original = sample(query('timestamp(' + expression + ')', end), version, route_class, end)
            need(0 <= end - original <= 60, 'stale_recording_sample')
            records[key] = {'value': value, 'query': expression, 'recorded_at': iso(original),
                            'rolling_window_start': iso(original - limits['WINDOW_SECONDS']),
                            'rolling_window_end': iso(original)}
        except Exception as error:
            allowed = {'missing_or_duplicate_series', 'wrong_metric_scope', 'invalid_metric_value',
                       'invalid_prometheus_result', 'stale_recording_sample'}
            errors[key] = str(error) if isinstance(error, ValueError) and str(error) in allowed else 'query_failed'
    aligned = False
    if len(records) == len(METRICS):
        times = [datetime.fromisoformat(r['recorded_at']).timestamp() for r in records.values()]
        aligned = max(times) - min(times) <= 1
        if not aligned:
            errors['recording_alignment'] = 'inconsistent_rule_timestamps'
    complete = not errors and aligned
    checks = {}
    if complete:
        values = {k: v['value'] for k, v in records.items()}
        need(values['error_ratio'] <= 1, 'invalid_error_ratio')
        checks = {
            'enough_server_requests': values['request_rate'] * limits['WINDOW_SECONDS'] >= limits['MIN_REQUESTS'],
            'server_error_ratio_within_budget': values['error_ratio'] <= limits['MAX_ERROR_RATIO'],
            'core_p95_under_absolute_limit': values['core_p95_seconds'] < limits['BACKEND_CORE_MAX_P95_SECONDS'],
            'auth_p95_under_absolute_limit': values['auth_p95_seconds'] < limits['BACKEND_AUTH_MAX_P95_SECONDS'],
        }
    return {'client_window': {'start': window['start'], 'end': window['end'], 'seconds': end - start},
            'server_window_seconds': limits['WINDOW_SECONDS'], 'records': records, 'errors': errors,
            'evidence_complete': complete, 'checks': checks,
            'server_slo_pass': bool(complete and all(checks.values())),
            'short_client_window_overlaps_other_traffic': end - start < limits['WINDOW_SECONDS'],
            'client_failures_and_drops_remain_separate': True}


def supplement(report, version, limits, query):
    need(report.get('namespace') == 'staging', 'staging_report_required')
    windows = report.get('traffic', {})
    need(all(isinstance(windows.get(name), dict) for name in ('control', 'fault', 'recovery')),
         'complete_client_windows_required')
    result = {name: assess_window(windows[name], version, limits, query)
              for name in ('control', 'fault', 'recovery')}
    return {'schema_version': 1, 'namespace': 'staging', 'component': 'backend', 'version': version,
            'thresholds': limits, 'windows': result,
            'evidence_complete': all(w['evidence_complete'] for w in result.values()),
            'server_slo_pass': all(w['server_slo_pass'] for w in result.values()),
            'frontend_ingress_slo': 'not-measured-by-direct-service-traffic',
            'scope_limit': 'Matched backend routes only; connection failures and pre-route errors remain in client evidence.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--version', required=True)
    parser.add_argument('--policy', type=Path, default=Path(__file__).resolve().parents[2] / 'monitoring/slo-thresholds.conf')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    need(args.report.stat().st_size <= 10485760 and not args.output.exists(), 'invalid_input_or_output')
    raw = args.report.read_bytes()
    thresholds = args.policy.read_bytes()
    limits = policy(thresholds.decode())
    result = supplement(json.loads(raw), args.version, limits, Prometheus(os.environ.get('PROMETHEUS_URL', '')).query)
    result.update(source_report_sha256=hashlib.sha256(raw).hexdigest(), policy_sha256=hashlib.sha256(thresholds).hexdigest())
    with args.output.open('x') as handle:
        os.chmod(args.output, 0o600)
        json.dump(result, handle, indent=2)
    print('SLO supplement saved; inspect server and client verdicts separately')
    return 0 if result['evidence_complete'] else 1


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception:
        print('Server SLO evidence could not be verified', file=__import__('sys').stderr)
        raise SystemExit(2)
