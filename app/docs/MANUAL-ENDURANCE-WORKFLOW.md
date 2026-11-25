# Manual capacity and endurance workflow

Requires the reviewed [dedicated endurance controller](ENDURANCE.md).

## Manual GitHub entry point

`manual-endurance.yml` provides `workflow_dispatch` and a restricted pre-merge
acceptance trigger; it is not a release gate. `plan-only` is the default. Execution additionally requires a `dev`/`main`
ref, `PERFORMANCE_EXPERIMENTS=on`, a runner labelled `performance`, and the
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
It never falls back to earlier exports. Workflow artifacts expire after two days. Enabling this entry point and claiming
a real Actions run require owner activation and the workflow on the default branch;
native command acceptance must be distinguished from Actions execution.

## Native acceptance

The [dedicated endurance evidence](../../docs/evidence/endurance/2026-11-22-endurance.md)
records execution through the installed fixed launcher: matched replica comparisons,
HPA, spike, post-spike control and a healthy full two-hour soak. It also retains
unqualified-reference refusal, interrupted-controller restoration and independent
verification that an unexpected launcher argument exits before creating a job.
Linux contracts verify launcher cancellation waits for cleanup before export.
This validates the native entry point; repository-owner activation and an actual
Actions dispatch remain tracked separately in #61.

## Cancellation proof and remaining activation

Run `python3 scripts/performance/prove-sudo-cancellation.py` as an unprivileged
operator with existing sudo on a disposable Linux VM. It creates only temporary
root-owned sleeping controller/exporter surrogates, kills the unprivileged client
with SIGKILL, verifies root restoration and a single export, and removes fixtures.
It creates no users, sudoers entries, services or Kubernetes resources. The
surrogate is bounded to 35 seconds even if the test fails. Never run it on a
production host.

The [native lifecycle receipt](../../docs/evidence/endurance/2026-11-23-launcher-lifecycle.json)
records sudo-boundary cancellation and Linux permission/overlap regressions.
This does not claim another full endurance run or an Actions dispatch.
Only this workflow PR remains open; historical capacity, failed-spike and recovery
evidence stays with its implementation. The rollback-copy regression in #238
now passes against current dev (163 Linux release assertions).

Before activation, register the dedicated restricted runner identity using
`--no-default-labels --labels performance`. The measurement job selects only
`performance`, so removing default labels must not prevent it from matching.
This keeps ordinary jobs targeting `self-hosted` away from that runner. The plan
job can continue using a normal CI runner. Keep the environment's `dev`/`main`
branch restrictions and enable the repository variable only for the agreed window.
Keep the performance execution identity separate from any general Docker-enabled
CI account: Docker group access is root-equivalent and defeats the restricted
sudo boundary. Demonstrate healthy, refused and cancelled Actions executions,
then verify restoration and artifact provenance. Until those runs or an explicit
team-approved deferral to #61, this PR must remain draft.

## Pre-merge Actions acceptance

The new manual workflow cannot receive workflow_dispatch before it exists on the
default branch. For acceptance before merge, its `pull_request: labeled` trigger
requires all of: PR #273 in this repository (never a fork), the label
`endurance-acceptance`, the exact head commit in the owner-controlled variable
`PERFORMANCE_ACCEPTANCE_SHA`, and `PERFORMANCE_EXPERIMENTS=on`. It runs the same
measurement job and installed controller, with no repository checkout. Merely
pushing commits or applying a label with the switch off does not start a study.
Any new head requires the owner to review and update the pin.

The owner must temporarily add the exact branch policy `refs/pull/273/merge` to
`staging-performance`; do not allow all PR refs. Configure the pin and switch only
when the reviewed controller, runner, qualified baseline and staging are ready.
The operator removes/reapplies the label for healthy, refused and cancelled cases,
without changing the reviewed head or allowing overlapping experiments. After
evidence collection, disable the switch, remove the acceptance SHA and label, and
have the owner remove the temporary PR deployment policy. Normal dev/main dispatch
remains available after the workflow reaches the default branch. This trigger
provides actual pre-merge Actions evidence; it does not waive the real-run rule.

The concurrency group belongs only to the `measure` job. Label events that fail
the acceptance guards must not enter the experiment queue. The root-owned host
lock separately protects restoration even after a cancelled Actions job ends.

The SHA pin prevents accidental execution of an unreviewed head; it does not
constrain a malicious writer who can change PR workflow code. Likewise, a runner
label is scheduling metadata, not an access boundary. The actual boundary is the
restricted execution account, immutable operator-installed controller, fixed sudo
command and staging-only connectivity. Results must include the installed
controller commit/checksums, not just the workflow head.

Keep the accepted head unchanged while collecting evidence and merging this PR.
Remove the temporary PR-only trigger and its conditions in a small subsequent
implementation PR, with its own issue and checks. This preserves the link between
the tested workflow head and the evidence instead of deleting the trigger before
merge and presenting an untested head as identical. Disable the switch and remove
the temporary policy/pin/label immediately after the acceptance window; do not
wait for that follow-up. Deregister the temporary runner after cleanup.
