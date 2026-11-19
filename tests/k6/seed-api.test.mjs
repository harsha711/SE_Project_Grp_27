import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { once } from 'node:events';
import { spawn } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { fileURLToPath } from 'node:url';

const script = fileURLToPath(new URL('../../scripts/performance/seed-smoke-api.mjs', import.meta.url));

test('API account provisioning is explicit, idempotent and never resets existing credentials', async t => {
  const password = randomBytes(16).toString('hex');
  const email = 'k6.smoke@example.com';
  const token = 'private-fixture-token';
  let account;
  let requests = 0;
  let registrations = 0;
  let ready = true;
  let role = 'user';
  const user = () => ({ id: 'smoke-user', email, role, isActive: true });
  const server = http.createServer(async (req, res) => {
    requests++;
    let raw = '';
    for await (const chunk of req) raw += chunk;
    const body = raw ? JSON.parse(raw) : undefined;
    const send = (status, data) => {
      res.writeHead(status, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify(data));
    };
    if (req.url === '/api/health/ready') return send(ready ? 200 : 503, { status: ready ? 'ready' : 'not-ready' });
    if (req.url === '/api/users/login') {
      return send(account === body.password ? 200 : 401,
        { success: true, data: { user: user(), accessToken: token } });
    }
    if (req.url === '/api/users/register') {
      registrations++;
      if (account) return send(409, { success: false });
      assert.equal(body.name, 'k6 Smoke User');
      assert.equal(body.email, email);
      assert.equal(body.role, undefined);
      account = body.password;
      return send(201, { success: true, data: { user: user(), accessToken: token } });
    }
    if (req.url === '/api/users/profile') {
      assert.equal(req.headers.authorization, `Bearer ${token}`);
      return send(200, { success: true, data: { user: user() } });
    }
    return send(404, {});
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(() => new Promise(done => server.close(done)));
  const run = async (overrides = {}, args = ['--confirm-staging']) => {
    const env = { ...process.env, TARGET_ENV: 'staging', BASE_URL: '',
      BACKEND_URL: `http://127.0.0.1:${server.address().port}`, TEST_EMAIL: email, TEST_PASSWORD: password,
      ...overrides };
    const child = spawn(process.execPath, [script, ...args], { env, stdio: ['ignore', 'pipe', 'pipe'] });
    let output = '';
    child.stdout.on('data', part => { output += part; });
    child.stderr.on('data', part => { output += part; });
    const [status] = await once(child, 'close');
    for (const secret of [password, token, env.TEST_PASSWORD, env.TEST_EMAIL]) {
      if (secret) assert.ok(!output.includes(secret));
    }
    return { status, output };
  };

  await t.test('unsafe inputs are refused before making any request', async () => {
    for (const overrides of [{ TARGET_ENV: 'production' }, { TARGET_ENV: '' },
      { TEST_PASSWORD: 'short' }, { TEST_EMAIL: 'invalid' },
      { BACKEND_URL: `http://user:${password}@localhost` }]) {
      assert.equal((await run(overrides)).status, 1);
    }
    assert.equal((await run({}, [])).status, 1);
    assert.equal((await run({}, ['--confirm-staging', 'extra'])).status, 1);
    assert.equal(requests, 0);
  });
  await t.test('an unready target never receives a registration', async () => {
    ready = false;
    assert.equal((await run()).status, 1);
    assert.equal(registrations, 0);
    ready = true;
  });
  await t.test('first run creates and verifies one normal-user account', async () => {
    const result = await run();
    assert.equal(result.status, 0, result.output);
    assert.equal(registrations, 1);
    assert.equal(account, password);
  });
  await t.test('a repeat verifies the account without another registration', async () => {
    const result = await run();
    assert.equal(result.status, 0, result.output);
    assert.equal(registrations, 1);
  });
  await t.test('different credentials never overwrite or reset an existing account', async () => {
    assert.equal((await run({ TEST_PASSWORD: randomBytes(16).toString('hex') })).status, 1);
    assert.equal(account, password);
  });
  await t.test('an administrator account is not accepted as the smoke user', async () => {
    const before = registrations;
    role = 'admin';
    assert.equal((await run()).status, 1);
    assert.equal(registrations, before);
  });
});
