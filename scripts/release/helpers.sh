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
