# HOWL2GO k6 smoke tests

This Phase 2 suite gives staging and release automation a reusable HTTP smoke
command. It uses one virtual user for one minute by default, with a one-second
pause between iterations. It does not inject faults or establish a performance
baseline. Load, stress, spike, soak and recovery experiments come in later phases.

## Prerequisites

- Node.js 20 and k6 on the machine executing the command. Tested with k6 **2.3.0**;
  use that version for reproducible team/runner setup. Download binaries from the
  [official release](https://github.com/grafana/k6/releases/tag/v2.3.0) and verify
  the published checksum. `K6_BIN` can point at a binary outside `PATH`.
- Reachable frontend/backend targets. Kubernetes Service names are only reachable
  from inside the cluster; use an in-cluster runner, ingress, or port-forwarding.
- Backend checks require the agreed `/api/health/live` and `/api/health/ready`
  endpoints, plus a dedicated account in the target database.

The health endpoints and application CI workflows are present on `dev`. Missing
probes intentionally fail the smoke check: verify that the deployed backend
includes those endpoints and that readiness succeeds before running smoke tests.

## Provision an account through the staging API

For the default staging database (`howl2go`), use normal application registration
instead of direct database access. Provide a dedicated `TEST_EMAIL` and
`TEST_PASSWORD` in the environment, confirm the backend URL with the platform
owner, then explicitly acknowledge the staging target:

```bash
TARGET_ENV=staging BACKEND_URL=http://localhost:4000 \
  npm run seed:smoke:api -- --confirm-staging
```

Use the actual reachable backend root; localhost requires a working forward.
Both `TARGET_ENV=staging` and `--confirm-staging` are required. They are operator
assertions, not automatic proof that a URL reaches the staging namespace. The
command refuses production mode, malformed inputs, redirects and an unready
backend before registration. It verifies an existing normal-user account or
registers one, logs in and checks its active profile. Different credentials never
reset an existing account. Administrator accounts are refused. Requests have a
10-second timeout; credentials and tokens are never printed. Normal login writes
still occur. A registration followed by failed verification can leave the new
account in place; retry with the same credentials rather than deleting data.

This command needs Node.js 20+, no MongoDB connection string or backend package
installation. It provisions through the application configured for the selected staging
backend. Never use this command for production or treat it as a baseline
dataset preparation tool.

The smoke scenario does not register users, change passwords, add/remove cart
items, place orders or call Groq. Normal login updates `lastLogin`, and a cart
GET may create a session cart. These ordinary application writes also happen
when running against a production preview. Never provision fixtures in production;
have its owner supply an existing dedicated smoke account.

## Supported targets and execution policy

PR CI runs only the local tooling contract tests when relevant paths change.
The smoke check itself is intended to run after staging deployments and as the
first release-gate step. Production use is limited to the inactive blue/green
slot with an existing dedicated account; do not target the live production
Service. Deployment and release wiring belongs to the release-gate follow-up,
not this increment. Local targets below are fixtures or developer instances.

## Run locally or against staging

From the repository root, with the account credentials already in the environment:

```bash
TARGET_ENV=local \
FRONTEND_URL=http://localhost:3000 \
BACKEND_URL=http://localhost:4000 \
npm run smoke
```

Use `TARGET_ENV=staging` for staging runs. This value labels the report; it does
not verify which namespace a URL reaches. Check your target URLs before running.
The wrapper prints the report path and preserves k6's nonzero exit status.

For an ingress that routes both frontend pages and the **raw backend API**:

```bash
TARGET_ENV=staging BASE_URL=https://staging.example.com npm run smoke
```

An explicit `FRONTEND_URL` or `BACKEND_URL` overrides `BASE_URL` for that
component. Supply application roots, not URLs ending in `/api`.

**With frontend-only ingress, staging smoke runs need a separate `BACKEND_URL`.**
Both `deploy/staging/ingress.yaml` and `deploy/production/ingress.yaml` route `/`
to a frontend Service. Their current routing does not expose the raw backend API;
use an in-cluster backend Service URL or a separate backend port-forward. Do not
route all of `/api` to Express: Next.js owns `/api/auth/*` and
`/api/food/recommend`. Shared `BASE_URL` mode is an opt-in for an ingress that
explicitly routes `/api/health`, `/api/users` and `/api/cart` to the backend.
Coordinate any ingress changes with the platform owner.
A frontend preview currently calls the stable backend, so it cannot prove a
backend candidate works.

## Release-gate interface

Use the same scenario with one selected component:

```bash
# Frontend candidate: no account credentials or backend URL required.
COMPONENT=frontend TARGET_ENV=production \
BASE_URL=https://preview.example.com npm run smoke

# Backend candidate: point directly at its preview Service/forwarded endpoint.
COMPONENT=backend TARGET_ENV=production \
BACKEND_URL=http://backend-preview:4000 npm run smoke
```

Provide `TEST_EMAIL` and `TEST_PASSWORD` for backend/combined checks. URLs must
not contain credentials, query strings or fragments. Credentials are passed in
the process environment and request bodies/headers, never command-line arguments
constructed by the wrapper or summary metadata. Do not enable k6 HTTP debug
logging in a credentialed run.

| Variable | Default / meaning |
| --- | --- |
| `COMPONENT` | `all`; also accepts `frontend` or `backend` |
| `TARGET_ENV` | `staging`; also accepts `local` or `production`; report metadata only |
| `BASE_URL` | Shared application root, if routing supports both components |
| `FRONTEND_URL`, `BACKEND_URL` | Selected component roots; override `BASE_URL` |
| `TEST_EMAIL`, `TEST_PASSWORD` | Required pre-provisioned account for backend checks |
| `SMOKE_DURATION` | `1m`; positive integer with `ms`, `s` or `m` |
| `HTTP_TIMEOUT` | `5s` per request; same duration syntax |
| `APP_VERSION`, `GIT_SHA` | Report metadata; Git SHA defaults to the checked-out commit |
| `OUTPUT_DIR` | `artifacts/k6`; wrapper creates a fresh run subdirectory |
| `SMOKE_RUN_ID` | Generated timestamp/PID; optional unique identifier starting with a letter/digit |
| `K6_BIN` | `k6`; optional executable path |

`APP_VERSION` records the supplied candidate version; it does not verify the
running image. The release controller must verify candidate version/routing.
Do not change thresholds to make a failing candidate pass. Recalibrate them
against measured environment-specific baselines in Phase 3.

## Checks and failure thresholds

| Target | Functional assertions |
| --- | --- |
| Frontend `/` | HTTP 200, HTML content type, HOWL2GO page title |
| `/api/health/live` | HTTP 200 and JSON `status: ok` |
| `/api/health/ready` | HTTP 200 and JSON `status: ready` |
| `/api/users/login` | HTTP 200, successful JSON, token and matching account identity |
| `/api/users/profile` | HTTP 200, same account ID/email, active account |
| `/api/cart` twice | HTTP 200, valid items/totals, authenticated owner, stable cart ID within the session |

Every selected endpoint must be exercised, all functional checks must pass, no
HTTP requests may fail, and at least one complete successful iteration is required.
Redirects are not followed. Frontend page p95 must be below **500 ms**; backend
core p95 below **300 ms**; login p95 must be below **1 second**. Health probes
and login are excluded from core latency, matching the separate password-route
objective in the [SLO definitions](../../monitoring/SLO.md). These
are smoke guards, not proof of an SLO: low sample counts do not establish capacity
or the five-minute Prometheus release window.

Earlier local real-application validation passed functional checks but failed the
former combined backend latency guard: p95 was approximately 461 ms with login
included. Login took approximately 450 ms locally because of password hashing.
The current guards follow the separate core/password-route objectives; the old
combined result cannot prove that either new guard passes. Retain fresh
component-level results from the actual target before promotion. No hashing
settings or core latency threshold have been weakened.

The scenario uses HTTP requests, not a browser. It does not test JavaScript
hydration, browser cookie/CORS policy, TLS configuration end to end, assets, or
the frontend-to-backend auth proxy. Add browser coverage separately if needed.

## Report and exit contract

`artifacts/k6/<run-id>/summary.json` contains schema version, test/run identity,
environment, component, supplied version/source commit, sanitized targets,
duration, aggregate k6 metrics, every expected threshold, `passed` and `exit_code`.
It excludes account credentials, authorization tokens and response bodies.

The gate must require **both** exit code zero and `passed: true` in the fresh
run's report. Nonzero k6 statuses are preserved. Configuration/startup failures
produce a failed report when the output directory is writable. Existing run IDs
are rejected to avoid using stale reports. A process returning zero without
measurements also fails. The wrapper forces thresholds and summary generation
on; use it rather than bypassing its checks with a direct k6 invocation.

Generated reports are Git-ignored. Upload the run directory as an artifact with
an `always()` condition when the release controller integrates the gate. Staging
automation and production promotion/rollback are not added by this phase.

## Validate the tooling

```bash
npm ci --prefix app/Howl2Go_backend
npm run lint:smoke
npm run lint --prefix app/Howl2Go_backend
npm run test:smoke
```

The Node tests run the **real k6 binary** against local HTTP contract fixtures.
They verify healthy combined/component runs, response-body failures, missing
probes, readiness failure, authentication, session loss, redirects, latency,
timeouts, unreachable services, secret redaction and missing measurements.
They also check that inherited threshold-disable settings cannot bypass checks.
These tests require k6 but do not require a cluster, MongoDB, Groq or real credentials.
Node-only API provisioning tests also verify refused inputs, readiness, normal
account creation/reuse, incorrect credentials, administrator refusal and redaction.

For the Node-only configuration and local API provisioning checks (no k6 needed):

```bash
npm run test:smoke:unit
```

Run the real-k6 contract scenarios separately with `npm run test:smoke:integration`.
That command and the full `test:smoke` suite require k6 to be provisioned on the
runner. The separate `smoke-tooling` CI job installs checksum-verified k6 2.3.0 and runs
all smoke contract tests against local fixtures, without staging access or test
account secrets. The backend/frontend app checks remain independent. Green
fixture checks do not establish a passing live candidate; release-gate wiring
remains separate work.

References: [k6 thresholds](https://grafana.com/docs/k6/latest/using-k6/thresholds/),
[cookie handling](https://grafana.com/docs/k6/latest/using-k6/cookies/), and
[custom summaries](https://grafana.com/docs/k6/latest/results-output/end-of-test/custom-summary/).
