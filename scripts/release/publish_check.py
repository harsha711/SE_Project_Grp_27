#!/usr/bin/env python3
"""Publish allowlisted staging check gauges and verify ingestion; never change a gate verdict."""
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from staging_common import identity as check_identity, resource, service_url, NoRedirect  # noqa: E402


def require(value):
    if not value:
        raise ValueError('invalid_check_result')


def labels(env):
    require(env.get('CHECK_OUTCOME') in ('success', 'failure'))
    name = env.get('CHECK_NAME', 'staging-sli')
    require(name in ('staging-sli', 'backend-pod-recovery'))
    return check_identity(env, name)


def number(value, maximum=None):
    require(isinstance(value, (float, int)) and not isinstance(value, bool) and
            math.isfinite(value) and value >= 0 and (maximum is None or value <= maximum))
    return value


def metrics(report, identity, outcome):
    require(all(report.get(k) == v for k, v in identity.items()) and type(report.get('passed')) is bool)
    require(not report['passed'] or outcome == 'success')
    client, server = report.get('client'), report.get('server')
    complete = isinstance(client, dict) and isinstance(server, dict) and server.get('evidence_complete') is True
    if identity['check'] == 'backend-pod-recovery':
        cleanup = report.get('cleanup')
        complete = complete and all(report.get(key) is True for key in
            ['delete_confirmed', 'load_stopped', 'lock_released']) and isinstance(cleanup, dict) and cleanup.get('verified') is True
        complete = complete and all(key in report for key in ['recovery_seconds', 'readiness_seconds', 'stable_seconds'])
        if complete:
            bounds = report['limits']
            complete = (0 < number(bounds['recovery_seconds']) and 0 < number(bounds['stable_seconds']) and
                        number(report['recovery_seconds']) <= bounds['recovery_seconds'] and
                        number(report['readiness_seconds']) <= bounds['recovery_seconds'] and
                        number(report['stable_seconds']) >= bounds['stable_seconds'])
    require(not report['passed'] or (complete and client.get('passed') is True and server.get('server_slo_pass') is True))
    result = {'release_check_passed': int(report['passed']), 'release_check_complete': int(complete)}
    for key in ['started_at', 'ended_at']:
        stamp = datetime.fromisoformat(report[key].replace('Z', '+00:00'))
        require(stamp.tzinfo is not None)
        result['release_check_' + ('started' if key == 'started_at' else 'finished') + '_seconds'] = number(stamp.timestamp())
    require(result['release_check_finished_seconds'] >= result['release_check_started_seconds'])
    if isinstance(client, dict):
        result['release_check_requests'] = number(client['requests'])
        result['release_check_error_ratio'] = number(client['error_ratio'], 1)
        result['release_check_core_p95_seconds'] = number(client['core_p95_seconds'])
        result['release_check_auth_p95_seconds'] = number(client['auth_p95_seconds'])
    if 'recovery_seconds' in report:
        result['release_check_recovery_seconds'] = number(report['recovery_seconds'])
    if identity['check'] == 'backend-pod-recovery':
        result['release_check_recovery_complete'] = int(complete)
        if 'readiness_seconds' in report:
            result['release_check_readiness_seconds'] = number(report['readiness_seconds'])
        observed = report.get('traffic_observed', {})
        if client is None and observed:
            requests = number(observed['requests'])
            failures = number(observed['failures'], requests)
            result['release_check_requests'] = requests
            if requests: result['release_check_error_ratio'] = failures / requests
        if client is not None or observed:
            result['release_check_dropped_iterations'] = number((client or observed)['dropped_iterations'])
    if 'fault_at' in report:
        result['release_check_fault_seconds'] = number(report['fault_at'])
    return result


def receiver():
    return service_url(resource('service', 'monitoring-kube-prometheus-prometheus', 'monitoring'),
                       9090, 'monitoring')


def verify(url, identity, values, started):
    selector = ','.join(f'{k}="{v}"' for k, v in sorted(identity.items()))
    expression = '{__name__=~"k6_release_check_.+",' + selector + '}'
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    for _ in range(5):
        with opener.open(url + '/api/v1/query?' + urllib.parse.urlencode({'query': expression}), timeout=5) as response:
            raw = response.read(1048577)
        require(len(raw) <= 1048576)
        data = json.loads(raw)
        require(data.get('status') == 'success' and not data.get('warnings') and
                data.get('data', {}).get('resultType') == 'vector')
        rows = data['data']['result']
        if len(rows) == len(values):
            # The sample timestamp identifies this publication, not an older run with the same labels.
            sample = opener.open(url + '/api/v1/query?' + urllib.parse.urlencode({
                'query': 'timestamp(label_replace(' + expression +
                         ',"published_metric","$1","__name__","(.+)"))'}), timeout=5)
            with sample:
                timestamp_data = json.loads(sample.read(1048576))
            require(timestamp_data.get('status') == 'success' and not timestamp_data.get('warnings') and
                    timestamp_data.get('data', {}).get('resultType') == 'vector')
            timestamps = timestamp_data['data']['result']
            observed = {row['metric'].get('__name__', ''): row for row in rows}
            if (set(observed) == {'k6_' + key for key in values} and
                {row['metric'].get('published_metric') for row in timestamps} == set(observed) and
                all(all(row['metric'].get(k) == v for k, v in identity.items()) and
                    math.isclose(float(row['value'][1]), values[name[3:]], rel_tol=1e-12, abs_tol=1e-9)
                    for name, row in observed.items()) and len(timestamps) == len(values) and
                all(all(row['metric'].get(k) == v for k, v in identity.items()) and
                    started - 1 <= float(row['value'][1]) <= time.time() + 1 for row in timestamps)):
                return
        time.sleep(1)
    raise ValueError('publication_not_observed')


def main(env):
    identity = labels(env)
    directory = ROOT / 'artifacts/release-checks' / identity['run_id']
    if identity['check'] != 'staging-sli':
        directory /= identity['check']
    path = directory / 'report.json'
    if path.exists():
        require(path.stat().st_size <= 1048576)
        report = json.loads(path.read_text())
    else:
        require(env['CHECK_OUTCOME'] == 'failure')
        stamp = datetime.now(timezone.utc).isoformat()
        report = dict(identity, passed=False, client=None, server=None, started_at=stamp, ended_at=stamp)
    values = metrics(report, identity, env['CHECK_OUTCOME'])
    url = receiver()
    directory.mkdir(parents=True, exist_ok=True)
    payload = directory / 'publication-metrics.json'
    payload.write_text(json.dumps({'labels': identity, 'metrics': values}))
    started = time.time()
    receipt = {'published': False, 'reason': 'publication_failed'}
    try:
        child_env = {k: env[k] for k in ('PATH', 'HOME', 'TMPDIR') if k in env}
        child_env.update(RELEASE_CHECK_METRICS_FILE=str(payload),
            K6_NO_USAGE_REPORT='true',
            K6_PROMETHEUS_RW_SERVER_URL=url + '/api/v1/write', K6_PROMETHEUS_RW_STALE_MARKERS='false')
        subprocess.run([env.get('K6_BIN', 'k6'), 'run', '--quiet', '--out', 'experimental-prometheus-rw',
            str(ROOT / 'tests/k6/publish-check.js')], env=child_env, timeout=30,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        verify(url, identity, values, started)
        receipt.update(published=True, reason='observed_in_prometheus')
    finally:
        (directory / 'publication.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print('Staging check result observed in Prometheus')


if __name__ == '__main__':
    try:
        main(os.environ)
    except Exception:
        print('::warning::Staging check metrics were not verified in Prometheus; inspect retained artifacts')
        raise SystemExit(1)
