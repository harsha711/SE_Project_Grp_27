#!/usr/bin/env bash
# Tests slo-gate.sh against a fake kubectl that answers the Kubernetes and Prometheus reads from FAKE_* variables.
# Usage: scripts/release/tests/slo-gate.test.sh
set -uo pipefail
source "$(dirname "$0")/lib.sh"

use_fake_kubectl <<'EOF'
#!/usr/bin/env bash
case "$*" in
  "get service"*) [ -z "${FAKE_SVC_FAIL-}" ] || { echo "Unable to connect to the server" >&2; exit 1; }; echo "${FAKE_SLOT:-green}" ;;
  "get deployment"*) echo "${FAKE_VERSION:-v1}" ;;
  "get pods"*) [ -z "${FAKE_PODS_FAIL-}" ] || { echo "Unable to connect to the server" >&2; exit 1; }; printf '%b' "${FAKE_PODS-}" ;;
  "get --raw"*)
    # Decodes the URL-encoded PromQL query
    enc="${3#*query=}"; bs='\'; printf -v q '%b' "${enc//%/${bs}x}"
    echo "$q" >> "${FAKE_LOG:-/dev/null}"
    [ -z "${FAKE_PROM_DOWN-}" ] || { echo 'Error from server (NotFound): services "x" not found' >&2; exit 1; }
    v=NaN
    case "$q" in
      *sli:request_rate*) v="${FAKE_RATE-5}" ;;
      *sli:error_ratio*) v="${FAKE_ERR-0}" ;;
      *sli:latency_p95*route_class=\"auth\"*) v="${FAKE_AUTH_P95-0.49}" ;;
      *sli:latency_p95*) v="${FAKE_P95-0.17}" ;;
      *"timestamp(kube_deployment_status_replicas_available"*) v="${FAKE_GAP-15}" ;;
      *"max(max_over_time((kube_deployment_spec_replicas"*) v="${FAKE_MISSING-0}" ;;
      *"min(min_over_time(kube_deployment_status_replicas_available"*) v="${FAKE_AVAIL-1}" ;;
      *"min(min_over_time(up{"*) v="${FAKE_UP-1}" ;;
    esac
    printf '{"status":"success","data":{"resultType":"scalar","result":[%s.5,"%s"]}}' "$NOW" "$v" ;;
  *) echo "fake kubectl: unexpected: $*" >&2; exit 1 ;;
esac
EOF

NOW="$(date +%s)"
export NOW
iso() { date -u -d "@$1" +%Y-%m-%dT%H:%M:%SZ; }
# The fake's pod list: one pod created 15 minutes ago, its container never restarted
pods_ok="created backend-green-a $(iso $((NOW - 900)))\ndied backend \n"

# traffic <component> <target> <started_at> <ended_at> <passed>: a synthetic-traffic.sh results file
traffic() {
  printf '{"component":"%s","namespace":"%s","target":"%s","requests":1650,"failed":0,"failed_ratio":0,"connection_failures":0,"dropped_iterations":0,"p95_ms":180,"seconds":330,"started_at":%s,"ended_at":%s,"passed":%s}\n' \
    "$1" "${TRAFFIC_NS:-production}" "$2" "$3" "$4" "$5"
}
ok_traffic="$(traffic backend http://backend-preview:4000 $((NOW - 340)) $((NOW - 10)) true)"

# check <name> <wanted exit> [VAR=value ...]: runs the gate on the preview with TRAFFIC as its results file.
# A result file must be valid JSON, with passed true exactly when the gate exits 0.
check() {
  local name="$1" want="$2" component="${COMPONENT:-backend}"; shift 2
  local out="$tmp/$name"
  mkdir -p "$out"
  [ -z "${TRAFFIC-}" ] || printf '%s' "$TRAFFIC" > "$out/traffic-$component.json"
  env FAKE_PODS="$pods_ok" "$@" OUT_DIR="$out" bash "$release_dir/slo-gate.sh" "$component" "${GATE_NS:-production}" preview > "$out.log" 2>&1
  local got=$?
  expect "$name" "$want" "$got" "($(tail -1 "$out.log"))"
  if [ -f "$out/gate-$component.json" ]; then
    local passed_field
    passed_field="$(node -e 'process.stdout.write(String(JSON.parse(require("fs").readFileSync(process.argv[1], "utf8")).passed))' "$out/gate-$component.json" 2>/dev/null || echo "not JSON")"
    expect "$name: result file" "$([ "$want" = 0 ] && echo true || echo false)" "$passed_field"
  fi
}

