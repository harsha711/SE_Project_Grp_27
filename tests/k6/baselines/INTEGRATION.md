# Baseline integration and staging evidence

Requires the complete #87, #82, #83, #84 and #85 sequence. Actual k6 HTTP fixtures and a production-mode backend with ephemeral MongoDB validate the pipeline. Their local results remain separate from the retained three-run VCL measurement. See the runbook and dated results.

The telemetry, report and runner prerequisites are merged into `dev`. This
branch is synchronized with them; run the checks below before requesting merge.

With the prerequisites present:

```bash
node --test tests/k6/baselines/workload.integration.test.mjs
```

The synchronized branch passes 57 helper/orchestration tests, 10 real-k6 HTTP
integration checks, performance lint, and the production-mode backend integration
with three short local runs against ephemeral `howl2go-test` MongoDB. These local
checks do not count as VCL capacity or endurance measurements. No new runtime
dependencies are added.
