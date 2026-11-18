# Baseline traffic profiles and helpers

`profiles.json` defines four arrival-rate schedules. `config.mjs` provides pure
helpers for scenario allocation, duration/integer validation, expected traffic
counts and measurement summaries.

| Profile | Default schedule |
| --- | --- |
| `load` | 10 requests/second for 5 minutes |
| `stress` | Five 2-minute stages at 10, 20, 40, 80 and 10 requests/second |
| `spike` | 10 requests/second, a 1-second ramp to 100, then recovery to 10 |
| `soak` | 10 requests/second for 2 hours |

Planned staging execution policy: load, stress and spike run once per release
while `release/vX.Y.Z` is open, plus manual dispatch; soak runs by manual
dispatch or weekly. None of these profiles run per PR or against production.
This increment supplies helpers only and does not wire that scheduling. Local
fixture checks remain separate from qualified staging measurements.

`scenariosFor(profile, vusPerOperation)` allocates 80% of scheduled traffic to cart, 10% to
login and 10% to profile, with a fixed VU budget per operation. Achieved traffic
still needs to be checked in measured results; these proportions describe the
schedule. The operation names are a contract for subsequent HTTP workload code.
Use rate/target values that yield whole operation rates (multiples of 10 for this
mix). Invalid rates, durations and VU budgets are rejected; rates are not rounded.
Twenty VUs per operation reserve sixty VUs in total.

`measurement(data, scheduledSeconds)` maps k6 metrics into a summary with request
counts, failures, dropped iterations, latency percentiles and threshold outcomes.
It retains observed duration separately from the throughput denominator so later
validation can detect incomplete runs. An omitted dropped-iterations metric means
zero and a passing drop threshold. Explicit malformed drop evidence remains
unknown. Missing observed timing stays unknown, while the scheduled duration
retains the derived throughput. Downstream validation must reject incomplete
timing; this helper does not qualify a healthy baseline by itself.

Run the focused checks from the repository root, with Node.js 20 or later:

```bash
npm ci --ignore-scripts --prefix app/Howl2Go_backend
npm run lint:performance
npm run test:performance
```

Lint reuses the existing backend tooling. The performance CI workflow runs these
checks on the self-hosted runner for relevant changes and does not require
credentials or staging. Smoke and baseline tooling share this lint configuration
and a single root lint-staged entry.
This increment contains no HTTP workload, execution command, telemetry collector
or staging results.
