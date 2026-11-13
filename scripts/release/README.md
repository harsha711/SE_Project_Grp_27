# Release scripts

Small scripts for blue/green releases. They're meant to be called by the release workflow, and can also be run by hand. Each one exits with 0 on success and non-zero on failure. Run them with Bash (Git Bash on Windows).

| Script                | Usage                                                     | What it does                                                                   |
| --------------------- | --------------------------------------------------------- | ------------------------------------------------------------------------------ |
| `setup-production.sh` | `setup-production.sh <namespace>`                         | Creates the slots, Services and ingress if they don't exist yet                |
| `active-slot.sh`      | `active-slot.sh <component> <namespace>`                  | Prints the live slot                                                           |
| `deploy-candidate.sh` | `deploy-candidate.sh <component> <image> <version> <namespace>` | Updates the idle slot, waits until it's ready and points preview at it   |
| `switch-slot.sh`      | `switch-slot.sh <component> <namespace>`                  | Moves users to the candidate slot                                              |
| `rollback.sh`         | `rollback.sh <component> <namespace>`                     | Moves users back to the slot they were on before the last switch               |
| `synthetic-traffic.sh` | `synthetic-traffic.sh <component> <namespace> <live\|preview> [seconds] [rate]` | Sends test traffic from a k6 Job in the cluster and saves the results |

`component` is `backend` or `frontend`.

## Example release

    scripts/release/deploy-candidate.sh backend howl2go-backend:1.1.0 1.1.0 production
    scripts/release/switch-slot.sh backend production

If the new version misbehaves after the switch:

    scripts/release/rollback.sh backend production

## How they behave

-   `deploy-candidate.sh` checks that the version is a valid label value before changing anything. If a candidate doesn't become ready, it fails and users stay on the live slot. The wait is 180 seconds by default, and `ROLLOUT_TIMEOUT` changes it
-   All of them are safe to re-run. `deploy-candidate.sh` does nothing if that image and version are already live, and `switch-slot.sh` and `rollback.sh` do nothing if the target slot is already live
-   `switch-slot.sh` and `rollback.sh` wait up to 30 seconds for the target slot to have a ready pod, and stop without moving users if it doesn't
-   The scripts record the candidate and previous slots as annotations on the stable Service
-   `deploy-candidate.sh` clears the previous slot, because that slot is about to be overwritten. Until the next switch, `rollback.sh` reports there's nothing to roll back to
-   `rollback.sh` clears the candidate, so `switch-slot.sh` can't move users back to the rejected version. Deploy again to retry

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
-   Results go to `out/traffic-<component>.json` (`OUT_DIR` changes the folder) as one JSON object: `component`, `namespace`, `target`, `requests`, `failed`, `failed_ratio`, `connection_failures` (timeouts, refused or reset connections), `dropped_iterations`, `p95_ms`, `seconds`, `started_at` and `ended_at` (when the run started and ended, in seconds since 1970 by the cluster's clock) and `passed`. `passed` is true only when the run stayed under the failure limit and the Job succeeded, the same case in which the script exits 0. The previous file is removed when a run starts. The script doesn't check how many requests were sent; `dropped_iterations` shows when k6 couldn't keep up
-   A request fails when it gets an unexpected status, a redirect or no answer. The run stops early once more than 1% fail after the first minute, and the script exits 1. It also exits 1 if the k6 pod can't start (for example the image can't be pulled), or the Job can't finish within the run time plus 3 minutes
-   These numbers matter because Prometheus can miss failures: Traefik records nothing for its own 503 when a Service has no pods, and the backend doesn't record clients that disconnect early
