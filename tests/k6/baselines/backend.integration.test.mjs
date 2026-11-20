import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { randomBytes } from 'node:crypto';
import { spawn, spawnSync } from 'node:child_process';
import { once } from 'node:events';
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { fixture, root } from './test-fixtures.mjs';

const k6 = process.env.K6_BIN || 'k6';
const available = spawnSync(k6, ['version'], { timeout: 10000 }).status === 0;

test('real production-mode backend preserves cart sessions and completes three local runs',
  { skip: !available && 'Install k6 or set K6_BIN', timeout: 120000 }, async t => {
    const f = fixture(t, { PERF_DURATION: '3s', PERF_WARMUP: '2s' });
    const require = createRequire(new URL('../../../app/Howl2Go_backend/package.json', import.meta.url));
    const { MongoMemoryServer } = require('mongodb-memory-server');
    const mongoose = require('mongoose');
    const previous = new Map();
    const setEnv = (name, value) => {
      previous.set(name, process.env[name]);
      process.env[name] = value;
    };
    let database, server, sessionStore;
    try {
      database = await MongoMemoryServer.create({ instance: { ip: '127.0.0.1', dbName: 'howl2go-test' } });
      for (const [name, value] of Object.entries({ NODE_ENV: 'production', USE_MEMORY_DB: 'true',
        APP_VERSION: 'fixture', MONGODB_URI: database.getUri('howl2go-test'),
        SESSION_SECRET: randomBytes(32).toString('hex'), JWT_SECRET: randomBytes(32).toString('hex'),
        JWT_REFRESH_SECRET: randomBytes(32).toString('hex'), GROQ_API_KEY: 'unused-local-provider-placeholder' })) {
        setEnv(name, value);
      }
      await mongoose.connect(process.env.MONGODB_URI);
      const User = (await import('../../../app/Howl2Go_backend/src/models/User.js')).default;
      const user = { email: 'performance.test@example.com', password: randomBytes(16).toString('hex') };
      await User.create({ name: 'Performance Fixture', ...user });
      writeFileSync(f.usersFile, JSON.stringify([user]), { mode: 0o600 });
      const appModule = await import('../../../app/Howl2Go_backend/src/app.js');
      sessionStore = appModule.sessionStore;
      // An early runner failure must not close Mongo while the store still creates its indexes.
      await new Promise((resolve, reject) => sessionStore.get('fixture-bootstrap', error => {
        if (error) reject(error);
        else resolve();
      }));
      server = appModule.default.listen(0, '127.0.0.1');
      await once(server, 'listening');
      const child = spawn(process.execPath, ['scripts/performance/run-baseline.mjs'], {
        cwd: root, env: { ...process.env, ...f.env, TARGET_ENV: 'local', PERF_TELEMETRY: 'none',
          BACKEND_URL: `http://127.0.0.1:${server.address().port}`, K6_BIN: k6 },
        stdio: ['ignore', 'pipe', 'pipe'],
      });
      let output = '';
      child.stdout.on('data', chunk => { output += chunk; });
      child.stderr.on('data', chunk => { output += chunk; });
      const [code] = await once(child, 'close');
      assert.equal(code, 0, output);
      const directory = join(f.directory, 'output/local/fixture');
      const report = JSON.parse(readFileSync(join(directory, 'report.json')));
      assert.equal(report.completed_repeats, 3);
      assert.equal(report.comparable, true);
      assert.equal(report.staging_baseline_qualified, false);
      for (const run of report.runs) {
        assert.equal(run.measurement.failures, 0);
        assert.equal(run.measurement.dropped_iterations, 0);
      }
      assert.equal(JSON.stringify(report).includes(user.password), false);
      assert.equal(output.includes(user.password), false);
      if (process.env.PERF_BACKEND_REPORT_DIR) {
        mkdirSync(process.env.PERF_BACKEND_REPORT_DIR, { mode: 0o700 });
        for (const name of ['report.json', 'report.md']) {
          writeFileSync(join(process.env.PERF_BACKEND_REPORT_DIR, name),
            readFileSync(join(directory, name)), { mode: 0o600 });
        }
      }
    } finally {
      if (server) await new Promise(resolve => server.close(resolve));
      if (sessionStore) await sessionStore.close();
      await mongoose.disconnect();
      if (database) await database.stop();
      for (const [name, value] of previous) {
        if (value === undefined) delete process.env[name];
        else process.env[name] = value;
      }
    }
  });
