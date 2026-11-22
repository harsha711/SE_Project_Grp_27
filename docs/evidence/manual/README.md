# Retained manual experiment evidence

These reports and archives are byte-identical copies of previously published
manual staging measurements. `manifest.json` binds each file to its original
commit/path and SHA-256. They do not establish that the current release gate ran,
and their old controller and experiment assumptions must not be used as current
shared-staging instructions.

The small release gate replaces the unmerged executor/observer/controller stack
for automated one-pod recovery. The broader fault experiments remain historical
evidence. Their source commits stay accessible when the superseded PRs close;
closing a draft does not mean its deferred runtime integration was completed.

Current bounded-gate acceptance is recorded separately under
`docs/evidence/staging-checks/`.

All retained manual evidence is collected here. The operator guide is
[`app/docs/CAPACITY.md`](../../../app/docs/CAPACITY.md). Historical reports
remain byte-identical, including their original `app/docs/performance/` command
paths; when inspecting an archive now, use its path under `docs/evidence/manual/`.
Those old commands do not replace current installation or acceptance instructions.

- [Local-controller capacity and HPA measurements](STAGING-LOCAL-VALIDATION-2026-11-18.md)
- [Reference baseline measurements](STAGING-VALIDATION-2026-11-18.md)
- [Earlier manual fault measurements](STAGING-MANUAL-VALIDATION-2026-11-18.md)

The broader archives stay here to preserve published evidence without a separate
documentation PR. They are historical provenance, not current capacity acceptance.
