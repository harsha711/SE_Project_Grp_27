import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { durationSeconds, integer, scenariosFor } from '../../../tests/k6/baselines/config.mjs';

function jsonFile(path, label) {
  try { return JSON.parse(readFileSync(path, 'utf8')); }
  catch { throw new Error(`Cannot read valid JSON from ${label}`); }
}

function text(value, name) {
  if (typeof value !== 'string' || !value.trim() || value.length > 250 ||
      [...value].some(character => character.charCodeAt(0) < 32 || character.charCodeAt(0) === 127)) {
    throw new Error(`${name} must be a non-empty single-line string (maximum 250 characters)`);
  }
  return value;
}

export function httpUrl(value, name, localOnly = false) {
  let url;
  try { url = new URL(value); } catch { throw new Error(`${name} must be an HTTP(S) URL`); }
  if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.search || url.hash) {
    throw new Error(`${name} cannot contain credentials, query parameters, or fragments`);
  }
  if (localOnly && !['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)) {
    throw new Error(`${name} must use localhost for a local run`);
  }
  return url.href.replace(/\/+$/, '');
}

export function readUsers(path) {
  const users = jsonFile(path, 'PERF_USERS_FILE');
  if (!Array.isArray(users) || users.length < 1 || users.length > 1000) {
    throw new Error('PERF_USERS_FILE must contain 1–1000 dedicated test accounts');
  }
  const seen = new Set();
  for (const user of users) {
    if (!user || typeof user.email !== 'string' || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(user.email) ||
        user.email !== user.email.toLowerCase() || typeof user.password !== 'string' ||
        user.password.length < 8 || user.password.length > 128 || seen.has(user.email)) {
      throw new Error('Test accounts need unique lowercase emails and passwords of 8–128 characters');
    }
    seen.add(user.email);
  }
  return users;
}

