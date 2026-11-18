# Shared helpers for the release scripts. Sourced, not run directly.

PREVIOUS_SLOT_ANNOTATION="howl2go/previous-slot"
CANDIDATE_SLOT_ANNOTATION="howl2go/candidate-slot"
ROLLOUT_TIMEOUT="${ROLLOUT_TIMEOUT:-180s}"
# Image pull Secret the slots use for the private registry
PULL_SECRET="ghcr-pull"

log() {
  echo "[$(basename "$0")] $*"
}

fail() {
  echo "[$(basename "$0")] ERROR: $*" >&2
  exit 1
}

# Exit 2 means something needed for a check couldn't be read (Prometheus, the Kubernetes API, the k6 Job),
# so nothing was decided. Callers can run the check again instead of treating it as a bad release.
fail_unread() {
  echo "[$(basename "$0")] ERROR: $*" >&2
  exit 2
}

require_component() {
  case "$1" in
    backend|frontend) ;;
    *) fail "component must be backend or frontend, got '$1'" ;;
  esac
}

other_slot() {
  case "$1" in
    blue) echo green ;;
    green) echo blue ;;
    *) fail "unexpected slot '$1'" ;;
  esac
}

# Prints the slot the stable Service points at
active_slot() {
  kubectl get service "$1" -n "$2" -o jsonpath='{.spec.selector.slot}'
}

service_annotation() {
  kubectl get service "$1" -n "$2" -o jsonpath="{.metadata.annotations['$3']}"
}

slot_version() {
  kubectl get deployment "$1-$2" -n "$3" -o jsonpath='{.spec.template.metadata.labels.version}'
}

slot_image() {
  kubectl get deployment "$1-$2" -n "$3" -o jsonpath='{.spec.template.spec.containers[0].image}'
}

slot_replicas() {
  kubectl get deployment "$1-$2" -n "$3" -o jsonpath='{.spec.replicas}'
}

# Succeeds when the slot's rollout is done and at least one pod is ready.
# rollout status alone passes for a Deployment scaled to 0.
slot_ready() {
  kubectl rollout status deployment "$1-$2" -n "$3" --timeout=30s >/dev/null || return 1
  [ "$(kubectl get deployment "$1-$2" -n "$3" -o jsonpath='{.status.readyReplicas}')" -ge 1 ] 2>/dev/null
}

# Points a Service at a slot
set_service_slot() {
  kubectl patch service "$1" -n "$2" \
    -p "{\"spec\":{\"selector\":{\"slot\":\"$3\"}}}" >/dev/null
}

# One Lease per namespace, held by whoever is changing production: a release or the Ansible playbook.
LOCK_NAME="production-change"
# A holder that crashed without releasing keeps the lock this long. Longer than a release's rollout and SLO gate.
LOCK_SECONDS="${LOCK_SECONDS:-1800}"

lock_lease() {
  printf 'apiVersion: coordination.k8s.io/v1\nkind: Lease\nmetadata:\n  name: %s\n  namespace: %s\n  resourceVersion: "%s"\nspec:\n  holderIdentity: "%s"\n  leaseDurationSeconds: %s\n  renewTime: "%s"\n' \
    "$LOCK_NAME" "$1" "$3" "$2" "$LOCK_SECONDS" "$(date -u +%Y-%m-%dT%H:%M:%S.000000Z)"
}

# Takes the lock for <namespace> as <holder>, or fails straight away naming who holds it.
# The same holder may take it again, which also renews it. kubectl create and a replace against the version
# that was read both fail if someone else got there first, so two callers can't both succeed.
acquire_lock() {
  local namespace="$1" holder="$2" output current renewed seconds version expires
  [[ "$holder" =~ ^[A-Za-z0-9._@:/-]([A-Za-z0-9._@:/\ -]{0,198}[A-Za-z0-9._@:/-])?$ ]] || fail "lock holder '$holder' must be a short plain name"
  [[ "$LOCK_SECONDS" =~ ^[1-9][0-9]*$ ]] || fail "LOCK_SECONDS must be a whole number of seconds"
  if output="$(lock_lease "$namespace" "$holder" "" | kubectl create -f - 2>&1)"; then return 0; fi
  [[ "$output" == *AlreadyExists* ]] || fail "could not take the $namespace lock: $output"
  IFS=$'\t' read -r current renewed seconds version < <(kubectl get lease "$LOCK_NAME" -n "$namespace" \
    -o jsonpath='{.spec.holderIdentity}{"\t"}{.spec.renewTime}{"\t"}{.spec.leaseDurationSeconds}{"\t"}{.metadata.resourceVersion}{"\n"}') \
    || fail "could not read the $namespace lock; try again"
  if [ "$current" != "$holder" ]; then
    # An unreadable time counts as still held, so a broken Lease is never taken over silently.
    expires="$(( $(date -u -d "$renewed" +%s 2>/dev/null || echo 9999999999) + ${seconds:-0} ))"
    [ "$(date -u +%s)" -ge "$expires" ] || fail "$namespace is locked by '$current' until $(date -u -d "@$expires" +%H:%M:%S) UTC. \
If that run is no longer going: kubectl delete lease $LOCK_NAME -n $namespace"
    log "taking over the $namespace lock that '$current' left behind"
  fi
  lock_lease "$namespace" "$holder" "$version" | kubectl replace -f - >/dev/null \
    || fail "someone else took the $namespace lock first; try again"
}

# Releases the lock only if <holder> still has it. The delete names the version that was read, so a lock that expired
# and was taken over in between stays with its new holder.
release_lock() {
  local namespace="$1" holder="$2" current="" version="" output
  IFS=$'\t' read -r current version < <(kubectl get lease "$LOCK_NAME" -n "$namespace" --ignore-not-found \
    -o jsonpath='{.spec.holderIdentity}{"\t"}{.metadata.resourceVersion}{"\n"}') || true
  [ -n "$current" ] && [ "$current" = "$holder" ] || return 0
  output="$(printf '{"kind":"DeleteOptions","apiVersion":"v1","preconditions":{"resourceVersion":"%s"}}' "$version" |
    kubectl delete --raw "/apis/coordination.k8s.io/v1/namespaces/$namespace/leases/$LOCK_NAME" -f - 2>&1)" && return 0
  [[ "$output" == *Conflict* ]] || fail "could not release the $namespace lock: $output"
  log "the $namespace lock changed hands before '$holder' released it; left it with its new holder"
}

# For a script that changes or measures production. Alone, the script holds the lock until it exits, also when it
# fails. Under LOCK_HOLDER, the caller (a release run, lock.sh) owns the lock across several scripts and releases it.
lock_production() {
  local namespace="$1" holder="${LOCK_HOLDER:-}"
  if [ -n "$holder" ]; then
    acquire_lock "$namespace" "$holder"
    return 0
  fi
  holder="$(basename "$0")@$(hostname):$$"
  acquire_lock "$namespace" "$holder"
  trap "release_lock '$namespace' '$holder'" EXIT
}
