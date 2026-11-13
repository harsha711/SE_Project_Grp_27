# Staging

One copy of each component in the `staging` namespace, with its own MongoDB. Production lives in `deploy/production` and uses blue/green slots; staging has no slots.

## Run it locally on k3d

Needs Docker, `k3d` and `kubectl`.

    deploy/local/k3d-up.sh

This creates a cluster named `howl2go` (or `$CLUSTER`), builds both images as `:dev` (or `$IMAGE_TAG`), loads them into the cluster and runs `deploy.sh` with the same tag. Open the app with:

    curl -H 'Host: staging.howl2go.test' http://localhost:8080/

or add `127.0.0.1 staging.howl2go.test` to `/etc/hosts` and browse to `http://staging.howl2go.test:8080`.

Re-running `k3d-up.sh` with the same tag rebuilds and re-imports the images, but pods already running keep the old image. Use a new tag, such as the full commit SHA that the Ansible playbook also uses, to roll them to the new build:

    IMAGE_TAG="$(git rev-parse HEAD)" deploy/local/k3d-up.sh

or restart them to pick up a rebuilt `:dev`:

    kubectl rollout restart deployment/backend deployment/frontend -n staging

## Deploy to an existing cluster

    deploy/staging/deploy.sh

Uses whatever cluster `kubectl` points at. It creates the `staging` and `production` namespaces, the `backend-secrets` Secret, the menu data, MongoDB, the app and the ingress, then waits until everything is ready. Re-running it changes nothing.

`backend-secrets` is created on the first run with random JWT and session secrets and a `MONGODB_URI` for the in-cluster MongoDB. Set `GROQ_API_KEY` in your shell before the first run to enable search; to add it later, delete the Secret and re-run, which also logs everyone out.

Secret values are encoded into a manifest sent on standard input, so they do not appear in `kubectl` process arguments. Existing Secrets are left unchanged.

`IMAGE_TAG` selects the image tag for the backend, frontend and seed Job, and the `version` label the backend reports. It defaults to `dev`. The images must already be on the cluster's nodes; `deploy.sh` doesn't build them. Re-running with the same tag leaves the running revision in place, and a bad tag stops the script before it changes anything:

    IMAGE_TAG=0f3c9a1 deploy/staging/deploy.sh

Re-running it still replaces image overrides made with `kubectl set image`, so select a revision through `IMAGE_TAG` instead. The seed Job keeps the image it was created with until it is deleted (see below).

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

If a previous seed Job has failed, deployment stops immediately with recovery instructions. Inspect `kubectl logs job/seed-fastfood -n staging`, fix the cause, then use the commands above. The script preserves the failed Job for diagnosis.

## Local script checks

    bash -n deploy/staging/deploy.sh
    python3 -m unittest discover -s deploy/staging/tests -v

These tests stub `kubectl`; they do not change a cluster.
