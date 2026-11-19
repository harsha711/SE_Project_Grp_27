#!/usr/bin/env bash
# Starts a Job that deletes the release test user's carts and sessions after a delay, with the live backend's image.
# Usage: cleanup-test-data.sh <namespace> [delay-seconds]   (default 300)
# Only one cleanup is kept: starting a new one replaces a pending one. To cancel it:
#   kubectl delete job release-test-cleanup -n <namespace> --ignore-not-found
set -euo pipefail
source "$(dirname "$0")/helpers.sh"

(( $# >= 1 && $# <= 2 )) || fail "usage: cleanup-test-data.sh <namespace> [delay-seconds]"
namespace="$1"
delay="${2:-300}"
job=release-test-cleanup
[[ "$namespace" =~ ^[a-z0-9]([-a-z0-9]*[a-z0-9])?$ ]] || fail "namespace must be a valid name, got '$namespace'"
[[ "$delay" =~ ^[0-9]{1,4}$ ]] || fail "delay must be 0 to 3600 seconds, got '$delay'"
delay=$((10#$delay))
(( delay <= 3600 )) || fail "delay must be 0 to 3600 seconds, got '$delay'"
kubectl get namespace "$namespace" >/dev/null || fail "namespace $namespace not found"

# The live backend's image has the cleanup script and the same database settings (backend-secrets)
slot="$(active_slot backend "$namespace")"
[ -n "$slot" ] || fail "no live backend slot in $namespace"
image="$(slot_image backend "$slot" "$namespace")"
# Also keeps the manifest below valid: an image reference has no spaces, quotes or colons followed by a space
[[ "$image" =~ ^[a-z0-9][a-z0-9._/:@-]*$ ]] || fail "could not read the image of backend-$slot, got '$image'"

kubectl delete job "$job" -n "$namespace" --ignore-not-found --wait=true >/dev/null
# The test user's email comes from the k6-test-user Secret that synthetic-traffic.sh creates and the release traffic
# logs in with, so it's kept in one place. Without that Secret the pod can't start, and the deadline (the delay plus
# 15 minutes) ends the Job instead of leaving it waiting.
deadline=$((delay + 900))
printf '%s\n' \
  "apiVersion: batch/v1" \
  "kind: Job" \
  "metadata:" \
  "  name: $job" \
  "  namespace: $namespace" \
  "  labels:" \
  "    app.kubernetes.io/name: howl2go" \
  "    app.kubernetes.io/component: release-cleanup" \
  "spec:" \
  "  backoffLimit: 1" \
  "  activeDeadlineSeconds: $deadline" \
  "  ttlSecondsAfterFinished: 3600" \
  "  template:" \
  "    metadata:" \
  "      labels:" \
  "        app.kubernetes.io/name: howl2go" \
  "        app.kubernetes.io/component: release-cleanup" \
  "    spec:" \
  "      restartPolicy: Never" \
  "      imagePullSecrets:" \
  "        - name: $PULL_SECRET" \
  "      containers:" \
  "        - name: cleanup" \
  "          image: $image" \
  "          command: [sh, -c, \"sleep $delay && exec node src/scripts/cleanupReleaseTestData.js\"]" \
  "          env:" \
  "            - name: RELEASE_TEST_EMAIL" \
  "              valueFrom:" \
  "                secretKeyRef:" \
  "                  name: k6-test-user" \
  "                  key: email" \
  "          envFrom:" \
  "            - secretRef:" \
  "                name: backend-secrets" | kubectl apply -f - >/dev/null
log "$job in $namespace deletes the release test data in $delay s, with $image"
