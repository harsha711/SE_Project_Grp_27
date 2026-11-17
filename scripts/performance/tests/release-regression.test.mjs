import test from 'node:test';
import assert from 'node:assert/strict';
import { assessRegression, REGRESSION_POLICY } from '../lib/release-regression.mjs';
import { baselineFixture } from '../../resilience/tests/traffic-fixtures.mjs';

const A = 'a'.repeat(40), B = 'b'.repeat(40), NOW = Date.now();
const options = { referenceCommit: A, candidateCommit: B, startedAt: new Date(NOW - 3600000).toISOString(), now: NOW };
function normalize(report, commit, begin, generated, id) {
  report = structuredClone(report);
  report.runs = report.runs.map(r => structuredClone(r));
  report.run_id = id;
  report.generated_at = new Date(generated).toISOString();
  report.metadata.deployment = { commit, version: commit, backend_image: 'howl2go-backend:' + commit };
  Object.assign(report.source, { commit: 'c'.repeat(40), dirty: false, k6: 'k6 v2.3.0', generator: {
    os: 'linux', architecture: 'x64', cpu_model: 'fixture CPU', cpu_count: 4,
    total_memory_bytes: 8 * 1024 ** 3, node: 'v22.23.5',
  } });
  report.runs.forEach((run, i) => {
    run.window = { start: (begin + i * 360000) / 1000, end: (begin + i * 360000) / 1000 + 300 };
    run.telemetry.samples.forEach((sample, j) => {
      sample.at = new Date((j ? run.window.end : run.window.start) * 1000).toISOString();
      for (const pod of sample.pods.filter(p => p.component === 'backend')) {
        pod.version = commit;
        pod.containers[0].image = 'howl2go-backend:' + commit;
        pod.containers[0].image_id = 'containerd://sha256:' + commit[0].repeat(64);
      }
    });
    series(run);
  });
  return report;
}
function series(run) {
  run.telemetry.prometheus.step_seconds = 15;
  for (const name of ['cpu_cores', 'memory_bytes']) for (const row of run.telemetry.prometheus.series[name]) {
    row.values = Array.from({ length: Math.floor((run.window.end - run.window.start) / 15) + 1 },
      (_, i) => [run.window.start + i * 15, 1]);
  }
}
function pair(t) {
  const raw = baselineFixture(t).report;
  return { reference: normalize(raw, A, NOW - 7200000, NOW - 3600000, 'reference'),
    candidate: normalize(raw, B, NOW - 1800000, NOW - 60000, 'candidate') };
}
const verdict = p => assessRegression(p.reference, p.candidate, options);
const p95 = (run, value) => Object.assign(run.measurement.operations.cart,
  { p50_ms: Math.min(10, value), p95_ms: value, p99_ms: Math.max(30, value) });

test('comparable healthy staging reports pass without copying input data', t => {
  const p = pair(t); p.candidate.private_password = 'must-not-leak';
  const result = verdict(p);
  assert.equal(result.passed, true, JSON.stringify(result));
  assert.equal(result.measurements.operations.cart.ratio, 1);
  assert.equal(JSON.stringify(result).includes('must-not-leak'), false);
});

test('operation latency regression cannot hide behind a forged aggregate median', t => {
  const p = pair(t); p.candidate.runs.forEach(r => p95(r, 25));
  p.candidate.median_of_run_results = { p95_ms: 1, achieved_rps: 999 };
  const result = verdict(p); assert.equal(result.passed, false);
  assert.ok(result.reasons.includes('cart_latency_regression'));
});

test('the exact p95 boundary passes and policy cannot be overridden', t => {
  const p = pair(t); p.candidate.runs.forEach(r => p95(r, 24));
  assert.equal(verdict(p).passed, true);
  p.candidate.runs.forEach(r => p95(r, 25));
  assert.equal(assessRegression(p.reference, p.candidate, { ...options, policy: { maxOperationP95Ratio: 100 } }).passed, false);
  assert.throws(() => { REGRESSION_POLICY.maxOperationP95Ratio = 100; }, TypeError);
});

test('medians of per-run quantiles are not replaced by an average or pooled percentile', t => {
  const p = pair(t); [19, 20, 200].forEach((value, i) => p95(p.candidate.runs[i], value));
  assert.equal(verdict(p).passed, true);
  assert.equal(verdict(p).measurements.operations.cart.candidate_p95_ms, 20);
});

test('achieved throughput regression is rejected', t => {
  const p = pair(t);
  for (const run of p.candidate.runs) {
    Object.assign(run.measurement, { observed_seconds: 350, measured_seconds: 350, achieved_rps: 3000 / 350 });
    run.window.end = run.window.start + 350; series(run);
  }
  assert.ok(verdict(p).reasons.includes('throughput_regression'));
});

