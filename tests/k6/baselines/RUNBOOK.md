# Performance baselines

One command runs a profile, repeats it, collects resource evidence, and writes JSON
and Markdown reports. It never deploys, scales, resets a database, creates users,
or runs against the production namespace.

## Current scope and prerequisites

The workload uses existing backend endpoints: cart reads (`GET /api/cart`), login
(`POST /api/users/login`), and profile reads (`GET /api/users/profile`). Scheduled
rates are 80%, 10%, and 10%, respectively. LLM calls and cart mutations are outside
this baseline. This is backend API performance, not browser rendering performance.

Use Node.js 20+ and **k6 v2.3.0**. The runner also accepts k6 1.8+ within the 1.x
series. It uses compact output and the standard custom-summary object; it does
not use the legacy mode removed in k6 v2. Unsupported versions are rejected
before execution. Install backend development dependencies with
`npm ci --prefix app/Howl2Go_backend` to reuse the repository's ESLint installation.
No new npm dependency is introduced.

VCL measurement requires a working staging cluster, staging test accounts/database,
an explicit kubectl context, and Prometheus with container CPU/memory metrics.
The staging manifests are in `deploy/staging/`, and the completed provisioning
implementation is in `deploy/ansible/`. The current staging manifests define two
backend replicas, two frontend replicas, and one MongoDB replica. Confirm the
running reservation and monitoring separately; the Ansible trial does not claim
that Prometheus was installed or performance baselines were collected.

Use [STAGING_HANDOFF.md](STAGING_HANDOFF.md) for the exact connection information
and read-only commands needed from the platform and monitoring owners.

Get these details from the staging and monitoring owners:

- A reachable **staging backend URL**, with `/api/health`, `/api/health/live`, and
  `/api/health/ready`. The ingress routes to the frontend, whose generic API proxy
  has been removed. Use direct backend Service access or a backend port-forward;
  the public frontend URL is not a backend API base URL.
- A kubectl context and read permission for HOWL2GO Pods and Deployments in
  **staging**. The runner always passes the context and namespace explicitly.
- The deployed version label, complete source commit SHA, and backend image
  reference. The version and image are checked against the running backend pods;
  `/api/health` must return the same version. The source commit is declared by the
  operator; it cannot be inferred from an arbitrary image tag.
- Dedicated active test accounts in **howl2go-staging**, the fixture revision, and
  node/VM capacity. Keep the account pool and dataset unchanged throughout a set.
- A reachable Prometheus URL exposing `container_cpu_usage_seconds_total` and
  `container_memory_working_set_bytes` for every measured pod. The existing
  monitoring stack installs the exporters; confirm the actual series are present.

Read-only readiness checks (replace the context):

```bash
kubectl --context STAGING_CONTEXT -n staging get pods,deployments,services \
  -l app.kubernetes.io/name=howl2go
```

If Prometheus is not directly reachable, the existing monitoring setup documents:

```bash
kubectl --context STAGING_CONTEXT -n monitoring port-forward \
  svc/monitoring-kube-prometheus-prometheus 9090:9090
```

See [monitoring setup](../../../monitoring/README.md) and
[SLO definitions](../../../monitoring/SLO.md). Confirm that the backend URL reaches
staging with the deployment owner; a URL string alone cannot prove its environment.

## Require a dedicated experiment deployment

The current default deployment uses database `howl2go`. These tests require an
explicit `howl2go-staging` URI and dedicated accounts; relabeling shared data in
metadata does not make it isolated. Do not change the database of an existing
shared staging backend to run a baseline. Its live Service and frontend would
then use a different set of accounts and carts.

Supported dedicated deployment is tracked in [the deployment prerequisite](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/issues/186)
and its [focused deployment PR](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/190).
This integration branch does not include that deployment implementation. Live
reproduction requires a reviewed dedicated VM setup that the deployment owner
has validated; the default shared-staging configuration fails the guard.

Before running load, confirm a dedicated VM with no production app workload,
a permanently configured isolated database, active normal-user fixture accounts,
matching image/version and working monitoring. Provision accounts using the
normal registration/fixture process and keep credentials in ignored private
files. The default baseline expects empty carts. Freeze the dataset, resources
and workload throughout the three-run set.

The runner verifies that every selected backend pod has an explicit isolated
`MONGODB_URI` matching metadata before warm-up or measured traffic. Only the
database name is retained in sanitized inventory; URI hosts, credentials and
query parameters are omitted. Inherited Secret URIs and shared databases are
rejected. Preserve these guards. A local non-Kubernetes run likewise requires
an isolated test/memory database.

After measurement, retain the reports and keep the dedicated deployment's
isolated configuration. The baseline runner does not own deployment or database
restoration. Historical result documents retain their original setup and cleanup
observations; they are not instructions to repeat an old database override.

## Configure once

Run from the repository root:

