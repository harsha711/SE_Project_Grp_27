# Dedicated VCL staging measurements: 2026-11-17

This is a measured integration record from a dedicated experiment VM, separate
from shared staging and production. The candidate application was
`b56533a713206d784babacb90e0405312b5e448a`; the local integration controller was
`ba5625393855a24dcdfac7a7643737725c388c98`. The controller assembled the open
implementation increments for validation; it was not a merged release build.
No GitHub protected environment or production promotion was activated.

## Healthy baselines

Both reference and candidate used three five-minute repeats at 10 requests/s,
80% cart reads, 10% login and 10% profile, with 30-second warm-up and cool-down.
The isolated `howl2go-staging` dataset contained ten dedicated normal users and
1,146 menu items. The 4-vCPU, 8,326,938,624-byte VCL VM also hosted the generator;
these numbers do not predict an independently provisioned production service.
Both app Deployments had two replicas. Reports retain image IDs, resources,
pod identities, CPU/memory series, replicas, restarts and dataset/workload hashes.

| Candidate repeat | Requests | Failures | Dropped iterations | p50 ms | p95 ms | p99 ms | Achieved requests/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 3002 | 0 | 0 | 17.922 | 325.600 | 336.906 | 9.996 |
| 2 | 3003 | 0 | 0 | 17.487 | 325.833 | 345.672 | 9.999 |
| 3 | 3003 | 0 | 0 | 17.397 | 329.152 | 346.207 | 10.000 |

The comparison passed its unchanged per-operation p95 limit of 1.20 times the
reference and throughput floor of 0.95 times the reference. Median operation-p95
ratios were cart 0.9584, login 1.0228 and profile 0.9623; throughput ratio was
1.00015. This same-candidate comparison validates repeatability and gate wiring,
not a performance improvement between two different application versions.

## Recovery checks and cleanup

- Smoke: all 13 thresholds passed, covering frontend page, backend live/ready,
  login, profile and repeated cart reads.
- One backend pod: recovered in 7.902 seconds and remained stable for 31.553
  seconds. The disruption window had 718 requests, zero failures and zero drops.
- Controlled provider unavailability: probes returned `200 -> 503 -> 200`;
  restoration took 17.414 seconds and stability was observed for 30.004 seconds.
  The rollout/disruption window had five failed core requests out of 775
  (0.645%), within the predeclared 1% budget, and zero drops. Failures remain in
  the report; they were not converted into successful requests.
- Both independent backend server-SLO reports passed their recorded core/auth
  objectives. Their five-minute rolling windows overlap other traffic during
  short faults; frontend ingress latency and alert delivery were not measured.
- Final receipt verified the dedicated dataset revision, two ready replicas for
  each app, no provider overrides/fixtures, zero owned load processes and zero
  production app pods. The permanent experiment database setting was preserved.
- Negative preflight: a bounded, independently restored one-replica fixture was
  refused as `unhealthy_deployment` before the gate started load or a fault.

Earlier matrix misses, including memory and Mongo cases, remain in the Phase 4
tracking record. These later pod/provider passes do not relabel every historical
experiment as successful or establish node-failure resilience.

## Original failure and corrected assessment

The original public CLI exited **1** at aggregation, after its measured stages
passed. Python and JavaScript represented the same fault-window duration about
0.2 microseconds apart. The original failed verdict is retained verbatim.

Published validator fix `a612b1c26b2f2f430a511fab98c079d5d814092a` requires matching
ISO window boundaries and permits less than one microsecond of numeric conversion
difference; its tests still reject a one-millisecond mismatch. It does not change
latency, failure, recovery or throughput policy.

A separate read-only assessment using controller
`ce3f2dd77e5693517fcc84558b6de2b3ef9e2a22` retained the original measurement bytes
and obtained a fresh cleanup receipt. That assessment passed. **This is not a
claim that the original CLI exited successfully or that GitHub CI was activated.**

## Inspect the evidence

Download [the sanitized archive](evidence/staging-gate-2026-11-17.zip), SHA-256
`a37907cec89353f888d323a47a315cfe561d0428ea35e1f2c7d71f2c442bdf52` (51,480 bytes).
It contains the eight raw report roles, a relative-path checksum manifest,
corrected verdict, original failed verdict, reassessment proof, negative proof
and the policy file. Account values were scanned on the VM before export; no
credentials, raw process logs or private configuration are included.

```bash
unzip staging-gate-2026-11-17.zip -d staging-evidence
python3 - <<'PYTHON'
from pathlib import Path
import hashlib, json
root = Path('staging-evidence/publication')
manifest = json.loads((root / 'manifest.json').read_text())
for role, item in manifest['artifacts'].items():
    assert item['path'] == role + '.json'
    assert hashlib.sha256((root / item['path']).read_bytes()).hexdigest() == item['sha256']
print('All bound report hashes match.')
PYTHON
```

A new reservation requires its own cluster identity, dataset, image bindings and
reference baseline. Protected GitHub execution and the release caller remain
separate acceptance steps in the gate tracking issue. This archive is a retained
manual validation artifact, not an already uploaded GitHub Actions artifact.
