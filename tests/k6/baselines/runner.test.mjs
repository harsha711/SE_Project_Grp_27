import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync, spawn } from 'node:child_process';
import { once } from 'node:events';
import http from 'node:http';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { fixture, measurementFixture, inventory, root } from './test-fixtures.mjs';
import { validateK6Version } from '../../../scripts/performance/run-baseline.mjs';

function fakeK6(f, mode = 'valid') {
  const path = join(f.directory, 'fixture-k6.mjs');
  const values = measurementFixture();
  writeFileSync(path, `#!${process.execPath}\n
import { writeFileSync, readFileSync } from 'node:fs';
if (process.argv[2] === 'version') { console.log(${JSON.stringify(f.env.FAKE_K6_VERSION || 'k6 v2.3.0')}); process.exit(0); }
if (${JSON.stringify(f.env.FAKE_WORKLOAD_STARTED || '')}) writeFileSync(${JSON.stringify(f.env.FAKE_WORKLOAD_STARTED || '')}, 'started');
if (process.env.RUNNER_SENTINEL_SECRET || process.env.K6_HTTP_DEBUG) throw new Error('Runner environment leaked');
if (process.env.K6_SUMMARY_MODE === 'legacy') throw new Error('Legacy summary mode is unsupported');
const config = JSON.parse(process.env.PERF_K6_CONFIG);
const path = process.env.PERF_SUMMARY_PATH;
const value = ${JSON.stringify(values)};
if (${JSON.stringify(mode)} === 'wait') {
  writeFileSync(${JSON.stringify(join(f.directory, 'started'))}, 'started');
  await new Promise(resolve => setTimeout(resolve, 60000));
}
if (${JSON.stringify(mode)} === 'missing') process.exit(0);
if (${JSON.stringify(mode)} === 'partial') { writeFileSync(path, '{}'); process.exit(0); }
if (${JSON.stringify(mode)} === 'failed') { value.failures = 1; value.failure_rate = 0.05; }
if (${JSON.stringify(mode)} === 'change-accounts') writeFileSync(process.env.PERF_USERS_FILE, readFileSync(process.env.PERF_USERS_FILE, 'utf8') + '\\n');
value.measured_seconds = config.seconds;
value.observed_seconds = config.seconds;
value.scheduled_seconds = config.seconds;
const requests = config.scenarios.cart.rate * config.seconds / 0.8;
value.requests = requests;
for (const [operation, scenario] of Object.entries(config.scenarios)) value.operations[operation].requests = scenario.rate * config.seconds;
value.failure_rate = value.failures / requests;
value.achieved_rps = value.requests / config.seconds;
writeFileSync(path, JSON.stringify(value));
`, { mode: 0o700 });
  return path;
}

function invoke(f, args = []) {
  return spawnSync(process.execPath, ['scripts/performance/run-baseline.mjs', ...args], {
    cwd: root, env: { ...process.env, ...f.env }, encoding: 'utf8', timeout: 15000,
  });
}

test('plan validates input without executing tools, sending requests, or creating output', t => {
  const f = fixture(t, { K6_BIN: '/does/not/exist' });
  const result = invoke(f, ['--plan']);
  assert.equal(result.status, 0, result.stderr);
  assert.equal(JSON.parse(result.stdout).account_count, 1);
  assert.equal(existsSync(join(f.directory, 'output')), false);
  assert.equal(result.stdout.includes(f.users[0].password), false);
});

test('valid local contract run writes three separate measurements and a validation-only report', t => {
  const f = fixture(t, { RUNNER_SENTINEL_SECRET: 'fixture-private', K6_HTTP_DEBUG: 'full' });
  f.env.K6_BIN = fakeK6(f);
  const result = invoke(f);
  assert.equal(result.status, 0, result.stderr);
  const output = join(f.directory, 'output/local/fixture');
  const report = JSON.parse(readFileSync(join(output, 'report.json')));
  assert.equal(report.completed_repeats, 3);
  assert.equal(report.comparable, true);
  assert.equal(report.staging_baseline_qualified, false);
  assert.equal(report.source.k6, 'k6 v2.3.0');
  for (const number of [1, 2, 3]) assert.ok(existsSync(join(output, `run-${number}.json`)));
  const allOutput = readFileSync(join(output, 'plan.json'), 'utf8') + readFileSync(join(output, 'report.json'), 'utf8');
  assert.equal(allOutput.includes(f.users[0].password), false);
  assert.equal(allOutput.includes(f.users[0].email), false);
  assert.equal(invoke(f).status, 1, 'repeated run ID must not overwrite evidence');
});

for (const mode of ['missing', 'partial', 'failed']) test(`${mode} k6 evidence fails closed and stops repeats`, t => {
  const f = fixture(t);
  f.env.K6_BIN = fakeK6(f, mode);
  const result = invoke(f);
  assert.equal(result.status, 1);
  const report = JSON.parse(readFileSync(join(f.directory, 'output/local/fixture/report.json')));
  assert.equal(report.status, 'incomplete-or-unhealthy');
  assert.equal(report.completed_repeats, 1);
  assert.equal(report.staging_baseline_qualified, false);
});

test('account changes between repeats invalidate the remaining baseline sequence', t => {
  const f = fixture(t);
  f.env.K6_BIN = fakeK6(f, 'change-accounts');
  const result = invoke(f);
  assert.equal(result.status, 1);
  const report = JSON.parse(readFileSync(join(f.directory, 'output/local/fixture/report.json')));
  assert.equal(report.comparable, false);
  assert.match(report.runs.at(-1).error, /Account file/);
});

