#!/usr/bin/env python3
"""Run light traffic against the deployed staging candidate and enforce backend SLOs."""
from datetime import datetime, timezone
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/resilience'))
from server_sli import Prometheus, assess_window, need, policy  # noqa: E402


def identity(env):
    version = env.get('GITHUB_SHA', '')
    release = env.get('GITHUB_REF_NAME', '')
    run = env.get('GITHUB_RUN_ID', '') + '.' + env.get('GITHUB_RUN_ATTEMPT', '')
    need(re.fullmatch('[a-f0-9]{40}', version), 'invalid_version')
    need(re.fullmatch(r'release/[A-Za-z0-9][A-Za-z0-9._-]{0,62}', release), 'invalid_release')
    need(re.fullmatch(r'[1-9][0-9]{0,19}\.[1-9][0-9]{0,5}', run), 'invalid_run')
    need(env.get('TEST_EMAIL') and env.get('TEST_PASSWORD'), 'test_account_required')
    return dict(namespace='staging', check='staging-sli', version=version, release=release, run_id=run,
                execution='github-actions' if env.get('GITHUB_ACTIONS') == 'true' else 'manual-validation')


def resource(kind, name, namespace):
    result = subprocess.run(['kubectl', '--request-timeout=10s', 'get', kind, name,
                             '-n', namespace, '-o', 'json'], capture_output=True, timeout=15, check=True)
    need(len(result.stdout) <= 1048576, 'resource_too_large')
    return json.loads(result.stdout)


def service_url(service, port):
    spec = service['spec']
    address = ipaddress.ip_address(spec['clusterIP'])
    need(address.is_private and not address.is_loopback and
         spec.get('type', 'ClusterIP') == 'ClusterIP' and not spec.get('externalIPs') and
         any(p['port'] == port for p in spec['ports']), 'unsupported_service')
    return f'http://{f"[{address}]" if address.version == 6 else address}:{port}'


def snapshot(version, read=resource):
    deployment = read('deployment', 'backend', 'staging')
    service = read('service', 'backend', 'staging')
    spec, status = deployment['spec'], deployment['status']
    selector = {'app.kubernetes.io/name': 'howl2go', 'app.kubernetes.io/component': 'backend'}
    template = spec['template']
    need(service['metadata']['namespace'] == deployment['metadata']['namespace'] == 'staging' and
         service['spec']['selector'] == selector and
         all(template['metadata']['labels'].get(k) == v for k, v in selector.items()) and
         template['metadata']['labels'].get('version') == version and
         status.get('observedGeneration') == deployment['metadata']['generation'] and
         spec.get('replicas') == status.get('replicas') == status.get('updatedReplicas') == status.get('readyReplicas') ==
         status.get('availableReplicas') == 2, 'candidate_not_ready')
    backend = service_url(service, 4000)
    return {'deployment_uid': deployment['metadata']['uid'],
            'generation': deployment['metadata']['generation'], 'template': template,
            'service_uid': service['metadata']['uid'], 'backend_url': backend}


def client_measurement(data, limits):
    metrics = data.get('metrics', {})
    def number(metric, key):
        value = metrics.get(metric, {}).get('values', {}).get(key)
        need(isinstance(value, (int, float)) and not isinstance(value, bool) and
             math.isfinite(value) and value >= 0, 'invalid_client_measurement')
        return value
    requests = number('release_requests', 'count')
    failures = number('release_failures', 'count')
    dropped = number('dropped_iterations', 'count') if 'dropped_iterations' in metrics else 0
    core = number('release_latency{route_class:core}', 'p(95)') / 1000
    auth = number('release_latency{route_class:auth}', 'p(95)') / 1000
    operations = [number(f'release_requests{{operation:{name}}}', 'count') for name in ('cart', 'login', 'profile')]
    need(all(float(v).is_integer() for v in [requests, failures, dropped, *operations]) and
         failures <= requests and sum(operations) == requests, 'invalid_client_measurement')
    ratio = failures / requests if requests else 1
    checks = {'enough_requests': requests >= limits['MIN_REQUESTS'],
              'all_operations_measured': all(v > 0 for v in operations),
              'error_ratio_within_budget': ratio <= limits['MAX_ERROR_RATIO'],
              'core_p95_under_limit': core < limits['BACKEND_CORE_MAX_P95_SECONDS'],
              'auth_p95_under_limit': auth < limits['BACKEND_AUTH_MAX_P95_SECONDS'],
              'no_dropped_iterations': dropped == 0}
    return dict(requests=requests, failures=failures, error_ratio=ratio, dropped_iterations=dropped,
                core_p95_seconds=core, auth_p95_seconds=auth, checks=checks, passed=all(checks.values()))