export function readBaselineConfig(env, root) {
  const platform = env.PERF_PLATFORM;
  if (!['local', 'vcl'].includes(platform)) throw new Error('Set PERF_PLATFORM to local or vcl');
  const environment = platform === 'vcl' ? 'staging' : 'local';
  if (env.TARGET_ENV && env.TARGET_ENV !== environment) throw new Error('TARGET_ENV does not match PERF_PLATFORM');
  const profileName = env.PERF_PROFILE || 'load';
  const profiles = jsonFile(resolve(root, 'tests/k6/baselines/profiles.json'), 'profiles.json');
  if (!Object.hasOwn(profiles, profileName)) throw new Error('PERF_PROFILE must be load, stress, spike, or soak');
  const profile = structuredClone(profiles[profileName]);
  const rate = integer(env.PERF_RATE || '10', 'PERF_RATE', 10, 1000);
  if (rate % 10) throw new Error('PERF_RATE must be a multiple of 10 to preserve the 80/10/10 mix');
  if (profile.stages) {
    if (env.PERF_DURATION) throw new Error('PERF_DURATION applies only to load or soak');
    profile.startRate *= rate / 10;
    profile.stages.forEach(stage => { stage.target *= rate / 10; });
  } else {
    profile.rate = rate;
    profile.duration = env.PERF_DURATION || profile.duration;
  }
  const seconds = profile.stages
    ? profile.stages.reduce((sum, stage) => sum + durationSeconds(stage.duration, 'stage duration'), 0)
    : durationSeconds(profile.duration, 'PERF_DURATION');
  const repeats = integer(env.PERF_REPEATS || (profileName === 'load' ? '3' : '1'), 'PERF_REPEATS', 1, 10);
  const vus = integer(env.PERF_VUS_PER_OPERATION || '20', 'PERF_VUS_PER_OPERATION', 1, 1000);
  const warmup = env.PERF_WARMUP || '30s';
  const cooldown = env.PERF_COOLDOWN || '30s';
  const warmupSeconds = durationSeconds(warmup, 'PERF_WARMUP', true);
  const cooldownSeconds = durationSeconds(cooldown, 'PERF_COOLDOWN', true);
  const timeout = env.HTTP_TIMEOUT || '5s';
  durationSeconds(timeout, 'HTTP_TIMEOUT');
  const runId = env.PERF_RUN_ID || `${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`;
  if (!/^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,100}$/.test(runId)) throw new Error('PERF_RUN_ID must be a safe, unique filename');
  if (!env.PERF_USERS_FILE || !env.PERF_METADATA_FILE) throw new Error('Set PERF_USERS_FILE and PERF_METADATA_FILE');
  const usersFile = resolve(root, env.PERF_USERS_FILE);
  const users = readUsers(usersFile);
  const metadata = jsonFile(resolve(root, env.PERF_METADATA_FILE), 'PERF_METADATA_FILE');
  if (metadata.environment !== environment) throw new Error('Metadata environment must match the target');
  const deployment = metadata.deployment || {};
  if (!/^[a-f\d]{40}$/i.test(deployment.commit || '')) throw new Error('Metadata needs the full deployed commit SHA');
  const dataset = metadata.dataset || {};
  if (!['howl2go-test', 'howl2go-staging'].includes(dataset.database)) throw new Error('Dataset must use an isolated test or staging database');
  if (platform === 'vcl' && dataset.database !== 'howl2go-staging') throw new Error('VCL runs require the staging dataset');
  if (dataset.users !== users.length) throw new Error('Dataset user count must match PERF_USERS_FILE');
  const safeMetadata = {
    environment,
    deployment: { commit: deployment.commit, version: text(deployment.version, 'deployment.version'),
      backend_image: text(deployment.backend_image, 'deployment.backend_image') },
    dataset: { id: text(dataset.id, 'dataset.id'), revision: text(dataset.revision, 'dataset.revision'),
      database: dataset.database, users: users.length,
      cart_items_per_user: integer(dataset.cart_items_per_user, 'dataset.cart_items_per_user', 0, 10000) },
    resources: {
      cpu: text(metadata.resources?.cpu, 'resources.cpu'),
      memory: text(metadata.resources?.memory, 'resources.memory'),
    },
  };
  const telemetry = env.PERF_TELEMETRY || (platform === 'vcl' ? 'kubernetes' : 'none');
  if (!['none', 'kubernetes'].includes(telemetry) || (platform === 'vcl' && telemetry !== 'kubernetes')) {
    throw new Error('VCL requires kubernetes telemetry; local runs may use none');
  }
  const context = telemetry === 'kubernetes' ? text(env.KUBE_CONTEXT, 'KUBE_CONTEXT') : null;
  if (context?.startsWith('-')) throw new Error('KUBE_CONTEXT cannot start with a dash');
  if (env.KUBE_NAMESPACE && env.KUBE_NAMESPACE !== 'staging') throw new Error('Only the staging namespace is allowed');
  const prometheusUrl = telemetry === 'kubernetes' ? httpUrl(env.PROMETHEUS_URL, 'PROMETHEUS_URL') : null;
  return {
    runId, platform, environment, profileName, profile, seconds, repeats, vus,
    warmup, warmupSeconds, cooldownSeconds, timeout,
    backendUrl: httpUrl(env.BACKEND_URL, 'BACKEND_URL', platform === 'local'),
    usersFile, users, metadata: safeMetadata, telemetry, context, namespace: 'staging', prometheusUrl,
    sampleSeconds: integer(env.PERF_SAMPLE_SECONDS || '15', 'PERF_SAMPLE_SECONDS', 1, 60),
    output: resolve(root, env.PERF_OUTPUT_DIR || 'artifacts/performance', platform, runId),
    scenarios: scenariosFor(profile, vus),
  };
}

export function publicConfig(config) {
  const { users, usersFile: _usersFile, ...rest } = config;
  return { ...rest, account_count: users.length };
}
