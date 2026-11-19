#!/usr/bin/env bash
# Tests release.sh's decisions: which slot users end on, which slot is scaled to 0, and when the release lock stays.
# release.sh and helpers.sh run as they are, from a temp copy whose other scripts are stand-ins. The cluster is
# a folder of files ($STATE) that the fake kubectl and the stand-ins read and change.
# Usage: scripts/release/tests/release.test.sh
set -uo pipefail
source "$(dirname "$0")/lib.sh"

use_fake_kubectl <<'EOF'
#!/usr/bin/env bash
s="$STATE"
# svc-fail makes Service reads fail: "always", or a count of reads that fail before they work again
service_unreadable() {
  [ -f "$s/svc-fail" ] || return 1
  local n; n="$(cat "$s/svc-fail")"
  [ "$n" = always ] && return 0
  [ "$n" -gt 0 ] 2>/dev/null || return 1
  echo $((n - 1)) > "$s/svc-fail"
}
case "$*" in
  "get service "*) ! service_unreadable || { echo "Unable to connect to the server" >&2; exit 1; }; cat "$s/svc-$3" ;;
  "get deployment "*labels.version*) cat "$s/version-$3" ;;
  "get deployment "*containers*) cat "$s/image-$3" ;;
  "get deployment "*Replicas*|"get deployment "*replicas*) cat "$s/replicas-$3" ;;
  "rollout status "*) ;;
  # The production-change Lease, kept in $s/lease as holder, renew time, duration and version (tab-separated).
  # Like the API, create fails if it exists, and replace and delete fail unless they name the current version.
  "create -f -")
    y="$(cat)"
    [ ! -f "$s/lease" ] || { echo 'Error from server (AlreadyExists): leases "production-change" already exists' >&2; exit 1; }
    h="$(sed -n 's/^  holderIdentity: "\(.*\)"$/\1/p' <<< "$y")"; d="$(sed -n 's/^  leaseDurationSeconds: //p' <<< "$y")"
    printf '%s\t%s\t%s\t1\n' "$h" "$(sed -n 's/^  renewTime: "\(.*\)"$/\1/p' <<< "$y")" "$d" > "$s/lease"
    echo "lease take $h for $d" >> "$s/calls" ;;
  "replace -f -")
    y="$(cat)"
    IFS=$'\t' read -r _ _ _ v < "$s/lease"
    [ "$(sed -n 's/^  resourceVersion: "\(.*\)"$/\1/p' <<< "$y")" = "$v" ] || { echo "Conflict" >&2; exit 1; }
    h="$(sed -n 's/^  holderIdentity: "\(.*\)"$/\1/p' <<< "$y")"; d="$(sed -n 's/^  leaseDurationSeconds: //p' <<< "$y")"
    printf '%s\t%s\t%s\t%s\n' "$h" "$(sed -n 's/^  renewTime: "\(.*\)"$/\1/p' <<< "$y")" "$d" $((v + 1)) > "$s/lease"
    echo "lease renew $h for $d" >> "$s/calls" ;;
  "get lease production-change "*)
    if [ ! -f "$s/lease" ]; then [[ "$*" == *--ignore-not-found* ]] && exit 0; echo "NotFound" >&2; exit 1; fi
    IFS=$'\t' read -r h r d v < "$s/lease"
    if [[ "$*" == *renewTime* ]]; then printf '%s\t%s\t%s\t%s\n' "$h" "$r" "$d" "$v"; else printf '%s\t%s\n' "$h" "$v"; fi ;;
  "delete --raw "*/leases/production-change" -f -")
    v_sent="$(cat | grep -o '"resourceVersion":"[^"]*"' | cut -d'"' -f4)"
    IFS=$'\t' read -r h _ _ v < "$s/lease"
    [ "$v_sent" = "$v" ] || { echo "Conflict" >&2; exit 1; }
    rm -f "$s/lease"; echo "lease release $h" >> "$s/calls" ;;
  "get pods "*) echo "NAME READY STATUS" ;;
  "logs "*) echo "a log line" ;;
  "scale deployment "*) echo 0 > "$s/replicas-$3"; echo "scaled $3" >> "$s/calls" ;;
  # Cancelling a pending test data cleanup; STUB_CANCEL=fails makes it fail
  "delete job release-test-cleanup "*) [ "${STUB_CANCEL:-ok}" != fails ] || exit 1; echo "cancel cleanup" >> "$s/calls" ;;
  *) echo "fake kubectl: unexpected: $*" >&2; exit 1 ;;
