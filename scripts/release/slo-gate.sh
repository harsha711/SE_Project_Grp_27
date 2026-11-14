#!/usr/bin/env bash
# Decides whether a slot meets the SLOs, from Prometheus and the last synthetic-traffic.sh results.
# Usage: slo-gate.sh <backend|frontend> <namespace> <live|preview>
# Run it straight after synthetic-traffic.sh for the same component and target.
# Exit 0 if every check passes, 1 if any fails, 2 if the only failures are data that couldn't be read.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
source "$here/helpers.sh"

usage="usage: slo-gate.sh <backend|frontend> <namespace> <live|preview>"
[ "$#" -ge 1 ] || fail "$usage"
component="$1"
out_dir="${OUT_DIR:-out}"
require_component "$component"
# Remove the last verdict before anything else is checked, so a refused or failed run can't leave an old "passed":true behind
gate_file="$out_dir/gate-$component.json"
rm -f -- "$gate_file"
[ "$#" -eq 3 ] || fail "$usage"
namespace="$2"
target="$3"
thresholds_file="$here/../../monitoring/slo-thresholds.conf"
prometheus="/api/v1/namespaces/monitoring/services/http:monitoring-kube-prometheus-prometheus:9090/proxy/api/v1/query"
# Prometheus records each rule every 15 s and scrapes every 15 s, so the traffic has to start a little before the window
margin=30
# Gives the runner time to call the gate after the traffic ends
max_result_age=120

[[ "$namespace" =~ ^[a-z0-9]([-a-z0-9]*[a-z0-9])?$ ]] || fail "namespace required, got '$namespace'"
[ "$target" = live ] || [ "$target" = preview ] || fail "target must be live or preview, got '$target'"

setting() {
  local value
  value="$(sed -n "s/^$1=//p" "$thresholds_file" | tr -d '\r' | tail -1)"
  [[ "$value" =~ ^[0-9]+(\.[0-9]+)?$ ]] || fail "$1 missing or not a number in $thresholds_file"
  echo "$value"
}
window="$(setting WINDOW_SECONDS)"
min_requests="$(setting MIN_REQUESTS)"
max_error_ratio="$(setting MAX_ERROR_RATIO)"
auth_max_p95=""
if [ "$component" = backend ]; then
  max_p95="$(setting BACKEND_CORE_MAX_P95_SECONDS)"
  auth_max_p95="$(setting BACKEND_AUTH_MAX_P95_SECONDS)"
else
  max_p95="$(setting FRONTEND_MAX_P95_SECONDS)"
fi
[ "$window" = 300 ] || fail "WINDOW_SECONDS must be 300, the window the recording rules use"

mkdir -p -- "$out_dir"

service="$component"
[ "$target" = preview ] && service="$component-preview"
slot="$(active_slot "$service" "$namespace")" || fail_unread "could not read the $service Service in $namespace"
[ "$slot" = blue ] || [ "$slot" = green ] || fail "$service in $namespace doesn't point at a slot"
version="$(slot_version "$component" "$slot" "$namespace")" || fail_unread "could not read the $component-$slot Deployment"

failures=()
unread=0
check_failed() {
  failures+=("$1")
  log "FAIL $1"
}
# A check that couldn't be made, as opposed to one the slot failed
read_failed() {
  unread=$((unread + 1))
  check_failed "$1"
}

