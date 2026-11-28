# Staging

One copy of each component in the `staging` namespace, with its own MongoDB. Production lives in `deploy/production` and uses blue/green slots; staging has no slots.

## Run it locally on k3d

Needs Docker 29.9.3, `k3d` 5.9.0 and `kubectl` 1.37.2, the versions this is run with. The cluster runs K3s `v1.37.2+k3s1`, the same release as VCL. An existing cluster is reused as it is, so after a K3s version change, recreate it with `k3d cluster delete howl2go`.

    deploy/local/k3d-up.sh

This creates a cluster named `howl2go` (or `$CLUSTER`), builds both images tagged with the current commit (plus `-dirty-<time>` when there are uncommitted changes, or `$IMAGE_TAG` if set), loads them into the cluster and runs `deploy.sh` with the same tag. Open the app with:

    curl -H 'Host: staging.howl2go.test' http://localhost:8080/

or add `127.0.0.1 staging.howl2go.test` to `/etc/hosts` and browse to `http://staging.howl2go.test:8080`.

Each different build gets a new tag, so re-running `k3d-up.sh` after a change rolls the pods to it. Re-running on the same clean commit rebuilds the same tag and leaves the pods alone. To use a specific tag:

    IMAGE_TAG=1.2.0 deploy/local/k3d-up.sh

## Deploy to an existing cluster

    IMAGE_TAG=<tag> deploy/staging/deploy.sh

Uses whatever cluster `kubectl` points at. It creates the `staging` and `production` namespaces, the `backend-secrets` Secret, the menu data, MongoDB, the app and the ingress, then waits until everything is ready. Re-running it changes nothing.

`backend-secrets` is created on the first run with random JWT and session secrets and a `MONGODB_URI` for the in-cluster MongoDB. Set `GROQ_API_KEY` in your shell to enable search, on the first run or any later one. A key that differs from the stored one replaces only that value and restarts the backend pods; the JWT and session secrets stay, so nobody is logged out. The same key, or none, changes nothing. Release runs (`release-branch.yml`) pass none, so on the cluster the key comes only from the playbook and its vault (`deploy/ansible/README.md`).

Secret values are encoded into a manifest sent on standard input, so they do not appear in `kubectl` process arguments. Nothing else in an existing Secret is changed. Its `resourceVersion` is recorded on the backend's pod template (`howl2go/backend-secrets-version`), so a run that stopped after storing a key is finished by the next one, and a Secret edited by hand restarts the backend on the next deploy.

`IMAGE_TAG` is required. It selects the image tag for the backend, frontend and seed Job, and the `version` label the backend reports. `dev` and `latest` are refused, because a tag that moves between builds lets a restart change the code and makes the label meaningless. The manifests carry a placeholder tag, so applying one without `deploy.sh` fails to pull instead of running an old build. Unless `IMAGE_REGISTRY` is set (below), the images must already be on the cluster's nodes; `deploy.sh` doesn't build them. Re-running with the same tag leaves the running revision in place, and a bad tag stops the script before it changes anything:

    IMAGE_TAG=0f3c9a1 deploy/staging/deploy.sh

Re-running it still replaces image overrides made with `kubectl set image`, so select a revision through `IMAGE_TAG` instead. The seed Job keeps the image it was created with until it is deleted (see below).

`IMAGE_REGISTRY` is optional. Set it, for example to `ghcr.io/<owner>`, to run the images `scripts/release/build-images.sh` pushed there instead of images on the nodes. It's added when the manifests are rendered, never stored in them, and is refused unless it's lowercase like an image name. GHCR packages are private, so first store a login that can read them in the `ghcr-pull` Secret, which the app and seed pods refer to. On a new cluster the namespace has to exist before the Secret:

    kubectl apply -f deploy/namespaces.yaml
    REGISTRY_USER=<user> REGISTRY_TOKEN=<token> scripts/release/pull-secret.sh staging
    IMAGE_REGISTRY=ghcr.io/<owner> IMAGE_TAG=<full sha> deploy/staging/deploy.sh

Without the Secret, images already on the nodes still run, and a private image fails to pull. The Ansible playbook runs `deploy.sh` without `IMAGE_REGISTRY` and puts staging back on the images it built on the VM, so whichever ran last decides what staging runs. `deploy/local/k3d-up.sh` ignores `IMAGE_REGISTRY`, because it loads its images into the nodes.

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

