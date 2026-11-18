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
| `lock.sh`             | `LOCK_HOLDER=<who> lock.sh <acquire\|release> <namespace>` | Holds the production lock across several steps, such as a whole release       |

`component` is `backend` or `frontend`.

## Example release

Each release deploys images built for one commit and tagged with its full SHA, so the image always says exactly which code runs:

    docker login ghcr.io
    scripts/release/build-images.sh ghcr.io/<owner> <commit>
    scripts/release/deploy-candidate.sh backend ghcr.io/<owner>/howl2go-backend:<full sha> 0.3.0 production
    scripts/release/switch-slot.sh backend production

If the new version misbehaves after the switch:

    scripts/release/rollback.sh backend production

## How they behave

-   `deploy-candidate.sh` checks the version and image before changing anything. The version must be a valid label value. The image needs a tag of its own, such as the commit SHA from `build-images.sh`: `:dev`, `:latest` and untagged images are refused, because a node reuses an image it already has, so a shared tag can run other code than the version says and breaks rollback. It also refuses an image that is already live under another version, and a version that is already live with another image. If a candidate doesn't become ready, it fails and users stay on the live slot. The wait is 180 seconds by default, and `ROLLOUT_TIMEOUT` changes it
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

Before pushing, it scans both images with Trivy (`aquasec/trivy:0.76.2`, run in Docker). A critical vulnerability that has a fixed version stops the build, and nothing is pushed, not even the image that passed. High ones that have a fix are listed in the output and in the job summary, but don't stop it, and vulnerabilities without a fix are left out, since there's nothing to update to. If Trivy can't run, for example when its database can't be downloaded, the build stops too. Trivy gets a saved copy of each image instead of access to Docker, and keeps its database in the `trivy-cache` Docker volume. A tag that is already in the registry isn't scanned again. Run `bash scripts/release/tests/build-images.test.sh` to test the script with a fake `docker`.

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
-   Results go to `out/traffic-<component>.json` (`OUT_DIR` changes the folder) as one JSON object: `component`, `namespace`, `target`, `requests`, `failed`, `failed_ratio`, `connection_failures` (timeouts, refused or reset connections), `dropped_iterations`, `p95_ms`, `seconds`, `started_at` and `ended_at` (when the test traffic started, after the test user's login, and when the run ended, in seconds since 1970 by the cluster's clock) and `passed`. `passed` is true only when the run stayed under the failure limit and the Job succeeded, the same case in which the script exits 0. The previous file is removed when a run starts. The script doesn't check how many requests were sent (the release gate checks how many Prometheus recorded for the slot); `dropped_iterations` shows when k6 couldn't keep up
-   A request fails when it gets an unexpected status, a redirect or no answer. The run stops early once more than 1% fail after the first minute, and the script exits 1. It also exits 1 if the k6 pod can't start (for example the image can't be pulled), or the Job can't finish within the run time plus 3 minutes
-   These numbers matter because Prometheus can miss failures: Traefik records nothing for its own 503 when a Service has no pods, and the backend doesn't record clients that disconnect early

## Release gate

`slo-gate.sh` decides whether a slot is good enough for users: the preview slot before the switch, and the live slot after it. Run it straight after `synthetic-traffic.sh` for the same component and target:

    FOOD_ITEM_ID=<id of a food item in the database> scripts/release/synthetic-traffic.sh backend production preview
    scripts/release/slo-gate.sh backend production preview

It exits 0 when every check passes, and 1 when any check fails or can't be read, so missing data is a failure. It finds the slot and version behind the `<component>` or `<component>-preview` Service, then checks:

-   The SLIs from `monitoring/rules/sli.rules.yaml` against `monitoring/slo-thresholds.conf`: enough requests in the 5 minute window, an error ratio within its limit and a p95 under its limit. Backend numbers are for that slot and version only, and the password routes (login, register, change-password) have their own p95 limit, since bcrypt makes them slow by design. Frontend numbers come from Traefik for the live or preview Service, since Traefik doesn't know slots or versions
-   The slot's pods for the whole test run: always an available pod and every wanted replica available, no container restarts, and for the backend no failed scrape. Restarts are read from Kubernetes, because Prometheus only sees them after its next scrape. A pod created after the test traffic started fails the check, since the results would be for pods that are gone, such as an earlier candidate's
-   The test traffic's results in `out/traffic-<component>.json`: the run passed, it was for this component, namespace and target, it started at least the 5 minute window plus 30 seconds earlier so the window only holds its requests, and it ended no more than 2 minutes earlier

Each source misses something the others catch. Traefik doesn't count its own 503 when a Service has no pods. A quick crash can fall between Prometheus scrapes, and with two pods the test traffic may not notice it at all. The error ratio only counts 5xx, over a window that can still hold earlier requests, while the test traffic counts every unexpected answer, including 4xx and redirects, and only its own requests. Both allow up to 1%, so a fault in fewer than 1% of the test's requests can still pass.

-   It prints every failed check and a summary, and writes `out/gate-<component>.json` (`OUT_DIR` changes the folder) with the slot, version, measured values, limits, failures and `passed`. The previous file is removed as soon as the component is known, before the other inputs are checked. Gate runs for the same component share this file, so run them one at a time
-   It reads Prometheus through the Kubernetes API with `kubectl get --raw`, so no port-forward is needed, but the kubeconfig must be allowed to use the `services/proxy` resource in the `monitoring` namespace
-   The gate doesn't retry. A failure on the SLOs, the pods or the traffic results is final for that candidate. When the reason says Prometheus or Kubernetes couldn't be read, run the test traffic and then the gate again
-   The frontend checks can't tell versions apart, so they rely on the test traffic starting after the candidate was deployed or the switch was made
-   It compares times from the k6 pod, Prometheus and Kubernetes, which all come from the cluster's clocks, and assumes those clocks agree
-   It needs GNU `date` (Git Bash and Linux have it) to read restart times
-   Pod data comes from kube-state-metrics. If more than about two of its scrapes are missing during the run, the pod checks fail, since the gap could hide a pod that wasn't ready
-   Adding replicas to a slot during the run fails the gate: a new pod counts as missing until it is ready, and it is newer than the traffic
