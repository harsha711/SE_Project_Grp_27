import { createServer } from 'node:http';
import { performance } from 'node:perf_hooks';

export function createProviderStub(nonce, { now = () => performance.now() } = {}) {
  if (!/^[a-f0-9]{32}$/.test(nonce)) throw new Error('invalid_fixture_nonce');
  let unavailableUntil = 0;
  const counts = { healthy: 0, unavailable: 0 };
  const server = createServer(async (req, res) => {
    const reply = (code, data) => { res.writeHead(code, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(data)); };
    if (req.method === 'GET' && req.url === '/healthz') return reply(200, { ready: true });
    if (req.method === 'GET' && req.url === '/state') return reply(200, { nonce, counts, unavailable: now() < unavailableUntil });
    let size = 0; const chunks = [];
    try {
      for await (const chunk of req) {
        size += chunk.length;
        if (size > 65536) { reply(413, { error: 'body_too_large' }); return; }
        chunks.push(chunk);
      }
      const body = JSON.parse(Buffer.concat(chunks).toString('utf8'));
      if (req.method === 'POST' && req.url === '/mode') {
        if (body.nonce !== nonce || !['healthy', 'unavailable'].includes(body.mode) ||
            Object.keys(body).some(key => !['nonce', 'mode'].includes(key))) return reply(400, { error: 'invalid_mode' });
        unavailableUntil = body.mode === 'unavailable' ? now() + 20000 : 0;
        return reply(200, { nonce, mode: body.mode, duration_bound_seconds: 20 });
      }
      if (req.method !== 'POST' || req.url !== '/openai/v1/chat/completions' || !Array.isArray(body.messages)) {
        return reply(400, { error: 'invalid_provider_request' });
      }
      if (now() < unavailableUntil) {
        counts.unavailable++;
        return reply(503, { error: { type: 'service_unavailable', message: 'Controlled provider unavailability' } });
      }
      counts.healthy++;
      return reply(200, { id: `fixture-${nonce}`, object: 'chat.completion', created: Math.floor(Date.now() / 1000),
        model: body.model, choices: [{ index: 0, finish_reason: 'stop', message: { role: 'assistant',
          content: JSON.stringify({ protein: { min: 25 }, sortBy: 'protein_desc', explanation: `Controlled provider ${nonce}` }) } }],
        usage: { prompt_tokens: 1, completion_tokens: 1, total_tokens: 2 } });
    } catch { return reply(400, { error: 'invalid_json' }); }
  });
  server.requestTimeout = 5000; server.headersTimeout = 5000; server.maxHeadersCount = 100;
  return server;
}

