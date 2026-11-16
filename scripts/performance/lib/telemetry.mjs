import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { createHash } from 'node:crypto';

const execute = promisify(execFile);
const selector = 'app.kubernetes.io/name=howl2go';
const components = new Set(['backend', 'frontend', 'database']);
const hash = value => createHash('sha256').update(JSON.stringify(value)).digest('hex');

function isolatedDatabase(container) {
  const value = container.env?.find(variable => variable.name === 'MONGODB_URI')?.value;
  try {
    const uri = new URL(value);
    const database = uri.pathname.slice(1);
    return ['mongodb:', 'mongodb+srv:'].includes(uri.protocol) &&
      ['howl2go-test', 'howl2go-staging'].includes(database) ? database : null;
  } catch { return null; }
}

export function sanitizeSnapshot(list) {
  if (!Array.isArray(list?.items)) throw new Error('Invalid Kubernetes inventory');
  const pods = list.items.filter(item => item.kind === 'Pod' && !item.metadata?.deletionTimestamp)
    .filter(item => components.has(item.metadata?.labels?.['app.kubernetes.io/component']))
    .map(item => ({
      name: item.metadata.name, uid: item.metadata.uid,
      component: item.metadata.labels['app.kubernetes.io/component'],
      version: item.metadata.labels.version || null,
      node: item.spec.nodeName || null,
      ready: item.status?.conditions?.some(condition => condition.type === 'Ready' && condition.status === 'True') === true,
      containers: (item.spec.containers || []).map(container => {
        const status = item.status?.containerStatuses?.find(value => value.name === container.name);
        return { name: container.name, image: container.image,
          image_id: status?.imageID || null, resources: container.resources || {},
          test_database: isolatedDatabase(container),
          restarts: status?.restartCount ?? null };
      }).sort((a, b) => a.name.localeCompare(b.name)),
    })).sort((a, b) => a.name.localeCompare(b.name));
  const deployments = list.items.filter(item => item.kind === 'Deployment')
    .filter(item => components.has(item.metadata?.labels?.['app.kubernetes.io/component']))
    .map(item => ({ name: item.metadata.name, desired: item.spec.replicas ?? 1,
      ready: item.status?.readyReplicas ?? 0, available: item.status?.availableReplicas ?? 0,
    })).sort((a, b) => a.name.localeCompare(b.name));
  if (!pods.some(pod => pod.component === 'backend') || !deployments.length) {
    throw new Error('No HOWL2GO backend pods/deployments found in staging');
  }
  return { pods, deployments };
}

export function verifyBackendDatabase(inventory, database) {
  const pods = inventory.pods.filter(pod => pod.component === 'backend');
  if (!pods.length || !pods.every(pod => pod.containers.some(container =>
    container.name === 'backend' && container.test_database === database))) {
    throw new Error('Staging backend must explicitly target the isolated database declared in the dataset metadata');
  }
}

export function conditionsFingerprint(snapshot) {
  if (!snapshot) return null;
  return hash({ pods: snapshot.pods.map(({ ready: _ready, containers, ...pod }) => ({ ...pod,
    containers: containers.map(({ restarts: _restarts, ...container }) => container) })),
  deployments: snapshot.deployments.map(({ name, desired }) => ({ name, desired })) });
}

export function snapshotHealthy(snapshot) {
  if (!snapshot?.pods?.length || !snapshot.deployments?.length) return false;
  return snapshot.pods.every(pod => pod.ready &&
    pod.containers.length && pod.containers.every(container =>
      container.image_id && Number.isInteger(container.restarts))) &&
    snapshot.deployments.every(deployment => deployment.desired > 0 &&
      deployment.ready === deployment.desired && deployment.available === deployment.desired);
}

export async function snapshot(config, executeFile = execute) {
  const { stdout } = await executeFile('kubectl', [
    '--context', config.context, '--namespace', config.namespace,
    '--request-timeout=10s', 'get', 'pods,deployments', '-l', selector, '-o', 'json',
  ], { timeout: 15000, maxBuffer: 4 * 1024 * 1024 });
  return sanitizeSnapshot(JSON.parse(stdout));
}