def run_load(config, env, directory):
    child_env = {k: env[k] for k in ('PATH', 'HOME', 'TMPDIR') if k in env}
    child_env.update(TEST_EMAIL=env['TEST_EMAIL'], TEST_PASSWORD=env['TEST_PASSWORD'],
                     RELEASE_SLI_CONFIG=json.dumps(config), RELEASE_SLI_SUMMARY=str(directory / 'client.json'),
                     NO_PROXY='*', K6_NO_USAGE_REPORT='true')
    command = [env.get('K6_BIN', 'k6'), 'run', '--quiet', '--no-thresholds=false', '--summary-mode=compact']
    if env.get('RELEASE_CHECK_METRICS') == 'true':
        child_env.update(K6_PROMETHEUS_RW_SERVER_URL=config['prometheus_url'] + '/api/v1/write',
                         K6_PROMETHEUS_RW_TREND_STATS='p(95)', K6_PROMETHEUS_RW_STALE_MARKERS='false')
        command += ['--out', 'experimental-prometheus-rw']
    command += [str(ROOT / 'tests/k6/release-sli.js')]
    child = subprocess.Popen(command, env=child_env, cwd=ROOT, start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        return child.wait(timeout=config['seconds'] + 60)
    finally:
        if child.poll() is None:
            os.killpg(child.pid, signal.SIGTERM)
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()


def iso(at):
    return datetime.fromtimestamp(at, timezone.utc).isoformat()


def execute(env, read=resource, load=run_load, query=None, now=time.time):
    labels = identity(env)
    limits = policy((ROOT / 'monitoring/slo-thresholds.conf').read_text())
    before = snapshot(labels['version'], read)
    prom_url = service_url(read('service', 'monitoring-kube-prometheus-prometheus', 'monitoring'), 9090)
    output = ROOT / 'artifacts/release-checks' / labels['run_id']
    output.mkdir(parents=True, exist_ok=False)
    report = dict(schema_version=1, **labels, passed=False, reason='incomplete', stage='traffic', client=None, server=None)
    start = now()
    try:
        config = dict(**labels, backend_url=before['backend_url'], prometheus_url=prom_url,
                      seconds=int(limits['WINDOW_SECONDS']) + 60, limits=limits)
        status = load(config, env, output)
        end = now()
        report['stage'] = 'candidate_revalidation'
        need(end - start >= limits['WINDOW_SECONDS'] + 30, 'short_traffic_window')
        need(snapshot(labels['version'], read) == before, 'candidate_changed')
        report['stage'] = 'client_measurement'
        report['client'] = client_measurement(json.loads((output / 'client.json').read_text()), limits)
        report['stage'] = 'server_measurement'
        report['server'] = assess_window({'start': iso(start), 'end': iso(end)}, labels['version'], limits,
                                         query or Prometheus(prom_url).query)
        report['passed'] = status == 0 and report['client']['passed'] and report['server']['server_slo_pass']
        report['reason'] = 'passed' if report['passed'] else 'sli_failed'
        report['stage'] = 'complete'
    except Exception as error:
        allowed = {'short_traffic_window', 'candidate_changed', 'invalid_client_measurement'}
        report['reason'] = str(error) if isinstance(error, ValueError) and str(error) in allowed else 'collection_failed'
    finally:
        report.update(started_at=iso(start), ended_at=iso(now()))
        (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print('Staging SLI: ' + ('PASS' if report['passed'] else 'FAIL') + '; ' + report['reason'])
    return 0 if report['passed'] else 1


def interrupted(_signum, _frame):
    raise InterruptedError('stopped')


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    try:
        need(len(sys.argv) == 1, 'no_arguments_expected')
        raise SystemExit(execute(os.environ))
    except Exception:
        print('Staging SLI preflight failed; no passing verdict was produced', file=sys.stderr)
        raise SystemExit(1)
