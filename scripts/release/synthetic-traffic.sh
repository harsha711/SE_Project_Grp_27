#!/usr/bin/env bash
# Sends test traffic to one component from a k6 Job inside the cluster, then saves the results.
# Usage: synthetic-traffic.sh <backend|frontend> <namespace> <live|preview> [seconds] [rate]
# Backend traffic needs FOOD_ITEM_ID set to the id of an existing food item.
# Exit 0 if the traffic stayed under the failure limit, 1 if not, and 2 if the traffic couldn't be run or
# its results couldn't be read, so nothing was decided about the slot.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
source "$here/helpers.sh"

[ "$#" -ge 3 ] && [ "$#" -le 5 ] || fail "usage: synthetic-traffic.sh <backend|frontend> <namespace> <live|preview> [seconds] [rate]"

component="${1:-}"
namespace="${2:-}"
target="${3:-}"
seconds="${4:-330}"
rate="${5:-5}"
k6_image="grafana/k6:2.3.0"
out_dir="${OUT_DIR:-out}"
job="k6-$component-$target"

require_component "$component"
# Remove the last result before anything else is checked, so a refused or failed run can't leave an old "passed":true behind
rm -f -- "$out_dir/traffic-$component.json"
[[ "$namespace" =~ ^[a-z0-9]([-a-z0-9]*[a-z0-9])?$ ]] || fail "namespace required, got '$namespace'"
[ "$target" = live ] || [ "$target" = preview ] || fail "target must be live or preview, got '$target'"
[[ "$seconds" =~ ^[1-9][0-9]*$ ]] && [ "$seconds" -le 3600 ] || fail "seconds must be a whole number from 1 to 3600, got '$seconds'"
[[ "$rate" =~ ^[1-9][0-9]*$ ]] || fail "rate must be a whole number, got '$rate'"
food_item_id=""
if [ "$component" = backend ]; then
  food_item_id="${FOOD_ITEM_ID:-}"
  [[ "$food_item_id" =~ ^[0-9a-fA-F]{24}$ ]] || fail "set FOOD_ITEM_ID to the id of an existing food item for backend traffic, got '$food_item_id'"
fi

kubectl get namespace "$namespace" >/dev/null || fail "namespace $namespace not found"
# Only the blue/green namespace has preview Services. Frontend traffic goes through Traefik's catch-all
# route whatever the namespace, so without this check another namespace would quietly test production.
kubectl get service "$component-preview" -n "$namespace" >/dev/null 2>&1   || fail "$namespace has no $component-preview Service. Test traffic is for the blue/green slots in deploy/production"

mkdir -p -- "$out_dir"

host_header=""
if [ "$component" = backend ]; then
  service=backend
  [ "$target" = preview ] && service=backend-preview
  base_url="http://$service:4000"
else
  # Through Traefik, so the requests show up in its per-Service metrics
  base_url="http://traefik.kube-system.svc.cluster.local"
  [ "$target" = preview ] && host_header="preview.howl2go.test"
fi

# The test user's password is generated once and never printed. Lookup errors stop the script.
existing="$(kubectl get secret k6-test-user -n "$namespace" -o name --ignore-not-found)"
if [ -z "$existing" ]; then
  password="$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  # Sent through stdin with the printf builtin, so the password never appears in a process's arguments
  printf 'apiVersion: v1\nkind: Secret\nmetadata:\n  name: k6-test-user\n  namespace: %s\ntype: Opaque\nstringData:\n  email: k6-release@example.com\n  password: "%s"\n' \
    "$namespace" "$password" | kubectl create -f - >/dev/null \
    || [ -n "$(kubectl get secret k6-test-user -n "$namespace" -o name --ignore-not-found)" ] \
    || fail_unread "could not create the k6-test-user secret"
  # A run started at the same time may have created it first, which is fine
  log "k6-test-user secret ready"
fi

kubectl create configmap k6-release-traffic -n "$namespace" --from-file=release-traffic.js="$here/release-traffic.js" \
  --dry-run=client -o yaml | kubectl apply -f - >/dev/null || fail_unread "could not create the k6-release-traffic ConfigMap"

# A finished Job can't be changed, so remove the last run's first
kubectl delete job "$job" -n "$namespace" --ignore-not-found --wait=true >/dev/null || fail_unread "could not remove the last $job"

