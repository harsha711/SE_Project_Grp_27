/* global __ENV */
import http from 'k6/http';
import execution from 'k6/execution';
import { Counter, Rate, Trend } from 'k6/metrics';

const config = JSON.parse(__ENV.RELEASE_SLI_CONFIG);
const requests = new Counter('release_requests');
const failures = new Counter('release_failures');
const errorRatio = new Rate('release_error_ratio');
const latency = new Trend('release_latency', true);
const elapsed = new Trend('release_elapsed_ms', true);
const limits = config.limits;
export const options = {
  scenarios: { core: { executor: 'constant-arrival-rate', rate: 5, timeUnit: '1s',
    duration: `${config.seconds}s`, preAllocatedVUs: 2, maxVUs: 8, gracefulStop: '5s' } },
  tags: { namespace: 'staging', check: config.check, version: config.version,
    release: config.release, run_id: config.run_id, execution: config.execution || 'manual-validation' },
  systemTags: ['method', 'name', 'status', 'scenario', 'expected_response'],
  summaryTrendStats: ['p(95)', 'max'],
  thresholds: {
    release_error_ratio: [`rate<=${limits.MAX_ERROR_RATIO}`],
    'release_latency{route_class:core}': [`p(95)<${limits.BACKEND_CORE_MAX_P95_SECONDS * 1000}`],
    'release_latency{route_class:auth}': [`p(95)<${limits.BACKEND_AUTH_MAX_P95_SECONDS * 1000}`],
    'release_requests{operation:cart}': ['count>0'],
    'release_requests{operation:login}': ['count>0'],
    'release_requests{operation:profile}': ['count>0'],
    dropped_iterations: ['count==0'],
  },
};

function body(response) { try { return response.json(); } catch { return null; } }
function params(name, session) {
  const jar = new http.CookieJar();
  for (const [key, values] of Object.entries(session?.cookies || {})) {
    for (const value of values) jar.set(config.backend_url, key, value);
  }
  return { jar, timeout: '2s', redirects: 0, tags: { name },
    headers: { 'Content-Type': 'application/json',
      ...(session ? { Authorization: `Bearer ${session.token}` } : {}) } };
}
function login() {
  return http.post(`${config.backend_url}/api/users/login`,
    JSON.stringify({ email: __ENV.TEST_EMAIL, password: __ENV.TEST_PASSWORD }), params('login'));
}
function validLogin(response) {
  const data = body(response)?.data;
  return response.status === 200 && body(response)?.success === true &&
    typeof data?.accessToken === 'string' && data.accessToken.length > 0 &&
    typeof data.user?.id === 'string' && data.user.id.length > 0 && data.user.email === __ENV.TEST_EMAIL;
}
export function setup() {
  const health = http.get(`${config.backend_url}/api/health`, params('setup_health'));
  if (health.status !== 200 || body(health)?.version !== config.version) throw new Error('Candidate health mismatch');
  const response = login();
  if (!validLogin(response)) throw new Error('Dedicated account login failed');
  const session = { token: body(response).data.accessToken, user: body(response).data.user.id, cookies: {} };
  const cartParams = params('setup_cart', session);
  const cart = http.get(`${config.backend_url}/api/cart`, cartParams);
  if (cart.status !== 200 || body(cart)?.success !== true ||
      body(cart)?.data?.cart?.userId !== session.user) throw new Error('Dedicated cart preflight failed');
  session.cart = body(cart).data.cart.id;
  session.cookies = cartParams.jar.cookiesForURL(config.backend_url);
  if (!session.cart || !Object.keys(session.cookies).length) throw new Error('Cart session missing');
  return session;
}
export default function (session) {
  // Ten scheduled iterations preserve the 80/10/10 mix without fractional arrival rates.
  const index = execution.scenario.iterationInTest % 10;
  const operation = index < 8 ? 'cart' : index === 8 ? 'login' : 'profile';
  const response = operation === 'login' ? login() : http.get(
    `${config.backend_url}/api/${operation === 'cart' ? 'cart' : 'users/profile'}`, params(operation, session));
  const data = body(response);
  const valid = operation === 'login' ? validLogin(response) : response.status === 200 && data?.success === true &&
    (operation === 'cart' ? data.data?.cart?.id === session.cart && data.data.cart.userId === session.user &&
      Array.isArray(data.data.cart.items) && Number.isFinite(data.data.cart.totalPrice) :
      data.data?.user?.id === session.user && data.data.user.email === __ENV.TEST_EMAIL && data.data.user.isActive === true);
  requests.add(1, { operation });
  failures.add(valid ? 0 : 1);
  errorRatio.add(!valid);
  latency.add(response.timings.duration, { route_class: operation === 'login' ? 'auth' : 'core' });
  elapsed.add(Date.now() - execution.scenario.startTime);
}
export function handleSummary(data) {
  const names = ['release_requests', 'release_failures', 'dropped_iterations', 'release_elapsed_ms',
    'release_latency{route_class:core}', 'release_latency{route_class:auth}',
    ...['cart', 'login', 'profile'].map(name => `release_requests{operation:${name}}`)];
  return { [__ENV.RELEASE_SLI_SUMMARY]: JSON.stringify({ metrics:
    Object.fromEntries(names.filter(name => data.metrics[name]).map(name => [name, data.metrics[name]])) }) };
}
