# HOWL2GO: Final Project Report

**Team:** Harsha Vardhan Puvvadi (hpuvvad), Sailesh Sridhar (ssridh29), Adit Shah (ashah45)

**Repository:** <https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO>

**Video:** [link]

**Final release:** [vX.Y.Z]

## Summary of Project

HOWL2GO is a food-discovery web application with a Next.js frontend, an Express backend, MongoDB and natural-language search through the Groq API. The application existed before this course and is the starting workload. Our project is the DevOps platform around it: a Kubernetes (K3s) platform that Ansible builds on VCL machines (Depth 1), observability and blue/green releases gated on service level objectives, or SLOs (Depth 2), and performance and resilience checks (Depth 3).

As shown in our pipeline figure, a change starts on a feature branch and reaches `dev` through a reviewed pull request that must pass lint, unit tests and static analysis. Pushing a release branch runs those checks again, builds and scans the container images, and deploys them to staging, where a smoke check, an SLO check under load and a pod-recovery check can each stop the release. Merging the release branch into `main` deploys each changed component to the idle blue/green copy in production, tests it with synthetic traffic and checks it against the SLOs. Only a version that passes receives users. It is checked again with users on it, and a failure moves them back to the previous version automatically. [Adit, Harsha: the SLO and pod-recovery checks are merged into dev but had not run in a release by November 25. Confirm after the final release.]

One Ansible command provisions the platform, and measured repeat runs reported no changes. In ten release evaluation runs on VCL, all four healthy versions were released and six faulty ones were stopped or rolled back, with no false rejections. Versions 0.5.0 and 0.5.1 were then deployed to production with no manual steps after the merge. In staging tests on dedicated VCL machines, the service recovered from a deleted backend pod in 11.3 seconds, handled 40 requests per second but not 80, and served 144,002 requests over a two-hour test without a failure. The main differences from the proposal are that weighted canary releases and Discord alerts were not done, SLOs are measured over 5 minutes instead of hours, and the capacity, spike and endurance tests are run by hand instead of in every release. [Update with the final release.]

### Final pipeline figure

[Insert the figure. It must show what the system does now, and we must draw it ourselves.]

[One sentence on what changed since the proposal figure.]

## Area(s) of Depth

| Area of depth | Owner |
|:------------------------------------------------|:-------------------------|
| 1. Reproducible Kubernetes Platform and Container Orchestration | Harsha Vardhan Puvvadi |
| 2. Observability and SLO-Gated Releases | Sailesh Sridhar |
| 3. Resilience and Performance Validation | Adit Shah |

### Depth 1: Reproducible Kubernetes Platform and Container Orchestration

**Owner:** Harsha Vardhan Puvvadi (hpuvvad)

**Goal.** Build the whole HOWL2GO platform from blank VCL machines with one command, and make it safe to run that command again at any time.

**What I accomplished.**

*Provisioning.* VCL reservations expire, so the platform has to be rebuilt often. One Ansible playbook turns blank Ubuntu machines into a K3s cluster (a server and any number of agents) and a separate database machine, then deploys staging and production and installs the monitoring stack. It checks its inputs before changing a host, sets the firewall from the inventory, and pins the K3s, Helm and runner versions. A local k3d cluster uses the same staging manifests for development.

*Staging and production.* Each has its own namespace, configuration, Secrets and database. Every application Deployment has startup, readiness and liveness probes, resource limits and two replicas. When I first stopped an agent, production was down for almost six minutes, so I spread the replicas and Traefik across machines and cut the wait before pods on a lost machine are replaced from 300 s to 30 s. Production's MongoDB runs outside the cluster, so losing a cluster machine does not lose the data.

*Keeping production safe.* The application's database user can only read and write its own database. MongoDB is backed up every night to two machines, and a restore checks the dump before it replaces anything. A production lock makes releases and playbook runs take turns. Rerunning the playbook puts replicas, pod spread, Traefik and firewall rules back to the repository's settings, but never changes the released version of an existing copy.

