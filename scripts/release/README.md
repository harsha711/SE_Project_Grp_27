# Release scripts

Small scripts for blue/green releases. They're meant to be called by the release workflow, and can also be run by hand. Each one exits with 0 on success and non-zero on failure. Run them with Bash (Git Bash on Windows).

| Script                | Usage                                                     | What it does                                                                   |
| --------------------- | --------------------------------------------------------- | ------------------------------------------------------------------------------ |
| `build-images.sh`     | `build-images.sh <registry> [commit]`                     | Builds both images from a commit, scans them and pushes them, tagged with its full SHA |
| `pull-secret.sh`      | `pull-secret.sh <namespace> [registry]`                   | Stores the registry login the slots use to pull private images                 |
| `setup-production.sh` | `setup-production.sh <namespace> <tag>`                   | Creates the slots, Services and ingress if they don't exist yet, new slots on `<tag>` (not `dev`, `latest` or the manifests' `SET-BY-DEPLOY` placeholder), clearing any rollback or candidate record that names a new slot. Existing slots keep their image and version, and get the manifests' replicas, pull secret, tolerations and node spread; a slot scaled to 0 stays at 0 |
| `active-slot.sh`      | `active-slot.sh <component> <namespace>`                  | Prints the live slot                                                           |
| `deploy-candidate.sh` | `deploy-candidate.sh <component> <image> <version> <namespace>` | Updates the idle slot, waits until it's ready and points preview at it   |
| `switch-slot.sh`      | `switch-slot.sh <component> <namespace>`                  | Moves users to the candidate slot                                              |
| `rollback.sh`         | `rollback.sh <component> <namespace>`                     | Moves users back to the slot they were on before the last switch               |
| `synthetic-traffic.sh` | `synthetic-traffic.sh <component> <namespace> <live\|preview> [seconds] [rate]` | Sends test traffic from a k6 Job in the cluster and saves the results |
| `slo-gate.sh`         | `slo-gate.sh <component> <namespace> <live\|preview>`     | Checks that slot against the SLOs after test traffic, from Prometheus and the traffic's results |
| `release.sh`          | `release.sh <component> <image> <version> <namespace>`    | Runs a whole release: candidate, test traffic and gate, switch, live check, rollback if needed |
| `changed-components.sh` | `changed-components.sh <namespace> [commit]`            | Prints the components whose code differs from what's live                     |
| `release-version.sh`  | `release-version.sh [commit]`                             | Prints the version label for a commit: `X.Y.Z-<short sha>` or the short sha     |
| `cut-release.sh`      | `cut-release.sh <X.Y.Z>`                                  | Cuts `release/vX.Y.Z` from `dev` once its checks passed, and opens the release issue and draft PR (`DRY_RUN=1` prints them instead) |
| `cleanup-test-data.sh` | `cleanup-test-data.sh <namespace> [delay-seconds]`       | Starts a Job that deletes the test user's old carts and sessions after a delay |
| `lock.sh`             | `LOCK_HOLDER=<who> lock.sh <acquire\|release> <namespace>` | Holds the production lock across several steps, such as a whole release       |

`component` is `backend` or `frontend`.

## Staging SLI check

`release-branch.yml` runs `python3 scripts/release/staging_sli.py` after staging
smoke, on the existing `deploy` runner. The staging job is serialized across
release branches. The check sends five scheduled requests/second for five minutes
with an 80/10/10 cart/login/profile mix, at most eight VUs, two-second request
timeouts and a five-second graceful stop. It uses only the dedicated smoke
account and reads its cart; it does not clear collections or change deployment
configuration. Setup may create that account's cart through the normal API.

The command requires the workflow's `GITHUB_SHA`, `GITHUB_REF_NAME`,
`GITHUB_RUN_ID`, `GITHUB_RUN_ATTEMPT`, `TEST_EMAIL` and `TEST_PASSWORD`.
`K6_BIN` optionally selects the executable; otherwise `k6` is resolved on PATH.
It discovers the internal staging backend and Prometheus Services through
kubectl, checks every declared candidate replica is ready and the exact version, then checks
that the deployment did not change during measurement. Production, external
Services and arbitrary target overrides are unsupported.

