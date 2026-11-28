# HOWL2GO: Final Project Report

**Team:** Harsha Vardhan Puvvadi (hpuvvad), Sailesh Sridhar (ssridh29), Adit Shah (ashah45)

**Repository:** <https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO>

**Video:** [link]

**Final release:** [vX.Y.Z]

## Summary of Project

HOWL2GO is a food-discovery web application with a Next.js frontend, an Express backend, MongoDB and natural-language search through the Groq API. The application existed before this course and is the starting workload. Our project is the DevOps platform around it: a Kubernetes (K3s) platform that Ansible builds on VCL machines (Depth 1), observability and blue/green releases gated on service level objectives, or SLOs (Depth 2), and performance and resilience checks (Depth 3).

As shown in our pipeline figure, a change starts on a feature branch and reaches `dev` through a reviewed pull request that must pass lint, unit tests and static analysis. Pushing a release branch runs those checks again, builds and scans the container images, and deploys them to staging, where a smoke check, an SLO check under load and a pod-recovery check can each stop the release. Merging the release branch into `main` deploys each changed component to the idle blue/green copy in production, tests it with synthetic traffic and checks it against the SLOs. Only a version that passes receives users. It is checked again with users on it, and a failure moves them back to the previous version automatically. The final release, v0.6.1, went through every step of this: all three staging checks passed ([staging run](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/46041848392)), and the merge into `main` released both components and published the release with no manual step ([production run](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/46049185241)).

