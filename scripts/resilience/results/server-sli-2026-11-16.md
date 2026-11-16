# Independent backend server SLO results — 2026-11-16

These read-only supplements assess the exact deployed `a48dd13` recording rules separately from the client/fault hypotheses. Policy SHA-256: `8e57c22970020d87c742ff306bd2e5eac5ba95bbc32aaf6d8246fba2dfc0ed68`. All three window ends have complete, scoped, finite, aligned and fresh recording-rule evidence in each assessed case.

| Case | Worst core server p95 ms | Worst auth server p95 ms | Server windows | Separate experiment result |
| --- | ---: | ---: | --- | --- |
| backend pod | 47.537 | 477.791 | passed | passed |
| cpu | 47.667 | 484.302 | passed | passed |
| memory | 47.556 | 485.404 | passed | zero-restart target missed |
| frontend | 47.556 | 482.727 | passed | passed |
| network-latency | 48.619 | 492.197 | passed | passed |
| mongo-pause | 47.500 | 464.783 | passed | client availability missed |
| provider | 47.537 | 479.660 | passed | retryable status missed |

| process repeat | 47.537 | 479.714 | passed | passed; earlier abort retained |

The earlier process attempt aborted at its client failure budget and has no complete post window. No server SLO pass is claimed for that older attempt. The fully timed repeat has complete controls and its own supplement; both outcomes remain in #163.

The MongoDB case is the key scope difference: **309 of 975 client requests failed and 126 iterations were dropped** in its defined fault interval, while matched-route server histograms passed. Connection failures, dropped work and pre-route session-store errors are outside those route-class measurements. Server success cannot replace client availability checks.

Thresholds remain ≥100 estimated server requests per five-minute window, error ratio ≤1%, core p95 <300 ms and auth p95 <1 second. Short fault-end server windows overlap other traffic. The raw supplements retain each original recording timestamp, exact rolling boundary, query, policy hash and source-report hash.

Direct frontend Service checks bypass Traefik; no frontend ingress/browser SLO is claimed. Provider recommendation probes are also separate from the core recording-rule route class. Raw reports and exact source bundles are retained privately with credential scans.