esac
EOF

# The copy release.sh runs from: the real release.sh and helpers.sh, and stand-ins for the scripts it calls.
# Each stand-in records its call in $STATE/calls and does what its STUB_* variable says.
copy="$tmp/release"
mkdir -p "$copy"
cp "$release_dir/release.sh" "$release_dir/helpers.sh" "$copy/"

# The copy is its own git repository, so release.sh's check of the version order has commits to compare:
# base, then after_base, and a sibling that also starts at base. Its git-dir must be its own .git, never
# a repository the temp folder happens to be inside.
git init -q "$copy"
[ "$(git -C "$copy" rev-parse --git-dir)" = .git ] || { echo "the temp copy isn't its own git repository, stopping" >&2; exit 1; }
commit() { # commit <message> [parent]: an empty throwaway commit in the copy
  env GIT_AUTHOR_NAME=test GIT_AUTHOR_EMAIL=test@example.com GIT_COMMITTER_NAME=test GIT_COMMITTER_EMAIL=test@example.com \
    git -C "$copy" -c commit.gpgsign=false commit-tree 4b825dc642cb6eb9a060e54bf8d69288fbee4904 -m "$1" ${2:+-p "$2"}
}
git -C "$copy" hash-object -t tree -w /dev/null >/dev/null
base="$(commit base)"
after_base="$(commit after "$base")"
sibling="$(commit sibling "$base")"

cat > "$copy/deploy-candidate.sh" <<'EOF'
echo "${LOCK_HOLDER-}" >> "$STATE/holders"
s="$STATE"; echo "deploy-candidate.sh $*" >> "$s/calls"
live="$(cat "$s/svc-$1")"; candidate=green; [ "$live" = blue ] || candidate=blue
case "${STUB_DEPLOY:-ok}" in
  ok) echo "$3" > "$s/version-$1-$candidate"; echo "$2" > "$s/image-$1-$candidate"; cp "$s/replicas-$1-$live" "$s/replicas-$1-$candidate" ;;
  refused) exit 1 ;;
  # The slot was changed, then the rollout failed
  changes-then-fails) echo "$3" > "$s/version-$1-$candidate"; echo "$2" > "$s/image-$1-$candidate"; exit 1 ;;
esac
EOF
cat > "$copy/synthetic-traffic.sh" <<'EOF'
echo "${LOCK_HOLDER-}" >> "$STATE/holders"
echo "synthetic-traffic.sh $*" >> "$STATE/calls"
# STUB_TAKE_OVER: the lock expired during the preview traffic and another run took it
if [ -n "${STUB_TAKE_OVER-}" ] && [ "$3" = preview ]; then
  IFS=$'\t' read -r _ r d v < "$STATE/lease"
  printf 'someone else\t%s\t%s\t%s\n' "$r" "$d" $((v + 1)) > "$STATE/lease"
fi
EOF
# STUB_GATE_PREVIEW and STUB_GATE_LIVE list the exit code of each gate run on that target, in order
cat > "$copy/slo-gate.sh" <<'EOF'
echo "${LOCK_HOLDER-}" >> "$STATE/holders"
s="$STATE"; echo "slo-gate.sh $*" >> "$s/calls"
codes="STUB_GATE_${3^^}"
read -r -a list <<< "${!codes:-0}"
n="$(grep -c "^slo-gate.sh .* $3\$" "$s/calls")"
code="${list[$((n - 1))]:-0}"
echo "{\"target\":\"$3\",\"code\":$code}" > "$OUT_DIR/gate-$1.json"
exit "$code"
EOF
cat > "$copy/switch-slot.sh" <<'EOF'
echo "${LOCK_HOLDER-}" >> "$STATE/holders"
s="$STATE"; echo "switch-slot.sh $*" >> "$s/calls"
live="$(cat "$s/svc-$1")"; candidate=green; [ "$live" = blue ] || candidate=blue
echo "$candidate" > "$s/svc-$1"
case "${STUB_SWITCH:-ok}" in
  ok) ;;
  # Users were moved, then the script failed
  fails-after-moving-users) exit 1 ;;
  # ...and the Kubernetes API stops answering Service reads, for one read or for good
  fails-then-one-read-fails) echo 1 > "$s/svc-fail"; exit 1 ;;
  fails-then-api-down) echo always > "$s/svc-fail"; exit 1 ;;
