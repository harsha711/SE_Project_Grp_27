# Read-only pod recovery planning

This increment identifies one eligible staging backend pod. It does not delete
pods, change configuration, start traffic or establish that an experiment can
execute. The proposed experiment contracts are tracked in
[#96](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/issues/96).

With Python 3, kubectl and authorized read access to the confirmed staging
cluster, run from the repository root:

```bash
python3 scripts/resilience/plan_pod_recovery.py --context STAGING_CONTEXT
```

The context is mandatory. The namespace is fixed to `staging`; there is no
namespace override or execute mode. This command reads the cluster, so it is not
an offline dry run. It performs three `kubectl get` calls, each with a ten-second
API timeout and a twenty-second process timeout. It never reads Secrets, writes
an output file or prints raw kubectl errors that could contain credentials.

Validation follows the current [backend manifest](../../deploy/staging/backend.yaml):
two updated/available/ready replicas, ready non-terminating pods owned through
one ReplicaSet by Deployment `backend`, matching version/image IDs/resources,
and ready Service endpoints referring to both pod UIDs and IPs. Service routing
must use the expected backend selectors, named target port and ClusterIP.
Incomplete rollouts and unsupported deployment shapes are rejected.

On success stdout contains an allowlisted JSON snapshot: identities, image and
version, observed restart counts, the first pod by name as target, and a snapshot
fingerprint. `execution_allowed` is always `false`. The fingerprint covers the
planning fields before the collection timestamps are added; it is not an
authorization token, consistent API transaction or reusable deletion request.
Failure exits with status 1 and no JSON plan; invalid CLI usage exits with 2.

Before a future executor deletes anything it must collect/revalidate fresh state,
use a UID-preconditioned single-pod deletion, and validate the isolated database,
API health, compatible baseline, workload/telemetry and recovery/cleanup path.
Those gates are intentionally not certified by this inventory planner. Integrated
performance tooling is still tracked in
[#53](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/issues/53).

Run the isolated checks without Kubernetes or credentials:

```bash
python3 -m compileall -q scripts/resilience
python3 -m unittest discover -s scripts/resilience/tests -v
```

The tests use synthetic inventory and a local kubectl fixture; they are not
evidence of a live recovery experiment. The self-hosted resilience CI workflow
runs these checks without cluster access or package downloads.

The library accepts explicit `backend` or `frontend` component selection for
consumers that need the corresponding two-replica Service/owner checks. Selectors
are local to each call; unknown components are refused. The CLI remains backend
planning only, read-only, and fixed to `staging`.