Client failures/drops and core/auth p95 are evaluated separately from the merged
server recording-rule evaluator. Both reuse `monitoring/slo-thresholds.conf`.
The traffic window is exactly the five-minute policy window; scrape/evaluation freshness is checked separately.
Missing, stale or incomplete evidence fails. Zero dropped iterations is
intentional: dropped arrivals mean the scheduled workload was not delivered, so
the check cannot certify the candidate. Shared-host contention can cause this
without an application regression; investigate and rerun instead of relaxing
the check. Request/response bodies and account
credentials are excluded from the retained JSON under
`artifacts/release-checks/<run>.<attempt>/`; a preflight refusal produces no
passing report. Repeating an existing run directory is refused.

Signals/timeouts stop the owned k6 process group and leave an unsuccessful
report. Uploads run even after failure and cannot turn that failure into success.
This staging check does not change production release behavior or configure
repository branch protection. Recovery experiments are separate.

Run fixture checks with `python3 -m unittest discover -s scripts/release/tests
-p 'test_*.py' -v` and real k6 contracts with
`K6_BIN=/path/to/k6 node --test tests/k6/release-sli.integration.test.mjs`.

[Measured staging acceptance](../../docs/evidence/staging-checks/2026-11-19-sli.json)
records three five-minute manual runs: healthy (1,801 requests, zero failures or
drops), 400 ms injected latency (1,799 requests, two drops, rejected by client
and server core-p95 limits), and restored (1,800 requests, zero failures or
drops). The original template, two replicas and health probes were restored;
owned load and restore timers stopped. The source hashes and original failed
report hash are retained. These dedicated single-node, direct-Service results
are manual acceptance, not an actual release-branch Actions run or production
certification. Merging and activating the deploy runner remain operational steps.

[Five-minute job-step acceptance](../../docs/evidence/staging-checks/2026-11-19-five-minute-sli.json)
records a fresh deploy/smoke/SLI sequence: 1,500 healthy requests passed, and
1,500 requests with delayed error injection failed both client and server checks.
The original template and two ready replicas were restored. This is manual
validation on a dedicated VM, with local commit-tagged images, not an Actions run.

The shared `staging-release` concurrency group has one running and one pending
job. A third queued branch can replace the older pending job; that cancelled
branch needs a rerun before its staging result can be accepted. Preflight
failures print an allowlisted refusal code; raw runtime errors stay suppressed.
The retained report includes k6 exit status and the failing collection stage.

## Example release

Each release deploys images built for one commit and tagged with its full SHA, so the image always says exactly which code runs. `release.sh` runs every step for one component (see Full release below):

    docker login ghcr.io
    scripts/release/build-images.sh ghcr.io/<owner> <commit>
    FOOD_ITEM_ID=<id> scripts/release/release.sh backend ghcr.io/<owner>/howl2go-backend:<full sha> 0.3.0-<short sha> production

The same steps one at a time:

    scripts/release/deploy-candidate.sh backend ghcr.io/<owner>/howl2go-backend:<full sha> 0.3.0-<short sha> production
    FOOD_ITEM_ID=<id> scripts/release/synthetic-traffic.sh backend production preview
    scripts/release/slo-gate.sh backend production preview
    scripts/release/switch-slot.sh backend production

If the new version misbehaves after the switch:

    scripts/release/rollback.sh backend production

## How they behave

-   `deploy-candidate.sh` checks the version and image before changing anything. The version must be a valid label value. The image needs a tag of its own, such as the commit SHA from `build-images.sh`: `:dev`, `:latest` and untagged images are refused, because a node reuses an image it already has, so a shared tag can run other code than the version says and breaks rollback. It also refuses an image that is already live under another version, and a version that is already live with another image. If a candidate doesn't become ready, it fails and users stay on the live slot. The wait is 180 seconds by default, and `ROLLOUT_TIMEOUT` changes it
-   `deploy-candidate.sh` gives the candidate as many pods as the live slot, so it's tested at the size it will serve at
-   All of them are safe to re-run. `deploy-candidate.sh` does nothing if that image and version are already live, and `switch-slot.sh` and `rollback.sh` do nothing if the target slot is already live
-   `switch-slot.sh` and `rollback.sh` wait up to 30 seconds for the target slot to have a ready pod, and stop without moving users if it doesn't
-   The scripts record the candidate and previous slots as annotations on the stable Service
-   `deploy-candidate.sh` clears the previous slot, because that slot is about to be overwritten. Until the next switch, `rollback.sh` reports there's nothing to roll back to
-   `rollback.sh` clears the candidate, so `switch-slot.sh` can't move users back to the rejected version. Deploy again to retry