```bash
mkdir -p .secrets
cp tests/k6/baselines/.env.example .secrets/performance.env
cp tests/k6/baselines/users.example.json .secrets/performance-users.json
cp tests/k6/baselines/metadata.example.json .secrets/performance-metadata.json
chmod 600 .secrets/performance.env .secrets/performance-users.json \
  .secrets/performance-metadata.json
```

Edit these local files. Replace every placeholder, and set `dataset.users` to the
number of accounts in the users file. Use pre-provisioned accounts; the runner
does not register or modify account credentials. The current fixture is empty
carts, so `cart_items_per_user` is 0. That field checks total item quantity, not the
number of distinct menu entries.

Each k6 invocation logs in and prepares a stable session/cart per account before
measurement. Repeated cart reads must return the same cart ID and user ID. Setup
may create an empty cart; login writes last-login/session state as part of normal
application behavior. Keep this expected state growth and the warm-up policy the
same across experiments. No database cleanup or production data mutation is done
by this tool. A populated-cart fixture would need pre-provisioned stable sessions
before it can be measured by this workload.

## Run three healthy staging baselines

Load the non-secret connection settings and credential-file paths:

```bash
set -a
source .secrets/performance.env
set +a

# Validate files and inspect the plan without network access or output files.
npm run perf:baseline -- --plan

# Defaults: three five-minute load runs; 30s warm-up and 30s between repeats.
npm run perf:baseline
```

The runner checks Kubernetes inventory and metric availability before load. Each
repeat gets its own warm-up. Setup/warm-up requests are excluded from the core
latency, failure, and throughput counters. CPU/memory collection spans the k6
invocation, including its short setup and graceful completion periods; rate-based
CPU samples also look back one minute. The monitoring window is recorded.

Freeze images, replicas, resource requests/limits, node placement, account pool,
fixture revision, and generator host for the whole set. The runner detects pod,
image, resource, replica, account-file, and workload-source changes. It cannot
detect an external database edit that preserves the declared fixture metadata;
coordinate with the team so no other tests or deployments overlap the baseline.

For additional profiles, leave `PERF_DURATION` unset and run:

```bash
PERF_PROFILE=stress PERF_REPEATS=1 npm run perf:baseline
PERF_PROFILE=spike PERF_REPEATS=1 npm run perf:baseline
PERF_PROFILE=soak PERF_REPEATS=1 npm run perf:baseline
```

Stress and spike can overload staging. Arrange their run window with the team
and use the existing staging alert/game-day process. These commands never silence
alerts or change cluster resources themselves.

## Workload controls

| Setting | Default | Meaning |
| --- | --- | --- |
| `PERF_PLATFORM` | Required: `local` or `vcl` | VCL targets staging; local requires a loopback backend URL |
| `BACKEND_URL` | Required | API base URL; credentials/query strings/fragments are rejected |
| `PERF_PROFILE` | `load` | `load`, `stress`, `spike`, or `soak` |
| `PERF_RATE` | `10` | Base requests/s, a multiple of 10; scales every stage |
| `PERF_DURATION` | Profile default | Override load/soak duration only; 1s–24h |
| `PERF_REPEATS` | Load: 3; others: 1 | Independent measured runs, 1–10 |
| `PERF_VUS_PER_OPERATION` | `20` | Fixed preallocated/max VUs for each of three operations (60 total) |
| `PERF_WARMUP` | `30s` | Warm-up before every repeat, at 10 total requests/s; `0s` disables it |
| `PERF_COOLDOWN` | `30s` | Idle time between repeats; `0s` disables it |
| `HTTP_TIMEOUT` | `5s` | Per-request timeout |
| `PERF_SAMPLE_SECONDS` | `15` | Kubernetes/Prometheus sample interval, 1–60 seconds |
| `PERF_TELEMETRY` | VCL: `kubernetes`; local: `none` | Missing local usage is labeled unavailable; VCL cannot disable collection |
| `KUBE_CONTEXT` | Required with Kubernetes | Explicit context, always namespace `staging` |
| `PROMETHEUS_URL` | Required with Kubernetes | Query endpoint without credentials in the URL |
| `PERF_RUN_ID` | UTC timestamp + PID | Unique output ID; existing runs are never overwritten |
| `PERF_OUTPUT_DIR` | `artifacts/performance` | Platform separation is always appended |
| `K6_BIN` | `k6` | Optional executable path |

Profiles in [profiles.json](profiles.json):

| Profile | Default shape at base rate 10 req/s |
| --- | --- |
| Load | 10 req/s for 5 minutes; three repeats |
| Stress | Five 2-minute stages: 10 → 20 → 40 → 80 → 10 req/s |
| Spike | 10 req/s for 2m → 1s ramp to 100 → hold 2m → 1s recovery to 10 → hold 2m |
| Soak | 10 req/s for 2 hours |

Arrival-rate executors preserve the offered load when the server slows down.
VUs are allocated up front to reduce generator-side allocation noise. Insufficient
VUs or a slow server produce **dropped iterations**, which invalidate a healthy
baseline. Record this rather than raising VUs halfway through a repeat. Achieved
counts can vary slightly at scheduler boundaries; the report retains counts for
every operation, rather than claiming the completed traffic is exactly 80/10/10.

