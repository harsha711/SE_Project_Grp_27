# HOWL2GO: Project Status Report

**Team:** Harsha Vardhan Puvvadi (hpuvvad), Sailesh Sridhar (ssridh29), Adit Shah (ashah45)
**Repository:** https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO
**Date:** 18 November 2026. Latest release: `v0.4.0`.

## 1. Status against the pipeline figure

The figure from our proposal ("Initial CI/CD Pipeline Design") has five rows. We go through them in order.

**In short:** the CI row and the Infrastructure row are complete, and v0.4.0 added the production safety fixes (database backups, a least-privilege database user, a production lock and firewall fixes). Every step of the Production row exists as a tested script, but a person runs the steps; the workflow that runs them on a merge to `main` (#127) and the runner it needs (#225) are in review. The Observability row is complete except for the Discord notification; the alert rules are merged into `dev`. The release-branch workflow that builds, scans and deploys to staging is in review (#192). The Depth 3 boxes of the Staging row (load, performance regression, chaos, capacity, scorecard) are in open pull requests and not merged yet.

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
| Build + scan images, release candidate        | In review                        | `scripts/release/build-images.sh` builds both images for one commit and pushes them to GHCR, tagged with the commit SHA (#104). The release-branch workflow adds a Trivy scan of the images (#192); until it merges, only the source is scanned (Semgrep) |
| Deploy to staging, Ansible + K8s              | Done by hand, workflow in review | One Ansible command deploys the commit to the `staging` namespace (#51, #42). The release-branch workflow deploys the scanned GHCR images from the deploy runner (#192); the `staging` Environment it uses exists                                         |
| Smoke + integration                           | Done, run by hand                | The playbook checks the frontend through the ingress, backend readiness and the seeded menu. Reusable k6 smoke checks are merged (#40); #192 runs them after the staging deploy                                                                           |
| Automated load testing                        | In review                        | Baseline workloads, telemetry and reports (#73, #149 to #153)                                                                                                                                                                                             |
| k6 performance regression vs. stored baseline | In review                        | #193                                                                                                                                                                                                                                                      |
| Capacity benchmarking                         | Not done                         | Issue #59                                                                                                                                                                                                                                                 |
| Automated chaos testing                       | In review                        | The pod-recovery plan is merged (#100); experiments, container faults, frontend recovery and a game day are in review (#97, #155 to #164). One manual recovery demonstration on VCL is merged (#77)                                                       |
| Staging checks pass? / Release blocked        | In review                        | A strict verdict from the staging evidence and a protected manual validation workflow (#195, #197, #205)                                                                                                                                                  |
| PR release to `main`, review required         | Done                             | The release pull request is the only one that targets `main`                                                                                                                                                                                              |

### Production Stack

As shown in the third row, a new version goes to the inactive slot, is measured against the SLOs, and only then receives users.

| Box in the figure                                | Status            | Notes                                                                                                                                                              |
| ------------------------------------------------ | ----------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Build from `main`, tag the release               | Done, run by hand | Same build script; the image tag is the commit SHA. A merge commit reuses the release branch's image when its files didn't change (#127)                           |
| Deploy to the inactive slot                      | Done              | `deploy-candidate.sh`; blue and green slots for each component (#7)                                                                                                |
| Synthetic traffic                                | Done              | `synthetic-traffic.sh` runs k6 as a Job inside the cluster (#71)                                                                                                   |
| SLO gate pass? / Reject, live slot keeps serving | Done              | `slo-gate.sh` (#99): at least 100 requests, error ratio at most 1 %, p95 limits per component. Test-only fault injection (#95) shows that it rejects a bad release |
| Switch traffic to the new slot                   | Done              | `switch-slot.sh`                                                                                                                                                   |
| Still healthy? / Auto-rollback                   | Partly done       | `rollback.sh` moves users back. The automatic check after the switch is part of the workflow in review                                                             |
| Release complete, previous slot kept warm        | Done              | The old slot keeps running after a switch. A lock keeps the playbook and the release scripts from changing production at once (#133)                               |
| Start on merge to `main`                         | In review         | The release workflow (#127)                                                                                                                                        |

### Observability Stack

| Box in the figure                            | Status        | Notes                                                                                                                                                        |
| -------------------------------------------- | ------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Prometheus: app, Traefik and cluster metrics | Done          | kube-prometheus-stack from values in the repository (#11); backend metrics with `component`, `slot` and `version` labels (#4); SLIs as recording rules       |
| Grafana dashboards as code                   | Done          | Service overview and blue/green release dashboards (#114), with the password routes' p95 (#180). The admin password can be fixed from the environment (#179) |
| Alertmanager, alert rules as code            | Done in `dev` | Alert rules for the SLOs, backend and MongoDB (#178), released with the next version. They aren't sent anywhere yet                                          |
| Team channel, Discord                        | Not done      | No notification route yet                                                                                                                                    |
| Resilience scorecard                         | Not done      | Issue #62                                                                                                                                                    |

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
2. Merge the Depth 3 work: baselines, performance regression, staging failure experiments, the staging gate and the scorecard (#53, #59 to #62). Capacity tests (#59) and the scorecard (#62) have no pull request yet.
3. The Discord route for the alerts.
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

About 16 merged pull requests.

- Backend metrics: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/4
- Blue and green slots: https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/50c230e1f054c6df2ddf173f1f5a7e8b9c1d3f27
- Blue/green release scripts: https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/63b9421cd77a1556cca296c6963dbdcd7169a521
- Monitoring stack: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/11
- The SLO gate: https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/6753e9ecb795a04e889f0edfd4659921efd66fff
- Test-only fault injection: https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/d19bdcfe362e3e29e78e5c0fa909c2d42a517ef6
- Grafana dashboards as code: https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/05c1cfb1ec27348d3820921ccb57d7582d027bf6
- Alert rules: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/178
- In review: release workflow https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/127, release-branch workflow with image scan and staging deploy https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/192

### Adit Shah: Depth 3, resilience and performance validation

27 commits merged through 5 pull requests, and 26 pull requests open.

- CI for release branches and isolated Groq tests, merged: PR https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/33
    - https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/17c55db41e62525c36b6423721375e6f6f78b856
    - https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/9aabcfed1cf03b8ac4eb99a2b33f69e907dae411
    - https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/commit/01e4052c48a8ae900557eff0b7a613bca6cc4905
- Merged: k6 smoke checks https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/40, pod-recovery plan https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/100, backend CI install https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/111
- Open: baselines https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/73, resilience experiments https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/97, performance regression https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/193, staging gate https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/195 and https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/197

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
10. **Not attempted:** weighted canary delivery (a stretch goal), burn-rate alerts, and dependency metrics for Groq and MongoDB. Image scanning, shown in the figure, is in review (#192).
