# Baseline integration and staging evidence

Requires the complete #87, #82, #83, #84 and #85 sequence. Actual k6 HTTP fixtures and a production-mode backend with ephemeral MongoDB validate the pipeline. Their local results remain separate from the retained three-run VCL measurement. See the runbook and dated results.

This draft increment intentionally excludes prerequisite changes from its diff.
It cannot run independently before those PRs merge. Keep it draft, then sync
with `dev` and verify it again before requesting merge.

With the prerequisites present:

```bash
node --test tests/k6/baselines/workload.integration.test.mjs
```

The prepared full integration snapshot passes the helper, orchestration and real-k6
checks; that is integration evidence, not a claim that this isolated draft passes
without its dependencies. No new runtime dependencies are added.
