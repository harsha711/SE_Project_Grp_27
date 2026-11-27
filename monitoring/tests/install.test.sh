#!/usr/bin/env bash
# Tests install.sh's Grafana password handling against a fake kubectl and helm, so no cluster is needed.
# The fakes keep one Secret in a state folder per case and log every call, so the checks can see what was
# written, what was restarted, and that the password never reached a command's arguments or environment.
# Usage: monitoring/tests/install.test.sh
# Each check is a condition in single quotes that check() evaluates later, so its variables expand then
# shellcheck disable=SC2016,SC2034
set -uo pipefail

script="$(cd "$(dirname "$0")/.." && pwd)/install.sh"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/bin"

cat > "$tmp/bin/kubectl" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "kubectl $*" >> "$STATE/args.log"
env | grep "^GRAFANA_ADMIN_PASSWORD=" >> "$STATE/childenv.log" || true
case "$*" in
  "get nodes -o json")
    [ -z "${FAIL_NODES:-}" ] || { echo 'node lookup failed' >&2; exit 1; }
    if [ -n "${BAD_NODES:-}" ]; then echo '{"items":[]}'; else
      echo '{"items":[{"status":{"addresses":[{"type":"InternalIP","address":"10.40.0.10"}]}}]}'
    fi ;;
  "apply -f -")
    input="$(cat)"
    if [[ "$input" == *NetworkPolicy* ]]; then
      [ -z "${FAIL_POLICY:-}" ] || { echo 'policy rejected' >&2; exit 1; }
      printf '%s' "$input" > "$STATE/policy.json"
      echo policy-applied >> "$STATE/args.log"
    fi ;;
  *"get secret grafana-admin"*)
    [ -z "${FAIL_GET:-}" ] || { echo "Unable to connect to the server" >&2; exit 1; }
    [ -f "$STATE/secret.yaml" ] || exit 0
    case "$*" in
      *"-o name"*) echo secret/grafana-admin ;;
      *admin-password*)
        [ -z "${FAIL_GET_PW:-}" ] || { echo "Unable to connect to the server" >&2; exit 1; }
        sed -n 's/^  admin-password: //p' "$STATE/secret.yaml" | tr -d '\n' ;;
    esac ;;
  *"get deployment monitoring-grafana"*)
    [ -z "${FAIL_GET_DEPLOY:-}" ] || { echo "Unable to connect to the server" >&2; exit 1; }
    [ ! -f "$STATE/grafana_exists" ] || echo deployment.apps/monitoring-grafana ;;
  *"rollout restart deployment/monitoring-grafana"*) echo restart >> "$STATE/grafana_restarts.log" ;;
  *"rollout status deployment/monitoring-grafana"*)
    [ -z "${FAIL_STATUS:-}" ] || { echo "timed out waiting" >&2; exit 1; }
    echo "successfully rolled out" ;;
  "create -f -"|"replace -f -")
    if [ "$1" = create ] && [ -f "$STATE/secret.yaml" ]; then cat >/dev/null; echo "AlreadyExists" >&2; exit 1; fi
    if [ "$1" = replace ] && [ ! -f "$STATE/secret.yaml" ]; then cat >/dev/null; echo "NotFound" >&2; exit 1; fi
    cat > "$STATE/secret.yaml"
    echo "$1" >> "$STATE/writes.log" ;;
  *"-f -"*) cat >/dev/null ;;
  *"--dry-run=client"*) echo "kind: Fake" ;;
esac
exit 0
EOF
cat > "$tmp/bin/helm" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "helm $*" >> "$STATE/args.log"
env | grep "^GRAFANA_ADMIN_PASSWORD=" >> "$STATE/childenv.log" || true
if [ "$1" = upgrade ]; then
  [ -z "${FAIL_HELM:-}" ] || { echo "helm: timed out" >&2; exit 1; }
  touch "$STATE/grafana_exists"
fi
exit 0
EOF
chmod +x "$tmp/bin/kubectl" "$tmp/bin/helm"
export PATH="$tmp/bin:$PATH"
for tool in kubectl helm; do
  [ "$(command -v "$tool")" = "$tmp/bin/$tool" ] || { echo "$tool is not the fake one, stopping" >&2; exit 1; }
done

passed=0
failed=0
check() { # check <name> <condition>
  if eval "$2"; then passed=$((passed + 1)); echo "ok    $1"; else failed=$((failed + 1)); echo "FAIL  $1"; fi
}
cases=0
new_state() { cases=$((cases + 1)); export STATE="$tmp/case-$cases"; mkdir -p "$STATE"; }
run() { bash "$script" > "$STATE/out" 2> "$STATE/err"; echo $? > "$STATE/rc"; }
rc() { cat "$STATE/rc"; }
stored() { sed -n 's/^  admin-password: //p' "$STATE/secret.yaml" | base64 -d; }
writes() { grep -c . "$STATE/writes.log" 2>/dev/null || echo 0; }
restarts() { grep -c . "$STATE/grafana_restarts.log" 2>/dev/null || echo 0; }
no_leak() { ! grep -qF -- "$1" "$STATE/args.log" && [ ! -s "$STATE/childenv.log" ]; }

