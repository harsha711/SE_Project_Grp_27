export const MIX = Object.freeze({ cart: 0.8, login: 0.1, profile: 0.1 });

export function durationSeconds(value, name, allowZero = false) {
  const match = /^(0|[1-9]\d{0,5})(ms|s|m|h)$/.exec(value || '');
  const factors = { ms: 0.001, s: 1, m: 60, h: 3600 };
  const seconds = match ? Number(match[1]) * factors[match[2]] : NaN;
  if (!Number.isFinite(seconds) || seconds > 86400 || seconds < (allowZero ? 0 : 1)) {
    throw new Error(`${name} must be a duration between ${allowZero ? '0s' : '1s'} and 24h`);
  }
  return seconds;
}

export function integer(value, name, minimum, maximum) {
  if (!/^(0|[1-9]\d{0,8})$/.test(String(value)) || Number(value) < minimum || Number(value) > maximum) {
    throw new Error(`${name} must be an integer from ${minimum} to ${maximum}`);
  }
  return Number(value);
}

export function scenariosFor(profile, vusPerOperation) {
  const budget = integer(vusPerOperation, 'VUs per operation', 1, 1000);
  if (!profile || !['constant-arrival-rate', 'ramping-arrival-rate'].includes(profile.executor)) {
    throw new Error('Unsupported arrival-rate executor');
  }
  const constant = profile.executor === 'constant-arrival-rate';
  if (constant) durationSeconds(profile.duration, 'profile duration');
  else if (!Array.isArray(profile.stages) || !profile.stages.length) {
    throw new Error('A ramping profile must have stages');
  }
  return Object.fromEntries(Object.entries(MIX).map(([operation, weight]) => {
    const rate = (value, name, minimum = 0) => integer(value * weight,
      `${operation} ${name}; use multiples of 10 for the traffic mix`, minimum, 100000000);
    const common = {
      executor: profile.executor, exec: operation, timeUnit: '1s',
      preAllocatedVUs: budget, maxVUs: budget, gracefulStop: '10s',
    };
    const shape = constant
      ? { rate: rate(profile.rate, 'rate', 1), duration: profile.duration }
      : { startRate: rate(profile.startRate, 'start rate'),
        stages: profile.stages.map(stage => {
          durationSeconds(stage?.duration, 'stage duration');
          return { ...stage, target: rate(stage.target, 'target') };
        }) };
    return [operation, { ...common, ...shape }];
  }));
}

export function expectedRequestsFor(profile) {
  let total;
  if (profile.executor === 'constant-arrival-rate') {
    total = profile.rate * durationSeconds(profile.duration, 'profile duration');
  } else {
    let previous = profile.startRate;
    total = profile.stages.reduce((sum, stage) => {
      const requests = (previous + stage.target) / 2 * durationSeconds(stage.duration, 'stage duration');
      previous = stage.target;
      return sum + requests;
    }, 0);
  }
  return Object.fromEntries(Object.entries(MIX).map(([operation, fraction]) => [operation, total * fraction]));
}

export function thresholdsFor() {
  return {
    perf_failures: ['count==0'],
    perf_requests: ['count>0'],
    dropped_iterations: ['count==0'],
    ...Object.fromEntries(Object.keys(MIX).map(operation => [
      `perf_requests{operation:${operation}}`, ['count>0'],
    ])),
    // Export per-operation quantiles in k6 summaries; this is not a latency SLO.
    ...Object.fromEntries(Object.keys(MIX).map(operation => [
      `perf_latency{operation:${operation}}`, ['p(99)>=0'],
    ])),
  };
}

// Preserve raw measurements and threshold outcomes for downstream validation.
export function measurement(data, scheduledSeconds) {
  const metrics = data.metrics || {};
  const count = key => metrics[key]?.values?.count;
  const percentile = key => {
    const values = metrics[key]?.values || {};
    return { p50_ms: values.med, p95_ms: values['p(95)'], p99_ms: values['p(99)'] };
  };
  const observed = metrics.perf_elapsed_ms?.values?.max / 1000;
  const elapsed = Math.max(scheduledSeconds, Number.isFinite(observed) ? observed : 0);
  const omittedDrops = !Object.hasOwn(metrics, 'dropped_iterations');
  const operations = Object.fromEntries(Object.keys(MIX).map(operation => [operation, {
    requests: count(`perf_requests{operation:${operation}}`),
    ...percentile(`perf_latency{operation:${operation}}`),
  }]));
  const thresholds = Object.entries(thresholdsFor()).flatMap(([metric, expressions]) =>
    expressions.map(expression => ({ metric, expression,
      passed: metric === 'dropped_iterations' && omittedDrops
        ? true : metrics[metric]?.thresholds?.[expression]?.ok === true })),
  );
  return {
    schema_version: 1,
    requests: count('perf_requests'), failures: count('perf_failures'),
    // k6 can omit the built-in counter entirely when nothing was dropped.
    dropped_iterations: omittedDrops ? 0 : count('dropped_iterations'),
    observed_seconds: observed,
    scheduled_seconds: scheduledSeconds,
    measured_seconds: elapsed,
    achieved_rps: count('perf_requests') / elapsed,
    failure_rate: count('perf_failures') / count('perf_requests'),
    latency: percentile('perf_latency'), operations, thresholds,
  };
}
