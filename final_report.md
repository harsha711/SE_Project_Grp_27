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

**Goal.** [One or two sentences: what you set out to do.]

**What I accomplished.** [Two or three short paragraphs: what you built, how it works in the pipeline, and why you made the main choices. For example: provisioning, staging and production, the deploy runner, database safety, idempotency.]

**Results.** [The numbers that show it works. Keep the strongest three to six rows.]

| What was tested | Result | Evidence |
|:-------------------------|:-----------------------------------|:---------------|
| [test] | [result] | [link] |
| [test] | [result] | [link] |
| [test] | [result] | [link] |

**What changed or was not done.** [Anything that differs from the proposal, was only done by hand, or does not work yet.]

[Optional: one screenshot, with a caption]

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
| Harsha | [201a25a](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/201a25a9cb18a1d7dbc9414f3782a55e99f580ad) | Provisions K3s and deploys staging on VCL with Ansible. [Describe your effort] |
| Harsha | [12ca122](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/12ca1225b8eea4742ac2d2ea7ecf2cce800212d1) | Deploys production against a separate database host. [Describe your effort] |
| Sailesh | [bb5a0ce](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/bb5a0cef2178a4c39a97ce6005b9ab9883147a20) | Deploys Prometheus, Grafana and Alertmanager from versioned Helm values |
| Sailesh | [e930f52](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/e930f52fe02d6331998120210f364f17bf3bcf5f) | Records the availability and latency SLIs the gate reads |
| Sailesh | [cc9fed8](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/cc9fed82afe1a7e4554a99c116e553db71de3b84) | Alert rules for the SLOs, the backend and MongoDB |
| Sailesh | [50c230e](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/50c230e1f054c6df2ddf173f1f5a7e8b9c1d3f27) | The backend's blue and green slots, the base of the deployment strategy |
| Sailesh | [6753e9e](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/6753e9ecb795a04e889f0edfd4659921efd66fff) | The SLO gate, the centre of this area: checks a candidate's SLIs, test traffic and pods |
| Sailesh | [2882fec](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/2882fecde675a0b910234d08a47d445fd7b8e27d) | Runs a whole blue/green release: candidate, traffic, gate, switch, second check and rollback |
| Sailesh | [6ea15c3](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/6ea15c3a02261aae2c68ca4175d3e929f833f507) | Starts that release when a release branch is merged into `main` |
| Sailesh | [91819b0](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/91819b0e98acd6058279b7a719bff92e9ca4d151) | Release-branch workflow: lint and tests, image build and scan, staging deploy |
| Sailesh | [d19bdcf](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/d19bdcfe362e3e29e78e5c0fa909c2d42a517ef6) | Test-only fault injection, used to show that bad releases are stopped |
| Adit | [b5f5d0a](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/b5f5d0ad0c403873c52d43b1b9bbafe247322874) | Server-side SLI check. [Describe your effort] |
| Adit | [29e25da](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/29e25da55f7df7e2baf2d082fce8c4c1c3ff32ab) | Pod recovery check that gates staging. [Describe your effort] |
