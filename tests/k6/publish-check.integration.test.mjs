import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { once } from 'node:events';
import { spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

test('failed remote writes are rejected by readback even when k6 exits zero', { timeout: 60000 }, async t => {
  const directory = mkdtempSync(join(tmpdir(), 'publish-check-'));
  t.after(() => rmSync(directory, { recursive: true, force: true }));
  let writes = 0;
  const server = http.createServer(async (req, res) => {
    for await (const _chunk of req) { /* drain the rejected remote-write request */ }
    if (req.method === 'POST') { writes += 1; res.statusCode = 503; return res.end(); }
    res.setHeader('Content-Type', 'application/json');
    res.end(JSON.stringify({ status: 'success', data: { resultType: 'vector', result: [] } }));
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(() => new Promise(resolve => server.close(resolve)));
  const base = `http://127.0.0.1:${server.address().port}`;
  const payload = join(directory, 'metrics.json');
  const labels = { namespace: 'staging', check: 'staging-sli', version: 'a'.repeat(40),
    release: 'release/fixture', run_id: '123.1', execution: 'manual-validation' };
  const metrics = { release_check_passed: 1, release_check_complete: 1 };
  writeFileSync(payload, JSON.stringify({ labels, metrics }));
  const k6 = spawn(process.env.K6_BIN || 'k6', ['run', '--quiet', '--out',
    'experimental-prometheus-rw', 'tests/k6/publish-check.js'], { env: {
    PATH: process.env.PATH, HOME: directory, K6_NO_USAGE_REPORT: 'true',
    RELEASE_CHECK_METRICS_FILE: payload, K6_PROMETHEUS_RW_SERVER_URL: base + '/api/v1/write',
  }, stdio: ['ignore', 'pipe', 'pipe'] });
  let output = '';
  k6.stdout.on('data', chunk => { output += chunk; });
  k6.stderr.on('data', chunk => { output += chunk; });
  const [code] = await once(k6, 'close');
  assert.equal(code, 0, output);
  assert.ok(writes > 0, 'receiver must actually reject a write');
  const python = spawn(process.env.PYTHON_BIN || 'python3', ['-c',
    `import sys,time,json;sys.path.insert(0,'scripts/release');from publish_check import verify;` +
    `verify(${JSON.stringify(base)},json.loads(${JSON.stringify(JSON.stringify(labels))}),` +
    `json.loads(${JSON.stringify(JSON.stringify(metrics))}),time.time())`],
  { stdio: ['ignore', 'pipe', 'pipe'] });
  let failure = '';
  python.stdout.on('data', chunk => { failure += chunk; });
  python.stderr.on('data', chunk => { failure += chunk; });
  const [status] = await once(python, 'close');
  assert.equal(status, 1, failure);
  assert.match(failure, /publication_not_observed/);
});