esac
EOF
cat > "$copy/rollback.sh" <<'EOF'
echo "${LOCK_HOLDER-}" >> "$STATE/holders"
s="$STATE"; echo "rollback.sh $*" >> "$s/calls"
[ "${STUB_ROLLBACK:-ok}" != fails ] || exit 1
live="$(cat "$s/svc-$1")"; previous=green; [ "$live" = blue ] || previous=blue
echo "$previous" > "$s/svc-$1"
[ "${STUB_ROLLBACK:-ok}" != works-then-api-down ] || echo always > "$s/svc-fail"
EOF
# STUB_CLEANUP=fails: the test data cleanup can't be started
cat > "$copy/cleanup-test-data.sh" <<'EOF'
echo "cleanup-test-data.sh $*" >> "$STATE/calls"
[ "${STUB_CLEANUP:-ok}" != fails ] || exit 1
EOF

export FOOD_ITEM_ID=6af7cf0b308a8dfeef10defd
new_image=registry/howl2go-backend:bbbbbbb
new_version=1.1.0-bbbbbbb

# release <name> [VAR=value ...]: a fresh cluster with users on blue (1.0.0) and green holding 0.9.0 for a
# rollback, both with 2 replicas, then one release of new_version
release() {
  local name="$1"; shift
  export STATE="$tmp/$name"
  mkdir -p "$STATE"
  echo blue > "$STATE/svc-backend"
  echo "${LIVE_VERSION:-1.0.0-aaaaaaa}" > "$STATE/version-backend-blue"
  echo registry/howl2go-backend:aaaaaaa > "$STATE/image-backend-blue"
  echo 0.9.0-9999999 > "$STATE/version-backend-green"
  echo registry/howl2go-backend:9999999 > "$STATE/image-backend-green"
  echo 2 > "$STATE/replicas-backend-blue"
  echo 2 > "$STATE/replicas-backend-green"
  touch "$STATE/calls"
  # LOCKED: another run holds the lock now; LOCKED=expired: it left it behind 2 hours ago
  case "${LOCKED-}" in
    "") ;;
    expired) printf 'another run\t%s\t1800\t7\n' "$(date -u -d "-2 hours" +%Y-%m-%dT%H:%M:%S.000000Z)" > "$STATE/lease" ;;
    *) printf 'another run\t%s\t1800\t7\n' "$(date -u +%Y-%m-%dT%H:%M:%S.000000Z)" > "$STATE/lease" ;;
  esac
  # Without the runner's own GitHub Actions settings, so a case sees only what it passes, and its summary
  # doesn't end up on the job's page
  env -u GITHUB_RUN_ID -u GITHUB_RUN_ATTEMPT -u GITHUB_STEP_SUMMARY -u LOCK_HOLDER \
    "$@" OUT_DIR="$STATE/out" bash "$copy/release.sh" backend "${IMAGE:-$new_image}" "${VERSION:-$new_version}" production > "$STATE/log" 2>&1
  code=$?
}

