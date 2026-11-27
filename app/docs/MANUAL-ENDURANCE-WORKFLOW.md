# Manual capacity and endurance workflow

Requires the reviewed [dedicated endurance controller](ENDURANCE.md).

## Manual GitHub entry point

`manual-endurance.yml` runs through `workflow_dispatch`. The default
`plan-only` option prints the protocol on an ordinary CI runner. Dedicated
staging execution additionally requires a `dev`/`main` ref,
`PERFORMANCE_EXPERIMENTS=on`, a runner labelled `performance`, and the
`staging-performance` environment. Its deployment policies permit only branches
`dev` and `main`. The current repository plan does not provide required-reviewer
approval for this environment, and administrator bypass is enabled. These branch
restrictions do not provide per-run approval.

`PERFORMANCE_EXPERIMENTS` must remain unset/off outside an explicitly agreed
execution window. While it is on, repository writers can dispatch execution
without an environment approval prompt. The owner coordinates that window,
enables the switch only after setup verification, and disables it afterwards,
including after failure or cancellation. Disabling the switch prevents future
executions; it does not stop an already running study. Use the cancellation path
and verify restoration for an active run. This manual agreement is an operating
control, not enforced GitHub reviewer approval.

The job runs the operator-installed unprivileged `endurance-client.py` at
`/usr/local/libexec/howl2go-endurance-client` and checks out no caller code.
The client writes one heartbeat per second through stdin to the sudo launcher.
Lost input or 20 seconds without a heartbeat triggers root-owned restoration,
independent of runner signal permissions and its force-kill timeout. A host flock
stays held through cleanup and export, preventing a later job from overlapping.
A cancelled Actions job may end before restoration finishes; its upload may be
skipped, but root cleanup continues and its unique export remains on the host.
Never interpret a cancelled job or a missing artifact as successful cleanup.

The job checks out no caller code. Its only privileged invocation is the fixed,
argument-free `/usr/local/libexec/howl2go-endurance`, installed from the reviewed
`scripts/performance/endurance-launcher.sh`. A dedicated unprivileged runner may
receive only that exact empty-argument sudo permission; do not grant shell,
Python, Docker or general kubectl sudo. Runner registration, environment settings
and that permission are owner actions, not performed by the workflow.

The operator installs a clean reviewed checkout, with a real `.git` directory,
at `/opt/howl2go-performance/trusted`; no runner can write it or its Git metadata.
Remove Git remotes/credentials and exclude private/local files. Install the
private configuration/accounts/metadata/reference under
`/var/lib/howl2go-performance/private` (directories 0700, files 0600, all root-owned).
The configuration's PATH must select operator-installed verified Node/k6 tools.
Create the reviewed code checksum list as root from that trusted checkout:

```bash
git ls-files -z scripts/performance tests/k6/baselines package.json .gitignore |
  xargs -0 sha256sum > /opt/howl2go-performance/trusted.sha256
```

The launcher rejects non-root/writable/symlinked code/configuration, validates the
checksums and uses fixed private paths. Only sanitized output is made readable
under `/var/lib/howl2go-performance/public`; private jobs/config remain restricted.
The launcher returns only its completed sanitized export directory on stdout;
controller diagnostics stay in the private jobs directory. The workflow uploads
only that receipt path and skips upload when a refusal produced no receipt.
It never falls back to earlier exports. Workflow artifacts expire after two days.
GitHub makes manual dispatch available after the workflow reaches the default
branch.

## Native acceptance

The [dedicated endurance evidence](../../docs/evidence/endurance/2026-11-22-endurance.md)
records execution through the installed fixed launcher: matched replica comparisons,
HPA, spike, post-spike control and a healthy full two-hour soak. It also retains
unqualified-reference refusal, interrupted-controller restoration and independent
verification that an unexpected launcher argument exits before creating a job.
Linux contracts verify that launcher cancellation waits for cleanup before
export.

## Cancellation proof

Run `python3 scripts/performance/prove-sudo-cancellation.py` as an unprivileged
operator with existing sudo on a disposable Linux VM. It creates only temporary
root-owned sleeping controller/exporter surrogates, kills the unprivileged client
with SIGKILL, verifies root restoration and a single export, and removes fixtures.
It creates no users, sudoers entries, services or Kubernetes resources. The
surrogate is bounded to 35 seconds even if the test fails. Never run it on a
production host.

The [native lifecycle receipt](../../docs/evidence/endurance/2026-11-23-launcher-lifecycle.json)
records sudo-boundary cancellation and Linux permission/overlap regressions.

## Runner and environment setup

Register the dedicated restricted runner identity using
`--no-default-labels --labels performance`. The measurement job selects only
`performance`, so removing default labels must not prevent it from matching.
This keeps ordinary jobs targeting `self-hosted` away from that runner. The plan
job can continue using a normal CI runner. Keep the environment's `dev`/`main`
branch restrictions and enable the repository variable only for the agreed window.
Keep the performance execution identity separate from any general Docker-enabled
CI account: Docker group access is root-equivalent and defeats the restricted
sudo boundary. The runner label controls scheduling. The restricted account,
immutable controller, fixed sudo command and staging-only connectivity limit
execution. Record the installed controller commit and checksums with results.

## Recorded Actions acceptance

The dedicated measurement job and installed controller were exercised during
#273's pre-merge acceptance window:

- [Healthy study](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/45698848015)
  completed the two-hour soak and verified restoration.
- [Deliberate refusal](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/45732778034)
  skipped the artifact upload and preserved the earlier export.
- [Active cancellation](https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/actions/runs/45732842441)
  restored staging and blocked a second invocation during cleanup.

The owner closed the temporary acceptance window and removed its execution
settings. Future runs use manual dispatch.