*Deploying from GitHub Actions.* Our CI runner cannot reach VCL's cluster API, so the playbook registers a second runner on the K3s server. A check before each job accepts only the release-branch workflow from a `release/` branch and the production workflow from `main`. I also wrote the CI workflows for tests, lint and Semgrep, and the workflow that cuts a release.

**Proposed and delivered.**

| Proposed | Status | Where |
|:----------------------------|:------------------------------------|:-------------------|
| Ansible roles and one-command K3s provisioning on VCL | Done, extended to several nodes and a database host | [deploy/ansible](deploy/ansible) |
| Local k3d cluster | Done | [k3d-up.sh](deploy/local/k3d-up.sh) |
| Staging and production namespaces | Done | [namespaces.yaml](deploy/namespaces.yaml) |
| Deployments, Services, ingress and service discovery | Done | [staging](deploy/staging), [production](deploy/production) |
| ConfigMaps, Secrets, probes, resource limits and labels | Done. Production secrets are generated on the machines instead of copied from GitHub | [staging](deploy/staging), [production](deploy/production) |
| Replicas and automatic pod recovery | Done, also across machines | [staging checks](deploy/staging/README.md) |
| Reproducibility and idempotency checks | Done | [VCL results](deploy/ansible/README.md) |
| Added: backups, limited database user, production lock, deploy runner | Done | [VCL results](deploy/ansible/README.md) |

**Results.** All of these ran on VCL:

