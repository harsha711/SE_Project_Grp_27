// Test traffic for one component during a release. Run by synthetic-traffic.sh.
import http from 'k6/http';
import { check } from 'k6';
import { Counter, Rate } from 'k6/metrics';

const COMPONENT = __ENV.COMPONENT;
const NAMESPACE = __ENV.NAMESPACE;
const BASE_URL = __ENV.BASE_URL;
const HOST = __ENV.HOST_HEADER || '';
const RATE = Number(__ENV.RATE || 5);
const DURATION = __ENV.DURATION || '330s';
const EMAIL = __ENV.TEST_USER_EMAIL;
const PASSWORD = __ENV.TEST_USER_PASSWORD;
const FOOD_ITEM_ID = __ENV.FOOD_ITEM_ID || '';

const failed = new Rate('release_request_failed');
const connectionFailures = new Counter('release_connection_failures');
const unexpected = new Counter('release_unexpected');

// A backend journey is about 5.5 requests, so 2 journeys every 11 s per request a second
const backendScenarios = {
  journey: { executor: 'constant-arrival-rate', rate: Math.max(1, Math.round(RATE * 2)), timeUnit: '11s', duration: DURATION, preAllocatedVUs: 5, maxVUs: 20 },
};
const frontendScenarios = {
  pages: { executor: 'constant-arrival-rate', exec: 'frontendPages', rate: Math.max(1, Math.round(RATE * 9)), timeUnit: '10s', duration: DURATION, preAllocatedVUs: 5, maxVUs: 20 },
  login: { executor: 'constant-arrival-rate', exec: 'frontendLogin', rate: Math.max(1, Math.round(RATE / 4)), timeUnit: '10s', duration: DURATION, preAllocatedVUs: 2, maxVUs: 5 },
};

export const options = {
  scenarios: COMPONENT === 'frontend' ? frontendScenarios : backendScenarios,
  // A redirect (for example to /login) is a wrong answer here, not a success
  maxRedirects: 0,
  // Keep each virtual user's session cookie across journeys, so it keeps one session and cart
  noCookiesReset: true,
  thresholds: {
    // Stops early once failures are clearly over the SLO, after a minute of data
    release_request_failed: [{ threshold: 'rate<0.01', abortOnFail: true, delayAbortEval: '60s' }],
  },
  summaryTrendStats: ['p(50)', 'p(95)', 'max'],
};

// Per virtual user
let token = '';

function send(name, method, path, body, extraHeaders, expected, timeout = '5s') {
  const headers = { 'Content-Type': 'application/json', ...extraHeaders };
  if (HOST) headers.Host = HOST;
  const res = http.request(method, `${BASE_URL}${path}`, body ? JSON.stringify(body) : null, {
    headers,
    timeout,
    tags: { name },
    responseCallback: http.expectedStatuses(...expected),
  });
  const ok = expected.includes(res.status);
  failed.add(!ok);
  if (res.status === 0) connectionFailures.add(1, { name });
  if (!ok) {
    unexpected.add(1, { name, status: String(res.status) });
    console.error(`unexpected ${name}: got ${res.status}, wanted ${expected.join(' or ')}`);
  }
  check(res, { [`${name} returned ${expected.join('/')}`]: () => ok });
  return res;
}

function backend(name, method, path, body) {
  return send(name, method, path, body, token ? { Authorization: `Bearer ${token}` } : {}, [200]);
}