P1='CorrectHorse2026Battery'
echo "fresh cluster, variable not set"
for how in unset empty; do
  new_state
  if [ "$how" = unset ]; then unset GRAFANA_ADMIN_PASSWORD; run; else GRAFANA_ADMIN_PASSWORD="" run; fi
  check "$how: exit 1, no call, no Secret" '[ "$(rc)" = 1 ] && [ ! -s "$STATE/args.log" ] && [ ! -f "$STATE/secret.yaml" ] && grep -q "set GRAFANA_ADMIN_PASSWORD" "$STATE/err"'
done

echo "fresh cluster, set"
new_state; GRAFANA_ADMIN_PASSWORD="SecondPassword42" run
check "exit 0" '[ "$(rc)" = 0 ]'
check "Secret created once" '[ "$(writes)" = 1 ] && grep -q "^create$" "$STATE/writes.log"'
check "stored = the value" '[ "$(stored)" = SecondPassword42 ]'
check "admin-user is admin" 'grep -q "admin-user: YWRtaW4=" "$STATE/secret.yaml"'
check "no Grafana restart on a first install" '[ "$(restarts)" = 0 ]'
check "password not in any argument" 'no_leak SecondPassword42'

echo "rerun, same value"
GRAFANA_ADMIN_PASSWORD="SecondPassword42" run
check "exit 0, no write, same password, no restart" '[ "$(rc)" = 0 ] && [ "$(writes)" = 1 ] && [ "$(stored)" = SecondPassword42 ] && [ "$(restarts)" = 0 ]'

echo "set to a new value on the existing Secret"
GRAFANA_ADMIN_PASSWORD="$P1" run
check "exit 0" '[ "$(rc)" = 0 ]'
check "Secret replaced" '[ "$(writes)" = 2 ] && [ "$(tail -1 "$STATE/writes.log")" = replace ]'
check "stored = new value" '[ "$(stored)" = "$P1" ]'
check "Grafana restarted once, after the Secret update and before helm" '[ "$(restarts)" = 1 ] && awk "/replace -f -/{r=NR} /rollout restart/{s=NR} /^helm upgrade/{h=NR} END{exit !(r<s && s<h)}" <(tail -n 30 "$STATE/args.log")'
check "waited for the rollout" 'grep -q "rollout status deployment/monitoring-grafana -n monitoring --timeout 5m" "$STATE/args.log"'
check "said updated" 'grep -q "updated grafana-admin secret" "$STATE/out"'
check "no leak in arguments or child environment" 'no_leak "$P1"'

echo "rerun with the same value"
GRAFANA_ADMIN_PASSWORD="$P1" run
check "exit 0, no write, no restart" '[ "$(rc)" = 0 ] && [ "$(writes)" = 2 ] && [ "$(restarts)" = 1 ]'

echo "not set after a set value"
unset GRAFANA_ADMIN_PASSWORD; run
check "exit 1, no write, still the set value" '[ "$(rc)" = 1 ] && [ "$(writes)" = 2 ] && [ "$(stored)" = "$P1" ]'

echo "refused values change nothing"
nl=$'\n'
for bad in "" "Short11Char" 'abc${HOME}xyz123' 'abc$__env{HOME}xyz' 'quote"inside"here' "with spaces in it" \
  "dash-is-not-ok-here" "ünïcödépässwörd12" "newline${nl}inthemiddle" "TrailingNewline12${nl}" "            "; do
  new_state; GRAFANA_ADMIN_PASSWORD="$P1" run; : > "$STATE/args.log"
  GRAFANA_ADMIN_PASSWORD="$bad" run
  check "$(printf %q "$bad"): exit 1, no call, Secret unchanged" '[ "$(rc)" = 1 ] && [ ! -s "$STATE/args.log" ] && [ "$(stored)" = "$P1" ] && grep -q "at least 12 letters and digits" "$STATE/err"'
done
for lc in C C.UTF-8 en_US.UTF-8; do
  new_state; LC_ALL=$lc GRAFANA_ADMIN_PASSWORD="ünïcödépässwörd12" run
  check "non-ASCII refused under LC_ALL=$lc" '[ "$(rc)" = 1 ]'
