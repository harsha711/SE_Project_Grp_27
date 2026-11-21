import test from 'node:test';
import assert from 'node:assert/strict';
import { createSampler, sanitizeSnapshot, conditionsFingerprint, snapshot, queryTelemetry,
  telemetryQueries, summarizeTelemetry, snapshotHealthy, verifyBackendDatabase } from '../../../scripts/performance/lib/telemetry.mjs';
import { inventory } from './test-fixtures.mjs';

test('inventory records actual images, limits, replicas, and restarts without secrets', () => {
  const safe = sanitizeSnapshot(inventory());
  assert.equal(safe.pods[0].containers[0].resources.requests.cpu, '100m');
  assert.equal(safe.pods[0].containers[0].image_id, 'containerd://sha256:fixture');
  assert.equal(safe.deployments[0].desired, 1);
  assert.equal(snapshotHealthy(safe), true);
  assert.equal(JSON.stringify(safe).includes('must-not-appear-in-report'), false);
  const changed = structuredClone(safe);
  changed.pods[0].containers[0].resources.requests.cpu = '200m';
  assert.notEqual(conditionsFingerprint(changed), conditionsFingerprint(safe));
  const restarted = structuredClone(safe);
  restarted.pods[0].containers[0].restarts = 1;
  assert.equal(conditionsFingerprint(restarted), conditionsFingerprint(safe));
  assert.equal(summarizeTelemetry([safe, restarted]).restart_delta, 1);
});

test('kubectl uses explicit context and staging namespace with read-only get', async () => {
  const config = { context: 'fixture-context', namespace: 'staging' };
  let call;
  await snapshot(config, async (command, args) => { call = { command, args }; return { stdout: JSON.stringify(inventory()) }; });
  assert.equal(call.command, 'kubectl');
  assert.deepEqual(call.args.slice(0, 4), ['--context', 'fixture-context', '--namespace', 'staging']);
  assert.ok(call.args.includes('get'));
  assert.ok(!call.args.some(value => ['apply', 'delete', 'patch'].includes(value)));
});

test('range queries return finite CPU cores and memory bytes for every measured pod', async () => {
  const pods = sanitizeSnapshot(inventory()).pods;
  const config = { namespace: 'staging', sampleSeconds: 15, prometheusUrl: 'http://127.0.0.1:9090' };
  const urls = [];
  const result = await queryTelemetry(config, pods, 100, 400, async url => {
    urls.push(url);
    return { ok: true, json: async () => ({ status: 'success', data: { resultType: 'matrix',
      result: [{ metric: { pod: 'backend-abc' }, values: Array.from({ length: 21 }, (_, i) => [100 + i * 15, '0.5']) }] } }) };
  });
  assert.equal(urls.length, 2);
  assert.equal(urls[0].searchParams.get('start'), '100');
  assert.match(urls[0].searchParams.get('query'), /namespace="staging"/);
  assert.equal(result.series.cpu_cores[0].values[0][1], 0.5);
  assert.throws(() => telemetryQueries([{ name: 'bad"pod' }], 'staging'));
});

test('missing, non-finite, and partial metric series cannot masquerade as zero usage', async () => {
  const pods = sanitizeSnapshot(inventory()).pods;
  const config = { namespace: 'staging', sampleSeconds: 15, prometheusUrl: 'http://127.0.0.1:9090' };
  for (const result of [[], [{ metric: { pod: 'other' }, values: [[100, '1']] }],
    [{ metric: { pod: 'backend-abc' }, values: [[100, 'NaN']] }],
    [{ metric: { pod: 'backend-abc' }, values: [[100, '1'], [400, '1']] }],
    [{ metric: { pod: 'backend-abc' }, values: [] }]]) {
    await assert.rejects(queryTelemetry(config, pods, 100, 400, async () => ({ ok: true,
      json: async () => ({ status: 'success', data: { resultType: 'matrix', result } }) })), /Missing or invalid/);
  }
});

test('sampler captures failures, awaits in-flight samples, and stops its timer', async () => {
  let calls = 0;
  const sampler = createSampler({ sampleSeconds: 0.001 }, async () => {
    calls++;
    await new Promise(resolve => setTimeout(resolve, 5));
    if (calls === 1) throw new Error('fixture failure');
    return sanitizeSnapshot(inventory());
  });
  await sampler.start();
  await new Promise(resolve => setTimeout(resolve, 10));
  await sampler.stop();
  const stoppedAt = calls;
  await new Promise(resolve => setTimeout(resolve, 10));
  assert.equal(calls, stoppedAt);
  assert.equal(sampler.errors.length, 1);
  assert.ok(sampler.samples.length >= 1);
});

test('isolated database preflight checks the backend pod without recording URI credentials', () => {
  const raw = inventory();
  const env = raw.items[0].spec.containers[0].env;
  env.find(value => value.name === 'MONGODB_URI').value = 'mongodb://fixture:do-not-record@mongo:27017/howl2go-staging';
  const safe = sanitizeSnapshot(raw);
  assert.doesNotThrow(() => verifyBackendDatabase(safe, 'howl2go-staging'));
  assert.equal(JSON.stringify(safe).includes('do-not-record'), false);
  env.find(value => value.name === 'MONGODB_URI').value = 'mongodb://mongo:27017/howl2go';
  assert.throws(() => verifyBackendDatabase(sanitizeSnapshot(raw), 'howl2go-staging'), /isolated database/);
  env.splice(env.findIndex(value => value.name === 'MONGODB_URI'), 1);
  assert.throws(() => verifyBackendDatabase(sanitizeSnapshot(raw), 'howl2go-staging'), /isolated database/);
});

test('database pods and replicas participate in resource, restart, and drift evidence', () => {
  const raw = inventory();
  const mongo = structuredClone(raw.items[0]);
  mongo.metadata.name = 'mongo-abc';
  mongo.metadata.uid = 'database-pod';
  mongo.metadata.labels['app.kubernetes.io/component'] = 'database';
  mongo.spec.containers[0].name = 'mongo';
  mongo.spec.containers[0].image = 'mongo:4.4';
  mongo.status.containerStatuses[0].name = 'mongo';
  const deployment = structuredClone(raw.items[1]);
  deployment.metadata.name = 'mongo';
  deployment.metadata.labels['app.kubernetes.io/component'] = 'database';
  raw.items.push(mongo, deployment);
  const before = sanitizeSnapshot(raw);
  assert.equal(before.pods.length, 2);
  assert.equal(before.deployments.length, 2);
  assert.match(telemetryQueries(before.pods, 'staging').cpu_cores, /mongo-abc/);
  const after = structuredClone(before);
  after.pods.find(pod => pod.component === 'database').containers[0].restarts++;
  assert.equal(summarizeTelemetry([before, after]).restart_delta, 1);
});
