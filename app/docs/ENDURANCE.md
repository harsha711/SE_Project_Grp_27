# Manual dedicated-staging capacity and endurance

This study extends the existing bounded capacity controller. It requires an
exclusive **dedicated experiment** cluster with no production application pods,
the isolated `howl2go-staging` database, two healthy replicas per app and no
backend HPA or existing capacity-owner annotation. Do not run it on ordinary
shared staging. Coordinate an exclusive window even when infrastructure is shared.

The operator provides a private configuration using the existing capacity keys,
including explicit Service URLs, cluster UID, application/image pin, accounts,
dataset/resource metadata and a freshly qualified three-repeat reference. The
reference must match the application, metadata and benchmark workload digest,
and both source snapshots must be clean. Controller-only changes may reuse a
qualified reference when the benchmark code is byte-identical.
Controller and application commits are recorded separately. Credentials belong
in root-private files, never command arguments, workflow inputs or reports.

## Declared protocol

1. Compare **one, two and three backend replicas** at 10/20/40/80/160 offered RPS,
   with 30-second warmup, 180 measured seconds and cooldown per step. Stop each
   replica series at its first unhealthy result. Preserve the existing 80/10/10
   cart/login/profile mix, fixed per-pod resources and 20 VUs per operation.
2. Evaluate the existing min1/max2 CPU HPA separately, then restore two replicas.
   Wait 90 seconds for newly restored pods to accumulate rate-based CPU telemetry.
3. Use half the lowest healthy tested rate across all three replica counts,
   rounded down to a multiple of 10, with a minimum of 10 and maximum of 40 RPS.
   Abort if any replica series has no healthy tested rate.
4. Run the existing six-minute spike profile: 10 RPS, rapid increase to 100,
   then return to 10. Preserve its pass/fail result; it may expose overload.
5. Require a healthy five-minute post-spike control at the selected operating rate.
6. Measure a **full 7,200-second soak** at that rate. Short or missing measurement
   windows never count as a completed soak. An unhealthy full-length soak remains
   a failure finding, even though the measurement duration completed.

The three-replica capacity plan is bounded to 7,200 seconds of worst-case budget.
Use a 19,800-second operator systemd runtime limit for the combined study,
with a five-minute stop grace for cleanup. Provisioning and reference collection precede it.
An active API failure, SIGKILL or VM loss can still prevent cleanup; inspect the
retained receipts and follow [capacity restoration](CAPACITY.md) before retrying.

## Resource evidence and interpretation

Baseline reports retain per-pod CPU/memory, requests/limits, replicas, images and
restarts, including MongoDB. `node-generator.jsonl` also samples:

- k6 CPU cores and RSS, constrained to the configured executable;
- whole-node non-idle CPU, steal time, I/O wait and available memory;
- backend CPU throttling, MongoDB CPU and working-set memory from Prometheus.

Sampling gaps stay explicit. Short-lived processes between samples can be missed;
RSS is not whole-system working set. Node busy time includes steal, which is also
reported separately. A co-located generator can contend with the app, database
and monitoring. Correlate these records with the measured windows; do not infer
an exclusive root cause from one graph or claim production capacity. Fixed-VU
saturation and dropped iterations remain part of the result. Finite sweeps report
bounds, not an exact maximum. The client criterion does not certify server SLOs.

## Operator execution

From the clean, reviewed, root-owned source installation:

```bash
python3 scripts/performance/endurance.py \
  --config /private/path/to/environment.json \
  --output /private/path/to/new-results \
  --execute-staging
```

The controller retains failures and runs cleanup on cancellation. It uses the
capacity lease, refuses foreign HPAs/owners and verifies the isolated dataset,
images and two ready replicas after traffic stops. Repeated signals are ignored
only during restoration. A failed cleanup receipt must not be relabelled passing.
Run the operator invocation under a bounded systemd unit for independence from SSH.
Keep the VCL reservation active and back up completed sanitized records early.

Export after the study stops; the exporter refuses symlinked/oversized evidence:

```bash
python3 scripts/performance/export_endurance.py /private/path/to/new-results /private/path/to/new-export
```

The archive contains identity-redacted JSON copies and their original hashes,
plus resource samples and a checksum manifest. Logs, accounts, private settings
and connection targets are excluded. Inspect exports before publishing them.

## Measured acceptance

The [dedicated capacity and endurance report](../../docs/evidence/endurance/2026-11-22-endurance.md)
retains the matched one/two/three-replica comparison, separate HPA observation,
failed spike, healthy post-spike control and full two-hour soak. It includes
unchanged raw k6 summaries, resource observations, cancellation evidence and an
independent restoration receipt. Its application/controller pins describe the
versions actually measured; later branch synchronization is not a new deployment
acceptance run.
