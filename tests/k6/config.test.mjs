import test from 'node:test';
import assert from 'node:assert/strict';
import { readConfig, createReport, thresholdsFor } from './lib/config.mjs';

const account = { TEST_EMAIL: 'K6.Smoke@example.com', TEST_PASSWORD: 'local-fixture-password' };

test('a shared ingress base URL supports combined checks', () => {
  const config = readConfig({ ...account, BASE_URL: 'https://staging.example.com/' });
  assert.equal(config.frontendUrl, 'https://staging.example.com');
  assert.equal(config.backendUrl, 'https://staging.example.com');
  assert.equal(config.email, 'k6.smoke@example.com');
  assert.equal(config.duration, '1m');
});

test('explicit component URLs override the shared base URL', () => {
  const config = readConfig({
    ...account, BASE_URL: 'https://staging.example.com',
    FRONTEND_URL: 'https://preview.example.com', BACKEND_URL: 'http://backend-preview:4000',
  });
  assert.equal(config.frontendUrl, 'https://preview.example.com');
  assert.equal(config.backendUrl, 'http://backend-preview:4000');
});

test('frontend-only checks do not require backend credentials or URL', () => {
  const config = readConfig({ COMPONENT: 'frontend', BASE_URL: 'http://[::1]:3000' });
  assert.equal(config.backendUrl, null);
  assert.deepEqual(config.endpoints, ['frontend_page']);
});

test('backend-only checks do not require a frontend URL', () => {
  const config = readConfig({ ...account, COMPONENT: 'backend', BACKEND_URL: 'http://localhost:4000/api-prefix' });
  assert.equal(config.frontendUrl, null);
  assert.ok(config.endpoints.includes('cart_repeat'));
});

test('credentials and invalid URL forms fail without echoing their values', () => {
  for (const value of [
    'https://user:private-value@example.com', 'https://example.com?token=private-value',
    'https://example.com/#private-value', 'file:///private-value', 'http://localhost:99999',
  ]) {
    assert.throws(() => readConfig({ COMPONENT: 'frontend', BASE_URL: value }), (error) => {
      assert.ok(!error.message.includes('private-value'));
      return /HTTP\(S\) base URL/.test(error.message);
    });
  }
});

test('missing configuration and invalid execution options are rejected', () => {
  const valid = { ...account, BASE_URL: 'http://localhost:4000' };
  for (const overrides of [
    { TEST_PASSWORD: '' }, { COMPONENT: 'unknown' }, { TARGET_ENV: 'unknown' },
    { SMOKE_DURATION: '0s' }, { HTTP_TIMEOUT: '-1s' }, { SMOKE_DURATION: 'forever' },
  ]) assert.throws(() => readConfig({ ...valid, ...overrides }));
  assert.throws(() => readConfig({ ...account }), /base URL/);
});

test('oversized URL input is rejected before pattern matching', () => {
  assert.throws(() => readConfig({ COMPONENT: 'frontend', BASE_URL: `http://${'a'.repeat(2048)}` }), /at most 2048/);
});

test('an empty summary cannot pass and report metadata excludes account credentials', () => {
  const config = readConfig({ ...account, BASE_URL: 'http://localhost:4000' });
  const report = createReport({}, config);
  assert.equal(report.passed, false);
  assert.ok(report.thresholds.every((threshold) => threshold.passed === false));
  assert.ok(!JSON.stringify(report).includes(account.TEST_PASSWORD));
  assert.ok(!JSON.stringify(report).includes(account.TEST_EMAIL.toLowerCase()));
});

test('backend guards separate password-route latency from core latency', () => {
  const config = readConfig({ ...account, COMPONENT: 'backend', BACKEND_URL: 'http://localhost:4000' });
  const thresholds = thresholdsFor(config);
  assert.deepEqual(thresholds.backend_core_duration, ['p(95)<300']);
  assert.deepEqual(thresholds.backend_auth_duration, ['p(95)<1000']);
  const metrics = Object.fromEntries(Object.entries(thresholds).map(([name, expressions]) => [name, {
    thresholds: Object.fromEntries(expressions.map(expression => [expression, { ok: true }])),
  }]));
  assert.equal(createReport({ metrics }, config).passed, true);
  delete metrics.backend_auth_duration;
  assert.equal(createReport({ metrics }, config).passed, false);
});
