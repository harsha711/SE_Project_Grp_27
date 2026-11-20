#!/usr/bin/env bash
# Tests synthetic-traffic.sh's exit codes against a fake kubectl that plays the k6 Job from FAKE_* variables.
# 0 = traffic passed, 1 = traffic failed or input refused, 2 = the traffic couldn't be run or read.
# Usage: scripts/release/tests/synthetic-traffic.test.sh (about 3 minutes: one case waits for the Job's deadline)
set -uo pipefail
source "$(dirname "$0")/lib.sh"

use_fake_kubectl <<'EOF'
#!/usr/bin/env bash
case "$*" in
  "get namespace"*) [ -z "${FAKE_NO_NS-}" ] || { echo 'Error from server (NotFound): namespaces "x" not found' >&2; exit 1; } ;;
  "get service"*) ;;
  "get secret k6-test-user"*) [ -n "${FAKE_NO_SECRET-}" ] || echo "secret/k6-test-user" ;;
  "create -f -"*) cat >/dev/null; [ -z "${FAKE_SECRET_FAIL-}" ] || { echo "error: the server is unavailable" >&2; exit 1; } ;;
  "create configmap"*) echo "kind: ConfigMap" ;;
  "apply -f -"*)
    body="$(cat)"
    case "$body" in
      *"kind: ConfigMap"*) [ "${FAKE_APPLY_FAIL-}" != configmap ] || { echo "error: unable to recognize" >&2; exit 1; } ;;
      *"kind: Job"*) [ "${FAKE_APPLY_FAIL-}" != job ] || { echo "error: the server is unavailable" >&2; exit 1; } ;;
    esac ;;
  "delete job"*"--wait=true"*) [ -z "${FAKE_DELETE_FAIL-}" ] || { echo "error: timed out" >&2; exit 1; } ;;
  "delete job"*) ;;
  "get job"*"succeeded"*) [ "${FAKE_JOB-succeeded}" != succeeded ] || printf 1 ;;
  "get job"*"failed"*) [ "${FAKE_JOB-succeeded}" != failed ] || printf 1 ;;
  "get pods"*) printf '%s' "${FAKE_WAITING-}" ;;
  "logs job/"*) printf '%b' "${FAKE_LOGS-}" ;;
  *) echo "fake kubectl: unexpected: $*" >&2; exit 1 ;;
esac
EOF

export FOOD_ITEM_ID=6af7cf0b308a8dfeef10defd
ok_logs='K6_RESULT {"component":"backend","namespace":"production","target":"http://backend-preview:4000","requests":1650,"failed":0,"failed_ratio":0,"passed":true}\n'
bad_logs='K6_RESULT {"component":"backend","namespace":"production","target":"http://backend-preview:4000","requests":316,"failed":14,"failed_ratio":0.044,"passed":false}\n'

# check <name> <wanted exit> <seconds> [VAR=value ...]: one run against the backend preview
check() {
  local name="$1" want="$2" seconds="$3"; shift 3
  env "$@" OUT_DIR="$tmp/$name" bash "$release_dir/synthetic-traffic.sh" backend production preview "$seconds" > "$tmp/$name.log" 2>&1
  expect "$name" "$want" "$?" "($(tail -1 "$tmp/$name.log"))"
}

check healthy                0 30 FAKE_LOGS="$ok_logs"
check secret-created         0 30 FAKE_NO_SECRET=1 FAKE_LOGS="$ok_logs"
check traffic-failed         1 30 FAKE_JOB=failed FAKE_LOGS="$bad_logs"
check job-failed-results-ok  1 30 FAKE_JOB=failed FAKE_LOGS="$ok_logs"
check no-namespace           1 30 FAKE_NO_NS=1
check bad-seconds            1 0
check no-results             2 30 FAKE_LOGS='level=error msg="setup crashed"\n'
check image-pull-fails       2 30 FAKE_JOB=none FAKE_WAITING=ImagePullBackOff
check configmap-refused      2 30 FAKE_APPLY_FAIL=configmap
check job-refused            2 30 FAKE_APPLY_FAIL=job
check old-job-not-removed    2 30 FAKE_DELETE_FAIL=1
check secret-refused         2 30 FAKE_NO_SECRET=1 FAKE_SECRET_FAIL=1
# Waits for the deadline: the run time plus 3 minutes
check never-finishes         2 1 FAKE_JOB=none

report
