const BACKEND_ENDPOINTS = ['liveness', 'readiness', 'login', 'profile', 'cart', 'cart_repeat'];
const BASE_URL_PATTERN = /^(https?):\/\/(\[[\da-fA-F:]{2,45}\]|[\da-zA-Z.-]{1,253})(?::(\d{1,5}))?(\/[^\s?#]{0,2048})?$/;

function baseUrl(value, name) {
  // k6 does not provide Node's URL class. Reject credentials/query strings so
  // neither request tags nor the report can accidentally contain credentials.
  if (!value || value.length > 2048) throw new Error(`${name} must be an HTTP(S) base URL of at most 2048 characters`);
  // nosemgrep: regex_dos -- CLI URL is capped at 2048 characters; every pattern repetition is bounded.
  let url = value.trim();
  while (url.endsWith('/')) url = url.slice(0, -1);
  const match = BASE_URL_PATTERN.exec(url);
  if (!match || (match[3] && (Number(match[3]) < 1 || Number(match[3]) > 65535))) {
    throw new Error(`${name} must be an HTTP(S) base URL without credentials, query strings, or fragments`);
  }
  return url;
}

function duration(value, name) {
  const unit = value.endsWith('ms') ? 'ms' : value.slice(-1);
  const count = value.slice(0, -unit.length);
  if (!['ms', 's', 'm'].includes(unit) || count.length > 8 ||
      !Number.isInteger(Number(count)) || Number(count) <= 0 || String(Number(count)) !== count) {
    throw new Error(`${name} must be a positive integer followed by ms, s, or m`);
  }
  return value;
}

export function readConfig(env) {
  const component = env.COMPONENT || 'all';
  if (!['frontend', 'backend', 'all'].includes(component)) {
    throw new Error('COMPONENT must be frontend, backend, or all');
  }
  const environment = env.TARGET_ENV || 'staging';
  if (!['local', 'staging', 'production'].includes(environment)) {
    throw new Error('TARGET_ENV must be local, staging, or production');
  }
  const backend = component !== 'frontend';
  const frontend = component !== 'backend';
  const email = (env.TEST_EMAIL || '').trim().toLowerCase();
  const password = env.TEST_PASSWORD || '';
  if (backend && (!email || !password)) {
    throw new Error('Backend smoke checks require TEST_EMAIL and TEST_PASSWORD for a pre-provisioned test account');
  }

  return {
    component,
    environment,
    backendUrl: backend ? baseUrl(env.BACKEND_URL || env.BASE_URL, 'BACKEND_URL or BASE_URL') : null,
    frontendUrl: frontend ? baseUrl(env.FRONTEND_URL || env.BASE_URL, 'FRONTEND_URL or BASE_URL') : null,
    email,
    password,
    duration: duration(env.SMOKE_DURATION || '1m', 'SMOKE_DURATION'),
    timeout: duration(env.HTTP_TIMEOUT || '5s', 'HTTP_TIMEOUT'),
    runId: env.SMOKE_RUN_ID || 'direct-k6-run',
    commit: env.GIT_SHA || 'unknown',
    version: env.APP_VERSION || 'unknown',
    endpoints: [...(frontend ? ['frontend_page'] : []), ...(backend ? BACKEND_ENDPOINTS : [])],
  };
}

export function thresholdsFor(config) {
  const thresholds = {
    checks: ['rate==1'],
    http_req_failed: ['rate==0'],
    smoke_completed_iterations: ['count>0'],
  };
  for (const endpoint of config.endpoints) {
    thresholds[`smoke_requests{endpoint:${endpoint}}`] = ['count>0'];
  }
  if (config.frontendUrl) thresholds.frontend_page_duration = ['p(95)<500'];
  if (config.backendUrl) {
    thresholds.backend_core_duration = ['p(95)<300'];
    thresholds.backend_auth_duration = ['p(95)<1000'];
  }
  return thresholds;
}

export function createReport(data, config) {
  const metrics = data.metrics || {};
  const thresholds = Object.entries(thresholdsFor(config)).flatMap(([metric, expressions]) =>
    expressions.map((expression) => ({
      metric,
      expression,
      passed: metrics[metric]?.thresholds?.[expression]?.ok === true,
    })),
  );
  return {
    schema_version: 1,
    test: 'howl2go-smoke',
    run_id: config.runId,
    generated_at: new Date().toISOString(),
    environment: config.environment,
    component: config.component,
    source_commit: config.commit,
    app_version: config.version,
    targets: { frontend: config.frontendUrl, backend: config.backendUrl },
    duration: config.duration,
    passed: thresholds.every((threshold) => threshold.passed),
    thresholds,
    metrics,
  };
}
