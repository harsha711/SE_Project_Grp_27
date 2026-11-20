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