urlencode() {
  local s="$1" out="" c i hex
  for ((i = 0; i < ${#s}; i++)); do
    c="${s:i:1}"
    case "$c" in
      [a-zA-Z0-9.~_-]) out+="$c" ;;
      *) printf -v hex '%%%02X' "'$c"; out+="$hex" ;;
    esac
  done
  printf '%s' "$out"
}

# Prints "<time> <value>" for a query that returns one number. No data comes back as NaN.
# MSYS_NO_PATHCONV stops Git Bash from turning the API path into a Windows path.
query() {
  local response
  response="$(MSYS_NO_PATHCONV=1 kubectl get --raw "$prometheus?query=$(urlencode "scalar($1)")")" || return 1
  printf '%s' "$response" | sed -n 's/.*"result":\[\([0-9.]*\),"\([^"]*\)"\].*/\1 \2/p'
}

is_number() {
  [[ "$1" =~ ^-?[0-9]+(\.[0-9]+)?([eE][-+]?[0-9]+)?$ ]]
}

# awk compares as numbers, Bash only compares integers
compare() {
  awk -v a="$1" -v b="$3" "BEGIN { exit !(a $2 b) }"
}

# Reads one SLI or pod value into the named variable, or records why it couldn't
read_value() {
  local name="$1" label="$2" promql="$3" answer
  answer="$(query "$promql")" || { read_failed "could not query Prometheus for $label"; printf -v "$name" ''; return 1; }
  [ -n "$answer" ] || { read_failed "unexpected answer from Prometheus for $label"; printf -v "$name" ''; return 1; }
  now="${answer%% *}"
  printf -v "$name" '%s' "${answer#* }"
  # histogram_quantile answers +Inf when requests are slower than the largest bucket
  [ "${!name}" != "+Inf" ] || { check_failed "$label is slower than the largest histogram bucket"; return 1; }
  # Prometheus answered but has no numbers. A slot that really failed also fails the traffic or pod checks.
  is_number "${!name}" || { read_failed "no data for $label (got ${!name})"; return 1; }
}

now=""
if [ "$component" = backend ]; then
  sli="{namespace=\"$namespace\",component=\"backend\",slot=\"$slot\",version=\"$version\",route_class=\"core\"}"
  auth_sli="{namespace=\"$namespace\",component=\"backend\",slot=\"$slot\",version=\"$version\",route_class=\"auth\"}"
else
  # Traefik names Services <namespace>-<service>-<port>@kubernetes and knows nothing about slots
  sli="{component=\"frontend\",service=~\"$namespace-$service-[0-9]+@kubernetes\"}"
fi

log "checking $component $target: slot $slot, version $version"

# 1. SLIs over the window
rate=""; error_ratio=""; p95=""; requests=""
if read_value rate "request rate" "sli:request_rate:rate5m$sli"; then
  requests="$(awk -v r="$rate" -v w="$window" 'BEGIN { printf "%d", r * w + 0.5 }')"
  compare "$requests" '>=' "$min_requests" || check_failed "only $requests requests in the window, need $min_requests"
fi
if read_value error_ratio "error ratio" "sli:error_ratio:rate5m$sli"; then
  compare "$error_ratio" '<=' "$max_error_ratio" || check_failed "error ratio $error_ratio is over $max_error_ratio"
fi
if read_value p95 "p95 latency" "sli:latency_p95:rate5m$sli"; then
  compare "$p95" '<' "$max_p95" || check_failed "p95 ${p95}s is not under ${max_p95}s"
fi
# The backend's password routes are slow by design (bcrypt), so their p95 has its own limit
auth_p95=""
if [ "$component" = backend ] && read_value auth_p95 "auth p95 latency" "sli:latency_p95:rate5m$auth_sli"; then
  compare "$auth_p95" '<' "$auth_max_p95" || check_failed "auth p95 ${auth_p95}s is not under ${auth_max_p95}s"
fi

traffic_file="$out_dir/traffic-$component.json"
traffic=""
# An unreadable file is reported below as missing results instead of ending the script with no message
if [ -f "$traffic_file" ]; then
  traffic="$(cat "$traffic_file")" || true
fi
field() {
  printf '%s' "$traffic" | sed -n "s/.*\"$1\":\\(\"[^\"]*\"\\|[^,}]*\\).*/\\1/p"
}
traffic_failed_ratio="$(field failed_ratio)"
started_at="$(field started_at)"
ended_at="$(field ended_at)"

# 2. The slot's pods, for the whole test run (at least the window). A pod that was removed keeps its
# rate5m values for a while, and a quick crash can fall between scrapes, so availability and restarts are both checked.
since=""
run_range="$window"
if [ -n "$now" ]; then
  since=$((${now%.*} - window))
  # synthetic-traffic.sh stops a run within about an hour and results must be recent, so an older start can't be a real run
  if [[ "$started_at" =~ ^[1-9][0-9]*$ ]] && [ "$started_at" -lt "$since" ] && [ "$started_at" -ge $((since - 3600)) ]; then
    since="$started_at"
  fi
  run_range=$((${now%.*} - since))
fi
deployment="{namespace=\"$namespace\",deployment=\"$component-$slot\"}"
pod_data_gap=""; min_available=""; max_missing=""; restarts=""; target_up=""
# Pod data comes from kube-state-metrics about every 15 s. A gap (it restarted or scrapes failed) would hide
# what happened in it, so the longest time without a new sample has to stay within three scrapes. It's measured
# from the samples' own timestamps, so scrapes that arrive a few seconds late don't count as a gap.
# max() takes the newer series when kube-state-metrics restarted and reports the Deployment twice.
if read_value pod_data_gap "pod data gaps" "max_over_time((time() - max(timestamp(kube_deployment_status_replicas_available${deployment})))[${run_range}s:5s])"; then
  compare "$pod_data_gap" '<=' 45 || read_failed "kube-state-metrics sent no pod data for ${pod_data_gap}s during the test, so the pod checks can't be trusted"
fi
# min() because kube-state-metrics reports each Deployment again after it restarts, as a second series
if read_value min_available "available pods" "min(min_over_time(kube_deployment_status_replicas_available${deployment}[${run_range}s]))"; then
  compare "$min_available" '>=' 1 || check_failed "$component-$slot had no available pod during the test"
fi
# With more than one replica, the Service hides a pod that is never ready, so every wanted pod has to be available.
# Starts one scrape later, because each step uses the last sample before it, which could be from before the traffic.
if read_value max_missing "missing pods" "max(max_over_time((kube_deployment_spec_replicas${deployment} - kube_deployment_status_replicas_available${deployment})[$((run_range - 15))s:15s]))"; then
  compare "$max_missing" '<=' 0 || check_failed "$component-$slot was missing up to $max_missing of its pods during the test"
fi
# Read from Kubernetes itself: Prometheus only sees restarts after its next scrape of kube-state-metrics.
# A pod newer than the traffic means the results are for pods that are gone, for example an earlier candidate.
if ! pods="$(kubectl get pods -n "$namespace" -l "app.kubernetes.io/name=howl2go,app.kubernetes.io/component=$component,slot=$slot" \
  -o jsonpath='{range .items[*]}created {.metadata.name} {.metadata.creationTimestamp}{"\n"}{range .status.containerStatuses[*]}died {.name} {.lastState.terminated.finishedAt}{"\n"}{end}{end}')"; then
  read_failed "could not read the $component-$slot pods"
elif [ -z "$since" ]; then
  read_failed "no Prometheus time to compare the pods with"
elif ! grep -q '^created ' <<< "$pods"; then
  check_failed "$component-$slot has no pods"
else
  restarts=0
  while read -r kind name time; do
    [ -n "$time" ] || continue
    at="$(date -u -d "$time" +%s)" || { read_failed "could not read the time '$time' for $name"; continue; }
    if [ "$kind" = created ]; then
      if [[ "$started_at" =~ ^[1-9][0-9]*$ ]] && [ "$at" -gt "$started_at" ]; then
        check_failed "pod $name was created at $time, after the test traffic started"
      fi
    elif [ "$at" -ge "$since" ]; then
      restarts=$((restarts + 1))
      check_failed "a $component-$slot container restarted at $time"
    fi
  done <<< "$pods"
fi
# Only the backend has its own scrape target
if [ "$component" = backend ]; then
  if read_value target_up "scrape status" "min(min_over_time(up{namespace=\"$namespace\",component=\"backend\",slot=\"$slot\",version=\"$version\"}[${run_range}s]))"; then
    compare "$target_up" '==' 1 || check_failed "a $component-$slot scrape failed during the test"
  fi
fi

# 3. The test traffic's own results. Prometheus can miss failures, such as Traefik's 503 when a Service
# has no pods, and the run times show the traffic covered the whole window.
if [ "$component" = backend ]; then
  expected_target="http://$service:4000"
else
  expected_target="http://traefik.kube-system.svc.cluster.local"
  [ "$target" = preview ] && expected_target="preview.howl2go.test"
fi
if [ -z "$traffic" ]; then
  check_failed "no test traffic results in $traffic_file"
elif [ "$(field component)" != "\"$component\"" ] || [ "$(field namespace)" != "\"$namespace\"" ] || [ "$(field target)" != "\"$expected_target\"" ]; then
  check_failed "$traffic_file is for $(field component) in $(field namespace) $(field target), not $component in $namespace $target"
elif [ "$(field passed)" != true ]; then
  check_failed "test traffic failed (failed ratio $traffic_failed_ratio, $(field connection_failures) connection failures)"
elif ! [[ "$started_at" =~ ^[1-9][0-9]*$ && "$ended_at" =~ ^[1-9][0-9]*$ ]]; then
  check_failed "$traffic_file has no run times"
elif [ -z "$now" ]; then
  read_failed "no Prometheus time to compare the run times with"
else
  now="${now%.*}"
  [ "$started_at" -le $((now - window - margin)) ] \
    || check_failed "test traffic started $((now - started_at))s ago, needs at least $((window + margin))s to cover the window"
  [ "$ended_at" -ge $((now - max_result_age)) ] \
    || check_failed "test traffic ended $((now - ended_at))s ago, more than ${max_result_age}s"
fi

passed=true
[ "${#failures[@]}" -eq 0 ] || passed=false
# Nothing was decided when every failure was a read failure
inconclusive=false
[ "$passed" = true ] || [ "$unread" -lt "${#failures[@]}" ] || inconclusive=true

json_or_null() {
  is_number "$1" && printf '%s' "$1" || printf 'null'
}
reasons=""
for f in "${failures[@]+"${failures[@]}"}"; do
  f="${f//\\/\\\\}"
  reasons+="${reasons:+,}\"${f//\"/\\\"}\""
done
printf '{"component":"%s","namespace":"%s","target":"%s","slot":"%s","version":"%s","evaluated_at":%s,"requests":%s,"error_ratio":%s,"p95_seconds":%s,"auth_p95_seconds":%s,"pods_checked_seconds":%s,"pod_data_gap_seconds":%s,"min_available_pods":%s,"max_missing_pods":%s,"restarts":%s,"target_up":%s,"traffic_failed_ratio":%s,"thresholds":{"window_seconds":%s,"min_requests":%s,"max_error_ratio":%s,"max_p95_seconds":%s,"auth_max_p95_seconds":%s},"failures":[%s],"inconclusive":%s,"passed":%s}\n' \
  "$component" "$namespace" "$target" "$slot" "$version" "$(json_or_null "$now")" \
  "$(json_or_null "$requests")" "$(json_or_null "$error_ratio")" "$(json_or_null "$p95")" "$(json_or_null "$auth_p95")" \
  "$run_range" "$(json_or_null "$pod_data_gap")" "$(json_or_null "$min_available")" "$(json_or_null "$max_missing")" "$(json_or_null "$restarts")" "$(json_or_null "$target_up")" \
  "$(json_or_null "$traffic_failed_ratio")" "$window" "$min_requests" "$max_error_ratio" "$max_p95" "$(json_or_null "$auth_max_p95")" \
  "$reasons" "$inconclusive" "$passed" > "$gate_file"

log "requests ${requests:-?} (need $min_requests), error ratio ${error_ratio:-?} (max $max_error_ratio), p95 ${p95:-?} seconds (must be under $max_p95)${auth_max_p95:+, auth p95 ${auth_p95:-?} seconds (must be under $auth_max_p95)}"
log "over the last ${run_range}s: pods available at least ${min_available:-?}, missing at most ${max_missing:-?}, restarts ${restarts:-?}${target_up:+, scrape up $target_up}; traffic failed ratio ${traffic_failed_ratio:-?}"
[ "$inconclusive" = false ] || fail_unread "$component $target ($slot, $version) could not be checked: ${#failures[@]} value(s) couldn't be read, see the FAIL lines above"
[ "$passed" = true ] || fail "$component $target ($slot, $version) did not pass the SLO gate: ${#failures[@]} check(s) failed"
log "PASS $component $target ($slot, $version) meets the SLOs"
