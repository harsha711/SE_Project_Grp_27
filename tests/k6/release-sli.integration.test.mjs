import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { once } from 'node:events';
import { spawn } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { randomBytes } from 'node:crypto';

test('real k6 staging workload validates sessions, body failures and latency', { timeout: 60000 }, async t => {
  const directory = mkdtempSync(join(tmpdir(), 'release-sli-'));
  t.after(() => rmSync(directory, { recursive: true, force: true }));
  const password = randomBytes(16).toString('hex');
  let mode = 'healthy';
  let cartReads = 0;
  let writeAttempts = 0;
  const server = http.createServer(async (req, res) => {
    for await (const _chunk of req) { /* drain request before reusing the connection */ }
    if (req.url === '/remote-write') { writeAttempts += 1; res.statusCode = 503; return res.end(); }
    if (mode === 'slow' && req.url !== '/api/health') await new Promise(resolve => setTimeout(resolve, 350));
    res.setHeader('Content-Type', 'application/json');
    const send = data => res.end(JSON.stringify(data));
    if (req.url === '/api/health') return send({ version: 'a'.repeat(40) });
    if (req.url === '/api/users/login') {
      res.setHeader('Set-Cookie', 'howl2go.sid=fixture-session; Path=/; HttpOnly');
      return send({ success: true, data: { accessToken: 'fixture-token', user: { id: 'user', email: 'fixture@example.com' } } });
    }
    if (req.headers.authorization !== 'Bearer fixture-token') { res.statusCode = 401; return send({ success: false }); }
    if (req.url === '/api/cart') {
      cartReads += 1;
      if (cartReads > 1 && !req.headers.cookie?.includes('howl2go.sid=fixture-session')) {
        res.statusCode = 400;
        return send({ success: false });
      }
      res.setHeader('Set-Cookie', 'howl2go.sid=fixture-session; Path=/; HttpOnly');
      return send({ success: true, data: { cart: { id: mode === 'body' ? 'changed-cart' : 'cart',
        userId: 'user', items: [], totalPrice: 0 } } });
    }
    return send({ success: true, data: { user: { id: mode === 'body' ? 'wrong' : 'user',
      email: 'fixture@example.com', isActive: true } } });
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(() => new Promise(resolve => server.close(resolve)));
  for (const candidate of ['healthy', 'body', 'slow', 'receiver-unavailable']) {
    await t.test(candidate, async () => {
      mode = candidate;
      cartReads = 0;
      const path = join(directory, candidate + '.json');
      const remoteWrite = candidate === 'receiver-unavailable';
      const child = spawn(process.env.K6_BIN || 'k6', ['run', '--quiet', '--no-thresholds=false',
        ...(remoteWrite ? ['--out', 'experimental-prometheus-rw'] : []),
        '--summary-mode=compact', 'tests/k6/release-sli.js'], { env: { PATH: process.env.PATH,
        HOME: directory, K6_NO_USAGE_REPORT: 'true',
        K6_PROMETHEUS_RW_SERVER_URL: `http://127.0.0.1:${server.address().port}/remote-write`,
        TEST_EMAIL: 'fixture@example.com', TEST_PASSWORD: password, RELEASE_SLI_SUMMARY: path,
        RELEASE_SLI_CONFIG: JSON.stringify({ backend_url: `http://127.0.0.1:${server.address().port}`,
          seconds: 4, version: 'a'.repeat(40), release: 'release/fixture', run_id: '123.1', check: 'staging-sli',
          limits: { MAX_ERROR_RATIO: 0.01, BACKEND_CORE_MAX_P95_SECONDS: 0.3, BACKEND_AUTH_MAX_P95_SECONDS: 1 } }) },
      stdio: ['ignore', 'pipe', 'pipe'] });
      let output = '';
      child.stdout.on('data', chunk => { output += chunk; });
      child.stderr.on('data', chunk => { output += chunk; });
      const [code] = await once(child, 'close');
      const report = JSON.parse(readFileSync(path));
      assert.equal(code === 0, candidate === 'healthy' || remoteWrite, output);
      if (remoteWrite) {
        assert.ok(writeAttempts > 0, 'k6 must attempt the rejected write');
        assert.equal(report.metrics.release_failures.values.count, 0);
      }
      assert.ok(report.metrics.release_requests.values.count >= 20, output);
      assert.ok(report.metrics['release_requests{operation:login}'].values.count > 0);
      assert.ok(report.metrics['release_requests{operation:profile}'].values.count > 0);
      assert.equal(output.includes(password), false);
      assert.equal(JSON.stringify(report).includes(password), false);
    });
  }
});
