/* global __ENV, open */
import { Gauge } from 'k6/metrics';

const samples = JSON.parse(open(__ENV.CAPACITY_METRICS_FILE));
const gauges = new Map();
for (const { name } of samples) {
  if (!gauges.has(name)) gauges.set(name, new Gauge(name));
}

export const options = { vus: 1, iterations: 1, systemTags: [] };

export default function () {
  for (const { name, value, tags } of samples) gauges.get(name).add(value, tags);
}
