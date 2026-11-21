# Staging performance observations

`python3 scripts/release/report_performance.py` records changes in core/auth p95
latency and achieved throughput after the five-minute staging SLI check. It is
report only: a latency increase above 20% or throughput decrease above 5% adds a
flag, never a release rejection. The independent SLI and recovery gates remain
authoritative. Missing timing is unknown rather than zero throughput.

The release workflow uses read-only Actions access to fetch the comparison
artifact from a different successful push run of `release-branch.yml` on a
`release/*` branch, at most 24 hours old. Lookup is bounded to 20 listed runs and
five artifact lookups; compressed and expanded archive sizes are capped. The
archive is read without extracting paths. GitHub API credentials are not sent
to the signed artifact-storage redirect.

Each artifact contains an allowlisted current SLI report and a context envelope
binding its checksum, repository, run, attempt, version and execution mode. The
comparison requires matching cluster/namespace/database-Service UIDs, node
capacity/runtime, workload checksum, replica count, resource limits, lifecycle,
scheduling and performance fault configuration. Application versions may differ.
Shared traffic and dataset contents are not independently controlled, so even a
matching context is an observation, not a qualified performance baseline.

Output is `artifacts/release-comparisons/<run>.<attempt>/comparison.{json,md}`.
No recent reference produces `no_reference`; different context produces
`not_comparable`; incomplete or invalid evidence produces `unavailable`. The
workflow retains these outputs with `continue-on-error: true`. The first healthy
run still emits a checksummed current report for a later run to compare.

Local validation can pass `--reference-archive <zip>` containing exactly one
`current-report.json` and `current-context.json`. This option is refused inside
GitHub Actions, and such output is explicitly marked manual validation. Supply
the normal release identity environment and keep credentials out of arguments.
Repeated run identities are refused before overwriting their report.

The previous unintegrated strict baseline comparator is removed: it depended on
optional manual-experiment modules and had no release caller. Historical commits
remain available, while the release now uses the existing SLI output directly.

## Interpreting rate and reference availability

`achieved_rps` measures the load generator's delivered request rate under the
fixed five-requests/second arrival schedule. It does not measure system capacity
or maximum sustainable throughput. A healthy run should stay near five; drops
already fail the independent SLI gate, so this rate flag is supporting workload
evidence rather than an additional capacity/regression signal. Use the separate
manual capacity study for capacity conclusions.

References expire after 24 hours to avoid comparing old staging conditions.
Releases are often further apart, so `no_reference` is an expected result on
many runs, not a broken check. The context check adds compatibility validation;
it does not make shared staging a controlled benchmark.
