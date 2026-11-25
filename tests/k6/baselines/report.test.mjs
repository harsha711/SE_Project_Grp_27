import test from 'node:test';
import assert from 'node:assert/strict';
import { assessRun, buildReport, markdownReport, validMeasurement } from '../../../scripts/performance/lib/baseline-report.mjs';
import { sanitizeSnapshot, summarizeTelemetry } from '../../../scripts/performance/lib/telemetry.mjs';
import { readBaselineConfig } from '../../../scripts/performance/lib/baseline-config.mjs';
import { fixture, inventory, measurementFixture, root } from './test-fixtures.mjs';

function healthyRun(seconds = 2) {
  const sample = sanitizeSnapshot(inventory());
  const prometheus = { series: { cpu_cores: [{ pod: 'backend-abc', values: [[1, 0.2], [2, 0.4]] }],
    memory_bytes: [{ pod: 'backend-abc', values: [[1, 1048576], [2, 2097152]] }] } };
  const requests = seconds * 10;
  const measurement = measurementFixture({ observed_seconds: seconds, scheduled_seconds: seconds,
    measured_seconds: seconds, achieved_rps: 10, requests });
  measurement.operations.cart.requests = requests * 0.8;
  measurement.operations.login.requests = requests * 0.1;
  measurement.operations.profile.requests = requests * 0.1;
  return { repeat: 1, exit_code: 0, measurement,
    telemetry: { samples: [sample, structuredClone(sample)], errors: [], prometheus,
      summary: summarizeTelemetry([sample, sample], prometheus) } };
}

test('missing measurements, failed thresholds, and broken arithmetic never pass', () => {
  assert.equal(validMeasurement(measurementFixture()), true);
  for (const change of [{ latency: null }, { achieved_rps: NaN }, { measured_seconds: 0 },
    { requests: 0 }, { failures: -1 }, { failure_rate: 0.5 }, { operations: {} }, { thresholds: [] }]) {
    assert.equal(Boolean(validMeasurement(measurementFixture(change))), false);
  }
});

test('three stable healthy staging load runs qualify; local and short runs do not', t => {
  const f = fixture(t);
  const config = { ...readBaselineConfig(f.env, root), platform: 'vcl', environment: 'staging',
    telemetry: 'kubernetes', seconds: 300, profile: { executor: 'constant-arrival-rate', rate: 10, duration: '5m' } };
  const runs = Array.from({ length: 3 }, (_, i) => {
    const run = healthyRun(300);
    run.repeat = i + 1;
    run.assessment = assessRun(run, config);
    assert.equal(run.assessment.healthy, true);
    return run;
  });
  const source = { commit: 'runner-fixture', dirty: false, workload_sha256: 'fixture' };
  const report = buildReport(config, runs, source);
  assert.equal(report.staging_baseline_qualified, true);
  assert.equal(buildReport({ ...config, platform: 'local' }, runs, source).staging_baseline_qualified, false);
  assert.equal(buildReport({ ...config, seconds: 2 }, runs, source).staging_baseline_qualified, false);
  assert.equal(buildReport(config, runs.slice(0, 2), source).comparable, false);
  assert.match(markdownReport(report), /CPU mean \/ max cores/);
});

test('an image or resource change between healthy repeats makes the set incomparable', t => {
  const f = fixture(t);
  const config = { ...readBaselineConfig(f.env, root), telemetry: 'kubernetes' };
  const runs = Array.from({ length: 3 }, () => healthyRun());
  for (const sample of runs[1].telemetry.samples) sample.pods[0].containers[0].image = 'different:2';
  for (const run of runs) run.assessment = assessRun(run, config);
  assert.ok(runs.every(run => run.assessment.healthy));
  assert.equal(buildReport(config, runs, {}).comparable, false);
});

test('drops, invalid responses, restarts, unhealthy replicas, and missing monitoring fail assessment', t => {
  const f = fixture(t);
  const config = { ...readBaselineConfig(f.env, root), telemetry: 'kubernetes' };
  const mutations = [
    run => { run.exit_code = 99; },
    run => { run.measurement.dropped_iterations = 1; },
    run => { run.measurement.failures = 1; run.measurement.failure_rate = 1 / 20; },
    run => { run.measurement.thresholds[0].passed = false; },
    run => { run.telemetry.summary.restart_delta = 1; },
    run => { run.telemetry.samples[1].deployments[0].ready = 0; },
    run => { run.telemetry.samples[1].pods[0].uid = 'replacement'; },
    run => { run.telemetry.errors.push('missing sample'); },
    run => { delete run.telemetry.prometheus; },
  ];
  for (const mutate of mutations) {
    const run = healthyRun();
    mutate(run);
    assert.equal(assessRun(run, config).healthy, false);
  }
});

test('report labels cross-run quantiles as medians and missing data as unavailable', t => {
  const f = fixture(t);
  const config = readBaselineConfig(f.env, root);
  const run = { repeat: 1, exit_code: 1, measurement: null, telemetry: {} };
  run.assessment = assessRun(run, config);
  const report = buildReport(config, [run], { commit: 'fixture', dirty: true });
  assert.equal(report.status, 'incomplete-or-unhealthy');
  assert.match(markdownReport(report), /unavailable/);
  assert.match(markdownReport(report), /not pooled latency percentiles/);
});

test('short observations cannot pass by using the scheduled duration as measured time', t => {
  const f = fixture(t);
  const config = { ...readBaselineConfig(f.env, root), seconds: 300,
    profile: { executor: 'constant-arrival-rate', rate: 10, duration: '5m' } };
  const run = healthyRun(300);
  run.measurement.observed_seconds = 1;
  const assessment = assessRun(run, config);
  assert.equal(assessment.healthy, false);
  assert.ok(assessment.reasons.includes('Measurement ended before the configured workload finished'));
});

test('missing offered traffic fails even with zero request failures and drops', t => {
  const f = fixture(t);
  const config = { ...readBaselineConfig(f.env, root), seconds: 300,
    profile: { executor: 'constant-arrival-rate', rate: 10, duration: '5m' } };
  const run = healthyRun();
  Object.assign(run.measurement, { scheduled_seconds: 300, observed_seconds: 300,
    measured_seconds: 300, achieved_rps: 20 / 300 });
  const assessment = assessRun(run, config);
  assert.equal(assessment.healthy, false);
  assert.ok(assessment.reasons.some(reason => reason.includes('does not match the offered workload')));
});
