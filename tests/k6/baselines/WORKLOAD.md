# Validated baseline workload

Requires the profile/helper foundation in PR #73. Validate account files, supported URLs, staging scope and isolated dataset metadata before load. The k6 workload performs health/session preflight and generates authenticated cart/login/profile traffic in the 80/10/10 mix. It does not collect telemetry or launch a baseline.

This draft increment intentionally excludes prerequisite changes from its diff.
It cannot run independently before those PRs merge. Keep it draft, then sync
with `dev` and verify it again before requesting merge.

With the prerequisites present:

```bash
node --test tests/k6/baselines/config.test.mjs
```

The prepared full integration snapshot passes the helper, orchestration and real-k6
checks; that is integration evidence, not a claim that this isolated draft passes
without its dependencies. No new runtime dependencies are added.