test('invalid configuration leaves no artifacts and does not run the executable', t => {
  const f = fixture(t, { PERF_RATE: '0', K6_BIN: '/does/not/exist' });
  const result = invoke(f);
  assert.equal(result.status, 1);
  assert.match(result.stderr, /PERF_RATE/);
  assert.equal(existsSync(join(f.directory, 'output')), false);
});

test('interrupt forwards to k6 and preserves an incomplete report', { timeout: 10000 }, async t => {
  const f = fixture(t);
  f.env.K6_BIN = fakeK6(f, 'wait');
  f.env.FAKE_STARTED_PATH = join(f.directory, 'started');
  const child = spawn(process.execPath, ['scripts/performance/run-baseline.mjs'], {
    cwd: root, env: { ...process.env, ...f.env }, stdio: 'ignore',
  });
  t.after(() => child.kill('SIGKILL'));
  const closed = once(child, 'close');
  for (let i = 0; i < 100 && !existsSync(f.env.FAKE_STARTED_PATH); i++) {
    await new Promise(resolve => setTimeout(resolve, 20));
  }
  assert.ok(existsSync(f.env.FAKE_STARTED_PATH), 'fixture k6 should have started');
  child.kill('SIGINT');
  const [code] = await closed;
  assert.equal(code, 1);
  const report = JSON.parse(readFileSync(join(f.directory, 'output/local/fixture/report.json')));
  assert.equal(report.interrupted, true);
  assert.equal(report.comparable, false);
  assert.equal(report.staging_baseline_qualified, false);
});

test('cancellation during the initial sample never starts another workload', { timeout: 15000 }, async t => {
  const f = fixture(t, { PERF_PLATFORM: 'vcl', KUBE_CONTEXT: 'fixture-context' });
  f.metadata.environment = 'staging';
  f.metadata.dataset.database = 'howl2go-staging';
  writeFileSync(f.metadataFile, JSON.stringify(f.metadata));
  const server = http.createServer((request, response) => {
    const url = new URL(request.url, 'http://localhost');
    const values = [];
    for (let time = Number(url.searchParams.get('start')); time <= Number(url.searchParams.get('end'));
      time += Number(url.searchParams.get('step'))) values.push([time, '1']);
    response.setHeader('Content-Type', 'application/json');
    response.end(JSON.stringify({ status: 'success', data: { resultType: 'matrix',
      result: [{ metric: { pod: 'backend-abc' }, values }] } }));
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(() => new Promise(resolve => server.close(resolve)));
  f.env.PROMETHEUS_URL = `http://127.0.0.1:${server.address().port}`;
  for (const name of ['SAMPLE_STARTED', 'SAMPLE_RELEASE', 'SIGNAL_RECEIVED', 'WORKLOAD_STARTED']) {
    f.env[`FAKE_${name}`] = join(f.directory, name);
  }
  const kubectl = join(f.directory, 'kubectl');
  writeFileSync(kubectl, `#!${process.execPath}\n
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
const counter = ${JSON.stringify(join(f.directory, 'counter'))};
const count = existsSync(counter) ? Number(readFileSync(counter, 'utf8')) + 1 : 1;
writeFileSync(counter, String(count));
if (count === 2) {
  writeFileSync(process.env.FAKE_SAMPLE_STARTED, 'started');
  while (!existsSync(process.env.FAKE_SAMPLE_RELEASE)) await new Promise(resolve => setTimeout(resolve, 10));
}
process.stdout.write(${JSON.stringify(JSON.stringify(inventory()))});
`, { mode: 0o700 });
  f.env.PATH = `${f.directory}:${process.env.PATH}`;
  f.env.K6_BIN = fakeK6(f);
  const bootstrap = `import {writeFileSync} from 'node:fs';
process.on('SIGINT', () => setImmediate(() => writeFileSync(process.env.FAKE_SIGNAL_RECEIVED, 'received')));
const {main} = await import('./scripts/performance/run-baseline.mjs');
process.exitCode = await main();`;
  const child = spawn(process.execPath, ['--input-type=module', '-e', bootstrap], {
    cwd: root, env: { ...process.env, ...f.env }, stdio: 'ignore',
  });
  t.after(() => child.kill('SIGKILL'));
  const closed = once(child, 'close');
  const waitFor = async path => {
    for (let i = 0; i < 250 && !existsSync(path); i++) await new Promise(resolve => setTimeout(resolve, 20));
    assert.ok(existsSync(path), 'fixture checkpoint was reached');
  };
  await waitFor(f.env.FAKE_SAMPLE_STARTED);
  child.kill('SIGINT');
  await waitFor(f.env.FAKE_SIGNAL_RECEIVED);
  writeFileSync(f.env.FAKE_SAMPLE_RELEASE, 'continue');
  const [code] = await closed;
  assert.equal(code, 1);
  assert.equal(existsSync(f.env.FAKE_WORKLOAD_STARTED), false);
  const report = JSON.parse(readFileSync(join(f.directory, 'output/vcl/fixture/report.json')));
  assert.equal(report.interrupted, true);
  assert.equal(report.staging_baseline_qualified, false);
});

test('supported k6 versions use compact summaries; unsupported versions fail before output', t => {
  assert.equal(validateK6Version('k6 v1.8.2 (test build)'), 'k6 v1.8.2');
  assert.equal(validateK6Version('k6 v2.3.0 (test build)'), 'k6 v2.3.0');
  for (const version of ['k6 v0.54.0', 'k6 v1.7.0', 'k6 v3.0.0', 'unrecognized']) {
    assert.throws(() => validateK6Version(version));
  }
  const f = fixture(t, { FAKE_K6_VERSION: 'k6 v3.0.0' });
  f.env.K6_BIN = fakeK6(f);
  const result = invoke(f);
  assert.equal(result.status, 1);
  assert.equal(existsSync(join(f.directory, 'output')), false);
});
