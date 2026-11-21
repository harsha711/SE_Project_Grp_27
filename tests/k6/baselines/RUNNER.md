# Repeated baseline execution

Requires #82, #83 and #84. This runner validates inputs and tool versions, supports a network-free plan, runs bounded warm-up/measurement/cooldown phases, checks stable conditions and preserves incomplete evidence. It stops its owned process on interruption and never changes staging configuration.

This draft increment intentionally excludes prerequisite changes from its diff.
It cannot run independently before those PRs merge. Keep it draft, then sync
with `dev` and verify it again before requesting merge.

With the prerequisites present:

```bash
node --test tests/k6/baselines/runner.test.mjs
```

The prepared full integration snapshot passes the helper, orchestration and real-k6
checks; that is integration evidence, not a claim that this isolated draft passes
without its dependencies. No new runtime dependencies are added.
