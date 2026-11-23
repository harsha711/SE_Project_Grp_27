# Releasing to production

Production runs each component in two slots, blue and green (see `deploy/production/README.md`). A release puts the new version in the idle slot, tests it there with synthetic traffic and the SLO gate, moves users to it, checks it again while it's live and moves users back if that check fails. The scripts are in `scripts/release/`, and their README explains each one.

## From a feature to production

1.  Feature branches go into `dev` through pull requests, where CI runs lint, tests and Semgrep (see [CI.md](CI.md)).
2.  A release starts as a branch from `dev` named `release/vX.Y.Z`. Start it from the Actions tab with **Cut release** and the version: it checks that `backend-test`, `frontend-test` and `semgrep` passed on `dev`'s tip, cuts the branch there, and opens the release issue and a draft pull request into `main` that lists the included pull requests and the issues they close. Fill in what wasn't verified and check each `Closes` line before marking it ready. The branch and pull request are made with the `RELEASE_TOKEN` repository secret, a token with the `repo` and `workflow` scopes, because GitHub starts no workflows for ones made with a workflow's own token. Fixes found while testing go onto that branch.
3.  The release branch goes into `main` through a pull request. `main` only accepts it once CI's lint and test gates (`backend-test`, `frontend-test` and `semgrep`) pass on that pull request. CI runs them again on the push to `main`, but the release doesn't wait for that run.
4.  Merging into `main` starts `.github/workflows/production.yml`, which releases every component whose code changed (below).
5.  Once the release has gone live, the production run publishes it as `vX.Y.Z` with generated notes, and `main` goes back into `dev` through a pull request.

A hotfix branches from `main`, goes into `main` through a pull request, which releases it the same way, and then into `dev`.

Staging is the `staging` namespace on the same cluster, with its own frontend, backend and MongoDB. It's deployed by the Ansible playbook (`deploy/ansible/README.md`) from the commit it's run at, and it's where a release candidate is tested before it goes to `main`.

The preview a release goes through is something else: it's the idle slot in `production`, with production's configuration and database. It's meant for the release's test traffic only, but it isn't closed off yet: the ingress routes `preview.howl2go.test` to it, and the cluster's firewall forwards traffic to pods from any source, so a request from another machine on the network reaches it during a release. Such requests count toward the frontend's gate, whose numbers come from Traefik's preview Service, and they write to production's database. [#135](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/issues/135) tracks closing it. Staging shows the code works; the preview shows this deployment works in production before users are moved to it.

## What production.yml does

| Job | Runs on | Does |
| --- | --- | --- |
| `plan` | the cluster's runner (`deploy`) | Works out the version with `release-version.sh` and the components to release with `changed-components.sh` |
| `build` | the CI runner | Builds both images for the commit with `build-images.sh` and pushes them to GHCR. Skipped when nothing needs releasing |
| `release` | the cluster's runner (`deploy`) | Refreshes the image pull secret, then runs `release.sh` for the backend and then the frontend. It stops after a component that isn't released, and keeps `out/` (results, gate verdicts, logs of a rejected slot) as an artifact |
| `publish` | the CI runner | Publishes `vX.Y.Z` with generated notes once `release` passed, or when nothing needed releasing. Skipped for a commit that didn't come from a release branch, and when the release is already published |

When both components changed, the backend goes first and the frontend starts only once the backend has been released. The frontend calls the live backend, and a frontend change often relies on a backend change from the same release, so releasing it against the old backend could break it for users without its own checks noticing. If the backend is rejected or rolled back, the frontend isn't started, and both go out together in the next release after the fix. If the backend is released and the frontend isn't, users get the new backend with the old frontend, so a release must keep the backend working for the frontend before it.

The version is `X.Y.Z-<short sha>` when the commit came from a merged `release/vX.Y.Z` branch, and the short sha otherwise. Only one release runs at a time. A newer push waits for the running one instead of cancelling it. GitHub keeps one waiting run, so after several pushes only the newest waits, and it holds the changes of the ones before it. A run on `main` can be started again by hand from the Actions tab.

