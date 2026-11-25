# Continuous integration

## Branch and pull request workflow

Create feature branches from the current integration branch and open pull
requests back into it. Changes go through PR review; enable branch protection
after the required check names have been verified on GitHub.

The linked workflow files below are the source of truth for push and pull-request
triggers. Keep those triggers consistent across the quality workflows.
All three run on pushes to `main` and `dev`, and on every pull request whatever
its base branch, so a PR based on another feature branch also gets checks.

Pushing a feature branch alone does not run CI; open a PR. A push to a
`release/` branch runs the same checks through the release branch workflow
(below), so a release branch with an open PR is checked twice, once from the PR
and once from the push. Both runs are needed. A job can only wait for jobs in the
same workflow run (`needs:`), so the PR's checks can't hold back the release
branch workflow's build or staging deploy, and they test the PR's merge with
`main` rather than the release commit that is built and deployed. Skipping the
PR's checks for release branches with an `if:` doesn't work either: GitHub counts
a job skipped that way as passed, so `main`'s required checks would pass without
running. The second run costs about three minutes of runner time per release
push (backend-test 1.5 min, frontend-test 1.5 min and semgrep 10 s on #234's
release branch). `production.yml` runs only after the merge into `main`
(see [RELEASE.md](RELEASE.md)). There are no path filters, so documentation-only PRs
also report checks.

These workflows validate code. Image publishing, staging deployment, and
production blue-green release orchestration belong to the deployment workflows.

## Checks required before merge

Keep these workflow and job names stable so branch protection can require them.
Confirm the exact check names shown on a successful PR before enabling protection.

| Workflow | Job ID | Gates |
| --- | --- | --- |
| [Backend CI](../../.github/workflows/backend-ci.yml) | `backend-test` | Locked dependency installation, runtime dependency audit, ESLint, Jest unit/integration tests |
| [Frontend CI](../../.github/workflows/frontend-ci.yml) | `frontend-test` | Locked dependency installation, runtime dependency audit, ESLint, Jest, production Next.js build |
| [Static Analysis](../../.github/workflows/static-analysis.yml) | `semgrep` | JavaScript, TypeScript, Node.js and secret scanning; findings appear as error annotations |

Runtime dependency audits fail on high or critical vulnerabilities. Jest fails
if no tests are found. Jobs have a 30-minute timeout and read-only repository
token permissions. Concurrency groups use the PR number for pull requests, so
newer commits cancel that PR's older runs. Pushes to `main` and `dev` use the
branch and commit SHA, so every merge commit gets its own run, even when two
merges land close together or the same commit reaches both branches. Each
backend job gets its own MongoDB container and database, so
no job-level shared-database lock is needed.
Review checks on the latest commit before merging.

## Release branches

[Release branch](../../.github/workflows/release-branch.yml) runs on every push
to a `release/` branch. Each job starts only when the ones before it passed:

| Job | Runs on | Does |
| --- | --- | --- |
| `backend`, `frontend`, `static-analysis` | the CI runner | The three workflows above, called with `workflow_call`, on the release commit |
| `build` | the CI runner | `scripts/release/build-images.sh`: builds both images from the commit, scans them with Trivy and pushes them to GHCR, tagged with the commit's full SHA. A component whose files didn't change since the previous commit reuses that commit's image |
| `staging` | the cluster's runner (`deploy`) | Stores the GHCR login in the `ghcr-pull` Secret, then runs `deploy/staging/deploy.sh` with `IMAGE_REGISTRY`, so staging runs the images the build pushed. Then runs smoke and a five-minute, five-request/second backend SLI check using the shared SLO policy; failed or incomplete evidence fails the job, with reports retained as artifacts |

The staging job has a 30-minute timeout, including deployment waits, smoke,
tool downloads and five minutes of SLI traffic plus bounded cleanup. The SLI
check requires all replicas declared by the Deployment to be ready and keeps
zero tolerance for dropped iterations. A Prometheus outage or missing/stale SLO
series blocks the staging job. Shared-cluster contention can invalidate the
measurement without proving an application regression; investigate and rerun.
The shared staging concurrency group retains one pending job across release
branches; a newer pending job can replace an older one.