export function createSampler(config, capture = snapshot) {
  const samples = [];
  const errors = [];
  let pending = null;
  let timer;
  async function take() {
    if (pending) return pending;
    pending = (async () => {
      try { samples.push({ at: new Date().toISOString(), ...await capture(config) }); }
      catch { errors.push('Could not collect Kubernetes pod/deployment sample'); }
    })();
    try { await pending; } finally { pending = null; }
  }
  return {
    samples, errors,
    async start() { await take(); timer = setInterval(() => { void take(); }, config.sampleSeconds * 1000); },
    async stop() { clearInterval(timer); if (pending) await pending; await take(); },
  };
}

export function telemetryQueries(pods, namespace) {
  const names = pods.map(pod => pod.name);
  if (!names.length || names.some(name => !/^[a-z0-9]([-a-z0-9.]*[a-z0-9])?$/.test(name))) {
    throw new Error('Invalid pod names for Prometheus query');
  }
  const matcher = `namespace="${namespace}",pod=~"${names.map(name => name.replaceAll('.', '\\\\.')).join('|')}",container!="",container!="POD"`;
  return {
    cpu_cores: `sum by (pod) (rate(container_cpu_usage_seconds_total{${matcher}}[1m]))`,
    memory_bytes: `sum by (pod) (container_memory_working_set_bytes{${matcher}})`,
  };
}

export async function queryTelemetry(config, pods, start, end, fetcher = fetch) {
  const queries = telemetryQueries(pods, config.namespace);
  const series = {};
  for (const [name, query] of Object.entries(queries)) {
    const url = new URL(`${config.prometheusUrl}/api/v1/query_range`);
    url.search = new URLSearchParams({ query, start: String(start), end: String(end), step: String(config.sampleSeconds) }).toString();
    let data;
    try {
      const response = await fetcher(url, { signal: AbortSignal.timeout(15000), redirect: 'error' });
      if (!response.ok) throw new Error();
      data = await response.json();
    } catch { throw new Error(`Cannot collect Prometheus ${name}`); }
    const results = data?.data?.result;
    const complete = values => Array.isArray(values) && values.length > 0 &&
      values[0][0] <= start + config.sampleSeconds * 2 &&
      values.at(-1)[0] >= end - config.sampleSeconds * 2 &&
      values.every(([time, value], index) => Number.isFinite(time) && Number.isFinite(Number(value)) &&
        Number(value) >= 0 && (index === 0 || (time > values[index - 1][0] &&
          time - values[index - 1][0] <= config.sampleSeconds * 2)));
    if (data.status !== 'success' || data.data?.resultType !== 'matrix' || !Array.isArray(results) ||
        !pods.every(pod => results.some(result => result.metric?.pod === pod.name &&
          complete(result.values)))) {
      throw new Error(`Missing or invalid Prometheus ${name} samples for one or more pods`);
    }
    series[name] = results.map(result => ({ pod: result.metric.pod,
      values: result.values.map(([time, value]) => [time, Number(value)]) }));
  }
  return { step_seconds: config.sampleSeconds, queries, series };
}

export function summarizeTelemetry(samples, prometheus) {
  const result = {};
  for (const metric of ['cpu_cores', 'memory_bytes']) {
    result[metric] = Object.fromEntries((prometheus?.series?.[metric] || []).map(series => {
      const values = series.values.map(([, value]) => value);
      return [series.pod, { min: Math.min(...values), max: Math.max(...values),
        mean: values.reduce((sum, value) => sum + value, 0) / values.length }];
    }));
  }
  const first = samples[0];
  const last = samples.at(-1);
  result.restart_delta = first && last ? last.pods.reduce((sum, pod) => {
    const previous = first.pods.find(value => value.uid === pod.uid);
    return sum + pod.containers.reduce((total, container) => total + Math.max(0,
      container.restarts - (previous?.containers.find(value => value.name === container.name)?.restarts ?? 0)), 0);
  }, 0) : null;
  result.replicas = samples.map(sample => ({ at: sample.at, deployments: sample.deployments }));
  return result;
}
