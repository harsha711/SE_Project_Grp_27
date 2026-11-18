# HOWL2GO: Project Status Report

**Team:** Harsha Vardhan Puvvadi (hpuvvad), Sailesh Sridhar (ssridh29), Adit Shah (ashah45)
**Repository:** https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO
**Date:** 18 November 2026. Latest release: `v0.4.0`.

## 1. Status against the pipeline figure

The figure from our proposal ("Initial CI/CD Pipeline Design") has five rows. We go through them in order.

**In short:** the CI row and the Infrastructure row are complete, and v0.4.0 added the production safety fixes (database backups, a least-privilege database user, a production lock and firewall fixes). Every step of the Production row works as a tested script, and in our VCL runs bad releases were stopped or rolled back on their own (#209). The workflow that runs those steps when a release reaches `main` (#127) is approved, and the runner it needs (#225) is in review. The Observability row is done apart from Discord, (which we've deffered); the alert rules are in `dev`. The release-branch workflow, which checks, builds, scans and deploys a release to staging and then smoke-tests it, is approved (#192). For resilience and performance validation, the baseline profile foundation is now merged (#73). Repeated load measurements, selected recovery checks and one/two-replica capacity/HPA experiments have completed on dedicated VCL staging, with original results in #232. The remaining implementation and scorecard increments are under review; the performance/recovery gate has been validated manually but is not yet enforced by GitHub release automation.

### CI Stack: feature branches to `dev`

As shown in the top row of our pipeline figure, a change starts on a feature branch, goes through a reviewed pull request into `dev`, and must pass lint and unit tests before it merges.

| Box in the figure                                      | Status | Evidence                                                                                         |
| ------------------------------------------------------ | ------ | ------------------------------------------------------------------------------------------------ |
| Feature branch from `dev`, PR to `dev` with review     | Done   | 42 feature pull requests merged into `dev`; `dev` and `main` are protected and need one approval |
| Lint + unit tests, frontend and backend (ESLint, Jest) | Done   | Workflows `backend-ci.yml` and `frontend-ci.yml` on a self-hosted runner (#16)                   |
| Checks pass? / PR blocked                              | Done   | Required checks: `backend-test`, `frontend-test`, `semgrep`                                      |
| Merge to `dev`, protected branch                       | Done   | Nobody pushes to `dev` or `main` directly                                                        |
| Release branch cut from `dev`                          | Done   | Four releases: `v0.1.0` to `v0.4.0`                                                              |

Beyond the figure, CI also runs Semgrep static analysis and secret scanning (#19) and a dependency audit (#18), and every tool, action and image is pinned to an exact version (#145).

### Staging / UAT Stack

As shown in the second row, a release candidate should be built, deployed to staging, tested, and blocked if it fails.

| Box in the figure                             | Status                           | Notes                                                                                                                                                                                                                                                     |
| --------------------------------------------- | -------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Build + scan images, release candidate        | In review (approved)             | `scripts/release/build-images.sh` builds both images for a commit and pushes them to GHCR, tagged with the commit SHA (#104). In the release-branch workflow (#192), lint and tests run first, and the images are only pushed if Trivy finds no critical vulnerability that has a fix. On our CI runner this all ran, and a failing test stopped a release before anything was built. If a commit doesn't change the app, it reuses the image that was already built, so what's tested in staging is what gets released. Pushing to GHCR still needs package access (#123) |
| Deploy to staging, Ansible + K8s              | Done by hand, workflow in review (approved) | One Ansible command deploys the commit to the `staging` namespace (#51, #42). The release-branch workflow deploys the scanned images from the registry instead (#192). We ran its steps on VCL against a password-protected registry, and staging came up on those images. The `staging` Environment it uses is set up |
| Smoke + integration                           | Done, run by hand; workflow in review (approved) | The playbook checks the frontend through the ingress, backend readiness and the seeded menu. The release-branch workflow runs the k6 smoke checks (#40) on staging after each deploy, and a failed check stops the release. On VCL the check passed, and it failed as expected when we gave it a wrong password |
| Automated load testing | Foundation merged; runner/reporting in review; measured on VCL | Load, stress, spike and soak profiles are defined (#73). Telemetry/reporting and the repeatable runner are in #149–#153. Six healthy five-minute reference/candidate runs completed with **18,013 requests, zero failures and zero dropped iterations**; exact workload, dataset, images and per-pod resources are retained in #232. A full-duration soak is not claimed |
| k6 performance regression vs. stored baseline | Implemented and manually validated; in review | Compatible-candidate comparison and strict evidence validation (#193, #195). The repeated same-candidate comparison passed (#232); this establishes repeatability, not an improvement between releases. Missing or incompatible evidence is refused |
| Capacity benchmarking | Measured; implementation in review | Repeatable fixed-replica and CPU-HPA study (#232), with raw results in #232. One and two replicas both qualified at 40 offered requests/second and failed at 80 because of latency/dropped work. This is a finite tested bound, not an exact maximum. HPA scaled up/down; its changing-replica load is recorded separately from a qualified static baseline |
| Automated chaos testing | Implemented and measured manually; in review | Eight controlled staging scenarios cover backend/frontend pod loss, process termination, CPU/memory pressure, network delay, MongoDB pause and provider outage (#97, #155–#169; historical evidence #158). Five historical hypotheses passed and three missed targets; recovery and cleanup are recorded without changing failed verdicts. Later selected pod/provider checks and independent server SLO supplements passed (#170, #232) |
| Staging checks pass? / Release blocked | Manual performance/recovery gate validated; GitHub activation pending | Strict comparison, candidate/image-bound verdict and retained artifacts (#193, #195, #197, #201). The replacement transport uses an unprivileged in-VM client and fixed trusted controller (#204, #205); a wrong-image request was refused before load (#232). Owner setup for the dedicated runner/protected environment and release-caller integration remain pending (#61). The separate release-branch workflow (#192) blocks failed tests, scans and smoke checks |
| PR release to `main`, review required         | Done                             | The release pull request is the only one that targets `main`                                                                                                                                                                                              |

### Production Stack

As shown in the third row, a new version goes to the inactive slot, is measured against the SLOs, and only then receives users.

| Box in the figure                                | Status            | Notes                                                                                                                                                              |
| ------------------------------------------------ | ----------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Build from `main`, tag the release               | Done, run by hand | Same build script, and the image tag is the commit SHA (#104). When a release branch is merged, the merge reuses the images built for the branch instead of building new ones (#192, #127), so production runs exactly what staging tested |
| Deploy to the inactive slot                      | Done              | `deploy-candidate.sh`, with blue and green slots for each component (#7). The new version gets as many pods as the live one, so it's tested at the size it will run at |
| Synthetic traffic                                | Done              | `synthetic-traffic.sh` sends test traffic from a k6 Job inside the cluster, first to the new slot and again after users are switched to it (#71) |
| SLO gate pass? / Reject, live slot keeps serving | Done              | `slo-gate.sh` (#99) needs at least 100 requests, at most 1 % errors, a p95 under 300 ms (1 s for the password routes, #116), and healthy pods throughout. To test it we made bad versions on purpose with a test-only fault switch (#95). On VCL it rejected versions with 20 % errors, 10 s hangs, too little CPU, an extra 500 ms of latency and a missing image, and users stayed on the working version every time (#209) |
| Switch traffic to the new slot                   | Done              | `switch-slot.sh`. A pod that kept calling the app every 0.2 s during a switch didn't see a single error (#209) |
| Still healthy? / Auto-rollback                   | Done, run by hand; workflow in review (approved) | After the switch, `release.sh` (#127) checks the new version again with live traffic and rolls back on its own if it fails. On VCL we gave a version a fault that only started after the switch: it passed the first check, then was rolled back automatically about 110 s after users moved to it (#209) |
| Release complete, previous slot kept warm        | Done              | The old version keeps running after a switch, so `rollback.sh` can move users back in seconds. A release holds the production lock (#133) from start to end |
| Start on merge to `main`                         | In review (approved) | `production.yml` (#127) releases whatever changed, backend first. It can't run until the deploy runner (#225) and the settings in #123 are in place, so for now we run the same command by hand. On VCL all four healthy releases went through, and none was rejected by mistake (#209) |

Beyond the figure: a release only moves forward, so `release.sh` refuses a version older than the live one, and going back is done with `rollback.sh` or a revert. When both parts change, the backend is released first and the frontend only after it, since the frontend relies on the live backend. Each release writes its result and the gate's measurements to a file and to the workflow's summary. The test account the release checks use leaves carts and sessions behind; a delayed cleanup job removes them (#206), and having every release start it is the last step left (#185).

### Observability Stack

| Box in the figure                            | Status        | Notes                                                                                                                                                        |
| -------------------------------------------- | ------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Prometheus: app, Traefik and cluster metrics | Done          | kube-prometheus-stack from values in the repository (#11). The backend has health endpoints and metrics labelled with its component, slot and version (#4), and the SLIs the gate reads are recording rules over 5 minute windows |
| Grafana dashboards as code                   | Done          | A service overview and a blue/green release dashboard (#114), including the password routes' p95 (#180). The admin password can come from the environment (#179); on VCL it worked, and a wrong password was refused |
| Alertmanager, alert rules as code            | Done in `dev` | Alert rules for the SLOs, the backend and MongoDB (#178), checked with promtool in CI. On VCL we caused faults on purpose and six alerts fired (latency, errors, crash loop, MongoDB down, backend not ready, scrape down), then cleared once things were fixed (#209). They aren't sent anywhere yet |
| Team channel, Discord                        | Not done, deferred | We've put this off. Alerts already show in Alertmanager and Grafana, and each release reports its result in the workflow run. Sending them to Discord needs a team channel and a webhook secret (and is an extension/extra), so it comes after the release pipeline is finished (if time permits) |
| Resilience scorecard | Implemented; in review | Offline report generator (#231) reproduces latency percentiles, throughput, failures, dropped work, recovery verdicts, capacity and scaling observations from retained archives. Current evidence #232 and historical #158 stay separate; historical target misses remain failed. Hash verification and regeneration commands are documented |

### Infrastructure Workflow

As shown in the bottom row, the whole environment is built from blank VCL machines.

| Box in the figure                                        | Status    | Notes                                                                                                                                                                    |
| -------------------------------------------------------- | --------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Blank VCL VMs → Ansible provisions K3s, idempotent roles | Done      | `ansible-playbook … deploy/ansible/site.yml` builds a K3s server, agents and a database host (#51, #93, #94)                                                             |
| Staging + production namespaces, ingress, config         | Done      | Both namespaces, Traefik ingress, ConfigMaps and Secrets                                                                                                                 |
| Health + drift check                                     | Done      | Probes on every component; a repeat run of the playbook reports `changed=0`, and the measured runs are recorded in `deploy/ansible/README.md`                            |
| Monitoring and the deploy runner on each reservation     | In review | The playbook installs the monitoring stack with every Prometheus target up (#210, tested on VCL from blank) and registers the `deploy` runner (#225, not yet run on VCL) |
| GitHub Secrets → K8s Secrets at deploy                   | Changed   | See pivot 3 below                                                                                                                                                        |

Beyond the figure: each component and the ingress controller run two replicas on different nodes, and the application stayed up in a measured node-loss test (#108). v0.4.0 added nightly database backups copied off the database host (#134), a least-privilege database user (#136), the production lock (#133), firewall rules built from the whole inventory (#131) and existing slots brought back to the repository's settings on a rerun (#132), each tested on VCL.

### What remains

1. Merge the release workflow (#127) and the release-branch workflow (#192), the monitoring and runner playbook changes (#210, #225), and run them on one reservation. The repository secrets for the registry and the Groq key, and the menu item for the release test traffic, are set once that reservation exists (#123).
2. Review and integrate the completed resilience/performance increments. The baseline foundation (#73) has merged; continue #149 → #150 → #151 → #152 → #153 in dependency order. Prioritize the measured-results, scorecard and capacity PRs (#158, #197, #231, #232), and the selected pod/provider gate dependencies listed in #61. Code and live measurements exist; these are no longer unstarted tasks. Keep dependent PRs draft until prerequisites merge and current CI passes.
   - The remaining end-to-end performance/recovery release gate (#193, #195, #197, #201, #204, #205, with its selected experiment dependencies) needs review plus repository-owner runner/environment setup and coordination with the release owner before it can block promotion. A successful manual run does not establish automated release enforcement.
   - Broader reusable container/network fault executors (#163, #164, #167, #168) may remain draft if there is insufficient time to review them safely. Their already measured results remain in the historical evidence. They are not prerequisites for the selected pod/provider gate. Full-duration soak execution and a separate load-generator host are follow-up validation, not completed claims.
3. For Depth 2: have `release.sh` start the test-data cleanup (#185).
4. Keep preview and staging reachable only from inside the cluster (#135), and keep the Groq key out of process arguments (#223, #224).
5. Release v0.5.0 with all of the above.

## 2. Contributions by each person

Commit counts are non-merge commits on `dev`.

### Harsha Vardhan Puvvadi: Depth 1, Kubernetes platform

About 21 merged pull requests.

- CI tests and lint on the self-hosted runner: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/16
- Semgrep static analysis: https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/c40077f18fd7d0ef1778b00c4a01414f08ae4519
- Staging manifests and local k3d: https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/341af751ab6e3f77bace559e235db8a80f0f3e77
- Ansible playbook for K3s on VCL: https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/201a25a9cb18a1d7dbc9414f3782a55e99f580ad
- Agents joining the K3s server: https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/adbaeeb672ec45716ab5c9d890b45d0d91013dcf
- Production against a database host: https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/12ca1225b8eea4742ac2d2ea7ecf2cce800212d1
- Replicas spread across nodes: https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/58e2f6f710e66db283bedff5c6c87476c35e2231
- Production safety fixes released in v0.4.0 (backups, database user, lock, firewall, convergence): PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/173 and release https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/199
- In review: monitoring from the playbook https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/210, the deploy runner https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/225

### Sailesh Sridhar: Depth 2, observability and SLO-gated releases

16 pull requests merged and 4 more approved, 94 commits on `dev`, and reviews on 33 of the team's pull requests.

Main pieces, merged:
- Backend health endpoints and metrics: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/4
- Monitoring stack and SLOs: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/11
- Blue/green production slots and release scripts: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/7
- Synthetic traffic for release checks: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/71
- SLO gate for release candidates: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/99
- Test-only fault injection: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/95
- Versioned release images: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/104
- Grafana dashboards as code: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/114
- Alert rules: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/178

Approved, merging next:
- Release to production on merge to `main` (SLO gate, switch, automatic rollback, production lock): PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/127
- Release-branch workflow (lint and test gates, image scan, staging deploy, smoke check): PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/192
- Release evaluation on VCL, eleven runs with their result files: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/209
- Cleanup of the release test account after a release: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/206

### Adit Shah: resilience and performance validation

Implemented CI checks, repeatable performance tests and controlled staging failure
validation. Completed work is distinguished below from code awaiting review and
GitHub activation; the evidence was collected manually on dedicated VCL staging.

- **CI and smoke checks, merged:** extended backend/frontend CI to cover development and release branch conventions, isolated provider-dependent tests, and improved backend CI installation (#33, #111). Added configurable k6 smoke checks and safe dedicated test-account setup (#40). Added the pod-recovery experiment plan (#100) and baseline load/stress/spike/soak profile foundation (#73).
- **Repeatable load measurements:** implemented an 80% cart / 10% login / 10% profile workload, repeated-run orchestration, latency p50/p95/p99, achieved throughput, errors/dropped iterations, CPU/memory, replicas/restarts and environment/image/dataset metadata (#149–#153). The latest six healthy five-minute reference/candidate runs produced **18,013 measured requests with zero failures or dropped iterations** (#232). Local and different VCL cohorts remain separate; no full-duration soak run is claimed.
- **Failure and recovery experiments:** implemented bounded staging faults, abort limits, readiness checks and cleanup. Measured eight scenarios covering pod/process loss, CPU/memory pressure, network latency, database pause and provider unavailability (#155–#170, evidence #158). Five historical hypotheses passed; three missed targets and remain recorded as failures. Later selected backend-pod and provider checks passed with **6.357-second and 17.216-second recovery**, respectively (#232). Added a narrowly classified HTTP 503 response for temporary provider failures (#189, approved; review/merge pending).
- **Capacity and autoscaling:** implemented and ran a fixed one/two-replica load sweep plus CPU-based HPA experiment (#232, including retained results). Both replica counts qualified at 40 offered requests/second and failed at 80; the exact maximum remains unmeasured. HPA reached two ready replicas at 36.208 seconds and returned to one at 394.811 seconds from creation. Cleanup restored two backend replicas and removed the test HPA. The changing-replica HPA run is not labelled a qualified static baseline.
- **Regression checks and safe validation transport:** implemented compatible-baseline comparison, strict evidence verdicts and checksum-bound reports (#193, #195, #197, #201). Replaced the cross-VM SSH design with an unprivileged local client and a separately pinned trusted controller (#204, #205). The client completed a real staging validation; a wrong-image request was rejected before any load or job creation (#232). Actual GitHub runner/protected-environment setup and release-promotion enforcement remain pending (#61).
- **Reproducible evidence:** implemented the offline scorecard generator (#231) and retained sanitized original results with source, dataset, image and checksum provenance (#158, #197, #232). The report preserves historical failures and documents commands to verify hashes and regenerate summaries. Review comments were addressed in focused implementation increments rather than combining the whole feature into one large PR.

For the final submission, the priority is to review and merge the baseline runner,
selected recovery/comparison path, capacity study and reproducible evidence/scorecard.
The dependency order is recorded in #61. Broader optional fault executors can stay
draft if safe review cannot finish before submission. No pending PR, manual
measurement or historical target miss is represented as a merged feature or an
automated production acceptance result.

## 3. Modifications and pivots from the proposal

1. **The release steps are run by hand, not by a workflow yet.** The proposal has a merge to `main` start the production deployment. Our CI runner cannot reach the VCL machines (SSH and the Kubernetes API are closed to it), so it cannot deploy. The fix is a second runner on the K3s server itself, registered by the playbook with only the `deploy` label and a check that refuses every job except the two release workflows from their branches (#225). Until it and #127 merge, the same scripts are run by a person.
2. **The release branch does not deploy to staging by itself yet.** A release branch runs the CI checks, but for the same reason as pivot 1 the staging deployment is started with the Ansible command. The release-branch workflow (#192) deploys staging from the same deploy runner.
3. **Production secrets are generated on the cluster, not copied from GitHub Secrets.** The playbook creates the JWT and session secrets and the database password on the machines and writes them into a Kubernetes Secret through stdin. No secret value leaves the cluster or appears in logs. GitHub Secrets are used only where a workflow needs a value from outside the cluster: the staging smoke-test account exists, and the registry token and the Groq key are added with the final reservation.
4. **More machines than proposed.** The proposal has one blank VCL machine. We now provision a K3s server, an agent and a separate database host, so production MongoDB is outside the cluster and the application survives the loss of one node.
5. **CI tests use a throwaway MongoDB container.** The hosted database was not reliable from the campus network, and the tests delete all data, so CI starts a `mongo:4.4.30` container for each run (#46).
6. **Images come from a private registry with one tag per commit.** Building images on each node let a restart run different code under the same tag. Release images now go to GHCR, tagged with the full commit SHA (#104, #101, #102).
7. **SLO windows are 5 minutes, not hours.** A release is measured with about 5.5 minutes of synthetic traffic, so the gate uses 5 minute windows with a minimum of 100 requests. The password routes have their own latency limit, because password hashing makes them slower by design (#116).
8. **Release branches are named `release/vX.Y.Z`** and not `release-x.y.z`.
9. **Added to the scope:** Semgrep, the dependency audit, exact version pinning and Dependabot updates.
10. **Not attempted:** weighted canary delivery (a stretch goal; releases use blue/green instead, which tests the new version on its own slot and then moves all users at once), burn-rate alerts, and dependency metrics for Groq and MongoDB.
11. **We evaluated the releases by hand on VCL.** The plan was to measure releases going through the pipeline, but the workflows can't run until the deploy runner exists (pivot 1). So for the eleven evaluation runs we ran `release.sh` on the server ourselves, which is the same command `production.yml` runs, with production using the staging MongoDB. The results and their raw files are in `docs/evidence/depth2/` (#209).

12. **Performance validation uses an isolated staging reservation and an in-VM client.** Destructive experiments use a dedicated `howl2go-staging` database, normal test users and bounded cleanup, leaving the real application database and production untouched (#190). The original remote-SSH gate was replaced because the shared CI runner cannot open SSH to a VCL reservation; the replacement uses a dedicated runner/client on the experiment VM, a fixed no-argument launcher and a root-owned trusted controller (#204, #205). Manual local-client validation passed (#232), while owner registration, protected-environment setup and release-promotion integration remain pending. The load generator currently shares the 4-vCPU VM, so capacity results describe that measured setup rather than an independent production limit.
