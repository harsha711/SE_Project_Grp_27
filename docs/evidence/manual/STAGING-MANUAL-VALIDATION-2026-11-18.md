# Manual staging validation — 2026-11-18

This completed run validates an assembled integration snapshot on a dedicated VCL
reservation. It is separate from earlier cohorts and from the merged release branch.
It was launched manually by the project operator: the historical SSH client ran
on the dedicated VM against its own public IP, **never from GitHub Actions**.
It does not validate the replacement in-VM runner or authorize production promotion.

## Environment and provenance

- Application and measured controller snapshot: `bcb583a0ca764d4794f2e8f126126101ad9b304a`.
- Base `dev`: `7400eb161679b09527cf915a9d623c7a068061b5`; the snapshot additionally includes pending reviewed implementation increments. It is not a merged release.
- Cluster UID: `8ad485f4-2edb-43a3-9122-47a681ef9cbf`.
- Dedicated namespace/database: `staging` / `howl2go-staging`; no production app pods.
- Dataset ID: `dedicated-vcl-experiment-20261118b`; revision `sha256:747d597f1217394db8a96a06f874b0ba3d31d0576c744d1d272737da5e87eb32`; ten dedicated normal users, initially empty carts.
- Workload SHA-256: `69644d1aff9780d06b8913b35b2ce343b576f1775ef932721e4794310fe4d0eb`.
- Generator is co-located on VCL; resource requests/limits, CPU/memory ranges, replicas, restarts and complete generator metadata are in the raw reports. These are direct-Service measurements, not browser/ingress or multi-zone evidence.
- Backend configuration ID: `sha256:ec703178f6052ab485a5e1645b30cd904ea8e938f8bb3c4647e9b431d110686f`.
- Frontend configuration ID: `sha256:16278342dfee1af495adb216887597169e9bd87d13f38580b2dbb01344833d82`.

## Healthy measurement results

Each set contains three five-minute measured runs with 30-second warmups/cooldowns,
10 offered requests/second and an 80% cart / 10% login / 10% profile mix.
Latency and throughput entries below are medians of per-run results, not pooled percentiles.

| Set | Requests | Achieved req/s | p50 ms | p95 ms | p99 ms | Failures | Drops |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Reference | 9005 | 10.0027 | 18.37 | 332.27 | 344.46 | 0 | 0 |
| Candidate | 9007 | 9.9951 | 18.93 | 335.44 | 349.32 | 0 | 0 |

Total: **18,012 measured healthy requests, zero failures and zero dropped iterations**.
Both sets use the same application candidate: this establishes repeatability and
comparison calibration, not an improvement between different releases. The per-operation
p95 regression limit (1.20×) and throughput floor (0.95×) passed; exact ratios are in
`verdict.json`. A healthy baseline alone does not certify every server latency SLO.

## Selected recovery and cleanup

- Backend pod replacement: passed; recovery `8.032` seconds; one failed request out of 727 during the injected fault.
- Controlled upstream outage: passed; recovery `18.169` seconds; HTTP 200 → 503 → 200; four failed requests out of 782 during the injected fault. No real provider key or external outage was used.
- Both independent server SLO supplements and all 13 smoke thresholds passed.
- Final receipt: two backend and two frontend replicas ready, no provider overrides/fixtures, no owned load processes and no production app pods. The dedicated database remains the permanent experiment-mode configuration.
- A separate wrong-backend-image trial was rejected before creating a gate job or starting load; its private execution record remains backed up separately. It is not included as a passing performance run.

These selected passes do not overwrite the historical memory, MongoDB and provider
hypothesis failures recorded in #60 and the earlier matrix evidence in #158.

## Retained evidence and verification

Download [the sanitized archive](staging-validation-2026-11-18.zip), SHA-256
`bc75f4c75f0828c6360cf30e74b8cbb63db72def949268064f3d5dac41d0abde` (45,176 bytes). It contains the eight exact original report
roles, relative-path manifest, original verdict and candidate/image-bound handoff.
No account file, private configuration, raw logs or source archive is included.

```bash
shasum -a 256 app/docs/performance/staging-validation-2026-11-18.zip
python3 - <<'PYVERIFY'
import hashlib, json, zipfile
with zipfile.ZipFile('app/docs/performance/staging-validation-2026-11-18.zip') as z:
    manifest = json.loads(z.read('manifest.json'))
    verdict = json.loads(z.read('verdict.json'))
    handoff = json.loads(z.read('handoff.json'))
    for role, record in manifest['artifacts'].items():
        assert hashlib.sha256(z.read(role + '.json')).hexdigest() == record['sha256'] == verdict['artifact_sha256'][role]
    assert hashlib.sha256(z.read('verdict.json')).hexdigest() == handoff['verdict_sha256']
    assert verdict['staging_pass'] is True and verdict['promotion_allowed'] is False
print('All eight report hashes and the final verdict binding match.')
PYVERIFY
```

Reproduction of live tests requires the baseline/controller implementation sequence,
experiment deployment, matching build bytes, private dedicated dataset and compatible
reference described in their runbooks. This evidence PR itself changes no runtime code.
