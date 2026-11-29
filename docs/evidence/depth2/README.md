# Depth 2 evidence: SLO-gated blue/green releases

This records what happens when a release goes through the release pipeline: whether a bad version is stopped, how fast, what a healthy switch costs users, and whether healthy versions get rejected by mistake.

## Setup

- One VCL reservation (Ubuntu 24.04, 4 CPUs, 8 GB), provisioned by `deploy/ansible/site.yml` from `dev` at `9ebb6f1`: ok=46, failed=0, 528 s. K3s `v1.37.2+k3s1`.
- `monitoring/install.sh` for Prometheus, Alertmanager and Grafana, with the alert rules from #178 and the dashboards from #114 and #180.
- Production set up with `scripts/release/setup-production.sh`: blue and green slots for the backend and the frontend, 2 replicas each. For this test, production used the staging MongoDB instead of the playbook's separate database host.
- Releases ran `scripts/release/release.sh` from #127, by hand on the server, which is what `production.yml` runs. No deploy runner was registered (#123), so there are no workflow run links.
- Candidates were the playbook's image under a new tag for each run. Faults come from the backend's test-only fault injection (#95), set on the candidate slot only: `FAULT_ERROR_RATE`, `FAULT_LATENCY_MS`, `FAULT_DELAY_START_S`.
- Gate limits from `monitoring/slo-thresholds.conf`: error ratio under 1%, core p95 under 300 ms, password routes p95 under 1 s, at least 100 requests in the 5 minute window. The test traffic (k6, 5 requests a second for 6 minutes per check) also stops a run once more than 1% of its requests fail after the first minute.
- The test traffic's own p95 in `traffic-backend.json` (about 295 ms in the healthy backend runs) covers every request it sends, including the logins, which hash a password with bcrypt and take about 0.45 to 0.49 s. The gate checks the core routes' p95 (about 48 ms in those runs) and the password routes' p95 separately, each against its own limit (#116), so a test traffic p95 near 300 ms isn't a near miss.

Times are UTC on 2026-11-17 and 2026-11-18. Each run's result files are in [runs/](runs/), one folder per row of the table:

- `release-<component>.json`: what `release.sh` decided and why (`released`, `rejected` or `rolled_back`)
- `gate-<component>-preview.json` and `gate-<component>-live.json`: the SLO gate's verdict before and after the switch, with the measured values, the limits and any failed checks
- `traffic-<component>.json`: the last test traffic run (requests, failures, p95). `gate-<component>.json` is the gate's last output
- A run that stopped early has no file for the checks it never reached.

## Results

| Run | Candidate | Expected | Result | Stopped by | Time | Users |
| --- | --- | --- | --- | --- | --- | --- |
| E1 | healthy backend | released | released | – | 12 min 33 s | 0 failed of 3,452 checks through the switch |
| E2 | backend, 20% errors | rejected before the switch | rejected | test traffic: 53 of 311 requests failed (17%) | 86 s | stayed on the live version |
| E3 | backend, +500 ms | rejected before the switch | rejected | SLO gate: core p95 0.975 s (limit 0.3 s), no errors; k6's own p95 was 795 ms | 6 min 19 s | stayed on the live version |
| E6 | backend, requests hang 10 s | rejected before the switch | rejected | test traffic: 84 of 86 requests timed out at 5 s | 78 s | stayed on the live version |
| E5 | backend, 5% errors starting 470 s after the pods start | rolled back after the switch | rolled back | live check after the switch: 7 of 555 requests failed (1.3%) | switch about 23:16:50, rollback right after 23:18:39 | on the bad version for about 110 s, with errors only after the fault started |
| E7 | backend, CPU limited to 50m | rejected | rejected | test traffic: 146 of 150 requests failed, most as connection failures; the gate also failed on container restarts and a failed scrape | 155 s | not switched |
| F1 | healthy frontend | released | released | – | 12 min 35 s | |
| F2 | frontend image that doesn't exist | rejected | rejected | the candidate never became ready | 3 min 3 s | stayed on the live version |
| E4 | healthy backend | released | released | – | 12 min 31 s | |
| E4b | healthy backend (the image with #185) | released | released | – | 12 min 29 s | |

**False rejections: 0 of 4 healthy releases** (E1, F1, E4, E4b). On 2026-11-14, an earlier reservation released 5 of 5 healthy candidates, rejected a 5% error candidate in 89 s and rolled back a delayed fault 105 s after the switch.

What the runs show:

- Errors and hangs are caught by the test traffic within about 90 seconds (E2, E6).
- A slow candidate without errors (E3) passes the test traffic and is caught by the SLO gate's latency check. That's the case the gate is there for.
- A fault that only appears after the switch (E5) passes the preview check and is rolled back by the live check, about 110 s after users were moved.
- A switch to a healthy version costs users nothing: a pod sending a backend and a frontend request every 0.2 s through all of E1 got 0 errors.
- In every rejected run, users stayed on the version that was already live.

Run windows, for the dashboards: E1 22:48–23:01, E2 23:01–23:03, E3 23:02–23:09, E6 23:09–23:10, E5 23:10–23:19, F1 23:18–23:31, F2 23:31–23:34, E4 23:34–23:47, E4b 23:54–00:07, E7 00:40–00:44 (run by hand: `deploy-candidate.sh`, the CPU limit, then `synthetic-traffic.sh` and `slo-gate.sh`, the steps `release.sh` runs).

## Alerts

With faults on the live backend slot (10% errors, +600 ms) and steady traffic, a crash-looping pod in staging, and staging's MongoDB scaled to 0 for 3 minutes, Alertmanager showed:

| Alert | Firing at | Rule |
| --- | --- | --- |
| BackendLatencyHigh | 00:15:08, 6 min 42 s after the faults started | live core p95 over 300 ms for 5 min |
| BackendErrorRatioHigh | 00:15:38, 7 min 12 s after | live error ratio over 1% for 5 min |
| PodCrashLooping | 00:17:09 | restarting container for 5 min |
| MongoNotReady | 00:17:39, about 1.5 min after MongoDB was scaled down | no available MongoDB pod for 1 min |
| BackendNotReady | 00:18:09 | live backend Service without ready pods for 1 min |
| BackendTargetDown | 00:18:39 | backend scrape failing for 2 min |

All of them cleared once the faults were removed and MongoDB was back. Two things this turned up are tracked separately: Prometheus can't reach node-exporter through the VCL firewall (#207, fixed by #210), and a backend pod that starts during a MongoDB outage crash-loops instead of waiting.

## Releases through the workflow

The runs above were started by hand. Once the deploy runner was registered, the same `release.sh` ran from `production.yml` on each merge into `main`:

- [v0.6.1](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/46049185241): the first release of both components through the workflow ([details](../final-release/README.md)).
- [v0.7.0](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/46225157719): cut by the Cut release workflow, and its [staging job](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/46223836510) passed. After the merge, the backend and then the frontend passed the gate before and after the switch: 1,517 and 1,487 backend requests, 1,409 and 1,412 frontend requests, no errors, p95 under 50 ms. v0.7.0 was published 27 minutes after the merge.

## Screenshots

These are from a rebuilt cluster on 2026-11-27, where E1, E3 and E5 were repeated ([details](../final-release/README.md)). Times are EST.

- [A healthy release, v0.6.1](../final-release/grafana-v061-production-release.png): the backend and then the frontend switch slots, each after its preview copy passed the gate under test traffic, with no errors.
- [E3, then E5](../final-release/grafana-E5-rollback.png): the slow E3 candidate stays on preview with a core p95 near 1 s while users stay on green. The E5 candidate is then switched in, fails the live check, and users move back about two minutes later.
