import client from 'prom-client';
import config from './env.js';

export const register = new client.Registry();

client.collectDefaultMetrics({ register });

const appInfo = new client.Gauge({
  name: 'app_info',
  help: 'Version of the running app',
  labelNames: ['version'],
  registers: [register],
});

appInfo.set({ version: config.appVersion }, 1);

export const httpRequestDuration = new client.Histogram({
  name: 'http_server_request_duration_seconds',
  help: 'How long HTTP requests take, in seconds',
  labelNames: ['method', 'route', 'status_code'],
  buckets: [0.05, 0.1, 0.25, 0.3, 0.5, 1, 2.5, 5, 10],
  registers: [register],
});
