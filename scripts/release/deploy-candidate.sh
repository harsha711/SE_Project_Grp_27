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
[[ "$image" =~ ^[A-Za-z0-9][A-Za-z0-9._/:@-]*$ ]] || fail "image '$image' is not a valid image name"
# A node reuses an image it already has, so a shared tag like :dev can run other code than the
# version label says, and a restarted slot can pick up new code, which breaks rollback.
case "${image##*/}" in
  *@sha256:*) ;;
  *:dev | *:latest) fail "image '$image' uses a shared tag. Deploy an image tagged with its commit SHA (build-images.sh)" ;;
  *: | *:*:*) fail "image '$image' is not a valid image name" ;;
  *:*) ;;
  *) fail "image '$image' has no tag. Deploy an image tagged with its commit SHA (build-images.sh)" ;;
esac

lock_production "$namespace"

live="$(active_slot "$component" "$namespace")"
candidate="$(other_slot "$live")"
live_version="$(slot_version "$component" "$live" "$namespace")"
live_image="$(slot_image "$component" "$live" "$namespace")"
# The candidate runs as many pods as the live slot, so it's tested at the size it will serve at,
# and an idle slot scaled to 0 after a rejection comes back up
replicas="$(slot_replicas "$component" "$live" "$namespace")"
[[ "$replicas" =~ ^[1-9][0-9]*$ ]] || fail "could not read how many pods $component-$live runs (got '$replicas')"

# Re-running after a switch must not overwrite the rollback copy in the idle slot
if [ "$live_version" = "$version" ] && [ "$live_image" = "$image" ]; then
  set_service_slot "$component-preview" "$namespace" "$candidate"
  log "$component $version is already live on $live, nothing to do"
  exit 0
fi
# A version and its image stay a pair, so the version label always says which code runs
[ "$live_image" != "$image" ] || fail "$image is already live on $live as version $live_version, not $version"
[ "$live_version" != "$version" ] || fail "version $version is already live on $live with $live_image, not $image"

pods="$replicas replicas"; [ "$replicas" != 1 ] || pods="1 replica"
log "$component is live on $live, deploying $version to $candidate with $pods"

# The idle slot is about to change, so clear the notes first. If anything below fails,
# switch and rollback refuse to send users there.
kubectl patch service "$component" -n "$namespace" \
  -p "{\"metadata\":{\"annotations\":{\"$CANDIDATE_SLOT_ANNOTATION\":null,\"$PREVIOUS_SLOT_ANNOTATION\":null}}}" >/dev/null

kubectl patch deployment "$component-$candidate" -n "$namespace" \
  -p "{\"spec\":{\"replicas\":$replicas,\"template\":{\"metadata\":{\"labels\":{\"version\":\"$version\"}},\"spec\":{\"imagePullSecrets\":[{\"name\":\"$PULL_SECRET\"}],\"containers\":[{\"name\":\"$component\",\"image\":\"$image\"}]}}}}" >/dev/null

if ! kubectl rollout status deployment "$component-$candidate" -n "$namespace" --timeout="$ROLLOUT_TIMEOUT"; then
  fail "$component-$candidate did not become ready. Users are still on $live"
fi
slot_ready "$component" "$candidate" "$namespace" \
  || fail "$component-$candidate has no ready pod. Users are still on $live"

set_service_slot "$component-preview" "$namespace" "$candidate"

kubectl patch service "$component" -n "$namespace" \
  -p "{\"metadata\":{\"annotations\":{\"$CANDIDATE_SLOT_ANNOTATION\":\"$candidate\"}}}" >/dev/null

log "$component-preview now points at $candidate ($version)"
