#!/usr/bin/env bash
# Moves users back to the slot they were on before the last switch.
# Safe to re-run: if that slot is already live, it does nothing.
# Usage: rollback.sh <component> <namespace>
set -euo pipefail
source "$(dirname "$0")/helpers.sh"

[ "$#" -eq 2 ] || fail "usage: rollback.sh <component> <namespace>"
component="$1"
namespace="$2"
require_component "$component"
lock_production "$namespace"

live="$(active_slot "$component" "$namespace")"
previous="$(service_annotation "$component" "$namespace" "$PREVIOUS_SLOT_ANNOTATION")"
[ -n "$previous" ] || fail "no previous slot recorded for $component, nothing to roll back to"

if [ "$live" = "$previous" ]; then
  set_service_slot "$component-preview" "$namespace" "$(other_slot "$live")"
  log "$component is already live on $previous, nothing to do"
  exit 0
fi

slot_ready "$component" "$previous" "$namespace" \
  || fail "$component-$previous is not ready. Users are still on $live"

# Clearing the candidate stops a later switch from moving users back to the version just rejected
kubectl patch service "$component" -n "$namespace" \
  -p "{\"metadata\":{\"annotations\":{\"$CANDIDATE_SLOT_ANNOTATION\":null}},\"spec\":{\"selector\":{\"slot\":\"$previous\"}}}" >/dev/null
set_service_slot "$component-preview" "$namespace" "$live"

log "$component rolled back from $live ($(slot_version "$component" "$live" "$namespace")) to $previous ($(slot_version "$component" "$previous" "$namespace"))"
