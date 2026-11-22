import { spawn, spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { cpus, totalmem, platform, arch } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';
import { k6Environment } from './lib/k6-environment.mjs';
import { readBaselineConfig, publicConfig } from './lib/baseline-config.mjs';
import { assessRun, buildReport, markdownReport, validMeasurement } from './lib/baseline-report.mjs';
import { createSampler, queryTelemetry, snapshot, snapshotHealthy, summarizeTelemetry, verifyBackendDatabase } from './lib/telemetry.mjs';
import { scenariosFor } from '../../tests/k6/baselines/config.mjs';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const workloadFiles = [
  'tests/k6/baselines/profiles.json', 'tests/k6/baselines/config.mjs', 'tests/k6/baselines/workload.js',
  'scripts/performance/run-baseline.mjs', 'scripts/performance/lib/baseline-config.mjs',
  'scripts/performance/lib/baseline-report.mjs', 'scripts/performance/lib/telemetry.mjs',
  'scripts/performance/lib/k6-environment.mjs',
];
const digest = value => createHash('sha256').update(value).digest('hex');
const writeJson = (path, data) => writeFileSync(path, `${JSON.stringify(data, null, 2)}\n`, { mode: 0o600 });

export function validateK6Version(output) {
  const match = /\bk6 v(\d+)\.(\d+)\.(\d+)\b/.exec(output || '');
  if (!match) throw new Error('Could not identify the k6 version');
  const major = Number(match[1]);
  const minor = Number(match[2]);
  if (!((major === 1 && minor >= 8) || major === 2)) {
    throw new Error('Use k6 1.8.x or k6 2.x; the baseline runner has not been validated with this version');
  }
  return match[0];
}

export function sourceMetadata(directory) {
  const git = args => spawnSync('git', args, { cwd: directory, encoding: 'utf8' });
  const revision = git(['rev-parse', 'HEAD']);
  const status = git(['status', '--porcelain']);
  if (revision.status !== 0 || status.status !== 0) throw new Error('Cannot record Git source metadata');
  return {
    commit: revision.stdout.trim(), dirty: status.stdout.length > 0,
    workload_sha256: digest(workloadFiles.map(file => `${file}\n${readFileSync(join(directory, file), 'utf8')}`).join('\n')),
    generator: { os: platform(), architecture: arch(), cpu_model: cpus()[0]?.model || 'unknown',
      cpu_count: cpus().length, total_memory_bytes: totalmem(), node: process.version },
  };
}

function runK6(config, phase, seconds, summaryPath, env, control) {
  if (control.interrupted) return Promise.resolve(1);
  const profile = phase === 'warmup'
    ? { executor: 'constant-arrival-rate', rate: 10, duration: config.warmup }
    : config.profile;
  const k6Config = {
    phase, seconds, backendUrl: config.backendUrl, timeout: config.timeout,
    appVersion: config.metadata.deployment.version,
    cartItemsPerUser: config.metadata.dataset.cart_items_per_user,
    scenarios: scenariosFor(profile, config.vus),
  };
  return new Promise(resolveResult => {
    const child = spawn(env.K6_BIN || 'k6', ['run', '--quiet', '--no-thresholds=false', '--summary-mode=compact',
      '--address=127.0.0.1:0',
      join(root, 'tests/k6/baselines/workload.js')], {
      cwd: root, stdio: ['ignore', 'inherit', 'inherit'],
      env: { ...k6Environment(env), K6_SUMMARY_MODE: 'compact', K6_NEW_MACHINE_READABLE_SUMMARY: 'false', PERF_K6_CONFIG: JSON.stringify(k6Config),
        PERF_USERS_FILE: config.usersFile, PERF_SUMMARY_PATH: summaryPath },
    });
    control.child = child;
    child.once('error', () => resolveResult(1));
    child.once('close', code => { control.child = null; resolveResult(code ?? 1); });
  });
}

function readMeasurement(path) {
  try {
    const value = JSON.parse(readFileSync(path, 'utf8'));
    return validMeasurement(value) ? value : null;
  } catch { return null; }
}

export async function main(env = process.env, args = process.argv.slice(2)) {
  let config;
  try {
    if (args.some(arg => arg !== '--plan') || args.length > 1) throw new Error('Only --plan is accepted; configure runs with environment variables');
    config = readBaselineConfig(env, root);
    if (args.includes('--plan')) {
      console.log(JSON.stringify(publicConfig(config), null, 2));
      return 0;
    }
    if (existsSync(config.output)) throw new Error('Run output already exists; choose a fresh PERF_RUN_ID');
    const version = spawnSync(env.K6_BIN || 'k6', ['version'], { env: k6Environment(env), encoding: 'utf8', timeout: 10000 });
    if (version.status !== 0) throw new Error('k6 is unavailable; install k6 or set K6_BIN');
    // Never save arbitrary executable stdout in the report.
    config.k6Version = validateK6Version(version.stdout);
  } catch (error) {
    console.error(error.message);
    return 1;
  }

  const source = { ...sourceMetadata(root), k6: config.k6Version };
  const initialAccountsHash = digest(readFileSync(config.usersFile));
  const assertInputsUnchanged = () => {
    if (digest(readFileSync(config.usersFile)) !== initialAccountsHash ||
        sourceMetadata(root).workload_sha256 !== source.workload_sha256) {
      throw new Error('Account file or workload source changed during the baseline sequence');
    }
  };
  const runs = [];
  const control = { child: null, interrupted: false };
  const interrupt = () => { control.interrupted = true; control.child?.kill('SIGINT'); };
  process.on('SIGINT', interrupt);
  process.on('SIGTERM', interrupt);
  const persist = () => {
    const report = buildReport(config, runs, source);
    report.interrupted = control.interrupted;
    if (control.interrupted) {
      report.comparable = false;
      report.staging_baseline_qualified = false;
      report.status = 'incomplete-or-unhealthy';
    }
    report.target = { backend: config.backendUrl, context: config.context, namespace: config.namespace };
    writeJson(join(config.output, 'report.json'), report);
    writeFileSync(join(config.output, 'report.md'), markdownReport(report), { mode: 0o600 });
    return report;
  };
  try {
    mkdirSync(dirname(config.output), { recursive: true, mode: 0o700 });
    mkdirSync(config.output, { mode: 0o700 });
    writeJson(join(config.output, 'plan.json'), publicConfig(config));
    // Write incomplete evidence immediately, so an interrupted process cannot leave a success report.
    persist();
    for (let repeat = 1; repeat <= config.repeats; repeat++) {
      const run = { repeat, exit_code: 1, measurement: null, started_at: new Date().toISOString(),
        telemetry: { status: config.telemetry === 'none' ? 'unavailable-local' : 'pending', samples: [], errors: [] } };
      runs.push(run);
      let sampler;
      try {
        if (control.interrupted) throw new Error('Run interrupted');
        assertInputsUnchanged();
        if (config.telemetry === 'kubernetes') {
          const initial = await snapshot(config);
          if (!snapshotHealthy(initial)) throw new Error('Staging pods or replicas are not healthy');
          verifyBackendDatabase(initial, config.metadata.dataset.database);
          if (!initial.pods.filter(pod => pod.component === 'backend').every(pod =>
            pod.version === config.metadata.deployment.version && pod.containers.some(container =>
              container.image === config.metadata.deployment.backend_image))) {
            throw new Error('Staging images or version labels do not match deployment metadata');
          }
          // Confirm CPU/memory availability before generating load.
          const now = Date.now() / 1000;
          await queryTelemetry(config, initial.pods, now - 60, now);
        }
        if (config.warmupSeconds) {
          const warmupPath = join(config.output, `run-${repeat}-warmup.json`);
          const code = await runK6(config, 'warmup', config.warmupSeconds, warmupPath, env, control);
          const warmup = readMeasurement(warmupPath);
          if (code !== 0 || !warmup || warmup.failures || warmup.dropped_iterations ||
              warmup.thresholds.some(item => !item.passed)) throw new Error('Warm-up failed; measured run was not started');
        }
        if (control.interrupted) throw new Error('Run interrupted');
        assertInputsUnchanged();
        if (config.telemetry === 'kubernetes') {
          sampler = createSampler(config);
          await sampler.start();
        }
        if (control.interrupted) throw new Error('Run interrupted');
        const start = Date.now() / 1000;
        const measurementPath = join(config.output, `run-${repeat}.json`);
        run.exit_code = await runK6(config, 'measurement', config.seconds, measurementPath, env, control);
        const end = Date.now() / 1000;
        run.measurement = readMeasurement(measurementPath);
        run.window = { start, end };
        if (sampler) {
          await sampler.stop();
          run.telemetry.samples = sampler.samples;
          run.telemetry.errors = sampler.errors;
          sampler = null;
          const pods = run.telemetry.samples[0]?.pods;
          if (!pods) throw new Error('No Kubernetes inventory for measured run');
          run.telemetry.prometheus = await queryTelemetry(config, pods, start, end);
          run.telemetry.summary = summarizeTelemetry(run.telemetry.samples, run.telemetry.prometheus);
          run.telemetry.status = 'collected';
        }
        assertInputsUnchanged();
      } catch (error) {
        // Known application errors contain no command stdout, credentials, or response bodies.
        const safe = /^(Run interrupted|Account file|Staging |Warm-up |No Kubernetes|Missing or invalid Prometheus|Cannot collect Prometheus)/.test(error.message);
        run.error = safe ? error.message : 'Baseline execution failed; verify local tools, metadata, and connectivity';
      } finally {
        if (sampler) {
          await sampler.stop();
          run.telemetry.samples = sampler.samples;
          run.telemetry.errors = sampler.errors;
        }
        run.finished_at = new Date().toISOString();
        run.assessment = assessRun(run, config);
        if (run.error) {
          run.assessment.healthy = false;
          run.assessment.reasons.push(run.error);
        }
        persist();
      }
      if (!run.assessment.healthy || control.interrupted) break;
      if (repeat < config.repeats && config.cooldownSeconds) {
        // Short waits let SIGINT stop the sequence without waiting out a long cooldown.
        const until = Date.now() + config.cooldownSeconds * 1000;
        while (!control.interrupted && Date.now() < until) await delay(Math.min(250, until - Date.now()));
      }
    }
    const report = persist();
    console.log(`Baseline report: ${join(config.output, 'report.md')}`);
    console.log(`Status: ${report.status}`);
    return report.comparable && !control.interrupted ? 0 : 1;
  } catch {
    console.error('Could not finish writing the baseline report');
    return 1;
  } finally {
    process.off('SIGINT', interrupt);
    process.off('SIGTERM', interrupt);
  }
}

if (process.argv[1] && pathToFileURL(resolve(process.argv[1])).href === import.meta.url) {
  process.exitCode = await main();
}
