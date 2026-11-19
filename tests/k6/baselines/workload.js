/* global __ENV, open */
import http from 'k6/http';
import execution from 'k6/execution';
import { Counter, Trend } from 'k6/metrics';
import { measurement, thresholdsFor } from './config.mjs';

// Callers must validate configuration and account files before starting k6.
const config = JSON.parse(__ENV.PERF_K6_CONFIG);
const users = JSON.parse(open(__ENV.PERF_USERS_FILE));
const requests = new Counter('perf_requests');
const failures = new Counter('perf_failures');
const latency = new Trend('perf_latency', true);
const elapsed = new Trend('perf_elapsed_ms', true);

export const options = {
  scenarios: config.scenarios,
  thresholds: thresholdsFor(),
  setupTimeout: '5m',
  summaryTrendStats: ['min', 'med', 'avg', 'max', 'p(95)', 'p(99)'],
  systemTags: ['method', 'name', 'status', 'scenario', 'expected_response'],
  // Cookies and bearer tokens are supplied explicitly for each selected account.
  noCookiesReset: true,
};

function body(response) {
  try { return response.json(); } catch { return null; }
}

function params(name, session) {
  const jar = new http.CookieJar();
  for (const [key, values] of Object.entries(session?.cookies || {})) {
    for (const value of values) jar.set(config.backendUrl, key, value);
  }
  return { jar, timeout: config.timeout, redirects: 0,
    headers: { 'Content-Type': 'application/json',
      ...(session ? { Authorization: `Bearer ${session.token}` } : {}) },
    tags: { name, operation: name },
  };
}

function loginResponse(user, name = 'setup_login') {
  return http.post(`${config.backendUrl}/api/users/login`,
    JSON.stringify({ email: user.email, password: user.password }), params(name));
}

function validLogin(response, user) {
  const data = body(response);
  return response.status === 200 && data?.success === true &&
    typeof data.data?.accessToken === 'string' && data.data.accessToken.length > 0 &&
    typeof data.data.user?.id === 'string' && data.data.user.id.length > 0 &&
    data.data.user.email === user.email;
}

export function setup() {
  for (const [path, status] of [['live', 'ok'], ['ready', 'ready']]) {
    const response = http.get(`${config.backendUrl}/api/health/${path}`, params(`setup_${path}`));
    if (response.status !== 200 || body(response)?.status !== status) {
      throw new Error('Backend health preflight failed; no measured traffic was sent');
    }
  }
  const version = http.get(`${config.backendUrl}/api/health`, params('setup_version'));
  if (version.status !== 200 || body(version)?.version !== config.appVersion) {
    throw new Error('Deployed app version does not match the run metadata');
  }
  const sessions = [];
  for (const user of users) {
    const response = loginResponse(user);
    if (!validLogin(response, user)) throw new Error('Test account login preflight failed');
    const session = { token: body(response).data.accessToken, userId: body(response).data.user.id,
      cookies: Object.fromEntries(Object.entries(response.cookies).map(([name, values]) =>
        [name, values.map(cookie => cookie.value)])) };
    const cartParams = params('setup_cart', session);
    const first = http.get(`${config.backendUrl}/api/cart`, cartParams);
    // Persist any session cookie issued on the first cart read, outside measurement.
    session.cookies = cartParams.jar.cookiesForURL(config.backendUrl);
    const second = http.get(`${config.backendUrl}/api/cart`, params('setup_cart_repeat', session));
    const firstCart = body(first)?.data?.cart;
    const secondCart = body(second)?.data?.cart;
    if (first.status !== 200 || second.status !== 200 || body(first)?.success !== true ||
        body(second)?.success !== true || !firstCart?.id || firstCart.id !== secondCart?.id ||
        secondCart.userId !== session.userId || !Array.isArray(secondCart.items) ||
        secondCart.totalItems !== config.cartItemsPerUser || !Object.keys(session.cookies).length) {
      throw new Error('Cart/session/dataset preflight failed; use stable dedicated test accounts');
    }
    session.cartId = secondCart.id;
    sessions.push(session);
  }
  return sessions;
}

function select(sessions) {
  // Rotation is deterministic and independent of VU scheduling, unlike Math.random().
  return execution.scenario.iterationInTest % sessions.length;
}

function record(operation, response, valid) {
  requests.add(1, { operation });
  failures.add(valid ? 0 : 1);
  latency.add(response.timings.duration, { operation });
  elapsed.add(Date.now() - execution.scenario.startTime);
}

export function cart(sessions) {
  const session = sessions[select(sessions)];
  const response = http.get(`${config.backendUrl}/api/cart`, params('cart', session));
  const data = body(response);
  const value = data?.data?.cart;
  record('cart', response, response.status === 200 && data?.success === true &&
    value?.id === session.cartId && value.userId === session.userId &&
    Array.isArray(value.items) && value.totalItems === config.cartItemsPerUser &&
    Number.isFinite(value.totalPrice) && value.totalPrice >= 0);
}

export function login(sessions) {
  const user = users[select(sessions)];
  const response = loginResponse(user, 'login');
  record('login', response, validLogin(response, user));
}

export function profile(sessions) {
  const index = select(sessions);
  const session = sessions[index];
  const response = http.get(`${config.backendUrl}/api/users/profile`, params('profile', session));
  const data = body(response);
  record('profile', response, response.status === 200 && data?.success === true &&
    data.data?.user?.id === session.userId && data.data.user.email === users[index].email &&
    data.data.user.isActive === true);
}

export function handleSummary(data) {
  return {
    [__ENV.PERF_SUMMARY_PATH]: `${JSON.stringify(measurement(data, config.seconds), null, 2)}\n`,
    stdout: `HOWL2GO ${config.phase}: ${data.metrics.perf_requests?.values?.count || 0} measured core requests\n`,
  };
}