The deploy jobs need a self-hosted runner on the machine that runs K3s: the CI runner can't reach the cluster's API. A runner only connects out to GitHub, so nothing has to be opened on that machine. It runs releases with the cluster's kubeconfig, so it must never run pull-request code. Register it with `--no-default-labels --labels deploy`: without the default `self-hosted` label, the CI workflows' jobs can't land on it. That keeps CI off it, but it isn't a hard boundary: a workflow file pushed to any branch of this repository can ask for `runs-on: deploy` and would run with the cluster's kubeconfig. That's acceptable only because the repository is private and only collaborators can push to it, so anyone with push access can reach production through this runner. Until one is registered, leave `PRODUCTION_RELEASES` off (below) and run a release by hand on the cluster's machine with the same scripts:

    git checkout <commit>
    version="$(scripts/release/release-version.sh)"
    scripts/release/changed-components.sh production
    FOOD_ITEM_ID=<id> scripts/release/release.sh backend ghcr.io/<owner>/howl2go-backend:<full sha> "$version" production

The backend's test traffic needs a menu item to put in its cart. The workflow asks the live backend for one at the start of each release, since item ids change whenever production's database is loaded again. By hand, use the id of any item in production's database.

The workflow also needs:

| Setting | Kind | Used for |
| --- | --- | --- |
| `PRODUCTION_RELEASES` | repository variable | `on` lets a push to `main` release (see below). Anything else, or not set, skips the run |
| `production` | environment | The `release` job runs in it, so each release shows under the repository's Deployments. Allows only `main`, with no reviewers |
| `GHCR_PULL_USER`, `GHCR_PULL_TOKEN` | repository secrets | A login with `read:packages`, stored in the `ghcr-pull` Secret so the slots can pull the private images. Without them the workflow warns, and only images already on the node can run |

The gate reads Prometheus, so the monitoring stack (`monitoring/install.sh`) has to be installed on the cluster first.

### Turning releases on and off

`PRODUCTION_RELEASES` is a switch for the whole workflow. While it isn't `on`, a push to `main` shows the release run as skipped, and nothing is built or deployed.

-   Turn it on (Settings, Secrets and variables, Actions, Variables) once the cluster has a runner labelled `deploy` and the monitoring stack is installed. From then on every merge into `main` is released.
-   Turn it off when the cluster is gone, for example when the VCL reservation has expired and the runner with it. Otherwise a merge into `main` waits for a runner that no longer exists, holds the release queue, and fails after a day.
-   Releases by hand with the scripts work either way.

## Going back

| Situation | What to do |
| --- | --- |
| A release is misbehaving after it finished | `scripts/release/rollback.sh <component> production`. The previous slot is still running, so users move back in seconds |
| A release is still running | Nothing: its live check rolls back on its own. Cancelling the workflow, or reaching its time limit, rolls back if users were already switched, and otherwise retires the candidate, if that finishes in time: GitHub sends SIGINT, SIGTERM about 7.5 s later and SIGKILL about 2.5 s after that, which can't be caught. A slow cleanup can be cut off before it releases the production lock, which then expires on its own after `LOCK_SECONDS` (30 minutes by default). Check which slot users are on (`scripts/release/active-slot.sh <component> production`), and to release it sooner: `kubectl delete lease production-change -n production` |
| A release was rejected or rolled back | Users stay on the previous version, but `main` holds the change that failed, so the next release would carry it too. When the cause is clear and the fix small, fix it forward with a hotfix branch into `main`. When it isn't, revert the merge (`git revert -m 1 <merge commit>`) through a pull request and fix it on a normal branch afterwards. Either one is released through the same checks |
| A release stopped because production is locked | The message names the holder. If it's a playbook run (`ansible-playbook …`), for example one that took the lock between the backend and frontend releases, run the workflow again once it's done: components that are already live aren't released again. If it's an earlier release (`release <component> …`) whose rollback failed, that lock stays until someone removes it: check which slot users are on and fix it, then `kubectl delete lease production-change -n production` and release again |
| A change has to be undone for good | `git revert` it on a hotfix branch and release that. Versions only move forward: `release.sh` refuses a version older than the live one, and every release passes the same checks |

## Limits

-   A component takes about 15 minutes to release, twice that when a check runs again. Releasing both takes up to an hour.
-   Each release writes to production's database as one test account (`k6-release@example.com`): its sessions, which expire after 24 hours, and its carts, which expire after 7 days. The account itself stays for the next release. See the test traffic section of `scripts/release/README.md`.
-   The VCL reservations that host the cluster are temporary. When one expires, the playbook and `monitoring/install.sh` set everything up again on a new one, and the runner has to be registered there again.
