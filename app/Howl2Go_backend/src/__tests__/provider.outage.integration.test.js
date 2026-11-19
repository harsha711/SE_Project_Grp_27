import { test } from '@jest/globals';
import mongoose from 'mongoose';
import assert from 'node:assert/strict';
import { once } from 'node:events';
import { randomBytes } from 'node:crypto';
import { createProviderStub } from './fixtures/provider.stub.js';

test('the production recommendation route uses the controlled upstream and recovers', async () => {
  const previous = new Map();
  const nonce = randomBytes(16).toString('hex');
  let provider, server, store;
  const originalError = console.error;
  try {
    // Global setup supplies memory MongoDB locally and the throwaway container in CI.
    const database = new URL(process.env.MONGODB_URI);
    assert.equal(database.protocol, 'mongodb:');
    assert.equal(database.hostname, '127.0.0.1');
    assert.equal(database.pathname, '/howl2go-test');
    assert.equal(database.username, '');
    assert.equal(database.password, '');
    provider = createProviderStub(nonce);
    provider.listen(0, '127.0.0.1');
    await once(provider, 'listening');
    const upstream = `http://127.0.0.1:${provider.address().port}`;
    const environment = { NODE_ENV: 'production', APP_VERSION: 'provider-fixture',
      MONGODB_URI: database.href, GROQ_BASE_URL: upstream,
      GROQ_API_KEY: 'controlled-provider-fixture-not-a-secret', SESSION_SECRET: randomBytes(32).toString('hex'),
      JWT_SECRET: randomBytes(32).toString('hex'), JWT_REFRESH_SECRET: randomBytes(32).toString('hex') };
    for (const [key, value] of Object.entries(environment)) {
      previous.set(key, process.env[key]); process.env[key] = value;
    }
    await mongoose.connect(process.env.MONGODB_URI);
    const module = await import('../app.js');
    store = module.sessionStore;
    server = module.default.listen(0, '127.0.0.1');
    await once(server, 'listening');
    const backend = `http://127.0.0.1:${server.address().port}`;
    const post = async (url, body) => {
      const response = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      return [response.status, await response.json()];
    };
    const recommendation = () => post(backend + '/api/food/recommend', { query: 'high protein food', limit: 1 });
    let [status, body] = await recommendation();
    assert.equal(status, 200); assert.equal(body.explanation, `Controlled provider ${nonce}`);
    await post(upstream + '/mode', { nonce, mode: 'unavailable' });
    console.error = () => {}; // The expected provider exception is asserted through the real HTTP response.
    [status, body] = await recommendation();
    assert.equal(status, 503); assert.equal(body.success, false); assert.ok(body.message.includes('temporarily unavailable')); assert.ok(!JSON.stringify(body).includes('Controlled provider unavailability'));
    await post(upstream + '/mode', { nonce, mode: 'healthy' });
    [status, body] = await recommendation();
    assert.equal(status, 200); assert.equal(body.explanation, `Controlled provider ${nonce}`);
    const state = await (await fetch(upstream + '/state')).json();
    assert.equal(state.counts.healthy, 2); assert.ok(state.counts.unavailable >= 1);
  } finally {
    console.error = originalError;
    if (server) await new Promise(resolve => { server.close(resolve); server.closeAllConnections(); });
    if (store) await store.close();
    await mongoose.disconnect();
    if (provider) await new Promise(resolve => { provider.close(resolve); provider.closeAllConnections(); });
    for (const [key, value] of previous) {
      if (value === undefined) delete process.env[key]; else process.env[key] = value;
    }
  }
}, 120000);