## One change at a time

Only one run may change production at a time. `setup-production.sh`, `deploy-candidate.sh`, `switch-slot.sh`, `rollback.sh` and the Ansible playbook all take the same lock first: a Lease named `production-change` in the namespace. Whoever arrives second fails straight away, names the holder and changes nothing. Without this, a playbook run that restarts the backend while a candidate is under the gate would be measured as the release. `slo-gate.sh` only reads, so it doesn't take the lock: a release holds it across the gate, and a held lock would otherwise fail the gate as if the candidate had failed. The gate also fails a measurement when a pod is newer than the traffic.

- **A script run on its own** holds the lock until it exits, also when it fails.
- **A whole release** should hold it from the first step to the last, so nothing slips in between the traffic and the gate. Set the same `LOCK_HOLDER` for every step, and make it name this run, not only the version: a second run with the same holder would get in too.

      export LOCK_HOLDER="release $version $(hostname):$$"
      scripts/release/lock.sh acquire production
      # deploy-candidate.sh, synthetic-traffic.sh, slo-gate.sh, switch-slot.sh ...
      scripts/release/lock.sh release production

  Release it on failure too, for example from a shell `trap` or a workflow step that always runs.
- **A run that crashed** without releasing keeps the lock for 30 minutes (`LOCK_SECONDS`), after which the next run takes it over. That includes a playbook run that was killed: each run has its own holder, so a rerun waits too. To release it sooner, once you're sure that run is gone:

      kubectl delete lease production-change -n production

- **An emergency rollback during a playbook run** doesn't have to wait for it. If the holder `rollback.sh` names starts with `ansible-playbook`, delete the Lease with the command above and run `rollback.sh`: the playbook never moves a Service's selector, so it can't undo the rollback. The playbook may then stop at its next lock step; run it again afterwards. Don't do this while a release step such as `deploy-candidate.sh` holds the lock, because it may be overwriting the slot the rollback would move users onto.
- **Nothing renews the lock while a step runs.** Each script and each `lock.sh acquire` under the same `LOCK_HOLDER` renews it for another 30 minutes, so a run is safe as long as no single step takes that long; a playbook run takes about 6 to 17 minutes in all. A process that is stopped for longer, for example a suspended laptop, can resume after another run has taken the lock over, and nothing stops it.
- **Releasing checks the version it read**, so a lock that expired and was taken over in the meantime stays with its new holder.

## Release images

`build-images.sh` builds the backend and frontend from the committed files of one commit (`git archive`), so local edits never end up in an image. Both images are tagged with the commit's full SHA, and labelled with it (`org.opencontainers.image.revision`) and with the repository (`org.opencontainers.image.source`, which GHCR uses to link the package to the repository). Log in to the registry first. A tag that is already in the registry isn't built or pushed again, so one SHA always means the same image. Run one build per commit at a time: two runs that start together can both push. Outside GitHub Actions, set `GITHUB_REPOSITORY=<owner>/<repo>` to add the source label. It prints the digest of each image it pushes, which is what `kubectl get pods -o jsonpath='{..imageID}'` shows for the pods running it.

A component whose files (`app/Howl2Go_<component>`) are the same as in a parent commit that already has an image isn't built again: that image gets the new commit's tag too, with `docker buildx imagetools create`, so both tags have the same digest. When a release branch is merged into `main`, production therefore runs the image that was tested in staging, which says the release branch's commit in its revision label. This needs the parent commits in the checkout (`fetch-depth: 2` in Actions); a checkout one commit deep always builds. The reused image isn't scanned again, and it's tagged only after the other image passed its scan.

Before pushing, it scans both images with Trivy (`aquasec/trivy:0.76.2`, pinned by digest in the script, run in Docker). A critical vulnerability that has a fixed version stops the build, and nothing is pushed, not even the image that passed. High ones that have a fix are listed in the output and in the job summary, but don't stop it, and vulnerabilities without a fix are left out, since there's nothing to update to. If Trivy can't run, for example when its database can't be downloaded, the build stops too. Trivy gets a saved copy of each image instead of access to Docker, and keeps its database in the `trivy-cache` Docker volume. A tag that is already in the registry isn't scanned again. Run `bash scripts/release/tests/build-images.test.sh` to test the script with a fake `docker`. The digest doesn't follow new Trivy releases, so updating Trivy is done by hand: run `docker buildx imagetools inspect aquasec/trivy:<version>`, put the version and the index digest it prints into `trivy_image` in `build-images.sh`, and update the same reference in `build-images.test.sh`.