done
new_state; GRAFANA_ADMIN_PASSWORD="Exactly12Chr" run
check "12 letters and digits accepted" '[ "$(rc)" = 0 ] && [ "$(stored)" = "Exactly12Chr" ] && no_leak "Exactly12Chr"'
new_state; GRAFANA_ADMIN_PASSWORD="aB3dE5gH7jK9mN1pQ3sT5vW7yZ9" run
check "long mixed value accepted and stored exactly" '[ "$(rc)" = 0 ] && [ "$(stored)" = "aB3dE5gH7jK9mN1pQ3sT5vW7yZ9" ]'

echo "helm fails after a password change"
new_state; GRAFANA_ADMIN_PASSWORD="$P1" run
FAIL_HELM=1 GRAFANA_ADMIN_PASSWORD="SecondPassword42" run
check "run fails, but the Secret is new and Grafana was already restarted" '[ "$(rc)" != 0 ] && [ "$(stored)" = SecondPassword42 ] && [ "$(restarts)" = 1 ]'
GRAFANA_ADMIN_PASSWORD="SecondPassword42" run
check "rerun: no second write or restart" '[ "$(rc)" = 0 ] && [ "$(writes)" = 2 ] && [ "$(restarts)" = 1 ]'

echo "rollout wait times out"
new_state; GRAFANA_ADMIN_PASSWORD="$P1" run
FAIL_STATUS=1 GRAFANA_ADMIN_PASSWORD="SecondPassword42" run
check "run fails before helm, restart was issued" '[ "$(rc)" != 0 ] && [ "$(restarts)" = 1 ] && [ "$(grep -c "^helm upgrade" "$STATE/args.log")" = 1 ]'

echo "Secret kept after helm uninstall, Grafana gone"
new_state; GRAFANA_ADMIN_PASSWORD="$P1" run; rm "$STATE/grafana_exists"
GRAFANA_ADMIN_PASSWORD="SecondPassword42" run
check "Secret replaced, nothing to restart, helm recreates Grafana" '[ "$(rc)" = 0 ] && [ "$(stored)" = SecondPassword42 ] && [ "$(restarts)" = 0 ] && [ -f "$STATE/grafana_exists" ]'

echo "Secret deleted while Grafana runs"
new_state; GRAFANA_ADMIN_PASSWORD="$P1" run; rm "$STATE/secret.yaml"
GRAFANA_ADMIN_PASSWORD="SecondPassword42" run
check "Secret created, Grafana restarted" '[ "$(rc)" = 0 ] && [ "$(stored)" = SecondPassword42 ] && [ "$(restarts)" = 1 ]'

echo "Kubernetes API errors"
new_state; FAIL_GET=1 GRAFANA_ADMIN_PASSWORD="$P1" run
check "reading the Secret fails: stops, creates nothing, helm not run" '[ "$(rc)" != 0 ] && [ "$(writes)" = 0 ] && ! grep -q "^helm" "$STATE/args.log"'
new_state; GRAFANA_ADMIN_PASSWORD="$P1" run
FAIL_GET_DEPLOY=1 GRAFANA_ADMIN_PASSWORD="SecondPassword42" run
check "the Grafana lookup fails after a change: stops, helm not run again" '[ "$(rc)" != 0 ] && [ "$(grep -c "^helm upgrade" "$STATE/args.log")" = 1 ]'
new_state; GRAFANA_ADMIN_PASSWORD="$P1" run
FAIL_GET_PW=1 GRAFANA_ADMIN_PASSWORD="$P1" run
check "reading the stored password fails: stops, no replace, no restart" '[ "$(rc)" != 0 ] && [ "$(writes)" = 1 ] && [ "$(restarts)" = 0 ]'

echo "receiver ingress is enforced before Helm"
new_state; GRAFANA_ADMIN_PASSWORD="$P1" run
check "policy before Helm" 'awk "/policy-applied/{p=NR} /^helm upgrade/{h=NR} END{exit !(p>0 && p<h)}" "$STATE/args.log"'
new_state; FAIL_POLICY=1 GRAFANA_ADMIN_PASSWORD="$P1" run
check "policy rejection stops before Helm or Secret writes" '[ "$(rc)" != 0 ] && [ "$(writes)" = 0 ] && ! grep -q "^helm" "$STATE/args.log"'
new_state; FAIL_NODES=1 GRAFANA_ADMIN_PASSWORD="$P1" run
check "node lookup failure causes no mutation" '[ "$(rc)" != 0 ] && ! grep -q "apply\|create\|^helm" "$STATE/args.log"'
new_state; BAD_NODES=1 GRAFANA_ADMIN_PASSWORD="$P1" run
check "empty node allowlist causes no mutation" '[ "$(rc)" != 0 ] && ! grep -q "apply\|create\|^helm" "$STATE/args.log"'

echo "install.test.sh: $passed passed, $failed failed"
[ "$failed" -eq 0 ]
