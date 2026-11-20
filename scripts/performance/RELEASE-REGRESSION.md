# Staging performance-regression verdict

`lib/release-regression.mjs` exports `assessRegression(reference, candidate,
{ referenceCommit, candidateCommit, startedAt, now })`. It reads no files, starts
no traffic and changes no deployment. Inputs are the version-1 baseline reports
produced by the baseline runner. The result contains only sanitized reason codes,
explicit commit pins and derived latency/throughput comparisons.

This is an optional manual baseline comparison. Releases use the bounded
staging SLI check and reporting on the existing deploy runner; this draft is not
a release prerequisite or production promotion authority. Its baseline and
traffic-evidence modules are prerequisite increments; integrate those before
running this focused draft independently.

## Input contract

Both reports must be qualified, comparable VCL staging load baselines: at least
three healthy 300-second repeats at 10 offered requests/s with the 80/10/10 mix.
The existing compatibility validator rechecks measurements, thresholds, pod
health and isolated-database evidence. Saved `healthy` flags and aggregate
summary medians do not replace those checks.

The reference and candidate commit pins are supplied by the trusted release
controller. Backend image tags must name those full commits, and captured backend
pod versions/images must agree with each report's metadata. This interface does
not yet accept digest-only image references or replace registry provenance
verification. The caller must verify the actual deployment and select the
approved reference artifact; this function cannot attest that JSON came from a
live cluster or that a declared dataset revision describes its contents.

The caller supplies its real job start time as `startedAt`. Candidate measurements
and report creation must occur within that evaluation window, which is bounded
to two hours. Both baselines must be at most 24 hours old and never future-dated.
Distinct run IDs, unique repeat numbers, ordered non-overlapping windows and
complete finite CPU/memory series for every measured pod are required.

Dataset identity/revision, workload, measurement-source checksum, generator
hardware/runtime, declared resources and captured pod placement/requests/limits
must match. Application image/version differences are intentional and excluded
from the resource-only comparison. Different VM conditions, altered inputs,
missing samples or dirty generator sources fail closed.

## Versioned proposed policy

Policy version 1 compares medians of per-run operation p95 values. It does not
average percentiles or pool request samples. Each of cart, login and profile must
be at most 1.20 times its reference p95. Median achieved throughput must be at
least 0.95 times reference. Equality passes these relative boundaries. Zero
reference latency/throughput is unusable, not an invitation to divide by zero.

These ratios are explicit proposed release-regression budgets requiring
release-owner review before activation. They do not widen the absolute core/auth
SLOs. A median-based comparison also does not promise that every individual run
has identical latency; retain per-run distributions and the independent server
SLO evidence. There is no runtime threshold override.

## Remaining manual comparison integration

A manual experiment caller must additionally verify the fresh candidate smoke checks,
selected bounded staging recovery cases, independent server SLO supplements,
cleanup and stopped-workload evidence. Bind every artifact to its job, candidate,
reference and source checksum; preserve failures and publish sanitized artifacts.
Only that complete verdict can be handed to release automation. This module
alone neither launches those stages nor switches production traffic.

The focused contract tests cover healthy reports, per-operation latency and
throughput regressions, exact boundaries, forged summaries/pass flags, malformed
and stale evidence, missing resources, different dataset/generator conditions,
duplicate/reused runs, overlapping windows and output redaction.