TRAFFIC="$ok_traffic" check healthy 0
TRAFFIC="$ok_traffic" check pod-newer-than-traffic 1 FAKE_PODS="created backend-green-b $(iso $((NOW - 100)))\ndied backend \n"
TRAFFIC="$ok_traffic" check no-pods 1 FAKE_PODS=""
TRAFFIC="$ok_traffic" check restart-during-run 1 FAKE_PODS="created backend-green-a $(iso $((NOW - 900)))\ndied backend $(iso $((NOW - 320)))\n"
TRAFFIC="$ok_traffic" check restart-before-run 0 FAKE_PODS="created backend-green-a $(iso $((NOW - 900)))\ndied backend $(iso $((NOW - 600)))\n"
TRAFFIC="" check 'out-dir-with-a\backslash' 1
TRAFFIC="$(traffic backend http://backend-preview:4000 1.7e9 $((NOW - 10)) true)" check start-in-exponent-form 1
TRAFFIC="$(traffic backend http://backend-preview:4000 0$((NOW - 340)) $((NOW - 10)) true)" check start-zero-padded 1
TRAFFIC="$ok_traffic" check p95-equal-to-limit 1 FAKE_P95=0.3
TRAFFIC="$ok_traffic" check p95-just-under-limit 0 FAKE_P95=0.2999
TRAFFIC="$ok_traffic" check p95-plus-inf 1 FAKE_P95=+Inf
TRAFFIC="$ok_traffic" check measured-numbers-from-vcl 0 FAKE_P95=0.048 FAKE_AUTH_P95=0.49
TRAFFIC="$ok_traffic" check auth-p95-slow 1 FAKE_AUTH_P95=1.2

# Replicas: every wanted replica must stay available for the whole run
TRAFFIC="$ok_traffic" check one-of-two-replicas-missing 1 FAKE_AVAIL=1 FAKE_MISSING=1
TRAFFIC="$ok_traffic" check scaled-to-zero 1 FAKE_AVAIL=0 FAKE_MISSING=0
TRAFFIC="$ok_traffic" check extra-pod-during-rollout 0 FAKE_AVAIL=2 FAKE_MISSING=-1
TRAFFIC="$ok_traffic" check pod-data-gap-over-45s 2 FAKE_GAP=46
TRAFFIC="$ok_traffic" check pod-data-gap-45s 0 FAKE_GAP=45
TRAFFIC="$ok_traffic" check late-scrapes 0 FAKE_GAP=18.2

# The traffic results must be for this namespace, component and run
GATE_NS=staging TRAFFIC="$ok_traffic" check results-from-another-namespace 1
TRAFFIC="$(TRAFFIC_NS=staging traffic backend http://backend-preview:4000 $((NOW - 340)) $((NOW - 10)) true)" check results-name-staging 1
TRAFFIC="$(printf '%s' "$ok_traffic" | sed 's/"namespace":"production",//')" check results-without-namespace 1
TRAFFIC="" check no-results-file 1

# Exit 2 only when every failure is a value that couldn't be read
TRAFFIC="$ok_traffic" check prometheus-down 2 FAKE_PROM_DOWN=1
TRAFFIC="$(traffic backend http://backend-preview:4000 $((NOW - 340)) $((NOW - 10)) false)" check prometheus-down-and-traffic-failed 1 FAKE_PROM_DOWN=1
TRAFFIC="$ok_traffic" check no-replica-data 2 FAKE_MISSING=NaN
TRAFFIC="$ok_traffic" check no-error-ratio-data 2 FAKE_ERR=NaN
TRAFFIC="$ok_traffic" check no-error-ratio-data-and-slow 1 FAKE_ERR=NaN FAKE_P95=0.5
TRAFFIC="$ok_traffic" check no-auth-p95-data 2 FAKE_AUTH_P95=NaN
TRAFFIC="$ok_traffic" check no-auth-p95-data-and-errors 1 FAKE_AUTH_P95=NaN FAKE_ERR=0.05
TRAFFIC="$ok_traffic" check pods-unreadable 2 FAKE_PODS_FAIL=1
TRAFFIC="$ok_traffic" check pods-unreadable-and-errors 1 FAKE_PODS_FAIL=1 FAKE_ERR=0.05
TRAFFIC="$ok_traffic" check service-unreadable 2 FAKE_SVC_FAIL=1

COMPONENT=frontend TRAFFIC="$(traffic frontend preview.howl2go.test $((NOW - 340)) $((NOW - 10)) true)" \
  check frontend-healthy 0 FAKE_PODS="created frontend-green-a $(iso $((NOW - 900)))\ndied frontend \n"

# Availability is the lowest of the slot's replica series, over the traffic's run
TRAFFIC="$ok_traffic" check queries-logged 0 FAKE_LOG="$tmp/queries.log"
expect "availability query takes the lowest series" 1 \
  "$(grep -c 'min(min_over_time(kube_deployment_status_replicas_available' "$tmp/queries.log")"

# A refused call still removes an earlier verdict once the component is known
for args in "backend" "backend production preview extra" "backend production"; do
  mkdir -p "$tmp/argc"
  echo '{"passed":true}' > "$tmp/argc/gate-backend.json"
  # shellcheck disable=SC2086
  OUT_DIR="$tmp/argc" bash "$release_dir/slo-gate.sh" $args > /dev/null 2>&1
  expect "refused '$args' exits 1" 1 "$?"
  expect "refused '$args' removes the old verdict" gone "$([ -e "$tmp/argc/gate-backend.json" ] && echo left || echo gone)"
done

report