// The test user is registered once. 409 means it already exists, so check the saved password still works.
// Setup runs once, so it waits longer than the traffic does: a slow first register on a busy cluster isn't a failed release.
export function setup() {
  const user = { name: 'Release Test', email: EMAIL, password: PASSWORD };
  if (COMPONENT !== 'frontend' && !FOOD_ITEM_ID) throw new Error('FOOD_ITEM_ID is required for backend traffic');
  const registerPath = COMPONENT === 'frontend' ? '/api/auth/register' : '/api/users/register';
  const registerOk = COMPONENT === 'frontend' ? [200, 409] : [201, 409];
  const registered = send('register', 'POST', registerPath, user, {}, registerOk, '30s');
  // Without this, a failed register would reach the login below and look like a wrong password
  if (!registerOk.includes(registered.status)) {
    throw new Error(`could not register ${EMAIL}: got ${registered.status}`);
  }
  const loginPath = COMPONENT === 'frontend' ? '/api/auth/login' : '/api/users/login';
  const headers = { 'Content-Type': 'application/json' };
  if (HOST) headers.Host = HOST;
  // 30 s for register plus 25 s here stays under k6's 60 s limit for all of setup, so the messages below are the ones shown
  const res = http.post(`${BASE_URL}${loginPath}`, JSON.stringify({ email: EMAIL, password: PASSWORD }), { headers, timeout: '25s' });
  if (res.status === 401) {
    throw new Error(`${EMAIL} already exists with a different password: restore the k6-test-user secret or delete that user`);
  }
  if (res.status !== 200) {
    throw new Error(`could not log in as ${EMAIL}: got ${res.status}`);
  }
  // The test traffic starts now. handleSummary gets this back as setup_data.
  return { trafficStartedAt: Math.floor(Date.now() / 1000) };
}

// One user's cart journey. Logging in on about half the journeys keeps login near 10% of requests.
export default function () {
  if (!token || Math.random() < 0.5) {
    const res = backend('login', 'POST', '/api/users/login', { email: EMAIL, password: PASSWORD });
    try {
      token = res.json('data.accessToken') || token;
    } catch {
      // The failed status is already counted
    }
  }
  backend('cart view', 'GET', '/api/cart');
  backend('cart add', 'POST', '/api/cart/items', { foodItemId: FOOD_ITEM_ID, quantity: 1 });
  backend('cart update', 'PATCH', `/api/cart/items/${FOOD_ITEM_ID}`, { quantity: 2 });
  backend('cart remove', 'DELETE', `/api/cart/items/${FOOD_ITEM_ID}`);
  backend('profile', 'GET', '/api/users/profile');
}

const pages = ['/', '/about', '/login', '/signup', '/search', '/cart'];

export function frontendPages() {
  const path = pages[Math.floor(Math.random() * pages.length)];
  send(`page ${path}`, 'GET', path, null, {}, [200]);
}

export function frontendLogin() {
  const res = send('frontend login', 'POST', '/api/auth/login', { email: EMAIL, password: PASSWORD }, {}, [200]);
  const cookie = res.cookies.accessToken && res.cookies.accessToken[0] ? `accessToken=${res.cookies.accessToken[0].value}` : '';
  send('page /dashboard', 'GET', '/dashboard', null, cookie ? { Cookie: cookie } : {}, [200]);
}

export function handleSummary(summary) {
  const m = summary.metrics;
  const value = (name, field) => (m[name] ? m[name].values[field] || 0 : 0);
  const requests = value('http_reqs', 'count');
  // Lets the gate check the traffic covered its whole Prometheus window. The pod clock is the cluster's, like
  // Prometheus's. The start comes from setup, because k6's own run time also counts setup (up to 55 s of login).
  const endedAt = Math.floor(Date.now() / 1000);
  const startedAt = (summary.setup_data || {}).trafficStartedAt || null;
  const result = {
    component: COMPONENT,
    namespace: NAMESPACE,
    target: HOST || BASE_URL,
    requests,
    failed: value('release_request_failed', 'passes'),
    failed_ratio: value('release_request_failed', 'rate'),
    connection_failures: value('release_connection_failures', 'count'),
    // Journeys k6 couldn't start because every virtual user was busy, so the target was too slow
    dropped_iterations: value('dropped_iterations', 'count'),
    p95_ms: value('http_req_duration', 'p(95)'),
    seconds: startedAt ? endedAt - startedAt : null,
    started_at: startedAt,
    ended_at: endedAt,
    passed: requests > 0 && !Object.values((m.release_request_failed || {}).thresholds || {}).some((t) => !t.ok),
  };
  return { stdout: `K6_RESULT ${JSON.stringify(result)}\n` };
}
