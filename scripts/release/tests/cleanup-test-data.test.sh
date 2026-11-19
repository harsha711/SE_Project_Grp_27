#!/usr/bin/env bash
# Tests cleanup-test-data.sh with a fake kubectl: nothing reaches a cluster.
# Usage: bash scripts/release/tests/cleanup-test-data.test.sh
script="$(cd "$(dirname "$0")/.." && pwd)/cleanup-test-data.sh"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/bin"
passed=0
failed=0

expect() {
  if [ "$2" = "$3" ]; then
    passed=$((passed + 1))
    printf 'ok    %s\n' "$1"
  else
    failed=$((failed + 1))
    printf 'FAIL  %s: wanted %s, got %s\n' "$1" "$2" "$3"
  fi
}

# The fake logs every call to $tmp/calls and what it applies to $tmp/applied. FAKE_NO_NAMESPACE makes the
# namespace missing, FAKE_SLOT and FAKE_IMAGE set the live slot and its image.
cat > "$tmp/bin/kubectl" <<'EOF'
#!/usr/bin/env bash
echo "$*" >> "$FAKE_DIR/calls"
case "$1 $2" in
  "get namespace") [ -z "${FAKE_NO_NAMESPACE:-}" ] || { echo "namespaces not found" >&2; exit 1; } ;;
  "get service") printf '%s' "${FAKE_SLOT-blue}" ;;
  "get deployment") printf '%s' "${FAKE_IMAGE-ghcr.io/owner/howl2go-backend:abc123}" ;;
  "delete job") ;;
  "apply -f") cat > "$FAKE_DIR/applied" ;;
  *) exit 99 ;;
esac
EOF
chmod +x "$tmp/bin/kubectl"
export PATH="$tmp/bin:$PATH" FAKE_DIR="$tmp"
[ "$(command -v kubectl)" = "$tmp/bin/kubectl" ] || { echo "kubectl is not the fake one, stopping" >&2; exit 1; }

# run <env assignments...> -- <args...>: sets $code and $err
run() {
  local envs=()
  while [ "$1" != -- ]; do envs+=("$1"); shift; done
  shift
  rm -f "$tmp/calls" "$tmp/applied"
  touch "$tmp/calls"
  env "${envs[@]}" bash "$script" "$@" > /dev/null 2> "$tmp/err"
  code=$?
  err="$(cat "$tmp/err")"
}
applied() { grep -c -- "$1" "$tmp/applied" 2>/dev/null || echo 0; }

run -- production
expect "default: exit 0" 0 "$code"
expect "default: live slot's image" 1 "$(applied 'image: ghcr.io/owner/howl2go-backend:abc123$')"
expect "default: waits 300 s first" 1 "$(applied 'sleep 300 && exec node src/scripts/cleanupReleaseTestData.js')"
expect "default: backend's database settings" 1 "$(applied 'name: backend-secrets')"
expect "default: pull secret" 1 "$(applied 'name: ghcr-pull')"
expect "default: in the namespace" 1 "$(applied 'namespace: production')"
expect "default: removed an hour after it finishes" 1 "$(applied 'ttlSecondsAfterFinished: 3600')"
expect "default: test user's email from the k6-test-user Secret" "name: k6-test-user|key: email" \
  "$(grep -A4 -- '- name: RELEASE_TEST_EMAIL$' "$tmp/applied" | grep -oE 'name: k6-test-user|key: email' | paste -sd'|' -)"
expect "default: given up after the delay plus 15 minutes" 1 "$(applied 'activeDeadlineSeconds: 1200$')"
expect "default: pending cleanup replaced first" "delete job release-test-cleanup" "$(grep -n '' "$tmp/calls" | grep -E 'delete|apply' | head -1 | cut -d: -f2- | cut -d' ' -f1-3)"

run -- production 0
expect "delay 0: runs straight away" 1 "$(applied 'sleep 0 && exec')"
expect "delay 0: deadline 15 minutes" 1 "$(applied 'activeDeadlineSeconds: 900$')"

for args in "" "Production" "production 3601" "production -1" "production 5s" "production 1 2"; do
  # shellcheck disable=SC2086
  run -- $args
  expect "refused: '$args'" "1 0" "$code $(wc -l < "$tmp/calls" | tr -d ' ')"
done

run FAKE_NO_NAMESPACE=1 -- production
expect "missing namespace: exit 1" 1 "$code"
expect "missing namespace: nothing applied" 0 "$(applied kind)"
expect "missing namespace: says so" yes "$(grep -q 'namespace production not found' <<< "$err" && echo yes)"

run FAKE_SLOT= -- production
expect "no live slot: exit 1" 1 "$code"
expect "no live slot: says so" yes "$(grep -q 'no live backend slot' <<< "$err" && echo yes)"
expect "no live slot: nothing applied" 0 "$(applied kind)"

run 'FAKE_IMAGE=ghcr.io/x: injected' -- production
expect "odd image: exit 1" 1 "$code"
expect "odd image: nothing applied" 0 "$(applied kind)"

echo "$(basename "$0"): $passed passed, $failed failed"
[ "$failed" -eq 0 ]
