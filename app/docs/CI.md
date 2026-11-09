# Continuous integration

## Branch and pull request workflow

Create feature branches from the latest `dev` and open pull requests back into
`dev`. For this phase, Adit's branch is `ashah45/ci-release-triggers`.
Changes go through PR review; the team will enable branch protection after the
required check names have been verified on GitHub.

All three quality workflows run on:

| Event | Branches |
| --- | --- |
| Push | `dev`, `main`, `release-*` |
| Pull request opened, updated, or reopened | Target branch `dev`, `main`, `release-*` |

For pull requests, the filter matches the **target** branch, not the feature
branch. Pushing a feature branch alone does not run CI; open a PR targeting
`dev`. There are no path filters, so documentation-only PRs also report checks.

Use release names such as `release-0.2.0`. The historical `release/v0.1.0` name
does not match `release-*`. These workflows validate code; image publishing,
staging deployment, and production blue-green release orchestration are separate
work owned by Sailesh and Harsha.

## Checks required before merge

Keep these workflow and job names stable so branch protection can require them.
Confirm the exact check names shown on a successful PR before enabling protection.

| Workflow | Job ID | Gates |
| --- | --- | --- |
| Backend CI | `backend-test` | Locked dependency installation, runtime dependency audit, ESLint, Jest unit/integration tests |
| Frontend CI | `frontend-test` | Locked dependency installation, runtime dependency audit, ESLint, Jest, production Next.js build |
| Static Analysis | `semgrep` | JavaScript, TypeScript, Node.js and secret scanning; findings appear as error annotations |

Runtime dependency audits fail on high or critical vulnerabilities. Jest fails
if no tests are found. Jobs have a 30-minute timeout and read-only repository
token permissions. New runs supersede older runs for the same workflow/ref.
Backend jobs also share a repository-wide concurrency group because they use
the same test database; at most one backend job runs at a time. The job uses
`queue: max` with `cancel-in-progress: false`, allowing up to 100 pending jobs
instead of replacing another PR's waiting check. Jobs beyond that queue capacity
are canceled by GitHub. Per-ref workflow cancellation still supersedes obsolete
commits from the same PR. Review checks on the latest commit before merging.
All backend jobs must use that group to participate in the lock. After this
workflow merges into `dev`, update older feature branches before relying on
serialization across their PRs.

## Runner and secrets

GitHub-hosted runners are disabled for this repository. Harsha owns registering
the Linux self-hosted VCL runner and documenting re-registration after a VCL
reservation expires. A queued job needs an online runner carrying the
`self-hosted` label; changing workflow triggers does not provision one.

The runner needs Node.js 20 support through `actions/setup-node`, npm, Python 3
with `venv`, curl, SHA-256 verification tools, and outbound access to GitHub,
npm, the pinned Semgrep dependencies/rule registry, and the Atlas test database.
Atlas network access must allow the runner's current address.

The repo admin must configure:

| Repository secret | Use |
| --- | --- |
| `MONGODB_URI_TEST` | Required MongoDB URI whose database path is exactly `/howl2go-test`, with any connection options in its query string |
| `JWT_SECRET`, `JWT_REFRESH_SECRET`, `SESSION_SECRET` | Optional for CI; explicit CI-only fallback values are supplied when absent |

Backend tests delete users and carts. They must use an isolated test database,
never staging or production data. The workflow rejects missing/malformed URIs
and database paths other than `/howl2go-test` before starting Jest. Credentials
are passed through the test step environment, not written to a `.env` file.
Do not manually run another suite against this shared database during CI.

The VCL runner lacks AVX for the MongoDB binaries used by
`mongodb-memory-server`, so CI uses Atlas. An AVX-capable local machine, or a
supported Apple Silicon machine, can use the temporary database mode below.

`GROQ_API_KEY` is **not required or injected** for ordinary CI. Groq-dependent
logic uses mocks, including error responses. Live provider verification is an
explicit, separate command and is not a required PR check.

The food route validation/error suite also uses an in-memory session store,
so it can run without MongoDB. Cart and food data integration suites retain
the real database/session-store coverage.

A successful check on one VCL VM does not establish connectivity on another.
Validate the dedicated `csc519` runner separately: Atlas must accept that VM's
current outbound IP, and its DNS/network access must reach the cluster. The
queue prevents concurrent test-data changes; it does not repair connectivity.

Pull requests use `pull_request`, not `pull_request_target`. Fork/Dependabot PRs
do not normally receive repository secrets, so the Atlas-backed backend check
cannot pass there without an approved, separate test-environment arrangement.
Do not bypass this restriction by running untrusted code with privileged secrets
on the shared self-hosted runner.

## Local verification

Use Node.js 20 to match CI. From the repository root:

```bash
# Install root tooling used by the pre-commit hook.
npm ci

# Backend: temporary local MongoDB, no Atlas or Groq credentials required.
cd app/Howl2Go_backend
npm ci
npm run lint
USE_MEMORY_DB=true \
  NODE_ENV=test \
  JWT_SECRET=local-test-jwt-secret-not-for-production \
  JWT_REFRESH_SECRET=local-test-refresh-secret-not-for-production \
  SESSION_SECRET=local-test-session-secret-not-for-production \
  npm test -- --ci

# Frontend
cd ../Howl2Go_frontend
npm ci
npm run lint
npm test -- --ci --runInBand
npm run build
```

The temporary MongoDB mode may download a MongoDB binary on its first run.
To reproduce CI audits, run `npm audit --omit=dev --audit-level=high` from each
application directory. Audit results can change when new advisories are published.

If available, run `actionlint` from the repository root to validate workflows.
Version 1.7.12 does not yet recognize GitHub's documented `concurrency.queue`
property ([upstream issue](https://github.com/rhysd/actionlint/issues/657)). Treat
that specific schema diagnostic as a tool limitation; keep `queue: max` so
waiting PR checks are not replaced. Validate the queue setting against
[GitHub's concurrency documentation](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency).

### Optional live Groq smoke test

From `app/Howl2Go_backend`, configure `GROQ_API_KEY` through a local ignored
`.env` file or the process environment, then run:

```bash
npm run test:live:groq
```

This contacts the real provider and can consume quota. It verifies that the
configured model returns usable nutritional criteria. It does not start the
application or connect to MongoDB. Missing credentials fail explicitly. Provider
outages, rate limits or model retirement can fail this check without indicating
a regression in the ordinary test suite.

## Phase 1 acceptance on GitHub

1. Open the feature PR into `dev`; verify all three checks run on its latest commit.
2. After integration, create/update a `release-*` branch through the team's PR process
   and verify all three push workflows run.
3. Verify a PR targeting that release branch also runs all three workflows.
4. Confirm missing test database configuration fails clearly and no Groq key is
   needed by the default suite.

Trigger definitions and local checks can be verified before pushing. Actual event
delivery, runner availability, repository secrets and successful checks must be
verified in GitHub after the user pushes and opens the PR.

References: [GitHub workflow syntax](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax),
[workflow concurrency](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency),
and [secure use](https://docs.github.com/en/actions/reference/security/secure-use).