# A cancelled workflow or Ctrl-C would otherwise leave k6 sending traffic for the rest of the run
trap 'kubectl delete job "$job" -n "$namespace" --wait=false >/dev/null 2>&1; fail "interrupted, stopped $job"' INT TERM

kubectl apply -f - >/dev/null <<EOF || fail_unread "could not create $job"
apiVersion: batch/v1
kind: Job
metadata:
  name: $job
  namespace: $namespace
spec:
  backoffLimit: 0
  ttlSecondsAfterFinished: 3600
  template:
    metadata:
      labels:
        app.kubernetes.io/name: k6
    spec:
      restartPolicy: Never
      volumes:
        - name: script
          configMap:
            name: k6-release-traffic
      containers:
        - name: k6
          image: $k6_image
          args: ["run", "--quiet", "/scripts/release-traffic.js"]
          volumeMounts:
            - name: script
              mountPath: /scripts
          env:
            - { name: COMPONENT, value: "$component" }
            - { name: NAMESPACE, value: "$namespace" }
            - { name: BASE_URL, value: "$base_url" }
            - { name: HOST_HEADER, value: "$host_header" }
            - { name: DURATION, value: "${seconds}s" }
            - { name: RATE, value: "$rate" }
            - { name: FOOD_ITEM_ID, value: "$food_item_id" }
            - name: TEST_USER_EMAIL
              valueFrom: { secretKeyRef: { name: k6-test-user, key: email } }
            - name: TEST_USER_PASSWORD
              valueFrom: { secretKeyRef: { name: k6-test-user, key: password } }
          resources:
            requests: { cpu: 100m, memory: 64Mi }
            limits: { memory: 256Mi }
EOF

log "sending $rate requests a second to $component $target for ${seconds}s"

# The run plus time to pull the image and start
deadline=$((SECONDS + seconds + 180))
while :; do
  # A failed read is retried on the next round instead of ending the script; the deadline below still stops it
  succeeded="$(kubectl get job "$job" -n "$namespace" -o jsonpath='{.status.succeeded}')" || true
  failed="$(kubectl get job "$job" -n "$namespace" -o jsonpath='{.status.failed}')" || true
  if [ -n "$succeeded" ] || [ -n "$failed" ]; then
    break
  fi
  # A pod that can't start would otherwise only be noticed at the deadline
  waiting="$(kubectl get pods -n "$namespace" -l job-name="$job" -o jsonpath='{..state.waiting.reason}')" || true
  case "$waiting" in
    *ImagePullBackOff*|*InvalidImageName*|*CreateContainerConfigError*)
      kubectl delete job "$job" -n "$namespace" --wait=false >/dev/null
      fail_unread "$job could not start ($waiting), stopped it" ;;
  esac
  if [ "$SECONDS" -ge "$deadline" ]; then
    kubectl delete job "$job" -n "$namespace" --wait=false >/dev/null
    fail_unread "$job did not finish in time, stopped it"
  fi
  sleep 5
done

logs="$(kubectl logs "job/$job" -n "$namespace" 2>&1)" || true
result="$(printf '%s\n' "$logs" | sed -n 's/^K6_RESULT //p' | tail -1)"
unexpected="$(printf '%s\n' "$logs" | grep 'unexpected ' | sed -E 's/.*msg="?(unexpected [^"]*)"?.*/\1/' | sort | uniq -c | sort -rn | head -20 || true)"
[ -z "$unexpected" ] || log "unexpected responses:"$'\n'"$unexpected"
errors="$(printf '%s\n' "$logs" | grep 'level=error' | grep -v 'unexpected ' | tail -5 || true)"
[ -z "$errors" ] || log "k6 errors:"$'\n'"$errors"

[ -n "$result" ] || fail_unread "no results from $job"
# k6 still writes a summary when setup stops it, so the Job's own result counts too
[ -n "$succeeded" ] || result="${result/'"passed":true'/'"passed":false'}"
printf '%s\n' "$result" > "$out_dir/traffic-$component.json"
log "$result"

case "$result" in
  *'"passed":true'*) ;;
  *) fail "$component $target traffic failed, see the responses and k6 errors above" ;;
esac