GHCR packages for this repository are private, so the slots pull them with a login stored in the `ghcr-pull` Secret, which every slot refers to. Create or update it with a token that can read the packages (`read:packages`):

    REGISTRY_USER=<user> REGISTRY_TOKEN=<token> scripts/release/pull-secret.sh production

The token is sent to kubectl on stdin, so it doesn't show up in process arguments or logs. Keep it out of the repository. If `ghcr-pull` already exists with another type, delete it first. Without the Secret, slots can still run images that are already on the node, and pulling a private image fails with `ImagePullBackOff`, in which case `deploy-candidate.sh` stops and users stay on the live slot.

## Test traffic

A candidate on the preview slot gets no real users, so `synthetic-traffic.sh` sends steady traffic to it before the switch, and to the live slot after it. It runs k6 (`release-traffic.js`) as a Job inside the cluster, because preview Services can only be reached from there. The default is 5 requests a second for 330 seconds, long enough to fill the 5 minute windows in `monitoring/rules/sli.rules.yaml`.

    FOOD_ITEM_ID=<id of a food item in the database> scripts/release/synthetic-traffic.sh backend production preview
    scripts/release/synthetic-traffic.sh frontend production preview

-   Backend traffic goes to the `backend` or `backend-preview` Service. Each k6 user logs in, views the cart, adds, updates and removes an item, and loads the profile. Login is about 9% of requests
-   Each k6 user keeps its session cookie for the whole run, so it keeps one session and one cart. The session is created by the user's first cart request. The backend marks the cookie Secure only for requests that came over HTTPS, and k6 reaches it over plain HTTP inside the cluster, so the cookie is sent back
-   Frontend traffic goes through Traefik (with the `preview.howl2go.test` host for preview), so it shows up in Traefik's metrics by Service. It loads pages and runs a small login flow. The preview frontend still calls the live backend
-   The namespace must be the blue/green one: the script stops if it has no `<component>-preview` Service, since frontend traffic would otherwise reach production through Traefik's catch-all route
-   The test user is `k6-release@example.com`. Its password is generated once into the `k6-test-user` Secret and never printed. If the Secret is lost but the user still exists, the run stops with a message saying so
-   Runs write to that namespace's database: the test user, and a session and cart for each k6 user (sessions expire after 24 hours, carts after 7 days). The `k6-test-user` Secret and the `k6-release-traffic` ConfigMap stay in the namespace, and each Job is removed an hour after it finishes. Runs for the same component and target share one Job name, so run them one at a time: starting a second run removes the first one's Job
-   `cleanup-test-data.sh` removes those carts and sessions without waiting for them to expire. It starts the `release-test-cleanup` Job with the live backend's image, `backend-secrets` and the test user's email from the `k6-test-user` Secret (the one the release traffic logs in with), which waits (300 seconds by default) and then runs `node src/scripts/cleanupReleaseTestData.js`. That deletes the test user's carts that haven't changed for 5 minutes, and the session each of them belongs to. The test user, other users' data and newer carts stay, so a release that has just started keeps its carts. Starting it again replaces a cleanup that hasn't run yet, and `kubectl delete job release-test-cleanup -n production --ignore-not-found` cancels it. `release.sh` does both on its own: it cancels a pending cleanup once it holds the lock, and starts a new one when it ends, unless it keeps the lock. If either step fails, it logs it and the release's result stays the same. The Job is removed an hour after it finishes:

        scripts/release/cleanup-test-data.sh production
