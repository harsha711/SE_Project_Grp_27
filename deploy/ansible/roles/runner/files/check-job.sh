#!/usr/bin/env bash
# Runs before every job on the deploy runner, which holds the cluster's kubeconfig. The `deploy` label alone would let
# any branch's workflow ask for this runner, so only the two deploy workflows, from the branches they deploy, run here.
repo="${GITHUB_REPOSITORY:-unset}"
case "${GITHUB_WORKFLOW_REF:-}" in
  "$repo/.github/workflows/production.yml@refs/heads/main") exit 0 ;;
  "$repo/.github/workflows/release-branch.yml@refs/heads/release/"*) exit 0 ;;
esac
echo "The deploy runner only runs production.yml from main and release-branch.yml from release/ branches, not '${GITHUB_WORKFLOW_REF:-}'." >&2
exit 1
