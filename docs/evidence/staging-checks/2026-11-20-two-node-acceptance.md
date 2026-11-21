# Staging gate and two-node monitoring acceptance

Executed on a dedicated two-node K3s 1.37.2 cluster on 2026-11-20 UTC. The
remote-write receiver stayed enabled. Each measured SLI window ran for five
minutes at 5 requests/second with the 80/10/10 cart/login/profile mix.

| Check | Verdict | Requests | Failures | Dropped iterations |
| --- | --- | ---: | ---: | ---: |
| healthy | PASS | 1501 | 0 | 0 |
| error-rate | FAIL (expected) | 1501 | 231 | 0 |
| Prometheus on worker | PASS | 1501 | 0 | 0 |
| Prometheus on server | PASS | 1501 | 0 | 0 |

The delayed-error fixture used a 25% error probability after a 180-second startup
delay. Smoke passed before the degradation; client and server error budgets then
failed, as intended. Both verdicts were published and observed through Grafana.
The backend template was restored after the fixture.

The original InternalIP-only policy refused both direct node queries and the
API-server Service proxy when Prometheus moved to the worker. Its kernel route
used the reserved Flannel subnet-base source. The fix permits that address as a
single `/32` for each validated private IPv4 `/24`, alongside node InternalIPs;
it never permits the application pod range. The original failed preflight is
retained in the archive.

With the fix, both placements passed direct and API-proxy queries, an actual
staging SLO query through the proxy, all-targets-up checks, the SLI gate,
publication readback and a Grafana datasource query. Monitoring pods on either
node reached the receiver; staging and temporary preview pods on either node
could neither query nor write to port 9090, while backend readiness stayed 200.
The archive includes the policy YAML and monitoring pod placement for each run.

A temporary Prometheus instance forced the worker placement with identical
Prometheus/reloader image IDs and an emptyDir. The original persistent storage
was preserved. Final audit verified the original Service selector, two ready
backend and frontend replicas, unchanged backend template, live/ready 200,
all targets up, no load process, no active restoration timer and no remaining
temporary probe pods, preview namespaces or Prometheus instance.

## Source and verification

The private integration assembly is `11177bd06d746d160d2d1c9c256a86d8c8605182`.
Its backend/frontend Git trees match `dev` at
`77064681e730cffec282afed21b6e31ec7575be0`. The gate matches
`1d98b319c1448bb796dd6f3248db50c6c1a5d7cc`; publisher and final policy match
`ec3fdf9ccecc9f3d76d237b535cbb72cf0e3ae35`. Git object bindings and observed
per-node app image IDs are included. Independently built app images are not
claimed to have reproducible image bytes.

The initial full Ansible rerun reported changed=0, failed=0, unreachable=0 on
both nodes. After the narrow policy correction, its exact node-input validation
and reconciliation pipeline also reported unchanged. Five policy contracts and
46 installer contracts pass; current-head repository CI is checked separately.

[Native reports, policy YAML, placement and checksums](2026-11-20-two-node-native.zip)
include an SHA-256 manifest. Account files, passwords, logs, private configuration,
kubeconfigs and source bundles are excluded. The previous one-node evidence is
retained unchanged as a historical record.

## Limits before merge

This is manual validation on dedicated test VMs, not a GitHub Actions release,
production deployment or shared-cluster rollout. Production's API-server proxy
transport was checked using the equivalent staging SLO query; no production
workload was created. Merge the staging SLI PR first and synchronize this branch.
Monitoring-owner acceptance of the receiver and policy is still required.
