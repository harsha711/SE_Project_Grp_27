import { requireCompatibleBaseline, deploymentShape } from '../../resilience/traffic-evidence.mjs';

export const REGRESSION_POLICY = Object.freeze({ version: 1, maxOperationP95Ratio: 1.2, minThroughputRatio: 0.95 });
const canonical = value => JSON.stringify(value, (_key, item) => item && !Array.isArray(item) && typeof item === 'object'
  ? Object.fromEntries(Object.entries(item).sort(([a], [b]) => a.localeCompare(b))) : item);
const finite = value => typeof value === 'number' && Number.isFinite(value);
const need = (condition, code) => { if (!condition) throw new VerdictError(code); };
class VerdictError extends Error {}
const median = values => {
  const sorted = [...values].sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
};

function resourceShape(sample) {
  const shape = JSON.parse(deploymentShape(sample));
  for (const pod of shape.pods) {
    delete pod.version;
    for (const container of pod.containers) {
      delete container.image;
      delete container.image_id;
    }
  }
  return canonical(shape);
}

function verify(report, commit, now, earliest) {
  need(typeof commit === 'string' && /^[a-f0-9]{40}$/.test(commit), 'invalid_commit_pin');
  need(report?.metadata?.deployment?.commit === commit && report.source?.dirty === false &&
    typeof report.source.commit === 'string' && /^[a-f0-9]{40}$/.test(report.source.commit), 'unbound_report');
  const metadata = report.metadata;
  need([metadata.dataset?.id, metadata.dataset?.revision, metadata.resources?.cpu, metadata.resources?.memory,
    metadata.deployment?.version].every(v => typeof v === 'string' && v.trim().length > 0 && v.length <= 256) &&
    Number.isInteger(metadata.dataset.users) && metadata.dataset.users > 0 && metadata.dataset.users <= 1000 &&
    Number.isInteger(metadata.dataset.cart_items_per_user) && metadata.dataset.cart_items_per_user >= 0, 'missing_metadata');
  const generator = report.source.generator;
  need(generator && generator.os === 'linux' && generator.architecture === 'x64' &&
    typeof generator.cpu_model === 'string' && generator.cpu_model.trim() && generator.cpu_model !== 'unknown' &&
    Number.isInteger(generator.cpu_count) && generator.cpu_count > 0 &&
    finite(generator.total_memory_bytes) && generator.total_memory_bytes > 0 &&
    /^v\d+\.\d+\.\d+$/.test(generator.node || '') &&
    /^k6 v\d+\.\d+\.\d+$/.test(report.source.k6 || ''), 'missing_generator_identity');
  need(typeof report.run_id === 'string' && /^[\w.-]{1,101}$/.test(report.run_id), 'invalid_run_identity');
  const generated = Date.parse(report.generated_at);
  need(typeof report.generated_at === 'string' && finite(generated) && generated >= earliest && generated <= now, 'stale_or_future_report');
  const config = { platform: 'vcl', environment: 'staging', namespace: 'staging', telemetry: 'kubernetes',
    profileName: 'load', seconds: 300, profile: report.workload?.profile, metadata: report.metadata,
    vus: report.workload?.vus_per_operation, timeout: report.workload?.http_timeout,
    warmupSeconds: report.workload?.warmup_seconds, cooldownSeconds: report.workload?.cooldown_seconds };
  const current = report.runs?.at(-1)?.telemetry?.samples?.at(-1);
  try { requireCompatibleBaseline(report, config, report.source.workload_sha256, current, now); }
  catch { throw new VerdictError('invalid_qualified_evidence'); }
  need(report.metadata.environment === 'staging' && report.metadata.dataset.database === 'howl2go-staging' &&
    typeof report.metadata.deployment.backend_image === 'string' &&
    report.metadata.deployment.backend_image.endsWith(':' + commit), 'unbound_deployment');
  let previousEnd = -Infinity;
  const repeats = new Set();
  for (const run of report.runs) {
    need(Number.isInteger(run.repeat) && run.repeat > 0 && !repeats.has(run.repeat), 'duplicate_repeat');
    repeats.add(run.repeat);
    const { start, end } = run.window || {};
    need(finite(start) && finite(end) && start * 1000 >= earliest && end > start && end - start >= 300 &&
      start >= previousEnd && end - start + 1 >= run.measurement.measured_seconds &&
      end * 1000 <= generated + 1000, 'invalid_measurement_window');
    previousEnd = end;
    for (const sample of run.telemetry.samples) {
      const pods = sample.pods.filter(p => p.component === 'backend');
      need(pods.length === 2 && pods.every(p => p.version === report.metadata.deployment.version &&
        p.containers.some(c => c.name === 'backend' && c.image === report.metadata.deployment.backend_image)),
      'unbound_deployment');
    }
    const metrics = run.telemetry.prometheus;
    const step = metrics?.step_seconds;
    need(Number.isInteger(step) && step >= 1 && step <= 60, 'incomplete_resource_evidence');
    for (const name of ['cpu_cores', 'memory_bytes']) {
      const series = metrics.series?.[name];
      const pods = run.telemetry.samples[0].pods.map(p => p.name).sort();
      need(Array.isArray(series) && canonical(series.map(s => s.pod).sort()) === canonical(pods),
        'incomplete_resource_evidence');
      for (const row of series) {
        const values = row.values;
        need(Array.isArray(values) && values.length >= 2 && values[0][0] <= start + step * 2 &&
          values.at(-1)[0] >= end - step * 2 && values.every((point, i) => Array.isArray(point) &&
            point.length === 2 && finite(point[0]) && point[0] >= start - step * 2 && point[0] <= end + step * 2 && finite(point[1]) && point[1] >= 0 &&
            (i === 0 || (point[0] > values[i - 1][0] && point[0] - values[i - 1][0] <= step * 2))),
        'incomplete_resource_evidence');
      }
    }
  }
  return current;
}