The `howl2go/backend-secrets-version` annotation is only for `deploy.sh`. Annotations aren't part of the staging interface: monitoring selects staging pods by label, and the PodMonitor ignores `prometheus.io/*` annotations. Production differs: the release scripts in `scripts/release` find Deployments and Services by name and keep slot state in Service annotations. A `kubernetes.io/change-cause` annotation isn't needed: the `version` label already names the build each pod runs.

## Reload the menu data

The seed Job runs once. To run it again, which brings the menu in line with the CSV and keeps each item's ID so saved carts still resolve:

    kubectl delete job seed-fastfood -n staging
    IMAGE_TAG=<tag> deploy/staging/deploy.sh

If a previous seed Job has failed, deployment stops immediately with recovery instructions. Inspect `kubectl logs job/seed-fastfood -n staging`, fix the cause, then use the commands above. The script preserves the failed Job for diagnosis.

## Recovery and readiness checks

Two checks show that Kubernetes keeps staging serving when a pod disappears or a new pod never becomes ready. Run each one with traffic going: on the node, run test rounds in a loop. Each round requests the backend's `/api/health/ready` through the `backend` Service's cluster IP, then the frontend through the ingress (`-H 'Host: staging.howl2go.test'`), then sleeps 0.2 s. Count responses that aren't 200. Request time adds to the sleep, so a round takes longer than 0.2 s.

**Pod deletion.** Delete one backend and one frontend pod, then wait for both Deployments to return to 2/2 ready:

    kubectl delete -n staging --wait=false \
      $(kubectl get pod -n staging -l app.kubernetes.io/component=backend -o name | head -1) \
      $(kubectl get pod -n staging -l app.kubernetes.io/component=frontend -o name | head -1)
    kubectl rollout status deployment/backend deployment/frontend -n staging

**Failed readiness.** Roll out a backend whose readiness probe can't pass, confirm the rollout stalls, then undo it:

    kubectl patch deployment backend -n staging --type=json -p \
      '[{"op":"replace","path":"/spec/template/spec/containers/0/readinessProbe/httpGet/path","value":"/api/health/broken"}]'
    kubectl rollout status deployment/backend -n staging --timeout=60s   # expected to time out
    kubectl rollout undo deployment/backend -n staging

The default rolling update adds one new pod and removes no old pod until the new one is ready, so the two old pods keep serving. Re-run `deploy.sh` afterwards: `rollout undo` doesn't update the configuration `kubectl apply` last recorded.

### VCL results, 2026-11-12

Single-node K3s `v1.37.2+k3s1` on Ubuntu 24.04 (4 CPUs, 8 GB), provisioned by the Ansible playbook at `324219f`, 2 backend and 2 frontend replicas.

| Check | Result | Test rounds | Non-200 responses |
| --- | --- | --- | --- |
| Pod deletion | Both replacement pods ready, Deployments back to 2/2 in 6 s | 249 over 60 s | 0 |
| Failed readiness | New pod stayed `0/1`, event `Readiness probe failed: HTTP probe failed with statuscode: 404`; Deployment showed 2 available, 1 updated; `rollout status` timed out after 60 s; `rollout undo` removed the pod | 506 over 120 s | 0 |

The test requests cover readiness and the home page, not logins or searches. All pods share one node, so these checks don't cover losing a node.

## Local script checks

    bash -n deploy/staging/deploy.sh
    python3 -m unittest discover -s deploy/staging/tests -v

These tests stub `kubectl`; they do not change a cluster.

## Experiment deployment mode

Ordinary staging remains the default. A separate fresh dedicated VM can select
`STAGING_DEPLOYMENT_MODE=experiment`, `DEDICATED_EXPERIMENT_VM=true`, and
`EXPECTED_CLUSTER_UID` equal to that cluster's kube-system namespace UID. Provide
`IMAGE_TAG` as usual. All inputs and target/ownership preconditions are checked
before deployment writes. The mode refuses to adopt an existing backend, backend
Secret or seed Job, never changes the Groq key in its own existing Secret and never switches an existing shared staging database.

Prefer the [Ansible setup](../ansible/README.md#dedicated-experiment-vms), which
binds the cluster UID on the explicit single-host target. After setup, keep using
experiment mode on repeated deployments. Defaults/placeholders are in
[.env.example](.env.example); this file is a settings reference, not credentials.
