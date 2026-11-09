# Staging

One copy of each component in the `staging` namespace, with its own MongoDB. Production lives in `deploy/production` and uses blue/green slots; staging has no slots.

## Run it locally on k3d

Needs Docker, `k3d` and `kubectl`.

    deploy/local/k3d-up.sh

This creates a cluster named `howl2go` (or `$CLUSTER`), builds both images as `:dev`, loads them into the cluster and runs `deploy.sh`. Open the app with:

    curl -H 'Host: staging.howl2go.test' http://localhost:8080/

or add `127.0.0.1 staging.howl2go.test` to `/etc/hosts` and browse to `http://staging.howl2go.test:8080`.

Re-running `k3d-up.sh` rebuilds and re-imports the images, but pods already running keep the old `:dev` image. Restart them to pick up new code:

    kubectl rollout restart deployment/backend deployment/frontend -n staging

## Deploy to an existing cluster

    deploy/staging/deploy.sh

Uses whatever cluster `kubectl` points at. It creates the `staging` and `production` namespaces, the `backend-secrets` Secret, the menu data, MongoDB, the app and the ingress, then waits until everything is ready. Re-running it changes nothing.

`backend-secrets` is created on the first run with random JWT and session secrets and a `MONGODB_URI` for the in-cluster MongoDB. Set `GROQ_API_KEY` in your shell before the first run to enable search; to add it later, delete the Secret and re-run, which also logs everyone out.

## What other areas can rely on

| Name | What it is |
| --- | --- |
| `backend` Service, port 4000 | Backend inside the cluster. `/api/health/live`, `/api/health/ready`, `/metrics` |
| `frontend` Service, port 3000 | Frontend. The ingress sends `staging.howl2go.test` here |
| `mongo` Service, port 27017 | MongoDB 4.4 (5.0+ needs AVX, which VCL VMs lack) |
| `app.kubernetes.io/name: howl2go` | On every staging object |
| `app.kubernetes.io/component` | `backend`, `frontend`, `database` or `seed` |
| `version` pod label | Copied into the backend's `APP_VERSION` |

The labels match production's, minus `slot`, so the monitoring PodMonitor already picks up staging backends.

## Reload the menu data

The seed Job runs once. To run it again, which replaces all menu items:

    kubectl delete job seed-fastfood -n staging
    deploy/staging/deploy.sh