// This is an artifact comparison, not a live deployment attestation or promotion command.
export function assessRegression(reference, candidate, { referenceCommit, candidateCommit, startedAt, now = Date.now() } = {}) {
  const verdict = { schema_version: 1, test: 'staging-performance-regression', policy_version: REGRESSION_POLICY.version,
    passed: false, reasons: [] };
  try {
    const started = Date.parse(startedAt);
    need(typeof startedAt === 'string' && finite(now) && finite(started) && started <= now && now - started <= 7200000, 'invalid_evaluation_window');
    const old = verify(reference, referenceCommit, now, now - 86400000);
    const current = verify(candidate, candidateCommit, now, started);
    need(reference.run_id !== candidate.run_id, 'reused_report');
    need(reference.runs.at(-1).window.end <= candidate.runs[0].window.start &&
      Date.parse(reference.generated_at) <= candidate.runs[0].window.start * 1000, 'replayed_measurement_windows');
    need(canonical(reference.metadata.dataset) === canonical(candidate.metadata.dataset), 'incompatible_dataset');
    need(canonical(reference.workload) === canonical(candidate.workload) &&
      reference.source.workload_sha256 === candidate.source.workload_sha256, 'incompatible_workload');
    need(canonical(reference.source.generator) === canonical(candidate.source.generator) &&
      reference.source.k6 === candidate.source.k6, 'incompatible_generator');
    need(canonical(reference.metadata.resources) === canonical(candidate.metadata.resources) &&
      resourceShape(old) === resourceShape(current), 'incompatible_resources');
    const operations = {};
    for (const name of ['cart', 'login', 'profile']) {
      const before = median(reference.runs.map(r => r.measurement.operations[name].p95_ms));
      const after = median(candidate.runs.map(r => r.measurement.operations[name].p95_ms));
      need(before > 0 && finite(after), 'unusable_reference_latency');
      operations[name] = { reference_p95_ms: before, candidate_p95_ms: after, ratio: after / before };
      if (after > before * REGRESSION_POLICY.maxOperationP95Ratio) verdict.reasons.push(name + '_latency_regression');
    }
    const before = median(reference.runs.map(r => r.measurement.achieved_rps));
    const after = median(candidate.runs.map(r => r.measurement.achieved_rps));
    need(before > 0 && finite(after), 'unusable_reference_throughput');
    if (after < before * REGRESSION_POLICY.minThroughputRatio) verdict.reasons.push('throughput_regression');
    verdict.measurements = { operations, throughput: { reference_rps: before, candidate_rps: after, ratio: after / before } };
    verdict.reference_commit = referenceCommit;
    verdict.candidate_commit = candidateCommit;
    verdict.passed = verdict.reasons.length === 0;
  } catch (error) {
    verdict.reasons = [error instanceof VerdictError ? error.message : 'invalid_gate_input'];
  }
  return verdict;
}