test('saved healthy flags cannot conceal failed requests or incomplete evidence', t => {
  for (const mutate of [p => { const m = p.candidate.runs[0].measurement; m.failures = 1; m.failure_rate = 1 / m.requests; },
    p => { p.candidate.runs[0].measurement.thresholds[0].passed = false; },
    p => { p.candidate.runs[0].telemetry.prometheus.series.cpu_cores.pop(); },
    p => { p.candidate.runs[0].telemetry.prometheus.series.memory_bytes[0].values[0][1] = NaN; },
    p => { p.candidate.runs[0].measurement.latency = null; }]) {
    const p = pair(t); mutate(p);
    assert.equal(verdict(p).passed, false);
  }
});

test('dataset, workload and generator identity changes make comparisons invalid', t => {
  const cases = [
    [p => { p.candidate.metadata.dataset.revision = 'changed'; }, 'incompatible_dataset'],
    [p => { p.candidate.workload.vus_per_operation = 40; }, 'incompatible_workload'],
    [p => { p.candidate.source.workload_sha256 = 'd'.repeat(64); }, 'incompatible_workload'],
    [p => { p.candidate.source.generator.cpu_model = 'different hardware'; }, 'incompatible_generator'],
  ];
  for (const [mutate, reason] of cases) {
    const p = pair(t); mutate(p); assert.deepEqual(verdict(p).reasons, [reason]);
  }
});

test('resource changes are rejected even when each candidate run is healthy', t => {
  const p = pair(t);
  for (const run of p.candidate.runs) for (const sample of run.telemetry.samples) {
    sample.pods[0].containers[0].resources.requests.cpu = '300m';
  }
  assert.deepEqual(verdict(p).reasons, ['incompatible_resources']);
});

test('stale, future and pre-job reports are rejected', t => {
  for (const change of [p => { p.reference.generated_at = new Date(NOW - 86400001).toISOString(); },
    p => { p.candidate.generated_at = new Date(NOW + 1000).toISOString(); }]) {
    const p = pair(t); change(p); assert.equal(verdict(p).passed, false);
  }
  const p = pair(t);
  assert.equal(assessRegression(p.reference, p.candidate, { ...options, startedAt: new Date(NOW - 1000).toISOString() }).passed, false);
});

test('reused reports, duplicate repeats and overlapping windows are rejected', t => {
  const cases = [p => { p.candidate.run_id = p.reference.run_id; },
    p => { p.candidate.runs[1].repeat = 1; },
    p => { p.candidate.runs[1].window.start = p.candidate.runs[0].window.start; }];
  for (const mutate of cases) { const p = pair(t); mutate(p); assert.equal(verdict(p).passed, false); }
});

test('zero reference latency, dirty sources and missing metadata are not usable evidence', t => {
  const cases = [p => { p.reference.runs.forEach(r => p95(r, 0)); },
    p => { p.candidate.source.dirty = true; }, p => { delete p.candidate.metadata.resources; },
    p => { p.candidate.metadata.deployment.commit = A; }];
  for (const mutate of cases) { const p = pair(t); mutate(p); assert.equal(verdict(p).passed, false); }
});

test('missing inputs and invalid evaluation windows fail with sanitized reasons', t => {
  const p = pair(t);
  for (const value of [null, {}, [], undefined]) assert.equal(assessRegression(value, p.candidate, options).passed, false);
  assert.equal(assessRegression(p.reference, p.candidate, { ...options, now: NaN }).passed, false);
  assert.equal(assessRegression(p.reference, p.candidate, { ...options, candidateCommit: 'private-untrusted-value' }).passed, false);
  assert.equal(JSON.stringify(assessRegression(p.reference, p.candidate, { ...options, candidateCommit: 'private-untrusted-value' })).includes('private-untrusted-value'), false);
});

test('elapsed measurement cannot exceed its recorded wall-clock window', t => {
  const p = pair(t);
  const m = p.reference.runs[0].measurement;
  m.observed_seconds = m.measured_seconds = 10000;
  m.achieved_rps = m.requests / m.measured_seconds;
  assert.equal(verdict(p).passed, false);
});


test('renaming an old report cannot replay its measurement windows as a candidate', t => {
  const p = pair(t);
  // Different IDs and commit pins must not allow the same samples to be reused.
  p.reference = normalize(p.reference, A, NOW - 1800000, NOW - 60000, 'renamed-reference');
  assert.deepEqual(verdict(p).reasons, ['replayed_measurement_windows']);
});
