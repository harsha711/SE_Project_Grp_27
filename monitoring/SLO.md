# Service level objectives

An SLI is a number we measure. An SLO is the target it has to meet. The release gate compares a candidate's SLIs against these SLOs before and after switching traffic.

## SLOs

Each one is judged over a 5 minute window. VCL environments are short-lived, so longer windows wouldn't have enough history. The machine-readable values are in `slo-thresholds.conf`.

| Component | What's measured | SLI | SLO | Baseline |
| --------- | --------------- | --- | --- | -------- |
| Backend, core routes | `/api/users/*`, `/api/cart/*` | Availability | At least 99% | 100% |
| Backend, core routes | The same, except the password routes | p95 latency | Under 300 ms | Under 50 ms |
| Backend, password routes | `/api/users/login`, `/api/users/register`, `/api/users/change-password` | p95 latency | Under 1 s | 243 ms local, 490 ms on VCL |
| Frontend | Traefik, per Service | Availability | At least 99% | 100% |
| Frontend | Traefik, per Service | p95 latency | Under 500 ms | Under 50 ms |

The password routes check or hash a password with bcrypt, which is slow on purpose so that stolen hashes are hard to crack. In the test traffic they are about 9% of requests, more than the 5% a p95 leaves out, so with them in core their speed decided the whole p95. On VCL, login's p95 was 490 ms and core p95 385 ms, over the limit, while every other route stayed under 50 ms. With their own limit, a slowdown in the cart still shows in core p95. Availability and the request count still cover all core routes together, because a failed login is as bad as a failed cart request.

The core routes and the frontend each need at least 100 requests in the window. With fewer, a percentage doesn't mean much, so the gate treats it as a failure. The password routes are counted with the core routes.

The password routes' p95 has no minimum of its own. In a 5 minute window of release test traffic there were 114 to 136 logins out of about 1,300 core requests (measured on the local cluster), so it rests on over a hundred requests. With no logins at all the gate reports no data for it and doesn't pass, which fails safe. A change to the test traffic's mix needs this checked again.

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

Backend series have `namespace`, `component`, `slot`, `version` and `route_class` labels. `route_class` is `core` for all three, plus `auth` for the password routes' p95. Frontend series have `component` and `service`. Traefik doesn't know about slots or versions, so `service` tells live traffic from preview.

The rules look back 5 minutes. Running test traffic for at least that long before reading them means the window only holds requests made to the candidate.

## Baselines

Measured on a local k3d cluster with one replica per slot, on the live slot. `scripts/release/synthetic-traffic.sh` sent 330 seconds of backend traffic, and the SLIs were read straight after, so the 5 minute window only held those requests. Frontend traffic was then sent and read the same way. The two ran one after the other because the frontend's login flow also reaches the backend. No requests failed.

| Measured | Backend | Frontend |
| -------- | ------- | -------- |
| Requests per second | 4.6 | 4.3 |
| Requests in 5 minutes | 1380 | 1299 |
| Error ratio | 0 | 0 |
| p95 | 169 ms (login included) | Under 50 ms |

Backend latency per route:

| Route | p50 | p95 |
| ----- | --- | --- |
| `/api/users/login` | 175 ms | 243 ms |
| `/api/users/profile` | Under 50 ms | Under 50 ms |
| `/api/cart`, `/api/cart/items`, `/api/cart/items/:foodItemId` | Under 50 ms | Under 50 ms |

Backend traffic was a cart journey per test user (view, add, update, remove, profile), with login about 9% of requests. Frontend traffic requested six pages and a small login flow, which also sent about 0.1 logins a second to the live backend.

Both were measured again on a VCL reservation (Ubuntu 24.04, 4 CPUs, 8 GB) shared with staging and the monitoring stack, with the same traffic on the preview slot, one after the other. No requests failed.

| Measured on VCL | p95 |
| --------------- | --- |
| `/api/users/login` | 490 ms |
| `/api/users/profile`, `/api/cart`, `/api/cart/items`, `/api/cart/items/:foodItemId` | Under 50 ms |
| Frontend, through Traefik | Under 50 ms |

The frontend's login flow is about 2% of its requests, below the 5% a p95 leaves out, so the slow login doesn't show in the frontend's p95.

## Limits

- **Latency is estimated from buckets.** "Under 50 ms" is as precise as it gets, because the smallest bucket is 50 ms. Prometheus reports about 47.5 ms when every request lands in that bucket.
- **The password routes' limit sits on a bucket edge.** The buckets go 0.3, 0.5 and 1 second, so a p95 can only be judged at those edges. Login on VCL is just under 0.5 seconds, so a 0.5 limit would fail at random, while 1 second still catches login getting twice as slow.
- **Frontend latency includes the backend** for routes the frontend forwards, and Traefik can't separate them by path. Test traffic sticks to pages and a small login flow. LLM routes are left out, or their calls would break the 500 ms SLO.
- **Traefik doesn't count its own 503s** when a Service has no pods, so the frontend SLI can't catch that alone.
- **A local cluster isn't VCL.** Both components were measured on VCL as well (above), and the SLOs hold there. They need measuring again if the VCL size or the test traffic changes.

## Check the rules

    monitoring/test-rules.sh

Needs Docker. It checks the rules with promtool and runs their unit tests (see the README).

## Staging check reporting

The staging release job publishes k6 measurements and explicit check verdicts
to the staging release-check dashboard. These `k6_*` series report test outcomes;
the gate still evaluates the existing `sli:*` backend recording rules and client
evidence. Receiver write failures produce publication warnings/receipts without
changing the gate verdict. Prometheus ingress is limited to the
monitoring namespace and exact cluster-node IPs before the receiver is enabled;
application and preview pods cannot push series into production SLO inputs. See
README.md for the K3s enforcement and node-membership requirements.
