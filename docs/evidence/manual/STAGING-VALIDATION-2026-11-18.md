# Dedicated staging validation: 2026-11-18

## Fresh healthy reference

A new dedicated VCL reservation was provisioned in the supported permanent
experiment mode from its first deployment. Ansible finished with 50 tasks OK,
21 changed, zero failed and no production app pods. The namespace owner matches
cluster UID `7fb43295-8288-413b-8cbe-989d91382c08`; backend and seed explicitly
use the separate `howl2go-staging` database. Shared staging was not repointed.

Application and controller source is local integration snapshot
`b363f70df6f600fbf2f95ac94ad72019305eefdd`, assembled from the published component
commits retained in the archive. It is not a merged release or an Actions run.
The VM has 4 vCPUs and 8,326,938,624 bytes RAM, with the generator co-located.
Node is v22.23.5, k6 v2.3.0 and the monitoring chart 92.21.1. Both app Deployments
have two replicas. Ten dedicated normal users and 1,146 menu items were verified;
account values remain private.

Three five-minute load repeats used 10 requests/s, the 80% cart / 10% login /
10% profile mix, 30-second warm-up/cool-down, 20 VUs per operation and 15-second
resource samples. Each repeat passed all acceptance checks, retained complete
CPU/memory, image, replica and pod evidence, and recorded zero restarts.

| Repeat | Requests | Failures | Drops | p50 ms | p95 ms | p99 ms | Achieved requests/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 3002 | 0 | 0 | 19.778 | 333.230 | 357.694 | 10.006 |
| 2 | 3003 | 0 | 0 | 18.778 | 329.807 | 344.902 | 9.999 |
| 3 | 3002 | 0 | 0 | 18.622 | 331.013 | 347.839 | 10.006 |

Total: **9007 requests, zero failures, dropped iterations or restarts**.
Overall latency quantiles include the password route; they must not be compared
to the separate core-route server latency objective as if they measured one route.

The runner exited 0, marked the report `qualified-staging-baseline` and confirmed
its load stopped. A newly installed monitoring stack initially lacked the required
CPU history, so the first preflight refused execution before load. The private
setup waiter also briefly included the completed seed Job; it was corrected to
use the same application components as the existing telemetry implementation.
No measurement acceptance threshold was relaxed and the failed preflight is
retained separately. A fresh 303-request preflight passed before these repeats.

Download [the raw reference archive](evidence/staging-reference-2026-11-18.zip),
SHA-256 `ad311f8a026a80451f3be7c6f9b734cfd77eabba4db9105009d3dcd919959720` (21783 bytes). `EXPORT-MANIFEST.json` binds the
unchanged report and source-manifest bytes; the additional local component ledger
identifies the assembled published increments. Actual private account values were
scanned on the VM before export, and report hashes were verified after transfer.

These are new-reservation measurements, separate from the historical records of
[the earlier matrix](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/158) and
[the earlier gate assessment](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/197).
Final evidence retrieval for the separate candidate/fault/handoff run is blocked
by VM SSH access. This reference archive alone does not establish that the full
job passed. Protected GitHub activation and production release enforcement remain
pending.
