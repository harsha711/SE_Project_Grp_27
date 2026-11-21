import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { once } from 'node:events';
import { spawn, spawnSync } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { fixture, inventory, root } from './test-fixtures.mjs';

const k6 = process.env.K6_BIN || 'k6';
const available = spawnSync(k6, ['version'], { timeout: 10000 }).status === 0;

async function invoke(f) {
  const child = spawn(process.execPath, ['scripts/performance/run-baseline.mjs'], {
    cwd: root, env: { ...process.env, ...f.env, K6_BIN: k6 }, stdio: ['ignore', 'pipe', 'pipe'],
  });
  let output = '';
  child.stdout.on('data', chunk => { output += chunk; });
  child.stderr.on('data', chunk => { output += chunk; });
  const [code] = await once(child, 'close');
  const directory = join(f.directory, 'output', f.env.PERF_PLATFORM, 'fixture');
  const report = JSON.parse(readFileSync(join(directory, 'report.json')));
  return { code, report, output, directory };
}

test('real k6 validates workload, sessions, metadata, failures, and three-repeat reporting',
  { skip: !available && 'Install k6 or set K6_BIN to run real HTTP integration tests', timeout: 120000 }, async t => {
    let mode = 'healthy';
    let cartRequests = 0;
    const token = randomBytes(20).toString('hex');
    const cookie = randomBytes(20).toString('hex');
    const user = { email: 'fixture@example.invalid', password: 'fixture-password-only' };
    const server = http.createServer(async (request, response) => {
      const send = (code, value) => {
        response.writeHead(code, { 'Content-Type': 'application/json' });
        response.end(JSON.stringify(value));
      };
      if (request.url.startsWith('/api/v1/query_range')) {
        const url = new URL(request.url, 'http://127.0.0.1');
        const start = Number(url.searchParams.get('start'));
        const end = Number(url.searchParams.get('end'));
        const step = Number(url.searchParams.get('step'));
        const value = url.searchParams.get('query').includes('cpu_usage') ? '0.2' : '1048576';
        const values = [];
        for (let time = start; time <= end; time += step) values.push([time, value]);
        return send(200, { status: 'success', data: { resultType: 'matrix',
          result: mode === 'no-metrics' ? [] : [{ metric: { pod: 'backend-abc' }, values }] } });
      }
      if (request.url === '/api/health/live') return send(200, { status: 'ok' });
      if (request.url === '/api/health/ready') return send(mode === 'not-ready' ? 503 : 200, { status: 'ready' });
      if (request.url === '/api/health') return send(200, { version: mode === 'wrong-version' ? 'other' : 'fixture' });
      if (request.url === '/api/users/login') {
        let raw = '';
        for await (const chunk of request) raw += chunk;
        const data = JSON.parse(raw);
        if (mode === 'bad-account' || data.email !== user.email || data.password !== user.password) {
          return send(401, { success: false });
        }
        response.setHeader('Set-Cookie', `howl2go.sid=${cookie}; Path=/; HttpOnly`);
        return send(200, { success: true, data: { accessToken: token, user: { id: 'fixture-user', email: user.email } } });
      }
      if (request.headers.authorization !== `Bearer ${token}`) return send(401, { success: false });
      if (request.url === '/api/users/profile') return send(200, { success: true, data: {
        user: { id: mode === 'bad-profile' ? 'wrong-user' : 'fixture-user', email: user.email, isActive: true } } });
      if (request.url === '/api/cart') {
        cartRequests++;
        if (!request.headers.cookie?.includes(`howl2go.sid=${cookie}`)) return send(400, { success: false });
        if (mode === 'server-error' && cartRequests > 2) return send(503, { success: false });
        return send(200, { success: true, data: { cart: {
          id: mode === 'session-loss' ? `cart-${cartRequests}` : 'fixture-cart',
          userId: 'fixture-user', items: [], totalItems: mode === 'dataset-mismatch' ? 2 : 0, totalPrice: 0,
        } } });
      }
      return send(404, { success: false });
    });
    server.listen(0, '127.0.0.1');
    await once(server, 'listening');
    t.after(() => new Promise(resolve => server.close(resolve)));
    const url = `http://127.0.0.1:${server.address().port}`;
    await t.test('healthy three-repeat local run records the 80/10/10 mix without credentials', async sub => {
      const f = fixture(sub, { BACKEND_URL: url });
      const result = await invoke(f);
      assert.equal(result.code, 0, result.output);
      assert.equal(result.report.completed_repeats, 3);
      assert.equal(result.report.comparable, true);
      assert.equal(result.report.staging_baseline_qualified, false);
      for (const run of result.report.runs) {
        for (const [operation, expected] of [['cart', 16], ['login', 2], ['profile', 2]]) {
          // Arrival-rate executors can dispatch one extra iteration at the stop boundary.
          assert.ok(Math.abs(run.measurement.operations[operation].requests - expected) <= 1);
        }
        assert.equal(run.measurement.dropped_iterations, 0);
        assert.equal(run.measurement.achieved_rps,
          run.measurement.requests / run.measurement.measured_seconds);
        assert.ok(run.measurement.achieved_rps >= 9 && run.measurement.achieved_rps <= 12);
      }
      for (const secret of [token, cookie, user.password, user.email]) {
        assert.equal(JSON.stringify(result.report).includes(secret), false);
        assert.equal(result.output.includes(secret), false);
      }
    });
    for (const broken of ['not-ready', 'wrong-version', 'bad-account', 'session-loss', 'dataset-mismatch', 'bad-profile', 'server-error']) {
      await t.test(`${broken} cannot produce a healthy baseline`, async sub => {
        mode = broken;
        cartRequests = 0;
        const f = fixture(sub, { BACKEND_URL: url, PERF_REPEATS: '1' });
        const result = await invoke(f);
        assert.equal(result.code, 1, result.output);
        assert.equal(result.report.comparable, false);
        assert.equal(result.report.staging_baseline_qualified, false);
        if (['not-ready', 'wrong-version', 'bad-account', 'session-loss', 'dataset-mismatch'].includes(broken)) {
          const path = join(result.directory, 'run-1.json');
          if (existsSync(path)) {
            assert.equal(JSON.parse(readFileSync(path)).requests ?? 0, 0);
          }
        }
      });
    }
    await t.test('real k6 integrates with isolated Kubernetes and Prometheus contract fixtures', async sub => {
      mode = 'healthy';
      const f = fixture(sub, { BACKEND_URL: url, PERF_PLATFORM: 'vcl', KUBE_CONTEXT: 'fixture-context',
        PROMETHEUS_URL: url, PERF_SAMPLE_SECONDS: '1' });
      f.metadata.environment = 'staging';
      f.metadata.dataset.database = 'howl2go-staging';
      writeFileSync(f.metadataFile, JSON.stringify(f.metadata));
      const kubectl = join(f.directory, 'kubectl');
      writeFileSync(kubectl, `#!${process.execPath}\nprocess.stdout.write(${JSON.stringify(JSON.stringify(inventory()))});\n`, { mode: 0o700 });
      f.env.PATH = `${f.directory}:${process.env.PATH}`;
      // The kubectl executable and metric server are fixtures, never a real cluster.
      const result = await invoke(f);
      const report = JSON.parse(readFileSync(join(f.directory, 'output/vcl/fixture/report.json')));
      assert.equal(result.code, 0, result.output);
      assert.equal(report.comparable, true);
      assert.equal(report.staging_baseline_qualified, false, 'short fixture runs never qualify');
      for (const run of report.runs) {
        assert.equal(run.telemetry.status, 'collected');
        assert.equal(run.telemetry.summary.restart_delta, 0);
        assert.equal(run.telemetry.summary.cpu_cores['backend-abc'].max, 0.2);
        assert.equal(run.telemetry.summary.memory_bytes['backend-abc'].max, 1048576);
      }
      assert.equal(JSON.stringify(report).includes('must-not-appear-in-report'), false);
    });
  });
