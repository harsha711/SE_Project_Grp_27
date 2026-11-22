# Local staging validation — 2026-11-18

This completed manual run used the unprivileged local client, fixed no-argument
launcher and separately pinned root-owned controller. No candidate controller
source was uploaded or executed. This is **not GitHub Actions execution** and
does not authorize production promotion. Earlier cohorts in #158 and #197 remain
separate.

## Environment and provenance

- Namespace/database: `staging` / `howl2go-staging`; ten isolated normal users.
- Cluster UID: `342b8039-e8a6-46ae-83d8-63b5d1caaf74`.
- Dataset: `dedicated-vcl-experiment-20261118c`; revision `sha256:33b7f0957f10d69227c12784e607cd3a2b3b6954140dc93a6cb1d07e3e422187`.
- Application snapshot: `bcb583a0ca764d4794f2e8f126126101ad9b304a`.
- Trusted controller snapshot: `9cfb0695162ab45d97d4270ced96b24698f49419`.
- Workload SHA-256: `69644d1aff9780d06b8913b35b2ce343b576f1775ef932721e4794310fe4d0eb`.
- Backend configuration ID: `sha256:26507226bd190b0e74fb7d1521eaf8f52eacf675ccd4bf534f21f4512872c2a9`.
- Frontend configuration ID: `sha256:56c1c21be934cba1a5a436e16687a781a47414130198dd203aea8e4c881a8fad`.
- Private integration snapshots include pending implementation PRs; they are not merged release commits. `source-components.json` records public component commits and the retained local source-bundle checksum.
- Single 4-vCPU, approximately 8-GB VCL VM, with generator, monitoring and application co-located. Traffic reaches Services directly; these are not browser/ingress or multi-zone measurements.

## Interpretation and limits

Each baseline set contains three five-minute runs at 10 offered requests/second,
80% cart / 10% login / 10% profile, with 30-second warmup/cooldown periods and
20 VUs per operation (60 total). The six healthy runs total **18,013 requests,
zero failures and zero dropped iterations**. Both sets use the same application
bytes; their comparison measures repeatability, not a release improvement.

Pod and controlled provider recovery passed, including both independent server SLO
supplements. Provider probes returned HTTP 200 → 503 → 200. The wrong-image trial
was rejected before job creation/load and left deployment generations unchanged.
The client's downloaded publication exactly matched root-owned published bytes.
No real provider outage or production deployment was performed.

Capacity uses three-minute windows at 10, 20, 40, 80 and, if healthy, 160 offered
requests/second. Each replica sweep stopped at its first unhealthy step, 80 RPS.
High latency and dropped scheduled iterations prevented qualification even where
HTTP requests succeeded. The highest healthy **tested** rate is 40 for both
one and two replicas; the interval between 40 and 80 is unmeasured. This does not
establish an exact maximum or rule out a scaling benefit between those steps.
Baseline zero-error and full-workload checks remain prerequisites alongside the
outer 500-ms p95, 1% error and 95% achieved-throughput guards. No criteria changed
during measurement.

The CPU HPA (min 1, max 2, target 60%) reached two ready replicas at 36.208 seconds
and one ready replica at 394.811 seconds **from HPA creation**. Its five-minute
40-RPS load had zero errors/drops and 340.77-ms p95. Static qualification still
failed because a sampled backend replica was not yet ready during scaling. The
scaling observation is retained without labelling it a qualified static baseline.

The controller finished at 19:08:42 UTC (14:08:42 Eastern), verified cleanup,
removed its HPA and restored two backend replicas. The dedicated experiment
database remains configured; no real database override or production change was
introduced. Later SSH access was unavailable, so no extra post-run node-wide
Prometheus series was collected. Recorded per-pod CPU/memory, replica and restart
timelines remain available. Short, co-located runs do not certify long-duration
soak behavior or production capacity.


Evidence archive SHA-256: `0d702fcab5a9f8816ed5f8c4be648acc6a8c2dad3b8a50be48d7b678413b6d01`.
Candidate: `bcb583a0ca764d4794f2e8f126126101ad9b304a`.

## Healthy baseline runs

Percentiles below belong to each run; they are not pooled.

| Set/run | Requests | req/s | p50 ms | p95 ms | p99 ms | Failures | Drops |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| reference/1 | 3003 | 9.999 | 17.15 | 322.78 | 334.73 | 0 | 0 |
| reference/2 | 3003 | 9.999 | 16.85 | 326.76 | 334.31 | 0 | 0 |
| reference/3 | 3002 | 9.996 | 16.41 | 322.32 | 333.20 | 0 | 0 |
| candidate/1 | 3002 | 10.006 | 16.59 | 325.19 | 331.29 | 0 | 0 |
| candidate/2 | 3002 | 9.996 | 16.55 | 321.81 | 334.07 | 0 | 0 |
| candidate/3 | 3001 | 10.003 | 16.69 | 323.36 | 336.07 | 0 | 0 |

## Current selected experiments

