// Test-only fault injection, used to show that the release checks catch a bad release.
// Off unless FAULT_ERROR_RATE or FAULT_LATENCY_MS is set. Never set these in deploy/.

// Plain decimals only, so a typo like 0x1 or 1e3 is refused instead of read as another number
const parseSetting = (name, value, isValid, expected) => {
  if (value === undefined || value === '') {
    return 0;
  }
  const text = value.trim();
  const number = /^\d+(\.\d+)?$/.test(text) ? Number(text) : Number.NaN;
  if (!isValid(number)) {
    throw new Error(`${name} must be ${expected}, got '${value}'`);
  }
  return number;
};

const isWholeNumber = (n) => Number.isInteger(n) && n >= 0;

/**
 * Builds the fault middleware from the FAULT_* settings, or returns null when no fault is set.
 * Invalid settings throw, so a typo stops the backend instead of silently running without the fault.
 * random and now can be replaced in tests.
 */
export const createFaultInjection = (settings, { random = Math.random, now = Date.now } = {}) => {
  const errorRate = parseSetting('FAULT_ERROR_RATE', settings.errorRate, (n) => n >= 0 && n <= 1, 'a number from 0 to 1');
  // Capped at a minute: longer than any check needs, and far below setTimeout's limit
  // nosemgrep: eval_nodejs -- settings come from FAULT_LATENCY_MS in env.js, not from a request
  const latencyMs = parseSetting(
    'FAULT_LATENCY_MS',
    settings.latencyMs,
    (n) => isWholeNumber(n) && n <= 60000,
    'a whole number of milliseconds up to 60000'
  );
  const delayStartS = parseSetting('FAULT_DELAY_START_S', settings.delayStartS, isWholeNumber, 'a whole number of seconds');

  if (errorRate === 0 && latencyMs === 0) {
    return null;
  }

  console.warn(
    `Fault injection is on (test only): error rate ${errorRate}, ${latencyMs} ms added, starting ${delayStartS} s after startup`
  );
  const startsAt = now() + delayStartS * 1000;

  // app.js mounts this after /api/health and /metrics, so probes and scrapes never reach it
  return (req, res, next) => {
    if (now() < startsAt) {
      return next();
    }

    if (random() < errorRate) {
      // The request still reaches its route and handler, so the 500 is recorded under that route
      // like a real failure would be. Only answers that would have succeeded fail: a client's own
      // mistake (4xx) keeps its status. Every API response goes through res.json.
      const json = res.json.bind(res);
      res.json = (body) => {
        if (res.statusCode >= 400) {
          return json(body);
        }
        res.status(500);
        return json({ success: false, message: 'Injected fault' });
      };
    }

    if (latencyMs > 0) {
      const timer = setTimeout(next, latencyMs);
      // A client that gave up must not have its request run later
      res.on('close', () => clearTimeout(timer));
    } else {
      next();
    }
  };
};