| What was tested | Result | Evidence |
|:----------------------------|:------------------------------------|:-------------------|
| Four blank machines (server, two agents, database) to a running platform with monitoring | One run, 20 min 20 s | [Nov 18](deploy/ansible/README.md#vcl-results-2026-11-18-a-blank-cluster-the-password-hand-off-and-runs-without-a-db-host) |
| Same command repeated | `changed=0` on all four machines, 6 min 33 s | [Nov 18](deploy/ansible/README.md#vcl-results-2026-11-18-a-blank-cluster-the-password-hand-off-and-runs-without-a-db-host) |
| Pod deletion in staging | Back to 2/2 in 6 s; 0 failed in 249 test rounds | [Nov 12](deploy/staging/README.md#vcl-results-2026-11-12) |
| Failed readiness probe | New pod never became ready and the old pods kept serving; 0 failed in 506 test rounds | [Nov 12](deploy/staging/README.md#vcl-results-2026-11-12) |
| Agent machine stopped | Production frontend's last failure came 50 s after the stop, with 6 of 410 requests failed; before the fix it was down for 353 s | [Nov 12](deploy/ansible/README.md#vcl-results-2026-11-12-replicas-spread-across-nodes) |
| Database dropped, then restored from the copy on the server | Menu (1,146 items), user and cart all back | [Nov 15](deploy/ansible/README.md#vcl-results-2026-11-15-backups-and-a-restore) |

**What changed or was not done.**

- Losing the K3s server, the only control-plane machine, was not tested, and the cluster is not designed to survive it.
- Staging's database volume is tied to one machine, so the staging backend stays down while that machine is. Pods that moved off a lost machine do not move back by themselves.
- A backend pod that starts while MongoDB is down crash-loops instead of waiting ([#208](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/issues/208)).
- Preview and staging can be reached from outside the cluster ([#135](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/issues/135)).
- Staging can be deployed by a release or by the playbook, and whichever ran last decides what it runs.
- The backup schedules were tested at moved times, not at their real 03:00 and 03:30 UTC.

[Update after the final release: the rebuild on new VCL machines on November 25, and the final release through the new deploy runner.]

### Depth 2: Observability and SLO-Gated Releases

**Owner:** Sailesh Sridhar (ssridh29)

**Goal.** Make HOWL2GO measurable, and let service level objectives (SLOs, our targets for errors and speed) decide whether each release is promoted, rejected or rolled back.

**What I accomplished.**

*Observability.* The backend reports how long its requests take, by route template and status code (health checks and the metrics endpoint are left out). Prometheus collects this together with Traefik and cluster metrics, and labels the backend's series with component, slot and version. Recording rules turn them into availability and p95 latency per component. Nine alert rules cover the SLOs, the backend, MongoDB and crashing pods, and the two Grafana dashboards I built show the service and each blue/green release. The stack, rules and dashboards are files in the repository, and CI runs unit tests on the rules.

*Release gate.* A candidate must serve at least 100 requests in a 5-minute window with at most 1% errors, and a p95 under 300 ms for core backend routes, 1 s for password routes and 500 ms for the frontend. I gave password routes their own limit after measuring them on VCL: bcrypt makes them slow on purpose, and they hid the speed of everything else. The gate also checks the test traffic's own failures, pod availability and restarts, because Prometheus alone can miss a timeout or a missing pod. Data it can't read never counts as a pass.

*Blue/green releases.* Each component has a blue and a green copy. Merging a release branch into `main` deploys each changed component to the idle copy, sends it test traffic and runs the gate. Only then are users switched, and the same checks run again with users on it. A failure moves users back to the old copy, which keeps running. The release holds the production lock built in Depth 1, so only one change happens at a time.

*Release branches and images.* A push to a release branch runs lint and tests first, then builds one image per component, scans it with Trivy and stores it under its commit. A critical vulnerability that has a fix stops it. The images are then deployed to staging, where the Depth 3 checks run. Production normally reuses those exact images. After each release, a cleanup job removes the carts and logins the test traffic left behind.

**Proposed and delivered.**

| Proposed | Status | Where |
|:----------------------------|:------------------------------------|:-------------------|
| Prometheus, Grafana and Alertmanager from Helm values | Done | [values.yaml](monitoring/helm/values.yaml) |
| Backend, Traefik and cluster metrics | Done | [metrics.js](app/Howl2Go_backend/src/config/metrics.js), [podmonitors](monitoring/podmonitors) |
| Component, slot and version labels | Done for the backend. Traefik has no slot or version, so the frontend is measured per Service | [backend.yaml](monitoring/podmonitors/backend.yaml) |
| Availability and p95 SLIs as recording rules | Done | [sli.rules.yaml](monitoring/rules/sli.rules.yaml), [SLO.md](monitoring/SLO.md) |
| Blue/green copies with stable and preview Services | Done | [deploy/production](deploy/production) |
| Production workflow on merge to main, with the SLO gate, promotion and rollback | Done | [production.yml](.github/workflows/production.yml), [scripts/release](scripts/release) |
| Alert rules and dashboards as code | Done | [alerts.rules.yaml](monitoring/rules/alerts.rules.yaml), [dashboards](monitoring/dashboards) |
| SLO windows of hours | Changed to 5 minutes | [SLO.md](monitoring/SLO.md) |
| Evaluation with injected faults | Done | [evidence](docs/evidence/depth2/README.md) |
| Extension: compare with the live version | Partly: minimum request count only | [slo-thresholds.conf](monitoring/slo-thresholds.conf) |
| Extension: burn-rate alerts with promtool tests | Partly: promtool tests in CI, on fixed-threshold alerts | [rules.test.yaml](monitoring/tests/rules.test.yaml) |
| Extension: Groq and MongoDB metrics | Not done (one alert covers MongoDB being down) | |
| Extension: weighted canary | Not done; blue/green is used | |

**Results.** I ran ten evaluation runs on VCL, some broken on purpose with a test-only fault switch I added to the backend (errors, delays, and faults that start later). The table also has the automatic releases:

| What was tested | Result | Evidence |
|:----------------------------|:------------------------------------|:-------------------|
| Healthy releases (E1, E4, E4b, F1) | 4 of 4 released, so no false rejections. 0 of 3,452 checks failed through the E1 switch | [evidence](docs/evidence/depth2/README.md) |
| 20% errors (E2) | Rejected in 86 s | [evidence](docs/evidence/depth2/README.md) |
| 10 s hangs (E6) | Rejected in 78 s | [evidence](docs/evidence/depth2/README.md) |
| 500 ms extra latency, no errors (E3) | Rejected by the SLO gate in 6 min 19 s (core p95 0.975 s, limit 0.3 s) | [evidence](docs/evidence/depth2/README.md) |
| Too little CPU (E7), missing image (F2) | Both rejected | [evidence](docs/evidence/depth2/README.md) |
| Fault that starts after the switch (E5) | Rolled back about 110 s after users moved | [evidence](docs/evidence/depth2/README.md) |
| Alerts under injected faults | Six fired, then cleared | [evidence](docs/evidence/depth2/README.md) |
| Automatic releases | Deployed with no manual steps after the merge; no failed test requests | [v0.5.0](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/44428494366), [v0.5.1](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/44438843467) |

In the runs rejected before the switch, users stayed on the working version.

**What changed or was not done.**

- The ten evaluation runs were done by hand: nine with the release script and E7 with the scripts it calls. [Update if a rollback is shown through the workflow.]
- The automatic releases above changed only the backend. The frontend was released by hand (F1). [Update after the final release.]
- Alerts show in Alertmanager and Grafana but are not sent to Discord.
- The preview copy can be reached from outside the cluster during a release ([#135](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/issues/135)).
- Errors before a route is matched, such as a failing session store, are left out of core availability. The gate catches them through the test traffic's own failures, once they pass 1% of its requests.

[Screenshot: the blue/green dashboard during the final release, with a caption]

### Depth 3: Resilience and Performance Validation

**Owner:** Adit Shah (ashah45)

**Goal.** [One or two sentences: what you set out to do.]

**What I accomplished.** [Two or three short paragraphs: what you built, how it works in the pipeline, and why you made the main choices. For example: staging checks, failure experiments, capacity and endurance. Say for each whether it blocks a release, only reports, or is run by hand.]

**Results.** [The numbers that show it works. Keep the strongest three to six rows.]

| What was tested | Result | Evidence |
|:-------------------------|:-----------------------------------|:---------------|
| [test] | [result] | [link] |
| [test] | [result] | [link] |
| [test] | [result] | [link] |

**What changed or was not done.** [Anything that differs from the proposal, was only done by hand, or does not work yet.]

[Optional: one screenshot, with a caption]

## Link(s) to Commits

| Person | Commit | What it did and how it relates to the area of depth |
|:----------|:----------|:--------------------------------------------------|
| Harsha | [201a25a](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/201a25a9cb18a1d7dbc9414f3782a55e99f580ad) | Provisions K3s on blank VCL machines with Ansible and deploys staging, the base of the platform |
| Harsha | [12ca122](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/12ca1225b8eea4742ac2d2ea7ecf2cce800212d1) | Deploys production against a database on its own host |
| Harsha | [58e2f6f](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/58e2f6f710e66db283bedff5c6c87476c35e2231) | Spreads the app copies across machines and moves them off a lost one sooner |
| Harsha | [ba08c8f](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/ba08c8f7f3407a2de9b0b7034613a2a1bf258855) | Registers the deploy runner on the cluster, which lets releases deploy from GitHub Actions |
| Sailesh | [e930f52](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/e930f52fe02d6331998120210f364f17bf3bcf5f) | Records the availability and latency SLIs the gate reads |
| Sailesh | [6753e9e](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/6753e9ecb795a04e889f0edfd4659921efd66fff) | The SLO gate, the centre of this area: checks a candidate's SLIs, test traffic and pods |
| Sailesh | [2882fec](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/2882fecde675a0b910234d08a47d445fd7b8e27d) | Runs a whole blue/green release: candidate, traffic, gate, switch, second check and rollback |
| Sailesh | [6ea15c3](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/6ea15c3a02261aae2c68ca4175d3e929f833f507) | Starts that release when a release branch is merged into `main` |
| Adit | [169c31b](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/169c31b281e3fc116782d588357734bedd592b1d) | The k6 smoke checks that run on staging before a release |
| Adit | [7f879f6](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/7f879f69c607f6d44da01dec06514bc44524fcf4) | Adds the five-minute SLO check under load to the staging job |
| Adit | [29e25da](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/29e25da55f7df7e2baf2d082fce8c4c1c3ff32ab) | Deletes a backend pod in staging and stops the release if it does not recover in time |
| Adit | [0e976b5](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/0e976b59076681b5116a55a91599b03497823905) | Runs and supervises the sudden-spike and two-hour endurance tests |
