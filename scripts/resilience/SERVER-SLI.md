# Absolute server SLO supplement

`server_sli.py` reads retained staging experiment windows and the committed
[SLO thresholds](../../monitoring/slo-thresholds.conf), then queries the deployed
backend core/auth recording rules for that exact application version. It never
runs load or changes the cluster. Python's standard library is sufficient.

```bash
# PROMETHEUS_URL is the authorized HTTP(S) origin, without credentials or query.
python3 scripts/resilience/server_sli.py \
  --report artifacts/pod-report.json --version APPLICATION_COMMIT_SHA \
  --output artifacts/pod-server-sli.json
```

Keep `PROMETHEUS_URL` in the process environment, not a credential-bearing URL or
command argument. Run while Prometheus retains the original measurements. Input
and output must be different; an existing output is never overwritten. The report
and policy hashes bind the supplement to its retained sources.

For each control, fault and post-window end, the command reads request rate,
server error ratio, core p95 and auth p95. `timestamp(recording_rule)` separately
retrieves the original recording time: an instant query's result timestamp alone
would incorrectly imply that an older recording was evaluated at the requested
window end. Evidence includes exact queries and each original rolling five-minute
window. Rule samples must be finite, unique, correctly scoped, at most 60 seconds
old and aligned within one second. Missing samples are incomplete evidence.

The policy requires at least 100 estimated requests over the five-minute server
window, at most 1% server errors, core p95 strictly under 300 ms and auth p95
strictly under one second. These are server histogram limits; the mixed client
latency distribution includes login and cannot replace either histogram.

A short fault's five-minute server window overlaps other traffic. The supplement
explicitly records that limitation. It also cannot count connection failures,
requests rejected before matched route metrics, or dropped k6 iterations. Retain
all of those in the client verdict, even if the server histogram passes. Direct
frontend Service canaries bypass Traefik, so no frontend ingress SLO is claimed.

```bash
python3 -m unittest discover -s scripts/resilience/tests -p test_server_sli.py -v
```

Tests cover exact threshold boundaries, auth/core separation, missing/duplicate
or mis-scoped series, stale/unaligned/non-finite values, invalid policy input,
query failure redaction and honest window/scope reporting. The command returns
zero when evidence is complete; inspect `server_slo_pass` independently because
a completely measured failed hypothesis remains useful evidence.