One Ansible command provisions the platform, and a repeat run changes nothing that matters (at most one directory's permissions on the deploy runner). In ten release evaluation runs on VCL, all four healthy versions were released and six faulty ones were stopped or rolled back, with no false rejections. Versions 0.5.0, 0.5.1 and 0.6.1 were then deployed to production with no manual steps after the merge, and 0.6.1 released the frontend as well as the backend. After a rebuild on new VCL machines, the release, rejection and rollback runs were repeated with the same results. In staging tests on dedicated VCL machines, the service recovered from a deleted backend pod in 11.3 seconds, handled 40 requests per second but not 80, and served 144,002 requests over a two-hour test without a failure. The main differences from the proposal are that weighted canary releases and Discord alerts were not done, SLOs are measured over 5 minutes instead of hours, and the capacity, spike and endurance tests are run by hand instead of in every release.

### Final pipeline figure

[Insert the figure. It must show what the system does now, and we must draw it ourselves.]

[One sentence on what changed since the proposal figure.]

## Area(s) of Depth

| Area of depth                                                   | Owner                  |
| :-------------------------------------------------------------- | :--------------------- |
| 1. Reproducible Kubernetes Platform and Container Orchestration | Harsha Vardhan Puvvadi |
| 2. Observability and SLO-Gated Releases                         | Sailesh Sridhar        |
| 3. Resilience and Performance Validation                        | Adit Shah              |

### Depth 1: Reproducible Kubernetes Platform and Container Orchestration

**Owner:** Harsha Vardhan Puvvadi (hpuvvad)

**Goal.** Build the whole HOWL2GO platform from blank VCL machines with one command, and make it safe to run that command again at any time.

**What I accomplished.**

Everything in this area started from one constraint: VCL reservations expire, so the platform has to be rebuilt often, and rebuilding it by hand takes too long and never comes out the same twice. So I wrote one Ansible playbook that turns blank Ubuntu machines into a K3s cluster (a server and any number of agents) and a separate database machine. It checks its inputs before it changes any host, sets each machine's firewall from the inventory, and pins the K3s, Helm and runner versions, so two runs that are weeks apart build the same platform. For development, a local k3d cluster uses the same staging manifests.

On that cluster the playbook deploys staging and production and installs the monitoring stack that Depth 2 builds on. Staging and production each have their own namespace, configuration, Secrets and database. Every application Deployment has startup, readiness and liveness probes, resource limits and two replicas, so Kubernetes replaces a broken pod while the other replica keeps serving.

Next I tested whether that was enough. When I stopped an agent machine, production was down for almost six minutes. Both replicas and Traefik could sit on the same machine, and Kubernetes waited 300 s before replacing pods on a lost machine. I spread the replicas and Traefik across machines and cut that wait to 30 s. In the same test afterwards, the last failed request came 50 s after the stop. For the same reason, production's MongoDB runs on its own machine outside the cluster, so losing a cluster machine never loses the data.

With the data on its own machine, I protected it next. The application's database user can only read and write its own database. MongoDB is backed up every night to two machines, and a restore checks the dump before it replaces anything. I tested this by dropping the database and restoring it. On VCL these backups do not outlive a reservation, because both machines expire with it, and a rebuild reloads the menu from the repository's CSV while users and carts start empty. I built them anyway because nightly backups kept off the database machine are standard practice for a production database, and on machines that last, the same playbook keeps them.

The playbook is meant to be run again at any time, including against a live production, so a rerun has to be safe. A production lock makes releases and playbook runs take turns. A rerun puts replicas, pod spread, Traefik and firewall rules back to the repository's settings, but never changes the version a copy is running, so it cannot undo a release.

The last step connected the platform to the release pipeline. Our CI runner cannot reach VCL's cluster API, so the playbook registers a second runner, used only for deploying, on the K3s server. A check before each job accepts only the release-branch workflow from a `release/` branch and the production workflow from `main`. I also wrote the CI workflows for tests, lint and Semgrep, and the workflow that cuts a release.

To close the loop, on November 27 I rebuilt everything on four new VCL machines from `main` and released v0.6.1 through that runner. The playbook ran in 15 min 19 s with no failed task, and the release went from merge to published with nobody touching it (Depth 2).

**Proposed and delivered.**

| Proposed                                                              | Status                                                                               | Where                                                      |
| :-------------------------------------------------------------------- | :----------------------------------------------------------------------------------- | :--------------------------------------------------------- |
| Ansible roles and one-command K3s provisioning on VCL                 | Done, extended to several nodes and a database host                                  | [deploy/ansible](deploy/ansible)                           |
| Local k3d cluster                                                     | Done                                                                                 | [k3d-up.sh](deploy/local/k3d-up.sh)                        |
| Staging and production namespaces                                     | Done                                                                                 | [namespaces.yaml](deploy/namespaces.yaml)                  |
| Deployments, Services, ingress and service discovery                  | Done                                                                                 | [staging](deploy/staging), [production](deploy/production) |
| ConfigMaps, Secrets, probes, resource limits and labels               | Done. Production secrets are generated on the machines instead of copied from GitHub | [staging](deploy/staging), [production](deploy/production) |
| Replicas and automatic pod recovery                                   | Done, also across machines                                                           | [staging checks](deploy/staging/README.md)                 |
| Reproducibility and idempotency checks                                | Done                                                                                 | [VCL results](deploy/ansible/README.md)                    |
| Added: backups, limited database user, production lock, deploy runner | Done                                                                                 | [VCL results](deploy/ansible/README.md)                    |

**Results.** All of these ran on VCL:

| What was tested                                                                          | Result                                                                                                                           | Evidence                                                                                                                   |
| :--------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------- |
| Four blank machines (server, two agents, database) to a running platform with monitoring | One run, 20 min 20 s                                                                                                             | [Nov 18](deploy/ansible/README.md#vcl-results-2026-11-18-a-blank-cluster-the-password-hand-off-and-runs-without-a-db-host) |
| Same command repeated                                                                    | `changed=0` on all four machines, 6 min 33 s                                                                                     | [Nov 18](deploy/ansible/README.md#vcl-results-2026-11-18-a-blank-cluster-the-password-hand-off-and-runs-without-a-db-host) |
| Pod deletion in staging                                                                  | Back to 2/2 in 6 s; 0 failed in 249 test rounds                                                                                  | [Nov 12](deploy/staging/README.md#vcl-results-2026-11-12)                                                                  |
| Failed readiness probe                                                                   | New pod never became ready and the old pods kept serving; 0 failed in 506 test rounds                                            | [Nov 12](deploy/staging/README.md#vcl-results-2026-11-12)                                                                  |
| Agent machine stopped                                                                    | Production frontend's last failure came 50 s after the stop, with 6 of 410 requests failed; before the fix it was down for 353 s | [Nov 12](deploy/ansible/README.md#vcl-results-2026-11-12-replicas-spread-across-nodes)                                     |
| Database dropped, then restored from the copy on the server                              | Menu (1,146 items), user and cart all back                                                                                       | [Nov 15](deploy/ansible/README.md#vcl-results-2026-11-15-backups-and-a-restore)                                            |
| Rebuild on four new VCL machines from `main`                                             | One run, 15 min 19 s, 0 failed. Repeat: 4 min 15 s, one change (the deploy runner directory's permissions)                       | [Nov 27](docs/evidence/final-release/README.md)                                                                            |
| Live production backend pod deleted                                                      | Replaced and ready in about 7 s; 40 of 40 health checks succeeded                                                                | [Nov 27](docs/evidence/final-release/README.md)                                                                            |
| v0.6.1 production release through the deploy runner                                      | Both components released and the release published, 26 min after the merge, with no manual step                                  | [run](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/46049185241)                                 |

**What changed or was not done.**

- Losing the K3s server, the only control-plane machine, was not tested, and the cluster is not designed to survive it.
- Staging's database volume is tied to one machine, so the staging backend stays down while that machine is. Pods that moved off a lost machine do not move back by themselves.
- A backend pod that starts while MongoDB is down crash-loops instead of waiting ([#208](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/issues/208)).
- Preview and staging can be reached from outside the cluster ([#135](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/issues/135)).
- Staging can be deployed by a release or by the playbook, and whichever ran last decides what it runs.
- The backup schedules were tested at moved times, not at their real 03:00 and 03:30 UTC.
- The workflow that cuts a release failed for v0.6.1 because its token lacked a permission, so that release branch was cut by hand.
- Every `kubectl` call on the deploy runner logs a harmless permission warning for a K3s configuration directory, which makes the release logs noisy.

### Depth 2: Observability and SLO-Gated Releases

**Owner:** Sailesh Sridhar (ssridh29)

**Goal.** Make HOWL2GO measurable, and let service level objectives (SLOs, our targets for errors and speed) decide whether each release is promoted, rejected or rolled back.

**What I accomplished.**

_Observability._ The backend reports how long its requests take, by route template and status code (health checks and the metrics endpoint are left out). Prometheus collects this together with Traefik and cluster metrics, and labels the backend's series with component, slot and version. Recording rules turn them into availability and p95 latency per component. Nine alert rules cover the SLOs, the backend, MongoDB and crashing pods, and the two Grafana dashboards I built show the service and each blue/green release. The stack, rules and dashboards are files in the repository, and CI runs unit tests on the rules.

_Release gate._ A candidate must serve at least 100 requests in a 5-minute window with at most 1% errors, and a p95 under 300 ms for core backend routes, 1 s for password routes and 500 ms for the frontend. I gave password routes their own limit after measuring them on VCL: bcrypt makes them slow on purpose, and they hid the speed of everything else. The gate also checks the test traffic's own failures, pod availability and restarts, because Prometheus alone can miss a timeout or a missing pod. Data it can't read never counts as a pass.

_Blue/green releases._ Each component has a blue and a green copy. Merging a release branch into `main` deploys each changed component to the idle copy, sends it test traffic and runs the gate. Only then are users switched, and the same checks run again with users on it. A failure moves users back to the old copy, which keeps running. The release holds the production lock built in Depth 1, so only one change happens at a time.

_Release branches and images._ A push to a release branch runs lint and tests first, then builds one image per component, scans it with Trivy and stores it under its commit. A critical vulnerability that has a fix stops it. The images are then deployed to staging, where the Depth 3 checks run. Production normally reuses those exact images. After each release, a cleanup job removes the carts and logins the test traffic left behind.

**Proposed and delivered.**

| Proposed                                                                        | Status                                                                                        | Where                                                                                          |
| :------------------------------------------------------------------------------ | :-------------------------------------------------------------------------------------------- | :--------------------------------------------------------------------------------------------- |
| Prometheus, Grafana and Alertmanager from Helm values                           | Done                                                                                          | [values.yaml](monitoring/helm/values.yaml)                                                     |
| Backend, Traefik and cluster metrics                                            | Done                                                                                          | [metrics.js](app/Howl2Go_backend/src/config/metrics.js), [podmonitors](monitoring/podmonitors) |
| Component, slot and version labels                                              | Done for the backend. Traefik has no slot or version, so the frontend is measured per Service | [backend.yaml](monitoring/podmonitors/backend.yaml)                                            |
| Availability and p95 SLIs as recording rules                                    | Done                                                                                          | [sli.rules.yaml](monitoring/rules/sli.rules.yaml), [SLO.md](monitoring/SLO.md)                 |
| Blue/green copies with stable and preview Services                              | Done                                                                                          | [deploy/production](deploy/production)                                                         |
| Production workflow on merge to main, with the SLO gate, promotion and rollback | Done                                                                                          | [production.yml](.github/workflows/production.yml), [scripts/release](scripts/release)         |
| Alert rules and dashboards as code                                              | Done                                                                                          | [alerts.rules.yaml](monitoring/rules/alerts.rules.yaml), [dashboards](monitoring/dashboards)   |
| SLO windows of hours                                                            | Changed to 5 minutes                                                                          | [SLO.md](monitoring/SLO.md)                                                                    |
| Evaluation with injected faults                                                 | Done                                                                                          | [evidence](docs/evidence/depth2/README.md)                                                     |
| Extension: compare with the live version                                        | Partly: minimum request count only                                                            | [slo-thresholds.conf](monitoring/slo-thresholds.conf)                                          |
| Extension: burn-rate alerts with promtool tests                                 | Partly: promtool tests in CI, on fixed-threshold alerts                                       | [rules.test.yaml](monitoring/tests/rules.test.yaml)                                            |
| Extension: Groq and MongoDB metrics                                             | Not done (one alert covers MongoDB being down)                                                |                                                                                                |
| Extension: weighted canary                                                      | Not done; blue/green is used                                                                  |                                                                                                |

**Results.** I ran ten evaluation runs on VCL, some broken on purpose with a test-only fault switch I added to the backend (errors, delays, and faults that start later). The table also has the automatic releases:

| What was tested                               | Result                                                                                                                                                     | Evidence                                                                                                                                                                                                                                                                                    |
| :-------------------------------------------- | :--------------------------------------------------------------------------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Healthy releases (E1, E4, E4b, F1)            | 4 of 4 released, so no false rejections. 0 of 3,452 checks failed through the E1 switch                                                                    | [evidence](docs/evidence/depth2/README.md)                                                                                                                                                                                                                                                  |
| 20% errors (E2)                               | Rejected in 86 s                                                                                                                                           | [evidence](docs/evidence/depth2/README.md)                                                                                                                                                                                                                                                  |
| 10 s hangs (E6)                               | Rejected in 78 s                                                                                                                                           | [evidence](docs/evidence/depth2/README.md)                                                                                                                                                                                                                                                  |
| 500 ms extra latency, no errors (E3)          | Rejected by the SLO gate in 6 min 19 s (core p95 0.975 s, limit 0.3 s)                                                                                     | [evidence](docs/evidence/depth2/README.md)                                                                                                                                                                                                                                                  |
| Too little CPU (E7), missing image (F2)       | Both rejected                                                                                                                                              | [evidence](docs/evidence/depth2/README.md)                                                                                                                                                                                                                                                  |
| Fault that starts after the switch (E5)       | Rolled back about 110 s after users moved                                                                                                                  | [evidence](docs/evidence/depth2/README.md)                                                                                                                                                                                                                                                  |
| Alerts under injected faults                  | Six fired, then cleared                                                                                                                                    | [evidence](docs/evidence/depth2/README.md)                                                                                                                                                                                                                                                  |
| Automatic releases                            | Deployed with no manual steps after the merge; no failed test requests. v0.6.1 released the backend and then the frontend, 0 of 6,983 test requests failed | [v0.5.0](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/44428494366), [v0.5.1](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/44438843467), [v0.6.1](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/46049185241) |
| E1, E3 and E5 repeated on the rebuilt cluster | E1 released with 0 of 3,612 requests failed; E3 rejected (core p95 0.975 s); E5 rolled back 118 s after users moved                                        | [Nov 27](docs/evidence/final-release/README.md)                                                                                                                                                                                                                                             |

In the runs rejected before the switch, users stayed on the working version.

**What changed or was not done.**

- The ten evaluation runs were done by hand: nine with the release script and E7 with the scripts it calls. No rollback has run through the workflow itself, because no faulty version was merged into `main`. E5 shows it, twice, with `release.sh`, the same script the workflow runs.
- v0.5.0 and v0.5.1 changed only the backend, and the frontend was first released by hand (F1). v0.6.1 was the first automatic release of the frontend.
- Alerts show in Alertmanager and Grafana but are not sent to Discord.
- The preview copy can be reached from outside the cluster during a release ([#135](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/issues/135)).
- Errors before a route is matched, such as a failing session store, are left out of core availability. The gate catches them through the test traffic's own failures, once they pass 1% of its requests.

![The blue/green dashboard during the v0.6.1 release (times in EST). The backend moved from green to blue at 13:31 and the frontend from blue to green at 13:44, each after its preview copy passed the gate under test traffic. Errors stayed at 0% and latency stayed under its limits, and the previous versions kept running for rollback.](docs/evidence/final-release/grafana-v061-production-release.png)

### Depth 3: Resilience and Performance Validation

**Owner:** Adit Shah (ashah45)

**Goal.** Catch broken staging candidates before we promote them, and measure how much load the service can handle and how it recovers under failure. Keep heavier tests on dedicated staging so they can use controlled data and resources.

**What I accomplished.**

_CI and smoke tests._ I extended the CI branch filters so the release path gets the same checks as the development branches. Backend integration tests use disposable MongoDB, the default Groq tests use fixtures, and the live provider test runs separately ([#33](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/33)). When smoke tooling changes, its CI tests run against local fixtures. On a release branch, k6 checks the deployed frontend page, backend liveness and readiness, login, profile and cart session persistence. The same HTTP smoke tool catches failures such as a lost session or a slow route in local integration tests ([#40](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/40)).

_Staging gates._ A release-branch push runs smoke after deploy, then sends five requests per second for five minutes to check backend service level indicators (SLIs). The gate checks both k6 failures and Prometheus measurements. Missing evidence or an unhealthy result fails the staging job ([#265](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/265)). The recovery check then confirms two healthy replicas of the same build, deletes one identified pod and requires functional recovery within 180 seconds, followed by 30 seconds of stable service. It measures when the replacement pod is ready and when requests recover, then verifies that load stopped and staging reconciled ([#270](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/270)).

_Baseline, capacity and fault experiments._ I kept the 80% cart, 10% login and 10% profile mix fixed across the baseline and capacity runs. The reports tie latency percentiles, throughput, failures, drops and pod resources to the deployed image, workload and isolated dataset. I ran three baseline repeats, compared one, two and three backend replicas under matching conditions, then measured autoscaling separately so a scale event would not change a fixed-replica result. I also measured the spike, post-spike control, two-hour soak and broader staging fault scenarios ([#153](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/153), [#232](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/232), [#271](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/271)).

_Execution and reporting._ I added a separate manual Actions workflow for the longer studies. It defaults to planning, and the measured run uses a restricted runner. The controller stops test traffic and restores staging on cancellation ([#273](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/273), [#281](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/281)). The staging gates publish verdicts to Prometheus and Grafana, and the capacity dashboard displays measurements from a verified study export. The separate release-to-release comparison reports latency and throughput when the reference matches. It leaves the release verdict to the gates ([#193](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/193), [#266](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/266), [#279](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/279)).

**Proposed and delivered.**

| Proposed | Status | Where |
| :--- | :--- | :--- |
| Repeatable k6 load, stress, spike and soak profiles | Done. Three matching runs establish the healthy VCL baseline | [Profiles](tests/k6/baselines), [baseline results](tests/k6/baselines/results/vcl-2026-11-15-a48dd13.md) |
| Compare candidates against a baseline before promotion | Partly. The staging job enforces absolute SLOs. The separate comparison reports observations when a comparable reference exists | [Staging SLI check](scripts/release/staging_sli.py), [comparison evidence](docs/evidence/staging-checks/2026-11-20-performance-observations.md) |
| Automated resilience checks before a release | Done for one backend pod failure. The other faults were measured in dedicated staging | [Recovery check](scripts/release/staging_pod_recovery.py), [fault matrix](docs/evidence/manual/STAGING-MATRIX-2026-11-16.md) |
| Measure MongoDB and Groq failure behavior | Done as controlled experiments. MongoDB missed its availability target. A follow-up corrected the provider response to HTTP 503 | [Fault matrix](docs/evidence/manual/STAGING-MATRIX-2026-11-16.md), [provider fix](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/189) |
| Capacity limit, replica scaling and bottlenecks | Measured healthy and unhealthy rates for three replica counts, plus HPA timing. The exact throughput limit was not established | [Capacity and resource results](docs/evidence/endurance/2026-11-22-endurance.md) |
| Automated resilience scorecard and game-day results | Partly. Per-run reports, the retained fault matrix and Grafana views are available. A single regenerated scorecard was not delivered | [Experiment evidence](docs/evidence/manual/README.md), [capacity dashboard](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/279) |
| Added: HTTP smoke checks after staging deploy | Done. The workflow checks the frontend and authenticated backend flows before the SLI and recovery checks | [Smoke tests](tests/k6/README.md), [release workflow](.github/workflows/release-branch.yml) |
| Added: separate manual capacity and endurance workflow | Done. The dedicated runner was tested for success, refusal and cancellation with verified restoration | [Workflow acceptance](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/273), [manual-only trigger](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/281) |

**Results.** The release checks ran on the release cluster. The baseline, fault experiments and capacity studies below used dedicated VCL staging. Each result refers to its own run.

| What was tested | Result | Evidence |
| :--- | :--- | :--- |
| Repeatable baseline | Three five-minute runs at 10 offered requests/s completed 9,007 requests with zero failures, drops or restarts. Combined p95 was 306–308 ms across the three runs. | [VCL baseline](tests/k6/baselines/results/vcl-2026-11-15-a48dd13.md) |
| Healthy staging release and deliberate failure | v0.6.1 passed smoke, SLI and pod recovery. A separate v0.6.0 fault candidate passed smoke, failed the SLI gate and did not reach production. The healthy v0.6.0 redeploy passed all three checks. | [Healthy v0.6.1 run](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/46041848392), [fault run](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/45748879940), [restore](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/45685618380/attempts/2) |
| Backend pod recovery | The dedicated two-node run recovered functionally in 11.271 s with zero failures in 1,500 requests and verified cleanup. Slow recovery and interruption failed as expected, and staging was restored. | [Recovery results](docs/evidence/staging-checks/2026-11-20-backend-recovery.md) |
| Matched replica and HPA tests | All three replica counts passed at 10, 20 and 40 offered requests/s. All missed the criteria at 80. The separate HPA test reached two ready replicas at 36 s and returned to one at 394 s from HPA creation. | [Capacity and HPA measurements](docs/evidence/endurance/2026-11-22-endurance.md) |
| Spike and two-hour soak | The spike missed the capacity criteria and the 20 requests/s control passed afterwards. The dedicated soak served 144,002 requests with zero failures or drops and p95 of 333 ms. The independent check confirmed two ready replicas per app and 17 of 17 Prometheus targets up. | [Spike, soak and restoration](docs/evidence/endurance/2026-11-22-endurance.md) |
| Manual Actions workflow | The healthy run completed all 12 replica cases and a separate two-hour soak with 144,003 requests and zero failures or drops. A refused run left the earlier export intact. Cancelling a run stopped live load and the controller verified restoration. | [Healthy run](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/45698848015), [refused run](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/45732778034), [cancelled run](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/45732842441), [acceptance record](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/273#issuecomment-7179388588) |

**What changed or was not done.**

- Only the bounded backend pod experiment became a release check. The wider dedicated-staging exercise covered frontend and backend pod loss, process, CPU, memory, network latency, MongoDB and a controlled Groq outage. The memory, MongoDB and original provider scenarios missed their targets, and those results are retained. A later provider fix returned a retryable HTTP 503 and was verified in a separate run. MongoDB fault testing remains outside the release gate. [Fault matrix](docs/evidence/manual/STAGING-MATRIX-2026-11-16.md), [provider fix](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/189), [later validation](docs/evidence/manual/STAGING-MANUAL-VALIDATION-2026-11-18.md), [#208](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/issues/208).
- The capacity bounds apply to the tested VCL setup. At 80 offered requests/s the four-vCPU host averaged 3.79–3.93 busy cores; k6 and MongoDB each used less than 0.06 cores on average. That points to host CPU contention and the fixed k6 virtual-user budget as constraints. The test did not establish a production throughput limit. [Resource observations](docs/evidence/endurance/2026-11-22-endurance.md#resource-observations).
- The heavier tests run by manual dispatch. When the Actions artifact quota prevented an upload, I retained the verified export outside the VM. The capacity Grafana dashboard displayed the saved study on isolated staging, with all 12 throughput measurements and a nine-pass, three-fail split. Publication of a capacity study on the shared stack remains open. [Workflow evidence](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/273), [Grafana validation](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/279), [#278](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/issues/278).

![GitHub Actions summary for release branch v0.6.1 showing passing backend, frontend, static analysis, build and staging jobs.](docs/evidence/final-release/actions-v061-staging.png)

*The v0.6.1 release-branch workflow passed. The staging job contains the smoke, backend SLI and pod recovery steps. [Staging job](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/46041848392/job/140653531833).*

![Terminal output for the smoke test unit suite showing 16 passes and zero failures.](docs/evidence/final-release/local-smoke-tests.png)

*The local smoke unit suite passed all 16 tests, including input validation and safe test-account setup.*

The v0.6.1 staging job recorded the following backend pod recovery results. [Release evidence](docs/evidence/final-release/README.md).

| Recovery measurement | v0.6.1 staging result |
| :--- | :--- |
| Replacement pod ready | About 9 seconds |
| Service traffic recovered | About 11 seconds |
| Dropped iterations | 0 |

![Grafana capacity dashboard for execution 45698848015-1 with 144,003 soak requests, zero dropped iterations, verified restoration, throughput bars by replica count and a nine-pass, three-fail verdict chart.](docs/evidence/final-release/grafana-staging-capacity.png)

*Capacity on dedicated staging. The bars compare achieved throughput across one, two and three replicas. The verdict chart shows nine passing cases and three failing cases. [Manual workflow run](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/45698848015).*

## Link(s) to Commits

| Person  | Commit                                                                                                                | What it did and how it relates to the area of depth                                             |
| :------ | :-------------------------------------------------------------------------------------------------------------------- | :---------------------------------------------------------------------------------------------- |
| Harsha  | [201a25a](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/201a25a9cb18a1d7dbc9414f3782a55e99f580ad) | Provisions K3s on blank VCL machines with Ansible and deploys staging, the base of the platform |
| Harsha  | [12ca122](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/12ca1225b8eea4742ac2d2ea7ecf2cce800212d1) | Deploys production against a database on its own host                                           |
| Harsha  | [58e2f6f](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/58e2f6f710e66db283bedff5c6c87476c35e2231) | Spreads the app copies across machines and moves them off a lost one sooner                     |
| Harsha  | [ba08c8f](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/ba08c8f7f3407a2de9b0b7034613a2a1bf258855) | Registers the deploy runner on the cluster, which lets releases deploy from GitHub Actions      |
| Sailesh | [e930f52](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/e930f52fe02d6331998120210f364f17bf3bcf5f) | Records the availability and latency SLIs the gate reads                                        |
| Sailesh | [6753e9e](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/6753e9ecb795a04e889f0edfd4659921efd66fff) | The SLO gate, the centre of this area: checks a candidate's SLIs, test traffic and pods         |
| Sailesh | [2882fec](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/2882fecde675a0b910234d08a47d445fd7b8e27d) | Runs a whole blue/green release: candidate, traffic, gate, switch, second check and rollback    |
| Sailesh | [6ea15c3](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/6ea15c3a02261aae2c68ca4175d3e929f833f507) | Starts that release when a release branch is merged into `main`                                 |
| Adit    | [169c31b](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/169c31b281e3fc116782d588357734bedd592b1d) | The k6 smoke checks that run on staging before a release                                        |
| Adit    | [7f879f6](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/7f879f69c607f6d44da01dec06514bc44524fcf4) | Adds the five-minute SLO check under load to the staging job                                    |
| Adit    | [29e25da](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/29e25da55f7df7e2baf2d082fce8c4c1c3ff32ab) | Deletes a backend pod in staging and stops the release if it does not recover in time           |
| Adit    | [0e976b5](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/0e976b59076681b5116a55a91599b03497823905) | Runs and supervises the sudden-spike and two-hour endurance tests                               |
