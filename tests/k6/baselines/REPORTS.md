# Baseline report validation

Requires #82 and #83. Reports validate traffic shape, timing, counters, per-operation latency, thresholds and complete comparable resource evidence. Only three healthy five-minute staging load runs can qualify; local/short results remain validation-only. Qualification does not certify a latency SLO.

This draft increment intentionally excludes prerequisite changes from its diff.
It cannot run independently before those PRs merge. Keep it draft, then sync
with `dev` and verify it again before requesting merge.

With the prerequisites present:

```bash
node --test tests/k6/baselines/report.test.mjs
```

The prepared full integration snapshot passes the helper, orchestration and real-k6
checks; that is integration evidence, not a claim that this isolated draft passes
without its dependencies. No new runtime dependencies are added.
