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

Secret values are encoded into a manifest sent on standard input, so they do not appear in `kubectl` process arguments. Existing Secrets are left unchanged.

This entry point currently deploys the local `:dev` images and `version: dev` labels. Re-running it replaces image overrides made with `kubectl set image`. SHA-tagged release inputs must be added across the application manifests, seed Job and image builder before using it for release deployment; tracked in [#52](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/issues/52).

## What other areas can rely on

| Name | What it is |
| --- | --- |
| `backend` Service, port 4000 | Backend inside the cluster. `/api/health/live`, `/api/health/ready`, `/metrics` |
| `frontend` Service, port 3000 | Frontend. The ingress sends `staging.howl2go.test` here |
| `mongo` Service, port 27017 | MongoDB 4.4 (5.0+ needs AVX, which VCL VMs lack) |
| `app.kubernetes.io/name: howl2go` | On every staging object |
| `app.kubernetes.io/component` | `backend`, `frontend`, `database` or `seed` |
| `version` pod label | Copied into the backend's `APP_VERSION` |

The labels match production's, minus `slot`, so the monitoring PodMonitor already picks up staging backends. `kubectl get all,ingress,configmap,secret,pvc -n staging -l app.kubernetes.io/name=howl2go` lists every object staging owns, including the `backend-secrets` Secret and `fastfood-data` ConfigMap that `deploy.sh` generates.

Annotations aren't part of the staging interface: monitoring selects staging pods by label, and the PodMonitor ignores `prometheus.io/*` annotations. Production differs: the release scripts in `scripts/release` find Deployments and Services by name and keep slot state in Service annotations. A `kubernetes.io/change-cause` revision annotation belongs with [#52](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/issues/52): while every commit deploys the same `:dev` tag, it would credit the running pods to a commit they weren't built from.

## Reload the menu data

The seed Job runs once. To run it again, which replaces all menu items:

    kubectl delete job seed-fastfood -n staging
    deploy/staging/deploy.sh

If a previous seed Job has failed, deployment stops immediately with recovery instructions. Inspect `kubectl logs job/seed-fastfood -n staging`, fix the cause, then use the commands above. The script preserves the failed Job for diagnosis.

## Local script checks

    bash -n deploy/staging/deploy.sh
    python3 -m unittest discover -s deploy/staging/tests -v

These tests stub `kubectl`; they do not change a cluster.
