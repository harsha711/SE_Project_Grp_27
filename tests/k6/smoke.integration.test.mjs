import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { once } from 'node:events';
import { spawn } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const email = 'k6.smoke@example.com';
const password = randomBytes(16).toString('hex');
const token = 'contract-fixture-token';

async function run(env) {
  const directory = mkdtempSync(join(tmpdir(), 'howl2go-smoke-contract-'));
  try {
    const child = spawn(process.execPath, [join(root, 'scripts/performance/run-smoke.mjs')], {
      cwd: root,
      env: {
        ...process.env,
        BASE_URL: '', FRONTEND_URL: '', BACKEND_URL: '',
        TEST_EMAIL: email, TEST_PASSWORD: password,
        TARGET_ENV: 'local', COMPONENT: 'all', SMOKE_DURATION: '1s', HTTP_TIMEOUT: '2s',
        OUTPUT_DIR: directory, SMOKE_RUN_ID: 'contract', ...env,
      },
      stdio: ['ignore', 'pipe', 'pipe'],
    });
    let output = '';
    child.stdout.on('data', (chunk) => { output += chunk; });
    child.stderr.on('data', (chunk) => { output += chunk; });
    const [status] = await once(child, 'close');
    const report = JSON.parse(readFileSync(join(directory, 'contract/summary.json'), 'utf8'));
    for (const secret of [password, token]) {
      assert.ok(!JSON.stringify(report).includes(secret));
      assert.ok(!output.includes(secret));
    }
    return { status, report, output };
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
}

test('real k6 execution accepts healthy contracts and rejects broken ones', { timeout: 120000 }, async (t) => {
  let mode = 'healthy';
  let cartReads = 0;
  const server = http.createServer(async (req, res) => {
    let raw = '';
    for await (const chunk of req) raw += chunk;
    const send = (status, body) => {
      res.writeHead(status, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify(body));
    };
    if (req.url === '/') {
      if (mode === 'redirect') {
        res.writeHead(302, { Location: '/login' });
        return res.end();
      }
      res.writeHead(200, { 'Content-Type': 'text/html' });
      return res.end('<!doctype html><title>Howl2Go - Smoke fixture</title>');
    }
    if (req.url === '/api/health/live') return send(mode === 'missing-health' ? 404 : 200, { status: 'ok' });
    if (req.url === '/api/health/ready') return send(mode === 'not-ready' ? 503 : 200, { status: 'ready' });
    if (mode === 'slow') await new Promise((done) => setTimeout(done, 350));
    if (req.url === '/api/users/login') {
      if (mode === 'slow-login') await new Promise(done => setTimeout(done, 450));
      if (mode === 'slow-auth') await new Promise(done => setTimeout(done, 1100));
      const body = JSON.parse(raw);
      if (mode === 'unauthorized' || body.email !== email || body.password !== password) return send(401, { success: false });
      res.setHeader('Set-Cookie', 'howl2go.sid=contract-session; Path=/; HttpOnly');
      return send(200, { success: true, data: { accessToken: token, user: { id: 'smoke-user', email } } });
    }
    if (req.headers.authorization !== `Bearer ${token}`) return send(401, { success: false });
    if (req.url === '/api/users/profile') {
      return send(200, { success: true, data: { user: { id: mode === 'bad-body' ? 'wrong-user' : 'smoke-user', email, isActive: true } } });
    }
    if (req.url === '/api/cart') {
      if (!req.headers.cookie?.includes('howl2go.sid=contract-session')) return send(400, { success: false });
      cartReads += 1;
      return send(200, { success: true, data: { cart: {
        id: mode === 'session-loss' ? `new-cart-${cartReads}` : 'smoke-cart',
        items: [], userId: 'smoke-user', totalItems: 0, totalPrice: 0,
      } } });
    }
    return send(404, { success: false });
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(() => new Promise((done) => server.close(done)));
  const base = `http://127.0.0.1:${server.address().port}`;

  for (const component of ['all', 'frontend', 'backend']) {
    await t.test(`healthy ${component} checks pass`, async () => {
      const result = await run({ BASE_URL: base, COMPONENT: component });
      assert.equal(result.status, 0, result.output);
      assert.equal(result.report.passed, true, result.output);
      assert.ok(result.report.metrics.smoke_completed_iterations.values.count > 0);
    });
  }
  for (const broken of ['bad-body', 'not-ready', 'unauthorized', 'session-loss', 'redirect', 'missing-health', 'slow']) {
    await t.test(`${broken} fails and preserves its JSON report`, async () => {
      mode = broken;
      const result = await run({ BASE_URL: base });
      assert.notEqual(result.status, 0, result.output);
      assert.equal(result.report.passed, false);
      assert.ok(result.report.thresholds.some((threshold) => threshold.passed === false));
      if (broken === 'slow') {
        assert.ok(result.report.thresholds.some((threshold) => threshold.metric === 'backend_core_duration' && !threshold.passed));
      }
    });
  }
  mode = 'healthy';
  await t.test('password hashing latency does not inflate the core guard', async () => {
    mode = 'slow-login';
    const result = await run({ BASE_URL: base });
    assert.equal(result.status, 0, result.output);
    assert.equal(result.report.passed, true);
    assert.ok(result.report.metrics.backend_auth_duration.values['p(95)'] >= 400);
    mode = 'healthy';
  });
  await t.test('a password-route slowdown still fails its separate guard', async () => {
    mode = 'slow-auth';
    const result = await run({ BASE_URL: base });
    assert.notEqual(result.status, 0);
    assert.ok(result.report.thresholds.some(t => t.metric === 'backend_auth_duration' && !t.passed));
    mode = 'healthy';
  });
  await t.test('a timed-out request fails', async () => {
    mode = 'slow';
    const result = await run({ BASE_URL: base, HTTP_TIMEOUT: '100ms' });
    assert.notEqual(result.status, 0);
    assert.equal(result.report.passed, false);
    mode = 'healthy';
  });
  await t.test('inherited threshold-disable settings cannot bypass checks', async () => {
    mode = 'bad-body';
    const result = await run({ BASE_URL: base, K6_NO_THRESHOLDS: 'true' });
    assert.notEqual(result.status, 0);
    assert.equal(result.report.passed, false);
    mode = 'healthy';
  });
  await t.test('separate component URLs work', async () => {
    const result = await run({ FRONTEND_URL: base, BACKEND_URL: base });
    assert.equal(result.status, 0, result.output);
  });
  await t.test('an unreachable target fails', async () => {
    const result = await run({ COMPONENT: 'frontend', FRONTEND_URL: 'http://127.0.0.1:1', HTTP_TIMEOUT: '100ms' });
    assert.notEqual(result.status, 0);
    assert.equal(result.report.passed, false);
  });
  await t.test('invalid configuration produces a failed report without leaking a URL password', async () => {
    const result = await run({ COMPONENT: 'frontend', FRONTEND_URL: `http://user:${password}@localhost` });
    assert.equal(result.status, 1);
    assert.equal(result.report.passed, false);
    assert.match(result.report.reason, /base URL/);
  });
  await t.test('missing k6 produces a failed report', async () => {
    const result = await run({ BASE_URL: base, K6_BIN: join(root, 'does-not-exist-k6') });
    assert.equal(result.status, 1);
    assert.match(result.report.reason, /Could not start k6/);
  });
  await t.test('the wrapper rejects a successful process without measurements', async () => {
    const result = await run({ BASE_URL: base, K6_BIN: '/usr/bin/true' });
    assert.equal(result.status, 1);
    assert.equal(result.report.passed, false);
    assert.match(result.report.reason, /Missing measurements/);
  });
});