-   Results go to `out/traffic-<component>.json` (`OUT_DIR` changes the folder) as one JSON object: `component`, `namespace`, `target`, `requests`, `failed`, `failed_ratio`, `connection_failures` (timeouts, refused or reset connections), `dropped_iterations`, `p95_ms`, `seconds`, `started_at` and `ended_at` (when the test traffic started, after the test user's login, and when the run ended, in seconds since 1970 by the cluster's clock) and `passed`. `passed` is true only when the run stayed under the failure limit and the Job succeeded, the same case in which the script exits 0. The previous file is removed when a run starts. The script doesn't check how many requests were sent (the release gate checks how many Prometheus recorded for the slot); `dropped_iterations` shows when k6 couldn't keep up
-   A request fails when it gets an unexpected status, a redirect or no answer. The run stops early once more than 1% fail after the first minute, and the script exits 1. It exits 2 when the traffic couldn't be run or read, so nothing was decided about the slot: the k6 pod can't start (for example the image can't be pulled), the Job can't finish within the run time plus 3 minutes, its results can't be read, or the Kubernetes API refuses the Secret, ConfigMap or Job. Run it again in that case
-   These numbers matter because Prometheus can miss failures: Traefik records nothing for its own 503 when a Service has no pods, and the backend doesn't record clients that disconnect early

## Release gate

`slo-gate.sh` decides whether a slot is good enough for users: the preview slot before the switch, and the live slot after it. Run it straight after `synthetic-traffic.sh` for the same component and target:

    FOOD_ITEM_ID=<id of a food item in the database> scripts/release/synthetic-traffic.sh backend production preview
    scripts/release/slo-gate.sh backend production preview

It exits 0 when every check passes and 1 when any check fails. When the only failures are values that couldn't be read (Prometheus or the Kubernetes API didn't answer, or had no data), it exits 2 instead, since nothing was decided about the slot; a failed check alongside them still means 1. The result file says which with `inconclusive`. It finds the slot and version behind the `<component>` or `<component>-preview` Service, then checks:

-   The SLIs from `monitoring/rules/sli.rules.yaml` against `monitoring/slo-thresholds.conf`: enough requests in the 5 minute window, an error ratio within its limit and a p95 under its limit. Backend numbers are for that slot and version only, and the password routes (login, register, change-password) have their own p95 limit, since bcrypt makes them slow by design. Frontend numbers come from Traefik for the live or preview Service, since Traefik doesn't know slots or versions
-   The slot's pods for the whole test run: always an available pod and every wanted replica available, no container restarts, and for the backend no failed scrape. Restarts are read from Kubernetes, because Prometheus only sees them after its next scrape. A pod created after the test traffic started fails the check, since the results would be for pods that are gone, such as an earlier candidate's
-   The test traffic's results in `out/traffic-<component>.json`: the run passed, it was for this component, namespace and target, it started at least the 5 minute window plus 30 seconds earlier so the window only holds its requests, and it ended no more than 2 minutes earlier

Each source misses something the others catch. Traefik doesn't count its own 503 when a Service has no pods. A quick crash can fall between Prometheus scrapes, and with two pods the test traffic may not notice it at all. The error ratio only counts 5xx, over a window that can still hold earlier requests, while the test traffic counts every unexpected answer, including 4xx and redirects, and only its own requests. Both allow up to 1%, so a fault in fewer than 1% of the test's requests can still pass.

-   It prints every failed check and a summary, and writes `out/gate-<component>.json` (`OUT_DIR` changes the folder) with the slot, version, measured values, limits, failures and `passed`. The previous file is removed as soon as the component is known, before the other inputs are checked. Gate runs for the same component share this file, so run them one at a time
-   It reads Prometheus through the Kubernetes API with `kubectl get --raw`, so no port-forward is needed, but the kubeconfig must be allowed to use the `services/proxy` resource in the `monitoring` namespace
-   The gate doesn't retry. Exit 1 is final for that candidate. After exit 2, run the test traffic and then the gate again
-   The frontend checks can't tell versions apart, so they rely on the test traffic starting after the candidate was deployed or the switch was made
-   It compares times from the k6 pod, Prometheus and Kubernetes, which all come from the cluster's clocks, and assumes those clocks agree
-   It needs GNU `date` (Git Bash and Linux have it) to read restart times
-   Pod data comes from kube-state-metrics about every 15 seconds. If it sent nothing new for more than 45 seconds (three scrapes) during the run, the pod checks can't be trusted, since the gap could hide a pod that wasn't ready
-   Adding replicas to a slot during the run fails the gate: a new pod counts as missing until it is ready, and it is newer than the traffic

## Full release

`release.sh` releases one component and leaves users on a slot that passed its checks:

