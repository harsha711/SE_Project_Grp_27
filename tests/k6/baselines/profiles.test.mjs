import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { durationSeconds, integer, scenariosFor, expectedRequestsFor, thresholdsFor, measurement, MIX } from './config.mjs';

const profiles = JSON.parse(readFileSync(new URL('./profiles.json', import.meta.url), 'utf8'));

test('profiles define the baseline, sustained load, stress and spike recovery schedules', () => {
  assert.deepEqual(Object.keys(profiles), ['load', 'stress', 'spike', 'soak']);
  assert.deepEqual(profiles.load, { executor: 'constant-arrival-rate', rate: 10, duration: '5m' });
  assert.equal(profiles.soak.duration, '2h');
  assert.deepEqual(profiles.stress.stages.map(stage => stage.target), [10, 20, 40, 80, 10]);
  assert.deepEqual(profiles.spike.stages.map(stage => stage.target), [10, 100, 100, 10, 10]);
  assert.equal(profiles.spike.stages[1].duration, '1s');
  assert.equal(profiles.spike.stages[3].duration, '1s');
});

test('all profiles preserve scheduled proportions and fixed VU allocation without mutation', () => {
  assert.deepEqual(MIX, { cart: 0.8, login: 0.1, profile: 0.1 });
  const original = JSON.stringify(profiles);
  for (const profile of Object.values(profiles)) {
    const scenarios = scenariosFor(profile, 20);
    for (const [operation, weight] of Object.entries(MIX)) {
      const scenario = scenarios[operation];
      assert.equal(scenario.exec, operation);
      assert.equal(scenario.preAllocatedVUs, 20);
      assert.equal(scenario.maxVUs, 20);
      if (profile.stages) {
        assert.equal(scenario.startRate, profile.startRate * weight);
        assert.deepEqual(scenario.stages, profile.stages.map(stage => ({ ...stage, target: stage.target * weight })));
      } else {
        assert.equal(scenario.rate, profile.rate * weight);
        assert.equal(scenario.duration, profile.duration);
      }
    }
  }
  assert.equal(JSON.stringify(profiles), original);
});

test('duration and integer validation accept bounds and reject malformed or out-of-range values', () => {
  assert.equal(durationSeconds('1000ms', 'duration'), 1);
  assert.equal(durationSeconds('24h', 'duration'), 86400);
  assert.equal(durationSeconds('0s', 'warmup', true), 0);
  for (const value of ['', '0s', '-1s', '0.5s', '25h', '1d', '01s']) {
    assert.throws(() => durationSeconds(value, 'duration'));
  }
  assert.equal(integer('1', 'count', 1, 10), 1);
  assert.equal(integer(10, 'count', 1, 10), 10);
  for (const value of ['', 0, -1, 11, 1.5, '01', '1e1', 'Infinity']) {
    assert.throws(() => integer(value, 'count', 1, 10));
  }
});

test('expected request counts integrate ramps as well as constant schedules', () => {
  assert.deepEqual(expectedRequestsFor(profiles.load), { cart: 2400, login: 300, profile: 300 });
  assert.deepEqual(expectedRequestsFor({ executor: 'ramping-arrival-rate', startRate: 10,
    stages: [{ target: 20, duration: '10s' }, { target: 10, duration: '10s' }] }),
  { cart: 240, login: 30, profile: 30 });
});

test('thresholds require traffic for every operation and reject failures or dropped iterations', () => {
  const thresholds = thresholdsFor();
  assert.deepEqual(thresholds.perf_failures, ['count==0']);
  assert.deepEqual(thresholds.dropped_iterations, ['count==0']);
  for (const operation of ['cart', 'login', 'profile']) {
    assert.deepEqual(thresholds[`perf_requests{operation:${operation}}`], ['count>0']);
    assert.deepEqual(thresholds[`perf_latency{operation:${operation}}`], ['p(99)>=0']);
  }
});

