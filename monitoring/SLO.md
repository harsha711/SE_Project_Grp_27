# Service level objectives

An SLI is a number we measure. An SLO is the target it has to meet. The release gate compares a candidate's SLIs against these SLOs before and after switching traffic.

## SLOs

Each one is judged over a 5 minute window. VCL environments are short-lived, so longer windows wouldn't have enough history. The machine-readable values are in `slo-thresholds.conf`.

| Component | What's measured | SLI | SLO | Baseline |
| --------- | --------------- | --- | --- | -------- |
| Backend, core routes | `/api/users/*`, `/api/cart/*` | Availability | At least 99% | 100% |
| Backend, core routes | `/api/users/*`, `/api/cart/*` | p95 latency | Under 300 ms | 169 ms |
| Frontend | Traefik, per Service | Availability | At least 99% | 100% |
| Frontend | Traefik, per Service | p95 latency | Under 500 ms | Under 50 ms |

Each one also needs at least 100 requests in the window. With fewer, a percentage doesn't mean much, so the gate treats it as a failure.

## What counts as a failure

- A 5xx response, counted by the SLIs.
- A timeout, an overloaded or missing pod, or missing data. Prometheus can miss these, so the gate also has to check the test traffic's own results and the candidate's pods.

A 4xx usually means the client sent something wrong, so it doesn't count against availability.

## What's left out

- `/api/health/*` and `/metrics` aren't recorded. They aren't user traffic, and they would make the numbers look better than they are.
- Unknown URLs are recorded as `unmatched` and left out of core. Requests rejected by authentication before they reach a route also count as `unmatched`.
- A 5xx from code that runs before a route is matched, such as the session store or authentication, is also recorded as `unmatched`, so core availability doesn't see it. The session store is only used by cart routes, so if it goes down, cart requests drop out of core while user and food routes still report. The release gate catches these through the test traffic's own results, which count every unexpected answer, once they are more than 1% of the test's requests.
- `/api/food/recommend` isn't part of core. It waits on the LLM provider, so it's slower and depends on another service. It can get its own SLO later.

## How the SLIs are recorded

`rules/sli.rules.yaml` records these every 15 seconds:

| Series | Meaning |
| ------ | ------- |
| `sli:request_rate:rate5m` | Requests per second |
| `sli:error_ratio:rate5m` | Share of requests that returned 5xx. Availability is 1 minus this |
| `sli:latency_p95:rate5m` | 95% of requests finished within this many seconds |

Backend series have `namespace`, `component`, `slot`, `version` and `route_class` labels. Frontend series have `component` and `service`. Traefik doesn't know about slots or versions, so `service` tells live traffic from preview.

The rules look back 5 minutes. Running test traffic for at least that long before reading them means the window only holds requests made to the candidate.

## Baselines

Measured on a local k3d cluster with one replica per slot, on the live slot. `scripts/release/synthetic-traffic.sh` sent 330 seconds of backend traffic, and the SLIs were read straight after, so the 5 minute window only held those requests. Frontend traffic was then sent and read the same way. The two ran one after the other because the frontend's login flow also reaches the backend. No requests failed.

| Measured | Backend | Frontend |
| -------- | ------- | -------- |
| Requests per second | 4.6 | 4.3 |
| Requests in 5 minutes | 1380 | 1299 |
| Error ratio | 0 | 0 |
| p95 | 169 ms | Under 50 ms |

Backend latency per route:

| Route | p50 | p95 |
| ----- | --- | --- |
| `/api/users/login` | 175 ms | 243 ms |
| `/api/users/profile` | Under 50 ms | Under 50 ms |
| `/api/cart`, `/api/cart/items`, `/api/cart/items/:foodItemId` | Under 50 ms | Under 50 ms |

Backend traffic was a cart journey per test user (view, add, update, remove, profile), with login about 9% of requests. Frontend traffic requested six pages and a small login flow, which also sent about 0.1 logins a second to the live backend.

## Limits

- **Latency is estimated from buckets.** "Under 50 ms" is as precise as it gets, because the smallest bucket is 50 ms. Prometheus reports about 47.5 ms when every request lands in that bucket.
- **Core p95 depends on the traffic mix.** Login is the slow route because of password hashing, so more logins push core p95 towards login's 243 ms, close to the 300 ms SLO.
- **Frontend latency includes the backend** for routes the frontend forwards, and Traefik can't separate them by path. Test traffic sticks to pages and a small login flow. LLM routes are left out, or their calls would break the 500 ms SLO.
- **Traefik doesn't count its own 503s** when a Service has no pods, so the frontend SLI can't catch that alone.
- **A local cluster isn't VCL.** These baselines have to be measured again there, and the SLOs reviewed against the new numbers.

## Check the rules

Needs `kubectl` pointing at a cluster where `install.sh` has run, because the dry run looks up the PrometheusRule type there.

    kubectl create --dry-run=client -f monitoring/rules/sli.rules.yaml -o jsonpath='{.spec}' | docker run -i --rm --entrypoint promtool prom/prometheus:v3.16.0 check rules