## Reports and interpretation

Each unique set writes:

```text
artifacts/performance/
  local/<run-id>/...       # Validation; never promoted to staging evidence
  vcl/<run-id>/
    plan.json             # Sanitized settings and dataset/deployment metadata
    run-1-warmup.json      # Separate warm-up measurements, if enabled
    run-1.json            # Measured core latency/counts/thresholds
    run-2.json
    run-3.json
    report.json           # All runs, Kubernetes samples, and Prometheus ranges
    report.md             # Human-readable results and resource summary
```

Per run: p50/p95/p99 milliseconds; completed measured request attempts; achieved req/s;
semantic/status failure count and rate; dropped iterations; and operation counts
and latency. Throughput divides completed measured requests by the scheduled
window or last completion time, whichever is longer, so graceful-stop requests
do not inflate the rate. Observed elapsed seconds are stored separately and used
to detect early completion. An omitted dropped-iterations counter consistently
means zero and a passing drop threshold; malformed evidence remains invalid.
Unknown observed timing is retained explicitly and cannot qualify a healthy run,
even when scheduled throughput can be calculated. Operation counts must cover the scheduled load, with
bounded scheduling tolerance; zero failures alone cannot qualify an underloaded
run. Timeouts, invalid 200 response bodies, 4xx, 5xx, and wrong
user/cart identity all count as failures. This is stricter than the server-side
availability SLI, which excludes most 4xx responses.

Kubernetes evidence covers backend, frontend, and database pods and includes
actual container images/image IDs, version labels,
requests/limits, node placement, desired/ready/available replicas, and restarts.
Prometheus retains per-pod CPU in cores and working-set memory in bytes over time,
plus min/mean/max summaries. Inventory is sanitized: environment values, Kubernetes
Secrets, account emails/passwords, cookies, and tokens are not stored in reports.
Metric gaps exceeding two sample intervals, missing pods/series, non-finite
values, unready pods, restarts, and deployment drift invalidate the evidence.

The report records the declared deployed commit separately from the Git commit
and SHA-256 of the workload code used by the generator, and records a dirty-tree
flag, k6 version, and generator hardware. Only VCL **load** sets with at least
three comparable healthy runs of at least five minutes receive
`qualified-staging-baseline`. This status validates the experiment and evidence;
it **does not certify the latency SLO** or update any SLO threshold automatically.
Cross-run quantile summaries are medians of individual run quantiles, not pooled
percentiles. Keep individual reports for meaningful comparisons.

Exit 0 means the configured repeats finished healthy and comparable; local or
short runs can return 0 with status `validation-only`. Exit 1 means invalid input,
missing tools/evidence, interruption, unhealthy traffic, or drift. A failed run
stops later repeats. An incomplete report is written before execution begins, so
an interrupted sequence cannot retain a success status. Choose a new run ID for
every retry. Preserve raw failures for investigation.

Reports, `.secrets/`, and test credential files are ignored by Git. Review and
attach sanitized reports to the issue, PR, or course submission manually. Do not
force-add credentials or present contract-fixture results as deployment evidence.

## Local verification

For a local application, set `PERF_PLATFORM=local`, `TARGET_ENV=local`, a loopback
`BACKEND_URL`, and metadata environment `local` / database `howl2go-test`. Run the
backend against an isolated memory database. Set the actual backend version,
source commit, and `backend_image` to a truthful local-process identifier when
there is no container. CPU/memory usage is marked unavailable without Kubernetes;
generator hardware is still recorded. Local records are useful for debugging the
runner, not for claiming VCL capacity.

```bash
npm run lint:performance
npm run test:performance
npm run test:performance:integration  # Requires k6; skips explicitly if unavailable
npm run test:performance:backend      # Real production-mode backend + ephemeral MongoDB
```

The integration suite runs real k6 against temporary local HTTP contracts. It
checks authentication, cookies, three-repeat reporting, failed status/body
contracts, and resource collection using isolated Kubernetes/Prometheus fixtures.
It does not contact a real staging cluster. Node unit/orchestration tests also
cover invalid input, missing/partial evidence, repeated output IDs, drift, and
resource sampling. The backend integration test additionally uses the actual app
with `NODE_ENV=production`, validates persistent cart sessions over HTTP, and
collects three short local runs. Its MongoDB instance is always ephemeral; it
never uses an existing application database. Clients, session stores, servers,
timers, and changed environment values are cleaned up. CI runs lint and the Node contract tests on the self-hosted
runner, with no staging traffic, MongoDB, or repository secrets.

Planned staging execution policy: load, stress and spike run once per release
while `release/vX.Y.Z` is open, plus manual dispatch; soak runs by dispatch or
weekly. Profiles never run per PR or against production. This command is manual;
release scheduling belongs to a follow-up. Local fixtures remain separate from
qualified staging evidence.
