#!/usr/bin/env bash
# Holds the production lock across several steps, such as a whole release or a playbook run.
# Usage: LOCK_HOLDER=<who> lock.sh <acquire|release> <namespace>
# Scripts run with the same LOCK_HOLDER work under this lock; anyone else fails straight away.
set -euo pipefail
source "$(dirname "$0")/helpers.sh"

[ "$#" -eq 2 ] || fail "usage: LOCK_HOLDER=<who> lock.sh <acquire|release> <namespace>"
action="$1"
namespace="$2"
[[ "$namespace" =~ ^[a-z0-9]([-a-z0-9]*[a-z0-9])?$ ]] || fail "namespace must be a valid name, got '$namespace'"
[ -n "${LOCK_HOLDER:-}" ] || fail "set LOCK_HOLDER to a name for this run"

case "$action" in
  acquire) acquire_lock "$namespace" "$LOCK_HOLDER"; log "$namespace is locked by '$LOCK_HOLDER' for up to $LOCK_SECONDS s" ;;
  release) release_lock "$namespace" "$LOCK_HOLDER"; log "'$LOCK_HOLDER' no longer holds the $namespace lock" ;;
  *) fail "action must be acquire or release, got '$action'" ;;
esac
