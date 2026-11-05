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
