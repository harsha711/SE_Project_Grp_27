import { MIX, thresholdsFor, expectedRequestsFor } from '../../../tests/k6/baselines/config.mjs';
import { conditionsFingerprint, snapshotHealthy } from './telemetry.mjs';

const finite = value => typeof value === 'number' && Number.isFinite(value) && value >= 0;
const count = value => Number.isInteger(value) && value >= 0;
const percentiles = value => value && ['p50_ms', 'p95_ms', 'p99_ms'].every(key => finite(value[key])) &&
  value.p50_ms <= value.p95_ms && value.p95_ms <= value.p99_ms;

export function validMeasurement(value) {
  const expected = Object.entries(thresholdsFor()).flatMap(([metric, expressions]) =>
    expressions.map(expression => `${metric}:${expression}`)).sort();
  return value?.schema_version === 1 && count(value.requests) && value.requests > 0 &&
    count(value.failures) && value.failures <= value.requests && count(value.dropped_iterations) &&
    finite(value.observed_seconds) && value.observed_seconds > 0 &&
    finite(value.scheduled_seconds) && value.scheduled_seconds > 0 &&
    finite(value.measured_seconds) && value.measured_seconds > 0 && finite(value.achieved_rps) &&
    value.measured_seconds === Math.max(value.observed_seconds, value.scheduled_seconds) &&
    Math.abs(value.achieved_rps - value.requests / value.measured_seconds) < 1e-8 &&
    finite(value.failure_rate) && value.failure_rate === value.failures / value.requests &&
    percentiles(value.latency) && Object.keys(value.operations || {}).length === 3 && Object.keys(MIX).every(operation => {
      const metric = value.operations?.[operation];
      return metric && count(metric.requests) && metric.requests > 0 && percentiles(metric);
    }) && Object.values(value.operations).reduce((sum, metric) => sum + metric.requests, 0) === value.requests &&
    Array.isArray(value.thresholds) && value.thresholds.length === expected.length &&
    JSON.stringify(value.thresholds.map(item => `${item.metric}:${item.expression}`).sort()) === JSON.stringify(expected) &&
    value.thresholds.every(item => typeof item.passed === 'boolean');
}

export function assessRun(run, config) {
  const reasons = [];
  if (run.exit_code !== 0) reasons.push('k6 did not exit successfully');
  if (!validMeasurement(run.measurement)) reasons.push('Missing or invalid measurements');
  else {
    if (run.measurement.failures) reasons.push('Core requests failed status/body validation');
    if (run.measurement.dropped_iterations) reasons.push('Scheduled iterations were dropped');
    if (run.measurement.thresholds.some(item => !item.passed)) reasons.push('k6 measurement thresholds failed');
    if (run.measurement.scheduled_seconds !== config.seconds ||
        run.measurement.observed_seconds < config.seconds - Math.max(1, config.seconds * 0.005)) {
      reasons.push('Measurement ended before the configured workload finished');
    }
    const expected = expectedRequestsFor(config.profile);
    for (const [operation, count] of Object.entries(expected)) {
      // Short runs can dispatch a boundary iteration; longer runs allow 2% scheduling variance.
      if (Math.abs(run.measurement.operations[operation].requests - count) > Math.max(2, count * 0.02)) {
        reasons.push(`Measured ${operation} request count does not match the offered workload`);
      }
    }
  }
  if (config.telemetry === 'kubernetes') {
    const samples = run.telemetry?.samples || [];
    if (samples.length < 2 || !samples.every(snapshotHealthy)) reasons.push('Pods or replicas were unhealthy, or samples were missing');
    const initial = conditionsFingerprint(samples[0]);
    if (!initial || samples.some(sample => conditionsFingerprint(sample) !== initial)) reasons.push('Deployment conditions changed during the run');
    if (run.telemetry?.errors?.length || !run.telemetry?.prometheus) reasons.push('CPU/memory telemetry is incomplete');
    if (run.telemetry?.summary?.restart_delta !== 0) reasons.push('Containers restarted or restart data is missing');
  }
  return { healthy: reasons.length === 0, reasons };
}

