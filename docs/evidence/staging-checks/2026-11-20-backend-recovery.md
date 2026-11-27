# Bounded staging backend recovery acceptance

The check ran against two dedicated K3s nodes with standard namespace-local staging.
The app source trees matched the pinned provisioning revision; one canonical image
was distributed to both nodes so that the gate could enforce identical image IDs.
No production workload, runner registration or repository setting was changed.

| Case | Outcome | Measured requests | Failed requests | Cleanup verified |
| --- | --- | ---: | ---: | --- |
| healthy | passed | 1500 | 0 | true |
| deadline-rejected | recovery_deadline | 1066 | 0 | true |
| interrupted | interrupted | 164 | 0 | true |
| terminating-rollout-refused | preflight_or_collection_failed | not started | not measured | true |

Healthy functional recovery took **11.271 seconds**;
readiness took **8.556 seconds**. Client and server
SLOs passed, with zero dropped iterations and at least 30 seconds of stable recovery.

The failure fixture used a temporary 210-second termination hook and 270-second
grace period. The gate rejected recovery beyond its fixed 180-second deadline,
stopped traffic, then verified reconciliation. The operator fixture restored the
original template independently and waited for exactly two ready pods. An earlier
trial refused a still-terminating rollout before deletion; that result is retained.
The catchable interruption case also failed, stopped load, verified the original
functional session and released only its own lock. Reusing the healthy identity
was refused without changing its report or deleting another pod.

Grafana loaded all four recovery panels. Datasource queries returned the measured
readiness/recovery, completeness and drops. The annotation value matched the
recorded deletion timestamp; historical readback uses the publication window,
since these result gauges are emitted once. Browser rendering was not checked.

The native source manifest records the recovery, monitoring-publisher and
comparison commits used in this integration. The shared SLI helper composes their
two independent changes. This validates the assembled check path on dedicated
VMs; it does not claim a GitHub Actions release or shared-cluster rollout.

The [native output archive](2026-11-20-backend-recovery.zip) contains
21 files. SHA-256: `723f23c5d95eab1f7dc42e2c6213dffac5bca86d55b994fa9143b2ce08b25079`. Identity fields are redacted from the
published report copies; their original byte hashes are retained. Accounts,
passwords, private configuration, kubeconfigs, logs and raw traffic are excluded.
Historical manual experiments remain with the [manual study PR #232](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/232), outside this gate diff.
