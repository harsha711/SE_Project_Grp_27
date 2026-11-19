# HOWL2GO: Project Status Report

**Team:** Harsha Vardhan Puvvadi (hpuvvad), Sailesh Sridhar (ssridh29), Adit Shah (ashah45)
**Repository:** https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO
**Date:** 18 November 2026. Latest release: `v0.5.1`.

## 1. Status against the pipeline figure

The figure from our proposal ("Initial CI/CD Pipeline Design") has five rows. We go through them in order.

**In short:** the CI row and the Infrastructure row are complete. v0.4.0 made production safer (database backups, a database user with only the access it needs, a lock so only one change happens at a time, and firewall fixes). The release pipeline now runs by itself: for v0.5.0 and v0.5.1, pushing the release branch tested, built, security-scanned and deployed it to staging, then checked it with a quick automated test (#192). Merging it into `main` released it to production with no manual steps (#127, #225). Production releases use blue/green: the new version runs next to the old one and only gets users once it passes our service level objectives (SLOs, our targets for errors and speed). In our evaluation runs on VCL, bad versions were stopped, or rolled back once live, without anyone stepping in (#209). The alert rules shipped in v0.5.0. In the Staging row, the quick automated checks run in every release, and the baseline traffic profiles, a server-side SLO check and better error handling when the Groq provider is down are merged (#73, #170, #189). Load, failure-recovery and capacity tests were run by hand on a separate VCL staging setup. The code behind them, the scorecard and the performance gate are in review, and that gate doesn't block releases yet.

### CI Stack: feature branches to `dev`

As shown in the top row of our pipeline figure, a change starts on a feature branch, goes through a reviewed pull request into `dev`, and must pass lint and unit tests before it merges.

| Box in the figure                                      | Status | Evidence |
| ------------------------------------------------------ | ------ | -------- |
| Feature branch from `dev`, PR to `dev` with review     | Done   | 55 feature pull requests merged into `dev`. Nobody can merge into `dev` or `main` without one approval |
| Lint + unit tests, frontend and backend (ESLint, Jest) | Done   | Code style checks and unit tests for both the backend and the frontend run on every pull request, on our own build machine (#16) |
| Checks pass? / PR blocked                              | Done   | A pull request can't merge unless `backend-test`, `frontend-test` and `semgrep` pass |
| Merge to `dev`, protected branch                       | Done   | Nobody pushes to `dev` or `main` directly |
| Release branch cut from `dev`                          | Done   | Six releases: `v0.1.0` to `v0.5.1`. From the next one, a **Cut release** button on GitHub creates the release branch and its pull request (#251) |

Beyond the figure, CI also scans the code for security problems and leaked secrets (#19), checks dependencies for known vulnerabilities (#18), and every tool, dependency and image is pinned to an exact version, so a build always uses the same versions (#145).

### Staging / UAT Stack

As shown in the second row, a release candidate should be built, deployed to staging, tested, and blocked if it fails.

| Box in the figure                             | Status | Notes |
| --------------------------------------------- | ------ | ----- |
| Build + scan images, release candidate        | Done   | When a release branch is pushed, the lint and tests run first; a failing test stops the release before anything is built. Then the backend and frontend are packaged into container images, labelled with their commit, and scanned with Trivy. They're only stored in our image registry (GHCR) if the scan finds no critical vulnerability that has a fix (#104, #192). For v0.5.0 the scan found no critical problems ([run](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/44425702893)). A part whose code didn't change reuses the image already built, so what's tested in staging is exactly what gets released |
| Deploy to staging, Ansible + K8s              | Done   | The release-branch workflow puts the scanned images on the staging copy of the app (#192). It did this by itself for v0.5.0 and v0.5.1 ([v0.5.0](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/44425702893), [v0.5.1](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/44437133027)). One Ansible command can also deploy a commit to staging (#51, #42) |
| Smoke + integration                           | Done   | After each staging deploy, quick k6 checks log in and use the app on staging (#40), and a failure stops the release. They passed for v0.5.0 and v0.5.1, and failed as they should when we gave them a wrong password. The Ansible playbook also checks that the site, the backend and the menu data are up |
| Automated load testing                        | In review, run by hand | Traffic profiles for normal, heavy, sudden and long-running load are merged (#73); the tool that runs and reports them is in review (#149 to #153). Six five-minute runs on VCL staging sent 18,013 requests with no failures (#232). A full-length long-running test hasn't been done |
| k6 performance regression vs. stored baseline | In review, run by hand | Compares a new version's speed with a saved earlier run, and refuses results that are missing or don't match (#193, #195). Comparing the same version twice gave the same result (#232), so the measurement is repeatable |
| Capacity benchmarking                         | In review, run by hand | Tested with one and two backend copies, and with automatic scaling (#232). Both handled 40 requests a second and failed at 80, so the limit lies somewhere in between |
| Automated chaos testing                       | In review, run by hand | The plan for recovering from a crashed pod is merged (#100). Eight failures were caused on purpose in staging (crashed pods and processes, CPU and memory pressure, network delay, a paused database, the Groq provider going down): the app recovered in time in five and missed the target in three (#97, #155 to #169, results in #158). A server-side SLO check (#170) and better error handling when Groq is down (#189) are merged |
| Staging checks pass? / Release blocked        | Done for tests, scans and smoke checks; performance gate in review | A failed test, scan or smoke check stops the release (#192). The performance and recovery gate (#193, #195, #197, #201, #204, #205) passed a run by hand, but isn't connected to the release workflows yet. Next, a staging SLO check and a backend pod-recovery check become steps in the release-branch workflow (#255, #61) |
| PR release to `main`, review required         | Done   | The release pull request is the only one that targets `main`, and it needs an approval |

### Production Stack

As shown in the third row, a new version goes to the inactive slot, is measured against the SLOs, and only then receives users.

Production keeps two copies of each part of the app, called blue and green. One serves users (the live slot) while the other is idle. A new version goes to the idle one first, so it can be tested without affecting anyone.

| Box in the figure                                | Status | Notes |
| ------------------------------------------------ | ------ | ----- |
| Build from `main`, tag the release               | Done   | Production doesn't build the app again. It reuses the exact images the release branch built and staging tested (#104, #192, #127), as it did for v0.5.0 and v0.5.1. Each release is then published on GitHub by itself (#247) |
| Deploy to the inactive slot                      | Done   | The new version goes to the idle slot, with as many copies running as the live one, so it's tested at the size it will run at (#7) |
| Synthetic traffic                                | Done   | Automated test traffic from inside the cluster uses the new version, first while it's still idle and again after users are moved to it (#71) |
| SLO gate pass? / Reject, live slot keeps serving | Done   | The new version must handle at least 100 requests with at most 1% errors, answer 95% of them within 300 ms (1 s for login and sign-up, which are slow on purpose for security, #116), and stay healthy throughout (#99). To test this, we made deliberately broken versions with a test-only switch (#95). On VCL it turned away versions with 20% errors, 10-second hangs, too little CPU, half a second of extra delay and a missing image, and users stayed on the working version every time (#209) |
| Switch traffic to the new slot                   | Done   | Users are moved to the new version in one step. A test that called the app every 0.2 seconds during a switch didn't see a single error (#209) |
| Still healthy? / Auto-rollback                   | Done   | After the switch, the new version is checked again with users on it, and moved back automatically if it fails (#127). On VCL we gave a version a fault that only started after the switch: it passed the first check, then was rolled back automatically about 110 seconds after users moved to it (#209) |
| Release complete, previous slot kept warm        | Done   | The old version keeps running after a switch, so users can be moved back in seconds. Only one release or setup run can change production at a time (#133) |
| Start on merge to `main`                         | Done   | Merging a release into `main` starts the production release by itself, from a build machine on the cluster (#127, #225). v0.5.0 and v0.5.1 went out this way with no manual steps: the new backend passed its checks while idle (about 1,500 requests, no errors, 95% answered within 48 ms), took over from the live slot, passed again with users on it, and the old version was kept as a backup. The frontend hadn't changed, so it was left alone ([v0.5.0](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/44428494366), [v0.5.1](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/44438843467)). Each release now shows under the repository's Deployments page (#247). In our evaluation, all four healthy releases went through and none was turned away by mistake (#209) |

Beyond the figure: releases only move forward; going back uses the kept backup or a fix. When both parts change, the backend goes first, since the frontend depends on it. Each release saves its result and measurements. The test account used by the checks leaves shopping carts and logins behind, so every release now starts a delayed cleanup that removes them (#206, #252). After v0.5.1 it deleted 20 test carts and their 20 logins.

### Observability Stack

As shown in the fourth row, every part of the system is measured, dashboards show how each release behaves, and problems raise alerts.

| Box in the figure                            | Status | Notes |
| -------------------------------------------- | ------ | ----- |
| Prometheus: app, Traefik and cluster metrics | Done   | Prometheus collects measurements from the app, the web router and the cluster, set up from files in the repository (#11). The backend reports its health, and its measurements are labelled with which slot and version they came from (#4), so each version can be judged on its own |
| Grafana dashboards as code                   | Done   | Two dashboards, kept as files in the repository: an overview of the service, and a view of each release moving between blue and green (#114), including login and sign-up speed (#180). The admin password can be set when the cluster is built (#179) |
| Alertmanager, alert rules as code            | Done   | Alerts for the SLOs, the backend and the database (#178), tested automatically in CI. On VCL we caused problems on purpose and six alerts went off (slow responses, errors, crashing, database down, backend not ready, monitoring unable to reach it), then cleared once things were fixed (#209). They aren't sent anywhere yet |
| Team channel, Discord                        | Not done, deferred | We've put this off. Alerts already show in Grafana and Alertmanager, and each release reports its result on GitHub. Sending them to Discord needs a team channel and a webhook, so it comes after the release pipeline, if time permits |
| Resilience scorecard                         | In review | A report that rebuilds the speed, failure, recovery and capacity results from the saved test runs, and checks they haven't been altered (#231) |

### Infrastructure Workflow

As shown in the bottom row, the whole environment is built from blank VCL machines.

| Box in the figure                                        | Status  | Notes |
| -------------------------------------------------------- | ------- | ----- |
| Blank VCL VMs → Ansible provisions K3s, idempotent roles | Done    | One Ansible command turns blank VCL machines into a Kubernetes (K3s) cluster with a separate database machine (#51, #93, #94) |
| Staging + production namespaces, ingress, config         | Done    | Separate areas for staging and production, a web router in front, and their settings and secrets |
| Health + drift check                                     | Done    | Every part reports whether it's healthy, and running the same command again changes nothing (`changed=0`), which shows the setup stays as written. The measured runs are recorded in `deploy/ansible/README.md` |
| Monitoring and the deploy runner on each reservation     | Done    | The same command installs the monitoring and registers the build machine that deploys releases (#210, #225). Both were built from blank VCL machines, and that build machine ran the v0.5.0 and v0.5.1 releases |
| GitHub Secrets → K8s Secrets at deploy                   | Changed | See pivot 3 below |

Beyond the figure: each part of the app runs two copies on different machines, and the app stayed up when we took a machine away (#108). v0.4.0 added nightly database backups stored off the database machine (#134), a database user that can only touch the app's data (#136), the production lock (#133), firewall rules covering every machine (#131), and a rerun that puts existing parts back to the repository's settings (#132), each tested on VCL. v0.5.0 keeps the Groq key from showing up in the server's process list during a staging deploy (#224).

### What remains

1. For Depth 1: have each release look up its test menu item in the database instead of a repository setting (#249), and make the preview and staging copies reachable only from inside the cluster (#135).
2. For Depth 2: fix an edge case where a refused release can switch off the backup copy (#238).
3. For Depth 3: add a staging SLO check and a backend pod-recovery check (the chaos test) as gates in the release-branch workflow, run by the build machine that already deploys releases, with their results on a staging dashboard (#255, #61). The performance regression comparison will be reported on each release without blocking it, and capacity tests stay a manual run. The rest of the measurement work (#149 to #153, #158, #193, #197, #231, #232) goes in as small pull requests for these steps or is kept as evidence. The broader failure tools (#163, #164, #167, #168) may stay drafts.
4. Sending alerts to Discord, if time permits.
5. A release with whatever is merged by then, started with the Cut release button.

## 2. Contributions by each person

Commit counts are non-merge commits on `dev`.

### Harsha Vardhan Puvvadi: Depth 1, Kubernetes platform

37 pull requests merged, 184 commits on `dev`, and reviews on 37 of the team's pull requests.

- CI tests and lint on the self-hosted runner: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/16
- Semgrep static analysis: https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/c40077f18fd7d0ef1778b00c4a01414f08ae4519
- Staging manifests and local k3d: https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/341af751ab6e3f77bace559e235db8a80f0f3e77
- Ansible playbook for K3s on VCL: https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/201a25a9cb18a1d7dbc9414f3782a55e99f580ad
- Agents joining the K3s server: https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/adbaeeb672ec45716ab5c9d890b45d0d91013dcf
- Production against a database host: https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/12ca1225b8eea4742ac2d2ea7ecf2cce800212d1
- Replicas spread across nodes: https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/58e2f6f710e66db283bedff5c6c87476c35e2231
- Production safety fixes released in v0.4.0 (backups, database user, lock, firewall, convergence): PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/173 and release https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/199
- Monitoring stack and the deploy runner from the playbook: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/210 and https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/225
- Groq key kept out of process arguments, and no npm cache uploads from the runner: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/224 and https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/236
- Releases published automatically, and the Cut release workflow: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/247 and https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/251
- Releases v0.5.0 and v0.5.1: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/243 and https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/254

### Sailesh Sridhar: Depth 2, observability and SLO-gated releases

22 pull requests merged, 130 commits on `dev`, and reviews on 37 of the team's pull requests.

- Backend health endpoints and metrics: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/4
- Monitoring stack and SLOs: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/11
- Blue/green production slots and release scripts: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/7
- Synthetic traffic for release checks: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/71
- SLO gate for release candidates: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/99
- Test-only fault injection: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/95
- Versioned release images: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/104
- Grafana dashboards as code: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/114
- Alert rules: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/178
- Release to production on merge to `main` (SLO gate, switch, automatic rollback, production lock): PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/127 and commit https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/2882fecde675a0b910234d08a47d445fd7b8e27d
- Release-branch workflow (lint and test gates, image scan, staging deploy, smoke check): PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/192
- Release evaluation on VCL, eleven runs with their result files: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/209
- Cleanup of the release test account after every release: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/206 and https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/252
- The first automatic releases, v0.5.0 and v0.5.1: production runs https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/44428494366 and https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/44438843467

### Adit Shah: Depth 3, resilience and performance validation

8 pull requests merged and 24 open, 45 commits on `dev`, and reviews on 7 of the team's pull requests.

- CI for release branches and isolated Groq tests: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/33
- k6 smoke checks, which every release runs on staging: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/40
- Pod-recovery plan, backend CI install and Jest kept out of the backend's runtime dependencies: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/100, https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/111 and https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/188
- Baseline traffic profiles: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/73
- Server SLO check for staging experiments: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/170 and commit https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/b5f5d0ad0c403873c52d43b1b9bbafe247322874
- Retryable errors during provider outages: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/189
- In review, with results measured by hand on VCL staging: the baseline runner https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/149 to https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/153, failure experiments https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/97 and #155 to #169 with results in https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/158, the capacity study https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/232, the scorecard https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/231, the performance and recovery gate https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/193, #195, #197, #201, #204 and #205, and the staging experiment mode https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/190 (approved)

## 3. Modifications and pivots from the proposal

1. **Releases deploy from a second build machine on the cluster.** The proposal has our CI build machine deploy, but it can't reach the VCL machines. So the setup command registers a second one on the cluster itself, which only accepts the two release workflows from their own branches (#225). Until it existed, a person ran the release scripts on the server; since v0.5.0 the workflows run them.
2. **Staging can be deployed two ways.** The release-branch workflow deploys the scanned images (#192), and the Ansible command can still deploy staging from images it builds itself, so whichever ran last decides what staging runs. Releases use the workflow.
3. **Production secrets are created on the cluster, not copied from GitHub.** The setup command generates the app's passwords and keys on the machines and stores them in the cluster without them ever appearing in logs. GitHub stores only what a workflow needs from outside the cluster: the registry login, the Groq key and the staging test account.
4. **CI tests use a temporary database.** The hosted database wasn't reliable from the campus network, and the tests delete all data, so each CI run starts its own throwaway `mongo:4.4.30` database (#46).
5. **Images come from a private registry, one per commit.** Building images on each machine let a restart run different code under the same name. Release images are now stored in GHCR, each labelled with its exact commit (#104, #101, #102).
6. **SLOs are measured over 5 minutes, not hours.** A release is tested with about 5.5 minutes of traffic, so the checks look at 5-minute windows with at least 100 requests. Login and sign-up have their own speed limit, because password hashing makes them slower on purpose (#116).
7. **Release branches are named `release/vX.Y.Z`** and not `release-x.y.z`.
8. **Added to the scope:** security scanning of the code, dependency checks, exact version pinning and automatic dependency update pull requests (Dependabot).
9. **Not attempted:** weighted canary releases (a stretch goal; we use blue/green instead, which tests the new version on its own copy and then moves all users at once), comparing the new version against the live one (the gate checks fixed SLO limits with a minimum of 100 requests instead), burn-rate alerts, and separate measurements for the Groq and database dependencies.
10. **We evaluated the releases by hand on VCL.** The eleven evaluation runs came before the release build machine existed (pivot 1), so we ran the same release script on the server ourselves, with production using the staging database. The results and their raw files are in `docs/evidence/depth2/` (#209). The two releases since then, v0.5.0 and v0.5.1, went through the workflows.
11. **Performance tests use their own staging setup, run from inside it.** Failure tests run against a separate staging database with test users, so production isn't touched (#190). The first design reached the test machine over SSH from CI, which isn't possible on VCL, so the tests now run from the test machine itself (#204, #205). The traffic generator shares that machine's 4 CPUs, so the capacity results describe that setup, not a production limit.