test('summary preserves observed duration separately from the throughput denominator', () => {
  const values = { med: 10, 'p(95)': 20, 'p(99)': 30 };
  const metrics = { perf_requests: { values: { count: 20 } }, perf_failures: { values: { count: 1 } },
    perf_elapsed_ms: { values: { max: 1000 } }, perf_latency: { values },
    'perf_requests{operation:cart}': { values: { count: 16 } },
    'perf_latency{operation:cart}': { values } };
  const result = measurement({ metrics }, 300);
  assert.equal(result.observed_seconds, 1);
  assert.equal(result.scheduled_seconds, 300);
  assert.equal(result.measured_seconds, 300);
  assert.equal(result.achieved_rps, 20 / 300);
  assert.equal(result.failure_rate, 0.05);
  assert.equal(result.dropped_iterations, 0);
  assert.deepEqual(result.operations.cart, { requests: 16, p50_ms: 10, p95_ms: 20, p99_ms: 30 });
  for (const threshold of result.thresholds) {
    assert.equal(threshold.passed, threshold.metric === 'dropped_iterations');
  }
  metrics.perf_elapsed_ms.values.max = 301000;
  assert.equal(measurement({ metrics }, 300).measured_seconds, 301);
});

test('fractional operation rates and invalid VU budgets are rejected before execution', () => {
  for (const vus of [0, -1, 1.5, 1001, undefined]) {
    assert.throws(() => scenariosFor(profiles.load, vus), /integer/);
  }
  for (const profile of [
    { ...profiles.load, rate: 15 },
    { ...profiles.stress, startRate: 15 },
    { ...profiles.stress, stages: [{ duration: '10s', target: 15 }] },
    { ...profiles.load, rate: 0 },
    { ...profiles.load, rate: -10 },
  ]) assert.throws(() => scenariosFor(profile, 20), /integer/);
  assert.throws(() => scenariosFor({ executor: 'unknown' }, 20), /executor/);
  assert.throws(() => scenariosFor({ ...profiles.stress, stages: [] }, 20), /stages/);
  const zero = scenariosFor({ executor: 'ramping-arrival-rate', startRate: 0,
    stages: [{ duration: '10s', target: 10 }, { duration: '10s', target: 0 }] }, 20);
  assert.equal(zero.login.startRate, 0);
  assert.deepEqual(zero.login.stages.map(stage => stage.target), [1, 0]);
});

test('omitted dropped iterations consistently mean zero with a passing threshold', () => {
  const result = measurement({ metrics: { perf_requests: { values: { count: 3000 } },
    perf_failures: { values: { count: 0 } }, perf_elapsed_ms: { values: { max: 300000 } } } }, 300);
  assert.equal(result.dropped_iterations, 0);
  assert.equal(result.thresholds.find(t => t.metric === 'dropped_iterations').passed, true);
});

test('present dropped-iteration evidence must be valid and retain its actual outcome', () => {
  for (const [value, count, passed] of [
    [{ values: { count: 0 }, thresholds: { 'count==0': { ok: true } } }, 0, true],
    [{ values: { count: 2 }, thresholds: { 'count==0': { ok: false } } }, 2, false],
    [null, undefined, false],
    [{ values: {} }, undefined, false],
  ]) {
    const result = measurement({ metrics: { dropped_iterations: value } }, 300);
    assert.equal(result.dropped_iterations, count);
    assert.equal(result.thresholds.find(t => t.metric === 'dropped_iterations').passed, passed);
  }
});

test('missing observed timing retains scheduled throughput and explicitly unknown observation', () => {
  const result = measurement({ metrics: { perf_requests: { values: { count: 3000 } } } }, 300);
  assert.equal(result.scheduled_seconds, 300);
  assert.equal(result.measured_seconds, 300);
  assert.equal(result.achieved_rps, 10);
  assert.equal(Number.isNaN(result.observed_seconds), true);
  assert.equal(JSON.parse(JSON.stringify(result)).observed_seconds, null);
});