function median(values) {
  const sorted = [...values].sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

export function buildReport(config, runs, source) {
  const fingerprints = runs.map(run => conditionsFingerprint(run.telemetry?.samples?.[0]));
  const comparable = runs.length === config.repeats && runs.every(run => run.assessment?.healthy) &&
    (config.telemetry === 'none' || fingerprints.every(value => value && value === fingerprints[0]));
  const qualified = comparable && config.platform === 'vcl' && config.profileName === 'load' &&
    config.repeats >= 3 && config.seconds >= 300 && config.telemetry === 'kubernetes';
  const measured = runs.filter(run => validMeasurement(run.measurement));
  return {
    schema_version: 1, test: 'howl2go-performance-baseline', generated_at: new Date().toISOString(),
    run_id: config.runId, platform: config.platform, environment: config.environment,
    profile: config.profileName, metadata: config.metadata, source,
    workload: { profile: config.profile, mix: MIX, expected_requests: expectedRequestsFor(config.profile), vus_per_operation: config.vus,
      warmup_seconds: config.warmupSeconds, cooldown_seconds: config.cooldownSeconds,
      http_timeout: config.timeout, expected_repeats: config.repeats },
    completed_repeats: runs.length, comparable,
    staging_baseline_qualified: qualified,
    status: qualified ? 'qualified-staging-baseline' : comparable ? 'validation-only' : 'incomplete-or-unhealthy',
    // These are medians of per-run quantiles, never a pooled or averaged percentile.
    median_of_run_results: measured.length ? {
      p50_ms: median(measured.map(run => run.measurement.latency.p50_ms)),
      p95_ms: median(measured.map(run => run.measurement.latency.p95_ms)),
      p99_ms: median(measured.map(run => run.measurement.latency.p99_ms)),
      achieved_rps: median(measured.map(run => run.measurement.achieved_rps)),
    } : null,
    runs,
  };
}

const cell = value => String(value ?? 'unavailable').replaceAll('|', '\\|').replaceAll('\n', ' ');
const number = value => finite(value) ? value.toFixed(2) : 'unavailable';

export function markdownReport(report) {
  const lines = [
    '# Performance baseline report', '',
    `Status: **${report.status}**. Platform: **${report.platform}**. Environment: **${report.environment}**.`, '',
    `Profile: ${report.profile}; completed repeats: ${report.completed_repeats}/${report.workload.expected_repeats}.`,
    'Scheduled traffic: 80% cart reads, 10% login, 10% profile reads. Setup and warm-up requests are excluded.', '',
    '| Run | Healthy | p50 ms | p95 ms | p99 ms | Achieved req/s | Failures | Dropped iterations |',
    '| --- | --- | --- | --- | --- | --- | --- | --- |',
    ...report.runs.map(run => {
      const m = run.measurement || {};
      return `| ${run.repeat} | ${run.assessment?.healthy === true} | ${number(m.latency?.p50_ms)} | ${number(m.latency?.p95_ms)} | ${number(m.latency?.p99_ms)} | ${number(m.achieved_rps)} | ${cell(m.failures)} | ${cell(m.dropped_iterations)} |`;
    }), '',
    '## Deployment and dataset', '',
    `Deployed commit: ${cell(report.metadata.deployment.commit)}`,
    `Runner commit: ${cell(report.source.commit)}; dirty: ${report.source.dirty}.`,
    `Workload source SHA-256: ${cell(report.source.workload_sha256)}`,
    `Image: ${cell(report.metadata.deployment.backend_image)}; version: ${cell(report.metadata.deployment.version)}.`,
    `Dataset: ${cell(report.metadata.dataset.id)} @ ${cell(report.metadata.dataset.revision)}; database: ${cell(report.metadata.dataset.database)}.`,
    `Accounts: ${report.metadata.dataset.users}; cart items per account: ${report.metadata.dataset.cart_items_per_user}.`,
    `Declared resources: CPU ${cell(report.metadata.resources.cpu)}; memory ${cell(report.metadata.resources.memory)}.`, '',
    '## Resource evidence', '',
  ];
  for (const run of report.runs) {
    lines.push(`### Run ${run.repeat}`, '');
    if (!run.telemetry?.prometheus) lines.push('CPU and memory: unavailable. See report.json for the telemetry status.', '');
    else {
      lines.push('| Pod | CPU mean / max cores | Memory mean / max MiB |', '| --- | --- | --- |');
      const summary = run.telemetry.summary;
      for (const [pod, cpu] of Object.entries(summary.cpu_cores)) {
        const memory = summary.memory_bytes[pod];
        lines.push(`| ${cell(pod)} | ${number(cpu.mean)} / ${number(cpu.max)} | ${number(memory?.mean / 1048576)} / ${number(memory?.max / 1048576)} |`);
      }
      lines.push('', `Restart delta: ${summary.restart_delta}. Replica samples and actual resource requests/limits are in report.json.`, '');
    }
    for (const reason of run.assessment?.reasons || []) lines.push(`- ${cell(reason)}`);
    if (run.error) lines.push(`- ${cell(run.error)}`);
    lines.push('');
  }
  lines.push('## Interpretation', '',
    'Per-run percentiles describe measured core traffic only. JSON includes each operation and the actual request mix.',
    'Cross-run medians summarize repeat variability; they are not pooled latency percentiles.',
    'Healthy means valid responses, no drops, and (for Kubernetes) complete stable resource evidence. It does not certify the latency SLO.',
    'Only a VCL load profile with at least three comparable healthy runs of at least five minutes qualifies as a staging baseline.',
    'Local results and mock-server tests cannot qualify as staging evidence.', '');
  return lines.join('\n');
}