`smoke-tooling` runs `npm run test:smoke`, whose `tests/k6/*.test.mjs` glob includes
the real-k6 staging SLI integration scenarios. `release-scripts` runs the Python
gate contracts when either release helpers, their SLO evaluator or the workload
changes.

The scan stops the build, and nothing is pushed, when either image has a
critical vulnerability with a fixed version. High ones are listed in the job
summary but don't stop it (see `scripts/release/README.md`). Trivy keeps its
vulnerability database, about 1.7 GB, in the `trivy-cache` Docker volume on the
CI runner, so that runner needs about 2 GB of free disk for it. One run per
branch at a time; a newer push waits instead of cancelling a deploy. GitHub
keeps one waiting run, so after several quick pushes only the newest is
checked, built and deployed.

The `staging` job needs:

| Setting | Kind | Used for |
| --- | --- | --- |
| `STAGING_RELEASES` | repository variable | `on` lets the job run. Anything else, or not set, skips it, so a release branch is still checked and built while the cluster or its runner is down |
| `staging` | environment | The job's environment. Limit its deployment branches to `release/*` |
| `GHCR_PULL_USER`, `GHCR_PULL_TOKEN` | secrets | A login with `read:packages`. The job fails without them, since staging can't pull the private images |
| `GROQ_API_KEY` | secret, optional | Stored in staging's `backend-secrets` by every deploy, to enable search. A different key replaces the stored one and restarts the backend; unset, the stored one stays. Keep it the same as the playbook's (`deploy/ansible/README.md`), or each puts its own back. Production's key comes only from the playbook |
| `SMOKE_TEST_EMAIL`, `SMOKE_TEST_PASSWORD` | secrets | The dedicated account the smoke check logs in with. The job registers it on a new staging database and only checks the login after that (`tests/k6/README.md`) |

Staging check reporting uses `RELEASE_CHECK_METRICS=true` and a publication
step after the SLI producer. Metrics and verdicts appear in the staging
release-check dashboard once the monitoring owner deploys/accepts the internal
receiver. Publication failure retains a receipt and warns without overwriting
the gate verdict. The dashboard currently contains SLI measurements and verdicts only; the
normal release workflow supplies no recovery or fault events.

The Ansible playbook sets up the cluster this job deploys to, and the job needs
nothing else from it: `deploy.sh` creates the namespace, MongoDB and
`backend-secrets` when they're missing. The playbook also deploys staging
itself, from images it builds on the VM, so whichever ran last decides what
staging runs. When the release branch is merged into
`main`, `build-images.sh` finds the branch's images through the merge commit's
parents and tags them with the merge commit's SHA instead of building again, so
production runs the image staging ran. The workflow that calls it on `main`
needs `fetch-depth: 2` in its checkout for that; with only the merge commit it
builds new images.

The cluster's runner runs code from the release branch with the cluster's
kubeconfig. The job runs only for `release/` branches, but that check, like the
environment's branch rule, only covers this workflow: a workflow file pushed to
any branch can ask for `runs-on: deploy`. That's acceptable only while the
repository is private and only collaborators can push to it.

## Runner and secrets

GitHub-hosted runners are disabled for this repository. The runner setup must
register a Linux self-hosted VCL runner and document re-registration after a VCL
reservation expires. A queued job needs an online runner carrying the
`self-hosted` label; changing workflow triggers does not provision one.

The runner needs Docker access, the `timeout` utility, the Node.js release in `.nvmrc` through `actions/setup-node`, npm, Python 3
with `venv`, curl, SHA-256 verification tools, and outbound access to GitHub,
npm, the pinned Semgrep dependencies/rule registry, and the MongoDB container registry.

Backend CI requires no repository secrets. These test secrets are optional:

| Repository secret | Use |
| --- | --- |
| `JWT_SECRET`, `JWT_REFRESH_SECRET`, `SESSION_SECRET` | Optional for CI; explicit CI-only fallback values are supplied when absent |

The `Start MongoDB` step creates a fresh `mongo:4.4.30` container for the run and
attempt, bound to `127.0.0.1` on a dynamically assigned port. It waits for a
successful ping and writes `MONGODB_URI` to `GITHUB_ENV`. The test step inherits
that URI; it must not override it with a repository secret or an empty value.
The `Stop MongoDB` step removes the container with `if: always()`, including
after failed tests.