1.  Checks its input first: `FOOD_ITEM_ID` for the backend, and `TRAFFIC_SECONDS` from 330 to 3600, since the gate needs the traffic to cover its 5 minute window plus 30 seconds. Then takes the production lock (see [One change at a time](#one-change-at-a-time)), so nothing else changes the namespace during the release. While someone else holds it, the release stops before changing anything and names the holder. The holder names this run: `release <component> GitHub run <id>.<attempt>` in GitHub Actions, otherwise `release <component> <user>@<host>:<pid>`. It's exported as `LOCK_HOLDER`, so the scripts the release runs renew the lock instead of being refused, and it's renewed before every traffic run and gate. The lock lasts `TRAFFIC_SECONDS` plus 10 minutes when that is longer than `LOCK_SECONDS`, so it can't expire during a check. When `LOCK_HOLDER` is already set, the caller holds the lock and releases it; otherwise the release releases it when it ends
2.  Does nothing when that image and version are already live
3.  Refuses a version whose commit is older than the live one (in the live commit's history), since going back is done with `rollback.sh`, or by reverting the change and releasing that. When neither commit is in the other's history, for example when production was set up from a `dev` commit that `main` doesn't have yet, when a version names no commit, or when the commits aren't in the checkout, the order can't be checked and the release goes ahead
4.  Checks that the live slot has a ready pod, then runs `deploy-candidate.sh`
5.  Sends test traffic to the preview Service and runs the gate (`TRAFFIC_SECONDS`, 360 by default). If either exits 2, nothing was measured, so the pair runs once more. Anything else that isn't a pass rejects the candidate: users stay on the live slot
6.  Runs `switch-slot.sh`, then the same traffic and gate against the live Service. If that fails, or still can't measure after the second try, it runs `rollback.sh`
7.  After a rejection, a rollback or an interruption, saves the candidate slot's pod list and logs to `out/logs-<component>-<slot>.txt` and scales it to 0, so nobody can switch to it by hand. The next `deploy-candidate.sh` brings it back to the live slot's size. A slot that doesn't carry the new version is left alone, since it still holds the rollback copy, and so is a slot that users are on

If the rollback itself fails, or the cleanup can't read which slot users are on (it tries 3 times), both slots are left as they are and the lock is kept, renewed for ten years, so nothing changes production, not even the next release, before someone checks which slot users are on. Every run that needs the lock meanwhile stops and names this release as the holder; the time of day in that message doesn't mean the lock ends then. Once production is fixed, remove it with `kubectl delete lease production-change -n <namespace>`.

Each `release.sh` run takes the lock and frees it when it ends, so when `production.yml` releases the backend and then the frontend, there are a few seconds between the two without a lock. If a playbook run takes it in that gap, the frontend release stops before changing anything and names the playbook run. Run the workflow again once the playbook is done: the backend is already live, so only the frontend is released.

It exits 0 when the version is live (or already was) and 1 when it wasn't released. The outcome is in `out/release-<component>.json`: the version, the slot and version that were live, `result` (`released`, `unchanged`, `rejected`, `rolled_back`, `refused` or `error`) with the reason, both gate verdicts and the time it took. In GitHub Actions it also adds a table to the job summary. If the run is stopped (Ctrl-C, a cancelled workflow) after the switch has started, it rolls back before exiting, and further signals don't interrupt the rollback.

A release takes about 15 minutes per component, twice that when a check runs again. It writes test users, sessions and carts to the namespace's database, like `synthetic-traffic.sh`.

`changed-components.sh` decides what a release needs: it compares the commit being released with the commit in the live version label, so a version that was rejected or rolled back counts as not released yet. A component whose live version names no commit this repository knows, such as `dev`, is always printed.

`release-version.sh` asks GitHub which pull request brought the commit in. A merged release branch named `release/vX.Y.Z` or `release-X.Y.Z` gives `X.Y.Z-<short sha>`, anything else the short sha alone. It needs `GITHUB_TOKEN` and `GITHUB_REPOSITORY`, which GitHub Actions sets, and falls back to the short sha without them.

## Tests

`tests/run.sh` runs the tests for `slo-gate.sh`, `synthetic-traffic.sh` and `release.sh`. They use a fake `kubectl` from a temp folder, so they need no cluster, only bash, GNU `date` and `node`:

    scripts/release/tests/run.sh

Each `*.test.sh` in `tests/` also runs on its own, and each exits 1 if any of its checks fails. CI runs them on pushes and pull requests that change `scripts/release/` (`.github/workflows/release-scripts.yml`). The whole run takes about 4 minutes, most of it one traffic case that waits for the Job's deadline.

-   `slo-gate.test.sh` gives the gate Prometheus values, pod histories and traffic results, and checks the exit code and that the result file is valid JSON whose `passed` matches it
-   `synthetic-traffic.test.sh` plays the k6 Job's outcomes and checks the exit codes: 0 for passing traffic, 1 for failing traffic or refused input, 2 when the traffic couldn't be run or read
-   `release.test.sh` runs `release.sh` with stand-ins for the scripts it calls, a cluster kept in files and a throwaway git repository for the version order, and checks which slot users end on, which slot is scaled to 0, the result, and the production lock: one holder for the whole run, renewed before each check, released at the end unless a caller holds it, kept for a week when the slots can't be trusted, and a release refused while someone else holds it

## Bounded staging backend recovery

`staging_pod_recovery.py` reuses the read-only pod planner, authenticated SLI workload
and server SLO evaluator. It runs after staging smoke and the five-minute SLI check
on a release-branch push. It requires exactly two healthy backend replicas with the
same ReplicaSet, image ID and candidate version. It never runs in production.

The fixed budget is five requests per second for five minutes, with 30 healthy
seconds before one graceful, UID/resourceVersion-conditional pod deletion. Readiness
and all three functional operations must recover within 180 seconds, then remain
stable for 30 seconds. The complete client and server SLO checks must also pass.
The controller never retries an ambiguous deletion, selects another target or scales
the Deployment. A changed configuration or unaffected replica causes failure.

For an operator-run check on the cluster server, provide `TARGET_ENV=staging`, an
explicit `KUBE_CONTEXT`, the same release identity variables used by `staging_sli.py`,
and `TEST_EMAIL`/`TEST_PASSWORD` through the environment. Do not put credentials in
command arguments. The output is
`artifacts/release-checks/<run>.<attempt>/backend-pod-recovery/report.json`.
Each identity is single-use; a rerun needs a new attempt. Private k6 points are
removed after the owned load process stops; reports retain aggregate observations.

A staging ConfigMap, `backend-pod-recovery-lock`, prevents overlapping gate runs.
On success or ordinary failure, cleanup stops load, checks two ready replicas,
unchanged configuration and the original authenticated session before releasing
its own lock. Catchable signals take the same cleanup path. A forced kill or lost
cluster connection cannot guarantee cleanup; the bounded load expires on its own,
and the retained lock must not be bypassed. An operator must verify the recorded
cluster, Deployment and target UIDs, confirm no old load process remains, check two
healthy replicas and functional state, and then remove only the matching lock UID.
Do not delete a lock owned by an unknown run.

Recovery metric publication uses the protected publisher supplied by the monitoring
change. Publication is best effort and never converts a failed gate into a pass.
A deployment uses this gate only after that prerequisite has merged.

The **HOWL2GO staging backend recovery** dashboard shows readiness, functional
recovery, completeness and dropped iterations. Its fault annotation uses the
recorded deletion timestamp as the event time, rather than the later publication
time (`useValueForTime`, as defined by the
[Grafana dashboard schema](https://grafana.github.io/grafana-foundation-sdk/java/Reference/dashboard/builder-AnnotationQueryBuilder/)).
It is installed by the existing dashboard loader with the monitoring stack.

### Publishing another bounded check

`CHECK_NAME` is allowlisted to `staging-sli` (the default) or
`backend-pod-recovery`. Recovery reports live in a separate check subdirectory,
so publishing them cannot overwrite the SLI report. A recovery pass also requires
confirmed deletion, bounded readiness/functional recovery, stable recovery,
stopped load, verified restoration and release of the run's own lock. An early
failure publishes only observed counts; missing latency remains missing.

Recovery timing means authenticated traffic through the Service continued working
after replacement readiness; the survivor can serve those requests. It does not
prove a request reached the replacement itself. After the first 30-second stable
window is accepted, subsequent request errors use the full-window SLO budget and
do not retroactively reset the recovery deadline. An existing lock is reported as
`lock_held`; never bypass another run's lock.
