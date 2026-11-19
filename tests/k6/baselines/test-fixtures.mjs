import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { thresholdsFor } from './config.mjs';

export const root = fileURLToPath(new URL('../../../', import.meta.url));

export function fixture(t, overrides = {}) {
  const directory = mkdtempSync(join(tmpdir(), 'howl2go-baseline-test-'));
  t.after(() => rmSync(directory, { recursive: true, force: true }));
  const usersFile = join(directory, 'users.json');
  const metadataFile = join(directory, 'metadata.json');
  const users = [{ email: 'fixture@example.invalid', password: 'fixture-password-only' }];
  const metadata = {
    environment: 'local',
    deployment: { commit: 'a'.repeat(40), version: 'fixture', backend_image: 'fixture-backend:1' },
    dataset: { id: 'contract-fixture', revision: 'v1', database: 'howl2go-test', users: 1, cart_items_per_user: 0 },
    resources: { cpu: 'fixture generator', memory: 'fixture generator' },
  };
  writeFileSync(usersFile, JSON.stringify(users));
  writeFileSync(metadataFile, JSON.stringify(metadata));
  return { directory, usersFile, metadataFile, users, metadata,
    env: { PERF_PLATFORM: 'local', BACKEND_URL: 'http://127.0.0.1:4000', PERF_USERS_FILE: usersFile,
      PERF_METADATA_FILE: metadataFile, PERF_OUTPUT_DIR: join(directory, 'output'), PERF_RUN_ID: 'fixture',
      PERF_DURATION: '2s', PERF_WARMUP: '0s', PERF_COOLDOWN: '0s', PERF_REPEATS: '3', ...overrides } };
}

export function measurementFixture(overrides = {}) {
  const latency = { p50_ms: 10, p95_ms: 20, p99_ms: 30 };
  return {
    schema_version: 1, requests: 20, failures: 0, dropped_iterations: 0,
    measured_seconds: 2, achieved_rps: 10, failure_rate: 0, latency,
    observed_seconds: 2, scheduled_seconds: 2,
    operations: { cart: { requests: 16, ...latency }, login: { requests: 2, ...latency }, profile: { requests: 2, ...latency } },
    thresholds: Object.entries(thresholdsFor()).flatMap(([metric, expressions]) =>
      expressions.map(expression => ({ metric, expression, passed: true }))), ...overrides,
  };
}

export function inventory() {
  return { items: [
    { kind: 'Pod', metadata: { name: 'backend-abc', uid: 'pod-1', labels: {
      'app.kubernetes.io/component': 'backend', version: 'fixture' } },
    spec: { nodeName: 'fixture-node', containers: [{ name: 'backend', image: 'fixture-backend:1',
      resources: { requests: { cpu: '100m', memory: '128Mi' }, limits: { memory: '256Mi' } },
      env: [{ name: 'SECRET', value: 'must-not-appear-in-report' },
        { name: 'MONGODB_URI', value: 'mongodb://mongo:27017/howl2go-staging' }] }] },
    status: { conditions: [{ type: 'Ready', status: 'True' }], containerStatuses: [
      { name: 'backend', imageID: 'containerd://sha256:fixture', restartCount: 0 }] } },
    { kind: 'Deployment', metadata: { name: 'backend', labels: { 'app.kubernetes.io/component': 'backend' } },
      spec: { replicas: 1 }, status: { readyReplicas: 1, availableReplicas: 1 } },
  ] };
}