Backend tests delete users and carts. They must use only the disposable
`howl2go-test` database, never staging or production data. The workflow rejects
missing/malformed URIs and database paths other than `/howl2go-test` before
starting Jest. Test credentials are supplied through the step environment,
not written to a `.env` file.

The runner CPU lacks AVX, which MongoDB 5.0+ requires, so CI uses the compatible
`mongo:4.4.30` container. An AVX-capable local machine, or a supported Apple Silicon
machine, can use the temporary database mode below.

Backend CI sets `MONGOMS_DISABLE_POSTINSTALL=true` only during `npm ci` to skip
the unused `mongodb-memory-server` binary download. Other npm lifecycle scripts
still run. Local installation and `USE_MEMORY_DB=true` retain their normal
behavior; the CI tests continue to use the throwaway Docker container.

`GROQ_API_KEY` is **not required or injected** for ordinary CI. Groq-dependent
logic uses mocks, including error responses. Live provider verification is an
explicit, separate command and is not a required PR check.

The food route validation/error suite also uses an in-memory session store,
so it can run without MongoDB. Cart and food data integration suites retain
the real database/session-store coverage.

A successful check on one VM does not validate every runner. Confirm Docker
permissions, container startup, local connectivity, and cleanup on the runner
used for the final checks. CI no longer depends on outbound database connections.

Pull requests use `pull_request`, not `pull_request_target`. Fork/Dependabot PRs
do not normally receive repository secrets, but backend tests can run with the
local container and CI-only fallback values. Repository/enterprise policy must
still allow the workflow to execute on an available self-hosted runner. Do not
give untrusted code privileged secrets or unrestricted access to the runner.

## Backend jobs failing before tests

`ENOSPC: no space left on device` during installation means the runner has run
out of filesystem capacity or inodes. A permission error on `/var/run/docker.sock`
at `Start MongoDB` means the runner process cannot access Docker. Neither failure
is a Jest test result. On the affected runner, check disk and inode availability:

```bash
df -h
df -i
```

The earlier ENOSPC incident came from anonymous MongoDB test volumes left by
container cleanup without `-v` ([#118](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/issues/118)).
[#119](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/pull/119) changed
cleanup to `docker rm -fv`; the install download was where the full disk showed
up, rather than the cause of all the retained data. Check finished CI containers
and dangling volumes first:

```bash
docker ps -a --filter name=mongo-ci-
docker volume ls --filter dangling=true
docker system df -v
```

Once no job is using them, finished `mongo-ci-*` containers and confirmed
leftover anonymous CI test volumes are disposable: remove the former with
`docker rm -fv <finished-ci-container>` and the latter with
`docker volume rm <leftover-ci-volume>`. A dangling volume is unattached; confirm
it belongs to the disposable CI database before removal. This cleanup, or
expanding storage if still needed, restores capacity.

Check `id` and `docker info` for the account running the Actions runner process.
An interactive login may have different group memberships. Configure Docker
access for that account without loosening socket permissions. The current
runner is a `run.sh` process maintained by a crontab watchdog, rather than a
system service. Let active jobs finish and restart the runner process through
its normal watchdog/startup procedure after a group change, so the new process
picks up the groups. After both prerequisites are restored, use
**Re-run failed jobs** on the affected Actions run. A rerun uses that run's
original workflow revision; the install fix must be present in a new revision
before it changes installation behavior on another branch.

## Local verification

Use the Node.js release in `.nvmrc` (22.23.5) to match CI and the images. From the repository root:

```bash
# Install root tooling used by the pre-commit hook.
npm ci

# Backend: temporary local MongoDB, no external database or Groq credentials required.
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

1. Open a feature PR into the integration branch; verify all three checks run on its latest commit.
2. After integration, push a release branch and open its PR into `main`; verify all three workflows
   run from the PR, and again from the release branch workflow.
3. Verify a PR targeting that release branch also runs all three workflows.
4. Confirm container startup publishes the local test URI, all checks run without
   repository secrets, and cleanup removes the container even when tests fail.

Trigger definitions and local checks can be verified before pushing. Actual event
delivery, runner availability, Docker startup/cleanup and successful checks must be
verified in GitHub after the user pushes and opens the PR.

References: [GitHub workflow syntax](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax),
[workflow concurrency](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency),
and [secure use](https://docs.github.com/en/actions/reference/security/secure-use).
