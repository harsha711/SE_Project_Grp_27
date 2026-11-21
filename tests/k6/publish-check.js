/* global __ENV, open */
import { Gauge } from 'k6/metrics';

const data = JSON.parse(open(__ENV.RELEASE_CHECK_METRICS_FILE));
const gauges = Object.fromEntries(Object.keys(data.metrics).map(name => [name, new Gauge(name)]));
export const options = { vus: 1, iterations: 1, tags: data.labels, systemTags: [] };
export default function () {
  for (const [name, value] of Object.entries(data.metrics)) gauges[name].add(value);
}
