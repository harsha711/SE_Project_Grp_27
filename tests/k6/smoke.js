/* global __ENV */
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Counter, Trend } from 'k6/metrics';
import { readConfig, thresholdsFor, createReport } from './lib/config.mjs';

const config = readConfig(__ENV);
const requests = new Counter('smoke_requests');
const completed = new Counter('smoke_completed_iterations');
const frontendDuration = new Trend('frontend_page_duration', true);
const backendDuration = new Trend('backend_core_duration', true);
const authDuration = new Trend('backend_auth_duration', true);

export const options = {
  scenarios: {
    smoke: { executor: 'constant-vus', vus: 1, duration: config.duration, gracefulStop: '10s' },
  },
  noCookiesReset: true,
  thresholds: thresholdsFor(config),
  summaryTrendStats: ['min', 'med', 'avg', 'max', 'p(95)', 'p(99)'],
  // Aggregate reports contain stable route names, not request bodies or tokens.
  systemTags: ['method', 'name', 'status', 'scenario', 'expected_response'],
};

function params(endpoint, component, headers = {}) {
  return {
    timeout: config.timeout,
    redirects: 0,
    headers,
    tags: { name: endpoint, endpoint, component },
  };
}

function json(response) {
  try {
    return response.json();
  } catch {
    return null;
  }
}

function validate(response, endpoint, predicate, latency) {
  requests.add(1, { endpoint });
  if (latency) latency.add(response.timings.duration);
  return check(response, {
    [`${endpoint}: status and response are valid`]: (result) => result.status === 200 && predicate(result),
  });
}

function backendChecks() {
  let valid = true;
  for (const [endpoint, path, expected] of [
    ['liveness', '/api/health/live', 'ok'],
    ['readiness', '/api/health/ready', 'ready'],
  ]) {
    const response = http.get(`${config.backendUrl}${path}`, params(endpoint, 'backend'));
    valid = validate(response, endpoint, (result) => json(result)?.status === expected) && valid;
  }

  const login = http.post(
    `${config.backendUrl}/api/users/login`,
    JSON.stringify({ email: config.email, password: config.password }),
    params('login', 'backend', { 'Content-Type': 'application/json' }),
  );
  const loginBody = json(login);
  const loginValid = validate(login, 'login', () =>
    loginBody?.success === true &&
    typeof loginBody.data?.accessToken === 'string' && loginBody.data.accessToken.length > 0 &&
    typeof loginBody.data.user?.id === 'string' && loginBody.data.user.id.length > 0 &&
    loginBody.data.user.email === config.email,
  authDuration);
  // Do not send anonymous requests that could make optional auth look healthy.
  if (!loginValid) return false;

  const userId = loginBody.data.user.id;
  const headers = { Authorization: `Bearer ${loginBody.data.accessToken}` };
  const profile = http.get(`${config.backendUrl}/api/users/profile`, params('profile', 'backend', headers));
  valid = validate(profile, 'profile', (result) => {
    const body = json(result);
    return body?.success === true && body.data?.user?.id === userId &&
      body.data.user.email === config.email && body.data.user.isActive === true;
  }, backendDuration) && valid;

  let cartId;
  for (const endpoint of ['cart', 'cart_repeat']) {
    const response = http.get(`${config.backendUrl}/api/cart`, params(endpoint, 'backend', headers));
    valid = validate(response, endpoint, (result) => {
      const body = json(result);
      const cart = body?.data?.cart;
      const matches = body?.success === true && typeof cart?.id === 'string' && cart.id.length > 0 &&
        Array.isArray(cart.items) && cart.userId === userId &&
        Number.isInteger(cart.totalItems) && cart.totalItems >= 0 &&
        Number.isFinite(cart.totalPrice) && cart.totalPrice >= 0 &&
        (endpoint !== 'cart_repeat' || cart.id === cartId);
      if (endpoint === 'cart' && matches) cartId = cart.id;
      return matches;
    }, backendDuration) && valid;
  }
  return valid;
}

export default function () {
  let valid = true;
  if (config.frontendUrl) {
    const response = http.get(`${config.frontendUrl}/`, params('frontend_page', 'frontend'));
    valid = validate(response, 'frontend_page', (result) =>
      /text\/html/i.test(result.headers['Content-Type'] || '') &&
      /<title>Howl2Go(?:\s|\s*-)[^<]*<\/title>/i.test(result.body || ''),
    frontendDuration);
  }
  if (config.backendUrl) valid = backendChecks() && valid;
  if (valid) completed.add(1);
  sleep(1);
}

export function handleSummary(data) {
  const report = createReport(data, config);
  return {
    [__ENV.SMOKE_SUMMARY_PATH || 'smoke-summary.json']: `${JSON.stringify(report, null, 2)}\n`,
    stdout: `HOWL2GO ${config.component} smoke: ${report.passed ? 'PASS' : 'FAIL'}\n` +
      report.thresholds.filter((threshold) => !threshold.passed)
        .map((threshold) => `FAIL ${threshold.metric}: ${threshold.expression}\n`).join(''),
  };
}
