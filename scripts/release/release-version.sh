#!/usr/bin/env bash
# Prints the version label for a commit on main: X.Y.Z-<short sha> when the commit came from a merged
# release branch (release/vX.Y.Z or release-X.Y.Z), otherwise just the short sha.
# Usage: release-version.sh [commit]   (default HEAD; run inside the repository)
# Looks the merged PR up through the GitHub API with GITHUB_TOKEN and GITHUB_REPOSITORY, which Actions sets.
set -euo pipefail
source "$(dirname "$0")/helpers.sh"

[ "$#" -le 1 ] || fail "usage: release-version.sh [commit]"
commit="${1:-HEAD}"
[[ "$commit" != -* ]] || fail "commit must be a commit, branch or tag name, got '$commit'"
sha="$(git rev-parse --verify --quiet "$commit^{commit}")" || fail "'$commit' is not a commit in this repository"
short="${sha:0:7}"

release=""
if [ -n "${GITHUB_TOKEN:-}" ] && [ -n "${GITHUB_REPOSITORY:-}" ]; then
  # The token goes to curl through a config on stdin, so it never shows up in process arguments
  if pulls="$(printf 'header = "Authorization: Bearer %s"\n' "$GITHUB_TOKEN" | curl -fsS --config - \
      -H "Accept: application/vnd.github+json" "${GITHUB_API_URL:-https://api.github.com}/repos/$GITHUB_REPOSITORY/commits/$sha/pulls")"; then
    release="$(printf '%s' "$pulls" | grep -oE '"ref": *"release[-/]v?[0-9]+\.[0-9]+\.[0-9]+"' | head -1 | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' || true)"
  else
    log "could not ask GitHub which PR brought in $short, using the commit only" >&2
  fi
else
  log "GITHUB_TOKEN or GITHUB_REPOSITORY not set, using the commit only" >&2
fi

if [ -n "$release" ]; then
  echo "$release-$short"
else
  echo "$short"
fi
