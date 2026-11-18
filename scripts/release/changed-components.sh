#!/usr/bin/env bash
# Prints the components whose code differs between a commit and what is live, backend first, one per line.
# Compares with the live version's commit, not the previous commit on main, so a release that was rejected
# or rolled back is released again. A component is printed when its live version names no commit this
# repository knows, since then there's nothing safe to compare with.
# Usage: changed-components.sh <namespace> [commit]   (default HEAD; run inside the repository)
set -euo pipefail
source "$(dirname "$0")/helpers.sh"

(( $# >= 1 && $# <= 2 )) || fail "usage: changed-components.sh <namespace> [commit]"
namespace="$1"
commit="${2:-HEAD}"
[[ "$namespace" =~ ^[a-z0-9]([-a-z0-9]*[a-z0-9])?$ ]] || fail "namespace required, got '$namespace'"
[[ "$commit" != -* ]] || fail "commit must be a commit, branch or tag name, got '$commit'"
sha="$(git rev-parse --verify --quiet "$commit^{commit}")" || fail "'$commit' is not a commit in this repository"

for component in backend frontend; do
  live="$(active_slot "$component" "$namespace")" || fail "could not read the $component Service in $namespace"
  [ "$live" = blue ] || [ "$live" = green ] || fail "$component in $namespace doesn't point at a slot"
  version="$(slot_version "$component" "$live" "$namespace")" || fail "could not read $component-$live"
  # Versions end in the commit they were built from: 1.3.0-495ed83, or just 495ed83
  live_commit="${version##*-}"
  if ! [[ "$live_commit" =~ ^[0-9a-f]{7,40}$ ]] || ! git rev-parse --verify --quiet "$live_commit^{commit}" >/dev/null; then
    log "$component: live version '$version' names no known commit, releasing it" >&2
    echo "$component"
    continue
  fi
  if git diff --quiet "$live_commit" "$sha" -- ":(top)app/Howl2Go_$component"; then
    log "$component: no changes since the live $version" >&2
  else
    log "$component: changed since the live $version" >&2
    echo "$component"
  fi
done
