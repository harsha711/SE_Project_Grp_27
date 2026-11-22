#!/usr/bin/env python3
"""Run light traffic against the deployed staging candidate and enforce backend SLOs."""
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from staging_common import identity, resource, service_url  # noqa: E402
sys.path.insert(0, str(ROOT / 'scripts/resilience'))
from server_sli import Prometheus, assess_window, need, policy  # noqa: E402


def snapshot(version, read=resource):
    deployment = read('deployment', 'backend', 'staging')
    service = read('service', 'backend', 'staging')
    spec, status = deployment['spec'], deployment['status']
    selector = {'app.kubernetes.io/name': 'howl2go', 'app.kubernetes.io/component': 'backend'}
    template = spec['template']
    desired = spec.get('replicas')
    need(type(desired) is int and desired > 0, 'candidate_not_ready')
    need(service['metadata']['namespace'] == deployment['metadata']['namespace'] == 'staging' and
         service['spec']['selector'] == selector and
         all(template['metadata']['labels'].get(k) == v for k, v in selector.items()) and
         template['metadata']['labels'].get('version') == version and
         status.get('observedGeneration') == deployment['metadata']['generation'] and
         desired == status.get('replicas') == status.get('updatedReplicas') == status.get('readyReplicas') ==
         status.get('availableReplicas') == desired, 'candidate_not_ready')
    backend = service_url(service, 4000, 'staging')
    return {'deployment_uid': deployment['metadata']['uid'],
            'generation': deployment['metadata']['generation'], 'desired_replicas': desired, 'template': template,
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
    elapsed = metrics.get('release_elapsed_ms', {}).get('values', {}).get('max')
    if elapsed is not None:
        need(type(elapsed) in (int, float) and math.isfinite(elapsed) and elapsed >= 0, 'invalid_client_measurement')
    seconds = max(limits['WINDOW_SECONDS'], elapsed / 1000) if elapsed is not None else None
    return dict(requests=requests, failures=failures, error_ratio=ratio, dropped_iterations=dropped,
                core_p95_seconds=core, auth_p95_seconds=auth, checks=checks, passed=all(checks.values()),
                measured_seconds=seconds, achieved_rps=requests / seconds if seconds else None)


def start_load(config, env, directory, *, points_path=None):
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
    if points_path is not None:
        command[-1:-1] = ['--out', 'json=' + str(points_path)]
    return subprocess.Popen(command, env=child_env, cwd=ROOT, start_new_session=True,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def stop_load(child):
    if child.poll() is None:
        try:
            os.killpg(child.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait(timeout=5)
    return child.poll() is not None


def run_load(config, env, directory):
    child = start_load(config, env, directory)
    try:
        return child.wait(timeout=config['seconds'] + 60)
    finally:
        stop_load(child)


def iso(at):
    return datetime.fromtimestamp(at, timezone.utc).isoformat()


def execute(env, read=resource, load=run_load, query=None, now=time.time):
    labels = identity(env)
    need(env.get('TEST_EMAIL') and env.get('TEST_PASSWORD'), 'test_account_required')
    limits = policy((ROOT / 'monitoring/slo-thresholds.conf').read_text())
    before = snapshot(labels['version'], read)
    prom_url = service_url(read('service', 'monitoring-kube-prometheus-prometheus', 'monitoring'), 9090, 'monitoring')
    output = ROOT / 'artifacts/release-checks' / labels['run_id']
    output.mkdir(parents=True, exist_ok=False)
    report = dict(schema_version=1, **labels, passed=False, reason='incomplete', stage='traffic', client=None, server=None)
    start = now()
    try:
        config = dict(**labels, backend_url=before['backend_url'], prometheus_url=prom_url,
                      seconds=int(limits['WINDOW_SECONDS']), limits=limits)
        status = load(config, env, output)
        report['load_exit_code'] = status
        end = now()
        report['stage'] = 'candidate_revalidation'
        need(end - start >= limits['WINDOW_SECONDS'], 'short_traffic_window')
        need(snapshot(labels['version'], read) == before, 'candidate_changed')
        report['stage'] = 'client_measurement'
        summary = output / 'client.json'
        need(summary.is_file(), 'client_summary_missing')
        need(summary.stat().st_size <= 1048576, 'invalid_client_summary')
        report['client'] = client_measurement(json.loads(summary.read_text()), limits)
        report['stage'] = 'server_measurement'
        report['server'] = assess_window({'start': iso(start), 'end': iso(end)}, labels['version'], limits,
                                         query or Prometheus(prom_url).query)
        report['passed'] = status == 0 and report['client']['passed'] and report['server']['server_slo_pass']
        report['reason'] = 'passed' if report['passed'] else 'sli_failed'
        report['stage'] = 'complete'
    except Exception as error:
        report['reason'] = refusal_code(error)
    finally:
        report.update(started_at=iso(start), ended_at=iso(now()))
        (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print('Staging SLI: ' + ('PASS' if report['passed'] else 'FAIL') + '; ' + report['reason'])
    return 0 if report['passed'] else 1


def interrupted(_signum, _frame):
    raise InterruptedError('stopped')


REFUSAL_CODES = {
    'invalid_check', 'invalid_version', 'invalid_release', 'invalid_run', 'test_account_required',
    'resource_too_large', 'unsupported_service', 'candidate_not_ready', 'invalid_policy',
    'short_traffic_window', 'candidate_changed', 'invalid_client_measurement',
    'client_summary_missing', 'invalid_client_summary', 'no_arguments_expected',
}


def refusal_code(error):
    if isinstance(error, ValueError) and str(error) in REFUSAL_CODES:
        return str(error)
    if isinstance(error, FileExistsError):
        return 'run_output_exists'
    if isinstance(error, FileNotFoundError):
        return 'required_file_or_tool_missing'
    if isinstance(error, subprocess.TimeoutExpired):
        return 'command_timeout'
    if isinstance(error, InterruptedError):
        return 'interrupted'
    return 'collection_failed'


def main(env, argv=()):
    try:
        need(not argv, 'no_arguments_expected')
        return execute(env)
    except Exception as error:
        print('Staging SLI preflight failed: ' + refusal_code(error) +
              '; no passing verdict was produced', file=sys.stderr)
        return 1


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    raise SystemExit(main(os.environ, sys.argv[1:]))
