# Report-only staging performance acceptance

Two healthy five-minute SLI windows on the dedicated two-node cluster produced a
checksummed reference and candidate artifact. Both used the same unchanged app
version: this validates the comparison path, not a release-to-release benchmark.

| Measurement | Reference | Candidate |
| --- | ---: | ---: |
| Core p95 (ms) | 34.257 | 34.353 |
| Auth p95 (ms) | 342.962 | 345.406 |
| Achieved requests/s | 5.002850 | 5.003016 |

The first report returned `no_reference`. Matching context produced
`observed_changes` with no flags. Reusing the same real measurements with a
reference context deliberately changed to 99 replicas returned `not_comparable`;
a deliberately corrupted report checksum returned `unavailable`. Those negative
inputs did not change the cluster or generate more traffic. Local contracts also
verify informational regression flags, exact equality boundaries and missing timing.

The final script made a real bounded read-only Actions API lookup; no recent
comparison artifact existed yet. Artifact-download selection and credential-free
redirect handling are covered by isolated contracts. No first GitHub Actions
release run, shared-cluster rollout or production promotion is claimed.

The final cleanup receipt verifies the original staging template, two ready
backend and frontend replicas, equal backend image IDs, two ready nodes, no k6
processes, recovery lock, private traffic directories or active restoration timer,
and backend readiness HTTP 200. The test cluster had no production workload.

The [native output archive](2026-11-20-performance-observations.zip) contains
24 files. SHA-256: `0bc8fde7ee4811ade3958cc34f33a5e8650da39f9a4a79880137cc118a38bbe0`. Infrastructure identities are excluded;
context digests, source commit/hash and report checksums are retained. Account
files, passwords, private configuration, kubeconfigs, logs and source bundles are
excluded. Shared load and dataset contents remain uncontrolled; these observations
cannot qualify a baseline or block a release.
