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
  "create configmap release-lock "*) [ ! -f "$s/lock" ] || { echo "AlreadyExists" >&2; exit 1; }; echo "$*" > "$s/lock" ;;
  "get configmap release-lock "*) echo "backend 9.9.9, started earlier by another run" ;;
  "delete configmap release-lock "*) rm -f "$s/lock" ;;
  "get pods "*) echo "NAME READY STATUS" ;;
  "logs "*) echo "a log line" ;;
  "scale deployment "*) echo 0 > "$s/replicas-$3"; echo "scaled $3" >> "$s/calls" ;;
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
s="$STATE"; echo "deploy-candidate.sh $*" >> "$s/calls"
live="$(cat "$s/svc-$1")"; candidate=green; [ "$live" = blue ] || candidate=blue
case "${STUB_DEPLOY:-ok}" in
  ok) echo "$3" > "$s/version-$1-$candidate"; echo "$2" > "$s/image-$1-$candidate"; cp "$s/replicas-$1-$live" "$s/replicas-$1-$candidate" ;;
  refused) exit 1 ;;
esac
EOF
cat > "$copy/synthetic-traffic.sh" <<'EOF'
echo "synthetic-traffic.sh $*" >> "$STATE/calls"
EOF
# STUB_GATE_PREVIEW and STUB_GATE_LIVE list the exit code of each gate run on that target, in order
cat > "$copy/slo-gate.sh" <<'EOF'
s="$STATE"; echo "slo-gate.sh $*" >> "$s/calls"
codes="STUB_GATE_${3^^}"
read -r -a list <<< "${!codes:-0}"
n="$(grep -c "^slo-gate.sh .* $3\$" "$s/calls")"
code="${list[$((n - 1))]:-0}"
echo "{\"target\":\"$3\",\"code\":$code}" > "$OUT_DIR/gate-$1.json"
exit "$code"
EOF
cat > "$copy/switch-slot.sh" <<'EOF'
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
s="$STATE"; echo "rollback.sh $*" >> "$s/calls"
[ "${STUB_ROLLBACK:-ok}" != fails ] || exit 1
live="$(cat "$s/svc-$1")"; previous=green; [ "$live" = blue ] || previous=blue
echo "$previous" > "$s/svc-$1"
[ "${STUB_ROLLBACK:-ok}" != works-then-api-down ] || echo always > "$s/svc-fail"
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
  [ -z "${LOCKED-}" ] || echo "held by another run" > "$STATE/lock"
  env "$@" OUT_DIR="$STATE/out" bash "$copy/release.sh" backend "${IMAGE:-$new_image}" "${VERSION:-$new_version}" production > "$STATE/log" 2>&1
  code=$?
}

# Checks on the last release: exit code, the result file's result, where users are, each slot's replicas,
# the lock, and how often a script was called
exited() { expect "$name: exit code" "$1" "$code" "($(grep ERROR "$STATE/log" | tail -1))"; }
result_is() { expect "$name: result" "$1" "$(grep -o '"result":"[a-z_]*"' "$STATE/out/release-backend.json" 2>/dev/null | cut -d'"' -f4)"; }
users_on() { expect "$name: users on" "$1" "$(cat "$STATE/svc-backend")"; }
replicas() { expect "$name: $1 replicas" "$2" "$(cat "$STATE/replicas-backend-$1")"; }
lock_is() { expect "$name: lock" "$1" "$([ -f "$STATE/lock" ] && echo kept || echo removed)"; }
calls() { expect "$name: $1 calls" "$2" "$(grep -c "^$1" "$STATE/calls")"; }
logged() { expect "$name: logged '$1'" yes "$(grep -qF "$1" "$STATE/log" && echo yes || echo no)"; }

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

report
