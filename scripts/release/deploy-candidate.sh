#!/usr/bin/env bash
# Deploys a new version to the inactive slot and points the preview Service at it.
# Users stay on the live slot. Safe to re-run: if this version is already live, it does nothing.
# Usage: deploy-candidate.sh <component> <image> <version> <namespace>
set -euo pipefail
source "$(dirname "$0")/helpers.sh"

[ "$#" -eq 4 ] || fail "usage: deploy-candidate.sh <component> <image> <version> <namespace>"
component="$1"
image="$2"
version="$3"
namespace="$4"
require_component "$component"

# The version becomes a pod label, so it must be a valid label value. Checked before anything changes.
[[ "$version" =~ ^[A-Za-z0-9]([A-Za-z0-9._-]{0,61}[A-Za-z0-9])?$ ]] \
  || fail "version '$version' is not a valid label value (letters, digits, '.', '_', '-', at most 63)"

live="$(active_slot "$component" "$namespace")"
candidate="$(other_slot "$live")"

# Re-running after a switch must not overwrite the rollback copy in the idle slot
if [ "$(slot_version "$component" "$live" "$namespace")" = "$version" ] \
  && [ "$(slot_image "$component" "$live" "$namespace")" = "$image" ]; then
  set_service_slot "$component-preview" "$namespace" "$candidate"
  log "$component $version is already live on $live, nothing to do"
  exit 0
fi

log "$component is live on $live, deploying $version to $candidate"

# The idle slot is about to change, so clear the notes first. If anything below fails,
# switch and rollback refuse to send users there.
kubectl patch service "$component" -n "$namespace" \
  -p "{\"metadata\":{\"annotations\":{\"$CANDIDATE_SLOT_ANNOTATION\":null,\"$PREVIOUS_SLOT_ANNOTATION\":null}}}" >/dev/null

kubectl patch deployment "$component-$candidate" -n "$namespace" \
  -p "{\"spec\":{\"template\":{\"metadata\":{\"labels\":{\"version\":\"$version\"}},\"spec\":{\"containers\":[{\"name\":\"$component\",\"image\":\"$image\"}]}}}}" >/dev/null

if ! kubectl rollout status deployment "$component-$candidate" -n "$namespace" --timeout="$ROLLOUT_TIMEOUT"; then
  fail "$component-$candidate did not become ready. Users are still on $live"
fi
slot_ready "$component" "$candidate" "$namespace" \
  || fail "$component-$candidate has no ready pod. Users are still on $live"

set_service_slot "$component-preview" "$namespace" "$candidate"

kubectl patch service "$component" -n "$namespace" \
  -p "{\"metadata\":{\"annotations\":{\"$CANDIDATE_SLOT_ANNOTATION\":\"$candidate\"}}}" >/dev/null

log "$component-preview now points at $candidate ($version)"
