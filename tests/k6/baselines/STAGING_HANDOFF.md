# Staging access for baseline measurement

The platform code is available, but a branch name is not a live endpoint or
cluster credential. Complete this handoff for the current VCL reservation. Keep
passwords, tokens, SSH private keys, kubeconfig contents, and account passwords
out of issues and committed files.

## Connection information

| Item | What is needed |
| --- | --- |
| VM access | Current VM IP or SSH alias, username, reservation expiry, and existing SSH access method |
| Generator location | Whether Node.js, k6, and kubectl run on the VM or on an authorized controller |
| Kubernetes | Explicit context name and access instructions; K3s kubeconfig is normally root-readable on the VM |
| Backend | Direct backend Service URL or port-forward URL reachable from the generator |
| Prometheus | Confirmation of installation and a query URL reachable from the generator |
| Deployment | Successful deployed commit, backend image reference, version label, and actual image IDs |
| Dataset | Dedicated `howl2go-staging` DB, fixture ID/revision, account count, and empty-cart state |
| Account pool | Private local file path containing dedicated credentials, transferred through the team's approved access method |
| Resources | Current VM CPU/RAM and the pod resource configuration; avoid reusing expired-reservation metadata |

The existing Service names are `backend:4000` and `frontend:3000` in `staging`.
Those are cluster names, not automatically reachable from a laptop. The ingress
serves the frontend using host `staging.howl2go.test`; it is not a generic backend
API proxy. Localhost URLs only work when the corresponding forward is running.

## Read-only checks on the VM

The platform owner can run:

```bash
sudo k3s kubectl config get-contexts
sudo k3s kubectl -n staging get pods,deployments,services \
  -l app.kubernetes.io/name=howl2go
sudo k3s kubectl -n monitoring get pods,services
cat /opt/howl2go/deployed-revision
```

The revision marker records the last successful Ansible deployment; compare it
with running images and any later manual image changes. These checks do not
print Secret contents. An empty monitoring namespace means the separate
monitoring installation still needs to be completed.

On a generator with authorized kubectl access, run each forward in its own
terminal, substituting the confirmed context:

```bash
kubectl --context STAGING_CONTEXT -n staging port-forward svc/backend 4000:4000
kubectl --context STAGING_CONTEXT -n monitoring port-forward \
  svc/monitoring-kube-prometheus-prometheus 9090:9090
```

The resulting local URLs are `http://127.0.0.1:4000` and
`http://127.0.0.1:9090`. They describe a forwarding arrangement, not proof that
either service is currently available. Do not expose the Kubernetes admin API
or Prometheus publicly just to run these tests.

Confirm health before generating load:

```bash
curl --fail --silent --show-error http://127.0.0.1:4000/api/health
curl --fail --silent --show-error http://127.0.0.1:4000/api/health/ready
curl --fail --silent --show-error http://127.0.0.1:9090/-/ready
```

Require the dedicated deployment described in [RUNBOOK.md](RUNBOOK.md). Do not
repoint shared staging or remove a dedicated deployment's isolated URI. The
merged experiment deployment is documented in `deploy/ansible/README.md` and
requires a dedicated reservation with explicit cluster ownership. Validate that
setup before live reproduction.
Once the local metadata and private account file are populated, validate the
plan and execute the baseline using the documented `perf:baseline` command.
Missing monitoring or database confirmation remains a failed preflight, not
permission to substitute guessed addresses or synthetic VCL results.

## Retained acceptance

The latest clean three-run acceptance is recorded in
[the a48dd13 VCL results](results/vcl-2026-11-15-a48dd13.md):
9,007 measured requests, zero failures/drops/restarts, and complete resource
evidence. It uses a co-located VM generator and must remain separate from local
fixtures and earlier hardware/application snapshots.

After the prerequisite increments are integrated, the existing private settings,
account file and metadata allow `npm run perf:baseline` to regenerate the JSON
and Markdown report in a fresh run directory. Validate with `-- --plan` first.
Do not reuse expired VM addresses, old deployment metadata or a shared database.
The measurement is complete; dependency-ordered PR review and merge are still
pending. No protected branch is updated by this handoff.
