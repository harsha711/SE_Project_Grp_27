import { spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { readConfig, thresholdsFor } from '../../tests/k6/lib/config.mjs';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const runId = process.env.SMOKE_RUN_ID || `${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`;
if (!/^[a-zA-Z0-9][\w.-]*$/.test(runId)) {
  console.error('SMOKE_RUN_ID must start with a letter/digit and contain only letters, digits, underscores, dots, and hyphens');
  process.exit(1);
}
const output = resolve(root, process.env.OUTPUT_DIR || 'artifacts/k6', runId);
const summaryPath = join(output, 'summary.json');
if (existsSync(summaryPath)) {
  console.error('This smoke run already has a summary. Use a fresh SMOKE_RUN_ID.');
  process.exit(1);
}
mkdirSync(output, { recursive: true });
const report = {
  schema_version: 1,
  test: 'howl2go-smoke',
  run_id: runId,
  generated_at: new Date().toISOString(),
  passed: false,
  exit_code: 1,
  reason: 'Smoke run did not finish',
};
writeFileSync(summaryPath, `${JSON.stringify(report, null, 2)}\n`);

let status;
try {
  if (process.argv.length !== 2) throw new Error('Configure the smoke test with environment variables; no arguments are accepted');
  const config = readConfig(process.env);
  const revision = spawnSync('git', ['rev-parse', 'HEAD'], { cwd: root, encoding: 'utf8' });
  // Override inherited K6_NO_THRESHOLDS so every run records threshold verdicts.
  const result = spawnSync(process.env.K6_BIN || 'k6', [
    'run', '--quiet', '--no-thresholds=false', '--summary-mode=compact', join(root, 'tests/k6/smoke.js'),
  ], {
    cwd: root,
    stdio: 'inherit',
    env: {
      ...process.env,
      SMOKE_RUN_ID: runId,
      SMOKE_SUMMARY_PATH: summaryPath,
      GIT_SHA: process.env.GIT_SHA || (revision.status === 0 ? revision.stdout.trim() : 'unknown'),
    },
  });
  if (result.error) throw new Error('Could not start k6. Install k6 or set K6_BIN to its executable path.');
  status = result.status ?? 1;
  const summary = JSON.parse(readFileSync(summaryPath, 'utf8'));
  const expectedCount = Object.values(thresholdsFor(config)).flat().length;
  const complete = summary.run_id === runId && summary.thresholds?.length === expectedCount &&
    summary.thresholds.every((threshold) => threshold.passed === true) &&
    summary.metrics?.smoke_completed_iterations?.values?.count > 0;
  summary.passed = status === 0 && summary.passed === true && complete;
  summary.exit_code = status;
  if (!summary.passed && status === 0) {
    status = 1;
    summary.exit_code = status;
    summary.reason = 'Missing measurements or failed thresholds';
  }
  writeFileSync(summaryPath, `${JSON.stringify(summary, null, 2)}\n`);
} catch (error) {
  status = 1;
  report.reason = error.message;
  writeFileSync(summaryPath, `${JSON.stringify(report, null, 2)}\n`);
  console.error(error.message);
}
console.log(`Smoke summary: ${summaryPath}`);
process.exitCode = status;