| Experiment | Verdict | Recovery s | Fault failures/requests | Drops | Unmet checks |
| --- | --- | ---: | ---: | ---: | --- |
| pod | passed | 6.357 | 0/712 | 0 | — |
| provider | passed | 17.216 | 3/773 | 0 | — |

## Historical eight-scenario matrix (separate cohort)

| Experiment | Verdict | Recovery s | Fault failures/requests | Drops | Unmet checks |
| --- | --- | ---: | ---: | ---: | --- |
| backend pod | passed | 7.233 | 0/744 | 0 | — |
| frontend pod | passed | 9.470 | 0/790 | 0 | — |
| process repeat | passed | 9.607 | 0/748 | 0 | — |
| CPU | passed | 21.439 | 0/858 | 0 | — |
| memory | failed | 7.900 | 1/702 | 0 | expected_target_restart_count |
| network latency | passed | 21.222 | 0/833 | 0 | — |
| MongoDB pause | failed | 46.951 | 309/975 | 126 | fault_failure_rate_at_most_one_percent, zero_dropped_iterations |
| provider outage | failed | 16.608 | 5/767 | 0 | retryable_provider_status_503 |

## Capacity and scaling

Status: recorded.

Finite tested bounds, not an exact maximum; see the recorded capacity protocol.

| Backend replicas | Sustainable measured req/s | First unhealthy offered req/s |
| --- | ---: | ---: |
| 1 | 40 | 80 |
| 2 | 40 | 80 |

| Mode | Offered req/s | Achieved req/s | p95 ms | Failures | Drops | Assessment |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| 1 replicas | 10 | 10.010 | 335.50 | 0 | 0 | healthy |
| 1 replicas | 20 | 19.980 | 334.16 | 0 | 0 | healthy |
| 1 replicas | 40 | 39.944 | 340.17 | 0 | 0 | healthy |
| 1 replicas | 80 | 49.815 | 2188.01 | 0 | 5393 | criteria unmet |
| 2 replicas | 10 | 9.997 | 328.02 | 0 | 0 | healthy |
| 2 replicas | 20 | 19.973 | 330.97 | 0 | 0 | healthy |
| 2 replicas | 40 | 39.943 | 336.40 | 0 | 0 | healthy |
| 2 replicas | 80 | 48.627 | 2736.27 | 1 | 5590 | criteria unmet |
| HPA | 40 | 39.962 | 340.77 | 0 | 0 | static criteria unmet; see scaling timeline |

HPA ready at two replicas: 36.208 seconds from HPA creation; ready back at one: 394.811 seconds from creation.
Cleanup verified: True. CPU/memory and replica timelines remain in the raw reports and regenerated scorecard.json.

## Remaining evidence

- Capacity/scaling: recorded; tracked in #59.
- GitHub execution and mandatory release enforcement: not demonstrated by these manual measurements.
- Full environment, dataset, workload, source, image pins and per-window metrics are in scorecard.json.
- Historical target misses remain failed even when the application recovered and cleanup passed.

## Download and reproduce

Download [the sanitized raw evidence](staging-local-validation-2026-11-18.zip).
It contains 26 files (107,306 bytes): original report roles and verdict bindings,
capacity/HPA measurements, source provenance, wrong-image proof and an export hash
manifest. It excludes credentials, private configuration, logs and source bundles.

```bash
shasum -a 256 app/docs/performance/staging-local-validation-2026-11-18.zip
python3 - <<'PYVERIFY'
import hashlib, json, zipfile
with zipfile.ZipFile('app/docs/performance/staging-local-validation-2026-11-18.zip') as z:
    export = json.loads(z.read('EXPORT-MANIFEST.json'))
    for name, record in export['artifacts'].items():
        assert hashlib.sha256(z.read(name)).hexdigest() == record['sha256']
    manifest = json.loads(z.read('manifest.json'))
    verdict = json.loads(z.read('verdict.json'))
    handoff = json.loads(z.read('handoff.json'))
    for role, record in manifest['artifacts'].items():
        assert hashlib.sha256(z.read(role + '.json')).hexdigest() == record['sha256'] == verdict['artifact_sha256'][role]
    assert hashlib.sha256(z.read('verdict.json')).hexdigest() == handoff['verdict_sha256']
    assert verdict['staging_pass'] is True and verdict['promotion_allowed'] is False
    assert json.loads(z.read('study.json'))['cleanup_verified'] is True
print('Export, original reports, verdict and cleanup verified.')
PYVERIFY
```

With the offline scorecard increment in #231 available:

```bash
python3 scripts/performance/scorecard.py \
  --evidence app/docs/performance/staging-local-validation-2026-11-18.zip \
  --capacity app/docs/performance/staging-local-validation-2026-11-18.zip \
  --output artifacts/local-validation-scorecard
```

Optional `--historical` uses the separate matrix archive from #158. It adds that
cohort without substituting it for this one. Independent hash verification above
works without either implementation PR.

Actual GitHub activation still needs reviewed dependencies merged, a dedicated
performance runner and protected environment configured by a repository owner,
and explicit release caller/promotion policy. These manual measurements do not
demonstrate Actions execution or mandatory release enforcement. Tracking: #61.
