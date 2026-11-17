import test from 'node:test';
import assert from 'node:assert/strict';
import { writeFileSync, existsSync, mkdirSync, copyFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { spawnSync } from 'node:child_process';
import { readBaselineConfig, httpUrl, publicConfig } from '../../../scripts/performance/lib/baseline-config.mjs';
import { durationSeconds, scenariosFor, expectedRequestsFor, measurement, MIX } from './config.mjs';
import { fixture, root } from './test-fixtures.mjs';

test('load baseline defaults to three repeats with an exact scheduled mix', t => {
  const f = fixture(t);
  delete f.env.PERF_DURATION;
  delete f.env.PERF_REPEATS;
  const config = readBaselineConfig(f.env, root);
  assert.equal(config.repeats, 3);
  assert.equal(config.seconds, 300);
  assert.deepEqual(Object.values(config.scenarios).map(value => value.rate), [8, 1, 1]);
  assert.equal(config.profile.executor, 'constant-arrival-rate');
  assert.equal(existsSync(config.output), false);
  assert.equal(JSON.stringify(publicConfig(config)).includes(f.users[0].password), false);
  assert.equal(JSON.stringify(publicConfig(config)).includes(f.users[0].email), false);
});

test('all four profiles preserve workload proportions and include stress/spike recovery', t => {
  const f = fixture(t);
  delete f.env.PERF_DURATION;
  for (const name of ['load', 'stress', 'spike', 'soak']) {
    const config = readBaselineConfig({ ...f.env, PERF_PROFILE: name, PERF_RATE: '20' }, root);
    const scenarios = scenariosFor(config.profile, 15);
    for (const [operation, weight] of Object.entries(MIX)) {
      assert.equal(scenarios[operation].preAllocatedVUs, 15);
      if (config.profile.stages) {
        assert.equal(scenarios[operation].startRate, 20 * weight);
        assert.deepEqual(scenarios[operation].stages.map(stage => stage.target),
          config.profile.stages.map(stage => stage.target * weight));
        assert.equal(config.profile.stages.at(-1).target, 20);
      } else assert.equal(scenarios[operation].rate, 20 * weight);
    }
    if (name === 'spike') assert.equal(config.profile.stages[1].duration, '1s');
    if (name === 'soak') assert.equal(config.seconds, 7200);
  }
});

for (const [key, value] of [
  ['PERF_PLATFORM', 'production'], ['TARGET_ENV', 'production'], ['PERF_PROFILE', '__proto__'],
  ['PERF_RATE', '11'], ['PERF_RATE', '-10'], ['PERF_RATE', '0'], ['PERF_REPEATS', '0'],
  ['PERF_VUS_PER_OPERATION', '1.5'], ['PERF_DURATION', '0s'], ['PERF_DURATION', '25h'],
  ['PERF_WARMUP', '-1s'], ['PERF_RUN_ID', '../escape'], ['KUBE_NAMESPACE', 'production'],
  ['BACKEND_URL', 'https://user:secret@localhost'], ['BACKEND_URL', 'https://production.example.invalid'],
]) test(`invalid ${key} is rejected before output or network access`, t => {
  const f = fixture(t, { [key]: value });
  assert.throws(() => readBaselineConfig(f.env, root));
  assert.equal(existsSync(`${f.directory}/output`), false);
});

test('VCL requires staging metadata, context, monitoring, and isolated dataset', t => {
  const f = fixture(t);
  f.metadata.environment = 'staging';
  f.metadata.dataset.database = 'howl2go-staging';
  writeFileSync(f.metadataFile, JSON.stringify(f.metadata));
  const env = { ...f.env, PERF_PLATFORM: 'vcl', BACKEND_URL: 'https://staging.example.invalid',
    KUBE_CONTEXT: 'fixture-staging', PROMETHEUS_URL: 'http://127.0.0.1:9090' };
  const config = readBaselineConfig(env, root);
  assert.equal(config.environment, 'staging');
  assert.equal(config.namespace, 'staging');
  assert.equal(config.telemetry, 'kubernetes');
  assert.throws(() => readBaselineConfig({ ...env, PERF_TELEMETRY: 'none' }, root));
  assert.throws(() => readBaselineConfig({ ...env, KUBE_CONTEXT: '' }, root));
  assert.throws(() => readBaselineConfig({ ...env, PROMETHEUS_URL: 'http://u:p@localhost' }, root));
});

test('rejects malformed, repeated, missing, or mismatched accounts and dataset', t => {
  const f = fixture(t);
  for (const users of [[], null, [{ email: 'A@example.invalid', password: 'password' }],
    [...f.users, ...f.users], [{ email: f.users[0].email, password: '' }]]) {
    writeFileSync(f.usersFile, JSON.stringify(users));
    assert.throws(() => readBaselineConfig(f.env, root));
  }
  writeFileSync(f.usersFile, JSON.stringify(f.users));
  for (const database of ['howl2go', 'admin', '']) {
    writeFileSync(f.metadataFile, JSON.stringify({ ...f.metadata, dataset: { ...f.metadata.dataset, database } }));
    assert.throws(() => readBaselineConfig(f.env, root));
  }
  writeFileSync(f.metadataFile, JSON.stringify({ ...f.metadata, dataset: { ...f.metadata.dataset, users: 2 } }));
  assert.throws(() => readBaselineConfig(f.env, root));
});

test('duration and URL validation allow valid bounds and IPv6 loopback', () => {
  assert.equal(durationSeconds('2h', 'duration'), 7200);
  assert.equal(durationSeconds('0s', 'warmup', true), 0);
  assert.equal(httpUrl('http://[::1]:4000/', 'url', true), 'http://[::1]:4000');
  assert.throws(() => httpUrl('file:///tmp/test', 'url'));
  assert.throws(() => httpUrl('https://example.invalid/?key=secret', 'url'));
});

test('scheduled request totals integrate ramp stages and preserve operation weights', () => {
  assert.deepEqual(expectedRequestsFor({ executor: 'constant-arrival-rate', rate: 10, duration: '5m' }),
    { cart: 2400, login: 300, profile: 300 });
  assert.deepEqual(expectedRequestsFor({ executor: 'ramping-arrival-rate', startRate: 10,
    stages: [{ target: 20, duration: '10s' }, { target: 10, duration: '10s' }] }),
  { cart: 240, login: 30, profile: 30 });
});

test('summary retains observed elapsed time independently of the throughput window', () => {
  const result = measurement({ metrics: { perf_elapsed_ms: { values: { max: 1000 } },
    perf_requests: { values: { count: 20 } } } }, 300);
  assert.equal(result.observed_seconds, 1);
  assert.equal(result.scheduled_seconds, 300);
  assert.equal(result.measured_seconds, 300);
  assert.equal(result.achieved_rps, 20 / 300);
});


test('configuration fixtures work from a checkout containing spaces and URL-special characters', t => {
  const f = fixture(t);
  const checkout = join(f.directory, 'checkout with spaces #fixture');
  for (const name of ['tests/k6/baselines/config.mjs', 'tests/k6/baselines/test-fixtures.mjs',
    'tests/k6/baselines/profiles.json', 'scripts/performance/lib/baseline-config.mjs']) {
    const destination = join(checkout, name);
    mkdirSync(dirname(destination), { recursive: true });
    copyFileSync(join(root, name), destination);
  }
  const code = `import assert from 'node:assert/strict';
    import { fixture, root } from './tests/k6/baselines/test-fixtures.mjs';
    import { readBaselineConfig } from './scripts/performance/lib/baseline-config.mjs';
    const cleanup = [];
    try {
      const f = fixture({ after: fn => cleanup.push(fn) });
      assert.equal(readBaselineConfig(f.env, root).profileName, 'load');
    } finally { for (const fn of cleanup) fn(); }`;
  const child = spawnSync(process.execPath, ['--input-type=module', '-e', code],
    { cwd: checkout, encoding: 'utf8', timeout: 10000 });
  assert.equal(child.status, 0, child.stderr);
});