# Checks on the last release: exit code, the result file's result, where users are, each slot's replicas,
# the lock, and how often a script was called
exited() { expect "$name: exit code" "$1" "$code" "($(grep ERROR "$STATE/log" | tail -1))"; }
result_is() { expect "$name: result" "$1" "$(grep -o '"result":"[a-z_]*"' "$STATE/out/release-backend.json" 2>/dev/null | cut -d'"' -f4)"; }
users_on() { expect "$name: users on" "$1" "$(cat "$STATE/svc-backend")"; }
replicas() { expect "$name: $1 replicas" "$2" "$(cat "$STATE/replicas-backend-$1")"; }
lock_is() { expect "$name: lock" "$1" "$([ -f "$STATE/lease" ] && echo kept || echo removed)"; }
lease_field() { [ -f "$STATE/lease" ] && cut -f"$1" "$STATE/lease"; }
calls() { expect "$name: $1 calls" "$2" "$(grep -c "^$1" "$STATE/calls")"; }
logged() { expect "$name: logged '$1'" yes "$(grep -qF "$1" "$STATE/log" && echo yes || echo no)"; }
reason_has() { expect "$name: reason '$1'" yes "$(grep -qF "$1" "$STATE/out/release-backend.json" 2>/dev/null && echo yes || echo no)"; }
# before <first> <second>: yes when the first call starting with <first> comes before the first starting with <second>
before() {
  awk -v a="$1" -v b="$2" 'index($0, a) == 1 && !x {x = NR} index($0, b) == 1 && !y {y = NR}
    END {print (x && y && x < y) ? "yes" : "no"}' "$STATE/calls"
}

name=healthy; release "$name"
exited 0; result_is released; users_on green; replicas green 2; replicas blue 2; lock_is removed
calls "slo-gate.sh backend production preview" 1; calls "slo-gate.sh backend production live" 1; calls rollback.sh 0

name=already-live; IMAGE=registry/howl2go-backend:aaaaaaa VERSION=1.0.0-aaaaaaa release "$name"
exited 0; result_is unchanged; users_on blue; calls deploy-candidate.sh 0; lock_is removed

name=lock-held-by-another-run; LOCKED=1 release "$name"
exited 1; calls deploy-candidate.sh 0; lock_is kept

name=traffic-too-short; release "$name" TRAFFIC_SECONDS=300
exited 1; calls deploy-candidate.sh 0; lock_is removed

name=deploy-refused; release "$name" STUB_DEPLOY=refused
exited 1; result_is rejected; users_on blue; replicas green 2; lock_is removed

# The idle slot already carries the requested version (it's the rollback copy) and the deploy is refused before it
# changes anything: the copy stays as it was. The commits aren't in the copy's history, so the order check goes ahead.
name=deploy-refused-rollback-copy-has-the-version; VERSION=0.9.0-9999999 IMAGE=registry/howl2go-backend:latest \
  release "$name" STUB_DEPLOY=refused
exited 1; result_is rejected; users_on blue; replicas green 2; calls scaled 0; lock_is removed
expect "$name: green keeps its image" registry/howl2go-backend:9999999 "$(cat "$STATE/image-backend-green")"
reason_has "deploy-candidate.sh stopped before changing green"

name=deploy-changes-the-slot-then-fails; release "$name" STUB_DEPLOY=changes-then-fails
exited 1; result_is rejected; users_on blue; replicas green 0; replicas blue 2; lock_is removed
reason_has "the candidate didn't become ready"

name=preview-fails; release "$name" STUB_GATE_PREVIEW=1
exited 1; result_is rejected; users_on blue; replicas green 0; replicas blue 2; calls switch-slot.sh 0; lock_is removed

name=preview-unmeasured-twice; release "$name" STUB_GATE_PREVIEW="2 2"
exited 1; result_is rejected; calls "slo-gate.sh backend production preview" 2; replicas green 0; lock_is removed

name=preview-unmeasured-then-passes; release "$name" STUB_GATE_PREVIEW="2 0"
exited 0; result_is released; users_on green; calls "slo-gate.sh backend production preview" 2

name=live-check-fails; release "$name" STUB_GATE_LIVE=1
exited 1; result_is rolled_back; users_on blue; replicas green 0; replicas blue 2; lock_is removed

name=switch-fails-after-moving-users; release "$name" STUB_SWITCH=fails-after-moving-users
exited 1; result_is rolled_back; users_on blue; replicas green 0; lock_is removed

name=switch-fails-and-rollback-fails; release "$name" STUB_SWITCH=fails-after-moving-users STUB_ROLLBACK=fails
exited 1; result_is error; users_on green; replicas green 2; replicas blue 2; lock_is kept

# The version order, from the copy's commits: only an older commit is refused
name=older-commit; LIVE_VERSION="1.0.0-${after_base:0:7}" VERSION="1.1.0-${base:0:7}" release "$name"
exited 1; result_is refused; calls deploy-candidate.sh 0; users_on blue; lock_is removed

name=newer-commit; LIVE_VERSION="1.0.0-${base:0:7}" VERSION="1.1.0-${after_base:0:7}" release "$name"
exited 0; result_is released; users_on green

name="sibling-commit"; LIVE_VERSION="1.0.0-${sibling:0:7}" VERSION="1.1.0-${after_base:0:7}" release "$name"
exited 0; result_is released; users_on green; logged "neither commit is in the other's history"

# The Service can't be read during cleanup: nothing may be scaled to 0 on a guess
name=switch-fails-then-one-read-fails; release "$name" STUB_SWITCH=fails-then-one-read-fails
exited 1; result_is rolled_back; users_on blue; replicas green 0; lock_is removed

name=switch-fails-then-api-down; release "$name" STUB_SWITCH=fails-then-api-down
exited 1; result_is error; users_on green; replicas green 2; replicas blue 2; calls scaled 0; lock_is kept

name=rollback-works-then-api-down; release "$name" STUB_GATE_LIVE=1 STUB_ROLLBACK=works-then-api-down
exited 1; result_is rolled_back; users_on blue; replicas green 2; replicas blue 2; calls scaled 0; lock_is kept

# The production lock (#177's Lease): one holder per run, renewed before each check, released at the end
name=lock-one-holder; release "$name" GITHUB_RUN_ID=4242 GITHUB_RUN_ATTEMPT=2
holder="release backend GitHub run 4242.2"
expect "$name: lock taken as this run" "lease take $holder for 1800" "$(grep '^lease take' "$STATE/calls")"
expect "$name: every step ran under that holder" "$holder" "$(sort -u "$STATE/holders")"
expect "$name: renewed before each traffic run and gate" 4 "$(grep -c "^lease renew $holder" "$STATE/calls")"
expect "$name: a renewal right before each traffic run" yes \
  "$(awk '/^synthetic-traffic.sh/ && prev !~ /^lease renew/ {bad=1} {prev=$0} END {print bad ? "no" : "yes"}' "$STATE/calls")"
calls "lease release $holder" 1; lock_is removed

name=lock-by-hand; release "$name"
expect "$name: holder names the user, host and process" yes \
  "$(grep -qE '^lease take release backend [^ ]+@[^ ]+:[0-9]+ for 1800$' "$STATE/calls" && echo yes || echo no)"
lock_is removed

name=lock-held-by-another-run-changes-nothing; LOCKED=1 release "$name"
exited 1; calls deploy-candidate.sh 0; calls synthetic-traffic.sh 0; lock_is kept
expect "$name: the other run still holds it" "another run" "$(lease_field 1)"
logged "is locked by 'another run'"

name=lock-left-behind-is-taken-over; LOCKED=expired release "$name"
exited 0; result_is released; lock_is removed; logged "taking over the production lock that 'another run' left behind"

name=lock-renewal-fails-mid-release; release "$name" STUB_TAKE_OVER=1
exited 1; calls "slo-gate.sh backend production preview" 0; calls switch-slot.sh 0; users_on blue
expect "$name: the run that took over keeps it" "someone else" "$(lease_field 1)"

name=lock-from-the-caller; release "$name" LOCK_HOLDER="playbook run 7"
exited 0; result_is released
expect "$name: every step ran under the caller's holder" "playbook run 7" "$(sort -u "$STATE/holders")"
calls "lease release" 0
expect "$name: the caller still holds it" "playbook run 7" "$(lease_field 1)"

name=lock-kept-after-a-failed-rollback; release "$name" STUB_SWITCH=fails-after-moving-users STUB_ROLLBACK=fails
lock_is kept; expect "$name: held until removed by hand" 315360000 "$(lease_field 3)"; logged "kubectl delete lease production-change -n production"

name=lock-outlasts-a-long-check; release "$name" TRAFFIC_SECONDS=3600
expect "$name: lock duration" 4200 "$(grep -m1 '^lease take' "$STATE/calls" | awk '{print $NF}')"

name=lock-seconds-refused; release "$name" LOCK_SECONDS=soon
exited 1; calls deploy-candidate.sh 0; lock_is removed

# The test data cleanup: a pending one is cancelled before anything changes, and the next one starts before the lock
# is released. A failure of either doesn't change the result, and none starts while the lock stays.
name=cleanup-around-a-release; release "$name"
exited 0; calls "cancel cleanup" 1; calls "cleanup-test-data.sh production" 1
expect "$name: cancelled before the deploy" yes "$(before "cancel cleanup" deploy-candidate.sh)"
expect "$name: started before the lock is released" yes "$(before cleanup-test-data.sh "lease release")"

name=cleanup-after-a-rollback; release "$name" STUB_GATE_LIVE=1
exited 1; result_is rolled_back; calls "cleanup-test-data.sh production" 1; lock_is removed

name=cleanup-cancel-fails; release "$name" STUB_CANCEL=fails
exited 0; result_is released; calls "cleanup-test-data.sh production" 1; logged "could not cancel a pending test data cleanup"

name=cleanup-start-fails; release "$name" STUB_CLEANUP=fails
exited 0; result_is released; lock_is removed; logged "could not start the test data cleanup"

name=cleanup-not-started-while-the-lock-stays; release "$name" STUB_SWITCH=fails-after-moving-users STUB_ROLLBACK=fails
exited 1; lock_is kept; calls "cancel cleanup" 1; calls cleanup-test-data.sh 0

name=cleanup-untouched-when-another-run-holds-the-lock; LOCKED=1 release "$name"
exited 1; calls "cancel cleanup" 0; calls cleanup-test-data.sh 0

report
