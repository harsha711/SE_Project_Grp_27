#!/usr/bin/env bash
# Moves users to the candidate slot. Safe to re-run: if the candidate is already live, it does nothing.
# Usage: switch-slot.sh <component> <namespace>
set -euo pipefail
source "$(dirname "$0")/helpers.sh"

[ "$#" -eq 2 ] || fail "usage: switch-slot.sh <component> <namespace>"
component="$1"
namespace="$2"
require_component "$component"

live="$(active_slot "$component" "$namespace")"
candidate="$(service_annotation "$component" "$namespace" "$CANDIDATE_SLOT_ANNOTATION")"
[ -n "$candidate" ] || fail "no candidate recorded for $component. Run deploy-candidate.sh first"

if [ "$live" = "$candidate" ]; then
  set_service_slot "$component-preview" "$namespace" "$(other_slot "$live")"
  log "$component is already live on $candidate, nothing to do"
  exit 0
fi

kubectl rollout status deployment "$component-$candidate" -n "$namespace" --timeout=30s >/dev/null \
  || fail "$component-$candidate is not ready. Users are still on $live"

kubectl patch service "$component" -n "$namespace" \
  -p "{\"metadata\":{\"annotations\":{\"$PREVIOUS_SLOT_ANNOTATION\":\"$live\"}},\"spec\":{\"selector\":{\"slot\":\"$candidate\"}}}" >/dev/null
set_service_slot "$component-preview" "$namespace" "$live"

log "$component switched from $live ($(slot_version "$component" "$live" "$namespace")) to $candidate ($(slot_version "$component" "$candidate" "$namespace"))"
