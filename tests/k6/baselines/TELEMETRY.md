# Baseline resource evidence

Requires the workload/configuration increment in #82. The collector reads Kubernetes and Prometheus, checks isolated database configuration without reading Secrets, and saves allowlisted images, resources, replicas, restarts and complete per-pod CPU/memory ranges. Missing telemetry is a failure, not zero usage. It never mutates the cluster.

This draft increment intentionally excludes prerequisite changes from its diff.
It cannot run independently before those PRs merge. Keep it draft, then sync
with `dev` and verify it again before requesting merge.

With the prerequisites present:

```bash
node --test tests/k6/baselines/telemetry.test.mjs
```

The prepared full integration snapshot passes the helper, orchestration and real-k6
checks; that is integration evidence, not a claim that this isolated draft passes
without its dependencies. No new runtime dependencies are added.
